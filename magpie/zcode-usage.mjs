// ZCode quota for Magpie's provider card (auth.usage hook).
//
// The ZCode CLI has no quota command, so ccx reads the same data the ZCode
// desktop shows:
//   * Start Plan / gift plans: GET https://zcode.z.ai/api/v1/zcode-plan/billing/balance
//     with the login's zcodejwttoken and the ZCode client headers, gated by
//     app_version (zcodeAppVersion). Each active plan's buckets become quota
//     windows with the model name, used/total tokens, remaining tokens and
//     expiry (runsOutAt, plus the card header's plan + until date).
//   * GLM Coding Plan: GET https://open.bigmodel.cn/api/monitor/usage/quota/limit
//     (BigModel) or https://api.z.ai/api/monitor/usage/quota/limit (Z.ai)
//     with the linked BigModel / site access token; five-hour and weekly
//     windows become resetsAt windows.
// The credentials are read read-only by zcode-credentials.mjs under the zcode
// CLI's own Node.js (the binary the macOS keychain item trusts), so no
// keychain dialog appears; tokens never leave memory and are never logged.
import { spawn } from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import {
  SIGNED_OUT_GUIDE,
  accountId,
  credentialsInfo,
  credentialsPath,
  findKeyringModule,
  findNode,
  findZcodeCli,
  isAbortError,
  nodeCommand,
  zcodeAppVersion,
  zcodeDeviceMid,
} from "./zcode-cli-core.mjs"

const HELPER = fileURLToPath(new URL("./zcode-credentials.mjs", import.meta.url))
const ZCODE_API = "https://zcode.z.ai"
const BIGMODEL_MONITOR_ROOTS = ["https://bigmodel.cn", "https://open.bigmodel.cn"]
const ZAI_MONITOR_ROOT = "https://api.z.ai"

function num(v) {
  if (typeof v === "number" && Number.isFinite(v)) return v
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v.trim())
    if (Number.isFinite(n)) return n
  }
  return undefined
}

function toIso(secondsOrMs) {
  const n = num(secondsOrMs)
  if (n === undefined || n <= 0) return ""
  const ms = n > 1e12 ? n : n * 1000
  return new Date(ms).toISOString()
}

const compact = (n) => (Number.isInteger(n) ? String(n) : Number(n).toFixed(2).replace(/0+$/, "").replace(/\.$/, ""))

function localTime(sec) {
  const n = num(sec)
  if (n === undefined || n <= 0) return ""
  const d = new Date(n > 1e12 ? n : n * 1000)
  const two = (x) => String(x).padStart(2, "0")
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`
}

// --------------------------------------------------------------- credentials

function quotaError(code, message, extra = {}) {
  const e = new Error(message)
  e.code = code
  Object.assign(e, extra)
  return e
}

// readCredentialMaterial spawns the helper under the zcode CLI's Node.js.
export function readCredentialMaterial(env = process.env, { signal, timeoutMs = 20_000, spawnImpl = spawn } = {}) {
  const info = credentialsInfo(env)
  if (!info.signedIn) {
    return Promise.reject(quotaError("CREDENTIALS_MISSING", SIGNED_OUT_GUIDE))
  }
  const node = findNode(env) || nodeCommand(env)
  const cli = findZcodeCli(env)
  const keyring = findKeyringModule(cli)
  return new Promise((resolve, reject) => {
    let child
    try {
      child = spawnImpl(node, [HELPER, credentialsPath(env), keyring || ""], {
        env,
        stdio: ["ignore", "pipe", "pipe"],
      })
    } catch (e) {
      reject(quotaError("CREDENTIALS_HELPER_FAILED", `could not start the credential helper: ${e?.message || e}`))
      return
    }
    let stdout = ""
    let stderr = ""
    let settled = false
    const timer = setTimeout(() => {
      if (settled) return
      settled = true
      try { child.kill("SIGTERM") } catch {}
      reject(quotaError("KEYCHAIN_TIMEOUT", "the system keychain did not answer in time"))
    }, Math.max(1000, Number(timeoutMs) || 20_000))
    const onAbort = () => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      try { child.kill("SIGTERM") } catch {}
      reject(Object.assign(new Error("The request was aborted"), { name: "AbortError" }))
    }
    if (signal) {
      if (signal.aborted) return onAbort()
      signal.addEventListener("abort", onAbort, { once: true })
    }
    child.stdout?.on("data", (d) => {
      stdout = (stdout + String(d)).slice(-512 * 1024)
    })
    child.stderr?.on("data", (d) => {
      stderr = (stderr + String(d)).slice(-4000)
    })
    child.on("error", (e) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      reject(quotaError("CREDENTIALS_HELPER_FAILED", `could not run the credential helper: ${e?.message || e}`))
    })
    child.on("exit", () => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (signal) signal.removeEventListener("abort", onAbort)
      let parsed = null
      try {
        parsed = JSON.parse(stdout)
      } catch {}
      if (parsed && parsed.ok === true) {
        resolve({
          activeProvider: String(parsed.activeProvider || ""),
          zcodeJwt: String(parsed.zcodeJwt || ""),
          linkedBigModel: parsed.linkedBigModel || null,
          accessTokens: parsed.accessTokens && typeof parsed.accessTokens === "object" ? parsed.accessTokens : {},
          user: parsed.user || null,
        })
        return
      }
      const code = parsed?.error?.code || "CREDENTIALS_READ_FAILED"
      const msg = parsed?.error?.message || stderr.trim() || "could not read the saved ZCode login"
      reject(quotaError(code, msg))
    })
  })
}

// --------------------------------------------------------------- Start Plan

// normalizeStartPlanBalance turns the billing/balance reply into usage
// windows. One-time buckets (the Start Plan's "one_time" grant) report when
// their remaining tokens expire via runsOutAt; recurring buckets reset via
// resetsAt. Plans that have not started yet are listed as aside windows.
export function normalizeStartPlanBalance(payload, nowMs = Date.now()) {
  const data = payload && typeof payload === "object" && payload.data && typeof payload.data === "object" ? payload.data : payload
  if (payload && typeof payload === "object" && payload.code != null && ![0, 200, "0", "200"].includes(payload.code)) {
    throw new Error(String(payload.msg || payload.message || `ZCode balance error ${payload.code}`))
  }
  if (!data || typeof data !== "object") return { windows: [], plan: "", until: "", renew: "off" }
  const nowSec = num(data.server_time) > 0 ? num(data.server_time) : Math.floor(nowMs / 1000)
  const str = (v) => (typeof v === "string" ? v.trim() : "")
  const plans = Array.isArray(data.plans) ? data.plans : []
  const balances = Array.isArray(data.balances) ? data.balances : []
  const samePlan = (b, p) => (b.user_plan_id && p.user_plan_id ? str(b.user_plan_id) === str(p.user_plan_id) : str(b.plan_id) === str(p.plan_id))

  const statusOf = (p) => str(p?.status).toLowerCase()
  const startsAt = (p) => num(p?.starts_at)
  const endsAt = (p) => num(p?.ends_at)
  const pending = plans
    .filter((p) => {
      const st = statusOf(p)
      return st !== "expired" && startsAt(p) !== undefined && startsAt(p) > nowSec
    })
    .sort((a, b) => startsAt(a) - startsAt(b))
  const live = plans.filter((p) => {
    const st = statusOf(p)
    if (st !== "active") return false
    const start = startsAt(p)
    if (start !== undefined && start > nowSec) return false
    const end = endsAt(p)
    return !(end !== undefined && end > 0 && end <= nowSec)
  })

  // the card header names the live plan that ends soonest (or the first
  // pending one when nothing is active yet)
  let header = null
  for (const p of live) {
    const end = endsAt(p)
    if (header && !(end !== undefined && end > 0 && (!num(header.end) || end < num(header.end)))) continue
    header = { name: str(p.name) || "ZCode Start Plan", end }
  }
  if (!header && pending.length) {
    header = { name: str(pending[0].name) || "ZCode Start Plan", end: endsAt(pending[0]) }
  }

  const entitlementPeriod = (balance, plan) => {
    for (const e of Array.isArray(plan?.entitlements) ? plan.entitlements : []) {
      if (str(e?.entitlement_id) === str(balance?.entitlement_id) && str(e?.period)) return str(e.period).toLowerCase()
    }
    return ""
  }
  const bucketModels = (b) => (Array.isArray(b.capabilities) ? b.capabilities : [])
    .map((c) => String(c ?? "").trim())
    .filter((c) => c.startsWith("model:") || !c.includes(":"))
    .map((c) => c.replace(/^model:/, "").trim())
    .filter(Boolean)

  const severalPlans = live.length > 1
  const windows = []
  for (const b of balances) {
    const owner = live.find((p) => samePlan(b, p))
    if (!owner) continue
    const exp = num(b.expires_at)
    if (exp !== undefined && exp > 0 && exp <= nowSec) continue
    const total = num(b.total_units)
    const left = num(b.remaining_units)
    const available = num(b.available_units)
    let used = num(b.used_units)
    if (total === undefined && used === undefined && left === undefined && available === undefined) continue
    if (used === undefined && total !== undefined && (left !== undefined || available !== undefined)) {
      used = Math.max(0, total - (left !== undefined ? left : available))
    }
    const showName = str(b.show_name)
    const models = bucketModels(b)
    const base = showName || models.join(", ") || "Credits"
    const planName = str(owner.name) || "ZCode Start Plan"
    const w = {
      name: severalPlans ? `${base} · ${planName}` : base,
      used: 0,
      amount: 0,
      limit: 0,
    }
    if (total !== undefined && total > 0) {
      const u = Number(used ?? 0)
      w.used = (100 * u) / total
      w.amount = u
      w.limit = total
      w.display = `${compact(u)} / ${compact(total)}`
    } else if (used !== undefined) {
      w.used = 0
      w.display = `${compact(used)} used`
    }
    if (exp !== undefined && exp > 0) {
      const iso = toIso(exp)
      const period = entitlementPeriod(b, owner)
      const recurring = /daily|day|week|month/.test(period)
      if (recurring) {
        w.resetsAt = iso
      } else {
        // one-time grant: what is left disappears at expires_at
        w.runsOutAt = iso
        w.runsOut = Math.max(0, available ?? left ?? (total !== undefined ? Math.max(0, total - (used ?? 0)) : 0))
        w.unit = total !== undefined && total > 0 ? "tokens" : ""
      }
    }
    const started = num(b.period_start)
    if (started !== undefined && started > 0 && (w.resetsAt || w.runsOutAt)) w.startsAt = toIso(started)
    const periodEnd = num(b.period_end)
    if (started !== undefined && periodEnd !== undefined && periodEnd > started) w.span = Math.trunc(periodEnd - started)
    windows.push(w)
  }
  for (const p of pending) {
    windows.push({
      name: "ZCode gift plan not started yet",
      used: 0,
      aside: true,
      display: `${str(p.name) || "ZCode Start Plan"} · ${localTime(startsAt(p))}`,
      startsAt: toIso(startsAt(p)),
    })
  }
  return {
    windows,
    plan: header?.name || "",
    until: header?.end ? toIso(header.end) : "",
    renew: "off",
  }
}

// -------------------------------------------------------------- Coding Plan

// spanOf reads a limit's window in seconds (unit 3 = hours, 5 = months,
// 6 = weeks, as ZCode's Coding Plan API reports them).
function spanOf(unit, n) {
  n = Math.trunc(Number(n) || 0)
  if (unit === 3 && n <= 0) n = 5
  n = Math.max(n, 1)
  return { 1: 60, 3: 3600, 4: 86400, 5: 30 * 86400, 6: 7 * 86400 }[unit] * n || 0
}

function windowName(span) {
  if (span === 0) return "Credits"
  if (span < 86400) return `${Math.trunc(span / 3600)} hours`
  if (span === 7 * 86400) return "Weekly"
  if (span >= 28 * 86400) return "Monthly"
  return `${Math.trunc(span / 86400)} days`
}

// normalizeCodingPlanQuota maps /api/monitor/usage/quota/limit's limits to
// windows, the same way Magpie's own zcode plugin does: the whole less what
// remains (or currentValue) gives the share when both are told, else the
// percentage. TIME_LIMIT is the month's MCP tool calls and is shown aside.
export function normalizeCodingPlanQuota(payload, nowMs = Date.now()) {
  if (payload && typeof payload === "object" && payload.code != null && ![0, 200, "0", "200"].includes(payload.code)) {
    throw new Error(String(payload.msg || payload.message || `Coding Plan quota error ${payload.code}`))
  }
  const data = payload && typeof payload === "object" && payload.data && typeof payload.data === "object" ? payload.data : payload
  if (!data || typeof data !== "object") return { windows: [], plan: "", until: "", renew: "" }
  const out = []
  for (const x of Array.isArray(data.limits) ? data.limits : []) {
    const span = spanOf(Math.trunc(Number(x?.unit) || 0), x?.number)
    const w = { name: windowName(span), used: 0 }
    if (String(x?.type ?? "").toUpperCase() === "TIME_LIMIT") {
      w.name = "MCP · Month"
      w.aside = true
    }
    if (typeof x?.percentage === "number" && Number.isFinite(x.percentage)) w.used = x.percentage
    if (x?.usage === 0) {
      w.used = 0
      w.aside = true
    }
    if (typeof x?.usage === "number" && x.usage > 0) {
      const total = x.usage
      if (typeof x?.remaining === "number" && Number.isFinite(x.remaining)) {
        const used = Math.max(0, total - x.remaining)
        w.used = (100 * used) / total
        w.amount = used
        w.limit = total
        w.display = `${compact(used)} / ${compact(total)}`
      } else if (typeof x?.currentValue === "number" && Number.isFinite(x.currentValue)) {
        if (typeof x?.percentage !== "number") w.used = (100 * x.currentValue) / total
        w.amount = x.currentValue
        w.limit = total
        w.display = `${compact(x.currentValue)} / ${compact(total)}`
      }
    }
    const reset = num(x?.nextResetTime)
    if (reset !== undefined && reset > 0) w.resetsAt = toIso(reset)
    if (span) w.span = span
    out.push(w)
  }
  const level = typeof data.level === "string" ? data.level.trim() : ""
  return {
    windows: out,
    plan: level ? `GLM Coding ${level[0].toUpperCase()}${level.slice(1)}` : "",
    until: "",
    renew: "",
  }
}

// ----------------------------------------------------------------- fetching

function startPlanHeaders(env, jwt, version) {
  const platform = `${process.platform}-${process.arch}`
  const osCategory = process.platform === "darwin" ? "macos" : process.platform === "win32" ? "windows" : "linux"
  let tz = "Asia/Shanghai"
  try {
    tz = Intl.DateTimeFormat().resolvedOptions().timeZone || tz
  } catch {}
  return {
    Accept: "application/json",
    Authorization: `Bearer ${jwt}`,
    "X-ZCode-App-Version": version,
    "X-Platform": platform,
    "X-Release-Channel": "stable",
    "X-Client-Language": "zh-CN",
    "X-Client-Timezone": tz,
    "X-Os-Category": osCategory,
    "X-Os-Version": os.release(),
    "X-Device-Mid": zcodeDeviceMid(env),
    "User-Agent": `ZCode/${version}`,
    "HTTP-Referer": ZCODE_API,
    "X-Title": "Z Code@electron",
  }
}

async function fetchJson(fetchImpl, url, init, timeoutMs = 8000) {
  const outer = init?.signal
  const ctrl = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    ctrl.abort()
  }, Math.max(1000, Number(timeoutMs) || 8000))
  const onAbort = () => ctrl.abort()
  if (outer) {
    if (outer.aborted) ctrl.abort()
    else outer.addEventListener("abort", onAbort, { once: true })
  }
  let res
  try {
    res = await fetchImpl(url, { ...init, signal: ctrl.signal })
  } catch (e) {
    if (outer?.aborted) throw e
    if (timedOut) throw quotaError("ZCODE_TIMEOUT", "ZCode quota request timed out")
    throw e
  } finally {
    clearTimeout(timer)
    if (outer) outer.removeEventListener("abort", onAbort)
  }
  const text = await res.text()
  let env = null
  try {
    env = JSON.parse(text)
  } catch {}
  const code = env?.code
  const codeOk = code === undefined || [0, 200, "0", "200"].includes(code)
  if (!res.ok || !codeOk) {
    const msg = env?.msg || env?.message || (typeof env?.error === "string" ? env.error : "") || env?.error?.message || `HTTP ${res.status}`
    throw quotaError(res.status === 401 || res.status === 403 ? "ZCODE_UNAUTHORIZED" : "ZCODE_API_ERROR", String(msg), {
      status: res.status,
      envCode: code === undefined ? undefined : Number(code),
    })
  }
  return env ?? {}
}

function jwtExpired(token, nowMs) {
  const parts = String(token || "").split(".")
  if (parts.length !== 3) return false
  try {
    const claims = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8"))
    const exp = Number(claims.exp)
    return Number.isFinite(exp) && exp > 0 && exp * 1000 <= nowMs
  } catch {
    return false
  }
}

function looksNoCodingPlan(e) {
  return /not exist.*coding\s*plan|no\s+coding\s*plan|不存在\s*coding\s*plan|没有\s*coding\s*plan|无\s*coding\s*plan/i.test(String(e?.message || ""))
}

// codingCandidates lists the monitor endpoints worth asking for a Coding
// Plan: the BigModel account ZCode linked to a China sign-in, else the
// active site's access token. Expired JWTs are skipped.
function codingCandidates(material, nowMs) {
  const out = []
  const seen = new Set()
  const add = (root, token, label) => {
    const t = String(token || "").trim()
    if (!t || jwtExpired(t, nowMs)) return
    const key = `${root}\0${t}`
    if (seen.has(key)) return
    seen.add(key)
    out.push({ root, token: t, label })
  }
  const linked = material.linkedBigModel
  if (linked && linked.accessToken) add(BIGMODEL_MONITOR_ROOTS[0], linked.accessToken, "bigmodel")
  const active = material.activeProvider
  if (active === "zai") add(ZAI_MONITOR_ROOT, material.accessTokens?.zai, "zai")
  else if (active === "zai_cn" || active === "bigmodel") add(BIGMODEL_MONITOR_ROOTS[0], material.accessTokens?.[active], active)
  // if the active site gave no token (or it is expired), still try any
  // other available site token once: accounts can be linked either way
  if (!out.length) {
    add(ZAI_MONITOR_ROOT, material.accessTokens?.zai, "zai")
    add(BIGMODEL_MONITOR_ROOTS[0], material.accessTokens?.bigmodel, "bigmodel")
    add(BIGMODEL_MONITOR_ROOTS[0], material.accessTokens?.zai_cn, "zai_cn")
  }
  return out
}

// quotaSnapshot reads the saved login and returns the provider card's
// usage object ({plan, until, renew, user, windows}). Throws a helpful error
// when neither a Start Plan nor a Coding Plan quota could be read.
export async function quotaSnapshot(env = process.env, opts = {}) {
  const nowMs = Number.isFinite(opts.now) ? opts.now : Date.now()
  const fetchImpl = opts.fetch || globalThis.fetch
  if (typeof fetchImpl !== "function") throw new Error("fetch is not available")
  const material = opts.material || (await readCredentialMaterial(env, { signal: opts.signal, timeoutMs: opts.credentialTimeoutMs }))

  let gift = null
  let giftErr = null
  if (material.zcodeJwt) {
    try {
      const version = zcodeAppVersion(env)
      const url = `${ZCODE_API}/api/v1/zcode-plan/billing/balance?app_version=${encodeURIComponent(version)}`
      const raw = await fetchJson(fetchImpl, url, {
        method: "GET",
        headers: startPlanHeaders(env, material.zcodeJwt, version),
        signal: opts.signal,
      }, opts.timeoutMs)
      gift = normalizeStartPlanBalance(raw, nowMs)
    } catch (e) {
      if (isAbortError(e)) throw e
      giftErr = e
    }
  }

  let coding = null
  let codingErr = null
  const candidates = codingCandidates(material, nowMs)
  for (const c of candidates) {
    try {
      const raw = await fetchJson(fetchImpl, `${c.root}/api/monitor/usage/quota/limit`, {
        method: "GET",
        headers: { Accept: "application/json", Authorization: `Bearer ${c.token}`, "User-Agent": `ccx/${opts.version || "0"}` },
        signal: opts.signal,
      }, opts.timeoutMs)
      coding = normalizeCodingPlanQuota(raw, nowMs)
      break
    } catch (e) {
      if (isAbortError(e)) throw e
      codingErr = e
      // "no coding plan" is an account fact, not a reason to try more hosts
      if (looksNoCodingPlan(e)) break
    }
  }

  const giftWindows = gift?.windows || []
  const codingWindows = coding?.windows || []
  const liveCoding = codingWindows.filter((w) => !w.aside)
  const liveGift = giftWindows.filter((w) => !w.aside)
  const windows = [...giftWindows, ...codingWindows]
  const user = material.user?.name || material.user?.email || ""

  if (!windows.length) {
    if (giftErr && giftErr.code === "ZCODE_UNAUTHORIZED") throw quotaError("ZCODE_UNAUTHORIZED", "ZCode sign-in expired")
    if (giftErr && codingErr) {
      throw quotaError(giftErr.code || "ZCODE_API_ERROR", `${giftErr.message || "Start Plan balance failed"}; ${codingErr.message || "Coding Plan quota failed"}`)
    }
    if (giftErr) throw quotaError(giftErr.code || "ZCODE_API_ERROR", String(giftErr.message || "Start Plan balance failed"))
    if (codingErr && !looksNoCodingPlan(codingErr)) throw quotaError(codingErr.code || "ZCODE_API_ERROR", String(codingErr.message || "Coding Plan quota failed"))
    throw quotaError("ZCODE_NO_PLAN", "no active ZCode Start Plan or GLM Coding Plan")
  }
  // A plan only counts when a live (non-aside) window exists or the plan is
  // pending; otherwise the card would say "No allowance reported".
  const out = { windows, user }
  if (gift && (liveGift.length || !liveCoding.length) && (gift.plan || gift.until)) {
    if (gift.plan) out.plan = gift.plan
    if (gift.until) out.until = gift.until
    out.renew = "off"
  } else if (coding && (coding.plan || coding.until)) {
    if (coding.plan) out.plan = coding.plan
    if (coding.until) out.until = coding.until
    if (coding.renew) out.renew = coding.renew
  } else if (gift?.plan) {
    out.plan = gift.plan
    if (gift.until) out.until = gift.until
    out.renew = "off"
  }
  return out
}

// ------------------------------------------------------------- usage entry

function friendlyError(e) {
  const code = e?.code || ""
  if (code === "CREDENTIALS_MISSING") {
    return "还没有登录 ZCode CLI：点账号旁的「登录」，选一种方式登录后就会显示额度。"
  }
  if (code === "KEYCHAIN_ITEM_MISSING" || code === "KEYCHAIN_READ_FAILED" || code === "KEYRING_MODULE_MISSING" || code === "KEY_MISMATCH" || code === "DECRYPT_FAILED" || code === "KEYCHAIN_TIMEOUT" || code === "KEY_MISSING") {
    return "读不到 ZCode 登录密钥：macOS 钥匙串里的「ZCode Credential Encryption」被拒绝或找不到。请重新点「登录」并在弹窗点「始终允许」；对话不受影响，只是额度暂时看不到。"
  }
  if (code === "ZCODE_UNAUTHORIZED" || e?.status === 401) {
    return "ZCode 登录已过期：请重新点「登录」登录 ZCode CLI。"
  }
  if (code === "ZCODE_NO_PLAN") {
    return "当前账号没有可用的 ZCode 额度（Start Plan 未开通或已结束，也没有 GLM Coding Plan）。"
  }
  const msg = String(e?.message || e || "unknown error").replace(/\s+/g, " ").trim()
  return `读取 ZCode 额度失败：${msg.slice(0, 160)}`
}

let lastUsage = null

// usageForZcodeCli is the auth.usage hook body. It caches a good reading for
// 30 seconds; Magpie's manual refresh passes {asked:true} and bypasses it.
export async function usageForZcodeCli(_getAuth, _provider, options = {}, env = process.env) {
  const info = credentialsInfo(env)
  let stamp = ""
  try {
    stamp = String(fs.statSync(credentialsPath(env)).mtimeMs)
  } catch {}
  const key = `${accountId(env)}:${stamp}`
  const ttl = Number(env.CCX_ZCODE_USAGE_CACHE_MS ?? 30_000)
  if (!options?.asked && Number.isFinite(ttl) && ttl > 0 && lastUsage && lastUsage.key === key && Date.now() - lastUsage.at < ttl) {
    return lastUsage.value
  }
  try {
    const value = await quotaSnapshot(env, { signal: options?.signal })
    if (ttl > 0) lastUsage = { key, at: Date.now(), value }
    return value
  } catch (e) {
    if (isAbortError(e)) throw e
    const materialUser = ""
    return { error: friendlyError(e), user: materialUser || undefined }
  }
}

export function resetUsageCacheForTests() {
  lastUsage = null
}

export { friendlyError as quotaFriendlyError }
export const _internal = { startPlanHeaders, codingCandidates, jwtExpired, looksNoCodingPlan }