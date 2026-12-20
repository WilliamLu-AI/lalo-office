# Lalo Office

简体中文 · [English](README.en.md)

全双工咆哮式编程Agent。坐在办公桌前，召见你的 AI 员工。给每位员工选一个形象，绑定一个编程 Agent，听取进度汇报，再决定下一步。

已经支持 **Codex、Claude Code 和 Antigravity**。

**办公室角色** · DeepSeek、Gemini、Claude

![DeepSeek、Gemini、Claude](docs/screenshots/cast-zh.gif)

## 主题原画

![午夜蓝 · 盛唐朝堂 · 宋韵水墨 · 阴山雪营](docs/screenshots/themes.gif)

午夜蓝 · 盛唐朝堂 · 宋韵水墨 · 阴山雪营<br>
<sub>概念原画，暂未开放场景切换。</sub>

## 启动游戏

准备好 **Node.js 22.12 或更高版本**（含 npm）和 **uv**。把源码解压到可写目录，打开包含 `package.json` 的文件夹。首次运行需要联网，启动脚本会安装 Python 3.13、项目依赖和 Electron。无需另装 Lalo 或手动启动后台。

| 系统 | 启动方法 | 验证情况 |
| --- | --- | --- |
| Windows | 双击 [start.cmd](start.cmd)，或在 PowerShell 运行 `.\start.cmd` | 已在 Windows 启动游戏并验证投屏 |
| macOS | 在源码目录运行 `sh start.sh` | 提供[启动脚本](start.sh)，尚未实机验证 |

如果启动失败，或更新源码后依赖有变化，打开终端，在源码根目录逐行运行。第一条报错通常能指出缺少的工具或下载失败的依赖。

```sh
node --version
npm --version
uv --version
uv sync --locked --python 3.13
npm ci
npm start
```

默认跟随系统语言。可在启动前设置环境变量 `LALO_GAME_LANG`，可选 `zh`、`en`、`ja`、`ko`、`es`、`fr`。例如，在 Windows PowerShell 中运行 `$env:LALO_GAME_LANG = "zh"`，再运行 `.\start.cmd`。

第一次体验无需 API 密钥。可以先点 **摸摸鱼** 打开五子棋，按 Esc 收起棋盘。

## 让第一位员工接手真实工作

示例中，**DeepSeek** 是员工形象，**Codex** 是绑定的编程 Agent。选择 Demo 项目文件夹，以「只读审查」权限新建对话，保存后就能召见 DeepSeek。

![为 DeepSeek 绑定 Codex 项目并召见员工](docs/screenshots/bind-zh.gif)

1. 先在本机安装并登录 Codex、Claude Code 或 Antigravity，确认工具本身能在目标项目中工作。
2. 在空团队里点 **召见员工**。已有员工时，从 **我的团队 → 管理** 进入。选一个形象，填写员工名字。
3. 在 **工作对话** 中选 **查找电脑上的其他对话**，按开发工具和项目筛选。要单独开一个任务，可选 **在项目文件夹中新建对话**。Antigravity 自动执行需要本机有可用的 `agy` 命令。
4. 核对项目目录、对话和权限，点 **保存**。首次试用建议选择 **只读审查**（如可选）。**自主放行** 会跳过常规审批，更改已绑定对话的权限也会影响原工作对话。
5. 从团队列表召见该员工，在 **工作台** 写下任务，核对后再点 **确认派发**。可以先试试下面这条任务。

   > 请阅读项目的 README，列出启动步骤和可能缺失的依赖。不要修改文件。

任务可能调用外部服务、读写项目文件或产生费用，具体取决于工具和权限。派发超时后，先检查原对话是否已收到任务，再决定是否重发。

## 可选设置：实时语音与自动备稿

**先检查已有的环境变量。** 游戏继承启动终端的环境，同名环境变量优先于配置文件。如果电脑上已有其他服务商的 `OPENAI_API_KEY`，请在启动前确认地址和模型，或在本次启动环境中移除该密钥。只在配置文件中留空无法覆盖它。

| 功能 | 如何启用 | 哪些数据会离开本机 |
| --- | --- | --- |
| 实时对话 | 配置百炼的 `DASHSCOPE_API_KEY`，点 **开始对话** 并允许使用麦克风 | 麦克风音频、对话上下文和相关查询摘要会发给百炼。可结束对话或退出游戏 |
| 模型备稿 | 配置下方三项文本模型参数 | 主题和相关工作材料可能发给指定的模型服务，包括员工汇报或团队进度 |
| 本机朗读 | 使用系统语音包 | 本地合成。Windows 需要匹配语言的系统语音，macOS 的本地朗读仅实现了中文路径 |

云端服务可能按用量收费。试用内置画廊和箭头流程图无需配置模型。真实编程任务另受所连接工具的数据处理方式和费用规则影响。

### 配置文件放在哪里

先启动一次再退出。把 [.env.example](.env.example) 复制到下方的**游戏数据目录**，改名为 `.env`，仅填写需要的项目，保存后重启。不要把密钥放进源码目录或发到 Issue。

| 系统 | 默认游戏数据目录 |
| --- | --- |
| Windows | `%APPDATA%\Lalo Office\data`，可粘贴到资源管理器地址栏 |
| macOS | `~/Library/Application Support/Lalo Office/data` |

设置了 `LALO_HOME` 时，直接使用它指向的目录。游戏会在本机保存员工绑定、任务、对话和诊断记录。备份或分享日志前请检查其中的敏感内容。

### 实时语音

游戏使用百炼实时接口，默认模型为 `qwen-audio-3.1-realtime-plus`。只开语音时，填写百炼密钥即可。若设置了多个密钥，程序依次查找 `QWEN_AUDIO_REALTIME_API_KEY`、`OMNI_API_KEY`、`DASHSCOPE_API_KEY`、`STREAMING_ASR_API_KEY`，使用第一个非空值。请确认该值适用于百炼。

### 文本模型

> **`OPENAI_API_KEY` 是兼容接口的变量名。默认请求发往阿里云百炼。** 请勿只填入其他服务商的密钥。更换服务商时要一起设置匹配的密钥、接口根地址和模型。程序会在根地址后追加 `/chat/completions`。

以下是百炼备稿的默认地址和模型。密钥留空表示不通过该配置启用模型备稿。

```dotenv
OPENAI_API_KEY=
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_MODEL=qwen-flash
```

## 常见问题

- **启动时找不到 uv 或 npm。** 安装后重新打开终端，运行上面的版本检查。首次启动若停在下载阶段，请检查网络能否访问 Python、npm 和 Electron 下载源。
- **员工列表为空。** 第一次进入时只有 Lalo。确认开发工具已登录、项目已有对话，并清除搜索条件，或者在项目文件夹中新建对话。
- **语音连接失败。** 核对麦克风权限、密钥优先级、模型访问权限和余额。键盘输入可绕过麦克风，实时模型聊天仍需有效凭据。
- **退出后任务仍在运行。** 关闭窗口会停止游戏内置服务。已经交给外部工具的任务可能继续运行，请在原工具里确认或停止。

## 未来计划

1. 自定义皮肤
2. 智能项目管理
3. 更沉浸式的老板体验

## 开发入口

[桌面窗口](desktop/game.cjs) 启动[游戏服务](game/office.py)，[任务接口](presenter/cli.py) 负责连接员工的工作对话。运行 `npm run build` 重建角色渲染器。角色和场景在 [game/assets](game/assets/)，演示原画在 [game/gallery](game/gallery/)。

第三方声明见 [Three.js](game/THREE-LICENSE.txt)、[Avatar Studio](game/assets/AVATAR-STUDIO-LICENSE.txt) 和[模型声明](game/assets/THIRD_PARTY_NOTICES.md)。这些声明仅适用于各自列明的内容。

应用源码采用 [Apache-2.0](LICENSE) 许可。第三方组件与素材保留各自的许可，详见 [NOTICE](NOTICE)。
