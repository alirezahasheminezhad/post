"""Look up every active parcel stored in the Worker's KV, message the chat on changes, report state back.
Run by .github/workflows/check.yml (daily, or dispatched by the Worker on /add and /check)."""
import hashlib
import os
import time

import requests

from track import track

TG = os.environ.get("TG", "")
WORKER = os.environ.get("WORKER_URL", "").rstrip("/")
AUTH = {"Authorization": "Bearer " + hashlib.sha256((TG + "api").encode()).hexdigest()}
DELIVERED = "تحویل گیرنده"


def say(chat, text):
    requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", json={"chat_id": chat, "text": text[:4000]}, timeout=30).raise_for_status()


def fmt(ev):
    return f"{ev['index']}) {ev['date']} {ev['time']}\n{ev['status']}"


def refresh(p):
    """Fetch the parcel, return events newer than p['last'] and update p."""
    new = sorted(
        (e for e in track(p["code"])["events"] if int(e["index"]) > p["last"]),
        key=lambda e: int(e["index"]),
    )
    if new:
        p["last"] = int(new[-1]["index"])
        p["done"] = DELIVERED in new[-1]["status"]
    p["fails"] = 0
    return new


def main():
    only_new = os.environ.get("ONLY_NEW") == "1"
    if only_new:
        time.sleep(45)  # KV is eventually consistent and the Worker dispatches right after writing the new parcel
    parcels = requests.get(f"{WORKER}/api/parcels", headers=AUTH, timeout=30).json()
    print(len(parcels), "active parcels, only_new =", only_new)
    updates = []
    for p in parcels:
        if only_new and p["last"]:
            continue
        try:
            new = refresh(p)
        except Exception as e:
            print(p["code"], "lookup failed:", repr(e))
            p["fails"] += 1
            if p["fails"] == 3:  # tell once, not every run
                say(p["chat"], f"⚠️ استعلام {p['code']} سه بار ناموفق بود ({e})")
        else:
            if new:
                end = "\n✅ تحویل شد؛ پیگیری متوقف شد." if p["done"] else ""
                say(p["chat"], f"📦 {p['code']} {p['note']}\n" + "\n\n".join(fmt(e) for e in new) + end)
            elif only_new:
                say(p["chat"], f"{p['code']} {p['note']}\nهنوز رویدادی ثبت نشده؛ در چک بعدی پیگیری می‌شه.")
        print(p["code"], "-> last", p["last"], "done", p["done"], "fails", p["fails"])
        updates.append({k: p[k] for k in ("key", "last", "done", "fails")})
    requests.post(f"{WORKER}/api/update", headers=AUTH, json=updates, timeout=30).raise_for_status()


if __name__ == "__main__":
    main()
