"""Spike: can GitHub Actions reach tracking.post.ir, and can we read its captcha?"""
import io
import os
import re
from urllib.parse import urljoin

import requests

URL = os.environ.get("PROBE_URL") or "https://tracking.post.ir/"
OUT = "out"
os.makedirs(OUT, exist_ok=True)
log = []


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    log.append(s)


def ocr(png: bytes) -> str:
    import ddddocr
    from PIL import Image, ImageOps

    im = Image.open(io.BytesIO(png)).convert("L")
    im = ImageOps.autocontrast(im.resize((im.width * 3, im.height * 3)))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return ddddocr.DdddOcr(show_ad=False, beta=True).classification(buf.getvalue())


s = requests.Session()
s.headers["User-Agent"] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
try:
    r = s.get(URL, timeout=30)
except Exception as e:
    say("BLOCKED/unreachable:", type(e).__name__, e)
    r = None

if r is not None:
    say("status", r.status_code, "| final url", r.url, "| bytes", len(r.content))
    open(f"{OUT}/index.html", "wb").write(r.content)
    html = r.content.decode("utf-8", "replace")
    if int(os.environ.get("PRINT_BODY") or 0):
        say("body:", html[: int(os.environ["PRINT_BODY"])])
    say("forms:", re.findall(r"<form[^>]*>", html, re.I))
    say("inputs:", re.findall(r"<input[^>]*>", html, re.I))
    say("imgs:", re.findall(r"<img[^>]*>", html, re.I))
    say("scripts:", re.findall(r"<script[^>]*src=[\"']([^\"']+)", html, re.I))
    say(
        "url-like strings in page:",
        sorted(set(re.findall(r"[\"']([^\"']*(?:captcha|ajax|api|\.aspx|\.ashx|\.php)[^\"']*)[\"']", html, re.I)))[:40],
    )
    # SPA sites keep their API calls in the JS bundles, so list endpoint-like strings from each one
    for i, src in enumerate(re.findall(r"<script[^>]*src=[\"']([^\"']+)", html, re.I)[:8]):
        try:
            js = s.get(urljoin(URL, src), timeout=30).text
        except Exception as e:
            say("script", src, "failed:", e)
            continue
        open(f"{OUT}/script{i}.js", "w").write(js)
        found = sorted(set(re.findall(r"[\"'](/?(?:api|v\d)/[^\"'\s]{2,80}|https?://[^\"'\s]{5,100})[\"']", js)))
        say("script", src, len(js), "bytes | endpoints:", found[:25])
    m = re.search(r"<img[^>]+src=[\"']([^\"']*captcha[^\"']*)", html, re.I)
    if m:
        c = s.get(urljoin(URL, m.group(1)), timeout=30)
        open(f"{OUT}/captcha.png", "wb").write(c.content)
        say("captcha", c.status_code, c.headers.get("content-type"), len(c.content), "bytes | OCR:", ocr(c.content))
    else:
        say("no captcha <img> in static HTML (likely loaded by JS: check scripts above)")

open(f"{OUT}/log.txt", "w").write("\n".join(log))
open(os.environ.get("GITHUB_STEP_SUMMARY", f"{OUT}/summary.md"), "a").write("```\n" + "\n".join(log) + "\n```\n")
