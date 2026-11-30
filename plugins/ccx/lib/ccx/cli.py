"""ccx - claudecodex: continue the same task across Claude Code, Codex, Antigravity and ZCode."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import __version__, antigravity, claude, cloud, codex, install, pairs, repairs, usage, zcode
from .common import copy_to_clipboard, DEFAULTS, NAME, OTHER, TOOLS, L, Session, names, others, real, set_setting, setting
from .sync import STATUS, continue_phrase, default_target, estimate, find_sessions, menu_data, new_conversation, transfer


def newest(tool: str, cwd: str):
    """The folder's most recent session in `tool` (None when it has none)."""
    try:
        ss = claude.sessions(cwd) if tool == "claude" else codex.threads(cwd, limit=1) if tool == "codex" \
            else zcode.sessions(cwd, limit=1) if tool == "zcode" and zcode.installed() \
            else antigravity.sessions(cwd, limit=1) if tool == "antigravity" and antigravity.installed() else []
    except RuntimeError:
        ss = []  # that app isn't installed
    return ss[0] if ss else None


def pick(dst: str, cwd: str, ref, src_tool=None):
    """The session to take to `dst`: by id (whichever app it is in), else the
    newest one in this folder among the other apps (or in `src_tool`)."""
    froms = [src_tool] if src_tool else [t for t in others(dst)]
    if ref:
        for tool in froms:
            if cloud.is_claude(ref) if tool == "claude" else cloud.is_codex(ref) if tool == "codex" else False:
                return Session(tool, ref, cwd, 0, ref)  # a cloud session: transfer reads it
        s = pairs.locate(ref, froms)
        if not s:
            sys.exit(f"{names(froms)} session {ref} not found (see `ccx ls`)")
        return s
    found = [s for s in (newest(t, cwd) for t in froms) if s]
    if not found:
        sys.exit(f"no {names(froms)} session in {cwd}")
    return max(found, key=lambda s: s.mtime)


def run_transfer(src_tool: str, sid: str, a, dst=None):
    if dst == "codex" and not a.no_open and sys.stderr.isatty():
        print(L("If Codex asks you to trust the project folder, confirm in Codex to continue.",
                "如果 Codex 弹出目录信任提示，请在 Codex 里确认后继续。"), file=sys.stderr, flush=True)
    res = transfer(src_tool, sid, open_app=not a.no_open, dst=dst)
    t = res["target"]
    if res["action"] == "linked" and t["tool"] == "codex" and not res.get("goal") and codex.hooks_trusted() is False:
        # Without the hook Codex pulls on request: have the phrase ready to paste.
        copy_to_clipboard(continue_phrase(src_tool))
        res["message"] += f" (Say “{continue_phrase(src_tool)}” there; it is on your clipboard.)"
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print(f"✓ {res['message']}")
        if a.no_open and t["deep_link"]:
            print(f"  open: open '{t['deep_link']}'")


def sync_apps() -> list:
    from .sync import apps
    return [t for t in ("codex", "claude", "antigravity", "zcode") if t in apps()]


def _codex_hooks_trusted():
    try:
        return codex.hooks_trusted()
    except RuntimeError:
        return None  # Codex isn't installed


def _reorder(argv, commands) -> list:
    """Move shared flags given before the subcommand to after it (default: switch)."""
    if any(x in ("-h", "--help", "--version") for x in argv[:1]):
        return argv
    head, i = [], 0
    while i < len(argv) and argv[i] not in commands:
        head.append(argv[i])
        i += 1
    rest = argv[i:] or ["switch"]
    return rest[:1] + head + rest[1:]


def main(argv=None):
    # Shared flags work before or after the subcommand: `ccx --json update --check`
    # is rewritten to `ccx update --check --json` before parsing.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-C", dest="cwd", default=os.getcwd(), help="project folder (default: current folder)")
    common.add_argument("--no-open", action="store_true", help="import/link only, don't open the desktop app")
    common.add_argument("--json", action="store_true", help="JSON output")
    p = argparse.ArgumentParser(prog="ccx", description="ccx - claudecodex: continue the same task across Claude Code, Codex, Antigravity and ZCode")
    p.add_argument("--version", action="version", version=f"ccx - claudecodex {__version__}")
    sub = p.add_subparsers(dest="cmd")
    _add = sub.add_parser
    sub.add_parser = lambda *args, **kw: _add(*args, parents=[common], **kw)
    sub.add_parser("switch", help="(default) take this folder's most recent session to the other app")
    for dst in ("codex", "claude", "antigravity", "zcode"):
        sp = sub.add_parser(f"to-{dst}", help=f"take a session from another app to {NAME[dst]} "
                                              f"(import and link the first time, then open the linked one)")
        sp.add_argument("session", nargs="?", help="session id or prefix, from any other app (default: newest in this folder)")
        sp.add_argument("--from", dest="src", choices=[t for t in TOOLS if t != dst],
                        help="the app the session is in (default: found by its id)")
    ls = sub.add_parser("ls", help="list every app's sessions and their link status")
    ls.add_argument("-q", "--query", help="search titles in every project")
    ls.add_argument("-n", type=int, default=8)
    sub.add_parser("menu-data", help=argparse.SUPPRESS)
    sub.add_parser("cloud-signin", help="sign in to Claude Code once so its cloud sessions show up (opens Terminal)")
    inf = sub.add_parser("info", help="which app a session belongs to and whether it is linked (for integrations)")
    inf.add_argument("session", help="Claude session, Codex thread, Antigravity or ZCode conversation id")
    ul = sub.add_parser("unlink", help="stop syncing a linked conversation; every conversation is kept")
    ul.add_argument("session", help="Claude session, Codex thread, Antigravity or ZCode conversation id (any side of a link)")
    ul.add_argument("--with", dest="other", choices=TOOLS, help="only its link with this app (default: all its links)")
    tc = sub.add_parser("call", help="run one of ccx's MCP tools from a shell (for skills used without the MCP server)")
    tc.add_argument("host", choices=TOOLS, help="the app the conversation is in")
    tc.add_argument("tool", choices=("continue_here", "list_sessions", "send_current_session", "read_session",
                                         "unlink"))
    tc.add_argument("--session-id")
    tc.add_argument("--query")
    tc.add_argument("--app", choices=TOOLS, help="the other app meant (default: every other app)")
    tc.add_argument("--conversation-id", help="the calling conversation's own id (Antigravity)")
    tc.add_argument("--offset", type=int, default=0)
    sub.add_parser("usage", help="Claude's, Codex's and Antigravity's 5-hour usage (built in, plus CodexBar, Claude Code Usage Monitor or ccusage if installed)")
    es = sub.add_parser("estimate", help=argparse.SUPPRESS)
    es.add_argument("tool", choices=TOOLS)
    es.add_argument("session")
    es.add_argument("dst", nargs="?", choices=TOOLS)
    for dst in ("claude", "codex", "antigravity"):
        nc = sub.add_parser(f"new-{dst}", help=f"open a new {NAME[dst]} conversation that continues a session from another app")
        nc.add_argument("session")
    cf = sub.add_parser("config", help="show or change a setting (language)")
    cf.add_argument("key", nargs="?")
    cf.add_argument("value", nargs="?")
    st = sub.add_parser("setup", help="install or repair: plugins in every app, menu bar icon, `ccx` command")
    st.add_argument("--dev", action="store_true", help="install the plugin from this checkout (development)")
    up = sub.add_parser("update", help="update ccx and its plugin in every app")
    up.add_argument("--quiet", action="store_true")
    up.add_argument("--check", action="store_true", help="only check whether a new release is out")
    rf = sub.add_parser("_refresh", help=argparse.SUPPRESS)
    rf.add_argument("--quiet", action="store_true")
    zr = sub.add_parser("zcode-restart", help="restart ZCode so it lists conversations imported from outside")
    zr.add_argument("--when-idle", action="store_true", help="wait until no ZCode task is running first")
    sub.add_parser("doctor", help="check the installation")
    sub.add_parser("repair", help="repair linked Codex project grouping and history format (never stops Codex)")
    au = sub.add_parser("autostart", help="start the menu bar icon at login")
    au.add_argument("state", choices=["on", "off", "status"])
    un = sub.add_parser("uninstall", help="remove the plugins, menu bar icon and `ccx` command")
    un.add_argument("--purge", action="store_true", help="also delete link records in ~/.ccx")
    a = p.parse_args(_reorder(list(sys.argv[1:] if argv is None else argv), set(sub.choices)))
    cwd = real(a.cwd)

    try:
        if a.cmd in (None, "switch"):
            found = [s for s in (newest(t, cwd) for t in TOOLS) if s]
            if not found:
                sys.exit(f"no Claude, Codex, Antigravity or ZCode session in {cwd}")
            src = max(found, key=lambda s: s.mtime)
            run_transfer(src.tool, src.id, a)
        elif a.cmd in ("to-codex", "to-claude", "to-antigravity", "to-zcode"):
            dst = a.cmd[3:]
            src = pick(dst, cwd, a.session, a.src)
            run_transfer(src.tool, src.id, a, dst)
        elif a.cmd == "ls":
            for tool in sync_apps():
                rows = find_sessions(tool, cwd, a.query, a.n)
                print(f"[{NAME[tool]} sessions → continue in {names(others(tool))}]")
                for r in rows:
                    where = f"  ({r['cwd']})" if r["other_folder"] else ""
                    to = " → " + ", ".join(f"{NAME[t]}{' ↻' if v['status'] == 'updated' else ''}"
                                           for t, v in r.get("links", {}).items()) if r.get("links") else ""
                    print(f"  {r['updated']}  {r['id'][:8]}  {STATUS[r['status']] + to:<16} {r['title']}{where}")
                if not rows:
                    print("  (none)")
        elif a.cmd == "cloud-signin":
            ok = cloud.claude_signin()
            print(json.dumps({"signed_in": ok}) if a.json else
                  L("✓ Signed in: Claude's cloud sessions now show in the ⇄ menu.", "✓ 已登录：Claude 云端会话会显示在 ⇄ 菜单里。")
                  if ok else L("Not signed in.", "未登录。"))
        elif a.cmd == "menu-data":
            d = menu_data()
            d["version"] = __version__
            d["codex_hook_trusted"] = _codex_hooks_trusted()
            d["needs_setup"] = install.needs_setup()
            print(json.dumps(d, ensure_ascii=False))
        elif a.cmd == "info":
            s = pairs.locate(a.session)
            if not s:
                sys.exit(f"no Claude session, Codex thread, Antigravity or ZCode conversation {a.session}")
            st, partner = pairs.status(s)
            lk = pairs.links(s)
            d = {"tool": s.tool, "id": s.id, "title": s.title, "cwd": s.cwd, "status": st,
                 "linked_to": partner, "links": lk, "continue_in": default_target(s.tool, s.id)}
            print(json.dumps(d, ensure_ascii=False) if a.json else
                  f"{NAME[s.tool]} · {s.title} · {STATUS[st]}"
                  + ("".join(f" · linked to {NAME[t]} {v['id']}" for t, v in lk.items()) if len(lk) > 1
                     else f" · linked to {partner}" if partner else ""))
        elif a.cmd == "unlink":
            s = pairs.locate(a.session)
            if not s and cloud.is_codex(a.session) and pairs.find("codex", a.session):
                t = cloud.codex_task(a.session)  # a Codex Cloud task has no local thread
                s = Session("codex", a.session, pairs.find("codex", a.session)["codex"]["cwd"], 0,
                            t["title"] if t else a.session)
            if not s:
                sys.exit(f"no Claude session, Codex thread, Antigravity or ZCode conversation {a.session}")
            gone = pairs.unlink(s.tool, s.id, a.other)
            partners = [pairs.partner_tool(g, s.tool) for g in gone]
            if a.json:
                print(json.dumps({"unlinked": bool(gone), "tool": s.tool, "id": s.id,
                                  "partner": gone[0][partners[0]]["id"] if gone else None,
                                  "partners": {t: g[t]["id"] for t, g in zip(partners, gone)}}))
            else:
                other = names(partners) if gone else names([a.other] if a.other else others(s.tool))
                print(L(f"✓ Unlinked “{s.title}” from {other}. Every conversation is kept; they no longer sync.",
                        f"✓ 已取消“{s.title}”与 {other} 的关联。各边的对话都保留，之后不再同步。") if gone
                      else L(f"“{s.title}” isn't linked; nothing to unlink.", f"“{s.title}”没有关联，无需取消。"))
        elif a.cmd == "call":
            from . import mcp_server
            args = {"cwd": cwd, "session_id": a.session_id, "query": a.query, "offset": a.offset, "app": a.app,
                    "conversation_id": a.conversation_id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID")}
            print(mcp_server.call(a.host, a.tool, {k: v for k, v in args.items() if v is not None}))
        elif a.cmd == "usage":
            u = usage.usage()
            if a.json:
                print(json.dumps(u, ensure_ascii=False))
            elif not u["available"]:
                print("No usage reading yet: Codex isn't installed, Antigravity hasn't been opened and Claude hasn't hit a limit. CodexBar, "
                      "Claude Code Usage Monitor or ccusage, when installed, add more.")
            for tool in usage.APPS:
                w = None if a.json else u.get(tool)
                if not a.json and tool in u.get("unread", []):
                    print(f"{NAME[tool]}: no usage reading right now")
                elif w:
                    pct = "?" if w["used_percentage"] is None else f"{w['used_percentage']:g}%"
                    resets = time.strftime("%H:%M", time.localtime(w["resets_at_epoch"])) if w["resets_at_epoch"] else "?"
                    left = "" if w["used_percentage"] is None else f" ({max(0, 100 - w['used_percentage']):g}% left)"
                    print(f"{NAME[tool]} {'weekly' if w.get('window') == 'weekly' else '5-hour'} window: {pct} used{left}, resets {resets} ({w['level']}, from {w['source']})")
        elif a.cmd == "estimate":
            print(json.dumps(estimate(a.tool, a.session, a.dst)))
        elif a.cmd in ("new-claude", "new-codex", "new-antigravity"):
            app = NAME[a.cmd[4:]]
            new_conversation(a.cmd[4:], a.session)
            print("✓ " + L(f"Opened a new {app} conversation with the prompt filled in. Dismiss this dialog, then send it in {app} to continue.",
                           f"已打开一个新的 {app} 对话，接着干的指令已填入输入框。关闭此提示后，在 {app} 里点击发送即可继续。"))
        elif a.cmd == "config":
            if a.key and a.value is not None:
                v = {"true": True, "on": True, "false": False, "off": False}.get(a.value.lower(), a.value)
                set_setting(a.key, v)
            print(json.dumps({k: setting(k) for k in DEFAULTS} if not a.key else {a.key: setting(a.key)}))
        elif a.cmd == "setup":
            sys.exit(install.setup(dev=a.dev))
        elif a.cmd == "update":
            if a.check:
                c = install.check()
                if a.json:
                    print(json.dumps(c))
                else:
                    print(install.checkout_notice(c["latest"]) if c["available"] and c["checkout"] else
                          f"ccx {c['current']}: " + (f"{c['latest']} is available ({c['url']}). Run `ccx update`."
                                                    if c["available"] else "up to date."))
                sys.exit(0)
            sys.exit(install.update(quiet=a.quiet))
        elif a.cmd == "_refresh":
            sys.exit(install.refresh(quiet=a.quiet))
        elif a.cmd == "zcode-restart":
            ok = zcode.restart_when_idle(cwd) if a.when_idle else zcode.restart(cwd)
            print("✓ ZCode restarted" if ok else "✗ ZCode wasn't restarted")
            sys.exit(0 if ok else 1)
        elif a.cmd == "doctor":
            sys.exit(install.doctor())
        elif a.cmd == "repair":
            for pair in pairs.load():
                if "codex" not in pair:
                    continue
                side = pair["codex"]
                codex.ensure_thread_project(side["id"], side["cwd"])
                status = repairs.prepare(side["id"])
                print(side["id"] + ": " + ("ready" if status == "ready" else
                      "queued: quit Codex when convenient to release this thread; ccx will retry"))
        elif a.cmd == "autostart":
            if a.state == "status":
                on = install.autostart(None)
                print("on" if on else "off")
                sys.exit(0 if on else 1)
            install.autostart(a.state == "on")
            print(f"✓ start at login: {a.state}")
        elif a.cmd == "uninstall":
            sys.exit(install.uninstall(purge=a.purge))
    except RuntimeError as e:
        sys.exit(f"✗ {e}")


if __name__ == "__main__":
    main()
