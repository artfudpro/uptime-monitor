# uptime-monitor

A small, dependency-free Python tool that monitors whether websites are up.
It checks a list of URLs on a schedule, logs every result, prints a clear
alert when a site goes down (or comes back up), and can summarize uptime from
the log. Optional Telegram alerts, no hard-coded secrets.

## The problem it solves

You run a website, an API, or a side project and want to know — quickly —
when it stops responding, and how reliable it has been over time. Full
monitoring platforms are overkill for that. This tool is a single Python
package with zero third-party dependencies: point it at your URLs and it
checks them, logs the results, and tells you when something changes.

## Install

Requires Python 3.9+.

```bash
git clone https://github.com/artfudpro/uptime-monitor.git
cd uptime-monitor
# No dependencies to install — standard library only.
# (requirements.txt is intentionally empty.)
```

## Configuration

Copy the example config and edit the URLs:

```bash
cp config.example.json config.json
```

`config.json`:

```json
{
    "urls": [
        "https://example.com",
        "https://github.com"
    ],
    "interval_seconds": 60,
    "timeout_seconds": 10,
    "log_path": "logs/checks.csv",
    "log_format": "csv"
}
```

| Key | Meaning |
| --- | --- |
| `urls` | URLs to check (required, non-empty list) |
| `interval_seconds` | Seconds between rounds in `watch` mode (default `60`) |
| `timeout_seconds` | Per-request timeout (default `10`) |
| `log_path` | Where results are appended (default `logs/checks.csv`) |
| `log_format` | `csv`, `jsonl`, or `both` (default `csv`) |

A site counts as **up** when it answers with an HTTP status below 400.
Timeouts, DNS failures, refused connections, and HTTP 4xx/5xx responses
count as **down** — and are recorded, never a crash.

## Usage

### `check` — one round of checks

```bash
python -m uptime_monitor check
python -m uptime_monitor check --config config.json --log logs/checks.csv
python -m uptime_monitor check --log logs/checks.jsonl --format jsonl
```

Example output:

```
[2026-12-10T02:00:00+00:00] UP   https://example.com (HTTP 200, 84.2 ms)
[2026-12-10T02:00:00+00:00] DOWN https://api.example.com (HTTP -, 12.1 ms) - [Errno 111] Connection refused
⚠ UPTIME ALERT: https://api.example.com changed UP → DOWN ([Errno 111] Connection refused)
```

### `watch` — check continuously

```bash
python -m uptime_monitor watch                 # every interval_seconds
python -m uptime_monitor watch --interval 30   # every 30 seconds
python -m uptime_monitor watch --interval 5 --count 3  # 3 rounds, then stop
```

Press `Ctrl+C` to stop. Status is remembered between runs (in a
`.state.json` file next to the log), so a site that was already down when
the tool starts does not produce a false "changed" alert — only real
up → down and down → up transitions do.

### `report` — summarize the log

```bash
python -m uptime_monitor report
python -m uptime_monitor report --log logs/checks.csv
```

Example output:

```
Uptime report
============================================================

https://example.com
  checks:        120 (119 up, 1 down)
  uptime:        99.17%
  avg latency:   92.4 ms
  recent outages:
    - 2026-12-10T01:42:00+00:00: [Errno 111] Connection refused
```

## Log format

**CSV** (`logs/checks.csv`) — one row per check, header included:

```csv
timestamp,url,status,status_code,latency_ms,error
2026-12-10T02:00:00+00:00,https://example.com,up,200,84.2,
2026-12-10T02:00:00+00:00,https://api.example.com,down,,,Connection refused
```

**JSON Lines** (`--format jsonl`) — one JSON object per line:

```json
{"timestamp": "2026-12-10T02:00:00+00:00", "url": "https://example.com", "status": "up", "status_code": 200, "latency_ms": 84.2, "error": ""}
```

Logs are always appended to, never overwritten. `report` reads either format
(detected from the file extension).

## Telegram alerts (optional)

Status-change alerts are printed to the console by default. To also receive
them on Telegram:

1. Message [@BotFather](https://t.me/BotFather) on Telegram and create a bot
   to get a bot token.
2. Message your bot once, then find your chat ID (e.g. via
   `https://api.telegram.org/bot<TOKEN>/getUpdates`).
3. Set the environment variables — never put tokens in the config file:

```bash
export TELEGRAM_BOT_TOKEN="123456:ABC-DEF..."
export TELEGRAM_CHAT_ID="123456789"
python -m uptime_monitor watch
```

If the variables are not set, Telegram alerting is silently skipped and
everything else works exactly the same. A failed Telegram request never
breaks monitoring.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests use a local HTTP server on localhost, so no internet access is needed.

## Project layout

```
uptime-monitor/
├── uptime_monitor/
│   ├── __init__.py      # package exports
│   ├── __main__.py      # `python -m uptime_monitor` entry point
│   ├── cli.py           # check / watch / report commands
│   └── monitor.py       # checking, logging, state, reporting, Telegram
├── tests/
│   └── test_monitor.py  # unit tests (local HTTP server, no internet)
├── config.example.json  # example configuration
├── LICENSE              # MIT
└── README.md
```

## License

MIT — see [LICENSE](LICENSE).
