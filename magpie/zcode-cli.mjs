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

// currentSignIn takes the sign-in the ZCode CLI already has, as it is. The
// plugin never reads or decrypts the credential file's values: it only
// checks that an oauth entry exists, and zcode itself opens the keychain
// when it runs.
export async function currentSignIn(env = process.env) {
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
    instructions: "ZCode CLI is signed in on this Mac. It uses zcode's own login and your ZCode quota.",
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