"""Look up an Iran Post parcel via track.rahgir.app, which relays the post.ir captcha + lookup
(post.ir itself drops connections from non-Iranian IPs, so GitHub Actions cannot reach it)."""
import base64
import io
import sys
import time

import requests

ROOT = "https://track.rahgir.app"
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


def track(code: str, tries: int = 8) -> dict:
    s = requests.Session()
    s.headers.update(HEADERS)
    err = "captcha not solved"
    for attempt in range(1, tries + 1):
        try:
            r = s.get(f"{BASE}/get_captcha", timeout=30)
        except requests.RequestException as e:  # connect timeouts happen too
            err = f"get_captcha {type(e).__name__}"
            time.sleep(3)
            continue
        if not r.ok:  # e.g. rahgir's own server timing out against post.ir: HTTP 500 + the reason
            err = f"get_captcha {r.status_code}: {r.text[:150]}"
            time.sleep(3)
            continue
        c = r.json()
        img = c["image"]
        if img.startswith("data:"):
            png = base64.b64decode(img.split(",", 1)[1])
        else:
            png = s.get(img if img.startswith("http") else ROOT + img, timeout=30).content
        guess = solve(png)
        if len(guess) != 4:
            continue
        d = s.post(
            f"{BASE}/track",
            json={"trackingCode": code, "captchaCode": guess, "captchaSession": c["session"]},
            timeout=60,
        ).json()
        if d.get("error"):  # wrong captcha, or post.ir timing out behind rahgir: pause, retry with a fresh captcha
            err = d["error"]
            time.sleep(3)
            continue
        d["data"]["attempts"] = attempt
        return d["data"]
    raise RuntimeError(err)


if __name__ == "__main__":
    data = track(sys.argv[1])
    assert data["valid"] and data["events"], data
    last = max(data["events"], key=lambda e: int(e["index"]))
    print("attempts", data["attempts"], "| events", len(data["events"]))
    print("last:", last["index"], last["date"], last["time"], last["status"])
    import json
    print("data keys:", [k for k in data if k != "events"])
    print("raw events:", json.dumps(data["events"], ensure_ascii=False)[:3500])
