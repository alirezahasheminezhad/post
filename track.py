"""Iran Post lookup: not available right now.
The relay it used (radgir.app) is gone, and tracking.post.ir only answers Iranian IPs, so neither GitHub Actions nor
Cloudflare can reach it. Every call fails at once with a readable reason instead of retrying a dead service."""


def track(code: str, tries: int = 8) -> dict:
    raise RuntimeError("Iran Post tracking is unavailable: tracking.post.ir only answers Iranian IPs and the old relay (radgir.app) is gone")
