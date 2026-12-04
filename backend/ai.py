"""The multi-stage case writing pipeline, powered by Claude.

Stage 1  Source analysis     facts, figures, actors, and a suggested teaching context
Stage 2  Case blueprint      learning objectives, protagonist, decision dilemma, options
Stage 3  Case narrative      the student-facing case text
Stage 4  Stakeholders and quantitative exhibits
Stage 5  Teaching note       synopsis, discussion plan, model answers, board plan, rubric
Stage 6  Quality review      consistency and source-fidelity checks

Each stage is a separate Claude call that returns schema-validated JSON
(structured outputs), so the front end can render and edit every part.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable

from . import config, provider_store, settings

log = logging.getLogger("casewright.ai")

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(Exception):
    pass


_client = None


def client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(max_retries=3)
    return _client


_attribution: ContextVar[dict | None] = ContextVar("ai_attribution", default=None)


@contextmanager
def attribution(*, user_id: str = "", case_id: str = ""):
    """Say who the AI calls inside this block are for, so usage can be recorded against them."""
    token = _attribution.set({"user_id": user_id, "case_id": case_id})
    try:
        yield
    finally:
        _attribution.reset(token)


def attributed_to() -> dict:
    return _attribution.get() or {"user_id": "", "case_id": ""}


def public_info() -> dict:
    """What /api/status says about the AI: the model label and who receives users' material."""
    names: list[str] = []
    if not settings.demo_mode():
        for task in provider_store.TASKS:
            names += [p.name for p in provider_store.chain(task) if p.name not in names]
        if not names and config.has_ai_credentials():
            names = ["Anthropic"]
    return {"model": config.MODEL, "providers": names}


def call_json(system: str, user: str, schema: dict, *, task: str = "writing", model: str | None = None,
              effort: str = "high", max_tokens: int = 32000) -> dict:
    """One AI call that must return JSON matching `schema`. The pipeline's only route to a model.
    `task` is "writing" or "screening"; it selects the provider chain (not used yet: Claude only)."""
    import anthropic
    model = model or config.MODEL
    try:
        with client().beta.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            thinking={"type": "adaptive"},
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise AIError("The AI service rejected the API key. Ask your administrator to check ANTHROPIC_API_KEY.")
    except anthropic.RateLimitError:
        raise AIError("The AI service is busy right now. Please try again in a minute.")
    except anthropic.APIStatusError as e:
        raise AIError(f"The AI service returned an error ({e.status_code}). Please try again.")
    except anthropic.APIConnectionError:
        raise AIError("Couldn't reach the AI service. Check the server's internet connection.")

    if msg.stop_reason == "refusal":
        raise AIError("The AI declined to write this case from the source provided. Try a different source or adjust the context.")
    if msg.stop_reason == "max_tokens":
        raise AIError("The response was too long and got cut off. Try a shorter case length.")
    text = next((b.text for b in msg.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise AIError("The AI returned an unreadable response. Please try again.")


# --------------------------------------------------------------------------- schemas

def obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props,
            "required": required if required is not None else list(props), "additionalProperties": False}


S = {"type": "string"}
SL = {"type": "array", "items": S}
I = {"type": "integer"}

CONTEXT_SCHEMA = obj({
    "industry": S, "function": S, "role": S, "maturity": S, "geography": S,
})

ANALYSIS_SCHEMA = obj({
    "headline": S,
    "summary": S,
    "key_facts": SL,
    "figures": {"type": "array", "items": obj({"label": S, "value": S, "source_quote": S})},
    "actors": {"type": "array", "items": obj({"name": S, "type": S, "relevance": S})},
    "tensions": SL,
    "suggested_context": CONTEXT_SCHEMA,
    "case_worthiness": I,
    "case_worthiness_reason": S,
})

BLUEPRINT_SCHEMA = obj({
    "title": S,
    "subtitle": S,
    "protagonist": obj({"name": S, "title": S, "background": S}),
    "organisation": obj({"name": S, "description": S, "disguised": {"type": "boolean"}}),
    "decision_date": S,
    "central_dilemma": S,
    "decision_question": S,
    "options": {"type": "array", "items": obj({"name": S, "description": S, "pros": SL, "cons": SL})},
    "learning_objectives": SL,
    "frameworks": SL,
    "outline": SL,
    "courses": SL,
})

NARRATIVE_SCHEMA = obj({
    "opening": S,
    "sections": {"type": "array", "items": obj({"heading": S, "body": S})},
    "closing": S,
})

EXHIBITS_SCHEMA = obj({
    "stakeholders": {"type": "array", "items": obj({
        "name": S, "role": S, "interests": S, "position": S, "influence": S, "quote": S})},
    "exhibits": {"type": "array", "items": obj({
        "title": S, "kind": S, "columns": SL,
        "rows": {"type": "array", "items": SL},
        "note": S, "source": S})},
})

TEACHING_SCHEMA = obj({
    "synopsis": S,
    "audience": S,
    "learning_objectives": SL,
    "assignment_questions": SL,
    "pre_reading": SL,
    "session_plan": {"type": "array", "items": obj({"segment": S, "minutes": I, "questions": SL, "instructor_notes": S})},
    "analysis": {"type": "array", "items": obj({"question": S, "model_answer": S})},
    "board_plan": S,
    "quantitative_walkthrough": S,
    "epilogue": S,
    "rubric": {"type": "array", "items": obj({"criterion": S, "excellent": S, "adequate": S, "weak": S})},
})

QUALITY_SCHEMA = obj({
    "overall_score": I,
    "checks": {"type": "array", "items": obj({"name": S, "passed": {"type": "boolean"}, "note": S})},
    "source_fidelity": S,
    "illustrative_elements": SL,
    "suggestions": SL,
})


# --------------------------------------------------------------------------- prompts

WRITER_SYSTEM = """You are a senior case writer at a leading business school, with decades of experience writing \
decision-focused teaching cases in the tradition of the case method. You write for professors who will teach \
the case in a 75 to 90 minute class.

Principles you always follow:
- A case centres on a named protagonist who faces a real, open decision at a specific moment. The case never \
reveals the "right" answer, and the narrative never editorialises.
- Students must be able to argue for at least two defensible options using evidence in the case and exhibits.
- Ground everything in the source. Facts, figures and quotations taken from the source must stay accurate. When \
you add plausible detail to make the case teachable (an internal memo, a stakeholder's view, a cost figure), it \
must be consistent with the source and you must label it as illustrative where the format allows.
- Quantitative exhibits must be internally consistent (totals add up, growth rates match the numbers) and must \
give students something real to calculate.
- Write in clear, vivid, professional prose at the level of the stated audience. Past tense for the case, \
present tense for the teaching note. Use the spelling conventions of the requested language and geography.
- Never invent defamatory claims about real, named people or companies. If asked to disguise the organisation, \
change names and identifying details consistently.
"""


def _ctx_block(ctx: dict) -> str:
    labels = {
        "industry": "Industry", "function": "Business function", "role": "Managerial role of the protagonist",
        "maturity": "Organisational maturity", "geography": "Geographical context", "audience": "Student audience",
        "length": "Target case length", "disguise": "Disguise the organisation", "language": "Language",
        "course": "Course the case is for", "focus": "Professor's teaching focus / notes",
    }
    lines = [f"- {labels.get(k, k)}: {v}" for k, v in ctx.items() if v not in (None, "", [])]
    return "\n".join(lines) or "- (not specified; infer from the source)"


LENGTHS = {"short": "about 1,500 words", "standard": "about 3,000 words", "long": "about 5,000 words"}


def analyze_source(source_text: str, hint: dict | None = None) -> dict:
    user = f"""Analyse this source material as the raw material for a teaching case.

<source>
{source_text}
</source>

Known context from the professor (may be empty):
{_ctx_block(hint or {})}

Extract the key facts, every concrete figure (with the exact source wording in source_quote), the actors, and \
the managerial tensions. Suggest the most fitting teaching context: industry, business function (e.g. Marketing, \
Strategy, Finance, Operations, HR, Information Systems, Entrepreneurship, Ethics), the protagonist's managerial \
role (e.g. CEO, CMO, Plant Manager), organisational maturity (Start-up, Scale-up, Established, Mature incumbent, \
Turnaround), and geography. Rate case_worthiness 0-100 (a rich, current, decision-forcing dilemma scores high)."""
    return call_json(WRITER_SYSTEM, user, ANALYSIS_SCHEMA, effort="medium", max_tokens=16000)


def build_blueprint(source_text: str, analysis: dict, ctx: dict) -> dict:
    user = f"""Design the blueprint for a teaching case.

<source>
{source_text}
</source>

<analysis>
{json.dumps(analysis, ensure_ascii=False)}
</analysis>

Teaching context:
{_ctx_block(ctx)}

Produce: an engaging case title and subtitle; a protagonist (real decision-maker if named in the source, otherwise \
a plausible role-holder, and say so in background); the organisation (disguised=true only if the professor asked \
to disguise it); the decision date; the central dilemma; one crisp decision question the protagonist must answer; \
2-4 genuinely defensible options with pros and cons; 3-5 measurable learning objectives; the frameworks a \
professor could apply; a section outline for the case body (5-8 headings); and the courses it fits."""
    return call_json(WRITER_SYSTEM, user, BLUEPRINT_SCHEMA, effort="high", max_tokens=20000)


def write_narrative(source_text: str, analysis: dict, blueprint: dict, ctx: dict) -> dict:
    length = LENGTHS.get(ctx.get("length", "standard"), LENGTHS["standard"])
    user = f"""Write the student-facing case narrative, {length} in total.

<source>
{source_text}
</source>

<blueprint>
{json.dumps(blueprint, ensure_ascii=False)}
</blueprint>

<facts>
{json.dumps(analysis.get("key_facts", []) + [f"{f['label']}: {f['value']}" for f in analysis.get("figures", [])], ensure_ascii=False)}
</facts>

Teaching context:
{_ctx_block(ctx)}

Structure: an opening (2-3 paragraphs) that puts the protagonist at the moment of decision; body sections following \
the blueprint outline (industry background, company history, the situation, the options, what is at stake); a \
closing that returns to the protagonist and restates the decision without answering it. Refer to exhibits as \
"Exhibit 1", "Exhibit 2" and so on where numbers would help (up to 5 exhibits). Use plain paragraphs separated \
by blank lines; no markdown headings inside body text."""
    return call_json(WRITER_SYSTEM, user, NARRATIVE_SCHEMA, effort="high", max_tokens=48000)


def build_exhibits(source_text: str, analysis: dict, blueprint: dict, narrative: dict, ctx: dict) -> dict:
    user = f"""Create the stakeholder perspectives and quantitative exhibits for this case.

<source>
{source_text}
</source>

<blueprint>
{json.dumps(blueprint, ensure_ascii=False)}
</blueprint>

<case_text>
{json.dumps(narrative, ensure_ascii=False)}
</case_text>

Teaching context:
{_ctx_block(ctx)}

Stakeholders: 4-7 people or groups with a stake in the decision (internal and external). For each, their \
interests, likely position on the decision, influence (High/Medium/Low), and a short quote in their voice \
(mark invented quotes as illustrative by making them clearly attributed to the role, not a real person's words).

Exhibits: 3-5 tables, numbered in the order the case text refers to them. Use real figures from the source \
first; where you must fill gaps, produce realistic, internally consistent numbers and say in `note` which values \
are illustrative. Every row must have the same number of cells as `columns`. `kind` is one of: financials, \
market, operations, customer, competitor, timeline, other. `source` names the source or says "Illustrative, \
prepared by case writer"."""
    return call_json(WRITER_SYSTEM, user, EXHIBITS_SCHEMA, effort="high", max_tokens=32000)


def write_teaching_note(blueprint: dict, narrative: dict, exhibits: dict, ctx: dict) -> dict:
    user = f"""Write the instructor's teaching note for this case. It is confidential to faculty.

<blueprint>
{json.dumps(blueprint, ensure_ascii=False)}
</blueprint>

<case_text>
{json.dumps(narrative, ensure_ascii=False)}
</case_text>

<exhibits>
{json.dumps(exhibits, ensure_ascii=False)}
</exhibits>

Teaching context:
{_ctx_block(ctx)}

Include: a synopsis; target audience and placement in a course; learning objectives; 3-5 assignment questions \
students prepare before class; recommended pre-reading (frameworks or classic articles, described generically if \
unsure of exact citations); a session plan for an 80-minute class (segments with minutes adding up to 80, \
discussion questions, and instructor notes on what to listen for); model answers for each assignment question \
that use the exhibits and show the calculations; a board plan describing how to lay out the whiteboard; a \
walkthrough of the key quantitative analysis; a possible epilogue (what happened, or how the professor can \
update it); and a grading rubric with 4-5 criteria."""
    return call_json(WRITER_SYSTEM, user, TEACHING_SCHEMA, effort="high", max_tokens=48000)


def quality_review(source_text: str, package: dict) -> dict:
    user = f"""Review this case package as a demanding journal editor and case-method expert.

<source>
{source_text}
</source>

<package>
{json.dumps(package, ensure_ascii=False)}
</package>

Run these checks and report pass/fail with a short note for each: (1) clear protagonist and decision point; \
(2) at least two defensible options; (3) no answer revealed in the case text; (4) facts and figures consistent \
with the source; (5) exhibit arithmetic is internally consistent; (6) exhibits referenced in the text exist; \
(7) teaching-note session plan adds up to the class time; (8) language suits the audience; (9) no defamatory or \
unsupported claims about real people. Give an overall score 0-100, a one-paragraph note on source fidelity, a list \
of every illustrative (invented) element a professor should know about, and up to 5 concrete improvement \
suggestions."""
    return call_json(WRITER_SYSTEM, user, QUALITY_SCHEMA, effort="medium", max_tokens=16000)


PART_SCHEMAS = {
    "blueprint": BLUEPRINT_SCHEMA,
    "narrative": NARRATIVE_SCHEMA,
    "exhibits": EXHIBITS_SCHEMA,
    "teaching_note": TEACHING_SCHEMA,
}


def refine_part(part: str, current: dict, instruction: str, package: dict) -> dict:
    """Rewrite one part of the package following the professor's plain-language instruction."""
    if part not in PART_SCHEMAS:
        raise AIError("That part of the case can't be rewritten automatically.")
    others = {k: v for k, v in package.items() if k in PART_SCHEMAS and k != part}
    user = f"""A professor wants to revise the `{part}` part of their case package.

Professor's instruction: {instruction}

<current_{part}>
{json.dumps(current, ensure_ascii=False)}
</current_{part}>

<rest_of_package_for_consistency>
{json.dumps(others, ensure_ascii=False)}
</rest_of_package_for_consistency>

Return the full revised `{part}` in the same structure. Change only what the instruction requires, and keep \
everything consistent with the rest of the package."""
    return call_json(WRITER_SYSTEM, user, PART_SCHEMAS[part], effort="high", max_tokens=48000)


STAGES = [
    ("analysis", "Reading and analysing your source", 10),
    ("blueprint", "Designing the decision dilemma", 25),
    ("narrative", "Writing the case narrative", 50),
    ("exhibits", "Building stakeholder views and exhibits", 70),
    ("teaching_note", "Writing the teaching note", 88),
    ("quality", "Running quality checks", 97),
]


def generate_package(source_text: str, ctx: dict, on_stage: Callable[[str, str, int], None],
                     analysis: dict | None = None) -> dict:
    """Run every stage and return the complete case package."""
    pkg: dict = {"context": ctx}
    on_stage(*STAGES[0])
    pkg["analysis"] = analysis or analyze_source(source_text, ctx)
    # Fill any context the professor left blank with what the analysis suggests.
    for k, v in pkg["analysis"].get("suggested_context", {}).items():
        if not ctx.get(k):
            ctx[k] = v
    on_stage(*STAGES[1])
    pkg["blueprint"] = build_blueprint(source_text, pkg["analysis"], ctx)
    on_stage(*STAGES[2])
    pkg["narrative"] = write_narrative(source_text, pkg["analysis"], pkg["blueprint"], ctx)
    on_stage(*STAGES[3])
    pkg["exhibits"] = build_exhibits(source_text, pkg["analysis"], pkg["blueprint"], pkg["narrative"], ctx)
    on_stage(*STAGES[4])
    pkg["teaching_note"] = write_teaching_note(pkg["blueprint"], pkg["narrative"], pkg["exhibits"], ctx)
    on_stage(*STAGES[5])
    pkg["quality"] = quality_review(source_text, {k: pkg[k] for k in ("blueprint", "narrative", "exhibits", "teaching_note")})
    pkg["context"] = ctx
    return pkg


# --------------------------------------------------------------------------- event screening

SCREEN_SCHEMA = obj({
    "items": {"type": "array", "items": obj({
        "index": I, "score": I, "industry": S, "dilemma": S, "rationale": S})},
})


def screen_events(items: list[dict], industries: list[str], keywords: list[str]) -> list[dict]:
    """Score news items for case-worthiness. Returns one verdict per item index."""
    listing = "\n".join(f"[{i}] {it['title']} — {it.get('source','')}\n{it.get('summary','')[:500]}"
                        for i, it in enumerate(items))
    user = f"""A business professor wants to be alerted to real-world developments that would make strong \
teaching cases. Their interests: industries {industries or 'any'}; keywords {keywords or 'any'}.

Score each news item 0-100 for case-worthiness. High scores need: a named organisation; a consequential, \
still-open managerial decision or dilemma; trade-offs a class could debate; enough public information to \
write from; relevance to the professor's interests. Routine announcements, earnings recaps without a decision, \
listicles, and opinion pieces score low.

For each item give the matching industry, the decision dilemma it suggests in one sentence, and a one-sentence \
rationale.

<items>
{listing}
</items>"""
    out = call_json("You are an experienced case-method editor who spots teachable business moments.", user,
                    SCREEN_SCHEMA, task="screening", model=config.SCREEN_MODEL, effort="low", max_tokens=8000)
    return out.get("items", [])


# --------------------------------------------------------------------------- event research

def research_event(title: str, url: str, summary: str) -> str:
    """Build a source dossier for a monitored news event using Claude's web search and fetch tools.

    News-feed links are often redirects or paywalled, so instead of scraping one page we let
    Claude read the story and corroborating coverage, and return a factual brief to write from.
    """
    import anthropic
    prompt = f"""Prepare a factual source dossier for a business teaching case about this news event.

Headline: {title}
Link: {url}
Feed summary: {summary}

Fetch the article if you can, and search for 2-4 other reputable reports on the same development and the \
company's recent performance. Then write a dossier of 800-1,500 words: what happened and when, the company and \
industry background, key figures (with the outlet that reported each), what executives and analysts said, and \
the open decisions the company faces. Report only what sources say, and list the sources at the end with URLs."""
    messages = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 5},
             {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 5}]
    try:
        for _ in range(4):
            with client().messages.stream(model=config.MODEL, max_tokens=16000, messages=messages, tools=tools,
                                          thinking={"type": "adaptive"}, output_config={"effort": "medium"}) as s:
                msg = s.get_final_message()
            if msg.stop_reason == "pause_turn":
                messages = [messages[0], {"role": "assistant", "content": msg.content}]
                continue
            break
    except anthropic.APIError as e:
        raise AIError(f"Couldn't research this event ({e.__class__.__name__}).")
    if msg.stop_reason == "refusal":
        raise AIError("The AI declined to research this event.")
    text = "\n".join(b.text for b in msg.content if b.type == "text").strip()
    if len(text) < 300:
        raise AIError("Not enough public information was found about this event.")
    return text
