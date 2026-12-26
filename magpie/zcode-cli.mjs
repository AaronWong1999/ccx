// ZCode CLI as a Magpie (OpenCode-compatible) model provider: every model
// request runs `zcode -p` with this Mac's ZCode login, so a ZCode / GLM
// coding-plan or Start Plan quota can be used from Magpie. The engine is in
// zcode-cli-core.mjs; zcode-cli-mcp.mjs is the stdio MCP server that carries
// Magpie's own tools into zcode and back.
import {
  BASE_URL,
  CLI_INSTALL,
  NPM,
  PROVIDER_ID,
  PROVIDER_NAME,
  accountId,
  credentialsInfo,
  findZcodeCli,
  handleChat,
  modelMap,
  modelsResponse,
} from "./zcode-cli-core.mjs"

// signInPrompt is the one question Magpie asks before this sign-in runs. It
// is a notice, not a data request: macOS is about to show a keychain dialog
// when zcode first runs, and people only click through menus, so the place
// to tell them what to answer is right here. Magpie draws a "select" prompt
// as its title plus one button per option; the single button moves on.
export const signInPrompt = {
  type: "select",
  key: "keychain_notice",
  message:
    "First time zcode runs, macOS asks for your Mac login password to use “ZCode Credential Encryption” in your keychain. That is zcode unlocking its own sign-in, not ccx. Enter your Mac password and click 始终允许 (Always Allow); 允许 works once and asks again next time.",
  messages: {
    zh: "第一次运行 zcode 时，macOS 会弹出钥匙串窗口询问 “ZCode Credential Encryption”：请输入 Mac 登录密码并点「始终允许」，不要点「拒绝」。这是 zcode 在解锁它自己的登录，不是 ccx 读取；只点「允许」这次能用，下次还会再问。",
    "zh-TW":
      "第一次執行 zcode 時，macOS 會跳出鑰匙圈視窗詢問 “ZCode Credential Encryption”：請輸入 Mac 登入密碼並點「始終允許」，不要點「拒絕」。這是 zcode 在解鎖它自己的登入，不是 ccx 讀取；只點「允許」這次能用，下次還會再問。",
  },
  options: [
    {
      label: "Got it — continue",
      value: "ok",
      labels: { zh: "知道了，继续", "zh-TW": "知道了，繼續" },
      hint: "Continue signing in. The keychain prompt shows up when you send your first message.",
      hints: {
        zh: "继续登录。钥匙串弹窗会在你发出第一条消息时出现。",
        "zh-TW": "繼續登入。鑰匙圈視窗會在你送出第一則訊息時出現。",
      },
    },
  ],
}

// startSignIn takes the sign-in the ZCode CLI already has, as it is. The
// plugin never reads or decrypts the credential file's values: it only
// checks that an oauth entry exists, and zcode itself opens the keychain
// when it runs. Exported for tests; Magpie calls currentSignIn below.
export async function startSignIn(env = process.env) {
  if (!findZcodeCli(env)) throw new Error(CLI_INSTALL)
  const info = credentialsInfo(env)
  if (!info.signedIn) {
    throw new Error(
      "ZCode CLI is installed but not signed in. Run `zcode login` in a terminal (choose Z.ai or BigModel), " +
        "then add ZCode CLI again.",
    )
  }
  const account = accountId(env)
  return {
    url: "",
    instructions:
      "ZCode CLI is signed in on this Mac. It uses zcode's own login and your ZCode quota. " +
      "When macOS asks for the “ZCode Credential Encryption” keychain item, enter your Mac login password and click 始终允许 (Always Allow).",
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

// currentSignIn is the method's authorize hook. Magpie calls it as
// authorize(inputs, { signal, account, again }) once the notice prompt is
// answered; the answers only mean "continue", so it always uses this Mac's
// own environment and zcode login.
export async function currentSignIn(_inputs, _ctx) {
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
// each answered by `zcode -p` on this computer's ZCode login.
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
    methods: [
      {
        type: "oauth",
        label: "Use this computer's ZCode CLI sign-in",
        labels: { zh: "使用本机 ZCode CLI 的登录", "zh-TW": "使用本機 ZCode CLI 的登入" },
        // One click on the keychain notice before authorize runs.
        prompts: [signInPrompt],
        authorize: currentSignIn,
      },
    ],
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