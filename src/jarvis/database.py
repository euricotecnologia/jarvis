from __future__ import annotations

import asyncio
import functools
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager

from jarvis.config import ProviderConfig
from jarvis.errors import DatabaseUnavailable
from jarvis.models import Appointment, Contact, Message, Routine, Schedule, Server

# Backoff quando o SO/antivirus bloqueia a escrita momentaneamente.
_RETRY_DELAYS = (0.15, 0.4, 0.9, 1.8)
_TRANSIENT = ("disk i/o error", "database is locked", "database is busy")


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

INSERT INTO schema_version(version)
SELECT 1
WHERE NOT EXISTS (SELECT 1 FROM schema_version);

CREATE TABLE IF NOT EXISTS providers (
    name TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    model TEXT NOT NULL,
    base_url TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('system', 'developer', 'user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    importance REAL NOT NULL DEFAULT 0.5,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tool_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    tool_name TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT,
    requires_confirmation INTEGER NOT NULL DEFAULT 0,
    confirmed_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS routines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    steps_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    routine_id INTEGER NOT NULL UNIQUE REFERENCES routines(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'once',
    run_at TEXT,
    time_of_day TEXT,
    weekday INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    birthday TEXT,
    notes TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT,
    location TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    contact_id INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
    reminder_minutes INTEGER NOT NULL DEFAULT 15,
    reminded_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_appointments_start ON appointments(start_at);

CREATE TABLE IF NOT EXISTS servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias TEXT NOT NULL UNIQUE,
    host TEXT NOT NULL,
    user TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 22,
    auth TEXT NOT NULL DEFAULT 'key',
    key_path TEXT NOT NULL DEFAULT '',
    password_enc TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    api_key TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    system_prompt TEXT NOT NULL DEFAULT '',
    temperature REAL NOT NULL DEFAULT 0.7,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS communication_agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    age TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    model_id INTEGER,
    model_name TEXT NOT NULL DEFAULT '',
    tone TEXT NOT NULL DEFAULT '',
    formality TEXT NOT NULL DEFAULT '',
    emoji_level TEXT NOT NULL DEFAULT 'Normal',
    response_style TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'Português (Brasil)',
    job_description TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '[]',
    company_name TEXT NOT NULL DEFAULT '',
    company_segment TEXT NOT NULL DEFAULT '',
    company_description TEXT NOT NULL DEFAULT '',
    company_products TEXT NOT NULL DEFAULT '',
    company_target_audience TEXT NOT NULL DEFAULT '',
    company_regions TEXT NOT NULL DEFAULT '',
    company_business_hours TEXT NOT NULL DEFAULT '',
    company_payment_methods TEXT NOT NULL DEFAULT '',
    company_policies TEXT NOT NULL DEFAULT '',
    company_info TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    key TEXT NOT NULL,
    content TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 1.0,
    access_count INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'chat',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_behavior_profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feature TEXT NOT NULL UNIQUE,
    value TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 1.0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_behavior_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_type TEXT NOT NULL,
    action_payload TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assistant_persona (
    id INTEGER PRIMARY KEY DEFAULT 1,
    name TEXT NOT NULL DEFAULT 'Jarvis',
    personality TEXT NOT NULL DEFAULT 'Prestativo e Amigável',
    tone TEXT NOT NULL DEFAULT 'Natural',
    accent TEXT NOT NULL DEFAULT 'Português (Brasil)',
    tts_voice TEXT NOT NULL DEFAULT '',
    tts_rate INTEGER NOT NULL DEFAULT 180,
    tts_volume REAL NOT NULL DEFAULT 1.0,
    custom_instructions TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    command TEXT NOT NULL,
    args TEXT NOT NULL DEFAULT '[]',
    env_vars TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Setor Saúde: cadastro de pacientes e prontuário
CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    birthdate TEXT NOT NULL DEFAULT '',
    sex TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    document TEXT NOT NULL DEFAULT '',
    cns TEXT NOT NULL DEFAULT '',
    blood_type TEXT NOT NULL DEFAULT '',
    allergies TEXT NOT NULL DEFAULT '',
    conditions TEXT NOT NULL DEFAULT '',
    medications TEXT NOT NULL DEFAULT '',
    background TEXT NOT NULL DEFAULT '',
    family_background TEXT NOT NULL DEFAULT '',
    social_background TEXT NOT NULL DEFAULT '',
    insurance TEXT NOT NULL DEFAULT '',
    emergency_contact TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS patient_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'nota',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL DEFAULT '',
    vitals TEXT NOT NULL DEFAULT '',
    ai_summary TEXT NOT NULL DEFAULT '',
    ai_flags TEXT NOT NULL DEFAULT '',
    ai_json TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_precords_patient ON patient_records(patient_id);

CREATE TABLE IF NOT EXISTS patient_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id INTEGER NOT NULL REFERENCES patient_records(id) ON DELETE CASCADE,
    patient_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    extracted_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_pfiles_record ON patient_files(record_id);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._pool: list[
            sqlite3.Connection
        ] = []  # For compatibility with tests expecting connection pool

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 15000")
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            connection.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            pass  # sem WAL o banco ainda funciona (modo rollback)
        return connection

    def _friendly(self, exc: sqlite3.Error) -> Exception:
        message = str(exc).lower()
        if any(marker in message for marker in _TRANSIENT) or "unable to open" in message:
            return DatabaseUnavailable(
                f"O banco local ({self.path}) não pode ser gravado agora. "
                "Quase sempre e o antivirus bloqueando o app nesta pasta. "
                "Tente: reiniciar o PC; adicionar a pasta do projeto as exceções "
                "do antivirus; ou apontar 'database_path' no config.toml para uma "
                f"pasta no C:. Detalhe tecnico: {exc}"
            )
        return exc

    def _retry(self, action: Callable[[], Any]) -> Any:
        for delay in (*_RETRY_DELAYS, None):
            try:
                return action()
            except sqlite3.OperationalError as exc:
                if delay is None or not any(marker in str(exc).lower() for marker in _TRANSIENT):
                    raise self._friendly(exc) from exc
                time.sleep(delay)
        raise RuntimeError("unreachable")

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        """Abre uma transação com retry e sempre libera o arquivo (Windows)."""
        connection = self._retry(self.connect)
        try:
            yield connection
            self._retry(connection.commit)
        except BaseException:
            try:
                connection.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        def _do() -> None:
            with self.session() as connection:
                connection.executescript(SCHEMA)

                # Migração automática de colunas para communication_agents se já existia
                cols_info = connection.execute("PRAGMA table_info(communication_agents)").fetchall()
                existing_cols = {col[1] for col in cols_info}
                new_cols = [
                    ("company_description", "TEXT NOT NULL DEFAULT ''"),
                    ("company_products", "TEXT NOT NULL DEFAULT ''"),
                    ("company_target_audience", "TEXT NOT NULL DEFAULT ''"),
                    ("company_regions", "TEXT NOT NULL DEFAULT ''"),
                    ("company_business_hours", "TEXT NOT NULL DEFAULT ''"),
                    ("company_payment_methods", "TEXT NOT NULL DEFAULT ''"),
                    ("company_policies", "TEXT NOT NULL DEFAULT ''"),
                ]
                for col_name, col_type in new_cols:
                    if col_name not in existing_cols:
                        try:
                            connection.execute(
                                f"ALTER TABLE communication_agents ADD COLUMN {col_name} {col_type}"
                            )
                        except Exception:
                            pass

                # Migração de colunas do setor Saúde (bancos anteriores)
                _extra = {
                    "patients": [
                        "cns",
                        "background",
                        "family_background",
                        "social_background",
                        "insurance",
                        "emergency_contact",
                        "city",
                    ],
                    "patient_records": ["vitals", "ai_json"],
                }
                for table, cols in _extra.items():
                    try:
                        have = {
                            c[1]
                            for c in connection.execute(f"PRAGMA table_info({table})").fetchall()
                        }
                    except Exception:
                        continue
                    for col in cols:
                        if col not in have:
                            try:
                                connection.execute(
                                    f"ALTER TABLE {table} ADD COLUMN {col} TEXT NOT NULL DEFAULT ''"
                                )
                            except Exception:
                                pass

        self._retry(_do)

    def sync_providers(self, providers: dict[str, ProviderConfig]) -> None:
        def _do() -> None:
            self._sync_providers_once(providers)

        self._retry(_do)

    def _sync_providers_once(self, providers: dict[str, ProviderConfig]) -> None:
        with self.session() as connection:
            connection.executemany(
                """
                INSERT INTO providers(name, kind, enabled, model, base_url)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    kind = excluded.kind,
                    enabled = excluded.enabled,
                    model = excluded.model,
                    base_url = excluded.base_url,
                    updated_at = CURRENT_TIMESTAMP
                """,
                [
                    (
                        item.name,
                        item.kind,
                        int(item.enabled),
                        item.model,
                        item.base_url,
                    )
                    for item in providers.values()
                ],
            )

    def create_conversation(self, title: str | None = None) -> int:
        """Deprecated: use create_conversation_async instead."""
        import warnings

        warnings.warn(
            "create_conversation is deprecated, use create_conversation_async",
            DeprecationWarning,
            stacklevel=2,
        )
        with self.session() as connection:
            cursor = connection.execute("INSERT INTO conversations(title) VALUES (?)", (title,))
            return int(cursor.lastrowid or 0)

    def add_message(
        self,
        conversation_id: int,
        message: Message,
        *,
        provider: str | None = None,
        model: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Deprecated: use add_message_async instead."""
        import warnings

        warnings.warn(
            "add_message is deprecated, use add_message_async", DeprecationWarning, stacklevel=2
        )
        with self.session() as connection:
            cursor = connection.execute(
                """
                INSERT INTO messages(
                    conversation_id, role, content, provider, model, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    message.role,
                    message.content,
                    provider,
                    model,
                    json.dumps(metadata or {}, ensure_ascii=False),
                ),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (conversation_id,),
            )
            return int(cursor.lastrowid or 0)

    def get_messages(self, conversation_id: int) -> list[Message]:
        """Deprecated: use get_messages_async instead."""
        import warnings

        warnings.warn(
            "get_messages is deprecated, use get_messages_async", DeprecationWarning, stacklevel=2
        )
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT role, content
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id
                """,
                (conversation_id,),
            ).fetchall()
        return [Message(role=row["role"], content=row["content"]) for row in rows]

    # -- historico de conversas (menu "Historico" do chat) --------------
    def list_conversations(self, limit: int = 80) -> list[dict[str, Any]]:
        """Deprecated: use list_conversations_async instead."""
        import warnings

        warnings.warn(
            "list_conversations is deprecated, use list_conversations_async",
            DeprecationWarning,
            stacklevel=2,
        )
        """Conversas com pelo menos uma troca, mais recentes primeiro."""
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT c.id, c.title, c.updated_at,
                    (SELECT COUNT(*) FROM messages m
                     WHERE m.conversation_id = c.id
                       AND m.role IN ('user', 'assistant')) AS turns
                FROM conversations c
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "title": (row["title"] or "").strip() or "Conversa sem titulo",
                "updatedAt": row["updated_at"],
                "turns": int(row["turns"]),
            }
            for row in rows
            if row["turns"] > 0
        ]

    def conversation_transcript(self, conversation_id: int) -> list[dict[str, Any]]:
        """user/assistant de uma conversa, para recarregar no chat."""
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT role, content, provider, model
                FROM messages
                WHERE conversation_id = ? AND role IN ('user', 'assistant')
                ORDER BY id
                """,
                (conversation_id,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            label = ""
            if row["role"] == "assistant":
                label = (f"{(row['provider'] or '').upper()} / {row['model'] or ''}").strip(
                    " /"
                ) or "JARVIS"
            out.append({"role": row["role"], "content": row["content"], "label": label})
        return out

    def rename_conversation(self, conversation_id: int, title: str) -> None:
        with self.session() as connection:
            connection.execute(
                "UPDATE conversations SET title = ? WHERE id = ?",
                (title.strip()[:120], conversation_id),
            )

    def delete_conversation(self, conversation_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def set_setting(self, key: str, value: Any) -> None:
        with self.session() as connection:
            connection.execute(
                """
                INSERT INTO settings(key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.session() as connection:
            row = connection.execute(
                "SELECT value_json FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return json.loads(row["value_json"]) if row else default

    def delete_setting(self, key: str) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM settings WHERE key = ?", (key,))

    def stats(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        with self.session() as connection:
            for table in ("conversations", "messages", "routines", "appointments", "contacts"):
                try:
                    row = connection.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                    counts[table] = int(row["n"])
                except sqlite3.Error:
                    counts[table] = 0
        return counts

    # -- rotinas de automação ---------------------------------------------
    @staticmethod
    def _row_to_routine(row: sqlite3.Row) -> Routine:
        try:
            steps = tuple(str(item) for item in json.loads(row["steps_json"]))
        except (ValueError, TypeError):
            steps = ()
        return Routine(
            id=int(row["id"]),
            name=row["name"],
            description=row["description"] or "",
            steps=steps,
            enabled=bool(row["enabled"]),
        )

    def list_routines(self) -> list[Routine]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, name, description, steps_json, enabled "
                "FROM routines ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [self._row_to_routine(row) for row in rows]

    def get_routine(self, identifier: int | str) -> Routine | None:
        column = "id" if isinstance(identifier, int) else "name"
        with self.session() as connection:
            row = connection.execute(
                f"SELECT id, name, description, steps_json, enabled "
                f"FROM routines WHERE {column} = ? COLLATE NOCASE",
                (identifier,),
            ).fetchone()
        return self._row_to_routine(row) if row else None

    def save_routine(self, routine: Routine) -> int:
        steps_json = json.dumps(list(routine.steps), ensure_ascii=False)
        with self.session() as connection:
            if routine.id:
                connection.execute(
                    "UPDATE routines SET name = ?, description = ?, steps_json = ?, "
                    "enabled = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (
                        routine.name,
                        routine.description,
                        steps_json,
                        int(routine.enabled),
                        routine.id,
                    ),
                )
                return int(routine.id)
            cursor = connection.execute(
                "INSERT INTO routines(name, description, steps_json, enabled) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET "
                "description = excluded.description, steps_json = excluded.steps_json, "
                "enabled = excluded.enabled, updated_at = CURRENT_TIMESTAMP",
                (routine.name, routine.description, steps_json, int(routine.enabled)),
            )
            if cursor.lastrowid:
                return int(cursor.lastrowid)
            row = connection.execute(
                "SELECT id FROM routines WHERE name = ?", (routine.name,)
            ).fetchone()
            return int(row["id"])

    def delete_routine(self, routine_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM routines WHERE id = ?", (routine_id,))

    # -- agendamentos ----------------------------------------------------
    @staticmethod
    def _row_to_schedule(row: sqlite3.Row) -> Schedule:
        return Schedule(
            id=int(row["id"]),
            routine_id=int(row["routine_id"]),
            kind=row["kind"],
            run_at=row["run_at"],
            time_of_day=row["time_of_day"],
            weekday=row["weekday"] if row["weekday"] is None else int(row["weekday"]),
            enabled=bool(row["enabled"]),
            last_run_at=row["last_run_at"],
        )

    def list_schedules(self) -> list[Schedule]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, routine_id, kind, run_at, time_of_day, weekday, "
                "enabled, last_run_at FROM schedules"
            ).fetchall()
        return [self._row_to_schedule(row) for row in rows]

    def get_schedule(self, routine_id: int) -> Schedule | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, routine_id, kind, run_at, time_of_day, weekday, "
                "enabled, last_run_at FROM schedules WHERE routine_id = ?",
                (routine_id,),
            ).fetchone()
        return self._row_to_schedule(row) if row else None

    def set_schedule(self, schedule: Schedule) -> None:
        with self.session() as connection:
            connection.execute(
                "INSERT INTO schedules("
                "routine_id, kind, run_at, time_of_day, weekday, enabled, last_run_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(routine_id) DO UPDATE SET "
                "kind = excluded.kind, run_at = excluded.run_at, "
                "time_of_day = excluded.time_of_day, weekday = excluded.weekday, "
                "enabled = excluded.enabled, last_run_at = excluded.last_run_at",
                (
                    schedule.routine_id,
                    schedule.kind,
                    schedule.run_at,
                    schedule.time_of_day,
                    schedule.weekday,
                    int(schedule.enabled),
                    schedule.last_run_at,
                ),
            )

    def clear_schedule(self, routine_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM schedules WHERE routine_id = ?", (routine_id,))

    def mark_schedule_ran(self, schedule_id: int, when: str, *, disable: bool) -> None:
        with self.session() as connection:
            connection.execute(
                "UPDATE schedules SET last_run_at = ?, enabled = ? WHERE id = ?",
                (when, 0 if disable else 1, schedule_id),
            )

    # -- contatos ------------------------------------------------------
    @staticmethod
    def _row_to_contact(row: sqlite3.Row) -> Contact:
        return Contact(
            id=int(row["id"]),
            name=row["name"],
            phone=row["phone"] or "",
            email=row["email"] or "",
            birthday=row["birthday"],
            notes=row["notes"] or "",
            tags=row["tags"] or "",
        )

    def list_contacts(self) -> list[Contact]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, name, phone, email, birthday, notes, tags "
                "FROM contacts ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [self._row_to_contact(row) for row in rows]

    def get_contact(self, contact_id: int) -> Contact | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, name, phone, email, birthday, notes, tags FROM contacts WHERE id = ?",
                (contact_id,),
            ).fetchone()
        return self._row_to_contact(row) if row else None

    def find_contacts(self, term: str) -> list[Contact]:
        like = f"%{term.strip()}%"
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, name, phone, email, birthday, notes, tags FROM contacts "
                "WHERE name LIKE ? OR phone LIKE ? OR email LIKE ? OR tags LIKE ? "
                "ORDER BY name COLLATE NOCASE",
                (like, like, like, like),
            ).fetchall()
        return [self._row_to_contact(row) for row in rows]

    def save_contact(self, contact: Contact) -> int:
        with self.session() as connection:
            if contact.id:
                connection.execute(
                    "UPDATE contacts SET name = ?, phone = ?, email = ?, "
                    "birthday = ?, notes = ?, tags = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE id = ?",
                    (
                        contact.name,
                        contact.phone,
                        contact.email,
                        contact.birthday,
                        contact.notes,
                        contact.tags,
                        contact.id,
                    ),
                )
                return int(contact.id)
            cursor = connection.execute(
                "INSERT INTO contacts(name, phone, email, birthday, notes, tags) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    contact.name,
                    contact.phone,
                    contact.email,
                    contact.birthday,
                    contact.notes,
                    contact.tags,
                ),
            )
            return int(cursor.lastrowid or 0)

    def delete_contact(self, contact_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))

    # -- compromissos ------------------------------------------------
    @staticmethod
    def _row_to_appointment(row: sqlite3.Row) -> Appointment:
        return Appointment(
            id=int(row["id"]),
            title=row["title"],
            start_at=row["start_at"],
            end_at=row["end_at"],
            location=row["location"] or "",
            notes=row["notes"] or "",
            contact_id=row["contact_id"] if row["contact_id"] is None else int(row["contact_id"]),
            reminder_minutes=int(row["reminder_minutes"]),
            reminded_at=row["reminded_at"],
        )

    def list_appointments(
        self, *, since: str | None = None, until: str | None = None
    ) -> list[Appointment]:
        query = (
            "SELECT id, title, start_at, end_at, location, notes, contact_id, "
            "reminder_minutes, reminded_at FROM appointments"
        )
        clauses: list[str] = []
        params: list[str] = []
        if since is not None:
            clauses.append("start_at >= ?")
            params.append(since)
        if until is not None:
            clauses.append("start_at <= ?")
            params.append(until)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY start_at"
        with self.session() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._row_to_appointment(row) for row in rows]

    def get_appointment(self, appointment_id: int) -> Appointment | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, title, start_at, end_at, location, notes, contact_id, "
                "reminder_minutes, reminded_at FROM appointments WHERE id = ?",
                (appointment_id,),
            ).fetchone()
        return self._row_to_appointment(row) if row else None

    def save_appointment(self, appointment: Appointment) -> int:
        with self.session() as connection:
            if appointment.id:
                connection.execute(
                    "UPDATE appointments SET title = ?, start_at = ?, end_at = ?, "
                    "location = ?, notes = ?, contact_id = ?, reminder_minutes = ?, "
                    "reminded_at = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (
                        appointment.title,
                        appointment.start_at,
                        appointment.end_at,
                        appointment.location,
                        appointment.notes,
                        appointment.contact_id,
                        appointment.reminder_minutes,
                        appointment.reminded_at,
                        appointment.id,
                    ),
                )
                return int(appointment.id)
            cursor = connection.execute(
                "INSERT INTO appointments(title, start_at, end_at, location, notes, "
                "contact_id, reminder_minutes, reminded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    appointment.title,
                    appointment.start_at,
                    appointment.end_at,
                    appointment.location,
                    appointment.notes,
                    appointment.contact_id,
                    appointment.reminder_minutes,
                    appointment.reminded_at,
                ),
            )
            return int(cursor.lastrowid or 0)

    def delete_appointment(self, appointment_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM appointments WHERE id = ?", (appointment_id,))

    def mark_appointment_reminded(self, appointment_id: int, when: str) -> None:
        with self.session() as connection:
            connection.execute(
                "UPDATE appointments SET reminded_at = ? WHERE id = ?",
                (when, appointment_id),
            )

    # -- servidores (SSH) ----------------------------------------------
    _SERVER_COLS = "id, alias, host, user, port, auth, key_path, password_enc, notes"

    @staticmethod
    def _row_to_server(row: sqlite3.Row) -> Server:
        return Server(
            id=int(row["id"]),
            alias=row["alias"],
            host=row["host"],
            user=row["user"],
            port=int(row["port"]),
            auth=row["auth"] or "key",
            key_path=row["key_path"] or "",
            password_enc=row["password_enc"] or "",
            notes=row["notes"] or "",
        )

    def list_servers(self) -> list[Server]:
        with self.session() as connection:
            rows = connection.execute(
                f"SELECT {self._SERVER_COLS} FROM servers ORDER BY alias COLLATE NOCASE"
            ).fetchall()
        return [self._row_to_server(row) for row in rows]

    def get_server(self, server_id: int) -> Server | None:
        with self.session() as connection:
            row = connection.execute(
                f"SELECT {self._SERVER_COLS} FROM servers WHERE id = ?",
                (server_id,),
            ).fetchone()
        return self._row_to_server(row) if row else None

    def find_server(self, alias: str) -> Server | None:
        with self.session() as connection:
            row = connection.execute(
                f"SELECT {self._SERVER_COLS} FROM servers WHERE alias = ? COLLATE NOCASE",
                (alias.strip(),),
            ).fetchone()
        return self._row_to_server(row) if row else None

    def save_server(self, server: Server) -> int:
        with self.session() as connection:
            if server.id:
                connection.execute(
                    "UPDATE servers SET alias = ?, host = ?, user = ?, port = ?, "
                    "auth = ?, key_path = ?, password_enc = ?, notes = ?, "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (
                        server.alias,
                        server.host,
                        server.user,
                        server.port,
                        server.auth,
                        server.key_path,
                        server.password_enc,
                        server.notes,
                        server.id,
                    ),
                )
                return int(server.id)
            cursor = connection.execute(
                "INSERT INTO servers(alias, host, user, port, auth, key_path, "
                "password_enc, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    server.alias,
                    server.host,
                    server.user,
                    server.port,
                    server.auth,
                    server.key_path,
                    server.password_enc,
                    server.notes,
                ),
            )
            return int(cursor.lastrowid or 0)

    def delete_server(self, server_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM servers WHERE id = ?", (server_id,))

    def list_ai_agents(self) -> list[dict[str, Any]]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, name, provider, model, api_key, base_url, "
                "system_prompt, temperature, active, created_at, updated_at "
                "FROM ai_agents ORDER BY id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_ai_agent(self, agent_id: int) -> dict[str, Any] | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, name, provider, model, api_key, base_url, "
                "system_prompt, temperature, active, created_at, updated_at "
                "FROM ai_agents WHERE id = ?",
                (agent_id,),
            ).fetchone()
        return dict(row) if row else None

    def save_ai_agent(self, agent: dict[str, Any]) -> int:
        with self.session() as connection:
            agent_id = agent.get("id")
            name = str(agent.get("name", "Agente")).strip()
            provider = str(agent.get("provider", "OpenAI")).strip()
            model = str(agent.get("model", "gpt-4o-mini")).strip()
            api_key = str(agent.get("api_key", "")).strip()
            base_url = str(agent.get("base_url", "")).strip()
            system_prompt = str(agent.get("system_prompt", "")).strip()
            temperature = float(agent.get("temperature", 0.7))
            active = 1 if agent.get("active", True) else 0

            if agent_id:
                connection.execute(
                    "UPDATE ai_agents SET name = ?, provider = ?, model = ?, "
                    "api_key = ?, base_url = ?, system_prompt = ?, temperature = ?, "
                    "active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (
                        name,
                        provider,
                        model,
                        api_key,
                        base_url,
                        system_prompt,
                        temperature,
                        active,
                        int(agent_id),
                    ),
                )
                return int(agent_id)

            cursor = connection.execute(
                "INSERT INTO ai_agents(name, provider, model, api_key, base_url, "
                "system_prompt, temperature, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, provider, model, api_key, base_url, system_prompt, temperature, active),
            )
            return int(cursor.lastrowid or 0)

    def delete_ai_agent(self, agent_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM ai_agents WHERE id = ?", (int(agent_id),))

    # ---------------------------------------------- Communication Agents CRUD
    def list_communication_agents(self) -> list[dict[str, Any]]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, name, age, gender, role, model_id, model_name, "
                "tone, formality, emoji_level, response_style, language, "
                "job_description, responsibilities, company_name, company_segment, "
                "company_description, company_products, company_target_audience, "
                "company_regions, company_business_hours, company_payment_methods, "
                "company_policies, company_info, active, created_at, updated_at "
                "FROM communication_agents ORDER BY id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_communication_agent(self, agent_id: int) -> dict[str, Any] | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, name, age, gender, role, model_id, model_name, "
                "tone, formality, emoji_level, response_style, language, "
                "job_description, responsibilities, company_name, company_segment, "
                "company_description, company_products, company_target_audience, "
                "company_regions, company_business_hours, company_payment_methods, "
                "company_policies, company_info, active, created_at, updated_at "
                "FROM communication_agents WHERE id = ?",
                (agent_id,),
            ).fetchone()
        return dict(row) if row else None

    def save_communication_agent(self, agent: dict[str, Any]) -> int:
        with self.session() as connection:
            agent_id = agent.get("id")
            name = str(agent.get("name", "Agente de IA")).strip()
            age = str(agent.get("age", "")).strip()
            gender = str(agent.get("gender", "")).strip()
            role = str(agent.get("role", "")).strip()
            model_id = agent.get("model_id")
            model_name = str(agent.get("model_name", "")).strip()
            tone = str(agent.get("tone", "")).strip()
            formality = str(agent.get("formality", "")).strip()
            emoji_level = str(agent.get("emoji_level", "Normal")).strip()
            response_style = str(agent.get("response_style", "")).strip()
            language = str(agent.get("language", "Português (Brasil)")).strip()
            job_description = str(agent.get("job_description", "")).strip()
            responsibilities = str(agent.get("responsibilities", "[]")).strip()
            company_name = str(agent.get("company_name", "")).strip()
            company_segment = str(agent.get("company_segment", "")).strip()
            company_description = str(agent.get("company_description", "")).strip()
            company_products = str(agent.get("company_products", "")).strip()
            company_target_audience = str(agent.get("company_target_audience", "")).strip()
            company_regions = str(agent.get("company_regions", "")).strip()
            company_business_hours = str(agent.get("company_business_hours", "")).strip()
            company_payment_methods = str(agent.get("company_payment_methods", "")).strip()
            company_policies = str(agent.get("company_policies", "")).strip()
            company_info = str(agent.get("company_info", "")).strip()
            active = 1 if agent.get("active", True) else 0

            if agent_id:
                connection.execute(
                    "UPDATE communication_agents SET name = ?, age = ?, gender = ?, "
                    "role = ?, model_id = ?, model_name = ?, tone = ?, formality = ?, "
                    "emoji_level = ?, response_style = ?, language = ?, job_description = ?, "
                    "responsibilities = ?, company_name = ?, company_segment = ?, "
                    "company_description = ?, company_products = ?, company_target_audience = ?, "
                    "company_regions = ?, company_business_hours = ?, company_payment_methods = ?, "
                    "company_policies = ?, company_info = ?, "
                    "active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (
                        name,
                        age,
                        gender,
                        role,
                        model_id,
                        model_name,
                        tone,
                        formality,
                        emoji_level,
                        response_style,
                        language,
                        job_description,
                        responsibilities,
                        company_name,
                        company_segment,
                        company_description,
                        company_products,
                        company_target_audience,
                        company_regions,
                        company_business_hours,
                        company_payment_methods,
                        company_policies,
                        company_info,
                        active,
                        int(agent_id),
                    ),
                )
                return int(agent_id)

            cursor = connection.execute(
                "INSERT INTO communication_agents(name, age, gender, role, model_id, "
                "model_name, tone, formality, emoji_level, response_style, language, "
                "job_description, responsibilities, company_name, company_segment, "
                "company_description, company_products, company_target_audience, "
                "company_regions, company_business_hours, company_payment_methods, "
                "company_policies, company_info, active) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    name,
                    age,
                    gender,
                    role,
                    model_id,
                    model_name,
                    tone,
                    formality,
                    emoji_level,
                    response_style,
                    language,
                    job_description,
                    responsibilities,
                    company_name,
                    company_segment,
                    company_description,
                    company_products,
                    company_target_audience,
                    company_regions,
                    company_business_hours,
                    company_payment_methods,
                    company_policies,
                    company_info,
                    active,
                ),
            )
            return int(cursor.lastrowid or 0)

    def delete_communication_agent(self, agent_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM communication_agents WHERE id = ?", (int(agent_id),))

    # ---------------------------------------------- Memória & Cognição Global do Sistema Jarvis
    def list_user_memories(self, category: str | None = None) -> list[dict[str, Any]]:
        with self.session() as connection:
            if category:
                rows = connection.execute(
                    "SELECT id, category, key, content, confidence, access_count, "
                    "source, created_at, updated_at FROM user_memories "
                    "WHERE category = ? ORDER BY access_count DESC, id DESC",
                    (category,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT id, category, key, content, confidence, access_count, "
                    "source, created_at, updated_at FROM user_memories "
                    "ORDER BY access_count DESC, id DESC"
                ).fetchall()
        return [dict(row) for row in rows]

    def get_user_memory(self, memory_id: int) -> dict[str, Any] | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, category, key, content, confidence, access_count, "
                "source, created_at, updated_at FROM user_memories WHERE id = ?",
                (memory_id,),
            ).fetchone()
        return dict(row) if row else None

    def save_user_memory(self, memory: dict[str, Any]) -> int:
        with self.session() as connection:
            memory_id = memory.get("id")
            category = str(memory.get("category", "fato")).strip()
            key = str(memory.get("key", "")).strip()
            content = str(memory.get("content", "")).strip()
            confidence = float(memory.get("confidence", 1.0))
            source = str(memory.get("source", "chat")).strip()

            if memory_id:
                connection.execute(
                    "UPDATE user_memories SET category = ?, key = ?, content = ?, "
                    "confidence = ?, source = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (category, key, content, confidence, source, int(memory_id)),
                )
                return int(memory_id)

            # Check if matching key exists
            existing = None
            if key:
                existing = connection.execute(
                    "SELECT id FROM user_memories WHERE key = ?", (key,)
                ).fetchone()

            if existing:
                connection.execute(
                    "UPDATE user_memories SET category = ?, content = ?, confidence = ?, "
                    "access_count = access_count + 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (category, content, confidence, existing["id"]),
                )
                return int(existing["id"])

            cursor = connection.execute(
                "INSERT INTO user_memories(category, key, content, confidence, source) "
                "VALUES (?, ?, ?, ?, ?)",
                (category, key, content, confidence, source),
            )
            return int(cursor.lastrowid or 0)

    def delete_user_memory(self, memory_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM user_memories WHERE id = ?", (int(memory_id),))

    def clear_user_memories(self) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM user_memories")

    def increment_memory_access(self, memory_ids: list[int]) -> None:
        if not memory_ids:
            return
        with self.session() as connection:
            placeholders = ",".join("?" for _ in memory_ids)
            connection.execute(
                f"UPDATE user_memories SET access_count = access_count + 1, updated_at = CURRENT_TIMESTAMP "
                f"WHERE id IN ({placeholders})",
                tuple(memory_ids),
            )

    def search_user_memories(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        clean_q = f"%{query.strip()}%"
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, category, key, content, confidence, access_count, source, created_at, updated_at "
                "FROM user_memories WHERE key LIKE ? OR content LIKE ? "
                "ORDER BY access_count DESC, id DESC LIMIT ?",
                (clean_q, clean_q, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------------------------------------------- Aprendizagem Comportamental
    def get_behavior_profile(self) -> dict[str, Any]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT feature, value, score, updated_at FROM user_behavior_profile"
            ).fetchall()
        return {
            row["feature"]: {
                "value": row["value"],
                "score": row["score"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        }

    def set_behavior_feature(self, feature: str, value: str, score: float = 1.0) -> None:
        with self.session() as connection:
            connection.execute(
                "INSERT INTO user_behavior_profile(feature, value, score, updated_at) "
                "VALUES (?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(feature) DO UPDATE SET value = excluded.value, "
                "score = excluded.score, updated_at = CURRENT_TIMESTAMP",
                (feature, value, float(score)),
            )

    def log_behavior_action(self, action_type: str, action_payload: str = "") -> None:
        with self.session() as connection:
            connection.execute(
                "INSERT INTO user_behavior_logs(action_type, action_payload) VALUES (?, ?)",
                (action_type, action_payload),
            )

    def get_recent_behavior_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, action_type, action_payload, created_at "
                "FROM user_behavior_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------------------------------------------- Lembrança Perfeita & Recall de Histórico
    def search_conversation_messages(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Busca em todas as mensagens de todas as conversas salvas no banco."""
        clean_q = f"%{query.strip()}%"
        with self.session() as connection:
            rows = connection.execute(
                "SELECT m.id, m.conversation_id, m.role, m.content, m.created_at, c.title AS conversation_title "
                "FROM messages m "
                "LEFT JOIN conversations c ON c.id = m.conversation_id "
                "WHERE m.content LIKE ? "
                "ORDER BY m.id DESC LIMIT ?",
                (clean_q, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------------------------------------------- Personalização Total do Assistente
    def get_assistant_persona(self) -> dict[str, Any]:
        with self.session() as connection:
            row = connection.execute(
                "SELECT name, personality, tone, accent, tts_voice, tts_rate, tts_volume, "
                "custom_instructions, updated_at FROM assistant_persona WHERE id = 1"
            ).fetchone()
        if row:
            return dict(row)
        return {
            "name": "Jarvis",
            "personality": "Prestativo e Amigável",
            "tone": "Natural",
            "accent": "Português (Brasil)",
            "tts_voice": "",
            "tts_rate": 180,
            "tts_volume": 1.0,
            "custom_instructions": "",
        }

    def save_assistant_persona(self, persona: dict[str, Any]) -> None:
        with self.session() as connection:
            connection.execute(
                "INSERT INTO assistant_persona(id, name, personality, tone, accent, "
                "tts_voice, tts_rate, tts_volume, custom_instructions, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(id) DO UPDATE SET "
                "name = excluded.name, personality = excluded.personality, "
                "tone = excluded.tone, accent = excluded.accent, "
                "tts_voice = excluded.tts_voice, tts_rate = excluded.tts_rate, "
                "tts_volume = excluded.tts_volume, "
                "custom_instructions = excluded.custom_instructions, "
                "updated_at = CURRENT_TIMESTAMP",
                (
                    str(persona.get("name", "Jarvis")).strip() or "Jarvis",
                    str(persona.get("personality", "Prestativo e Amigável")).strip(),
                    str(persona.get("tone", "Natural")).strip(),
                    str(persona.get("accent", "Português (Brasil)")).strip(),
                    str(persona.get("tts_voice", "")).strip(),
                    int(persona.get("tts_rate", 180)),
                    float(persona.get("tts_volume", 1.0)),
                    str(persona.get("custom_instructions", "")).strip(),
                ),
            )

    # ---------------------------------------------- Integração MCP (Model Context Protocol)
    def list_mcp_servers(self) -> list[dict[str, Any]]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, name, command, args, env_vars, enabled, created_at, updated_at "
                "FROM mcp_servers ORDER BY name ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def save_mcp_server(self, server: dict[str, Any]) -> int:
        server_id = server.get("id")
        name = str(server.get("name", "")).strip()
        command = str(server.get("command", "")).strip()
        args = str(server.get("args", "[]")).strip()
        env_vars = str(server.get("env_vars", "{}")).strip()
        enabled = 1 if server.get("enabled", True) else 0

        with self.session() as connection:
            if server_id:
                connection.execute(
                    "UPDATE mcp_servers SET name = ?, command = ?, args = ?, env_vars = ?, "
                    "enabled = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (name, command, args, env_vars, enabled, int(server_id)),
                )
                return int(server_id)

            cursor = connection.execute(
                "INSERT INTO mcp_servers(name, command, args, env_vars, enabled) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET "
                "command = excluded.command, args = excluded.args, "
                "env_vars = excluded.env_vars, enabled = excluded.enabled, "
                "updated_at = CURRENT_TIMESTAMP",
                (name, command, args, env_vars, enabled),
            )
            return int(cursor.lastrowid or 0)

    def delete_mcp_server(self, server_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM mcp_servers WHERE id = ?", (int(server_id),))

    # ---------------------------------------------- Setor Saúde: pacientes
    _PATIENT_FIELDS = (
        "name",
        "birthdate",
        "sex",
        "phone",
        "email",
        "document",
        "cns",
        "blood_type",
        "allergies",
        "conditions",
        "medications",
        "background",
        "family_background",
        "social_background",
        "insurance",
        "emergency_contact",
        "city",
        "notes",
    )
    _PATIENT_COLS = "id, " + ", ".join(_PATIENT_FIELDS) + ", created_at, updated_at"

    def list_patients(self, search: str = "") -> list[dict[str, Any]]:
        with self.session() as connection:
            if search.strip():
                like = f"%{search.strip()}%"
                rows = connection.execute(
                    f"SELECT {self._PATIENT_COLS} FROM patients "
                    "WHERE name LIKE ? OR document LIKE ? OR phone LIKE ? "
                    "ORDER BY name COLLATE NOCASE",
                    (like, like, like),
                ).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT {self._PATIENT_COLS} FROM patients ORDER BY name COLLATE NOCASE"
                ).fetchall()
        return [dict(r) for r in rows]

    def get_patient(self, patient_id: int) -> dict[str, Any] | None:
        with self.session() as connection:
            row = connection.execute(
                f"SELECT {self._PATIENT_COLS} FROM patients WHERE id = ?",
                (int(patient_id),),
            ).fetchone()
        return dict(row) if row else None

    def save_patient(self, patient: dict[str, Any]) -> int:
        pid = patient.get("id")
        vals = tuple(str(patient.get(k, "") or "").strip() for k in self._PATIENT_FIELDS)
        with self.session() as connection:
            if pid:
                sets = ", ".join(f"{k}=?" for k in self._PATIENT_FIELDS)
                connection.execute(
                    f"UPDATE patients SET {sets}, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (*vals, int(pid)),
                )
                return int(pid)
            cols = ", ".join(self._PATIENT_FIELDS)
            qs = ", ".join("?" for _ in self._PATIENT_FIELDS)
            cursor = connection.execute(f"INSERT INTO patients({cols}) VALUES ({qs})", vals)
            return int(cursor.lastrowid or 0)

    def delete_patient(self, patient_id: int) -> None:
        with self.session() as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("DELETE FROM patients WHERE id = ?", (int(patient_id),))

    _RECORD_COLS = (
        "id, patient_id, kind, title, body, occurred_at, vitals, ai_summary, "
        "ai_flags, ai_json, created_at, updated_at"
    )

    def list_patient_records(self, patient_id: int) -> list[dict[str, Any]]:
        with self.session() as connection:
            rows = connection.execute(
                f"SELECT {self._RECORD_COLS} FROM patient_records WHERE patient_id = ? "
                "ORDER BY (occurred_at = '') ASC, occurred_at DESC, id DESC",
                (int(patient_id),),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_patient_record(self, record_id: int) -> dict[str, Any] | None:
        with self.session() as connection:
            row = connection.execute(
                f"SELECT {self._RECORD_COLS} FROM patient_records WHERE id = ?",
                (int(record_id),),
            ).fetchone()
        return dict(row) if row else None

    def save_patient_record(self, record: dict[str, Any]) -> int:
        rid = record.get("id")
        vals = (
            str(record.get("kind", "nota")).strip() or "nota",
            str(record.get("title", "")).strip(),
            str(record.get("body", "")).strip(),
            str(record.get("occurred_at", "")).strip(),
            str(record.get("vitals", "")).strip(),
        )
        with self.session() as connection:
            if rid:
                connection.execute(
                    "UPDATE patient_records SET kind=?, title=?, body=?, "
                    "occurred_at=?, vitals=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (*vals, int(rid)),
                )
                return int(rid)
            cursor = connection.execute(
                "INSERT INTO patient_records(patient_id, kind, title, body, "
                "occurred_at, vitals) VALUES (?, ?, ?, ?, ?, ?)",
                (int(record["patient_id"]), *vals),
            )
            return int(cursor.lastrowid or 0)

    def set_record_ai(self, record_id: int, summary: str, flags: str, ai_json: str = "") -> None:
        with self.session() as connection:
            connection.execute(
                "UPDATE patient_records SET ai_summary=?, ai_flags=?, ai_json=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (summary, flags, ai_json, int(record_id)),
            )

    def delete_patient_record(self, record_id: int) -> None:
        with self.session() as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("DELETE FROM patient_records WHERE id = ?", (int(record_id),))

    def list_record_files(self, record_id: int) -> list[dict[str, Any]]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT id, record_id, patient_id, name, path, mime, size, "
                "extracted_text, created_at FROM patient_files WHERE record_id = ? "
                "ORDER BY id",
                (int(record_id),),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_record_file(self, file: dict[str, Any]) -> int:
        with self.session() as connection:
            cursor = connection.execute(
                "INSERT INTO patient_files(record_id, patient_id, name, path, mime, "
                "size, extracted_text) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    int(file["record_id"]),
                    int(file["patient_id"]),
                    str(file.get("name", "")),
                    str(file.get("path", "")),
                    str(file.get("mime", "")),
                    int(file.get("size", 0)),
                    str(file.get("extracted_text", "")),
                ),
            )
            return int(cursor.lastrowid or 0)

    def get_record_file(self, file_id: int) -> dict[str, Any] | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT id, record_id, patient_id, name, path, mime, size, "
                "extracted_text, created_at FROM patient_files WHERE id = ?",
                (int(file_id),),
            ).fetchone()
        return dict(row) if row else None

    def delete_record_file(self, file_id: int) -> None:
        with self.session() as connection:
            connection.execute("DELETE FROM patient_files WHERE id = ?", (int(file_id),))

    # --- Async compatibility methods (for refactoring branch compatibility) ---

    async def initialize_async(self) -> None:
        """Async wrapper for initialize() - compatibility with refactoring branch."""
        self.initialize()

    async def sync_providers_async(self, providers: dict[str, Any]) -> None:
        """Async wrapper for sync_providers() - compatibility with refactoring branch."""
        self.sync_providers(providers)

    def shutdown(self) -> None:
        """Synchronous shutdown for Container - no-op for SQLite (connections per-session)."""
        pass

    async def close(self) -> None:
        """Async close method - compatibility with refactoring branch (no-op for sync DB)."""
        pass  # SQLite connections are managed per-session

    # --- Async context manager protocol ---

    async def __aenter__(self) -> Database:
        """Async context manager entry - initializes the database."""
        await self.initialize_async()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object | None,
    ) -> None:
        """Async context manager exit - closes the database."""
        await self.close()

    # --- Async session context manager ---
    # Note: sync `session()` is defined above at line ~345

    # Alias for backward compatibility - the sync version
    def session_sync(self) -> Iterator[sqlite3.Connection]:
        """Synchronous session context manager (alias for session)."""
        return self.session()  # type: ignore[return-value]

    # Async session using aiosqlite would be ideal, but for compatibility
    # we use thread pool to run sync session
    # (Wrapper classes are defined at module level)

    # --- Async session context manager ---

    def session_async(self) -> AbstractAsyncContextManager[_AsyncConnectionWrapper]:
        """Async context manager for database sessions.

        Yields an async connection wrapper that can be used for async operations.
        Note: Uses thread pool for sync SQLite operations.
        """
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _async_session() -> AsyncIterator[_AsyncConnectionWrapper]:
            loop = asyncio.get_event_loop()
            connection = await loop.run_in_executor(None, self.connect)
            wrapped = _AsyncConnectionWrapper(connection, loop, self.__class__)
            try:
                yield wrapped
                await wrapped.commit()
            except BaseException:
                try:
                    await wrapped.rollback()
                except sqlite3.Error:
                    pass
                raise
            finally:
                await wrapped.close()

        return _async_session()

    # --- Helper methods for tests ---

    async def _fetchall(self, query: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """Helper to fetch all rows asynchronously."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, lambda: self._fetchall_sync(query, params))

    def _fetchall_sync(self, query: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """Synchronous fetchall helper."""
        with self.session() as connection:
            cursor = connection.execute(query, params)
            return cursor.fetchall()

    # --- Async wrapper methods for all public methods ---
    # These wrap the synchronous methods using thread pool execution

    async def create_conversation_async(self, title: str | None = None) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.create_conversation, title)

    async def add_message_async(
        self,
        conversation_id: int,
        message: Message,
        *,
        provider: str | None = None,
        model: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            functools.partial(
                self.add_message,
                conversation_id,
                message,
                provider=provider,
                model=model,
                metadata=metadata,
            ),
        )

    async def get_messages_async(self, conversation_id: int) -> list[Message]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_messages, conversation_id)

    async def list_conversations_async(self, limit: int = 80) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_conversations, limit)

    async def conversation_transcript_async(self, conversation_id: int) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.conversation_transcript, conversation_id)

    async def rename_conversation_async(self, conversation_id: int, title: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.rename_conversation, conversation_id, title)

    async def delete_conversation_async(self, conversation_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_conversation, conversation_id)

    async def set_setting_async(self, key: str, value: Any) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.set_setting, key, value)

    async def get_setting_async(self, key: str, default: Any = None) -> Any:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_setting, key, default)

    async def delete_setting_async(self, key: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_setting, key)

    async def stats_async(self) -> dict[str, int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.stats)

    # Rotinas
    async def list_routines_async(self) -> list[Routine]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_routines)

    async def get_routine_async(self, identifier: int | str) -> Routine | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_routine, identifier)

    async def save_routine_async(self, routine: Routine) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_routine, routine)

    async def delete_routine_async(self, routine_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_routine, routine_id)

    # Agendamentos
    async def list_schedules_async(self) -> list[Schedule]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_schedules)

    async def get_schedule_async(self, routine_id: int) -> Schedule | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_schedule, routine_id)

    async def set_schedule_async(self, schedule: Schedule) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.set_schedule, schedule)

    async def clear_schedule_async(self, routine_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.clear_schedule, routine_id)

    async def mark_schedule_ran_async(self, schedule_id: int, when: str, *, disable: bool) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            functools.partial(self.mark_schedule_ran, schedule_id, when, disable=disable),
        )

    # Contatos
    async def list_contacts_async(self) -> list[Contact]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_contacts)

    async def get_contact_async(self, contact_id: int) -> Contact | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_contact, contact_id)

    async def find_contacts_async(self, term: str) -> list[Contact]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.find_contacts, term)

    async def save_contact_async(self, contact: Contact) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_contact, contact)

    async def delete_contact_async(self, contact_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_contact, contact_id)

    # Compromissos
    async def list_appointments_async(
        self, *, since: str | None = None, until: str | None = None
    ) -> list[Appointment]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            functools.partial(self.list_appointments, since=since, until=until),
        )

    async def get_appointment_async(self, appointment_id: int) -> Appointment | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_appointment, appointment_id)

    async def save_appointment_async(self, appointment: Appointment) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_appointment, appointment)

    async def delete_appointment_async(self, appointment_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_appointment, appointment_id)

    async def mark_appointment_reminded_async(self, appointment_id: int, when: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.mark_appointment_reminded, appointment_id, when)

    # Servidores
    async def list_servers_async(self) -> list[Server]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_servers)

    async def get_server_async(self, server_id: int) -> Server | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_server, server_id)

    async def find_server_async(self, alias: str) -> Server | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.find_server, alias)

    async def save_server_async(self, server: Server) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_server, server)

    async def delete_server_async(self, server_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_server, server_id)

    # AI Agents
    async def list_ai_agents_async(self) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_ai_agents)

    async def get_ai_agent_async(self, agent_id: int) -> dict[str, Any] | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_ai_agent, agent_id)

    async def save_ai_agent_async(self, agent: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_ai_agent, agent)

    async def delete_ai_agent_async(self, agent_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_ai_agent, agent_id)

    # Communication Agents
    async def list_communication_agents_async(self) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_communication_agents)

    async def get_communication_agent_async(self, agent_id: int) -> dict[str, Any] | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_communication_agent, agent_id)

    async def save_communication_agent_async(self, agent: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_communication_agent, agent)

    async def delete_communication_agent_async(self, agent_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_communication_agent, agent_id)

    # User Memories
    async def list_user_memories_async(self, category: str | None = None) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_user_memories, category)

    async def get_user_memory_async(self, memory_id: int) -> dict[str, Any] | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_user_memory, memory_id)

    async def save_user_memory_async(self, memory: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_user_memory, memory)

    async def delete_user_memory_async(self, memory_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_user_memory, memory_id)

    async def clear_user_memories_async(self) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.clear_user_memories)

    async def increment_memory_access_async(self, memory_ids: list[int]) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.increment_memory_access, memory_ids)

    async def search_user_memories_async(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.search_user_memories, query, limit)

    # Behavior Profile
    async def get_behavior_profile_async(self) -> dict[str, Any]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_behavior_profile)

    async def set_behavior_feature_async(
        self, feature: str, value: str, score: float = 1.0
    ) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.set_behavior_feature, feature, value, score)

    async def log_behavior_action_async(self, action_type: str, action_payload: str = "") -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.log_behavior_action, action_type, action_payload)

    async def get_recent_behavior_logs_async(self, limit: int = 100) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_recent_behavior_logs, limit)

    # Conversation Search
    async def search_conversation_messages_async(
        self, query: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.search_conversation_messages, query, limit)

    # Assistant Persona
    async def get_assistant_persona_async(self) -> dict[str, Any]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_assistant_persona)

    async def save_assistant_persona_async(self, persona: dict[str, Any]) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.save_assistant_persona, persona)

    # MCP Servers
    async def list_mcp_servers_async(self) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_mcp_servers)

    async def save_mcp_server_async(self, server: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_mcp_server, server)

    async def delete_mcp_server_async(self, server_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_mcp_server, server_id)

    # Patients
    async def list_patients_async(self, search: str = "") -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_patients, search)

    async def get_patient_async(self, patient_id: int) -> dict[str, Any] | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_patient, patient_id)

    async def save_patient_async(self, patient: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_patient, patient)

    async def delete_patient_async(self, patient_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_patient, patient_id)

    # Patient Records
    async def list_patient_records_async(self, patient_id: int) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_patient_records, patient_id)

    async def get_patient_record_async(self, record_id: int) -> dict[str, Any] | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_patient_record, record_id)

    async def save_patient_record_async(self, record: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.save_patient_record, record)

    async def set_record_ai_async(
        self, record_id: int, summary: str, flags: str, ai_json: str = ""
    ) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.set_record_ai, record_id, summary, flags, ai_json)

    async def delete_patient_record_async(self, record_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_patient_record, record_id)

    # Patient Files
    async def list_record_files_async(self, record_id: int) -> list[dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.list_record_files, record_id)

    async def add_record_file_async(self, file: dict[str, Any]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.add_record_file, file)

    async def get_record_file_async(self, file_id: int) -> dict[str, Any] | None:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_record_file, file_id)

    async def delete_record_file_async(self, file_id: int) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.delete_record_file, file_id)

    # --- Deprecated sync wrappers (emit DeprecationWarning) ---
    # These maintain backward compatibility while encouraging async usage

    def create_conversation_sync(self, title: str | None = None) -> int:
        """Deprecated: use create_conversation_async instead."""
        import warnings

        warnings.warn(
            "create_conversation_sync is deprecated, use create_conversation_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.create_conversation(title)

    def add_message_sync(
        self,
        conversation_id: int,
        message: Message,
        *,
        provider: str | None = None,
        model: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Deprecated: use add_message_async instead."""
        import warnings

        warnings.warn(
            "add_message_sync is deprecated, use add_message_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.add_message(
            conversation_id, message, provider=provider, model=model, metadata=metadata
        )

    def get_messages_sync(self, conversation_id: int) -> list[Message]:
        """Deprecated: use get_messages_async instead."""
        import warnings

        warnings.warn(
            "get_messages_sync is deprecated, use get_messages_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_messages(conversation_id)

    def list_conversations_sync(self, limit: int = 80) -> list[dict[str, Any]]:
        """Deprecated: use list_conversations_async instead."""
        import warnings

        warnings.warn(
            "list_conversations_sync is deprecated, use list_conversations_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_conversations(limit)

    def conversation_transcript_sync(self, conversation_id: int) -> list[dict[str, Any]]:
        """Deprecated: use conversation_transcript_async instead."""
        import warnings

        warnings.warn(
            "conversation_transcript_sync is deprecated, use conversation_transcript_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.conversation_transcript(conversation_id)

    def rename_conversation_sync(self, conversation_id: int, title: str) -> None:
        """Deprecated: use rename_conversation_async instead."""
        import warnings

        warnings.warn(
            "rename_conversation_sync is deprecated, use rename_conversation_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.rename_conversation(conversation_id, title)

    def delete_conversation_sync(self, conversation_id: int) -> None:
        """Deprecated: use delete_conversation_async instead."""
        import warnings

        warnings.warn(
            "delete_conversation_sync is deprecated, use delete_conversation_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_conversation(conversation_id)

    def set_setting_sync(self, key: str, value: Any) -> None:
        """Deprecated: use set_setting_async instead."""
        import warnings

        warnings.warn(
            "set_setting_sync is deprecated, use set_setting_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.set_setting(key, value)

    def get_setting_sync(self, key: str, default: Any = None) -> Any:
        """Deprecated: use get_setting_async instead."""
        import warnings

        warnings.warn(
            "get_setting_sync is deprecated, use get_setting_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_setting(key, default)

    def delete_setting_sync(self, key: str) -> None:
        """Deprecated: use delete_setting_async instead."""
        import warnings

        warnings.warn(
            "delete_setting_sync is deprecated, use delete_setting_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_setting(key)

    def stats_sync(self) -> dict[str, int]:
        """Deprecated: use stats_async instead."""
        import warnings

        warnings.warn("stats_sync is deprecated, use stats_async", DeprecationWarning, stacklevel=2)
        return self.stats()

    def list_routines_sync(self) -> list[Routine]:
        """Deprecated: use list_routines_async instead."""
        import warnings

        warnings.warn(
            "list_routines_sync is deprecated, use list_routines_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_routines()

    def get_routine_sync(self, identifier: int | str) -> Routine | None:
        """Deprecated: use get_routine_async instead."""
        import warnings

        warnings.warn(
            "get_routine_sync is deprecated, use get_routine_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_routine(identifier)

    def save_routine_sync(self, routine: Routine) -> int:
        """Deprecated: use save_routine_async instead."""
        import warnings

        warnings.warn(
            "save_routine_sync is deprecated, use save_routine_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_routine(routine)

    def delete_routine_sync(self, routine_id: int) -> None:
        """Deprecated: use delete_routine_async instead."""
        import warnings

        warnings.warn(
            "delete_routine_sync is deprecated, use delete_routine_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_routine(routine_id)

    def list_schedules_sync(self) -> list[Schedule]:
        """Deprecated: use list_schedules_async instead."""
        import warnings

        warnings.warn(
            "list_schedules_sync is deprecated, use list_schedules_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_schedules()

    def get_schedule_sync(self, routine_id: int) -> Schedule | None:
        """Deprecated: use get_schedule_async instead."""
        import warnings

        warnings.warn(
            "get_schedule_sync is deprecated, use get_schedule_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_schedule(routine_id)

    def set_schedule_sync(self, schedule: Schedule) -> None:
        """Deprecated: use set_schedule_async instead."""
        import warnings

        warnings.warn(
            "set_schedule_sync is deprecated, use set_schedule_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.set_schedule(schedule)

    def clear_schedule_sync(self, routine_id: int) -> None:
        """Deprecated: use clear_schedule_async instead."""
        import warnings

        warnings.warn(
            "clear_schedule_sync is deprecated, use clear_schedule_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.clear_schedule(routine_id)

    def mark_schedule_ran_sync(self, schedule_id: int, when: str, *, disable: bool) -> None:
        """Deprecated: use mark_schedule_ran_async instead."""
        import warnings

        warnings.warn(
            "mark_schedule_ran_sync is deprecated, use mark_schedule_ran_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.mark_schedule_ran(schedule_id, when, disable=disable)

    def list_contacts_sync(self) -> list[Contact]:
        """Deprecated: use list_contacts_async instead."""
        import warnings

        warnings.warn(
            "list_contacts_sync is deprecated, use list_contacts_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_contacts()

    def get_contact_sync(self, contact_id: int) -> Contact | None:
        """Deprecated: use get_contact_async instead."""
        import warnings

        warnings.warn(
            "get_contact_sync is deprecated, use get_contact_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_contact(contact_id)

    def find_contacts_sync(self, term: str) -> list[Contact]:
        """Deprecated: use find_contacts_async instead."""
        import warnings

        warnings.warn(
            "find_contacts_sync is deprecated, use find_contacts_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.find_contacts(term)

    def save_contact_sync(self, contact: Contact) -> int:
        """Deprecated: use save_contact_async instead."""
        import warnings

        warnings.warn(
            "save_contact_sync is deprecated, use save_contact_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_contact(contact)

    def delete_contact_sync(self, contact_id: int) -> None:
        """Deprecated: use delete_contact_async instead."""
        import warnings

        warnings.warn(
            "delete_contact_sync is deprecated, use delete_contact_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_contact(contact_id)

    def list_appointments_sync(
        self, *, since: str | None = None, until: str | None = None
    ) -> list[Appointment]:
        """Deprecated: use list_appointments_async instead."""
        import warnings

        warnings.warn(
            "list_appointments_sync is deprecated, use list_appointments_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_appointments(since=since, until=until)

    def get_appointment_sync(self, appointment_id: int) -> Appointment | None:
        """Deprecated: use get_appointment_async instead."""
        import warnings

        warnings.warn(
            "get_appointment_sync is deprecated, use get_appointment_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_appointment(appointment_id)

    def save_appointment_sync(self, appointment: Appointment) -> int:
        """Deprecated: use save_appointment_async instead."""
        import warnings

        warnings.warn(
            "save_appointment_sync is deprecated, use save_appointment_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_appointment(appointment)

    def delete_appointment_sync(self, appointment_id: int) -> None:
        """Deprecated: use delete_appointment_async instead."""
        import warnings

        warnings.warn(
            "delete_appointment_sync is deprecated, use delete_appointment_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_appointment(appointment_id)

    def mark_appointment_reminded_sync(self, appointment_id: int, when: str) -> None:
        """Deprecated: use mark_appointment_reminded_async instead."""
        import warnings

        warnings.warn(
            "mark_appointment_reminded_sync is deprecated, use mark_appointment_reminded_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.mark_appointment_reminded(appointment_id, when)

    def list_servers_sync(self) -> list[Server]:
        """Deprecated: use list_servers_async instead."""
        import warnings

        warnings.warn(
            "list_servers_sync is deprecated, use list_servers_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_servers()

    def get_server_sync(self, server_id: int) -> Server | None:
        """Deprecated: use get_server_async instead."""
        import warnings

        warnings.warn(
            "get_server_sync is deprecated, use get_server_async", DeprecationWarning, stacklevel=2
        )
        return self.get_server(server_id)

    def find_server_sync(self, alias: str) -> Server | None:
        """Deprecated: use find_server_async instead."""
        import warnings

        warnings.warn(
            "find_server_sync is deprecated, use find_server_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.find_server(alias)

    def save_server_sync(self, server: Server) -> int:
        """Deprecated: use save_server_async instead."""
        import warnings

        warnings.warn(
            "save_server_sync is deprecated, use save_server_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_server(server)

    def delete_server_sync(self, server_id: int) -> None:
        """Deprecated: use delete_server_async instead."""
        import warnings

        warnings.warn(
            "delete_server_sync is deprecated, use delete_server_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_server(server_id)

    def list_ai_agents_sync(self) -> list[dict[str, Any]]:
        """Deprecated: use list_ai_agents_async instead."""
        import warnings

        warnings.warn(
            "list_ai_agents_sync is deprecated, use list_ai_agents_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_ai_agents()

    def get_ai_agent_sync(self, agent_id: int) -> dict[str, Any] | None:
        """Deprecated: use get_ai_agent_async instead."""
        import warnings

        warnings.warn(
            "get_ai_agent_sync is deprecated, use get_ai_agent_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_ai_agent(agent_id)

    def save_ai_agent_sync(self, agent: dict[str, Any]) -> int:
        """Deprecated: use save_ai_agent_async instead."""
        import warnings

        warnings.warn(
            "save_ai_agent_sync is deprecated, use save_ai_agent_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_ai_agent(agent)

    def delete_ai_agent_sync(self, agent_id: int) -> None:
        """Deprecated: use delete_ai_agent_async instead."""
        import warnings

        warnings.warn(
            "delete_ai_agent_sync is deprecated, use delete_ai_agent_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_ai_agent(agent_id)

    def list_communication_agents_sync(self) -> list[dict[str, Any]]:
        """Deprecated: use list_communication_agents_async instead."""
        import warnings

        warnings.warn(
            "list_communication_agents_sync is deprecated, use list_communication_agents_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_communication_agents()

    def get_communication_agent_sync(self, agent_id: int) -> dict[str, Any] | None:
        """Deprecated: use get_communication_agent_async instead."""
        import warnings

        warnings.warn(
            "get_communication_agent_sync is deprecated, use get_communication_agent_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_communication_agent(agent_id)

    def save_communication_agent_sync(self, agent: dict[str, Any]) -> int:
        """Deprecated: use save_communication_agent_async instead."""
        import warnings

        warnings.warn(
            "save_communication_agent_sync is deprecated, use save_communication_agent_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_communication_agent(agent)

    def delete_communication_agent_sync(self, agent_id: int) -> None:
        """Deprecated: use delete_communication_agent_async instead."""
        import warnings

        warnings.warn(
            "delete_communication_agent_sync is deprecated, use delete_communication_agent_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_communication_agent(agent_id)

    def list_user_memories_sync(self, category: str | None = None) -> list[dict[str, Any]]:
        """Deprecated: use list_user_memories_async instead."""
        import warnings

        warnings.warn(
            "list_user_memories_sync is deprecated, use list_user_memories_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_user_memories(category)

    def get_user_memory_sync(self, memory_id: int) -> dict[str, Any] | None:
        """Deprecated: use get_user_memory_async instead."""
        import warnings

        warnings.warn(
            "get_user_memory_sync is deprecated, use get_user_memory_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_user_memory(memory_id)

    def save_user_memory_sync(self, memory: dict[str, Any]) -> int:
        """Deprecated: use save_user_memory_async instead."""
        import warnings

        warnings.warn(
            "save_user_memory_sync is deprecated, use save_user_memory_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_user_memory(memory)

    def delete_user_memory_sync(self, memory_id: int) -> None:
        """Deprecated: use delete_user_memory_async instead."""
        import warnings

        warnings.warn(
            "delete_user_memory_sync is deprecated, use delete_user_memory_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_user_memory(memory_id)

    def clear_user_memories_sync(self) -> None:
        """Deprecated: use clear_user_memories_async instead."""
        import warnings

        warnings.warn(
            "clear_user_memories_sync is deprecated, use clear_user_memories_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.clear_user_memories()

    def increment_memory_access_sync(self, memory_ids: list[int]) -> None:
        """Deprecated: use increment_memory_access_async instead."""
        import warnings

        warnings.warn(
            "increment_memory_access_sync is deprecated, use increment_memory_access_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.increment_memory_access(memory_ids)

    def search_user_memories_sync(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        """Deprecated: use search_user_memories_async instead."""
        import warnings

        warnings.warn(
            "search_user_memories_sync is deprecated, use search_user_memories_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.search_user_memories(query, limit)

    def get_behavior_profile_sync(self) -> dict[str, Any]:
        """Deprecated: use get_behavior_profile_async instead."""
        import warnings

        warnings.warn(
            "get_behavior_profile_sync is deprecated, use get_behavior_profile_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_behavior_profile()

    def set_behavior_feature_sync(self, feature: str, value: str, score: float = 1.0) -> None:
        """Deprecated: use set_behavior_feature_async instead."""
        import warnings

        warnings.warn(
            "set_behavior_feature_sync is deprecated, use set_behavior_feature_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.set_behavior_feature(feature, value, score)

    def log_behavior_action_sync(self, action_type: str, action_payload: str = "") -> None:
        """Deprecated: use log_behavior_action_async instead."""
        import warnings

        warnings.warn(
            "log_behavior_action_sync is deprecated, use log_behavior_action_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.log_behavior_action(action_type, action_payload)

    def get_recent_behavior_logs_sync(self, limit: int = 100) -> list[dict[str, Any]]:
        """Deprecated: use get_recent_behavior_logs_async instead."""
        import warnings

        warnings.warn(
            "get_recent_behavior_logs_sync is deprecated, use get_recent_behavior_logs_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_recent_behavior_logs(limit)

    def search_conversation_messages_sync(
        self, query: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Deprecated: use search_conversation_messages_async instead."""
        import warnings

        warnings.warn(
            "search_conversation_messages_sync is deprecated, use search_conversation_messages_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.search_conversation_messages(query, limit)

    def get_assistant_persona_sync(self) -> dict[str, Any]:
        """Deprecated: use get_assistant_persona_async instead."""
        import warnings

        warnings.warn(
            "get_assistant_persona_sync is deprecated, use get_assistant_persona_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_assistant_persona()

    def save_assistant_persona_sync(self, persona: dict[str, Any]) -> None:
        """Deprecated: use save_assistant_persona_async instead."""
        import warnings

        warnings.warn(
            "save_assistant_persona_sync is deprecated, use save_assistant_persona_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.save_assistant_persona(persona)

    def list_mcp_servers_sync(self) -> list[dict[str, Any]]:
        """Deprecated: use list_mcp_servers_async instead."""
        import warnings

        warnings.warn(
            "list_mcp_servers_sync is deprecated, use list_mcp_servers_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_mcp_servers()

    def save_mcp_server_sync(self, server: dict[str, Any]) -> int:
        """Deprecated: use save_mcp_server_async instead."""
        import warnings

        warnings.warn(
            "save_mcp_server_sync is deprecated, use save_mcp_server_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_mcp_server(server)

    def delete_mcp_server_sync(self, server_id: int) -> None:
        """Deprecated: use delete_mcp_server_async instead."""
        import warnings

        warnings.warn(
            "delete_mcp_server_sync is deprecated, use delete_mcp_server_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_mcp_server(server_id)

    def list_patients_sync(self, search: str = "") -> list[dict[str, Any]]:
        """Deprecated: use list_patients_async instead."""
        import warnings

        warnings.warn(
            "list_patients_sync is deprecated, use list_patients_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_patients(search)

    def get_patient_sync(self, patient_id: int) -> dict[str, Any] | None:
        """Deprecated: use get_patient_async instead."""
        import warnings

        warnings.warn(
            "get_patient_sync is deprecated, use get_patient_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_patient(patient_id)

    def save_patient_sync(self, patient: dict[str, Any]) -> int:
        """Deprecated: use save_patient_async instead."""
        import warnings

        warnings.warn(
            "save_patient_sync is deprecated, use save_patient_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_patient(patient)

    def delete_patient_sync(self, patient_id: int) -> None:
        """Deprecated: use delete_patient_async instead."""
        import warnings

        warnings.warn(
            "delete_patient_sync is deprecated, use delete_patient_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_patient(patient_id)

    def list_patient_records_sync(self, patient_id: int) -> list[dict[str, Any]]:
        """Deprecated: use list_patient_records_async instead."""
        import warnings

        warnings.warn(
            "list_patient_records_sync is deprecated, use list_patient_records_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_patient_records(patient_id)

    def get_patient_record_sync(self, record_id: int) -> dict[str, Any] | None:
        """Deprecated: use get_patient_record_async instead."""
        import warnings

        warnings.warn(
            "get_patient_record_sync is deprecated, use get_patient_record_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_patient_record(record_id)

    def save_patient_record_sync(self, record: dict[str, Any]) -> int:
        """Deprecated: use save_patient_record_async instead."""
        import warnings

        warnings.warn(
            "save_patient_record_sync is deprecated, use save_patient_record_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.save_patient_record(record)

    def set_record_ai_sync(
        self, record_id: int, summary: str, flags: str, ai_json: str = ""
    ) -> None:
        """Deprecated: use set_record_ai_async instead."""
        import warnings

        warnings.warn(
            "set_record_ai_sync is deprecated, use set_record_ai_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.set_record_ai(record_id, summary, flags, ai_json)

    def delete_patient_record_sync(self, record_id: int) -> None:
        """Deprecated: use delete_patient_record_async instead."""
        import warnings

        warnings.warn(
            "delete_patient_record_sync is deprecated, use delete_patient_record_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_patient_record(record_id)

    def list_record_files_sync(self, record_id: int) -> list[dict[str, Any]]:
        """Deprecated: use list_record_files_async instead."""
        import warnings

        warnings.warn(
            "list_record_files_sync is deprecated, use list_record_files_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.list_record_files(record_id)

    def add_record_file_sync(self, file: dict[str, Any]) -> int:
        """Deprecated: use add_record_file_async instead."""
        import warnings

        warnings.warn(
            "add_record_file_sync is deprecated, use add_record_file_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.add_record_file(file)

    def get_record_file_sync(self, file_id: int) -> dict[str, Any] | None:
        """Deprecated: use get_record_file_async instead."""
        import warnings

        warnings.warn(
            "get_record_file_sync is deprecated, use get_record_file_async",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_record_file(file_id)

    def delete_record_file_sync(self, file_id: int) -> None:
        """Deprecated: use delete_record_file_async instead."""
        import warnings

        warnings.warn(
            "delete_record_file_sync is deprecated, use delete_record_file_async",
            DeprecationWarning,
            stacklevel=2,
        )
        self.delete_record_file(file_id)


# --- Async wrapper classes (module-level for mypy compatibility) ---


class _AsyncCursor:
    """Async cursor that holds fetched rows in memory."""

    def __init__(self, rows: list[sqlite3.Row]) -> None:
        self._rows = rows
        self._index = 0

    async def fetchone(self) -> sqlite3.Row | None:
        if self._index < len(self._rows):
            row = self._rows[self._index]
            self._index += 1
            return row
        return None

    async def fetchall(self) -> list[sqlite3.Row]:
        rows = self._rows[self._index :]
        self._index = len(self._rows)
        return rows

    async def __aiter__(self) -> AsyncIterator[sqlite3.Row]:
        for row in self._rows[self._index :]:
            yield row


class _AsyncConnectionWrapper:
    """Wrapper to make sync sqlite3 connection appear async."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        loop: asyncio.AbstractEventLoop,
        db_class: type[Database],
    ):
        self._conn = connection
        self._loop = loop
        self._db_class = db_class

    async def execute(self, query: str, params: tuple[Any, ...] = ()) -> _AsyncCursor:
        # Execute and fetch all in the same thread to avoid cross-thread cursor issues
        def _execute_and_fetch() -> list[sqlite3.Row]:
            cursor = self._conn.execute(query, params)
            return cursor.fetchall()

        rows = await self._loop.run_in_executor(None, _execute_and_fetch)
        return _AsyncCursor(rows)

    async def executemany(self, query: str, params_list: list[tuple[Any, ...]]) -> None:
        def _executemany() -> None:
            self._conn.executemany(query, params_list)

        return await self._loop.run_in_executor(None, _executemany)

    async def commit(self) -> None:
        return await self._loop.run_in_executor(None, self._conn.commit)

    async def rollback(self) -> None:
        return await self._loop.run_in_executor(None, self._conn.rollback)

    async def close(self) -> None:
        return await self._loop.run_in_executor(None, self._conn.close)

    def __getattr__(self, name: str) -> Any:
        # Delegate other attributes to the wrapped connection
        return getattr(self._conn, name)
