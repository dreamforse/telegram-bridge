"""Access-control / security tests for the ozon-bridge channel.

Proves a non-allowlisted Telegram user CANNOT: run privileged commands
(/stop /sess /reload), inject messages into the paired session, or promote
themselves into the allowlist. Runs fully offline in an isolated state dir.

    python test_access.py
"""
import asyncio
import json
import logging
import os
import sys
import tempfile
import types
import unittest

# Isolate ALL channel state + satisfy the import-time token check BEFORE import.
_TMP = tempfile.mkdtemp(prefix="ozon_sec_")
os.environ["OZON_BRIDGE_STATE_DIR"] = _TMP
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456:DUMMY_FOR_IMPORT_ONLY")
os.environ.setdefault("TELEGRAM_PROXY", "http://127.0.0.1:10809")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mcp_access as acc   # noqa: E402
import mcp_server as srv   # noqa: E402

OWNER = "111111111"
STRANGER = "999000111"
ATTACKER2 = "555000222"


def seed(policy="pairing", allow=(OWNER,)):
    acc.save_access(acc.Access(dm_policy=policy, allow_from=list(allow)))


def msg(uid, text="", chat_type="private", chat_id=None):
    sent = []

    async def answer(t, **k):
        sent.append(t)

    m = types.SimpleNamespace()
    m.chat = types.SimpleNamespace(type=chat_type, id=int(chat_id or uid))
    m.from_user = types.SimpleNamespace(id=int(uid), username="x")
    m.text = text
    m.caption = None
    m.answer = answer
    m._sent = sent
    return m


def run(coro):
    return asyncio.run(coro)


class TestOwnerGating(unittest.TestCase):
    def setUp(self):
        seed()
        self.flag = acc.STATE_DIR / "stop.flag"
        if self.flag.exists():
            self.flag.unlink()

    def test_is_owner(self):
        self.assertTrue(srv._is_owner(msg(OWNER)))
        self.assertFalse(srv._is_owner(msg(STRANGER)))
        # allowlisted owner in a group is still not "owner" for privileged cmds
        self.assertFalse(srv._is_owner(msg(OWNER, chat_type="supergroup")))

    def test_stop_command_owner_only(self):
        run(srv.cmd_stop(msg(STRANGER)))
        self.assertFalse(self.flag.exists(), "stranger must not set stop flag")
        run(srv.cmd_stop(msg(OWNER)))
        self.assertTrue(self.flag.exists(), "owner sets stop flag")

    def test_sess_and_reload_owner_only(self):
        for handler in (srv.cmd_sess, srv.cmd_reload):
            m = msg(STRANGER)
            run(handler(m))
            self.assertEqual(m._sent, [], "stranger gets no response/side effect")
        m = msg(OWNER)
        run(srv.cmd_reload(m))
        self.assertEqual(len(m._sent), 1, "owner gets a response")


    def test_only_a_delivered_message_clears_stop(self):
        async def nothing(*a, **k):
            pass

        kept = srv.emit_channel, srv.bot
        srv.emit_channel = nothing
        srv.bot = types.SimpleNamespace(send_chat_action=nothing,
                                        set_message_reaction=nothing)
        try:
            for uid, kind, left in ((STRANGER, "private", True),
                                    (STRANGER, "supergroup", True),
                                    (OWNER, "private", False)):
                self.flag.write_text("1")
                m = msg(uid, "hi", kind)
                m.date = m.message_id = m.message_thread_id = None
                m.is_topic_message = False
                run(srv._handle_inbound(m, "hi"))
                self.assertEqual(self.flag.exists(), left)
        finally:
            srv.emit_channel, srv.bot = kept


class TestInboundGate(unittest.TestCase):
    def test_stranger_not_delivered_in_pairing(self):
        seed("pairing")
        g = acc.gate(STRANGER, STRANGER, "private")
        self.assertNotEqual(g.action, "deliver")
        self.assertEqual(g.action, "pair")

    def test_owner_delivered(self):
        seed("pairing")
        self.assertEqual(acc.gate(OWNER, OWNER, "private").action, "deliver")

    def test_stranger_dropped_in_allowlist(self):
        seed("allowlist")
        self.assertEqual(acc.gate(STRANGER, STRANGER, "private").action, "drop")

    def test_unknown_group_dropped(self):
        seed("pairing")
        self.assertEqual(acc.gate(STRANGER, "-100", "supergroup").action, "drop")


class TestNoPrivilegeEscalation(unittest.TestCase):
    def test_pairing_spam_never_self_approves(self):
        seed("pairing")
        before = set(acc.load_access().allow_from)
        for _ in range(3):
            acc.gate(STRANGER, STRANGER, "private")
        acc.gate(ATTACKER2, ATTACKER2, "private")
        after = set(acc.load_access().allow_from)
        self.assertEqual(before, after, "pairing must not touch the allowlist")
        self.assertNotIn(STRANGER, after)

    def test_pending_is_capped(self):
        seed("pairing")
        for i in range(6):
            acc.gate(str(700000 + i), str(700000 + i), "private")
        self.assertLessEqual(len(acc.load_access().pending), 3,
                             "pending pairing codes bounded (DoS guard)")


class TestOutboundGuard(unittest.TestCase):
    def test_cannot_send_to_non_allowlisted_chat(self):
        seed("pairing")
        with self.assertRaises(ValueError):
            acc.assert_allowed_chat("999")
        self.assertIsNone(acc.assert_allowed_chat(OWNER))

    def test_cannot_exfiltrate_state_files(self):
        # sending a channel state file (e.g. .env, access.json) must be refused
        with self.assertRaises(ValueError):
            acc.assert_sendable(str(acc.STATE_DIR / ".env"))
        with self.assertRaises(ValueError):
            acc.assert_sendable(str(acc.STATE_DIR / "access.json"))
        # inbox attachments are allowed
        acc.assert_sendable(str(acc.STATE_DIR / "inbox" / "photo.jpg"))

    def test_reply_stays_in_its_topic(self):
        seed()
        seen = []

        async def send(*a, **k):
            seen.append(k)

        photo = acc.STATE_DIR / "inbox" / "a.png"
        photo.parent.mkdir(exist_ok=True)
        photo.write_bytes(b"x")
        kept, srv.bot = srv.bot, types.SimpleNamespace(
            send_message=send, send_photo=send)
        try:
            run(srv._handle_reply({"chat_id": OWNER, "text": "hi",
                                   "message_thread_id": "7",
                                   "files": [str(photo)]}))
        finally:
            srv.bot = kept
        self.assertEqual(seen, [{"message_thread_id": 7}] * 2)


class TestNoSecretsInLogs(unittest.TestCase):
    def test_token_and_proxy_password_are_hidden(self):
        url = "https://api.telegram.org/file/bot%s/a.jpg" % srv.TOKEN
        try:
            raise RuntimeError("404 " + url)
        except RuntimeError:
            record = logging.LogRecord(
                "x", logging.ERROR, "", 0, "proxy %s",
                ("http://user:pa55@host:1",), sys.exc_info())
        text = srv._SafeFormatter("%(message)s").format(record)
        self.assertNotIn(srv.TOKEN, text)
        self.assertNotIn("pa55", text)
        self.assertIn("host:1", text)

    def test_import_opens_no_log_file(self):
        self.assertFalse((acc.STATE_DIR / "debug.log").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
