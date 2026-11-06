"""Look up an Iran Post parcel via track.rahgir.app, which relays the post.ir captcha + lookup
(post.ir itself drops connections from non-Iranian IPs, so GitHub Actions cannot reach it)."""
import base64
import io
import sys

import requests

ROOT = "https://track.rahgir.app"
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
    base = None
    for attempt in range(1, tries + 1):
        # shortcut: tries both /post and the root since app.js uses root-relative paths; hardcode once known
        for b in [base] if base else [ROOT + "/post", ROOT]:
            r = s.get(f"{b}/get_captcha", timeout=30)
            if r.ok and "json" in r.headers.get("content-type", ""):
                base = b
                break
        else:
            raise RuntimeError(f"no captcha endpoint (last status {r.status_code})")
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
            f"{base}/track",
            json={"trackingCode": code, "captchaCode": guess, "captchaSession": c["session"]},
            timeout=60,
        ).json()
        if d.get("captcha_error"):
            continue
        if d.get("error"):
            raise RuntimeError(d["error"])
        d["data"]["attempts"] = attempt
        return d["data"]
    raise RuntimeError("captcha not solved")


if __name__ == "__main__":
    data = track(sys.argv[1])
    assert data["valid"] and data["events"], data
    last = max(data["events"], key=lambda e: int(e["index"]))
    print("attempts", data["attempts"], "| events", len(data["events"]))
    print("last:", last["index"], last["date"], last["time"], last["status"])
