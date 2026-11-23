"""Tipax lookup. Same contract as track.track: return {"valid": bool, "events": [{index, date, time, status, location}]}.
shortcut: no verified free Tipax source yet (tipaxco.com is Iran-only, the official omapi.tipax.ir needs a customer token),
so this raises until one is wired in; check.py counts it as a failed lookup and tells the chat after 3 failures."""


def track(code: str) -> dict:
    raise NotImplementedError("Tipax lookup source is not configured yet")
