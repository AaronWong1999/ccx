"""Install, update, check and remove ccx, using the CLIs bundled inside the
Claude, Codex and ZCode desktop apps (no separate CLI installs needed) and
Antigravity's plugin folder."""

from __future__ import annotations

import hashlib
import json
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

from . import __version__, antigravity, claude, cloud, codex, pairs, presence, repairs, zcode
from .common import HOME, STATE_DIR, proxy_env

REPO = "aaronwong1999/ccx"
REPO_URL = f"https://github.com/{REPO}"
INSTALL = f"curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | sh"
SRC = Path(__file__).resolve().parents[4]          # repo root: plugins/ccx/lib/ccx/install.py
PLUGIN_BIN = SRC / "plugins/ccx/bin"
APP = HOME / "Applications/ccx.app"
LINK = HOME / ".local/bin/ccx"
AGENT_LABEL = "io.github.aaronwong1999.ccx"
AGENT = HOME / f"Library/LaunchAgents/{AGENT_LABEL}.plist"
LEGACY = "claudecodex"


# macOS's App Management protection (Privacy & Security > App Management) asks the
# user before an app changes app bundles. ccx hits it when its menu bar app is
# rebuilt in ~/Applications and when ZCode's own CLI installs ccx's plugin, so
# say exactly what to switch on instead of leaving a bare "Operation not permitted".
APP_MANAGEMENT_HINT = (" If macOS blocked ccx (“App 管理” / App Management), open System Settings › Privacy & Security › "
                       "App Management, turn ccx on, then retry. ccx only updates its own menu-bar app in ~/Applications "
                       "and installs its plugin through ZCode's CLI; it never changes other apps.")


def _blocked_by_app_management(text: str) -> bool:
    low = (text or "").lower()
    return any(s in low for s in ("operation not permitted", "permission denied", "not permitted", "app management", "app 管理", "app管理", "已阻止 ccx"))


def run(cmd: List[str], timeout: int = 300) -> Tuple[int, str]:
    # git talks to GitHub: give it the system proxy (the menu bar app has no shell env).
    env = proxy_env() if cmd and cmd[0] == "git" else None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def say(ok: bool, text: str, quiet: bool = False):
    if not quiet or not ok:
        print(("✓ " if ok else "✗ ") + text)


def is_dev_checkout() -> bool:
    return not str(SRC).startswith(str(HOME / "Library/Application Support/ccx"))


def marketplace_source(dev: bool) -> str:
    """Always this local copy: the apps install from disk (no GitHub access of their
    own needed), and `ccx update` refreshes this copy and then both apps."""
    return str(SRC)


def repo_version() -> str:
    """Version of the plugin in this checkout (what the apps should end up with)."""
    try:
        return json.loads((SRC / "plugins/ccx/.claude-plugin/plugin.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return __version__


def _vt(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


# ------------------------------------------------------------------ plugins

def _registered(tool: str) -> str:
    """How the app has the ccx marketplace registered (raw text, '' if not)."""
    try:
        if tool == "claude":
            return json.dumps(json.loads((HOME / ".claude/plugins/known_marketplaces.json").read_text()).get("ccx") or "")
        text = (codex.CODEX_HOME / "config.toml").read_text()
        m = re.search(r"^\[marketplaces\.ccx\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
        return m.group(1) if m else ""
    except (OSError, ValueError, AttributeError):
        return ""


def _add_marketplace(cli: str, tool: str, source: str):
    """Register ccx's marketplace at `source`, replacing a registration elsewhere
    (e.g. GitHub, from older versions)."""
    have = _registered(tool)
    if have and source not in have:
        run([cli, "plugin", "marketplace", "remove", "ccx"])
    run([cli, "plugin", "marketplace", "add", source])

def _claude_installed(cli: str, plugin_id: str = presence.OURS) -> Optional[str]:
    _, out = run([cli, "plugin", "list"])
    m = re.search(re.escape(plugin_id) + r"\s*\n\s*Version:\s*(\S+)", out)
    return m.group(1) if m else None


CLAUDE_APPS = ("/Applications/Claude.app", str(HOME / "Applications/Claude.app"))


def claude_app() -> bool:
    return any(Path(a).exists() for a in CLAUDE_APPS)


def needs_setup() -> List[str]:
    """Apps that are here now but don't have ccx yet (installed after ccx was)."""
    out = []
    if claude.desktop_cli() and not presence.claude_copies():
        out.append("claude")
    try:
        codex.codex_bin()
        if not presence.codex_copies():
            out.append("codex")
    except RuntimeError:
        pass
    if antigravity.installed() and antigravity_plugin_version() != repo_version():
        out.append("antigravity")
    if zcode.installed() and _zcode_stamp() != repo_version() and not zcode.running():
        out.append("zcode")  # (the plugin list is slow to read: a stamp says ccx set it up)
    return out


def setup_claude(source: str, quiet: bool = False) -> bool:
    cli = claude.desktop_cli()
    if not cli:
        say(False, "Claude: the desktop app is installed, but Claude Code isn't downloaded yet. Open Claude and click "
                   "Code once; ccx then finishes setup by itself (or run `ccx setup`)." if claude_app()
            else "Claude: desktop app not installed (https://claude.com/download); skipping", quiet)
        return False
    run([cli, "plugin", "uninstall", f"{LEGACY}@{LEGACY}"])
    run([cli, "plugin", "marketplace", "remove", LEGACY])
    other = next((c for c in presence.claude_copies() if c != presence.OURS), None)
    if other:
        # Installed from a plugin directory: keep that one (it updates from the
        # directory, which tracks our release tags) and never run a second copy.
        if presence.OURS in presence.claude_copies():
            run([cli, "plugin", "uninstall", presence.OURS])
        run([cli, "plugin", "marketplace", "remove", "ccx"])
        say(True, f"Claude: using ccx {_claude_installed(cli, other) or ''} from the plugin directory ({other}); "
                  "no second copy installed", quiet)
        return True
    _add_marketplace(cli, "claude", source)
    run([cli, "plugin", "marketplace", "update", "ccx"])
    run([cli, "plugin", "install", "ccx@ccx"])
    run([cli, "plugin", "update", "ccx@ccx"])
    want = repo_version()
    if _claude_installed(cli) != want:  # `plugin update` only moves forward; force any change
        run([cli, "plugin", "uninstall", "ccx@ccx"])
        run([cli, "plugin", "install", "ccx@ccx"])
    got = _claude_installed(cli)
    ok = got is not None
    say(ok, f"Claude plugin ccx {got} installed (new conversations pick it up)" if ok
        else "Claude plugin install failed: run `ccx doctor`", quiet)
    return ok


def setup_codex(source: str, quiet: bool = False) -> bool:
    try:
        cli = codex.codex_bin()
    except RuntimeError:
        say(False, "Codex: desktop app not installed (https://openai.com/codex); skipping", quiet)
        return False
    run([cli, "plugin", "remove", f"{LEGACY}@{LEGACY}"])
    run([cli, "plugin", "marketplace", "remove", LEGACY])
    other = next((c for c in presence.codex_copies() if c != presence.OURS), None)
    if other:
        if presence.OURS in presence.codex_copies():
            run([cli, "plugin", "remove", presence.OURS])
        run([cli, "plugin", "marketplace", "remove", "ccx"])
        try:
            codex.trust_hooks()
        except Exception:
            pass
        say(True, f"Codex: using ccx from the plugin directory ({other}); no second copy installed", quiet)
        return True
    _add_marketplace(cli, "codex", source)
    run([cli, "plugin", "marketplace", "upgrade", "ccx"])
    code, out = run([cli, "plugin", "add", "ccx@ccx"])
    ok = code == 0
    say(ok, "Codex plugin ccx installed (new threads pick it up)" if ok
        else f"Codex plugin install failed: {out[-300:]} (run `ccx doctor`, then `ccx setup` to retry)", quiet)
    if ok:
        # Installing ccx is the user's consent to its own sync hook; Codex otherwise
        # asks for each third-party hook to be trusted by hand (and again after updates).
        try:
            codex.trust_hooks()
            say(True, "Codex trusts ccx's sync hook", quiet)
        except Exception as e:
            say(False, f"could not trust ccx's hook in Codex: {e} (Codex → Settings → Hooks)", quiet)
    return ok


# -------------------------------------------------------------- Antigravity

def antigravity_plugin_version() -> Optional[str]:
    try:
        return json.loads((antigravity.PLUGIN_DIR / "plugin.json").read_text()).get("version")
    except (OSError, ValueError):
        return None


def setup_antigravity(quiet: bool = False) -> bool:
    """Antigravity loads plugins from a folder: write ours there (skills, the MCP
    server and the sync hook, all pointing at this copy of ccx)."""
    if not antigravity.installed():
        say(False, "Antigravity: desktop app not installed or never opened (https://antigravity.google); skipping", quiet)
        return False
    root, d = SRC / "plugins/ccx", antigravity.PLUGIN_DIR
    try:
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        (d / "plugin.json").write_text(json.dumps({
            "name": "ccx", "version": repo_version(),
            "description": "ccx - claudecodex: sync task context between Claude, Codex and Antigravity.",
            "author": {"name": "Aaron Wong", "url": "https://github.com/aaronwong1999"},
            "homepage": REPO_URL, "repository": REPO_URL}, indent=2))
        (d / "mcp_config.json").write_text(json.dumps({"mcpServers": {"ccx": {
            "command": "/bin/sh", "args": [str(root / "bin/ccx-mcp"), "--host", "antigravity"]}}}, indent=2))
        # Before each model call; ccx itself syncs only on the first call after a new message.
        hook = f"/bin/sh '{root / 'hooks/ccx-hook.sh'}' --antigravity"
        (d / "hooks.json").write_text(json.dumps({"ccx-sync": {"PreInvocation": [
            {"type": "command", "command": hook, "timeout": 30}]}}, indent=2))
        shutil.copytree(root / "skills/antigravity", d / "skills")
    except OSError as e:
        say(False, f"Antigravity plugin install failed: {e}", quiet)
        return False
    say(True, f"Antigravity plugin ccx {repo_version()} installed (new conversations pick it up)", quiet)
    return True


# -------------------------------------------------------------------- ZCode

ZCODE_STAMP = STATE_DIR / "zcode-plugin.version"


def _zcode_stamp() -> str:
    try:
        return ZCODE_STAMP.read_text().strip()
    except OSError:
        return ""


def setup_zcode(source: str, quiet: bool = False) -> bool:
    """ZCode installs Claude Code-style plugins with its own `zcode plugins`
    command; ccx's plugin has a ZCode manifest (.zcode-plugin) that ZCode reads
    first: ZCode's skills, the MCP server as host "zcode", and the shared hook."""
    if not zcode.installed():
        say(False, "ZCode: desktop app not installed or never opened (https://zcode.z.ai); skipping", quiet)
        return False
    if zcode.running():
        # Changing plugins makes a running ZCode restart its built-in tool servers,
        # and those come back as unresponsive "exec" icons in the Dock. The menu bar
        # installs it once ZCode is closed (needs_setup lists it then).
        if _zcode_stamp() == repo_version():
            return True
        say(True, "ZCode plugin: installs the next time ZCode is closed", quiet)
        return True
    code, out = zcode.run_cli(["plugins", "marketplace", "list", "--json"], 60)
    if source not in out:
        if '"ccx"' in out:
            zcode.run_cli(["plugins", "marketplace", "remove", "ccx"], 60)
        # Adding refreshes every marketplace ZCode knows (one is on GitHub): minutes on a slow network.
        zcode.run_cli(["plugins", "marketplace", "add", source], 600)
    else:
        zcode.run_cli(["plugins", "marketplace", "update", "ccx"], 300)
    want = repo_version()
    got = zcode.plugin_version()
    if got != want:
        code, out = zcode.run_cli(["plugins", "update", "ccx@ccx"], 300)
        got = zcode.plugin_version()
    if got != want:
        # `update` only moves forward and never crosses a manifest it has already
        # cached, and a non-interactive shell refuses to uninstall without
        # `--force` (ZCode asks for confirmation itself when it can).
        if got:
            zcode.run_cli(["plugins", "uninstall", "ccx@ccx", "--keep-data", "--force"], 120)
        code, out = zcode.run_cli(["plugins", "install", "ccx@ccx"], 300)
        zcode.run_cli(["plugins", "enable", "ccx@ccx"], 60)
        got = zcode.plugin_version()
    ok = got == want
    if ok:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        ZCODE_STAMP.write_text(want)
    hint = APP_MANAGEMENT_HINT if _blocked_by_app_management(out) else ""
    say(ok, f"ZCode plugin ccx {got} installed (new conversations pick it up)" if ok
        else f"ZCode plugin install failed: {out[-300:]}{hint} (run `ccx doctor`, then `ccx setup` to retry)", quiet)
    return ok


# ------------------------------------------------------------------ menu bar

def _swift_hash() -> str:
    return hashlib.sha256((SRC / "menubar/main.swift").read_bytes() + (SRC / "menubar/build.sh").read_bytes()
                          + str(PLUGIN_BIN).encode() + __version__.encode()).hexdigest()[:16]


def build_menubar(quiet: bool = False, force: bool = False) -> bool:
    stamp = STATE_DIR / "menubar.hash"
    if not force and APP.exists() and stamp.exists() and stamp.read_text() == _swift_hash():
        return True
    if not shutil.which("swiftc"):
        say(False, "no swiftc (run xcode-select --install); skipping the menu bar icon", quiet)
        return False
    code, out = run(["/bin/sh", str(SRC / "menubar/build.sh"), str(APP), str(PLUGIN_BIN / "ccx"), __version__], 600)
    if code:
        hint = APP_MANAGEMENT_HINT if _blocked_by_app_management(out) else ""
        say(False, f"menu bar icon build failed: {out[-300:]}{hint}", quiet)
        return False
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    stamp.write_text(_swift_hash())
    restart_menubar()
    say(True, f"menu bar icon ready ({APP})", quiet)
    return True


def menubar_running() -> bool:
    # -a: also match our own ancestors (this may run as a child of the menu bar app).
    return run(["pgrep", "-a", "-x", "ccx"])[0] == 0


def restart_menubar():
    """Replace the running menu bar app with the freshly built one (even when this
    update was started by that very app, which is our ancestor then)."""
    run(["pkill", "-a", "-x", "ccx"])
    for _ in range(30):
        if not menubar_running():
            break
        time.sleep(0.1)
    run(["open", str(APP)])


def autostart(on: Optional[bool]) -> bool:
    """Start the menu bar app at login (a LaunchAgent). None = just report."""
    if on is None:
        return AGENT.exists()
    if on:
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        with open(AGENT, "wb") as f:
            plistlib.dump({"Label": AGENT_LABEL, "ProgramArguments": ["/usr/bin/open", "-a", str(APP)],
                           "RunAtLoad": True}, f)
    else:
        AGENT.unlink(missing_ok=True)
    return on


# ------------------------------------------------------------------ releases

def latest_release() -> Optional[str]:
    """Newest vX.Y.Z tag on GitHub. The repository is public, so git is told not to
    use any stored credentials."""
    code, out = run(["git", "-c", "credential.helper=", "-c", "core.askPass=", "ls-remote", "--tags", "--refs",
                     f"{REPO_URL}.git", "refs/tags/v*"], 30)
    if code:
        return None
    tags = re.findall(r"refs/tags/v(\d+\.\d+\.\d+)$", out, re.M)
    return max(tags, key=_vt) if tags else None


def latest_local_tag() -> Optional[str]:
    _, out = run(["git", "-C", str(SRC), "tag", "-l", "v*"])
    tags = [t[1:] for t in out.split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    return max(tags, key=_vt) if tags else None


def check() -> dict:
    latest = latest_release()
    return {"current": __version__, "latest": latest,
            "available": bool(latest and _vt(latest) > _vt(__version__)), "url": f"{REPO_URL}/releases",
            # Set when ccx runs from a checkout `ccx update` never moves to a release.
            "checkout": str(SRC) if is_dev_checkout() else None}


def checkout_notice(latest: str) -> str:
    return (f"ccx {latest} is out, but this copy ({__version__}) runs from {SRC}, which ccx never changes. Update that "
            f"folder with git, or switch to the released ccx (your conversations and links are kept): {INSTALL}")


# ------------------------------------------------------------------ commands

def setup(dev: bool = False, quiet: bool = False) -> int:
    if sys.version_info < (3, 9):
        print("✗ ccx needs Python 3.9+")
        return 1
    dev = dev or is_dev_checkout()
    source = marketplace_source(dev)
    if not quiet:
        print(f"ccx - claudecodex {__version__} · plugin source: {source}")
    ok_claude = setup_claude(source, quiet)
    ok_codex = setup_codex(source, quiet)
    ok_agy = setup_antigravity(quiet)
    ok_zc = setup_zcode(source, quiet)
    LINK.parent.mkdir(parents=True, exist_ok=True)
    if LINK.is_symlink() or LINK.exists():
        LINK.unlink()
    LINK.symlink_to(PLUGIN_BIN / "ccx")
    say(True, f"`ccx` command → {LINK}", quiet)
    run(["pkill", "-a", "-x", "ClaudeCodex"])  # the pre-rename menu bar app
    shutil.rmtree(HOME / "Applications/ClaudeCodex.app", ignore_errors=True)
    menu_ok = build_menubar(quiet)
    if menu_ok and not AGENT.exists():
        autostart(True)
    done = [n for n, ok in (("Claude", ok_claude), ("Codex", ok_codex), ("Antigravity", ok_agy), ("ZCode", ok_zc)) if ok]
    if not quiet:
        if not menu_ok:
            print("\nSetup is incomplete: the menu bar app could not be built. Your conversations and links are kept. Retry with `ccx setup` after fixing the error above.")
        elif len(done) >= 2:
            print(f"\nDone. ccx is set up in {' and '.join([', '.join(done[:-1]), done[-1]])}. Start a new conversation "
                  "(or keep using an existing one) and click ⇄ in the menu bar to move a conversation to another app, "
                  f"or say “continue the <name> session from {done[0]}” in any of them.")
        elif done:
            print(f"\nccx is set up in {done[0]}. Install another of the Claude, Codex, Antigravity or ZCode desktop apps too: "
                  "ccx finishes setting it up by itself.")
        else:
            print("\nccx is installed, but no app could be set up yet (see above). `ccx doctor` shows what's missing.")
        print(f"Like it? Star it: {REPO_URL} · follow the author for updates: https://x.com/aaron0x10")
    return 0 if done and menu_ok else 1


def update(quiet: bool = False) -> int:
    """Move to the newest release tag (vX.Y.Z). Commits on main that aren't tagged
    are never installed, so they never reach users or trigger update notices."""
    if (SRC / ".git").exists() and not is_dev_checkout():
        code, out = run(["git", "-C", str(SRC), "fetch", "--quiet", "--force", "--tags", "origin"])
        latest = None if code else latest_local_tag()
        if latest:
            code, out = run(["git", "-C", str(SRC), "checkout", "--quiet", "--force", f"v{latest}"])
        if code or not latest:
            say(False, f"could not download the update: {(out or 'no release found')[-300:]}", quiet)
            return 1
    # Re-run the (possibly new) code to refresh both apps' plugins and the menu bar.
    code, out = run([str(PLUGIN_BIN / "ccx"), "_refresh"] + (["--quiet"] if quiet else []), 900)
    if out:
        print(out)
    if is_dev_checkout() and not code:
        # The refresh reinstalled this same version: never report that as the update.
        c = check()
        if c["available"]:
            say(False, checkout_notice(c["latest"]), quiet)
            return 1
    return code


def refresh(quiet: bool = False) -> int:
    source = marketplace_source(is_dev_checkout())
    claude_ok = setup_claude(source, quiet)
    codex_ok = setup_codex(source, quiet)
    agy_ok = setup_antigravity(quiet) if antigravity.installed() else True
    zc_ok = setup_zcode(source, quiet) if zcode.installed() else True
    menu_ok = build_menubar(quiet)
    # Missing optional apps are fine. Failures for apps actually present are not:
    # keep the retry visible instead of announcing a successful update.
    claude_required = bool(claude.desktop_cli())
    try:
        codex.codex_bin()
        codex_required = True
    except RuntimeError:
        codex_required = False
    ok = (not claude_required or claude_ok) and (not codex_required or codex_ok) and agy_ok and zc_ok and menu_ok
    say(bool(ok), f"ccx is up to date: {__version__}" if ok else
        "Update needs attention: see the failure above. If macOS mentioned App Management (已阻止 ccx), turn ccx on in "
        "System Settings › Privacy & Security › App Management, then run `ccx setup` to retry; your conversations and links are kept.", quiet)
    return 0 if ok else 1


def doctor() -> int:
    rows = [(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]} ({sys.executable})")]
    cli = claude.desktop_cli()
    rows.append((bool(cli), f"Claude Code: {cli}" if cli else "Claude Code: " + (
        "open Claude and click Code once" if claude_app() else "Claude desktop app not installed")))
    if cli:
        copies = presence.claude_copies()
        v = _claude_installed(cli, copies[0]) if copies else None
        rows.append((len(copies) == 1, f"Claude plugin: ccx {v} ({copies[0]})" if len(copies) == 1 else
                     f"Claude plugin: {len(copies)} copies {copies} (run `ccx setup` to keep one)" if copies
                     else "Claude plugin: not installed (run `ccx setup`)"))
    try:
        rows.append((True, f"Codex: {codex.codex_bin()}"))
        trusted = codex.hooks_trusted()
        rows.append((trusted is not None, "Codex plugin: " + ("installed" if trusted is not None else "not installed (run `ccx setup`)")))
        if trusted is not None:
            rows.append((bool(trusted), "Codex sync hook: " + ("trusted" if trusted else "not trusted (run `ccx setup`)")))
    except RuntimeError as e:
        rows.append((False, str(e)))
    if antigravity.installed():
        v = antigravity_plugin_version()
        rows.append((True, "Antigravity: " + ("running" if antigravity.hub() else "not running (ccx starts it in the "
                                                                                  "background when it needs to read a conversation)")))
        rows.append((bool(v), f"Antigravity plugin: ccx {v}" if v else "Antigravity plugin: not installed (run `ccx setup`)"))
    else:
        rows.append((True, "Antigravity: not installed (optional)"))
    if zcode.installed():
        v = zcode.plugin_version()
        rows.append((True, "ZCode: " + ("running" if zcode.running() else "not running")))
        rows.append((bool(v), f"ZCode plugin: ccx {v}" if v else "ZCode plugin: not installed (run `ccx setup`)"))
    else:
        rows.append((True, "ZCode: not installed (optional)"))
    running = menubar_running()
    rows.append((running, "Menu bar icon: " + ("running" if running else "not running (open ~/Applications/ccx.app)")))
    rows.append((True, "App Management: if macOS blocked an update (已阻止 ccx), turn ccx on in System Settings › Privacy & Security › App Management; ccx only updates its own menu-bar app"))
    rows.append((True, "Start at login: " + ("on" if autostart(None) else "off")))
    c = check()
    rows.append((not c["available"], f"Version: {__version__}" + (f" (update available: {c['latest']})" if c["available"] else "")))
    rows.append((True, f"Linked sessions: {len(pairs.load())} · state in {STATE_DIR}"))
    for name, state in cloud.status().items():
        rows.append((True, f"{'Claude Code on the web' if name == 'claude' else 'Codex Cloud'}: {state}"))
    queued = repairs.pending()
    if queued:
        rows.append((False, f"History repair queued for {len(queued)} Codex thread(s): quit Codex when convenient; "
                     "ccx retries after the writer is released."))
    for ok, text in rows:
        say(ok, text)
    return 0 if all(ok for ok, _ in rows[:2]) else 1


def uninstall(purge: bool = False) -> int:
    cli = claude.desktop_cli()
    if cli:
        run([cli, "plugin", "uninstall", "ccx@ccx"])
        run([cli, "plugin", "marketplace", "remove", "ccx"])
    try:
        cb = codex.codex_bin()
        run([cb, "plugin", "remove", "ccx@ccx"])
        run([cb, "plugin", "marketplace", "remove", "ccx"])
    except RuntimeError:
        pass
    shutil.rmtree(antigravity.PLUGIN_DIR, ignore_errors=True)
    if zcode.installed():
        # ZCode refuses to uninstall without confirmation in a non-interactive shell.
        zcode.run_cli(["plugins", "uninstall", "ccx@ccx", "--force"], 120)
        zcode.run_cli(["plugins", "marketplace", "remove", "ccx"], 60)
    ZCODE_STAMP.unlink(missing_ok=True)
    autostart(False)
    run(["pkill", "-a", "-x", "ccx"])
    shutil.rmtree(APP, ignore_errors=True)
    if LINK.is_symlink():
        LINK.unlink()
    if purge:
        shutil.rmtree(STATE_DIR, ignore_errors=True)
    print("✓ Removed the plugins, the menu bar icon and the `ccx` command" +
          (", and the link records." if purge else " (link records kept in ~/.ccx)."))
    return 0
