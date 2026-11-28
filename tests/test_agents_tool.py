"""tools/agents.py: the shared task board every AI agent reads before editing (AGENTS.md)."""
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("agents_tool", Path(__file__).resolve().parents[1] / "tools/agents.py")
agents = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(agents)


def note(root, slug, body, age_minutes=0):
    path = root / "docs" / f"HANDOFF-{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    stamp = time.time() - age_minutes * 60
    os.utime(path, (stamp, stamp))
    return path


def touch(root, rel, age_minutes=0):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    stamp = time.time() - age_minutes * 60
    os.utime(path, (stamp, stamp))


class ParseTests(unittest.TestCase):
    def test_status_takes_the_earliest_word(self):
        self.assertEqual(agents.status_of("Status: IN PROGRESS (claimed 20:50). Don't edit until it says DONE."),
                         "ACTIVE")
        self.assertEqual(agents.status_of("Status: DONE 21:10 IST, files released"), "DONE")
        self.assertEqual(agents.status_of("Status: STEP 1 DONE, files released"), "DONE")
        self.assertEqual(agents.status_of("**Status:** PAUSED, limit hit"), "PAUSED")
        self.assertEqual(agents.status_of("Status: BLOCKED on the user's MT5 login"), "BLOCKED")
        self.assertEqual(agents.status_of("no status line here"), "UNKNOWN")

    def test_files_line_keeps_comments_out(self):
        text = "Files: app/foo.py, app/bar.py (only bar(), baz()), `web\\src\\App.tsx`, this note\n"
        self.assertEqual(agents.claimed_files(text), ["app/foo.py", "app/bar.py", "web/src/App.tsx"])

    def test_older_notes_list_files_as_bullets(self):
        text = "Claude edits ONLY these files:\n- `app/lease_guard.py` (new)\n- `app/autopilot.py`, only inside `run()`\n" \
               "- this note\n- `SOURCES` gains two names\n"
        self.assertEqual(agents.claimed_files(text), ["app/lease_guard.py", "app/autopilot.py"])

    def test_agent_falls_back_to_title(self):
        self.assertEqual(agents.agent_of("", "Operations work - Codex"), "Codex")
        self.assertEqual(agents.agent_of("Agent: Gemini via agy\n", "anything"), "Gemini via agy")

    def test_glob_and_folder_claims_match(self):
        self.assertTrue(agents.matches("app/auto_trader.py", "app/auto_*.py"))
        self.assertTrue(agents.matches("web/src/pages/AutoTrading.tsx", "web/src/pages/"))
        self.assertFalse(agents.matches("app/autopilot.py", "app/auto_*.py"))


class BoardTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def test_stale_double_claim_and_unclaimed_changes(self):
        touch(self.root, "app/a.py", age_minutes=200)
        touch(self.root, "app/b.py")
        touch(self.root, "app/free.py", age_minutes=5)
        touch(self.root, "app/old.py", age_minutes=60 * 24)
        touch(self.root, "web/dist/index.html")
        note(self.root, "stopped", "# Handoff: x\nAgent: Codex\nStatus: ACTIVE\nFiles: app/a.py\nNext: run tests\n",
             age_minutes=200)
        note(self.root, "working", "# Handoff: y\nAgent: Claude\nStatus: ACTIVE\nFiles: app/b.py, app/a.py\n")
        note(self.root, "finished", "# Handoff: z\nAgent: Kiro\nStatus: DONE, files released\nFiles: app/free.py\n")
        rep = agents.report(self.root, changed=["app/a.py", "app/b.py", "app/free.py", "app/old.py",
                                                "web/dist/index.html", "docs/HANDOFF-working.md"])
        live = {n["slug"]: n for n in rep["live"]}
        self.assertEqual(set(live), {"stopped", "working"})
        self.assertTrue(live["stopped"]["stale"])
        self.assertFalse(live["working"]["stale"])
        self.assertEqual(rep["double"], {"app/a.py": {"docs/HANDOFF-stopped.md", "docs/HANDOFF-working.md"}})
        self.assertEqual([u["path"] for u in rep["unclaimed"]], ["app/free.py"])
        self.assertEqual(rep["unclaimed"][0]["named_in"]["agent"], "Kiro")

    def test_a_claimed_file_counts_as_activity(self):
        touch(self.root, "app/a.py")
        note(self.root, "busy", "# Handoff: x\nStatus: ACTIVE\nFiles: app/a.py\n", age_minutes=300)
        self.assertFalse(agents.report(self.root, changed=[])["live"][0]["stale"])

    def test_check_ignores_done_tasks_and_your_own_note(self):
        note(self.root, "mine", "# Handoff: x\nStatus: ACTIVE\nFiles: app/a.py\n")
        note(self.root, "old", "# Handoff: y\nStatus: DONE\nFiles: app/b.py\n")
        taken, lines = agents.check(self.root, ["app/a.py", "app\\b.py"])
        self.assertTrue(taken)
        self.assertTrue(lines[0].startswith("CLAIMED  app/a.py"))
        self.assertEqual(lines[1], "free     app/b.py")
        taken, _ = agents.check(self.root, ["app/a.py"], note="docs/HANDOFF-mine.md")
        self.assertFalse(taken)

    def test_new_writes_the_template_and_refuses_claimed_files(self):
        note(self.root, "other", "# Handoff: x\nStatus: PAUSED\nFiles: app/a.py\n")
        code, lines = agents.new(self.root, "My Task!", "Codex", "app/a.py, app/c.py", "do it")
        self.assertEqual(code, 1)
        self.assertFalse((self.root / "docs/HANDOFF-my-task.md").exists())
        code, lines = agents.new(self.root, "My Task!", "Codex", "app/c.py (only f(), g())", "do it", "kar do")
        self.assertEqual((code, lines), (0, ["created docs/HANDOFF-my-task.md"]))
        made = agents.load_notes(self.root)
        mine = next(n for n in made if n["slug"] == "my-task")
        self.assertEqual((mine["agent"], mine["status"], mine["files"][0]), ("Codex", "ACTIVE", "app/c.py"))
        self.assertIn('User request: "kar do"', mine["text"])
        self.assertEqual(agents.new(self.root, "my-task", "Codex", "app/d.py", "again")[0], 2)


if __name__ == "__main__":
    unittest.main()
