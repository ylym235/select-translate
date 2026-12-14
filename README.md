# 划译 · SelectTranslate v2

选中任意文字 → 浮出「**译**」圆按钮 → 点击即得译文。
为 Hermes 桌面端而生的划词翻译插件——看不懂英文思考内容、报错日志、社区文档时，选中即译。

**v2 重写说明**：旧版依赖的有道公开接口 `aidemo.youdao.com` 已下线（返回 `401 not login`），翻译功能整体失效。
v2 换成 **本机大模型为主 + 免费接口兜底** 的双引擎架构，并补齐静默翻译、快捷键、译文编辑与追问。

Select any text in the Hermes desktop app → a floating「译」(Translate) button appears → click it to get a translation card.
v2 replaces the dead Youdao endpoint with a dual-engine design: your local LLM first, a free public API as fallback.

## 功能 Features

| 功能 | 说明 |
|---|---|
| 🔘 **选中即浮按钮** | 聊天消息、思考内容、日志、任何可选文字，松手即出「译」按钮 |
| 🤫 **静默模式** | `Ctrl+Shift+Y` 切换：选中即译，结果收在右下角小浮条，不挡视线，点开看全文 |
| ⌨️ **快捷键** | `Ctrl+Shift+T` 直接翻译当前选区，`Ctrl+Shift+Y` 切换静默/标准模式 |
| 🧠 **本机大模型翻译** | 走 Hermes 已配置的模型（默认 `qwen3.8-max`），术语准、能处理代码注释与报错语境 |
| 🛟 **免费接口兜底** | 模型不可用/超时/限流时自动降级 MyMemory，绝不返回「翻译失败」 |
| ✍️ **译文可编辑** | 一键解锁编辑，人工润色后复制；可随时对照原文 |
| 💬 **追问** | 在已有译文基础上继续问「这段什么意思」「译得口语一点」，由大模型回答 |
| 🌐 **10 种目标语言** | 中文/繁體/English/日本語/한국어/Русский/Français/Deutsch/Español/Tiếng Việt，卡片内与状态栏均可切换 |
| 📖 **术语表** | 自定义 `agent → 智能体` 之类映射，保证同一术语译法一致 |
| ⚡ **结果缓存** | 重复选中同一段文字直接秒回，不重复烧 token |
| 🎨 **原生外观** | 全部使用应用主题变量，深浅色自适应，无硬编码颜色 |
| 🔛 **状态栏双芯片** | 「划译·开/静默/关」+ 目标语言，点击即切，状态持久化 |

## 安装 Install

需要 **Hermes 桌面端**（后端依赖 Python 侧的 `plugin_api.py`）。

**方式一：手动安装（当前推荐，两个目录都要放）**

```
# 1) 前端插件
#    Windows:     %LOCALAPPDATA%\hermes\desktop-plugins\selection-translate\plugin.js
#    macOS/Linux: ~/.hermes/desktop-plugins/selection-translate/plugin.js

# 2) 后端服务（本仓库 backend/ 目录下两个文件）
#    Windows:     %LOCALAPPDATA%\hermes\plugins\select-translate\dashboard\
#    macOS/Linux: ~/.hermes/plugins/select-translate/dashboard/
#    放入 manifest.json 与 plugin_api.py
```

放好后 **重启 Hermes 桌面端**（后端在启动时扫描挂载）。

**验证后端已挂载**：

```bash
curl http://127.0.0.1:<port>/api/plugins/select-translate/health
# 期望: {"ok":true,"llm":{"configured":true,"model":"qwen3.8-max"},"cache":0}
```

**方式二：一键安装链接**

<a href="hermes://plugin/install?repo=ylym235/select-translate&enable=1">Install in Hermes</a>

> 注意：一键安装只拉前端 `plugin.js`，后端 `plugin_api.py` 仍需按方式一手动放到 `~/.hermes/plugins/select-translate/dashboard/`，否则会退化为「前端直连 MyMemory」的低质量兜底。

## 使用 Usage

**标准模式**（默认）

1. 选中一段英文（≥2 字符）
2. 选区上方浮出圆形「译」按钮，点击
3. 译文卡片弹出，底部可「复制译文 / 编辑 / 追问 / 重译 / 看原文」

**静默模式**（`Ctrl+Shift+Y`）

1. 选中文字即自动翻译，结果出现在屏幕右下角浮条
2. 点击浮条展开完整卡片

**追问示例**

- `这段是什么意思？`
- `译得口语一点`
- `把里面的变量名也解释一下`

**术语表**

编辑 `~/.hermes/select-translate-glossary.json`：

```json
{
  "agent": "智能体",
  "prompt": "提示词",
  "reasoning": "推理",
  "token": "token"
}
```

保存后插件下次加载即生效；翻译时这些词会按给定译法强制对齐。

## 架构 Architecture

```
┌─────────────────────────────────────────┐
│  plugin.js（渲染进程，无密钥）           │
│  选中 → 浮按钮/静默条 → 译文卡片        │
└──────────────┬──────────────────────────┘
               │ POST /api/plugins/select-translate/translate
┌──────────────▼──────────────────────────┐
│  plugin_api.py（Hermes 进程内 FastAPI）  │
│  ① 本机大模型  config.yaml + .env        │
│  ② MyMemory    公开接口，无需 key        │
│     （模型失败自动降级，结果 LRU 缓存）   │
└─────────────────────────────────────────┘
               │ 后端整体不可用
┌──────────────▼──────────────────────────┐
│  plugin.js 内直连 MyMemory（最后兜底）   │
└─────────────────────────────────────────┘
```

**为什么密钥传不到前端**：LLM API key 只存在于 Python 侧（从 `config.yaml` 的 `custom_providers[*].key_env` + `.env` 解析），渲染进程完全接触不到。

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/translate` | `{text, target, style, glossary, engine}` → `{ok, translation, engine, chars}` |
| `GET` | `/health` | 检查模型是否配置、缓存条数 |
| `GET` | `/glossary` | 读术语表 |
| `POST` | `/glossary` | 写术语表 |

`engine` 可选 `auto`（默认，模型→免费）、`llm`（只走模型）、`free`（只走免费接口）。

## 已知限制 Known limitations

- **聊天消息区的原生右键菜单**由 Electron 层弹出，DOM 插件无法拦截——所以主交互是浮动按钮而非右键菜单
- MyMemory 免费接口有日配额，重度使用会触发限流；这时请确保本机大模型可用（`/health` 里 `llm.configured` 为 `true`）
- 免费接口单次约 500 字符上限，后端自动按句切块绕过
- **后端必须重启桌面端才挂载**：改完 `plugin_api.py` 需重启 Hermes，改前端 `plugin.js` 只需 `Ctrl/Cmd+K` → Reload desktop plugins
- 插件目录名固定为前端 `selection-translate`、后端 `select-translate`（历史原因，接口前缀以后端名为准）

## 技术实现 Notes

- 纯 ESM 单文件前端插件，无构建步骤；仅导入 `@hermes/plugin-sdk` 与 `react/jsx-runtime`
- 不导入 `react`（部分应用版本会因 `useState is not defined` 崩溃渲染器），开关芯片用 DOM 直接更新
- 浮层全部走 `document.body` + `position:fixed`，不依赖 React 挂载点
- 热重载保护：`globalThis.__selTranslateCleanup` 清理上一实例的事件监听
- 后端 `plugin_api.py` 是同步 FastAPI router，`httpx` 超时 45s/连接 8s，失败立即降级
- 推理模型（如 `qwen3.8-max`）会返回 `reasoning_content`，后端只取 `choices[0].message.content`
- MyMemory 的 `de` 参数会被做邮箱格式校验，乱填返回 `INVALID EMAIL PROVIDED`，故默认不传

## License

MIT