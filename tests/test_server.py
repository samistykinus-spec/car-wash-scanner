import http.client
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone


ROOT = Path(__file__).resolve().parents[1]
TEST_USERNAME = "KENYA CARWASH"
TEST_PASSWORD = "Test-Only-Password-123!"


class AdminServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="washflow-tests-")
        cls.database = Path(cls.temp_dir.name) / "washflow.sqlite3"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            cls.port = sock.getsockname()[1]
        cls.origin = f"http://127.0.0.1:{cls.port}"
        cls.env = os.environ.copy()
        cls.env.update({
            "WASHFLOW_DB_PATH": str(cls.database),
            "WASHFLOW_PORT": str(cls.port),
        })

        setup = subprocess.run(
            [sys.executable, str(ROOT / "server.py"), "create-admin"],
            input=f"{TEST_USERNAME}\n{TEST_PASSWORD}\n{TEST_PASSWORD}\n",
            capture_output=True,
            text=True,
            env=cls.env,
            cwd=ROOT,
            timeout=30,
            check=False,
        )
        if setup.returncode != 0:
            raise RuntimeError(f"Could not create test admin: {setup.stderr}")

        cls.process = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "serve"],
            env=cls.env,
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(60):
            try:
                status, _, _ = cls.request("GET", "/api/status")
                if status == 200:
                    break
            except OSError:
                time.sleep(0.1)
        else:
            cls.process.terminate()
            cls.process.wait(timeout=5)
            raise RuntimeError("WashFlow test server did not start.")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "process", None):
            cls.process.terminate()
            cls.process.wait(timeout=5)
        if getattr(cls, "temp_dir", None):
            cls.temp_dir.cleanup()

    @classmethod
    def request(cls, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return result

    def test_dashboard_and_visit_api_require_admin_session(self):
        status, body, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Make time for", body)
        status, body, headers = self.request("GET", "/assets/hero-car.jpg")
        self.assertEqual(status, 200)
        content_type = next(value for name, value in headers.items() if name.lower() == "content-type")
        self.assertTrue(content_type.startswith("image/jpeg"))
        self.assertGreater(len(body), 1000)
        status, _, headers = self.request("GET", "/admin")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/login")
        status, _, headers = self.request("HEAD", "/admin")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/login")
        status, _, _ = self.request("GET", "/api/visits")
        self.assertEqual(status, 401)
        status, _, _ = self.request("GET", "/api/bookings")
        self.assertEqual(status, 401)

    def test_on_device_ocr_assets_are_served(self):
        paths = (
            "/assets/ocr/tesseract.min.js",
            "/assets/ocr/worker.min.js",
            "/assets/ocr/tesseract-core.wasm.js",
            "/assets/ocr/tesseract-core-simd.wasm.js",
            "/assets/ocr/eng.traineddata.gz",
        )
        for path in paths:
            with self.subTest(path=path):
                status, _, headers = self.request("HEAD", path)
                self.assertEqual(status, 200)
                self.assertGreater(int(headers["Content-Length"]), 0)
        status, _, _ = self.request("GET", "/assets/ocr/not-allowed.js")
        self.assertEqual(status, 404)

    def test_api_client_script_is_served(self):
        status, body, headers = self.request("GET", "/api-client.js")
        self.assertEqual(status, 200)
        self.assertIn(b"does not run the app API", body)
        content_type = next(value for name, value in headers.items() if name.lower() == "content-type")
        self.assertIn("javascript", content_type)

    def test_customer_can_request_booking_for_admin_review(self):
        content_headers = {"Content-Type": "application/json"}
        status, body, _ = self.request("GET", "/api/services")
        self.assertEqual(status, 200)
        services = json.loads(body)["services"]
        self.assertTrue(any(service["name"] == "Standard wash" for service in services))

        appointment_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        booking = json.dumps({
            "customerName": "Test Customer",
            "phone": "+254 700 000 000",
            "service": "Standard wash",
            "appointmentAt": appointment_at,
            "plate": "KCA 123A",
            "notes": "Test booking",
        })
        status, _, _ = self.request(
            "POST",
            "/api/bookings",
            booking,
            {**content_headers, "Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        status, body, _ = self.request(
            "POST",
            "/api/bookings",
            booking,
            {**content_headers, "Origin": self.origin},
        )
        self.assertEqual(status, 201)
        result = json.loads(body)
        self.assertEqual(result["booking"]["status"], "pending")
        self.assertIn("WF-", result["booking"]["reference"])
        self.assertIn("confirm", result["message"])

        status, body, _ = self.request("GET", "/api/bookings")
        self.assertEqual(status, 401)

        login = json.dumps({"username": TEST_USERNAME, "password": TEST_PASSWORD})
        status, body, headers = self.request(
            "POST",
            "/api/login",
            login,
            {**content_headers, "Origin": self.origin},
        )
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        status, body, _ = self.request("GET", "/api/session", headers={"Cookie": cookie})
        csrf = json.loads(body)["csrfToken"]
        auth_headers = {
            "Content-Type": "application/json",
            "Origin": self.origin,
            "Cookie": cookie,
            "X-CSRF-Token": csrf,
        }
        status, body, _ = self.request("GET", "/api/bookings", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["bookings"][0]["reference"], result["booking"]["reference"])

        status, body, _ = self.request(
            "POST",
            f"/api/bookings/{result['booking']['id']}",
            json.dumps({"status": "confirmed"}),
            auth_headers,
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["bookings"][0]["status"], "confirmed")

    def test_admin_password_is_stored_as_a_hash(self):
        import sqlite3

        with sqlite3.connect(self.database) as database:
            salt, password_hash = database.execute(
                "SELECT password_salt, password_hash FROM admins WHERE username = ?",
                (TEST_USERNAME,),
            ).fetchone()
        self.assertEqual(len(salt), 16)
        self.assertEqual(len(password_hash), hashlib.sha256().digest_size)
        self.assertNotEqual(password_hash, TEST_PASSWORD.encode())

    def test_admin_session_protects_arrival_departure_and_logout(self):
        content_headers = {"Content-Type": "application/json"}
        login = json.dumps({"username": TEST_USERNAME, "password": TEST_PASSWORD})

        status, _, _ = self.request("POST", "/api/login", login, content_headers)
        self.assertEqual(status, 403)
        invalid_login = json.dumps({"username": TEST_USERNAME, "password": "wrong-password"})
        status, _, _ = self.request(
            "POST",
            "/api/login",
            invalid_login,
            {**content_headers, "Origin": self.origin},
        )
        self.assertEqual(status, 401)
        status, body, headers = self.request(
            "POST",
            "/api/login",
            login,
            {**content_headers, "Origin": self.origin},
        )
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        self.assertIn("Max-Age=43200", headers["Set-Cookie"])
        self.assertEqual(json.loads(body)["username"], TEST_USERNAME)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        status, body, _ = self.request("GET", "/api/session", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        csrf = json.loads(body)["csrfToken"]

        request_headers = {
            **content_headers,
            "Origin": self.origin,
            "Cookie": cookie,
            "X-CSRF-Token": csrf,
        }
        arrival = json.dumps({"plate": "kca 123a", "service": "Standard wash"})
        status, body, _ = self.request("POST", "/api/visits", arrival, request_headers)
        self.assertEqual(status, 200)
        arrival_result = json.loads(body)
        self.assertEqual(arrival_result["action"], "arrival")
        visit_id = arrival_result["visits"][0]["id"]

        status, _, _ = self.request(
            "POST",
            f"/api/visits/{visit_id}/departure",
            "{}",
            {**request_headers, "X-CSRF-Token": "invalid"},
        )
        self.assertEqual(status, 403)
        status, body, _ = self.request(
            "POST",
            f"/api/visits/{visit_id}/departure",
            "{}",
            request_headers,
        )
        self.assertEqual(status, 200)
        self.assertIsNotNone(json.loads(body)["visit"]["departureAt"])
        status, _, _ = self.request(
            "POST",
            f"/api/visits/{visit_id}/departure",
            "{}",
            request_headers,
        )
        self.assertEqual(status, 409)

        departure = json.dumps({"plate": "KCA 123A", "service": "Standard wash"})
        status, body, _ = self.request("POST", "/api/visits", departure, request_headers)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["action"], "arrival")
        status, body, _ = self.request("POST", "/api/visits", departure, request_headers)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["action"], "departure")

        status, _, _ = self.request(
            "POST",
            "/api/logout",
            "{}",
            {**request_headers, "X-CSRF-Token": "invalid"},
        )
        self.assertEqual(status, 403)
        status, _, _ = self.request("POST", "/api/logout", "{}", request_headers)
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/api/visits", headers={"Cookie": cookie})
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
