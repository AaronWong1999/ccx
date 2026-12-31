import { afterAll, beforeEach, expect, test } from "bun:test"
import { spawn } from "node:child_process"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { CcxTools, ZcodeCliProvider } from "./index.mjs"
import {
  CLI_INSTALL,
  INSTALL_MANUAL,
  MODELS,
  SIGNED_OUT_GUIDE,
  candidatesFor,
  credentialsInfo,
  displayModelName,
  findKeyringModule,
  findNpm,
  findZcodeCli,
  installZcodeCli,
  lookupSession,
  modelMap,
  modelsResponse,
  resetDiscoveredCliForTests,
  resetTurnsForTests,
  sessionKey,
  startTimeout,
  zcodeAppVersion,
  zcodeDeviceMid,
} from "./zcode-cli-core.mjs"
import {
  currentSignIn,
  signInPrompt,
  startSignIn,
} from "./zcode-cli.mjs"

// A stand-in for the zcode CLI. It records how it was called, can fail chosen
// providers the way zcode does, writes zcode's stream-json events, and for a
// `USE_TOOL name {...}` prompt starts the stdio MCP server from the turn's
// settings file and calls the tool through it (like zcode's runtime does).
const FAKE_ZCODE_SOURCE = String.raw`
import fs from "node:fs";
import { spawn } from "node:child_process";
import readline from "node:readline";

const argv = process.argv.slice(2);
function flag(name) { const i = argv.indexOf(name); return i >= 0 && i + 1 < argv.length ? argv[i + 1] : null; }
const prompt = flag("-p") || "";
const model = flag("--model") || "";
const effort = flag("--effort");
const resume = flag("--resume");
const cwd = flag("--cwd") || "";
const disallowed = flag("--disallowed-tools") || "";
const attaches = [];
for (let i = 0; i < argv.length; i++) if (argv[i] === "--attach") attaches.push(argv[i + 1]);
const settingsFile = process.env.ZCODE_CLI_SETTINGS_FILE || "";
let settings = null;
try { settings = JSON.parse(fs.readFileSync(settingsFile, "utf8")); } catch {}
const slash = model.indexOf("/");
const provider = slash >= 0 ? model.slice(0, slash) : model;
const runtime = slash >= 0 ? model.slice(slash + 1) : "";
const rec = { argv, prompt, model, provider, runtime, effort, resume, cwd, disallowed, attaches, settingsFile, settings, node: process.env.ZCODE_NODE || null, path: process.env.PATH || "", noColor: process.env.NO_COLOR || null };
if (process.env.FAKE_ZCODE_LOG) fs.appendFileSync(process.env.FAKE_ZCODE_LOG, JSON.stringify(rec) + "\n");
if (process.env.FAKE_ZCODE_PIDFILE) fs.writeFileSync(process.env.FAKE_ZCODE_PIDFILE, String(process.pid));

function die(msg) { process.stderr.write(msg + "\n"); process.exit(1); }
const hit = (value, csv) => !!csv && (csv.trim() === "*" || csv.split(",").map((s) => s.trim()).includes(value));
if (hit(provider, process.env.FAKE_ZCODE_FAIL_REGISTRY || "")) die("Error: Provider Registry 中不存在 Model: " + model);
if (hit(provider, process.env.FAKE_ZCODE_BUSY || "")) die("ProviderBusinessError: Too many requests in progress. Please try again later.");
if (hit(provider, process.env.FAKE_ZCODE_QUOTA || "")) die("ProviderBusinessError: Insufficient Start Plan balance. Switch models or subscribe to a Coding Plan.");
if (hit(provider, process.env.FAKE_ZCODE_AUTH_FAIL || "")) die("Error: not signed in. Run zcode login.");
if (resume && hit(resume, process.env.FAKE_ZCODE_SESSION_MISSING || "")) die("Error: Session not found: " + resume);

const sessionId = resume || process.env.FAKE_ZCODE_SESSION_ID || "sess_fake_0001";
function emit(obj) { process.stdout.write(JSON.stringify(obj) + "\n"); }
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
function usageOf(p, c, r, cached) { return { inputTokens: p, outputTokens: c, totalTokens: p + c, cacheReadTokens: cached, cacheWriteTokens: 0, reasoningTokens: r }; }

async function main() {
  const tool = !resume && /USE_TOOL\s+([A-Za-z0-9_.-]+)\s+(\{[^\n]*\})/.exec(prompt);
  const extra = process.env.FAKE_ZCODE_SLOW_MS ? Number(process.env.FAKE_ZCODE_SLOW_MS) : 0;
  if (extra) await sleep(extra);
  if (!tool) {
    const text = (resume ? (process.env.FAKE_ZCODE_RESUME_PREFIX || "resumed:") : "") + (process.env.FAKE_ZCODE_TEXT || "hello from fake zcode");
    const reasoning = process.env.FAKE_ZCODE_REASONING || "";
    emit({ type: "session.titleUpdated", sessionId, payload: { title: "fake" } });
    emit({ type: "session.updated", sessionId, payload: { modelSelection: { providerId: provider, modelId: runtime } } });
    emit({ type: "turn.started", sessionId, payload: {} });
    emit({ type: "model.streaming", sessionId, payload: { kind: "start" } });
    if (reasoning) {
      emit({ type: "model.streaming", sessionId, payload: { kind: "reasoning_start" } });
      emit({ type: "model.streaming", sessionId, payload: { kind: "reasoning_delta", delta: reasoning } });
      emit({ type: "model.streaming", sessionId, payload: { kind: "reasoning_end" } });
    }
    emit({ type: "model.streaming", sessionId, payload: { kind: "text_start" } });
    for (let i = 0; i < text.length; i += 6) emit({ type: "model.streaming", sessionId, payload: { kind: "text_delta", delta: text.slice(i, i + 6) } });
    emit({ type: "model.streaming", sessionId, payload: { kind: "text_end" } });
    emit({ type: "model.streaming", sessionId, payload: { kind: "finish", done: true } });
    const usage = usageOf(100, 20, 5, 40);
    emit({ type: "session.updated", sessionId, payload: { querySource: "main_turn", stopReason: "stop", usage } });
    emit({ type: "turn.completed", sessionId, payload: { response: text, usage } });
    emit({ type: "result", sessionId, response: text, usage: Object.assign({ source: "provider", modelRequestCount: 1 }, usage) });
    return;
  }

  const toolName = tool[1];
  const toolArgs = JSON.parse(tool[2]);
  emit({ type: "session.titleUpdated", sessionId, payload: { title: "fake tools" } });
  emit({ type: "session.updated", sessionId, payload: { modelSelection: { providerId: provider, modelId: runtime } } });
  emit({ type: "turn.started", sessionId, payload: {} });
  emit({ type: "model.streaming", sessionId, payload: { kind: "start" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "text_start" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "text_delta", delta: "Let me check. " } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "text_end" } });
  const callId = "rt_call_1";
  const prefixed = "mcp__caller__" + toolName;
  emit({ type: "model.streaming", sessionId, payload: { kind: "tool_input_start", toolCallId: callId, toolName: prefixed } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "tool_input_delta", delta: JSON.stringify(toolArgs) } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "tool_input_end" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "tool_call", toolCallId: callId, toolName: prefixed, input: toolArgs } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "finish", done: true } });
  emit({ type: "session.updated", sessionId, payload: { querySource: "main_turn", stopReason: "tool-calls", usage: usageOf(50, 10, 0, 0) } });

  const server = settings && settings.mcp && settings.mcp.servers && settings.mcp.servers.caller;
  if (!server) die("fake-zcode: no caller MCP server in settings");
  const child = spawn(server.command, server.args || [], { env: Object.assign({}, process.env, server.env || {}), stdio: ["pipe", "pipe", "pipe"] });
  let nextId = 1;
  const waiters = new Map();
  let stderr = "";
  const rl = readline.createInterface({ input: child.stdout });
  rl.on("line", (line) => {
    let msg; try { msg = JSON.parse(line); } catch { return; }
    if (msg.id !== undefined && waiters.has(msg.id)) { const w = waiters.get(msg.id); waiters.delete(msg.id); w(msg); }
  });
  child.stderr.on("data", (d) => { stderr += String(d); });
  const rpc = (method, params) => new Promise((resolve, reject) => {
    const id = nextId++;
    waiters.set(id, (msg) => (msg.error ? reject(new Error(msg.error.message || "mcp error")) : resolve(msg.result)));
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
  });
  await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "fake-zcode", version: "0" } });
  child.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) + "\n");
  const listed = await rpc("tools/list", {});
  if (process.env.FAKE_ZCODE_LOG) fs.appendFileSync(process.env.FAKE_ZCODE_LOG, JSON.stringify({ mcpListed: listed && listed.tools, mcpServer: server }) + "\n");
  if (!listed || !Array.isArray(listed.tools) || !listed.tools.some((t) => t.name === toolName)) die("fake-zcode: tool " + toolName + " not listed: " + (stderr || JSON.stringify(listed)));
  const called = await rpc("tools/call", { name: toolName, arguments: toolArgs });
  try { child.kill(); } catch {}
  const toolText = called && Array.isArray(called.content) ? called.content.map((c) => (c && typeof c.text === "string" ? c.text : "")).join("\n") : "";
  if (process.env.FAKE_ZCODE_LOG) fs.appendFileSync(process.env.FAKE_ZCODE_LOG, JSON.stringify({ toolResult: called }) + "\n");

  emit({ type: "model.streaming", sessionId, payload: { kind: "start" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "reasoning_start" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "reasoning_delta", delta: "reading the tool result" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "reasoning_end" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "text_start" } });
  const text2 = "tool said: " + toolText;
  for (let i = 0; i < text2.length; i += 6) emit({ type: "model.streaming", sessionId, payload: { kind: "text_delta", delta: text2.slice(i, i + 6) } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "text_end" } });
  emit({ type: "model.streaming", sessionId, payload: { kind: "finish", done: true } });
  const usage2 = usageOf(80, 15, 0, 20);
  emit({ type: "session.updated", sessionId, payload: { querySource: "main_turn", stopReason: "stop", usage: usage2 } });
  emit({ type: "result", sessionId, response: text2, usage: { source: "provider", modelRequestCount: 2, inputTokens: 130, outputTokens: 25, totalTokens: 155, cacheReadTokens: 20, cacheWriteTokens: 0, reasoningTokens: 0 } });
}

main().then(() => { setTimeout(() => process.exit(0), 20); }).catch((e) => die("fake-zcode failed: " + (e && e.stack ? e.stack : e)));
`

const root = mkdtempSync(join(tmpdir(), "zcode-cli-test-"))
const ccxhome = join(root, "ccxhome")
const zcodehome = join(root, "zcodehome")
const fakeLog = join(root, "fake.log")
const fakeMain = join(root, "fake-zcode.mjs")
const fakeCli = join(root, "fake-zcode")
writeFileSync(fakeMain, FAKE_ZCODE_SOURCE)
writeFileSync(fakeCli, `#!/bin/sh\nexec "${process.execPath}" "${fakeMain}" "$@"\n`)
chmodSync(fakeCli, 0o755)

process.env.CCX_ZCODE_CLI_HOME = ccxhome
process.env.ZCODE_HOME = zcodehome
process.env.CCX_ZCODE_CLI = fakeCli
process.env.CCX_ZCODE_CLI_NODE = process.execPath
process.env.FAKE_ZCODE_LOG = fakeLog

const FAKE_ENV_KEYS = [
  "FAKE_ZCODE_FAIL_REGISTRY",
  "FAKE_ZCODE_BUSY",
  "FAKE_ZCODE_PIDFILE",
  "FAKE_ZCODE_QUOTA",
  "FAKE_ZCODE_AUTH_FAIL",
  "FAKE_ZCODE_TEXT",
  "FAKE_ZCODE_REASONING",
  "FAKE_ZCODE_SESSION_ID",
  "FAKE_ZCODE_SESSION_MISSING",
  "FAKE_ZCODE_RESUME_PREFIX",
  "FAKE_ZCODE_SLOW_MS",
  "CCX_ZCODE_CLI_MODEL_OVERRIDE",
]

function resetAll() {
  resetTurnsForTests()
  for (const k of FAKE_ENV_KEYS) delete process.env[k]
  rmSync(ccxhome, { recursive: true, force: true })
  rmSync(zcodehome, { recursive: true, force: true })
  rmSync(fakeLog, { force: true })
  mkdirSync(join(zcodehome, "v2"), { recursive: true })
  writeFileSync(
    join(zcodehome, "v2", "credentials.json"),
    JSON.stringify({
      "oauth:active_provider": "enc:v2:os:aaa",
      "oauth:zai_cn:access_token": "enc:v2:os:bbb",
      "oauth:zai_cn:user_info": "enc:v2:os:ccc",
      "oauth:linked_bigmodel": "enc:v2:os:ddd",
    }),
  )
}

beforeEach(resetAll)
afterAll(() => {
  resetTurnsForTests()
  rmSync(root, { recursive: true, force: true })
})

const hooks = await ZcodeCliProvider()
const loader = await hooks.auth.loader(async () => ({ type: "oauth", access: "zcode-cli-local", refresh: "zcode-cli-local" }))

function chat(body, headers = {}, url = "http://127.0.0.1:9/v1/chat/completions") {
  return loader.fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  })
}

async function readSSE(res) {
  const text = await res.text()
  const events = []
  for (const block of text.split("\n\n")) {
    const line = block.trim()
    if (!line.startsWith("data:")) continue
    const data = line.slice("data:".length).trim()
    if (data === "[DONE]") {
      events.push("[DONE]")
      continue
    }
    events.push(JSON.parse(data))
  }
  return { events, text }
}

function collect(events) {
  let content = ""
  let reasoning = ""
  let error = null
  const toolCalls = []
  const finishes = []
  let usage = null
  for (const ev of events) {
    if (ev === "[DONE]") continue
    if (ev.error) {
      error = ev.error
      continue
    }
    if (ev.usage) usage = ev.usage
    for (const c of ev.choices || []) {
      const d = c.delta || {}
      if (typeof d.content === "string") content += d.content
      if (typeof d.reasoning_content === "string") reasoning += d.reasoning_content
      if (Array.isArray(d.tool_calls)) toolCalls.push(...d.tool_calls)
      if (c.finish_reason) finishes.push(c.finish_reason)
    }
  }
  return { content, reasoning, toolCalls, finishes, usage, error }
}

function logRecords() {
  if (!existsSync(fakeLog)) return []
  return readFileSync(fakeLog, "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l))
}

function invocations() {
  return logRecords().filter((r) => Array.isArray(r.argv))
}

const readJsonFile = (file) => JSON.parse(readFileSync(file, "utf8"))

// --------------------------------------------------------------------------

test("declares zcode-cli as a provider with five GLM models, context in their names, and a current-sign-in method", async () => {
  expect(typeof CcxTools).toBe("function")
  expect(typeof ZcodeCliProvider).toBe("function")
  const index = await import("./index.mjs")
  expect(Object.keys(index).sort()).toEqual(["CcxTools", "ZcodeCliProvider"])

  const cfg = {}
  await hooks.config(cfg)
  const p = cfg.provider["zcode-cli"]
  expect(p.name).toBe("ZCode CLI")
  expect(p.npm).toBe("@ai-sdk/openai-compatible")
  expect(Object.keys(p.models).sort()).toEqual(["glm-5-turbo", "glm-5.2", "glm-5.3", "glm-5.3-flash", "glm-5.4"])
  // Magpie only badges contexts of 1M+, so every model's display name
  // carries its context window.
  expect(p.models["glm-5.4"].name).toBe("GLM-5.4 · 上下文 500K")
  expect(p.models["glm-5.3"].name).toBe("GLM-5.3 · 上下文 500K")
  expect(p.models["glm-5.3-flash"].name).toBe("GLM-5.3-Flash · 上下文 1M")
  expect(p.models["glm-5.2"].name).toBe("GLM-5.2 · 上下文 1M")
  expect(p.models["glm-5-turbo"].name).toBe("GLM-5-Turbo · 上下文 200K")
  expect(displayModelName(MODELS["glm-5.4"])).toBe("GLM-5.4 · 上下文 500K")
  expect(modelMap()["glm-5.4"].name).toBe("GLM-5.4 · 上下文 500K")
  const listed = await (await modelsResponse()).json()
  expect(listed.data.find((m) => m.id === "glm-5.4").name).toBe("GLM-5.4 · 上下文 500K")

  const models = await hooks.provider.models(p, {})
  expect(models["glm-5.4"].limit).toEqual({ context: 500_000, output: 128_000 })
  expect(models["glm-5.4"].variants).toEqual({
    low: { reasoningEffort: "low" },
    high: { reasoningEffort: "high" },
    max: { reasoningEffort: "max" },
  })
  expect(models["glm-5.4"].tool_call).toBe(true)
  expect(models["glm-5.3"].attachment).toBe(false)
  expect(models["glm-5.3-flash"].attachment).toBe(true)
  expect(models["glm-5.2"].variants.disabled).toEqual({ reasoningEffort: "disabled" })
  expect(models["glm-5-turbo"].variants.enabled).toEqual({ reasoningEffort: "enabled" })

  expect(hooks.auth.provider).toBe("zcode-cli")
  expect(hooks.auth.single).toBe(true)
  expect(hooks.auth.methods).toHaveLength(1)
  expect(hooks.auth.methods[0].label).toMatch(/ZCode CLI/)
  expect(hooks.auth.methods[0].prompts).toEqual([signInPrompt])
  expect(typeof hooks.auth.usage).toBe("function")
  expect(hooks.auth.cli.name).toBe("ZCode CLI")
  expect(hooks.auth.cli.installed()).toBe(true)
  expect(typeof hooks.auth.cli.install).toBe("function")
  expect(hooks.auth.cli.manual).toBe(INSTALL_MANUAL)
  expect(loader.baseURL).toBe("http://127.0.0.1:9/v1")
  expect(typeof loader.fetch).toBe("function")
  expect(await hooks.auth.loader(async () => null)).toEqual({})
})

test("sign-in prompt teaches the whole flow and offers browser BigModel/Z.ai plus the local login", () => {
  const p = signInPrompt
  // Magpie draws a "select" prompt as its title plus one button per option.
  expect(p.type).toBe("select")
  expect(p.key).toBe("signin_choice")
  expect(p.options.map((o) => o.value)).toEqual(["bigmodel", "zai", "existing"])

  // Magpie caps prompt messages at 300 characters, and option labels/hints too.
  for (const text of [p.message, ...Object.values(p.messages)]) {
    expect(text.length).toBeLessThanOrEqual(300)
    expect(text).toContain("ZCode Credential Encryption")
    expect(text).toMatch(/BigModel/)
    expect(text).toMatch(/Z\.ai/)
  }
  expect(p.message).toContain("Always Allow")
  expect(p.message).toContain("始终允许")
  expect(p.messages.zh).toContain("始终允许")
  expect(p.messages.zh).toContain("浏览器")
  expect(p.messages.zh).toContain("这台 Mac 的 zcode 已经登录过")
  expect(p.messages["zh-TW"]).toContain("始終允許")
  expect(p.options[0].label).toContain("BigModel")
  expect(p.options[0].labels.zh).toContain("首次推荐")
  expect(p.options[1].labels.zh).toContain("Z.ai")
  expect(p.options[2].labels.zh).toContain("本机 zcode 已登录过")
  for (const o of p.options) {
    expect(o.label.length).toBeLessThanOrEqual(300)
    for (const text of [o.hint, ...Object.values(o.hints || {})]) {
      expect(text.length).toBeLessThanOrEqual(300)
    }
  }

  // The install guide (auth.cli.manual: 300-char cap) and the authorize
  // errors (Magpie truncates them at 500 characters) must say what to do.
  expect(INSTALL_MANUAL.length).toBeLessThanOrEqual(300)
  expect(INSTALL_MANUAL).toContain("nodejs.org")
  expect(INSTALL_MANUAL).toContain("npm install -g zcode-app-cli")
  expect(INSTALL_MANUAL).toContain("zcode login")
  expect(CLI_INSTALL.length).toBeLessThanOrEqual(500)
  expect(CLI_INSTALL).toContain("npm install -g zcode-app-cli")
  expect(CLI_INSTALL).toContain("zcode login")
  expect(SIGNED_OUT_GUIDE.length).toBeLessThanOrEqual(500)
  expect(SIGNED_OUT_GUIDE).toContain("浏览器登录")
  expect(SIGNED_OUT_GUIDE).toContain("zcode login")
})

test("current sign-in reads zcode's existing login without decrypting it", async () => {
  expect(findZcodeCli(process.env)).toBe(fakeCli)
  expect(credentialsInfo(process.env).signedIn).toBe(true)

  // Magpie calls authorize(inputs, ctx) after the sign-in choice is answered.
  const res = await hooks.auth.methods[0].authorize({ signin_choice: "existing" }, { signal: new AbortController().signal })
  expect(res.method).toBe("auto")
  expect(res.url).toBe("")
  expect(res.instructions).toContain("始终允许")
  expect(res.instructions).toContain("ZCode")
  const done = await res.callback()
  expect(done.type).toBe("success")
  expect(done.accountId).toMatch(/^zcode-cli-[0-9a-f]{12}$/)
  // No choice (old keychain_notice answer, API call) falls back to the local login too.
  expect((await currentSignIn(undefined, {})).method).toBe("auto")
  expect((await currentSignIn({ keychain_notice: "ok" }, {})).method).toBe("auto")

  const envRes = await startSignIn(process.env)
  expect(envRes.method).toBe("auto")
  expect((await envRes.callback()).accountId).toBe(done.accountId)

  // no sign-in yet: says to pick the browser sign-in or run zcode login
  const emptyHome = join(root, "empty-zcode-home")
  rmSync(emptyHome, { recursive: true, force: true })
  const env2 = { ...process.env, ZCODE_HOME: emptyHome }
  await expect(startSignIn(env2)).rejects.toThrow(/还没有登录/)
  await expect(startSignIn(env2)).rejects.toThrow(/zcode login/)
  // no CLI: says how to install it first
  const env3 = { ...process.env, CCX_ZCODE_CLI: join(root, "missing-zcode") }
  await expect(startSignIn(env3)).rejects.toThrow(CLI_INSTALL)
})

test("browser sign-in runs zcode login --no-browser, returns its URL, and finishes on exit", async () => {
  const loginHome = join(root, "browser-login-home")
  const v2 = join(loginHome, "v2")
  mkdirSync(v2, { recursive: true })
  const log = join(root, "fake-login-log.txt")
  const trigger = join(root, "fake-login-trigger")
  rmSync(log, { force: true })
  rmSync(trigger, { force: true })
  rmSync(join(v2, "credentials.json"), { force: true })
  const fakeLogin = join(root, "fake-login-zcode.sh")
  writeFileSync(fakeLogin, `#!/bin/sh
printf '%s\\n' "$3" >> "$FAKE_LOGIN_LOG"
echo "Open this URL to sign in: https://$3.example/login?appId=zcode&state=fake-state"
i=0
while [ ! -f "$FAKE_LOGIN_TRIGGER" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done
[ -f "$FAKE_LOGIN_TRIGGER" ] || exit 1
mkdir -p "$ZCODE_HOME/v2"
printf '{"oauth:active_provider":"zai_cn","oauth:zai_cn:access_token":"fake-token"}' > "$ZCODE_HOME/v2/credentials.json"
exit 0
`)
  chmodSync(fakeLogin, 0o755)
  const saved = { cli: process.env.CCX_ZCODE_CLI, home: process.env.ZCODE_HOME, log: process.env.FAKE_LOGIN_LOG, trigger: process.env.FAKE_LOGIN_TRIGGER }
  process.env.CCX_ZCODE_CLI = fakeLogin
  process.env.ZCODE_HOME = loginHome
  process.env.FAKE_LOGIN_LOG = log
  process.env.FAKE_LOGIN_TRIGGER = trigger
  try {
    const controller = new AbortController()
    const res = await hooks.auth.methods[0].authorize({ signin_choice: "bigmodel" }, { signal: controller.signal })
    expect(res.method).toBe("auto")
    expect(res.url).toBe("https://bigmodel.example/login?appId=zcode&state=fake-state")
    expect(res.instructions).toMatch(/浏览器|keychain|钥匙串/)
    expect(typeof res.cancel).toBe("function")
    expect(typeof res.callback).toBe("function")
    expect(readFileSync(log, "utf8")).toContain("bigmodel")
    // The callback waits for zcode login to finish; simulate the browser
    // approval by triggering the fake CLI's exit after writing credentials.
    writeFileSync(trigger, "approved")
    const done = await res.callback()
    expect(done.type).toBe("success")
    expect(done.access).toBe("zcode-cli-local")
    expect(done.accountId).toMatch(/^zcode-cli-[0-9a-f]{12}$/)
    expect(credentialsInfo(process.env).signedIn).toBe(true)
  } finally {
    for (const [k, v] of [["CCX_ZCODE_CLI", saved.cli], ["ZCODE_HOME", saved.home], ["FAKE_LOGIN_LOG", saved.log], ["FAKE_LOGIN_TRIGGER", saved.trigger]]) {
      if (v === undefined) delete process.env[k]
      else process.env[k] = v
    }
    rmSync(trigger, { force: true })
  }
})

test("browser sign-in passes Z.ai and can be cancelled while zcode login waits", async () => {
  const loginHome = join(root, "browser-login-home-2")
  mkdirSync(join(loginHome, "v2"), { recursive: true })
  const log = join(root, "fake-login-log-2.txt")
  const trigger = join(root, "fake-login-trigger-2")
  rmSync(log, { force: true })
  rmSync(trigger, { force: true })
  const fakeLogin = join(root, "fake-login-zcode-2.sh")
  writeFileSync(fakeLogin, `#!/bin/sh
printf '%s\\n' "$3" >> "$FAKE_LOGIN_LOG"
echo "Open this URL to sign in: https://$3.example/login?state=fake-state"
i=0
while [ ! -f "$FAKE_LOGIN_TRIGGER" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done
[ -f "$FAKE_LOGIN_TRIGGER" ] || exit 1
exit 0
`)
  chmodSync(fakeLogin, 0o755)
  const saved = { cli: process.env.CCX_ZCODE_CLI, home: process.env.ZCODE_HOME, log: process.env.FAKE_LOGIN_LOG, trigger: process.env.FAKE_LOGIN_TRIGGER }
  process.env.CCX_ZCODE_CLI = fakeLogin
  process.env.ZCODE_HOME = loginHome
  process.env.FAKE_LOGIN_LOG = log
  process.env.FAKE_LOGIN_TRIGGER = trigger
  try {
    const res = await currentSignIn({ signin_choice: "zai" }, { signal: new AbortController().signal })
    expect(res.url).toBe("https://zai.example/login?state=fake-state")
    expect(readFileSync(log, "utf8")).toContain("zai")
    res.cancel()
    const failed = await res.callback()
    expect(failed.type).toBe("failed")
    expect(failed.error).toMatch(/取消|cancel/i)
    // missing CLI fails with install + login instructions
    process.env.CCX_ZCODE_CLI = join(root, "no-such-zcode")
    await expect(currentSignIn({ signin_choice: "bigmodel" }, {})).rejects.toThrow(CLI_INSTALL)
  } finally {
    for (const [k, v] of [["CCX_ZCODE_CLI", saved.cli], ["ZCODE_HOME", saved.home], ["FAKE_LOGIN_LOG", saved.log], ["FAKE_LOGIN_TRIGGER", saved.trigger]]) {
      if (v === undefined) delete process.env[k]
      else process.env[k] = v
    }
    rmSync(trigger, { force: true })
  }
})

test("auth.cli installs zcode-app-cli with npm and finds the keyring module", async () => {
  const fakeHome = join(root, "install-home")
  mkdirSync(fakeHome, { recursive: true })
  const npm = join(root, "fake-npm.sh")
  writeFileSync(npm, `#!/bin/sh
if [ "$1" = "install" ]; then
  mkdir -p "$HOME/.local/bin"
  printf '#!/bin/sh\\nexit 0\\n' > "$HOME/.local/bin/zcode"
  chmod +x "$HOME/.local/bin/zcode"
  exit 0
fi
if [ "$1" = "prefix" ]; then
  echo "$HOME/.npm-global"
  exit 0
fi
exit 1
`)
  chmodSync(npm, 0o755)
  const env = { HOME: fakeHome, PATH: "/usr/bin:/bin", CCX_ZCODE_NPM: npm }
  resetDiscoveredCliForTests()
  expect(findNpm(env)).toBe(npm)
  if (!existsSync("/usr/bin/zcode") && !existsSync("/bin/zcode")) expect(findZcodeCli(env)).toBe(null)
  await installZcodeCli(env)
  expect(existsSync(join(fakeHome, ".local", "bin", "zcode"))).toBe(true)
  expect(findZcodeCli(env)).toBe(join(fakeHome, ".local", "bin", "zcode"))

  const badNpm = join(root, "fake-npm-bad.sh")
  writeFileSync(badNpm, "#!/bin/sh\necho 'npm ERR! code EACCES' >&2\nexit 1\n")
  chmodSync(badNpm, 0o755)
  const envBad = { HOME: join(root, "install-home-bad"), PATH: "/usr/bin:/bin", CCX_ZCODE_NPM: badNpm }
  await expect(installZcodeCli(envBad)).rejects.toThrow(/npm install -g zcode-app-cli 失败.*sudo npm install -g zcode-app-cli/s)
  // no npm at all: points at Node.js LTS. Name a missing npm explicitly, so a
  // CI machine with /usr/local/bin/npm is never asked to install for real.
  const envNoNpm = { HOME: join(root, "install-home-none"), PATH: join(root, "empty-bin"), CCX_ZCODE_NPM: join(root, "no-such-npm") }
  await expect(installZcodeCli(envNoNpm)).rejects.toThrow(/Node\.js LTS|nodejs\.org/)
  resetDiscoveredCliForTests()

  // The keyring module is found by walking up from zcode's real path.
  const cliPkg = join(root, "pkg", "node_modules", "zcode-app-cli")
  mkdirSync(join(cliPkg, "bin"), { recursive: true })
  mkdirSync(join(cliPkg, "node_modules", "@napi-rs", "keyring"), { recursive: true })
  writeFileSync(join(cliPkg, "bin", "zcode.js"), "// fake\n")
  writeFileSync(join(cliPkg, "node_modules", "@napi-rs", "keyring", "index.js"), "// fake\n")
  expect(findKeyringModule(join(cliPkg, "bin", "zcode.js")).endsWith(join("node_modules", "@napi-rs", "keyring", "index.js"))).toBe(true)

  // App version and device id come from what ZCode saved / installed here.
  const zhome = join(root, "zcode-home-meta")
  mkdirSync(join(zhome, "runtime", "provider", "darwin-arm64", "4.3.0"), { recursive: true })
  mkdirSync(join(zhome, "v2"), { recursive: true })
  writeFileSync(join(zhome, "v2", "onboarding-record.json"), JSON.stringify({ deviceMid: "device-abc" }))
  const envMeta = { HOME: fakeHome, ZCODE_HOME: zhome }
  expect(zcodeAppVersion(envMeta)).toBe("4.3.0")
  expect(zcodeDeviceMid(envMeta)).toBe("device-abc")
  expect(zcodeAppVersion({ ...envMeta, CCX_ZCODE_APP_VERSION: "9.9.9" })).toBe("9.9.9")
})

test("discovers zcode in an nvm layout when PATH does not include it", () => {
  const fakeHome = join(root, "nvm-home")
  const binDir = join(fakeHome, ".nvm", "versions", "node", "v22.23.5", "bin")
  mkdirSync(binDir, { recursive: true })
  writeFileSync(join(binDir, "zcode"), "#!/bin/sh\nexit 0\n")
  chmodSync(join(binDir, "zcode"), 0o755)
  writeFileSync(join(binDir, "node"), "#!/bin/sh\nexit 0\n")
  chmodSync(join(binDir, "node"), 0o755)
  const env = { HOME: fakeHome, PATH: "/usr/bin:/bin" }
  const found = findZcodeCli(env)
  if (existsSync("/usr/bin/zcode") || existsSync("/bin/zcode")) return
  expect(found).toBe(join(binDir, "zcode"))
})

test("streams a text answer from zcode -p and maps its usage", async () => {
  process.env.FAKE_ZCODE_TEXT = "Hello from ZCode."
  process.env.FAKE_ZCODE_REASONING = "Thinking about it."
  // the first two BigModel plans are refused; Start Plan is the third
  process.env.FAKE_ZCODE_FAIL_REGISTRY = "account:bigmodel-individual-coding-plan,account:bigmodel-team-coding-plan"

  const res = await chat(
    {
      model: "glm-5.4",
      stream: true,
      messages: [
        { role: "system", content: "Be brief." },
        { role: "user", content: "Say hello" },
      ],
    },
    { "x-magpie-effort": "high" },
  )
  expect(res.status).toBe(200)
  expect(res.headers.get("content-type")).toContain("text/event-stream")
  const { events } = await readSSE(res)
  expect(events.at(-1)).toBe("[DONE]")
  const got = collect(events)
  expect(got.error).toBeNull()
  expect(got.content).toBe("Hello from ZCode.")
  expect(got.reasoning).toBe("Thinking about it.")
  expect(got.finishes).toEqual(["stop"])
  expect(got.usage).toEqual({
    prompt_tokens: 100,
    completion_tokens: 20,
    total_tokens: 120,
    prompt_tokens_details: { cached_tokens: 40 },
    completion_tokens_details: { reasoning_tokens: 5 },
  })

  const calls = invocations()
  expect(calls).toHaveLength(3)
  expect(calls[0].model).toBe("account:bigmodel-individual-coding-plan/GLM-5.4")
  expect(calls[1].model).toBe("account:bigmodel-team-coding-plan/GLM-5.4")
  const ok = calls[2]
  expect(ok.model).toBe("account:bigmodel-start-plan/GLM-5.4")
  expect(ok.effort).toBe("high")
  expect(ok.cwd).toBe(join(ccxhome, "work"))
  expect(ok.argv).toContain("--output-format")
  expect(ok.argv[ok.argv.indexOf("--output-format") + 1]).toBe("stream-json")
  expect(ok.argv).toContain("--no-color")
  expect(ok.disallowed).toContain("Bash")
  expect(ok.disallowed).toContain("ListSessions")
  expect(ok.attaches).toEqual([])
  expect(ok.prompt).toContain("[system]\nBe brief.")
  expect(ok.prompt).toContain("[user]\nSay hello")
  expect(ok.prompt).toContain("Reply as the assistant to the last message above.")
  // one isolated settings file per turn
  expect(ok.settings.plugins.enabled).toBe(false)
  expect(ok.settings.features.mcp).toBe(false)
  expect(ok.settings.mcp).toBeUndefined()
  expect(ok.settingsFile).toContain("settings.json")
  // the child's PATH finds node beside the CLI; telemetry/color are off
  expect(ok.noColor).toBe("1")
  expect(ok.node).toBe(process.execPath)
  expect(ok.path.split(":")[0]).toBe(dirname(fakeCli))

  // the working provider is cached for the next request
  const cache = readJsonFile(join(ccxhome, "providers.json"))
  expect(cache.providers["GLM-5.4"].provider).toBe("account:bigmodel-start-plan")
})

test("tries a cached provider or a log hint before the family defaults", async () => {
  // cached provider comes first
  mkdirSync(ccxhome, { recursive: true })
  writeFileSync(
    join(ccxhome, "providers.json"),
    JSON.stringify({ version: 1, providers: { "GLM-5.4": { provider: "account:bigmodel-team-coding-plan", at: Date.now() } } }),
  )
  let res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "one" }] })
  expect(res.status).toBe(200)
  await res.text()
  expect(invocations()).toHaveLength(1)
  expect(invocations()[0].model).toBe("account:bigmodel-team-coding-plan/GLM-5.4")

  // without a cache, the provider named in zcode's own log is tried first
  rmSync(join(ccxhome, "providers.json"))
  rmSync(fakeLog, { force: true })
  mkdirSync(join(zcodehome, "cli", "log"), { recursive: true })
  writeFileSync(
    join(zcodehome, "cli", "log", "zcode-2026-12-26.jsonl"),
    JSON.stringify({ providerId: "magpie" }) + "\n" + JSON.stringify({ providerId: "account:bigmodel-start-plan" }) + "\n",
  )
  res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "two" }] })
  expect(res.status).toBe(200)
  await res.text()
  expect(invocations()).toHaveLength(1)
  expect(invocations()[0].model).toBe("account:bigmodel-start-plan/GLM-5.4")
})

test("answers non-stream requests with one chat.completion", async () => {
  const res = await chat({
    model: "glm-5.3",
    stream: false,
    messages: [{ role: "user", content: "hi" }],
    reasoning_effort: "max",
  })
  expect(res.status).toBe(200)
  expect(res.headers.get("content-type")).toContain("application/json")
  const json = await res.json()
  expect(json.object).toBe("chat.completion")
  expect(json.model).toBe("glm-5.3")
  expect(json.choices[0].finish_reason).toBe("stop")
  expect(json.choices[0].message.content).toBe("hello from fake zcode")
  expect(json.choices[0].message.role).toBe("assistant")
  expect(json.usage).toEqual({
    prompt_tokens: 100,
    completion_tokens: 20,
    total_tokens: 120,
    prompt_tokens_details: { cached_tokens: 40 },
    completion_tokens_details: { reasoning_tokens: 5 },
  })
  const last = invocations().at(-1)
  expect(last.runtime).toBe("GLM-5.3")
  expect(last.effort).toBe("max")
})

test("maps x-magpie-effort and reasoning_effort onto zcode --effort", async () => {
  const effortOf = async (model, headers, extra = {}) => {
    const res = await chat({ model, stream: true, messages: [{ role: "user", content: "x" }], ...extra }, headers)
    expect(res.status).toBe(200)
    await res.text()
    return invocations().at(-1).effort
  }
  expect(await effortOf("glm-5.4", { "x-magpie-effort": "low" })).toBe("low")
  expect(await effortOf("glm-5.4", { "x-magpie-effort": "medium" })).toBe("high")
  expect(await effortOf("glm-5.4", { "x-magpie-effort": "xhigh" })).toBe("max")
  expect(await effortOf("glm-5.4", {}, { reasoning_effort: "high" })).toBe("high")
  expect(await effortOf("glm-5.4", { "x-magpie-effort": "none" })).toBe("low")
  expect(await effortOf("glm-5.2", { "x-magpie-effort": "low" })).toBe("high")
  expect(await effortOf("glm-5-turbo", { "x-magpie-effort": "high" })).toBe("enabled")
  expect(await effortOf("glm-5.4", { "x-magpie-effort": "auto" })).toBeNull()
})

test("parks a tool call, bridges it to zcode's MCP server, and streams the continuation", async () => {
  const tools = [
    {
      type: "function",
      function: {
        name: "echo",
        description: "Echo the given text back.",
        parameters: { type: "object", properties: { text: { type: "string" } }, required: ["text"] },
      },
    },
  ]
  const userMessage = { role: "user", content: 'USE_TOOL echo {"text":"hi"} please' }
  const first = await chat({ model: "glm-5.4", stream: true, messages: [userMessage], tools })
  expect(first.status).toBe(200)
  const one = collect((await readSSE(first)).events)
  expect(one.error).toBeNull()
  expect(one.content).toBe("Let me check. ")
  expect(one.finishes).toEqual(["tool_calls"])
  expect(one.toolCalls).toHaveLength(1)
  const tc = one.toolCalls[0]
  expect(tc.index).toBe(0)
  expect(tc.id).toMatch(/^call_[0-9a-f]+$/)
  expect(tc.type).toBe("function")
  expect(tc.function.name).toBe("echo")
  expect(tc.function.arguments).toBe('{"text":"hi"}')
  expect(one.usage.prompt_tokens).toBe(50)
  expect(one.usage.completion_tokens).toBe(10)

  // only one zcode process was started; it is waiting on the MCP tool call
  expect(invocations()).toHaveLength(1)
  const started = invocations()[0]
  expect(started.settings.features.mcp).toBe(true)
  const server = started.settings.mcp.servers.caller
  expect(server.type).toBe("stdio")
  expect(server.command).toBe(process.execPath)
  expect(server.args[0]).toEndWith("zcode-cli-mcp.mjs")
  expect(server.env.CCX_ZCODE_CLI_MCP_SESSION).toContain("mcp-session.json")
  expect(server.timeoutMs).toBe(30 * 60 * 1000)

  // the client answers the tool call with the next request
  const assistant = {
    role: "assistant",
    content: one.content,
    tool_calls: [{ id: tc.id, type: "function", function: { name: tc.function.name, arguments: tc.function.arguments } }],
  }
  const toolMessage = { role: "tool", tool_call_id: tc.id, content: "echo:hi" }
  const second = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [userMessage, assistant, toolMessage],
    tools,
  })
  expect(second.status).toBe(200)
  const two = collect((await readSSE(second)).events)
  expect(two.error).toBeNull()
  expect(two.content).toBe("tool said: echo:hi")
  expect(two.reasoning).toBe("reading the tool result")
  expect(two.finishes).toEqual(["stop"])
  // usage is what this second model pass spent, not the whole turn again
  expect(two.usage.prompt_tokens).toBe(80)
  expect(two.usage.completion_tokens).toBe(15)
  expect(two.usage.total_tokens).toBe(95)
  expect(two.usage.prompt_tokens_details.cached_tokens).toBe(20)

  expect(invocations()).toHaveLength(1)
  const records = logRecords()
  const listed = records.find((r) => r.mcpListed)
  expect(listed.mcpListed.map((t) => t.name)).toEqual(["echo"])
  expect(listed.mcpListed[0].inputSchema).toEqual(tools[0].function.parameters)
  const toolResult = records.find((r) => r.toolResult)
  expect(toolResult.toolResult).toEqual({ content: [{ type: "text", text: "echo:hi" }] })

  // the completed conversation is stored for resume
  const sessions = readJsonFile(join(ccxhome, "sessions.json"))
  const ids = Object.values(sessions.sessions).map((s) => s.sessionId)
  expect(ids).toContain("sess_fake_0001")
})

test("sanitizes tool names MCP does not accept and maps them back", async () => {
  const tools = [
    {
      type: "function",
      function: {
        name: "web.search/v2",
        description: "Search",
        parameters: { type: "object", properties: { q: { type: "string" } } },
      },
    },
  ]
  const userMessage = { role: "user", content: 'USE_TOOL web_search_v2 {"q":"ccx"} go' }
  const first = await chat({ model: "glm-5.4", stream: true, messages: [userMessage], tools })
  const one = collect((await readSSE(first)).events)
  expect(one.toolCalls[0].function.name).toBe("web.search/v2")
  const second = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      userMessage,
      {
        role: "assistant",
        content: one.content,
        tool_calls: [{ id: one.toolCalls[0].id, type: "function", function: one.toolCalls[0].function }],
      },
      { role: "tool", tool_call_id: one.toolCalls[0].id, content: "ok" },
    ],
    tools,
  })
  const two = collect((await readSSE(second)).events)
  expect(two.content).toBe("tool said: ok")
  const serverTools = logRecords().find((r) => r.mcpListed).mcpListed
  expect(serverTools.map((t) => t.name)).toEqual(["web_search_v2"])
})

test("replays the transcript when a tool result has no parked turn", async () => {
  const res = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      { role: "system", content: "Sys" },
      { role: "user", content: "earlier question" },
      {
        role: "assistant",
        content: null,
        tool_calls: [{ id: "call_orphan", type: "function", function: { name: "echo", arguments: '{"text":"x"}' } }],
      },
      { role: "tool", tool_call_id: "call_orphan", content: "echo:x" },
      { role: "user", content: "continue please" },
    ],
  })
  expect(res.status).toBe(200)
  const got = collect((await readSSE(res)).events)
  expect(got.content).toBe("hello from fake zcode")
  const calls = invocations()
  expect(calls).toHaveLength(1)
  const call = calls[0]
  expect(call.resume).toBeNull()
  expect(call.prompt).toContain("[system]\nSys")
  expect(call.prompt).toContain("[user]\nearlier question")
  expect(call.prompt).toContain('[tool call call_orphan] echo {"text":"x"}')
  expect(call.prompt).toContain("[tool result call_orphan]\necho:x")
  expect(call.prompt).toContain("[user]\ncontinue please")
})

test("resumes the stored zcode session for the next user message", async () => {
  process.env.FAKE_ZCODE_TEXT = "first answer"
  let res = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      { role: "system", content: "sys one" },
      { role: "user", content: "first question" },
    ],
  })
  expect(collect((await readSSE(res)).events).content).toBe("first answer")
  expect(invocations()).toHaveLength(1)

  process.env.FAKE_ZCODE_TEXT = "second answer"
  const history = [
    { role: "system", content: "sys one" },
    { role: "user", content: "first question" },
    { role: "assistant", content: "first answer" },
    { role: "user", content: "second question" },
  ]
  res = await chat({ model: "glm-5.4", stream: true, messages: history })
  expect(res.status).toBe(200)
  const got = collect((await readSSE(res)).events)
  expect(got.content).toBe("resumed:second answer")
  let last = invocations().at(-1)
  expect(last.resume).toBe("sess_fake_0001")
  expect(last.prompt).toBe("second question")
  expect(last.model).toMatch(/^account:bigmodel-.*\/GLM-5\.4$/)

  // a changed system prompt is a different conversation: fresh transcript
  res = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      { role: "system", content: "sys two" },
      { role: "user", content: "first question" },
      { role: "assistant", content: "first answer" },
      { role: "user", content: "second question" },
    ],
  })
  const got2 = collect((await readSSE(res)).events)
  expect(got2.content).toBe("second answer")
  last = invocations().at(-1)
  expect(last.resume).toBeNull()
  expect(last.prompt).toContain("[system]\nsys two")
  expect(last.prompt).toContain("[user]\nfirst question")
  expect(last.prompt).toContain("[assistant]\nfirst answer")
  expect(last.prompt).toContain("[user]\nsecond question")

  // the session id is kept under the conversation's prefix hash
  const state = readJsonFile(join(ccxhome, "sessions.json"))
  const key = sessionKey("glm-5.4", [
    { role: "system", content: "sys one" },
    { role: "user", content: "first question" },
    { role: "assistant", content: "first answer" },
  ])
  expect(state.sessions[key].sessionId).toBe("sess_fake_0001")
  expect(lookupSession(ccxhome, key).sessionId).toBe("sess_fake_0001")
})

test("falls back to a fresh transcript when the stored zcode session is gone", async () => {
  process.env.FAKE_ZCODE_TEXT = "answer one"
  let res = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      { role: "user", content: "q1" },
      { role: "assistant", content: "answer one" },
      { role: "user", content: "q2" },
    ],
  })
  // no prior session yet, so this is a fresh transcript
  expect(collect((await readSSE(res)).events).content).toBe("answer one")
  expect(invocations()).toHaveLength(1)
  expect(invocations()[0].resume).toBeNull()

  // the stored session (for q1 -> answer one) is reported missing by zcode
  process.env.FAKE_ZCODE_SESSION_MISSING = "sess_fake_0001"
  process.env.FAKE_ZCODE_TEXT = "answer three"
  res = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      { role: "user", content: "q1" },
      { role: "assistant", content: "answer one" },
      { role: "user", content: "q2" },
      { role: "assistant", content: "answer one" },
      { role: "user", content: "q3" },
    ],
  })
  const got = collect((await readSSE(res)).events)
  expect(got.content).toBe("answer three")
  const calls = invocations()
  expect(calls).toHaveLength(3)
  expect(calls[1].resume).toBe("sess_fake_0001")
  expect(calls[2].resume).toBeNull()
  expect(calls[2].prompt).toContain("[user]\nq1")
  expect(calls[2].prompt).toContain("[assistant]\nanswer one")
  expect(calls[2].prompt).toContain("[user]\nq3")
})

test("treats zcode's concurrency cap as a transient 429 and stops trying account providers", async () => {
  process.env.FAKE_ZCODE_BUSY = "*"
  const started = Date.now()
  let res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "hi" }] })
  expect(res.status).toBe(429)
  expect(res.headers.get("retry-after")).toBe("5")
  let body = await res.json()
  expect(body.error.type).toBe("rate_limit_error")
  expect(body.error.code).toBe("rate_limit_exceeded")
  expect(body.error.message).toContain("Too many requests in progress")
  expect(body.error.message).toContain("concurrency limit")
  expect(body.error.message).not.toContain("tried:")
  expect(invocations()).toHaveLength(1)
  expect(Date.now() - started).toBeLessThan(3000)

  // even after a registry miss on the first candidate, a busy account stops
  // the walk instead of asking every remaining account plan
  rmSync(fakeLog, { force: true })
  process.env.FAKE_ZCODE_FAIL_REGISTRY = "account:bigmodel-individual-coding-plan"
  res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "hi again" }] })
  expect(res.status).toBe(429)
  body = await res.json()
  expect(body.error.code).toBe("rate_limit_exceeded")
  expect(body.error.message).not.toContain("tried:")
  expect(invocations()).toHaveLength(2)
})

test("kills zcode -p when the caller aborts before the first token", async () => {
  process.env.FAKE_ZCODE_SLOW_MS = "5000"
  const pidfile = join(root, "slow.pid")
  process.env.FAKE_ZCODE_PIDFILE = pidfile
  const ac = new AbortController()
  const pending = loader
    .fetch("http://127.0.0.1:9/v1/chat/completions", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "slow" }] }),
      signal: ac.signal,
    })
    .then((r) => r.text())
    .then(() => null, (e) => e)
  for (let i = 0; i < 80 && !existsSync(pidfile); i++) await new Promise((r) => setTimeout(r, 25))
  expect(existsSync(pidfile)).toBe(true)
  const pid = Number(readFileSync(pidfile, "utf8"))
  ac.abort()
  const err = await pending
  expect(err).toBeTruthy()
  let gone = false
  for (let i = 0; i < 80; i++) {
    try {
      process.kill(pid, 0)
    } catch {
      gone = true
      break
    }
    await new Promise((r) => setTimeout(r, 25))
  }
  expect(gone).toBe(true)
})

test("reports quota, auth and registry failures as HTTP errors", async () => {
  process.env.FAKE_ZCODE_QUOTA = "*"
  let res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "hi" }] })
  expect(res.status).toBe(429)
  let body = await res.json()
  expect(body.error.type).toBe("rate_limit_error")
  expect(body.error.code).toBe("insufficient_quota")
  expect(body.error.message).toContain("Insufficient Start Plan balance")

  process.env.FAKE_ZCODE_QUOTA = ""
  process.env.FAKE_ZCODE_FAIL_REGISTRY = "*"
  res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "hi" }] })
  expect(res.status).toBe(400)
  body = await res.json()
  expect(body.error.code).toBe("provider_unavailable")
  expect(body.error.message).toContain("did not accept any ZCode account provider for GLM-5.4")
  expect(body.error.message).toContain("account:bigmodel-individual-coding-plan")

  process.env.FAKE_ZCODE_FAIL_REGISTRY = ""
  process.env.FAKE_ZCODE_AUTH_FAIL = "*"
  res = await chat({ model: "glm-5.4", stream: true, messages: [{ role: "user", content: "hi" }] })
  expect(res.status).toBe(401)
  body = await res.json()
  expect(body.error.type).toBe("authentication_error")
  expect(body.error.code).toBe("not_signed_in")

  res = await chat({ model: "no-such-model", stream: true, messages: [{ role: "user", content: "hi" }] })
  expect(res.status).toBe(404)
  body = await res.json()
  expect(body.error.code).toBe("model_not_found")
})

test("serves GET /models and refuses unknown endpoints", async () => {
  const res = await loader.fetch("http://127.0.0.1:9/v1/models", { method: "GET" })
  expect(res.status).toBe(200)
  const body = await res.json()
  expect(body.data.map((m) => m.id)).toEqual(["glm-5.4", "glm-5.3", "glm-5.3-flash", "glm-5.2", "glm-5-turbo"])
  const other = await loader.fetch("http://127.0.0.1:9/v1/embeddings", { method: "POST", body: "{}" })
  expect(other.status).toBe(404)
})

test("passthrough of extra zcode options: model override and attachments", async () => {
  process.env.CCX_ZCODE_CLI_MODEL_OVERRIDE = "magpie/大力"
  const png = Buffer.from("89504e470d0a1a0a0000000d49484452", "hex").toString("base64")
  const res = await chat({
    model: "glm-5.4",
    stream: true,
    messages: [
      {
        role: "user",
        content: [
          { type: "text", text: "what is this" },
          { type: "image_url", image_url: { url: `data:image/png;base64,${png}` } },
        ],
      },
    ],
  })
  expect(res.status).toBe(200)
  await res.text()
  const calls = invocations()
  expect(calls).toHaveLength(1)
  expect(calls[0].model).toBe("magpie/大力")
  expect(calls[0].attaches).toHaveLength(1)
  expect(calls[0].attaches[0]).toMatch(/attachment-1\.png$/)
  expect(calls[0].prompt).toContain("[user]\nwhat is this")
})

test("the MCP stdio script answers initialize, tools/list and unknown methods", async () => {
  const sessionDir = join(root, "mcp-unit")
  mkdirSync(sessionDir, { recursive: true })
  const sessionFile = join(sessionDir, "session.json")
  writeFileSync(
    sessionFile,
    JSON.stringify({
      tools: [
        {
          name: "echo",
          description: "Echo",
          inputSchema: { type: "object", properties: { text: { type: "string" } } },
        },
      ],
      bridgeUrl: "http://127.0.0.1:9/call",
      token: "t",
      timeoutMs: 5000,
    }),
  )
  const script = fileURLToPath(new URL("./zcode-cli-mcp.mjs", import.meta.url))
  const child = spawn(process.execPath, [script], {
    env: { ...process.env, CCX_ZCODE_CLI_MCP_SESSION: sessionFile },
    stdio: ["pipe", "pipe", "pipe"],
  })
  const lines = []
  let buf = ""
  child.stdout.on("data", (d) => {
    buf += String(d)
    let i
    while ((i = buf.indexOf("\n")) >= 0) {
      lines.push(JSON.parse(buf.slice(0, i)))
      buf = buf.slice(i + 1)
    }
  })
  const waitFor = async (n) => {
    const start = Date.now()
    while (lines.length < n && Date.now() - start < 5000) await new Promise((r) => setTimeout(r, 20))
    return lines[n - 1]
  }
  const write = (obj) => child.stdin.write(JSON.stringify(obj) + "\n")
  write({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18" } })
  const init = await waitFor(1)
  expect(init.result.protocolVersion).toBe("2025-06-18")
  expect(init.result.serverInfo.name).toBe("ccx-zcode-cli")
  expect(init.result.capabilities.tools).toEqual({})
  write({ jsonrpc: "2.0", method: "notifications/initialized" })
  write({ jsonrpc: "2.0", id: 2, method: "tools/list" })
  const listed = await waitFor(2)
  expect(listed.result.tools).toEqual([
    { name: "echo", description: "Echo", inputSchema: { type: "object", properties: { text: { type: "string" } } } },
  ])
  write({ jsonrpc: "2.0", id: 3, method: "ping" })
  expect((await waitFor(3)).result).toEqual({})
  write({ jsonrpc: "2.0", id: 4, method: "resources/list" })
  const unknown = await waitFor(4)
  expect(unknown.error.code).toBe(-32601)
  child.kill()
})

test("package.json makes the market card say ZCode CLI and classifies ccx as a provider", () => {
  const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"))
  expect(pkg.name).toBe("ccx-claudecodex")
  expect(pkg.magpie.name).toContain("ZCode CLI")
  expect(pkg.magpie.name).toContain("ccx")
  expect(pkg.magpie.name).toContain("额度")
  expect(Buffer.byteLength(pkg.magpie.name)).toBeLessThanOrEqual(80)
  // Discover search matches the card's name and the summary in the current
  // language, so both summaries must say ZCode CLI, ccx, zcode -p, quota,
  // expiry and context in the first sentences.
  expect(pkg.magpie.summary.en).toContain("ZCode CLI")
  expect(pkg.magpie.summary.en).toContain("ccx")
  expect(pkg.magpie.summary.en).toContain("zcode -p")
  expect(pkg.magpie.summary.en).toMatch(/quota/i)
  expect(pkg.magpie.summary.en).toMatch(/expiry/i)
  expect(pkg.magpie.summary.en).toMatch(/context window/i)
  expect(pkg.magpie.summary.zh).toContain("ZCode CLI")
  expect(pkg.magpie.summary.zh).toContain("ccx")
  expect(pkg.magpie.summary.zh).toContain("zcode -p")
  expect(pkg.magpie.summary.zh).toContain("额度")
  expect(pkg.magpie.summary.zh).toContain("到期时间")
  expect(pkg.magpie.summary.zh).toContain("上下文窗口")
  expect(Buffer.byteLength(pkg.magpie.summary.en)).toBeLessThanOrEqual(300)
  expect(Buffer.byteLength(pkg.magpie.summary.zh)).toBeLessThanOrEqual(300)
  for (const s of [pkg.magpie.name, ...Object.values(pkg.magpie.summary)]) {
    expect(s).not.toMatch(/[\r\n\t\u0000-\u001f]/)
    expect(s.trim()).toBe(s)
  }
  expect(pkg.keywords).toContain("magpie-plugin")
  expect(pkg.keywords).toContain("zcode-cli")
  expect(pkg.keywords).not.toContain("magpie-tools")
  expect(pkg.magpie.providers["zcode-cli"].localFolder).toBe(true)
  expect(pkg.description).toContain("ZCode CLI")
  expect(MODELS["glm-5.4"].runtime).toBe("GLM-5.4")
  // candidates exist for every model
  for (const m of Object.values(MODELS)) {
    expect(candidatesFor(m.runtime, process.env).length).toBeGreaterThan(0)
  }
  expect(startTimeout(process.env)).toBe(120_000)
})