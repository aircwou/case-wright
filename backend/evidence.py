"""The evidence register: a numbered list of everything a case package rests on.

The case pipeline stores facts, figures (with the exact source wording), exhibits and the
case text, but nothing gave them stable identifiers. Posters, learning materials and Case
Arena challenges all need to cite where a claim comes from, so this module derives a
deterministic register (E1, E2, …) from the existing package. Nothing is stored: the same
package always yields the same register, so citations stay valid until the case is edited.
"""
from __future__ import annotations

import re


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9%.]+", " ", (s or "").lower()).strip()


def _illustrative(*texts: str) -> bool:
    return any("illustrative" in (t or "").lower() or "demo mode" in (t or "").lower() for t in texts)


def register(case: dict, pkg: dict) -> list[dict]:
    """Return [{id, kind, label, text, quote, origin, verified}] for a case package.

    kind: source | fact | figure | exhibit | case_text
    origin: documented (from the source) | illustrative (added by the case writer) | case (the case narrative)
    verified: for figures, whether the quoted wording really appears in the source text.
    """
    pkg = pkg or {}
    a, bp = pkg.get("analysis") or {}, pkg.get("blueprint") or {}
    nar, ex = pkg.get("narrative") or {}, pkg.get("exhibits") or {}
    src_norm = _norm(case.get("source_text") or "")
    out: list[dict] = []

    def add(kind, label, text, quote="", origin="documented", verified=None):
        out.append({"id": f"E{len(out) + 1}", "kind": kind, "label": label, "text": text, "quote": quote,
                    "origin": origin, "verified": verified})

    ref = case.get("source_ref") or ""
    add("source", "Original source", ref or "Source material provided by the professor",
        origin="illustrative" if pkg.get("demo") else "documented")
    for f in a.get("key_facts") or []:
        add("fact", "Key fact", f, origin="illustrative" if pkg.get("demo") else "documented")
    for f in a.get("figures") or []:
        q = f.get("source_quote", "")
        ill = _illustrative(q) or bool(pkg.get("demo"))
        verified = None if ill else bool(q) and _norm(q)[:80] in src_norm
        add("figure", f.get("label", "Figure"), f"{f.get('label', '')}: {f.get('value', '')}", q,
            "illustrative" if ill else "documented", verified)
    for i, e in enumerate(ex.get("exhibits") or [], 1):
        add("exhibit", f"Exhibit {i}", e.get("title", ""), e.get("source", ""),
            "illustrative" if _illustrative(e.get("source", ""), e.get("note", "")) else "documented")
    if nar.get("opening"):
        add("case_text", "Case opening", nar["opening"][:400], origin="case")
    for s in nar.get("sections") or []:
        add("case_text", f"Case section: {s.get('heading', '')}", (s.get("body") or "")[:400], origin="case")
    if nar.get("closing"):
        add("case_text", "The decision", nar["closing"][:400], origin="case")
    if bp.get("central_dilemma"):
        add("case_text", "Central dilemma (case design)", bp["central_dilemma"], origin="case")
    return out


def ids(reg: list[dict]) -> set[str]:
    return {e["id"] for e in reg}


def clean_refs(refs, reg_ids: set[str]) -> tuple[list[str], list[str]]:
    """Split cited ids into (valid, unknown). The AI is told to cite only register ids."""
    good, bad = [], []
    for r in refs or []:
        r = str(r).strip().upper()
        (good if r in reg_ids else bad).append(r)
    return list(dict.fromkeys(good)), bad


def brief(reg: list[dict], limit: int = 120) -> str:
    """Compact text form of the register to include in prompts."""
    lines = []
    for e in reg[:limit]:
        extra = f' (source wording: "{e["quote"][:160]}")' if e["quote"] and e["kind"] == "figure" else ""
        lines.append(f"[{e['id']}] {e['kind']}, {e['origin']}: {e['label']}: {e['text'][:300]}{extra}")
    return "\n".join(lines)


def case_classification(pkg: dict) -> str:
    """real | hypothetical | blended | disguised: how the case relates to real events."""
    if pkg.get("demo"):
        return "hypothetical"
    if (pkg.get("blueprint") or {}).get("organisation", {}).get("disguised"):
        return "disguised"
    if (pkg.get("quality") or {}).get("illustrative_elements"):
        return "blended"
    return "real"


# --------------------------------------------------------------------------- numeric consistency

_NUM = re.compile(r"(?<![A-Za-z])(\d{1,3}(?:[,\s]\d{3})+|\d+(?:\.\d+)?)")


def numbers_in(text: str) -> set[str]:
    """Numbers in a text, normalised (commas removed, trailing .0 dropped). Single digits are ignored."""
    out = set()
    for m in _NUM.findall(text or ""):
        n = re.sub(r"[,\s]", "", m)
        if n.endswith(".0"):
            n = n[:-2]
        if len(n.replace(".", "")) >= 2:
            out.add(n)
    return out


def case_numbers(case: dict, pkg: dict, include_teaching_note: bool = False) -> set[str]:
    """Every number that appears anywhere in the approved case material."""
    import json
    parts = {k: v for k, v in (pkg or {}).items() if k != "teaching_note" or include_teaching_note}
    return numbers_in(json.dumps(parts, ensure_ascii=False)) | numbers_in(case.get("source_text") or "")


def ngrams(text: str, n: int = 8) -> set[tuple]:
    words = _norm(text).split()
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}
