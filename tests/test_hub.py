"""Disposable single-owner Hub tests. Never use a signed-in provider."""

import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hub.client import Client, Project, url_check
from hub.files import Problem, atomic, sha, validate
from hub.store import Store
from hub.session import Window


class Local(Client):
    def __init__(self, path, store):
        super().__init__(path)
        self.store = store

    def call(self, op, **body):
        return self.store.request(self.config["token"], op, body)


class Hub(unittest.TestCase):
    target = "tool/hub"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.server = Store(self.base / "server")
        self.a, self.b = (self.device(name) for name in ("a", "b"))
        self.file = self.a.root / "docs" / "Résumé.md"
        atomic(self.file, b"sample")

    def device(self, name):
        client = Local(self.base / name / "config", self.server)
        fp = client.pair("https://example.invalid", name)["pending"]
        self.server.admin("approve", fp)
        p = Project(client, "demo", self.base / name / "files")
        p.accept()
        return p

    def test_reopen_or_use_shared_direction(self):
        from hub.session import Bookmarks, CliSession
        from hub.files import scan

        self.a.acquire()
        self.a.checkpoint(
            "demo", "Continue the synthetic case", "Use the assigned fixture", "Review sample"
        )
        a = Bookmarks(self.a, "opencode", "fixture/demo", False)
        active = CliSession("opencode", self.a.root, model="fixture/demo")
        active.thread = "ses_fixtureABC"
        a.save(active)
        self.a.save(True)
        local = CliSession("opencode", self.a.root, model="fixture/demo")
        self.assertFalse(a.restore(local))
        self.assertEqual(local.thread, active.thread)
        self.assertFalse(any(b"ses_fixtureABC" in blob for blob in scan(self.a.root)[0].values()))
        self.b.pull()
        other = CliSession("opencode", self.b.root, model="fixture/demo")
        shared = Bookmarks(self.b, "opencode", "fixture/demo", False).restore(other)
        self.assertIn("Review sample", shared)
        self.assertIsNone(other.thread)
        for provider, model, auto in (("opencode", "fixture/other", False), ("claude", None, True)):
            alternate = CliSession(provider, self.a.root, auto, model)
            self.assertIn("Review sample", Bookmarks(self.a, provider, model, auto).restore(alternate))
            self.assertIsNone(alternate.thread)
        atomic(self.file, b"changed")
        changed = CliSession("opencode", self.a.root, model="fixture/demo")
        self.assertIn("Review sample", a.restore(changed))
        self.assertIsNone(changed.thread)

    def test_codex_reopen_checks_identity_before_turn(self):
        from hub.session import Codex

        session = Codex(self.a.root)
        session.proc = True
        session.resume_id = "00000000-0000-4000-a000-000000000001"
        reply = {
            "thread": {"id": "wrong"},
            "approvalsReviewer": "user",
            "sandbox": {"type": "workspaceWrite"},
            "approvalPolicy": "on-request",
        }
        with patch.object(session, "call", return_value=reply) as call, patch("builtins.print"):
            with self.assertRaises(Problem):
                session.turn("one")
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[0], "thread/resume")

    def test_picker_resumes_selected_session_and_keeps_alias_local(self):
        from hub.session import Bookmarks, CliSession
        from hub.files import scan

        self.a.acquire()
        marks = Bookmarks(self.a, "opencode", "fixture/demo", False)
        session = CliSession("opencode", self.a.root, model="fixture/demo")
        session.thread = "ses_first"
        marks.save(session)
        one = Bookmarks.saved(self.a)[0]
        marks.update(one["key"], title="My first task", pin=True)
        session.thread = "ses_second"
        marks.save(session)
        first, second = Bookmarks.saved(self.a)
        self.assertEqual(first["title"], "My first task")
        self.assertTrue(first["pinned"])
        self.assertNotIn("thread", first)
        active = CliSession("opencode", self.a.root, model="fixture/demo")
        self.assertFalse(marks.restore(active, first["key"]))
        self.assertEqual(active.thread, "ses_first")
        other = Bookmarks(self.a, "opencode", "fixture/other", False)
        with self.assertRaises(Problem):
            other.restore(active, first["key"])
        with self.assertRaises(Problem):
            marks.restore(active, "../x")
        self.a.save(True)
        self.b.pull()
        self.assertEqual(Bookmarks.saved(self.b), [])
        self.assertFalse(any(b"My first task" in item for item in scan(self.b.root)[0].values()))
        atomic(self.file, b"changed")
        with self.assertRaises(Problem):
            marks.restore(active, second["key"])

    def test_arrow_picker_filters_and_sanitizes(self):
        from hub.picker import Row, Menu, render

        m = Menu(
            [
                ("Sessions", [Row("a", "New chat"), Row("b", "My demo", "Claude"), Row("c", "Pinned")]),
                ("Devices", [Row("d", "laptop\x1b[2J")]),
            ]
        )
        m.key("down")
        self.assertEqual(m.current().value, "b")
        for key in "/clau":
            m.key(key)
        self.assertEqual([x.value for x in m.visible()], ["b"])
        self.assertEqual(m.key("enter"), ("open", "b"))
        m.key("esc")
        m.key("right")
        self.assertEqual(m.current().value, "d")
        self.assertNotIn("\x1b[2J", render(m, 72, 20))
        m.key("left")
        m.key("up")
        self.assertEqual(m.current().value, "c")
        self.assertEqual(m.key("esc"), ("back", None))

    def test_choose_specific_chat_preserves_review_model_and_title(self):
        from hub.session import Bookmarks, CliSession
        from hub.picker import project_menu, rows

        self.a.acquire()
        self.a.save(True)
        marks = Bookmarks(self.a, "claude", "sonnet", True)
        active = CliSession("claude", self.a.root, True, "sonnet")
        active.thread = "00000000-0000-4000-a000-000000000009"
        key = marks.save(active)
        marks.update(key, title="Design review")
        with (
            patch.dict(os.environ, {"RICHY_HUB_WORKSPACE": str(self.a.root.parent)}),
            patch("hub.picker.interact") as interact,
        ):
            data = self.a.client.call("status")
            selected = rows(self.a.client, data, None)[0][1][0]
            self.assertEqual(selected.title, "Design review")
            project_menu(self.a.client, "demo", {}, selected.value[2])
            self.assertEqual(interact.call_args.args[1], "claude")
            self.assertEqual(interact.call_args.kwargs["model"], "sonnet")
            self.assertTrue(interact.call_args.kwargs["auto_review"])
            self.assertEqual(interact.call_args.kwargs["selected"], key)
            self.assertFalse(self.a.rpc("head")["writer"])
            self.b.acquire()
            with self.assertRaises(Problem):
                project_menu(self.a.client, "demo", {}, selected.value[2])
            self.assertEqual(interact.call_count, 1)

    def test_chat_presence_does_not_replace_another_chat(self):
        from hub.session import Bookmarks, CliSession

        self.a.acquire()
        marks = Bookmarks(self.a, "opencode", "fixture/demo", False)
        client = CliSession("opencode", self.a.root, model="fixture/demo")
        client.thread = "ses_saved"
        key = marks.save(client)
        Window(self.a).execute("test", lambda _: "completed")
        client.thread = None
        marks.restore(client, key)
        self.assertEqual(client.thread, "ses_saved")
        atomic(self.file, b"changed")
        with self.assertRaises(Problem):
            marks.restore(client, key)

    def test_picker_cancel_leaves_the_project_unclaimed(self):
        from hub.picker import project_menu

        with (
            patch.dict(os.environ, {"RICHY_HUB_WORKSPACE": str(self.a.root.parent)}),
            patch("hub.picker.select", return_value=None),
            patch("hub.picker.interact") as open_chat,
        ):
            project_menu(self.a.client, "demo", {})
            open_chat.assert_not_called()
            self.assertFalse(self.a.rpc("head")["writer"])

    def test_picker_preserves_running_window_and_guard(self):
        from hub.picker import rows
        from hub.session import interact, CliSession

        local = {"provider": "codex", "windows": lambda: {"@1": ("1", "codex")}}
        self.assertEqual(rows(self.a.client, {}, local)[0][1][0].value, ("window", "@1"))
        launch = (["--tools", "Read"], {"FIXTURE": "1"})
        seen = []

        def turn(session, msg):
            seen.append(session.launch)
            return "completed"

        with (
            patch("builtins.input", side_effect=["try", "/quit"]),
            patch("builtins.print"),
            patch("hub.session.binary", return_value="fake"),
            patch.object(CliSession, "turn", new=turn),
        ):
            interact(self.a, "claude", launch=launch)
        self.assertEqual(seen, [launch])
        self.assertFalse(self.a.rpc("head")["writer"])

    def test_approval_and_revocation(self):
        c = Local(self.base / "new", self.server)
        fp = c.pair("https://host.invalid", "new")["pending"]
        with self.assertRaises(Problem):
            c.call("status")
        self.server.admin("approve", fp)
        self.assertEqual(c.call("status")["device"], "new")
        self.server.admin("revoke", fp)
        for op in ("status", "vault-list", "pair"):
            with self.assertRaises(Problem):
                c.call(op, fingerprint=fp, name="new")

    def test_no_cleartext_remote_or_credentials_in_url(self):
        for url in ("http://other", "https://alice@other", "https://host/path", "file:///abc"):
            with self.assertRaises(Problem):
                url_check(url)

    def test_windows_names_and_secret_filter(self):
        for key in (
            "../lost.md",
            "COM3.txt",
            "/abs.md",
            "foo/.env",
            "a\\b.md",
            "a:ads.md",
            "private/x.md",
        ):
            with self.assertRaises(Problem):
                validate({key: b"demo"})
        for content in ({"a.md": b"", "A.md": b""}, {"b.md": b"password=" + b"synthetic-value"}):
            with self.assertRaises(Problem):
                validate(content)

    def test_exclusion_and_attachment(self):
        atomic(self.a.root / ".richy-local", b"unsent\n")
        for folder in ("unsent", "private", "build", "node_modules", ".hidden"):
            atomic(self.a.root / folder / "omitted.md", b"excluded")
        atomic(self.a.root / "code" / ".git" / "HEAD", b"fixture")
        atomic(self.a.root / "code" / "readme.md", b"no")
        atomic(self.a.root / "blob.pdf", bytes(range(255)))
        self.assertEqual(self.a.save(True)["files"], 2)
        self.b.pull()
        self.assertEqual((self.b.root / "blob.pdf").read_bytes(), bytes(range(255)))
        self.assertFalse((self.b.root / "code").exists())
        self.assertEqual(self.b.search("sample")[0]["line"], 1)

    def test_exclusive_idle_and_automatic_reentry(self):
        now = [0]
        w = Window(self.a, lambda: now[0])
        w.enter()
        now[0] = 299
        self.assertFalse(w.idle())
        with self.assertRaises(Problem):
            self.b.acquire()
        now[0] = 300
        self.assertTrue(w.idle())
        self.b.acquire()
        atomic(self.b.root / "report.md", b"new")
        with self.assertRaises(Problem):
            w.execute("held", self.fail)
        self.b.save(True)
        self.assertTrue(w.enter())
        self.assertEqual((self.a.root / "report.md").read_text(), "new")
        self.assertEqual(w.execute("hello", str.upper), "HELLO")

    def test_turn_never_releases_in_flight(self):
        now = [0]
        w = Window(self.a, lambda: now[0])

        def turn(_):
            now[0] = 700
            self.assertFalse(w.idle())
            with self.assertRaises(Problem):
                self.b.acquire()

        w.execute("local", turn)
        self.assertFalse(w.idle())

    def test_receipt_retry_after_lost_ack(self):
        orig = self.a.client.call

        def drop(op, **data):
            result = orig(op, **data)
            if op == "commit":
                raise OSError("lost receipt")
            return result

        with patch.object(self.a.client, "call", drop), self.assertRaises(OSError):
            self.a.save(True)
        self.b.acquire()
        self.a.settle()
        self.assertEqual(self.a.state["rev"], 1)
        self.assertEqual(self.b.rpc("head")["writer"], "b")

    def test_stale_writer_cannot_publish(self):
        self.a.acquire()
        gen = self.a.state["gen"]
        self.a.save(True)
        self.b.acquire()
        with self.assertRaises(Problem):
            self.a.rpc("release", gen=gen)

    def test_conflict_preserves_local_edit(self):
        self.a.save(True)
        self.b.pull()
        atomic(self.file, b"local change")
        atomic(self.b.root / "docs" / self.file.name, b"remote change")
        self.b.save(True)
        with self.assertRaises(Problem):
            self.a.acquire()
        self.assertEqual(self.file.read_bytes(), b"local change")
        self.assertFalse(self.b.rpc("head")["writer"])

    def test_checkpoint_search_and_no_transcripts(self):
        self.a.checkpoint("lab", "next direction", "rationale", "next task")
        self.b.pull()
        self.assertTrue(self.b.search("rationale"))
        self.assertTrue((self.b.root / "State" / "Direction.md").exists())
        self.assertFalse(any(self.b.root.rglob("*.jsonl")))

    def test_missing_attachment_not_published(self):
        self.a.acquire()
        with self.assertRaises(Problem):
            self.a.rpc(
                "commit",
                save=secrets.token_hex(16),
                base=0,
                gen=1,
                release=True,
                files={"lost.txt": {"sha": sha(b"lost"), "size": 4}},
            )
        self.assertEqual(self.a.rpc("head")["rev"], 0)

    def test_remote_launcher_boundaries(self):
        from hub.remote import command

        args = command("member@test.example.ts.net", "Richy", "report", "codex")
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("tmux new-session", args[-1])
        for invalid in ("../other", "/root", "bad;echo", "-o test"):
            with self.assertRaises(Problem):
                command("member@test.example.ts.net", invalid, "report", "codex")

    def test_blocked_file_after_publish(self):
        self.a.save(True)
        atomic(self.b.root / ".richy-local", b"docs")
        with self.assertRaises(Problem):
            self.b.pull()
        self.assertFalse((self.b.root / "docs").exists())

    def test_window_keeps_history_metadata_only(self):
        w = Window(self.a)
        w.execute("fictional, unsaved user prompt", lambda x: "fictional raw answer")
        self.a.save(True)
        self.b.pull()
        self.assertFalse(self.b.search("fictional"))
        self.assertTrue(self.b.search("Last turn"))

    def test_protected_root_and_nested_directories(self):
        atomic(self.a.root / ".richy-private", b"")
        with self.assertRaises(Problem):
            self.a.preview()
        self.assertEqual(self.b.rpc("head")["rev"], 0)

    def test_empty_project_never_strands_a_writer(self):
        with self.assertRaises(Problem):
            self.b.acquire()
        self.assertFalse(self.a.rpc("head")["writer"])
        self.a.save(True)
        self.assertTrue(self.b.acquire()["mine"])

    def test_return_to_manually_claimed_project_arms_timer(self):
        from hub.session import interact

        self.a.acquire()
        with patch("builtins.input", return_value="/quit"), patch("builtins.print"):
            interact(self.a, "codex")
        self.assertFalse(self.b.rpc("head")["writer"])

    def test_provider_sessions_are_scoped_to_each_window(self):
        from hub.session import CliSession
        import json
        from types import SimpleNamespace

        def result(event):
            return SimpleNamespace(returncode=0, stdout=json.dumps(event) + "\n")

        with (
            patch("hub.session.binary", side_effect=lambda name, env=None: name),
            patch("hub.session.subprocess.run") as run,
        ):
            run.return_value = result(dict(type="result", result="OK", is_error=False))
            first = CliSession("claude", self.a.root, True)
            first.turn("one")
            first.turn("two")
            CliSession("claude", self.b.root).turn("different project")
            a, b, c = [call.args[0] for call in run.call_args_list]
            self.assertIn("auto", a)
            self.assertEqual(a[a.index("--session-id") + 1], b[b.index("--resume") + 1])
            self.assertNotEqual(a[a.index("--session-id") + 1], c[c.index("--session-id") + 1])
            self.assertNotIn("auto", c)
            oc = CliSession("opencode", self.a.root)
            run.return_value = result(dict(type="step_start", sessionID="ses_fixture123"))
            run.return_value.stdout += json.dumps(dict(type="step_finish")) + "\n"
            oc.turn("one")
            oc.turn("two")
            args = run.call_args.args[0]
            self.assertEqual(args[args.index("--session") + 1], "ses_fixture123")
            self.assertNotIn("--auto", args)
            run.return_value = result(dict(type="step_start", sessionID="ses_other"))
            with self.assertRaises(Problem):
                oc.turn("wrong session")
            with self.assertRaises(Problem):
                CliSession("opencode", self.a.root, True)
            with self.assertRaises(Problem):
                CliSession("grok", self.a.root, False, "not-xai")
            with self.assertRaises(Problem):
                CliSession("grok", self.a.root, False, "xai/grok-1 & command")
            run.return_value = result(dict(type="text", part=dict(text="missing id")))
            with self.assertRaises(Problem):
                CliSession("grok", self.a.root, False, "xai/grok-demo").turn("one")

    def test_codex_review_is_explicit_and_observed(self):
        from hub.session import Codex

        for enabled in (False, True):
            session = Codex(self.a.root, auto_review=enabled)
            session.proc = True
            with (
                patch.object(
                    session,
                    "call",
                    return_value={
                        "thread": {"id": "a"},
                        "approvalsReviewer": "user",
                        "sandbox": {"type": "workspaceWrite"},
                        "approvalPolicy": "on-request",
                    },
                ) as call,
                patch.object(session, "response", return_value="completed"),
                patch("builtins.print") as info,
            ):
                session.turn("hello")
                start = call.call_args_list[0].args[1]
                self.assertEqual(start.get("approvalsReviewer"), "auto_review" if enabled else "user")
                self.assertEqual(start["sandbox"], "workspace-write")
                self.assertIn("user", str(info.call_args_list))

    def test_new_local_project_survives_cancel_without_publishing(self):
        from hub.cli import parser, project_cmd
        from hub.picker import rows, project_menu

        with patch.dict(os.environ, {"RICHY_HUB_WORKSPACE": str(self.a.root.parent)}):
            client = self.a.client
            project_cmd(client, parser().parse_args(["init", "draft"]))
            with patch("hub.picker.select", return_value=None):
                project_menu(client, "draft", {})
            data = client.call("status")
            self.assertNotIn("draft", data["projects"])
            projects = rows(client, data, None)[1][1]
            matches = [r for r in projects if r.value == ("project", "draft")]
            self.assertEqual(len(matches), 1)
            self.assertIn("Local", matches[0].meta)
            self.assertNotIn("draft", self.b.client.call("status")["projects"])
            self.assertFalse(Project(client, "draft").state.get("approved"))
