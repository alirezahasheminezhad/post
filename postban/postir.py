"""tracking.post.ir client (Iranian IP only): home page -> SVG captcha -> search POST -> parse."""
import html, logging, os, re, threading, time
from pathlib import Path
from direct import session

URL = "https://tracking.post.ir"
MONTHS = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()
log = logging.getLogger("postban")
DUMP = Path(os.environ.get("APPDATA", Path.home())) / "postban-last.html"
# the app and the local API call this from two threads, and direct.py keeps the chosen IP in a global
_lock = threading.Lock()

def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())

def when(e):
    """Sort key for 'یکشنبه 22 آذر ماه 1405' + '08:23'."""
    m = re.search(r"(\d+)\s+(\S+)\s+(?:ماه\s+)?(\d{4})", e["date"])
    if not m or m[2] not in MONTHS:
        raise ValueError(f"تاریخ ناشناخته: {e['date']!r}")
    return int(m[3]), MONTHS.index(m[2]), int(m[1]), e["time"].zfill(5)

def courier(block):
    tag = re.search(r"<button[^>]*show-postman[^>]*>", block)
    if not tag:
        return None
    a = {k: html.unescape(v) for k, v in re.findall(r'data-([\w-]+)="([^"]*)"', tag[0])}
    return {"fields": [{"key": "نام نامه‌رسان", "value": a.get("fullname", "")}],
            "images": [f"{URL}/Site/PostmanImage?uid={a.get('user-id', '')}&pid={a.get('postnode-id', '')}"]}

def parse(page):
    events = []
    # only the per-stage groups: the list view after them repeats the same events
    seg = page.split('id="listView"')[0]
    for item in re.split(r'<div class="event-item', seg)[1:]:
        title = re.search(r'<div class="event-title">(.*?)(?:<button|</div>)', item, re.S)
        meta = dict(re.findall(r'<i class="fas (fa-clock|fa-location-dot)"[^>]*></i>(.*?)</span>', item, re.S))
        date, sep, at = clean(meta.get("fa-clock", "")).rpartition(" - ")
        if not title or not sep:
            continue
        e = {"date": date, "time": at, "status": clean(title[1]), "location": clean(meta.get("fa-location-dot", ""))}
        c = courier(item)
        if c:
            e["courier"] = c
        events.append(e)
    events = sorted(reversed(events), key=when)  # the page lists newest first inside each stage
    return [{"index": i, **e} for i, e in enumerate(events, 1)]

def solve(svg):
    """The captcha is an SVG with one <text> element per digit."""
    found = re.findall(r"<text[^>]*?\bx=['\"](\d+)['\"][^>]*>\s*(\d)\s*</text>", svg)
    return "".join(d for _, d in sorted(found, key=lambda f: int(f[0])))

def message(r):
    try:
        return r.json().get("message") or r.json().get("redirectUrl") or ""
    except (ValueError, AttributeError):
        alert = re.search(r'(?:notice--danger|alert-danger|alert-warning)[^>]*>(.*?)</div>', r.text, re.S)
        return clean(alert[1]) if alert else ""

def track(code, tries=4):
    with _lock:
        return _track(code, tries)

def _track(code, tries):
    err = "کد امنیتی خوانده نشد"
    for n in range(tries):
        bound = n % 2 == 0  # alternate: past the VPN, then the normal route, in case one of them hangs
        step = "آماده‌سازی مسیر"
        try:
            log.info("%s | تلاش %d/%d | مسیر %s", code, n + 1, tries, "کارت شبکه (دور زدن VPN)" if bound else "عادی سیستم")
            s = session(bound)
            s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"
            step = "باز کردن سایت پست"
            r = s.get(URL + "/", timeout=(10, 30))
            r.raise_for_status()
            token = re.search(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', r.text)
            if not token:
                err = "ساختار سایت پست عوض شده (توکن فرم پیدا نشد)"
                DUMP.write_text(r.text, "utf-8")
                log.warning(err)
                continue
            step = "دریافت کد امنیتی"
            r = s.get(f"{URL}/Site/CaptchaImage?t={int(time.time() * 1000)}", headers={"Referer": URL + "/"}, timeout=(10, 30))
            r.raise_for_status()
            answer = solve(r.text)
            if len(answer) != 4:
                err = f"کد امنیتی خوانده نشد ({len(answer)} رقم)"
                log.warning(err)
                continue
            step = "ارسال جستجو"
            r = s.post(URL + "/New", data={"ParcelCode": code, "Captcha": answer}, timeout=(10, 40), headers={
                "Referer": URL + "/", "X-Requested-With": "XMLHttpRequest", "RequestVerificationToken": html.unescape(token[1])})
            events = parse(r.text) if r.ok else []
            if events:
                log.info("%s | موفق: %d مرحله", code, len(events))
                return {"valid": True, "renumber": True, "events": events}
            DUMP.write_text(r.text, "utf-8")
            err = message(r) or (f"خطای سایت پست: {r.status_code}" if not r.ok else "نتیجه‌ای در صفحه پیدا نشد")
            log.warning("%s | %s (پاسخ ذخیره شد: %s)", code, err, DUMP)
        except Exception as e:
            err = f"خطا در «{step}»: {type(e).__name__}"
            log.warning("%s | %s", err, str(e)[:200])
        time.sleep(2)
    raise RuntimeError(err)
