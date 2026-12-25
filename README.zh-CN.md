<h1 align="center"><img src="ui/public/icon-mark.png" alt="" width="48" align="absmiddle"> Deban</h1>

[English](README.md) | 简体中文 | [日本語](README.ja.md)

[官方网站](https://deban.app/) · [桌面版最新版本](https://github.com/debanian/Deban/releases/latest) · [更新日志](CHANGELOG.md)

Deban 可作为桌面应用或在浏览器中运行，在电脑本地转写会议音频。你可以保存录音、编辑字幕和搜索历史会议。配置 AI 连接后，还可以使用翻译、建议回答和会议总结。

![Deban 会议进行中示例](assets/screenshot-zh.png)

## 功能

- **实时转写与录音** — 桌面版采集系统音频，Web 版采集浏览器标签页共享的音频，可选加入麦克风，在本地转写日语、中文或英语。会议中查看字幕，并可保存录音。
- **说话人管理** — 开启后使用本地声纹识别说话人，通过麦克风通道识别自己的发言，管理参会人员并修正说话人归属。
- **会议辅助** — 配置 AI 服务后，可以翻译发言、提示可能需要回应的时机、生成不同态度的建议回答，以及整理话题摘要、决定和行动事项。
- **母语解释** — 界面语言和会议语言不同时，用自己的语言看到对方在问什么、建议回答是什么意思以及会议总结，日语回答带假名标注。
- **会议上下文** — 添加会议简介、个人资料、术语表和参考文件，为每场会议选择资料及优先级，也可以沿用上一次会议的上下文。
- **实时话题总结** — 配置 AI 服务后，可在会议中查看全部已保存的话题总结，重新连接后也会恢复显示。
- **会议历史** — 搜索和回顾会议，编辑或拆分字幕、添加备忘、播放录音，并将字幕导出为 Markdown 或 SRT。
- **本地数据与备份** — 会议数据保存在本机，支持管理已删除的项目，以及导入和导出 `.deban` 归档。备份时可选择是否包含声纹。
- **语言和 AI 设置** — 界面支持简体中文、繁体中文、日语和英语。可以连接自己的 AI 服务，并配置模型与密钥。

## 下载和安装

### macOS 桌面版

[下载 Deban（Apple Silicon，macOS 15 或更高版本）](https://github.com/debanian/Deban/releases/latest)。还没有在 macOS 27 上测试。打开 DMG，将 Deban 拖入“应用程序”。应用已包含本地后端，无需终端，也不需要安装 Python 或 Node.js。按提示在“录屏与系统录音”中允许 Deban；要把自己的发言也记下来的话，还需要允许麦克风；首次启动会下载语音模型。 关闭窗口后 Deban 会继续运行。点击 Dock 图标可重新打开窗口，按 Command–Q 可退出。

### Windows 桌面版

[下载 Deban Windows x64 安装包](https://github.com/debanian/Deban/releases/latest)。运行安装程序后打开 Deban，应用已包含本地后端。安装包未签名。如果电脑上没有 Microsoft Edge WebView2 运行时，安装程序会从微软下载。请按提示允许麦克风访问，首次启动会下载语音模型。

### 从源码运行 Web 版

需要 Python 3.12、uv、Node.js 22、npm 和较新版本的 Chrome 或 Edge。在项目目录中运行：

```sh
uv sync --frozen
npm --prefix ui ci
npm --prefix ui run build
uv run --frozen python main.py
```

打开终端里打印的链接（形如 `http://127.0.0.1:8765/open?code=…`）。首次启动会从 Hugging Face 下载本地语音模型，说话人模型在你开启说话人识别后才下载，模型共约需 600 MB，依赖和录音需要额外空间。服务只监听本机回环地址。

**谁能使用。** 每次启动都会生成新的访问令牌，不带令牌的请求一律拒绝，所以这台电脑上的其他程序和其他账户无法通过它读取或修改你的会议。打印出来的链接让一个浏览器获得访问权，只能用一次；需要新的链接在终端按回车。没有终端时，链接写进数据目录的 `open-link.txt`（只有你本人能读）。重启之后请打开新链接。没有关闭这项校验的选项。它防不了在你自己账户下、没有沙盒限制的程序：那样的程序本来就能直接读数据目录。

## 卸载

删除应用不会删除会议数据。会议和录音、资料、声纹、模型、设置、AI 密钥一起保存在[数据目录](#数据和迁移)里。删除这个目录之前，先导出想保留的内容。

**macOS**

1. 按 Command–Q 退出 Deban。
2. 从“应用程序”里删除 Deban。
3. 要删除数据，在访达里选“前往”→“前往文件夹”，输入 `~/.local/share/deban`，把这个文件夹移到废纸篓。旁边如果还有 `deban-oss`，一起删掉。
4. macOS 还会在 `~/Library` 里为应用保留一些小文件：`Application Support/Deban-Desktop`、`WebKit/app.deban.desktop`、`Caches/app.deban.desktop`、`HTTPStorages/app.deban.desktop`，以及（如果有）`Preferences/app.deban.desktop.plist`。想清干净就一并删除。系统设置的“隐私与安全性”列表里可能仍会显示 Deban。

**Windows**（以下步骤按代码写成，没有在 Windows 电脑上验证过）

1. 右键通知区域里的 Deban 图标，选 **Quit Deban**。
2. 打开“设置”→“应用”→“安装的应用”，找到 Deban 并卸载。卸载程序里的“删除应用程序数据”勾选框不会删除会议数据。
3. 要删除数据，删掉 `%USERPROFILE%\.local\share\deban`。
4. `%LOCALAPPDATA%\Deban` 和 `%LOCALAPPDATA%\ai.deban.desktop` 里可能留有日志和窗口数据，把这两个文件夹也删掉。

## 桌面版构建

Deban 也可以在独立桌面窗口中运行。在 Apple Silicon、macOS 15 或更高版本上，安装 Xcode 命令行工具、uv 和 Node.js 22，然后运行 `./scripts/build-macos.sh`，应用生成在 `dist/Deban.app`。

在 64 位 Windows 上，安装 uv、Node.js 22、Rust 和 Tauri CLI 2，在 PowerShell 中运行 `./scripts/build-windows.ps1`，安装包生成在 `src-tauri/target/release/bundle/`。桌面版采集系统声音，包括其他应用的声音，也可以选择录制麦克风；请按提示授予系统权限。首次启动会下载语音模型。Windows 构建未签名；macOS 构建优先使用可用的 Developer ID 证书（可通过 `DEBAN_MAC_SIGN_ID` 指定），否则使用临时签名，且未进行公证。临时签名的应用重新构建后可能需要再次授权。

桌面安装包中的 Deban 后端以 Python 字节码提供，不包含其 `.py` 源文件；第三方运行时文件会保留。构建不会删除源码仓库中的文件。桌面构建工作流也会上传 macOS 应用和 Windows 安装包。

用于 GitHub Release 的 macOS 安装包需要 Developer ID 证书和可用的 Apple 公证凭据。先运行 `./scripts/build-macos.sh`，再运行 `./scripts/package-macos-release.sh`；后者生成经过签名、公证及验证的 `dist/Deban-<版本>-macos-arm64.dmg` 和 SHA-256 文件。默认使用钥匙串公证配置 `deban`，可用 `DEBAN_NOTARY_PROFILE` 覆盖。普通桌面构建工作流产物没有经过公证。

每次发布按 [RELEASING.md](RELEASING.md) 操作，第一步是完整下载并校验全部模型。

## 录制会议

Web 版操作步骤：

1. 在浏览器的另一个标签页打开会议。
2. 在 Deban 中选择会议语言，并选择是否使用麦克风和保存录音。新安装默认不保存录音。
3. 开始会议，确认所有参会者同意被录音和转写，在浏览器的共享对话框中选择会议标签页并启用**共享标签页音频**。录制期间保持 Deban 页面打开。Deban 处理共享内容中的音轨。
4. 结束会议后，在**历史**中查看、编辑或导出转写。

Web 版通过浏览器共享标签页采集音频；桌面版可以采集其他应用的系统音频。

## 连接 AI

打开**设置 → AI 连接**，选择 OpenAI、Anthropic、Google Gemini、Grok、Kimi、DeepSeek、OpenRouter、OpenCode Zen 或兼容 OpenAI API 的服务。输入模型 ID 和 API Key，测试连接后保存。使用兼容 OpenAI API 的服务时，还需输入 API Base URL，本地服务的示例为 `http://127.0.0.1:11434/v1`。远程地址使用 HTTPS。

Key 以明文保存在数据目录的 `ai-connection.json` 里。在 macOS 上只有你的账户能读这个文件；在 Windows 上它沿用你的用户文件夹的权限，所以这台电脑的管理员也能读。它不存放在钥匙串或 Windows 凭据管理器里，`.deban` 归档也不包含它。

第一次向本机以外的服务商发送内容之前，Deban 会说明发给谁、发什么；你读过之前不会发送任何内容。测试或保存连接时会发送一条简短的固定提示，已保存连接时每次启动也会用同样的方式检查连接：请求用你的密钥发送，不含任何会议内容。启动时还可能为未正常结束的会议补做总结，以及扩展新增专长的关键词。

启用 AI 功能时，会按需向所选服务商发送以下内容：

- 转写文字（含说话人名字）
- 会议简介、术语表和个人资料
- 你为该场会议选择的资料的片段，以及这些资料的文件名或标题（不发送其他资料）
- 沿用上一场会议时：它的总结、决定、待办和你的笔记
- 你在以往会议中说过的话和作出的承诺（附带这些会议的标题和日期）
- 你针对会议提出的问题

录音和转写过程保留在本机。未配置 AI 时仍可录音、转写和查看历史。

## 对外连接

Deban 本身会发起这些连接：

| 连接到 | 什么时候 | 怎样避免 |
| --- | --- | --- |
| `huggingface.co`，大文件会跳转到 `us.aws.cdn.hf.co`（不同地区的下载服务器可能不同） | 首次启动下载语音识别模型。说话人模型在你同意开启说话人识别后才下载。已经下好且完整的文件不会重新下载。 | 每个模型需要下载一次，之后录音和转写可以离线使用。 |
| 你选择的 AI 服务：`api.openai.com`、`api.anthropic.com`、`generativelanguage.googleapis.com`、`api.x.ai`、`api.moonshot.ai`、`api.moonshot.cn`、`api.deepseek.com`、`openrouter.ai`、`opencode.ai`，或你填写的地址 | 只在保存或测试过 AI 连接时：测试或保存时、每次启动时、使用 AI 功能时 | 不设置，或在**设置 → AI 连接**里点**清除连接** |
| 微软（仅 Windows） | 电脑上没有 WebView2 运行时的话，安装程序会下载 | 事先装好运行时 |

设置里的官网和 GitHub 链接只在点击时打开。Deban 没有使用情况分析、崩溃上报，也没有自动检查更新。Windows 上的 WebView2 运行时是微软的组件，它的更新和隐私设置另行管理。

**代理：** 下载模型时走系统代理和 `HTTPS_PROXY`。AI 请求不走代理：直接连接，也不跟随跳转。只允许经代理上网的网络里，AI 功能无法使用。

## 数据和迁移

默认数据目录为 `~/.local/share/deban`。设置了 `$XDG_DATA_HOME` 时，使用 `$XDG_DATA_HOME/deban`。Windows 上默认是 `C:\Users\<你的用户名>\.local\share\deban`。macOS 上这是隐藏目录，在访达里用“前往”→“前往文件夹”粘贴路径打开。正在使用的路径显示在**设置 → 数据与备份**里。也可以设置 `MC_DATA_DIR` 指定其他目录。后端日志文件名为 `app.log`，只记录编号、数量和耗时，不记录会议内容。

删除的会议、资料和人员会进入“最近删除”，除非提前清除，否则保留 30 天。在那里清除会议或资料时，接续会议沿用的内容、提醒里引用的片段和存进资料库的会议简介会一起清除。AI 在其他会议的总结和提醒里转述过的内容，以及会议记录里已经写下的姓名会保留，别的会议也在用的会议简介同样保留。Deban 还会在 `backups/` 中自动保存数据库副本：最近 10 份，另外每次数据库结构升级前都会留一份。删除的文字和声纹可能留在这些副本中。在**设置 → 数据与备份**中可以查看它们占用的空间，并一键全部删除。升级前的副本在你于该处确认清理之前不会被删除；确认之后只保留最新两份。导出的归档也会在 `exports/` 中保留一份。

从旧版 Deban 迁移时，先在旧版下载 `.deban` 归档，再通过**设置 → 数据与备份**导入。导入会按会议去重。归档不包含 API Key 和 AI 连接设置。

参见[更新日志](CHANGELOG.md)和[第三方声明](THIRD_PARTY_NOTICES.md)。

## 许可证

Deban 使用 [MIT 许可证](LICENSE)。
