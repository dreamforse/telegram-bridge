"""Access control for the ozon-bridge MCP channel.

Port of server.ts access-control logic: pairing, allowlists, group policies,
permission-reply detection. State lives in ~/.claude/channels/ozon-bridge/.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

STATE_DIR = Path(
    os.environ.get("OZON_BRIDGE_STATE_DIR", "")
    or Path.home() / ".claude" / "channels" / "ozon-bridge"
)
ACCESS_FILE = STATE_DIR / "access.json"
APPROVED_DIR = STATE_DIR / "approved"
INBOX_DIR = STATE_DIR / "inbox"

# 5 lowercase letters a-z minus 'l'. Case-insensitive for phone autocorrect.
PERMISSION_REPLY_RE = re.compile(r"^\s*(y|yes|n|no)\s+([a-km-z]{5})\s*$", re.IGNORECASE)

# Photo extensions that Telegram shows inline (vs document).
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def _stderr(msg: str) -> None:
    sys.stderr.write(f"ozon-bridge: {msg}\n")
    sys.stderr.flush()


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass
class PendingEntry:
    sender_id: str
    chat_id: str
    created_at: int  # ms
    expires_at: int  # ms
    replies: int = 1


@dataclass
class GroupPolicy:
    require_mention: bool = True
    allow_from: list[str] = field(default_factory=list)


@dataclass
class Access:
    dm_policy: str = "pairing"  # pairing | allowlist | disabled
    allow_from: list[str] = field(default_factory=list)
    groups: dict[str, GroupPolicy] = field(default_factory=dict)
    pending: dict[str, PendingEntry] = field(default_factory=dict)
    mention_patterns: list[str] = field(default_factory=list)
    ack_reaction: str = ""
    reply_to_mode: str = "first"  # off | first | all
    text_chunk_limit: int = 4096
    chunk_mode: str = "length"  # length | newline


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _access_from_dict(d: dict[str, Any]) -> Access:
    groups = {}
    for gid, gp in (d.get("groups") or {}).items():
        groups[gid] = GroupPolicy(
            require_mention=gp.get("requireMention", True),
            allow_from=gp.get("allowFrom", []),
        )
    pending = {}
    for code, p in (d.get("pending") or {}).items():
        pending[code] = PendingEntry(
            sender_id=p.get("senderId", ""),
            chat_id=p.get("chatId", ""),
            created_at=p.get("createdAt", 0),
            expires_at=p.get("expiresAt", 0),
            replies=p.get("replies", 1),
        )
    return Access(
        dm_policy=d.get("dmPolicy", "pairing"),
        allow_from=d.get("allowFrom", []),
        groups=groups,
        pending=pending,
        mention_patterns=d.get("mentionPatterns", []),
        ack_reaction=d.get("ackReaction", ""),
        reply_to_mode=d.get("replyToMode", "first"),
        text_chunk_limit=d.get("textChunkLimit", 4096),
        chunk_mode=d.get("chunkMode", "length"),
    )


def _access_to_dict(a: Access) -> dict[str, Any]:
    groups = {}
    for gid, gp in a.groups.items():
        groups[gid] = {
            "requireMention": gp.require_mention,
            "allowFrom": gp.allow_from,
        }
    pending = {}
    for code, p in a.pending.items():
        pending[code] = {
            "senderId": p.sender_id,
            "chatId": p.chat_id,
            "createdAt": p.created_at,
            "expiresAt": p.expires_at,
            "replies": p.replies,
        }
    d: dict[str, Any] = {
        "dmPolicy": a.dm_policy,
        "allowFrom": a.allow_from,
        "groups": groups,
        "pending": pending,
    }
    if a.mention_patterns:
        d["mentionPatterns"] = a.mention_patterns
    if a.ack_reaction:
        d["ackReaction"] = a.ack_reaction
    if a.reply_to_mode != "first":
        d["replyToMode"] = a.reply_to_mode
    if a.text_chunk_limit != 4096:
        d["textChunkLimit"] = a.text_chunk_limit
    if a.chunk_mode != "length":
        d["chunkMode"] = a.chunk_mode
    return d


# ---------------------------------------------------------------------------
# Load / save
# ---------------------------------------------------------------------------

def default_access() -> Access:
    return Access()


def load_access() -> Access:
    try:
        raw = ACCESS_FILE.read_text(encoding="utf-8")
        return _access_from_dict(json.loads(raw))
    except FileNotFoundError:
        return default_access()
    except Exception:
        # Corrupt file — move aside, start fresh.
        try:
            corrupt = ACCESS_FILE.with_suffix(f".corrupt-{int(time.time() * 1000)}")
            ACCESS_FILE.rename(corrupt)
        except Exception:
            pass
        _stderr("access.json is corrupt, moved aside. Starting fresh.")
        return default_access()


def save_access(a: Access) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = ACCESS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_access_to_dict(a), indent=2) + "\n", encoding="utf-8")
    tmp.replace(ACCESS_FILE)


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------

@dataclass
class GateDeliver:
    action: str = "deliver"
    access: Access = field(default_factory=default_access)


@dataclass
class GateDrop:
    action: str = "drop"


@dataclass
class GatePair:
    action: str = "pair"
    code: str = ""
    is_resend: bool = False


GateResult = GateDeliver | GateDrop | GatePair


def prune_expired(a: Access) -> bool:
    now = int(time.time() * 1000)
    expired = [code for code, p in a.pending.items() if p.expires_at < now]
    for code in expired:
        del a.pending[code]
    return len(expired) > 0


def gate(sender_id: str, chat_id: str, chat_type: str) -> GateResult:
    """Decide whether to deliver, drop, or initiate pairing."""
    access = load_access()
    if prune_expired(access):
        save_access(access)

    if access.dm_policy == "disabled":
        return GateDrop()

    if chat_type == "private":
        if sender_id in access.allow_from:
            return GateDeliver(access=access)
        if access.dm_policy == "allowlist":
            return GateDrop()

        # Pairing mode — check existing pending code for this sender.
        for code, p in access.pending.items():
            if p.sender_id == sender_id:
                if p.replies >= 2:
                    return GateDrop()
                p.replies += 1
                save_access(access)
                return GatePair(code=code, is_resend=True)

        # Cap pending at 3.
        if len(access.pending) >= 3:
            return GateDrop()

        code = secrets.token_hex(3)  # 6 hex chars
        now = int(time.time() * 1000)
        access.pending[code] = PendingEntry(
            sender_id=sender_id,
            chat_id=chat_id,
            created_at=now,
            expires_at=now + 60 * 60 * 1000,  # 1h
        )
        save_access(access)
        return GatePair(code=code, is_resend=False)

    if chat_type in ("group", "supergroup"):
        policy = access.groups.get(chat_id)
        if not policy:
            return GateDrop()
        if policy.allow_from and sender_id not in policy.allow_from:
            return GateDrop()
        # Note: mention check requires bot_username and message entities,
        # handled in the server layer before calling gate().
        return GateDeliver(access=access)

    return GateDrop()


def assert_allowed_chat(chat_id: str) -> None:
    """Raise if chat_id is not in the allowlist (outbound gate)."""
    access = load_access()
    if chat_id in access.allow_from:
        return
    if chat_id in access.groups:
        return
    raise ValueError(f"chat {chat_id} is not allowlisted")


def assert_sendable(filepath: str) -> None:
    """Refuse to send channel state files (except inbox contents)."""
    try:
        real = Path(filepath).resolve()
        state_real = STATE_DIR.resolve()
    except Exception:
        return
    inbox = state_real / "inbox"
    if str(real).startswith(str(state_real) + os.sep) and not str(real).startswith(
        str(inbox) + os.sep
    ):
        raise ValueError(f"refusing to send channel state: {filepath}")


# ---------------------------------------------------------------------------
# Approval polling
# ---------------------------------------------------------------------------

def check_approvals() -> list[str]:
    """Return sender IDs that have been approved (files in approved/ dir)."""
    try:
        files = list(APPROVED_DIR.iterdir())
    except Exception:
        return []
    approved: list[str] = []
    for f in files:
        approved.append(f.name)
        try:
            f.unlink()
        except Exception:
            pass
    return approved


# ---------------------------------------------------------------------------
# Text splitting (ported from bot.py)
# ---------------------------------------------------------------------------

MAX_CHUNK_LIMIT = 4096


def split_text(text: str, *, limit: int = MAX_CHUNK_LIMIT) -> list[str]:
    """Split long text into chunks compatible with Telegram limits."""
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, limit)
        if split_at == -1 or split_at < int(limit * 0.6):
            split_at = limit
        chunk = remaining[:split_at].rstrip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].lstrip("\n")
        if not remaining:
            break

    return chunks if chunks else [text[:limit]]


def safe_filename(s: Optional[str]) -> Optional[str]:
    """Sanitize user-controlled filenames."""
    if not s:
        return None
    return re.sub(r"[<>\[\]\r\n;]", "_", s)
