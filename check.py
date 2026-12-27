"""Look up every active parcel stored in the Worker's KV, message the chat on changes, report state back.
Run by .github/workflows/check.yml (daily, or dispatched by the Worker on /add and /check)."""
import hashlib
import html
import os
import re
import threading
import time
from datetime import datetime, timezone, timedelta

import requests

from track import track
from tipax import track as track_tipax

try:
    from zoneinfo import ZoneInfo

    TEHRAN = ZoneInfo("Asia/Tehran")
except Exception:  # no tzdata on the runner: Iran has had no DST since 2022, a fixed +03:30 is exact
    TEHRAN = timezone(timedelta(hours=3, minutes=30))

TG = os.environ.get("TG", "")
WORKER = os.environ.get("WORKER_URL", "").rstrip("/")
RUBIKA_TOKEN = os.environ.get("RUBIKA_TOKEN", "")
RUBIKA_CHAT = os.environ.get("RUBIKA_CHAT", "")
# A dedicated WORKER_API_SECRET wins; the token-derived secret stays as a fallback so an
# existing deployment keeps working until the new secret is set on both sides.
_api_secret = os.environ.get("WORKER_API_SECRET") or hashlib.sha256((TG + "api").encode()).hexdigest()
AUTH = {"Authorization": "Bearer " + _api_secret}
# shortcut: the Tipax delivered wording is unverified (no delivered parcel seen yet); keep it narrow so "تحویل به تیپاکس یار" never ends tracking
DELIVERED = ("تحویل گیرنده", "تحویل به گیرنده")
DAY = 86400
STUCK_DAYS, LATE_DAYS = 3, 10  # same city this long / not delivered this long after registering -> warn once
MAX_AGE = 90 * DAY  # no delivery after this long: stop checking, keep in history
ICONS = (("تحویل گیرنده", "✅"), ("نامه رسان", "🛵"), ("توزیع", "🛵"), ("آماده سازی", "🚚"), ("ورود", "📥"), ("بارکد", "🏷"))
esc = lambda s: html.escape(str(s), quote=False)
fa = lambda n: str(n).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
RLM = "‏"  # right-to-left mark: keeps lines that start with an emoji or digits laid out right-to-left
CARRIER = {"post": "📮 پست", "tipax": "🚛 تیپاکس"}
carrier_tag = lambda p: CARRIER.get(p.get("carrier"), CARRIER["post"])  # a record without a carrier is Iran Post
MONTHS = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()
WEEKDAYS = "دوشنبه سه‌شنبه چهارشنبه پنجشنبه جمعه شنبه یکشنبه".split()  # indexed by datetime.weekday()
LATIN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_jalali(d):
    """date -> (year, month, day) in the Persian calendar (standard 33-year-cycle arithmetic)."""
    gy, gm, gd = d.year, d.month, d.day
    days = 355666 + 365 * gy + ((gy + (gm > 2) + 3) // 4) - ((gy + (gm > 2) + 99) // 100) + ((gy + (gm > 2) + 399) // 400) + gd + (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    return (jy, 1 + days // 31, 1 + days % 31) if days < 186 else (jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30)


def from_jalali(jy, jm, jd):
    """(year, month, day) Persian -> datetime.date."""
    jy += 1595
    days = -355668 + 365 * jy + (jy // 33) * 8 + (jy % 33 + 3) // 4 + jd + ((jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186)
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    return datetime(gy, 1, 1).date() + timedelta(days=days)


def long_date(jy, jm, jd, hhmm):
    """'جمعه ۲۹ آبان ۱۴۰۵ – ساعت ۲۳:۲۳'"""
    wd = WEEKDAYS[from_jalali(jy, jm, jd).weekday()]
    return f"{wd} {fa(jd)} {MONTHS[jm - 1]} {fa(jy)} – ساعت {fa(hhmm)}"


def when(at):
    """Post/Tipax stamp '1405/08/29 23:23:05' (Persian date) -> long Persian date; anything else is shown as it came."""
    m = re.match(r"\s*(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})", str(at).translate(LATIN))
    if not m or not (1 <= int(m[2]) <= 12 and 1 <= int(m[3]) <= 31):
        return str(at)
    return long_date(int(m[1]), int(m[2]), int(m[3]), f"{int(m[4]):02d}:{m[5]}")


def now_line():
    n = datetime.now(TEHRAN)
    jy, jm, jd = to_jalali(n.date())
    return long_date(jy, jm, jd, n.strftime("%H:%M"))


def _hard_split(part, limit):
    """Split one oversized block: prefer the last newline/space before the limit, and never cut
    inside an HTML tag or entity (back off to just after the previous '>' / ';')."""
    out = []
    while len(part) > limit:
        cut = max(part.rfind("\n", 0, limit), part.rfind(" ", 0, limit))
        if cut < limit // 2:
            cut = limit
        seg = part[:cut]
        lt, gt = seg.rfind("<"), seg.rfind(">")
        if lt > gt:  # inside a tag: end the piece just before it
            seg = seg[:lt]
        amp, semi = seg.rfind("&"), seg.rfind(";")
        if amp > semi and len(seg) - amp < 10:  # inside an entity like &amp;
            seg = seg[:amp]
        if not seg:
            seg = part[:limit]
        out.append(seg)
        part = part[len(seg):].lstrip("\n ")
    if part:
        out.append(part)
    return out


def chunks(text, limit=4000):
    """Split at blank lines and report separator lines so each message stays under Telegram's 4096 limit without cutting a tag.
    A single block that is itself over the limit is hard-split instead of being sent oversized."""
    bits = re.split(r"(\n\n|(?<=━{18})\n)", text)  # blocks and, in between, the separator that followed each
    parts, seps = bits[0::2], bits[1::2]
    out, cur = [], ""
    for i, part in enumerate(parts):
        if len(part) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.extend(_hard_split(part, limit))
            continue
        piece = cur + seps[i - 1] + part if cur else part
        if len(piece) <= limit:
            cur = piece
        else:
            out.append(cur)
            cur = part
    if cur:
        out.append(cur)
    return out


def rubika(chat, text):
    text = html.unescape(re.sub(r"<[^>]+>", "", text))  # Rubika has no HTML
    if chat == RUBIKA_CHAT:  # groups get no buttons from Rubika, so point to the private chat that has them
        text += "\n\n🎛 کنترل ربات (دکمه‌ها): https://rubika.ir/postbanrobot"
    for part in chunks(text):
        try:
            r = requests.post(f"https://botapi.rubika.ir/v3/{RUBIKA_TOKEN}/sendMessage", json={"chat_id": chat, "text": part}, timeout=30)
            print("rubika:", r.status_code, r.json().get("status") if r.ok else r.text[:100])
        except Exception as e:  # not repr(e): requests errors embed the URL, which contains the token
            print("rubika send failed:", type(e).__name__)


def say(chat, text):
    """text is Telegram HTML. Telegram chats (numeric id) also get mirrored to the Rubika group; a Rubika chat id gets Rubika only.
    A failed send never raises: one blocked chat must not abort the whole run (updates are saved
    per parcel now, and a raised requests error would also leak the bot-token URL into the log)."""
    if str(chat).lstrip("-").isdigit():
        for part in chunks(text):
            try:
                r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", json={"chat_id": chat, "text": part, "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}, timeout=30)
                if not r.ok:
                    print("telegram send failed:", r.status_code, r.text[:100])
            except Exception as e:  # type only, never repr: the URL in a requests error contains the token
                print("telegram send failed:", type(e).__name__)
        if RUBIKA_TOKEN and RUBIKA_CHAT:
            rubika(RUBIKA_CHAT, text)
    elif RUBIKA_TOKEN:
        rubika(chat, text)


def courier(e):
    """Postman block of an event -> {name, img} (the photo URL opens on tracking.post.ir) or None."""
    c = e.get("courier")
    if not c:
        return None
    name = next((f["value"] for f in c.get("fields", []) if "نام" in f.get("key", "")), "")
    img = (c.get("images") or [""])[0]
    return {"name": name, "img": img} if name or img else None


def courier_line(cr):
    if not cr:
        return None
    img = f' · <a href="{html.escape(cr["img"])}">📷 عکس</a>' if cr.get("img") else ""
    return f"🛵 نامه‌رسان: <b>{esc(cr['name'] or '—')}</b>{img}"


def fmt(p, new):
    """Telegram-HTML message: owner + code on top, newest status in a quote block, postman, earlier steps folded."""
    last = new[-1]
    loc = last.get("location", "")
    icon = next((i for k, i in ICONS if k in last["status"]), "📦")
    r = lambda l: RLM + l
    box = [f"{icon} <b>{esc(last['status'])}</b>"]
    if loc and loc not in last["status"]:
        box.append(f"📍 {esc(loc)}")
    box.append(f"🕒 {esc(last['date'])} · {esc(last['time'])}")
    out = [r(f"📦 <b>{esc(p['note'] or 'مرسوله')}</b>"), r(f"🔢 <code>{esc(p['code'])}</code> · {carrier_tag(p)}")] + ([r("🏷 " + " · ".join(esc(t) for t in p["tags"]))] if p.get("tags") else []) + ["", "<blockquote>" + "\n".join(map(r, box)) + "</blockquote>"]
    cl = courier_line(p.get("courier") or courier(last))
    if cl:
        out += ["", r(cl)]
    if len(new) > 1:
        older = new[:-1]
        shown = older[-8:]  # keep the message short; the full timeline lives in the Excel export
        old = "\n\n".join(r(f"▫️ {esc(e['date'])} {esc(e['time'])}\n{esc(e['status'])}") for e in shown)
        if len(older) > len(shown):
            old += f"\n\n{RLM}… {fa(len(older) - len(shown))} مرحله‌ی قدیمی‌تر توی فایل اکسل هست."
        out += ["", r("🧭 مراحل قبلی:"), f"<blockquote expandable>{old}</blockquote>"]
    if p["done"]:
        out += ["", r("✅ <b>تحویل شد؛ پیگیری متوقف شد.</b>")]
    return "\n".join(out)


def align(p, fresh):
    """The new post.ir page has no row numbers: keep the stored number of an event with the same date and time,
    and number the rest after everything already seen."""
    def stamp(e):  # the old parser stored the label "ساعت" as the date of some events: match those by time only
        date = " ".join(str(e.get("date", "")).split())
        return (date if re.search(r"\d", date) else "", str(e.get("time", "")))
    known = {}
    for e in sorted(p.get("events") or [], key=lambda e: int(e["index"])):
        known.setdefault(stamp(e), []).append(int(e["index"]))
    if not known:
        return
    top = max([p.get("last", 0)] + [i for v in known.values() for i in v])
    for e in fresh:
        same = known.get(stamp(e)) or known.get(("", stamp(e)[1]))
        if same:
            e["index"] = same.pop(0)
        else:
            top += 1
            e["index"] = top


def refresh(p):
    """Fetch the parcel, return events newer than p['last'] and update p."""
    data = (track_tipax if p.get("carrier") == "tipax" else track)(p["code"])  # no carrier = old record = Iran Post
    if data.get("valid") is False:  # the relay found no such parcel: a failed lookup, not a quiet success
        raise ValueError("tracking code not found (valid=false)")
    events = data["events"]
    fresh = [{**{k: e.get(k, "") for k in ("index", "date", "time", "status", "location")}, **({"courier": courier(e)} if courier(e) else {})} for e in events]
    # the whole timeline is kept with the parcel (post.ir only serves ~6 months), so it can be exported later:
    # merge by index, never replace — events post.ir has already dropped must survive in our copy
    if data.get("renumber"):
        align(p, fresh)
        events = fresh
    merged = {str(e["index"]): e for e in p.get("events") or []}
    for e in fresh:
        merged[str(e["index"])] = e
    p["events"] = [merged[k] for k in sorted(merged, key=lambda i: int(i))]
    p["courier"] = next((e["courier"] for e in reversed(p["events"]) if e.get("courier")), None)
    new = sorted((e for e in events if int(e["index"]) > p["last"]), key=lambda e: int(e["index"]))
    if new:
        p["last"] = int(new[-1]["index"])
        p["done"] = any(k in new[-1]["status"] for k in DELIVERED)
        p["status"] = new[-1]["status"][:100]  # shown by /list
        p["at"] = f"{new[-1]['date']} {new[-1]['time']}"
    p["fails"] = 0
    here = max(events, key=lambda e: int(e["index"])).get("location", "") if events else ""
    if here and here != p.get("loc"):  # moved: the "stuck" clock restarts
        p["loc"], p["locSince"] = here, int(time.time() * 1000)
    return new


def warnings(p, now=None):
    """(stuck_days, late_days) for a parcel still travelling, 0 when below the limit."""
    now = (now or time.time()) * 1000
    stuck = int((now - p["locSince"]) // (DAY * 1000)) if p.get("loc") and p.get("locSince") else 0
    late = int((now - p["created"]) // (DAY * 1000)) if p.get("created") else 0
    return (stuck if stuck >= STUCK_DAYS else 0, late if late >= LATE_DAYS else 0)


def alerts(p):
    """One-time messages: stuck in one place (once per place), registered too long ago (once)."""
    out = []
    stuck, late = warnings(p)
    head = f"{RLM}📦 <b>{esc(p['note'] or 'مرسوله')}</b>\n{RLM}🔢 <code>{esc(p['code'])}</code> · {carrier_tag(p)}"
    if stuck and p.get("stuckFor") != p["loc"]:
        p["stuckFor"] = p["loc"]
        out.append(f"{RLM}⚠️ <b>مرسوله گیر کرده؟</b>\n{head}\n\n<blockquote>{RLM}📍 {esc(p['loc'])}\n{RLM}⏳ {fa(stuck)} روزه تغییر محل نداشته\n{RLM}🕒 {esc(p.get('at', ''))}</blockquote>")
    if late and not p.get("lateNotified"):
        p["lateNotified"] = True
        out.append(f"{RLM}⏰ <b>تأخیر در تحویل</b>\n{head}\n\n<blockquote>{RLM}{fa(late)} روز از ثبت گذشته و هنوز تحویل نشده\n{RLM}📍 {esc(p.get('status') or 'هنوز استعلام نشده')}</blockquote>")
    return out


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


LINE = "━━━━━━━━━━━━━━━━━━"


def summary(ps, changed):
    """One daily overview per chat (Telegram HTML): counts, then one numbered block per parcel, time of the report at the bottom."""
    gone = [p for p in ps if p["done"]]
    r = lambda l: RLM + l
    out = [r("📦 <b>گزارش روزانه رهگیری مرسولات</b>"), LINE, r("📊 <b>خلاصه وضعیت</b>"),
           r(f"⏳ مرسولات ثبت‌شده: <b>{fa(len(ps))}</b>"), r(f"🔔 تغییر وضعیت امروز: <b>{fa(len(changed))}</b>"), r(f"✅ تحویل‌شده / پایان‌یافته: <b>{fa(len(gone))}</b>"), LINE]
    for i, p in enumerate(sorted(ps, key=lambda x: x["done"]), 1):
        dot = "⚫" if p.get("expired") else "🟢" if p["done"] else "🟠" if p.get("status") else "⚪"
        status = p.get("status") or "هنوز استعلام نشده است"
        out += [r(f"<b>{fa(i)}. {esc(p['note'] or 'مرسوله')}</b> · {carrier_tag(p)}"), r(f"{dot} وضعیت: {esc(status)}"), r("🔢 کد رهگیری:"), r(f"<code>{esc(p['code'])}</code>")]
        if p.get("at"):
            out += [r("🕒 آخرین بروزرسانی:"), r(esc(when(p["at"])))]
        if courier_line(p.get("courier")):
            out.append(r(courier_line(p["courier"])))
        if p.get("tags"):
            out.append(r("🏷 " + " · ".join(esc(t) for t in p["tags"])))
        if not p["done"]:
            stuck, late = warnings(p)
            if stuck:
                out.append(r(f"⚠️ {fa(stuck)} روزه توی «{esc(p['loc'])}» مونده"))
            if late:
                out.append(r(f"⏰ {fa(late)} روز از ثبت گذشته"))
        out.append(LINE)
    if not ps:
        out += [r("مرسوله‌ای در حال پیگیری نیست."), LINE]
    return "\n".join(out + [r("🕘 گزارش وضعیت مرسولات"), r(f"🗓 {now_line()}")])


def sweep(to="", prog=""):
    """Delete the chatter the Worker remembered (menus, questions, confirmations, old progress bars) so the chat keeps only the
    report, status changes and alerts. `to` limits it to one chat, `prog` is this run's own progress message, left for its final text."""
    keep = prog.split(":")[-1] if prog.startswith("tg:") else ""
    try:
        rows = requests.get(f"{WORKER}/api/junk", params={k: v for k, v in (("chat", to), ("keep", keep)) if v}, headers=AUTH, timeout=30).json()
    except Exception as e:
        print("sweep failed:", type(e).__name__)
        return 0
    by = {}
    for r in rows:
        if str(r["chat"]).lstrip("-").isdigit():  # Telegram chats only
            by.setdefault(int(r["chat"]), []).append(r["id"])
    for chat, ids in by.items():
        for i in range(0, len(ids), 100):  # deleteMessages takes at most 100 ids; gone or too-old ones are skipped by Telegram
            try:
                r = requests.post(f"https://api.telegram.org/bot{TG}/deleteMessages", json={"chat_id": chat, "message_ids": ids[i:i + 100]}, timeout=30)
                print("sweep:", chat, len(ids[i:i + 100]), r.status_code)
            except Exception as e:
                print("sweep failed:", type(e).__name__)
    return sum(map(len, by.values()))


def export(parcels, path="history/history.xlsx"):
    """All parcels (active + delivered) with their full timelines, two sheets."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "مرسوله‌ها"
    ws.sheet_view.rightToLeft = True
    ws.append(["کد رهگیری", "صاحب", "وضعیت", "آخرین وضعیت", "زمان آخرین وضعیت", "نامه‌رسان", "برچسب", "ثبت", "پایان", "تعداد مراحل"])
    ev = wb.create_sheet("مراحل")
    ev.sheet_view.rightToLeft = True
    ev.append(["کد رهگیری", "صاحب", "ردیف", "تاریخ", "ساعت", "وضعیت", "محل", "نامه‌رسان"])
    day = lambda ms: datetime.fromtimestamp(ms / 1000, tz=TEHRAN).strftime("%Y-%m-%d") if ms else ""  # Tehran dates, not UTC
    for p in sorted(parcels, key=lambda x: x.get("created", 0)):
        state = "منقضی" if p.get("expired") else "تحویل شد" if p.get("done") else "در حال پیگیری"
        evs = p.get("events") or []
        ws.append([p["code"], p.get("note", ""), state, p.get("status", ""), p.get("at", ""), (p.get("courier") or {}).get("name", ""), " ".join(p.get("tags") or []), day(p.get("created", 0)), day(p.get("doneAt", 0)), len(evs)])
        for e in evs:
            ev.append([p["code"], p.get("note", ""), int(e["index"]), e["date"], e["time"], e["status"], e.get("location", ""), (e.get("courier") or {}).get("name", "")])
    for sh in (ws, ev):
        sh.column_dimensions["A"].width = 28
        for c in "BCDEFGHIJ":
            sh.column_dimensions[c].width = 22
    os.makedirs(os.path.dirname(path), exist_ok=True)
    wb.save(path)
    return path


def send_file(to, path, caption):
    """Telegram gets the file itself. A Rubika chat (ids start with a letter) gets an honest note:
    file upload there is unverified, and the old raw-GitHub link never worked because the repo is private."""
    try:
        if to.lstrip("-").isdigit():
            with open(path, "rb") as f:
                r = requests.post(f"https://api.telegram.org/bot{TG}/sendDocument", data={"chat_id": to, "caption": caption}, files={"document": f}, timeout=60)
            if not r.ok:
                print("telegram document failed:", r.status_code)
        elif RUBIKA_TOKEN:
            requests.post(f"https://botapi.rubika.ir/v3/{RUBIKA_TOKEN}/sendMessage", json={"chat_id": to, "text": caption + "\n\n📄 فایل اکسل ساخته و در تاریخچه ذخیره شد. برای دریافت خودِ فایل، در تلگرام /export رو بزن."}, timeout=30)
    except Exception as e:  # type only: a requests error can embed the token URL
        print("send_file failed:", type(e).__name__)


ETA = 60  # seconds the progress bar takes to fill; the Worker passes t0 (ms) so queue time counts


def bar(f):
    n = round(f * 10)
    return "▰" * n + "▱" * (10 - n) + " " + fa(round(f * 100)) + "٪"


class Progress:
    """Edits the message the bot posted when the command was pressed: bar fills by elapsed time, then shows the result."""

    def __init__(self, ref, t0):
        self.ok = bool(ref)
        if self.ok:
            self.kind, self.chat, self.id = ref.split(":", 2)
            self.t0 = int(t0 or time.time() * 1000) / 1000
            self.stop = threading.Event()
            self.last = ""
            threading.Thread(target=self.loop, daemon=True).start()

    def edit(self, text):
        if text == self.last:
            return
        self.last = text
        try:
            if self.kind == "tg":
                r = requests.post(f"https://api.telegram.org/bot{TG}/editMessageText", json={"chat_id": int(self.chat), "message_id": int(self.id), "text": text, "parse_mode": "HTML"}, timeout=20)
            else:
                r = requests.post(f"https://botapi.rubika.ir/v3/{RUBIKA_TOKEN}/editMessageText", json={"chat_id": self.chat, "message_id": self.id, "text": html.unescape(re.sub(r"<[^>]+>", "", text))}, timeout=20)
            print("progress edit:", r.status_code)
        except Exception as e:
            print("progress edit failed:", type(e).__name__)

    def loop(self):
        while not self.stop.wait(4):
            self.edit(f"⏳ <b>در حال انجام…</b>\n\n{bar(min(0.95, (time.time() - self.t0) / ETA))}")

    def finish(self, text, drop=False):
        if self.ok:
            self.stop.set()
            time.sleep(0.2)
            if drop and self.kind == "tg":  # the result message already says it all: remove the bar
                try:
                    r = requests.post(f"https://api.telegram.org/bot{TG}/deleteMessage", json={"chat_id": int(self.chat), "message_id": int(self.id)}, timeout=20)
                    print("progress delete:", r.status_code)
                except Exception as e:
                    print("progress delete failed:", type(e).__name__)
                return
            self.edit(text)


def outcome(n, changed, failed, export=False):
    """Final text of the progress message: always say what happened, even when nothing did."""
    if export:
        return "✅ <b>فایل اکسل ساخته و فرستاده شد.</b>"
    if n == 0:
        return "ℹ️ <b>مرسوله‌ای برای چک نبود.</b>"
    if failed == n:
        return "⚠️ <b>چک انجام نشد؛</b> سرویس رهگیری جواب نداد. چند دقیقه بعد دوباره امتحان کن."
    t = f"✅ <b>{fa(n)} مرسوله چک شد</b> — " + (f"{fa(changed)} مورد تغییر داشت (پیام‌ها پایین‌ترن 👇)" if changed else "تغییر تازه‌ای نبود.")
    return t + (f"\n⚠️ {fa(failed)} مورد ناموفق بود؛ فردا دوباره چک می‌شه." if failed else "")


def main():
    pr = Progress(os.environ.get("PROG", ""), os.environ.get("T0", ""))
    try:
        n, changed, failed = run()
    except Exception:
        pr.finish("⚠️ <b>انجام نشد</b>؛ سرویس رهگیری جواب نداد. چند دقیقه بعد دوباره امتحان کن.")
        raise
    export = os.environ.get("EXPORT") == "1"
    # registration (only_new) and export: the new status message / file is the answer, so the bar goes away on success
    pr.finish(outcome(n, changed, failed, export), drop=export or (os.environ.get("ONLY_NEW") == "1" and n > 0 and failed == 0))


def run():
    env = os.environ.get
    only_new, force, code = env("ONLY_NEW") == "1", env("FORCE") == "1", env("CODE", "")
    report = env("REPORT") == "1" or env("EVENT") == "schedule"  # the daily run and the 📊 button both end with a summary
    force = force or env("REPORT") == "1"
    parcels = requests.get(f"{WORKER}/api/parcels", headers=AUTH, timeout=30).json()
    print(len(parcels), "active parcels, only_new =", only_new, "force =", force, "code =", code or "-")
    updates, finished, changed, seen, failed = [], False, [], [], 0

    def push(rows):
        """Save state back to the Worker. Never raises (type-only log: no token-bearing URLs);
        returns False so the caller can keep the rows for one end-of-run retry."""
        if not rows:
            return True
        try:
            r = requests.post(f"{WORKER}/api/update", headers=AUTH, json=rows, timeout=30)
            if r.ok:
                return True
            print("api/update failed:", r.status_code)
        except Exception as e:
            print("api/update failed:", type(e).__name__)
        return False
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
            failed += 1
            if only_new or force:  # someone is waiting on this lookup: show why it failed instead of a silent bar
                say(p["chat"], f"⚠️ استعلام <code>{esc(p['code'])}</code> ناموفق بود:\n<code>{esc(str(e)[:200])}</code>")
            if p["fails"] == 3:  # tell once, not every run
                say(p["chat"], f"⚠️ استعلام <code>{p['code']}</code> {esc(p['note'])} سه بار ناموفق بود؛ احتمالاً سرویس رهگیری مشکل داره و خودم دوباره تلاش می‌کنم.")
        else:
            schedule(p)
            if not p["done"]:
                for m in alerts(p):
                    say(p["chat"], m)
            if new:
                changed.append(p)
            if new:
                say(p["chat"], fmt(p, new))
            elif p.get("expired"):
                say(p["chat"], f"{RLM}⌛ <b>{esc(p['note'] or 'مرسوله')}</b>\n{RLM}🔢 <code>{p['code']}</code> · {carrier_tag(p)}\n\n{RLM}۹۰ روز گذشت و تحویل ثبت نشد؛ پیگیری متوقف شد و توی تاریخچه موند.")
            elif only_new:
                say(p["chat"], f"{RLM}📦 <b>{esc(p['note'] or 'مرسوله')}</b>\n{RLM}🔢 <code>{p['code']}</code> · {carrier_tag(p)}\n\n{RLM}هنوز رویدادی ثبت نشده؛ در چک بعدی پیگیری می‌شه.")
            finished = finished or p["done"]
        seen.append(p)
        print(p["code"], "-> last", p["last"], "done", p["done"], "fails", p["fails"])
        row = {k: p[k] for k in ("key", "last", "done", "fails", "status", "at", "events", "courier", "loc", "locSince", "stuckFor", "lateNotified", "created", "doneAt", "expired") if k in p}
        # save each parcel as soon as it is done: a crash or a failed send later in the run
        # must not lose this parcel's state and re-notify its changes on the next run
        if not push([row]):
            updates.append(row)
    if updates and not push(updates):  # one retry for whatever could not be saved inline
        print("warning:", len(updates), "parcel updates could not be saved")
    if report:
        for chat in sorted({p["chat"] for p in seen}, key=str):
            if not env("TO") or str(chat) == env("TO"):
                try:
                    say(chat, summary([p for p in seen if p["chat"] == chat], [p for p in changed if p["chat"] == chat]))
                except Exception as e:
                    print("summary failed:", type(e).__name__)
        if env("EVENT") == "schedule":  # the morning run also clears yesterday's chatter; a manual report leaves the menu you are using
            sweep(env("TO"), env("PROG"))
    if finished or env("EXPORT") == "1":  # refresh the downloadable history whenever something was delivered
        try:
            path = export(requests.get(f"{WORKER}/api/all", headers=AUTH, timeout=30).json())
            print("exported", path)
            if env("EXPORT") == "1" and env("TO"):
                send_file(env("TO"), path, "📥 خروجی اکسل مرسوله‌ها")
        except Exception as e:
            print("export failed:", type(e).__name__)
    return len(seen), len(changed), failed


if __name__ == "__main__":
    main()
