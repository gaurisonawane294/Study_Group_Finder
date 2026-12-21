"""SQLite database setup and helper functions for Study Group Finder."""

import hashlib
import hmac
import os
import secrets
import sqlite3

# Database lives inside backend/, completely outside frontend/
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "study_groups.db")

PBKDF2_ITERATIONS = 100_000


def get_connection():
    """Open a SQLite connection with foreign keys and dict-like rows enabled."""
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create the three required tables if they do not already exist."""
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            )
            """
        )
        # "groups" is quoted because GROUP is a reserved SQL keyword.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS "groups" (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                subject TEXT NOT NULL,
                meeting_time TEXT NOT NULL,
                seats INTEGER NOT NULL CHECK (seats >= 1),
                leader_id INTEGER NOT NULL,
                FOREIGN KEY (leader_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        # Composite primary key enforces one membership per user per group.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS members (
                group_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (group_id, user_id),
                FOREIGN KEY (group_id) REFERENCES "groups"(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def hash_password(password):
    """Hash a password with a fresh random salt using PBKDF2-SHA256."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"{salt}${digest}"


def verify_password(password, stored_hash):
    """Verify a password against a stored 'salt$hash' string safely."""
    try:
        salt, expected_digest = stored_hash.split("$", 1)
    except ValueError:
        return False
    actual_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return hmac.compare_digest(actual_digest, expected_digest)

