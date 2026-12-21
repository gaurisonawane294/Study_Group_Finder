"""Study Group Finder backend using Python's built-in http.server and sqlite3.

Serves only the frontend/ folder so backend code and study_groups.db cannot be
downloaded. All SQL queries use parameterized placeholders (?).
"""

from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import sqlite3
import threading
from urllib.parse import parse_qs, unquote, urlparse

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.realpath(os.path.join(BASE_DIR, "..", "frontend"))
ALLOWED_EXTENSIONS = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
}

SESSION_COOKIE = "sgf_session"
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
GROUP_ID_PATTERN = re.compile(r"^/api/groups/(\d+)(?:/(join|leave|members))?$")
MAX_BODY_BYTES = 16_384
MAX_SEATS = 100

# Allowlisted ORDER BY clauses so user input is never interpolated into SQL.
SORT_SQL = {
    "newest": "g.id DESC",
    "seats_asc": "(g.seats - COUNT(m.user_id)) ASC, g.id DESC",
    "seats_desc": "(g.seats - COUNT(m.user_id)) DESC, g.id DESC",
    "subject": "LOWER(g.subject) ASC, LOWER(g.name) ASC",
}

# In-memory sessions keep the SQLite schema strictly to 3 tables.
# Restarting the server simply logs everyone out.
SESSIONS = {}
SESSIONS_LOCK = threading.Lock()


class StudyGroupHandler(BaseHTTPRequestHandler):
    """Handles JSON API requests and serves only the frontend/ directory."""

    def log_message(self, format, *args):
        print(f"[HTTP] {self.address_string()} - {format % args}")

    # ── Response & input helpers ────────────────────────────────────────────

    def send_json(self, status, payload, extra_headers=None):
        """Send a JSON response with safe default headers."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        """Read and parse a small JSON request body."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, "Invalid Content-Length header."
        if length < 0 or length > MAX_BODY_BYTES:
            return None, "Request body is too large."
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "Invalid JSON payload."
        if not isinstance(data, dict):
            return None, "JSON body must be an object."
        return data, None

    def validate_group_fields(self, data):
        """Validate group name, subject, day/time, and seat limit."""
        name = str(data.get("name", "")).strip()
        subject = str(data.get("subject", "")).strip()
        meeting_time = str(data.get("meeting_time", "")).strip()
        raw_seats = data.get("seats")

        if len(name) < 3 or len(name) > 80:
            return None, "Group name must be between 3 and 80 characters."
        if len(subject) < 2 or len(subject) > 50:
            return None, "Subject must be between 2 and 50 characters."
        if len(meeting_time) < 3 or len(meeting_time) > 80:
            return None, "Day and time must be between 3 and 80 characters."

        try:
            if isinstance(raw_seats, bool):
                raise ValueError("Boolean is not a valid seat count")
            seats = int(raw_seats)
            if str(raw_seats).strip() != str(seats):
                raise ValueError("Seats must be a whole number")
        except (TypeError, ValueError):
            return None, "Seats must be a whole number."

        if seats < 1 or seats > MAX_SEATS:
            return None, f"Seats must be between 1 and {MAX_SEATS}."

        return {
            "name": name,
            "subject": subject,
            "meeting_time": meeting_time,
            "seats": seats,
        }, None

    # ── Session helpers ─────────────────────────────────────────────────────

    def get_session_token(self):
        """Extract the session token from the Cookie header."""
        header = self.headers.get("Cookie", "")
        if not header:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(header)
        except Exception:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel else None

    def get_current_user(self):
        """Return the logged-in user dict from SQLite, or None."""
        token = self.get_session_token()
        if not token:
            return None
        with SESSIONS_LOCK:
            user_id = SESSIONS.get(token)
        if not user_id:
            return None
        conn = db.get_connection()
        try:
            row = conn.execute(
                "SELECT id, name, email FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            with SESSIONS_LOCK:
                SESSIONS.pop(token, None)
            return None
        return dict(row)

    def require_user(self):
        """Return the current user, or send 401 and return None."""
        user = self.get_current_user()
        if not user:
            self.send_json(401, {"error": "Please log in first."})
            return None
        return user

    def create_session_cookie(self, user_id):
        """Create a random session token and return its Set-Cookie header."""
        token = secrets.token_hex(32)
        with SESSIONS_LOCK:
            SESSIONS[token] = user_id
        return f"{SESSION_COOKIE}={token}; HttpOnly; SameSite=Lax; Path=/"

    def clear_session_cookie(self):
        """Delete the current session token and return an expiring cookie."""
        token = self.get_session_token()
        if token:
            with SESSIONS_LOCK:
                SESSIONS.pop(token, None)
        return f"{SESSION_COOKIE}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"

    # ── Static file serving (frontend/ only) ────────────────────────────────

    def serve_frontend_file(self, path):
        """Serve only allowlisted static files inside frontend/."""
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        decoded = unquote(path)
        rel_path = "index.html" if decoded in ("", "/") else decoded.lstrip("/")
        if "\x00" in rel_path or rel_path.startswith("."):
            self.send_json(404, {"error": "File not found."})
            return

        candidate = os.path.realpath(os.path.join(FRONTEND_DIR, rel_path))
        try:
            inside_frontend = os.path.commonpath([FRONTEND_DIR, candidate]) == FRONTEND_DIR
        except ValueError:
            inside_frontend = False

        if not inside_frontend or not os.path.isfile(candidate):
            self.send_json(404, {"error": "File not found."})
            return

        ext = os.path.splitext(candidate)[1].lower()
        content_type = ALLOWED_EXTENSIONS.get(ext)
        if not content_type:
            self.send_json(403, {"error": "Access denied."})
            return

        with open(candidate, "rb") as file_obj:
            content = file_obj.read()

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    # ── HTTP method routing ─────────────────────────────────────────────────

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/me":
            self.handle_me()
            return

        if path == "/api/groups":
            self.handle_list_groups(parse_qs(parsed.query))
            return

        match = GROUP_ID_PATTERN.match(path)
        if match and match.group(2) == "members":
            self.handle_group_members(int(match.group(1)))
            return

        if path.startswith("/api/"):
            self.send_json(404, {"error": "API endpoint not found."})
            return

        self.serve_frontend_file(path)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/register":
            self.handle_register()
        elif path == "/api/login":
            self.handle_login()
        elif path == "/api/logout":
            self.handle_logout()
        elif path == "/api/groups":
            self.handle_create_group()
        else:
            match = GROUP_ID_PATTERN.match(path)
            if match and match.group(2) == "join":
                self.handle_join_group(int(match.group(1)))
            elif match and match.group(2) == "leave":
                self.handle_leave_group(int(match.group(1)))
            else:
                self.send_json(404, {"error": "API endpoint not found."})

    def do_PUT(self):
        path = urlparse(self.path).path
        match = GROUP_ID_PATTERN.match(path)
        if match and match.group(2) is None:
            self.handle_update_group(int(match.group(1)))
        else:
            self.send_json(404, {"error": "API endpoint not found."})

    def do_DELETE(self):
        path = urlparse(self.path).path
        match = GROUP_ID_PATTERN.match(path)
        if match and match.group(2) is None:
            self.handle_delete_group(int(match.group(1)))
        else:
            self.send_json(404, {"error": "API endpoint not found."})

    # ── Auth handlers ───────────────────────────────────────────────────────

    def handle_me(self):
        user = self.require_user()
        if not user:
            return
        self.send_json(200, {"user": user})

    def handle_register(self):
        data, error = self.read_json_body()
        if error:
            self.send_json(400, {"error": error})
            return

        name = str(data.get("name", "")).strip()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))

        if len(name) < 2 or len(name) > 60:
            self.send_json(400, {"error": "Name must be between 2 and 60 characters."})
            return
        if not EMAIL_PATTERN.match(email) or len(email) > 120:
            self.send_json(400, {"error": "Please enter a valid email address."})
            return
        if len(password) < 6 or len(password) > 128:
            self.send_json(400, {"error": "Password must be at least 6 characters long."})
            return

        password_hash = db.hash_password(password)
        conn = db.get_connection()
        try:
            cursor = conn.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                (name, email, password_hash),
            )
            conn.commit()
            user_id = cursor.lastrowid
        except sqlite3.IntegrityError:
            self.send_json(409, {"error": "An account with this email already exists."})
            return
        finally:
            conn.close()

        user = {"id": user_id, "name": name, "email": email}
        cookie = self.create_session_cookie(user_id)
        self.send_json(201, {"user": user}, {"Set-Cookie": cookie})

    def handle_login(self):
        data, error = self.read_json_body()
        if error:
            self.send_json(400, {"error": error})
            return

        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        if not email or not password:
            self.send_json(400, {"error": "Email and password are required."})
            return

        conn = db.get_connection()
        try:
            row = conn.execute(
                "SELECT id, name, email, password_hash FROM users WHERE email = ?",
                (email,),
            ).fetchone()
        finally:
            conn.close()

        if not row or not db.verify_password(password, row["password_hash"]):
            self.send_json(401, {"error": "Invalid email or password."})
            return

        user = {"id": row["id"], "name": row["name"], "email": row["email"]}
        cookie = self.create_session_cookie(row["id"])
        self.send_json(200, {"user": user}, {"Set-Cookie": cookie})

    def handle_logout(self):
        cookie = self.clear_session_cookie()
        self.send_json(200, {"ok": True}, {"Set-Cookie": cookie})

    # ── Group handlers ──────────────────────────────────────────────────────

    def handle_list_groups(self, query):
        user = self.require_user()
        if not user:
            return

        subject = query.get("subject", [""])[0].strip()
        filter_mode = query.get("filter", ["all"])[0].strip().lower()
        sort_key = query.get("sort", ["newest"])[0].strip().lower()
        order_sql = SORT_SQL.get(sort_key, SORT_SQL["newest"])

        where_clauses = []
        params = [user["id"]]

        if subject:
            where_clauses.append("LOWER(g.subject) LIKE ?")
            params.append(f"%{subject.lower()}%")

        if filter_mode == "joined":
            where_clauses.append(
                "EXISTS (SELECT 1 FROM members me WHERE me.group_id = g.id AND me.user_id = ?)"
            )
            params.append(user["id"])
        elif filter_mode == "leading":
            where_clauses.append("g.leader_id = ?")
            params.append(user["id"])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        having_sql = "HAVING COUNT(m.user_id) < g.seats" if filter_mode == "open" else ""

        sql = f"""
            SELECT
                g.id,
                g.name,
                g.subject,
                g.meeting_time,
                g.seats,
                g.leader_id,
                u.name AS leader_name,
                COUNT(m.user_id) AS member_count,
                MAX(CASE WHEN m.user_id = ? THEN 1 ELSE 0 END) AS is_member
            FROM "groups" g
            JOIN users u ON u.id = g.leader_id
            LEFT JOIN members m ON m.group_id = g.id
            {where_sql}
            GROUP BY g.id
            {having_sql}
            ORDER BY {order_sql}
        """

        conn = db.get_connection()
        try:
            rows = conn.execute(sql, params).fetchall()
            subject_rows = conn.execute(
                'SELECT DISTINCT subject FROM "groups" ORDER BY LOWER(subject) ASC'
            ).fetchall()
            stat_rows = conn.execute(
                """
                SELECT
                    g.seats,
                    g.leader_id,
                    COUNT(m.user_id) AS member_count,
                    MAX(CASE WHEN m.user_id = ? THEN 1 ELSE 0 END) AS is_member
                FROM "groups" g
                LEFT JOIN members m ON m.group_id = g.id
                GROUP BY g.id
                """,
                (user["id"],),
            ).fetchall()
        finally:
            conn.close()

        groups = []
        for row in rows:
            member_count = int(row["member_count"])
            seats = int(row["seats"])
            groups.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "subject": row["subject"],
                    "meeting_time": row["meeting_time"],
                    "seats": seats,
                    "member_count": member_count,
                    "seats_left": max(0, seats - member_count),
                    "leader_id": row["leader_id"],
                    "leader_name": row["leader_name"],
                    "is_member": bool(row["is_member"]),
                    "is_leader": row["leader_id"] == user["id"],
                }
            )

        stats = {
            "total_groups": len(stat_rows),
            "total_open_seats": sum(max(0, r["seats"] - r["member_count"]) for r in stat_rows),
            "joined_count": sum(1 for r in stat_rows if r["is_member"]),
            "leading_count": sum(1 for r in stat_rows if r["leader_id"] == user["id"]),
            "open_groups_count": sum(1 for r in stat_rows if r["member_count"] < r["seats"]),
        }

        self.send_json(
            200,
            {
                "groups": groups,
                "subjects": [r["subject"] for r in subject_rows],
                "stats": stats,
            },
        )

    def handle_create_group(self):
        user = self.require_user()
        if not user:
            return

        data, error = self.read_json_body()
        if error:
            self.send_json(400, {"error": error})
            return

        fields, field_error = self.validate_group_fields(data)
        if field_error:
            self.send_json(400, {"error": field_error})
            return

        conn = db.get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """
                INSERT INTO "groups" (name, subject, meeting_time, seats, leader_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    fields["name"],
                    fields["subject"],
                    fields["meeting_time"],
                    fields["seats"],
                    user["id"],
                ),
            )
            group_id = cursor.lastrowid
            # Leader automatically takes the first seat in their new group.
            conn.execute(
                "INSERT INTO members (group_id, user_id) VALUES (?, ?)",
                (group_id, user["id"]),
            )
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            self.send_json(500, {"error": "Could not create the study group."})
            return
        finally:
            conn.close()

        self.send_json(
            201,
            {
                "group": {
                    "id": group_id,
                    "name": fields["name"],
                    "subject": fields["subject"],
                    "meeting_time": fields["meeting_time"],
                    "seats": fields["seats"],
                    "member_count": 1,
                    "seats_left": fields["seats"] - 1,
                    "leader_id": user["id"],
                    "leader_name": user["name"],
                    "is_member": True,
                    "is_leader": True,
                }
            },
        )

    def handle_group_members(self, group_id):
        user = self.require_user()
        if not user:
            return

        conn = db.get_connection()
        try:
            group_row = conn.execute(
                'SELECT id, name, leader_id FROM "groups" WHERE id = ?',
                (group_id,),
            ).fetchone()
            if not group_row:
                self.send_json(404, {"error": "Study group not found."})
                return

            member_rows = conn.execute(
                """
                SELECT u.id, u.name
                FROM members m
                JOIN users u ON u.id = m.user_id
                WHERE m.group_id = ?
                ORDER BY CASE WHEN u.id = ? THEN 0 ELSE 1 END, LOWER(u.name) ASC
                """,
                (group_id, group_row["leader_id"]),
            ).fetchall()
        finally:
            conn.close()

        members = [
            {
                "id": row["id"],
                "name": row["name"],
                "is_leader": row["id"] == group_row["leader_id"],
                "is_you": row["id"] == user["id"],
            }
            for row in member_rows
        ]
        self.send_json(200, {"group_id": group_id, "members": members})

    def handle_update_group(self, group_id):
        user = self.require_user()
        if not user:
            return

        data, error = self.read_json_body()
        if error:
            self.send_json(400, {"error": error})
            return

        fields, field_error = self.validate_group_fields(data)
        if field_error:
            self.send_json(400, {"error": field_error})
            return

        conn = db.get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            group_row = conn.execute(
                'SELECT id, leader_id FROM "groups" WHERE id = ?',
                (group_id,),
            ).fetchone()
            if not group_row:
                conn.rollback()
                self.send_json(404, {"error": "Study group not found."})
                return
            if group_row["leader_id"] != user["id"]:
                conn.rollback()
                self.send_json(403, {"error": "Only the group leader can edit this group."})
                return

            member_count = conn.execute(
                "SELECT COUNT(*) FROM members WHERE group_id = ?",
                (group_id,),
            ).fetchone()[0]
            if fields["seats"] < member_count:
                conn.rollback()
                self.send_json(
                    400,
                    {
                        "error": (
                            f"Seats cannot be less than the current member count "
                            f"({member_count})."
                        )
                    },
                )
                return

            conn.execute(
                """
                UPDATE "groups"
                SET name = ?, subject = ?, meeting_time = ?, seats = ?
                WHERE id = ?
                """,
                (
                    fields["name"],
                    fields["subject"],
                    fields["meeting_time"],
                    fields["seats"],
                    group_id,
                ),
            )
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            self.send_json(500, {"error": "Could not update the study group."})
            return
        finally:
            conn.close()

        self.send_json(200, {"ok": True})

    def handle_join_group(self, group_id):
        user = self.require_user()
        if not user:
            return

        conn = db.get_connection()
        try:
            # BEGIN IMMEDIATE prevents two users from taking the last seat at once.
            conn.execute("BEGIN IMMEDIATE")
            group_row = conn.execute(
                'SELECT id, seats FROM "groups" WHERE id = ?',
                (group_id,),
            ).fetchone()
            if not group_row:
                conn.rollback()
                self.send_json(404, {"error": "Study group not found."})
                return

            existing = conn.execute(
                "SELECT 1 FROM members WHERE group_id = ? AND user_id = ?",
                (group_id, user["id"]),
            ).fetchone()
            if existing:
                conn.rollback()
                self.send_json(409, {"error": "You are already a member of this group."})
                return

            member_count = conn.execute(
                "SELECT COUNT(*) FROM members WHERE group_id = ?",
                (group_id,),
            ).fetchone()[0]
            if member_count >= group_row["seats"]:
                conn.rollback()
                self.send_json(409, {"error": "This study group is already full."})
                return

            conn.execute(
                "INSERT INTO members (group_id, user_id) VALUES (?, ?)",
                (group_id, user["id"]),
            )
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            self.send_json(500, {"error": "Could not join the study group."})
            return
        finally:
            conn.close()

        self.send_json(200, {"ok": True})

    def handle_leave_group(self, group_id):
        user = self.require_user()
        if not user:
            return

        conn = db.get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            group_row = conn.execute(
                'SELECT id, leader_id FROM "groups" WHERE id = ?',
                (group_id,),
            ).fetchone()
            if not group_row:
                conn.rollback()
                self.send_json(404, {"error": "Study group not found."})
                return
            if group_row["leader_id"] == user["id"]:
                conn.rollback()
                self.send_json(
                    400,
                    {"error": "Leaders cannot leave their own group. Delete it instead."},
                )
                return

            cursor = conn.execute(
                "DELETE FROM members WHERE group_id = ? AND user_id = ?",
                (group_id, user["id"]),
            )
            if cursor.rowcount == 0:
                conn.rollback()
                self.send_json(404, {"error": "You are not a member of this group."})
                return
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            self.send_json(500, {"error": "Could not leave the study group."})
            return
        finally:
            conn.close()

        self.send_json(200, {"ok": True})

    def handle_delete_group(self, group_id):
        user = self.require_user()
        if not user:
            return

        conn = db.get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            group_row = conn.execute(
                'SELECT id, leader_id FROM "groups" WHERE id = ?',
                (group_id,),
            ).fetchone()
            if not group_row:
                conn.rollback()
                self.send_json(404, {"error": "Study group not found."})
                return
            if group_row["leader_id"] != user["id"]:
                conn.rollback()
                self.send_json(403, {"error": "Only the group leader can delete this group."})
                return

            # ON DELETE CASCADE removes matching rows from members automatically.
            conn.execute('DELETE FROM "groups" WHERE id = ?', (group_id,))
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            self.send_json(500, {"error": "Could not delete the study group."})
            return
        finally:
            conn.close()

        self.send_json(200, {"ok": True})


def run_server(host="127.0.0.1", port=8000):
    db.init_db()
    server = ThreadingHTTPServer((host, port), StudyGroupHandler)
    print(f"Study Group Finder running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server()
