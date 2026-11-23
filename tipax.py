"""Tipax lookup through the radgir.app relay (no captcha). Same contract as track.track:
returns {"valid": bool, "events": [{index, date, time, status, location, courier}], "parcel_info": [...]}."""
import requests

from track import HEADERS, ROOTS, _pause

URL = ROOTS[0] + "/tipax/track"
# the browser sends these two and the relay may check them; the post lookup works without, this one is unverified
HDR = {**HEADERS, "Origin": ROOTS[0], "Referer": ROOTS[0] + "/tipax/", "Accept": "*/*"}


def track(code: str, tries: int = 3) -> dict:
    err = "no answer"
    for attempt in range(1, tries + 1):
        try:
            r = requests.post(URL, json={"trackingCode": code, "searchType": "contract"}, headers=HDR, timeout=60)
            d = r.json()
            data = d.get("data")
            if not r.ok or not d.get("success") or not isinstance(data, dict) or "events" not in data:
                err = f"tipax {r.status_code}: {str(d)[:150]}"
                _pause(attempt)
                continue
            evs = data["events"]
            # Tipax numbers its steps newest-first (1 = latest); check.py expects oldest = 1 and growing, so flip them
            data["events"] = [{**e, "index": str(len(evs) - int(e["index"]) + 1)} for e in evs]
            return data
        except Exception as e:  # network, JSON or key errors cost one attempt, not the lookup
            err = f"{type(e).__name__}: {str(e)[:150]}"
            _pause(attempt)
    raise RuntimeError(err)


if __name__ == "__main__":
    import sys

    d = track(sys.argv[1])
    print(d["valid"], [(e["index"], e["date"], e["time"], e["status"]) for e in d["events"]])
