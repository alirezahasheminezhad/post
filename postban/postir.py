"""tracking.post.ir client (Iranian IP only): page -> captcha -> form post -> parse."""
import html, re, time
import requests
from direct import session

URL = "https://tracking.post.ir/search.aspx"
_ocr = None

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

def track(code, tries=6):
    err = "کپچا خوانده نشد"
    for n in range(tries):
        try:
            s = session()  # bypasses the VPN: post.ir needs the Iranian IP
            s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"
            url = f"{URL}?id={code}"
            r = s.get(url, timeout=40)
            r.raise_for_status()
            form = {}
            for tag in re.findall(r"<input[^>]*hidden[^>]*>", r.text):
                name = re.search(r"""name=["']([^"']+)""", tag)
                val = re.search(r"""value=["']([^"']*)""", tag)
                if name:
                    form[name[1]] = html.unescape(val[1]) if val else ""
            answer = solve(s.get(f"{URL}?captcha=1&t={int(time.time()*1000)}", headers={"Referer": url}, timeout=30).content)
            if len(answer) != 4:
                continue
            form.update(__EVENTTARGET="btnSearch", __EVENTARGUMENT="", txtbSearch=code, txtCaptcha=answer)
            r = s.post(url, data=form, headers={"Referer": url}, timeout=45)
            r.raise_for_status()
            events = parse(r.text)
            if events:
                return {"valid": True, "events": events}
            err = "نتیجه‌ای نیامد (کپچا رد شد یا کد داده ندارد)"
        except requests.RequestException as e:
            err = f"به post.ir وصل نشد (اینترنت یا kill switch فیلترشکن را بررسی کن) ({type(e).__name__})"
        time.sleep(2 + n)
    raise RuntimeError(err)
