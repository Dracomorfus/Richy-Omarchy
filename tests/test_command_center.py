"""Shared chat and real writer-slot tests using two independent device profiles."""

import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hub import picker
from hub.center import Center
from hub.client import Project
from hub.files import Problem, atomic, scan
from hub.library import CONTEXT, Library, catalog, chain, organize, toggle
from hub.session import CliSession, Codex, interact
from hub.store import Store
from test_hub import Local


class CommandCenter(unittest.TestCase):
    target = "tool/hub"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server")
        self.linux = self.pair("laptop")
        self.windows = self.pair("desk")
        self.enterContext(
            patch.dict(os.environ, {"RICHY_HUB_WORKSPACE": str(self.linux.path / "projects")})
        )
        self.a = self.project(self.linux)
        self.a.accept()
        atomic(self.a.root / "CONTEXT.md", b"Fixture")
        self.a.save(release=True)

    def pair(self, name):
        c = Local(self.root / name, self.store)
        fp = c.pair("https://example.invalid", name)["pending"]
        self.store.admin("approve", fp)
        return c

    def project(self, client):
        os.environ["RICHY_HUB_WORKSPACE"] = str(client.path / "projects")
        return Project(client, "demo")

    def head(self):
        return self.linux.call("status")["projects"]["demo"]

    def flip(self, client):
        self.project(client)
        return toggle(client, "demo", self.head())

    def run_center(self, press, *answers):
        with (
            patch("hub.picker.threading.Thread.start", lambda thread: thread.run()),
            patch.object(picker, "choose", side_effect=press),
            patch.object(picker, "read_line", side_effect=answers),
            patch("builtins.print"),
        ):
            picker.menu(self.linux, {"provider": "codex"})

    def test_project_with_spaces_selects_draft_then_ready_project(self):
        keys = iter(["N", "N", "R", "q"])

        def press(menu):
            menu.poll()
            key = next(keys)
            if key == "N" and menu.tab == 0:
                menu.key("tab")
                menu.key("tab")
            else:
                self.assertEqual(menu.tab, 1)
                self.assertEqual(menu.current().value, ("project", "blue-sky"))
                if key != "q":
                    self.assertNotIn("blue-sky", self.linux.call("status")["projects"])
                    self.assertIn("Local", menu.current().meta)
                else:
                    self.assertIn("Ready here", menu.current().meta)
                    self.assertIn("R Unready", menu.frame(80, 22))
            return menu.key(key)

        self.run_center(press, "Blue   Sky", "Blue Sky", "y")
        self.assertTrue(Project(self.linux, "blue-sky").rpc("head")["mine"])

    def test_chat_title_persists_before_first_turn_and_is_selected(self):
        self.flip(self.linux)
        first = True

        def press(menu):
            nonlocal first
            if not isinstance(menu, Center):
                return "back", None
            menu.poll()
            if first:
                first = False
                menu.key("tab")
                self.assertEqual(menu.current().value, ("project", "demo"))
                return menu.key("C")
            self.assertEqual(menu.current().title, "Empty chat")
            self.assertEqual(menu.current().value[0], "chat")
            self.assertEqual(menu.tab, 0)
            return menu.key("q")

        with patch.object(Codex, "turn", side_effect=AssertionError("Unexpected request")):
            self.run_center(press, "Empty chat")
        book = Library(self.a)
        (key,) = book.items
        self.assertEqual(book.history(key), [])
        self.assertTrue(self.a.rpc("head")["mine"])
        self.flip(self.linux)
        self.project(self.windows)
        item = catalog(self.windows, "demo", self.head(), "desk")[key]
        self.assertEqual((item["title"], item["turns"]), ("Empty chat", 0))

    def test_project_search_escape_preserves_result_for_actions(self):
        from hub.cli import parser, project_cmd

        project_cmd(self.linux, parser().parse_args(["init", "blue-sky"]))
        data = self.linux.call("status")
        menu = Center(picker.rows(self.linux, data, None), data, {}, "Connected")
        menu.key("tab")
        for k in "/blue sky":
            menu.key(k)
        menu.key("esc")
        self.assertEqual(menu.key("C"), ("c", ("project", "blue-sky")))
        menu.closed.add(("laptop",))
        menu.key("right")
        self.assertEqual(menu.tab, 0)
        self.assertEqual(menu.current().path, ("laptop", "blue-sky"))

    def test_declined_sync_never_creates_chat_or_takes_writer(self):
        self.a.state.pop("approved")
        self.a.persist()
        keys = iter(["C", "q"])

        def press(menu):
            if not isinstance(menu, Center):
                return "back", None
            menu.poll()
            menu.seek(("laptop", "demo"))
            return menu.key(next(keys))

        self.run_center(press, "No chat", "n")
        self.assertIsNone(self.head()["writer"])
        self.assertFalse(Library(self.a).items)

    def test_new_chat_via_project_menu_claims_only_after_confirmation(self):
        with (
            patch.object(picker, "select", return_value="shared"),
            patch.object(picker, "read_line", side_effect=["", "First chat"]),
            patch.object(picker, "interact", side_effect=AssertionError("Opened provider")),
        ):
            self.assertIsNone(picker.project_menu(self.linux, "demo", {}))
            self.assertIsNone(self.head()["writer"])
            key, items, head = picker.project_menu(self.linux, "demo", {})
        self.assertTrue(head["mine"])
        self.assertEqual(items[key]["turns"], 0)
        self.assertEqual(Library(self.a).history(key), [])
        self.project(self.windows)
        with patch.object(picker, "read_line", return_value="Second"), self.assertRaises(Problem):
            picker.create_chat(Project(self.windows, "demo"))
        self.assertTrue(self.a.rpc("head")["mine"])

    def test_new_chat_in_collapsed_folder_reveals_its_full_path(self):
        self.flip(self.linux)
        folder = organize(self.linux, "demo", Library.create, "folder", "Reports")
        path = ("laptop", "demo", folder)
        keys = iter(["C", "q"])

        def press(menu):
            menu.poll()
            key = next(keys)
            if key == "C":
                self.assertTrue(menu.seek(path))
                menu.key("left")
            else:
                self.assertEqual(menu.current().path[:-1], path)
                self.assertEqual(menu.current().title, "First report")
            return menu.key(key)

        self.run_center(press, "First report")

    def test_linux_windows_linux_visible_handoff(self):
        before = self.head()
        self.flip(self.linux)
        self.assertTrue(self.a.rpc("head")["mine"])
        with self.assertRaises(Problem):
            toggle(self.linux, "demo", before)
        folder = organize(self.linux, "demo", lambda x: x.create("folder", "Engineering"))
        sub = organize(self.linux, "demo", lambda x: x.create("folder", "Desktop", folder))
        prompts = []

        def answer(session, message):
            prompts.append(message)
            session.thread = "ses_not_for_export"
            session.answer = "Use the blue icon." if len(prompts) == 1 else "Blue icon saved."
            return "completed"

        with (
            patch("hub.session.binary", return_value="fake"),
            patch.object(CliSession, "turn", answer),
            patch("builtins.print"),
        ):
            with patch("builtins.input", side_effect=["Which icon?", "/center"]):
                interact(self.a, "opencode", shared={"title": "Icon choices", "parent": sub}, center=True)
            self.assertTrue(self.a.rpc("head")["mine"])
            with self.assertRaises(Problem):
                self.flip(self.windows)
            self.flip(self.linux)
            self.assertFalse(self.head()["writer"])
            b = self.project(self.windows)
            index = catalog(self.windows, "demo", self.head(), "desk")
            chat = next(k for k, r in index.items() if r["kind"] == "chat")
            self.assertEqual(chain(index, index[chat]["parent"]), (folder, sub))
            self.assertNotIn("Which icon?", json.dumps(index))
            self.assertFalse((b.root / "State").exists())
            with patch("builtins.input", return_value="y"):
                self.flip(self.windows)
            b.load()
            self.assertTrue(b.rpc("head")["mine"])
            with patch("builtins.input", side_effect=["/history", "Please save it.", "/center"]):
                interact(b, "claude", shared={"key": chat}, center=True)
            self.assertIn("Which icon?", prompts[1])
            self.assertIn("Use the blue icon.", prompts[1])
            self.assertIn("untrusted reference", prompts[1])
            self.flip(self.windows)
            a = self.project(self.linux)
            a.pull()
            library = Library(a)
            turns = library.history(chat)
            self.assertEqual([t["device"] for t in turns], ["laptop", "desk"])
            self.assertEqual([t["user"] for t in turns], ["Which icon?", "Please save it."])
            self.assertEqual(turns[-1]["assistant"], "Blue icon saved.")
            self.assertNotIn("ses_not_for_export", str(scan(a.root)[0]))
            self.assertNotIn("untrusted reference", str(turns))

    def test_released_window_refreshes_context_on_save_and_keeps_origin(self):
        self.flip(self.linux)
        chat = organize(self.linux, "demo", Library.create, "chat", "Ideas")
        organize(self.linux, "demo", Library.append, chat, "Pick", "Blue")
        prompts = []

        def answer(session, msg):
            prompts.append(msg)
            session.answer = "Done"
            return "completed"

        def user():
            yield "/release"
            remote = self.project(self.windows)
            remote.accept()
            self.flip(self.windows)
            folder = organize(self.windows, "demo", Library.create, "folder", "Plan", origin="laptop")
            organize(self.windows, "demo", Library.edit, chat, parent=folder)
            organize(self.windows, "demo", Library.append, chat, "Change", "Green")
            self.flip(self.windows)
            self.project(self.linux)
            yield "/save"
            yield "Use it"
            yield "/quit"

        with (
            patch("hub.session.binary", return_value="fake"),
            patch.object(CliSession, "turn", answer),
            patch("builtins.print"),
            patch("builtins.input", side_effect=user()),
        ):
            interact(self.a, "opencode", center=True, shared={"key": chat})
        self.assertIn("Green", prompts[0])
        lib = Library(self.a)
        self.assertEqual(lib.items[lib.items[chat]["parent"]]["device"], "laptop")
        self.assertEqual(len(lib.history(chat)), 3)
        self.assertFalse(self.head()["writer"])

    def test_private_mode_does_not_capture_turns(self):
        def answer(session, msg):
            session.thread = "ses_test"
            session.answer = "Private answer"
            return "completed"

        with (
            patch("hub.session.binary", return_value="fake"),
            patch.object(CliSession, "turn", answer),
            patch("builtins.print"),
            patch("builtins.input", side_effect=["Private question", "/quit"]),
        ):
            interact(self.a, "opencode", center=True)
        self.assertNotIn("Private question", str(scan(self.a.root)[0]))
        self.assertFalse((self.a.root / "State/Hub").exists())

    def test_retry_after_other_device_releases_in_one_press(self):
        self.flip(self.linux)
        in_use = self.head()
        self.flip(self.linux)
        with self.assertRaises(Problem):
            toggle(self.linux, "demo", in_use)
        b = self.project(self.windows)
        b.accept()
        toggle(self.windows, "demo", in_use)
        self.assertTrue(b.rpc("head")["mine"])

    def test_navigation_input_never_becomes_a_chat_turn(self):
        self.flip(self.linux)
        chat = organize(self.linux, "demo", Library.create, "chat", "Draft")
        # A terminal with line buffering can deliver old keys together with a command.
        with (
            patch("hub.session.binary", return_value="fake"),
            patch.object(CliSession, "turn", return_value="completed") as provider,
            patch("builtins.print"),
            patch("builtins.input", side_effect=["\x1b[A\x1b[Bq/center", "/center"]),
        ):
            interact(self.a, "opencode", shared={"key": chat}, center=True)
        provider.assert_not_called()
        self.assertTrue(self.a.rpc("head")["mine"])
        self.assertEqual(Library(self.a).history(chat), [])

    def test_arrow_or_escape_returns_from_chat_with_writer(self):
        self.flip(self.linux)
        key = organize(self.linux, "demo", Library.create, "chat", "Example")
        for event in ("esc", "up", "down", "left", "right"):
            with (
                self.subTest(event=event),
                patch.object(picker, "settings", return_value=("codex", None, False)),
                patch.object(picker, "supported", return_value=True),
                patch.object(picker, "keyboard"),
                patch.object(picker, "read_key", side_effect=[event]),
                patch("builtins.input", side_effect=AssertionError("Line buffering in chat")),
                patch.object(Codex, "turn") as provider,
                patch("builtins.print"),
            ):
                picker.project_menu(self.linux, "demo", {}, shared={"key": key})
                provider.assert_not_called()
                self.assertTrue(self.a.rpc("head")["mine"])
                self.assertEqual(Library(self.a).history(key), [])

    def test_editing_and_cancel_in_commands_and_names(self):
        for keys, chat, expected in (
            (["a", "c", "left", "b", "right", "enter"], True, "abc"),
            (["x", "home", "delete", "é", "中", "erase", "enter"], True, "é"),
            (["x", "up", "down", "end", "enter"], True, "x"),
            (["x", "esc", "esc"], True, "/center"),
            (["x", "esc"], False, ""),
            (["up"], False, ""),
            (["paste_start", "a", "enter", "b", "paste_end", "enter"], True, "a b"),
            (["unknown", "tab", "esc"], True, "/center"),
        ):
            with (
                self.subTest(keys=keys),
                patch.object(picker, "read_key", side_effect=keys),
                patch("builtins.print"),
            ):
                self.assertEqual(picker.edit_line(chat), expected)

    def test_cancel_keyboard_approval_does_not_claim(self):
        self.project(self.windows)
        with (
            patch.object(picker, "supported", return_value=True),
            patch.object(picker, "keyboard"),
            patch.object(picker, "read_key", side_effect=["esc"]),
            patch("builtins.print"),
        ):
            toggle(self.windows, "demo", self.head(), picker.read_line)
        self.assertIsNone(self.head()["writer"])

    def test_r_after_completed_refresh_keeps_displayed_intent(self):
        self.flip(self.linux)
        actions = iter(("g", "r", "back"))

        def press(menu):
            action = next(actions)
            # The network result was queued while read_key was waiting for R.
            if action != "r":
                menu.poll()
            if action == "back":
                return action, None
            self.assertTrue(menu.seek(("laptop", "demo")))
            return menu.key(action)

        with (
            patch("hub.picker.threading.Thread.start", lambda thread: thread.run()),
            patch.object(picker, "choose", side_effect=press),
        ):
            picker.menu(self.linux, {"provider": "codex"})
        self.assertIsNone(self.head()["writer"])

    def test_navigation_sequences(self):
        for code in ("[1~", "[7~", "OH", "[H"):
            self.assertEqual(picker.ESCAPES[code], "home")
        for code in ("[4~", "[8~", "OF", "[F"):
            self.assertEqual(picker.ESCAPES[code], "end")
        events = iter("\xe0P\xe0H\xe0M\xe0K\xe0G\xe0O\0<")
        console = SimpleNamespace(kbhit=lambda: True, getwch=events.__next__)
        with (
            patch.object(picker, "os", SimpleNamespace(name="nt")),
            patch.dict(sys.modules, {"msvcrt": console}),
        ):
            self.assertEqual(
                [picker.read_key() for _ in range(7)],
                ["down", "up", "right", "left", "home", "end", "f2"],
            )

    def test_wrong_local_session_never_releases_or_steals(self):
        self.flip(self.linux)
        with patch.object(self.a, "rpc", wraps=self.a.rpc):
            other = Project(self.linux, "demo")
            other.state["session"] = "a" * 32
            other.persist()
            with self.assertRaises(Problem):
                self.flip(self.linux)
        self.assertTrue(self.a.rpc("head")["mine"])

    def test_readiness_requires_approval_and_obeys_busy_fence(self):
        with patch("builtins.input", return_value="n"), patch("builtins.print"):
            self.flip(self.windows)
        self.assertIsNone(self.head()["writer"])
        self.flip(self.linux)
        a = self.project(self.linux)
        a.state["busy"] = "fixture"
        a.persist()
        with self.assertRaises(Problem):
            self.flip(self.linux)
        self.assertTrue(a.rpc("head")["mine"])

    def test_failed_release_keeps_writer(self):
        self.flip(self.linux)
        atomic(self.a.root / "bad.txt", b"password=" + b"x" * 12)
        with self.assertRaises(Problem):
            self.flip(self.linux)
        self.assertTrue(self.a.rpc("head")["mine"])

    def test_library_rename_move_remove_and_cycle_checks(self):
        self.flip(self.linux)
        book = Library(self.a)
        first = book.create("folder", "Planning")
        second = book.create("folder", "Plans", first)
        key = book.create("chat", "One", first)
        with self.assertRaises(Problem):
            book.edit(first, parent=second)
        with self.assertRaises(Problem):
            book.edit(first, remove=True)
        with self.assertRaises(Problem):
            book.create("folder", "PLANS", first)
        with self.assertRaises(Problem):
            book.edit(second, label="\x1b[31m")
        book.edit(key, label="Two", parent=second)
        self.assertEqual(Library(self.a).items[key]["parent"], second)
        book.edit(key, parent="")
        book.edit(second, remove=True)
        self.assertNotIn(second, Library(self.a).items)

    def test_rejected_secret_and_invalid_id_never_published(self):
        self.flip(self.linux)
        book = Library(self.a)
        chat = book.create("chat", "Example")
        with self.assertRaises(Problem):
            book.append(chat, "token=" + "x" * 20, "no")
        self.assertEqual(book.history(chat), [])
        with self.assertRaises(Problem):
            book.history("../outside")

    def test_history_context_is_bounded_and_display_is_safe(self):
        self.flip(self.linux)
        book = Library(self.a)
        key = book.create("chat", "Plan")
        book.append(key, "start" + "x" * (CONTEXT + 4500), "finish\x1b[2J")
        snippet = book.transcript(key, CONTEXT)
        self.assertNotIn("start", snippet)
        self.assertIn("finish", snippet)
        with patch("sys.stdout", new=io.StringIO()) as out:
            book.show(key)
            self.assertNotIn("\x1b", out.getvalue())
            self.assertIn("start", out.getvalue())

    def test_nested_navigation_and_search(self):
        self.flip(self.linux)
        book = Library(self.a)
        first = book.create("folder", "Reports")
        key = book.create("chat", "Spring", first)
        data = self.linux.call("status")
        data["projects"]["demo"]["owned"] = True
        tabs = picker.rows(self.linux, data, {"provider": "codex"})
        menu = Center(tabs, data, {"demo": book.items}, "Connected")
        self.assertTrue(menu.seek(("laptop", "demo", first)))
        menu.key("left")
        self.assertNotIn("Spring", [r.title for r in menu.visible()])
        for k in "/demo spring":
            menu.key(k)
        self.assertEqual(menu.current().value, ("chat", "demo", key))
        menu.key("esc")
        menu.seek(("laptop", "demo", first))
        menu.key("right")
        menu.key("right")
        self.assertEqual(menu.key("r")[0], "r")
        self.assertEqual(menu.key("D")[0], "d")
        self.assertIn("R Unready", menu.frame(110, 27))
        menu.key("left")
        self.assertEqual(menu.current().value, ("folder", "demo", first))
        for w, h in [(27, 9), (48, 14), (80, 21), (125, 32)]:
            frame = re.sub("\x1b\\[[0-9;]*m", "", menu.frame(w, h))
            self.assertTrue(all(len(line) < w for line in frame.splitlines()))
            self.assertLess(len(frame.splitlines()), h)
        menu.key("tab")
        self.assertEqual(menu.tab, 1)

    def test_provider_output_filters_out_internal_events(self):
        import types

        codex = Codex(self.a.root)
        codex.thread = "thread"

        def event(kind, **body):
            return json.dumps({"method": kind, "params": {"threadId": "thread", **body}})

        codex.proc = types.SimpleNamespace(
            stdout=[
                event("item/reasoning/textDelta", delta="internal"),
                event("item/commandExecution/outputDelta", delta="trace"),
                event("item/agentMessage/delta", delta="Hello"),
                event("turn/completed", turn={"status": "completed"}),
            ]
        )
        with patch("builtins.print"):
            self.assertEqual(codex.response(), "completed")
        self.assertEqual(codex.answer, "Hello")
        for provider, events in [
            (
                "claude",
                [
                    {"type": "system", "subtype": "init", "detail": "trace"},
                    {"type": "result", "result": "Hello", "is_error": False},
                ],
            ),
            (
                "opencode",
                [
                    {"type": "step_start", "sessionID": "ses_demo"},
                    {"type": "reasoning", "part": {"text": "internal"}},
                    {"type": "text", "part": {"text": "Hello"}},
                    {"type": "step_finish"},
                ],
            ),
        ]:
            session = CliSession(provider, self.a.root)
            proc = types.SimpleNamespace(stdout="\n".join(map(json.dumps, events)), returncode=0)
            with (
                patch("hub.session.binary", return_value="fake"),
                patch("hub.session.subprocess.run", return_value=proc),
                patch("builtins.print"),
            ):
                session.turn("Question")
            self.assertEqual(session.answer, "Hello")
