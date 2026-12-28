"""Unit tests for ccx. Runs without Claude or Codex installed: Claude sessions
are written to a temp dir and Codex's app-server API is replaced by a fake.

    python3 -m unittest discover -s tests
"""

import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

TMP = tempfile.mkdtemp(prefix="ccx-test-")
os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(TMP, "claude")
os.environ["CCX_HOME"] = os.path.join(TMP, "state")
os.environ["ANTIGRAVITY_HOME"] = os.path.join(TMP, "gemini", "antigravity")  # not installed, unless a test sets it up
os.environ["ZCODE_HOME"] = os.path.join(TMP, "zcode")  # not installed, unless a test sets it up
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/ccx/lib"))

from ccx import antigravity, claude, cloud, codex, hook, mcp_server, pairs, repairs, sync, zcode  # noqa: E402
from ccx.common import TAG, Session  # noqa: E402

REAL_CODEX_MISSING = codex.missing
PROJ_A = os.path.join(TMP, "proj-a")
PROJ_B = os.path.join(TMP, "proj-b")
os.makedirs(PROJ_A)
os.makedirs(PROJ_B)


def claude_file(cwd, sid, records, title=None):
    d = claude.project_dir(cwd)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{sid}.jsonl"
    with open(p, "w") as f:
        for r in records:
            f.write(json.dumps({"cwd": cwd, "sessionId": sid, **r}, ensure_ascii=False) + "\n")
        if title:
            f.write(json.dumps({"type": "custom-title", "customTitle": title}) + "\n")
    return p


def user(text, **kw):
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


def assistant(*blocks, **kw):
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}, **kw}


def text(t):
    return {"type": "text", "text": t}


class FakeCodex:
    """Stands in for Codex's app-server: threads with items, and a growing rollout size."""

    def __init__(self):
        self.threads = {}

    def add(self, tid, cwd, title, items):
        self.threads[tid] = {"cwd": cwd, "title": title, "items": list(items)}

    def append(self, tid, *items):
        self.threads[tid]["items"] += items

    def find(self, tid):
        t = self.threads.get(tid)
        return Session("codex", tid, t["cwd"], 1000.0 + len(t["items"]), t["title"], Path(f"/fake/{tid}")) if t else None

    def items(self, tid):
        return list(self.threads[tid]["items"])

    def size_of(self, s):
        return len(self.threads[s.id]["items"]) * 100 if s and s.id in self.threads else -1

    def list(self, cwd=None, query=None, limit=60):
        out = [self.find(t) for t in self.threads
               if (not cwd or self.threads[t]["cwd"] == cwd) and (not query or query in self.threads[t]["title"])]
        return out[:limit]

    def patch(self, test):
        for name, fn in (("find", self.find), ("missing", lambda tid: tid not in self.threads),
                         ("items", self.items), ("size_of", self.size_of),
                         ("threads", self.list), ("import_history", lambda: {}), ("hooks_trusted", lambda: None)):
            p = mock.patch.object(codex, name, fn)
            p.start()
            test.addCleanup(p.stop)
        p = mock.patch.object(codex, "ensure_thread_project", return_value="project-test")
        p.start()
        test.addCleanup(p.stop)
        p = mock.patch.object(codex, "register_desktop_workspace", return_value=False)
        p.start()
        test.addCleanup(p.stop)
        p = mock.patch.object(repairs, "prepare", return_value="ready")
        p.start()
        test.addCleanup(p.stop)


def umsg(t):
    return {"type": "userMessage", "content": [{"type": "text", "text": t}]}


def amsg(t):
    return {"type": "agentMessage", "text": t}


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(zcode, "app_path", lambda: None)
        p.start()
        self.addCleanup(p.stop)
        pairs.PAIRS.unlink(missing_ok=True)
        self.cx = FakeCodex()
        self.cx.patch(self)


class ClaudeUnits(Base):
    def test_filters_injected_marker_and_own_tools(self):
        p = claude_file(PROJ_A, "c-units", [
            user("把登录页做完"),
            user("<system-reminder>ignore me</system-reminder>"),
            user("synthetic", ccxImported=True),
            user("meta", isMeta=True),
            assistant(text("好的，我先看代码"), {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"cmd": "ls"}}),
            user([{"type": "tool_result", "tool_use_id": "t1", "content": "a.py"}]),
            assistant({"type": "tool_use", "id": "t2", "name": "mcp__plugin_ccx_ccx__continue_here", "input": {}}),
            user([{"type": "tool_result", "tool_use_id": "t2", "content": f"<{TAG}>stuff</{TAG}>"}]),
            assistant(text(f"<{TAG}>echo</{TAG}>")),
        ])
        us = claude.units(p)
        self.assertEqual(len(us), 9)  # cursor counts every user/assistant record
        live = [u for u in us if u]
        self.assertEqual(live[0], ("user", "把登录页做完"))
        self.assertIn("好的，我先看代码", live[1][1])
        self.assertIn("[tool Bash]", live[1][1])
        self.assertIn("[result] a.py", live[2][1])
        self.assertEqual(len(live), 3)

    def test_keeps_text_after_prepended_reminder(self):
        p = claude_file(PROJ_A, "c-reminder", [
            user("<system-reminder>\nThis conversation is now continuing…\n</system-reminder>\n\n暗号是什么？"),
            user([text("<system-reminder>only a reminder</system-reminder>"), text("第二句")]),
            user('<system-reminder>x</system-reminder>\n<cross-session-message from="s1">\n转发来的话\n</cross-session-message>'),
        ])
        self.assertEqual([u for u in claude.units(p) if u],
                         [("user", "暗号是什么？"), ("user", "第二句"), ("user", "转发来的话")])

    def test_project_is_the_folder_it_is_filed_under(self):
        # Started in a scratch folder, moved to PROJ_A, shell wandered into sub-folders.
        d = claude.project_dir(PROJ_A)
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "c-moved.jsonl", "w") as f:
            for c in ("/tmp/scratch-123", PROJ_A, os.path.join(PROJ_A, "lib"), "/tmp/scratch-123", os.path.join(PROJ_A, "menubar")):
                f.write(json.dumps({"type": "user", "cwd": c, "message": {"role": "user", "content": "hi"}}) + "\n")
        self.assertEqual(claude.find("c-moved").cwd, PROJ_A)
        self.assertIn("c-moved", [x.id for x in claude.sessions(PROJ_A)])

    def test_normalized_copy_for_codex_import(self):
        p = claude_file("/tmp/scratch-xyz", "c-scratch", [user("从临时目录开始"), assistant(text("好"))])
        cp = claude.copy_with_new_id(p, PROJ_A)
        try:
            recs = [json.loads(l) for l in cp.read_text().splitlines()]
            self.assertTrue(all(r["cwd"] == PROJ_A for r in recs if "cwd" in r))
            self.assertEqual(cp.parent, claude.project_dir(PROJ_A))
            self.assertNotEqual(recs[0]["sessionId"], "c-scratch")
        finally:
            cp.unlink()

    def test_pasted_content_and_slash_command_args_are_kept(self):
        from ccx.common import user_text
        self.assertIn("做一套交易界面", user_text('\n\n<pasted_content id="0320">\n在仓库里做一套交易界面\n</pasted_content id="0320">'))
        self.assertEqual(user_text("<command-name>/goal</command-name>\n<command-message>goal</command-message>\n"
                                   "<command-args>修好 to codex</command-args>"), "/goal 修好 to codex")
        self.assertNotIn("pasted_content", user_text('<pasted_content id="a1">x</pasted_content id="a1">'))
        self.assertEqual(user_text("<environment_context><cwd>/x</cwd></environment_context>"), "")
        self.assertEqual(user_text("<local-command-stdout>Goal set</local-command-stdout>"), "")

    def test_find_across_projects_and_title_search(self):
        claude_file(PROJ_B, "c-elsewhere-1234", [user("微信支付接入")], title="微信支付接入需求确认")
        s = claude.find("c-elsewhere")
        self.assertEqual(s.cwd, PROJ_B)
        self.assertEqual([x.id for x in claude.sessions(query="支付 需求")], ["c-elsewhere-1234"])
        self.assertTrue(claude.matches("「微信支付」", "微信支付接入需求确认"))
        self.assertFalse(claude.matches("支付宝", "微信支付接入需求确认"))


class CodexUnits(Base):
    def test_render_and_filter(self):
        us = codex.units([
            umsg("记住暗号 蓝鲸-42"),
            umsg("<environment_context>x</environment_context>"),
            {"type": "reasoning"},
            {"type": "hookPrompt", "text": "injected"},
            amsg("已记住"),
            {"type": "commandExecution", "command": "ls", "aggregatedOutput": "a.py\n"},
            {"type": "mcpToolCall", "server": "ccx", "tool": "continue_here", "arguments": {}, "result": {}},
            {"type": "mcpToolCall", "server": "github", "tool": "search", "arguments": {"q": 1}, "result": {"content": [text("ok")]}},
            {"type": "fileChange", "changes": [{"path": "src/a.py"}]},
        ])
        live = [u for u in us if u]
        self.assertEqual(live[0], ("user", "记住暗号 蓝鲸-42"))
        self.assertEqual(live[1], ("assistant", "已记住"))
        self.assertIn("[ran] ls", live[2][1])
        self.assertIn("github.search", live[3][1])
        self.assertIn("src/a.py", live[4][1])
        self.assertEqual(len(live), 5)
        self.assertEqual(len(us), 9)

    def test_turns_for_claude_alternate(self):
        turns = codex.turns_for_claude([amsg("orphan"), umsg("q1"), amsg("a1"), amsg("a2"), umsg("q2")])
        self.assertEqual([r for r, _ in turns], ["user", "assistant", "user"])
        self.assertIn("a2", turns[1][1])


class PairsSync(Base):
    def make_pair(self):
        claude_file(PROJ_A, "c-pair", [user("开始任务"), assistant(text("收到"))], title="任务 A")
        self.cx.add("x-pair", PROJ_A, "任务 A", [umsg("开始任务"), amsg("收到")])
        pairs.link(pairs.side("claude", "c-pair"), pairs.side("codex", "x-pair"))

    def test_codex_progress_reaches_claude_once(self):
        self.make_pair()
        self.assertIsNone(pairs.pull("claude", "c-pair"))  # nothing new yet
        self.cx.append("x-pair", umsg("记住暗号 蓝鲸-42"), amsg("已记住"))
        res = pairs.pull("claude", "c-pair")
        self.assertEqual(res["count"], 2)
        self.assertIn("蓝鲸-42", res["context"])
        self.assertTrue(res["context"].startswith(f"<{TAG}"))
        self.assertIsNone(pairs.pull("claude", "c-pair"))  # delivered exactly once

    def test_failed_context_generation_does_not_consume_progress(self):
        for target, sid in (("claude", "c-pair"), ("codex", "x-pair")):
            for step in ("render", "wrap"):
                with self.subTest(target=target, step=step):
                    self.make_pair()
                    if target == "claude":
                        self.cx.append("x-pair", amsg("must survive failed handoff"))
                    else:
                        with claude.find("c-pair").path.open("a") as f:
                            f.write(json.dumps(assistant(text("must survive failed handoff"))) + "\n")
                    before = pairs.load()
                    with mock.patch.object(pairs, step, side_effect=RuntimeError("context generation failed")):
                        with self.assertRaisesRegex(RuntimeError, "context generation failed"):
                            pairs.pull(target, sid)
                    self.assertEqual(pairs.load(), before)
                    self.assertIn("must survive failed handoff", pairs.pull(target, sid)["context"])
                    self.assertIsNone(pairs.pull(target, sid))

    def test_failed_initial_context_does_not_replace_existing_pair(self):
        self.make_pair()
        self.cx.add("x-new", PROJ_A, "New source", [umsg("new task"), amsg("new progress")])
        before = pairs.load()
        with mock.patch.object(pairs, "wrap", side_effect=RuntimeError("context generation failed")):
            with self.assertRaisesRegex(RuntimeError, "context generation failed"):
                pairs.continue_from("claude", "c-pair", PROJ_A, "x-new")
        self.assertEqual(pairs.load(), before)
        result = pairs.continue_from("claude", "c-pair", PROJ_A, "x-new")
        self.assertIn("new progress", result["context"])
        self.assertEqual(pairs.find("claude", "c-pair")["codex"]["id"], "x-new")

    def test_progress_is_not_lost_when_rollout_size_is_unchanged_or_missing(self):
        self.make_pair()
        with mock.patch.object(codex, "size_of", return_value=-1):
            self.cx.append("x-pair", umsg("new DB item"), amsg("saved"))
            result = pairs.pull("claude", "c-pair")
            self.assertIn("new DB item", result["context"])
            self.cx.append("x-pair", amsg("another DB item"))
            self.assertEqual(pairs.status(self.cx.find("x-pair"))[0], "updated")
            self.assertIn("another DB item", pairs.pull("claude", "c-pair")["context"])

    def test_history_pages_do_not_consume_progress(self):
        from ccx import history
        self.make_pair()
        before = pairs.load()
        self.cx.append("x-pair", umsg("latest"))
        one = history.read_page("codex", "x-pair", limit=10)
        two = history.read_page("codex", "x-pair", offset=one["next_offset"], limit=12000)
        self.assertIn("latest", one["text"] + two["text"])
        self.assertEqual(pairs.load(), before)
        self.assertIn("latest", pairs.pull("claude", "c-pair")["context"])

    def test_claude_progress_reaches_codex_and_no_echo(self):
        self.make_pair()
        p = claude.find("c-pair").path
        with open(p, "a") as f:
            # what the hook injection looks like in a Claude transcript: an attachment, not a turn
            f.write(json.dumps({"type": "attachment", "attachment": {"type": "hook_additional_context",
                                                                      "content": [f"<{TAG}>x</{TAG}>"]}}) + "\n")
            f.write(json.dumps(user("Codex 那边的暗号是什么")) + "\n")
            f.write(json.dumps(assistant(text("蓝鲸-42"))) + "\n")
        res = pairs.pull("codex", "x-pair")
        self.assertEqual(res["count"], 2)
        self.assertIn("暗号是什么", res["context"])
        # the Codex side receives it as a hookPrompt item, which must not bounce back
        self.cx.append("x-pair", {"type": "hookPrompt", "text": res["context"]})
        self.assertIsNone(pairs.pull("claude", "c-pair"))

    def test_status(self):
        self.make_pair()
        self.assertEqual(pairs.status(claude.find("c-pair"))[0], "linked")
        self.cx.append("x-pair", amsg("新进展"))
        self.assertEqual(pairs.status(self.cx.find("x-pair"))[0], "updated")
        pairs.pull("claude", "c-pair")
        self.assertEqual(pairs.status(self.cx.find("x-pair"))[0], "linked")

    def test_continue_from_other_folder_warns(self):
        claude_file(PROJ_A, "c-here", [user("新对话")])
        self.cx.add("x-there", PROJ_B, "B 项目的任务", [umsg("在 B 里做事"), amsg("做完了一半")])
        res = pairs.continue_from("claude", "c-here", PROJ_A, "x-there")
        self.assertIn("whole conversation", res["context"])
        self.assertIn("做完了一半", res["context"])
        self.assertIn("different folder", res["context"])
        self.assertIn(PROJ_B, res["context"])
        pair = pairs.find("claude", "c-here")
        self.assertEqual(pair["codex"]["id"], "x-there")
        self.assertIsNone(pairs.pull("claude", "c-here"))

    def test_continue_from_a_claude_copy_of_a_codex_thread(self):
        # A Claude session ccx wrote from Codex, with no Claude turns since.
        claude_file(PROJ_A, "c-copy", [user("从 Codex 导入的问题", ccxImported=True),
                                       assistant(text("从 Codex 导入的回答"), ccxImported=True)], title="copy")
        self.cx.add("x-fresh", PROJ_A, "fresh", [umsg("hi")])
        res = pairs.continue_from("codex", "x-fresh", PROJ_A, "c-copy")
        self.assertIn("从 Codex 导入的回答", res["context"])
        self.assertIsNone(pairs.pull("codex", "x-fresh"))  # and nothing bounces back later

    def test_relink_replaces_old_pair(self):
        self.make_pair()
        self.cx.add("x-new", PROJ_A, "新线程", [umsg("hi")])
        pairs.continue_from("codex", "x-new", PROJ_A, "c-pair")
        self.assertEqual(pairs.find("claude", "c-pair")["codex"]["id"], "x-new")
        self.assertIsNone(pairs.find("codex", "x-pair"))

    def test_task_list_survives_budget_and_interruption_is_flagged(self):
        p = claude_file(PROJ_A, "c-plan", [
            user("重构登录模块"),
            assistant({"type": "tool_use", "id": "p1", "name": "TodoWrite", "input": {"todos": [
                {"content": "拆分 auth.py", "status": "completed"},
                {"content": "补测试", "status": "in_progress"},
                {"content": "更新文档", "status": "pending"}]}}),
        ] + [assistant(text(f"第 {i} 步" * 40)) for i in range(30)] + [
            assistant({"type": "tool_use", "id": "b1", "name": "Bash", "input": {"command": "pytest tests/test_auth.py"}}),
        ])
        out = pairs.render([u for u in claude.units(p) if u], "claude", budget=2000)
        self.assertIn("Latest task list", out)
        self.assertIn("[~] 补测试", out)
        self.assertIn("[ ] 更新文档", out)
        self.assertIn("stopped in the middle of a step", out)
        self.assertIn("pytest tests/test_auth.py", out)

    def test_codex_plan_kept(self):
        us = codex.units([umsg("做个页面"), {"type": "plan", "text": "1. 布局 ✓\n2. 样式"}, amsg("开始写样式")])
        out = pairs.render([u for u in us if u], "codex", budget=10_000)
        self.assertIn("2. 样式", out)
        self.assertNotIn("stopped in the middle", out)

    def test_quota_message_keeps_failed_tests_marked_as_unfinished(self):
        for message in ("You've hit your session limit · resets 10:10am (Asia/Shanghai)",
                        "You've hit your limit · Please try again later.", "已达到会话限额"):
            with self.subTest(message=message):
                out = pairs.render([
                    ("assistant", "Writing tests for the fix"),
                    ("assistant", "[result] Failed Tests 2: expected undefined to be 25"),
                    ("assistant", message),
                ], "claude", budget=2000)
                self.assertIn("Failed Tests 2", out)
                self.assertIn("stopped in the middle", out)
                self.assertIn("unfinished step", out)

    def test_slow_git_never_blocks(self):
        from ccx import common
        def slow(*a, **k):
            raise common.subprocess.TimeoutExpired(cmd="git", timeout=4)
        with mock.patch.object(common.subprocess, "run", side_effect=slow):
            self.assertIn("took too long", common.git_snapshot(PROJ_A))
            self.assertEqual(common.git_branch(PROJ_A), "HEAD")

    def test_render_budget_keeps_newest(self):
        items = [("user", f"问题{i}") for i in range(50)] + [("assistant", "最后的回答")]
        out = pairs.render(items, "codex", budget=60)
        self.assertIn("最后的回答", out)
        self.assertIn("omitted", out)


class Interfaces(Base):
    def test_cli_flags_before_or_after_subcommand(self):
        from ccx import cli, install
        fake = {"current": "0.0.1", "latest": "0.0.2", "available": True, "url": "u"}
        for argv in (["update", "--check", "--json"], ["--json", "update", "--check"]):
            out = io.StringIO()
            with mock.patch.object(install, "check", lambda: fake), redirect_stdout(out), self.assertRaises(SystemExit) as e:
                cli.main(argv)
            self.assertEqual(e.exception.code, 0)
            self.assertEqual(json.loads(out.getvalue())["latest"], "0.0.2")

    def test_cli_call_runs_an_mcp_tool(self):
        from ccx import cli
        claude_file(PROJ_A, "c-call", [user("做个页面")], title="call me")
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["call", "codex", "list_sessions", "-C", PROJ_A])
        self.assertIn("“call me”", out.getvalue())
        self.assertIn("id=c-call", out.getvalue())

    def test_cli_info_names_the_app_and_link(self):
        from ccx import cli
        claude_file(PROJ_A, "c-info", [user("hi")], title="info task")
        self.cx.add("x-info", PROJ_A, "info task", [umsg("hi")])
        for sid, tool, status in (("c-info", "claude", "new"), ("x-info", "codex", "new")):
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(["info", sid, "--json"])
            d = json.loads(out.getvalue())
            self.assertEqual((d["tool"], d["status"], d["continue_in"]), (tool, status, {"claude": "codex", "codex": "claude"}[tool]))
        pairs.link(pairs.side("claude", "c-info"), pairs.side("codex", "x-info"))
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["info", "c-info", "--json"])
        self.assertEqual(json.loads(out.getvalue())["linked_to"], "x-info")
        with self.assertRaises(SystemExit):
            cli.main(["info", "nope", "--json"])

    def test_codex_directory_package_matches_the_release(self):
        root = Path(__file__).resolve().parents[1]
        pkg = json.loads((root / "packaging/codex-directory/.codex-plugin/plugin.json").read_text())
        from ccx import __version__
        self.assertEqual(pkg["version"], __version__)
        self.assertTrue(pkg["requires_local_executor"])
        self.assertNotIn("mcpServers", pkg)  # skills only: the directory takes no hooks or local MCP
        self.assertLessEqual(len(pkg["interface"]["shortDescription"]), 30)
        for k in ("logo", "composerIcon"):
            self.assertTrue((root / "packaging/codex-directory" / pkg["interface"][k]).is_file())
        self.assertEqual(sorted(p.name for p in (root / "packaging/codex-directory/skills").iterdir()),
                         ["from-antigravity", "from-claude", "from-zcode", "to-antigravity", "to-claude", "to-zcode"])

    def test_every_plugin_manifest_matches_the_release(self):
        # ZCode reads .zcode-plugin/plugin.json: left behind, its plugin stays on
        # the old version and `plugins update` reports it as already up to date.
        root = Path(__file__).resolve().parents[1]
        from ccx import __version__
        for rel in ("plugins/ccx/.claude-plugin/plugin.json", "plugins/ccx/.codex-plugin/plugin.json",
                    "plugins/ccx/.zcode-plugin/plugin.json", "packaging/codex-directory/.codex-plugin/plugin.json"):
            with self.subTest(manifest=rel):
                self.assertEqual(json.loads((root / rel).read_text())["version"], __version__)

    def test_hook_injects_only_for_paired_sessions(self):
        claude_file(PROJ_A, "c-hook", [user("hi")], title="hook")
        self.cx.add("x-hook", PROJ_A, "hook", [umsg("hi")])
        pairs.link(pairs.side("claude", "c-hook"), pairs.side("codex", "x-hook"))
        self.cx.append("x-hook", amsg("Codex 做了新东西"))
        for sid, expect in (("c-hook", True), ("someone-else", False)):
            out = io.StringIO()
            with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"session_id": sid}))), \
                    redirect_stdout(out), self.assertRaises(SystemExit):
                hook.main()
            if expect:
                ctx = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
                self.assertIn("Codex 做了新东西", ctx)
            else:
                self.assertEqual(out.getvalue(), "")

    def _hook(self, sid, prompt="hi"):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"session_id": sid, "prompt": prompt}))), \
                redirect_stdout(out), self.assertRaises(SystemExit):
            hook.main()
        return json.loads(out.getvalue()) if out.getvalue().strip() else None

    def _big_idle_pair(self, sid, tokens, hours_idle):
        from datetime import datetime, timezone
        ts = datetime.fromtimestamp(time.time() - hours_idle * 3600, timezone.utc).isoformat().replace("+00:00", "Z")
        claude_file(PROJ_A, sid, [user("长任务", timestamp=ts),
                                  assistant(text("ok"), timestamp=ts, **{"message": {"role": "assistant", "content": [text("ok")],
                                            "usage": {"input_tokens": 2, "cache_creation_input_tokens": 0,
                                                      "cache_read_input_tokens": tokens}}})], title="长任务")
        self.cx.add("x-" + sid, PROJ_A, "长任务", [umsg("长任务")])
        pairs.link(pairs.side("claude", sid), pairs.side("codex", "x-" + sid))

    def test_unlink_stops_sync_keeps_both_and_relinks_fresh(self):
        from ccx import cli
        claude_file(PROJ_A, "c-unpair", [user("hi")], title="unlink me")
        self.cx.add("x-unpair", PROJ_A, "unlink me", [umsg("hi")])
        pairs.link(pairs.side("claude", "c-unpair"), pairs.side("codex", "x-unpair"))
        claude_file(PROJ_A, "c-keeppair", [user("hi")], title="keep")
        self.cx.add("x-keeppair", PROJ_A, "keep", [umsg("hi")])
        pairs.link(pairs.side("claude", "c-keeppair"), pairs.side("codex", "x-keeppair"))
        self.cx.append("x-unpair", amsg("Codex 的新进展"))
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["unlink", "x-unpair", "--json"])  # either side of the pair works
        self.assertEqual(json.loads(out.getvalue()), {"unlinked": True, "tool": "codex", "id": "x-unpair", "partner": "c-unpair",
                                                      "partners": {"claude": "c-unpair"}})
        self.assertIsNone(pairs.find("claude", "c-unpair"))
        self.assertIsNotNone(pairs.find("claude", "c-keeppair"))  # other pairs untouched
        self.assertIsNone(self._hook("c-unpair"))  # nothing injected any more, either way
        self.assertIsNotNone(claude.find("c-unpair"))
        self.assertIsNotNone(codex.find("x-unpair"))
        self.assertEqual(pairs.status(claude.find("c-unpair")), ("new", None))
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["unlink", "c-unpair"])
        self.assertIn("nothing to unlink", out.getvalue())
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "c-keeppair"}):
            self.assertIn("Unlinked from Codex", mcp_server.call("claude", "unlink", {"cwd": PROJ_A}))
            self.assertIn("isn't linked", mcp_server.call("claude", "unlink", {"cwd": PROJ_A}))
        with mock.patch.object(sync, "_import_to_codex", lambda s: "x-unpair"):
            again = sync.transfer("claude", "c-unpair", open_app=False)
        self.assertEqual(again["action"], "created")  # a fresh link
        self.assertEqual(pairs.find("codex", "x-unpair")["claude"]["id"], "c-unpair")

    def test_hook_never_blocks_a_long_idle_conversation(self):
        self._big_idle_pair("c-big", 800_000, 3)
        self.assertNotEqual((self._hook("c-big", "接着干") or {}).get("decision"), "block")

    def test_hook_shows_a_visible_notice_and_skips_unchanged_threads(self):
        claude_file(PROJ_A, "c-note", [user("hi")], title="note")
        self.cx.add("x-note", PROJ_A, "note", [umsg("hi")])
        pairs.link(pairs.side("claude", "c-note"), pairs.side("codex", "x-note"))
        self.cx.append("x-note", amsg("新进展"))
        out = self._hook("c-note")
        self.assertIn("1", out["systemMessage"])
        with mock.patch.object(codex, "items", side_effect=AssertionError("full read on an unchanged thread")):
            self.assertIsNone(pairs.pull("claude", "c-note"))

    def test_mcp_continue_here_search_then_link(self):
        claude_file(PROJ_A, "c-mcp", [user("新对话")])
        self.cx.add("x-login", PROJ_B, "百度登录页面", [umsg("打开百度登录页"), amsg("找到了")])
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "c-mcp"}):
            listing = mcp_server.call("claude", "continue_here", {"cwd": PROJ_A, "query": "登录"})
            self.assertIn("百度登录页面", listing)
            self.assertIn("x-login", listing)
            self.assertIn("differs from yours", listing)
            done = mcp_server.call("claude", "continue_here", {"cwd": PROJ_A, "session_id": "x-login"})
            self.assertIn("找到了", done)
            again = mcp_server.call("claude", "continue_here", {"cwd": PROJ_A})
            self.assertIn("Nothing new", again)

    def test_mcp_protocol(self):
        tools = {t["name"] for t in mcp_server.tools("codex")}
        self.assertEqual(tools, {"continue_here", "list_sessions", "send_current_session", "read_session", "unlink"})

    def test_transfer_creates_pair_then_reopens(self):
        claude_file(PROJ_A, "c-xfer", [user("做个页面"), assistant(text("好"))], title="做个页面")
        self.cx.add("x-imported", PROJ_A, "做个页面", [umsg("做个页面"), amsg("好")])
        with mock.patch.object(sync, "_import_to_codex", lambda s: "x-imported"):
            first = sync.transfer("claude", "c-xfer", open_app=False)
            second = sync.transfer("claude", "c-xfer", open_app=False)
        self.assertEqual(first["action"], "created")
        self.assertEqual(second["action"], "in_sync")  # nothing new: nothing re-sent
        self.assertEqual(second["pending"], 0)
        self.assertEqual(second["target"]["id"], "x-imported")
        self.assertEqual(second["target"]["project_id"], "project-test")

    def test_relinking_reports_pending_updates_once(self):
        c = claude_file(PROJ_A, "c-more", [user("做个页面"), assistant(text("好"))], title="做个页面")
        self.cx.add("x-more", PROJ_A, "做个页面", [umsg("做个页面")])
        with mock.patch.object(sync, "_import_to_codex", lambda s: "x-more"):
            sync.transfer("claude", "c-more", open_app=False)
            with open(c, "a") as f:
                f.write(json.dumps(user("加个按钮")) + "\n" + json.dumps(assistant(text("按钮加好了"))) + "\n")
            again = sync.transfer("claude", "c-more", open_app=False)
            self.assertEqual((again["action"], again["pending"]), ("linked", 2))
            self.assertGreater(again["pending_tokens"], 0)
            self.assertEqual(sync.estimate("claude", "c-more")["pending"], 2)
            pairs.pull("codex", "x-more")  # the next Codex prompt delivers them
            self.assertEqual(sync.transfer("claude", "c-more", open_app=False)["action"], "in_sync")

    def test_estimate_full_vs_condensed(self):
        claude_file(PROJ_A, "c-big", [x for i in range(300) for x in
                                      (user(f"step {i} " + "detail " * 200), assistant(text("done " * 300)))])
        e = sync.estimate("claude", "c-big")
        self.assertGreater(e["full"], e["condensed"] * 3)

    def test_pasted_images_point_at_the_apps_own_cache(self):
        c = claude_file(PROJ_A, "c-img", [user([{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "eA=="}},
                                                {"type": "text", "text": "look at this"}], imagePasteIds=[3])])
        cache = Path(TMP) / "claude-tmp" / f"claude-{os.getuid()}" / c.parent.name / "c-img" / "images"
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_TMPDIR": str(Path(TMP) / "claude-tmp")}):
            self.assertIn("[image: no longer cached]", claude.units(c)[0][1])  # cleaned up: gone, no copy kept
            cache.mkdir(parents=True)
            (cache / "3.png").write_bytes(b"x")
            self.assertIn(f"[image: {cache / '3.png'}]", claude.units(c)[0][1])
        shot = Path(tempfile.mkdtemp()) / "codex-clipboard-1.png"
        shot.write_bytes(b"codex shot")
        u = codex._render({"type": "userMessage", "content": [
            {"type": "text", "text": f"\n# Files mentioned by the user:\n\n## a.png: {shot}\nImage attachment: true\n\n## My request:\nfix it"},
            {"type": "localImage", "path": str(shot)}]})
        self.assertEqual(u[1], f"fix it\n[image: {shot}]")

    def test_claude_goal_set_met_and_cleared(self):
        g = lambda cond, met: {"type": "attachment", "attachment": {"type": "goal_status", "condition": cond, "met": met}}
        c = claude_file(PROJ_A, "c-goal", [user("hi"), g("ship it", False)])
        self.assertEqual(claude.goal(c), {"objective": "ship it", "status": "active"})
        with open(c, "a") as f:
            f.write(json.dumps(g("ship it", True)) + "\n")
        self.assertEqual(claude.goal(c)["status"], "complete")
        with open(c, "a") as f:
            f.write(json.dumps(g("next", False)) + "\n")
            f.write(json.dumps({"type": "system", "subtype": "local_command", "commandRun": {"command": "goal", "args": "clear"},
                                "content": "<local-command-stdout>Goal cleared: next</local-command-stdout>"}) + "\n")
        self.assertIsNone(claude.goal(c))

    def test_transfer_mentions_unfinished_goal_and_pull_carries_it_once(self):
        claude_file(PROJ_A, "c-g2", [user("做页面")])
        self.cx.add("x-g2", PROJ_A, "做页面", [umsg("做页面")])
        pairs.link(pairs.side("claude", "c-g2"), pairs.side("codex", "x-g2"))
        self.cx.append("x-g2", amsg("做了一半"))
        goal = {"objective": "做到能发布", "status": "usageLimited"}
        with mock.patch.object(codex, "goal", return_value=goal):
            res = sync.transfer("codex", "x-g2", open_app=False)
            self.assertEqual(res["goal"], goal)
            self.assertIn("/goal", res["message"])
            self.assertIn("做到能发布", pairs.pull("claude", "c-g2")["context"])
            self.cx.append("x-g2", amsg("又做了一点"))
            self.assertNotIn("做到能发布", pairs.pull("claude", "c-g2")["context"])  # unchanged goal: not repeated

    def test_presence_finds_every_copy_of_the_plugin(self):
        from ccx import presence
        home = Path(tempfile.mkdtemp())
        (home / ".claude/plugins").mkdir(parents=True)
        (home / ".claude/plugins/installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"ccx@ccx": [{}], "ccx@claude-plugins-official": [{}], "other@x": [{}]}}))
        (home / ".codex").mkdir()
        (home / ".codex/config.toml").write_text('[plugins."ccx@ccx"]\nenabled = true\n\n[plugins."foo@bar"]\n')
        with mock.patch.object(presence, "HOME", home), mock.patch.object(codex, "CODEX_HOME", home / ".codex"):
            self.assertEqual(presence.claude_copies(), ["ccx@ccx", "ccx@claude-plugins-official"])
            self.assertEqual(presence.codex_copies(), ["ccx@ccx"])

    def test_plugin_only_install_points_to_the_rest_a_few_times(self):
        from ccx import presence
        now = [0.0]
        with mock.patch.object(presence, "MENU_APP", Path("/nonexistent/ccx.app")), \
                mock.patch.object(presence, "NUDGE", Path(tempfile.mkdtemp()) / "n.json"), \
                mock.patch.object(presence.time, "time", side_effect=lambda: now[0]):
            self.assertTrue(presence.nudge_due())       # first time
            now[0] = 60
            self.assertFalse(presence.nudge_due())      # too soon
            for _ in range(2):
                now[0] += presence.NUDGE_GAP + 1
                self.assertTrue(presence.nudge_due())   # a day later, twice more
            now[0] += presence.NUDGE_GAP + 1
            self.assertFalse(presence.nudge_due())      # shown 3 times: never again
        self.assertIn("github.com/aaronwong1999/ccx", presence.setup_hint())
        with mock.patch.object(presence, "MENU_APP", Path(tempfile.mkdtemp())):
            self.assertFalse(presence.nudge_due())      # full install: no hint

    def test_two_copies_of_the_hook_deliver_once(self):
        import threading
        claude_file(PROJ_A, "c-twice", [user("go")])
        self.cx.add("x-twice", PROJ_A, "go", [umsg("go")])
        pairs.link(pairs.side("claude", "c-twice"), pairs.side("codex", "x-twice"))
        self.cx.append("x-twice", amsg("done once"))
        got = []
        ts = [threading.Thread(target=lambda: got.append(pairs.pull("claude", "c-twice"))) for _ in range(2)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sum(1 for r in got if r), 1)

    def test_setup_keeps_a_directory_copy_and_never_installs_a_second(self):
        from ccx import install, presence
        calls = []
        with mock.patch.object(claude, "desktop_cli", return_value="/x/claude"), \
                mock.patch.object(presence, "claude_copies", return_value=["ccx@ccx", "ccx@claude-plugins-official"]), \
                mock.patch.object(install, "run", side_effect=lambda cmd, timeout=300: calls.append(cmd) or (0, "")):
            self.assertTrue(install.setup_claude("/src", quiet=True))
        self.assertIn(["/x/claude", "plugin", "uninstall", "ccx@ccx"], calls)
        self.assertFalse(any(c[1:3] == ["plugin", "install"] for c in calls))

    def test_git_uses_the_system_proxy_unless_one_is_set(self):
        from ccx import common
        out = "<dictionary> {\n  HTTPSEnable : 1\n  HTTPSPort : 7890\n  HTTPSProxy : 127.0.0.1\n}"
        done = subprocess.CompletedProcess([], 0, out, "")
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(common.subprocess, "run", return_value=done):
            self.assertEqual(common.proxy_env()["https_proxy"], "http://127.0.0.1:7890")
        with mock.patch.dict(os.environ, {"https_proxy": "http://mine:1"}, clear=True):
            self.assertEqual(common.proxy_env()["https_proxy"], "http://mine:1")

    def test_compaction_resets_context_size(self):
        c = claude_file(PROJ_A, "c-compact", [user("hi"), assistant(text("ok"))])
        with open(c, "a") as f:
            f.write(json.dumps({"type": "system", "subtype": "compact_boundary", "timestamp": "2026-01-01T00:00:00Z",
                                "compactMetadata": {"trigger": "idle", "preTokens": 900000, "postTokens": 14000}}) + "\n")
            f.write(json.dumps({"type": "user", "isCompactSummary": True, "timestamp": "2026-01-01T00:00:01Z",
                                "message": {"role": "user", "content": "This session is being continued..."}}) + "\n")
        self.assertEqual(claude.context_state(c)[0], 14000)
        self.assertIsNone(claude.units(c)[-1])

    def test_grouping_failure_does_not_duplicate_import_on_retry(self):
        claude_file(PROJ_A, "c-repair", [user("repair")])
        self.cx.add("x-repair", PROJ_A, "repair", [umsg("repair")])
        with mock.patch.object(sync, "_import_to_codex", return_value="x-repair") as imp, \
                mock.patch.object(codex, "ensure_thread_project", side_effect=[RuntimeError("offline"), "project-a"]):
            with self.assertRaisesRegex(RuntimeError, "without importing again"):
                sync.transfer("claude", "c-repair", open_app=False)
            result = sync.transfer("claude", "c-repair", open_app=False)
        self.assertEqual(imp.call_count, 1)
        self.assertIn(result["action"], ("linked", "in_sync"))
        self.assertEqual(result["target"]["project_id"], "project-a")

    def test_pending_desktop_project_still_prepares_and_opens_the_linked_chat(self):
        claude_file(PROJ_A, "c-sidebar", [user("continue")])
        self.cx.add("x-sidebar", PROJ_A, "continue", [umsg("continue")])
        with mock.patch.object(sync, "_import_to_codex", return_value="x-sidebar") as imp, \
                mock.patch.object(codex, "register_desktop_workspace", side_effect=[TimeoutError("index"), "native"]), \
                mock.patch.object(codex, "ensure_thread_project", return_value="native") as group, \
                mock.patch.object(repairs, "prepare", return_value="ready") as history, \
                mock.patch.object(sync, "open_in_app", return_value=True) as opened:
            sync.transfer("claude", "c-sidebar", open_app=False)
            group.reset_mock()
            history.reset_mock()
            first = sync.transfer("claude", "c-sidebar")
            self.assertIn("project_warning", first["target"])
            self.assertTrue(first["opened"])
            group.assert_not_called()
            second = sync.transfer("claude", "c-sidebar")
        imp.assert_called_once()
        group.assert_called_once_with("x-sidebar", PROJ_A, "native")
        self.assertEqual(history.call_args_list, [mock.call("x-sidebar")] * 2)
        self.assertEqual(opened.call_args_list, [mock.call("codex", "x-sidebar")] * 2)
        self.assertEqual(second["target"]["project_id"], "native")

    def test_new_codex_import_waits_for_folder_confirmation_before_creating_chat(self):
        claude_file(PROJ_A, "c-trust", [user("continue")])
        self.cx.add("x-trust", PROJ_A, "continue", [umsg("continue")])
        calls = mock.Mock()
        calls.register.side_effect = [TimeoutError("index"), "native"]
        calls.import_session.return_value = "x-trust"
        with mock.patch.object(codex, "register_desktop_workspace", calls.register), \
                mock.patch.object(sync, "_import_to_codex", calls.import_session), \
                mock.patch.object(sync, "open_in_app", return_value=True):
            with self.assertRaises(RuntimeError):
                sync.transfer("claude", "c-trust")
            self.assertIsNone(pairs.find("claude", "c-trust", "codex"))
            result = sync.transfer("claude", "c-trust")
        self.assertEqual([c[0] for c in calls.mock_calls], ["register", "register", "import_session"])
        self.assertEqual(result["action"], "created")

    def test_source_progress_during_import_is_still_pending(self):
        c = claude_file(PROJ_A, "c-racing", [user("start")])
        self.cx.add("x-racing", PROJ_A, "race", [umsg("start")])
        def import_and_finish_turn(src):
            with open(c, "a") as f:
                f.write(json.dumps(assistant(text("finished while importing"))) + "\n")
            return "x-racing"
        with mock.patch.object(sync, "_import_to_codex", side_effect=import_and_finish_turn):
            sync.transfer("claude", "c-racing", open_app=False)
        self.assertIn("finished while importing", pairs.pull("codex", "x-racing")["context"])

    def test_codex_to_claude_preserves_folder_and_existing_pair(self):
        self.cx.add("x-reverse", PROJ_B, "reverse", [umsg("start"), amsg("half done")])
        with mock.patch.object(claude, "version", return_value="2.1.0"):
            first = sync.transfer("codex", "x-reverse", open_app=False)
            second = sync.transfer("codex", "x-reverse", open_app=False)
        self.assertEqual(first["target"]["id"], second["target"]["id"])
        self.assertEqual(claude.find(first["target"]["id"]).cwd, PROJ_B)


class NewConversations(unittest.TestCase):
    targets = (("claude", "codex", "new", "path", "prompt"),
               ("codex", "claude", "code", "folder", "q"))

    def test_prefills_exact_session_in_project_without_using_clipboard(self):
        for source, target, host, folder_key, prompt_key in self.targets:
            with self.subTest(target=target):
                session = Session(source, "source-session", "/tmp/项目 A + B/#目录", 0,
                                  '修复 "a&b" + 100% / 登录?\n第二行', None)
                with mock.patch.object(claude if source == "claude" else codex, "find", return_value=session), \
                     mock.patch.object(sync, "copy_to_clipboard") as clipboard, \
                     mock.patch.object(sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
                    url = getattr(sync, f"new_{target}_conversation")(session.id)
                parsed = urlparse(url)
                self.assertEqual((parsed.scheme, parsed.netloc, parsed.fragment), (target, host, ""))
                self.assertEqual(parsed.path, "/new" if target == "claude" else "")
                self.assertEqual(parse_qs(parsed.query), {
                    folder_key: [os.path.realpath(session.cwd)],
                    prompt_key: [f"Continue the “{session.title}” session from {source.title()} (session id {session.id})."],
                })
                self.assertEqual(run.call_args.args[0], ["open", url])
                run.assert_called_once()
                clipboard.assert_not_called()

    def test_open_failure_is_reported_instead_of_claiming_success(self):
        for source, target, *_ in self.targets:
            with self.subTest(target=target):
                session = Session(source, "source-session", PROJ_A, 0, "Continue me", None)
                with mock.patch.object(claude if source == "claude" else codex, "find", return_value=session), \
                     mock.patch.object(sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "No app found")):
                    with self.assertRaisesRegex(RuntimeError, "No app found"):
                        getattr(sync, f"new_{target}_conversation")(session.id)

    def test_missing_session_does_not_open_app(self):
        for source, target, *_ in self.targets:
            with self.subTest(target=target):
                with mock.patch.object(claude if source == "claude" else codex, "find", return_value=None), \
                     mock.patch.object(sync.subprocess, "run") as run:
                    with self.assertRaisesRegex(RuntimeError, "not found"):
                        getattr(sync, f"new_{target}_conversation")("missing")
                run.assert_not_called()

    def test_success_messages_tell_user_to_send_prefilled_prompt(self):
        from ccx import cli
        for target in ("claude", "codex"):
            with self.subTest(target=target):
                out = io.StringIO()
                with mock.patch.object(cli, "new_conversation"), \
                     mock.patch.object(cli, "L", side_effect=lambda en, zh: en), redirect_stdout(out):
                    cli.main([f"new-{target}", "source-session"])
                self.assertIn("prompt filled in", out.getvalue())
                self.assertIn(f"send it in {target.title()}", out.getvalue())
                self.assertNotIn("clipboard", out.getvalue())


class ProjectAssignment(unittest.TestCase):
    def server_for(self, project_id=None, pages=None):
        self.state = {"thread": {"id": "x", "cwd": PROJ_A, "projectId": project_id}}
        pages = iter(pages or [{"data": [], "nextCursor": None}])
        def request(method, args):
            if method == "thread/read":
                return self.state
            if method == "project/list":
                return next(pages)
            if method == "project/create":
                return {"project": {"id": "created"}}
            if method == "project/read":
                return {"project": {"id": args["projectId"], "roots": [{"path": PROJ_A}]}}
            if method == "thread/metadata/update":
                self.state["thread"]["projectId"] = args["projectId"]
                return {}
            self.fail(method)
        srv = mock.Mock()
        srv.request.side_effect = request
        return srv

    def test_reuses_project_on_later_page(self):
        srv = self.server_for(pages=[{"data": [], "nextCursor": "more"}, {"data": [
            {"id": "existing", "roots": [{"path": PROJ_A}]}], "nextCursor": None}])
        with mock.patch.object(codex, "server", return_value=srv):
            self.assertEqual(codex.ensure_thread_project("x", PROJ_A), "existing")
        self.assertNotIn("project/create", [c.args[0] for c in srv.request.call_args_list])

    def test_creates_only_for_exact_root_and_stays_idempotent(self):
        srv = self.server_for(pages=[{"data": [{"id": "parent", "roots": [{"path": TMP}]}]}])
        with mock.patch.object(codex, "server", return_value=srv):
            self.assertEqual(codex.ensure_thread_project("x", PROJ_A), "created")
            self.assertEqual(codex.ensure_thread_project("x", PROJ_A), "created")
        creates = [c.args[1] for c in srv.request.call_args_list if c.args[0] == "project/create"]
        self.assertEqual(len(creates), 1)
        self.assertEqual(creates[0]["roots"], [{"path": os.path.realpath(PROJ_A)}])

    def test_preserves_user_assignment(self):
        srv = self.server_for(project_id="chosen-by-user")
        with mock.patch.object(codex, "server", return_value=srv):
            self.assertEqual(codex.ensure_thread_project("x", PROJ_A), "chosen-by-user")
        self.assertEqual(srv.request.call_count, 1)

    def test_missing_directory_does_not_create_project(self):
        srv = self.server_for()
        self.state["thread"]["cwd"] = "/ccx/missing/directory"
        with mock.patch.object(codex, "server", return_value=srv):
            self.assertIsNone(codex.ensure_thread_project("x", PROJ_A))
        self.assertEqual(srv.request.call_count, 1)

    def test_repairs_backend_only_project_to_desktop_mapping(self):
        srv = self.server_for(project_id="old-backend-only")
        registered = {"server_id": "native-server", "registered_server_ids": ["native-server"]}
        with mock.patch.object(codex, "server", return_value=srv), \
                mock.patch.object(codex, "desktop_project", return_value=registered):
            self.assertEqual(codex.ensure_thread_project("x", PROJ_A), "native-server")
        self.assertEqual(self.state["thread"]["projectId"], "native-server")

    def test_does_not_override_another_registered_project(self):
        srv = self.server_for(project_id="chosen-visible-project")
        registered = {"server_id": "native-server",
                      "registered_server_ids": ["native-server", "chosen-visible-project"]}
        with mock.patch.object(codex, "server", return_value=srv), \
                mock.patch.object(codex, "desktop_project", return_value=registered):
            self.assertEqual(codex.ensure_thread_project("x", PROJ_A), "chosen-visible-project")
        self.assertEqual(srv.request.call_count, 1)


class DesktopWorkspace(unittest.TestCase):
    def test_reads_native_id_mapping_without_writing_state(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / ".codex-global-state.json"
            state = {"local-projects": {"ui-project": {"rootPaths": [PROJ_A]}},
                     "app-server-project-id-by-legacy-project-id-by-host": {
                         "local:" + directory: {"ui-project": "server-project"}}}
            original = json.dumps(state)
            p.write_text(original)
            with mock.patch.object(codex, "DESKTOP_STATE", p):
                result = codex.desktop_project(PROJ_A)
                self.assertEqual(result["id"], "ui-project")
                self.assertEqual(result["server_id"], "server-project")
                self.assertIsNone(codex.desktop_project(PROJ_B))
            self.assertEqual(p.read_text(), original)

    def test_registers_folder_through_official_cli_and_waits_for_index(self):
        with mock.patch.object(codex, "desktop_project", side_effect=[None, None, {"server_id": "native"}]), \
                mock.patch.object(codex, "_projects_for_root", return_value=[]), \
                mock.patch.object(codex, "confirm_new_project", return_value=True) as notice, \
                mock.patch.object(codex, "codex_bin", return_value="bundled-codex"), \
                mock.patch.object(codex.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, \
                mock.patch.object(codex.time, "sleep"):
            self.assertEqual(codex.register_desktop_workspace(PROJ_A), "native")
        notice.assert_called_once_with(os.path.realpath(PROJ_A))
        self.assertEqual(run.call_args.args[0], ["bundled-codex", "app", os.path.realpath(PROJ_A)])

    def test_existing_folder_is_not_reopened(self):
        with mock.patch.object(codex, "desktop_project", return_value={"id": "exists"}), \
                mock.patch.object(codex.subprocess, "run") as run:
            self.assertFalse(codex.register_desktop_workspace(PROJ_A))
        run.assert_not_called()

    def test_failed_registration_is_not_reported_as_success(self):
        with mock.patch.object(codex, "desktop_project", return_value=None), \
                mock.patch.object(codex, "_projects_for_root", return_value=[]), \
                mock.patch.object(codex, "confirm_new_project", return_value=True), \
                mock.patch.object(codex, "codex_bin", return_value="bundled-codex"), \
                mock.patch.object(codex.subprocess, "run", return_value=mock.Mock(returncode=1, stderr="failed")):
            with self.assertRaisesRegex(RuntimeError, "could not register"):
                codex.register_desktop_workspace(PROJ_A)

    def test_cancel_at_ccx_notice_leaves_codex_unopened(self):
        with mock.patch.object(codex, "desktop_project", return_value=None), \
                mock.patch.object(codex, "_projects_for_root", return_value=[]), \
                mock.patch.object(codex, "confirm_new_project", return_value=False), \
                mock.patch.object(codex.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                codex.register_desktop_workspace(PROJ_A)
        run.assert_not_called()

    def test_explains_trust_with_exact_path_and_requires_open_button(self):
        root = '/project/with spaces/"quoted"'
        with mock.patch.object(codex, "L", side_effect=lambda en, zh: en), \
                mock.patch.object(codex.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "Open Codex\n", "")
            self.assertTrue(codex.confirm_new_project(root))
            args = run.call_args.args[0]
            self.assertIn(root, args[4])
            self.assertIn("read, edit, and run", args[4])
            self.assertNotIn(root, args[2])
            run.return_value = subprocess.CompletedProcess([], 1, "", "User canceled")
            self.assertFalse(codex.confirm_new_project(root))

    def test_detects_native_project_with_stale_desktop_mapping(self):
        with mock.patch.object(codex, "desktop_project", return_value=None), \
                mock.patch.object(codex, "_projects_for_root", side_effect=[["old"], ["old", "native"]]), \
                mock.patch.object(codex, "codex_bin", return_value="bundled-codex"), \
                mock.patch.object(codex.subprocess, "run", return_value=mock.Mock(returncode=0)):
            self.assertEqual(codex.register_desktop_workspace(PROJ_A), "native")

    def test_later_page_can_confirm_an_exact_root(self):
        srv = mock.Mock()
        srv.request.side_effect = [{"data": [], "nextCursor": "more"}, {"data": [
            {"id": "native", "roots": [{"path": PROJ_A}]}, {"id": "parent", "roots": [{"path": TMP}]}]}]
        with mock.patch.object(codex, "server", return_value=srv):
            self.assertEqual(codex._projects_for_root(os.path.realpath(PROJ_A)), ["native"])


class NativeHistory(unittest.TestCase):
    def test_busy_repair_stays_queued_until_writer_is_released(self):
        import uuid
        tid = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(repairs, "ROOT", Path(directory)), \
                mock.patch.object(codex, "ensure_paginated_history", side_effect=["busy", "ready"]):
            self.assertEqual(repairs.prepare(tid), "busy")
            self.assertEqual(repairs.pending()[0]["thread_id"], tid)
            self.assertEqual(repairs.prepare(tid), "ready")
            self.assertEqual(repairs.pending(), [])

    def test_paginated_history_unwraps_items_and_reads_all_pages(self):
        srv = mock.Mock()
        srv.request.side_effect = [
            {"thread": {"historyMode": "paginated"}},
            {"data": [{"item": umsg("first")}], "nextCursor": "more"},
            {"data": [{"item": amsg("last")}], "nextCursor": None},
        ]
        with mock.patch.object(codex, "server", return_value=srv):
            self.assertEqual(codex.items("x"), [umsg("first"), amsg("last")])
        self.assertEqual(srv.request.call_args_list[-1].args[1]["cursor"], "more")

    def test_targeted_migration_verifies_item_paging(self):
        srv = mock.Mock()
        srv.request.side_effect = [{"thread": {"historyMode": "legacy"}},
                                   {"thread": {"historyMode": "paginated"}}, {"data": []}]
        proc = mock.Mock(returncode=0, stdout=json.dumps({"outcomes": [
            {"thread_id": "x", "status": "migrated"}]}))
        with mock.patch.object(codex, "server", return_value=srv), \
                mock.patch.object(codex, "codex_bin", return_value="codex"), \
                mock.patch.object(codex.subprocess, "run", return_value=proc) as run:
            self.assertEqual(codex.ensure_paginated_history("x"), "ready")
        self.assertEqual(run.call_args.args[0], ["codex", "migrate-rollouts", "--thread", "x", "--apply", "--json"])
        self.assertEqual(srv.request.call_args.args[0], "thread/items/list")

    def test_live_writer_is_queued_and_never_forced(self):
        srv = mock.Mock()
        srv.request.return_value = {"thread": {"historyMode": "legacy"}}
        proc = mock.Mock(returncode=0, stdout=json.dumps({"outcomes": [
            {"thread_id": "x", "status": "skipped_busy"}]}))
        with mock.patch.object(codex, "server", return_value=srv), \
                mock.patch.object(codex, "codex_bin", return_value="codex"), \
                mock.patch.object(codex.subprocess, "run", return_value=proc):
            self.assertEqual(codex.ensure_paginated_history("x"), "busy")
        self.assertEqual(srv.request.call_count, 1)

    def test_burst_rpc_notifications_are_not_stranded(self):
        rpc = object.__new__(codex.AppServer)
        rpc._received = bytearray(b'{"id":1,"result":{}}\n{"method":"import/completed"}\n')
        self.assertEqual(rpc._read(0)["id"], 1)
        self.assertEqual(rpc._read(0)["method"], "import/completed")


class Usage(Base):
    """Usage: built in from what Claude and Codex report, plus optional usage tools
    (CodexBar, Claude Code Usage Monitor, ccusage) read only through their documented output."""

    def setUp(self):
        super().setUp()
        from ccx import usage
        self.u = usage
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        self.bins = {}
        self.codex_limits = None  # Codex's account/rateLimits/read; None: Codex unavailable
        self.limit_hit = None     # claude.last_limit_hit()
        self.ag_quota = None      # Antigravity's RetrieveUserQuotaSummary; None: Antigravity closed
        self.real_last_limit_hit = usage.claude.last_limit_hit
        for obj, k, v in ((usage, "STATE_FILE", self.dir / "latest.json"), (usage, "CACHE", self.dir / "cache.json"),
                          (usage, "CLAUDE_HUD_CONFIG", self.dir / "hud/config.json"),
                          (usage, "CCSTATUSLINE_CACHE", self.dir / "ccstatusline/usage.json"),
                          (usage, "CLAUDE_STATUSBAR_STDIN", self.dir / "claude-statusbar/last_stdin.json"),
                          (usage, "CCOMETIXLINE_CACHE", self.dir / "ccline/.api_usage_cache.json"),
                          (usage, "CLAUDE_CONFIG", self.dir / "claude.json"),
                          (usage, "AGENT_SESSIONS_SNAPSHOT", self.dir / "agent-sessions/claude_usage_latest.json"),
                          (usage, "which", lambda name: self.bins.get(name)),
                          (usage.codex, "rate_limits", self.fake_rate_limits),
                          (usage.antigravity, "rpc", self.fake_ag_rpc),
                          (usage.claude, "last_limit_hit", lambda: self.limit_hit)):
            p = mock.patch.object(obj, k, v)
            p.start()
            self.addCleanup(p.stop)

    def fake_ag_rpc(self, method, body, timeout=60, launch=True):
        assert method == "RetrieveUserQuotaSummary" and not launch  # never opens Antigravity
        if self.ag_quota is None:
            raise usage_antigravity().Unavailable("Antigravity isn't running")
        return {"response": self.ag_quota}

    def ag_window(self, five_left, week_left=1.0):
        """Antigravity's quota summary; a fraction of 0 is left out, as Antigravity does."""
        reset = self.iso(time.time() + 3600).replace("+00:00", "Z")
        b = lambda bid, f, r: {"bucketId": bid, "window": bid.split("-")[-1], "resetTime": r,
                               **({"remainingFraction": f} if f else {})}
        self.ag_quota = {"groups": [
            {"displayName": "Gemini Models", "buckets": [b("gemini-weekly", week_left, self.iso(time.time() + 86400).replace("+00:00", "Z")),
                                                         b("gemini-5h", five_left, reset)]},
            {"displayName": "Claude and GPT models", "buckets": [b("3p-5h", 0, reset)]}]}
        self.u.CACHE.unlink(missing_ok=True)

    def fake_rate_limits(self):
        if self.codex_limits is None:
            raise RuntimeError("Codex not found")
        return self.codex_limits

    def codex_window(self, five, week=10):
        reset = int(time.time()) + 3600
        self.codex_limits = {"primary": {"usedPercent": five, "windowDurationMins": 300, "resetsAt": reset},
                             "secondary": {"usedPercent": week, "windowDurationMins": 10080, "resetsAt": reset + 86400}}
        self.u.CACHE.unlink(missing_ok=True)

    @staticmethod
    def iso(t):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    def monitor_snap(self, pct, label="ok", age=60, resets_in=3600, stale=False,
                     confidence="official", week_pct=None, week_confidence="unknown"):
        now = time.time()
        snap = {"schema_version": "1.0", "generated_at": self.iso(now - age), "stale": stale,
                "confidence": confidence,
                "limits": {"five_hour": {"used_percentage": pct, "resets_at": self.iso(now + resets_in),
                                         "resets_at_epoch": int(now + resets_in), "confidence": confidence},
                           "seven_day": {"used_percentage": week_pct, "resets_at": self.iso(now + 86400) if week_pct is not None else None,
                                         "resets_at_epoch": int(now + 86400) if week_pct is not None else None,
                                         "confidence": week_confidence if week_pct is not None else "unknown"}},
                "status": {"code": 0, "label": label}}
        return snap

    def tool(self, name, output, code=0):
        """A fake usage CLI that prints `output` and logs each run."""
        exe = self.dir / name
        exe.write_text("#!/bin/sh\necho run >> '%s.runs'\ncat <<'J'\n%s\nJ\nexit %d\n" % (exe, json.dumps(output), code))
        exe.chmod(0o755)
        self.bins[name] = str(exe)
        return exe

    def codexbar_out(self, claude_pct, codex_pct):
        reset = self.iso(time.time() + 3600).replace("+00:00", "Z")
        return [{"provider": p, "usage": {"primary": {"usedPercent": pct, "windowMinutes": 300, "resetsAt": reset}}}
                for p, pct in (("claude", claude_pct), ("codex", codex_pct)) if pct is not None]

    def test_nothing_without_a_usage_tool(self):
        self.assertEqual(self.u.usage(), {"available": False})

    def test_claude_monitor_state_file_levels(self):
        claude_file(PROJ_A, "c-usage", [user("hi")], title="usage task")
        for pct, label, lvl in ((50, "ok", "ok"), (90, "ok", "near"), (96, "near_limit", "near"),
                                (100, "limit_hit", "limit"), (80, "limit_hit", "limit")):
            self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(pct, label)))
            u = self.u.usage()
            self.assertEqual((u["claude"]["source"], u["claude"]["level"], u["claude"]["used_percentage"]),
                             ("claude-monitor", lvl, pct))
            self.assertNotIn("codex", u)
            self.assertEqual("switch" in u, lvl != "ok")
        self.assertEqual(u["switch"], {"from": "claude", "to": "codex", "session": {
            "id": claude.sessions()[0].id, "title": claude.sessions()[0].title, "cwd": claude.sessions()[0].cwd}})

    def test_old_or_finished_windows_never_alert(self):
        for snap in (self.monitor_snap(99, resets_in=-60), self.monitor_snap(None, "no_active_session")):
            self.u.STATE_FILE.write_text(json.dumps(snap))
            self.assertNotIn(self.u.usage().get("claude", {}).get("level"), ("near", "limit"))
        for snap in (self.monitor_snap(99, stale=True), self.monitor_snap(99, age=3600)):
            self.u.STATE_FILE.write_text(json.dumps(snap))  # stale, or the monitor stopped long ago
            self.assertEqual(self.u.usage(), {"available": False})

    def test_claude_monitor_one_shot_when_no_state_file(self):
        exe = self.tool("claude-monitor", self.monitor_snap(120, "limit_hit"), code=11)
        self.assertEqual(self.u.usage()["claude"]["level"], "limit")
        self.assertEqual(self.u.usage()["claude"]["source"], "claude-monitor")
        self.assertEqual(Path(f"{exe}.runs").read_text().count("run"), 1)  # cached between menu refreshes

    def test_claude_monitor_local_estimate_is_not_a_real_limit(self):
        # The exact snapshot claude-monitor prints with its default
        # `--plan custom`: 31,472 tokens against its guessed 19,000-token limit
        # (165.6%) while Anthropic's real 5-hour window is only ~4% used.
        now = time.time()
        local = {"generated_at": self.iso(now - 60), "stale": False, "confidence": "local_estimate",
                 "plan": "custom", "limits": {"five_hour": {"used_percentage": 165.6, "tokens_used": 31472,
                                                            "token_limit": 19000, "resets_at_epoch": int(now + 3600),
                                                            "confidence": "local_estimate"},
                                              "seven_day": {"used_percentage": None, "confidence": "unknown"}},
                 "status": {"code": 11, "label": "limit_hit"}}
        self.u.STATE_FILE.write_text(json.dumps(local))
        self.assertEqual(self.u.usage(), {"available": False})
        self.assertNotIn("switch", self.u.usage())
        # Also from a one-shot run when there is no state file, and from older
        # snapshots that carry no confidence at all.
        self.u.STATE_FILE.unlink()
        self.tool("claude-monitor", local, code=11)
        self.assertNotIn("claude", self.u.usage())
        self.u.CACHE.unlink()
        legacy = self.monitor_snap(120, "limit_hit")
        legacy.pop("confidence")
        legacy["limits"]["five_hour"].pop("confidence")
        del legacy["limits"]["seven_day"]
        self.u.STATE_FILE.write_text(json.dumps(legacy))
        self.assertNotIn("claude", self.u.usage())
        # A near-limit local estimate is no reason to suggest switching either.
        self.u.STATE_FILE.write_text(json.dumps({**local, "limits": {**local["limits"], "five_hour": {
            **local["limits"]["five_hour"], "used_percentage": 92}, "status": {"code": 0, "label": "ok"}}}))
        self.assertNotIn("claude", self.u.usage())
        # Claude's own numbers (status line capture) in the same snapshot are used.
        self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(4, confidence="official")))
        c = self.u.usage()["claude"]
        self.assertEqual((c["level"], c["used_percentage"], c["source"]), ("ok", 4, "claude-monitor"))

    def test_claude_monitor_official_weekly_window(self):
        # The usage API reading carries confidence="experimental".
        self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(3, confidence="experimental",
                                                                  week_pct=100, week_confidence="experimental")))
        c = self.u.usage()["claude"]
        self.assertEqual((c["level"], c.get("window")), ("limit", "weekly"))
        self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(3, confidence="official",
                                                                  week_pct=50, week_confidence="official")))
        c = self.u.usage()["claude"]
        self.assertEqual((c["level"], c["weekly_used_percentage"]), ("ok", 50))
        # An estimated weekly window next to an official 5-hour one is dropped.
        self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(3, confidence="official",
                                                                  week_pct=120, week_confidence="local_estimate")))
        c = self.u.usage()["claude"]
        self.assertEqual(c["level"], "ok")
        self.assertNotIn("weekly_used_percentage", c)

    def test_codexbar_covers_both_apps_and_comes_first(self):
        self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(10)))
        self.tool("codexbar", self.codexbar_out(40, 96))
        u = self.u.usage()
        self.assertEqual((u["claude"]["level"], u["claude"]["source"]), ("ok", "codexbar"))
        self.assertEqual((u["codex"]["level"], u["codex"]["used_percentage"]), ("near", 96))
        self.cx.add("x-usage", PROJ_A, "codex task", [umsg("hi")])
        with mock.patch.object(self.u.codex, "threads", lambda limit=None: [Session("codex", "x-usage", PROJ_A, 1.0, "codex task")]):
            self.u.CACHE.unlink()
            self.assertEqual(self.u.usage()["switch"]["from"], "codex")

    def test_codexbar_claude_only_falls_back_for_nothing_else(self):
        self.tool("codexbar", self.codexbar_out(100, None))
        claude_file(PROJ_A, "c-usage2", [user("hi")], title="usage task 2")
        u = self.u.usage()
        self.assertEqual(u["claude"]["level"], "limit")
        self.assertNotIn("codex", u)
        self.assertEqual(u["switch"]["from"], "claude")

    def abtop_out(self, *limits):
        """`abtop --json`: a snapshot whose rate_limits match abtop's RateLimitInfo."""
        rows = [{"source": src, "five_hour_pct": pct, "five_hour_resets_at": reset, "five_hour_window_minutes": 300,
                 "seven_day_pct": week, "seven_day_resets_at": int(time.time()) + 86400,
                 "seven_day_window_minutes": 10080, "updated_at": int(time.time())}
                for src, pct, reset, week in limits]
        return {"interval_ms": 2000, "token_rate": 0.0, "sessions": [], "rate_limits": rows, "orphan_ports": []}

    def test_abtop_rate_limits(self):
        soon = int(time.time()) + 3600
        claude_file(PROJ_A, "c-abtop", [user("hi")], title="abtop task")
        self.tool("abtop", self.abtop_out(("claude", 92.0, soon, 40.0), ("codex", 30.0, soon, 100.0),
                                          ("opencode", 99.0, soon, 0.0)))
        u = self.u.usage()
        self.assertEqual((u["claude"]["level"], u["claude"]["source"], u["claude"]["resets_at_epoch"]),
                         ("near", "abtop", soon))
        self.assertEqual((u["codex"]["level"], u["codex"].get("window")), ("limit", "weekly"))
        self.assertNotIn("switch", u)  # Claude is close, but Codex is out for the week: nowhere to go

    def test_abtop_without_setup_or_reset_time(self):
        # No `abtop --setup`: no Claude row. An unknown reset arrives as 0.
        self.tool("abtop", self.abtop_out(("codex", 95.0, 0, 10.0)))
        u = self.u.usage()
        self.assertNotIn("claude", u)
        self.assertEqual((u["codex"]["level"], u["codex"]["resets_at_epoch"]), ("near", None))
        self.u.CACHE.unlink()
        self.tool("abtop", self.abtop_out(("codex", None, None, None)))
        self.assertEqual(self.u.usage(), {"available": False})

    def test_codexbar_comes_before_abtop(self):
        self.tool("codexbar", self.codexbar_out(20, None))
        self.tool("abtop", self.abtop_out(("claude", 95.0, int(time.time()) + 600, 10.0)))
        self.assertEqual(self.u.usage()["claude"]["source"], "codexbar")

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return path

    def test_claude_hud_snapshot(self):
        claude_file(PROJ_A, "c-hud", [user("hi")], title="hud task")
        snap = self.dir / "hud-usage.json"
        reset = self.iso(time.time() + 1800)
        self.write(snap, {"updated_at": self.iso(time.time() - 30), "five_hour": {"used_percentage": 93, "resets_at": reset},
                          "seven_day": {"used_percentage": 40, "resets_at": self.iso(time.time() + 86400)}})
        self.assertEqual(self.u.usage(), {"available": False})  # not configured to write one
        self.write(self.u.CLAUDE_HUD_CONFIG, {"display": {"externalUsageWritePath": str(snap)}})
        u = self.u.usage()
        self.assertEqual((u["claude"]["level"], u["claude"]["source"], u["claude"]["used_percentage"]),
                         ("near", "claude-hud", 93))
        self.assertEqual(u["claude"]["resets_at_epoch"], int(self.u._epoch(reset)))
        self.assertEqual(u["switch"]["from"], "claude")
        self.write(snap, {"updated_at": self.iso(time.time() - 3600), "five_hour": {"used_percentage": 93}})
        self.assertEqual(self.u.usage(), {"available": False})  # stale

    def test_ccstatusline_cache(self):
        cache = self.write(self.u.CCSTATUSLINE_CACHE, {
            "sessionUsage": 100, "sessionResetAt": self.iso(time.time() + 900), "weeklyUsage": 61,
            "weeklyResetAt": self.iso(time.time() + 86400), "tokenHash": "abc"})
        w = self.u.usage()["claude"]
        self.assertEqual((w["level"], w["source"]), ("limit", "ccstatusline"))
        self.write(cache, {"sessionUsage": 20, "weeklyUsage": 100, "weeklyResetAt": self.iso(time.time() + 7200)})
        self.assertEqual(self.u.usage()["claude"].get("window"), "weekly")
        self.write(cache, {"error": "no-credentials"})
        self.assertEqual(self.u.usage(), {"available": False})
        self.write(cache, {"sessionUsage": 95, "sessionResetAt": self.iso(time.time() + 900)})
        os.utime(cache, (time.time() - 3600, time.time() - 3600))  # the status line stopped refreshing it
        self.assertEqual(self.u.usage(), {"available": False})

    def test_claude_statusbar_saved_input(self):
        claude_file(PROJ_A, "c-bar", [user("hi")], title="bar task")
        reset = int(time.time()) + 1200
        stdin = {"session_id": "x", "model": {"display_name": "Opus"}, "workspace": {"current_dir": PROJ_A},
                 "rate_limits": {"five_hour": {"used_percentage": 94.5, "resets_at": reset},
                                 "seven_day": {"used_percentage": 50, "resets_at": reset + 86400}}}
        path = self.write(self.u.CLAUDE_STATUSBAR_STDIN, stdin)
        w = self.u.usage()["claude"]
        self.assertEqual((w["level"], w["source"], w["used_percentage"], w["resets_at_epoch"]),
                         ("near", "claude-statusbar", 94.5, reset))
        stdin["rate_limits"] = None  # API-key sessions have no subscriber limits
        self.write(path, stdin)
        self.assertEqual(self.u.usage(), {"available": False})
        stdin["rate_limits"] = {"five_hour": {"used_percentage": 99, "resets_at": reset}}
        self.write(path, stdin)
        os.utime(path, (time.time() - 3600, time.time() - 3600))
        self.assertEqual(self.u.usage(), {"available": False})

    def test_ccometixline_cache(self):
        self.write(self.u.CCOMETIXLINE_CACHE, {"five_hour_utilization": 91.0, "seven_day_utilization": 30.0,
                                               "resets_at": self.iso(time.time() + 86400), "cached_at": self.iso(time.time() - 60)})
        w = self.u.usage()["claude"]
        self.assertEqual((w["level"], w["source"], w["resets_at_epoch"]), ("near", "ccometixline", None))
        self.write(self.u.CCOMETIXLINE_CACHE, {"five_hour_utilization": 99.0, "seven_day_utilization": 30.0,
                                               "cached_at": self.iso(time.time() - 3600)})
        self.assertEqual(self.u.usage(), {"available": False})

    def test_agent_sessions_snapshot(self):
        path, reset = self.u.AGENT_SESSIONS_SNAPSHOT, time.time() + 3600
        snap = {"fetchedAt": time.time() - 60, "source": "oauthEndpoint", "health": "live",
                "fiveHourUsedRatio": 0.93, "fiveHourResetText": self.iso(reset),
                "weeklyUsedRatio": 0.4, "weeklyResetText": self.iso(time.time() + 86400)}
        self.write(path, snap)
        w = self.u.usage()["claude"]
        self.assertEqual((w["level"], w["source"], round(w["used_percentage"])), ("near", "agent-sessions", 93))
        self.assertAlmostEqual(w["resets_at_epoch"], reset, delta=1)
        self.write(path, dict(snap, weeklyUsedRatio=1.0))
        self.assertEqual((self.u.usage()["claude"]["level"], self.u.usage()["claude"]["window"]), ("limit", "weekly"))
        self.write(path, dict(snap, source="tmuxUsage", fiveHourResetText="Oct 23, 5pm"))
        w = self.u.usage()["claude"]
        self.assertEqual((w["level"], w["resets_at_epoch"]), ("near", None))
        for stale in ({"health": "failed"}, {"source": "unavailable"}, {"fetchedAt": time.time() - 3600}):
            self.write(path, dict(snap, **stale))
            self.assertEqual(self.u.usage(), {"available": False})

    def test_magpie_quota(self):
        reset = self.iso(time.time() + 3600)
        def account(app, user, five, week=10, **kw):
            return dict({"provider": app, "name": app, "kind": "subscription", "user": user,
                         "windows": [{"name": "5 hours", "used": five, "remaining": 100 - five, "resetsAt": reset},
                                     {"name": "7 days", "used": week, "remaining": 100 - week, "resetsAt": reset}]}, **kw)
        out = [account("claude", "a@x.com", 95), account("claude", "b@x.com", 20), account("codex", "c@x.com", 50),
               {"provider": "deepseek", "kind": "balance", "windows": [], "balance": "¥3"}]
        self.tool("magpie", out)
        # two Claude accounts and Claude Code's sign-in unknown: no guess
        self.assertEqual(set(self.u.usage()) - {"available", "unread"}, {"codex"})
        self.write(self.u.CLAUDE_CONFIG, {"oauthAccount": {"emailAddress": "B@x.com"}})
        self.u.CACHE.unlink()
        u = self.u.usage()
        self.assertEqual((u["claude"]["level"], u["claude"]["used_percentage"], u["claude"]["source"]), ("ok", 20, "magpie"))
        self.assertEqual((u["codex"]["level"], u["codex"]["source"]), ("ok", "magpie"))
        out[1] = account("claude", "b@x.com", 40, week=100)
        out[2] = account("codex", "c@x.com", 50, error="signed out")
        self.tool("magpie", out)
        self.u.CACHE.unlink()
        u = self.u.usage()
        self.assertEqual((u["claude"]["level"], u["claude"]["window"]), ("limit", "weekly"))
        self.assertNotIn("codex", u)
        out[1] = account("claude", "b@x.com", 99, readAt=self.iso(time.time() - 3600))
        self.tool("magpie", out)
        self.u.CACHE.unlink()
        self.assertNotIn("claude", self.u.usage())

    def test_ccusage_is_a_hint_never_used_up(self):
        def out(status):
            return {"blocks": [{"isActive": False}, {"isActive": True, "endTime": self.iso(time.time() + 600),
                                                     "tokenLimitStatus": {"limit": 1, "percentUsed": 300, "status": status}}]}
        for status, lvl in (("ok", "ok"), ("warning", "near"), ("exceeds", "near")):
            self.u.CACHE.unlink(missing_ok=True)
            self.tool("ccusage", out(status))
            w = self.u.usage()["claude"]
            self.assertEqual((w["level"], w["used_percentage"], w["source"]), (lvl, None, "ccusage"))

    def test_broken_tool_output_is_ignored(self):
        self.tool("codexbar", "not json")
        self.tool("ccusage", {"blocks": []})
        self.assertEqual(self.u.usage(), {"available": False})

    def test_codex_built_in_from_its_app_server(self):
        for five, week, lvl, weekly in ((20, 10, "ok", False), (91, 10, "near", False), (100, 50, "limit", False),
                                        (30, 100, "limit", True)):
            self.codex_window(five, week)
            w = self.u.usage()["codex"]
            self.assertEqual((w["level"], w["source"], w.get("window") == "weekly"), (lvl, "codex", weekly))
        self.codex_limits["primary"]["usedPercent"] = 0  # cached: the app-server is asked every few minutes
        self.assertEqual(self.u.usage()["codex"]["level"], "limit")

    def test_claude_built_in_limit_hit(self):
        claude_file(PROJ_A, "c-limit", [user("hi")], title="limit task")
        now = time.time()
        self.limit_hit = (now - 60, "You've hit your session limit · resets 7:40pm (Asia/Shanghai)")
        w = self.u.usage()["claude"]
        self.assertEqual((w["level"], w["source"]), ("limit", "claude"))
        from datetime import datetime
        from zoneinfo import ZoneInfo
        at = datetime.fromtimestamp(w["resets_at_epoch"], ZoneInfo("Asia/Shanghai"))
        self.assertEqual((at.hour, at.minute), (19, 40))
        self.assertTrue(now < w["resets_at_epoch"] <= now + 86400)
        self.assertEqual(self.u.usage()["switch"]["from"], "claude")

    def test_claude_limit_reset_times(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Asia/Shanghai")
        hit = datetime(2026, 10, 21, 16, 0, tzinfo=tz).timestamp()
        for text, expect in (("You've hit your session limit · resets 7:40pm (Asia/Shanghai)", (10, 21, 19, 40)),
                             ("You've hit your session limit · resets 9am (Asia/Shanghai)", (10, 22, 9, 0)),
                             ("You've hit your weekly limit · resets Oct 24 at 9am (Asia/Shanghai)", (10, 24, 9, 0)),
                             ("You've hit your weekly limit · resets Jan 2, 3:30pm (Asia/Shanghai)", (1, 2, 15, 30))):
            t = datetime.fromtimestamp(self.u._reset_time(text, hit), tz)
            self.assertEqual((t.month, t.day, t.hour, t.minute), expect, text)
        self.assertIsNone(self.u._reset_time("Claude AI usage limit reached", hit))
        self.limit_hit = (time.time() - 60, "You've hit your weekly limit · resets Oct 24 at 9am (Asia/Shanghai)")
        self.assertEqual(self.u.usage()["claude"].get("window"), "weekly")

    def test_claude_limit_record_in_session_files(self):
        from datetime import datetime, timezone
        iso = lambda ago: datetime.fromtimestamp(time.time() - ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        err = {"type": "assistant", "isApiErrorMessage": True, "error": "rate_limit", "timestamp": iso(60),
               "message": {"role": "assistant", "content": [text("You've hit your session limit · resets 9am (UTC)")]}}
        for sid, records in (("c-hit", [user("go", timestamp=iso(120)), err]),
                             ("c-later", [assistant(text("done"), timestamp=iso(10))])):
            self.addCleanup(claude_file(PROJ_B, sid, records, title=sid).unlink)
            if sid == "c-hit":
                self.assertEqual(self.real_last_limit_hit()[1], "You've hit your session limit · resets 9am (UTC)")
        self.assertIsNone(self.real_last_limit_hit())  # a later normal reply: the limit is over

    def test_no_switch_to_a_side_that_is_out_too(self):
        claude_file(PROJ_A, "c-both", [user("hi")], title="both")
        self.limit_hit = (time.time() - 60, "You've hit your session limit · resets 9am (UTC)")
        self.codex_window(100)
        u = self.u.usage()
        self.assertEqual((u["claude"]["level"], u["codex"]["level"]), ("limit", "limit"))
        self.assertNotIn("switch", u)
        self.codex_window(95)
        self.assertEqual(self.u.usage()["switch"]["from"], "claude")

    def test_antigravity_quota_from_its_own_service(self):
        self.ag_window(0.08)  # 92 % of the Gemini models' 5-hour limit used
        a = self.u.usage()["antigravity"]
        self.assertEqual((a["level"], a["used_percentage"], a["source"]), ("near", 92.0, "antigravity"))
        self.ag_window(0)     # used up: Antigravity leaves the fraction out
        self.assertEqual(self.u.usage()["antigravity"]["level"], "limit")
        self.ag_window(0.5, week_left=0)  # out for the week: that is the reset that matters
        a = self.u.usage()["antigravity"]
        self.assertEqual((a["level"], a.get("window")), ("limit", "weekly"))

    def test_antigravity_closed_keeps_its_last_reading(self):
        self.ag_window(0.4)
        self.assertEqual(self.u.usage()["antigravity"]["used_percentage"], 60.0)
        self.ag_quota = None
        self.u.CACHE.write_text(json.dumps({**json.loads(self.u.CACHE.read_text()), "antigravity-quota": {"taken": 0}}))
        self.assertEqual(self.u.usage()["antigravity"]["used_percentage"], 60.0)

    def test_switch_goes_to_the_app_with_most_room(self):
        claude_file(PROJ_A, "c-usage-three", [user("hi")], title="three")
        self.limit_hit = (time.time() - 60, "You've hit your session limit · resets 9am (UTC)")
        self.codex_window(70)
        self.ag_window(0.9)   # 10 % used
        sw = self.u.usage()["switch"]
        self.assertEqual((sw["from"], sw["to"], sw["session"]["id"]), ("claude", "antigravity", "c-usage-three"))
        self.codex_window(100)
        self.ag_window(0)     # all three out: nowhere to go
        self.assertNotIn("switch", self.u.usage())
        self.ag_window(0.05)  # Antigravity close too, Claude out: still better than waiting
        self.assertEqual(self.u.usage()["switch"]["to"], "antigravity")

    def test_near_moves_only_to_more_room(self):
        claude_file(PROJ_A, "c-near", [user("hi")], title="near")
        self.u.STATE_FILE.write_text(json.dumps(self.monitor_snap(92)))
        self.codex_window(95)
        self.ag_window(0.06)
        self.assertNotIn("switch", self.u.usage())  # everyone is close: moving gains nothing

    def test_ack_model_falls_back_when_agentapi_lacks_it(self):
        from ccx import antigravity
        calls = []

        def run(args, project=None):
            calls.append(args)
            if any(a.startswith("--model=") for a in args):
                raise RuntimeError("unknown flag: --model")
            return {"newConversation": {"conversationId": "x1"}}
        with mock.patch.object(antigravity, "_run_agentapi", run), mock.patch.object(antigravity, "ensure_project", lambda cwd: "p1"):
            self.assertEqual(antigravity.new_conversation("/tmp", "t", "hello", model="flash_lite"), "x1")
        self.assertEqual(calls, [["new-conversation", "--title=t", "--model=flash_lite", "hello"],
                                 ["new-conversation", "--title=t", "hello"]])

    def claude_cache(self, five, week=0, age=60, account="acc-1"):
        now = time.time()
        self.u.CLAUDE_CONFIG.write_text(json.dumps({"oauthAccount": {"accountUuid": "acc-1"}, "cachedUsageUtilization": {
            "fetchedAtMs": (now - age) * 1000, "accountUuid": account, "utilization": {
                "five_hour": {"utilization": five, "resets_at": self.iso(now + 3600)},
                "seven_day": {"utilization": week, "resets_at": self.iso(now + 86400)}}}}))

    def test_claude_code_own_usage_reading(self):
        self.claude_cache(3)
        c = self.u.usage()["claude"]
        self.assertEqual((c["level"], c["used_percentage"], c["source"]), ("ok", 3, "claude-code"))
        self.assertNotIn("stale", c)
        self.assertEqual(c["weekly_used_percentage"], 0)
        self.assertIsNotNone(c.get("weekly_resets_at_epoch"))
        self.claude_cache(93)
        self.assertEqual(self.u.usage()["claude"]["level"], "near")
        self.claude_cache(40, week=100)
        wk = self.u.usage()["claude"]
        self.assertEqual((wk["level"], wk.get("window")), ("limit", "weekly"))
        self.assertEqual(wk["weekly_resets_at_epoch"], wk["resets_at_epoch"])
        # Older than an hour but under a day: Claude Code is not running, so its
        # last official reading still shows, marked stale for any fresher source.
        self.claude_cache(50, age=2 * 3600)
        c = self.u.usage()["claude"]
        self.assertEqual((c["used_percentage"], c["source"], c.get("stale")), (50, "claude-code", True))
        self.claude_cache(50, age=25 * 3600)
        self.assertNotIn("claude", self.u.usage())  # a day old: no longer shown
        self.claude_cache(50, account="someone-else")
        self.assertNotIn("claude", self.u.usage())  # another account's reading

    def test_weekly_reset_times_are_carried(self):
        self.codex_window(20, week=30)
        w = self.u.usage()["codex"]
        self.assertEqual((w["used_percentage"], w["weekly_used_percentage"]), (20, 30))
        self.assertGreater(w["weekly_resets_at_epoch"], w["resets_at_epoch"])
        self.codex_window(20, week=100)
        w = self.u.usage()["codex"]
        self.assertEqual((w["level"], w.get("window")), ("limit", "weekly"))
        self.assertEqual(w["weekly_resets_at_epoch"], w["resets_at_epoch"])
        self.ag_window(0.5, week_left=0.25)
        a = self.u.usage()["antigravity"]
        self.assertEqual((a["used_percentage"], a["weekly_used_percentage"]), (50.0, 75.0))
        self.assertIsNotNone(a.get("weekly_resets_at_epoch"))

    def test_installed_apps_without_a_reading_are_listed(self):
        self.codex_window(10)
        with mock.patch.object(self.u.claude, "CLAUDE_HOME", self.dir), \
             mock.patch.object(self.u.antigravity, "installed", lambda: False):
            u = self.u.usage()
        self.assertEqual(u["unread"], ["claude"])

    def test_hooks_never_read_usage(self):
        src = (Path(__file__).resolve().parents[1] / "plugins/ccx/lib/ccx/hook.py").read_text()
        self.assertNotIn("usage", src)


PROJ_C = os.path.join(TMP, "proj-cloud")
os.makedirs(PROJ_C)
subprocess.run(["git", "init", "-q", PROJ_C], check=True)
subprocess.run(["git", "-C", PROJ_C, "remote", "add", "origin", "git@github.com:Me/App.git"], check=True)


class FakeClaudeCloud:
    """Stands in for the Claude CLI's cloud reads: a listing, and transcripts in pages of two."""

    def __init__(self):
        self.sessions, self.transcripts, self.reads, self.refuse = [], {}, [], None
        fake = self

        class CLI:
            def __init__(self):
                if fake.refuse:
                    raise cloud.Unavailable(fake.refuse)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def ask(self, req, timeout):
                if req["subtype"] == "list_cloud_sessions":
                    return {"status": "ok", "sessions": fake.sessions, "truncated": False}
                fake.reads.append((req["session_id"], req.get("cursor")))
                es, start = fake.transcripts[req["session_id"]], int(req.get("cursor") or 0)
                page = {"status": "ok", "entries": es[start:start + 2]}
                if start + 2 < len(es):
                    page["next_cursor"] = str(start + 2)
                return page

        self.cli = CLI

    def add(self, sid, title, repo, entries, **kw):
        owner, name = repo.split("/")
        self.sessions.append({"id": sid, "title": title, "updated_at": "2026-10-25T10:00:00Z", "status": "idle",
                              "environment_kind": "anthropic_cloud", "repository": {"owner": owner, "name": name}, **kw})
        self.transcripts[sid] = [{"uuid": f"{sid}-{i}", "cwd": "/home/user/app", "sessionId": sid, **e}
                                 for i, e in enumerate(entries)]

    def append(self, sid, *entries):
        es = self.transcripts[sid]
        es += [{"uuid": f"{sid}-{len(es) + i}", "cwd": "/home/user/app", "sessionId": sid, **e} for i, e in enumerate(entries)]


class CloudSessions(Base):
    def setUp(self):
        super().setUp()
        import shutil
        shutil.rmtree(cloud.CLOUD_DIR, ignore_errors=True)
        cloud._fresh.clear()
        self.cc = FakeClaudeCloud()
        self.tasks = []
        self.diffs = {}
        for name, val in (("_ClaudeCLI", self.cc.cli), ("_codex", self.fake_codex)):
            p = mock.patch.object(cloud, name, val)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(repairs, "retry_pending", lambda: [])
        p.start()
        self.addCleanup(p.stop)

    def fake_codex(self, *args, timeout=0):
        if args[0] == "list":
            return json.dumps({"tasks": self.tasks, "cursor": None})
        return self.diffs[args[1]]

    def test_listing_reads_titles_only_and_places_by_repository(self):
        claude_file(PROJ_C, "c-local", [user("本地会话")], title="本地会话")
        self.cc.add("session_A", "云端调研", "me/app", [user("调研一下"), assistant(text("好"))])
        self.cc.add("session_RC", "远程控制", "me/app", [], environment_kind="bridge")
        self.cc.add("session_OLD", "已归档", "me/app", [], status="archived")
        self.cc.add("session_X", "别的仓库", "someone/else", [user("hi")])
        d = sync.menu_data(projects=20)
        proj = next(p for p in d["projects"] if p["cwd"] == os.path.realpath(PROJ_C))
        cloud_rows = [r for r in proj["claude"] if r.get("cloud")]
        self.assertEqual([(r["id"], r["status"]) for r in cloud_rows], [("session_A", "new")])
        self.assertEqual([r["id"] for r in d["cloud_other"]["claude"]], ["session_X"])
        self.assertEqual(self.cc.reads, [])  # listing never downloads a conversation

    def test_picked_cloud_session_syncs_to_codex_and_only_new_pages_are_read_later(self):
        self.cc.add("session_A", "云端调研", "me/app",
                    [user("调研 B2B2C"), assistant(text("先看市场")), user("出方案"), assistant(text("方案 v1"))])
        self.cc.add("session_B", "另一个", "me/app", [user("别碰我")])
        claude_file(PROJ_C, "c-local2", [user("x")], title="x")
        self.cx.add("x-cloud", PROJ_C, "云端调研", [umsg("调研 B2B2C")])
        with mock.patch.object(sync, "_import_to_codex", lambda s: "x-cloud"):
            first = sync.transfer("claude", "session_A", open_app=False)
        self.assertEqual(first["action"], "created")
        self.assertEqual({sid for sid, _ in self.cc.reads}, {"session_A"})  # only the picked one
        m = claude.find("session_A")
        self.assertEqual((m.title, m.cwd), ("云端调研", os.path.realpath(PROJ_C)))
        self.assertTrue(all(json.loads(l).get("cwd", m.cwd) == m.cwd for l in m.path.read_text().splitlines()))
        self.assertIsNone(pairs.pull("codex", "x-cloud"))

        self.cc.append("session_A", user("加上定价"), assistant(text("定价表做好了")))
        cloud._fresh.clear()
        self.cc.reads.clear()
        got = pairs.pull("codex", "x-cloud")
        self.assertEqual(got["count"], 2)
        self.assertIn("定价表做好了", got["context"])
        self.assertNotIn("方案 v1", got["context"])
        self.assertEqual(self.cc.reads[0], ("session_A", "2"))  # resumed at the last page, not from the start
        cloud._fresh.clear()
        self.assertIsNone(pairs.pull("codex", "x-cloud"))
        self.assertEqual(len(m.path.read_text().splitlines()), 1 + 6)  # title + six records, none twice

    def test_codex_imports_a_cloud_session_from_a_copy_under_claude_projects(self):
        self.cc.add("session_A", "云端调研", "me/app", [user("调研"), assistant(text("好"))])
        for e in self.cc.transcripts["session_A"]:
            e.pop("cwd")  # the service stores no folder
        claude_file(PROJ_C, "c-local7", [user("x")], title="x")
        seen = {}

        def fake_import(path, cwd, title):
            p = Path(path)
            seen.update(under_projects=p.resolve().is_relative_to(claude.PROJECTS.resolve()), cwd=cwd, title=title,
                        cwds={json.loads(l).get("cwd") for l in p.read_text().splitlines()
                              if json.loads(l).get("type") in ("user", "assistant")}, path=p)
            return "x-imported"
        self.cx.add("x-imported", PROJ_C, "云端调研", [umsg("调研")])
        with mock.patch.object(codex, "import_claude_session", fake_import):
            sync.transfer("claude", "session_A", open_app=False)
        self.assertTrue(seen["under_projects"])
        self.assertEqual((seen["cwd"], seen["title"], seen["cwds"]), (os.path.realpath(PROJ_C), "云端调研", {os.path.realpath(PROJ_C)}))
        self.assertFalse(seen["path"].exists())  # the copy is gone after the import

    def test_going_back_from_a_cloud_import_makes_a_local_conversation(self):
        self.cc.add("session_A", "云端调研", "me/app", [user("调研"), assistant(text("好"))])
        claude_file(PROJ_C, "c-local3", [user("x")], title="x")
        self.cx.add("x-cloud", PROJ_C, "云端调研", [umsg("调研"), amsg("好")])
        with mock.patch.object(sync, "_import_to_codex", lambda s: "x-cloud"):
            sync.transfer("claude", "session_A", open_app=False)
        row = sync.rows("codex", [self.cx.find("x-cloud")])[0]
        self.assertEqual((row["status"], row["linked_to"]), ("new", None))  # nothing is sent up to the cloud
        self.cx.append("x-cloud", umsg("改成三档"), amsg("三档定价已更新"))
        before = claude.find("session_A").path.read_text()
        res = sync.transfer("codex", "x-cloud", open_app=False)
        self.assertEqual(res["action"], "created")
        local = claude.find(res["target"]["id"])
        self.assertFalse(cloud.is_claude(local.id))
        self.assertEqual(local.cwd, PROJ_C)
        self.assertEqual(pairs.find("codex", "x-cloud")["claude"]["id"], local.id)  # the local pair replaces the cloud link
        self.assertEqual(claude.find("session_A").path.read_text(), before)

    def test_sign_in_runs_in_the_browser_and_falls_back_to_terminal(self):
        fake = Path(TMP) / "fake-claude"
        opened = []
        with mock.patch.object(cloud.subprocess, "run", lambda args, **kw: opened.append(args)):
            # Success: it may keep waiting on stdin afterwards; that still counts and it is ended.
            fake.write_text("#!/bin/sh\necho 'Opening browser to sign in…'\necho 'Login successful.'\nsleep 30\n")
            fake.chmod(0o755)
            t = time.time()
            self.assertTrue(cloud.claude_signin(str(fake)))
            self.assertLess(time.time() - t, 10)
            self.assertEqual(opened, [])
            # The browser can't hand the sign-in back: Terminal opens for the pasted code.
            fake.write_text("#!/bin/sh\necho \"The browser can't return the sign-in\"\nprintf 'Paste code here > '\nsleep 30\n")
            self.assertFalse(cloud.claude_signin(str(fake)))
            self.assertEqual(opened[0][0], "open")
            self.assertTrue(opened[0][1].endswith("claude-sign-in.command"))

    def test_signed_out_claude_cli_offers_a_sign_in_and_retries_soon(self):
        self.cc.refuse = "not_signed_in"
        claude_file(PROJ_C, "c-local6", [user("x")], title="x")
        self.assertTrue(sync.menu_data(projects=20)["claude_cloud_signin"])
        self.cc.refuse = None
        self.cc.add("session_A", "云端调研", "me/app", [user("调研")])
        self.assertEqual(cloud.claude_sessions()[0], [])  # the failure is reused briefly...
        with mock.patch.object(cloud.time, "time", return_value=time.time() + 31):
            self.assertEqual([c["id"] for c in cloud.claude_sessions()[0]], ["session_A"])  # ...then read again
        self.assertFalse(sync.menu_data(projects=20)["claude_cloud_signin"])

    def test_codex_cloud_task_brings_its_change_and_a_newer_result_once(self):
        claude_file(PROJ_C, "c-local4", [user("x")], title="x")
        self.tasks = [{"id": "task_e_1", "title": "加登录页", "status": "READY", "updated_at": "2026-10-25T09:00:00Z",
                       "environment_label": "me/app", "url": "https://chatgpt.com/codex/tasks/task_e_1",
                       "summary": {"files_changed": 1, "lines_added": 3, "lines_removed": 0}}]
        self.diffs["task_e_1"] = "+++ b/login.html\n+<form>"
        d = sync.menu_data(projects=20)
        proj = next(p for p in d["projects"] if p["cwd"] == os.path.realpath(PROJ_C))
        self.assertIn(("task_e_1", "new"), [(r["id"], r["status"]) for r in proj["codex"]])
        res = sync.transfer("codex", "task_e_1", open_app=False)
        self.assertEqual(res["action"], "created")
        s = claude.find(res["target"]["id"])
        self.assertEqual(s.cwd, os.path.realpath(PROJ_C))
        self.assertIn("<form>", s.path.read_text())
        self.assertIsNone(pairs.pull("claude", s.id))

        self.tasks[0]["updated_at"] = "2026-10-25T11:00:00Z"
        self.diffs["task_e_1"] = "+++ b/login.html\n+<form id=v2>"
        (cloud.CLOUD_DIR / "codex-list.json").unlink()
        self.assertEqual(sync.transfer("codex", "task_e_1", open_app=False)["action"], "linked")
        got = pairs.pull("claude", s.id)
        self.assertIn("v2", got["context"])
        self.assertIsNone(pairs.pull("claude", s.id))
        self.cx.add("x-from-task", PROJ_C, "加登录页", [umsg("x")])
        with mock.patch.object(sync, "_import_to_codex", lambda src: "x-from-task"):
            back = sync.transfer("claude", s.id, open_app=False)
        self.assertEqual((back["action"], back["target"]["id"]), ("created", "x-from-task"))
        pairs.link(pairs.side("claude", s.id), {"id": "task_e_1", "cwd": PROJ_C, "cursor": 0, "updated_at": 1})
        from ccx import cli
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["unlink", "task_e_1", "--json"])  # a cloud task has no local thread, unlinking still works
        self.assertEqual(json.loads(out.getvalue())["partner"], s.id)

    def test_an_unreadable_cloud_hides_cloud_rows_and_says_why(self):
        self.cc.refuse = "started_by_session"
        claude_file(PROJ_C, "c-local5", [user("x")], title="x")
        d = sync.menu_data(projects=20)
        self.assertEqual(d["cloud_other"]["claude"], [])
        self.assertIn("started_by_session", cloud.status()["claude"])
        with self.assertRaises(RuntimeError):
            sync.transfer("claude", "session_A", open_app=False)


def usage_antigravity():
    from ccx import antigravity
    return antigravity


class FakeAntigravity:
    """Stands in for the Antigravity desktop app: conversations as lists of steps."""

    def __init__(self):
        self.convs = {}
        self.created = []
        self.models = []

    def add(self, cid, cwd, title, steps):
        self.convs[cid] = {"cwd": cwd, "title": title, "steps": list(steps)}

    def append(self, cid, *steps):
        self.convs[cid]["steps"] += steps

    def find(self, cid):
        c = self.convs.get(cid)
        if not c:
            return None
        s = Session("antigravity", cid, c["cwd"], 2000.0 + len(c["steps"]), c["title"])
        s.steps = len(c["steps"])
        return s

    def sessions(self, cwd=None, query=None, limit=60):
        return [self.find(c) for c in self.convs
                if (not cwd or self.convs[c]["cwd"] == cwd) and (not query or query in self.convs[c]["title"])][:limit]

    def steps(self, cid, launch=True):
        return list(self.convs[cid]["steps"])

    def new_conversation(self, cwd, title, prompt, model=None):
        cid = f"a-new-{len(self.created)}"
        self.models.append(model)
        self.add(cid, cwd, title, [ag_user(prompt), ag_reply("I have the context and am ready.")])
        self.created.append(cid)
        return cid

    def send_note(self, cid, title, content):
        if self.refuse:
            raise RuntimeError("Antigravity refused SendAgentMessage: unimplemented")
        self.notes.append((cid, title, content))
        self.append(cid, ag_note(content), ag_reply("Got the update."))

    def patch(self, test):
        self.notes, self.refuse = [], False
        for name, fn in (("installed", lambda: True), ("find", self.find), ("sessions", self.sessions),
                         ("steps", self.steps), ("new_conversation", self.new_conversation),
                         ("ack_model", lambda: None),
                         ("send_note", self.send_note),
                         ("wait_idle", lambda cid, timeout=90: len(self.convs[cid]["steps"])),
                         ("project_for", lambda cwd: {"id": "p1", "name": "proj", "folders": [cwd]}),
                         ("open_app", lambda: True)):
            p = mock.patch.object(antigravity, name, fn)
            p.start()
            test.addCleanup(p.stop)


def ag_user(t):
    return {"type": "CORTEX_STEP_TYPE_USER_INPUT", "status": "CORTEX_STEP_STATUS_DONE", "userInput": {"userResponse": t}}


def ag_note(t, sender="ccx"):
    return {"type": "CORTEX_STEP_TYPE_SYSTEM_MESSAGE", "status": "CORTEX_STEP_STATUS_DONE",
            "systemMessage": {"message": t, "agentMessage": {"sender": sender, "content": t}}}


def ag_reply(t, calls=None):
    return {"type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE", "status": "CORTEX_STEP_STATUS_DONE",
            "plannerResponse": {"response": t, **({"toolCalls": calls} if calls else {})}}


    def test_antigravity_waits_for_its_model_list_and_uses_a_loaded_model(self):
        replies = iter(({"response": {}}, {"response": {"models": {"gemini-3.1-flash-lite": {"model": "MODEL_PLACEHOLDER_M50"}}}}))
        monotonic = iter((0.0, 0.0, 1.0))
        with mock.patch.object(antigravity, "rpc", side_effect=lambda *a, **kw: next(replies)), \
             mock.patch.object(antigravity.time, "monotonic", side_effect=lambda: next(monotonic)), \
             mock.patch.object(antigravity.time, "sleep") as nap:
            self.assertEqual(antigravity.available_models(), {"gemini-3.1-flash-lite": {"model": "MODEL_PLACEHOLDER_M50"}})
            nap.assert_called_once_with(0.5)
        for models, expected in (({}, None),
                                 ({"gemini-2.5-flash-lite": {"model": "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE"}}, "MODEL_GOOGLE_GEMINI_2_5_FLASH_LITE"),
                                 ({"gemini-3.1-flash-lite": {}}, None), (None, "flash_lite")):
            with self.subTest(models=models), mock.patch.object(antigravity, "available_models", return_value=models):
                self.assertEqual(antigravity.ack_model(), expected)
        with mock.patch.object(antigravity, "rpc", side_effect=RuntimeError("Antigravity refused GetAvailableModels: 404")):
            self.assertIsNone(antigravity.available_models())


class ThreeApps(Base):
    """Claude, Codex and Antigravity: any two link, and a task in all three stays one task."""

    def setUp(self):
        super().setUp()
        self.ag = FakeAntigravity()
        self.ag.patch(self)
        p = mock.patch.object(sync, "_import_to_codex", side_effect=self.import_to_codex)
        p.start()
        self.addCleanup(p.stop)
        claude_file(PROJ_A, "c-tri", [user("build the parser"), assistant(text("parser built"))], title="Parser")

    def import_to_codex(self, src):
        tid = "x-from-" + src.id
        self.cx.add(tid, src.cwd, "⇄ " + src.title, [umsg("imported"), amsg("ok")])
        return tid

    def test_without_antigravity_ccx_is_the_two_app_tool(self):
        with mock.patch.object(antigravity, "installed", lambda: False):
            from ccx.common import others
            self.assertEqual(others("claude"), ["codex"])
            self.assertEqual(sync.apps(), ["claude", "codex"])
            self.assertEqual([t["name"] for t in mcp_server.tools("claude")][1], "continue_here")
            self.assertIn("Codex", mcp_server.tools("claude")[1]["description"])
            self.assertNotIn("Antigravity", mcp_server.tools("claude")[1]["description"])
            with self.assertRaisesRegex(RuntimeError, "Antigravity"):
                sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")

    def test_units_skip_what_ccx_brought_in(self):
        steps = [ag_user(f'<{TAG} from="claude" session="c" title="t">\n[user] hi\n</{TAG}>\n\n[ccx] note'),
                 ag_reply("I have the context and am ready."),
                 ag_user("add tests"),
                 ag_reply("", [{"name": "call_mcp_tool", "argumentsJson": '{"ServerName":"ccx_ccx"}'}]),
                 {"type": "CORTEX_STEP_TYPE_MCP_TOOL", "mcpTool": {"serverName": "ccx_ccx", "resultString": "x"}},
                 {"type": "CORTEX_STEP_TYPE_RUN_COMMAND", "runCommand": {"commandLine": "pytest", "combinedOutput": {"full": "3 passed"}}},
                 {"type": "CORTEX_STEP_TYPE_SYSTEM_MESSAGE", "systemMessage": {"message": f"<{TAG}>progress</{TAG}>"}},
                 ag_reply("tests added")]
        us = antigravity.units(steps)
        self.assertEqual(us, [None, None, ("user", "add tests"), None, None,
                              ("assistant", "[ran] pytest\n[output] 3 passed"), None, ("assistant", "tests added")])
        full = antigravity.units(steps, include_imported=True)
        self.assertIn("[user] hi", full[0][1])  # the import is the conversation's history
        self.assertIsNone(full[1])              # its one-line acknowledgement never is

    def test_claude_to_antigravity_imports_once_then_syncs_both_ways(self):
        first = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")
        self.assertEqual(first["action"], "created")
        self.assertEqual(self.ag.models, [None])  # use the model Antigravity has actually loaded
        cid = first["target"]["id"]
        prompt = self.ag.convs[cid]["steps"][0]["userInput"]["userResponse"]
        self.assertIn("parser built", prompt)
        self.assertIn("do not start working", prompt)
        self.assertEqual(self.ag.convs[cid]["title"], "⇄ Parser")
        self.assertIn("Parser", first["message"])  # says where to find it: Antigravity has no link to a conversation
        self.assertEqual(sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["action"], "in_sync")
        self.assertEqual(len(self.ag.created), 1)
        self.assertEqual(pairs.links(self.ag.find(cid)), {"claude": {"id": "c-tri", "status": "linked"}})

        # Claude moves on: Antigravity's hook brings it in on the first model call of the next message, once.
        claude_file(PROJ_A, "c-tri", [user("build the parser"), assistant(text("parser built")),
                                      user("now the lexer"), assistant(text("lexer done"))], title="Parser")
        self.assertEqual(pairs.links(claude.find("c-tri"))["antigravity"]["status"], "updated")
        for num, expect in (("1", False), ("0", True), ("0", False)):
            out = io.StringIO()
            with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"conversationId": cid, "invocationNum": num}))), \
                 mock.patch.object(sys, "argv", ["hook", "--antigravity"]), redirect_stdout(out), self.assertRaises(SystemExit):
                hook.main()
            d = json.loads(out.getvalue())
            self.assertEqual(bool(d), expect, (num, d))
            if expect:
                # exactly the shape Antigravity accepts: anything richer fails its hook runner
                self.assertEqual(list(d), ["injectSteps"])
                self.assertEqual(list(d["injectSteps"][0]), ["systemMessage"])
                self.assertEqual(list(d["injectSteps"][0]["systemMessage"]), ["systemMessage"])
                self.assertIn("lexer done", d["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Antigravity moves on: Claude's hook gets exactly that, once.
        self.ag.append(cid, ag_user("ship it"), ag_reply("shipped"))
        self.assertEqual(pairs.links(self.ag.find(cid))["claude"]["status"], "updated")
        res = pairs.pull("claude", "c-tri")
        self.assertEqual((res["from"], res["count"]), ("antigravity", 2))
        self.assertIn("shipped", res["context"])
        self.assertNotIn("am ready", res["context"])
        self.assertIsNone(pairs.pull("claude", "c-tri"))

    def test_handing_over_again_posts_the_progress_into_antigravity(self):
        cid = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        claude_file(PROJ_A, "c-tri", [user("build the parser"), assistant(text("parser built")),
                                      user("now the lexer"), assistant(text("lexer done"))], title="Parser")
        res = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")
        self.assertEqual((res["action"], res["pending"]), ("pushed", 2))
        (to, title, content), = self.ag.notes
        self.assertEqual((to, title), (cid, "⇄ Progress from Claude"))
        self.assertIn("lexer done", content)
        self.assertIn("do not start working", content)
        self.assertIn("card", res["message"])
        # Delivered once: the hook on the next message there has nothing left to add,
        self.assertIsNone(pairs.pull("antigravity", cid))
        self.assertEqual(sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["action"], "in_sync")
        # and the note and its one-line reply are never sent back to Claude.
        self.assertEqual(pairs.links(claude.find("c-tri"))["antigravity"]["status"], "linked")
        self.ag.append(cid, ag_user("ship it"), ag_reply("shipped"))
        res = pairs.pull("claude", "c-tri")
        self.assertEqual(res["count"], 2)
        self.assertNotIn("Got the update", res["context"])

    def test_a_note_antigravity_cannot_take_waits_for_the_next_message(self):
        cid = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        claude_file(PROJ_A, "c-tri", [user("build the parser"), assistant(text("parser built")),
                                      user("now the lexer"), assistant(text("lexer done"))], title="Parser")
        self.ag.refuse = True  # an older Antigravity
        self.assertEqual(sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["action"], "linked")
        self.ag.refuse = False
        self.ag.append(cid, ag_user("go on"), ag_reply("", [{"name": "run_command"}]))  # busy: mid-turn
        with mock.patch.object(antigravity, "busy", lambda c: True):
            self.assertEqual(sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["action"], "linked")
        self.assertEqual(self.ag.notes, [])
        self.assertIn("lexer done", pairs.pull("antigravity", cid)["context"])  # nothing was consumed

    def test_units_keep_real_work_after_a_note(self):
        steps = [ag_user("hi"), ag_reply("hello"), ag_note("progress"), ag_reply("Got it."),
                 ag_note("from a teammate", sender="other-conv"), ag_reply("on it", [{"name": "grep_search", "argumentsJson": "{}"}])]
        self.assertEqual(antigravity.units(steps), [("user", "hi"), ("assistant", "hello"), None, None, None,
                                                    ("assistant", "on it\n[tool grep_search] {}")])

    def test_antigravity_to_claude_and_codex(self):
        self.ag.add("a-own", PROJ_A, "Billing", [ag_user("fix billing"), ag_reply("billing fixed")])
        res = sync.transfer("antigravity", "a-own", open_app=False, dst="claude")
        self.assertEqual(res["action"], "created")
        c = claude.find(res["target"]["id"])
        self.assertEqual(c.title, "⇄ Billing")
        self.assertIn("billing fixed", c.path.read_text())
        self.assertIn("Imported from Antigravity conversation a-own", c.path.read_text())
        res = sync.transfer("antigravity", "a-own", open_app=False, dst="codex")
        self.assertEqual(res["action"], "created")
        # all three are one task now: the Claude copy and the Codex copy are linked too
        self.assertEqual(sorted(pairs.links(self.ag.find("a-own"))), ["claude", "codex"])
        self.assertEqual(pairs.find("claude", c.id, "codex")["codex"]["id"], res["target"]["id"])

    def test_third_app_joins_the_same_task_instead_of_a_second_copy(self):
        x = sync.transfer("claude", "c-tri", open_app=False, dst="codex")["target"]["id"]
        a = sync.transfer("codex", x, open_app=False, dst="antigravity")["target"]["id"]
        self.assertEqual(len(self.ag.created), 1)
        # the triangle closed by itself: Claude is linked to that Antigravity conversation
        self.assertEqual(pairs.find("claude", "c-tri", "antigravity")["antigravity"]["id"], a)
        self.assertIn(sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["action"], ("in_sync", "linked"))
        self.assertEqual(len(self.ag.created), 1)

        # Progress in Claude reaches both others, each exactly once.
        claude_file(PROJ_A, "c-tri", [user("build the parser"), assistant(text("parser built")),
                                      user("more"), assistant(text("more done"))], title="Parser")
        for host, sid in (("codex", x), ("antigravity", a)):
            res = pairs.pull(host, sid)
            self.assertEqual((res["sources"], res["count"]), (["claude"], 2), host)
            self.assertIsNone(pairs.pull(host, sid))

        # Progress in two apps arrives together in the third.
        self.cx.append(x, umsg("codex ask"), amsg("codex did it"))
        self.ag.append(a, ag_user("agy ask"), ag_reply("agy did it"))
        res = pairs.pull("claude", "c-tri")
        self.assertEqual(sorted(res["sources"]), ["antigravity", "codex"])
        self.assertIn("codex did it", res["context"])
        self.assertIn("agy did it", res["context"])

    def test_two_source_failure_preserves_both_deltas_for_retry(self):
        x = sync.transfer("claude", "c-tri", open_app=False, dst="codex")["target"]["id"]
        a = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        self.cx.append(x, amsg("codex delta"))
        self.ag.append(a, ag_user("new request"), ag_reply("antigravity delta"))
        before = pairs.load()
        wrap = pairs.wrap
        def fail_second(body, session, cwd, first):
            if session.tool == "antigravity":
                raise RuntimeError("second source failed")
            return wrap(body, session, cwd, first)
        with mock.patch.object(pairs, "wrap", side_effect=fail_second):
            with self.assertRaisesRegex(RuntimeError, "second source failed"):
                pairs.pull("claude", "c-tri")
        self.assertEqual(pairs.load(), before)
        result = pairs.pull("claude", "c-tri")
        self.assertIn("codex delta", result["context"])
        self.assertIn("antigravity delta", result["context"])
        self.assertIsNone(pairs.pull("claude", "c-tri"))

    def test_adopts_the_conversation_linked_through_the_third_app(self):
        self.cx.add("x-mid", PROJ_A, "Parser", [umsg("hi"), amsg("yo")])
        self.ag.add("a-far", PROJ_A, "Parser", [ag_user("hi"), ag_reply("yo")])
        pairs.link(pairs.side("claude", "c-tri"), pairs.side("codex", "x-mid"))
        pairs.link(pairs.side("codex", "x-mid"), pairs.side("antigravity", "a-far"), tools=("codex", "antigravity"))
        res = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")
        self.assertEqual(res["target"]["id"], "a-far")
        self.assertEqual(self.ag.created, [])

    def continue_in_codex(self, tid, other):
        with mock.patch.object(codex, "register_desktop_workspace", return_value=None), \
             mock.patch.object(codex, "ensure_thread_project"):
            pairs.continue_from("codex", tid, PROJ_A, other)

    def continued(self):
        """c-tri is in Antigravity; a Codex chat of its own was continued from c-tri."""
        a = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        self.cx.add("x-own", PROJ_A, "Polish the prototype", [umsg("polish it"), amsg("working on it")])
        self.continue_in_codex("x-own", "c-tri")
        return a

    def test_a_continued_conversation_gets_its_own_copy_in_a_third_app(self):
        a = self.continued()
        self.assertEqual(list(pairs.links(self.cx.find("x-own"))), ["claude"])
        self.cx.append("x-own", amsg("codex work"))
        self.ag.append(a, ag_user("agy ask"), ag_reply("agy work"))
        res = sync.transfer("codex", "x-own", open_app=False, dst="antigravity")
        new = res["target"]["id"]
        self.assertEqual((res["action"], new != a), ("created", True))
        self.assertEqual(self.ag.find(new).title, "⇄ Polish the prototype")
        self.assertIn("2 updates", res["message"])  # what the other conversation never brought back
        self.assertEqual(self.ag.notes, [])  # nothing was posted into the other conversation
        # From then on it is linked like any other, and Claude keeps its own.
        self.assertEqual(sync.transfer("codex", "x-own", open_app=False, dst="antigravity")["target"]["id"], new)
        self.assertEqual(sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"], a)
        self.assertEqual(len(self.ag.created), 2)

    def test_until_then_progress_still_flows_and_unlinking_stops_it(self):
        a = self.continued()
        self.ag.append(a, ag_user("agy ask"), ag_reply("agy work"))
        self.assertIn("agy work", pairs.pull("codex", "x-own")["context"])
        pairs.unlink("codex", "x-own", "claude")
        self.assertEqual(pairs.find_all("codex", "x-own"), [])
        self.assertIsNotNone(pairs.find("claude", "c-tri", "antigravity"))

    def test_a_later_import_is_not_shared_with_the_continued_conversation(self):
        self.cx.add("x-own", PROJ_A, "Polish", [umsg("polish it")])
        self.continue_in_codex("x-own", "c-tri")
        a = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        self.assertNotEqual(sync.transfer("codex", "x-own", open_app=False, dst="antigravity")["target"]["id"], a)

    def test_saying_continue_in_an_imported_copy_keeps_it_one(self):
        x = sync.transfer("claude", "c-tri", open_app=False, dst="codex")["target"]["id"]
        a = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        self.continue_in_codex(x, "c-tri")
        self.assertEqual(sync.transfer("codex", x, open_app=False, dst="antigravity")["target"]["id"], a)

    def test_links_from_older_versions_are_sorted_out_once(self):
        a = self.continued()
        claude_file(PROJ_A, "c-two", [user("second"), assistant(text("ok"))], title="Second")
        x = sync.transfer("claude", "c-two", open_app=False, dst="codex")["target"]["id"]
        a2 = sync.transfer("claude", "c-two", open_app=False, dst="antigravity")["target"]["id"]
        ends = lambda p: frozenset(v["id"] for v in p.values() if isinstance(v, dict))
        # as 0.2.5 wrote them: hand-overs minutes apart, closing right after the link
        at = {frozenset(("c-tri", a)): 100, frozenset(("x-own", "c-tri")): 1000, frozenset(("x-own", a)): 1000.01,
              frozenset(("c-two", x)): 2000, frozenset(("c-two", a2)): 3000, frozenset((x, a2)): 3000.01}
        old = pairs.load()
        self.assertEqual({ends(p) for p in old}, set(at))
        for p in old:
            for k in ("via", "borrowed", "through"):
                p.pop(k, None)
            p["linked_at"] = at[ends(p)]
        pairs.save(old)
        with mock.patch.object(codex, "import_history", return_value={"f": x}):
            pairs.migrate()
        by = {ends(p): p for p in pairs.load()}
        self.assertEqual(by[frozenset(("x-own", "c-tri"))]["via"], "continue")
        self.assertTrue(by[frozenset(("x-own", a))]["borrowed"])
        self.assertEqual(by[frozenset(("x-own", a))]["through"], ["claude", "c-tri"])
        self.assertEqual(by[frozenset((x, a2))]["via"], "closed")
        self.assertNotIn("borrowed", by[frozenset((x, a2))])
        self.assertEqual(by[frozenset(("c-tri", a))]["via"], "transfer")
        self.assertNotEqual(sync.transfer("codex", "x-own", open_app=False, dst="antigravity")["target"]["id"], a)
        self.assertEqual(sync.transfer("codex", x, open_app=False, dst="antigravity")["target"]["id"], a2)

    def test_unlink_one_app_keeps_the_other_link(self):
        from ccx import cli
        x = sync.transfer("claude", "c-tri", open_app=False, dst="codex")["target"]["id"]
        a = sync.transfer("claude", "c-tri", open_app=False, dst="antigravity")["target"]["id"]
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["unlink", "c-tri", "--with", "antigravity", "--json"])
        self.assertEqual(json.loads(out.getvalue())["partners"], {"antigravity": a})
        self.assertEqual(sorted(pairs.links(claude.find("c-tri"))), ["codex"])
        self.assertIsNotNone(pairs.find("codex", x, "antigravity"))  # the other two stay linked
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "c-tri"}):
            self.assertIn("Unlinked from Codex", mcp_server.call("claude", "unlink", {"cwd": PROJ_A}))
        self.assertEqual(pairs.links(claude.find("c-tri")), {})

    def test_menu_and_tools_name_every_app(self):
        self.ag.add("a-menu", PROJ_A, "Menu", [ag_user("hi"), ag_reply("yo")])
        sync.transfer("antigravity", "a-menu", open_app=False, dst="claude")
        with mock.patch.object(cloud, "claude_sessions", return_value=([], None)), \
             mock.patch.object(cloud, "codex_tasks", return_value=([], None)):
            d = sync.menu_data()
        self.assertEqual(d["apps"], ["claude", "codex", "antigravity"])
        proj = next(p for p in d["projects"] if p["cwd"] == os.path.realpath(PROJ_A))
        row = next(r for r in proj["antigravity"] if r["id"] == "a-menu")
        self.assertEqual((row["status"], list(row["links"])), ("linked", ["claude"]))
        listing = mcp_server.call("claude", "list_sessions", {"cwd": PROJ_A, "app": "antigravity"})
        self.assertIn("Menu", listing)
        self.assertNotIn("Codex sessions", listing)
        self.assertEqual(mcp_server.tools("antigravity")[1]["inputSchema"]["properties"]["app"]["enum"], ["claude", "codex"])
        self.assertEqual(sync.default_target("antigravity", "a-menu"), "claude")
        self.assertEqual(sync.deep_link("antigravity", "a-menu"), "")

    def test_a_conversation_without_a_usable_time_does_not_take_the_menu_down(self):
        # Antigravity stores Go's zero time for an empty conversation; formatting it raised.
        zero = "0001-01-01 00:00:00+00:00"
        self.assertEqual(antigravity._epoch(zero), 0.0)
        self.assertEqual(antigravity._epoch(zero.replace(" 00", "T00").replace("+00:00", "Z")), 0.0)
        self.assertEqual(cloud._ts("0001-01-01T00:00:00Z"), 0.0)
        self.assertGreater(antigravity._epoch("2026-11-15 05:02:53.034063+00:00"), 1.7e9)
        for t in (-62135596800.0, 0.0, 1e18, float("nan")):
            self.assertEqual(Session("antigravity", "x", "/", t).when, "–")
        self.ag.add("a-ok", PROJ_A, "Real work", [ag_user("hi"), ag_reply("yo")])
        self.ag.add("a-empty", PROJ_A, "", [])
        find = self.ag.find

        def zeroed(cid):
            s = find(cid)
            if cid == "a-empty":
                s.mtime = -62135596800.0
            return s
        with mock.patch.object(self.ag, "find", zeroed), \
             mock.patch.object(cloud, "claude_sessions", return_value=([], None)), \
             mock.patch.object(cloud, "codex_tasks", return_value=([], None)):
            d = sync.menu_data()
        proj = next(p for p in d["projects"] if p["cwd"] == os.path.realpath(PROJ_A))
        when = {r["id"]: r["updated"] for r in proj["antigravity"]}
        self.assertEqual(when["a-empty"], "–")
        self.assertNotEqual(when["a-ok"], "–")

    def test_a_real_summaries_row_with_the_zero_time_is_read(self):
        import sqlite3
        db_path = Path(tempfile.mkdtemp(prefix="ccx-ag-")) / "conversation_summaries.db"
        db = sqlite3.connect(db_path)
        db.execute("create table conversation_summaries (conversation_id text, title text, preview text, step_count integer, "
                   "last_modified_time datetime, workspace_uris text, project_id text, parent_conversation_id text, "
                   "nesting_depth integer, killed numeric)")
        db.execute("insert into conversation_summaries values ('e1', '', '', 0, '0001-01-01 00:00:00+00:00', ?, '', '', 0, 0)",
                   (json.dumps(["file://" + PROJ_A]),))
        db.commit()
        db.close()
        with mock.patch.object(antigravity, "SUMMARIES", db_path):
            s = antigravity._session(antigravity._rows()[0])
        self.assertEqual((s.mtime, s.when), (0.0, "–"))



class FakeZCode:
    """Stands in for the ZCode desktop app: its own sqlite store, in the same shape."""

    SCHEMA = """
    create table session (id text primary key, directory text, path text, title text, time_updated integer,
        parent_id text, time_deleted integer, time_archived integer, task_type text);
    create table message (id text primary key, session_id text, data text, sequence integer, time_created integer);
    create table part (id text primary key, message_id text, data text, sequence integer, time_created integer);
    create table session_input (id text primary key, session_id text, status text);
    """
    TASKS = """
    create table tasks (task_id text, deleted integer default 0, project_id text, host_id text default 'local');
    create table projects (project_id text, name text, deleted integer default 0, host_id text default 'local');
    create table project_roots (project_id text, root_path text);
    """

    def __init__(self, test):
        import sqlite3
        self.sqlite3, self.n, self.created, self.running = sqlite3, 0, [], False
        for path, schema in ((zcode.DB, self.SCHEMA), (zcode.TASKS, self.TASKS)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True)
            db = sqlite3.connect(path)
            db.executescript(schema)
            db.commit()
            db.close()
        zcode.SETTINGS.write_text(json.dumps({"lastActiveWorkspace": None, "lastWorkspaceSession": []}))
        self.project(PROJ_A, "Project A")
        self.project(PROJ_B, "Project B")
        self.calls = []
        test.addCleanup(lambda: [f.unlink(missing_ok=True) for f in (zcode.DB, zcode.TASKS, zcode.SETTINGS)])
        for name, fn in (("app_path", lambda: "/Applications/ZCode.app"),
                         ("new_session", self.new_session),
                         ("running", lambda: self.running),
                         ("open_app", lambda: self.calls.append("open") or True),
                         ("quit_app", lambda wait=20: self.calls.append("quit") or not setattr(self, "running", False))):
            p = mock.patch.object(zcode, name, fn)
            p.start()
            test.addCleanup(p.stop)

    def sql(self, q, args=(), path=None):
        db = self.sqlite3.connect(path or zcode.DB)
        db.execute(q, args)
        db.commit()
        db.close()

    def project(self, cwd, name):
        self.sql("insert into projects(project_id, name) values (?, ?)", (name, name), path=zcode.TASKS)
        self.sql("insert into project_roots values (?, ?)", (name, os.path.realpath(cwd)), path=zcode.TASKS)

    def add(self, sid, cwd, title):
        self.sql("insert into session values (?,?,?,?,?,null,null,null,'interactive')",
                 (sid, cwd, cwd, title, int(time.time() * 1000)))

    def say(self, sid, role, *parts, done=True, imported=False):
        """One message made of parts; each part is a dict like ZCode stores."""
        self.n += 1
        mid = f"msg_{self.n:04d}"
        now = int(time.time() * 1000) + self.n
        m = {"role": role, "time": {"created": now, **({"completed": now} if done else {})}}
        if imported:
            m["metadata"] = {"migrationSource": "claudeCode"}
        self.sql("insert into message values (?,?,?,?,?)", (mid, sid, json.dumps(m), self.n, now))
        for i, p in enumerate(parts):
            self.sql("insert into part values (?,?,?,?,?)", (f"prt_{self.n:04d}_{i}", mid, json.dumps(p), i, now))
        self.sql("update session set time_updated = ? where id = ?", (now + 1000, sid))
        return mid

    def new_session(self, cwd, title, turns):
        sid = f"sess_new{len(self.created)}"
        self.add(sid, cwd, title)
        for role, t in turns:
            self.say(sid, role, {"type": "text", "text": t}, imported=True)
        self.created.append((sid, title, turns))
        return sid


def zt(t, **kw):
    return {"type": "text", "text": t, **kw}


class ZCodeImportModel(Base):
    def test_create_retries_without_model_only_when_registry_rejects_it(self):
        model = {"providerId": "account:bigmodel-start-plan", "modelId": "GLM-5.3-Flash"}
        missing = RuntimeError("ZCode refused session/create: Provider Registry 中不存在 Model: "
                               "account:bigmodel-start-plan/GLM-5.3-Flash")
        timeout = RuntimeError("ZCode didn't answer session/create in time")
        created = {"sessionId": "sess_imported"}
        turns = [("user", "question"), ("assistant", "answer")]
        level = RuntimeError("ZCode refused session/create: Reasoning level is required for "
                             "account:bigmodel-start-plan/GLM-5.3-Flash")
        for replies, calls in (([missing, created], 2), ([level, created], 2), ([created], 1), ([timeout], 1)):
            with self.subTest(replies=replies), mock.patch.object(zcode, "last_model", return_value=model), \
                 mock.patch.object(zcode, "AppServer") as server:
                srv = server.return_value
                srv.request.side_effect = replies
                if replies == [timeout]:
                    with self.assertRaisesRegex(RuntimeError, "didn't answer"):
                        zcode.new_session(PROJ_A, "Imported", turns)
                else:
                    self.assertEqual(zcode.new_session(PROJ_A, "Imported", turns), "sess_imported")
                self.assertEqual(srv.request.call_count, calls)
                first = srv.request.call_args_list[0].args[1]
                self.assertEqual(first["model"], model)
                if calls == 2:
                    method, fallback = srv.request.call_args_list[1].args
                    self.assertEqual(method, "session/create")
                    self.assertNotIn("model", fallback)
                    self.assertEqual(dict(fallback, model=model), first)
                srv.close.assert_called_once_with()


    def test_the_last_model_keeps_its_reasoning_level(self):
        zc = FakeZCode(self)
        zc.add("sess_m", PROJ_A, "M")
        def said(sel):
            mid = zc.say("sess_m", "user", zt("hi"))
            zc.sql("update message set data = json_set(data, '$.modelSelection', json(?)) where id = ?", (json.dumps(sel), mid))
        self.assertIsNone(zcode.last_model())
        said({"providerId": "p", "modelId": "m"})
        self.assertEqual(zcode.last_model(), {"providerId": "p", "modelId": "m"})
        said({"providerId": "p", "modelId": "m", "options": {"reasoningLevel": "high"}})
        self.assertEqual(zcode.last_model(), {"providerId": "p", "modelId": "m", "options": {"reasoningLevel": "high"}})


class ZCodeApp(Base):
    """ZCode as the fourth app."""

    def setUp(self):
        super().setUp()
        self.zc = FakeZCode(self)
        claude_file(PROJ_A, "c-zc", [user("build the parser"), assistant(text("parser built"))], title="Parser")

    def test_waits_for_a_project_before_importing_into_zcode(self):
        self.zc.sql("delete from projects where name = 'Project A'", path=zcode.TASKS)
        self.zc.sql("delete from project_roots where project_id = 'Project A'", path=zcode.TASKS)
        with mock.patch.object(zcode, "register_project", return_value=False) as register:
            with self.assertRaises(RuntimeError):
                sync.transfer("claude", "c-zc", dst="zcode", open_app=False)
            register.assert_not_called()
            with self.assertRaises(RuntimeError):
                sync.transfer("claude", "c-zc", dst="zcode")
            register.assert_called_once_with(PROJ_A)
        self.assertEqual(self.zc.created, [])
        self.assertIsNone(pairs.find("claude", "c-zc", "zcode"))

        def register(cwd):
            self.zc.project(cwd, "Project A")
            return True

        with mock.patch.object(zcode, "register_project", side_effect=register) as confirm:
            first = sync.transfer("claude", "c-zc", dst="zcode")
            again = sync.transfer("claude", "c-zc", dst="zcode")
            confirm.assert_called_once()
        self.assertEqual(first["target"]["id"], again["target"]["id"])
        self.assertEqual(len(self.zc.created), 1)

    def test_zcode_location_uses_task_membership_instead_of_folder(self):
        self.zc.add("sess_s", PROJ_A, "Parser")
        self.zc.sql("insert into tasks(task_id) values ('sess_s')", path=zcode.TASKS)
        self.assertNotIn("Project A", sync._where_in_zcode("sess_s", "listed"))
        self.zc.sql("update tasks set project_id = 'Project A' where task_id = 'sess_s'", path=zcode.TASKS)
        self.assertIn("Project A", sync._where_in_zcode("sess_s", "listed"))

    def test_units_skip_imports_injections_and_half_written_replies(self):
        self.zc.add("sess_u", PROJ_A, "Units")
        self.zc.say("sess_u", "user", zt("old history"), imported=True)
        self.zc.say("sess_u", "user", zt("add tests"), zt(f"<{TAG}>progress</{TAG}>", synthetic=True))
        self.zc.say("sess_u", "assistant",
                    {"type": "reasoning", "text": "hmm"},
                    {"type": "tool", "tool": "Bash", "state": {"status": "completed", "input": {"command": "pytest"}, "output": "3 passed"}},
                    {"type": "tool", "tool": "Read", "state": {"input": {"filePath": "a.py"}, "output": "..."}},
                    {"type": "tool", "tool": "mcp__ccx__continue_here", "state": {"input": {}, "output": "x"}},
                    {"type": "tool", "tool": "TodoWrite", "state": {"input": {"todos": [
                        {"content": "lexer", "status": "completed"}, {"content": "parser", "status": "in_progress"}]}}},
                    {"type": "tool", "tool": "Edit", "state": {"input": {"filePath": "/p/a.py"}}},
                    zt("tests added"))
        self.zc.say("sess_u", "assistant", zt("still writi"), done=False)
        self.zc.say("sess_u", "user", zt("after the unfinished turn"))
        us = zcode.units("sess_u")
        self.assertEqual(us[:3], [None, ("user", "add tests"), None])
        live = [u for u in us if u]
        self.assertEqual(live[1], ("assistant", "[ran] pytest\n[output] 3 passed"))
        self.assertIn("- [x] lexer", live[2][1])
        self.assertIn("- [~] parser", live[2][1])
        self.assertEqual(live[3:], [("assistant", "[edited] /p/a.py"), ("assistant", "tests added")])
        self.assertEqual(len(us), 10)  # stops at the reply still being written
        self.assertEqual(zcode.units("sess_u", include_imported=True)[0], ("user", "old history"))
        self.assertEqual(zcode.find("u").id, "sess_u")  # an id without its "sess_"
        self.assertEqual([s.id for s in zcode.sessions(PROJ_A)], ["sess_u"])
        self.assertEqual(zcode.sessions(PROJ_B), [])

    def test_claude_to_zcode_imports_once_then_syncs_both_ways(self):
        first = sync.transfer("claude", "c-zc", open_app=False, dst="zcode")
        self.assertEqual(first["action"], "created")
        sid = first["target"]["id"]
        _, title, turns = self.zc.created[0]
        self.assertEqual(title, "⇄ Parser")
        self.assertIn("parser built", json.dumps(turns))
        self.assertEqual(sync.transfer("claude", "c-zc", open_app=False, dst="zcode")["action"], "in_sync")
        self.assertEqual(len(self.zc.created), 1)
        self.assertEqual(pairs.links(zcode.find(sid)), {"claude": {"id": "c-zc", "status": "linked"}})

        # Claude moves on: ZCode's hook (UserPromptSubmit, camelCase sessionId) brings it in, once.
        claude_file(PROJ_A, "c-zc", [user("build the parser"), assistant(text("parser built")),
                                     user("now the lexer"), assistant(text("lexer done"))], title="Parser")
        for expect in (True, False):
            out = io.StringIO()
            with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"sessionId": sid, "prompt": "go on"}))), \
                 mock.patch.object(sys, "argv", ["hook"]), redirect_stdout(out), self.assertRaises(SystemExit):
                hook.main()
            self.assertEqual("lexer done" in out.getvalue(), expect, out.getvalue())

        # ZCode moves on: Claude's hook gets exactly that.
        self.zc.say(sid, "user", zt("ship it"))
        self.zc.say(sid, "assistant", zt("shipped"))
        self.assertEqual(pairs.links(zcode.find(sid))["claude"]["status"], "updated")
        res = pairs.pull("claude", "c-zc")
        self.assertEqual((res["from"], res["count"]), ("zcode", 2))
        self.assertIn("shipped", res["context"])
        self.assertIsNone(pairs.pull("claude", "c-zc"))

    def test_zcode_to_claude_brings_its_whole_history(self):
        self.zc.add("sess_z", PROJ_A, "Lexer")
        self.zc.say("sess_z", "user", zt("write a lexer"))
        self.zc.say("sess_z", "assistant", zt("lexer written"))
        res = sync.transfer("zcode", "sess_z", open_app=False, dst="claude")
        self.assertEqual(res["action"], "created")
        cid = res["target"]["id"]
        self.assertIn("lexer written", claude.find(cid).path.read_text())
        self.assertEqual(pairs.links(zcode.find("sess_z"))["claude"]["id"], cid)

    def test_a_deleted_zcode_conversation_is_imported_again(self):
        sid = sync.transfer("claude", "c-zc", open_app=False, dst="zcode")["target"]["id"]
        self.zc.sql("update session set time_deleted = 1 where id = ?", (sid,))
        again = sync.transfer("claude", "c-zc", open_app=False, dst="zcode")
        self.assertEqual(again["action"], "created")
        self.assertNotEqual(again["target"]["id"], sid)

    def test_show_restarts_only_when_nothing_is_running(self):
        self.zc.add("sess_s", PROJ_A, "Show")
        # closed: it opens on the folder, and the folder is written first
        self.assertEqual(zcode.show("sess_s", PROJ_A), "launched")
        self.assertEqual(json.loads(zcode.SETTINGS.read_text())["lastActiveWorkspace"]["workspacePath"], os.path.realpath(PROJ_A))
        self.assertEqual(self.zc.calls, ["open"])
        # open and idle: explain, then quit and open on the folder
        self.zc.running, self.zc.calls = True, []
        with mock.patch.object(zcode, "ask_restart", return_value=True):
            self.assertEqual(zcode.show("sess_s", PROJ_A), "restarted")
        self.assertEqual(self.zc.calls, ["quit", "open"])
        # open and working: nothing is touched without a later-restart agreement
        self.zc.running, self.zc.calls = True, []
        self.zc.say("sess_s", "assistant", zt("work"), done=False)
        self.assertTrue(zcode.busy())
        with mock.patch.object(zcode, "ask_restart_when_idle", return_value=False):
            self.assertEqual(zcode.show("sess_s", PROJ_A), "busy")
        self.assertEqual(self.zc.calls, [])
        # already in its list: just brought forward
        self.zc.sql("insert into tasks(task_id) values ('sess_s')", path=zcode.TASKS)
        self.assertEqual(zcode.show("sess_s", PROJ_A), "listed")
        self.assertEqual(self.zc.calls, ["open"])

    def test_show_explains_and_asks_before_restarting(self):
        self.zc.add("sess_s", PROJ_A, "Show")
        self.zc.running = True
        with mock.patch.object(zcode, "ask_restart", return_value=False) as ask:
            self.assertEqual(zcode.show("sess_s", PROJ_A, zh=True), "later")
        ask.assert_called_once_with(True)
        self.assertEqual(self.zc.calls, [])
        self.assertTrue(zcode.find("sess_s"))  # the saved import is kept
        with mock.patch.object(zcode, "ask_restart", return_value=True):
            self.assertEqual(zcode.show("sess_s", PROJ_A), "restarted")
        self.assertEqual(self.zc.calls, ["quit", "open"])

    def test_an_idle_zcode_restart_is_announced_or_left_to_the_user(self):
        self.zc.running = True
        with mock.patch.object(zcode, "ask_restart", return_value=False), \
             mock.patch.object(sync, "setting", return_value="zh"), \
             mock.patch("ccx.common.setting", return_value="zh"):
            res = sync.transfer("claude", "c-zc", open_app=True, dst="zcode")
        self.assertEqual(res["zcode"], "later")
        self.assertIn("稍后重启 ZCode", res["message"])
        self.assertFalse(res["opened"])
        self.assertEqual(self.zc.calls, [])

    def test_restart_dialog_explains_the_saved_import(self):
        for zh, text, yes in ((True, "对话已导入并保存", "现在重启"), (False, "imported and saved", "Restart now")):
            with self.subTest(zh=zh), mock.patch.object(zcode.subprocess, "run") as run:
                run.return_value.returncode = 0
                run.return_value.stdout = f"button returned:{yes}"
                self.assertTrue(zcode.ask_restart(zh))
                script = run.call_args.args[0][-1]
                decoded = script.encode().decode("unicode_escape")
                self.assertIn(text, decoded)
                self.assertIn(yes, decoded)

    def test_zcode_runs_stay_out_of_the_dock(self):
        # ZCode's agent renames its process, which on macOS checks it in as a
        # foreground app (a Dock icon per run) unless the rename is kept out.
        with mock.patch.object(zcode.os, "access", return_value=True), \
             mock.patch.object(zcode.os.path, "exists", return_value=True):
            cli = zcode._cli()
        self.assertEqual(cli[1:3], ["--require", zcode.QUIET])
        self.assertTrue(cli[3].endswith("zcode.cjs"))
        self.assertTrue(os.path.exists(zcode.QUIET))
        self.assertIn("set() {}", Path(zcode.QUIET).read_text())

    def test_a_running_zcode_keeps_its_plugins_until_it_is_closed(self):
        # Changing plugins makes a running ZCode restart its tool servers as
        # unresponsive Dock icons: ccx waits until ZCode is closed.
        from ccx import install
        install.ZCODE_STAMP.unlink(missing_ok=True)
        self.addCleanup(install.ZCODE_STAMP.unlink, missing_ok=True)
        with mock.patch.object(zcode, "run_cli") as cli, \
             mock.patch.object(install, "repo_version", return_value="9.9.9"), \
             mock.patch.object(install, "claude") as cl, mock.patch.object(install, "codex") as cx, \
             mock.patch.object(install.antigravity, "installed", return_value=False):
            cl.desktop_cli.return_value = None
            cx.codex_bin.side_effect = RuntimeError
            self.zc.running = True
            self.assertTrue(install.setup_zcode("/src", quiet=True))
            cli.assert_not_called()
            self.assertEqual(install.needs_setup(), [])
            self.zc.running = False
            self.assertEqual(install.needs_setup(), ["zcode"])
            install.ZCODE_STAMP.parent.mkdir(parents=True, exist_ok=True)
            install.ZCODE_STAMP.write_text("9.9.9")
            self.assertEqual(install.needs_setup(), [])
            install.ZCODE_STAMP.write_text("9.9.8")  # an update is pending too
            self.assertEqual(install.needs_setup(), ["zcode"])

    def test_a_zcode_plugin_update_falls_back_to_a_forced_reinstall(self):
        # `plugins update` only moves forward, and a non-interactive shell is not
        # allowed to uninstall without `--force`: without it the plugin stays old.
        from ccx import install
        install.ZCODE_STAMP.unlink(missing_ok=True)
        self.addCleanup(install.ZCODE_STAMP.unlink, missing_ok=True)
        self.zc.running = False
        with mock.patch.object(zcode, "run_cli", return_value=(0, "")) as cli, \
             mock.patch.object(zcode, "plugin_version", side_effect=["9.9.8", "9.9.8", "9.9.9"]), \
             mock.patch.object(install, "repo_version", return_value="9.9.9"):
            self.assertTrue(install.setup_zcode("/src", quiet=True))
        calls = [c.args[0] for c in cli.call_args_list]
        self.assertIn(["plugins", "update", "ccx@ccx"], calls)
        self.assertIn(["plugins", "uninstall", "ccx@ccx", "--keep-data", "--force"], calls)
        self.assertIn(["plugins", "install", "ccx@ccx"], calls)
        self.assertIn(["plugins", "enable", "ccx@ccx"], calls)

    def test_a_zcode_plugin_update_that_takes_needs_no_reinstall(self):
        from ccx import install
        install.ZCODE_STAMP.unlink(missing_ok=True)
        self.addCleanup(install.ZCODE_STAMP.unlink, missing_ok=True)
        self.zc.running = False
        with mock.patch.object(zcode, "run_cli", return_value=(0, "")) as cli, \
             mock.patch.object(zcode, "plugin_version", side_effect=["9.9.8", "9.9.9"]), \
             mock.patch.object(install, "repo_version", return_value="9.9.9"):
            self.assertTrue(install.setup_zcode("/src", quiet=True))
        calls = [c.args[0] for c in cli.call_args_list]
        self.assertIn(["plugins", "update", "ccx@ccx"], calls)
        self.assertNotIn(["plugins", "uninstall", "ccx@ccx", "--keep-data", "--force"], calls)

    def test_the_settings_file_is_left_alone_while_zcode_runs(self):
        self.zc.running = True
        before = zcode.SETTINGS.read_text()
        self.assertFalse(zcode.set_active_folder(PROJ_A))
        self.assertEqual(zcode.SETTINGS.read_text(), before)

    def test_restart_when_idle_waits_for_the_running_task(self):
        self.zc.running = True
        self.zc.add("sess_w", PROJ_A, "Wait")
        self.zc.sql("insert into session_input values ('in1', 'sess_w', 'admitted')")
        seen = []

        def nap(_):
            seen.append(1)
            self.zc.sql("update session_input set status = 'done'")

        with mock.patch.object(zcode.time, "sleep", nap):
            self.assertTrue(zcode.restart_when_idle(PROJ_A, timeout=60, every=1))
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.zc.calls, ["quit", "open"])

    def test_a_busy_zcode_asks_before_restarting(self):
        self.zc.running = True
        self.zc.add("sess_b", PROJ_B, "Busy")
        self.zc.say("sess_b", "assistant", zt("work"), done=False)
        with mock.patch.object(zcode, "ask_restart_when_idle", return_value=True) as ask, \
             mock.patch.object(zcode, "spawn_restart_when_idle") as spawn:
            res = sync.transfer("claude", "c-zc", open_app=True, dst="zcode")
        self.assertEqual(res["zcode"], "waiting")
        self.assertIn("restarts ZCode once", res["message"])
        ask.assert_called_once()
        spawn.assert_called_once_with(PROJ_A)
        self.assertFalse(res["opened"])
        self.assertEqual(self.zc.calls, [])

    def test_four_apps_stay_one_task(self):
        ag = FakeAntigravity()
        ag.patch(self)
        with mock.patch.object(sync, "_import_to_codex", side_effect=lambda src: (
                self.cx.add("x-" + src.id, src.cwd, "⇄ " + src.title, [umsg("imported"), amsg("ok")]), "x-" + src.id)[1]):
            sid = sync.transfer("claude", "c-zc", open_app=False, dst="zcode")["target"]["id"]
            sync.transfer("claude", "c-zc", open_app=False, dst="codex")
            sync.transfer("claude", "c-zc", open_app=False, dst="antigravity")
        self.assertEqual(sorted(pairs.links(zcode.find(sid))), ["antigravity", "claude", "codex"])
        self.assertEqual(sync.apps(), ["claude", "codex", "antigravity", "zcode"])
        listing = mcp_server.call("claude", "list_sessions", {"cwd": PROJ_A, "app": "zcode"})
        self.assertIn("Parser", listing)
        self.assertEqual(sync.deep_link("zcode", sid), "")


class EveryDirection(Base):
    """The same hand-over rules between any two of the four apps, whatever the third is."""

    APPS = ("claude", "codex", "antigravity", "zcode")
    IDS = itertools.count(1)

    def setUp(self):
        super().setUp()
        self.ag, self.n = FakeAntigravity(), 0
        self.ag.patch(self)
        self.zc = FakeZCode(self)
        p = mock.patch.object(sync, "_import_to_codex", side_effect=self.import_to_codex)
        p.start()
        self.addCleanup(p.stop)

    def import_to_codex(self, src):
        self.n += 1
        tid = f"x-import-{self.n}-{src.id}"
        self.cx.add(tid, src.cwd, "⇄ " + src.title.lstrip("⇄ "), [umsg("imported"), amsg("ok")])
        return tid

    def own(self, tool, name):
        """A conversation the user started in `tool` themself; its id."""
        sid = f"{next(self.IDS):04d}-{name}"  # unique across tests: Claude's files stay on disk
        if tool == "claude":
            claude_file(PROJ_A, sid, [user(f"do {name}"), assistant(text(f"did {name}"))], title=name)
        elif tool == "codex":
            self.cx.add(sid, PROJ_A, name, [umsg(f"do {name}"), amsg(f"did {name}")])
        elif tool == "antigravity":
            self.ag.add(sid, PROJ_A, name, [ag_user(f"do {name}"), ag_reply(f"did {name}")])
        else:
            sid = "sess_" + sid
            self.zc.add(sid, PROJ_A, name)
            self.zc.say(sid, "user", zt(f"do {name}"))
            self.zc.say(sid, "assistant", zt(f"did {name}"))
        return sid

    def work(self, tool, sid, what):
        if tool == "claude":
            with open(claude.find(sid).path, "a") as f:
                f.write(json.dumps({"cwd": PROJ_A, "sessionId": sid, **assistant(text(what))}) + "\n")
        elif tool == "codex":
            self.cx.append(sid, amsg(what))
        elif tool == "antigravity":
            self.ag.append(sid, ag_user("go"), ag_reply(what))
        else:
            self.zc.say(sid, "assistant", zt(what))

    def delete(self, tool, sid):
        if tool == "claude":
            claude.find(sid).path.unlink()
        elif tool == "codex":
            del self.cx.threads[sid]
        elif tool == "antigravity":
            del self.ag.convs[sid]
        else:
            self.zc.sql("update session set time_deleted = 1 where id = ?", (sid,))

    def go(self, src, sid, dst):
        res = sync.transfer(src, sid, open_app=False, dst=dst)
        return res["action"], res["target"]["id"]

    def new(self, src, sid, dst, title):
        action, tid = self.go(src, sid, dst)
        self.assertEqual(action, "created")
        self.assertEqual(pairs.lookup(dst, tid).title.lstrip("⇄ "), title)
        for _ in range(2):  # afterwards the same one, every time
            again, same = self.go(src, sid, dst)
            self.assertNotEqual(again, "created")
            self.assertEqual(same, tid)
        return tid

    def each(self, n):
        """Run the decorated function for every ordered choice of `n` apps."""
        def run(fn):
            for apps in itertools.permutations(self.APPS, n):
                pairs.PAIRS.unlink(missing_ok=True)
                with self.subTest(" ".join(apps)):
                    fn(*apps)
        return run

    def test_first_time_creates_then_reopens_and_goes_back(self):
        @self.each(2)
        def _(src, dst):
            s = self.own(src, "task")
            d = self.new(src, s, dst, "task")
            self.assertEqual(self.go(dst, d, src)[1], s)
            self.work(dst, d, "more over there")
            self.assertIn("more over there", pairs.pull(src, s)["context"])
            self.assertIsNone(pairs.pull(src, s))
            self.work(src, s, "more over here")
            self.assertIn("more over here", pairs.pull(dst, d)["context"])
            self.assertIsNone(pairs.pull(dst, d))

    def test_copies_of_one_task_stay_one_task(self):
        @self.each(3)
        def _(a, b, c):
            s = self.own(a, "task")
            x, y = self.new(a, s, b, "task"), self.new(a, s, c, "task")
            self.assertEqual(self.go(b, x, c)[1], y)
            self.assertEqual(self.go(c, y, b)[1], x)
        @self.each(3)
        def _(a, b, c):  # and handed on from app to app
            s = self.own(a, "task")
            x = self.new(a, s, b, "task")
            y = self.new(b, x, c, "task")
            self.assertEqual(self.go(a, s, c)[1], y)
            self.assertEqual(self.go(c, y, a)[1], s)

    def test_a_continued_conversation_is_never_put_into_anothers_copy(self):
        @self.each(3)
        def _(src, via, dst):
            v = self.own(via, "old")
            d = self.new(via, v, dst, "old")
            s = self.own(src, "mine")
            pairs.continue_from(src, s, PROJ_A, v)
            self.work(src, s, "my work")
            mine = self.new(src, s, dst, "mine")
            self.assertNotEqual(mine, d)
            self.assertEqual(self.go(via, v, dst)[1], d)
            self.assertEqual(self.go(dst, mine, src)[1], s)
            self.assertEqual(self.go(dst, d, via)[1], v)
        @self.each(3)
        def _(src, via, dst):  # the other one is handed over later
            v, s = self.own(via, "old"), self.own(src, "mine")
            pairs.continue_from(src, s, PROJ_A, v)
            d = self.new(via, v, dst, "old")
            self.assertNotEqual(self.new(src, s, dst, "mine"), d)
            self.assertEqual(self.go(via, v, dst)[1], d)
        @self.each(3)
        def _(src, via, dst):  # continued from the copy instead of the original
            d = self.own(dst, "old")
            v = self.new(dst, d, via, "old")
            s = self.own(src, "mine")
            pairs.continue_from(src, s, PROJ_A, v)
            self.assertNotEqual(self.new(src, s, dst, "mine"), d)
            self.assertEqual(self.go(via, v, dst)[1], d)

    def test_the_others_copy_hands_over_to_its_own_too(self):
        # The other way around: from the old task's copy into the app the new one is in.
        @self.each(3)
        def _(src, via, dst):
            v = self.own(via, "old")
            d = self.new(via, v, dst, "old")
            s = self.own(src, "mine")
            pairs.continue_from(src, s, PROJ_A, v)
            self.assertNotEqual(self.new(dst, d, src, "old"), s)

    def test_continued_from_a_task_that_is_in_every_app(self):
        @self.each(2)
        def _(src, via):
            v, s = self.own(via, "old"), self.own(src, "mine")
            rest = [t for t in self.APPS if t not in (src, via)]
            copies = {t: self.new(via, v, t, "old") for t in rest}
            pairs.continue_from(src, s, PROJ_A, v)
            mine = {t: self.new(src, s, t, "mine") for t in rest}
            self.assertFalse(set(mine.values()) & set(copies.values()))
            # mine is one task of its own: its copies know each other
            self.assertEqual(self.go(rest[0], mine[rest[0]], rest[1])[1], mine[rest[1]])
            self.assertEqual(self.go(rest[0], copies[rest[0]], rest[1])[1], copies[rest[1]])

    def test_two_conversations_continued_from_the_same_one(self):
        @self.each(3)
        def _(src, via, dst):
            v = self.own(via, "old")
            d = self.new(via, v, dst, "old")
            one, two = self.own(src, "one"), self.own(src, "two")
            pairs.continue_from(src, one, PROJ_A, v)
            pairs.continue_from(src, two, PROJ_A, v)
            got = {d, self.new(src, one, dst, "one"), self.new(src, two, dst, "two")}
            self.assertEqual(len(got), 3)

    def test_already_handed_over_then_continued_from_another(self):
        @self.each(3)
        def _(src, via, dst):
            v, s = self.own(via, "old"), self.own(src, "mine")
            mine, d = self.new(src, s, dst, "mine"), self.new(via, v, dst, "old")
            pairs.continue_from(src, s, PROJ_A, v)
            self.assertEqual(self.go(src, s, dst)[1], mine)
            self.assertEqual(self.go(via, v, dst)[1], d)

    def test_a_deleted_partner_is_made_afresh(self):
        @self.each(2)
        def _(src, dst):
            s = self.own(src, "task")
            d = self.new(src, s, dst, "task")
            self.delete(dst, d)
            self.assertNotEqual(self.new(src, s, dst, "task"), d)

        @self.each(3)
        def _(a, b, c):  # and the task's third conversation follows to the new one
            s = self.own(a, "task")
            x, y = self.new(a, s, b, "task"), self.new(a, s, c, "task")
            self.delete(c, y)
            new = self.new(a, s, c, "task")
            self.assertEqual(self.go(b, x, c)[1], new)
            self.assertEqual(self.go(c, new, b)[1], x)

    def test_an_unreachable_app_is_not_taken_for_a_deleted_conversation(self):
        for error, gone in ((RuntimeError("Codex thread/read failed: thread not loaded: t"), True),
                            (RuntimeError("Codex app-server exited unexpectedly"), False), (TimeoutError(), False), (None, False)):
            with mock.patch.object(codex, "server") as srv:
                srv.return_value.request.side_effect = error
                self.assertEqual(REAL_CODEX_MISSING("t"), gone)
        sid = self.own("claude", "task")
        self.assertFalse(claude.missing(sid))
        claude_file(PROJ_B, sid, [user("same id filed twice")])
        self.assertFalse(claude.missing(sid))
        self.assertTrue(claude.missing("no-such-session"))

    def test_unlinked_is_made_afresh(self):
        @self.each(2)
        def _(src, dst):
            s = self.own(src, "task")
            d = self.new(src, s, dst, "task")
            pairs.unlink(src, s, dst)
            self.assertNotEqual(self.new(src, s, dst, "task"), d)


if __name__ == "__main__":
    unittest.main()
