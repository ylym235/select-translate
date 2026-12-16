"""
划译 Global · 核心能力层
=========================

三件事：
  1. 抓当前系统焦点控件的「选中文本」（UI Automation，不碰剪贴板，零侵入）
  2. 抓不到时降级：模拟 Ctrl+C → 读剪贴板 → 还原原剪贴板内容
  3. 截图区域的 OCR 文字识别（可选，需 rapidocr）

只被 translate_daemon.py 调用，不单独运行。
"""

from __future__ import annotations

import io
import time
from typing import Optional

try:
    import uiautomation as auto
except ImportError:  # 允许在没装 uiautomation 的环境下 import 本模块做单测
    auto = None


# ────────────────────────────────────────────────────────────────
# 1. UI Automation 读选中文本
# ────────────────────────────────────────────────────────────────
_TEXT_PATTERN_ID = "TextPatternIdentifiers.TextPattern"

# 能提供 TextPattern 的控件类型（多打几个，宁滥勿缺）
_CANDIDATE_TYPES = (
    "EditControl",
    "DocumentControl",
    "TextControl",
    "PaneControl",
    "GroupControl",
    "CustomControl",
)


def get_selected_text_via_uia(timeout: float = 0.6) -> Optional[str]:
    """
    用 UI Automation 读系统焦点的选中文本。

    返回 None 表示「这个控件不支持」或「没有选中内容」，调用方应走剪贴板降级。
    返回字符串（可能为空串）表示控件支持 TextPattern。
    """
    if auto is None:
        return None

    try:
        ctrl = auto.GetFocusedControl()
    except Exception:
        return None
    if ctrl is None:
        return None

    # 焦点可能在子控件上，向上追溯几层找支持 TextPattern 的
    node = ctrl
    for _ in range(5):
        if node is None:
            break
        try:
            pattern = node.GetPattern(auto.PatternId.TextPattern)
        except Exception:
            pattern = None

        if pattern is not None:
            try:
                # 优先直接读「当前选中」
                text = _read_selection(pattern, timeout)
                if text:
                    return text
            except Exception:
                pass
        try:
            node = node.GetParentControl()
        except Exception:
            break
    return None


def _read_selection(pattern, timeout: float) -> Optional[str]:
    """从 TextPattern 里取所有选中片段，拼起来。"""
    try:
        ranges = pattern.GetSelection()
    except Exception:
        return None
    if not ranges:
        return None

    parts = []
    deadline = time.time() + timeout
    for r in ranges:
        if time.time() > deadline:
            break
        try:
            t = r.GetText(-1)
        except Exception:
            continue
        if t:
            parts.append(t)
    joined = "".join(parts).strip()
    return joined or None


# ────────────────────────────────────────────────────────────────
# 2. 剪贴板降级（Ctrl+C + 还原）
# ────────────────────────────────────────────────────────────────
def get_selected_text_via_clipboard(restore: bool = True) -> Optional[str]:
    """
    模拟 Ctrl+C 抓选中文字，然后还原剪贴板原内容。

    这是「应用不支持 UIA」时的通用兜底，对浏览器、PDF 阅读器、WPS 等有效。
    副作用：会短暂占用剪贴板，且需要目标窗口处于前台。
    """
    try:
        import win32clipboard
        import win32con
        import ctypes
    except ImportError:
        return None

    # 备份原剪贴板
    backup = None
    if restore:
        try:
            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                    backup = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            backup = None

    # 清空 → 发 Ctrl+C
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass

    _send_ctrl_c()

    # 等剪贴板被目标程序写入（最多 400ms）
    got = None
    deadline = time.time() + 0.4
    while time.time() < deadline:
        try:
            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                    got = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            pass
        if got:
            break
        time.sleep(0.03)

    # 还原原剪贴板
    if restore and backup is not None:
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, backup)
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            pass

    got = (got or "").strip()
    return got or None


def _send_ctrl_c() -> None:
    """向当前前台窗口发送 Ctrl+C（不抢焦点，只是发键）。"""
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return

    VK_CONTROL = 0x11
    VK_C = 0x43
    KEYEVENTF_KEYUP = 0x0002

    user32 = ctypes.windll.user32
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_C, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_C, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


# ────────────────────────────────────────────────────────────────
# 3. 统一入口
# ────────────────────────────────────────────────────────────────
def get_selection() -> tuple[Optional[str], str]:
    """
    拿当前选中文本；若选区为空则尝试把剪贴板里的图片 OCR 出来。

    策略：
      UIA 优先（不碰剪贴板，零副作用）
      → 剪贴板取选区（支持浏览器/PDF/WPS 等不暴露 TextPattern 选区的程序）
      → 若都没有，检测剪贴板里是否有截图，有则 OCR

    返回 (text, source)，source = 'uia' | 'clipboard' | 'ocr' | 'none'
    """
    t = get_selected_text_via_uia()
    if t:
        return t, "uia"

    t = get_selected_text_via_clipboard()
    if t:
        return t, "clipboard"

    # 截图翻译：剪贴板里没有文字，但有图片
    t = ocr_from_clipboard()
    if t:
        return t, "ocr"

    return None, "none"


def ocr_from_clipboard() -> Optional[str]:
    """剪贴板里是截图时，OCR 出文字。"""
    try:
        from PIL import ImageGrab
    except ImportError:
        return None

    img = None
    try:
        img = ImageGrab.grabclipboard()
    except Exception:
        return None

    # grabclipboard 可能返回文件路径列表
    if isinstance(img, list):
        for p in img:
            if str(p).lower().endswith((".png", ".jpg", ".jpeg", ".bmp")):
                try:
                    from PIL import Image

                    img = Image.open(p)
                    break
                except Exception:
                    img = None
        else:
            return None

    if img is None:
        return None

    try:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return ocr_image_bytes(buf.getvalue())
    except Exception:
        return None


def get_active_window_title() -> str:
    """当前前台窗口标题，用于诊断「是不是焦点跑到了划译自己身上」。"""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return ""


# ────────────────────────────────────────────────────────────────
# 4. 截图 OCR（可选能力，缺依赖时优雅降级）
# ────────────────────────────────────────────────────────────────
def ocr_image_bytes(img_bytes: bytes) -> Optional[str]:
    """
    对 PNG 字节做 OCR。需要 rapidocr_onnxruntime（或 paddleocr）。

    没装依赖时返回 None，由上层提示「OCR 需要安装 xxx」。
    """
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        return _ocr_via_paddle(img_bytes)

    try:
        from PIL import Image

        img = Image.open(io.BytesIO(img_bytes))
        import numpy as np

        engine = _get_rapid_engine()
        result, _ = engine(np.array(img))
        if not result:
            return None
        lines = [r[1] for r in result if r and len(r) > 1]
        return "\n".join(lines).strip() or None
    except Exception:
        return None


_RAPID = None


def _get_rapid_engine():
    global _RAPID
    if _RAPID is None:
        from rapidocr_onnxruntime import RapidOCR

        _RAPID = RapidOCR()
    return _RAPID


def _ocr_via_paddle(img_bytes: bytes) -> Optional[str]:
    try:
        from paddleocr import PaddleOCR
    except ImportError:
        return None
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(img_bytes))
        engine = _get_paddle_engine()
        res = engine.ocr(io.BytesIO_to_bytes if False else img)
        return " ".join(x[1][0] for x in (res or []) if x and len(x) > 1).strip() or None
    except Exception:
        return None


_PADDLE = None


def _get_paddle_engine():
    global _PADDLE
    if _PADDLE is None:
        from paddleocr import PaddleOCR

        _PADDLE = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
    return _PADDLE