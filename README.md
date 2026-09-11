# 划译 · SelectTranslate

选中任意文字 → 浮出一个「**译**」圆按钮 → 点击弹出中文译文卡片。
为 Hermes 桌面端而生的划词翻译插件——看不懂英文思考内容、报错日志、社区文档时，选中即译。

Select any text in the Hermes desktop app → a floating「译」(Translate) button appears → click it to get a Chinese translation card. Built for reading English thinking traces, error logs and docs without leaving the chat.

## 功能 Features

- 🔘 **选中即浮按钮**：聊天消息、思考内容、日志、任何可选文字，松手即出现「译」按钮
- 🀄 **在线翻译成中文**：有道公开接口，自动分句切块，长文带进度显示
- 📋 **一键复制译文**；已是中文的内容自动跳过
- 🤖 **「问 Hermes」兜底**：接口失败时把原文填入输入框，交给助手翻译（配合 `si-kao-fan-yi` 类技能效果更佳）
- 🎨 **原生外观**：全部使用应用主题变量，深浅色主题自适应，无硬编码颜色
- 🔛 **状态栏开关**：「右键翻译·开/关」芯片随时启停，状态持久化
- 🖱️ 右键菜单增强（在 DOM 可拦截的区域提供「翻译成中文/复制」菜单）

## 安装 Install

**方式一：一键安装链接（推荐）**

在已安装 Hermes 桌面端的机器上打开本 README 所在页面，点击：

<a href="hermes://plugin/install?repo=GITHUB_OWNER/select-translate&enable=1">Install in Hermes</a>

> 把 `GITHUB_OWNER` 换成实际的仓库所有者用户名。

**方式二：手动安装**

把 `plugin.js` 放入：

```
Windows:  %LOCALAPPDATA%\hermes\desktop-plugins\select-translate\plugin.js
macOS/Linux:  ~/.hermes/desktop-plugins/select-translate/plugin.js
```

文件夹名必须等于插件 id（`select-translate`）。保存后应用几秒内自动加载；若未生效，`Ctrl/Cmd+K` → **Reload desktop plugins**。

## 使用 Usage

1. 用鼠标选中一段英文（≥2 个字符）
2. 选区上方浮出圆形「译」按钮，点击
3. 译文卡片弹出；长文分段翻译并显示进度
4. 「复制译文」一键复制；失败时点「问 Hermes」让助手翻译

关闭：点状态栏右下角「右键翻译·开」芯片。

## 已知限制 Known limitations

- 聊天消息区的右键菜单由 Electron 原生层弹出，DOM 插件无法拦截——所以主交互是**浮动按钮**而非右键菜单；右键菜单仅在可拦截区域生效
- 在线翻译接口单次约 1000 字符上限，插件自动分句切块绕过；接口不可用时用「问 Hermes」兜底
- 翻译质量取决于有道公开接口；专业术语建议用「问 Hermes」由大模型翻译

## 技术实现 Notes

- 纯 ESM 单文件插件，无构建步骤；仅导入 `@hermes/plugin-sdk` 与 `react/jsx-runtime`
- 不导入 `react`（部分应用版本会因 `useState is not defined` 崩溃渲染器），开关芯片用 DOM 直接更新
- 浮层全部走 `document.body` + `position:fixed`，不依赖 React 挂载点
- 热重载保护：`globalThis.__selTranslateCleanup` 清理上一实例的事件监听

## License

MIT
