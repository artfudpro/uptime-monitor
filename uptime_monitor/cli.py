"""Command-line interface for uptime-monitor.

Usage:
    python -m uptime_monitor check  [--config PATH] [--log PATH] [--format csv|jsonl|both]
    python -m uptime_monitor watch  [--config PATH] [--log PATH] [--interval N] [--count N]
    python -m uptime_monitor report [--log PATH]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .monitor import (
    append_log,
    check_url,
    detect_changes,
    format_report,
    load_config,
    load_state,
    read_log,
    save_state,
    send_telegram_alert,
    summarize,
)


def _resolve_paths(args, config: dict):
    log_path = args.log or config.get("log_path", "logs/checks.csv")
    log_format = getattr(args, "format", None) or config.get("log_format", "csv")
    state_path = Path(log_path).with_suffix(".state.json")
    return log_path, log_format, state_path


def _run_round(config: dict, log_path: str, log_format: str,
               state_path: Path, quiet: bool = False) -> list:
    timeout = float(config["timeout_seconds"])
    results = [check_url(url, timeout) for url in config["urls"]]

    previous = load_state(state_path)
    changes = detect_changes(previous, results)
    save_state(state_path, {r.url: r.status for r in results})
    append_log(log_path, results, log_format)

    for result in results:
        code = result.status_code if result.status_code is not None else "-"
        latency = f"{result.latency_ms} ms" if result.latency_ms is not None else "n/a"
        line = f"[{result.timestamp}] {result.status.upper():4} {result.url} " \
               f"(HTTP {code}, {latency})"
        if result.error:
            line += f" - {result.error}"
        print(line)

    for result, old_status in changes:
        alert = (f"⚠ UPTIME ALERT: {result.url} changed {old_status.upper()} → "
                 f"{result.status.upper()}")
        if result.error:
            alert += f" ({result.error})"
        print(alert)
        if send_telegram_alert(alert):
            print("  (Telegram alert sent)")
    return results


def cmd_check(args) -> int:
    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    log_path, log_format, state_path = _resolve_paths(args, config)
    _run_round(config, log_path, log_format, state_path)
    return 0


def cmd_watch(args) -> int:
    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    interval = args.interval if args.interval is not None else float(config["interval_seconds"])
    log_path, log_format, state_path = _resolve_paths(args, config)
    print(f"Watching {len(config['urls'])} URL(s) every {interval:g}s "
          f"(Ctrl+C to stop). Logging to {log_path}.")
    rounds = 0
    try:
        while args.count is None or rounds < args.count:
            rounds += 1
            print(f"\n--- round {rounds} ---")
            _run_round(config, log_path, log_format, state_path)
            if args.count is not None and rounds >= args.count:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def cmd_report(args) -> int:
    log_path = args.log or "logs/checks.csv"
    try:
        results = read_log(log_path)
    except FileNotFoundError:
        print(f"error: log file not found: {log_path}", file=sys.stderr)
        return 2
    if not results:
        print(f"No checks recorded yet in {log_path}.")
        return 0
    print(format_report(summarize(results)), end="")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uptime-monitor",
        description="Monitor whether websites are up, log the results, "
                    "and alert on status changes.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Run a single check round for all URLs.")
    p_check.add_argument("--config", default=None, help="Path to config JSON file.")
    p_check.add_argument("--log", default=None, help="Path to the log file.")
    p_check.add_argument("--format", choices=["csv", "jsonl", "both"], default=None,
                         help="Log format (default: from config, else csv).")
    p_check.set_defaults(func=cmd_check)

    p_watch = sub.add_parser("watch", help="Check repeatedly every N seconds.")
    p_watch.add_argument("--config", default=None, help="Path to config JSON file.")
    p_watch.add_argument("--log", default=None, help="Path to the log file.")
    p_watch.add_argument("--format", choices=["csv", "jsonl", "both"], default=None,
                         help="Log format (default: from config, else csv).")
    p_watch.add_argument("--interval", type=float, default=None,
                         help="Seconds between rounds (default: from config).")
    p_watch.add_argument("--count", type=int, default=None,
                         help="Stop after N rounds (useful for testing).")
    p_watch.set_defaults(func=cmd_watch)

    p_report = sub.add_parser("report", help="Summarize a log file.")
    p_report.add_argument("--log", default=None, help="Path to the log file.")
    p_report.set_defaults(func=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
