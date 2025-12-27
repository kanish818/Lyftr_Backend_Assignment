"""Tests for the `/webhook` endpoint.

These tests are implemented using Python's built‑in ``unittest``
framework so they can be discovered and executed without external
dependencies.  A fresh SQLite database is created for each test case
and the FastAPI application is reloaded with the appropriate
environment variables.
"""

from __future__ import annotations

import json
import hmac
import hashlib
import os
import pathlib
import sys
from typing import Dict
import unittest

from fastapi.testclient import TestClient

# Ensure the repository root is on the Python path.  When running
# ``python -m unittest``, the current working directory may be
# ``lyftr_backend``, so Python cannot find the top‑level package
# otherwise.
package_root = pathlib.Path(__file__).resolve().parents[2]
if str(package_root) not in sys.path:
    sys.path.insert(0, str(package_root))


class WebhookTests(unittest.TestCase):
    """Unit tests for the webhook ingestion behaviour."""

    def setUp(self) -> None:
        # Remove any existing test database to ensure isolation
        db_file = pathlib.Path("test.db")
        if db_file.exists():
            db_file.unlink()
        # Set environment variables used by the application
        os.environ["DATABASE_URL"] = "sqlite:///./test.db"
        os.environ["WEBHOOK_SECRET"] = "testsecret"
        # Import the app after setting the environment.  Importing
        # inside setUp ensures a clean state for each test.
        from lyftr_backend.app.main import app  # type: ignore
        from lyftr_backend.app.models import init_db  # type: ignore

        # Create the messages table
        init_db()

        self.app = app
        self.client = TestClient(self.app)

    @staticmethod
    def compute_sig(body: Dict[str, object]) -> str:
        raw = json.dumps(body, separators=(",", ":")).encode()
        secret = os.environ["WEBHOOK_SECRET"].encode()
        return hmac.new(secret, raw, hashlib.sha256).hexdigest()

    def test_invalid_signature(self) -> None:
        """Submitting a payload with an incorrect signature yields 401."""
        body = {
            "message_id": "m1",
            "from": "+11111111111",
            "to": "+22222222222",
            "ts": "2025-01-01T00:00:00Z",
            "text": "Hello",
        }
        # Send with bogus signature
        response = self.client.post(
            "/webhook",
            json=body,
            headers={"X-Signature": "123"},
        )
        self.assertEqual(response.status_code, 401)

    def test_valid_and_duplicate_insertion(self) -> None:
        """A message is accepted once and subsequent duplicates are ignored."""
        body = {
            "message_id": "m2",
            "from": "+11111111111",
            "to": "+22222222222",
            "ts": "2025-01-01T01:00:00Z",
            "text": "Hi",
        }
        sig = self.compute_sig(body)
        # First insertion
        resp1 = self.client.post(
            "/webhook",
            data=json.dumps(body, separators=(",", ":")),
            headers={
                "Content-Type": "application/json",
                "X-Signature": sig,
            },
        )
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp1.json(), {"status": "ok"})
        # Second insertion with the same message_id
        resp2 = self.client.post(
            "/webhook",
            data=json.dumps(body, separators=(",", ":")),
            headers={
                "Content-Type": "application/json",
                "X-Signature": sig,
            },
        )
        self.assertEqual(resp2.status_code, 200)
        # Verify that only one row exists via the /messages endpoint
        resp3 = self.client.get("/messages")
        self.assertEqual(resp3.status_code, 200)
        data = resp3.json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(len(data["data"]), 1)