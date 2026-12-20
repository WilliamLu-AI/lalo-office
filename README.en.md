# Lalo Office

[简体中文](README.md) · English

A full-duplex coding agent you can shout orders at. Call your AI employees to your desk, give each one an avatar, and connect a coding agent. Hear their progress reports and decide what happens next.

Currently supports **Codex, Claude Code, and Antigravity**.

**Office avatars** · DeepSeek, Gemini, Claude

![DeepSeek, Gemini, Claude](docs/screenshots/cast-en.gif)

## Theme studies

![Midnight Blue · Tang Court · Song Ink Wash · Snow Camp](docs/screenshots/themes.gif)

Midnight Blue · Tang Court · Song Ink Wash · Snow Camp<br>
<sub>Concept art only. These settings are not playable yet.</sub>

## Start the game

Install **Node.js 22.12 or later** with npm and **uv**. Extract the source into a writable folder and open the directory containing `package.json`. The first launch needs internet access to download Python 3.13, dependencies, and Electron. The launcher starts the local backend for you.

| System | Launch | Status |
| --- | --- | --- |
| Windows | Double-click [start.cmd](start.cmd) or run `.\start.cmd` in PowerShell | Game launch and slide presentation tested on Windows |
| macOS | Run `sh start.sh` from the source directory | [Launcher](start.sh) included, untested on Mac |

If startup fails or an update changes dependencies, run these commands one at a time from the source directory. Check the first error for a missing tool or failed download.

```sh
node --version
npm --version
uv --version
uv sync --locked --python 3.13
npm ci
npm start
```

The interface follows your system language. To override it, set `LALO_GAME_LANG` to `en`, `zh`, `ja`, `ko`, `es`, or `fr` before launching. For example, run `$env:LALO_GAME_LANG = "en"` in PowerShell, then `.\start.cmd`.

You can try the office without an API key. Choose **Take a break** to play Gomoku and press Esc to close the board.

## Connect a coding agent

In this example, **DeepSeek** is the employee avatar and **Codex** is the coding agent. Start a new chat in the Demo folder with **Read-only review** permissions, save, then call DeepSeek into the office.

![Connect DeepSeek to a Codex project and call her into the office](docs/screenshots/bind-en.gif)

1. Install and sign in to Codex, Claude Code, or Antigravity on your computer. Check that the tool works in your project.
2. On an empty team, choose **Call staff**. With an existing team, use **My team → Manage**. Pick an avatar and enter an employee name.
3. Under **Work chat**, choose **Find other chats on this PC** and filter by tool and project. To start fresh, choose **New chat in project folder**. Automated Antigravity execution requires the local `agy` command.
4. Check the project folder, chat, and permissions before choosing **Save**. For a first trial, choose **Read-only review** where available. **Bypass approvals** skips normal approval prompts. Changing permissions for an existing chat can affect the original session.
5. Select the employee on your team, open **Desk**, and review the task before clicking **Confirm dispatch**. Try this first.

   > Read the project README. List the startup steps and any missing dependencies. Do not change any files.

Depending on its permissions, the tool may read or write files, call external services, and incur charges. If dispatch times out, check the original chat before retrying to avoid sending the task twice.

## Optional voice and slide generation

**Check your existing environment variables first.** The game inherits the launch environment. Environment variables override matching entries in the data directory’s `.env` file. If you already have an `OPENAI_API_KEY` for another provider, check the endpoint and model or unset that key in the launch environment. An empty line in the file cannot override an inherited key.

| Feature | Setup | Data sent |
| --- | --- | --- |
| Realtime conversation | Set a DashScope `DASHSCOPE_API_KEY`, select **Talk**, and allow microphone access | Microphone audio, conversation context, and relevant query summaries go to DashScope. End the conversation or quit to stop |
| Model-assisted slides | Configure the three text model settings below | The topic and supporting material, such as employee reports or team progress, may go to the selected model provider |
| Local slide narration | Install a system voice | Speech is synthesized locally. Windows needs a voice for the selected language. The macOS implementation covers Chinese only |

Cloud providers may charge for usage. The artwork gallery and explicit arrow diagrams work without a model. Connected coding tools have their own data handling and billing rules.

### Where to put settings

Launch once and quit. Copy [.env.example](.env.example) into the **game data directory**, rename it to `.env`, fill in only the settings you need, and restart. Keep credentials out of the source tree and issue reports.

| System | Default data directory |
| --- | --- |
| Windows | Paste `%APPDATA%\Lalo Office\data` into File Explorer |
| macOS | `~/Library/Application Support/Lalo Office/data` |

If set, `LALO_HOME` selects the data directory directly. The game stores employee links, tasks, conversation records, and diagnostics locally. Check for sensitive content before sharing logs or backups.

### Realtime voice

The game uses DashScope Realtime with `qwen-audio-3.1-realtime-plus` by default. For voice alone, set `DASHSCOPE_API_KEY`. The game uses the first nonempty credential in the following order, starting with `QWEN_AUDIO_REALTIME_API_KEY`, `OMNI_API_KEY`, `DASHSCOPE_API_KEY`, then `STREAMING_ASR_API_KEY`. Make sure that credential is intended for DashScope.

### Text model

> **The default destination for `OPENAI_API_KEY` is Alibaba Cloud DashScope.** The variable name refers to the compatible API format. When switching providers, set the matching key, base URL, and model together. The client appends `/chat/completions` to the base URL.

These are the default DashScope settings for slides. Leave the key unset to skip model-assisted drafting.

```dotenv
OPENAI_API_KEY=
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_MODEL=qwen-flash
```

## Troubleshooting

- **uv or npm is missing.** Reopen your terminal after installation and run the version checks above. If downloads stall, check access to the Python, npm, and Electron download sources.
- **The team is empty.** Only Lalo appears at first. Check that the coding tool is signed in, clear any search filters, or start a chat in a project folder.
- **Voice fails to connect.** Check microphone permissions, key priority, model access, and account balance. **Type** skips the microphone. Realtime model chat still needs a valid key.
- **A task is running after exit.** Closing the game stops the built-in service. Work already dispatched to an external tool may continue. Check or stop it in that tool.

## Roadmap

1. Custom skins
2. AI-powered project management
3. A more immersive experience as the boss

## Code map

The [desktop window](desktop/game.cjs) starts the [game server](game/office.py). The [task routes](presenter/cli.py) connect to employee chats. Run `npm run build` to rebuild the character renderers. See [game/assets](game/assets/) for characters and scenes and [game/gallery](game/gallery/) for the slide collection.

Third-party notices cover the components they identify. See [Three.js](game/THREE-LICENSE.txt), [Avatar Studio](game/assets/AVATAR-STUDIO-LICENSE.txt), and [model notices](game/assets/THIRD_PARTY_NOTICES.md).

The application source is licensed under [Apache-2.0](LICENSE). Third-party components and assets retain their own licenses. See [NOTICE](NOTICE).
