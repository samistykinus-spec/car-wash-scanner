#!/usr/bin/env python3
import getpass
import hashlib
import hmac
import http.cookies
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("WASHFLOW_DB_PATH", ROOT / "washflow.sqlite3")).expanduser()
HOST = os.environ.get("WASHFLOW_HOST", "127.0.0.1")
PORT = int(os.environ.get("WASHFLOW_PORT", "8000"))
COOKIE_SECURE = os.environ.get("WASHFLOW_COOKIE_SECURE", "0") == "1"
SESSION_HOURS = 12
PASSWORD_ITERATIONS = 600_000
PASSWORD_MIN_LENGTH = 12
MAX_REQUEST_BYTES = 16_384
SERVICE_CATALOG = [
    {"name": "Standard wash", "description": "A refreshing clean for your vehicle."},
    {"name": "Exterior wash", "description": "A careful clean for the outside of your vehicle."},
    {"name": "Full service", "description": "An exterior wash with a fresh interior clean."},
    {"name": "Interior cleaning", "description": "A comfortable, tidy cabin for the road ahead."},
]
SERVICES = {service["name"] for service in SERVICE_CATALOG}
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,62}[A-Za-z0-9]$")
LOGIN_FAILURES = {}
LOGIN_FAILURES_LOCK = threading.Lock()
DUMMY_SALT = secrets.token_bytes(16)
DUMMY_HASH = hashlib.pbkdf2_hmac("sha256", b"not-a-real-password", DUMMY_SALT, PASSWORD_ITERATIONS)


@contextmanager
def connect():
    connection = sqlite3.connect(DATABASE, timeout=10)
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


def initialize_database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS admins (
                username TEXT PRIMARY KEY COLLATE NOCASE,
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_token TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plate TEXT NOT NULL,
                service TEXT NOT NULL,
                arrival_at TEXT NOT NULL,
                departure_at TEXT
            );
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT NOT NULL UNIQUE,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                plate TEXT NOT NULL DEFAULT '',
                service TEXT NOT NULL,
                appointment_at TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'confirmed', 'completed', 'cancelled')),
                created_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_visit_per_plate
                ON visits(plate) WHERE departure_at IS NULL;
            CREATE INDEX IF NOT EXISTS bookings_by_appointment
                ON bookings(appointment_at DESC);
            """
        )
    try:
        DATABASE.chmod(0o600)
    except OSError:
        pass


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)


def validate_admin_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("Username must be 3–64 characters, start and end with a letter or number, and use only letters, numbers, spaces, dots, dashes, or underscores.")
    if len(password) < PASSWORD_MIN_LENGTH or len(password) > 128:
        raise ValueError(f"Password must be between {PASSWORD_MIN_LENGTH} and 128 characters.")


def get_admin(username):
    with connect() as connection:
        return connection.execute(
            "SELECT username, password_salt, password_hash FROM admins WHERE username = ?",
            (username,),
        ).fetchone()


def create_admin_interactive():
    with connect() as connection:
        if connection.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
            print("An admin account already exists. Use `python3 server.py change-password` to update it.")
            return 1

    username = input("Admin username: ").strip()
    password = getpass.getpass("Admin password (12+ characters): ")
    confirmation = getpass.getpass("Confirm admin password: ")
    if password != confirmation:
        print("Passwords did not match.")
        return 1
    try:
        validate_admin_credentials(username, password)
    except ValueError as error:
        print(error)
        return 1

    salt = secrets.token_bytes(16)
    with connect() as connection:
        connection.execute(
            "INSERT INTO admins (username, password_salt, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (username, salt, hash_password(password, salt), utc_now()),
        )
    print(f"Admin account {username!r} created.")
    return 0


def change_admin_password_interactive():
    username = input("Admin username: ").strip()
    admin = get_admin(username)
    if not admin:
        print("Admin account not found.")
        return 1
    current_password = getpass.getpass("Current password: ")
    current_hash = hash_password(current_password, admin["password_salt"])
    if not hmac.compare_digest(current_hash, admin["password_hash"]):
        print("Current password is incorrect.")
        return 1
    new_password = getpass.getpass("New password (12+ characters): ")
    confirmation = getpass.getpass("Confirm new password: ")
    if new_password != confirmation:
        print("Passwords did not match.")
        return 1
    try:
        validate_admin_credentials(username, new_password)
    except ValueError as error:
        print(error)
        return 1

    salt = secrets.token_bytes(16)
    with connect() as connection:
        connection.execute(
            "UPDATE admins SET password_salt = ?, password_hash = ? WHERE username = ?",
            (salt, hash_password(new_password, salt), username),
        )
        connection.execute("DELETE FROM sessions")
    print("Admin password changed. Other active sessions were signed out.")
    return 0


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def visit_json(row):
    return {
        "id": row["id"],
        "plate": row["plate"],
        "service": row["service"],
        "arrivalAt": row["arrival_at"],
        "departureAt": row["departure_at"],
    }


def booking_json(row):
    return {
        "id": row["id"],
        "reference": row["reference"],
        "customerName": row["customer_name"],
        "phone": row["phone"],
        "plate": row["plate"],
        "service": row["service"],
        "appointmentAt": row["appointment_at"],
        "notes": row["notes"],
        "status": row["status"],
        "createdAt": row["created_at"],
    }


class WashFlowHandler(SimpleHTTPRequestHandler):
    server_version = "WashFlow"
    sys_version = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; media-src 'self' blob:; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
        )
        self.send_header("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        super().end_headers()

    def send_json(self, status, payload, headers=None):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if headers:
            for name, value in headers:
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"error": "Invalid request."})
            return None
        if length < 1 or length > MAX_REQUEST_BYTES:
            self.send_json(400, {"error": "Request must contain a small JSON body."})
            return None
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "Invalid JSON request."})
            return None
        if not isinstance(payload, dict):
            self.send_json(400, {"error": "Invalid JSON request."})
            return None
        return payload

    def same_origin(self):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "").casefold()
        if not origin or not host:
            return False
        parsed = urlsplit(origin)
        return parsed.scheme in {"http", "https"} and parsed.netloc.casefold() == host

    def get_session(self):
        cookie_header = self.headers.get("Cookie", "")
        cookies = http.cookies.SimpleCookie()
        try:
            cookies.load(cookie_header)
        except http.cookies.CookieError:
            return None
        morsel = cookies.get("washflow_session")
        if not morsel:
            return None
        token_hash = hashlib.sha256(morsel.value.encode("utf-8")).hexdigest()
        with connect() as connection:
            session = connection.execute(
                "SELECT token_hash, csrf_token, expires_at FROM sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if not session:
                return None
            if session["expires_at"] <= utc_now():
                connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                return None
            admin = connection.execute("SELECT username FROM admins LIMIT 1").fetchone()
        if not admin:
            return None
        return {
            "token_hash": token_hash,
            "csrf_token": session["csrf_token"],
            "username": admin["username"],
        }

    def csrf_valid(self, session):
        token = self.headers.get("X-CSRF-Token", "")
        return bool(token) and hmac.compare_digest(
            hashlib.sha256(token.encode("utf-8")).hexdigest(),
            hashlib.sha256(session["csrf_token"].encode("utf-8")).hexdigest(),
        )

    def set_session_cookie(self, token, max_age):
        cookie = f"washflow_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}"
        if COOKIE_SECURE:
            cookie += "; Secure"
        return ("Set-Cookie", cookie)

    def clear_session_cookie(self):
        cookie = "washflow_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
        if COOKIE_SECURE:
            cookie += "; Secure"
        return ("Set-Cookie", cookie)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/services":
            self.send_json(200, {"services": SERVICE_CATALOG})
            return
        if path == "/api/status":
            with connect() as connection:
                configured = connection.execute("SELECT 1 FROM admins LIMIT 1").fetchone() is not None
            self.send_json(200, {"adminConfigured": configured})
            return
        if path == "/api/session":
            session = self.get_session()
            if not session:
                self.send_json(401, {"error": "Sign in required."})
                return
            self.send_json(200, {
                "username": session["username"],
                "csrfToken": session["csrf_token"],
            })
            return
        if path == "/api/visits":
            if not self.get_session():
                self.send_json(401, {"error": "Sign in required."})
                return
            with connect() as connection:
                rows = connection.execute(
                    "SELECT id, plate, service, arrival_at, departure_at FROM visits ORDER BY arrival_at DESC"
                ).fetchall()
            self.send_json(200, {"visits": [visit_json(row) for row in rows]})
            return
        if path == "/api/bookings":
            if not self.get_session():
                self.send_json(401, {"error": "Sign in required."})
                return
            with connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM bookings ORDER BY appointment_at DESC, id DESC"
                ).fetchall()
            self.send_json(200, {"bookings": [booking_json(row) for row in rows]})
            return
        if path in {"/", "/home.html"}:
            self.path = "/home.html"
        elif path in {"/book", "/book.html"}:
            self.path = "/book.html"
        elif path in {"/admin", "/admin/", "/index.html"}:
            if not self.get_session():
                self.send_response(302)
                self.send_header("Location", "/login")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.path = "/index.html"
        elif path in {"/login", "/login.html"}:
            if self.get_session():
                self.send_response(302)
                self.send_header("Location", "/admin")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.path = "/login.html"
        elif path not in {
            "/styles.css", "/auth.css", "/app.js", "/api-client.js", "/auth.js",
            "/home.css", "/booking.css", "/home.js", "/booking.js",
            "/assets/hero-car.jpg",
            "/assets/ocr/tesseract.min.js", "/assets/ocr/worker.min.js",
            "/assets/ocr/tesseract-core.wasm.js", "/assets/ocr/tesseract-core-simd.wasm.js",
            "/assets/ocr/eng.traineddata.gz",
        }:
            self.send_error(404)
            return
        super().do_GET()

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if path in {"/", "/home.html"}:
            self.path = "/home.html"
        elif path in {"/book", "/book.html"}:
            self.path = "/book.html"
        elif path in {"/admin", "/admin/", "/index.html"}:
            if not self.get_session():
                self.send_response(302)
                self.send_header("Location", "/login")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.path = "/index.html"
        elif path in {"/login", "/login.html"}:
            if self.get_session():
                self.send_response(302)
                self.send_header("Location", "/admin")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.path = "/login.html"
        elif path not in {
            "/styles.css", "/auth.css", "/app.js", "/api-client.js", "/auth.js",
            "/home.css", "/booking.css", "/home.js", "/booking.js",
            "/assets/hero-car.jpg",
            "/assets/ocr/tesseract.min.js", "/assets/ocr/worker.min.js",
            "/assets/ocr/tesseract-core.wasm.js", "/assets/ocr/tesseract-core-simd.wasm.js",
            "/assets/ocr/eng.traineddata.gz",
        }:
            self.send_error(404)
            return
        super().do_HEAD()

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self.same_origin():
            self.send_json(403, {"error": "Request origin was rejected."})
            return
        payload = self.read_json()
        if payload is None:
            return

        if path == "/api/login":
            self.login(payload)
        elif path == "/api/logout":
            self.logout()
        elif path == "/api/visits":
            self.record_visit(payload)
        elif re.fullmatch(r"/api/visits/\d+/departure", path):
            self.record_manual_departure(int(path.split("/")[-2]))
        elif path == "/api/bookings":
            self.create_booking(payload)
        elif re.fullmatch(r"/api/bookings/\d+", path):
            self.update_booking_status(int(path.rsplit("/", 1)[1]), payload)
        else:
            self.send_json(404, {"error": "Not found."})

    def login(self, payload):
        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 128:
            self.send_json(400, {"error": "Enter a username and password."})
            return

        remote_ip = self.client_address[0]
        now = time.time()
        with LOGIN_FAILURES_LOCK:
            attempts = [attempt for attempt in LOGIN_FAILURES.get(remote_ip, []) if now - attempt < 900]
            LOGIN_FAILURES[remote_ip] = attempts
            if len(attempts) >= 5:
                self.send_json(429, {"error": "Too many sign-in attempts. Try again in 15 minutes."})
                return

        admin = get_admin(username)
        salt = admin["password_salt"] if admin else DUMMY_SALT
        expected_hash = admin["password_hash"] if admin else DUMMY_HASH
        candidate_hash = hash_password(password, salt)
        valid = admin is not None and hmac.compare_digest(candidate_hash, expected_hash)
        if not valid:
            with LOGIN_FAILURES_LOCK:
                LOGIN_FAILURES[remote_ip].append(now)
            self.send_json(401, {"error": "Invalid username or password."})
            return

        with LOGIN_FAILURES_LOCK:
            LOGIN_FAILURES.pop(remote_ip, None)
        raw_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")
        with connect() as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (utc_now(),))
            connection.execute(
                "INSERT INTO sessions (token_hash, csrf_token, expires_at) VALUES (?, ?, ?)",
                (
                    hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
                    csrf_token,
                    expires_at,
                ),
            )
        self.send_json(200, {"username": admin["username"], "csrfToken": csrf_token}, [
            self.set_session_cookie(raw_token, SESSION_HOURS * 3600),
        ])

    def logout(self):
        session = self.get_session()
        if not session:
            self.send_json(401, {"error": "Sign in required."}, [self.clear_session_cookie()])
            return
        if not self.csrf_valid(session):
            self.send_json(403, {"error": "Request token was rejected."})
            return
        with connect() as connection:
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (session["token_hash"],))
        self.send_json(200, {"ok": True}, [self.clear_session_cookie()])

    def record_visit(self, payload):
        session = self.get_session()
        if not session:
            self.send_json(401, {"error": "Sign in required."})
            return
        if not self.csrf_valid(session):
            self.send_json(403, {"error": "Request token was rejected."})
            return
        plate = payload.get("plate")
        service = payload.get("service")
        if not isinstance(plate, str) or not isinstance(service, str):
            self.send_json(400, {"error": "Enter a vehicle plate and wash service."})
            return
        plate = re.sub(r"\s+", " ", plate.strip()).upper()
        if not 2 <= len(plate) <= 12 or not re.fullmatch(r"[A-Z0-9 -]+", plate):
            self.send_json(400, {"error": "Plate must be 2–12 letters, numbers, spaces, or dashes."})
            return
        if service not in SERVICES:
            self.send_json(400, {"error": "Select a valid wash service."})
            return

        now = utc_now()
        with connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                "SELECT id FROM visits WHERE plate = ? AND departure_at IS NULL",
                (plate,),
            ).fetchone()
            if active:
                action = "departure"
                connection.execute("UPDATE visits SET departure_at = ? WHERE id = ?", (now, active["id"]))
            else:
                action = "arrival"
                connection.execute(
                    "INSERT INTO visits (plate, service, arrival_at) VALUES (?, ?, ?)",
                    (plate, service, now),
                )
            rows = connection.execute(
                "SELECT id, plate, service, arrival_at, departure_at FROM visits ORDER BY arrival_at DESC"
            ).fetchall()
        self.send_json(200, {"action": action, "visits": [visit_json(row) for row in rows]})

    def record_manual_departure(self, visit_id):
        session = self.get_session()
        if not session:
            self.send_json(401, {"error": "Sign in required."})
            return
        if not self.csrf_valid(session):
            self.send_json(403, {"error": "Request token was rejected."})
            return

        with connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE visits SET departure_at = ? WHERE id = ? AND departure_at IS NULL",
                (utc_now(), visit_id),
            )
            if cursor.rowcount == 0:
                exists = connection.execute("SELECT 1 FROM visits WHERE id = ?", (visit_id,)).fetchone()
                error_status = 409 if exists else 404
            else:
                error_status = None
                visit = connection.execute(
                    "SELECT id, plate, service, arrival_at, departure_at FROM visits WHERE id = ?",
                    (visit_id,),
                ).fetchone()
                rows = connection.execute(
                    "SELECT id, plate, service, arrival_at, departure_at FROM visits ORDER BY arrival_at DESC"
                ).fetchall()
        if error_status:
            message = "This vehicle has already departed." if error_status == 409 else "Visit not found."
            self.send_json(error_status, {"error": message})
            return
        self.send_json(200, {"visit": visit_json(visit), "visits": [visit_json(row) for row in rows]})

    def create_booking(self, payload):
        customer_name = payload.get("customerName")
        phone = payload.get("phone")
        service = payload.get("service")
        appointment_at = payload.get("appointmentAt")
        plate = payload.get("plate", "")
        notes = payload.get("notes", "")
        if not all(isinstance(value, str) for value in (customer_name, phone, service, appointment_at, plate, notes)):
            self.send_json(400, {"error": "Complete the required booking details."})
            return

        customer_name = re.sub(r"\s+", " ", customer_name.strip())
        phone = re.sub(r"\s+", " ", phone.strip())
        plate = re.sub(r"\s+", " ", plate.strip()).upper()
        notes = notes.strip()
        phone_digits = re.sub(r"\D", "", phone)
        if not 2 <= len(customer_name) <= 80:
            self.send_json(400, {"error": "Name must be between 2 and 80 characters."})
            return
        if not re.fullmatch(r"[+0-9(). -]{7,24}", phone) or not 7 <= len(phone_digits) <= 15:
            self.send_json(400, {"error": "Enter a valid contact phone number."})
            return
        if service not in SERVICES:
            self.send_json(400, {"error": "Select a valid wash service."})
            return
        if plate and (not 2 <= len(plate) <= 12 or not re.fullmatch(r"[A-Z0-9 -]+", plate)):
            self.send_json(400, {"error": "Plate must be 2–12 letters, numbers, spaces, or dashes."})
            return
        if len(notes) > 500:
            self.send_json(400, {"error": "Notes must be 500 characters or fewer."})
            return
        try:
            appointment = datetime.fromisoformat(appointment_at.replace("Z", "+00:00"))
            if appointment.tzinfo is None:
                raise ValueError("An appointment timezone is required.")
            appointment = appointment.astimezone(timezone.utc)
        except ValueError:
            self.send_json(400, {"error": "Choose a valid appointment date and time."})
            return
        now = datetime.now(timezone.utc)
        if appointment <= now:
            self.send_json(400, {"error": "Choose a future appointment time."})
            return

        reference = f"WF-{now:%Y%m%d}-{secrets.token_hex(3).upper()}"
        appointment_iso = appointment.isoformat(timespec="seconds")
        created_at = utc_now()
        with connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO bookings (
                    reference, customer_name, phone, plate, service,
                    appointment_at, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (reference, customer_name, phone, plate, service, appointment_iso, notes, created_at),
            )
            row = connection.execute(
                "SELECT * FROM bookings WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
        self.send_json(201, {
            "booking": booking_json(row),
            "message": "Booking request received. The wash will contact you to confirm the time.",
        })

    def update_booking_status(self, booking_id, payload):
        session = self.get_session()
        if not session:
            self.send_json(401, {"error": "Sign in required."})
            return
        if not self.csrf_valid(session):
            self.send_json(403, {"error": "Request token was rejected."})
            return
        status = payload.get("status")
        allowed_statuses = {"pending", "confirmed", "completed", "cancelled"}
        if not isinstance(status, str) or status not in allowed_statuses:
            self.send_json(400, {"error": "Select a valid booking status."})
            return
        with connect() as connection:
            cursor = connection.execute(
                "UPDATE bookings SET status = ? WHERE id = ?",
                (status, booking_id),
            )
            if cursor.rowcount == 0:
                self.send_json(404, {"error": "Booking not found."})
                return
            rows = connection.execute(
                "SELECT * FROM bookings ORDER BY appointment_at DESC, id DESC"
            ).fetchall()
        self.send_json(200, {"bookings": [booking_json(row) for row in rows]})

    def log_message(self, format_string, *args):
        super().log_message(format_string, *args)


def serve():
    initialize_database()
    server = ThreadingHTTPServer((HOST, PORT), WashFlowHandler)
    server.daemon_threads = True
    print(f"WashFlow listening at http://{HOST}:{PORT}")
    if HOST not in {"127.0.0.1", "localhost", "::1"}:
        print("Warning: bind address is not loopback. Use a TLS reverse proxy before exposing this server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping WashFlow.")
    finally:
        server.server_close()


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if command == "create-admin":
        initialize_database()
        return create_admin_interactive()
    if command == "change-password":
        initialize_database()
        return change_admin_password_interactive()
    if command == "serve":
        serve()
        return 0
    print("Usage: python3 server.py [serve|create-admin|change-password]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
