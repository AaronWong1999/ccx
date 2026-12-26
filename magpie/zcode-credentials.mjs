// Reads the ZCode CLI's own saved login (read-only) so ccx can show the
// account's ZCode quota in Magpie. ZCode 3.18+ encrypts credentials.json
// values as "enc:v2:os:<hash>:<iv>.<tag>.<cipher>" with AES-256-GCM; the key
// is kept in the macOS Keychain under the service "ZCode Credential
// Encryption" and is only readable by processes the zcode CLI itself trusts
// (its Node binary). This helper therefore runs under that same Node
// (magpie/zcode-cli-core.mjs spawns it with findNode) and loads the
// @napi-rs/keyring module bundled with the zcode package, so reading the key
// does not pop a keychain dialog. Values are never written anywhere and only
// the few fields the quota check needs are printed to stdout.
//
// Usage: node zcode-credentials.mjs <credentialsFile> [keyringModulePath]
import { createDecipheriv, createHash } from "node:crypto"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { createRequire } from "node:module"
import { fileURLToPath } from "node:url"

export const KEYCHAIN_SERVICE = "ZCode Credential Encryption"
const V2 = /^enc:v2:(os|env):([a-f0-9]{24}):([A-Za-z0-9_.-]+)$/
const KEYRING_PASSWORD = /^[A-Za-z0-9_-]{43}$/

export class CredentialsError extends Error {
  constructor(code, message) {
    super(message)
    this.name = "CredentialsError"
    this.code = code
  }
}

function sha256Hex(text) {
  return createHash("sha256").update(text).digest("hex")
}

// decryptV2 opens one enc:v2 payload with the 32-byte key, after checking
// the 24-hex key fingerprint the envelope carries.
export function decryptV2(value, key) {
  const m = V2.exec(value)
  if (!m) throw new CredentialsError("BAD_ENVELOPE", "unsupported credential encoding")
  const [, source, hash, payload] = m
  if (!Buffer.isBuffer(key) || key.length !== 32) throw new CredentialsError("BAD_KEY", "credential key has the wrong length")
  if (sha256Hex(key).slice(0, 24) !== hash) throw new CredentialsError("KEY_MISMATCH", "credential key does not match this login")
  const parts = payload.split(".")
  if (parts.length !== 3) throw new CredentialsError("BAD_ENVELOPE", "unsupported credential encoding")
  try {
    const [iv, tag, data] = parts.map((p) => Buffer.from(p.replace(/=+$/, ""), "base64url"))
    const d = createDecipheriv("aes-256-gcm", key, iv)
    d.setAuthTag(tag)
    return Buffer.concat([d.update(data), d.final()]).toString("utf8")
  } catch {
    throw new CredentialsError("DECRYPT_FAILED", "could not decrypt the saved ZCode login")
  }
}

function envKey(env) {
  const zhome = env.ZCODE_HOME && path.isAbsolute(env.ZCODE_HOME) ? env.ZCODE_HOME : path.join(env.HOME || os.homedir(), ".zcode")
  let raw = env.ZCODE_CREDENTIAL_SECRET || ""
  if (!raw) {
    const file = env.ZCODE_CREDENTIAL_SECRET_FILE || path.join(zhome, "v2", "credential-secret")
    try {
      raw = fs.readFileSync(file, "utf8")
    } catch {
      raw = ""
    }
  }
  if (!raw || Buffer.byteLength(raw) < 32 || Buffer.byteLength(raw) > 4096) return null
  return createHash("sha256").update(raw).digest()
}

// osKeys tries the @napi-rs/keyring module bundled with the zcode CLI, the
// one zcode itself uses, then the copy inside a ZCode desktop install. Each
// candidate is loaded in this Node process, whose binary the keychain item
// was created by (so macOS does not ask for the login password).
function keyringClasses(keyringModule) {
  const classes = []
  if (keyringModule) {
    try {
      const mod = createRequire(import.meta.url)(keyringModule)
      if (mod?.AsyncEntry) classes.push({ cls: mod.AsyncEntry, async: true })
      else if (mod?.Entry) classes.push({ cls: mod.Entry, async: false })
    } catch {}
  }
  if (!classes.length) {
    const arch = `${process.platform}-${process.arch}`
    const roots = []
    if (process.platform === "darwin") {
      roots.push("/Applications/ZCode.app/Contents/Resources/app.asar.unpacked/node_modules/@napi-rs")
      roots.push(path.join(os.homedir(), "Applications", "ZCode.app", "Contents", "Resources", "app.asar.unpacked", "node_modules", "@napi-rs"))
    } else if (process.platform === "win32") {
      roots.push(path.join(process.env.LOCALAPPDATA || "", "Programs", "ZCode", "resources", "app.asar.unpacked", "node_modules", "@napi-rs"))
    } else {
      roots.push("/opt/ZCode/resources/app.asar.unpacked/node_modules/@napi-rs")
      roots.push("/usr/lib/zcode/resources/app.asar.unpacked/node_modules/@napi-rs")
      roots.push(path.join(os.homedir(), ".local", "share", "ZCode", "resources", "app.asar.unpacked", "node_modules", "@napi-rs"))
    }
    for (const root of roots) {
      let names = []
      try {
        names = fs.readdirSync(root)
      } catch {
        continue
      }
      for (const name of names) {
        if (name !== `keyring-${arch}` && !name.startsWith(`keyring-${arch}-`)) continue
        let file = ""
        try {
          file = fs.readdirSync(path.join(root, name)).find((f) => /^keyring\..+\.node$/.test(f)) || ""
        } catch {
          continue
        }
        if (!file) continue
        try {
          const mod = createRequire(import.meta.url)(path.join(root, name, file))
          if (mod?.Entry) classes.push({ cls: mod.Entry, async: false })
        } catch {}
      }
    }
  }
  return classes
}

async function readOsKey(credentialsFile, keyringModule, env) {
  const candidates = [sha256Hex(path.resolve(credentialsFile))]
  try {
    const homeFile = path.join(env.HOME || os.homedir(), ".zcode", "v2", "credentials.json")
    const homeHash = sha256Hex(path.resolve(homeFile))
    if (!candidates.includes(homeHash)) candidates.push(homeHash)
  } catch {}
  const classes = keyringClasses(keyringModule)
  if (!classes.length) throw new CredentialsError("KEYRING_MODULE_MISSING", "the zcode keyring module was not found")
  let refused = false
  for (const { cls, async: isAsync } of classes) {
    for (const account of candidates) {
      let entry
      try {
        entry = new cls(KEYCHAIN_SERVICE, account, { linux: { store: "secret-service" } })
      } catch {
        try {
          entry = new cls(KEYCHAIN_SERVICE, account)
        } catch {
          continue
        }
      }
      let secret = null
      try {
        secret = isAsync ? await entry.getPassword() : entry.getPassword()
      } catch (e) {
        const msg = String(e?.message || e)
        if (!/no matching entry|not found|no entry/i.test(msg)) refused = true
        continue
      }
      if (typeof secret === "string" && KEYRING_PASSWORD.test(secret)) return Buffer.from(secret, "base64url")
      if (typeof secret === "string" && secret.length === 32) return Buffer.from(secret, "utf8")
    }
  }
  if (refused) throw new CredentialsError("KEYCHAIN_READ_FAILED", "the system keychain refused to read the ZCode Credential Encryption item")
  throw new CredentialsError("KEYCHAIN_ITEM_MISSING", "no ZCode Credential Encryption item exists for this login")
}

function clean(s) {
  return typeof s === "string" ? s.trim().replace(/^Bearer\s+/i, "") : ""
}

function parseJson(s) {
  try {
    return JSON.parse(s)
  } catch {
    return null
  }
}

// readMaterial reads the saved login and returns only what quota needs.
export async function readMaterial({ credentialsFile, keyringModule = "", env = process.env }) {
  let raw
  try {
    raw = fs.readFileSync(credentialsFile, "utf8")
  } catch {
    throw new CredentialsError("CREDENTIALS_MISSING", "ZCode CLI has no saved login yet")
  }
  let store
  try {
    store = JSON.parse(raw)
  } catch {
    throw new CredentialsError("CREDENTIALS_INVALID", "the saved ZCode login is not readable")
  }
  if (!store || typeof store !== "object" || Array.isArray(store)) {
    throw new CredentialsError("CREDENTIALS_INVALID", "the saved ZCode login is not readable")
  }

  let osKey
  let usingOsKey = false
  async function getKey(source) {
    if (source === "env") {
      const k = envKey(env)
      if (!k) throw new CredentialsError("KEY_MISSING", "no ZCODE_CREDENTIAL_SECRET is set for this login")
      return k
    }
    if (!usingOsKey) {
      osKey = await readOsKey(credentialsFile, keyringModule, env)
      usingOsKey = true
    }
    return osKey
  }
  async function open(name) {
    const value = store[name]
    if (typeof value !== "string" || !value) return ""
    if (!value.startsWith("enc:")) return value
    const m = V2.exec(value)
    if (!m) return ""
    const key = await getKey(m[1])
    return decryptV2(value, key)
  }

  const hasAny = Object.keys(store).some((k) => k.startsWith("oauth:") || k === "zcodejwttoken" || k === "zcodejwt")
  if (!hasAny) throw new CredentialsError("CREDENTIALS_INVALID", "ZCode CLI has no saved login yet")

  const activeProvider = clean(await open("oauth:active_provider"))
  const zcodeJwt = clean(await open("zcodejwttoken")) || clean(await open("zcodejwt"))

  const linkedRaw = await open("oauth:linked_bigmodel")
  const linked = parseJson(linkedRaw) || null
  const linkedBigModel = linked && typeof linked.accessToken === "string" && linked.accessToken
    ? { accessToken: clean(linked.accessToken), userId: clean(linked.userId), customerId: clean(linked.customerId) }
    : null

  const accessTokens = {}
  let user = null
  for (const fam of ["zai", "zai_cn", "bigmodel"]) {
    const tok = clean(await open(`oauth:${fam}:access_token`))
    if (tok) accessTokens[fam] = tok
    if (!user) {
      const info = parseJson(await open(`oauth:${fam}:user_info`))
      if (info && typeof info === "object") {
        user = {
          id: clean(info.user_id) || clean(info.id),
          name: clean(info.name) || clean(info.username) || clean(info.displayName),
          email: clean(info.email),
        }
      }
    }
  }

  return { activeProvider, zcodeJwt, linkedBigModel, accessTokens, user }
}

async function main() {
  const [credentialsFile, keyringModule = ""] = process.argv.slice(2)
  if (!credentialsFile) {
    process.stdout.write(JSON.stringify({ ok: false, error: { code: "USAGE", message: "missing credentials file" } }))
    process.exitCode = 2
    return
  }
  try {
    const material = await readMaterial({ credentialsFile, keyringModule, env: process.env })
    process.stdout.write(JSON.stringify({ ok: true, ...material }))
  } catch (e) {
    const code = e instanceof CredentialsError ? e.code : "CREDENTIALS_READ_FAILED"
    const message = e instanceof CredentialsError ? e.message : "could not read the saved ZCode login"
    process.stdout.write(JSON.stringify({ ok: false, error: { code, message } }))
    process.exitCode = 1
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main()
}