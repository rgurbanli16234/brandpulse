"""Run the SentrioPulse load test locally and print a small report.

Starts ONE uvicorn worker against a throwaway SQLite file, runs the Locust
scenario (see ``locustfile.py``) with 20 concurrent users, samples the API
process's peak RSS, prints the result table and deletes the test data afterwards.

    py -3.12 tests/loadtest/run_loadtest.py
    py -3.12 tests/loadtest/run_loadtest.py --users 20 --spawn-rate 5 --time 90s

Pass criteria (from the task spec): p95 < 1 s for normal pages, zero errors and
peak memory < 400 MB. Heavy, one-off operations (register, login, the 500-row CSV
import) are reported separately because they are not "normal pages".
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil
import requests

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
DEFAULT_CSV_BUDGET = "10"

# Endpoints a logged-in user hits on a normal page load. Everything else is a
# one-off / heavy operation measured separately.
NORMAL_PAGES = {
    "GET /analytics/summary",
    "GET /analytics/sentiment-trend",
    "GET /analytics/topics",
    "GET /mentions (filtered)",
    "GET /mentions (search)",
    "GET /threads",
    "GET /threads/[id]",
    "POST /analyze",
    "POST /mentions/manual",
}

# Below this many requests the run is too short to trust the percentiles.
MIN_REQUESTS = 200


def build_server_env(db_path: Path) -> dict[str, str]:
    """Environment for the throwaway single-worker server.

    ``ENVIRONMENT=development`` keeps the production-only guards (JWT secret,
    persistent-disk check) out of the way locally; everything else mirrors the
    Render setup: one worker, rule analyzer, SQLite, scheduler on.
    """
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
            "DATA_DIR": str(db_path.parent),
            "ENVIRONMENT": "development",
            "JWT_SECRET": "loadtest-secret-not-for-production-0123456789",
            "ANALYZER": "rules",
            "ENABLE_SCHEDULER": "true",
            "AUTO_SEED": "false",
            # Headroom for the load test: 20 simultaneous accounts + up to 10 CSV
            # imports must not trip the small-launch caps (those are unit-tested).
            "MAX_USERS": "50",
            "LIMIT_MENTIONS_PER_BUSINESS": "100000",
            "PYTHONUNBUFFERED": "1",
        }
    )
    env.pop("FRONTEND_DIR", None)
    return env


def wait_for_health(base_url: str, timeout: float = 90.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"{base_url}/health", timeout=2).status_code == 200:
                return True
        except requests.RequestException:
            pass
        time.sleep(0.3)
    return False


class PeakRSS:
    """Sample a process tree's resident memory and keep the maximum (bytes)."""

    def __init__(self, pid: int) -> None:
        self._proc = psutil.Process(pid)
        self.peak = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _rss(self) -> int:
        total = 0
        try:
            total += self._proc.memory_info().rss
            for child in self._proc.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except psutil.Error:
                    pass
        except psutil.Error:
            pass
        return total

    def _run(self) -> None:
        while not self._stop.is_set():
            self.peak = max(self.peak, self._rss())
            self._stop.wait(0.05)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


def parse_stats(csv_path: Path) -> list[dict[str, str]]:
    """Read a Locust CSV into rows (the summary row is named 'Aggregated')."""
    if not csv_path.is_file():
        return []
    with csv_path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _f(row: dict[str, str], key: str) -> float:
    try:
        return float(row.get(key, "0") or 0)
    except ValueError:
        return 0.0


def _print_table(rows: list[dict[str, str]]) -> None:
    header = (
        f"{'endpoint':<42}{'reqs':>7}{'fails':>7}{'med ms':>9}"
        f"{'p95 ms':>9}{'rps':>9}"
    )
    print(header)
    print("-" * len(header))
    for row in sorted(rows, key=lambda r: r["Name"]):
        print(
            f"{row['Name'][:41]:<42}{int(_f(row, 'Request Count')):>7}"
            f"{int(_f(row, 'Failure Count')):>7}{_f(row, 'Median Response Time'):>9.0f}"
            f"{_f(row, '95%'):>9.0f}{_f(row, 'Requests/s'):>9.2f}"
        )
    print("-" * len(header))


def print_report(rows: list[dict[str, str]], peak_bytes: int, baseline_bytes: int) -> bool:
    aggregated = next((r for r in rows if r.get("Name") == "Aggregated"), None)
    endpoints = [r for r in rows if r.get("Name") != "Aggregated" and _f(r, "Request Count") > 0]
    normal = [r for r in endpoints if r["Name"] in NORMAL_PAGES]
    heavy = [r for r in endpoints if r["Name"] not in NORMAL_PAGES]

    if aggregated is None:
        print("\nNo aggregated row found — the run produced no data.")
        return False

    total = _f(aggregated, "Request Count")
    failures = _f(aggregated, "Failure Count")
    error_rate = (failures / total * 100) if total else 0.0
    peak_mb = peak_bytes / (1024 * 1024)
    baseline_mb = baseline_bytes / (1024 * 1024)

    print("\nA. Normal pages (must be p95 < 1 s)")
    _print_table(normal)
    normal_p95 = max((_f(r, "95%") for r in normal), default=0.0)
    normal_failures = sum(_f(r, "Failure Count") for r in normal)

    print("\nB. Heavy / one-off operations (measured, not part of the 1 s bar)")
    _print_table(heavy)

    print("\nSummary")
    print(f"  requests            : {int(total)}")
    print(f"  throughput          : {_f(aggregated, 'Requests/s'):.2f} req/s")
    print(f"  median latency      : {_f(aggregated, 'Median Response Time'):.0f} ms")
    print(f"  p95 latency (all)   : {_f(aggregated, '95%'):.0f} ms")
    print(f"  worst normal-page p95: {normal_p95:.0f} ms")
    print(f"  error rate          : {error_rate:.2f}%  ({int(failures)} failures)")
    print(f"  peak RSS            : {peak_mb:.0f} MB  (baseline {baseline_mb:.0f} MB)")

    checks = {
        "normal pages p95 < 1000 ms": normal_p95 < 1000,
        "zero errors overall": int(failures) == 0,
        "zero errors on normal pages": int(normal_failures) == 0,
        "peak RSS < 400 MB": peak_mb < 400,
        f"enough samples (>= {MIN_REQUESTS})": total >= MIN_REQUESTS,
    }
    print("\nVerdict")
    for label, ok in checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    return all(checks.values())


def print_history(history_path: Path) -> None:
    """Per-10s timeline: users, throughput and the worst normal-page p95."""
    rows = parse_stats(history_path)
    if not rows:
        print("\n(No history data.)")
        return

    buckets: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        buckets.setdefault(row.get("Timestamp", ""), []).append(row)

    print("\nC. Timeline (10 s buckets)")
    header = f"{'time':<10}{'users':>7}{'req/s':>8}{'worst norm p95':>16}{'all p95':>9}"
    print(header)
    print("-" * len(header))
    for timestamp in sorted(buckets, key=lambda t: int(t) if t.isdigit() else 0):
        entries = buckets[timestamp]
        users = max((int(_f(r, "User Count")) for r in entries), default=0)
        rps = sum(_f(r, "Requests/s") for r in entries)
        normal = [_f(r, "95%") for r in entries if r.get("Name") in NORMAL_PAGES]
        all_rows = [_f(r, "95%") for r in entries if r.get("Name") == "Aggregated"]
        worst = max(normal, default=0.0)
        overall = max(all_rows, default=0.0)
        print(f"{timestamp:<10}{users:>7}{rps:>8.1f}{worst:>16.0f}{overall:>9.0f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SentrioPulse local load test.")
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--spawn-rate", type=float, default=5)
    parser.add_argument("--time", default="90s")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--csv-budget", default=DEFAULT_CSV_BUDGET)
    args = parser.parse_args(argv)

    workdir = Path(tempfile.mkdtemp(prefix="brandpulse-loadtest-"))
    db_path = workdir / "loadtest.db"
    server_log = workdir / "server.log"
    base_url = f"http://127.0.0.1:{args.port}"
    server_env = build_server_env(db_path)

    locust_env = os.environ.copy()
    locust_env["LOADTEST_CSV_UPLOADS"] = args.csv_budget

    # The server's output MUST go to a file: piping it fills the OS pipe buffer and
    # blocks uvicorn mid-request (which silently stalls the whole run).
    log_handle = server_log.open("w", encoding="utf-8")
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
        ],
        cwd=str(BACKEND),
        env=server_env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    sampler = PeakRSS(server.pid)
    try:
        print(f"Starting one uvicorn worker on {base_url} (db={db_path}) ...")
        if not wait_for_health(base_url):
            print("Server did not become healthy in time. Server log tail:")
            print(server_log.read_text(encoding="utf-8", errors="replace")[-2000:])
            return 1
        print("Server healthy. Warming up memory baseline ...")
        time.sleep(2)
        sampler.start()
        baseline = sampler.peak

        csv_prefix = workdir / "loadtest"
        print(
            f"Running Locust: {args.users} users, spawn {args.spawn_rate}/s, {args.time} "
            f"(csv upload budget {args.csv_budget}) ..."
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "locust",
                "-f",
                str(HERE / "locustfile.py"),
                "--headless",
                "-u",
                str(args.users),
                "-r",
                str(args.spawn_rate),
                "-t",
                args.time,
                "--host",
                base_url,
                "--csv",
                str(csv_prefix),
                "--csv-full-history",
                "--only-summary",
                "--loglevel",
                "WARNING",
            ],
            env=locust_env,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(f"Locust exited {result.returncode}. Output tail:")
            print("\n".join((result.stdout or "").splitlines()[-40:]))
            print((result.stderr or "")[-2000:])

        sampler.stop()
        peak = sampler.peak

        rows = parse_stats(Path(f"{csv_prefix}_stats.csv"))
        passed = print_report(rows, peak, baseline)
        print_history(Path(f"{csv_prefix}_stats_history.csv"))

        failures_csv = Path(f"{csv_prefix}_failures.csv")
        if failures_csv.is_file():
            failure_rows = parse_stats(failures_csv)
            if failure_rows:
                print("\nFailures")
                for row in failure_rows[:20]:
                    print(f"  {row.get('Name')}: {row.get('Occurrences')}x {row.get('Error')}")

        print("\nLocust console tail")
        print("\n".join((result.stdout or "").splitlines()[-6:]))
        print(f"\nOverall: {'PASS' if passed else 'FAIL'}")
        return 0
    finally:
        sampler.stop()
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        log_handle.close()
        shutil.rmtree(workdir, ignore_errors=True)
        print(f"Test data removed ({workdir}).")


if __name__ == "__main__":
    sys.exit(main())
