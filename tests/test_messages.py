"""Tests for the `/messages` endpoint.

These tests verify pagination and filtering behaviour.  Each test case
uses a fresh SQLite database to ensure isolation and avoid cross‑test
contamination.  A small set of messages is seeded via the webhook
endpoint and then various queries are exercised.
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


class MessagesTests(unittest.TestCase):
    """Test cases covering message listing and filtering."""

    def setUp(self) -> None:
        # Remove the test database if it exists
        db_path = pathlib.Path("test.db")
        if db_path.exists():
            db_path.unlink()
        # Configure environment
        os.environ["DATABASE_URL"] = "sqlite:///./test.db"
        os.environ["WEBHOOK_SECRET"] = "testsecret"
        # Import app after setting env vars
        from lyftr_backend.app.main import app  # type: ignore
        from lyftr_backend.app.models import init_db  # type: ignore
        # Create schema
        init_db()
        self.app = app
        self.client = TestClient(self.app)

    @staticmethod
    def compute_sig(body: Dict[str, object]) -> str:
        raw = json.dumps(body, separators=(",", ":")).encode()
        secret = os.environ["WEBHOOK_SECRET"].encode()
        return hmac.new(secret, raw, hashlib.sha256).hexdigest()

    def seed_messages(self) -> None:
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

    def test_list_pagination_and_filters(self) -> None:
        self.seed_messages()
        # All messages ordered by ts asc then message_id asc
        resp = self.client.get("/messages")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["total"], 4)
        ids = [m["message_id"] for m in body["data"]]
        self.assertEqual(ids, ["m1", "m2", "m3", "m4"])
        # limit + offset
        resp2 = self.client.get("/messages", params={"limit": 2, "offset": 1})
        self.assertEqual(resp2.status_code, 200)
        body2 = resp2.json()
        self.assertEqual(body2["limit"], 2)
        self.assertEqual(body2["offset"], 1)
        self.assertEqual(body2["total"], 4)
        ids2 = [m["message_id"] for m in body2["data"]]
        self.assertEqual(ids2, ["m2", "m3"])
        # filter by from
        resp3 = self.client.get("/messages", params={"from": "+11111111111"})
        self.assertEqual(resp3.status_code, 200)
        body3 = resp3.json()
        self.assertEqual(body3["total"], 2)
        ids3 = [m["message_id"] for m in body3["data"]]
        self.assertEqual(ids3, ["m1", "m2"])
        # filter by since
        resp4 = self.client.get("/messages", params={"since": "2025-01-02T00:00:00Z"})
        self.assertEqual(resp4.status_code, 200)
        body4 = resp4.json()
        self.assertEqual(body4["total"], 2)
        ids4 = [m["message_id"] for m in body4["data"]]
        self.assertEqual(ids4, ["m3", "m4"])
        # filter by q
        resp5 = self.client.get("/messages", params={"q": "hello"})
        self.assertEqual(resp5.status_code, 200)
        body5 = resp5.json()
        self.assertEqual(body5["total"], 2)
        ids5 = [m["message_id"] for m in body5["data"]]
        self.assertEqual(ids5, ["m1", "m4"])