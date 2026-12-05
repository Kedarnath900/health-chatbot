from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path

from flask import current_app


@contextmanager
def _connect():
    path = Path(current_app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db():
    with _connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                email TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS alert_subscriptions (
                email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
                location TEXT NOT NULL,
                topics TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (email, location)
            );
            CREATE TABLE IF NOT EXISTS user_preferences (
                email TEXT PRIMARY KEY REFERENCES users(email) ON DELETE CASCADE,
                language TEXT NOT NULL DEFAULT 'en',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS symptom_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
                symptoms TEXT NOT NULL,
                duration TEXT NOT NULL,
                severity TEXT NOT NULL,
                age_group TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS symptom_checks_by_account
                ON symptom_checks (email, id DESC);
            CREATE TABLE IF NOT EXISTS wearable_checkins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
                heart_rate INTEGER NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS wearable_checkins_by_account
                ON wearable_checkins (email, id DESC);
            """
        )


def create_user(name, email, password_hash):
    try:
        with _connect() as connection:
            connection.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                (name, email, password_hash),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def get_user_by_email(email):
    with _connect() as connection:
        row = connection.execute(
            "SELECT name, email, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
    return dict(row) if row else None


def count_users():
    with _connect() as connection:
        row = connection.execute("SELECT COUNT(*) AS total FROM users").fetchone()
    return row["total"]


def get_user_language(email):
    with _connect() as connection:
        row = connection.execute(
            "SELECT language FROM user_preferences WHERE email = ?", (email,)
        ).fetchone()
    return row["language"] if row else "en"


def save_user_language(email, language):
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO user_preferences (email, language)
            VALUES (?, ?)
            ON CONFLICT(email) DO UPDATE SET
                language = excluded.language, updated_at = CURRENT_TIMESTAMP
            """,
            (email, language),
        )


def save_subscription(email, location, topics):
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO alert_subscriptions (email, location, topics)
            VALUES (?, ?, ?)
            ON CONFLICT(email, location) DO UPDATE SET
                topics = excluded.topics, updated_at = CURRENT_TIMESTAMP
            """,
            (email, location, json.dumps(topics)),
        )


def save_symptom_check(email, symptoms, duration, severity, age_group, result):
    with _connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO symptom_checks
                (email, symptoms, duration, severity, age_group, result_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (email, symptoms, duration, severity, age_group, json.dumps(result)),
        )
    return cursor.lastrowid


def save_wearable_checkin(email, heart_rate, record_id=None):
    with _connect() as connection:
        if record_id is None:
            cursor = connection.execute(
                "INSERT INTO wearable_checkins (email, heart_rate) VALUES (?, ?)",
                (email, heart_rate),
            )
            return cursor.lastrowid
        cursor = connection.execute(
            """
            UPDATE wearable_checkins
            SET heart_rate = ?, recorded_at = CURRENT_TIMESTAMP
            WHERE id = ? AND email = ?
            """,
            (heart_rate, record_id, email),
        )
        return record_id if cursor.rowcount == 1 else None


def get_account_data(email):
    with _connect() as connection:
        language = connection.execute(
            "SELECT language FROM user_preferences WHERE email = ?", (email,)
        ).fetchone()
        alerts = connection.execute(
            """
            SELECT location, topics, updated_at
            FROM alert_subscriptions
            WHERE email = ?
            ORDER BY location COLLATE NOCASE
            """,
            (email,),
        ).fetchall()
        symptom_count = connection.execute(
            "SELECT COUNT(*) AS total FROM symptom_checks WHERE email = ?",
            (email,),
        ).fetchone()["total"]
        symptom_checks = connection.execute(
            """
            SELECT id, symptoms, duration, severity, age_group, result_json, created_at
            FROM symptom_checks
            WHERE email = ?
            ORDER BY id DESC
            LIMIT 50
            """,
            (email,),
        ).fetchall()
        wearable_count = connection.execute(
            "SELECT COUNT(*) AS total FROM wearable_checkins WHERE email = ?",
            (email,),
        ).fetchone()["total"]
        wearable_readings = connection.execute(
            """
            SELECT id, heart_rate, recorded_at
            FROM wearable_checkins
            WHERE email = ?
            ORDER BY id DESC
            LIMIT 25
            """,
            (email,),
        ).fetchall()
    return {
        "profile": {"language": language["language"] if language else "en"},
        "alert_preferences": [
            {
                "location": row["location"],
                "topics": json.loads(row["topics"]),
                "updated_at": row["updated_at"],
            }
            for row in alerts
        ],
        "symptom_checks": [
            {
                "id": row["id"],
                "symptoms": row["symptoms"],
                "duration": row["duration"],
                "severity": row["severity"],
                "age_group": row["age_group"],
                "result": json.loads(row["result_json"]),
                "created_at": row["created_at"],
            }
            for row in symptom_checks
        ],
        "symptom_check_count": symptom_count,
        "wearable_readings": [
            {
                "id": row["id"],
                "heart_rate": row["heart_rate"],
                "recorded_at": row["recorded_at"],
            }
            for row in wearable_readings
        ],
        "wearable_reading_count": wearable_count,
    }


def delete_account_data(email):
    with _connect() as connection:
        connection.execute("DELETE FROM alert_subscriptions WHERE email = ?", (email,))
        connection.execute("DELETE FROM symptom_checks WHERE email = ?", (email,))
        connection.execute("DELETE FROM wearable_checkins WHERE email = ?", (email,))
        connection.execute("DELETE FROM user_preferences WHERE email = ?", (email,))
