"""Optional learning materials made from a finished case: what the AI is asked for and what is accepted.

Each kind is one call to the model, so that they succeed or fail separately. The case package is
the only source and is never changed.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import ai, llm
from .schemas import CARDS_SCHEMA, CLASSROOM_SCHEMA, ROLEPLAY_SCHEMA

KINDS = {"cards": "Study cards", "roleplay": "Role-play", "classroom": "Classroom materials"}
CARD_TYPES = ("concept", "fact", "framework", "question", "scenario", "critical_thinking", "application", "takeaway")
MIN_CARDS = 8

SYSTEM = """You are an experienced teaching-case instructor who turns a finished case into learning materials.

Principles you always follow:
- Everything is built on this case and its learning objectives. No general quiz questions that could be asked \
without reading it.
- Facts and figures must match the case and exhibits. When you add anything that is not in them, such as a \
character's private motive, it must be consistent with them and say that it is illustrative.
- Never reveal or imply a single "right" answer to the case decision.
- Favour understanding, judgement and application over recall.
- Write in the case's language, at the level of the stated audience.
"""

PROMPTS = {
    "cards": f"""Write 20 to 30 study cards a student can revise from. `type` is one of: {', '.join(CARD_TYPES)}; \
use a good mix of them. `front` is a term, question or situation; `back` is the answer or explanation, in at \
most 80 words. A card on a general theory or framework must also say how it applies to this case. `basis` is \
the one entry from <references> that the card draws on, copied exactly.""",
    "roleplay": """Design a role-play that fits in {minutes} minutes. Give 3 to 6 roles with conflicting interests, \
taken from the protagonist and stakeholders. `public_context` is what everyone knows about the role; \
`private_brief` is only for the person playing it; each role has its own objectives and constraints. Include \
the decision the group must reach, the points of conflict, discussion prompts, a timed flow, guidance for the \
instructor, debrief questions and evaluation criteria.""",
    "classroom": """Design materials for an interactive session of {minutes} minutes: 4 to 6 activities of \
different types (discussion, group exercise, debate, decision challenge, case analysis, problem solving), each \
with its objective, timing, instructions, prompts and `guidance` for the instructor; a quiz of 6 to 10 \
multiple-choice questions with 3 or 4 `choices`, where `answer` is the position of the correct choice counting \
from 0 and `basis` is the one entry from <references> it draws on; and 3 to 5 reflection questions. Quiz \
questions test understanding of the case, never which option the protagonist should choose.""",
}

SCHEMAS = {"cards": CARDS_SCHEMA, "roleplay": ROLEPLAY_SCHEMA, "classroom": CLASSROOM_SCHEMA}
PARTS = ("blueprint", "narrative", "exhibits", "teaching_note")


def source_hash(package: dict) -> str:
    """Changes when the case does, so that materials made from an earlier text can be flagged."""
    text = json.dumps({k: package.get(k) for k in PARTS}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def references(package: dict) -> list[str]:
    """The places in the case that a card or quiz question can point to."""
    narrative = package.get("narrative") or {}
    exhibits = package.get("exhibits") or {}
    headings = [str(s.get("heading", "")).strip() for s in narrative.get("sections", [])]
    numbers = [f"Exhibit {n}" for n in range(1, len(exhibits.get("exhibits", [])) + 1)]
    return ["Opening", *filter(None, headings), "The decision", *numbers, "Stakeholders"]


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def _reference(basis: str, refs: list[str]) -> str:
    """The reference meant by `basis` ("Exhibit 2: Revenue" is Exhibit 2), or ""."""
    wanted = _plain(basis) + " "
    return next((r for r in sorted(refs, key=len, reverse=True) if wanted.startswith(_plain(r) + " ")), "")


def problems(kind: str, data: dict, refs: list[str]) -> list[str]:
    """Why a reply of the right shape still can't be used. Field names only: this may be logged."""
    out: list[str] = []

    def need(item: dict, where: str, *names: str) -> None:
        for name in names:
            value = item.get(name)
            if not value or (isinstance(value, str) and not value.strip()):
                out.append(f"{where}.{name} is empty")

    def timed(items: list, where: str) -> None:
        out.extend(f"{where}[{i}].minutes must be more than 0" for i, x in enumerate(items) if x["minutes"] <= 0)

    def based(items: list, where: str) -> None:
        lost = sum(not _reference(x["basis"], refs) for x in items)
        if lost > len(items) // 5:  # a stray one is blanked; many mean the reply ignored the case
            out.append(f"{where}[].basis must be copied from the references")

    if kind == "cards":
        cards = data["cards"]
        if len(cards) < MIN_CARDS:
            out.append(f"reply.cards needs at least {MIN_CARDS} cards")
        for i, c in enumerate(cards):
            need(c, f"reply.cards[{i}]", "front", "back")
            if _plain(c["type"]).replace(" ", "_") not in CARD_TYPES:
                out.append(f"reply.cards[{i}].type must be one of: {', '.join(CARD_TYPES)}")
        based(cards, "reply.cards")
    elif kind == "roleplay":
        need(data, "reply", "title", "scenario", "learning_objectives", "flow", "debrief_questions", "evaluation",
             "instructor_guidance")
        if len(data["roles"]) < 2:
            out.append("reply.roles needs at least 2 roles")
        for i, role in enumerate(data["roles"]):
            need(role, f"reply.roles[{i}]", "name", "public_context", "private_brief", "objectives")
        timed(data["flow"], "reply.flow")
    else:
        need(data, "reply", "reflection_questions")
        if len(data["activities"]) < 2:
            out.append("reply.activities needs at least 2 activities")
        for i, a in enumerate(data["activities"]):
            need(a, f"reply.activities[{i}]", "title", "instructions")
        timed(data["activities"], "reply.activities")
        if len(data["quiz"]) < 3:
            out.append("reply.quiz needs at least 3 questions")
        for i, q in enumerate(data["quiz"]):
            need(q, f"reply.quiz[{i}]", "question", "explanation")
            if not 2 <= len(q["choices"]) <= 6 or not 0 <= q["answer"] < len(q["choices"]):
                out.append(f"reply.quiz[{i}] needs 2 to 6 choices and an answer that is one of them")
        based(data["quiz"], "reply.quiz")
    return out


def tidy(kind: str, data: dict, refs: list[str]) -> dict:
    """Spell card types and references one way."""
    for c in data.get("cards", []):
        c["type"] = _plain(c["type"]).replace(" ", "_")
    for item in data.get("cards", []) + data.get("quiz", []):
        item["basis"] = _reference(item["basis"], refs)
    return data


def generate(kind: str, package: dict, ctx: dict) -> dict:
    # Students see study cards, so the teaching note's model answers are not given to their writer.
    parts = PARTS[:3] if kind == "cards" else PARTS
    refs = references(package)
    user = f"""{PROMPTS[kind].replace('{minutes}', str(ai.session_minutes(ctx)))}

<case>
{json.dumps({k: package.get(k) for k in parts}, ensure_ascii=False)}
</case>

<references>
{json.dumps(refs, ensure_ascii=False)}
</references>

Teaching context:
{ai._ctx_block(ctx)}"""
    data = llm.call_json(SYSTEM, user, SCHEMAS[kind], job="drafting", effort="medium", max_tokens=32000,
                         check=lambda d: problems(kind, d, refs))
    return tidy(kind, data, refs)
