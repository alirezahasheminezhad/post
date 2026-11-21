"""Look up an Iran Post parcel via radgir.app (formerly track.rahgir.app), which relays the post.ir captcha + lookup
(post.ir itself drops connections from non-Iranian IPs, so GitHub Actions cannot reach it)."""
import base64
import io
import random
import sys
import time

import requests

# shortcut: the new host layout is unverified (rahgir.app moved to radgir.app), so try both; drop the loser once one is confirmed
ROOTS = ["https://track.radgir.app", "https://radgir.app"]
ROOT = ROOTS[0]
BASE = ROOT + "/post"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}
_ocr = None


def solve(png: bytes) -> str:
    global _ocr
    import ddddocr
    from PIL import Image, ImageOps

    _ocr = _ocr or ddddocr.DdddOcr(show_ad=False, beta=True)
    im = Image.open(io.BytesIO(png)).convert("L")
    im = ImageOps.autocontrast(im.resize((im.width * 3, im.height * 3)))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "".join(c for c in _ocr.classification(buf.getvalue()) if c.isdigit())


def _pause(attempt: int) -> None:
    """Back off between attempts: grows with the attempt count, with jitter so parallel runs don't sync up."""
    time.sleep(min(2 * attempt, 10) + random.uniform(0, 1))


def _pick_root(s: requests.Session) -> None:
    """Use the first host whose get_captcha answers with JSON."""
    global ROOT, BASE
    for root in ROOTS:
        try:
            if s.get(f"{root}/post/get_captcha", timeout=20).json().get("image"):
                ROOT, BASE = root, root + "/post"
                return
        except Exception:
            continue


def track(code: str, tries: int = 8) -> dict:
    s = requests.Session()
    s.headers.update(HEADERS)
    _pick_root(s)
    err = "captcha not solved"
    for attempt in range(1, tries + 1):
        # the whole attempt is guarded: a malformed JSON body, a dropped image download or a
        # failed POST are the same kind of transient relay failure as a failed captcha GET,
        # so they must cost one attempt, not the whole lookup
        try:
            r = s.get(f"{BASE}/get_captcha", timeout=30)
            if not r.ok:  # e.g. rahgir's own server timing out against post.ir: HTTP 500 + the reason
                err = f"get_captcha {r.status_code}: {r.text[:150]}"
                _pause(attempt)
                continue
            c = r.json()
            img, session = c.get("image"), c.get("session")
            if not img or not session:
                err = "captcha payload missing image/session"
                _pause(attempt)
                continue
            if img.startswith("data:"):
                png = base64.b64decode(img.split(",", 1)[1])
            else:
                png = s.get(img if img.startswith("http") else ROOT + img, timeout=30).content
            guess = solve(png)
            if len(guess) != 4:
                err = f"captcha OCR read {len(guess)} digits"
                continue
            d = s.post(
                f"{BASE}/track",
                json={"trackingCode": code, "captchaCode": guess, "captchaSession": session},
                timeout=60,
            ).json()
            if d.get("error"):  # wrong captcha, or post.ir timing out behind rahgir: retry with a fresh captcha
                err = str(d["error"])
                _pause(attempt)
                continue
            data = d.get("data")
            if not isinstance(data, dict) or "events" not in data:
                err = "track payload missing data/events"
                _pause(attempt)
                continue
            data["attempts"] = attempt
            return data
        except Exception as e:  # requests errors, JSON errors, OCR errors: one attempt, not the lookup
            err = f"{type(e).__name__}: {str(e)[:150]}"
            _pause(attempt)
            continue
    raise RuntimeError(err)


if __name__ == "__main__":
    data = track(sys.argv[1])
    assert data["valid"] and data["events"], data
    last = max(data["events"], key=lambda e: int(e["index"]))
    print("attempts", data["attempts"], "| events", len(data["events"]))
    print("last:", last["index"], last["date"], last["time"], last["status"])
    import json
    print("parcel_info:", json.dumps(data["parcel_info"], ensure_ascii=False)[:2500])
