// The engine behind ccx's ZCode CLI provider: it runs `zcode -p` (the ZCode
// CLI's headless mode) with one isolated settings file per turn, reads its
// stream-json output, and turns it into OpenAI chat-completions answers for
// Magpie. zcode's own account sign-in is used as it is; no API key is read.
//
// A turn is one zcode process. When the model calls a client tool, the HTTP
// answer stops with finish_reason "tool_calls" while the zcode process stays
// alive waiting on an MCP tool call; that call is bridged to a local HTTP
// server (magpie/zcode-cli-mcp.mjs is the stdio MCP server zcode runs), and
// the next HTTP request (carrying the tool's result) wakes it up and streams
// the continuation from the same process.
import { spawn, spawnSync } from "node:child_process"
import { createHash, randomBytes, randomUUID } from "node:crypto"
import fs from "node:fs"
import http from "node:http"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"

export const PROVIDER_ID = "zcode-cli"
export const PROVIDER_NAME = "ZCode CLI"
export const NPM = "@ai-sdk/openai-compatible"
export const BASE_URL = "http://127.0.0.1:9/v1"

const PACKAGE_VERSION = (() => {
  try {
    return JSON.parse(fs.readFileSync(new URL("../package.json", import.meta.url), "utf8")).version || "0"
  } catch {
    return "0"
  }
})()
export { PACKAGE_VERSION }

export const CLI_INSTALL =
  "未找到 ZCode CLI（zcode）。请先安装 Node.js LTS（https://nodejs.org），再在「终端」运行：" +
  "npm install -g zcode-app-cli（项目 https://github.com/kingsword09/zcode-cli），" +
  "装好后运行 zcode login，再回 Magpie 点「登录」。Install docs: https://github.com/kingsword09/zcode-cli"

// INSTALL_MANUAL is what Magpie shows if its automatic install of the ZCode
// CLI fails (the auth.cli.manual hook, at most 300 characters).
export const INSTALL_MANUAL =
  "请先安装 Node.js LTS（https://nodejs.org），再在「终端」运行：npm install -g zcode-app-cli" +
  "（项目 https://github.com/kingsword09/zcode-cli）。装好后运行 zcode login，回 Magpie 点「登录」。"

// SIGNED_OUT_GUIDE is the failure of the "use this Mac's existing login"
// choice when credentials.json has no oauth entry yet. It fits Magpie's
// 500-character authorize-error limit and points at the browser choice.
export const SIGNED_OUT_GUIDE =
  "这台 Mac 上的 ZCode CLI 还没有登录。请重新点「登录」，选「在浏览器登录 ZCode / 智谱（BigModel·国内）」，" +
  "登录成功后会自动回到 Magpie；也可以在「终端」运行 zcode login 登录后，再回来点登录。" +
  " Not signed in yet: choose the browser sign-in option, or run `zcode login` in a terminal."

// The runtime ids zcode's built-in account providers know, with what the
// provider catalog (vendor/provider/zcode-builtin.json) says about each.
export const MODELS = {
  "glm-5.4": {
    id: "glm-5.4",
    name: "GLM-5.4",
    runtime: "GLM-5.4",
    context: 500_000,
    output: 128_000,
    efforts: ["low", "high", "max"],
    image: true,
  },
  "glm-5.3": {
    id: "glm-5.3",
    name: "GLM-5.3",
    runtime: "GLM-5.3",
    context: 500_000,
    output: 128_000,
    efforts: ["low", "high", "max"],
    image: false,
  },
  "glm-5.3-flash": {
    id: "glm-5.3-flash",
    name: "GLM-5.3-Flash",
    runtime: "GLM-5.3-Flash",
    context: 1_000_000,
    output: 128_000,
    efforts: ["low", "high", "max"],
    image: true,
  },
  "glm-5.2": {
    id: "glm-5.2",
    name: "GLM-5.2",
    runtime: "GLM-5.2",
    context: 1_000_000,
    output: 128_000,
    efforts: ["disabled", "high", "max"],
    image: false,
  },
  "glm-5-turbo": {
    id: "glm-5-turbo",
    name: "GLM-5-Turbo",
    runtime: "GLM-5-Turbo",
    context: 200_000,
    output: 64_000,
    efforts: ["disabled", "enabled"],
    image: false,
  },
}

export const MODEL_LIST = Object.values(MODELS)

// contextText is a context window as Magpie's model chips show it: 1M,
// 500K, 200K. Magpie's own context badge only marks 1M+, so ccx puts the
// number in the model's display name for every model.
export function contextText(n) {
  if (!(Number(n) > 0)) return ""
  if (n >= 1_000_000) {
    const v = n / 1_000_000
    return `${Number.isInteger(v) ? v : Number(v.toFixed(1))}M`
  }
  if (n >= 1000) {
    const v = n / 1000
    return `${Number.isInteger(v) ? v : Number(v.toFixed(1))}K`
  }
  return String(n)
}

export function displayModelName(model) {
  const c = contextText(model?.context)
  return c ? `${model.name} · 上下文 ${c}` : String(model?.name || "")
}

// Which built-in account providers serve which runtime model (from the
// provider catalog's builtinProviderModelRules). A provider is addressed as
// account:<family>-<plan>.
const PLAN_MODELS = {
  "individual-coding-plan": ["GLM-5.4", "GLM-5.3", "GLM-5.3-Flash", "GLM-5.2", "GLM-5-Turbo"],
  "team-coding-plan": ["GLM-5.4", "GLM-5.3", "GLM-5.3-Flash", "GLM-5.2", "GLM-5-Turbo"],
  "start-plan": ["GLM-5.4", "GLM-5.3-Flash", "GLM-5.2", "GLM-5-Turbo"],
  "offpeak-idle-plan": ["GLM-5.3", "GLM-5.3-Flash"],
  "highspeed-card": ["GLM-5.3", "GLM-5.3-Flash"],
}
const PLAN_ORDER = ["individual-coding-plan", "team-coding-plan", "start-plan", "offpeak-idle-plan", "highspeed-card"]
const FAMILIES = ["bigmodel", "zai"]

// zcode's built-in tools are removed for every prompt: the model can only
// reply with text or call the client's own tools (offered through the caller
// MCP server). The session tools come from zcode's plugin layer, which is
// disabled too; listing them here is a second lock.
const BUILTIN_TOOLS = [
  "Agent", "AskUserQuestion", "Bash", "CronCreate", "CronDelete", "CronList", "CronUpdate", "Edit",
  "EnterPlanMode", "EnterWorktree", "ExitPlanMode", "ExitWorktree", "Glob", "Grep", "LSP", "NotebookEdit",
  "Read", "ScheduleWakeup", "SendMessage", "Skill", "TaskCreate", "TaskGet", "TaskList", "TaskOutput",
  "TaskStop", "TaskUpdate", "TodoRead", "TodoWrite", "ToolSearch", "WaitForMcpServers", "WebFetch",
  "WebSearch", "Workflow", "Write", "ListSessions", "ReadSession", "CreateSession", "ForkSession",
  "SendToSession", "WaitSessions", "InterruptSession", "RenameSession", "ListModels",
]
export const DISALLOWED_TOOLS = BUILTIN_TOOLS

const SUPPRESSED_BUILTINS = [
  "browser-use@zcode-plugins-official",
  "image-search@zcode-plugins-official",
  "documents@zcode-plugins-official",
  "pdf@zcode-plugins-official",
  "presentations@zcode-plugins-official",
  "spreadsheets@zcode-plugins-official",
  "node-repl-host@zcode-plugins-official",
  "skill-creator@zcode-plugins-official",
  "plugin-creator@zcode-plugins-official",
  "zcode-guide@zcode-plugins-official",
  "zcode-site@zcode-plugins-official",
]

const AGENTS_MD = `# ccx ZCode CLI workspace

This folder is a scratch workspace for requests relayed from Magpie through ccx's ZCode CLI provider.
The prompt contains the whole conversation. Answer the last user message directly, as the assistant.
Do not explore files, run commands, or mention this workspace, these instructions, or tool/permission setup.
If tools are offered to you, they belong to the caller: call them only when the task needs them.
`

const MAX_ATTACH_BYTES = 25 * 1024 * 1024
const MAX_BRIDGE_BODY = 16 * 1024 * 1024
const SESSION_TTL_MS = 14 * 24 * 3600 * 1000
const SESSION_MAX = 400
const PROVIDER_TTL_MS = 60 * 24 * 3600 * 1000

const MCP_SERVER_NAME = "caller"
const MCP_PREFIX = `mcp__${MCP_SERVER_NAME}__`

const MCP_SCRIPT = () => fileURLToPath(new URL("./zcode-cli-mcp.mjs", import.meta.url))

// ------------------------------------------------------------------ helpers

export function isAbortError(e) {
  return !!e && (e.name === "AbortError" || e.code === "ABORT_ERR" || e.name === "TimeoutError")
}

function abortError(signal) {
  const reason = signal && signal.reason
  if (reason instanceof Error) return reason
  const e = new Error("The request was aborted")
  e.name = "AbortError"
  return e
}

export function requestError(message, { status = 500, type = "server_error", code, ...rest } = {}) {
  const e = new Error(message)
  Object.assign(e, { status, type, code: code || undefined, structured: true }, rest)
  return e
}

function intEnv(env, name, fallback) {
  const n = Number(env && env[name])
  return Number.isFinite(n) && n > 0 ? Math.trunc(n) : fallback
}

export function startTimeout(env = process.env) {
  return intEnv(env, "CCX_ZCODE_CLI_START_TIMEOUT_MS", 120_000)
}

export function parkTtl(env = process.env) {
  return intEnv(env, "CCX_ZCODE_CLI_PARK_TTL_MS", 30 * 60 * 1000)
}

export function stableJson(value) {
  const sort = (v) => {
    if (Array.isArray(v)) return v.map(sort)
    if (v && typeof v === "object") {
      const out = {}
      for (const k of Object.keys(v).sort()) out[k] = sort(v[k])
      return out
    }
    return v
  }
  try {
    return JSON.stringify(sort(value))
  } catch {
    return String(value)
  }
}

function executable(p) {
  try {
    const st = fs.statSync(p)
    if (!st.isFile()) return false
    fs.accessSync(p, fs.constants.X_OK)
    return true
  } catch {
    return false
  }
}

function nvmBins(home, bin) {
  const roots = [
    path.join(home, ".nvm", "versions", "node"),
    path.join(home, ".fnm", "node-versions"),
    path.join(home, ".local", "share", "fnm", "node-versions"),
  ]
  const out = []
  for (const root of roots) {
    let names = []
    try {
      names = fs.readdirSync(root)
    } catch {
      continue
    }
    names.sort((a, b) => versionKey(b) - versionKey(a))
    for (const n of names) {
      out.push(path.join(root, n, "bin", bin), path.join(root, n, "installation", "bin", bin))
    }
  }
  return out
}

function versionKey(v) {
  const m = String(v).match(/\d+/g)
  if (!m) return 0
  return m.slice(0, 3).reduce((acc, n) => acc * 1000 + Math.min(999, Number(n) || 0), 0)
}

// findZcodeCli looks where installs put the CLI: CCX_ZCODE_CLI / ZCODE_CLI_BIN
// first (tests and custom installs), the PATH, nvm/fnm, then the usual places.
// A zcode path found by installZcodeCli (for example under a custom npm
// prefix) is remembered here too.
let discoveredCli = ""
export function resetDiscoveredCliForTests() {
  discoveredCli = ""
}
export function findZcodeCli(env = process.env) {
  const explicit = env.CCX_ZCODE_CLI || env.ZCODE_CLI_BIN
  if (explicit) return executable(explicit) ? explicit : null
  const home = env.HOME || os.homedir()
  const dirs = [
    ...String(env.PATH || "").split(path.delimiter).filter(Boolean),
    path.join(home, ".local", "bin"),
    path.join(home, ".bun", "bin"),
    path.join(home, ".volta", "bin"),
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
  ]
  // nvmBins yields full file paths, the PATH dirs need "zcode" appended.
  const candidates = [...dirs.map((d) => path.join(d, "zcode")), ...nvmBins(home, "zcode")]
  if (discoveredCli) candidates.push(discoveredCli)
  for (const p of candidates) if (executable(p)) return p
  return null
}

// findNpm looks for the npm that belongs to the Node.js install findNode
// uses, then PATH, nvm/fnm and the usual places.
export function findNpm(env = process.env) {
  const explicit = env.CCX_ZCODE_NPM
  if (explicit) return executable(explicit) ? explicit : null
  const home = env.HOME || os.homedir()
  const names = process.platform === "win32" ? ["npm.cmd", "npm.exe", "npm"] : ["npm"]
  const dirs = []
  const node = findNode(env)
  if (node) dirs.push(path.dirname(node))
  dirs.push(...String(env.PATH || "").split(path.delimiter).filter(Boolean), path.join(home, ".local", "bin"), path.join(home, ".volta", "bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")
  const candidates = []
  for (const d of dirs) for (const n of names) candidates.push(path.join(d, n))
  for (const n of names) candidates.push(...nvmBins(home, n))
  for (const p of candidates) if (executable(p)) return p
  return null
}

// findKeyringModule locates @napi-rs/keyring bundled with the zcode npm
// package (the module zcode itself reads its keychain item with). Walking up
// from the CLI's real path covers both npm's global lib/node_modules layout
// and local checkouts.
export function findKeyringModule(cli) {
  if (!cli) return ""
  try {
    let dir = path.dirname(fs.realpathSync(cli))
    for (let i = 0; i < 12; i++) {
      const candidate = path.join(dir, "node_modules", "@napi-rs", "keyring", "index.js")
      if (fs.existsSync(candidate)) return candidate
      const parent = path.dirname(dir)
      if (parent === dir) break
      dir = parent
    }
  } catch {}
  return ""
}

function semverOrder(a, b) {
  const [x, y] = [a, b].map((v) => String(v).split(".").map((n) => Number(n) || 0))
  return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]
}

const SEMVER = /^\d+\.\d+\.\d+$/
const FALLBACK_APP_VERSION = "4.2.1"

// zcodeAppVersion is the version the quota endpoints are asked as. ZCode
// gates Start Plan billing by app_version: the version of the ZCode runtime
// installed here, else ZCode.app's Info.plist, else the tested default.
export function zcodeAppVersion(env = process.env) {
  const forced = String(env.CCX_ZCODE_APP_VERSION || env.ZCODE_APP_VERSION || "").trim()
  if (SEMVER.test(forced)) return forced
  const root = path.join(zcodeHome(env), "runtime", "provider")
  try {
    const found = fs.readdirSync(root).flatMap((d) => {
      try {
        return fs.readdirSync(path.join(root, d))
      } catch {
        return []
      }
    })
    const versions = found.filter((n) => SEMVER.test(n)).sort(semverOrder)
    if (versions.length) {
      const top = versions.at(-1)
      if (semverOrder(top, FALLBACK_APP_VERSION) >= 0) return top
    }
  } catch {}
  if (process.platform === "darwin") {
    for (const app of ["/Applications/ZCode.app", path.join(env.HOME || os.homedir(), "Applications", "ZCode.app")]) {
      const plist = path.join(app, "Contents", "Info.plist")
      if (!fs.existsSync(plist)) continue
      try {
        const r = spawnSync("/usr/bin/plutil", ["-extract", "CFBundleShortVersionString", "raw", plist], { encoding: "utf8", timeout: 1500 })
        const v = String(r.stdout || "").trim()
        if (r.status === 0 && SEMVER.test(v)) return v
      } catch {}
    }
  }
  return FALLBACK_APP_VERSION
}

function uuidFromSeed(seed) {
  const h = createHash("sha256").update(seed).digest("hex")
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-4${h.slice(13, 16)}-${((parseInt(h[16], 16) & 3) | 8).toString(16)}${h.slice(17, 20)}-${h.slice(20, 32)}`
}

// zcodeDeviceMid is the machine id ZCode sends as X-Device-Mid: the one the
// ZCode CLI saved when it onboarded, else a stable id derived from this login.
export function zcodeDeviceMid(env = process.env) {
  try {
    const record = JSON.parse(fs.readFileSync(path.join(zcodeHome(env), "v2", "onboarding-record.json"), "utf8"))
    if (record && typeof record.deviceMid === "string" && record.deviceMid.trim()) return record.deviceMid.trim()
  } catch {}
  return uuidFromSeed(`zcode-cli-device\0${accountId(env)}`)
}

function childEnvWithNode(env, node) {
  const out = { ...env }
  const dir = node ? path.dirname(node) : ""
  const have = String(env.PATH || "")
  if (dir && !have.split(path.delimiter).includes(dir)) out.PATH = have ? `${dir}${path.delimiter}${have}` : dir
  return out
}

function tailText(s, n = 400) {
  const t = String(s || "").replace(/\u001b\[[0-9;?]*[ -/]*[@-~]/g, "").replace(/\s+/g, " ").trim()
  return t.length > n ? "…" + t.slice(-n) : t
}

// installZcodeCli installs the ZCode CLI with npm, for Magpie's auth.cli
// hook (it runs this when installed() says the CLI is missing). Resolves
// once `zcode` exists; throws a short, actionable message otherwise.
export function installZcodeCli(env = process.env, { signal, spawnImpl = spawn } = {}) {
  const npm = findNpm(env)
  if (!npm) {
    return Promise.reject(new Error("未找到 npm：请先安装 Node.js LTS（https://nodejs.org），装好后回到 Magpie 再点「登录」。"))
  }
  const node = findNode(env)
  const args = ["install", "-g", "zcode-app-cli", "--no-audit", "--no-fund"]
  return new Promise((resolve, reject) => {
    let child
    try {
      child = spawnImpl(npm, args, {
        env: childEnvWithNode(env, node),
        stdio: ["ignore", "pipe", "pipe"],
        shell: process.platform === "win32" && /\.(cmd|bat)$/i.test(npm),
      })
    } catch (e) {
      reject(new Error(`无法启动 npm：${e?.message || e}`))
      return
    }
    let output = ""
    let finished = false
    const timer = setTimeout(() => {
      if (finished) return
      finished = true
      try { child.kill("SIGTERM") } catch {}
      reject(new Error("安装 ZCode CLI 超时（npm install -g zcode-app-cli 超过 4 分钟），请在终端手动运行：npm install -g zcode-app-cli"))
    }, 240_000)
    const onAbort = () => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      try { child.kill("SIGTERM") } catch {}
      reject(new Error("安装 ZCode CLI 已取消"))
    }
    if (signal) {
      if (signal.aborted) return onAbort()
      signal.addEventListener("abort", onAbort, { once: true })
    }
    const add = (d) => {
      output = (output + String(d)).slice(-8000)
    }
    child.stdout?.on("data", add)
    child.stderr?.on("data", add)
    child.on("error", (e) => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      reject(new Error(`无法启动 npm：${e?.message || e}`))
    })
    child.on("exit", (code) => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      if (signal) signal.removeEventListener("abort", onAbort)
      if (code !== 0) {
        const tail = tailText(output, 300)
        reject(new Error(`npm install -g zcode-app-cli 失败（退出码 ${code ?? "?"}）${tail ? `：${tail}` : ""}。若提示权限不足，请在终端运行：sudo npm install -g zcode-app-cli`))
        return
      }
      if (findZcodeCli(env)) {
        resolve()
        return
      }
      // npm's global prefix can be somewhere findZcodeCli does not scan
      // (a custom ~/.npmrc prefix). Ask npm where it put the bin.
      try {
        const p = spawnSync(npm, ["prefix", "-g"], { env: childEnvWithNode(env, node), encoding: "utf8", timeout: 5000 })
        const prefix = String(p.stdout || "").trim()
        const bin = prefix ? (process.platform === "win32" ? path.join(prefix, "zcode.cmd") : path.join(prefix, "bin", "zcode")) : ""
        if (bin && executable(bin)) {
          discoveredCli = bin
          resolve()
          return
        }
      } catch {}
      reject(new Error("npm 安装完成，但没有找到 zcode 可执行文件。请确认 Node.js 的全局 bin 目录在 PATH 中，或手动运行：npm install -g zcode-app-cli"))
    })
  })
}

function cleanOutput(s) {
  return String(s || "").replace(/\u001b\[[0-9;?]*[ -/]*[@-~]/g, "").replace(/\s+/g, " ").trim()
}

// startZcodeCliLogin runs `zcode login --no-browser <region>` and resolves
// once the CLI prints the sign-in URL. The returned child keeps polling in
// the background: `done` resolves with its exit code once the browser flow
// finishes, and `cancel()` kills it. Used by the plugin's browser sign-in
// method; no secret is read or printed here.
export function startZcodeCliLogin(region, env = process.env, { signal, spawnImpl = spawn, urlTimeoutMs = 30_000, loginTimeoutMs = 300_000 } = {}) {
  return new Promise((resolve, reject) => {
    const cli = findZcodeCli(env)
    if (!cli) {
      reject(new Error(CLI_INSTALL))
      return
    }
    const node = findNode(env)
    const site = region === "zai" ? "zai" : "bigmodel"
    let child
    try {
      child = spawnImpl(cli, ["login", "--no-browser", site], {
        env: childEnvWithNode(env, node),
        stdio: ["ignore", "pipe", "pipe"],
        shell: process.platform === "win32" && /\.(cmd|bat)$/i.test(cli),
      })
    } catch (e) {
      reject(new Error(`无法启动 zcode login：${e?.message || e}`))
      return
    }
    let out = ""
    let settled = false
    let doneSettled = false
    let resolveDone
    let rejectDone
    const done = new Promise((res, rej) => {
      resolveDone = res
      rejectDone = rej
    })
    // If nothing awaits `done` (for example an early failure) it must not
    // become an unhandled rejection.
    done.catch(() => {})
    const kill = () => {
      try { child.kill("SIGTERM") } catch {}
      const t = setTimeout(() => {
        try { if (child.exitCode === null) child.kill("SIGKILL") } catch {}
      }, 1500)
      if (typeof t.unref === "function") t.unref()
    }
    const finishDone = (fn, value) => {
      if (doneSettled) return
      doneSettled = true
      fn(value)
    }
    let urlTimer = null
    const cleanupUrlWait = () => {
      if (urlTimer) clearTimeout(urlTimer)
      urlTimer = null
      if (signal) signal.removeEventListener("abort", onAbort)
    }
    const failStart = (err) => {
      if (settled) return
      settled = true
      cleanupUrlWait()
      finishDone(rejectDone, err)
      reject(err)
    }
    const onAbort = () => {
      kill()
      failStart(Object.assign(new Error("登录 ZCode 已取消"), { name: "AbortError" }))
    }
    if (signal) {
      if (signal.aborted) return onAbort()
      signal.addEventListener("abort", onAbort, { once: true })
    }
    urlTimer = setTimeout(() => {
      kill()
      failStart(new Error("zcode login 没有返回登录链接（超时）。请在「终端」运行 zcode login 试试。"))
    }, urlTimeoutMs)

    const scan = () => {
      if (settled) return
      const text = cleanOutput(out)
      const m = /https?:\/\/[^\s"'<>]+/.exec(text)
      if (!m) return
      settled = true
      cleanupUrlWait()
      const url = m[0]
      let loginTimer = null
      if (loginTimeoutMs > 0) {
        loginTimer = setTimeout(() => {
          kill()
          finishDone(rejectDone, new Error("登录超时（5 分钟）。请重新点「登录」再试一次，或在「终端」运行 zcode login。"))
        }, loginTimeoutMs)
      }
      child.once("exit", (code) => {
        if (loginTimer) clearTimeout(loginTimer)
        if (code === 0) finishDone(resolveDone, { code: 0 })
        else finishDone(rejectDone, new Error(`zcode login 未完成（退出码 ${code ?? "?"}）${tailText(out, 180) ? `：${tailText(out, 180)}` : ""}`))
      })
      resolve({
        url,
        site,
        child,
        done,
        cancel: () => {
          kill()
          finishDone(rejectDone, Object.assign(new Error("登录 ZCode 已取消"), { name: "AbortError" }))
        },
      })
    }
    const add = (d) => {
      out = (out + String(d)).slice(-8000)
      scan()
    }
    child.stdout?.on("data", add)
    child.stderr?.on("data", add)
    child.on("error", (e) => {
      failStart(new Error(`无法启动 zcode login：${e?.message || e}`))
    })
    child.on("exit", (code) => {
      // URL never arrived and the process already ended: surface why now
      if (!settled) {
        failStart(new Error(`zcode login 启动失败（退出码 ${code ?? "?"}）${tailText(out, 300) ? `：${tailText(out, 300)}` : ""}`))
      }
    })
  })
}

// findNode finds the Node.js the zcode launcher and the MCP server need. It
// is usually beside the zcode binary (nvm puts node and zcode in one bin).
export function findNode(env = process.env) {
  const explicit = env.CCX_ZCODE_CLI_NODE
  if (explicit && executable(explicit)) return explicit
  const home = env.HOME || os.homedir()
  const candidates = []
  const cli = findZcodeCli(env)
  if (cli) candidates.push(path.join(path.dirname(cli), "node"))
  for (const d of String(env.PATH || "").split(path.delimiter).filter(Boolean)) candidates.push(path.join(d, "node"))
  candidates.push(...nvmBins(home, "node"))
  candidates.push(
    path.join(home, ".local", "bin", "node"),
    path.join(home, ".volta", "bin", "node"),
    path.join(home, ".bun", "bin", "node"),
    "/opt/homebrew/bin/node",
    "/usr/local/bin/node",
    "/usr/bin/node",
  )
  for (const p of candidates) if (executable(p)) return p
  return null
}

export function nodeCommand(env = process.env) {
  const node = findNode(env)
  if (node) return node
  const exe = process.execPath
  if (exe && /^(node|bun)(\.exe)?$/i.test(path.basename(exe))) return exe
  return "node"
}

export function zcodeHome(env = process.env) {
  const h = env.ZCODE_HOME
  if (h && path.isAbsolute(h)) return h
  return path.join(env.HOME || os.homedir(), ".zcode")
}

export function credentialsPath(env = process.env) {
  if (env.ZCODE_CLI_CREDENTIALS_FILE) return env.ZCODE_CLI_CREDENTIALS_FILE
  return path.join(zcodeHome(env), "v2", "credentials.json")
}

// credentialsInfo says whether the ZCode CLI's own sign-in is on this Mac.
// It only reads the credential file's keys; it never decrypts a value (that
// is what makes macOS ask for the keychain password, and only zcode should).
export function credentialsInfo(env = process.env) {
  const file = credentialsPath(env)
  let db = null
  try {
    db = JSON.parse(fs.readFileSync(file, "utf8"))
  } catch {}
  const keys = db && typeof db === "object" ? Object.keys(db) : []
  const signedIn = keys.some((k) => k.startsWith("oauth:") || k === "zcodejwttoken" || k === "zcodejwt")
  return { file, exists: !!db, keys, signedIn }
}

export function accountId(env = process.env) {
  const h = createHash("sha256").update(path.resolve(credentialsPath(env))).digest("hex")
  return `zcode-cli-${h.slice(0, 12)}`
}

// familyOrder says which ZCode login family (BigModel or Z.ai) the saved
// credentials look like, so its providers are tried first.
export function familyOrder(env = process.env) {
  const order = []
  let raw = ""
  try {
    raw = fs.readFileSync(credentialsPath(env), "utf8")
  } catch {}
  if (/"oauth:zai_cn:|"oauth:linked_bigmodel|"oauth:bigmodel|bigmodel\.cn/i.test(raw)) order.push("bigmodel")
  if (/"oauth:zai:(?!_)|"oauth:zai_|"oauth:z\.ai/i.test(raw)) order.push("zai")
  for (const f of FAMILIES) if (!order.includes(f)) order.push(f)
  return order
}

// logHints reads the providers zcode used lately from its JSONL log; the one
// that worked for this login is usually the first candidate to try.
export function logHints(env = process.env) {
  const dir = path.join(zcodeHome(env), "cli", "log")
  let names = []
  try {
    names = fs
      .readdirSync(dir)
      .filter((n) => /^zcode-\d{4}-\d{2}-\d{2}\.jsonl$/.test(n))
      .sort()
      .reverse()
      .slice(0, 2)
  } catch {
    return []
  }
  const out = []
  for (const n of names) {
    try {
      const file = path.join(dir, n)
      const st = fs.statSync(file)
      const size = Math.min(st.size, 256 * 1024)
      if (size <= 0) continue
      const fd = fs.openSync(file, "r")
      const buf = Buffer.alloc(size)
      fs.readSync(fd, buf, 0, size, st.size - size)
      fs.closeSync(fd)
      const text = buf.toString("utf8")
      const re = /"providerId"\s*:\s*"(account:[a-z0-9-]+)"/g
      const seq = []
      let m
      while ((m = re.exec(text))) seq.push(m[1])
      for (const id of seq.reverse()) if (!out.includes(id)) out.push(id)
    } catch {}
  }
  return out.slice(0, 8)
}

export function stateRoot(env = process.env) {
  const own = env.CCX_ZCODE_CLI_HOME
  if (own && path.isAbsolute(own)) return own
  const ccx = env.CCX_HOME && path.isAbsolute(env.CCX_HOME) ? env.CCX_HOME : path.join(env.HOME || os.homedir(), ".ccx")
  return path.join(ccx, "zcode-cli-magpie")
}

function tmpRoot(env) {
  const dir = path.join(stateRoot(env), "tmp")
  fs.mkdirSync(dir, { recursive: true })
  return dir
}

export function workDir(env = process.env) {
  const dir = path.join(stateRoot(env), "work")
  fs.mkdirSync(dir, { recursive: true })
  const agents = path.join(dir, "AGENTS.md")
  try {
    if (!fs.existsSync(agents)) fs.writeFileSync(agents, AGENTS_MD)
  } catch {}
  return dir
}

// ------------------------------------------------------------ stores (json)

function readJson(file, fallback) {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"))
  } catch {
    return fallback
  }
}

function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), { mode: 0o600 })
  fs.renameSync(tmp, file)
}

function sessionsFile(env) {
  return path.join(stateRoot(env), "sessions.json")
}
function providersFile(env) {
  return path.join(stateRoot(env), "providers.json")
}

export function lookupSession(root, key) {
  const db = readJson(path.join(root, "sessions.json"), null)
  const e = db && db.sessions && db.sessions[key]
  if (!e || typeof e.sessionId !== "string" || !e.sessionId) return null
  if (Date.now() - (Number(e.at) || 0) > SESSION_TTL_MS) return null
  return e
}

export function saveSession(root, key, entry) {
  const file = path.join(root, "sessions.json")
  const db = readJson(file, null) || { version: 1, sessions: {} }
  const sessions = db.sessions && typeof db.sessions === "object" ? db.sessions : {}
  sessions[key] = entry
  const keys = Object.keys(sessions)
  if (keys.length > SESSION_MAX) {
    keys.sort((a, b) => (Number(sessions[a].at) || 0) - (Number(sessions[b].at) || 0))
    for (const k of keys.slice(0, keys.length - SESSION_MAX)) delete sessions[k]
  }
  const now = Date.now()
  for (const k of Object.keys(sessions)) if (now - (Number(sessions[k].at) || 0) > SESSION_TTL_MS) delete sessions[k]
  try {
    writeJson(file, { version: 1, sessions })
  } catch {}
}

export function forgetSession(root, key) {
  const file = path.join(root, "sessions.json")
  const db = readJson(file, null)
  if (!db || !db.sessions || !(key in db.sessions)) return
  delete db.sessions[key]
  try {
    writeJson(file, db)
  } catch {}
}

export function cachedProvider(root, runtime) {
  const db = readJson(path.join(root, "providers.json"), null)
  const e = db && db.providers && db.providers[runtime]
  if (!e || typeof e.provider !== "string") return null
  if (Date.now() - (Number(e.at) || 0) > PROVIDER_TTL_MS) return null
  return e.provider
}

export function rememberProvider(root, runtime, provider) {
  const file = path.join(root, "providers.json")
  const db = readJson(file, null) || { version: 1, providers: {} }
  const providers = db.providers && typeof db.providers === "object" ? db.providers : {}
  const prev = providers[runtime]
  if (prev && prev.provider === provider && Date.now() - (Number(prev.at) || 0) < 60_000) return
  providers[runtime] = { provider, at: Date.now() }
  try {
    writeJson(file, { version: 1, providers })
  } catch {}
}

export function forgetProvider(root, runtime, provider) {
  const file = path.join(root, "providers.json")
  const db = readJson(file, null)
  if (!db || !db.providers) return
  if (provider && db.providers[runtime] && db.providers[runtime].provider !== provider) return
  delete db.providers[runtime]
  try {
    writeJson(file, db)
  } catch {}
}

export function candidatesFor(runtime, env = process.env) {
  const override = String(env.CCX_ZCODE_CLI_MODEL_OVERRIDE || "").trim()
  if (override) {
    const i = override.lastIndexOf("/")
    if (i > 0) return [{ providerId: override.slice(0, i), runtimeModel: override.slice(i + 1), override: true }]
    return [{ providerId: override, runtimeModel: runtime, override: true }]
  }
  const root = stateRoot(env)
  const cached = cachedProvider(root, runtime)
  const hints = logHints(env)
  const families = familyOrder(env)
  const possible = []
  for (const fam of families) {
    for (const plan of PLAN_ORDER) {
      if (!(PLAN_MODELS[plan] || []).includes(runtime)) continue
      possible.push(`account:${fam}-${plan}`)
    }
  }
  const ordered = []
  const push = (id) => {
    if (id && possible.includes(id) && !ordered.includes(id)) ordered.push(id)
  }
  push(cached)
  for (const h of hints) push(h)
  for (const id of possible) push(id)
  return ordered.map((providerId) => ({ providerId, runtimeModel: runtime }))
}

// --------------------------------------------------------- models & request

export function lookupModel(model) {
  if (typeof model !== "string") return null
  let s = model.trim()
  if (s.toLowerCase().startsWith(`${PROVIDER_ID}/`)) s = s.slice(PROVIDER_ID.length + 1)
  const low = s.toLowerCase()
  for (const m of MODEL_LIST) {
    if (low === m.id || low === m.name.toLowerCase() || low === m.runtime.toLowerCase() || low === displayModelName(m).toLowerCase()) return m
  }
  return null
}

export function modelMap() {
  const out = {}
  for (const m of MODEL_LIST) {
    const variants = {}
    for (const e of m.efforts) variants[e] = { reasoningEffort: e }
    out[m.id] = {
      id: m.id,
      name: displayModelName(m),
      providerID: PROVIDER_ID,
      npm: NPM,
      api: { id: m.id, url: BASE_URL, npm: NPM },
      limit: { context: m.context, output: m.output },
      reasoning: true,
      variants,
      tool_call: true,
      attachment: m.image,
      modalities: { input: m.image ? ["text", "image"] : ["text"], output: ["text"] },
      cost: { input: 0, output: 0, cache_read: 0, cache_write: 0 },
    }
  }
  return out
}

const EFFORT_ALIASES = {
  minimal: "low",
  low: "low",
  medium: "high",
  high: "high",
  xhigh: "max",
  max: "max",
  none: "disabled",
  off: "disabled",
  disabled: "disabled",
  enabled: "enabled",
}
// When a model has no exact level, the next closest one it does have.
const EFFORT_FALLBACK = {
  low: ["low", "high", "max", "enabled", "disabled"],
  high: ["high", "max", "low", "enabled", "disabled"],
  max: ["max", "high", "low", "enabled", "disabled"],
  disabled: ["disabled", "low", "high", "enabled", "max"],
  enabled: ["enabled", "high", "low", "max", "disabled"],
}

export function resolveEffort(headers, body, def) {
  let raw = ""
  try {
    raw = (headers && headers.get && headers.get("x-magpie-effort")) || ""
  } catch {}
  if (!raw) raw = body?.reasoning_effort || body?.reasoning?.effort || ""
  raw = String(raw || "").trim().toLowerCase()
  if (!raw || raw === "auto") return null
  const allowed = def?.efforts || []
  if (allowed.includes(raw)) return raw
  const mapped = EFFORT_ALIASES[raw] || raw
  if (allowed.includes(mapped)) return mapped
  for (const level of EFFORT_FALLBACK[mapped] || []) if (allowed.includes(level)) return level
  return null
}

// requestTools turns OpenAI function tools into the tool list the caller MCP
// server offers, with names MCP accepts.
export function requestTools(body) {
  const tools = Array.isArray(body?.tools) ? body.tools : []
  const choice = body?.tool_choice
  if (!tools.length || choice === "none") return []
  let list = tools
  if (choice && typeof choice === "object" && choice.type === "function" && choice.function?.name) {
    const want = String(choice.function.name)
    list = tools.filter((t) => String((t.function ?? t)?.name || "") === want)
  }
  const used = new Set()
  const out = []
  for (const t of list) {
    const fn = t && (t.function ?? t)
    const original = String(fn?.name || "")
    if (!original) continue
    const base = original.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 48) || "tool"
    let name = base
    let n = 2
    while (used.has(name)) name = `${base.slice(0, 44)}_${n++}`
    used.add(name)
    const inputSchema =
      fn?.parameters && typeof fn.parameters === "object" && !Array.isArray(fn.parameters)
        ? fn.parameters
        : { type: "object", properties: {} }
    out.push({ name, original, description: String(fn?.description || ""), inputSchema })
  }
  return out
}

// -------------------------------------------------------------- text parts

function parseDataUrl(url) {
  const m = /^data:([^;,]*)((?:;[^,]*)*),([\s\S]*)$/i.exec(String(url))
  if (!m) return null
  const mime = (m[1] || "application/octet-stream").trim()
  const isB64 = /;base64/i.test(m[2] || "")
  try {
    const buf = isB64 ? Buffer.from(m[3], "base64") : Buffer.from(decodeURIComponent(m[3]), "utf8")
    return { mime, buf }
  } catch {
    return null
  }
}

function extForMime(mime) {
  const m = String(mime || "").toLowerCase()
  if (m.includes("png")) return ".png"
  if (m.includes("jpeg") || m.includes("jpg")) return ".jpg"
  if (m.includes("webp")) return ".webp"
  if (m.includes("gif")) return ".gif"
  if (m.includes("pdf")) return ".pdf"
  if (m.includes("svg")) return ".svg"
  return ".bin"
}

// contentParts reads string, OpenAI and Anthropic shaped content into text
// parts and file parts ({ data } or { url }).
export function contentParts(content) {
  const out = []
  if (content === undefined || content === null) return out
  if (typeof content === "string") {
    out.push({ type: "text", text: content })
    return out
  }
  if (!Array.isArray(content)) {
    try {
      out.push({ type: "text", text: JSON.stringify(content) })
    } catch {}
    return out
  }
  for (const part of content) {
    if (part === null || part === undefined) continue
    if (typeof part === "string") {
      out.push({ type: "text", text: part })
      continue
    }
    if (typeof part !== "object") continue
    const t = String(part.type || "")
    if (t === "text" || t === "input_text" || t === "output_text") {
      out.push({ type: "text", text: String(part.text ?? "") })
      continue
    }
    if (t === "reasoning" || t === "thinking" || t === "redacted_thinking") continue
    if (t === "image_url" || t === "input_image") {
      const url = typeof part.image_url === "string" ? part.image_url : part.image_url?.url ?? part.url ?? part.image
      if (typeof url === "string" && url) out.push({ type: "file", file: { url } })
      continue
    }
    if (t === "image") {
      const src = part.source || {}
      if (src.type === "base64" || src.data || part.data) {
        out.push({ type: "file", file: { data: src.data ?? part.data, mime: src.media_type || part.mimeType || part.mime_type } })
      } else if (src.type === "url" || src.url) {
        out.push({ type: "file", file: { url: src.url } })
      }
      continue
    }
    if (t === "file" || t === "input_file") {
      const data = part.data ?? part.file_data ?? part.source?.data
      const url = part.url ?? part.file_url ?? part.source?.url
      const mime = part.mediaType || part.mime_type || part.mime || part.source?.media_type
      if (typeof data === "string" && data) out.push({ type: "file", file: { data, mime } })
      else if (typeof url === "string" && url) out.push({ type: "file", file: { url, mime } })
      continue
    }
  }
  return out
}

export function textOfContent(content) {
  const parts = contentParts(content)
  const texts = []
  const files = []
  for (const p of parts) {
    if (p.type === "text") texts.push(p.text)
    else if (p.type === "file" && p.file) files.push(p.file)
  }
  return { text: texts.join("\n"), files }
}

async function materializeAttachments(messages, dir, env) {
  const files = []
  for (const m of messages) for (const f of textOfContent(m?.content).files) files.push(f)
  if (!files.length) return []
  fs.mkdirSync(dir, { recursive: true })
  const out = []
  let n = 0
  for (const f of files) {
    try {
      let buf = null
      let mime = f.mime || ""
      if (typeof f.data === "string" && f.data) {
        if (/^data:/i.test(f.data)) {
          const d = parseDataUrl(f.data)
          if (!d) continue
          buf = d.buf
          mime = d.mime || mime
        } else {
          buf = Buffer.from(f.data, "base64")
        }
      } else if (typeof f.url === "string" && f.url) {
        if (/^data:/i.test(f.url)) {
          const d = parseDataUrl(f.url)
          if (!d) continue
          buf = d.buf
          mime = d.mime || mime
        } else if (/^https?:\/\//i.test(f.url)) {
          const res = await fetch(f.url, { signal: AbortSignal.timeout(20_000) })
          if (!res.ok) continue
          const len = Number(res.headers.get("content-length") || 0)
          if (len > MAX_ATTACH_BYTES) continue
          const ab = await res.arrayBuffer()
          if (ab.byteLength > MAX_ATTACH_BYTES) continue
          buf = Buffer.from(ab)
          mime = mime || res.headers.get("content-type") || ""
        } else if (path.isAbsolute(f.url) && fs.existsSync(f.url)) {
          out.push(f.url)
          continue
        } else {
          continue
        }
      }
      if (!buf || !buf.length) continue
      const file = path.join(dir, `attachment-${++n}${extForMime(mime)}`)
      fs.writeFileSync(file, buf)
      out.push(file)
    } catch {}
  }
  return out
}

export function buildFreshPrompt(messages, { hasTools = false } = {}) {
  const sys = []
  const body = []
  for (const m of messages) {
    if (!m || typeof m !== "object") continue
    const role = String(m.role || "user")
    const { text } = textOfContent(m.content)
    if (role === "system" || role === "developer") {
      if (text.trim()) sys.push(text.trim())
      continue
    }
    if (role === "user") {
      body.push(`[user]\n${text || "(see attached files)"}`)
      continue
    }
    if (role === "assistant") {
      let s = `[assistant]\n${text}`
      for (const tc of Array.isArray(m.tool_calls) ? m.tool_calls : []) {
        const name = tc?.function?.name || tc?.name || "tool"
        const args = tc?.function?.arguments ?? tc?.arguments ?? ""
        const argText = typeof args === "string" ? args : JSON.stringify(args)
        s += `\n[tool call${tc?.id ? ` ${tc.id}` : ""}] ${name} ${argText}`
      }
      body.push(s)
      continue
    }
    if (role === "tool") {
      body.push(`[tool result${m.tool_call_id ? ` ${m.tool_call_id}` : ""}${m.name ? ` (${m.name})` : ""}]\n${text}`)
      continue
    }
    body.push(`[${role}]\n${text}`)
  }
  const chunks = []
  if (sys.length) chunks.push(`[system]\n${sys.join("\n\n")}`)
  chunks.push(...body)
  if (hasTools) chunks.push("You can call the provided tools when the task needs them. If you call one, wait for its result, then continue.")
  chunks.push("Reply as the assistant to the last message above. Do not mention these markers.")
  return chunks.join("\n\n")
}

export function buildLastPrompt(message) {
  const { text } = textOfContent(message?.content)
  const s = text.trim() ? text : "(see attached files)"
  return s
}

// ------------------------------------------------------------- session keys

function normalizeContent(c) {
  if (typeof c === "string" || c === undefined || c === null) return c ?? ""
  if (!Array.isArray(c)) return c
  return c.map((p) => {
    if (!p || typeof p !== "object") return p
    const t = p.type
    if (t === "text") return { type: "text", text: p.text ?? "" }
    if (t === "image_url") {
      return { type: "image_url", image_url: typeof p.image_url === "string" ? { url: p.image_url } : { url: p.image_url?.url } }
    }
    if (t === "image") {
      return {
        type: "image",
        source: p.source ? { type: p.source.type, media_type: p.source.media_type, data: p.source.data, url: p.source.url } : undefined,
        data: p.data,
        mime: p.mimeType,
      }
    }
    return p
  })
}

function normalizeMessage(m) {
  const out = { role: String(m?.role || "") }
  out.content = normalizeContent(m?.content)
  if (m?.name !== undefined) out.name = String(m.name)
  if (Array.isArray(m?.tool_calls)) {
    out.tool_calls = m.tool_calls.map((tc) => ({
      id: tc?.id,
      type: tc?.type || "function",
      function: { name: tc?.function?.name, arguments: tc?.function?.arguments },
    }))
  }
  if (m?.tool_call_id !== undefined) out.tool_call_id = String(m.tool_call_id)
  return out
}

export function sessionKey(model, messages) {
  return createHash("sha256")
    .update(JSON.stringify([model, (messages || []).map(normalizeMessage)]))
    .digest("hex")
    .slice(0, 32)
}

// -------------------------------------------------------- settings for zcode

export function settingsForTurn({ tools, node, mcpScript, sessionFile, timeoutMs }) {
  const hasTools = Array.isArray(tools) && tools.length > 0
  const settings = {
    schemaVersion: 1,
    features: { mcp: hasTools, subagent: false, skill: false, memory: false, compact: false, rewind: false },
    memory: { use: false },
    skills: { enabled: false, includeInstructions: false },
    plugins: { enabled: false, suppressedBuiltins: SUPPRESSED_BUILTINS },
  }
  if (hasTools) {
    settings.mcp = {
      servers: {
        [MCP_SERVER_NAME]: {
          type: "stdio",
          command: node,
          args: [mcpScript],
          env: { CCX_ZCODE_CLI_MCP_SESSION: sessionFile },
          timeoutMs,
        },
      },
    }
  }
  return settings
}

export function buildChildEnv({ env, cli, node, settingsFile }) {
  const out = {}
  for (const [k, v] of Object.entries(env || {})) {
    if (v === undefined) continue
    if (/^(ZCODE_SESSION|ZCODE_PLUGIN|CLAUDE_PLUGIN|CLAUDE_CODE_SESSION)/.test(k)) continue
    out[k] = v
  }
  out.NO_COLOR = "1"
  out.ZCODE_MODEL_TELEMETRY_ENABLED = "0"
  out.ZCODE_CLI_SETTINGS_FILE = settingsFile
  if (node && !out.ZCODE_NODE) out.ZCODE_NODE = node
  const prepend = [cli && path.dirname(cli), node && path.dirname(node), "/usr/bin", "/bin", "/usr/sbin", "/sbin"].filter(Boolean)
  const rest = String(env?.PATH || "").split(path.delimiter).filter(Boolean)
  out.PATH = [...new Set([...prepend, ...rest])].join(path.delimiter)
  return out
}

// ------------------------------------------------------------- error shapes

export function cleanStderr(text) {
  const lines = String(text || "")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !/^ZCode Built-in skipped/i.test(l) && !/^\s*at\s/.test(l))
  const hit = lines.find((l) => /error|insufficient|not found|不存在|失败|failed|quota|limit/i.test(l))
  return (hit || lines[lines.length - 1] || "").slice(0, 1000)
}

export function normalizeZcodeError(err, stderr = "") {
  const rawMessage = typeof err === "string" ? err : err?.message ? String(err.message) : String(err ?? "")
  const message = rawMessage.replace(/^Error:\s*/i, "").trim()
  const tail = cleanStderr(stderr)
  const hay = `${message}\n${tail}`
  const out = { message: message || tail || "zcode failed", status: 500, type: "server_error" }
  if (/provider registry/i.test(hay) && /(不存在|not exist|not found|unknown)/i.test(hay)) {
    out.registry = true
    out.status = 400
    out.type = "invalid_request_error"
    out.code = "provider_registry_miss"
  } else if (/session not found|session[^\n]*(not found|不存在)|unknown session/i.test(hay)) {
    out.sessionMissing = true
    out.status = 404
    out.type = "invalid_request_error"
    out.code = "session_not_found"
  } else if (
    /too many requests in progress|too many concurrent|concurren(?:t|cy)[^\n]*(?:requests?|calls?|sessions?)[^\n]*(?:limit|in progress)|concurrency[^\n]*limit|并发.{0,8}(?:请求|数)?(?:过多|过高|超限|达到上限|限制)/i.test(hay)
  ) {
    // ZCode's per-account in-flight concurrency cap, not a spent quota. Read
    // as insufficient_quota this was tried as every account provider in turn
    // (40s) and Magpie rested the provider as out of credit.
    out.busy = true
    out.status = 429
    out.type = "rate_limit_error"
    out.code = "rate_limit_exceeded"
    out.retryAfter = 5
    if (!/concurren/i.test(out.message)) out.message = `${out.message} (ZCode account concurrency limit)`
  } else if (
    /insufficient|余额不足|额度不足|quota[^\n]*(exceeded|exhausted)|rate.?limit|too many requests|\b429\b/i.test(hay)
  ) {
    out.quota = true
    out.status = 429
    out.type = "rate_limit_error"
    out.code = "insufficient_quota"
  } else if (/unauthori[sz]ed|not signed in|sign[ -]?in|please login|login required|未登录|请登录|\b401\b|authentication/i.test(hay)) {
    out.auth = true
    out.status = 401
    out.type = "authentication_error"
    out.code = "not_signed_in"
  }
  return out
}

function candidateFailure(errors, tried, runtime) {
  const meaningful = errors.find((e) => e.busy) || errors.find((e) => !e.registry && !e.sessionMissing)
  const pick =
    meaningful ||
    errors.find((e) => e.sessionMissing) ||
    errors[errors.length - 1] || { message: "zcode exited before answering", status: 500, type: "server_error" }
  const list = tried.join(", ")
  let message = pick.message || "zcode exited before answering"
  const allRegistry = !meaningful && !errors.some((e) => e.sessionMissing) && errors.some((e) => e.registry)
  if (allRegistry) {
    message =
      `ZCode CLI did not accept any ZCode account provider for ${runtime} (tried: ${list}). ` +
      `Run \`zcode login\` in a terminal, make sure your ZCode plan includes ${runtime}, ` +
      `or set CCX_ZCODE_CLI_MODEL_OVERRIDE to a provider/model your zcode accepts.`
  } else if (tried.length > 1 && !pick.busy) {
    message = `${message} (tried: ${list})`
  }
  return requestError(message, {
    status: pick.status || 500,
    type: pick.type || "server_error",
    code: allRegistry ? "provider_unavailable" : pick.code || "zcode_failed",
    registry: allRegistry,
    sessionMissing: errors.some((e) => e.sessionMissing),
    auth: !!pick.auth,
    quota: !!pick.quota,
    busy: !!pick.busy,
    retryAfter: pick.retryAfter,
  })
}

export function usagePayload(delta) {
  const prompt = Math.max(0, Number(delta?.prompt) || 0)
  const completion = Math.max(0, Number(delta?.completion) || 0)
  return {
    prompt_tokens: prompt,
    completion_tokens: completion,
    total_tokens: prompt + completion,
    prompt_tokens_details: { cached_tokens: Math.max(0, Number(delta?.cached) || 0) },
    completion_tokens_details: { reasoning_tokens: Math.max(0, Number(delta?.reasoning) || 0) },
  }
}

// ------------------------------------------------------------------- bridge

let bridgePromise = null

export function resetBridgeForTests() {
  if (!bridgePromise) return
  bridgePromise.then((b) => { try { b.server.close() } catch {} }).catch(() => {})
  bridgePromise = null
}

function ensureBridge() {
  if (bridgePromise) return bridgePromise
  bridgePromise = new Promise((resolve, reject) => {
    const server = http.createServer(handleBridge)
    server.on("error", (e) => {
      bridgePromise = null
      reject(e)
    })
    server.listen(0, "127.0.0.1", () => {
      const port = server.address().port
      try { server.unref() } catch {}
      resolve({ server, port })
    })
  })
  return bridgePromise
}

function readBody(req, limit) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let size = 0
    req.on("data", (c) => {
      size += c.length
      if (size > limit) {
        reject(new Error("body too large"))
        req.destroy()
        return
      }
      chunks.push(c)
    })
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")))
    req.on("error", reject)
  })
}

function writeBridgeJson(res, status, value) {
  try {
    if (res.writableEnded || res.destroyed) return
    res.writeHead(status, { "content-type": "application/json; charset=utf-8" })
    res.end(JSON.stringify(value))
  } catch {}
}

async function handleBridge(req, res) {
  try {
    const url = new URL(req.url || "/", "http://127.0.0.1")
    if (req.method !== "POST" || url.pathname !== "/call") {
      writeBridgeJson(res, 404, { error: "not found" })
      return
    }
    const text = await readBody(req, MAX_BRIDGE_BODY)
    let body
    try {
      body = JSON.parse(text || "{}")
    } catch {
      writeBridgeJson(res, 400, { error: "invalid json" })
      return
    }
    const token = String(req.headers["x-ccx-token"] || "")
    const turn = activeByToken.get(token)
    if (!turn || turn.cleaned) {
      writeBridgeJson(res, 404, { error: "no active zcode-cli turn for this token" })
      return
    }
    const name = String(body.name || "")
    const args = body.arguments && typeof body.arguments === "object" ? body.arguments : {}
    const entry = turn.claimPendingCall(name, args)
    if (!entry) {
      writeBridgeJson(res, 404, { error: `no pending tool call named ${name}` })
      return
    }
    res.on("close", () => {
      if (!res.writableEnded) turn.abandonPending(entry)
    })
    const result = await turn.waitForToolResult(entry)
    writeBridgeJson(res, 200, result)
  } catch (e) {
    writeBridgeJson(res, 500, { error: e?.message || String(e) })
  }
}

// -------------------------------------------------------------------- turns

const activeTurns = new Map()
const activeByToken = new Map()
const pendingByCall = new Map()

export function resetTurnsForTests() {
  for (const t of [...activeTurns.values()]) t.cleanup()
  pendingByCall.clear()
}

export class Turn {
  constructor(opts) {
    this.id = randomUUID()
    this.token = randomBytes(16).toString("hex")
    this.root = opts.root
    this.env = opts.env
    this.cwd = opts.cwd
    this.def = opts.def
    this.model = opts.def.id
    this.requestModel = opts.requestModel || opts.def.id
    this.messages = opts.messages
    this.expectedMessages = opts.messages.slice()
    this.tools = opts.tools || []
    this.effort = opts.effort || null
    this.providerId = opts.providerId
    this.runtimeModel = opts.runtimeModel
    this.resumeId = opts.resumeId || null
    this.lastOnly = !!opts.lastOnly
    this.cli = opts.cli
    this.node = opts.node
    this.mcpScript = opts.mcpScript
    this.bridgePort = opts.bridgePort || null

    this.dir = fs.mkdtempSync(path.join(tmpRoot(opts.env), "turn-"))
    this.events = []
    this.status = "starting"
    this.error = null
    this.sessionId = null
    this.providerConfirmed = null
    this.modelSeen = false
    this.segmentText = ""
    this.currentCalls = []
    this.pendingStop = null
    this.pendingStopTimer = null
    this.pending = []
    this.usage = { prompt: 0, completion: 0, reasoning: 0, cached: 0 }
    this.usageBaseline = { prompt: 0, completion: 0, reasoning: 0, cached: 0 }
    this.waiters = new Set()
    this.parkCursor = null
    this.parked = false
    this.parkTimer = null
    this.resultSeen = false
    this.stderr = ""
    this.cleaned = false
    this.child = null
    this.lineBuf = ""
    this.settingsPath = null
    this.mcpSessionPath = null
    this.attachments = []
    this.prompt = ""
  }

  // prepare writes this turn's files (settings, caller MCP session, attached
  // images) and computes the prompt. It does not start zcode yet.
  async prepare() {
    const source = this.lastOnly ? [this.messages[this.messages.length - 1]] : this.messages
    this.attachments = await materializeAttachments(source, path.join(this.dir, "attach"), this.env)
    if (this.lastOnly) {
      this.prompt = buildLastPrompt(this.messages[this.messages.length - 1])
    } else {
      this.prompt = buildFreshPrompt(this.messages, { hasTools: this.tools.length > 0 })
    }
    if (this.tools.length) {
      if (!this.bridgePort) throw new Error("zcode-cli: tool bridge is not running")
      this.mcpSessionPath = path.join(this.dir, "mcp-session.json")
      fs.writeFileSync(
        this.mcpSessionPath,
        JSON.stringify({
          tools: this.tools.map((t) => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })),
          bridgeUrl: `http://127.0.0.1:${this.bridgePort}/call`,
          token: this.token,
          timeoutMs: parkTtl(this.env),
        }),
        { mode: 0o600 },
      )
    }
    this.settingsPath = path.join(this.dir, "settings.json")
    const settings = settingsForTurn({
      tools: this.tools,
      node: this.node,
      mcpScript: this.mcpScript,
      sessionFile: this.mcpSessionPath,
      timeoutMs: parkTtl(this.env),
    })
    fs.writeFileSync(this.settingsPath, JSON.stringify(settings, null, 2), { mode: 0o600 })
  }

  args() {
    const args = []
    if (this.resumeId) args.push("--resume", this.resumeId)
    args.push("-p", this.prompt)
    args.push("--model", `${this.providerId}/${this.runtimeModel}`)
    args.push("--output-format", "stream-json")
    args.push("--no-color")
    args.push("--cwd", this.cwd)
    if (this.effort) args.push("--effort", this.effort)
    for (const f of this.attachments) args.push("--attach", f)
    args.push("--disallowed-tools", DISALLOWED_TOOLS.join(" "))
    return args
  }

  spawn() {
    const env = buildChildEnv({ env: this.env, cli: this.cli, node: this.node, settingsFile: this.settingsPath })
    let child
    try {
      child = spawn(this.cli, this.args(), { cwd: this.cwd, env, stdio: ["ignore", "pipe", "pipe"] })
    } catch (e) {
      this.fail(e)
      return
    }
    this.child = child
    activeTurns.set(this.id, this)
    activeByToken.set(this.token, this)
    try {
      child.stdout.setEncoding("utf8")
      child.stderr.setEncoding("utf8")
    } catch {}
    if (child.stdout) {
      child.stdout.on("data", (chunk) => this.onStdout(chunk))
    }
    if (child.stderr) {
      child.stderr.on("data", (chunk) => {
        this.stderr = (this.stderr + String(chunk)).slice(-8000)
      })
    }
    child.on("error", (e) => {
      if (!this.cleaned) this.fail(new Error(`could not start zcode (${this.cli}): ${e.message}`))
    })
    child.on("close", (code, signal) => {
      if (this.cleaned || this.resultSeen) return
      if (this.status === "done" || this.status === "error") return
      this.flushLines()
      const said = cleanStderr(this.stderr)
      const why = said || `zcode exited with code ${code ?? "?"}${signal ? ` (${signal})` : ""} without a result`
      this.fail(new Error(why))
    })
  }

  onStdout(chunk) {
    this.lineBuf += String(chunk)
    let idx
    while ((idx = this.lineBuf.indexOf("\n")) >= 0) {
      const line = this.lineBuf.slice(0, idx)
      this.lineBuf = this.lineBuf.slice(idx + 1)
      this.onLine(line)
    }
  }

  flushLines() {
    if (!this.lineBuf.trim()) {
      this.lineBuf = ""
      return
    }
    const line = this.lineBuf
    this.lineBuf = ""
    this.onLine(line)
  }

  onLine(line) {
    const text = line.trim()
    if (!text) return
    let d
    try {
      d = JSON.parse(text)
    } catch {
      return
    }
    if (!d || typeof d !== "object") return
    this.onEvent(d)
  }

  addUsage(u) {
    if (!u || typeof u !== "object") return
    this.usage.prompt += Number(u.inputTokens) || 0
    this.usage.completion += Number(u.outputTokens) || 0
    this.usage.reasoning += Number(u.reasoningTokens) || 0
    this.usage.cached += Number(u.cacheReadTokens) || 0
  }

  usageDelta() {
    const d = {}
    for (const k of ["prompt", "completion", "reasoning", "cached"]) {
      d[k] = Math.max(0, this.usage[k] - (this.usageBaseline?.[k] || 0))
    }
    return usagePayload(d)
  }

  onEvent(d) {
    if (typeof d.sessionId === "string" && d.sessionId) this.sessionId = d.sessionId
    const p = d.payload && typeof d.payload === "object" ? d.payload : {}

    if (d.type === "session.updated") {
      const sel = p.modelSelection
      if (sel && typeof sel.providerId === "string" && sel.providerId.startsWith("account:")) {
        this.providerConfirmed = sel.providerId
      }
      if (p.usage && typeof p.usage === "object" && p.stopReason) {
        this.addUsage(p.usage)
        // zcode reports usage for a model pass right after that pass's
        // `finish`; hold tool_calls until then so the response carries usage.
        if (this.pendingStop) this.flushPendingStop()
      }
      return
    }

    if (d.type === "model.streaming") {
      if (!this.modelSeen) {
        this.modelSeen = true
        if (this.status === "starting") this.status = "streaming"
      }
      const kind = p.kind
      if (kind === "start") {
        this.currentCalls = []
        return
      }
      if (kind === "reasoning_delta") {
        const delta = typeof p.delta === "string" ? p.delta : ""
        if (delta) this.push({ kind: "reasoning", text: delta })
        return
      }
      if (kind === "text_delta") {
        const delta = typeof p.delta === "string" ? p.delta : ""
        if (delta) {
          this.segmentText += delta
          this.push({ kind: "content", text: delta })
        }
        return
      }
      if (kind === "tool_call") {
        const rawName = String(p.toolName || "")
        let mcpName = rawName
        let offered = null
        if (rawName.startsWith(MCP_PREFIX)) {
          mcpName = rawName.slice(MCP_PREFIX.length)
          offered = this.tools.find((t) => t.name === mcpName) || null
        } else {
          offered = this.tools.find((t) => t.name === rawName || rawName.endsWith(`__${t.name}`)) || null
          if (offered) mcpName = offered.name
        }
        const input = p.input !== undefined && p.input !== null ? p.input : {}
        let argsText = "{}"
        try {
          argsText = JSON.stringify(input)
        } catch {}
        this.currentCalls.push({
          id: `call_${randomBytes(12).toString("hex")}`,
          name: offered ? offered.original : mcpName,
          mcpName: offered ? offered.name : mcpName,
          arguments: argsText,
          input,
        })
        return
      }
      if (kind === "finish") {
        const calls = this.currentCalls
        this.currentCalls = []
        if (calls.length) {
          const text = this.segmentText
          this.segmentText = ""
          this.pendingStop = { calls, text }
          if (!this.pendingStopTimer) {
            this.pendingStopTimer = setTimeout(() => this.flushPendingStop(), 300)
            if (typeof this.pendingStopTimer.unref === "function") this.pendingStopTimer.unref()
          }
        }
        return
      }
      return
    }

    if (d.type === "result") {
      if (this.status === "done" || this.status === "error") return
      this.resultSeen = true
      if (typeof d.sessionId === "string" && d.sessionId) this.sessionId = d.sessionId
      if (this.usage.prompt === 0 && this.usage.completion === 0 && d.usage) this.addUsage(d.usage)
      if (this.pendingStop) this.flushPendingStop()
      if (this.status === "done" || this.status === "error") return
      const response = typeof d.response === "string" ? d.response : ""
      this.status = "done"
      this.events.push({ kind: "done", response, usage: this.usageDelta() })
      this.notify()
      return
    }

    if (d.type === "error" || d.error) {
      const e = d.error
      const message = typeof e === "string" ? e : e?.message || d.message || JSON.stringify(d).slice(0, 500)
      this.fail(new Error(message))
    }
  }

  push(ev) {
    this.events.push(ev)
    this.notify()
  }

  flushPendingStop() {
    if (this.pendingStopTimer) {
      clearTimeout(this.pendingStopTimer)
      this.pendingStopTimer = null
    }
    const stop = this.pendingStop
    this.pendingStop = null
    if (!stop || this.status === "done" || this.status === "error") return
    const { calls, text } = stop
    for (const c of calls) {
      this.pending.push({
        id: c.id,
        mcpName: c.mcpName,
        original: c.name,
        input: c.input,
        arguments: c.arguments,
        assigned: false,
        result: null,
        waiter: null,
      })
      pendingByCall.set(c.id, this)
    }
    this.events.push({
      kind: "tool_calls",
      calls: calls.map((c) => ({ id: c.id, name: c.name, arguments: c.arguments })),
      text,
    })
    this.status = "waiting_tools"
    this.notify()
  }

  fail(err) {
    if (this.status === "done" || this.status === "error") return
    if (this.pendingStopTimer) {
      clearTimeout(this.pendingStopTimer)
      this.pendingStopTimer = null
    }
    this.pendingStop = null
    this.status = "error"
    this.error = normalizeZcodeError(err, this.stderr)
    this.events.push({ kind: "error", error: this.error })
    this.notify()
  }

  notify() {
    for (const w of [...this.waiters]) {
      try {
        w()
      } catch {}
    }
  }

  async waitUntil(pred, { timeoutMs = 0, signal } = {}) {
    const deadline = timeoutMs ? Date.now() + timeoutMs : 0
    while (!pred()) {
      if (signal && signal.aborted) throw abortError(signal)
      let wait = 250
      if (deadline) {
        const left = deadline - Date.now()
        if (left <= 0) {
          const e = new Error("timed out waiting for zcode")
          e.timeout = true
          throw e
        }
        wait = Math.min(wait, left)
      }
      await new Promise((resolve) => {
        let done = false
        const wake = () => {
          if (done) return
          done = true
          clearTimeout(timer)
          if (signal) signal.removeEventListener("abort", wake)
          this.waiters.delete(wake)
          resolve()
        }
        const timer = setTimeout(wake, wait)
        if (signal) signal.addEventListener("abort", wake, { once: true })
        this.waiters.add(wake)
      })
    }
  }

  waitForNext(cursor, { signal, timeoutMs = 0 } = {}) {
    return this.waitUntil(
      () => this.events.length > cursor || this.status === "error" || this.status === "done" || this.cleaned,
      { timeoutMs, signal },
    )
  }

  async firstEventOutcome(cursor, { timeoutMs = 0, signal } = {}) {
    try {
      await this.waitUntil(
        () => this.events.length > cursor || this.status === "error" || this.status === "done" || this.cleaned,
        { timeoutMs, signal },
      )
    } catch (e) {
      if (e && e.timeout) return { kind: "timeout" }
      if (isAbortError(e)) return { kind: "aborted" }
      throw e
    }
    if (this.events.length > cursor) {
      const ev = this.events[cursor]
      if (ev.kind === "error") return { kind: "error", error: ev.error || this.error }
      return { kind: "event" }
    }
    if (this.status === "error" || this.cleaned) {
      return { kind: "error", error: this.error || normalizeZcodeError("zcode-cli turn closed") }
    }
    return { kind: "done" }
  }

  // --- parked tool calls ---------------------------------------------------

  claimPendingCall(name, args) {
    const open = this.pending.filter((p) => !p.assigned && p.mcpName === name)
    if (!open.length) return null
    const wanted = stableJson(args ?? {})
    const entry = open.find((p) => stableJson(p.input ?? {}) === wanted) || open[0]
    entry.assigned = true
    return entry
  }

  waitForToolResult(entry) {
    if (entry.result) return Promise.resolve(entry.result)
    return new Promise((resolve) => {
      entry.waiter = { resolve }
    })
  }

  abandonPending(entry) {
    if (entry.result) return
    this.cleanup()
  }

  deliverToolResult(toolMessage) {
    const id = String(toolMessage?.tool_call_id || "")
    const entry = this.pending.find((p) => p.id === id)
    if (!entry || entry.result) return false
    const content = textOfContent(toolMessage.content).text
    const isError = toolMessage.is_error === true || toolMessage.isError === true || toolMessage.status === "error"
    const result = { content: [{ type: "text", text: content }], ...(isError ? { isError: true } : {}) }
    entry.result = result
    if (entry.waiter) {
      const w = entry.waiter
      entry.waiter = null
      try {
        w.resolve(result)
      } catch {}
    }
    return true
  }

  // deliverContinuation resolves the parked calls from the client's tool
  // messages and wakes this turn to stream the model's continuation.
  deliverContinuation(toolMessages) {
    this.attachConsumer()
    let delivered = 0
    for (const m of toolMessages) if (this.deliverToolResult(m)) delivered++
    if (delivered) {
      this.expectedMessages.push(...toolMessages)
      if (this.pending.every((p) => p.result)) this.status = "streaming"
      this.notify()
    }
    return delivered
  }

  markParked(cursor) {
    this.parkCursor = cursor
    this.parked = true
    this.touchParkTimer()
  }

  touchParkTimer() {
    if (this.parkTimer) clearTimeout(this.parkTimer)
    this.parkTimer = setTimeout(() => this.cleanup(), parkTtl(this.env))
    if (this.parkTimer.unref) this.parkTimer.unref()
  }

  attachConsumer() {
    this.parked = false
    if (this.parkTimer) {
      clearTimeout(this.parkTimer)
      this.parkTimer = null
    }
  }

  noteToolCallMessage(ev) {
    this.expectedMessages.push({
      role: "assistant",
      content: ev.text ?? "",
      tool_calls: ev.calls.map((c) => ({ id: c.id, type: "function", function: { name: c.name, arguments: c.arguments } })),
    })
    this.usageBaseline = { ...this.usage }
  }

  completeTurn(streamedText, resultText) {
    if (this.cleaned) return
    try {
      this.expectedMessages.push({ role: "assistant", content: streamedText || resultText || "" })
      if (this.sessionId) {
        const key = sessionKey(this.model, this.expectedMessages)
        saveSession(this.root, key, {
          sessionId: this.sessionId,
          model: this.model,
          provider: this.providerId,
          at: Date.now(),
        })
      }
    } catch {}
    this.cleanup()
  }

  cleanup() {
    if (this.cleaned) return
    this.cleaned = true
    if (this.status !== "done" && this.status !== "error") {
      this.status = "error"
      this.error = this.error || normalizeZcodeError("the zcode-cli turn was closed")
    }
    if (this.parkTimer) {
      clearTimeout(this.parkTimer)
      this.parkTimer = null
    }
    if (this.pendingStopTimer) {
      clearTimeout(this.pendingStopTimer)
      this.pendingStopTimer = null
    }
    this.pendingStop = null
    if (this.child) {
      try {
        this.child.kill("SIGTERM")
      } catch {}
    }
    for (const p of this.pending) {
      if (p.waiter) {
        const w = p.waiter
        p.waiter = null
        try {
          w.resolve({ content: [{ type: "text", text: "ccx zcode-cli: the turn ended before the tool result arrived" }], isError: true })
        } catch {}
      }
      pendingByCall.delete(p.id)
    }
    activeTurns.delete(this.id)
    activeByToken.delete(this.token)
    try {
      fs.rmSync(this.dir, { recursive: true, force: true })
    } catch {}
    this.notify()
  }
}

// ----------------------------------------------------------- starting a turn

async function launchCandidates(opts) {
  const candidates = candidatesFor(opts.def.runtime, opts.env)
  if (!candidates.length) {
    throw requestError(`No ZCode account provider can serve ${opts.def.runtime}.`, {
      status: 400,
      type: "invalid_request_error",
      code: "model_not_available",
    })
  }
  const errors = []
  const tried = []
  for (const cand of candidates) {
    tried.push(cand.providerId)
    const turn = new Turn({
      root: opts.root,
      env: opts.env,
      cwd: opts.cwd,
      def: opts.def,
      requestModel: opts.requestModel,
      messages: opts.messages,
      tools: opts.tools,
      effort: opts.effort,
      cli: opts.cli,
      node: opts.node,
      mcpScript: opts.mcpScript,
      bridgePort: opts.bridgePort,
      providerId: cand.providerId,
      runtimeModel: cand.runtimeModel,
      resumeId: opts.resumeId || null,
      lastOnly: !!opts.lastOnly,
    })
    try {
      await turn.prepare()
      turn.spawn()
    } catch (e) {
      turn.cleanup()
      errors.push(normalizeZcodeError(e, ""))
      if (errors[errors.length - 1].auth) break
      continue
    }
    const outcome = await turn.firstEventOutcome(0, { timeoutMs: startTimeout(opts.env), signal: opts.signal })
    if (outcome.kind === "event" || outcome.kind === "done") {
      if (turn.modelSeen && !cand.override) rememberProvider(opts.root, opts.def.runtime, cand.providerId)
      return turn
    }
    if (outcome.kind === "aborted") {
      turn.cleanup()
      throw abortError(opts.signal)
    }
    const err =
      outcome.error ||
      normalizeZcodeError(
        new Error(cleanStderr(turn.stderr) || "zcode exited before answering without a result"),
        turn.stderr,
      )
    turn.cleanup()
    errors.push(err)
    if (err.registry) {
      if (!cand.override) forgetProvider(opts.root, opts.def.runtime, cand.providerId)
      continue
    }
    if (err.auth || err.sessionMissing || err.busy) break
    if (outcome.kind === "timeout") break
    // quota or another provider-side failure: another plan on the same login may work
  }
  throw candidateFailure(errors, tried, opts.def.runtime)
}

// openFreshTurn starts a new zcode turn, resuming the stored zcode session
// for this conversation when there is one (one new user message), otherwise
// replaying the whole transcript.
export async function openFreshTurn({ messages, body, def, tools, effort, env = process.env, signal, requestModel }) {
  const root = stateRoot(env)
  const cli = findZcodeCli(env)
  if (!cli) {
    throw requestError(CLI_INSTALL, { status: 503, type: "server_error", code: "zcode_cli_missing" })
  }
  const node = nodeCommand(env)
  const cwd = workDir(env)
  const mcpScript = MCP_SCRIPT()
  let bridgePort = null
  if (tools.length) {
    const b = await ensureBridge()
    bridgePort = b.port
  }
  const base = { root, env, cwd, def, messages, tools, effort, cli, node, mcpScript, bridgePort, requestModel, signal }

  const last = messages[messages.length - 1]
  const prior = messages.slice(0, -1)
  if (last && last.role === "user" && prior.length > 0) {
    const key = sessionKey(def.id, prior)
    const entry = lookupSession(root, key)
    if (entry) {
      try {
        return await launchCandidates({ ...base, lastOnly: true, resumeId: entry.sessionId })
      } catch (e) {
        if (isAbortError(e)) throw e
        if (e.sessionMissing) forgetSession(root, key)
        else throw e
      }
    }
  }
  return await launchCandidates({ ...base, lastOnly: false, resumeId: null })
}

// ------------------------------------------------------------ HTTP responses

function jsonResponse(status, value, headers = {}) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...headers },
  })
}

export function errorResponse(err) {
  const e = err && err.structured ? err : normalizeZcodeError(err)
  const body = {
    error: {
      message: e.message || "zcode-cli failed",
      type: e.type || "server_error",
      ...(e.code ? { code: e.code } : {}),
    },
  }
  const headers = e.busy ? { "retry-after": String(e.retryAfter || 5) } : {}
  return jsonResponse(e.status || 500, body, headers)
}

function sseHeaders() {
  return {
    "content-type": "text/event-stream; charset=utf-8",
    "cache-control": "no-cache",
  }
}

function chatId() {
  return `chatcmpl-${randomBytes(12).toString("hex")}`
}

// sseResponse streams the OpenAI chat.completion.chunk form of this turn's
// events, starting at cursor, until the model stops (tool_calls or stop).
export function sseResponse(turn, cursor, body, signal) {
  const encoder = new TextEncoder()
  const id = chatId()
  const created = Math.floor(Date.now() / 1000)
  const modelName = body?.model || turn.model
  const base = () => ({ id, object: "chat.completion.chunk", created, model: modelName, choices: [] })

  const stream = new ReadableStream({
    start(controller) {
      let closed = false
      const write = (str) => {
        if (closed) return
        try {
          controller.enqueue(encoder.encode(str))
        } catch {
          closed = true
        }
      }
      const send = (obj) => write(`data: ${JSON.stringify(obj)}\n\n`)
      const end = () => {
        write("data: [DONE]\n\n")
        if (!closed) {
          closed = true
          try {
            controller.close()
          } catch {}
        }
      }
      const errorChunk = (e) => {
        send({
          error: {
            message: e?.message || "zcode-cli failed",
            type: e?.type || "server_error",
            ...(e?.code ? { code: e.code } : {}),
          },
        })
      }
      ;(async () => {
        send({ ...base(), choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] })
        let text = ""
        try {
          while (true) {
            if (cursor >= turn.events.length) {
              try {
                await turn.waitForNext(cursor, { signal })
              } catch (e) {
                if (isAbortError(e)) {
                  closed = true
                  turn.cleanup()
                  try { controller.error(e) } catch {}
                  return
                }
                throw e
              }
            }
            if (cursor < turn.events.length) {
              const ev = turn.events[cursor++]
              if (ev.kind === "reasoning") {
                if (ev.text) send({ ...base(), choices: [{ index: 0, delta: { reasoning_content: ev.text }, finish_reason: null }] })
                continue
              }
              if (ev.kind === "content") {
                text += ev.text
                if (ev.text) send({ ...base(), choices: [{ index: 0, delta: { content: ev.text }, finish_reason: null }] })
                continue
              }
              if (ev.kind === "tool_calls") {
                ev.calls.forEach((c, i) =>
                  send({
                    ...base(),
                    choices: [
                      {
                        index: 0,
                        delta: {
                          tool_calls: [{ index: i, id: c.id, type: "function", function: { name: c.name, arguments: c.arguments } }],
                        },
                        finish_reason: null,
                      },
                    ],
                  }),
                )
                send({ ...base(), choices: [{ index: 0, delta: {}, finish_reason: "tool_calls" }], usage: turn.usageDelta() })
                end()
                turn.noteToolCallMessage(ev)
                turn.markParked(cursor)
                return
              }
              if (ev.kind === "done") {
                send({ ...base(), choices: [{ index: 0, delta: {}, finish_reason: "stop" }], usage: turn.usageDelta() })
                end()
                turn.completeTurn(text, ev.response)
                return
              }
              if (ev.kind === "error") {
                errorChunk(ev.error || turn.error)
                end()
                turn.cleanup()
                return
              }
              continue
            }
            if (turn.status === "error" || turn.cleaned) {
              errorChunk(turn.error || { message: "zcode-cli turn closed", type: "server_error" })
              end()
              turn.cleanup()
              return
            }
            if (turn.status === "done") {
              send({ ...base(), choices: [{ index: 0, delta: {}, finish_reason: "stop" }], usage: turn.usageDelta() })
              end()
              turn.completeTurn(text, "")
              return
            }
          }
        } catch (e) {
          if (!closed) {
            errorChunk(normalizeZcodeError(e))
            end()
          }
          turn.cleanup()
        }
      })()
    },
    cancel() {
      if (!turn.parked) turn.cleanup()
    },
  })
  return new Response(stream, { status: 200, headers: sseHeaders() })
}

// nonStreamResponse collects the same events into one chat.completion JSON.
export async function nonStreamResponse(turn, cursor, body, signal) {
  const id = chatId()
  const created = Math.floor(Date.now() / 1000)
  const modelName = body?.model || turn.model
  let text = ""
  let reasoning = ""
  const finish = (content) => {
    const usage = turn.usageDelta()
    const message = { role: "assistant", content }
    if (reasoning) message.reasoning_content = reasoning
    const payload = {
      id,
      object: "chat.completion",
      created,
      model: modelName,
      choices: [{ index: 0, message, finish_reason: "stop" }],
      usage,
    }
    turn.completeTurn(text, content)
    return jsonResponse(200, payload)
  }
  try {
    while (true) {
      if (cursor >= turn.events.length) await turn.waitForNext(cursor, { signal })
      if (cursor < turn.events.length) {
        const ev = turn.events[cursor++]
        if (ev.kind === "reasoning") {
          reasoning += ev.text || ""
          continue
        }
        if (ev.kind === "content") {
          text += ev.text || ""
          continue
        }
        if (ev.kind === "tool_calls") {
          const usage = turn.usageDelta()
          const message = {
            role: "assistant",
            content: ev.text || null,
            tool_calls: ev.calls.map((c) => ({ id: c.id, type: "function", function: { name: c.name, arguments: c.arguments } })),
          }
          turn.noteToolCallMessage(ev)
          turn.markParked(cursor)
          return jsonResponse(200, {
            id,
            object: "chat.completion",
            created,
            model: modelName,
            choices: [{ index: 0, message, finish_reason: "tool_calls" }],
            usage,
          })
        }
        if (ev.kind === "done") return finish(text || ev.response || "")
        if (ev.kind === "error") {
          const e = ev.error || turn.error
          turn.cleanup()
          return errorResponse(e)
        }
        continue
      }
      if (turn.status === "error" || turn.cleaned) {
        const e = turn.error || normalizeZcodeError("zcode-cli turn closed")
        turn.cleanup()
        return errorResponse(e)
      }
      if (turn.status === "done") return finish(text)
    }
  } catch (e) {
    if (isAbortError(e)) {
      turn.cleanup()
      throw e
    }
    turn.cleanup()
    return errorResponse(normalizeZcodeError(e))
  }
}

// findParkedFor looks for a parked turn matching the tool results in the
// request (by the call ids this plugin gave out).
function findParkedFor(messages) {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i]
    if (!m || m.role !== "tool") continue
    const turn = pendingByCall.get(String(m.tool_call_id || ""))
    if (turn && !turn.cleaned) return turn
  }
  return null
}

function toolMessagesFor(turn, messages) {
  const out = []
  const ids = new Set(turn.pending.filter((p) => !p.result).map((p) => p.id))
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i]
    if (!m || m.role !== "tool") continue
    if (ids.has(String(m.tool_call_id || ""))) out.unshift(m)
  }
  return out
}

// handleChat answers one OpenAI chat/completions request.
export async function handleChat(request, body, env = process.env) {
  const signal = request.signal
  try {
    const def = lookupModel(body?.model)
    if (!def) {
      return errorResponse(
        requestError(`Model ${String(body?.model ?? "")} is not served by ZCode CLI. Available models: ${MODEL_LIST.map((m) => m.id).join(", ")}`, {
          status: 404,
          type: "invalid_request_error",
          code: "model_not_found",
        }),
      )
    }
    const messages = Array.isArray(body?.messages) ? body.messages.filter((m) => m && typeof m === "object") : []
    if (!messages.length) {
      return errorResponse(requestError("messages must be a non-empty array", { status: 400, type: "invalid_request_error" }))
    }
    const tools = requestTools(body)
    const effort = resolveEffort(request.headers, body, def)
    const park = findParkedFor(messages)

    let turn
    let cursor
    if (park && park.model === def.id) {
      turn = park
      cursor = turn.parkCursor ?? turn.events.length
      turn.attachConsumer()
      turn.usageBaseline = { ...turn.usage }
      const toolMessages = toolMessagesFor(turn, messages)
      turn.deliverContinuation(toolMessages)
      const outcome = await turn.firstEventOutcome(cursor, { signal, timeoutMs: startTimeout(env) })
      if (outcome.kind === "aborted") {
        turn.cleanup()
        throw abortError(signal)
      }
      if (outcome.kind === "error") {
        const e = outcome.error || turn.error || normalizeZcodeError("zcode-cli failed")
        turn.cleanup()
        return errorResponse(e)
      }
      if (outcome.kind === "timeout") {
        turn.cleanup()
        return errorResponse(requestError("zcode did not continue within the start timeout", { status: 504, type: "server_error", code: "zcode_timeout" }))
      }
    } else {
      if (park) turn = park
      if (turn) turn.cleanup()
      try {
        turn = await openFreshTurn({
          messages,
          body,
          def,
          tools,
          effort,
          env,
          signal,
          requestModel: body?.model,
        })
      } catch (e) {
        if (isAbortError(e)) throw e
        return errorResponse(e)
      }
      cursor = 0
    }

    if (body?.stream === true) return sseResponse(turn, cursor, body, signal)
    return await nonStreamResponse(turn, cursor, body, signal)
  } catch (e) {
    if (isAbortError(e)) throw e
    return errorResponse(e)
  }
}

// modelsResponse is the OpenAI /models listing for the same base URL.
export function modelsResponse() {
  return jsonResponse(200, {
    object: "list",
    data: MODEL_LIST.map((m) => ({ id: m.id, object: "model", created: 0, owned_by: PROVIDER_ID, name: displayModelName(m) })),
  })
}

export { AGENTS_MD, MCP_PREFIX }