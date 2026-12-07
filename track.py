"""Iran Post lookup: tracking.post.ir only answers Iranian IPs, so the desktop app (postban/) fetches it
on the owner's PC and uploads the result to the Worker; this reads that copy (kept for 2 days)."""
import hashlib
import os

import requests


def track(code: str) -> dict:
    base = os.environ.get("WORKER_URL", "").rstrip("/")
    secret = os.environ.get("WORKER_API_SECRET") or hashlib.sha256((os.environ.get("TG", "") + "api").encode()).hexdigest()
    if not base:
        raise RuntimeError("WORKER_URL is not set")
    r = requests.get(f"{base}/api/postcache", params={"code": code}, headers={"Authorization": "Bearer " + secret}, timeout=30)
    if r.status_code == 404:
        raise RuntimeError("هنوز نتیجه‌ای از برنامه‌ی پست‌بان نرسیده؛ برنامه را روی سیستم باز کن")
    r.raise_for_status()
    return r.json()
