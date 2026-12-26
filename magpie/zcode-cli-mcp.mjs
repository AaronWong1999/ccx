// The stdio MCP server zcode starts for one ccx ZCode CLI turn. zcode reads
// its configuration from the turn's isolated settings file (mcp.servers.caller)
// and talks JSON-RPC over stdin/stdout. It lists the tools Magpie's request
// carried and forwards every tools/call to the ccx plugin's local HTTP bridge,
// which owns the HTTP response the tool result must go back to.
import { readFileSync } from "node:fs"
import { createInterface } from "node:readline"

const VERSION = (() => {
  try {
    return JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8")).version || "0"
  } catch {
    return "0"
  }
})()

let session = { tools: [], bridgeUrl: "", token: "", timeoutMs: 30 * 60 * 1000 }
try {
  const file = process.env.CCX_ZCODE_CLI_MCP_SESSION || ""
  if (file) session = { ...session, ...JSON.parse(readFileSync(file, "utf8")) }
} catch {}

const tools = Array.isArray(session.tools) ? session.tools : []
const send = (msg) => process.stdout.write(JSON.stringify(msg) + "\n")
const reply = (id, result) => send({ jsonrpc: "2.0", id, result })
const fail = (id, code, message) => send({ jsonrpc: "2.0", id, error: { code, message } })

async function callTool(name, args) {
  const known = tools.find((t) => t && t.name === name)
  if (!known) {
    return { content: [{ type: "text", text: `ccx zcode-cli: no tool named ${name} in this request` }], isError: true }
  }
  if (!session.bridgeUrl) {
    return { content: [{ type: "text", text: "ccx zcode-cli: no bridge is configured for this turn" }], isError: true }
  }
  try {
    const limit = Number(session.timeoutMs) > 0 ? Number(session.timeoutMs) : 30 * 60 * 1000
    const res = await fetch(session.bridgeUrl, {
      method: "POST",
      headers: { "content-type": "application/json", "x-ccx-token": String(session.token || "") },
      body: JSON.stringify({ name, arguments: args && typeof args === "object" ? args : {} }),
      signal: AbortSignal.timeout(limit),
    })
    const data = await res.json().catch(() => null)
    if (!res.ok || !data) {
      const said = data && data.error ? data.error : `HTTP ${res.status}`
      return { content: [{ type: "text", text: `ccx zcode-cli: the tool call was not accepted: ${said}` }], isError: true }
    }
    const content = Array.isArray(data.content)
      ? data.content
      : [{ type: "text", text: typeof data.content === "string" ? data.content : JSON.stringify(data.content ?? "") }]
    return { content, ...(data.isError ? { isError: true } : {}) }
  } catch (e) {
    return {
      content: [{ type: "text", text: `ccx zcode-cli: the tool call failed: ${e && e.message ? e.message : String(e)}` }],
      isError: true,
    }
  }
}

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity })
rl.on("line", async (line) => {
  const text = line.trim()
  if (!text) return
  let msg
  try {
    msg = JSON.parse(text)
  } catch {
    return
  }
  if (!msg || typeof msg !== "object") return
  const { id, method, params } = msg
  if (id === undefined || id === null) return // notification
  try {
    if (method === "initialize") {
      const asked =
        params && typeof params.protocolVersion === "string" && params.protocolVersion ? params.protocolVersion : "2025-06-18"
      return reply(id, {
        protocolVersion: asked,
        capabilities: { tools: {} },
        serverInfo: { name: "ccx-zcode-cli", version: VERSION },
      })
    }
    if (method === "ping") return reply(id, {})
    if (method === "tools/list") {
      return reply(id, {
        tools: tools.map((t) => ({
          name: t.name,
          description: t.description || "",
          inputSchema: t.inputSchema || { type: "object", properties: {} },
        })),
      })
    }
    if (method === "tools/call") {
      const result = await callTool(params?.name, params?.arguments)
      return reply(id, result)
    }
    return fail(id, -32601, `method not found: ${method}`)
  } catch (e) {
    return fail(id, -32603, e && e.message ? e.message : String(e))
  }
})
rl.on("close", () => process.exit(0))