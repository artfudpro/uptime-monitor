"""Tests for uptime-monitor. Run with: python -m unittest discover -s tests -v

Uses a local HTTP server on localhost, so no internet access is needed.
"""

import csv
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from uptime_monitor.monitor import (  # noqa: E402
    append_log,
    check_url,
    detect_changes,
    load_config,
    read_log,
    summarize,
)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LocalServer:
    """A tiny HTTP server running in a background thread."""

    def __enter__(self):
        self.port = free_port()
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port),
                                          SimpleHTTPRequestHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        return False

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"


class TestCheckUrl(unittest.TestCase):
    def test_local_server_is_up_with_latency(self):
        with LocalServer() as srv:
            result = check_url(srv.url, timeout=5)
        self.assertEqual(result.status, "up")
        self.assertEqual(result.status_code, 200)
        self.assertIsNotNone(result.latency_ms)
        self.assertGreaterEqual(result.latency_ms, 0)
        self.assertEqual(result.error, "")

    def test_closed_port_is_down_not_a_crash(self):
        result = check_url(f"http://127.0.0.1:{free_port()}/", timeout=5)
        self.assertEqual(result.status, "down")
        self.assertIsNone(result.status_code)
        self.assertNotEqual(result.error, "")

    def test_unresolvable_host_is_down(self):
        result = check_url("http://nonexistent.invalid/", timeout=5)
        self.assertEqual(result.status, "down")
        self.assertNotEqual(result.error, "")

    def test_timeout_is_down(self):
        # Port 10.255.255.1 is unroutable on most networks; a short timeout
        # keeps this fast. If it ever answers, the test still passes on
        # status alone only when it is down — so use a closed port with a
        # tiny timeout instead for determinism.
        result = check_url(f"http://127.0.0.1:{free_port()}/", timeout=0.5)
        self.assertEqual(result.status, "down")


class TestLoggingAndReport(unittest.TestCase):
    def test_csv_round_trip_and_uptime_pct(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "checks.csv"
            with LocalServer() as srv:
                up = check_url(srv.url, timeout=5)
                down = check_url(f"http://127.0.0.1:{free_port()}/", timeout=5)
                down.url = srv.url  # same URL, failing this time
            append_log(log, [up, down, up], "csv")
            rows = read_log(log)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0].status, "up")
            self.assertEqual(rows[1].status, "down")
            summary = summarize(rows)
            self.assertAlmostEqual(summary[srv.url]["uptime_pct"], 66.67, places=1)
            self.assertIsNotNone(summary[srv.url]["avg_latency_ms"])

    def test_jsonl_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "checks.jsonl"
            with LocalServer() as srv:
                result = check_url(srv.url, timeout=5)
            append_log(log, [result], "jsonl")
            rows = read_log(log)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].status, "up")

    def test_status_change_detection(self):
        with LocalServer() as srv:
            up = check_url(srv.url, timeout=5)
            previous = {srv.url: "up"}
            # Server still up: no change.
            self.assertEqual(detect_changes(previous, [up]), [])
            # Server stopped: down is a change.
            down = check_url(f"http://127.0.0.1:{free_port()}/", timeout=5)
            down.url = srv.url  # same URL, now failing
            changes = detect_changes(previous, [down])
            self.assertEqual(len(changes), 1)
            self.assertEqual(changes[0][1], "up")
            self.assertEqual(changes[0][0].status, "down")


class TestConfig(unittest.TestCase):
    def test_load_config_defaults(self):
        config = load_config(None)
        self.assertIn("https://example.com", config["urls"])
        self.assertEqual(config["interval_seconds"], 60)

    def test_load_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({
                "urls": ["http://127.0.0.1:9/"],
                "interval_seconds": 5,
                "timeout_seconds": 2,
            }))
            config = load_config(path)
            self.assertEqual(config["interval_seconds"], 5)
            self.assertEqual(config["timeout_seconds"], 2)

    def test_load_config_rejects_empty_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"urls": []}))
            with self.assertRaises(ValueError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
