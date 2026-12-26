// ccx - claudecodex menu bar app: one click to continue a session in another app
// (Claude, Codex, Antigravity, ZCode).
// All the work is done by the `ccx` command; this is only the clickable surface.

import AppKit

let repoURL = "https://github.com/aaronwong1999/ccx"
let authorURL = "https://x.com/aaron0x10"

/// Shorten to about `width` Latin characters; CJK and other wide characters count double.
func short(_ s: String, _ width: Int) -> String {
    var used = 0, out = ""
    for ch in s {
        let w = ch.unicodeScalars.contains { $0.value >= 0x1100 } ? 2 : 1
        if used + w > width - 1 { return out + "…" }
        used += w
        out.append(ch)
    }
    return s
}

/// The single source of truth for the menu's language: English (default) or
/// Chinese, chosen in the menu. Every UI string and ccx's own messages follow it.
func languageCode() -> String {
    UserDefaults.standard.string(forKey: "language") ?? "en"
}

func L(_ en: String, _ zh: String) -> String {
    languageCode() == "zh" ? zh : en
}

/// One link of a session: its conversation in another app, and whether that one
/// is still missing some of this session's progress.
struct Link: Decodable {
    let id: String
    let status: String  // linked | updated
}

let appNames = ["claude": "Claude", "codex": "Codex", "antigravity": "Antigravity", "zcode": "ZCode"]
func appName(_ key: String) -> String { appNames[key] ?? key }

/// Apps that always get (and give) the condensed conversation, never a full native
/// transcript of the other side: the long-conversation warnings don't apply.
func condensedOnly(_ app: String) -> Bool { app == "antigravity" || app == "zcode" }

/// "A and B", "A, B and C", "A, B, C and D" (Chinese: "A、B 和 C").
func joinNames(_ n: [String]) -> String {
    guard n.count > 1 else { return n.first ?? "" }
    return L(n.dropLast().joined(separator: ", ") + " and " + n.last!, n.dropLast().joined(separator: "、") + " 和 " + n.last!)
}

struct Row: Decodable {
    let id: String
    let title: String
    let updated: String
    let status: String  // new | linked | updated | mirror
    let linked_to: String?
    let links: [String: Link]?    // by app: where this session is already linked
    let cwd: String
    let partner_tokens: Int?      // Codex rows: size of the linked Claude conversation
    let partner_idle_min: Int?    // … and how long it has been idle
    let own_tokens: Int?          // Claude rows: size of the session itself
    let cloud: Bool?              // a Claude Code on the web session or a Codex Cloud task
}

struct Project: Decodable {
    let cwd: String
    let name: String
    let updated: String
    let codex: [Row]
    let claude: [Row]
    let antigravity: [Row]?
    let zcode: [Row]?

    func rows(_ app: String) -> [Row] {
        app == "claude" ? claude : app == "codex" ? codex : app == "zcode" ? (zcode ?? []) : (antigravity ?? [])
    }
}

struct CloudOther: Decodable {
    let claude: [Row]
    let codex: [Row]
}

struct MenuData: Decodable {
    let projects: [Project]
    let apps: [String]?           // the apps ccx moves conversations between here (plus Antigravity and ZCode when used)
    let cloud_other: CloudOther?  // cloud sessions with no local checkout of their repository
    let claude_cloud_signin: Bool? // Claude Code's CLI isn't signed in, so its cloud sessions can't be listed
    let version: String?
    let codex_hook_trusted: Bool?
    let needs_setup: [String]?
    let pending_history_repairs: Int?
}

/// Claude's, Codex's and Antigravity's 5-hour windows, read by `ccx usage` from
/// what the apps report themselves, plus usage tools the user already has
/// (CodexBar, Claude Code Usage Monitor, ccusage).
struct Usage: Decodable {
    struct Window: Decodable {
        let level: String             // ok | near | limit | unknown
        let used_percentage: Double?
        let resets_at_epoch: Int?
        let weekly_used_percentage: Double?
        let weekly_resets_at_epoch: Int?
        let stale: Bool?
        let window: String?           // "weekly" when the weekly limit is what ran out
    }
    struct Session: Decodable { let id: String; let title: String }
    struct Switch: Decodable { let from: String; let to: String?; let session: Session }
    let claude: Window?
    let codex: Window?
    let antigravity: Window?
    let unread: [String]?           // installed, but nothing reports its usage right now
    let `switch`: Switch?           // the newest session of the app running out
}

struct Release: Decodable {
    let current: String
    let latest: String?
    let available: Bool
    let checkout: String?         // ccx runs from this folder, which `ccx update` never moves to a release
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    let defaults = UserDefaults.standard
    var folderAccess: [URL] = []  // keep user-selected security scopes open while the app runs
    var data: MenuData?
    var release: Release?
    var usage: Usage?
    var loadedAt = Date.distantPast
    var loading = false
    var busy = false
    var autostartOn = false
    var lastError: String?
    var menuOpen = false
    var needsRebuild = false

    var ccx: String {
        if let p = Bundle.main.object(forInfoDictionaryKey: "CCXPath") as? String,
           FileManager.default.isExecutableFile(atPath: p) { return p }
        return NSHomeDirectory() + "/.local/bin/ccx"
    }

    /// Claude and Codex, plus Antigravity and ZCode once their desktop apps are used
    /// on this Mac. Before the first `ccx` reading (an update notice at launch), they
    /// count when their conversation stores are there, as ccx itself decides.
    var apps: [String] {
        if let a = data?.apps { return a }
        let fm = FileManager.default, home = NSHomeDirectory()
        return ["claude", "codex"]
            + (fm.fileExists(atPath: home + "/.gemini/antigravity/conversation_summaries.db") ? ["antigravity"] : [])
            + (fm.fileExists(atPath: home + "/.zcode/cli/db/db.sqlite")
               && (fm.fileExists(atPath: "/Applications/ZCode.app") || fm.fileExists(atPath: home + "/Applications/ZCode.app")) ? ["zcode"] : [])
    }
    var threeWay: Bool { apps.count > 2 }
    var allApps: String { joinNames(apps.map(appName)) }

    var version: String {
        data?.version ?? (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
    }

    var autoInstall: Bool {
        get { defaults.object(forKey: "autoInstallUpdates") as? Bool ?? true }
        set { defaults.set(newValue, forKey: "autoInstallUpdates") }
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        setIcon(busy: false)
        restoreFolderAccess()
        let firstInstall = defaults.string(forKey: "lastVersion") == nil
        // An update restarts this app, so announce it from the new copy.
        let bundleVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        if let last = defaults.string(forKey: "lastVersion"), last != bundleVersion, !bundleVersion.isEmpty {
            notify(L("ccx updated to \(bundleVersion)", "ccx 已更新到 \(bundleVersion)"),
                   L("\(allApps) pick up the new plugin in new conversations.", "\(allApps) 会在新对话里使用新版插件。"))
        }
        defaults.set(bundleVersion, forKey: "lastVersion")
        item.button?.toolTip = "ccx - claudecodex"
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        if clickTest { runClickTest(); return }
        if firstInstall && !CommandLine.arguments.contains("--selftest") {
            configureFolderAccess()
        }
        run(["config", "language", languageCode()]) { _, _, _ in }
        rebuild()
        refresh()
        Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.refresh() }
        Timer.scheduledTimer(withTimeInterval: 3 * 3600, repeats: true) { [weak self] _ in self?.checkRelease(manual: false) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { [weak self] in self?.checkRelease(manual: false) }
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in self?.refresh() }
    }

    func setIcon(busy: Bool) {
        let name = busy ? "arrow.triangle.2.circlepath" : "arrow.left.arrow.right.circle"
        let img = NSImage(systemSymbolName: name, accessibilityDescription: "ccx")
        img?.isTemplate = true
        item.button?.image = img
    }

    // MARK: running ccx

    func run(_ args: [String], done: @escaping (Int32, String, String) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: self.ccx)
            p.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
            p.arguments = args
            let out = Pipe(), err = Pipe()
            p.standardOutput = out
            p.standardError = err
            do { try p.run() } catch {
                DispatchQueue.main.async { done(-1, "", "ccx not found at \(self.ccx)") }
                return
            }
            let o = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            let e = String(data: err.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            p.waitUntilExit()
            DispatchQueue.main.async { done(p.terminationStatus, o, e) }
        }
    }

    /// Blocking run for a quick query (e.g. a token estimate shown in a dialog).
    func runNow(_ args: [String]) -> String {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: ccx)
        p.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        p.arguments = args
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return "" }
        let o = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        p.waitUntilExit()
        return o
    }

    /// Tokens the other app reads: full import, condensed new conversation, and the
    /// pending updates a transfer to the linked conversation adds.
    func estimate(_ from: String, _ id: String) -> [String: Int] {
        let o = runNow(["estimate", from, id])
        return (try? JSONSerialization.jsonObject(with: Data(o.utf8))) as? [String: Int] ?? [:]
    }

    func refresh() {
        if loading { return }
        loading = true
        run(["menu-data"]) { code, out, err in
            self.loading = false
            if code == 0, let d = try? JSONDecoder().decode(MenuData.self, from: Data(out.utf8)) {
                if (self.data?.pending_history_repairs ?? 0) > 0 && (d.pending_history_repairs ?? 0) == 0 {
                    self.notify(L("History repair complete", "历史修复完成"),
                                L("You can reopen Codex now.", "现在可以重新打开 Codex。"))
                }
                self.data = d
                self.loadedAt = Date()
                self.finishSetup(d.needs_setup ?? [])
                self.lastError = nil
            } else {
                self.lastError = err.trimmingCharacters(in: .whitespacesAndNewlines)
            }
            self.run(["usage", "--json"]) { c, out, _ in
                self.usage = c == 0 ? try? JSONDecoder().decode(Usage.self, from: Data(out.utf8)) : nil
                self.usageAlert()
                self.run(["autostart", "status"]) { c, _, _ in
                    self.autostartOn = c == 0
                    self.rebuild()
                    if CommandLine.arguments.contains("--selftest") || CommandLine.arguments.contains("--selftest-resets") {
                        self.dump(self.menu, 0)
                        exit(self.data == nil ? 1 : 0)
                    }
                }
            }
        }
    }

    // MARK: usage (only with a usage tool installed)

    func near(_ w: Usage.Window?) -> Bool { ["near", "limit"].contains(w?.level ?? "") }

    func resetDate(_ e: Int?) -> String {
        guard let e = e else { return "?" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "MM-dd HH:mm"
        return f.string(from: Date(timeIntervalSince1970: TimeInterval(e)))
    }

    func resetTime(_ w: Usage.Window) -> String {
        guard let e = w.resets_at_epoch else { return "?" }
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f.string(from: Date(timeIntervalSince1970: TimeInterval(e)))
    }

    func weekResetTime(_ w: Usage.Window) -> String {
        (w.window == "weekly" ? resetTime(w) : resetDate(w.weekly_resets_at_epoch ?? w.resets_at_epoch))
    }

    /// "Claude is close to its 5-hour limit · 92% used · resets 17:00" and the like.
    func usageText(_ name: String, _ w: Usage.Window) -> (title: String, detail: String) {
        if w.level == "limit" {
            let at = w.window == "weekly" ? weekResetTime(w) : resetTime(w)
            let title = w.window == "weekly" ? L("\(name)'s weekly limit is used up", "\(name) 的每周额度用完了")
                                             : L("\(name)'s 5-hour limit is used up", "\(name) 的 5 小时额度用完了")
            return (title, w.resets_at_epoch == nil ? "" : L("resets \(at)", "\(at) 重置"))
        }
        let at = resetTime(w)
        let used = w.used_percentage.map { L("\(Int($0.rounded()))% used, ", "已用 \(Int($0.rounded()))%，") } ?? ""
        return (L("\(name) is close to its 5-hour limit", "\(name) 快到 5 小时上限了"), used + L("resets \(at)", "\(at) 重置"))
    }

    func window(_ u: Usage?, _ app: String) -> Usage.Window? {
        app == "claude" ? u?.claude : app == "codex" ? u?.codex : u?.antigravity
    }

    /// Where the newest session of the app running out should go: the app with the
    /// most room left, as `ccx usage` picked it.
    func switchTarget(_ sw: Usage.Switch) -> String { sw.to ?? (sw.from == "claude" ? "codex" : "claude") }

    func quotaFont(_ bold: Bool) -> NSFont {
        bold ? NSFont.boldSystemFont(ofSize: NSFont.smallSystemFontSize)
             : NSFont.systemFont(ofSize: NSFont.smallSystemFontSize)
    }

    func quotaAttrs(_ bold: Bool) -> [NSAttributedString.Key: Any] {
        [.font: quotaFont(bold), .foregroundColor: bold ? NSColor.labelColor : NSColor.secondaryLabelColor]
    }

    /// What is left in the current 5-hour window: "5 小时剩余 84%", "已用完", "未知".
    func remainingLabel(_ w: Usage.Window) -> String {
        if w.level == "limit" {
            return w.window == "weekly" ? L("used up this week", "本周已用完") : L("used up", "已用完")
        }
        guard let used = w.used_percentage else { return L("unknown", "未知") }
        let left = "\(max(0, 100 - Int(used.rounded())))%"
        return L("5h left \(left)", "5 小时剩余 \(left)")
    }

    /// How long until an epoch, compact in both languages: "3d 3h 12m", skipping zero units.
    func durationLeft(_ e: Int) -> String {
        let secs = max(0, e - Int(Date().timeIntervalSince1970))
        let d = secs / 86_400, h = secs % 86_400 / 3_600, m = secs % 3_600 / 60
        var parts: [String] = []
        if d > 0 { parts.append("\(d)d") }
        if h > 0 { parts.append("\(h)h") }
        if m > 0 || parts.isEmpty { parts.append("\(m)m") }
        return parts.joined(separator: " ")
    }

    /// "3h 34m 后重置" / "resets in 3h 34m"; the weekly window gets its own prefix.
    func resetPhrase(_ e: Int?, _ weekly: Bool) -> String {
        guard let e = e else { return "" }
        let dur = durationLeft(e)
        return weekly ? L("weekly resets in \(dur)", "周额度 \(dur) 后重置") : L("resets in \(dur)", "\(dur) 后重置")
    }

    /// One app's resets as time remaining: "3 h 34 m 后重置 / 周额度 3 d 3 h 12 m 后重置",
    /// empty when nothing reports a reset.
    func resetSummary(_ w: Usage.Window) -> String {
        var parts: [String] = []
        if w.window != "weekly", let e = w.resets_at_epoch { parts.append(resetPhrase(e, false)) }
        let weekEpoch = w.window == "weekly" ? (w.resets_at_epoch ?? w.weekly_resets_at_epoch) : w.weekly_resets_at_epoch
        if let e = weekEpoch { parts.append(resetPhrase(e, true)) }
        return parts.joined(separator: " / ")
    }

    /// Three native menu rows: the app and its remaining 5-hour quota on the left,
    /// its next resets as time remaining on the right. No click-to-toggle; the row is the information.
    func usageSummaryText(_ u: Usage) -> (plain: String, styled: NSAttributedString)? {
        let none = Usage.Window(level: "unknown", used_percentage: nil, resets_at_epoch: nil,
                                weekly_used_percentage: nil, weekly_resets_at_epoch: nil, stale: nil, window: nil)
        let shown = ["claude", "codex", "antigravity"].compactMap { app in
            window(u, app).map { (app, $0) } ?? ((u.unread ?? []).contains(app) ? (app, none) : nil)
        }
        guard !shown.isEmpty else { return nil }
        let rows = shown.map { (app: String, w: Usage.Window) -> (name: String, left: String, seg: String) in
            (appName(app), remainingLabel(w), resetSummary(w))
        }
        let styled = NSMutableAttributedString()
        let gap = quotaFont(true).pointSize * 0.8
        let labelColumn = rows.map {
            $0.name.size(withAttributes: quotaAttrs(true)).width
                + (" " + $0.left).size(withAttributes: quotaAttrs(false)).width
        }.max() ?? 0
        let tabs = NSMutableParagraphStyle()
        tabs.tabStops = [NSTextTab(textAlignment: .left, location: labelColumn + gap)]
        tabs.lineBreakMode = .byClipping
        for (index, row) in rows.enumerated() {
            if index > 0 { styled.append(NSAttributedString(string: "\n", attributes: quotaAttrs(false))) }
            styled.append(NSAttributedString(string: row.name, attributes: quotaAttrs(true)))
            styled.append(NSAttributedString(string: " " + row.left, attributes: quotaAttrs(false)))
            if !row.seg.isEmpty {
                var tabAttrs = quotaAttrs(false)
                tabAttrs[.paragraphStyle] = tabs
                styled.append(NSAttributedString(string: "\t" + row.seg, attributes: tabAttrs))
            }
        }
        let plain = rows.map { $0.name + " " + $0.left + ($0.seg.isEmpty ? "" : "\t" + $0.seg) }
            .joined(separator: "\n")
        return (plain, styled)
    }

    func updateUsageSummary(_ item: NSMenuItem, _ u: Usage) {
        guard let text = usageSummaryText(u) else { return }
        item.title = text.plain
        item.attributedTitle = text.styled
        item.toolTip = nil
    }

    func usageSummary(_ u: Usage) -> NSMenuItem? {
        guard usageSummaryText(u) != nil else { return nil }
        // A plain native row: no action, so clicking it only closes the menu.
        let item = NSMenuItem(title: "", action: nil, keyEquivalent: "")
        item.isEnabled = true
        updateUsageSummary(item, u)
        return item
    }

    /// Notify once when an app's 5-hour window is nearly used up and once when it is
    /// used up; a new window starts over.
    func usageAlert() {
        let sw = usage?.switch
        for key in ["claude", "codex", "antigravity"] {
            let name = appName(key), w = window(usage, key)
            // The app the ⇄ menu offers, or else any other with room left.
            let room = ["claude", "codex", "antigravity"].filter { $0 != key && window(usage, $0)?.level != "limit" }
                .sorted { (window(usage, $0)?.level == "ok" ? 0 : 1) < (window(usage, $1)?.level == "ok" ? 0 : 1) }
            let other = sw?.from == key ? appName(switchTarget(sw!)) : room.first.map(appName) ?? ""
            guard let w = w, near(w) else { continue }
            let rank = w.level == "limit" ? 2 : 1
            let span = String(w.resets_at_epoch ?? Int(Date().timeIntervalSince1970) / (5 * 3600))
            let last = (defaults.string(forKey: "usageAlert.\(key)") ?? "").split(separator: ":").map(String.init)
            if last.count == 2, last[0] == span, Int(last[1]) ?? 0 >= rank { continue }
            defaults.set("\(span):\(rank)", forKey: "usageAlert.\(key)")
            let t = usageText(name, w)
            let lead = t.detail.isEmpty ? "" : t.detail.prefix(1).uppercased() + t.detail.dropFirst() + L(". ", "。")
            notify(t.title, lead + (other.isEmpty ? L("The other apps are used up too.", "其他应用也用完了。")
                                                  : L("Open the ⇄ menu to continue in \(other) in one click.", "打开 ⇄ 菜单，一键切到 \(other) 接着干。")))
        }
    }

    /// The one menu item for all of it: the app running out, and its newest session
    /// to continue in the other app.
    func usageItem(_ u: Usage) -> NSMenuItem? {
        guard let sw = u.switch else {
            // Both used up: nowhere to move to, so just say when each comes back.
            let out = ["claude", "codex", "antigravity"].compactMap { a in window(u, a).flatMap { near($0) ? usageText(appName(a), $0) : nil } }
            return out.isEmpty ? nil : caption(out.map { $0.detail.isEmpty ? $0.title : "\($0.title) · \($0.detail)" }.joined(separator: "\n"))
        }
        guard let w = window(u, sw.from), near(w) else { return nil }
        let to = switchTarget(sw), name = appName(sw.from), other = appName(to)
        let t = usageText(name, w)
        let i = action("", #selector(sessionClicked(_:)))
        let s = NSMutableAttributedString(string: (t.detail.isEmpty ? t.title : "\(t.title) · \(t.detail)") + "\n", attributes: [.font: NSFont.menuFont(ofSize: 0)])
        s.append(NSAttributedString(string: L("Continue “\(short(sw.session.title, 30))” in \(other)", "在 \(other) 里接着干「\(short(sw.session.title, 30))」"),
                                    attributes: [.font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize),
                                                 .foregroundColor: NSColor.controlAccentColor]))
        i.attributedTitle = s
        // The same row data a click on that session in its project submenu carries.
        let r = data?.projects.flatMap { $0.rows(sw.from) }.first { $0.id == sw.session.id }
        let ag = condensedOnly(to) || condensedOnly(sw.from)
        i.representedObject = ["from": sw.from, "to": to,
                               "id": sw.session.id, "tokens": String(ag ? 0 : (r?.partner_tokens ?? 0)),
                               "idle": String(r?.partner_idle_min ?? 0), "own": String(r?.own_tokens ?? 0),
                               "linked": (ag ? r?.links?[to] == nil : r?.linked_to == nil) ? "0" : "1", "title": sw.session.title]
        return i
    }

    /// An app installed after ccx: set ccx up there too, once per launch. ZCode
    /// is listed only while it is closed (ccx leaves a running ZCode's plugins
    /// alone), so it may be tried again, at most every half hour.
    var setupTried = [String: Date]()
    func finishSetup(_ apps: [String]) {
        let todo = apps.filter { app in
            guard let t = setupTried[app] else { return true }
            return app == "zcode" && Date().timeIntervalSince(t) > 1800
        }
        if todo.isEmpty || clickTest { return }
        for app in todo { setupTried[app] = Date() }
        run(["_refresh", "--quiet"]) { code, _, _ in
            if code == 0 {
                let names = todo.map(appName).joined(separator: " & ")
                self.notify("ccx", L("ccx is now set up in \(names).", "ccx 已在 \(names) 里装好。"))
            }
            self.refresh()
        }
    }

    // MARK: releases

    func notify(_ title: String, _ text: String) {
        if CommandLine.arguments.contains("--selftest") { print("NOTIFY: \(title) | \(text)") }
        let esc = { (s: String) in s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        p.arguments = ["-e", "display notification \"\(esc(text))\" with title \"\(esc(title))\""]
        try? p.run()
    }

    func checkRelease(manual: Bool) {
        run(["update", "--check", "--json"]) { code, out, _ in
            guard code == 0, let r = try? JSONDecoder().decode(Release.self, from: Data(out.utf8)) else {
                if manual { self.alert(L("Couldn't check for updates", "无法检查更新"), L("Check your network, or run `ccx update --check` in Terminal.", "请检查网络，或在终端运行 `ccx update --check`。")) }
                return
            }
            self.release = r
            self.rebuild()
            guard r.available, let latest = r.latest else {
                if manual { self.alert(L("You're up to date", "已是最新版本"), L("ccx - claudecodex \(r.current) is the latest version.", "ccx - claudecodex \(r.current) 已是最新。")) }
                return
            }
            if r.checkout != nil {
                // Updating would reinstall this same version: say so (once) instead.
                if manual { self.explainCheckout(r) } else if self.defaults.string(forKey: "notifiedVersion") != latest {
                    self.defaults.set(latest, forKey: "notifiedVersion")
                    self.notify(L("ccx \(latest) is available", "ccx \(latest) 已发布"), L("This copy runs from a development folder and can't update itself. Open the ⇄ menu and choose “Update to \(latest)”.", "这份 ccx 运行在开发目录里，无法自动更新。打开 ⇄ 菜单，选择「更新到 \(latest)」查看办法。"))
                }
            } else if self.autoInstall && !manual {
                if self.defaults.string(forKey: "appNoticeVersion") != latest {
                    self.defaults.set(latest, forKey: "appNoticeVersion")
                    self.notify(L("ccx \(latest) is updating", "ccx 正在更新到 \(latest)"),
                                L("If macOS asks whether ccx may update other apps, click Allow — it is ccx updating its own menu-bar app.",
                                  "如果 macOS 问是否允许 ccx 更新其他应用程序，请点允许：那是在更新 ccx 自己的菜单栏 App。"))
                }
                self.install(latest, announce: true)
            } else if manual {
                self.install(latest, announce: true)
            } else if self.defaults.string(forKey: "notifiedVersion") != latest {
                self.defaults.set(latest, forKey: "notifiedVersion")
                self.notify(L("ccx \(latest) is available", "ccx \(latest) 已发布"), L("Open the ⇄ menu and choose “Update to \(latest)”.", "打开 ⇄ 菜单，选择「更新到 \(latest)」。"))
            }
        }
    }

    func explainCheckout(_ r: Release) {
        let cmd = "curl -fsSL https://raw.githubusercontent.com/aaronwong1999/ccx/main/install.sh | sh"
        let folder = r.checkout ?? ""
        alert(L("This copy can't update itself", "这份 ccx 无法自动更新"),
              L("ccx \(r.current) runs from \(folder), which ccx never changes. Update that folder with git, or run this in Terminal to switch to the released ccx \(r.latest ?? ""). Your conversations and links are kept.\n\n\(cmd)",
                "ccx \(r.current) 运行在 \(folder)，ccx 不会改动这个目录。请用 git 更新它，或在终端运行下面的命令换成正式版 ccx \(r.latest ?? "")，对话和关联都会保留。\n\n\(cmd)"))
    }

    func install(_ latest: String, announce: Bool) {
        busy = true
        setIcon(busy: true)
        rebuild()
        run(["update", "--quiet"]) { code, out, err in
            self.busy = false
            self.setIcon(busy: false)
            if code == 0 {
                if announce { self.notify(L("ccx updated to \(latest)", "ccx 已更新到 \(latest)"), L("\(self.allApps) pick up the new plugin in new conversations.", "\(self.allApps) 会在新对话里使用新版插件。")) }
                self.release = nil
            } else {
                let text = (err + "\n" + out).trimmingCharacters(in: .whitespacesAndNewlines)
                if self.looksLikeAppManagementBlock(text) {
                    self.appManagementBlocked(latest, detail: String(text.suffix(400)))
                } else {
                    self.notify(L("ccx update failed", "ccx 更新失败"), text)
                }
            }
            self.refresh()
        }
    }

    /// Before a manual update: macOS's App Management sheet says ccx wants to
    /// “update or delete other apps”, which sounds wrong for a handoff tool.
    /// Say what it really is first, and give a button for a past block.
    func confirmUpdate(_ latest: String) {
        if defaults.bool(forKey: "appManagementExplained") { install(latest, announce: true); return }
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("macOS may ask to allow ccx updating other apps — click Allow",
                          "macOS 可能问是否允许 ccx 更新其他应用程序——请点「允许」")
        a.informativeText = L(
            "This update replaces ccx’s own menu-bar app in ~/Applications, which macOS protects as App Management. Allow it.\n\nIf macOS already blocked ccx or you clicked Don’t Allow: click “Open App Management Settings…”, turn ccx on under Privacy & Security → App Management, then update again from the ⇄ menu.\n\nccx is built locally without a Developer ID, so macOS may ask once after each update. The same permission is used when ccx installs its ZCode plugin through ZCode’s CLI; ccx never changes other apps.",
            "这次更新会替换 ~/Applications 里 ccx 自己的菜单栏 App，macOS 把这归入「App 管理」保护，请点「允许」。\n\n如果已经提示“已阻止 ccx”或之前点过“不允许”：点「打开 App 管理设置…」，在 系统设置 › 隐私与安全性 › App 管理 里打开 ccx 的开关，再回 ⇄ 菜单更新一次。\n\nccx 是本地构建、没有 Developer ID，所以每次更新后 macOS 可能再问一次。往 ZCode 里装插件时也会用到同一权限；ccx 不会改其他 App。")
        a.addButton(withTitle: L("Continue Update", "继续更新"))
        a.addButton(withTitle: L("Open App Management Settings…", "打开 App 管理设置…"))
        a.addButton(withTitle: L("Cancel", "取消"))
        a.showsSuppressionButton = true
        a.suppressionButton?.title = L("Don’t show this note again", "以后不再提示这段说明")
        let r = a.runModal()
        if a.suppressionButton?.state == .on { defaults.set(true, forKey: "appManagementExplained") }
        switch r {
        case .alertFirstButtonReturn: install(latest, announce: true)
        case .alertSecondButtonReturn: openAppManagement()
        default: break
        }
    }

    /// “ccx 已被阻止修改其他应用程序”: macOS means App Management (kTCCServiceSystemPolicyAppBundles).
    func looksLikeAppManagementBlock(_ text: String) -> Bool {
        let t = text.lowercased()
        return ["operation not permitted", "permission denied", "not permitted", "app management", "app 管理", "app管理", "已阻止 ccx"].contains { t.contains($0) }
    }

    /// An update the system stopped: name the switch to flip and offer Retry,
    /// instead of a bare “ccx update failed” notification with raw shell output.
    func appManagementBlocked(_ latest: String, detail: String) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("macOS blocked ccx from updating itself", "macOS 阻止了 ccx 更新自己")
        a.informativeText = L(
            "This is macOS’s App Management protection, not a fault in ccx. Click “Open App Management Settings…”, turn ccx on under Privacy & Security → App Management, then choose “Update to \(latest)” from the ⇄ menu again (or click Retry Update).\n\nccx only updates its own menu-bar app in ~/Applications and installs its ZCode plugin through ZCode’s own CLI; it never changes other apps.\n\n\(detail)",
            "这是 macOS 的「App 管理」保护，不是 ccx 出错。点「打开 App 管理设置…」，在 系统设置 › 隐私与安全性 › App 管理 里打开 ccx 的开关，然后回 ⇄ 菜单再点一次「更新到 \(latest)」（或点下面的「重试更新」）。\n\nccx 只会更新自己在 ~/Applications 里的菜单栏 App，并通过 ZCode 自己的 CLI 安装 ccx 插件，不会改其他 App。\n\n\(detail)")
        a.addButton(withTitle: L("Open App Management Settings…", "打开 App 管理设置…"))
        a.addButton(withTitle: L("Retry Update", "重试更新"))
        a.addButton(withTitle: L("Cancel", "取消"))
        let r = a.runModal()
        if r == .alertFirstButtonReturn { openAppManagement() } else if r == .alertSecondButtonReturn { install(latest, announce: true) }
    }

    func openAppManagement() {
        // macOS 14+ (Sonoma, Sequoia and later) URL first; the Ventura pane is the fallback.
        for s in ["x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AppBundles",
                  "x-apple.systempreferences:com.apple.preference.security?Privacy_AppBundles"] {
            if let u = URL(string: s), NSWorkspace.shared.open(u) { return }
        }
    }

    /// ⇄ → App Management Permission…: the same explanation stays reachable after
    /// the first update, so nobody has to guess what the macOS sheet means.
    @objc func showAppManagement() {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("App Management permission for ccx", "ccx 的「App 管理」权限")
        a.informativeText = L(
            "macOS asks for this when ccx updates its own menu-bar app in ~/Applications, or installs its plugin through ZCode’s own CLI. The sheet may say ccx wants to “update or delete other apps” — click Allow.\n\nIf macOS blocked ccx: click “Open App Management Settings…”, turn ccx on under Privacy & Security → App Management, then update again from the ⇄ menu.\n\nccx is built locally without a Developer ID, so macOS may ask once after each ccx update. ccx never changes other apps.",
            "ccx 更新自己在 ~/Applications 里的菜单栏 App，或通过 ZCode 自己的 CLI 装插件时，macOS 会要求这个权限。弹窗可能说 ccx 想“更新或删除其他应用程序”——请点「允许」。\n\n如果 macOS 已阻止 ccx：点「打开 App 管理设置…」，在 系统设置 › 隐私与安全性 › App 管理 里打开 ccx 的开关，再回 ⇄ 菜单更新一次。\n\nccx 是本地构建、没有 Developer ID，所以每次 ccx 更新后 macOS 可能再问一次；ccx 不会改其他 App。")
        a.addButton(withTitle: L("Open App Management Settings…", "打开 App 管理设置…"))
        a.addButton(withTitle: L("Close", "关闭"))
        if a.runModal() == .alertFirstButtonReturn { openAppManagement() }
    }

    // MARK: menu

    func menuWillOpen(_ m: NSMenu) {
        menuOpen = true
        if Date().timeIntervalSince(loadedAt) > 20 { refresh() }
    }

    func menuDidClose(_ m: NSMenu) {
        menuOpen = false
        if needsRebuild { rebuild() }
    }

    /// Never rebuild an open menu: macOS keeps its old height, which leaves blank rows.
    func rebuild() {
        if menuOpen { needsRebuild = true; return }
        needsRebuild = false
        menu.removeAllItems()

        // Title, then the tagline in the chosen language.
        let head = NSMenuItem()
        let title = NSMutableAttributedString(string: "ccx - claudecodex", attributes: [.font: NSFont.boldSystemFont(ofSize: 13)])
        title.append(NSAttributedString(string: "  \(version) ", attributes: [
            .font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor]))
        title.append(NSAttributedString(string: "@aaron0x10", attributes: [
            .font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.linkColor]))
        title.append(NSAttributedString(string: "\n" + L("Sync context between \(allApps).", "在 \(allApps) 之间同步上下文。"),
                                        attributes: [.font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize),
                                                     .foregroundColor: NSColor.secondaryLabelColor]))
        head.attributedTitle = title
        head.action = #selector(openAuthor)   // the author's X profile
        head.target = self
        menu.addItem(head)

        if let r = release, r.available, let latest = r.latest {
            let up = action(L("Update to \(latest)", "更新到 \(latest)"), #selector(updateNow))
            menu.addItem(up)
        }
        menu.addItem(.separator())

        if busy { menu.addItem(caption(L("Working…", "正在处理…"))) }
        if let u = usage {
            let ui = usageItem(u), sum = usageSummary(u)
            if let ui = ui { menu.addItem(ui) }
            if let sum = sum { menu.addItem(sum) }
            if ui != nil || sum != nil { menu.addItem(.separator()) }
        }
        if let d = data {
            if (d.pending_history_repairs ?? 0) > 0 {
                menu.addItem(action(L("History repair pending…", "历史修复待完成…"), #selector(historyRepairInfo)))
            }
            if d.projects.isEmpty {
                menu.addItem(caption(L("No sessions yet", "还没有会话")))
            } else {
                menu.addItem(caption(L("RECENT PROJECTS", "最近的项目")))
                for p in d.projects { menu.addItem(projectItem(p)) }
                if let c = d.cloud_other, !(c.claude.isEmpty && c.codex.isEmpty) { menu.addItem(cloudOtherItem(c)) }
                if d.claude_cloud_signin == true {
                    let si = action(L("Show Claude Cloud Sessions (Sign In Once)…", "显示 Claude 云端会话（需登录一次）…"), #selector(cloudSignin))
                    si.toolTip = L("Opens your browser once to sign Claude Code in; usually one click. The desktop app's sign-in is only lent to the programs it starts itself.",
                                   "打开浏览器让 Claude Code 登录一次，通常点一下就好。桌面版的登录只借给它自己启动的程序用。")
                    menu.addItem(si)
                }
                menu.addItem(caption(L("○ new  ✓ linked  ↻ updated", "○ 未关联  ✓ 已关联  ↻ 有更新")))
            }
            if d.codex_hook_trusted == false {
                menu.addItem(.separator())
                menu.addItem(action(L("Turn on auto-sync in Codex…", "在 Codex 里开启自动同步…"), #selector(fixHook)))
            }
        } else {
            menu.addItem(caption(lastError.map { L("Couldn't read sessions: \($0)", "无法读取会话：\($0)") } ?? L("Reading sessions…", "正在读取会话…")))
        }

        menu.addItem(.separator())
        let lang = NSMenuItem(title: "Language / 语言", action: nil, keyEquivalent: "")
        let langs = NSMenu()
        for (code, name) in [("en", "English"), ("zh", "中文")] {
            let li = NSMenuItem(title: name, action: #selector(setLanguage(_:)), keyEquivalent: "")
            li.target = self
            li.representedObject = code
            li.state = languageCode() == code ? .on : .off
            langs.addItem(li)
        }
        lang.submenu = langs
        menu.addItem(lang)
        let login = action(L("Start at Login", "登录时自动启动"), #selector(toggleLogin))
        login.state = autostartOn ? .on : .off
        menu.addItem(login)
        let auto = action(L("Install Updates Automatically", "自动安装更新"), #selector(toggleAutoInstall))
        auto.state = autoInstall ? .on : .off
        menu.addItem(auto)
        menu.addItem(action(L("Check for Updates…", "检查更新…"), #selector(checkUpdate)))
        menu.addItem(action(L("Project Folder Access…", "项目目录权限…"), #selector(configureFolderAccess)))
        menu.addItem(action(L("App Management Permission…", "App 管理权限…"), #selector(showAppManagement)))
        menu.addItem(action(L("Diagnostics…", "诊断…"), #selector(showDoctor)))
        menu.addItem(action(L("Refresh", "刷新"), #selector(refreshClicked), key: "r"))
        menu.addItem(.separator())
        let star = action("", #selector(openRepo))
        let st = NSMutableAttributedString(string: L("Star on GitHub", "在 GitHub 上点 Star") + "\n",
                                           attributes: [.font: NSFont.menuFont(ofSize: 0)])
        st.append(NSAttributedString(string: "github.com/aaronwong1999/ccx", attributes: [
            .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.secondaryLabelColor]))
        star.attributedTitle = st
        menu.addItem(star)
        let follow = action("", #selector(openAuthor))
        let ft = NSMutableAttributedString(string: L("Follow the author on X", "在 X 上关注作者") + "\n",
                                           attributes: [.font: NSFont.menuFont(ofSize: 0)])
        ft.append(NSAttributedString(string: "@aaron0x10", attributes: [
            .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.secondaryLabelColor]))
        follow.attributedTitle = ft
        menu.addItem(follow)
        menu.addItem(action(L("Quit ccx", "退出 ccx"), #selector(quitClicked(_:)), key: "q"))
    }

    func action(_ t: String, _ sel: Selector, key: String = "") -> NSMenuItem {
        let i = NSMenuItem(title: t, action: sel, keyEquivalent: key)
        i.target = self
        i.isEnabled = !busy
        return i
    }

    func caption(_ t: String) -> NSMenuItem {
        let i = NSMenuItem(title: t, action: nil, keyEquivalent: "")
        i.attributedTitle = NSAttributedString(string: t, attributes: [
            .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize),
            .foregroundColor: NSColor.secondaryLabelColor,
        ])
        i.isEnabled = false
        return i
    }

    func projectItem(_ p: Project) -> NSMenuItem {
        let name = short(p.name, 26)
        let it = NSMenuItem(title: name, action: nil, keyEquivalent: "")
        it.toolTip = p.cwd
        let all = apps.flatMap { p.rows($0) }
        let pending = all.contains { $0.status == "updated" }
        if pending {
            let t = NSMutableAttributedString(string: name)
            t.append(NSAttributedString(string: "  ↻", attributes: [.foregroundColor: NSColor.controlAccentColor]))
            it.attributedTitle = t
        }
        let sub = NSMenu()
        sub.autoenablesItems = false
        if threeWay {
            // Three apps: every session opens a small menu of where it can go, with the
            // state of each link, so one glance says who is linked to whom.
            for (n, app) in apps.enumerated() {
                if n > 0 { sub.addItem(.separator()) }
                sub.addItem(caption(L("\(appName(app)) · pick one to continue it elsewhere", "\(appName(app)) · 选一个，去别处接着干")))
                let rows = p.rows(app)
                if rows.isEmpty { sub.addItem(caption(L("No \(appName(app)) conversations here", "这里没有 \(appName(app)) 会话"))) }
                for r in rows { sub.addItem(sessionMenu(r, from: app)) }
            }
        } else {
            sub.addItem(caption(L("Transfer to Claude · from Codex", "传输到 Claude · 来自 Codex")))
            if p.codex.isEmpty { sub.addItem(caption(L("No Codex threads", "没有 Codex 会话"))) }
            for r in p.codex { sub.addItem(sessionItem(r, from: "codex")) }
            sub.addItem(.separator())
            sub.addItem(caption(L("Transfer to Codex · from Claude", "传输到 Codex · 来自 Claude")))
            if p.claude.isEmpty { sub.addItem(caption(L("No Claude sessions", "没有 Claude 会话"))) }
            for r in p.claude { sub.addItem(sessionItem(r, from: "claude")) }
        }
        // One way out of a link: ccx forgets the pair, both conversations stay.
        var seen = Set<String>()
        var linksShown: [(id: String, other: String, label: String)] = []
        for app in apps {
            for r in p.rows(app) {
                for (other, link) in (r.links ?? [:]).sorted(by: { $0.key < $1.key }) {
                    let key = [r.id, link.id].sorted().joined(separator: "|")
                    if seen.contains(key) { continue }
                    seen.insert(key)
                    let partner = p.rows(other).first { $0.id == link.id }?.title ?? L("\(appName(other)) conversation", "\(appName(other)) 对话")
                    let label = threeWay
                        ? "\(appName(app)) · \(short(r.title, 22))  ⇄  \(appName(other)) · \(short(partner, 22))"
                        : app == "claude" ? "\(short(r.title, 28))  ⇄  \(short(partner, 28))" : "\(short(partner, 28))  ⇄  \(short(r.title, 28))"
                    linksShown.append((r.id, other, label))
                }
            }
        }
        if !linksShown.isEmpty {
            sub.addItem(.separator())
            let un = NSMenuItem(title: L("Unlink", "取消关联"), action: nil, keyEquivalent: "")
            let pick = NSMenu()
            pick.autoenablesItems = false
            for l in linksShown {
                let i = action(l.label, #selector(unlinkClicked(_:)))
                i.representedObject = [l.id, l.other]
                i.toolTip = L("Stop syncing these two. Both conversations are kept; transferring again links them afresh.",
                              "不再同步这两个对话。两边都保留；再次传输会重新关联。")
                pick.addItem(i)
            }
            un.submenu = pick
            sub.addItem(un)
        }
        it.submenu = sub
        return it
    }

    /// A session with a menu of the other apps: "Continue in Codex", "Continue in
    /// Antigravity", each showing whether that link exists and is up to date.
    func sessionMenu(_ r: Row, from: String) -> NSMenuItem {
        let cloud = r.cloud ?? false
        // A Codex Cloud task only comes down into Claude: nothing to choose.
        if cloud && from == "codex" { return sessionItem(r, from: from) }
        let i = sessionItem(r, from: from)
        i.action = nil
        i.toolTip = r.title
        let sub = NSMenu()
        sub.autoenablesItems = false
        for to in apps where to != from {
            let link = r.links?[to]
            let glyph = link == nil ? "○" : link!.status == "updated" ? "↻" : "✓"
            let state = link == nil ? (to == "codex"
                ? L("first time · confirm folder trust if asked", "首次 · 如提示请确认目录信任")
                : L("first time: imports it and links the two", "首次：导入并关联"))
                : link!.status == "updated" ? L("linked · new progress goes along", "已关联 · 会带上新进展")
                : L("linked · in sync", "已关联 · 已同步")
            let t = NSMenuItem(title: "", action: #selector(sessionClicked(_:)), keyEquivalent: "")
            t.target = self
            t.isEnabled = !busy
            t.representedObject = ["from": from, "to": to, "id": r.id, "tokens": String(condensedOnly(to) || condensedOnly(from) ? 0 : (r.partner_tokens ?? 0)),
                                   "idle": String(r.partner_idle_min ?? 0), "own": String(r.own_tokens ?? 0),
                                   "linked": link == nil ? "0" : "1", "title": r.title]
            let s = NSMutableAttributedString(string: "\(glyph)  " + L("Continue in \(appName(to))", "去 \(appName(to)) 接着干"),
                                              attributes: [.font: NSFont.menuFont(ofSize: 0)])
            s.append(NSAttributedString(string: "   \(state)", attributes: [
                .font: NSFont.menuFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.secondaryLabelColor]))
            t.attributedTitle = s
            t.toolTip = to == "antigravity" && link == nil
                ? L("Starts a new Antigravity conversation in this project with the condensed conversation; Antigravity answers once to confirm. They stay in sync from then on.",
                    "在 Antigravity 的这个项目下新开一个对话，带上压缩后的对话内容；Antigravity 会回复一句确认。之后两边自动同步。")
                : to == "zcode" && link == nil
                ? L("Imports the conversation into ZCode as its history, in this folder. ZCode needs a restart to list it: ccx explains why and asks before restarting. If a ZCode task is running, it offers to restart when the task is done.",
                    "把对话作为历史导入 ZCode 的这个文件夹。ZCode 需要重启才能在列表中显示它：ccx 会说明原因并在重启前询问你。有任务在跑时，可以选择任务完成后再重启。")
                : link == nil
                ? L("Import into \(appName(to)) and link the two; they stay in sync from then on", "导入到 \(appName(to)) 并关联，之后两边自动同步")
                : L("Open the linked \(appName(to)) conversation; your next message there brings the new progress", "打开 \(appName(to)) 里关联的会话；在那边发一句话就会带上新进展")
            sub.addItem(t)
        }
        i.submenu = sub
        return i
    }

    /// Cloud sessions whose repository isn't checked out here; they import into the home folder.
    func cloudOtherItem(_ c: CloudOther) -> NSMenuItem {
        let it = NSMenuItem(title: L("Other Cloud Sessions", "其他云端会话"), action: nil, keyEquivalent: "")
        let sub = NSMenu()
        sub.autoenablesItems = false
        if !c.codex.isEmpty {
            sub.addItem(caption(L("Transfer to Claude · from Codex Cloud", "传输到 Claude · 来自 Codex 云端")))
            for r in c.codex { sub.addItem(sessionItem(r, from: "codex")) }
        }
        if !c.claude.isEmpty {
            if !c.codex.isEmpty { sub.addItem(.separator()) }
            sub.addItem(caption(L("Transfer to Codex · from Claude on the web", "传输到 Codex · 来自 Claude 云端")))
            for r in c.claude { sub.addItem(sessionItem(r, from: "claude")) }
        }
        it.submenu = sub
        return it
    }

    func sessionItem(_ r: Row, from: String) -> NSMenuItem {
        let glyph = ["new": "○", "updated": "↻", "linked": "✓", "mirror": "·"][r.status] ?? "○"
        let cloud = r.cloud ?? false
        var title = (cloud ? "☁ " : "") + short(r.title, 36)
        if r.status == "mirror" { title += L("  (imported copy)", "  （导入的副本）") }
        let i = NSMenuItem(title: "", action: #selector(sessionClicked(_:)), keyEquivalent: "")
        i.target = self
        i.representedObject = ["from": from, "to": from == "claude" ? "codex" : "claude", "id": r.id,
                               "tokens": String(r.partner_tokens ?? 0),
                               "idle": String(r.partner_idle_min ?? 0), "own": String(r.own_tokens ?? 0),
                               "linked": r.linked_to == nil ? "0" : "1", "title": r.title]
        let s = NSMutableAttributedString(string: "\(glyph)  \(title)", attributes: [
            .font: NSFont.menuFont(ofSize: 0),
            .foregroundColor: r.status == "mirror" ? NSColor.secondaryLabelColor : NSColor.labelColor,
        ])
        s.append(NSAttributedString(string: "   \(r.updated)", attributes: [
            .font: NSFont.menuFont(ofSize: NSFont.smallSystemFontSize), .foregroundColor: NSColor.tertiaryLabelColor]))
        i.attributedTitle = s
        let hint = cloud && r.status == "new"
            ? (from == "claude"
               ? L("Runs in Claude's cloud. Reads only this conversation, imports it into Codex and links them; new progress comes along afterwards",
                   "在 Claude 云端运行。只读取这一个对话，导入 Codex 并关联；之后的新进展会自动带过去")
               : L("Runs in Codex Cloud. Brings its status and code change (not applied) into a new Claude conversation and links them",
                   "在 Codex 云端运行。把它的状态和代码改动（不会自动应用）带进一个新的 Claude 对话并关联"))
            : (r.status == "new" || r.status == "mirror")
            ? L("Import into the other app and link the two; they stay in sync from then on", "导入到另一边并关联，之后两边自动同步")
            : L("Open the linked conversation in the other app; your next message there brings the new progress", "打开另一边关联的会话；在那边发一句话就会带上新进展")
        i.toolTip = r.title + "\n\n" + hint
        i.isEnabled = !busy
        return i
    }

    // MARK: actions


    @objc func historyRepairInfo() {
        alert(L("History repair is queued", "历史修复已排队"),
              L("Codex still holds an old imported thread open. Quit Codex when convenient; ccx retries every minute. Open Codex again after the pending notice disappears.",
                "Codex 仍占用旧导入会话。方便时退出 Codex；ccx 每分钟自动重试。待此提示消失后再打开 Codex。"))
    }

    /// `--click <codex|claude|antigravity|zcode> <session id> [--to <app>]` runs exactly what
    /// clicking that session (and, with three apps, its target) in the menu runs, prints the outcome instead of showing it, and exits (for tests).
    var clickTest: Bool { CommandLine.arguments.contains("--click") }

    func runClickTest() {
        let a = CommandLine.arguments, i = a.firstIndex(of: "--click")!
        // Use the same row data a real click carries (size and idle time of the partner).
        run(["menu-data"]) { _, out, _ in
            var obj = ["from": a[i + 1], "id": a[i + 2]]
            let to = a.firstIndex(of: "--to").map { a[$0 + 1] } ?? (a[i + 1] == "claude" ? "codex" : "claude")
            obj["to"] = to
            var rows: [Row] = []
            if let d = try? JSONDecoder().decode(MenuData.self, from: Data(out.utf8)) {
                for project in d.projects {
                    rows.append(contentsOf: project.codex)
                    rows.append(contentsOf: project.claude)
                    rows.append(contentsOf: project.antigravity ?? [])
                    rows.append(contentsOf: project.zcode ?? [])
                }
            }
            if let r = rows.first(where: { $0.id == a[i + 2] }) {
                let agy = condensedOnly(to) || condensedOnly(a[i + 1])
                obj["tokens"] = String(agy ? 0 : (r.partner_tokens ?? 0))
                obj["idle"] = String(r.partner_idle_min ?? 0)
                obj["own"] = String(r.own_tokens ?? 0)
                obj["linked"] = (r.links?[to] == nil && !(r.links == nil && r.linked_to != nil)) ? "0" : "1"
            }
            let item = NSMenuItem()
            item.representedObject = obj
            self.sessionClicked(item)
        }
    }

    /// The result of a transfer, shown over the app that just opened.
    func info(_ title: String, _ text: String) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.window.level = .floating
        a.runModal()
    }

    func alert(_ title: String, _ text: String) {
        if clickTest { print("ALERT: \(title)\n\(text)"); exit(1) }
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.runModal()
    }

    func work(_ args: [String], title: String, showOutput: Bool, notifyResult: Bool = false) {
        busy = true
        setIcon(busy: true)
        rebuild()
        run(args) { code, out, err in
            self.busy = false
            self.setIcon(busy: false)
            var text = (out + err).trimmingCharacters(in: .whitespacesAndNewlines)
            var heading = args.first == "unlink" ? L("Unlinked", "已取消关联") : "ccx"
            if code == 0, let d = (try? JSONSerialization.jsonObject(with: Data(out.utf8))) as? [String: Any],
               let msg = d["message"] as? String {
                text = msg
                let n = d["pending"] as? Int ?? 0
                switch d["action"] as? String ?? "" {
                case "created": heading = L("Imported and linked", "已导入并关联")
                case "in_sync": heading = L("Already in sync, nothing new", "已同步，没有新内容")
                case "pushed": heading = L("Linked: \(n) new updates brought over", "已关联：\(n) 条新进展已带过去")
                default: heading = L("Linked: \(n) new updates to bring over", "已关联：有 \(n) 条新进展待带入")
                }
                if let target = d["target"] as? [String: Any], target["project_warning"] != nil {
                    heading = L("Chat linked · project pending", "聊天已关联 · 项目待确认")
                }
            }
            if code != 0 { self.alert(L("That didn't work", "没有成功"), text) } else if showOutput { self.alert(title, text) }
            else if notifyResult && !self.clickTest {
                self.info(heading, text.replacingOccurrences(of: "✓ ", with: ""))
                self.maybeAskForSupport()
            }
            if self.clickTest { print("OK: \(heading) | \(text)"); exit(0) }
            self.refresh()
        }
    }

    @objc func sessionClicked(_ sender: NSMenuItem) {
        guard let o = sender.representedObject as? [String: String], let from = o["from"], let id = o["id"] else { return }
        let to = o["to"] ?? (from == "claude" ? "codex" : "claude")
        let dst = appName(to)
        // tokens/idle describe the linked conversation on the other side (the target).
        let tokens = Int(o["tokens"] ?? "") ?? 0, idle = Int(o["idle"] ?? "") ?? 0
        let own = Int(o["own"] ?? "") ?? 0, linked = o["linked"] == "1"
        // In click tests, `--answer new|open|cancel` stands in for the button press.
        let a0 = CommandLine.arguments, preset = a0.firstIndex(of: "--answer").map { a0[$0 + 1] }
        // 1. The target conversation is huge and idle past its cache lifetime: the next
        //    message there re-reads all of it, however little this transfer adds.
        // 2. An unlinked long Claude session: a full import makes Codex read all of it.
        //    (Both only between Claude and Codex: Antigravity and ZCode always get or give the condensed conversation.)
        let stale = tokens >= (from == "codex" ? 250_000 : 150_000) && idle >= 55 && !condensedOnly(to) && !condensedOnly(from)
        let est = stale || (from == "claude" && to == "codex" && !linked && own >= 50_000) ? estimate(from, id) : [:]
        let full = est["full"] ?? 0, small = max(est["condensed"] ?? 0, 1000)
        let n = est["pending"] ?? 0, added = est["pending_tokens"] ?? 0
        let fullImport = !stale && from == "claude" && to == "codex" && !linked && full >= 100_000
        if stale || fullImport {
            let k = { (t: Int) in "\(max(1, (t + 500) / 1000))k" }
            let title: String, msg: String
            if fullImport {
                title = L("This Claude conversation is very long", "这个 Claude 对话非常长")
                msg = L("A full import makes Codex read about \(k(full)) tokens of it on its first reply.\n\nA new Codex conversation reads only the condensed progress instead: about \(k(small)) tokens, and it stays linked.",
                        "完整导入后，Codex 第一次回复会读取它约 \(k(full)) token。\n\n新开一个 Codex 对话只读压缩后的进展：约 \(k(small)) token，并保持关联。")
            } else {
                let adds = n > 0 ? L("This transfer adds only the new progress: \(n) updates, about \(k(added)) tokens.",
                                     "这次只传新进展：\(n) 条，约 \(k(added)) token。")
                                 : L("There is no new progress to transfer.", "这次没有新进展需要传。")
                title = L("The \(dst) conversation it goes to is very long", "要传去的 \(dst) 对话已经很长")
                msg = adds + L(" But that \(dst) conversation itself is about \(k(tokens)) tokens and has been idle for \(idle / 60) h \(idle % 60) min, so its cache has likely expired: with your next message there, \(dst) re-reads all of it, about \(k(tokens + added)) tokens.\n\nA new \(dst) conversation reads only the condensed progress: about \(k(small)) tokens, and it stays linked.",
                               "但目标 \(dst) 对话本身已有约 \(k(tokens)) token，闲置了 \(idle / 60) 小时 \(idle % 60) 分钟，缓存很可能已过期：你在那里发下一条消息时，\(dst) 会把整个对话重新读一遍，约 \(k(tokens + added)) token。\n\n新开一个 \(dst) 对话只读压缩后的进展：约 \(k(small)) token，并保持关联。")
            }
            let choice: String
            if clickTest, let p = preset {
                print("DIALOG: \(title)\n\(msg)\n-> \(p)")
                choice = p
            } else {
                NSApp.activate(ignoringOtherApps: true)
                let a = NSAlert()
                a.messageText = title
                a.informativeText = msg
                a.addButton(withTitle: L("New \(dst) Conversation", "新开 \(dst) 对话"))
                a.addButton(withTitle: fullImport ? L("Import Everything", "完整导入") : L("Open It Anyway", "仍然打开"))
                a.addButton(withTitle: L("Cancel", "取消"))
                switch a.runModal() {
                case .alertFirstButtonReturn: choice = "new"
                case .alertThirdButtonReturn: choice = "cancel"
                default: choice = "open"
                }
            }
            if choice == "new" { work(["new-\(to)", id], title: "", showOutput: false, notifyResult: true); return }
            if choice == "cancel" { if clickTest { exit(0) }; return }
        }
        work(["to-\(to)", id, "--from", from, "--json"], title: "", showOutput: false, notifyResult: true)
    }

    @objc func unlinkClicked(_ sender: NSMenuItem) {
        guard let o = sender.representedObject as? [String], o.count == 2 else { return }
        work(["unlink", o[0], "--with", o[1]], title: "", showOutput: false, notifyResult: true)
    }

    @objc func updateNow() {
        guard let r = release, let latest = r.latest else { return }
        if r.checkout != nil { explainCheckout(r) } else { confirmUpdate(latest) }
    }
    @objc func checkUpdate() { checkRelease(manual: true) }
    @objc func showDoctor() { work(["doctor"], title: L("ccx diagnostics", "ccx 诊断"), showOutput: true) }
    @objc func fixHook() { work(["setup"], title: L("ccx setup", "ccx 设置"), showOutput: true) }
    /// Ask through macOS's own folder picker, only at first install or when the
    /// person chooses this menu item. Never from a timer or a failed retry.
    @objc func configureFolderAccess() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = L("Allow access to your project folders", "允许访问你的项目目录")
        alert.informativeText = L(
            "Choose the folder containing your projects (for example Desktop/Projects). macOS may ask for Desktop, Documents or Downloads access: allow the folders you use. Each app manages its own permissions. If you declined before, open Privacy & Security → Files and Folders, allow the relevant folder for ccx, then click Refresh. You can return here any time from ⇄ → Project Folder Access. Full Disk Access is not required.",
            "选择存放项目的目录（例如“桌面/项目”）。macOS 如询问桌面、文稿或下载目录权限，请允许你使用的目录。各 app 的权限独立管理。如果之前拒绝了，可在“隐私与安全性 → 文件与文件夹”里允许 ccx 访问对应目录，再点“刷新”。之后随时可以从 ⇄ → 项目目录权限回来设置。无需开启完全磁盘访问。")
        alert.addButton(withTitle: L("Choose Folders…", "选择项目目录…"))
        alert.addButton(withTitle: L("Open Privacy Settings", "打开权限设置"))
        alert.addButton(withTitle: L("Later", "稍后"))
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            let panel = NSOpenPanel()
            panel.title = L("Choose your project folders", "选择存放项目的目录")
            panel.prompt = L("Allow Access", "允许访问")
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = true
            panel.directoryURL = FileManager.default.homeDirectoryForCurrentUser
            guard panel.runModal() == .OK else { return }
            var saved = defaults.array(forKey: "projectFolderBookmarks") as? [Data] ?? []
            for url in panel.urls {
                _ = url.startAccessingSecurityScopedResource()
                folderAccess.append(url)
                if let bookmark = try? url.bookmarkData(options: .withSecurityScope, includingResourceValuesForKeys: nil, relativeTo: nil), !saved.contains(bookmark) {
                    saved.append(bookmark)
                }
            }
            defaults.set(saved, forKey: "projectFolderBookmarks")
            refresh()
        case .alertSecondButtonReturn:
            if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders") {
                NSWorkspace.shared.open(url)
            }
        default: break
        }
    }

    func restoreFolderAccess() {
        let saved = defaults.array(forKey: "projectFolderBookmarks") as? [Data] ?? []
        var renewed: [Data] = []
        for bookmark in saved {
            var stale = false
            guard let url = try? URL(resolvingBookmarkData: bookmark, options: [.withSecurityScope, .withoutUI], relativeTo: nil, bookmarkDataIsStale: &stale) else { continue }
            _ = url.startAccessingSecurityScopedResource()
            folderAccess.append(url)
            let replacement = stale ? try? url.bookmarkData(options: .withSecurityScope, includingResourceValuesForKeys: nil, relativeTo: nil) : nil
            renewed.append(replacement ?? bookmark)
        }
        defaults.set(renewed, forKey: "projectFolderBookmarks")
    }

    @objc func refreshClicked() { refresh() }
    /// Explain before anything opens: the browser shouldn't pop up out of nowhere.
    @objc func cloudSignin() {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("Sign in to Claude Code once", "登录一次 Claude Code")
        a.informativeText = L("To list your Claude cloud sessions, ccx asks Claude Code itself, which needs its own sign-in: the desktop app's sign-in is only lent to the programs it starts.\n\nYour browser opens Claude's sign-in page; if you're signed in to claude.ai there, it's one click. You do this only once, and ccx never sees your credentials.",
                              "要列出你的 Claude 云端会话，ccx 会请 Claude Code 自己去读，这需要它单独登录：桌面版的登录只借给它自己启动的程序用。\n\n接下来浏览器会打开 Claude 的登录页；如果你在浏览器里已经登录了 claude.ai，点一下授权就好。只需要登录这一次，ccx 也不会接触你的登录凭据。")
        a.addButton(withTitle: L("Open Browser to Sign In", "打开浏览器登录"))
        a.addButton(withTitle: L("Not Now", "以后再说"))
        guard a.runModal() == .alertFirstButtonReturn else { return }
        run(["cloud-signin", "--json"]) { _, out, _ in
            if out.contains("\"signed_in\": true") {
                self.notify(L("Claude cloud sessions", "Claude 云端会话"),
                            L("Signed in. They now show in the ⇄ menu.", "已登录，现在会显示在 ⇄ 菜单里。"))
            }
            self.refresh()
        }
    }
    @objc func openRepo() { NSWorkspace.shared.open(URL(string: repoURL)!) }
    @objc func openAuthor() { NSWorkspace.shared.open(URL(string: authorURL)!) }

    /// Once, after ccx has carried a few tasks across: a friendly ask for a star or
    /// a follow. Never again after any answer.
    func maybeAskForSupport() {
        let n = defaults.integer(forKey: "transfers") + 1
        defaults.set(n, forKey: "transfers")
        if n < 3 || defaults.bool(forKey: "askedForSupport") || clickTest { return }
        defaults.set(true, forKey: "askedForSupport")
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("ccx has carried \(n) tasks across", "ccx 已经帮你接力了 \(n) 次任务")
        a.informativeText = L("If it saves you from waiting for usage resets, a star on GitHub helps other people find it. "
                              + "Updates and new tools are posted on X by @aaron0x10.",
                              "如果它帮你省掉了等额度恢复的时间，去 GitHub 点个 Star 能让更多人发现它。"
                              + "更新和新工具会在 X 上由 @aaron0x10 发布。")
        a.addButton(withTitle: L("Star on GitHub", "去 GitHub 点 Star"))
        a.addButton(withTitle: L("Follow @aaron0x10", "关注 @aaron0x10"))
        a.addButton(withTitle: L("Not Now", "以后再说"))
        switch a.runModal() {
        case .alertFirstButtonReturn: openRepo()
        case .alertSecondButtonReturn: openAuthor()
        default: break
        }
    }

    @objc func setLanguage(_ sender: NSMenuItem) {
        let code = sender.representedObject as? String ?? "en"
        defaults.set(code, forKey: "language")
        run(["config", "language", code]) { _, _, _ in }  // ccx's own messages follow the menu
        rebuild()
    }

    @objc func toggleAutoInstall() {
        autoInstall.toggle()
        rebuild()
    }

    @objc func toggleLogin() {
        run(["autostart", autostartOn ? "off" : "on"]) { _, _, _ in self.refresh() }
    }

    /// Quit through our own selector rather than `terminate:`: AppKit gives the
    /// system Quit item a power icon, which would be the one remaining icon.
    @objc func quitClicked(_ sender: NSMenuItem?) {
        NSApp.terminate(nil)
    }

    func dump(_ m: NSMenu, _ depth: Int) {
        if depth == 0 { print("status item visible: \(item.button?.window?.isVisible ?? false)") }
        for i in m.items {
            let t = i.isSeparatorItem ? "────" : (i.attributedTitle?.string ?? i.title)
            let st = i.state == .on ? "[on] " : ""
            print(String(repeating: "  ", count: depth) + st + t + (i.isEnabled ? "" : "  [disabled]"))
            if let sub = i.submenu, depth < 2 { dump(sub, depth + 1) }
        }
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
