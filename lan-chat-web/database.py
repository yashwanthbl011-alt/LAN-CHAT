"""
database.py - SQLite persistence layer for the LAN-Based Chat Application.

Stores registered user accounts and chat messages in a local SQLite file
(`chat.db`) so the entire application runs offline with zero external database
servers. Every query uses parameterized `?` placeholders to prevent SQL
injection, and WAL (Write-Ahead Logging) mode is enabled so concurrent OS
threads from Flask-SocketIO can read and write reliably.
"""

from contextlib import contextmanager
from datetime import datetime
import os
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "chat.db")


@contextmanager
def get_db_connection(db_path: str = DB_PATH):
    """Open a short-lived SQLite connection with row access and safe cleanup."""
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str = DB_PATH) -> None:
    """Create the users and messages tables if they do not already exist."""
    with get_db_connection(db_path) as conn:
        # WAL mode reduces lock contention across Flask-SocketIO worker threads.
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (sender_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_messages_id
            ON messages(id DESC);
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS private_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                recipient_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (sender_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (recipient_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_private_messages_pair
            ON private_messages(sender_id, recipient_id, id DESC);
            """
        )


def create_user(
    username: str, password_hash: str, db_path: str = DB_PATH
) -> Tuple[bool, Optional[str]]:
    """Insert a new user with a hashed password. Returns (success, error_message)."""
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with get_db_connection(db_path) as conn:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, created_at)
                VALUES (?, ?, ?);
                """,
                (username, password_hash, created_at),
            )
        return True, None
    except sqlite3.IntegrityError:
        return False, "Username is already taken."


def get_user_by_username(
    username: str, db_path: str = DB_PATH
) -> Optional[Dict[str, Any]]:
    """Fetch a user record by exact username using a parameterized query."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, username, password_hash, created_at
            FROM users
            WHERE username = ?;
            """,
            (username,),
        ).fetchone()
    return dict(row) if row is not None else None


def get_user_by_id(
    user_id: int, db_path: str = DB_PATH
) -> Optional[Dict[str, Any]]:
    """Fetch a user record by primary key ID."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, username, password_hash, created_at
            FROM users
            WHERE id = ?;
            """,
            (user_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def save_message(
    sender_id: int, content: str, db_path: str = DB_PATH
) -> Dict[str, Any]:
    """Persist a chat message and return the saved record with sender username."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO messages (sender_id, content, timestamp)
            VALUES (?, ?, ?);
            """,
            (sender_id, content, timestamp),
        )
        message_id = cursor.lastrowid
        row = conn.execute(
            """
            SELECT m.id, m.sender_id, u.username, m.content, m.timestamp
            FROM messages AS m
            JOIN users AS u ON u.id = m.sender_id
            WHERE m.id = ?;
            """,
            (message_id,),
        ).fetchone()
    return dict(row)


def get_recent_messages(
    limit: int = 100, db_path: str = DB_PATH
) -> List[Dict[str, Any]]:
    """Load the last `limit` messages in chronological order (oldest first)."""
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT m.id, m.sender_id, u.username, m.content, m.timestamp
            FROM messages AS m
            JOIN users AS u ON u.id = m.sender_id
            ORDER BY m.id DESC
            LIMIT ?;
            """,
            (limit,),
        ).fetchall()
    # Reverse so the UI renders oldest-to-newest from top to bottom.
    return [dict(row) for row in reversed(rows)]


def get_all_usernames(db_path: str = DB_PATH) -> List[str]:
    """Return all registered usernames sorted alphabetically."""
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT username
            FROM users
            ORDER BY LOWER(username) ASC;
            """
        ).fetchall()
    return [row["username"] for row in rows]


def save_private_message(
    sender_id: int, recipient_id: int, content: str, db_path: str = DB_PATH
) -> Dict[str, Any]:
    """Persist a 1-to-1 private message visible only to sender and recipient."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO private_messages (sender_id, recipient_id, content, timestamp)
            VALUES (?, ?, ?, ?);
            """,
            (sender_id, recipient_id, content, timestamp),
        )
        message_id = cursor.lastrowid
        row = conn.execute(
            """
            SELECT pm.id,
                   pm.sender_id,
                   s.username AS sender_username,
                   pm.recipient_id,
                   r.username AS recipient_username,
                   pm.content,
                   pm.timestamp
            FROM private_messages AS pm
            JOIN users AS s ON s.id = pm.sender_id
            JOIN users AS r ON r.id = pm.recipient_id
            WHERE pm.id = ?;
            """,
            (message_id,),
        ).fetchone()
    return dict(row)


def get_private_messages(
    user_a_id: int, user_b_id: int, limit: int = 100, db_path: str = DB_PATH
) -> List[Dict[str, Any]]:
    """Load the last `limit` private messages strictly between user_a and user_b."""
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT pm.id,
                   pm.sender_id,
                   s.username AS sender_username,
                   pm.recipient_id,
                   r.username AS recipient_username,
                   pm.content,
                   pm.timestamp
            FROM private_messages AS pm
            JOIN users AS s ON s.id = pm.sender_id
            JOIN users AS r ON r.id = pm.recipient_id
            WHERE (pm.sender_id = ? AND pm.recipient_id = ?)
               OR (pm.sender_id = ? AND pm.recipient_id = ?)
            ORDER BY pm.id DESC
            LIMIT ?;
            """,
            (user_a_id, user_b_id, user_b_id, user_a_id, limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]
