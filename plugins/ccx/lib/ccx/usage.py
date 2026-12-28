"""How much of the 5-hour window Claude, Codex and Antigravity have left. Nothing to configure.

Built in, from what the apps themselves report on this Mac:
- Codex: its app-server's `account/rateLimits/read` (exact percentages).
- Antigravity: its local service's `RetrieveUserQuotaSummary` (the Gemini
  models' 5-hour and weekly limits), read while Antigravity is open; the last
  reading is kept for when it is closed.
- Claude: the 5-hour and weekly utilization Claude Code itself last fetched from
  Anthropic and keeps in `~/.claude.json` (`cachedUsageUtilization`, for the
  signed-in account; fresh while Claude Code is in use), and the "You've hit your
  … limit · resets …" reply Claude Code writes into the session file.

Usage tools the user already runs fill in the rest, each only when it is found,
and only through its documented output:
- CodexBar: `codexbar usage --provider both --format json` (Claude and Codex).
- abtop: `abtop --json`, its `rate_limits` (Claude, once `abtop --setup` ran, and Codex).
- Claude Code status lines that keep Claude's official limits on disk (Claude):
  claude-hud's `display.externalUsageWritePath` snapshot, the status line input
  Claude Status Bar (claude-code-usage-bar) keeps in
  `~/.cache/claude-statusbar/last_stdin.json`, ccstatusline's usage cache
  (`~/.cache/ccstatusline/usage.json`; written only when it calls the usage API
  itself, i.e. not while Claude Code's own `rate_limits` cover its widgets) and
  CCometixLine's (`~/.claude/ccline/.api_usage_cache.json`). Each only when fresh.
- magpie: `magpie quota claude codex --json` (the account Claude Code is
  signed in to; Codex only when magpie has one Codex account).
- Agent Sessions: the Claude snapshot its menu bar meter saves, in
  `~/Library/Application Support/com.triada.AgentSessions/claude_usage_latest.json`.
- Claude Code Usage Monitor: the state file `claude-monitor --write-state` keeps
  current, or else a `claude-monitor --once --output json` snapshot (Claude).
  Only its readings of Claude's own numbers — the status-line capture
  (`"official"`) and the usage API (`"experimental"`) — are used: its
  `"local_estimate"` percentages come from a guessed token limit, not from
  Anthropic, so they can pass 100% while the real quota is nearly untouched.
- ccusage: `ccusage blocks --json --token-limit max` (Claude; it only knows your
  largest 5-hour block so far, not the real limit, so it never reports "limit").

ccx never estimates usage itself. The menu bar app uses it to suggest moving a task
to another app before one runs out; hooks never look at it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Optional

from . import antigravity, claude, codex
from .common import HOME, STATE_DIR, which

STATE_FILE = Path(os.environ.get("CCX_CLAUDE_MONITOR_STATE", HOME / ".claude-monitor/state/latest.json"))
CACHE = STATE_DIR / "usage-cache.json"
CLAUDE_HUD_CONFIG = claude.CLAUDE_HOME / "plugins/claude-hud/config.json"
CCSTATUSLINE_CACHE = HOME / ".cache/ccstatusline/usage.json"
CLAUDE_STATUSBAR_STDIN = HOME / ".cache/claude-statusbar/last_stdin.json"
CCOMETIXLINE_CACHE = HOME / ".claude/ccline/.api_usage_cache.json"
CLAUDE_CONFIG = (Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else HOME) / ".claude.json"
AGENT_SESSIONS_SNAPSHOT = HOME / "Library/Application Support/com.triada.AgentSessions/claude_usage_latest.json"
NEAR = 90.0               # percent of the 5-hour window: suggest switching
FRESH = 15 * 60           # an older state file means the monitor isn't running
CLAUDE_CACHE_FRESH = 60 * 60  # Claude Code refreshes its own reading while it is in use
CLI_EVERY = 5 * 60        # how often to ask a usage tool's CLI (each takes seconds)
CODEX_EVERY = 2 * 60      # how often to ask Codex's app-server
ANTIGRAVITY_EVERY = 2 * 60  # … and Antigravity's local service
APPS = ("claude", "codex", "antigravity")


def _epoch(value) -> Optional[float]:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _window(pct, resets, source: str, now: float, limit_hit=False, near: Optional[bool] = None,
            weekly=False, week_pct=None, week_resets=None) -> dict:
    """One app's 5-hour window: ok, near (>= NEAR %), limit, or unknown."""
    resets = _epoch(resets)
    week_resets = _epoch(week_resets)
    if resets is not None and resets <= now:
        lvl = "unknown"  # the window it describes is already over
    elif limit_hit or (pct is not None and pct >= 100):
        lvl = "limit"
    elif near or (pct is not None and pct >= NEAR):
        lvl = "near"
    else:
        lvl = "ok" if pct is not None or near is not None else "unknown"
    w = {"level": lvl, "used_percentage": pct, "resets_at_epoch": int(resets) if resets else None, "source": source}
    if isinstance(week_pct, (int, float)):
        w["weekly_used_percentage"] = week_pct
    if week_resets is not None and week_resets > now:
        w["weekly_resets_at_epoch"] = int(week_resets)
    if weekly:
        w["window"] = "weekly"  # the weekly limit, not the 5-hour one, is what ran out
    return w


def _cached(name: str, every: float, now: float, fetch: Callable[[], object]):
    """fetch()'s result, asked at most once per `every` seconds."""
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}
    hit = cache.get(name)
    if isinstance(hit, dict) and 0 <= now - hit.get("taken", 0) < every:
        return hit.get("output")
    out = fetch()
    cache[name] = {"taken": now, "output": out}
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache))
    except OSError:
        pass
    return out


def _cli(name: str, args, now: float):
    """A usage tool's JSON output, at most once per CLI_EVERY. Non-zero exits are
    fine (claude-monitor uses them for near/at the limit) as long as JSON came out."""
    exe = which(name)
    if not exe:
        return None

    def run():
        try:
            return json.loads(subprocess.run([exe, *args], capture_output=True, text=True, timeout=90).stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    return _cached(name, CLI_EVERY, now, run)


# ---------------------------------------------------------------- built in

def codex_app(now: float) -> Dict[str, dict]:
    def read():
        try:
            return codex.rate_limits()
        except Exception:  # Codex not installed, signed out, or an older app-server
            return None
    rl = _cached("codex-app-server", CODEX_EVERY, now, read)
    if not isinstance(rl, dict):
        return {}
    five, week = rl.get("primary") or {}, rl.get("secondary") or {}
    week_pct, week_at = week.get("usedPercent"), week.get("resetsAt")
    if (week_pct or 0) >= 100:  # out for the week: that reset is the one that matters
        return {"codex": _window(100, week_at, "codex", now, weekly=True,
                                 week_pct=week_pct, week_resets=week_at)}
    if five.get("usedPercent") is None:
        return {}
    return {"codex": _window(five["usedPercent"], five.get("resetsAt"), "codex", now,
                             week_pct=week_pct, week_resets=week_at)}


def _last_good(name: str, value):
    """value, remembered; or, when there is none now, the last one remembered."""
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}
    if value:
        cache[name] = value
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(cache))
        except OSError:
            pass
        return value
    return cache.get(name)


def antigravity_app(now: float) -> Dict[str, dict]:
    """The Gemini models' limits (Antigravity's default models). Each group of
    models shares a 5-hour and a weekly limit; a bucket at zero leaves out
    remainingFraction, as protobuf JSON does with zeros."""
    def read():
        try:
            return antigravity.rpc("RetrieveUserQuotaSummary", {}, timeout=10, launch=False).get("response")
        except Exception:  # Antigravity closed, not installed, or signed out
            return None
    q = _last_good("antigravity-quota-last", _cached("antigravity-quota", ANTIGRAVITY_EVERY, now, read))
    buckets = {}
    for g in (q.get("groups") if isinstance(q, dict) else None) or []:
        for b in (g.get("buckets") if isinstance(g, dict) else None) or []:
            if isinstance(b, dict) and b.get("bucketId") in ("gemini-5h", "gemini-weekly"):
                buckets[b["bucketId"]] = b
    used = lambda b: round((1 - float(b.get("remainingFraction") or 0)) * 100, 1)
    week, five = buckets.get("gemini-weekly"), buckets.get("gemini-5h")
    week_pct = used(week) if week else None
    week_at = week.get("resetTime") if week else None
    if week and week_pct >= 100 and (_epoch(week_at) or 0) > now:
        return {"antigravity": _window(100, week_at, "antigravity", now, weekly=True,
                                       week_pct=week_pct, week_resets=week_at)}
    if not five:
        return {}
    return {"antigravity": _window(used(five), five.get("resetTime"), "antigravity", now,
                                   week_pct=week_pct, week_resets=week_at)}


def claude_code(now: float) -> Dict[str, dict]:
    """The utilization Claude Code fetched for its signed-in account (Anthropic's own
    numbers, the ones its /usage shows). Only the account's own, and only fresh."""
    d = _read_json(CLAUDE_CONFIG)
    c = d.get("cachedUsageUtilization") if isinstance(d, dict) else None
    if not isinstance(c, dict) or not isinstance(c.get("fetchedAtMs"), (int, float)):
        return {}
    me = (d.get("oauthAccount") or {}).get("accountUuid")
    if me and c.get("accountUuid") and c["accountUuid"] != me:
        return {}
    age = now - c["fetchedAtMs"] / 1000
    # Claude Code only refreshes this while it is in use. A reading older than an
    # hour is stale, but still the last official one: show it rather than "unknown",
    # and keep asking the other sources for anything newer.
    if age < 0 or age >= 24 * 3600:
        return {}
    u = c.get("utilization") or {}
    five, week = u.get("five_hour") or {}, u.get("seven_day") or {}
    found = _claude_window(five.get("utilization"), five.get("resets_at"), week.get("utilization"),
                           week.get("resets_at"), "claude-code", now)
    if age >= CLAUDE_CACHE_FRESH and "claude" in found:
        found["claude"]["stale"] = True
    return found


RESETS = re.compile(r"resets (.+?)(?: \(([^)]+)\))?\s*$")


def _reset_time(text: str, hit_at: float) -> Optional[float]:
    """When Claude says the limit resets: "resets 10:10am (Asia/Shanghai)" or
    "resets Oct 24 at 9am (…)". Times without a date are the next such time."""
    m = RESETS.search(text.strip())
    if not m:
        return None
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(m.group(2)) if m.group(2) else None
    except Exception:
        tz = None
    when = m.group(1).replace(" at ", " ").replace(",", "").strip().lower()
    base = datetime.fromtimestamp(hit_at, tz)
    for fmt in ("%I:%M%p", "%I%p", "%b %d %I:%M%p", "%b %d %I%p"):
        try:
            t = datetime.strptime(f"{base.year} {when}", "%Y " + fmt)  # a year, so Feb 29 parses
        except ValueError:
            continue
        dated = "%b" in fmt
        cand = base.replace(month=t.month, day=t.day) if dated else base
        cand = cand.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        while cand.timestamp() <= hit_at:
            cand = cand.replace(year=cand.year + 1) if dated else datetime.fromtimestamp(cand.timestamp() + 86400, tz)
        return cand.timestamp()
    return None


def claude_sessions(now: float) -> Dict[str, dict]:
    hit = claude.last_limit_hit()
    if not hit:
        return {}
    at, text = hit
    weekly = "weekly" in text.lower()
    resets = _reset_time(text, at) or (None if weekly else at + 5 * 3600)
    if resets is None and now - at > 5 * 3600:
        return {}  # no reset time we can read: assume a 5-hour window at most
    return {"claude": _window(100, resets, "claude", now, limit_hit=True, weekly=weekly,
                             week_resets=resets if weekly else None)}


# ---------------------------------------------------------------- usage tools

def codexbar(now: float) -> Dict[str, dict]:
    out = _cli("codexbar", ["usage", "--provider", "both", "--format", "json", "--json-only"], now)
    found = {}
    for p in out if isinstance(out, list) else [out] if isinstance(out, dict) else []:
        app = p.get("provider") if isinstance(p, dict) else None
        primary = ((p.get("usage") or {}).get("primary") or {}) if app in ("claude", "codex") else {}
        if primary.get("usedPercent") is not None and primary.get("windowMinutes") in (None, 300):
            found[app] = _window(primary["usedPercent"], primary.get("resetsAt"), "codexbar", now)
    return found


def abtop(now: float) -> Dict[str, dict]:
    out = _cli("abtop", ["--json"], now)
    found = {}
    for r in (out.get("rate_limits") if isinstance(out, dict) else None) or []:
        app = r.get("source") if isinstance(r, dict) else None
        if app not in ("claude", "codex"):
            continue
        week = r.get("seven_day_pct")
        week_at = r.get("seven_day_resets_at") or None
        if week is not None and week >= 100 and r.get("seven_day_window_minutes") in (None, 10080):
            found[app] = _window(100, week_at, "abtop", now, weekly=True, week_pct=week, week_resets=week_at)
        elif r.get("five_hour_pct") is not None and r.get("five_hour_window_minutes") in (None, 300):
            # resets_at 0 means abtop doesn't know it
            found[app] = _window(r["five_hour_pct"], r.get("five_hour_resets_at") or None, "abtop", now,
                                 week_pct=week, week_resets=week_at)
    return found


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _claude_window(five, five_reset, week, week_reset, source: str, now: float,
                   limit_hit=False) -> Dict[str, dict]:
    """Claude's window from a status line's copy of the official limits: the weekly
    one when it is used up, else the 5-hour one."""
    week_ok = isinstance(week, (int, float))
    if week_ok and week >= 100:
        return {"claude": _window(100, week_reset, source, now, weekly=True,
                                  week_pct=week, week_resets=week_reset)}
    if not isinstance(five, (int, float)):
        return {}
    return {"claude": _window(five, five_reset, source, now, limit_hit=limit_hit,
                              week_pct=week if week_ok else None, week_resets=week_reset)}


def claude_hud(now: float) -> Dict[str, dict]:
    """The snapshot claude-hud writes "for other local tools" when
    `display.externalUsageWritePath` is set in its config."""
    cfg = _read_json(CLAUDE_HUD_CONFIG)
    target = ((cfg or {}).get("display") or {}).get("externalUsageWritePath") if isinstance(cfg, dict) else None
    if not isinstance(target, str) or not target.strip():
        return {}
    path = Path(os.path.expandvars(os.path.expanduser(target.strip())))
    snap = _read_json(path) if path.is_absolute() else None
    t = _epoch(snap.get("updated_at")) if isinstance(snap, dict) else None
    if t is None or now - t >= FRESH:
        return {}
    five, week = snap.get("five_hour") or {}, snap.get("seven_day") or {}
    return _claude_window(five.get("used_percentage"), five.get("resets_at"), week.get("used_percentage"),
                          week.get("resets_at"), "claude-hud", now)


def claude_statusbar(now: float) -> Dict[str, dict]:
    """Claude Status Bar saves each status line input Claude Code sends it; its
    `rate_limits` are Claude Code's own numbers."""
    try:
        if now - CLAUDE_STATUSBAR_STDIN.stat().st_mtime >= FRESH:
            return {}
    except OSError:
        return {}
    d = _read_json(CLAUDE_STATUSBAR_STDIN)
    rl = d.get("rate_limits") if isinstance(d, dict) else None
    if not isinstance(rl, dict):
        return {}
    five, week = rl.get("five_hour") or {}, rl.get("seven_day") or {}
    return _claude_window(five.get("used_percentage"), five.get("resets_at"), week.get("used_percentage"),
                          week.get("resets_at"), "claude-statusbar", now)


def ccstatusline(now: float) -> Dict[str, dict]:
    """ccstatusline's cache of Claude's usage, kept while its usage widgets are on."""
    path = CCSTATUSLINE_CACHE
    try:
        if now - path.stat().st_mtime >= FRESH:
            return {}
    except OSError:
        return {}
    d = _read_json(path)
    if not isinstance(d, dict) or d.get("error"):
        return {}
    return _claude_window(d.get("sessionUsage"), d.get("sessionResetAt"), d.get("weeklyUsage"),
                          d.get("weeklyResetAt"), "ccstatusline", now)


def ccometixline(now: float) -> Dict[str, dict]:
    """CCometixLine's usage cache. Its one reset time is the weekly window's, so
    the 5-hour reset stays unknown."""
    d = _read_json(CCOMETIXLINE_CACHE)
    t = _epoch(d.get("cached_at")) if isinstance(d, dict) else None
    if t is None or now - t >= FRESH:
        return {}
    return _claude_window(d.get("five_hour_utilization"), None, d.get("seven_day_utilization"),
                          d.get("resets_at"), "ccometixline", now)


def agent_sessions(now: float) -> Dict[str, dict]:
    """The Claude snapshot the Agent Sessions app keeps for its next start. Its
    ratios run 0...1; reset times are ISO instants, except from its tmux fallback
    (a localized string, so the reset stays unknown)."""
    d = _read_json(AGENT_SESSIONS_SNAPSHOT)
    t = _epoch(d.get("fetchedAt")) if isinstance(d, dict) else None
    if t is None or now - t >= FRESH or d.get("health") == "failed" or d.get("source") == "unavailable":
        return {}
    pct = lambda r: r * 100 if isinstance(r, (int, float)) else None
    return _claude_window(pct(d.get("fiveHourUsedRatio")), d.get("fiveHourResetText"), pct(d.get("weeklyUsedRatio")),
                          d.get("weeklyResetText"), "agent-sessions", now)


def _claude_email() -> Optional[str]:
    """The account Claude Code is signed in to (its config names it; no credential)."""
    d = _read_json(CLAUDE_CONFIG)
    email = ((d.get("oauthAccount") or {}).get("emailAddress")) if isinstance(d, dict) else None
    return email.lower() if isinstance(email, str) and email else None


def magpie(now: float) -> Dict[str, dict]:
    """`magpie quota claude codex --json`: what magpie read of each subscription
    account. magpie can hold several accounts per app; ccx takes the one Claude
    Code is signed in to, and for Codex only a lone account (its own app-server
    comes first anyway)."""
    out = _cli("magpie", ["quota", "claude", "codex", "--json"], now)
    found = {}
    for app in ("claude", "codex"):
        accounts = [q for q in out if isinstance(q, dict) and q.get("provider") == app and q.get("kind") == "subscription"
                    and not q.get("error") and not q.get("from")] if isinstance(out, list) else []
        email = _claude_email() if app == "claude" else None
        mine = [q for q in accounts if email and str(q.get("user") or "").lower() == email]
        q = (mine or (accounts if len(accounts) == 1 else []) or [None])[0]
        read = _epoch((q or {}).get("readAt") or (q or {}).get("asOf"))
        if not q or (read is not None and now - read >= FRESH):
            continue
        spans = {w.get("name"): w for w in q.get("windows") or [] if isinstance(w, dict) and not w.get("unlimited")}
        five, week = spans.get("5 hours") or {}, spans.get("7 days") or {}
        w = _claude_window(five.get("used"), five.get("resetsAt"), week.get("used"), week.get("resetsAt"), "magpie", now)
        if w:
            found[app] = w["claude"]
            if app == "codex":
                found[app]["source"] = "magpie"
    return found


def _monitor_official(window, snap: dict) -> bool:
    """A claude-monitor window that carries Claude's own numbers, not its
    estimate from a guessed token limit. Older snapshots have no confidence."""
    confidence = window.get("confidence") if isinstance(window, dict) else None
    return (confidence or snap.get("confidence")) in ("official", "experimental")


def claude_monitor(now: float) -> Dict[str, dict]:
    try:
        snap = json.loads(STATE_FILE.read_text())
        t = _epoch(snap.get("generated_at"))
        if t is None or now - t >= FRESH:
            snap = None
    except (OSError, ValueError, AttributeError):
        snap = None
    if snap is None:
        snap = _cli("claude-monitor", ["--once", "--output", "json"], now)
    if not isinstance(snap, dict) or snap.get("stale"):
        return {}
    limits = snap.get("limits") or {}
    raw_five, raw_week = limits.get("five_hour") or {}, limits.get("seven_day") or {}
    # A local_estimate (claude-monitor's own token counting against a guessed
    # limit, 19k tokens for an unconfigured "custom" plan) is not Anthropic's
    # quota: it often reads past 100% when the real window is barely used.
    # Using it would announce "used up" and reset times that are simply wrong.
    five = raw_five if _monitor_official(raw_five, snap) else {}
    week = raw_week if _monitor_official(raw_week, snap) else {}
    if not five and not week:
        return {}
    five_pct, week_pct = five.get("used_percentage"), week.get("used_percentage")
    limit_hit = bool(five) and (snap.get("status") or {}).get("label") == "limit_hit" \
        and isinstance(five_pct, (int, float))
    return _claude_window(five_pct, five.get("resets_at_epoch") or five.get("resets_at"),
                          week_pct if isinstance(week_pct, (int, float)) else None,
                          week.get("resets_at_epoch") or week.get("resets_at"),
                          "claude-monitor", now, limit_hit=limit_hit)


def ccusage(now: float) -> Dict[str, dict]:
    out = _cli("ccusage", ["blocks", "--json", "--token-limit", "max", "--offline"], now)
    blocks = out.get("blocks") if isinstance(out, dict) else None
    active = next((b for b in blocks or [] if isinstance(b, dict) and b.get("isActive")), None)
    status = (active or {}).get("tokenLimitStatus") or {}
    if not status.get("status"):
        return {}
    # Projected past your largest 5-hour block so far: a hint, never "used up".
    return {"claude": _window(None, active.get("endTime"), "ccusage", now,
                              near=status["status"] in ("warning", "exceeds"))}


# Most exact first. A stale Claude Code reading is kept only until a fresher
# source reports the same account.
SOURCES = (codex_app, antigravity_app, claude_sessions, claude_code, codexbar, abtop, claude_hud, claude_statusbar, agent_sessions, magpie, ccstatusline, ccometixline,
           claude_monitor, ccusage)


def _newest(app: str) -> Optional[dict]:
    try:
        s = (claude.sessions() if app == "claude" else codex.threads(limit=1) if app == "codex"
             else antigravity.sessions(limit=1))[:1]
    except Exception:  # an app missing or busy: no shortcut, the notification still says enough
        return None
    return {"id": s[0].id, "title": s[0].title, "cwd": s[0].cwd} if s else None


def _room(w: Optional[dict]):
    """How good a place to move to: ok before unknown before near; least used first."""
    lvl = (w or {}).get("level", "unknown")
    pct = (w or {}).get("used_percentage")
    return ({"ok": 0, "unknown": 1, "near": 2}.get(lvl, 3), 100 if pct is None else pct)


def usage(now: Optional[float] = None) -> dict:
    """{"available": False} when nothing reports usage; otherwise each app's window
    from the most exact source that knows it and, when one is close to running out,
    its newest session and the app with the most room left to continue it in."""
    now = time.time() if now is None else now
    found: Dict[str, dict] = {}
    for source in SOURCES:
        if all(found.get(a, {}).get("level", "unknown") != "unknown" and not found.get(a, {}).get("stale")
               for a in APPS):
            break
        for app, w in source(now).items():
            have = found.get(app)
            if have is None or have.get("level", "unknown") == "unknown" or \
                    (have.get("stale") and w.get("level", "unknown") != "unknown"
                     and w.get("used_percentage") is not None):
                found[app] = w
    if not found:
        return {"available": False}
    out = {"available": True, **found}
    # Installed, but nothing reports its usage right now: the menu says "unknown".
    there = {"claude": lambda: claude.CLAUDE_HOME.exists(), "codex": lambda: codex.CODEX_HOME.exists(),
             "antigravity": antigravity.installed}
    out["unread"] = [a for a in APPS if a not in found and there[a]()]
    # The one to act on: a used-up window first, then Claude, Codex, Antigravity.
    for app in sorted((a for a in found if found[a]["level"] in ("near", "limit")),
                      key=lambda a: (found[a]["level"] != "limit", APPS.index(a))):
        targets = sorted((t for t in APPS if t != app and _room(found.get(t))[0] < 3
                          and (t in found or t != "antigravity" or antigravity.installed())),  # no reading: only if it's there
                         key=lambda t: (_room(found.get(t)), APPS.index(t)))
        if found[app]["level"] == "near":  # only near: move only to a side with more room
            targets = [t for t in targets if found.get(t, {}).get("level") != "near"]
        s = _newest(app) if targets else None  # no use moving to a side that's out too
        if s:
            out["switch"] = {"from": app, "to": targets[0], "session": s}
            break
    return out
