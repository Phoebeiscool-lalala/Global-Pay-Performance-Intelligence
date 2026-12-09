"""Hardening checks: SQLite concurrency settings and HTTP security headers."""

import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

import server


class DatabasePragmaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_path = server.DB_PATH
        server.DB_PATH = Path(self.tmp.name) / "hardening.sqlite3"
        server.initialize()

    def tearDown(self):
        server.DB_PATH = self.old_path
        self.tmp.cleanup()

    def test_wal_and_busy_timeout_are_enabled(self):
        with server.db() as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(connection.execute("PRAGMA busy_timeout").fetchone()[0], 10000)
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)


class SecurityHeaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_path = server.DB_PATH
        server.DB_PATH = Path(cls.tmp.name) / "headers.sqlite3"
        server.initialize()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        server.DB_PATH = cls.old_path
        cls.tmp.cleanup()

    def _headers(self, path):
        with urlopen(self.base + path, timeout=5) as response:
            self.assertEqual(response.status, 200)
            return response.headers

    def _assert_hardened(self, headers):
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
        csp = headers.get("Content-Security-Policy")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)

    def test_api_response_has_security_headers(self):
        self._assert_hardened(self._headers("/api/overview"))

    def test_static_response_has_security_headers(self):
        headers = self._headers("/index.html")
        self._assert_hardened(headers)
        self.assertTrue(headers.get("Content-Type").startswith("text/html"))
