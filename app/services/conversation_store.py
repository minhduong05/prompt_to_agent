"""Lưu yêu cầu hiện hành và lịch sử hội thoại trong SQLite."""

import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import ConversationProfileResponse


class ConversationStoreError(Exception):
    pass


class ConversationConflictError(Exception):
    pass


@dataclass(frozen=True)
class ConversationState:
    revision: int
    requirements: ParsedRequirements
    assistant_message: str | None
    history: tuple[ChatMessage, ...] = ()
    history_truncated: bool = False


class ConversationStore:
    def __init__(self, path: Path):
        self.path = Path(__file__).resolve().parents[2] / path

    @contextmanager
    def _connect(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as connection, connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS conversations (
                        id TEXT PRIMARY KEY,
                        revision INTEGER NOT NULL,
                        requirements TEXT NOT NULL,
                        assistant_message TEXT
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS conversation_turns (
                        conversation_id TEXT NOT NULL,
                        revision INTEGER NOT NULL,
                        user_message TEXT NOT NULL,
                        assistant_reply TEXT,
                        PRIMARY KEY (conversation_id, revision)
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS turn_leases (
                        conversation_id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at REAL NOT NULL
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS turn_responses (
                        conversation_id TEXT NOT NULL, request_key TEXT NOT NULL,
                        revision INTEGER NOT NULL, response TEXT NOT NULL,
                        PRIMARY KEY (conversation_id, request_key)
                    )
                """)
                yield connection
        except (OSError, sqlite3.Error, ValidationError) as exc:
            raise ConversationStoreError("Không thể truy cập dữ liệu hội thoại.") from exc

    def check_ready(self) -> None:
        """Xác minh schema và quyền ghi, không lưu hội thoại thăm dò."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("SELECT id, revision, requirements, assistant_message FROM conversations LIMIT 0")
            db.execute("SELECT conversation_id, revision, user_message, assistant_reply FROM conversation_turns LIMIT 0")
            db.execute("SELECT conversation_id, request_key, revision, response FROM turn_responses LIMIT 0")
            db.execute("SELECT conversation_id, owner, expires_at FROM turn_leases LIMIT 0")
            db.execute("DELETE FROM turn_leases WHERE 0")
            db.rollback()

    def reserve(self, conversation_id: str, owner: str, ttl: float, message: str,
                request_key: str | None) -> ConversationProfileResponse | None:
        """Chỉ giữ khóa ghi trong lúc kiểm tra lượt cũ và đặt chỗ, không giữ khi gọi model."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if request_key is not None:
                cached = db.execute("""
                    SELECT t.user_message, r.response FROM turn_responses r
                    JOIN conversation_turns t USING(conversation_id, revision)
                    WHERE r.conversation_id = ? AND r.request_key = ?
                """, (conversation_id, request_key)).fetchone()
                if cached:
                    if cached[0] != message:
                        raise ConversationConflictError("Idempotency-Key đã được dùng cho nội dung khác.")
                    return ConversationProfileResponse.model_validate_json(cached[1])
            now = time.time()
            result = db.execute("""
                INSERT INTO turn_leases (conversation_id, owner, expires_at) VALUES (?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET owner=excluded.owner, expires_at=excluded.expires_at
                WHERE turn_leases.expires_at <= ?
            """, (conversation_id, owner, now + ttl, now))
            if result.rowcount != 1:
                raise ConversationConflictError("Hội thoại đang xử lý một lượt khác. Vui lòng thử lại sau.")

    def release(self, conversation_id: str, owner: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM turn_leases WHERE conversation_id = ? AND owner = ?", (conversation_id, owner))

    def load(self, conversation_id: str, *, max_history_chars: int | None = None) -> ConversationState | None:
        with self._connect() as connection:
            connection.execute("BEGIN")
            row = connection.execute(
                "SELECT revision, requirements, assistant_message FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if row is None:
                return None
            revision, requirements, assistant_message = row
            turns = connection.execute(
                """SELECT user_message, assistant_reply FROM conversation_turns
                   WHERE conversation_id = ? ORDER BY revision DESC""",
                (conversation_id,),
            )
            # Đọc từ lượt mới nhất để có thể dừng sớm. Parser tính tiếp phần JSON và prompt.
            history = []
            truncated = False
            for user_message, reply in turns:
                if max_history_chars is not None:
                    max_history_chars -= len(user_message) + len(reply or "")
                    if max_history_chars < 0:
                        truncated = True
                        break
                if reply is not None:
                    history.append(ChatMessage("assistant", reply))
                history.append(ChatMessage("user", user_message))
            return ConversationState(
                revision, ParsedRequirements.model_validate_json(requirements), assistant_message,
                tuple(reversed(history)), truncated,
            )

    def save(
        self, conversation_id: str, state: ConversationState, *,
        user_message: str, assistant_reply: str | None = None,
        owner: str | None = None, request_key: str | None = None,
        response: ConversationProfileResponse | None = None,
    ) -> None:
        """Lưu snapshot, lịch sử và phản hồi gửi lại trong cùng một transaction.

        Kiểm tra owner ngăn lượt đã bị thay thế ghi muộn. Điều kiện revision
        ngăn ghi đè trạng thái nếu hội thoại đã tiến thêm trong lúc chờ LLM.
        Khi có lỗi, SQLite rollback cả thao tác xóa chỗ đã đặt.
        """
        requirements = state.requirements.model_dump_json()
        with self._connect() as connection:
            if owner is not None:
                deleted = connection.execute(
                    "DELETE FROM turn_leases WHERE conversation_id = ? AND owner = ?", (conversation_id, owner),
                )
                if deleted.rowcount != 1:
                    raise ConversationConflictError("Lượt xử lý đã được thay thế.")
            if state.revision == 1:
                result = connection.execute(
                    "INSERT INTO conversations VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING",
                    (conversation_id, state.revision, requirements, state.assistant_message),
                )
            else:
                result = connection.execute(
                    """UPDATE conversations SET revision = ?, requirements = ?, assistant_message = ?
                       WHERE id = ? AND revision = ?""",
                    (state.revision, requirements, state.assistant_message, conversation_id, state.revision - 1),
                )
            if result.rowcount != 1:
                raise ConversationConflictError("Hội thoại vừa được cập nhật bởi một lượt khác.")
            connection.execute(
                """INSERT INTO conversation_turns (conversation_id, revision, user_message, assistant_reply)
                   VALUES (?, ?, ?, ?)""",
                (conversation_id, state.revision, user_message, assistant_reply),
            )
            if request_key is not None:
                if response is None or response.revision != state.revision or response.conversation_id != conversation_id:
                    raise ConversationStoreError("Phản hồi không khớp lượt cần lưu.")
                connection.execute(
                    "INSERT INTO turn_responses (conversation_id, request_key, revision, response) VALUES (?, ?, ?, ?)",
                    (conversation_id, request_key, state.revision, response.model_dump_json()),
                )
