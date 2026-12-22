"""Optional learning materials made from a finished case: what the AI is asked for and what is accepted.

Each kind is one call to the model, so that they succeed or fail separately. The case package is
the only source and is never changed.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import ai
from ..ai_services import llm
from .schemas import CARDS_SCHEMA, CLASSROOM_SCHEMA, INFOGRAPHIC_SCHEMA, ROLEPLAY_SCHEMA, SNAPSHOT_SCHEMA

KINDS = {"cards": "Study cards", "roleplay": "Role-play", "classroom": "Classroom materials",
         "infographic": "Infographic", "snapshot": "Case overview"}
CARD_TYPES = ("concept", "fact", "framework", "question", "scenario", "critical_thinking", "application", "takeaway")
MIN_CARDS = 8
# The blocks of the poster, in the order they are drawn: central question (the header), company snapshot, background,
# current situation, central problem, key facts, stakeholders, key challenges, choices and trade-offs, constraints,
# the students' challenge and the expected output. `chart` is an extra for when the case has a series of numbers.
PANEL_TYPES = ("snapshot", "timeline", "situation", "problem", "figures", "chart", "stakeholders", "challenges",
               "options", "constraints", "task", "output")
ONE_ITEM = ("problem", "task")  # a statement, not a list
MIN_PANELS = 3
MAX_ITEMS = 6
MIN_FACTS = 3
MAX_FACTS = 8
_NUMBER = re.compile(r"\d+(?:\.\d+)?")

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
    "infographic": """Plan a one-page poster that lets a student see the whole case at a glance and know what is \
asked of them. It must work for any subject, so write in plain, neutral terms. Students will choose which blocks \
to show, so give one `panel` for each `type` below that the case has material for. Every item has a `label`, a \
`value` and a `detail`; use the fields as described and leave the others empty.
- `snapshot` (3 to 6 items): what the organisation is: label is the aspect (such as industry, size, market, \
offer), value is the short answer.
- `timeline` (3 to 6 items): background and milestones leading to now: label is the date or period, detail what \
happened.
- `situation` (3 to 5 items): what is happening now and what has changed: label is a short point, detail one line.
- `problem` (exactly 1 item): the central dilemma facing the decision maker: label is a short heading, detail the \
dilemma in one or two sentences, without answering it.
- `figures` (3 to 6 items): key numbers: label, value such as "18%", detail one short note.
- `chart` (3 to 6 items): values of ONE measure in ONE unit: label, value as a plain number without unit or commas, \
detail empty; name the unit in the panel title. Leave it out if the case has no such series.
- `stakeholders` (3 to 6 items): label is who, detail what they want.
- `challenges` (3 to 5 items): the connected problems and tensions underneath: label a short point, detail one line.
- `options` (2 to 4 items): the realistic alternatives: label names the option, detail its main advantage and its \
main risk.
- `constraints` (3 to 5 items): what limits the decision (money, time, people, competition, capabilities, rules, \
or whatever applies): label the kind of limit, detail the specifics.
- `task` (exactly 1 item): the students' challenge: label "Your challenge", detail a clear assignment asking \
them to take the decision maker's position and propose a practical way forward. Never hint at which option is \
best.
- `output` (2 to 5 items): what students must present, chosen to suit the case and the teaching context (for \
example a recommendation, its justification, an implementation plan, a budget or measures of success): label the \
item, detail what it should contain.
`question` is one thought-provoking question that captures the dilemma. `takeaway` is one sentence stating the \
decision to be made, without answering it. Use only numbers that appear in the case or exhibits: never \
calculate, round or estimate new ones. Leave out a panel the case has no material for. Keep labels under 40 \
characters and details under 160.""",
    "snapshot": """Write a one-page overview a student can read in about three minutes, before or after reading the \
full case. It guides the student into the case and never replaces it. `situation` is 3 to 4 plain sentences on \
who the organisation is and what has happened. `decision` says who must decide what, by when, and the main \
tension, in 2 or 3 sentences, without recommending anything. `facts` are 5 to 8 of the facts that matter most: \
`fact` is one sentence under 160 characters, `value` the one key number as written in the case (or empty), and \
`basis` the one entry from <references> it comes from, copied exactly. `stakeholders` are 3 to 6: `name` is who, \
`wants` what they want, in one short sentence. `before_class` are 3 to 5 questions the student should be able \
to think about after reading the case; do not answer them. `check` are 3 to 5 recall questions a student can \
answer from the case text alone (who, what, how much, when): `question`, a one-sentence `answer` taken from the \
case, and `basis` the one entry from <references> where the answer is found, copied exactly. They test reading, \
never judgement and never which option is best. Use only numbers that appear in the case or exhibits: \
never calculate, round or estimate new ones.""",
}

SCHEMAS = {"cards": CARDS_SCHEMA, "roleplay": ROLEPLAY_SCHEMA, "classroom": CLASSROOM_SCHEMA,
           "infographic": INFOGRAPHIC_SCHEMA, "snapshot": SNAPSHOT_SCHEMA}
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


def _numbers(text: str) -> set[float]:
    return {float(n) for n in _NUMBER.findall(re.sub(r"(?<=\d),(?=\d)", "", text))}


def panels(data: dict, known: set[float] | None = None) -> list[dict]:
    """The panels that can be drawn. Dropped: unknown or repeated types, empty items, items with a number
    that is not in the case (`known`), chart values that are not numbers, and panels left with too few items."""
    out: dict[str, dict] = {}
    for panel in data["panels"]:
        kind = _plain(panel["type"])
        if kind not in PANEL_TYPES or kind in out:
            continue
        items = []
        for item in panel["items"]:
            x = {"label": item["label"].strip()[:60], "value": item["value"].strip()[:40],
                 "detail": item["detail"].strip()[:220]}
            if not x["label"] or (known is not None and not _numbers(" ".join(x.values())) <= known):
                continue
            if kind == "chart":
                x["value"] = x["value"].replace(",", "")
                if not _NUMBER.fullmatch(x["value"]):
                    continue
            elif kind == "figures" and not x["value"]:
                continue
            items.append(x)
        if len(items) >= (1 if kind in ONE_ITEM else 2):
            out[kind] = {"type": kind, "title": panel["title"].strip()[:80], "items": items[:1 if kind in ONE_ITEM else MAX_ITEMS]}
    return list(out.values())


def snapshot(data: dict, refs: list[str], known: set[float] | None = None) -> dict:
    """The overview as it will be shown. Facts with a number that is not in the case (`known`) or with no
    text are dropped, a `basis` that is not one of the references is blanked, and lists are trimmed."""
    facts = []
    for f in data["facts"]:
        x = {"fact": f["fact"].strip()[:200], "value": f["value"].strip()[:30], "basis": _reference(f["basis"], refs)}
        if x["fact"] and (known is None or _numbers(x["fact"] + " " + x["value"]) <= known):
            facts.append(x)
    people = [{"name": s["name"].strip()[:60], "wants": s["wants"].strip()[:160]} for s in data["stakeholders"]]
    quiz = []
    for q in data.get("check", []):
        x = {"question": q["question"].strip()[:200], "answer": q["answer"].strip()[:240], "basis": _reference(q["basis"], refs)}
        if x["question"] and x["answer"] and (known is None or _numbers(x["question"] + " " + x["answer"]) <= known):
            quiz.append(x)
    return data | {"check": quiz[:5], "facts": facts[:MAX_FACTS], "stakeholders": [s for s in people if s["name"] and s["wants"]][:MAX_ITEMS],
                   "before_class": [q.strip() for q in data["before_class"] if q.strip()][:5]}


def problems(kind: str, data: dict, refs: list[str], known: set[float] | None = None) -> list[str]:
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

    def invented(*texts: str) -> None:
        if known is not None and not _numbers(" ".join(texts)) <= known:
            out.append("reply text contains a number that is not in the case: copy numbers only, never calculate them")

    if kind == "snapshot":
        need(data, "reply", "title", "situation", "decision")
        invented(data["situation"], data["decision"], *data["before_class"], *(s["wants"] for s in data["stakeholders"]))
        if len(snapshot(data, refs, known)["facts"]) < MIN_FACTS:
            out.append(f"reply.facts needs at least {MIN_FACTS} facts with text and only numbers copied from the case")
    elif kind == "infographic":
        need(data, "reply", "title", "question", "takeaway")
        invented(data["question"], data["takeaway"])
        if len(panels(data, known)) < MIN_PANELS:
            out.append(f"reply.panels needs at least {MIN_PANELS} usable panels of the listed types, with at least "
                       "2 items each (1 for problem and task) and only numbers copied from the case")
    elif kind == "cards":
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


def tidy(kind: str, data: dict, refs: list[str], known: set[float] | None = None) -> dict:
    """Spell card types and references one way; keep only the infographic panels that can be drawn."""
    if kind == "snapshot":
        return snapshot(data, refs, known)
    if kind == "infographic":
        return data | {"panels": panels(data, known)}
    for c in data.get("cards", []):
        c["type"] = _plain(c["type"]).replace(" ", "_")
    for item in data.get("cards", []) + data.get("quiz", []):
        item["basis"] = _reference(item["basis"], refs)
    return data


def generate(kind: str, package: dict, ctx: dict) -> dict:
    # Students may see study cards, infographics and the overview, so the teaching note's model answers are left out.
    parts = PARTS[:3] if kind in ("cards", "infographic", "snapshot") else PARTS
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
    known = _numbers(json.dumps({k: package.get(k) for k in parts}, ensure_ascii=False))
    data = llm.call_json(SYSTEM, user, SCHEMAS[kind], job="visual" if kind == "infographic" else "drafting",
                         effort="medium", max_tokens=32000, check=lambda d: problems(kind, d, refs, known))
    return tidy(kind, data, refs, known)
