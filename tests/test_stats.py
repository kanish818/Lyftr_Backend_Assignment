"""Tests for the `/stats` endpoint.

These tests verify that the analytics returned by the service reflect
the underlying message data.  A small set of messages is seeded
through the webhook endpoint and the resulting statistics are
examined.
"""

from __future__ import annotations

import json
import hmac
import hashlib
import os
import pathlib
import sys
import unittest
from typing import Dict, List

from fastapi.testclient import TestClient

# Ensure repository root is on sys.path
package_root = pathlib.Path(__file__).resolve().parents[2]
if str(package_root) not in sys.path:
    sys.path.insert(0, str(package_root))


class StatsTests(unittest.TestCase):
    """Test cases covering the /stats analytics endpoint."""

    def setUp(self) -> None:
        # Remove previous test DB
        db = pathlib.Path("test.db")
        if db.exists():
            db.unlink()
        os.environ["DATABASE_URL"] = "sqlite:///./test.db"
        os.environ["WEBHOOK_SECRET"] = "testsecret"
        from lyftr_backend.app.main import app  # type: ignore
        from lyftr_backend.app.models import init_db  # type: ignore
        # Ensure schema exists
        init_db()
        self.app = app
        self.client = TestClient(self.app)

    @staticmethod
    def compute_sig(body: Dict[str, object]) -> str:
        raw = json.dumps(body, separators=(",", ":")).encode()
        secret = os.environ["WEBHOOK_SECRET"].encode()
        return hmac.new(secret, raw, hashlib.sha256).hexdigest()

    def seed(self) -> None:
        messages: List[Dict[str, object]] = [
            {
                "message_id": "m1",
                "from": "+11111111111",
                "to": "+22222222222",
                "ts": "2025-01-01T00:00:00Z",
                "text": "hello world",
            },
            {
                "message_id": "m2",
                "from": "+11111111111",
                "to": "+22222222222",
                "ts": "2025-01-01T01:00:00Z",
                "text": "foo bar",
            },
            {
                "message_id": "m3",
                "from": "+33333333333",
                "to": "+22222222222",
                "ts": "2025-01-02T02:00:00Z",
                "text": "baz",
            },
            {
                "message_id": "m4",
                "from": "+44444444444",
                "to": "+22222222222",
                "ts": "2025-01-03T03:00:00Z",
                "text": "hello again",
            },
        ]
        for msg in messages:
            sig = self.compute_sig(msg)
            self.client.post(
                "/webhook",
                data=json.dumps(msg, separators=(",", ":")),
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": sig,
                },
            )

    def test_stats(self) -> None:
        self.seed()
        resp = self.client.get("/stats")
        self.assertEqual(resp.status_code, 200)
        stats = resp.json()
        self.assertEqual(stats["total_messages"], 4)
        self.assertEqual(stats["senders_count"], 3)
        expected = [
            {"from": "+11111111111", "count": 2},
            {"from": "+33333333333", "count": 1},
            {"from": "+44444444444", "count": 1},
        ]
        self.assertEqual(stats["messages_per_sender"], expected)
        self.assertEqual(stats["first_message_ts"], "2025-01-01T00:00:00Z")
        self.assertEqual(stats["last_message_ts"], "2025-01-03T03:00:00Z")