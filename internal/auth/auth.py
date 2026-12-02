"""User authentication: bcrypt passwords, JWT tokens, MongoDB-backed users."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from internal.common.utils import iso_utc, utcnow

log = logging.getLogger(__name__)

TOKEN_TTL = timedelta(days=7)


class AuthError(Exception):
    """Authentication or storage error with a user-safe message."""


class Auth:
    def __init__(self, uri: str, database: str, jwt_secret: str) -> None:
        if not jwt_secret:
            raise AuthError("JWT_SECRET environment variable required")
        self._client = MongoClient(uri, serverSelectionTimeoutMS=10000)
        self._client.admin.command("ping")
        self.db = self._client[database]
        self._users = self.db["users"]
        self._logs = self.db["request_logs"]
        self._secret = jwt_secret
        self._ensure_indexes()

    def close(self) -> None:
        self._client.close()

    def _ensure_indexes(self) -> None:
        self._users.create_index("username", unique=True)
        self._users.create_index("email", unique=True)
        self._logs.create_index([("username", 1), ("created_at", -1)])

    # ------------------------------------------------------------- accounts
    def signup(self, username: str, email: str, password: str) -> str:
        username = username.strip()
        email = email.strip()
        if not username or not email:
            raise AuthError("username, email and password required")
        if len(password) < 6:
            raise AuthError("password must be at least 6 characters")

        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        try:
            self._users.insert_one(
                {
                    "username": username,
                    "email": email,
                    "password": password_hash,
                    "created_at": utcnow(),
                }
            )
        except DuplicateKeyError:
            raise AuthError("username or email already exists") from None
        except PyMongoError as exc:
            raise AuthError(f"insert user: {exc}") from exc
        return self._generate_token(username)

    def login(self, username: str, password: str) -> str:
        try:
            user = self._users.find_one({"username": username})
        except PyMongoError as exc:
            raise AuthError(f"database error: {exc}") from exc
        if not user:
            raise AuthError("invalid credentials")
        stored = str(user.get("password") or "").encode("utf-8")
        if not stored or not bcrypt.checkpw(password.encode("utf-8"), stored):
            raise AuthError("invalid credentials")
        return self._generate_token(username)

    # --------------------------------------------------------------- tokens
    def validate_token(self, token: str) -> str:
        try:
            payload = jwt.decode(token, self._secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            raise AuthError("invalid or expired token") from None
        username = payload.get("sub")
        if not isinstance(username, str) or not username:
            raise AuthError("invalid token subject")
        return username

    def _generate_token(self, username: str) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "sub": username,
            "iat": int(now.timestamp()),
            "exp": int((now + TOKEN_TTL).timestamp()),
        }
        return jwt.encode(payload, self._secret, algorithm="HS256")

    # --------------------------------------------------------------- logging
    def log_request(
        self,
        username: str,
        method: str,
        tool_name: str = "",
        server_name: str = "",
        status: str = "success",
        error: str = "",
        latency_ms: float = 0.0,
    ) -> None:
        try:
            self._logs.insert_one(
                {
                    "username": username,
                    "method": method,
                    "tool_name": tool_name,
                    "server_name": server_name,
                    "status": status,
                    "error": error,
                    "latency_ms": round(latency_ms, 2),
                    "created_at": utcnow(),
                }
            )
        except PyMongoError as exc:  # logging must never break a request
            log.warning("failed to write request log: %s", exc)

    def recent_logs(self, limit: int, username: str = "") -> list[dict[str, Any]]:
        query = {"username": username} if username else {}
        try:
            cursor = (
                self._logs.find(query)
                .sort("created_at", -1)
                .limit(limit)
            )
            logs: list[dict[str, Any]] = []
            for doc in cursor:
                doc["_id"] = str(doc["_id"])
                doc["created_at"] = iso_utc(doc.get("created_at"))
                logs.append(doc)
            return logs
        except PyMongoError as exc:
            log.warning("failed to read logs: %s", exc)
            return []

    def get_request_stats(self, username: str = "") -> dict[str, Any]:
        stats: dict[str, Any] = {
            "total_requests": 0,
            "success_count": 0,
            "error_count": 0,
            "avg_latency_ms": 0,
            "requests_by_tool": {},
            "requests_by_server": {},
        }
        match = {"username": username} if username else {}
        pipeline = [
            {"$match": match},
            {
                "$facet": {
                    "totals": [
                        {
                            "$group": {
                                "_id": None,
                                "total_requests": {"$sum": 1},
                                "success_count": {
                                    "$sum": {
                                        "$cond": [{"$eq": ["$status", "success"]}, 1, 0]
                                    }
                                },
                                "error_count": {
                                    "$sum": {"$cond": [{"$eq": ["$status", "error"]}, 1, 0]}
                                },
                                "avg_latency_ms": {"$avg": "$latency_ms"},
                            }
                        }
                    ],
                    "by_tool": [
                        {"$match": {"tool_name": {"$nin": ["", None]}}},
                        {"$group": {"_id": "$tool_name", "count": {"$sum": 1}}},
                    ],
                    "by_server": [
                        {"$match": {"server_name": {"$nin": ["", None]}}},
                        {"$group": {"_id": "$server_name", "count": {"$sum": 1}}},
                    ],
                }
            },
        ]
        try:
            result = list(self._logs.aggregate(pipeline))
        except PyMongoError as exc:
            log.warning("failed to aggregate stats: %s", exc)
            return stats

        if not result:
            return stats
        row = result[0]
        totals = (row.get("totals") or [{}])[0]
        stats["total_requests"] = int(totals.get("total_requests") or 0)
        stats["success_count"] = int(totals.get("success_count") or 0)
        stats["error_count"] = int(totals.get("error_count") or 0)
        stats["avg_latency_ms"] = round(float(totals.get("avg_latency_ms") or 0), 2)
        stats["requests_by_tool"] = {
            str(item["_id"]): int(item["count"]) for item in row.get("by_tool") or []
        }
        stats["requests_by_server"] = {
            str(item["_id"]): int(item["count"]) for item in row.get("by_server") or []
        }
        return stats
