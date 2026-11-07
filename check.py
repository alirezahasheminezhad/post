"""Look up every active parcel stored in the Worker's KV, message the chat on changes, report state back.
Run by .github/workflows/check.yml (daily, or dispatched by the Worker on /add and /check)."""
import hashlib
import os

import requests

from track import track

TG = os.environ.get("TG", "")
WORKER = os.environ.get("WORKER_URL", "").rstrip("/")
RUBIKA_TOKEN = os.environ.get("RUBIKA_TOKEN", "")
RUBIKA_CHAT = os.environ.get("RUBIKA_CHAT", "")
AUTH = {"Authorization": "Bearer " + hashlib.sha256((TG + "api").encode()).hexdigest()}
DELIVERED = "تحویل گیرنده"
ICONS = (("تحویل گیرنده", "✅"), ("نامه رسان", "🛵"), ("توزیع", "🛵"), ("آماده سازی", "🚚"), ("ورود", "📥"), ("بارکد", "🏷"))
RLM = "‏"  # right-to-left mark: keeps lines that start with an emoji or digits laid out right-to-left


def say(chat, text):
    """Send to the Telegram chat and mirror to the Rubika group (when configured). Rubika never breaks the run."""
    requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", json={"chat_id": chat, "text": text[:4000]}, timeout=30).raise_for_status()
    if RUBIKA_TOKEN and RUBIKA_CHAT:
        try:
            r = requests.post(f"https://botapi.rubika.ir/v3/{RUBIKA_TOKEN}/sendMessage", json={"chat_id": RUBIKA_CHAT, "text": text[:4000]}, timeout=30)
            print("rubika:", r.status_code, r.json().get("status") if r.ok else r.text[:100])
        except Exception as e:  # not repr(e): requests errors embed the URL, which contains the token
            print("rubika send failed:", type(e).__name__)


def fmt(p, new):
    """Readable status message: who/what, newest status first, then the other steps that came with it."""
    last = new[-1]
    loc = last.get("location", "")
    icon = next((i for k, i in ICONS if k in last["status"]), "📦")
    lines = [f"📦 {p['note'] or 'مرسوله'}", f"🔢 {p['code']}", "", f"{icon} {last['status']}"]
    if loc and loc not in last["status"]:
        lines.append(f"📍 {loc}")
    lines.append(f"🕒 {last['date']} · {last['time']}")
    if len(new) > 1:
        lines += ["", "مراحل قبلی:"] + [f"▫️ {e['date']} {e['time']} — {e['status']}" for e in new[:-1]]
    if p["done"]:
        lines += ["", "✅ تحویل شد؛ پیگیری متوقف شد."]
    return "\n".join(RLM + l if l else l for l in lines)


def refresh(p):
    """Fetch the parcel, return events newer than p['last'] and update p."""
    events = track(p["code"])["events"]
    # the whole timeline is kept with the parcel (post.ir only serves ~6 months), so it can be exported later
    p["events"] = [{k: e.get(k, "") for k in ("index", "date", "time", "status", "location")} for e in events]
    new = sorted((e for e in events if int(e["index"]) > p["last"]), key=lambda e: int(e["index"]))
    if new:
        p["last"] = int(new[-1]["index"])
        p["done"] = DELIVERED in new[-1]["status"]
        p["status"] = new[-1]["status"][:100]  # shown by /list
        p["at"] = f"{new[-1]['date']} {new[-1]['time']}"
    p["fails"] = 0
    return new


def main():
    only_new = os.environ.get("ONLY_NEW") == "1"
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
                say(p["chat"], f"⚠️ استعلام {p['code']} {p['note']} سه بار ناموفق بود؛ احتمالاً سرویس رهگیری مشکل داره و خودم دوباره تلاش می‌کنم.")
        else:
            if new:
                say(p["chat"], fmt(p, new))
            elif only_new:
                say(p["chat"], f"{RLM}📦 {p['note'] or 'مرسوله'}\n{RLM}🔢 {p['code']}\n\n{RLM}هنوز رویدادی ثبت نشده؛ در چک بعدی پیگیری می‌شه.")
        print(p["code"], "-> last", p["last"], "done", p["done"], "fails", p["fails"])
        updates.append({k: p[k] for k in ("key", "last", "done", "fails", "status", "at", "events") if k in p})
    requests.post(f"{WORKER}/api/update", headers=AUTH, json=updates, timeout=30).raise_for_status()


if __name__ == "__main__":
    main()
