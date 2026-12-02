"""Tipax lookup straight from tipaxco.com/tracking (an ASP.NET form; a contract number or a barcode needs no captcha).
Same contract as track.track: returns {"valid": bool, "events": [{index, date, time, status, location}], "parcel_info": [...]},
index 1 = oldest step (what check.py expects). A contract with several barcodes shows the first barcode's timeline."""
import html
import random
import re
import time

import requests

URL = "https://tipaxco.com/tracking"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "fa",
}
# result labels shown on the page (span ids end with these) -> readable key
INFO = (
    ("lblContractCode2", "شماره قرارداد"), ("lblBarcodeNo", "بارکد"), ("lblSenderCityName", "مبدا"), ("lblReceiverCityName", "مقصد"),
    ("lblSenderName", "نام فرستنده"), ("lblReceiverName", "نام گیرنده"), ("lblDispatchCount", "تعداد فقره"), ("lblWeight", "وزن"),
    ("lblPayType", "نوع پرداخت"), ("lblTotalCost", "هزینه نهایی (ریال)"),
)


def _pause(attempt: int) -> None:
    time.sleep(min(2 * attempt, 10) + random.uniform(0, 1))


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _hidden(page: str) -> dict:
    """Every hidden input of the page (__VIEWSTATE, the verification token, ...): the form must be posted back with them."""
    out = {}
    for m in re.finditer(r"<input[^>]*type=[\"']hidden[\"'][^>]*>", page, re.I):
        name = re.search(r"name=[\"']([^\"']+)[\"']", m[0])
        if name:
            val = re.search(r"value=[\"']([^\"']*)[\"']", m[0])
            out[name[1]] = html.unescape(val[1]) if val else ""
    return out


def parse(page: str):
    """Result page -> (events oldest-first, parcel_info list). No events means the lookup found nothing."""
    events = []
    for blk in page.split('fpoDateSpan">')[1:]:
        blk = blk.split("trackingImg")[0]  # the last step is followed by the rest of the page
        when = re.match(r"\s*(\d{4}/\d{2}/\d{2})\s+(\d{2}:\d{2}(?::\d{2})?)", blk)
        status = re.search(r'<span class="[^"]*State[^"]*">(.*?)</span>', blk, re.S)
        if not (when and status):
            continue
        text, loc = _text(status[1]), ""
        # Tipax words the last step "تحویل بسته به گیرنده"; check.py ends tracking on "تحویل به گیرنده" (a hand-over between couriers must not)
        text = text.replace("تحویل بسته به گیرنده", "تحویل به گیرنده", 1)
        extra = re.search(r'class="[^"]*StateR[^"]*">\s*<span>(.*?)</span>\s*<span>(.*?)</span>', blk, re.S)
        if extra:
            label, value = _text(extra[1]), _text(extra[2])
            if "شهر" in label or "نمایندگی" in label:
                loc = value  # city / agency of this step
            elif value:
                text += f" ({value})"  # e.g. the receiver's name on the delivery step
        events.append({"index": str(len(events) + 1), "date": when[1], "time": when[2], "status": text, "location": loc})
    info = []
    for sid, key in INFO:
        m = re.search(r'id="[^"]*_' + sid + r'"[^>]*>(.*?)</span>', page, re.S)
        if m and _text(m[1]):
            info.append({"key": key, "value": _text(m[1])})
    return events, info


def track(code: str, tries: int = 3) -> dict:
    err = "no answer"
    for attempt in range(1, tries + 1):
        try:
            s = requests.Session()
            s.headers.update(HEADERS)
            r = s.get(URL, timeout=30)
            if not r.ok:
                err = f"tipax form {r.status_code}"
                _pause(attempt)
                continue
            pre = re.search(r'name="([^"]*Tracking2600\$)_txtTRacking"', r.text)
            if not pre:  # the page layout changed
                err = "tipax tracking form not found"
                _pause(attempt)
                continue
            pre = pre[1]
            fields = {
                **_hidden(r.text),
                pre + "_rblType": "2" if code.isdigit() else "3",  # 2 = contract number (digits), 3 = barcode (PAST...)
                pre + "_txtTRacking": code,
                "__EVENTTARGET": pre + "_btnTracking",
                "__EVENTARGUMENT": "",
            }
            r = s.post(URL, data=fields, headers={"Referer": URL, "Origin": "https://tipaxco.com"}, timeout=60)
            if not r.ok:
                err = f"tipax {r.status_code}"
                _pause(attempt)
                continue
            events, info = parse(r.text)
            return {"valid": bool(events), "events": events, "parcel_info": info}
        except Exception as e:  # network or parsing errors cost one attempt, not the lookup
            err = f"{type(e).__name__}: {str(e)[:150]}"
            _pause(attempt)
    raise RuntimeError(err)


if __name__ == "__main__":
    import sys

    d = track(sys.argv[1])
    print(d["valid"], [(e["index"], e["date"], e["time"], e["status"], e["location"]) for e in d["events"]])
    print(d["parcel_info"])
