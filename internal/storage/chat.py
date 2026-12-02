"""MongoDB-backed chat sessions and messages."""

from __future__ import annotations

import logging
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database
from pymongo.errors import PyMongoError

from internal.common.models import ChatMessage, ChatSession
from internal.common.utils import utcnow

log = logging.getLogger(__name__)


class ChatStore:
    def __init__(self, db: Database) -> None:
        self._sessions = db["chat_sessions"]
        self._messages = db["chat_messages"]
        try:
            self._sessions.create_index([("username", 1), ("updated_at", -1)])
            self._messages.create_index([("session_id", 1), ("created_at", 1)])
        except PyMongoError as exc:
            log.warning("failed to create chat indexes: %s", exc)

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _oid(session_id: str) -> ObjectId | None:
        try:
            return ObjectId(session_id)
        except (InvalidId, TypeError, ValueError):
            return None

    # -------------------------------------------------------------- sessions
    def create_session(self, username: str, title: str) -> ChatSession:
        now = utcnow()
        oid = ObjectId()
        self._sessions.insert_one(
            {
                "_id": oid,
                "username": username,
                "title": title,
                "created_at": now,
                "updated_at": now,
            }
        )
        return ChatSession(
            id=str(oid),
            username=username,
            title=title,
            created_at=now,
            updated_at=now,
        )

    def list_sessions(self, username: str) -> list[ChatSession]:
        cursor = self._sessions.find({"username": username}).sort("updated_at", -1)
        return [_doc_to_session(doc) for doc in cursor]

    def get_session(self, session_id: str, username: str) -> ChatSession | None:
        oid = self._oid(session_id)
        if oid is None:
            return None
        doc = self._sessions.find_one({"_id": oid, "username": username})
        return _doc_to_session(doc) if doc else None

    def delete_session(self, session_id: str, username: str) -> bool:
        oid = self._oid(session_id)
        if oid is None:
            return False
        result = self._sessions.delete_one({"_id": oid, "username": username})
        self._messages.delete_many({"session_id": str(oid)})
        return result.deleted_count > 0

    def update_session_title(self, session_id: str, username: str, title: str) -> bool:
        oid = self._oid(session_id)
        if oid is None:
            return False
        result = self._sessions.update_one(
            {"_id": oid, "username": username},
            {"$set": {"title": title, "updated_at": utcnow()}},
        )
        return result.matched_count > 0

    # -------------------------------------------------------------- messages
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
    ) -> bool:
        oid = self._oid(session_id)
        if oid is None:
            return False
        now = utcnow()
        self._messages.insert_one(
            {
                "session_id": str(oid),
                "role": role,
                "content": content,
                "meta": meta,
                "created_at": now,
            }
        )
        self._sessions.update_one({"_id": oid}, {"$set": {"updated_at": now}})
        return True

    def get_messages(self, session_id: str) -> list[ChatMessage]:
        oid = self._oid(session_id)
        if oid is None:
            return []
        cursor = self._messages.find({"session_id": str(oid)}).sort("created_at", 1)
        return [_doc_to_message(doc) for doc in cursor]

    def get_recent_messages(self, session_id: str, limit: int) -> list[ChatMessage]:
        oid = self._oid(session_id)
        if oid is None:
            return []
        cursor = (
            self._messages.find({"session_id": str(oid)})
            .sort("created_at", -1)
            .limit(limit)
        )
        messages = [_doc_to_message(doc) for doc in cursor]
        messages.reverse()
        return messages


def _doc_to_session(doc: dict[str, Any]) -> ChatSession:
    return ChatSession(
        id=str(doc.get("_id") or ""),
        username=str(doc.get("username") or ""),
        title=str(doc.get("title") or ""),
        created_at=doc.get("created_at") or utcnow(),
        updated_at=doc.get("updated_at") or utcnow(),
    )


def _doc_to_message(doc: dict[str, Any]) -> ChatMessage:
    meta = doc.get("meta")
    return ChatMessage(
        role=str(doc.get("role") or ""),
        content=str(doc.get("content") or ""),
        created_at=doc.get("created_at") or utcnow(),
        meta=meta if isinstance(meta, dict) else None,
    )
