"""uptime-monitor: a small, dependency-free website uptime monitor."""

from .monitor import CheckResult, check_url, load_config, read_log, summarize

__all__ = ["CheckResult", "check_url", "load_config", "read_log", "summarize"]
__version__ = "1.0.0"
