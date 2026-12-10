"""Core logic for uptime-monitor: checking URLs, logging results,
status-change detection, and reporting. Standard library only."""

from __future__ import annotations

import csv
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class CheckResult:
    """One check of one URL."""

    timestamp: str  # ISO 8601, UTC
    url: str
    status: str  # "up" or "down"
    status_code: int | None
    latency_ms: float | None
    error: str

    def to_dict(self) -> dict:
        return asdict(self)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_url(url: str, timeout: float = 10.0) -> CheckResult:
    """Check a single URL.

    A response with HTTP status < 400 counts as "up". Any network problem
    (timeout, DNS failure, connection refused, ...) counts as "down" and
    is recorded, never raised.
    """
    start = time.monotonic()
    try:
        request = urllib.request.Request(url, method="GET", headers={
            "User-Agent": "uptime-monitor/1.0 (+https://github.com/artfudpro/uptime-monitor)",
        })
        with urllib.request.urlopen(request, timeout=timeout) as response:
            latency = (time.monotonic() - start) * 1000
            code = response.status
            # Read a small chunk so the request really completes.
            response.read(1024)
            if code < 400:
                return CheckResult(utc_now_iso(), url, "up", code, round(latency, 1), "")
            return CheckResult(utc_now_iso(), url, "down", code,
                               round(latency, 1), f"HTTP {code}")
    except urllib.error.HTTPError as exc:  # HTTP error status (4xx/5xx)
        latency = (time.monotonic() - start) * 1000
        return CheckResult(utc_now_iso(), url, "down", exc.code,
                           round(latency, 1), f"HTTP {exc.code}")
    except urllib.error.URLError as exc:
        latency = (time.monotonic() - start) * 1000
        reason = exc.reason
        message = str(reason) if reason is not None else str(exc)
        return CheckResult(utc_now_iso(), url, "down", None,
                           round(latency, 1), message)
    except (TimeoutError, OSError) as exc:
        latency = (time.monotonic() - start) * 1000
        return CheckResult(utc_now_iso(), url, "down", None,
                           round(latency, 1), str(exc))
    except Exception as exc:  # noqa: BLE001 - a check must never crash
        latency = (time.monotonic() - start) * 1000
        return CheckResult(utc_now_iso(), url, "down", None,
                           round(latency, 1), f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------- config

DEFAULT_CONFIG = {
    "urls": ["https://example.com"],
    "interval_seconds": 60,
    "timeout_seconds": 10,
    "log_path": "logs/checks.csv",
    "log_format": "csv",
}


def load_config(path: str | Path | None) -> dict:
    """Load a JSON config file, falling back to defaults for missing keys.

    If ``path`` is None, looks for ``config.json`` in the current directory,
    then falls back to the built-in defaults.
    """
    config = dict(DEFAULT_CONFIG)
    candidate = Path(path) if path else Path("config.json")
    if candidate.is_file():
        with candidate.open(encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError(f"Config file {candidate} must contain a JSON object")
        config.update(data)
    elif path is not None:
        raise FileNotFoundError(f"Config file not found: {path}")
    urls = config.get("urls")
    if not isinstance(urls, list) or not urls or not all(isinstance(u, str) for u in urls):
        raise ValueError("Config must contain a non-empty 'urls' list of strings")
    config["interval_seconds"] = float(config.get("interval_seconds", 60))
    config["timeout_seconds"] = float(config.get("timeout_seconds", 10))
    return config


# ---------------------------------------------------------------- logging

CSV_FIELDS = ["timestamp", "url", "status", "status_code", "latency_ms", "error"]


def append_log(log_path: str | Path, results: list[CheckResult],
               log_format: str = "csv") -> None:
    """Append results to a CSV file, a JSON Lines file, or both.

    ``log_format`` is "csv", "jsonl", or "both". For "both", ``log_path``
    is used as-is for the CSV file and the same stem with a ``.jsonl``
    suffix for the JSON Lines file.
    """
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_format in ("csv", "both"):
        write_header = not log_path.is_file() or log_path.stat().st_size == 0
        with log_path.open("a", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            if write_header:
                writer.writeheader()
            for result in results:
                row = result.to_dict()
                row["status_code"] = "" if row["status_code"] is None else row["status_code"]
                row["latency_ms"] = "" if row["latency_ms"] is None else row["latency_ms"]
                writer.writerow(row)
    if log_format in ("jsonl", "both"):
        jsonl_path = log_path if log_format == "jsonl" else log_path.with_suffix(".jsonl")
        with jsonl_path.open("a", encoding="utf-8") as fh:
            for result in results:
                fh.write(json.dumps(result.to_dict()) + "\n")


def read_log(log_path: str | Path) -> list[CheckResult]:
    """Read a CSV or JSON Lines log file (detected by file extension)."""
    log_path = Path(log_path)
    if not log_path.is_file():
        raise FileNotFoundError(f"Log file not found: {log_path}")
    results: list[CheckResult] = []
    if log_path.suffix == ".jsonl":
        with log_path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    results.append(CheckResult(**json.loads(line)))
    else:  # CSV
        with log_path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                results.append(CheckResult(
                    timestamp=row["timestamp"],
                    url=row["url"],
                    status=row["status"],
                    status_code=int(row["status_code"]) if row.get("status_code") else None,
                    latency_ms=float(row["latency_ms"]) if row.get("latency_ms") else None,
                    error=row.get("error", ""),
                ))
    return results


# ------------------------------------------------------- state / changes

def load_state(state_path: str | Path) -> dict[str, str]:
    """Load the last-known status per URL ({} if no state file yet)."""
    state_path = Path(state_path)
    if state_path.is_file():
        with state_path.open(encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    return {}


def save_state(state_path: str | Path, state: dict[str, str]) -> None:
    state_path = Path(state_path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with state_path.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)


def detect_changes(previous: dict[str, str],
                   results: list[CheckResult]) -> list[tuple[CheckResult, str | None]]:
    """Return [(result, previous_status)] for every URL whose status changed.

    A URL seen for the first time is not a change (previous_status is None
    and it is not returned). A URL that changed is returned with its old
    status, e.g. ("up" -> "down").
    """
    changes = []
    for result in results:
        old = previous.get(result.url)
        if old is not None and old != result.status:
            changes.append((result, old))
    return changes


# ---------------------------------------------------------------- report

def summarize(results: list[CheckResult]) -> dict[str, dict]:
    """Per-URL summary: checks, uptime %, avg latency, recent outages."""
    by_url: dict[str, list[CheckResult]] = {}
    for result in results:
        by_url.setdefault(result.url, []).append(result)

    summary: dict[str, dict] = {}
    for url, rows in by_url.items():
        total = len(rows)
        up_rows = [r for r in rows if r.status == "up"]
        latencies = [r.latency_ms for r in up_rows if r.latency_ms is not None]
        outages = [
            {"timestamp": r.timestamp, "status_code": r.status_code, "error": r.error}
            for r in rows if r.status == "down"
        ]
        summary[url] = {
            "checks": total,
            "up": len(up_rows),
            "down": total - len(up_rows),
            "uptime_pct": round(100.0 * len(up_rows) / total, 2) if total else 0.0,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
            "recent_outages": outages[-5:],
        }
    return summary


def format_report(summary: dict[str, dict]) -> str:
    lines = ["Uptime report", "=" * 60]
    for url, stats in sorted(summary.items()):
        lines.append(f"\n{url}")
        lines.append(f"  checks:        {stats['checks']} "
                     f"({stats['up']} up, {stats['down']} down)")
        lines.append(f"  uptime:        {stats['uptime_pct']}%")
        avg = stats["avg_latency_ms"]
        lines.append(f"  avg latency:   {avg} ms" if avg is not None else "  avg latency:   n/a")
        if stats["recent_outages"]:
            lines.append("  recent outages:")
            for outage in stats["recent_outages"]:
                detail = outage["error"] or f"HTTP {outage['status_code']}"
                lines.append(f"    - {outage['timestamp']}: {detail}")
        else:
            lines.append("  recent outages: none")
    return "\n".join(lines) + "\n"


# -------------------------------------------------------------- telegram

def send_telegram_alert(message: str) -> bool:
    """Send a Telegram message if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID
    are set. Returns True if sent, False otherwise (including any error).
    Never raises, never logs the token.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False
    try:
        payload = json.dumps({"chat_id": chat_id, "text": message}).encode("utf-8")
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return 200 <= response.status < 300
    except Exception:  # noqa: BLE001 - alerting must never break monitoring
        return False
