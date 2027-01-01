"""Lightweight tests for learner, memory_store, and browser_tools (stdlib unittest)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Jarvis"))

import browser_tools  # noqa: E402
import learner  # noqa: E402
import memory_store  # noqa: E402


class TestEnhancements(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_home = os.environ.get("JARVIS_HOME")
        os.environ["JARVIS_HOME"] = self._tmp.name

    def tearDown(self) -> None:
        if self._old_home is None:
            os.environ.pop("JARVIS_HOME", None)
        else:
            os.environ["JARVIS_HOME"] = self._old_home
        self._tmp.cleanup()

    def test_learner_aliases_habits_and_report(self) -> None:
        corr = learner.parse_correction("correction: note pad means notepad")
        self.assertEqual(corr, ("note pad", "notepad"))
        msg = learner.learn_correction(*corr)
        self.assertIn("notepad", msg)
        self.assertEqual(learner.apply_aliases("open note pad"), "open notepad")

        (Path(self._tmp.name) / "habits.json").write_text(
            '{"legacy_dict": {"count": 4}, "broken_dict": {"foo": "bar"}}',
            encoding="utf-8",
        )
        learner.record_command("time")
        learner.record_command("time")
        learner.record_miss("unknown phrase")
        report = learner.improve_report()
        self.assertIn("legacy_dict (4x)", report)
        self.assertIn("time (2x)", report)
        self.assertIn("Learned corrections: 1.", report)
        self.assertIn("unknown phrase (1x)", report)

    def test_memory_store_save_search_forget(self) -> None:
        memory_store.save_fact("My coffee order is black americano")
        memory_store.save_fact("My sister lives in Pune")
        hits = memory_store.search_facts("what is my coffee order")
        self.assertEqual(hits[0], "My coffee order is black americano")
        msg = memory_store.forget_fact("americano")
        self.assertIn("1", msg)
        self.assertEqual(memory_store.search_facts("coffee"), [])

    def test_browser_tools_rejects_invalid_domain(self) -> None:
        self.assertIn("Invalid website", browser_tools.open_url("not a domain"))


if __name__ == "__main__":
    unittest.main()
