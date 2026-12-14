"""划译 SelectTranslate — 翻译后端。

挂载于 /api/plugins/select-translate/

引擎优先级：
  1. 本机 Hermes 已配置的大模型（config.yaml 的 model.* + custom_providers），
     质量最好，能正确处理代码注释、术语、语境。
  2. MyMemory 公开接口（CORS 友好、无需 key）——模型不可用/超时/限流时兜底。

设计要点：
  * 模型请求走 OpenAI 兼容 /chat/completions，30s 超时，失败立刻降级，绝不把
    "翻译失败" 抛给用户。
  * reasoning 类模型（qwen3.8-max）会返回 reasoning_content，取 content 即可。
  * 术语表 + 语言目标由前端传给后端，拼进 system prompt，保证多次翻译一致。
  * 结果带 LRU 缓存，重复选中同一段文字不重复烧 token。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()

HERMES_HOME = Path(os.environ.get("HERMES_HOME", str(Path.home() / "AppData" / "Local" / "hermes")))
CONFIG_FILE = HERMES_HOME / "config.yaml"
ENV_FILE = HERMES_HOME / ".env"

# ── LLM 配置解析 ────────────────────────────────────────────────────

_CONFIG_CACHE: Dict[str, Any] = {"at": 0.0, "data": None}
_CONFIG_TTL = 30.0


def _load_env_file() -> Dict[str, str]:
    """读 ~/.hermes/.env，仅取 KEY=VALUE（Hermes 的密钥真实存放处）。"""
    out: Dict[str, str] = {}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def _resolve_key(names: List[str]) -> Optional[str]:
    env = _load_env_file()
    for n in names:
        v = os.environ.get(n) or env.get(n)
        if v:
            return v
    return None


def _read_llm_config() -> Optional[Dict[str, Any]]:
    """从 config.yaml 解出当前默认模型的 base_url / model / api_key。"""
    now = time.time()
    if _CONFIG_CACHE["data"] and now - _CONFIG_CACHE["at"] < _CONFIG_TTL:
        return _CONFIG_CACHE["data"]

    result: Optional[Dict[str, Any]] = None
    try:
        import yaml

        cfg = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        cfg = {}

    model_cfg = cfg.get("model") or {}
    provider_name = str(model_cfg.get("provider") or "")
    base_url = str(model_cfg.get("base_url") or "")
    model_id = str(model_cfg.get("default") or "")
    key_names: List[str] = []

    # custom:deap2 → custom_providers[name=deap2].key_env
    bare = provider_name.split(":", 1)[1] if ":" in provider_name else provider_name
    for prov in cfg.get("custom_providers") or []:
        if not isinstance(prov, dict):
            continue
        if bare and prov.get("name") != bare:
            continue
        if not base_url and prov.get("base_url"):
            base_url = str(prov["base_url"])
        if prov.get("key_env"):
            key_names.append(str(prov["key_env"]))
        if not model_id:
            models = prov.get("models") or []
            if models and isinstance(models[0], dict):
                model_id = str(models[0].get("id") or "")
        break

    # 兜底：常见环境变量
    key_names += [
        "DINGTALK_API_KEY_MAX", "DINGTALK_API_KEY",
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    ]
    api_key = _resolve_key(key_names)

    if base_url and model_id and api_key:
        result = {
            "base_url": base_url.rstrip("/"),
            "model": model_id,
            "api_key": api_key,
        }
    _CONFIG_CACHE["at"] = now
    _CONFIG_CACHE["data"] = result
    return result


# ── 语言映射 ────────────────────────────────────────────────────────

LANG_NAMES = {
    "zh": "简体中文",
    "zh-TW": "繁体中文",
    "en": "English",
    "ja": "日本語",
    "ko": "한국어",
    "ru": "Русский",
    "fr": "Français",
    "de": "Deutsch",
    "es": "Español",
    "vi": "Tiếng Việt",
    "th": "ไทย",
    "ar": "العربية",
}

# MyMemory 只认 langpair 的这对短码
MYMEMORY_LANG = {
    "zh": "zh-CN", "zh-TW": "zh-TW", "en": "en-GB", "ja": "ja-JP", "ko": "ko-KR",
    "ru": "ru-RU", "fr": "fr-FR", "de": "de-DE", "es": "es-ES", "vi": "vi-VN",
    "th": "th-TH", "ar": "ar-SA",
}


def _detect_source(text: str) -> str:
    """粗略判源语言：有中文 → zh；否则 en。"""
    cn = len(re.findall(r"[\u4e00-\u9fff]", text))
    return "zh" if cn > max(2, len(re.findall(r"[A-Za-z]", text)) * 0.5) else "en"


def _build_prompt(text: str, target: str, glossary: Optional[Dict[str, str]], style: str) -> str:
    lang = LANG_NAMES.get(target, target or "简体中文")
    rules = [
        f"把 <src> 标签内的内容翻译成{lang}。",
        "只输出译文本身：不要前言、不要解释、不要引号、不要 <src> 标签。",
        "保持原有的换行、列表、编号和段落结构。",
        "代码块、变量名、函数名、API 名、文件路径、命令、模型名保持原样不译；只译代码里的注释和字符串说明。",
        "技术语境按技术含义翻译（agent→智能体，token→token 保留，prompt→提示词，reasoning→推理）。",
        "报错信息要译得让人看懂：保留错误码和原始报错片段，把解释译成中文。",
    ]
    if style == "concise":
        rules.append("译文尽量精简，去掉冗余客套。")
    elif style == "literal":
        rules.append("贴近原文结构，逐句对应，不要合并句子。")

    if glossary:
        pairs = "；".join(f"{k} → {v}" for k, v in glossary.items() if k and v)
        if pairs:
            rules.append(f"以下术语必须按给定译法：{pairs}")

    return "\n".join(rules) + f"\n\n<src>\n{text}\n</src>"


# ── 引擎 1：本机大模型 ──────────────────────────────────────────────


def _llm_translate(text: str, target: str, glossary, style: str) -> str:
    cfg = _read_llm_config()
    if not cfg:
        raise RuntimeError("no-llm-config")

    body = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": "你是资深技术翻译，译文准确、通顺、术语一致。"},
            {"role": "user", "content": _build_prompt(text, target, glossary, style)},
        ],
        "stream": False,
        "temperature": 0.2,
    }
    with httpx.Client(timeout=httpx.Timeout(45.0, connect=8.0)) as client:
        resp = client.post(
            f"{cfg['base_url']}/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg['api_key']}",
                "Content-Type": "application/json",
            },
            json=body,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"llm-http-{resp.status_code}")
    data = resp.json()
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    out = (msg.get("content") or "").strip()
    if not out:
        raise RuntimeError("llm-empty")
    # 模型偶尔会自作多情加标签，清掉
    out = re.sub(r"^```[a-zA-Z]*\n?|```$", "", out).strip()
    out = re.sub(r"^<src>\n?|</src>$", "", out).strip()
    return out


# ── 引擎 2：MyMemory 公开接口 ───────────────────────────────────────

_MM_CHUNK = 480


def _split_chunks(text: str, limit: int) -> List[str]:
    sentences = re.split(r"(?<=[.!?。！？\n])\s*", text)
    chunks: List[str] = []
    cur = ""
    for s in sentences:
        if not s:
            continue
        if cur and len(cur) + len(s) > limit:
            chunks.append(cur)
            cur = s
        else:
            cur += s
        while len(cur) > limit:
            chunks.append(cur[:limit])
            cur = cur[limit:]
    if cur:
        chunks.append(cur)
    return chunks or [text[:limit]]


def _mymemory_translate(text: str, target: str) -> str:
    src = _detect_source(text)
    tgt_code = MYMEMORY_LANG.get(target, "zh-CN")
    if src == "zh" and target.startswith("zh"):
        return text  # 已是中文且目标中文
    src_code = MYMEMORY_LANG.get(src, "en-GB")

    parts: List[str] = []
    with httpx.Client(timeout=httpx.Timeout(25.0, connect=8.0)) as client:
        for chunk in _split_chunks(text, _MM_CHUNK):
            params = {"q": chunk, "langpair": f"{src_code}|{tgt_code}"}
            # 注意：MyMemory 会校验 de 参数格式，乱填会返回 INVALID EMAIL PROVIDED
            mm_email = os.environ.get("SELECT_TRANSLATE_MM_EMAIL")
            if mm_email:
                params["de"] = mm_email
            resp = client.get("https://api.mymemory.translated.net/get", params=params)
            if resp.status_code != 200:
                raise RuntimeError(f"mymemory-http-{resp.status_code}")
            data = resp.json()
            rd = data.get("responseData") or {}
            t = rd.get("translatedText")
            if not t:
                raise RuntimeError("mymemory-empty")
            # MyMemory 超配额时会返回一句道歉文案而不是译文
            if "MYMEMORY WARNING" in str(t).upper() or "QUERY LENGTH LIMIT" in str(t).upper():
                raise RuntimeError("mymemory-quota")
            parts.append(str(t))
    return "".join(parts)


# ── 缓存 ────────────────────────────────────────────────────────────

_CACHE: "OrderedDict[str, str]" = OrderedDict()
_CACHE_MAX = 200
_CACHE_LOCK = threading.Lock()


def _cache_key(text: str, target: str, style: str, glossary) -> str:
    g = json.dumps(glossary or {}, ensure_ascii=False, sort_keys=True)
    return f"{target}\x00{style}\x00{g}\x00{text}"


def _cache_get(k: str) -> Optional[str]:
    with _CACHE_LOCK:
        if k in _CACHE:
            _CACHE.move_to_end(k)
            return _CACHE[k]
    return None


def _cache_put(k: str, v: str) -> None:
    with _CACHE_LOCK:
        _CACHE[k] = v
        _CACHE.move_to_end(k)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


# ── API ─────────────────────────────────────────────────────────────


class TranslateReq(BaseModel):
    text: str
    target: str = "zh"
    style: str = "natural"
    glossary: Optional[Dict[str, str]] = None
    engine: str = "auto"  # auto | llm | free


@router.post("/translate")
def translate(req: TranslateReq) -> Dict[str, Any]:
    text = (req.text or "").strip()
    if not text:
        return {"ok": False, "error": "empty", "translation": "", "engine": None}
    if len(text) > 20000:
        text = text[:20000]

    key = _cache_key(text, req.target, req.style, req.glossary)
    hit = _cache_get(key)
    if hit is not None:
        return {"ok": True, "translation": hit, "engine": "cache", "chars": len(text)}

    errors: List[str] = []
    order = {"auto": ["llm", "free"], "llm": ["llm"], "free": ["free"]}.get(req.engine, ["llm", "free"])

    for eng in order:
        try:
            if eng == "llm":
                out = _llm_translate(text, req.target, req.glossary, req.style)
            else:
                out = _mymemory_translate(text, req.target)
            if out:
                _cache_put(key, out)
                return {"ok": True, "translation": out, "engine": eng, "chars": len(text)}
        except Exception as exc:  # noqa: BLE001 — 任何一个引擎失败都必须继续降级
            errors.append(f"{eng}:{exc.__class__.__name__}:{exc}")

    return {
        "ok": False,
        "translation": "",
        "engine": None,
        "error": "all-engines-failed",
        "detail": " | ".join(errors),
    }


@router.get("/health")
def health() -> Dict[str, Any]:
    cfg = _read_llm_config()
    return {
        "ok": True,
        "llm": {"configured": bool(cfg), "model": cfg["model"] if cfg else None},
        "cache": len(_CACHE),
    }


@router.get("/glossary")
def get_glossary() -> Dict[str, Any]:
    """术语表存在 Hermes home 下，前端可读可写。"""
    path = HERMES_HOME / "select-translate-glossary.json"
    try:
        return {"ok": True, "glossary": json.loads(path.read_text(encoding="utf-8"))}
    except Exception:
        return {"ok": True, "glossary": {}}


class GlossaryReq(BaseModel):
    glossary: Dict[str, str]


@router.post("/glossary")
def set_glossary(req: GlossaryReq) -> Dict[str, Any]:
    path = HERMES_HOME / "select-translate-glossary.json"
    try:
        path.write_text(json.dumps(req.glossary, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "count": len(req.glossary)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}