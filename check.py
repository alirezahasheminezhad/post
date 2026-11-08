"""Look up every active parcel stored in the Worker's KV, message the chat on changes, report state back.
Run by .github/workflows/check.yml (daily, or dispatched by the Worker on /add and /check)."""
import hashlib
import os
import time

import requests

from track import track

TG = os.environ.get("TG", "")
WORKER = os.environ.get("WORKER_URL", "").rstrip("/")
RUBIKA_TOKEN = os.environ.get("RUBIKA_TOKEN", "")
RUBIKA_CHAT = os.environ.get("RUBIKA_CHAT", "")
AUTH = {"Authorization": "Bearer " + hashlib.sha256((TG + "api").encode()).hexdigest()}
DELIVERED = "تحویل گیرنده"
DAY = 86400
MAX_AGE = 90 * DAY  # no delivery after this long: stop checking, keep in history
ICONS = (("تحویل گیرنده", "✅"), ("نامه رسان", "🛵"), ("توزیع", "🛵"), ("آماده سازی", "🚚"), ("ورود", "📥"), ("بارکد", "🏷"))
RLM = "‏"  # right-to-left mark: keeps lines that start with an emoji or digits laid out right-to-left


def rubika(chat, text):
    try:
        r = requests.post(f"https://botapi.rubika.ir/v3/{RUBIKA_TOKEN}/sendMessage", json={"chat_id": chat, "text": text[:4000]}, timeout=30)
        print("rubika:", r.status_code, r.json().get("status") if r.ok else r.text[:100])
    except Exception as e:  # not repr(e): requests errors embed the URL, which contains the token
        print("rubika send failed:", type(e).__name__)


def say(chat, text):
    """Telegram chats (numeric id) also get mirrored to the Rubika group; a Rubika chat id gets Rubika only. Rubika never breaks the run."""
    if str(chat).lstrip("-").isdigit():
        requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", json={"chat_id": chat, "text": text[:4000]}, timeout=30).raise_for_status()
        if RUBIKA_TOKEN and RUBIKA_CHAT:
            rubika(RUBIKA_CHAT, text)
    elif RUBIKA_TOKEN:
        rubika(chat, text)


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


def schedule(p, now=None):
    """Every active parcel is checked on every daily run. Delivered parcels stop; 90 days without delivery expires."""
    now = now or time.time()
    ms = int(now * 1000)
    p.setdefault("created", ms)
    if p["done"]:
        p["doneAt"] = p.get("doneAt") or ms
    elif now - p["created"] / 1000 > MAX_AGE:
        p["done"] = p["expired"] = True
        p["doneAt"] = ms


def summary(ps, changed):
    """One daily overview per chat: every parcel still travelling, what was delivered/expired today."""
    ok = [p for p in ps if not p["done"]]
    gone = [p for p in ps if p["done"]]
    lines = [f"📊 گزارش روزانه", f"⏳ در راه: {len(ok)}   🔔 تغییر امروز: {len(changed)}   ✅ تحویل/پایان: {len(gone)}", ""]
    for p in ok:
        lines.append(f"▫️ {p['note'] or p['code']}: {p.get('status') or 'هنوز استعلام نشده'}" + (f" ({p['at']})" if p.get("at") else ""))
    for p in gone:
        lines.append(f"{'⌛' if p.get('expired') else '✅'} {p['note'] or p['code']}: {p.get('status') or '—'}")
    if not ps:
        lines.append("مرسوله‌ای در حال پیگیری نیست.")
    return "\n".join(RLM + l if l else l for l in lines)


def export(parcels, path="history/history.xlsx"):
    """All parcels (active + delivered) with their full timelines, two sheets."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "مرسوله‌ها"
    ws.sheet_view.rightToLeft = True
    ws.append(["کد رهگیری", "صاحب", "وضعیت", "آخرین وضعیت", "زمان آخرین وضعیت", "ثبت", "پایان", "تعداد مراحل"])
    ev = wb.create_sheet("مراحل")
    ev.sheet_view.rightToLeft = True
    ev.append(["کد رهگیری", "صاحب", "ردیف", "تاریخ", "ساعت", "وضعیت", "محل"])
    day = lambda ms: time.strftime("%Y-%m-%d", time.gmtime(ms / 1000)) if ms else ""
    for p in sorted(parcels, key=lambda x: x.get("created", 0)):
        state = "منقضی" if p.get("expired") else "تحویل شد" if p.get("done") else "در حال پیگیری"
        evs = p.get("events") or []
        ws.append([p["code"], p.get("note", ""), state, p.get("status", ""), p.get("at", ""), day(p.get("created", 0)), day(p.get("doneAt", 0)), len(evs)])
        for e in evs:
            ev.append([p["code"], p.get("note", ""), int(e["index"]), e["date"], e["time"], e["status"], e.get("location", "")])
    for sh in (ws, ev):
        sh.column_dimensions["A"].width = 28
        for c in "BCDEFGH":
            sh.column_dimensions[c].width = 22
    os.makedirs(os.path.dirname(path), exist_ok=True)
    wb.save(path)
    return path


def send_file(to, path, caption):
    """Telegram gets the file; a Rubika chat (ids start with a letter) gets a pointer, since file upload there is unverified."""
    if to.lstrip("-").isdigit():
        with open(path, "rb") as f:
            requests.post(f"https://api.telegram.org/bot{TG}/sendDocument", data={"chat_id": to, "caption": caption}, files={"document": f}, timeout=60).raise_for_status()
    elif RUBIKA_TOKEN:
        requests.post(f"https://botapi.rubika.ir/v3/{RUBIKA_TOKEN}/sendMessage", json={"chat_id": to, "text": caption + "\nhttps://github.com/alirezahasheminezhad/post/blob/main/" + path}, timeout=30)


def main():
    env = os.environ.get
    only_new, force, code = env("ONLY_NEW") == "1", env("FORCE") == "1", env("CODE", "")
    report = env("REPORT") == "1" or env("EVENT") == "schedule"  # the daily run and the 📊 button both end with a summary
    force = force or env("REPORT") == "1"
    parcels = requests.get(f"{WORKER}/api/parcels", headers=AUTH, timeout=30).json()
    print(len(parcels), "active parcels, only_new =", only_new, "force =", force, "code =", code or "-")
    updates, finished, changed, seen = [], False, [], []
    for p in parcels:
        if code and p["code"] != code:
            continue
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
            schedule(p)
            if new:
                changed.append(p)
            if new:
                say(p["chat"], fmt(p, new))
            elif p.get("expired"):
                say(p["chat"], f"{RLM}⌛ {p['note'] or 'مرسوله'}\n{RLM}🔢 {p['code']}\n\n{RLM}۹۰ روز گذشت و تحویل ثبت نشد؛ پیگیری متوقف شد و توی تاریخچه موند.")
            elif only_new:
                say(p["chat"], f"{RLM}📦 {p['note'] or 'مرسوله'}\n{RLM}🔢 {p['code']}\n\n{RLM}هنوز رویدادی ثبت نشده؛ در چک بعدی پیگیری می‌شه.")
            finished = finished or p["done"]
        seen.append(p)
        print(p["code"], "-> last", p["last"], "done", p["done"], "fails", p["fails"])
        updates.append({k: p[k] for k in ("key", "last", "done", "fails", "status", "at", "events", "created", "doneAt", "expired") if k in p})
    if updates:
        requests.post(f"{WORKER}/api/update", headers=AUTH, json=updates, timeout=30).raise_for_status()
    if report:
        for chat in sorted({p["chat"] for p in seen}, key=str):
            if not env("TO") or str(chat) == env("TO"):
                say(chat, summary([p for p in seen if p["chat"] == chat], [p for p in changed if p["chat"] == chat]))
    if finished or env("EXPORT") == "1":  # refresh the downloadable history whenever something was delivered
        path = export(requests.get(f"{WORKER}/api/all", headers=AUTH, timeout=30).json())
        print("exported", path)
        if env("EXPORT") == "1" and env("TO"):
            send_file(env("TO"), path, "📥 خروجی اکسل مرسوله‌ها")


if __name__ == "__main__":
    main()
