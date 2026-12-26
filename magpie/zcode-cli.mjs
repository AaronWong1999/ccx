// ZCode CLI as a Magpie (OpenCode-compatible) model provider: every model
// request runs `zcode -p` with this Mac's ZCode login, so a ZCode / GLM
// coding-plan or Start Plan quota can be used from Magpie. The engine is in
// zcode-cli-core.mjs; zcode-cli-mcp.mjs is the stdio MCP server that carries
// Magpie's own tools into zcode and back; zcode-usage.mjs reads the account's
// quota for the provider card's auth.usage hook.
import {
  BASE_URL,
  CLI_INSTALL,
  INSTALL_MANUAL,
  NPM,
  PROVIDER_ID,
  PROVIDER_NAME,
  SIGNED_OUT_GUIDE,
  accountId,
  credentialsInfo,
  findZcodeCli,
  handleChat,
  installZcodeCli,
  modelMap,
  modelsResponse,
  startZcodeCliLogin,
} from "./zcode-cli-core.mjs"
import { usageForZcodeCli } from "./zcode-usage.mjs"

// signInPrompt is the one question Magpie asks before this sign-in runs. The
// three buttons are the whole onboarding: two browser sign-ins for a first
// run (BigModel for China, Z.ai international) and the existing local
// `zcode login` for people who already use zcode in a terminal. The message
// also carries the keychain rule, because macOS is about to show that dialog
// when ccx reads the quota, and people only click through menus.
export const signInPrompt = {
  type: "select",
  key: "signin_choice",
  message:
    "Choose how to sign in: ① browser → BigModel (China); ② browser → Z.ai (international); ③ use the zcode login already on this Mac. If macOS asks for the “ZCode Credential Encryption” keychain item, enter your Mac password and click Always Allow (始终允许).",
  messages: {
    zh: "选一种登录方式：① 浏览器登录 BigModel / 智谱（国内）；② 浏览器登录 Z.ai（国际版）；③ 这台 Mac 的 zcode 已经登录过，直接用。若 macOS 弹出钥匙串「ZCode Credential Encryption」，请输入 Mac 密码并点「始终允许」，只点「允许」下次还会问。",
    "zh-TW":
      "選一種登入方式：① 瀏覽器登入 BigModel / 智譜（國內）；② 瀏覽器登入 Z.ai（國際版）；③ 這台 Mac 的 zcode 已經登入過，直接用。若 macOS 跳出鑰匙圈「ZCode Credential Encryption」，請輸入 Mac 密碼並點「始終允許」，只點「允許」下次還會問。",
  },
  options: [
    {
      label: "Browser sign-in: BigModel / 智谱 (China) — recommended for first use",
      value: "bigmodel",
      labels: {
        zh: "在浏览器登录 BigModel / 智谱（国内 · 首次推荐）",
        "zh-TW": "在瀏覽器登入 BigModel / 智譜（國內 · 首次推薦）",
      },
      hint: "Opens the BigModel sign-in page in your browser and finishes automatically.",
      hints: {
        zh: "自动打开浏览器完成 BigModel / 智谱登录，完成后自动回到 Magpie。",
        "zh-TW": "自動開啟瀏覽器完成 BigModel / 智譜登入，完成後自動回到 Magpie。",
      },
    },
    {
      label: "Browser sign-in: Z.ai (international)",
      value: "zai",
      labels: { zh: "在浏览器登录 Z.ai（国际版）", "zh-TW": "在瀏覽器登入 Z.ai（國際版）" },
      hint: "Opens the Z.ai sign-in page in your browser and finishes automatically.",
      hints: {
        zh: "自动打开浏览器完成 Z.ai 登录，完成后自动回到 Magpie。",
        "zh-TW": "自動開啟瀏覽器完成 Z.ai 登入，完成後自動回到 Magpie。",
      },
    },
    {
      label: "Use the zcode login already on this Mac (no browser)",
      value: "existing",
      labels: { zh: "本机 zcode 已登录过 —— 直接使用（不打开浏览器）", "zh-TW": "本機 zcode 已登入過 —— 直接使用（不開瀏覽器）" },
      hint: "Uses `zcode login`'s saved login; choose this only if you have run zcode login before.",
      hints: {
        zh: "只读取这台 Mac 上 zcode 已保存的登录；没在终端运行过 zcode login 的话请选上面的浏览器登录。",
        "zh-TW": "只讀取這台 Mac 上 zcode 已儲存的登入；沒在終端機執行過 zcode login 的話請選上面的瀏覽器登入。",
      },
    },
  ],
}

// startSignIn takes the sign-in the ZCode CLI already has, as it is. The
// plugin only checks that an oauth entry exists here; the quota hook later
// reads the keychain item under zcode's own Node (see zcode-usage.mjs).
// Exported for tests; Magpie calls currentSignIn below.
export async function startSignIn(env = process.env) {
  if (!findZcodeCli(env)) throw new Error(CLI_INSTALL)
  const info = credentialsInfo(env)
  if (!info.signedIn) {
    throw new Error(SIGNED_OUT_GUIDE)
  }
  const account = accountId(env)
  return {
    url: "",
    instructions:
      "已使用这台 Mac 上 ZCode CLI 的登录。稍后若 macOS 弹出钥匙串「ZCode Credential Encryption」，请输入 Mac 登录密码并点「始终允许」（Always Allow），供应商页就会显示剩余额度与到期时间。",
    method: "auto",
    callback: async () => ({
      type: "success",
      access: "zcode-cli-local",
      refresh: "zcode-cli-local",
      expires: Date.now() + 365 * 24 * 3600 * 1000,
      accountId: account,
    }),
  }
}

function browserSignIn(site, env, ctx = {}) {
  const cli = findZcodeCli(env)
  if (!cli) return Promise.reject(new Error(CLI_INSTALL))
  return startZcodeCliLogin(site, env, { signal: ctx.signal }).then((flow) => {
    const account = accountId(env)
    return {
      url: flow.url,
      instructions:
        "浏览器已打开 ZCode / 智谱登录页：完成登录后会自动回到 Magpie，无需再点。若 macOS 弹出钥匙串「ZCode Credential Encryption」，请输入 Mac 密码并点「始终允许」。",
      method: "auto",
      cancel: () => flow.cancel(),
      callback: async (_code, cbCtx = {}) => {
        const sig = cbCtx?.signal
        const onAbort = () => flow.cancel()
        if (sig) {
          if (sig.aborted) flow.cancel()
          else sig.addEventListener("abort", onAbort, { once: true })
        }
        try {
          await flow.done
        } catch (e) {
          return { type: "failed", error: String(e?.message || e || "zcode login 未完成") }
        } finally {
          if (sig) sig.removeEventListener("abort", onAbort)
        }
        if (!credentialsInfo(env).signedIn) {
          return { type: "failed", error: "zcode login 已结束，但没有保存登录凭据。请重试，或在「终端」运行 zcode login。" }
        }
        return {
          type: "success",
          access: "zcode-cli-local",
          refresh: "zcode-cli-local",
          expires: Date.now() + 365 * 24 * 3600 * 1000,
          accountId: account,
        }
      },
    }
  })
}

// currentSignIn is the method's authorize hook. Magpie calls it as
// authorize(inputs, { signal, account, again }) after the sign-in choice
// prompt is answered. The browser choices spawn `zcode login --no-browser`
// and hand Magpie its URL; the "existing" choice uses this Mac's saved login.
export async function currentSignIn(inputs = {}, ctx = {}) {
  const choice = typeof inputs?.signin_choice === "string" ? inputs.signin_choice : ""
  if (choice === "bigmodel" || choice === "zai") return browserSignIn(choice, process.env, ctx)
  return startSignIn(process.env)
}

function jsonError(status, message) {
  return new Response(JSON.stringify({ error: { message, type: "invalid_request_error" } }), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  })
}

// ZcodeCliProvider is the Magpie plugin server: a provider (`zcode-cli`)
// whose models are GLM-5.4, GLM-5.3, GLM-5.3-Flash, GLM-5.2 and GLM-5-Turbo,
// each answered by `zcode -p` on this computer's ZCode login. The provider's
// card shows each model's context window in its name, the account's real
// quota (remaining tokens, expiry/reset times) through auth.usage, and the
// sign-in sheet installs the zcode CLI when it is missing.
export const ZcodeCliProvider = async () => ({
  config: async (cfg) => {
    cfg.provider ??= {}
    const was = cfg.provider[PROVIDER_ID] && typeof cfg.provider[PROVIDER_ID] === "object" ? cfg.provider[PROVIDER_ID] : {}
    cfg.provider[PROVIDER_ID] = {
      npm: NPM,
      ...was,
      name: was.name || PROVIDER_NAME,
      api: was.api || BASE_URL,
      models: { ...(was.models && typeof was.models === "object" ? was.models : {}), ...modelMap() },
    }
  },
  auth: {
    provider: PROVIDER_ID,
    single: true,
    // Magpie checks this before the sign-in questions and runs install()
    // when zcode is missing, showing "Installing ZCode CLI…"; on failure it
    // shows manual's commands instead of a bare error.
    cli: {
      name: "ZCode CLI",
      installed: () => !!findZcodeCli(process.env),
      install: async ({ signal } = {}) => {
        await installZcodeCli(process.env, { signal })
      },
      manual: INSTALL_MANUAL,
    },
    methods: [
      {
        type: "oauth",
        label: "Sign in to ZCode CLI (browser, or use this Mac's zcode login)",
        labels: {
          zh: "登录 ZCode CLI（浏览器登录，或使用本机已登录的 zcode）",
          "zh-TW": "登入 ZCode CLI（瀏覽器登入，或使用本機已登入的 zcode）",
        },
        // One click on the sign-in choice / keychain notice before authorize.
        prompts: [signInPrompt],
        authorize: currentSignIn,
      },
    ],
    // The account's real ZCode quota for the provider page: Start Plan
    // buckets (model, used/total, remaining tokens, expiry date) and GLM
    // Coding Plan windows (5-hour / weekly resets).
    async usage(getAuth, provider, options) {
      return usageForZcodeCli(getAuth, provider, options, process.env)
    },
    async loader(getAuth) {
      const auth = typeof getAuth === "function" ? await getAuth() : getAuth
      if (!auth) return {}
      return {
        baseURL: BASE_URL,
        apiKey: "zcode-cli",
        async fetch(input, init) {
          let request
          try {
            request = new Request(input, init)
          } catch (e) {
            return jsonError(400, `zcode-cli: bad request (${e?.message || e})`)
          }
          let url
          try {
            url = new URL(request.url)
          } catch {
            return jsonError(400, "zcode-cli: bad request URL")
          }
          if (request.method === "GET" && /\/models\/?$/.test(url.pathname)) return modelsResponse()
          if (request.method !== "POST" || !/\/chat\/completions\/?$/.test(url.pathname)) {
            return jsonError(404, `zcode-cli: unsupported endpoint ${request.method} ${url.pathname}`)
          }
          let body
          try {
            body = await request.json()
          } catch {
            return jsonError(400, "zcode-cli: the request body is not JSON")
          }
          return handleChat(request, body, process.env)
        },
      }
    },
  },
  provider: {
    id: PROVIDER_ID,
    localModels: true,
    async models(provider, ctx = {}) {
      return modelMap()
    },
  },
})

export { PROVIDER_ID, PROVIDER_NAME }