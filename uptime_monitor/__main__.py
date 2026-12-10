"""Entry point: `python -m uptime_monitor ...`"""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
