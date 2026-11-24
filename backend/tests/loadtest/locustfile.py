"""SentrioPulse load test (Locust) — 20 concurrent users against ONE uvicorn worker.

Exercises the real API surface a small launch sees: register, login, dashboard,
filtered mentions, opening a thread, pasting a mention, the playground and a
500-row CSV upload.

Do not run this directly with ``locust``; use ``run_loadtest.py``, which starts a
single-worker server on a throwaway SQLite file, samples peak memory, prints a
report and deletes the test data afterwards.
"""

from __future__ import annotations

import csv
import io
import os
import random
import threading
import uuid

from locust import HttpUser, between, task

API = "/api/v1"

# Only a handful of the (heavy) 500-row CSV imports run in total so the test still
# exercises the import path + the single-ingest lock without generating hundreds of
# thousands of rows. A 409 with code ``ingest_busy`` is the *expected*, correct
# answer when two imports overlap, so it is counted as a success below.
_CSV_UPLOAD_BUDGET = int(os.environ.get("LOADTEST_CSV_UPLOADS", "10"))
_csv_uploads = 0
_csv_lock = threading.Lock()


def _claim_csv_upload() -> bool:
    """Return True while the shared CSV-upload budget lasts."""
    global _csv_uploads
    with _csv_lock:
        if _csv_uploads >= _CSV_UPLOAD_BUDGET:
            return False
        _csv_uploads += 1
        return True


def _csv_payload(rows: int = 500) -> bytes:
    """A unique 500-row CSV (unique text keeps the content-hash dedupe happy)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["text", "author", "created_at"])
    for index in range(rows):
        writer.writerow(
            [
                f"Load test feedback {uuid.uuid4().hex} about the product and delivery",
                f"loadtest_user_{index}",
                "2026-01-01T00:00:00Z",
            ]
        )
    return buffer.getvalue().encode("utf-8")


# Text pools. The uuid suffix keeps every pasted mention unique (the API rejects
# exact duplicates); the leading sentence keeps the analyzer's sentiment realistic.
_COMPLAINTS = [
    "The app crashed again and support never replied, this is unacceptable",
    "My order arrived damaged and the refund still has not been processed",
    "Terrible service, I was double charged and nobody answers the phone",
]
_CASUAL = [
    "Thanks for the quick reply, the new update works well for us",
    "Just checking the opening hours for this weekend",
    "The packaging looked nice and the delivery was on time",
]


def _detail_code(response) -> str:
    """Pull the machine-readable ``detail.code`` out of an error response."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        return ""
    if isinstance(detail, dict):
        return str(detail.get("code", ""))
    return ""


class SentrioPulseUser(HttpUser):
    """One simulated small-business owner."""

    wait_time = between(0.5, 1.5)

    def on_start(self) -> None:
        self.email = f"loadtest_{uuid.uuid4().hex}@example.com"
        self.password = "loadtest-password-123"
        self.token = ""
        self.thread_id: int | None = None
        self.headers: dict[str, str] = {}
        self._register()
        self._seed_a_little_data()

    # -- helpers ---------------------------------------------------------------
    def _set_token(self, token: str) -> None:
        self.token = token
        self.headers = {"Authorization": f"Bearer {token}"}

    def _register(self) -> None:
        payload = {
            "business_name": f"LoadTest {uuid.uuid4().hex[:6]}",
            "email": self.email,
            "password": self.password,
        }
        with self.client.post(
            f"{API}/auth/register", json=payload, catch_response=True, name="POST /auth/register"
        ) as response:
            if response.status_code == 201:
                self._set_token(response.json()["access_token"])
                response.success()
            else:
                response.failure(f"register {response.status_code}: {response.text[:200]}")

    def _seed_a_little_data(self) -> None:
        """Give the dashboard / thread list something to read (no ingest lock here)."""
        if not self.token:
            return
        for _ in range(2):
            self.client.post(
                f"{API}/mentions/manual",
                json={"text": f"{random.choice(_COMPLAINTS)} (ref {uuid.uuid4().hex})"},
                headers=self.headers,
                name="POST /mentions/manual (seed)",
            )

    # -- tasks -----------------------------------------------------------------
    @task(2)
    def login(self) -> None:
        """Re-authenticate (also re-issues the token)."""
        with self.client.post(
            f"{API}/auth/login",
            json={"email": self.email, "password": self.password},
            catch_response=True,
            name="POST /auth/login",
        ) as response:
            if response.status_code == 200:
                self._set_token(response.json()["access_token"])
                response.success()
            else:
                response.failure(f"login {response.status_code}: {response.text[:200]}")

    @task(6)
    def dashboard(self) -> None:
        """The dashboard's three read calls."""
        self.client.get(f"{API}/analytics/summary", headers=self.headers, name="GET /analytics/summary")
        self.client.get(
            f"{API}/analytics/sentiment-trend?days=14",
            headers=self.headers,
            name="GET /analytics/sentiment-trend",
        )
        self.client.get(f"{API}/analytics/topics", headers=self.headers, name="GET /analytics/topics")

    @task(6)
    def mentions_with_filters(self) -> None:
        """The mentions page: filtered list + a text search."""
        self.client.get(
            f"{API}/mentions?sentiment=negative&complaint_only=true&limit=50",
            headers=self.headers,
            name="GET /mentions (filtered)",
        )
        self.client.get(
            f"{API}/mentions?q=service&limit=25",
            headers=self.headers,
            name="GET /mentions (search)",
        )

    @task(3)
    def open_thread(self) -> None:
        """Thread list, then open one thread's detail."""
        with self.client.get(
            f"{API}/threads", headers=self.headers, catch_response=True, name="GET /threads"
        ) as response:
            if response.status_code != 200:
                response.failure(f"threads {response.status_code}")
                return
            threads = response.json()
            if not threads:
                response.success()
                return
            response.success()
            thread_id = random.choice(threads)["id"]
        self.client.get(
            f"{API}/threads/{thread_id}", headers=self.headers, name=f"GET /threads/[id]"
        )

    @task(3)
    def paste_mention(self) -> None:
        """Paste a single mention (runs the pipeline for the business)."""
        text = f"{random.choice(_COMPLAINTS + _CASUAL)} (ref {uuid.uuid4().hex})"
        with self.client.post(
            f"{API}/mentions/manual",
            json={"text": text, "author": "loadtest", "author_followers": 120, "engagement": 3},
            headers=self.headers,
            catch_response=True,
            name="POST /mentions/manual",
        ) as response:
            if response.status_code == 201 or _detail_code(response) == "mention_limit_reached":
                response.success()
            else:
                response.failure(f"manual {response.status_code}: {response.text[:200]}")

    @task(4)
    def playground(self) -> None:
        """The Analyze Playground (rules analyzer, in-process)."""
        text = f"{random.choice(_COMPLAINTS + _CASUAL)} (ref {uuid.uuid4().hex})"
        self.client.post(
            f"{API}/analyze", json={"text": text}, headers=self.headers, name="POST /analyze"
        )

    @task(1)
    def csv_upload(self) -> None:
        """A 500-row CSV import (budgeted; a busy 409 is the expected answer)."""
        if not self.token or not _claim_csv_upload():
            return
        files = {"file": ("loadtest.csv", _csv_payload(500), "text/csv")}
        with self.client.post(
            f"{API}/mentions/upload-csv",
            files=files,
            headers=self.headers,
            catch_response=True,
            name="POST /mentions/upload-csv (500 rows)",
        ) as response:
            if response.status_code == 200 or _detail_code(response) == "ingest_busy":
                response.success()
            else:
                response.failure(f"csv {response.status_code}: {response.text[:200]}")
