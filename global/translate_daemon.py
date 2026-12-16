"""
划译 Global · 常驻守护进程
===========================

一次启动，全局可用：
  · 在任何程序里选中文字 → 按 Ctrl+Alt+T → 弹出译文卡片
  · 截图（Win+Shift+S 或任意方式复制图片）→ 按 Ctrl+Alt+T → OCR 后翻译
  · Ctrl+Alt+Y → 还原剪贴板里最近一次译文

设计原则：
  · 不依赖 Hermes 界面，只复用 Hermes 的模型配置（config.yaml + .env）
  · 译文窗口是无边框置顶小窗，Esc 关闭，可拖动，可复制
  · 空闲时开销接近 0（只挂一个键盘钩子）

用法：
  pythonw.exe translate_daemon.py     # 无控制台常驻
  python  translate_daemon.py --test  # 前台，打印诊断
"""

from __future__ import annotations

import ctypes
import io
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Optional

# ────────────────────────────────────────────────────────────────
# 路径 & Hermes 配置
# ────────────────────────────────────────────────────────────────
if os.environ.get("HERMES_HOME"):
    HERMES_HOME = Path(os.environ["HERMES_HOME"])
elif (Path(os.environ.get("LOCALAPPDATA", "")) / "hermes").exists():
    HERMES_HOME = Path(os.environ["LOCALAPPDATA"]) / "hermes"
else:
    HERMES_HOME = Path.home() / ".hermes"

CONFIG_PATH = HERMES_HOME / "config.yaml"
ENV_PATH = HERMES_HOME / ".env"
CACHE_PATH = HERMES_HOME / "select-translate-cache.json"
GLOSSARY_PATH = HERMES_HOME / "select-translate-glossary.json"
LOG_PATH = HERMES_HOME / "translate-daemon.log"

TARGET_LANG_DEFAULT = "zh"

_cache: dict[str, str] = {}
_cache_lock = threading.Lock()
_MAX_CACHE = 200


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if sys.stdout and sys.stdout.isatty():
        print(line)


# ────────────────────────────────────────────────────────────────
# 模型配置
# ────────────────────────────────────────────────────────────────
def _load_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                out[k] = v
    except Exception:
        pass
    return out


def read_llm_config() -> Optional[dict]:
    """从 Hermes 的 config.yaml + .env 解析出可用的模型端点。"""
    try:
        import yaml
    except ImportError:
        log("缺 PyYAML，无法读 config.yaml")
        return None

    try:
        cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8", errors="ignore")) or {}
    except Exception as e:
        log(f"读 config.yaml 失败: {e}")
        return None

    model_cfg = cfg.get("model") or {}
    base_url = (model_cfg.get("base_url") or "").rstrip("/")
    # 注意：Hermes 的 config.yaml 里模型名字段叫 default（不是 model）
    model = model_cfg.get("model") or model_cfg.get("default") or ""
    provider = str(model_cfg.get("provider") or "")  # 形如 custom:deap2

    # key 直接写在 model 段时优先
    key = (model_cfg.get("api_key") or "").strip()
    env_map = _load_dotenv(ENV_PATH)

    if not key:
        prov_name = provider.split(":")[-1] if ":" in provider else provider
        # custom_providers 是「列表」，每项带 name 字段
        providers = cfg.get("custom_providers") or []
        picked = None
        if isinstance(providers, list):
            for p in providers:
                if isinstance(p, dict) and p.get("name") == prov_name:
                    picked = p
                    break
            # 名字没匹配上是列表形态时，退回第一项（单 provider 场景）
            if picked is None and providers and isinstance(providers[0], dict):
                picked = providers[0]
        elif isinstance(providers, dict):
            picked = providers.get(prov_name) or {}

        if picked:
            key_env = picked.get("key_env")
            if key_env:
                key = env_map.get(key_env, "")
            if not base_url:
                base_url = (picked.get("base_url") or "").rstrip("/")

    if not base_url or not model or not key:
        log(f"模型配置不完整 base={bool(base_url)} model={bool(model)} key={bool(key)}")
        return None

    return {"base_url": base_url, "model": model, "api_key": key}


def _build_prompt(text: str, target: str, glossary: dict, style: str) -> str:
    lang_name = {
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
    }.get(target, "简体中文")

    style_hint = {
        "natural": "译文要像人写的，通顺自然，不要逐字硬翻。",
        "literal": "贴近原文结构，忠于字面。",
        "casual": "口语化、轻松，适合聊天场景。",
        "tech": "技术文档风格，简洁准确。",
    }.get(style, "")

    gloss = ""
    if glossary:
        pairs = "\n".join(f"- {k} → {v}" for k, v in list(glossary.items())[:80])
        gloss = f"\n\n术语表（必须严格按此译法）：\n{pairs}"

    return (
        f"你是专业翻译。把下面内容翻译成{lang_name}。\n"
        f"规则：\n"
        f"1) 只输出译文本身，不要任何解释、前言、引号。\n"
        f"2) 保留代码、变量名、路径、命令、模型名、错误码、URL 原样不译。\n"
        f"3) 技术术语按行业惯例：agent→智能体，prompt→提示词，token 保留，reasoning→推理。\n"
        f"4) 报错信息保留错误码，并译成中文解释。\n"
        f"5) {style_hint}\n"
        f"6) 如果原文已经是{lang_name}，原样返回。{gloss}\n\n"
        f"原文：\n{text}"
    )


def translate_with_llm(text: str, target: str, glossary: dict, style: str = "natural") -> Optional[str]:
    cfg = read_llm_config()
    if not cfg:
        return None

    try:
        import httpx
    except ImportError:
        log("缺 httpx")
        return None

    body = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": _build_prompt(text, target, glossary, style)}],
        "temperature": 0.2,
        "max_tokens": 2048,
    }

    try:
        with httpx.Client(timeout=httpx.Timeout(45.0, connect=8.0)) as client:
            r = client.post(
                f"{cfg['base_url']}/chat/completions",
                headers={
                    "Authorization": f"Bearer {cfg['api_key']}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
            if r.status_code != 200:
                log(f"LLM HTTP {r.status_code}: {r.text[:200]}")
                return None
            data = r.json()
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            content = (msg.get("content") or "").strip()
            return content or None
    except Exception as e:
        log(f"LLM 调用异常: {type(e).__name__}: {e}")
        return None


# ────────────────────────────────────────────────────────────────
# 免费兜底
# ────────────────────────────────────────────────────────────────
_MM_LANG = {
    "zh": "zh-CN", "zh-TW": "zh-TW", "en": "en-GB", "ja": "ja-JP",
    "ko": "ko-KR", "ru": "ru-RU", "fr": "fr-FR", "de": "de-DE",
    "es": "es-ES", "vi": "vi-VN",
}


def detect_lang(text: str) -> str:
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            return "zh"
        if "\u3040" <= ch <= "\u30ff":
            return "ja"
        if "\uac00" <= ch <= "\ud7af":
            return "ko"
        if "\u0400" <= ch <= "\u04ff":
            return "ru"
        if ch.isalpha():
            return "en"
    return "en"


def translate_with_mymemory(text: str, target: str) -> Optional[str]:
    try:
        import httpx
    except ImportError:
        return None

    src = detect_lang(text)
    if src == target:
        return text

    out = []
    for chunk in _split_chunks(text, 450):
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.get(
                    "https://api.mymemory.translated.net/get",
                    params={"q": chunk, "langpair": f"{_MM_LANG.get(src, 'en-GB')}|{_MM_LANG.get(target, 'zh-CN')}"},
                )
                d = r.json()
                t = (d.get("responseData") or {}).get("translatedText") or ""
                if not t or "MYMEMORY WARNING" in t.upper():
                    return None
                out.append(t)
        except Exception as e:
            log(f"MyMemory 异常: {e}")
            return None
    return " ".join(out).strip() or None


def _split_chunks(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for sent in text.replace("\r", "").split("\n"):
        for piece in sent.split(". "):
            p = piece.strip()
            if not p:
                continue
            if len(cur) + len(p) + 1 > limit and cur:
                out.append(cur.strip())
                cur = p
            else:
                cur = (cur + " " + p) if cur else p
    if cur.strip():
        out.append(cur.strip())
    return out or [text[:limit]]


# ────────────────────────────────────────────────────────────────
# 统一翻译入口（带缓存）
# ────────────────────────────────────────────────────────────────
def load_glossary() -> dict:
    try:
        return json.loads(GLOSSARY_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def translate(text: str, target: str = TARGET_LANG_DEFAULT, engine: str = "auto") -> tuple[Optional[str], str]:
    """返回 (译文, 引擎名)。"""
    text = (text or "").strip()
    if not text:
        return None, "empty"

    key = f"{target}|{engine}|{text[:200]}|{len(text)}"
    with _cache_lock:
        if key in _cache:
            return _cache[key], "cache"

    glossary = load_glossary()
    result = None
    used = ""

    if engine in ("auto", "llm"):
        result = translate_with_llm(text, target, glossary)
        used = "llm"

    if not result and engine in ("auto", "free"):
        result = translate_with_mymemory(text, target)
        used = "free"

    if not result:
        return None, "failed"

    with _cache_lock:
        if len(_cache) > _MAX_CACHE:
            _cache.clear()
        _cache[key] = result
    return result, used


# ════════════════════════════════════════════════════════════════
# 以下为 Windows 界面 + 全局热键部分
# ════════════════════════════════════════════════════════════════
import tkinter as tk  # noqa: E402

import selection as selmod  # noqa: E402

# 全局热键：Ctrl+Alt+T 翻译、Ctrl+Alt+Y 复查上一条
MOD_CTRL_ALT = 0x0003  # MOD_CONTROL | MOD_ALT
WM_HOTKEY = 0x0312
HOTKEY_TRANSLATE = 1
HOTKEY_LAST = 2

_last_translation: list[Optional[str]] = [None]

LANG_LABEL = {
    "zh": "中文", "zh-TW": "繁體", "en": "English", "ja": "日本語", "ko": "한국어",
    "ru": "Русский", "fr": "Français", "de": "Deutsch", "es": "Español", "vi": "Tiếng Việt",
}
_target_lang = TARGET_LANG_DEFAULT


def _setup_hotkeys(hwnd: int) -> bool:
    user32 = ctypes.windll.user32
    ok1 = user32.RegisterHotKey(hwnd, HOTKEY_TRANSLATE, MOD_CTRL_ALT, ord("T"))
    ok2 = user32.RegisterHotKey(hwnd, HOTKEY_LAST, MOD_CTRL_ALT, ord("Y"))
    if not ok1:
        log("热键 Ctrl+Alt+T 注册失败（可能被占用）")
    if not ok2:
        log("热键 Ctrl+Alt+Y 注册失败（可能被占用）")
    return bool(ok1)


class TranslateWindow:
    """无边框置顶译文小窗。每次翻译复用同一个窗口。"""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.win: Optional[tk.Toplevel] = None
        self.text_widget: Optional[tk.Text] = None
        self.status_label: Optional[tk.Label] = None
        self._drag = (0, 0)
        self._last = ""

    # ── 构建 / 显示 ──
    def show(self, title: str, content: str, status: str = "") -> None:
        if self.win is None or not self.win.winfo_exists():
            self._build()
        assert self.win and self.text_widget and self.status_label

        self.win.title(title)
        self.text_widget.config(state="normal")
        self.text_widget.delete("1.0", "end")
        self.text_widget.insert("1.0", content)
        self.text_widget.config(state="disabled")
        self.status_label.config(text=status)
        self._last = content

        self._place_near_cursor()
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        self.win.focus_force()

    def _build(self) -> None:
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#1e1e20")

        # 标题栏（可拖动）
        bar = tk.Frame(win, bg="#2a2a2e", height=30)
        bar.pack(fill="x")
        bar.pack_propagate(False)

        title = tk.Label(bar, text="划译", bg="#2a2a2e", fg="#7aa2f7",
                         font=("Microsoft YaHei UI", 9, "bold"))
        title.pack(side="left", padx=10)
        self.title_label = title

        close = tk.Label(bar, text="✕", bg="#2a2a2e", fg="#c0c0c0",
                         font=("Microsoft YaHei UI", 10), cursor="hand2")
        close.pack(side="right", padx=10)
        close.bind("<Button-1>", lambda e: self.hide())

        copy = tk.Label(bar, text="复制", bg="#2a2a2e", fg="#c0c0c0",
                        font=("Microsoft YaHei UI", 8), cursor="hand2")
        copy.pack(side="right", padx=6)
        copy.bind("<Button-1>", lambda e: self._copy())

        for w in (bar, title):
            w.bind("<Button-1>", self._start_drag)
            w.bind("<B1-Motion>", self._on_drag)

        # 正文
        body = tk.Frame(win, bg="#1e1e20")
        body.pack(fill="both", expand=True, padx=1, pady=(0, 1))

        self.text_widget = tk.Text(
            body, wrap="word", bg="#1e1e20", fg="#e4e4e7",
            insertbackground="#e4e4e7", relief="flat", borderwidth=0,
            font=("Microsoft YaHei UI", 10), padx=12, pady=10,
            spacing1=2, spacing3=2, height=8, width=48,
        )
        scroll = tk.Scrollbar(body, command=self.text_widget.yview, width=8)
        self.text_widget.config(yscrollcommand=scroll.set)
        self.text_widget.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        # 状态栏
        self.status_label = tk.Label(
            win, text="", bg="#2a2a2e", fg="#8b8b93",
            font=("Microsoft YaHei UI", 8), anchor="w", padx=10,
        )
        self.status_label.pack(fill="x", ipady=3)

        win.bind("<Escape>", lambda e: self.hide())
        self.win = win

    def _place_near_cursor(self) -> None:
        assert self.win
        try:
            pt = ctypes.wintypes.POINT() if hasattr(ctypes, "wintypes") else None
            import ctypes.wintypes as wt

            pt = wt.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            cx, cy = pt.x, pt.y
        except Exception:
            cx, cy = 400, 300

        w, h = 520, 300
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = min(max(cx + 16, 0), sw - w - 10)
        y = min(max(cy + 20, 0), sh - h - 50)
        self.win.geometry(f"{w}x{h}+{x}+{y}")

    def _start_drag(self, e) -> None:
        self._drag = (e.x_root, e.y_root)

    def _on_drag(self, e) -> None:
        assert self.win
        dx = e.x_root - self._drag[0]
        dy = e.y_root - self._drag[1]
        self._drag = (e.x_root, e.y_root)
        x = self.win.winfo_x() + dx
        y = self.win.winfo_y() + dy
        self.win.geometry(f"+{x}+{y}")

    def _copy(self) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._last)
            self.status_label.config(text="已复制到剪贴板")
        except Exception:
            pass

    def hide(self) -> None:
        if self.win and self.win.winfo_exists():
            self.win.withdraw()


# ────────────────────────────────────────────────────────────────
# 主流程
# ────────────────────────────────────────────────────────────────
def do_translate(app: "App") -> None:
    # 保护：刚弹过热键时焦点可能还在划译窗口，先让出一个消息循环
    time.sleep(0.08)

    text, source = selmod.get_selection()
    if not text:
        active = selmod.get_active_window_title()
        app.win.show(
            "划译 · 没有选中内容",
            "没有检测到选中的文字。\n\n"
            "请检查：\n"
            "1. 先在目标程序里把文字选中（蓝色高亮）\n"
            "2. 保持那个窗口在前台，再按 Ctrl+Alt+T\n"
            "3. 如果还是不行，说明该程序不支持读取选区\n"
            "   （如某些游戏、看图软件），请改用截图 OCR\n\n"
            f"当前前台窗口：{active or '未知'}",
            "",
        )
        return

    preview = text if len(text) <= 80 else text[:80] + "…"
    app.win.show("划译 · 翻译中…", preview, f"来源：{source} · 正在调用模型")
    app.root.update()

    result, engine = translate(text, _target_lang, "auto")
    engine_label = {"llm": "本机大模型", "free": "免费接口", "cache": "缓存"}.get(engine, engine)

    if result:
        app.win.show(
            f"划译 · {LANG_LABEL.get(_target_lang, _target_lang)}",
            result,
            f"{engine_label} · 原文 {len(text)} 字符 · Esc 关闭",
        )
        _last_translation[0] = result
        _copy_to_clipboard(result)
    else:
        app.win.show("划译 · 失败", f"翻译失败。\n\n原文：\n{text}", "检查网络或模型配置")


def _copy_to_clipboard(text: str) -> None:
    """译文自动进剪贴板，随手就能粘贴。"""
    try:
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass


def do_show_last(app: "App") -> None:
    if _last_translation[0]:
        app.win.show("划译 · 上一条译文", _last_translation[0], "Esc 关闭")
    else:
        app.win.show("划译 · 无记录", "还没有翻译记录。", "")


class App:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.win = TranslateWindow(self.root)
        self.hwnd = self.root.winfo_id()
        _setup_hotkeys(self.hwnd)
        self._pump()

    def _pump(self) -> None:
        """轮询 WM_HOTKEY 消息（Tk 不暴露消息循环，用 PeekMessage 抓）。"""
        try:
            import ctypes.wintypes as wt

            msg = wt.MSG()
            while ctypes.windll.user32.PeekMessageW(ctypes.byref(msg), self.hwnd, WM_HOTKEY, WM_HOTKEY, 1):
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_TRANSLATE:
                        threading.Thread(target=do_translate, args=(self,), daemon=True).start()
                    elif msg.wParam == HOTKEY_LAST:
                        threading.Thread(target=do_show_last, args=(self,), daemon=True).start()
        except Exception as e:
            log(f"消息泵异常: {e}")
        self.root.after(80, self._pump)

    def run(self) -> None:
        log("划译 Global 已启动：Ctrl+Alt+T 翻译选区，Ctrl+Alt+Y 看上次译文")
        self.root.mainloop()


def main() -> None:
    if "--test" in sys.argv:
        print("=== 诊断 ===")
        cfg = read_llm_config()
        print("模型配置:", {k: ("***" if k == "api_key" else v) for k, v in (cfg or {}).items()})
        text, src = selmod.get_selection()
        print("选中文本:", src, repr((text or "")[:80]))
        if text:
            r, e = translate(text)
            print("翻译:", e, (r or "")[:120])
        return

    App().run()


if __name__ == "__main__":
    main()