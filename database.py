import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "helpdesk.db")))


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('employee', 'admin'))
            );
            CREATE TABLE IF NOT EXISTS ticket_offers (
                offer_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(user_id),
                issue TEXT NOT NULL,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(user_id),
                issue TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open'
                    CHECK (status IN ('Open', 'In Progress', 'Resolved')),
                created_at TEXT NOT NULL,
                offer_id TEXT UNIQUE REFERENCES ticket_offers(offer_id)
            );
            CREATE TABLE IF NOT EXISTS chat_history (
                chat_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(user_id),
                message TEXT NOT NULL,
                sender TEXT NOT NULL CHECK (sender IN ('user', 'assistant')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS uploaded_documents (
                document_id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_name TEXT NOT NULL,
                stored_name TEXT NOT NULL UNIQUE,
                sha256 TEXT NOT NULL UNIQUE,
                uploaded_at TEXT NOT NULL,
                source_id TEXT,
                is_sample INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        ticket_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(tickets)").fetchall()
        }
        if "offer_id" not in ticket_columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN offer_id TEXT")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_offer_id "
            "ON tickets(offer_id) WHERE offer_id IS NOT NULL"
        )

        document_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(uploaded_documents)").fetchall()
        }
        if "source_id" not in document_columns:
            connection.execute("ALTER TABLE uploaded_documents ADD COLUMN source_id TEXT")
        if "is_sample" not in document_columns:
            connection.execute(
                "ALTER TABLE uploaded_documents ADD COLUMN is_sample INTEGER NOT NULL DEFAULT 0"
            )
        connection.execute(
            "UPDATE uploaded_documents SET source_id = stored_name "
            "WHERE source_id IS NULL OR source_id = ''"
        )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_user(name: str, email: str, password_hash: str, role: str = "employee") -> int:
    with get_connection() as connection:
        cursor = connection.execute(
            "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            (name.strip(), email.strip().lower(), password_hash, role),
        )
        return int(cursor.lastrowid)


def find_user_by_email(email: str) -> sqlite3.Row | None:
    with get_connection() as connection:
        return connection.execute(
            "SELECT user_id, name, email, password_hash, role FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()


def find_user_by_id(user_id: int) -> sqlite3.Row | None:
    with get_connection() as connection:
        return connection.execute(
            "SELECT user_id, name, email, role FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()


def save_chat_message(user_id: int, message: str, sender: str) -> None:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO chat_history (user_id, message, sender, created_at) VALUES (?, ?, ?, ?)",
            (user_id, message, sender, utc_now()),
        )


def get_chat_history(user_id: int, limit: int = 100) -> list[sqlite3.Row]:
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT chat_id, message, sender, created_at
            FROM chat_history WHERE user_id = ?
            ORDER BY chat_id DESC LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return list(reversed(rows))


def create_ticket_offer(user_id: int, offer_id: str, issue: str) -> None:
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO ticket_offers (offer_id, user_id, issue, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (offer_id, user_id, issue.strip(), utc_now()),
        )


def resolve_ticket_offer(user_id: int, offer_id: str, confirmed: bool) -> dict:
    with get_connection() as connection:
        offer = connection.execute(
            """
            SELECT offer_id, issue, resolved_at
            FROM ticket_offers WHERE offer_id = ? AND user_id = ?
            """,
            (offer_id, user_id),
        ).fetchone()
        if offer is None:
            raise LookupError("Ticket offer was not found.")

        existing_ticket = connection.execute(
            "SELECT ticket_id, status FROM tickets WHERE offer_id = ? AND user_id = ?",
            (offer_id, user_id),
        ).fetchone()
        if existing_ticket is not None:
            return {
                "created": True,
                "ticket_id": existing_ticket["ticket_id"],
                "status": existing_ticket["status"],
                "message": (
                    f"IT support ticket #{existing_ticket['ticket_id']} is already created "
                    f"with status {existing_ticket['status']}."
                ),
            }
        if offer["resolved_at"] is not None:
            return {"created": False, "message": "No ticket was created."}
        if not confirmed:
            connection.execute(
                "UPDATE ticket_offers SET resolved_at = ? WHERE offer_id = ?",
                (utc_now(), offer_id),
            )
            return {"created": False, "message": "No ticket was created."}

        cursor = connection.execute(
            """
            INSERT INTO tickets (user_id, issue, status, created_at, offer_id)
            VALUES (?, ?, 'Open', ?, ?)
            """,
            (user_id, offer["issue"], utc_now(), offer_id),
        )
        ticket_id = int(cursor.lastrowid)
        connection.execute(
            "UPDATE ticket_offers SET resolved_at = ? WHERE offer_id = ?",
            (utc_now(), offer_id),
        )
        return {
            "created": True,
            "ticket_id": ticket_id,
            "status": "Open",
            "message": f"IT support ticket #{ticket_id} was created with status Open.",
        }


def get_user_tickets(user_id: int) -> list[sqlite3.Row]:
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT ticket_id, issue, status, created_at
            FROM tickets WHERE user_id = ? ORDER BY ticket_id DESC
            """,
            (user_id,),
        ).fetchall()


def get_all_tickets() -> list[sqlite3.Row]:
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT t.ticket_id, t.user_id, u.name, u.email, t.issue, t.status, t.created_at
            FROM tickets AS t JOIN users AS u ON u.user_id = t.user_id
            ORDER BY t.ticket_id DESC
            """
        ).fetchall()


def update_ticket_status(ticket_id: int, status: str) -> bool:
    with get_connection() as connection:
        cursor = connection.execute(
            "UPDATE tickets SET status = ? WHERE ticket_id = ?",
            (status, ticket_id),
        )
        return cursor.rowcount == 1


def find_document_by_hash(
    sha256: str,
    exclude_document_id: int | None = None,
) -> sqlite3.Row | None:
    with get_connection() as connection:
        if exclude_document_id is not None:
            return connection.execute(
                """
                SELECT document_id, display_name, stored_name, sha256, source_id, is_sample
                FROM uploaded_documents WHERE sha256 = ? AND document_id != ?
                """,
                (sha256, exclude_document_id),
            ).fetchone()
        return connection.execute(
            """
            SELECT document_id, display_name, stored_name, sha256, source_id, is_sample
            FROM uploaded_documents WHERE sha256 = ?
            """,
            (sha256,),
        ).fetchone()


def find_document_by_id(document_id: int) -> sqlite3.Row | None:
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT document_id, display_name, stored_name, sha256, source_id, is_sample, uploaded_at
            FROM uploaded_documents WHERE document_id = ?
            """,
            (document_id,),
        ).fetchone()


def add_uploaded_document(
    display_name: str,
    stored_name: str,
    sha256: str,
    source_id: str,
    is_sample: bool = False,
) -> int:
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO uploaded_documents
                (display_name, stored_name, sha256, uploaded_at, source_id, is_sample)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (display_name, stored_name, sha256, utc_now(), source_id, int(is_sample)),
        )
        return int(cursor.lastrowid)


def update_uploaded_document(
    document_id: int,
    display_name: str,
    stored_name: str,
    sha256: str,
    source_id: str,
) -> None:
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE uploaded_documents
            SET display_name = ?, stored_name = ?, sha256 = ?, source_id = ?, uploaded_at = ?
            WHERE document_id = ?
            """,
            (display_name, stored_name, sha256, source_id, utc_now(), document_id),
        )
        if cursor.rowcount != 1:
            raise LookupError("Document was not found.")


def delete_uploaded_document(document_id: int) -> bool:
    with get_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM uploaded_documents WHERE document_id = ?",
            (document_id,),
        )
        return cursor.rowcount == 1


def get_uploaded_documents() -> list[sqlite3.Row]:
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT document_id, display_name, uploaded_at, is_sample
            FROM uploaded_documents ORDER BY document_id DESC
            """
        ).fetchall()
