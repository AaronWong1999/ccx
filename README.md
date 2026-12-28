<h1 align="center">ccx - claudecodex</h1>

<p align="center">
  <img src="https://img.shields.io/badge/NEW-ZCode_support-14b8a6?style=for-the-badge" alt="NEW: ZCode support"><br>
  <b>Now with ZCode: switch between Claude Code, Codex, Antigravity and ZCode, in any direction.</b><br>
  <b>新增 ZCode 支持：Claude Code、Codex、Antigravity、ZCode 四个现在可以任意互相切换。</b>
</p>

<p align="center">
  <b>Hit a limit in Claude Code, Codex, Antigravity or ZCode? Hand the task to another agent with its context, then switch back.</b><br>
  Claude Code、Codex、Antigravity 或 ZCode 额度用完了？带着上下文换一个 agent 接着干，随时再切回来。
</p>

<p align="center">
  <a href="https://github.com/aaronwong1999/ccx/stargazers"><img src="https://img.shields.io/github/stars/aaronwong1999/ccx?style=social" alt="GitHub stars"></a>
  <a href="https://x.com/aaron0x10"><img src="https://img.shields.io/badge/follow-%40aaron0x10-000000?logo=x&logoColor=white" alt="Follow @aaron0x10 on X"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/macOS-13%2B-black?logo=apple" alt="macOS 13+"><br>
  <sub>Built by <a href="https://x.com/aaron0x10"><b>Aaron (@aaron0x10)</b></a>, who also made <a href="https://github.com/AaronWong1999/hermesclaw">HermesClaw</a> (featured in the official <a href="https://github.com/NousResearch/hermes-agent">Hermes Agent</a> README).</sub>
</p>

<p align="center">
  <img src="docs/hero.png" alt="ccx - claudecodex: Claude Code ⇄ Codex ⇄ Antigravity. 1. One agent hits its limit. 2. Choose another app from ⇄. 3. Gemini in Antigravity picks up the task." width="100%">
</p>
<p align="center">
  <a href="https://github.com/user-attachments/assets/6dc89886-d055-4cdc-97ad-a3edc97386e1"><b>🎬 Watch 30 second demo · 看 30 秒演示</b></a>
</p>

## Why ccx · 为什么需要它

| | Without ccx · 没有 ccx | With ccx · 有了 ccx |
|---|---|---|
| Usage limit hit<br>额度用完 | Wait for usage to reset<br>干等额度恢复 | Continue in any of the other apps<br>切到其他任一个 app 继续干 |
| Stuck on a problem<br>卡在某个问题上 | Keep retrying the same agent, or paste everything over by hand<br>在同一个 agent 上反复重试，或手动把来龙去脉贴过去 | Let the other agent take a shot, already up to speed<br>换另一个 agent 试试，它已经了解来龙去脉 |
| Try Gemini in Antigravity<br>想让 Antigravity 里的 Gemini 试试 | Start over or paste the whole task history<br>从头解释，或手动复制整个任务记录 | Bring the task from Claude or Codex, ready to continue<br>把 Claude 或 Codex 的任务带过去，接着干 |
| Switching apps<br>换 app | Re-explain all context<br>重新解释全部上下文 | The next agent already has the context<br>下一个 agent 已经了解进展 |
| Coming back<br>切回来 | Start a new chat<br>新开对话 | Same conversation, same progress<br>原来的对话，同样的进展 |

ccx connects **Claude Code, Codex, Antigravity and ZCode** on your Mac. Move a task between their **desktop apps** with the ⇄ menu, keeping the conversation, plan and progress together. First time: import and link. Next time: continue the linked conversation with new progress. No ccx account, server or telemetry.<br>
ccx 把 Mac 上的 **Claude Code、Codex、Antigravity 和 ZCode** 连起来。通过菜单栏 ⇄ 在这几个**桌面版**之间接力，对话、计划和进展一起带过去。第一次导入并关联，之后回到关联的对话就能带入新进展。不需要 ccx 账号、服务器，也不收集数据。

### Claude, Codex, Antigravity and ZCode · 四家接力

Gemini’s latest models make **[Antigravity](https://antigravity.google/docs/models)** another strong coding option alongside Claude Code and Codex. Want Gemini to tackle the bug, or has one app hit its limit? Hand over the task with its context instead of starting over. Claude → Codex → Antigravity → back again: use the agent and quota available to you, and keep the same task moving.<br>
Gemini 的新模型让 **[Antigravity](https://antigravity.google/docs/models)** 成为 Claude Code 和 Codex 之外的又一个强力编程选择。想让 Gemini 换个思路解题，或者哪一家额度用完了？把任务连同上下文交过去，不必从头解释。Claude → Codex → Antigravity → 再切回来：哪边还有额度、哪边更适合，就让哪边接着干。

```
     Claude Code   ⇄   Codex
          ⇅      ⤫      ⇅
     Antigravity   ⇄   ZCode
```

**[ZCode](https://zcode.z.ai)**, Z.ai's desktop coding app with the GLM models, is the fourth. Every pair links the same way, and a task linked in all four stays one task.<br>
Z.ai 的桌面编程 app **[ZCode](https://zcode.z.ai)**（GLM 模型）是第四家。任意两家都能关联，四家都关联的任务仍然是同一个任务。

- **Nothing to turn on.** Once you have opened Antigravity or ZCode on your Mac, ccx sets itself up there and the ⇄ menu lists it; apps you don't have simply don't show up.<br>**不用开任何开关。** 安装并打开过 Antigravity 或 ZCode 后，ccx 会自己装进去，⇄ 菜单里就会出现它；没装的 app 不会出现。
- **⇄ → project → session → “Continue in …”.** Each target shows its state: ○ first time (imports and links), ✓ linked and in sync, ↻ linked with new progress to bring.<br>**⇄ → 项目 → 会话 → “去 … 接着干”。** 每个去向都标着状态：○ 首次（导入并关联），✓ 已关联且已同步，↻ 已关联、有新进展待带入。
- **In a conversation:** `/to-antigravity` · `/from-zcode` and the like in Claude, `$to-antigravity` · `$from-zcode` and the like in Codex, and “continue the ‹name› session from Claude / Codex” in Antigravity and ZCode.<br>**在对话里：** Claude 里用 `/to-antigravity` · `/from-zcode` 等，Codex 里用 `$to-antigravity` · `$from-zcode` 等，Antigravity 和 ZCode 里说“从 Claude / Codex 把 ‹名称› 那个会话导入，接着干”。

<details>
<summary><b>Antigravity handoff details · Antigravity 交接细节</b></summary>

- **Two things Antigravity does differently.** It can't take history into a conversation, so a task sent there starts a new Antigravity conversation whose first message is the condensed conversation; Antigravity answers that once, with a single line. And it has no link that opens one conversation, so ccx opens the app and tells you which conversation it is (titled `⇄ …`, under the project).<br>**Antigravity 有两点不一样。** 它不能往对话里写入历史，所以传过去的任务会新开一个 Antigravity 对话，第一条消息是压缩后的对话内容，Antigravity 会回复一行确认。它也没有“打开某个对话”的链接，所以 ccx 打开 app 后会告诉你是哪一个（标题带 `⇄`，在对应项目下）。
- **How it reads Antigravity.** Titles, folders and sync state come from Antigravity's own summary database and work with the app closed. A conversation's content is read through the app's local service, so ccx starts Antigravity in the background when it needs to read one.<br>**怎么读取 Antigravity。** 标题、目录和同步状态来自 Antigravity 自己的摘要数据库，app 关着也能读。对话内容通过 app 的本机服务读取，所以需要读某个对话而 Antigravity 没开时，ccx 会在后台把它启动。

</details>

<details>
<summary><b>ZCode handoff details · ZCode 交接细节</b></summary>

- **A native import.** A task sent to ZCode becomes a ZCode conversation with the whole history in it, through the same import ZCode uses for "Import from Claude Code", using the model you last picked in ZCode. Nothing is sent to the model until you write there.<br>**原生导入。** 传到 ZCode 的任务会成为一个带完整历史的 ZCode 对话，走的是 ZCode 自己“从 Claude Code 导入”用的同一个导入接口，模型用你在 ZCode 里最近选的那个。你在那边发消息之前，不会调用模型。
- **ZCode lists a new conversation after a restart.** ZCode has no link to a conversation and no refresh, so when it is idle ccx quits it and opens it again on the project, and the conversation is at the top; no clicks. If a ZCode task is running, ccx asks first and can restart ZCode once that task is done. If ZCode was closed, it simply opens.<br>**ZCode 重启后才会列出新对话。** ZCode 没有打开某个对话的链接，也没有刷新，所以它空闲时 ccx 会把它退出再在对应项目上打开，新对话就在最上面，不用点任何东西。ZCode 有任务在跑时会先问你，可以等那个任务完成后再重启；ZCode 本来没开就直接打开。
- **How it reads ZCode.** Titles and content come from ZCode's own conversation database, read only, so it works with the app closed. Later progress arrives through ZCode's plugin hook when you send your next message there.<br>**怎么读取 ZCode。** 标题和内容来自 ZCode 自己的对话数据库，只读，app 关着也能读。之后的新进展通过 ZCode 的插件 hook，在你下次在那边发消息时带进去。

</details>

### Project folder permissions · 项目目录权限

On first launch, ccx offers a macOS folder picker: select where your projects live. It saves folder bookmarks and restores them on later launches. If you declined a system prompt, choose **⇄ → Project Folder Access…** to select folders or open **Privacy & Security → Files and Folders**, then refresh. ccx never repeatedly opens its permission wizard from the background; Full Disk Access is not required. Each coding app has its own permissions. Because this release is locally built and ad-hoc signed, macOS may ask again after an update; preserving privacy grants reliably across versions requires a stable Developer ID signature.

首次启动时，ccx 会引导你用系统目录选择器选取项目目录，并保存目录书签，后续启动自动恢复。如果拒绝过系统弹窗，可从 **⇄ → 项目目录权限…** 重新选择目录，或打开 **隐私与安全性 → 文件与文件夹** 修改权限，再点刷新。授权向导不会在后台反复弹出，无需完全磁盘访问。各 coding app 的权限独立。这版仍在本机编译并临时签名，更新后 macOS 可能重新询问；跨版本可靠保留授权需要固定的 Developer ID 签名。

## Install · 安装

**The easy way:** paste this into Claude Code, Codex or Antigravity, and it installs ccx for you.<br>
**最简单：** 把下面这段话贴给 Claude Code、Codex 或 Antigravity，它会帮你装好 ccx。

```
Install ccx for me: run `curl -fsSL https://raw.githubusercontent.com/aaronwong1999/ccx/main/install.sh | sh` (it needs network access and writes to my home folder), then run `~/.local/bin/ccx doctor` and tell me the result.
```

**Or run it yourself** in Terminal.<br>
**或者自己在终端运行：**

```bash
curl -fsSL https://raw.githubusercontent.com/aaronwong1999/ccx/main/install.sh | sh
```

**Only the Claude Code plugin** (the skills and sync inside Claude Code; run the install command above later to add ⇄ and the Codex / Antigravity sides):<br>
**只装 Claude Code 插件**（Claude Code 里的 skill 和同步；之后运行上面的安装命令即可补上 ⇄ 和 Codex / Antigravity 端）：

```
/plugin install ccx --marketplace AaronWong1999/ccx
```

Before Claude Code 2.1.275: `/plugin marketplace add AaronWong1999/ccx`, then `/plugin install ccx@ccx`.<br>
Claude Code 2.1.275 之前的版本：先 `/plugin marketplace add AaronWong1999/ccx`，再 `/plugin install ccx@ccx`。

**You need** macOS 13+ and at least two of the desktop apps: [Claude](https://claude.com/download), [Codex](https://openai.com/codex), [Antigravity](https://antigravity.google), [ZCode](https://zcode.z.ai). Pick any two, or use them all. Open each app and sign in first; in Claude, open **Code** once. If only one is installed, ccx sets it up and connects the others when you add them.<br>
**需要：** macOS 13+，以及以下桌面版中至少两个：[Claude](https://claude.com/download)、[Codex](https://openai.com/codex)、[Antigravity](https://antigravity.google)、[ZCode](https://zcode.z.ai)。任意两个都能互通，也可以全用。先分别打开并登录；Claude 里需点开一次 **Code**。只装了一个也可以先安装 ccx，之后添加其他 app 时会自动补上。

<details>
<summary><b>What you may be asked · 安装时可能出现的确认</b></summary>

| When · 时机 | What you see · 你会看到 | What to do · 怎么做 |
|---|---|---|
| Installing through Claude Code, Codex or Antigravity<br>让 Claude Code、Codex 或 Antigravity 帮你安装 | The app asks to run the command; Codex may ask to run it outside the sandbox or with network access.<br>app 询问是否运行这条命令；Codex 可能询问是否在沙盒外运行或允许联网 | Allow it.<br>允许 |
| Apple's Command Line Tools are missing (git, python3, swiftc)<br>缺少苹果命令行工具 | A macOS window: "The xcode-select command requires the command line developer tools".<br>macOS 弹窗："xcode-select 命令需要命令行开发者工具" | Click **Install**, accept the license, wait 5–10 minutes, then run the install command again.<br>点**安装**、同意许可，等 5–10 分钟后再运行一次安装命令 |
| The menu bar icon is set to start at login<br>菜单栏图标设为登录时启动 | A macOS notice: "Background Items Added".<br>macOS 通知："已添加后台项目" | Nothing; keep it on (System Settings → General → Login Items).<br>不用管，保持开启（系统设置 → 通用 → 登录项） |
| Projects live in Desktop, Documents or Downloads<br>项目放在桌面、文稿或下载目录 | macOS asks ccx for folder access.<br>macOS 询问是否允许 ccx 访问对应目录 | Allow the folders you use. To recover after a denial: **⇄ → Project Folder Access…**.<br>允许使用的目录；拒绝后可从 **⇄ → 项目目录权限…** 恢复 |
| ccx shows a result or update notice<br>ccx 显示同步结果或更新提示 | A request to allow notifications (may show as "Script Editor").<br>请求允许通知（可能显示为"脚本编辑器"） | Allow, so you see sync results.<br>允许，这样能看到同步结果 |
| ccx opens a project in Codex for the first time<br>ccx 第一次在 Codex 里打开某个项目 | Codex: "Trust this folder?"<br>Codex："信任此文件夹吗？" | Trust it if it's your project; this is Codex's own check.<br>是你自己的项目就信任；这是 Codex 自己的检查 |

Nothing else asks for passwords, admin rights or accessibility access.<br>
除此之外，不会要求密码、管理员权限或辅助功能权限。
</details>

<details>
<summary><b>What the installer does · 安装脚本做了什么</b></summary>

1. Checks macOS, the desktop apps and Apple's Command Line Tools; with none of the three apps installed it stops and changes nothing.<br>检查系统版本、三个桌面版和苹果命令行工具；三个 app 都没装就停下，不做任何改动。
2. Downloads the newest release of ccx to `~/Library/Application Support/ccx`.<br>把 ccx 的最新正式版下载到 `~/Library/Application Support/ccx`。
3. Installs the ccx plugin into the apps you have: Claude, Codex, Antigravity and ZCode. Their hooks bring linked conversations' new progress into the app you continue in.<br>用这份副本把 ccx 插件装进你已有的 Claude、Codex、Antigravity 和 ZCode；各自的 hook 会在你继续对话时带入已关联会话的新进展。
4. Turns that hook on in Codex, which asks for every third-party hook to be approved; the installer approves ccx's own hook and only that one.<br>在 Codex 里启用这个 hook：Codex 要求手动批准第三方 hook，安装脚本只批准 ccx 自己的这一个。
5. Builds the ⇄ menu bar icon on your Mac (nothing downloaded needs a signature) and starts it at login.<br>在本机编译菜单栏 ⇄ 图标（不下载任何需要签名的程序），并设为登录时启动。
6. Adds a `ccx` command in `~/.local/bin`, and puts that folder on your PATH in `~/.zprofile` if needed.<br>在 `~/.local/bin` 加一个 `ccx` 命令，必要时把这个目录写进 `~/.zprofile` 的 PATH。
</details>

<details>
<summary><b>If something's missing · 缺东西时会怎样</b></summary>

- **Only one app installed:** ccx sets that one up; install another later and the menu bar icon finishes setup by itself.<br>**只装了一个 app：** 先装好这一个；之后装上其他 app，菜单栏图标会自动补装。
- **Claude installed but Code never opened:** open Claude and click **Code** once; ccx then finishes setup by itself.<br>**装了 Claude 但没点过 Code：** 打开 Claude 点一次 **Code**，ccx 会自动补装。
- **Installed ccx from a plugin directory:** run the install command anyway to add the ⇄ menu bar and the other apps' sides. It keeps the plugin you already have and never installs a second copy.<br>**从插件目录装过 ccx：** 照样运行安装命令，补上菜单栏 ⇄ 和其他 app 端。它会沿用你已经装好的插件，不会再装第二份。
- **None of the three apps:** the installer stops with download links and changes nothing.<br>**三个都没装：** 安装脚本给出下载链接后停下，不做任何改动。
- **Anything else:** `ccx doctor` lists what's missing, `ccx setup` repairs, and re-running the install command retries setup without deleting conversations or links.<br>**其他情况：** `ccx doctor` 列出缺什么，`ccx setup` 修复，重复运行安装命令会重试设置，不会删除对话和关联。
</details>

## Use · 使用

| You want to · 你想 | Do this · 怎么做 |
|---|---|
| Any app hit its limit<br>任意一家额度用完 | Click **⇄ → project → session → Continue in …**, then choose either of the other apps.<br>点 **⇄ → 项目 → 会话 → 去 … 接着干**，选择另外两个 app 中的任一个 |
| Try Gemini on the same task<br>让 Gemini 接着同一个任务试试 | In Claude or Codex, choose **Continue in Antigravity**; or use `/to-antigravity` in Claude and `$to-antigravity` in Codex.<br>在 Claude 或 Codex 的会话下选 **去 Antigravity 接着干**；也可用 Claude 的 `/to-antigravity` 或 Codex 的 `$to-antigravity` |
| Antigravity hit its limit; move back<br>Antigravity 也用完了，换回来 | Choose its session in ⇄ → **Continue in Claude / Codex**, or say “continue in Claude / Codex” inside Antigravity.<br>在 ⇄ 里选它的会话 → **去 Claude / Codex 接着干**；也可在 Antigravity 里说“转给 Claude / Codex 继续” |
| Return to an app you used before<br>回到之前用过的 app | Open its **linked conversation** and send “continue”; the others’ new progress comes along.<br>打开它**已关联的对话**，发一句“继续”，另外两边的新进展会一起带进来 |
| One agent is stuck; try another<br>一个 agent 卡住了，换个思路 | Make the same switch. Once solved, return to the original linked conversation; the solution comes back with it.<br>用同样的方法切换。解决后回到原来关联的对话，解决过程会一起带回来 |
| Bring another app’s task into this conversation<br>把别处的任务带进当前对话 | Say **“continue the ‹name› session from Claude / Codex / Antigravity / ZCode”**, or paste a screenshot of the session.<br>说 **“从 Claude / Codex / Antigravity / ZCode 把 ‹名称› 那个会话导入，接着干”**，也可以贴会话截图 |
| Pull or send with a skill<br>用指令拉取或转交 | Claude: `/from-codex`, `/to-codex`, `/from-antigravity`, `/to-antigravity`. Codex: `$from-claude`, `$to-claude`, `$from-antigravity`, `$to-antigravity`. In Antigravity, ask to continue from or switch to Claude / Codex.<br>Claude 和 Codex 中用相应指令；Antigravity 中直接说从 Claude / Codex 接着干，或转给它们 |

The ⇄ menu groups conversations by project and app. Choose a session, then a destination: ○ first import and link, ✓ linked and in sync, ↻ linked with new progress to bring on the next message there. Each destination has its own state. English or Chinese via Language / 语言.<br>
⇄ 菜单按项目和 app 列出会话。先选会话，再选去向：○ 首次导入并关联，✓ 已关联、已同步，↻ 已关联、在那边发下一条消息时会带入新进展。每个去向都有自己的状态，可在 Language / 语言 里切换中英文。

**Unlink · 取消关联:** to stop two conversations syncing, pick ⇄ → the project → **Unlink**, or say "unlink" in either one. Both conversations are kept; handing over again links them afresh.<br>
要让两个对话不再同步，在 ⇄ → 项目 → **取消关联** 里选它们，或在任一边说“取消关联”。两边对话都保留，再次切换会重新关联。<br>
**Cloud sessions · 云端会话:** Claude Code on the web sessions and Codex Cloud tasks show up with ☁ under the project that checks out their GitHub repository (others under **Other Cloud Sessions**). The menu lists titles only; clicking one reads just that conversation, through the app's own CLI and sign-in, and links it like any other. Cloud sessions only come down to your Mac: a Claude cloud session's new progress reaches Codex or Antigravity with your next message there, and handing that Codex conversation back makes a local Claude conversation (ccx never writes to the cloud). From a Codex Cloud task, Claude gets its status and code change (not applied; the Codex CLI doesn't expose a task's messages). If you only signed in to the Claude desktop app, pick **Show Claude Cloud Sessions (Sign In Once)…**: after a short explanation, Claude Code's own sign-in opens in your browser, usually a single click, and only once.<br>
Claude 网页版的云端会话和 Codex Cloud 任务会带着 ☁ 出现在检出了对应 GitHub 仓库的项目下（其余的在 **其他云端会话** 里）。菜单只列标题；点哪个才通过该 app 自己的命令行和登录读取哪个，并像普通会话一样关联。云端只往本机传：Claude 云端会话的新进展会在你下次给 Codex 或 Antigravity 发消息时带过去；把那个 Codex 对话再传回来，会变成一个本机的 Claude 对话（ccx 从不往云端写）。Codex Cloud 任务带给 Claude 的是状态和代码改动（不会自动应用；Codex 命令行不提供任务的对话内容）。如果你只在 Claude 桌面版里登录过，点 **显示 Claude 云端会话（需登录一次）…**：先看到一段说明，再在浏览器里完成 Claude Code 自己的登录，通常点一下就好，只需一次。

**Usage heads-up for all three apps.** The top of the ⇄ menu shows how much of Claude's, Codex's and Antigravity's 5-hour quota is left, side by side. The app notifies you once when one passes 90% and once when it is used up, and offers that side's newest session to continue in one click in whichever app has the most room left. Nothing to set up; it never interrupts a conversation. Check it with `ccx usage`.<br>
**三家额度一眼看全，快用完时提前提醒。** ⇄ 菜单顶部并排显示 Claude、Codex、Antigravity 的 5 小时剩余额度。哪家用到 90% 和用完时各通知一次，并可一键把那边最新的会话切到剩余额度最多的那一家接着干，无需任何设置。

### Works with · 搭配使用

Built in: Codex's own numbers (its app-server's `account/rateLimits/read`), Antigravity's own numbers (its local service's quota summary for the Gemini models, read while Antigravity is open; the last reading is kept while it is closed), and Claude's own numbers: the 5-hour and weekly usage Claude Code fetches for your account while you use it (the same numbers its `/usage` shows), plus its "You've hit your limit · resets …" reply. When Claude Code hasn't been used for an hour, ccx also reads what these tools print or keep on disk when they are installed. It only reads, and never estimates usage itself:

| Tool | What ccx reads | What you get |
|---|---|---|
| [CodexBar](https://github.com/steipete/CodexBar) | `codexbar usage --provider both --format json` | Claude's and Codex's 5-hour windows |
| [abtop](https://github.com/graykode/abtop) | `rate_limits` in `abtop --json` (Claude's after `abtop --setup`) | Claude's and Codex's 5-hour windows |
| [claude-hud](https://github.com/jarrodwatts/claude-hud) | the snapshot it writes for other tools (`display.externalUsageWritePath`) | Claude's 5-hour and weekly windows, from Claude Code itself |
| [Claude Status Bar](https://github.com/leeguooooo/claude-code-usage-bar) | the status line input it saves, `~/.cache/claude-statusbar/last_stdin.json` | Claude's 5-hour and weekly windows, from Claude Code itself |
| [magpie](https://github.com/yetone/magpie) | `magpie quota claude codex --json`, for the Claude account Claude Code is signed in to | Claude's (and, without the Codex app, Codex's) 5-hour and weekly windows |
| [Agent Sessions](https://github.com/jazzyalex/agent-sessions) | the Claude snapshot its usage meter saves, `~/Library/Application Support/com.triada.AgentSessions/claude_usage_latest.json` | Claude's 5-hour and weekly windows |
| [ccstatusline](https://github.com/sirmalloc/ccstatusline) | its usage cache, `~/.cache/ccstatusline/usage.json` (written only when it calls the usage API itself, not while Claude Code's own rate limits cover its widgets) | Claude's 5-hour and weekly windows |
| [CCometixLine](https://github.com/Haleclipse/CCometixLine) | its usage cache, `~/.claude/ccline/.api_usage_cache.json` | Claude's 5-hour window |
| [Claude Code Usage Monitor](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor) | its `--write-state` file, or `claude-monitor --once --output json`; only readings marked `official` (from Claude Code's status line) or `experimental` (its usage API), never its `local_estimate` | Claude's 5-hour window, near and used up |
| [ccusage](https://github.com/ccusage/ccusage) | `ccusage blocks --json --token-limit max` | a heads-up when the current block is on pace to pass your largest one |

内置读取三家自己报告的额度：Codex、Antigravity，以及 Claude Code 使用时为你的账号拉取的 5 小时和每周额度（和它的 `/usage` 一致）。Claude Code 闲置超过一小时后，装了上面任一工具时也会用它们的读数；claude-monitor 自己按猜测的 token 上限估算的 `local_estimate` 不会被采用（它可能在真实额度几乎没动时就报“用完”）。

Using [CloudCLI](https://github.com/siteboon/claudecodeui)? The [ccx plugin](https://github.com/AaronWong1999/cloudcli-plugin-ccx) adds a tab for Claude / Codex usage and hands the open session between those two apps.<br>
用 CloudCLI？[ccx 插件](https://github.com/AaronWong1999/cloudcli-plugin-ccx) 加一个标签页：显示 Claude / Codex 的额度，并在这两个 app 之间转交当前会话。

### Use ZCode CLI in magpie · 在 magpie 里用 ZCode CLI 额度

This repository is also a [magpie](https://github.com/yetone/magpie) plugin. In magpie, open **Plugins › Discover** and search `zcode`, `ccx` or `cli`: the card is titled **ccx · ZCode CLI for Magpie（用 ZCode·GLM 额度）**, its summary starts with “ZCode CLI provider for Magpie (ccx)”, and it is classified as a **provider** (not Tools). Add it there, or run `magpie plugin add aaronwong1999/ccx`, then open the provider **ZCode CLI** under **Providers** and click **Sign In**. Magpie gets `glm-5.4`, `glm-5.3`, `glm-5.3-flash`, `glm-5.2` and `glm-5-turbo`; every request runs on this Mac through `zcode -p` on your own ZCode / GLM quota. The provider page shows the account's real quota — for a Start Plan, the model, used/total tokens, remaining tokens and expiry date (for example `GLM-5.4`, `98,635 / 100,000,000 tokens · 0.1% used`, `99,901,365 tokens expire Dec 28 09:00 · in 1d`, header `ZCODE WEEKEND BUILD · Expires Dec 28`); a GLM Coding Plan account shows its 5-hour / weekly windows with reset times instead. Every model's display name carries its context window: `GLM-5.4 · 上下文 500K`, `GLM-5.3 · 上下文 500K`, `GLM-5.3-Flash · 上下文 1M`, `GLM-5.2 · 上下文 1M`, `GLM-5-Turbo · 上下文 200K`. Tool calls go back and forth through a small stdio MCP bridge, follow-ups resume the zcode session, and reasoning text, effort levels and token usage are mapped into magpie's OpenAI-compatible API. The plugin still gives every agent magpie connects `ccx_sessions` and `ccx_read`, to read a Claude Code, Codex, Antigravity or ZCode conversation and carry on the task.<br>
这个仓库本身也是 [magpie](https://github.com/yetone/magpie) 插件。在 magpie 的「插件 › 发现」里搜索 `zcode`、`ccx` 或 `cli`，卡片标题是 **ccx · ZCode CLI for Magpie（用 ZCode·GLM 额度）**，简介以「Magpie 的 ZCode CLI 供应商（ccx）」开头，分类是**供应商**（不是「工具」）。在发现里添加它，或运行 `magpie plugin add aaronwong1999/ccx`，然后在「供应商」里打开 **ZCode CLI** 点「登录」。magpie 就能用 `glm-5.4`、`glm-5.3`、`glm-5.3-flash`、`glm-5.2`、`glm-5-turbo` 五个模型，每次请求都由这台 Mac 上的 `zcode -p` 完成，花的是你自己 ZCode / GLM 额度。供应商页会显示账号的真实额度——Start Plan 会按模型显示已用/总量、剩余 token 和到期时间（例如 `GLM-5.4`、`98,635 / 100,000,000 tokens · 0.1% used`、`99,901,365 tokens expire Dec 28 09:00 · in 1d`，顶部 `ZCODE WEEKEND BUILD · Expires Dec 28`）；GLM Coding Plan 账号则显示 5 小时 / 每周窗口及重置时间。每个模型的显示名都带上下文窗口：`GLM-5.4 · 上下文 500K`、`GLM-5.3 · 上下文 500K`、`GLM-5.3-Flash · 上下文 1M`、`GLM-5.2 · 上下文 1M`、`GLM-5-Turbo · 上下文 200K`。工具调用通过内置的 stdio MCP 桥来回传递，后续消息会接着用同一个 zcode 会话，思考内容、推理档位和 token 用量都会映射到 magpie 的 OpenAI 兼容接口。同一个插件仍然会给 magpie 接的每个 agent 提供 `ccx_sessions` 和 `ccx_read`，可读取 Claude Code、Codex、Antigravity 或 ZCode 的对话并接着干。

#### First sign-in: what clicking Sign In actually does · 第一次登录会看到什么

You do **not** need to read this first — the buttons walk you through it — but this is the whole flow so you know what each click means.<br>
不用先读文档，按钮里都写着；下面是完整流程，方便你知道每一步在干什么。

1. **Magpie checks whether the `zcode` CLI is installed.** If it is missing, the sign-in sheet says **Installing ZCode CLI…** and runs `npm install -g zcode-app-cli` for you (Node.js LTS + npm required). If that cannot run (no Node.js/npm, or npm needs permission), it shows the manual steps: install Node.js LTS from [nodejs.org](https://nodejs.org), run `npm install -g zcode-app-cli` in Terminal (project: [kingsword09/zcode-cli](https://github.com/kingsword09/zcode-cli)), then click Sign In again.<br>
**magpie 先检测本机有没有装 `zcode` CLI。** 没装时登录窗口会显示 **正在安装 ZCode CLI…**，自动运行 `npm install -g zcode-app-cli`（需要 Node.js LTS 和 npm）。如果自动安装跑不起来（没装 Node.js/npm，或 npm 权限不够），窗口会直接给出下面的手动步骤：先从 [nodejs.org](https://nodejs.org) 装 Node.js LTS，在「终端」运行 `npm install -g zcode-app-cli`（项目：[kingsword09/zcode-cli](https://github.com/kingsword09/zcode-cli)），装好后回来再点「登录」。
2. **Choose one of three buttons:** ① **在浏览器登录 BigModel / 智谱（国内 · 首次推荐）** ② **在浏览器登录 Z.ai（国际版）** ③ **本机 zcode 已登录过 —— 直接使用（不打开浏览器）**. Options ①/② run `zcode login --no-browser bigmodel` (or `zai`) and open the browser for you; after you finish signing in there, the window closes and Magpie finishes automatically — no extra click. Option ③ only reuses a login you already saved with `zcode login` in Terminal; if there is none yet it tells you to pick a browser option (or run `zcode login`) and try again.<br>
**三选一：** ① **在浏览器登录 BigModel / 智谱（国内 · 首次推荐）**；② **在浏览器登录 Z.ai（国际版）**；③ **本机 zcode 已登录过 —— 直接使用（不打开浏览器）**。选 ①/② 会运行 `zcode login --no-browser bigmodel`（或 `zai`）并自动打开浏览器，你在浏览器里完成登录后窗口会自动关闭、magpie 自动完成登录，不用再点一次。选 ③ 只使用你之前在终端用 `zcode login` 保存过的登录；如果还没登录过，它会提示你重新点「登录」选浏览器方式，或在终端运行 `zcode login` 后回来重试。
3. **If macOS asks about the keychain “ZCode Credential Encryption”, enter your Mac login password and click 始终允许 (Always Allow).** That dialog can appear right after sign-in (when the provider page first loads your quota) and again whenever `zcode -p` runs outside zcode's own app. Clicking only 允许 (Allow) works once and asks again next time.<br>
**如果 macOS 弹出钥匙串「ZCode Credential Encryption」，请输入 Mac 登录密码并点「始终允许」（Always Allow）。** 这个弹窗会在登录刚完成、供应商页第一次读取额度时出现，也会在 `zcode -p` 在 zcode app 之外运行时出现；只点「允许」只能这一次生效，下次还会问。

If the Discover card still shows the old plain ccx entry after updating, press the refresh icon at the top right of Discover or restart Magpie (Magpie caches the list for up to 10 minutes and the per-repo package.json by when the repo was last pushed).<br>
如果更新后「发现」里的卡片还是旧的 ccx，点右上角刷新图标或重启 magpie（magpie 会缓存这份列表最多约 10 分钟，并按仓库最近 push 时间缓存每个仓库的 package.json）。

What you need · 需要准备：

- The `zcode` CLI (from [kingsword09/zcode-cli](https://github.com/kingsword09/zcode-cli), npm package `zcode-app-cli`) signed in with your own ZCode / BigModel / Z.ai account. The plugin checks for it at sign-in and offers to install it; it does not ask for a separate ZCode password and never stores your token in its own files.<br>`zcode` CLI（来自 [kingsword09/zcode-cli](https://github.com/kingsword09/zcode-cli)，npm 包 `zcode-app-cli`），并已用你自己的 ZCode / BigModel / Z.ai 账号登录。插件在登录时会检测它并主动帮你安装；不会另外要你的 ZCode 密码，也不会把 token 存进自己的文件。
- Node.js 22.19+ (what zcode itself needs). The plugin looks for it beside `zcode`, on `PATH`, in nvm/fnm and the usual install locations, so a GUI-launched magpie finds an nvm install too.<br>Node.js 22.19 或更高（zcode 本身的要求）。插件会在 `zcode` 旁边、`PATH`、nvm/fnm 以及常见安装位置查找，从图形界面启动的 magpie 也能找到 nvm 里装的版本。

> **macOS keychain prompt: enter your Mac login password and allow · macOS 钥匙串弹窗：输入 Mac 登录密码并允许**
>
> The first time Magpie reads your ZCode quota (right after sign-in), or any `zcode -p` run happens outside zcode's own app, macOS shows a keychain prompt: *“security”想要使用你储存在钥匙串中的“ZCode Credential Encryption”中的机密信息* (or the same for `node`). Enter your **Mac login password** and click **始终允许 (Always Allow)** — not 拒绝 (Deny). **允许 (Allow)** works for that run only, so macOS asks again the next time; **始终允许** remembers it and stops the repeated prompt.<br>
> 第一次在 magpie 里读取你的 ZCode 额度时（刚登录完就会发生），或任何不在 zcode 自己 app 里的 `zcode -p` 运行时，macOS 会弹出钥匙串窗口：「“security”/“node”想要使用你储存在钥匙串中的“ZCode Credential Encryption”中的机密信息」。请输入 **Mac 登录密码**，然后点 **始终允许**（不要点「拒绝」）。只点「允许」这一次能用，但下次还会再问；点「始终允许」后就不会反复弹窗。
>
> Why it is needed and safe: zcode encrypts its own saved login with a key kept in your login keychain under that name. `zcode -p` unlocks it through macOS's `security` tool, and ccx's quota reader unlocks it read-only using the same `@napi-rs/keyring` module bundled with zcode, run under zcode's own Node.js binary — otherwise the provider card could not show how many tokens are left or when they expire. Decrypted values stay in memory, are sent only to ZCode's own quota endpoints (`zcode.z.ai/api/v1/zcode-plan/billing/balance` for Start Plan, `bigmodel.cn/api/monitor/usage/quota/limit` for GLM Coding Plan), and are never written to files or logs. If you click 拒绝, chat still works through `zcode -p` but the provider page shows a keychain error instead of the quota until you re-sign-in and allow it.<br>
> 为什么需要、为什么安全：zcode 用它存在登录钥匙串里、名为 “ZCode Credential Encryption” 的密钥加密自己的登录信息；`zcode -p` 通过系统的 `security` 工具解锁它，ccx 的额度读取则用 zcode 自带的同一个 `@napi-rs/keyring` 模块、在 zcode 自己的 Node.js 进程里只读解锁——不这样做供应商页就无法显示还剩多少 token、什么时候到期。解密结果只在内存里用于请求 ZCode 自己的额度接口（Start Plan 用 `zcode.z.ai/api/v1/zcode-plan/billing/balance`，GLM Coding Plan 用 `bigmodel.cn/api/monitor/usage/quota/limit`），绝不写入文件或日志。点「拒绝」时对话仍可通过 `zcode -p` 正常使用，只是供应商页会显示钥匙串错误、看不到额度，直到你重新登录并允许。
>
> On an unattended Mac (for example one you only reach remotely), set `ZCODE_CREDENTIAL_SECRET_FILE` to the absolute path of a file holding your credential secret **before** running `zcode login`. It only applies to credentials saved after that and does not migrate an existing keychain-backed login.<br>
> 无人值守的 Mac（比如只能远程访问的机器）可以在运行 `zcode login` **之前**把 `ZCODE_CREDENTIAL_SECRET_FILE` 设为存放凭据密钥的文件的绝对路径。它只对之后保存的凭据生效，不会迁移已经在钥匙串里的登录。

## FAQ · 常见问题

**Does ccx upload my code or conversation to its own service?** No. Sync runs on your Mac; Codex data goes only through Codex's own app-server API. Cloud sessions are read by Claude Code's and Codex's own CLIs with their own sign-in; ccx does not handle their sign-in. Antigravity is read and written through its own local service and its `agentapi` command; a task you send to Antigravity becomes a message in your own Antigravity conversation, like one you typed. ZCode is read from its own database and written through its own import, on your Mac. The receiving coding app uses its own model service as usual. ccx itself reaches GitHub only to install and check for updates.<br>
**ccx 会把代码或对话传到自己的服务吗？** 不会。同步在本机进行；Codex 的数据只通过 Codex 自己的 app-server 接口读写。云端会话由 Claude Code 和 Codex 自己的命令行用它们自己的登录读取，ccx 不接管这些 app 的登录。Antigravity 通过它自己的本机服务和 `agentapi` 命令读写；你传到 Antigravity 的任务会成为你自己 Antigravity 对话里的一条消息，和你手动输入的一样。ZCode 从它自己的数据库读取，通过它自己的导入接口写入，都在本机。接收任务的 coding app 仍像平常一样调用自己的模型服务。ccx 本身只在安装和检查更新时访问 GitHub。

**Does it bypass usage limits?** No. You use your own Claude, ChatGPT/Codex, Antigravity and ZCode accounts, each within its own limits; ccx only moves the task between them. The magpie ZCode CLI provider is no exception: every request runs through your own `zcode` CLI and the ZCode / GLM Start Plan or Coding Plan quota that login has, using no other account; the provider card only reads that same login to show your remaining tokens and expiry/reset times — when the plan is out of balance, zcode says so and magpie shows that error.<br>
**这是在绕过额度限制吗？** 不是。你用的是自己的 Claude、ChatGPT/Codex、Antigravity 和 ZCode 账号，各自在各自的额度内；ccx 只是在它们之间搬运任务。magpie 的 ZCode CLI 供应商也一样：每次请求都走你自己的 `zcode` 命令行和它登录的 ZCode / GLM Start Plan 或 Coding Plan 额度，不借用别的账号；供应商页读取同一份登录只是为了显示剩余 token 与到期/重置时间——套餐额度用尽时，zcode 会直接报错，magpie 把错误显示出来。

**macOS says ccx was blocked from “updating or deleting other apps” (App Management) — should I allow it?** Yes. That is macOS's App Management protection (System Settings → Privacy & Security → App Management). ccx only needs it to replace ccx's own menu-bar app in `~/Applications` when it updates, and when ZCode's own CLI installs ccx's plugin. Click **Allow**; if macOS already blocked ccx, turn ccx on there and update again from the ⇄ menu — **⇄ → App Management Permission…** (⇄ →「App 管理权限…」) opens that settings pane and explains it. ccx is built locally without a Developer ID, so macOS may ask once after each ccx update; it never changes apps other than its own and the plugins you asked it to install.<br>
**macOS 提示已阻止 ccx 修改/更新其他应用程序（“App 管理”），要不要允许？** 要。这是 macOS 的「App 管理」保护（系统设置 › 隐私与安全性 › App 管理）：ccx 更新自己在 `~/Applications` 里的菜单栏 App，以及通过 ZCode 自己的 CLI 安装 ccx 插件时会用到。弹窗时点 **允许**；如果已经被拦，在「App 管理」里把 ccx 的开关打开，再回 ⇄ 菜单更新一次——**⇄ →「App 管理权限…」**（⇄ → App Management Permission…）会直接打开这个设置页并说明原因。ccx 是本地构建、没有 Developer ID，所以每次 ccx 更新后 macOS 可能再问一次；ccx 不会改其他 App，只会动它自己和你让它装的插件。

**Why does macOS keep asking about "ZCode Credential Encryption"?** That keychain item is zcode's own encrypted login, and `zcode -p` calls macOS's `security` tool to unlock it every time it runs outside zcode's app. ccx also reads it read-only (with zcode's own keyring module and Node.js) to show your quota on the provider card. Enter your Mac login password and choose **始终允许 (Always Allow)**, not 拒绝; if you pick 允许 (Allow) it works once and asks again next time. The values stay in memory, go only to ZCode's own quota endpoints, and are never written to ccx files or logs; the sign-in buttons remind you of this rule before you click.<br>
**为什么 macOS 总是问 “ZCode Credential Encryption”？** 那个钥匙串条目是 zcode 自己加密保存的登录信息，`zcode -p` 每次在 zcode 自己的 app 之外运行都要调用系统的 `security` 工具解锁。ccx 也会在 zcode 自己的 Node.js 里用它自带的 keyring 模块只读解锁它，用来在供应商页显示你的额度。输入 Mac 登录密码后点 **始终允许**（不要点「拒绝」）；如果点的是「允许」，这一次能用，下次还会再弹。解密结果只在内存里并只发给 ZCode 自己的额度接口，绝不写入 ccx 的文件或日志；登录按钮在点击前就会提醒这条规则。

**Windows, Linux, or the standalone CLIs?** Not yet: ccx needs macOS 13+ and at least two supported desktop apps: Claude, Codex, Antigravity and ZCode. It uses their local data and bundled services; standalone CLI-only setups are not supported.<br>
**支持 Windows、Linux 或单独的命令行版吗？** 暂时不支持：ccx 需要 macOS 13+，以及 Claude、Codex、Antigravity、ZCode 桌面版中的至少两个；它使用这些 app 的本机数据和内置服务，暂不支持只装独立 CLI 的组合。

<details>
<summary><b>More questions · 更多问题</b></summary>

**What exactly is carried over?** Every user message and reply, condensed tool calls and output, the latest task list (Claude's todos or Codex's plan), a note when the other side stopped mid-step, your unfinished `/goal`, pasted images (as the path of the app's own cached copy), and `git status`. The code is already on your disk. It arrives as context for the model, not as new chat bubbles; a very long first handover keeps the most recent ~60k characters plus every request, and the model can page through the rest with `read_session`. ccx never sets a `/goal` for you: when one is unfinished, the result window puts the `/goal …` command on your clipboard.<br>
**具体会带过去什么？** 所有用户消息和回复、压缩后的工具调用和输出、最新任务清单（Claude 的待办或 Codex 的计划）、对面是否停在某一步中间、未完成的 `/goal`、你贴的图片（以该 app 自己缓存的路径），以及 `git status`。代码本来就在你的磁盘上。这些内容作为上下文交给模型，不会变成新的聊天气泡；很长的会话第一次交接时保留最近约 6 万字符和你所有的提问，其余部分模型可以用 `read_session` 补读。ccx 从不替你设置 `/goal`：有未完成的目标时，结果弹窗会把 `/goal …` 指令放到剪贴板。

**How much usage does a transfer cost? Does clicking again send everything again?** Each update is delivered once, usually a few thousand tokens; clicking again with nothing new says **already in sync** and adds nothing. The real cost is elsewhere: a very long conversation that sat idle for over an hour has lost its prompt cache, so the next message there re-reads all of it. Before a long import or a resume like that, the menu shows both numbers (for example ~215k for a full import vs ~25k for a new, linked conversation with the condensed progress) and lets you choose. Between Claude and Codex, choosing a new conversation opens the right project with the continuation prompt already in the input box. The success dialog confirms it is filled in; dismiss it and send the prompt yourself. This step doesn't use your clipboard. ccx never interrupts a conversation you simply keep using, and it recognizes Claude Code's own compaction.<br>
**传输一次花多少额度？重复点击会不会再发一遍？** 每条进展只送一次，通常几千 token；没有新内容时再点会显示**已同步**，不追加任何东西。真正的成本在别处：一个很长的对话闲置一个多小时后缓存过期，下一条消息会把它整个重读一遍。遇到这种长导入或长对话，菜单会先把两个数字列出来（例如完整导入约 215k，新开一个带压缩进展的关联对话约 25k），由你来选。在 Claude 和 Codex 之间选择新开对话后，都会在对应项目中直接填好接着干的指令；成功弹窗会提示已填好，关闭后由你自己点击发送。这一步不占用剪贴板。你在自己的对话里正常继续时，ccx 从不打断；它也能识别 Claude Code 自己的压缩。

**Do I have to close an app first?** No. Sync only adds context to the conversation you're in.<br>
**要先关掉某个 app 吗？** 不用。同步只是往当前对话里加上下文。

**Behind a proxy, for example in mainland China?** ccx reaches GitHub only to install and to check for updates (every 3 hours, with `git`); syncing itself is entirely local. It uses a proxy from your environment, or else the system proxy set in System Settings → Network (what Clash and similar apps set), including for the menu bar app, which has no terminal environment. If GitHub is unreachable, the check just fails quietly and runs again later.<br>
**在代理环境下（比如中国大陆）能用吗？** ccx 只在安装和检查更新时访问 GitHub（每 3 小时一次，用 `git`），同步本身完全在本机进行。它会使用环境变量里的代理；没有的话，就用系统设置 → 网络里的系统代理（Clash 等工具设置的就是这个），菜单栏程序没有终端环境，也同样适用。如果连不上 GitHub，这次检查会静默失败，之后再试。

**What if the two sides work in different folders?** ccx says so, and the model asks whether to switch folders or use the progress as reference. For two worktrees of one repo it shows both branches.<br>
**两边的工作目录不一样怎么办？** ccx 会写明这一点，模型会先问你：切换到那个目录接着干，还是只拿来参考。同一个仓库的两个 worktree 还会显示两边的分支。

**An imported Codex conversation isn't under its project, or shows "Retry" on older history?** ccx files each imported thread under its project in the Codex sidebar, and runs Codex's own history migration so older turns open. If Codex still has that thread open, the repair waits until you quit Codex (the menu shows "History repair pending"); `ccx repair` retries by hand. ccx never kills Codex or edits its database.<br>
**导入到 Codex 的对话没归到项目下，或者旧消息一直显示"重试"？** ccx 会把导入的对话归到 Codex 侧边栏对应的项目下，并调用 Codex 自带的历史迁移让旧消息能展开。如果 Codex 正开着那个对话，修复会等你退出 Codex 后进行（菜单显示"历史修复待完成"）；也可以运行 `ccx repair` 手动重试。ccx 从不强行关闭 Codex，也不改它的数据库。
</details>

## How it works · 原理

```
 Claude Code              Codex                   Antigravity
 plugin + MCP + hook      plugin + MCP + hook     plugin + MCP + hook
 local session files      app-server API          local service + agentapi
        \                     |                     /
         \____________________|____________________/
                              |
                  ~/.ccx/pairs.json
               links + per-destination cursors
                              |
                   ⇄ menu bar + ccx CLI
```

Each pair of linked conversations keeps track of how much each has received from the other. Add another app and ccx fills in the remaining links, so each destination gets new progress without resending what it already has. Your next message triggers the sync. Saying “continue X from …” links the conversation you are in to X, but that conversation stays its own: handing it to a third app makes a new conversation there rather than reopening X’s. The ⇄ menu imports and links it in the chosen app. Claude, Codex and ZCode use native session imports; Antigravity starts with a condensed context message. Long history is condensed, and `read_session` can page through the rest.<br>
每对关联的会话都记录“对面已经收到多少”。又有一个 app 加入时，ccx 会补齐其余关联，让每个去向收到新进展，已收到的不重复发送。你发下一条消息时触发同步。说“从 … 接着 X 干”，会关联当前对话，但它仍是独立的对话：再转到第三个 app 时会新建对话，不会并入 X 在那边的对话。⇄ 菜单则在选定的 app 里导入并关联。Claude、Codex 和 ZCode 走原生会话导入，Antigravity 用一条压缩后的上下文消息开始。较长的历史会被压缩，其余内容可通过 `read_session` 分页补读。

## Updates · 更新

When a new release is published (checked every 3 hours), the ⇄ app installs it automatically and notifies you. You can switch this off in the menu, and then you get a notification and an "Update to x.y.z" item instead. `ccx update` does the same by hand.<br>
GitHub 上发布新版本后（每 3 小时检查一次），⇄ 菜单栏程序会自动安装并通知你。可以在菜单里关掉自动安装，关掉后只会收到通知，菜单里出现"更新到 x.y.z"。手动更新用 `ccx update`。

## Uninstall · 卸载

```bash
ccx uninstall          # remove the plugins, menu bar icon and `ccx` command · 移除插件、菜单栏图标和 ccx 命令
ccx uninstall --purge  # also delete link records in ~/.ccx · 同时删除 ~/.ccx 里的关联记录
```

## Development · 开发

```bash
git clone https://github.com/aaronwong1999/ccx && cd ccx
./install.sh --dev                      # install the plugin from this checkout · 从本地目录安装插件
python3 -m unittest discover -s tests   # needs none of the apps · 不需要安装任何一个 app
```

`plugins/ccx/` is the plugin, with both a `.claude-plugin` and a `.codex-plugin` manifest; `lib/ccx/` is the core in standard-library Python 3.9+, including the Antigravity adapter and plugin installer. `menubar/` is the Swift menu bar app. `magpie/` is the magpie plugin: the ZCode CLI provider (`zcode-cli.mjs`, `zcode-cli-core.mjs`, `zcode-cli-mcp.mjs`), its quota reader (`zcode-usage.mjs`, `zcode-credentials.mjs`) plus the `ccx_sessions` / `ccx_read` tools; its tests run with `bun test magpie`. Releases: [docs/RELEASING.md](docs/RELEASING.md).<br>
`plugins/ccx/` 是插件本体，同时带有 `.claude-plugin` 和 `.codex-plugin` 两套清单；`lib/ccx/` 是核心代码，含 Antigravity 适配器和插件安装逻辑，只用 Python 3.9+ 标准库。`menubar/` 是 Swift 写的菜单栏程序。`magpie/` 是 magpie 插件：ZCode CLI 供应商（`zcode-cli.mjs`、`zcode-cli-core.mjs`、`zcode-cli-mcp.mjs`）、额度读取（`zcode-usage.mjs`、`zcode-credentials.mjs`）以及 `ccx_sessions` / `ccx_read` 工具，测试用 `bun test magpie` 运行。发布流程见 [docs/RELEASING.md](docs/RELEASING.md)。

---

<p align="center">
  <b>If ccx kept your task moving, help the next person find it.</b><br>
  如果 ccx 帮你把任务接着做下去了，帮下一个人也找到它。
</p>

<p align="center">
  <a href="https://github.com/aaronwong1999/ccx/stargazers"><b>⭐ Star on GitHub · 点个 Star</b></a> ·
  <a href="https://x.com/aaron0x10"><b>Follow @aaron0x10 · 关注获取更新</b></a> ·
  <a href="https://x.com/intent/post?text=Claude%20Code%2C%20Codex%20or%20Antigravity%20hit%20its%20limit%3F%20ccx%20hands%20the%20task%20to%20another%20agent%20with%20the%20context%20intact.%20Keep%20going%20with%20Claude%2C%20OpenAI%20or%20Gemini.&url=https%3A%2F%2Fgithub.com%2Faaronwong1999%2Fccx"><b>Share on X · 分享到 X</b></a>
</p>

<p align="center">
  Feedback and ideas are welcome on X (<a href="https://x.com/aaron0x10">@aaron0x10</a>) or in <a href="https://github.com/aaronwong1999/ccx/issues">Issues</a>.<br>
  欢迎在 X（<a href="https://x.com/aaron0x10">@aaron0x10</a>）或 <a href="https://github.com/aaronwong1999/ccx/issues">Issues</a> 反馈和提建议。
</p>

<p align="center"><sub>MIT license · MIT 许可. ccx is an independent open-source project, not affiliated with Anthropic, OpenAI or Google. "Claude", "Claude Code", "Codex" and "Antigravity" are trademarks of their owners.<br>ccx 是独立的开源项目，与 Anthropic、OpenAI 和 Google 无关；"Claude"、"Claude Code"、"Codex" 和 "Antigravity" 是其各自所有者的商标。</sub></p>
