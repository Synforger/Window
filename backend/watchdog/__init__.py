"""A program launchd starts every 30 seconds to look once at the backend's `/healthz` and wake the backend when it stands still,
and the record the backend keeps of its own process (`life_record`) so that a restart is not read as standing still."""
