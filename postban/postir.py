"""tracking.post.ir client (Iranian IP only): page -> captcha -> form post -> parse."""
import html, logging, os, re, time
from pathlib import Path
from direct import session

URL = "https://tracking.post.ir/search.aspx"
_ocr = None
log = logging.getLogger("postban")
DUMP = Path(os.environ.get("APPDATA", Path.home())) / "postban-last.html"

def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())

def parse(page):
    seg = page.partition('id="pnlResult"')[2].split('id="pnlVote"')[0]
    events, date = [], ""
    for part in re.split(r"""(?=<div class=['"](?:newtdheader|row newrowdata))""", seg):
        head = re.match(r"""<div class=['"]newtdheader[^>]*>(.*?)</div>""", part, re.S)
        if head:
            date = clean(head[1])
            continue
        c = [clean(x) for x in re.findall(r"""<div class=['"]newtddata[^>]*>(.*?)</div>""", part, re.S)]
        if len(c) >= 4 and c[0].isdigit():
            events.append({"index": int(c[0]), "date": date, "time": c[3], "status": c[1], "location": c[2]})
    return sorted(events, key=lambda e: e["index"])

def solve(png):
    global _ocr
    import ddddocr
    _ocr = _ocr or ddddocr.DdddOcr(show_ad=False, beta=True)
    return "".join(ch for ch in _ocr.classification(png) if ch.isdigit())

def track(code, tries=4):
    err = "کپچا خوانده نشد"
    for n in range(tries):
        bound = n % 2 == 0  # alternate: past the VPN, then the normal route, in case one of them hangs
        step = "آماده‌سازی مسیر"
        try:
            log.info("%s | تلاش %d/%d | مسیر %s", code, n + 1, tries, "کارت شبکه (دور زدن VPN)" if bound else "عادی سیستم")
            s = session(bound)
            s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"
            url = f"{URL}?id={code}"
            step = "باز کردن سایت پست"
            log.info(step)
            r = s.get(url, timeout=(10, 30))
            r.raise_for_status()
            form = {}
            for tag in re.findall(r"<input[^>]*hidden[^>]*>", r.text):
                name = re.search(r"""name=["']([^"']+)""", tag)
                val = re.search(r"""value=["']([^"']*)""", tag)
                if name:
                    form[name[1]] = html.unescape(val[1]) if val else ""
            step = "دریافت کپچا"
            log.info(step)
            png = s.get(f"{URL}?captcha=1&t={int(time.time()*1000)}", headers={"Referer": url}, timeout=(10, 30)).content
            step = "خواندن کپچا (بار اول کمی طول می‌کشد)"
            log.info(step)
            answer = solve(png)
            if len(answer) != 4:
                err = f"کپچا خوانده نشد ({len(answer)} رقم، {len(png)} بایت)"
                log.warning(err)
                continue
            form.update(__EVENTTARGET="btnSearch", __EVENTARGUMENT="", txtbSearch=code, txtCaptcha=answer)
            step = "ارسال فرم"
            log.info(step)
            r = s.post(url, data=form, headers={"Referer": url}, timeout=(10, 40))
            r.raise_for_status()
            events = parse(r.text)
            if events:
                log.info("%s | موفق: %d مرحله", code, len(events))
                return {"valid": True, "events": events}
            DUMP.write_text(r.text, "utf-8")
            alert = re.search(r"alert-(?:danger|warning)[^>]*>(.*?)</div>", r.text, re.S)
            err = clean(alert[1]) if alert else "نتیجه‌ای در صفحه پیدا نشد"
            log.warning("%s | %s (صفحه ذخیره شد: %s)", code, err, DUMP)
        except Exception as e:
            err = f"خطا در «{step}»: {type(e).__name__}"
            log.warning("%s | %s", err, str(e)[:200])
        time.sleep(2)
    raise RuntimeError(err)
