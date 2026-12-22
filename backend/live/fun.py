"""Playful marks a host can put on a player (quiz) or team (arena): a stamp beside the name, a funny stand-in name on the
big screen, and a one-off meme card. The host decides every time; the software only suggests names that look unusual.
Pictures are Microsoft Fluent Emoji (MIT licence, see frontend/shared/fun/LICENSE-fluent-emoji.txt). Nothing here
touches a score."""
from __future__ import annotations

import hashlib
import re

from ..core import db

IMG = "/static/shared/fun/"
CARD_SECONDS = 14      # how long a meme card stays "new" for a screen that polls

# Each mark is a screen format the class already knows (a wanted poster, TV breaking news, a marksheet...). The look is drawn
# in the browser (frontend/shared/fun.js); here only the short label on the stamp and the caption.
STAMPS = {
    "wanted":    {"label": "Wanted poster",     "pill": "WANTED",       "caption": "{name} is wanted for crimes against naming."},
    "breaking":  {"label": "Breaking news",     "pill": "BREAKING",     "caption": "{name} spotted on the leaderboard. Experts shocked."},
    "marksheet": {"label": "Marksheet",         "pill": "RESULT: FAIL", "caption": "{name}: creativity 100, seriousness 0."},
    "fir":       {"label": "FIR 420",           "pill": "FIR 420",      "caption": "{name} pakda gaya."},
    "forward":   {"label": "WhatsApp forward",  "pill": "FORWARDED",    "caption": "{name} ne naam badal liya! Share karo 10 logon ko."},
    "award":     {"label": "Sasta Naam Award",  "pill": "AWARD",        "caption": "Sasta Naam Award goes to {name}."},
    "mummy":     {"label": "Mummy calling",     "pill": "MUMMY CALLING", "caption": "Mummy: {name}?! Yeh kya naam hai beta?"},
    "idcard":    {"label": "ID card",           "pill": "ID NOT FOUND", "caption": "{name}: real naam not found."},
}
KEEP = {"label": "Theek hai", "pill": "THEEK HAI", "caption": "Theek hai {name}, is baar chalega."}   # "okay, fine"

RENAMES = ["Backbencher No. 7", "Gol Gappa", "Sharmaji ka Beta", "Chai Biscuit", "Roll Number Aloo", "Pappu Pass Ho Gaya",
           "Topper (Not)", "Bunk Master", "Last Bench Legend", "Samosa Singh", "Jugaad Kumar", "Attendance Chor",
           "Mr. Maybe", "Ms. Probably", "Professor Potato", "Captain Guesswork", "The Nameless Wonder", "Dr. Plot Twist",
           "Agent Mystery", "Chief Overthinker"]

CUSTOM_DIR = "frontend/shared/fun/custom"      # the host's own meme images: see stamps.json there


def custom(root=None) -> dict:
    """Memes the host added: a stamps.json next to the pictures, [{"id","file","label","caption"}]. Whoever adds a picture is
    responsible for having the right to use it. Bad entries are ignored."""
    import json
    from pathlib import Path
    root = Path(root) if root else Path(__file__).resolve().parents[2] / CUSTOM_DIR
    try:
        items = json.loads((root / "stamps.json").read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        i, f = str(it.get("id", "")), str(it.get("file", ""))
        if re.fullmatch(r"[a-z0-9_-]{1,20}", i) and re.fullmatch(r"[\w.-]{1,60}\.(png|jpg|jpeg|gif|webp|svg)", f) \
                and (root / f).is_file() and i not in STAMPS and i != "keep":
            out[i] = {"img": "custom/" + f, "label": str(it.get("label") or i)[:40], "pill": str(it.get("label") or i)[:20].upper(),
                      "caption": str(it.get("caption") or "{name}")[:120]}
    return out


def all_stamps() -> dict:
    return {**STAMPS, **custom()}


def listing() -> list[dict]:
    return [{"id": k, "label": v["label"], "pill": v["pill"], "caption": v["caption"], **({"img": IMG + v["img"]} if v.get("img") else {})}
            for k, v in all_stamps().items()]


_WORDS = {"mario", "luigi", "pikachu", "naruto", "sasuke", "goku", "vegeta", "batman", "joker", "spiderman", "ironman",
          "thanos", "deadpool", "sonic", "luffy", "zoro", "kratos", "shrek", "elsa", "minecraft", "herobrine", "steve",
          "amogus", "sus", "impostor", "imposter", "among us", "fortnite", "pubg", "freefire", "roblox", "noob", "pro",
          "gamer", "bot", "test", "asdf", "qwerty", "hello", "hi", "abc", "xyz", "anonymous", "unknown", "none", "null",
          "voldemort", "harry potter", "hulk", "thor", "yoda", "pokemon", "doraemon", "shinchan", "tom", "jerry"}


def suggest(name: str) -> bool:
    """True when a name looks unusual: no letters, one repeated character, or a well-known character or filler word.
    A hint for the host, never an action: a name like "Mario" is harmless in a classroom."""
    n = re.sub(r"\s+", " ", str(name or "")).strip().lower()
    if not n:
        return False
    letters = re.sub(r"[^a-z\u00c0-\u024f\u0370-\u1fff\u0900-\u097f]", "", n)
    if not letters:
        return True
    if len(n) >= 3 and len(set(n.replace(" ", ""))) == 1:
        return True
    plain = re.sub(r"[^a-z ]", "", re.sub(r"\d+", "", n)).strip()
    return plain in _WORDS or re.fullmatch(r"x+ *[a-z]*x+", plain or "-") is not None


def parse(raw) -> dict:
    d = db.loads(raw, {}) if raw else {}
    return d if isinstance(d, dict) else {}


def shown(name: str, fun: dict) -> str:
    """The name screens show. A stand-in always carries the real name, so everyone knows who it was given to."""
    return f"{fun['rename']} (ex-{name})" if fun.get("rename") else name


def _stamp(fun: dict) -> dict | None:
    sid = fun.get("stamp")
    if sid == "keep":
        return KEEP
    return all_stamps().get(sid)


def public(name: str, fun: dict) -> dict | None:
    """What a screen or phone may show next to the name."""
    st = _stamp(fun)
    if not st:
        return None
    out = {"stamp": fun.get("stamp"), "label": st["label"], "pill": st["pill"]}
    if st.get("img"):
        out["img"] = IMG + st["img"]
    return out


def card(name: str, fun: dict, now: float) -> dict | None:
    """The meme card, only while it is new. The browser draws it from its kind."""
    at = fun.get("card_at")
    st = _stamp(fun) or STAMPS["fir"]
    if not at or now - float(at) > CARD_SECONDS or now < float(at) - 1:
        return None
    n = shown(name, fun)
    out = {"id": str(at), "kind": fun.get("stamp") if _stamp(fun) else "fir", "name": n, "caption": st["caption"].replace("{name}", n)}
    if st.get("img"):
        out["img"] = IMG + st["img"]
    return out


GALLERY_MAX = 12
AFTER_END = 600       # fun options stay available this many seconds after the game ends


def left_after_end(finished: bool, ended_at, now: float) -> int | None:
    """Seconds the fun options stay open after the game ended (0 once closed), or None while the game is still running."""
    if not finished:
        return None
    return max(0, int(AFTER_END - (now - float(ended_at or 0))))


def gallery(rows: list[tuple[str, dict]]) -> list[dict]:
    """Everyone the host has marked, oldest mark first, for the projector's gallery wall."""
    marked = [(n, f) for n, f in rows if f and (_stamp(f) or f.get("rename"))]
    marked.sort(key=lambda r: float(r[1].get("at") or 0))
    out = []
    for n, f in marked[:GALLERY_MAX]:
        st = _stamp(f)
        shown_name = shown(n, f)
        item = {"name": shown_name, "kind": f.get("stamp") if st else "idcard", "pill": (st or {"pill": "RENAMED"})["pill"],
                "caption": (st or STAMPS["idcard"])["caption"].replace("{name}", shown_name)}
        if st and st.get("img"):
            item["img"] = IMG + st["img"]
        out.append(item)
    return out


def newest_card(rows: list[tuple[str, dict]], now: float) -> dict | None:
    cards = [c for n, f in rows if f and (c := card(n, f, now))]
    return max(cards, key=lambda c: float(c["id"])) if cards else None


def _pick_rename(key: str, taken: set[str]) -> str:
    start = int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(RENAMES)
    for i in range(len(RENAMES)):
        cand = RENAMES[(start + i) % len(RENAMES)]
        if cand.lower() not in taken:
            return cand
    return RENAMES[start]


def change(current: dict, key: str, now: float, *, stamp: str | None, rename: bool, card_now: bool, clear: bool,
           taken: set[str] | None = None) -> dict:
    """The new mark after one host click. Returns {} to clear it."""
    if clear:
        return {}
    out = dict(current)
    if stamp is not None:
        if stamp == "":
            out.pop("stamp", None)
        elif stamp in all_stamps() or stamp == "keep":
            out["stamp"] = stamp
    if rename:
        out["rename"] = _pick_rename(key, {t.lower() for t in (taken or set())})
    if card_now:
        out.setdefault("stamp", "fir")
        out["card_at"] = now
    if out and "at" not in out:
        out["at"] = now
    return {k: v for k, v in out.items() if v}
