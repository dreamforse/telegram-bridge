import unittest
import hub


class T(unittest.TestCase):
    def test_redact(self):
        tok = "1234567890:" + "A" * 35
        self.assertNotIn(tok, hub.redact("x " + tok))
        self.assertEqual(hub.redact("PASSWORD=qwerty123 ok"), "PASSWORD=*** ok")
        self.assertEqual(hub.redact("обычный текст: 12:30"), "обычный текст: 12:30")

    def test_split_keeps_fences(self):
        parts = hub.split_md("intro\n```py\n" + "x = 1\n" * 50 + "```\nend\n", 100)
        self.assertTrue(len(parts) > 1)
        for p in parts:
            self.assertEqual(p.count("```") % 2, 0)

    def test_split_long_line_loses_nothing(self):
        self.assertEqual("".join(hub.split_md("a" * 250, 100)), "a" * 250)

    def test_parse(self):
        a = {"type": "assistant", "message": {"stop_reason": "end_turn", "content": [
            {"type": "text", "text": "ок"}, {"type": "tool_use", "name": "Bash", "input": {"description": "List"}}]}}
        self.assertEqual(hub.parse_entry(a), [("text", "ок", True), ("tool", "⚙️ Bash: List")])
        self.assertEqual(hub.parse_entry(dict(a, isSidechain=True)), [])
        u = lambda c: hub.parse_entry({"type": "user", "message": {"content": c}})
        self.assertEqual(u("привет"), [("user", "привет")])
        self.assertEqual(u("<task-notification>"), [])
        self.assertEqual(u([{"type": "tool_result"}]), [])

    def test_synthetic_line_is_hidden(self):
        self.assertEqual(hub.parse_entry({"type": "assistant", "message": {
            "content": [{"type": "text", "text": "No response requested."}]}}), [])

    def test_state(self):
        self.assertTrue(hub.is_busy({"pid": 1, "status": "busy"}))
        for r in (None, {}, {"pid": None, "status": "busy"}, {"pid": 1, "status": "idle"}, {"pid": 1, "status": "waiting"}):
            self.assertFalse(hub.is_busy(r))

    def test_merge_flags(self):
        f = hub.merge_flags(["-n", "x", "--model", "haiku", "--agent", "a"], {"mode": "auto"})
        self.assertEqual(f, ["--agent", "a", "--model", "haiku", "--permission-mode", "auto"])
        self.assertEqual(hub.merge_flags(["--dangerously-skip-permissions"], {"model": "opus"}),
                         ["--model", "opus", "--permission-mode", "bypassPermissions"])
        self.assertEqual(hub.merge_flags(["--permission-mode", "bypassPermissions"], {"mode": "auto"}),
                         ["--permission-mode", "auto"])

    def test_open_questions(self):
        import json
        ask = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1",
              "name": "AskUserQuestion", "input": {"questions": [{"question": "q"}]}}]}}).encode()
        done = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}}).encode()
        self.assertEqual(hub.open_questions([ask]), ("t1", [{"question": "q"}]))
        self.assertEqual(hub.open_questions([ask, done]), (None, None))

    def test_copy_detection(self):
        self.assertEqual(hub.spawned_id("note: started a copy as 355449e7\nbackgrounded · 355449e7\n"), "355449e7")
        self.assertIsNone(hub.spawned_id("error"))


if __name__ == "__main__":
    unittest.main()
