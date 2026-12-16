# 划译 Global · 全系统翻译

**只要它开着，任何程序里选中文字，按 Ctrl+Alt+T 就能看到中文。**

不限于 Hermes——浏览器、PDF、Word、WPS、IDE、钉钉、微信、终端，全都能用。
也不限于"选中文字"——截图之后按同一个热键，OCR 出文字再翻译。

---

## 它和原版插件的区别

| | 插件版（Hermes 内） | **Global 版（本目录）** |
|---|---|---|
| 作用范围 | 只在 Hermes 窗口内 | **整个 Windows 桌面** |
| 触发方式 | 选中后点浮出的「译」按钮 | **Ctrl+Alt+T 全局热键** |
| 截图 OCR | ✗ | **✓**（截图后按热键） |
| 依赖 Hermes 界面 | 是 | **否**（只复用模型配置） |
| 常驻内存 | 无 | 约 30MB |

两个版本可以同时用，互不冲突。

---

## 快速开始

### 1. 确认依赖

脚本用 **Hermes 自带的 Python** 运行，不需要另装环境：

```
C:\Users\<你>\AppData\Local\hermes\installs\...\venv\Scripts\python.exe
```

已装好的依赖：`yaml` / `httpx` / `tkinter` / `pywin32` / `comtypes` / `uiautomation`

> 如果你的机器上没装 `comtypes` 和 `uiautomation`，见下方「安装依赖」。

### 2. 启动

双击 `启动.bat`，或在命令行：

```bash
pythonw.exe translate_daemon.py     # 无窗口常驻
python  translate_daemon.py --test  # 前台诊断
```

看到日志 `划译 Global 已启动` 就成功了。

### 3. 用

| 操作 | 效果 |
|---|---|
| 选中文字 → `Ctrl+Alt+T` | 翻译并弹窗，译文自动进剪贴板 |
| 截图 → `Ctrl+Alt+T` | OCR 识别图中文字再翻译 |
| `Ctrl+Alt+Y` | 再看一眼上一条译文 |
| `Esc` | 关掉译文窗口 |
| 拖标题栏 | 移动窗口 |

---

## 工作原理

```
                    ┌──────────────────────┐
   选中文字 ────────▶│  1. UI Automation    │  读控件的 TextPattern 选区
                    │     （零副作用）      │  记事本/Word/部分浏览器
                    └──────────┬───────────┘
                               │ 取不到
                    ┌──────────▼───────────┐
                    │  2. 剪贴板兜底       │  模拟 Ctrl+C → 读 → 还原原内容
                    │     （通用）         │  Chrome/PDF/WPS/终端
                    └──────────┬───────────┘
                               │ 还是没有
                    ┌──────────▼───────────┐
                    │  3. 截图 OCR         │  rapidocr 识别图中文字
                    └──────────┬───────────┘
                               ▼
                    ┌──────────────────────┐
                    │  翻译引擎            │
                    │  ① 本机大模型        │  读 Hermes 的 config.yaml
                    │  ② MyMemory 兜底     │  模型不可用时自动降级
                    └──────────────────────┘
```

### 三层抓取为什么要这样设计

**UI Automation 优先**：它不去动剪贴板，不会冲掉你正在复制的东西，也不会在目标程序里留下痕迹。但它要求程序实现 `TextPattern` 接口——记事本、Word 实现了，Chrome 对"选区"不支持（只能读全文，那没意义），所以需要第二层。

**剪贴板兜底**：模拟一次 `Ctrl+C`，读完立刻把你原来的剪贴板内容恢复回去。这是所有"划词翻译"软件的标准做法，通用性最强。唯一的副作用是极短时间内占用剪贴板，如果你在它执行时正好复制别的东西，理论上会冲突（概率极低）。

**OCR 最后**：前两层都拿不到文字（比如在看图、看扫描件、看视频字幕），就用截图 OCR。这条路径需要你在截图前先把内容框选下来（Win+Shift+S 或 QQ/微信截图都行）。

---

## 翻译质量

用的是你自己 Hermes 里配置的模型（默认 `qwen3.8-max`），不是那种词典式机翻：

- 技术术语按行业惯例（agent→智能体，prompt→提示词，token 保留）
- 代码、变量名、路径、命令、错误码原样保留不译
- 报错信息保留错误码 + 中文解释
- 结果缓存，重复选中同一段秒回

模型挂了自动降级 MyMemory，**不会给你弹"翻译失败"**。

### 定制术语表

编辑 `%LOCALAPPDATA%\hermes\select-translate-glossary.json`：

```json
{
  "BIM": "建筑信息模型",
  "speckle": "Speckle 平台",
  "robot": "机器人"
}
```

改完下次翻译即生效，不用重启。

---

## 安装依赖（仅在缺包时）

```bash
# 用 uv（Hermes 自带）
uv pip install --python "<venv里的python.exe>" comtypes uiautomation pyyaml pywin32

# 可选：截图 OCR
uv pip install --python "<venv里的python.exe>" rapidocr-onnxruntime
```

国内网络慢的话不用镜像会很痛苦，建议挂代理或直接把镜像装好的包复制进 `site-packages`。

---

## 故障排查

| 现象 | 原因 / 解决 |
|---|---|
| 按热键没反应 | 热键被别的软件占用。日志里会写 `注册失败`，换个热键或关掉冲突软件 |
| 提示"没有选中内容" | 焦点在划译窗口上。先点回目标程序，保持文字高亮，再按热键 |
| 抓到的是一整篇文档 | 该程序不支持读取"选区"，只支持读全文。已自动过滤，会走剪贴板兜底 |
| 翻译慢 | 大模型首字延迟正常 2-5 秒。第二次同样的内容走缓存秒回 |
| 想看日志 | `%LOCALAPPDATA%\hermes\translate-daemon.log` |
| 完全没反应 | 先跑 `python translate_daemon.py --test` 看诊断输出 |

---

## 开机自启（可选）

把 `启动.bat` 的快捷方式放进：

```
%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
```

---

## 文件说明

| 文件 | 作用 |
|---|---|
| `translate_daemon.py` | 主程序：热键、译文窗口、翻译编排 |
| `selection.py` | 抓取层：UIA / 剪贴板 / OCR 三路 |
| `启动.bat` | 双击启动 |

---

## 已知限制

- 只支持 Windows（依赖 Win32 API、UI Automation）
- 某些游戏、全屏应用、虚拟机窗口抓不到选区
- OCR 需要额外装 `rapidocr-onnxruntime`（约 100MB，含模型）
- 不处理竖排文字和手写体
- 热键是全局的，玩游戏时可能误触

---

## License

MIT