// Unit tests for ccx's Magpie quota hook (zcode-usage.mjs) and the read-only
// credential helper (zcode-credentials.mjs). No test touches the real keychain
// or network: the Start Plan and Coding Plan replies are the shapes ZCode's
// APIs returned on 2026-12-26, and the helper test uses an env-key envelope.
import { expect, test } from "bun:test"
import { createCipheriv, createHash, randomBytes } from "node:crypto"
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { decryptV2, readMaterial } from "./zcode-credentials.mjs"
import {
  normalizeCodingPlanQuota,
  normalizeStartPlanBalance,
  quotaFriendlyError,
  quotaSnapshot,
  readCredentialMaterial,
  usageForZcodeCli,
} from "./zcode-usage.mjs"

const NOW = 1798290810 // 2026-12-26 12:33:30 CST (server_time from the live reply)
const EXPIRES = 1798419600 // 2026-12-28 09:00:00 CST

const GIFT = {
  code: 0,
  msg: "",
  data: {
    server_time: NOW,
    plans: [
      {
        user_plan_id: "upl_1",
        plan_id: "zcode-v3-start-plan-1225",
        name: "ZCODE WEEKEND BUILD",
        status: "active",
        starts_at: 1798204006,
        ends_at: EXPIRES,
        entitlements: [
          {
            entitlement_id: "ent-1",
            show_name: "GLM-5.4",
            meter: "model_usage",
            unit_type: "token",
            capabilities: ["model:glm-5.4"],
            grant_units: 100_000_000,
            period: "one_time",
            effective_at: 1798210800,
          },
        ],
      },
    ],
    balances: [
      {
        bucket_id: "bucket_1",
        user_plan_id: "upl_1",
        plan_id: "zcode-v3-start-plan-1225",
        entitlement_id: "ent-1",
        show_name: "GLM-5.4",
        meter: "model_usage",
        unit_type: "token",
        capabilities: ["model:glm-5.4"],
        total_units: 100_000_000,
        used_units: 98_635,
        remaining_units: 99_901_365,
        available_units: 99_901_365,
        period_start: 1798204006,
        period_end: EXPIRES,
        expires_at: EXPIRES,
      },
    ],
  },
}

const CODING = {
  code: 200,
  msg: "操作成功",
  data: {
    level: "pro",
    limits: [
      {
        type: "TIME_LIMIT",
        unit: 5,
        number: 1,
        usage: 1000,
        currentValue: 100,
        remaining: 900,
        percentage: 10,
        nextResetTime: EXPIRES * 1000,
      },
      {
        type: "TOKENS_LIMIT",
        unit: 3,
        number: 5,
        usage: 1000,
        currentValue: 250,
        remaining: 750,
        percentage: 25,
        nextResetTime: 1798340000 * 1000,
      },
      {
        type: "TOKENS_LIMIT",
        unit: 6,
        number: 1,
        usage: 5000,
        remaining: 4000,
        percentage: 20,
        nextResetTime: EXPIRES,
      },
    ],
  },
}

const jsonRes = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })

const tempRoot = mkdtempSync(join(tmpdir(), "ccx-usage-test-"))
process.on("exit", () => rmSync(tempRoot, { recursive: true, force: true }))

function envFor(home, zhome, extra = {}) {
  mkdirSync(join(zhome, "v2"), { recursive: true })
  return { HOME: home, ZCODE_HOME: zhome, CCX_ZCODE_APP_VERSION: "4.2.1", ...extra }
}

test("Start Plan balance becomes one quota window with tokens, expiry and remaining", () => {
  const q = normalizeStartPlanBalance(GIFT, NOW * 1000)
  expect(q.plan).toBe("ZCODE WEEKEND BUILD")
  expect(q.until).toBe("2026-12-28T01:00:00.000Z")
  expect(q.renew).toBe("off")
  expect(q.windows).toHaveLength(1)
  const w = q.windows[0]
  expect(w.name).toBe("GLM-5.4")
  expect(w.amount).toBe(98_635)
  expect(w.limit).toBe(100_000_000)
  expect(w.used).toBeCloseTo(0.098635, 6)
  expect(w.display).toBe("98635 / 100000000")
  expect(w.runsOutAt).toBe("2026-12-28T01:00:00.000Z")
  expect(w.runsOut).toBe(99_901_365)
  expect(w.unit).toBe("tokens")
  expect(w.resetsAt).toBeUndefined()
  expect(w.startsAt).toBe("2026-12-25T13:06:46.000Z")
  expect(w.span).toBe(215594)
})

test("Start Plan pending, recurring and empty replies map cleanly", () => {
  const pending = {
    code: 0,
    data: {
      server_time: NOW,
      plans: [{ user_plan_id: "u2", name: "NEXT WEEKEND", status: "pending", starts_at: NOW + 3600, ends_at: EXPIRES + 3600, entitlements: [] }],
      balances: [],
    },
  }
  const p = normalizeStartPlanBalance(pending, NOW * 1000)
  expect(p.plan).toBe("NEXT WEEKEND")
  expect(p.windows).toHaveLength(1)
  expect(p.windows[0].name).toBe("ZCode gift plan not started yet")
  expect(p.windows[0].aside).toBe(true)
  expect(p.windows[0].display).toStartWith("NEXT WEEKEND · ")
  expect(p.windows[0].startsAt).toBe(new Date((NOW + 3600) * 1000).toISOString())

  const recurring = JSON.parse(JSON.stringify(GIFT))
  recurring.data.plans[0].entitlements[0].period = "daily"
  const r = normalizeStartPlanBalance(recurring, NOW * 1000).windows[0]
  expect(r.resetsAt).toBe("2026-12-28T01:00:00.000Z")
  expect(r.runsOutAt).toBeUndefined()

  const empty = normalizeStartPlanBalance({ code: 0, data: { server_time: NOW, plans: [], balances: [] } }, NOW * 1000)
  expect(empty.windows).toEqual([])
  expect(empty.plan).toBe("")
  expect(() => normalizeStartPlanBalance({ code: 3001, msg: "Invalid request parameters." }, NOW * 1000)).toThrow(/Invalid request parameters/)
})

test("Coding Plan limits become 5-hour, weekly and MCP windows", () => {
  const q = normalizeCodingPlanQuota(CODING, NOW * 1000)
  expect(q.plan).toBe("GLM Coding Pro")
  expect(q.windows).toHaveLength(3)
  expect(q.windows[0].name).toBe("MCP · Month")
  expect(q.windows[0].aside).toBe(true)
  expect(q.windows[0].used).toBe(10)
  expect(q.windows[0].amount).toBe(100)
  expect(q.windows[0].limit).toBe(1000)
  expect(q.windows[0].display).toBe("100 / 1000")
  expect(q.windows[0].resetsAt).toBe("2026-12-28T01:00:00.000Z")
  expect(q.windows[0].span).toBe(30 * 86400)

  expect(q.windows[1].name).toBe("5 hours")
  expect(q.windows[1].used).toBe(25)
  expect(q.windows[1].amount).toBe(250)
  expect(q.windows[1].limit).toBe(1000)
  expect(q.windows[1].resetsAt).toBe(new Date(1798340000 * 1000).toISOString())
  expect(q.windows[1].span).toBe(5 * 3600)

  expect(q.windows[2].name).toBe("Weekly")
  expect(q.windows[2].amount).toBe(1000)
  expect(q.windows[2].limit).toBe(5000)
  expect(q.windows[2].used).toBe(20)
  expect(q.windows[2].resetsAt).toBe("2026-12-28T01:00:00.000Z")
  expect(q.windows[2].span).toBe(7 * 86400)

  // percentage alone still gives a usable bar
  const pct = normalizeCodingPlanQuota({ code: 200, data: { limits: [{ type: "TOKENS_LIMIT", unit: 3, number: 5, percentage: 42.5 }] } })
  expect(pct.windows[0].used).toBe(42.5)
  expect(() => normalizeCodingPlanQuota({ code: 500, msg: "当前用户不存在coding plan", success: false })).toThrow(/不存在coding plan/)
})

test("quotaSnapshot reads Start Plan with the ZCode client headers and shows GLM-5.4's remaining tokens and expiry", async () => {
  const home = join(tempRoot, "snapshot-home")
  const zhome = join(tempRoot, "snapshot-zhome")
  const env = envFor(home, zhome)
  writeFileSync(join(zhome, "v2", "onboarding-record.json"), JSON.stringify({ deviceMid: "device-mid-test" }))
  const material = {
    activeProvider: "zai_cn",
    zcodeJwt: "jwt-test",
    linkedBigModel: { accessToken: "linked-token", userId: "u1", customerId: "c1" },
    accessTokens: { zai_cn: "site-token" },
    user: { id: "u1", name: "旅行者0618", email: "" },
  }
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, headers: init.headers })
    if (url.startsWith("https://zcode.z.ai/api/v1/zcode-plan/billing/balance")) return jsonRes(GIFT)
    if (url.includes("/api/monitor/usage/quota/limit")) return jsonRes({ code: 500, msg: "当前用户不存在coding plan", success: false })
    throw new Error(`unexpected ${url}`)
  }
  const q = await quotaSnapshot(env, { material, fetch: fetchImpl, now: NOW * 1000 })
  expect(q.plan).toBe("ZCODE WEEKEND BUILD")
  expect(q.until).toBe("2026-12-28T01:00:00.000Z")
  expect(q.renew).toBe("off")
  expect(q.user).toBe("旅行者0618")
  expect(q.windows).toHaveLength(1)
  expect(q.windows[0].name).toBe("GLM-5.4")
  expect(q.windows[0].limit).toBe(100_000_000)
  expect(q.windows[0].amount).toBe(98_635)
  expect(q.windows[0].runsOut).toBe(99_901_365)
  expect(q.windows[0].runsOutAt).toBe("2026-12-28T01:00:00.000Z")

  expect(calls).toHaveLength(2)
  expect(calls[0].url).toBe("https://zcode.z.ai/api/v1/zcode-plan/billing/balance?app_version=4.2.1")
  expect(calls[0].headers.Authorization).toBe("Bearer jwt-test")
  expect(calls[0].headers["X-ZCode-App-Version"]).toBe("4.2.1")
  expect(calls[0].headers["X-Platform"]).toBe(`${process.platform}-${process.arch}`)
  expect(calls[0].headers["X-Release-Channel"]).toBe("stable")
  expect(calls[0].headers["X-Device-Mid"]).toBe("device-mid-test")
  expect(calls[0].headers["User-Agent"]).toBe("ZCode/4.2.1")
  expect(calls[0].headers["X-Os-Version"]).toBeTruthy()
  expect(calls[0].headers["X-Os-Category"]).toBe(process.platform === "darwin" ? "macos" : process.platform === "win32" ? "windows" : "linux")
  expect(calls[1].url).toBe("https://bigmodel.cn/api/monitor/usage/quota/limit")
  expect(calls[1].headers.Authorization).toBe("Bearer linked-token")
})

test("quotaSnapshot falls back to a Coding Plan account and reports no-plan / expired clearly", async () => {
  const home = join(tempRoot, "coding-home")
  const zhome = join(tempRoot, "coding-zhome")
  const env = envFor(home, zhome)
  const material = {
    activeProvider: "zai_cn",
    zcodeJwt: "",
    linkedBigModel: { accessToken: "linked-token", userId: "u1", customerId: "c1" },
    accessTokens: {},
    user: { id: "u1", name: "Coding User", email: "" },
  }
  const calls = []
  const q = await quotaSnapshot(env, {
    material,
    now: NOW * 1000,
    fetch: async (url) => {
      calls.push(url)
      return jsonRes(CODING)
    },
  })
  expect(calls).toEqual(["https://bigmodel.cn/api/monitor/usage/quota/limit"])
  expect(q.plan).toBe("GLM Coding Pro")
  expect(q.windows).toHaveLength(3)
  expect(q.windows[1].name).toBe("5 hours")
  expect(q.windows[1].resetsAt).toBe(new Date(1798340000 * 1000).toISOString())

  const none = {
    activeProvider: "zai_cn",
    zcodeJwt: "jwt-test",
    linkedBigModel: { accessToken: "linked-token", userId: "u1", customerId: "c1" },
    accessTokens: {},
    user: null,
  }
  await expect(
    quotaSnapshot(env, {
      material: none,
      now: NOW * 1000,
      fetch: async (url) =>
        url.includes("billing/balance")
          ? jsonRes({ code: 0, data: { server_time: NOW, plans: [], balances: [] } })
          : jsonRes({ code: 500, msg: "当前用户不存在coding plan", success: false }),
    }),
  ).rejects.toMatchObject({ code: "ZCODE_NO_PLAN" })

  const noLinked = { ...none, linkedBigModel: null }
  await expect(
    quotaSnapshot(env, {
      material: noLinked,
      now: NOW * 1000,
      fetch: async () => jsonRes({ code: 401, msg: "token expired" }, 401),
    }),
  ).rejects.toMatchObject({ code: "ZCODE_UNAUTHORIZED" })
})

test("friendly error text tells the user what to click, and missing credentials stay offline", async () => {
  expect(quotaFriendlyError({ code: "CREDENTIALS_MISSING" })).toContain("还没有登录 ZCode CLI")
  expect(quotaFriendlyError({ code: "CREDENTIALS_MISSING" })).toContain("登录")
  expect(quotaFriendlyError({ code: "KEYCHAIN_ITEM_MISSING" })).toContain("ZCode Credential Encryption")
  expect(quotaFriendlyError({ code: "KEYCHAIN_ITEM_MISSING" })).toContain("始终允许")
  expect(quotaFriendlyError({ code: "ZCODE_UNAUTHORIZED" })).toContain("登录已过期")
  expect(quotaFriendlyError({ code: "ZCODE_NO_PLAN" })).toContain("没有可用的 ZCode 额度")
  expect(quotaFriendlyError(new Error("boom"))).toMatch(/^读取 ZCode 额度失败：boom/)

  const home = join(tempRoot, "empty-home")
  const zhome = join(tempRoot, "empty-zhome")
  mkdirSync(join(zhome, "v2"), { recursive: true })
  const env = { HOME: home, ZCODE_HOME: zhome, CCX_ZCODE_USAGE_CACHE_MS: "0" }
  await expect(readCredentialMaterial(env)).rejects.toMatchObject({ code: "CREDENTIALS_MISSING" })
  const out = await usageForZcodeCli(() => null, null, {}, env)
  expect(out.error).toContain("还没有登录 ZCode CLI")
})

function enc(source, plain, key) {
  const hash = createHash("sha256").update(key).digest("hex").slice(0, 24)
  const iv = randomBytes(12)
  const cipher = createCipheriv("aes-256-gcm", key, iv)
  const data = Buffer.concat([cipher.update(plain, "utf8"), cipher.final()])
  const tag = cipher.getAuthTag()
  return `enc:v2:${source}:${hash}:${[iv, tag, data].map((b) => b.toString("base64url")).join(".")}`
}

test("decryptV2 and the credential helper read an enc:v2:env envelope without the keychain", async () => {
  const secret = "unit-test-secret-that-is-longer-than-32-bytes!!"
  const key = createHash("sha256").update(secret).digest()
  const plain = "hello zcode"
  const envelope = enc("env", plain, key)
  expect(decryptV2(envelope, key)).toBe(plain)
  expect(() => decryptV2(envelope, createHash("sha256").update("other").digest())).toThrow(/does not match/)
  expect(() => decryptV2(envelope, Buffer.alloc(31))).toThrow(/wrong length/)
  expect(decryptV2(envelope, key)).not.toContain(secret)

  const dir = join(tempRoot, "creds-env")
  mkdirSync(join(dir, "v2"), { recursive: true })
  const file = join(dir, "v2", "credentials.json")
  const linked = { accessToken: "linked-abc", userId: "user-1", customerId: "cust-1" }
  const info = { user_id: "user-1", name: "Env Tester", email: "env@example.com" }
  writeFileSync(
    file,
    JSON.stringify({
      "oauth:active_provider": enc("env", "zai_cn", key),
      zcodejwttoken: enc("env", "jwt-xyz", key),
      "oauth:linked_bigmodel": enc("env", JSON.stringify(linked), key),
      "oauth:zai_cn:access_token": enc("env", "site-token", key),
      "oauth:zai_cn:user_info": enc("env", JSON.stringify(info), key),
    }),
  )
  const m = await readMaterial({ credentialsFile: file, env: { HOME: dir, ZCODE_HOME: dir, ZCODE_CREDENTIAL_SECRET: secret } })
  expect(m.activeProvider).toBe("zai_cn")
  expect(m.zcodeJwt).toBe("jwt-xyz")
  expect(m.linkedBigModel).toEqual(linked)
  expect(m.accessTokens.zai_cn).toBe("site-token")
  expect(m.user).toEqual({ id: "user-1", name: "Env Tester", email: "env@example.com" })
})