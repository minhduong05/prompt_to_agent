"""Lưu yêu cầu hiện hành và lịch sử hội thoại trong SQLite."""

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage
from app.schemas.requirements import ParsedRequirements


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
                yield connection
        except (OSError, sqlite3.Error, ValidationError) as exc:
            raise ConversationStoreError("Không thể truy cập dữ liệu hội thoại.") from exc

    def load(self, conversation_id: str) -> ConversationState | None:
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
                   WHERE conversation_id = ? ORDER BY revision""",
                (conversation_id,),
            )
            history = []
            for user_message, reply in turns:
                history.append(ChatMessage("user", user_message))
                if reply is not None:
                    history.append(ChatMessage("assistant", reply))
            return ConversationState(
                revision, ParsedRequirements.model_validate_json(requirements), assistant_message, tuple(history),
            )

    def save(
        self, conversation_id: str, state: ConversationState, *,
        user_message: str, assistant_reply: str | None = None,
    ) -> None:
        requirements = state.requirements.model_dump_json()
        with self._connect() as connection:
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
