"""The multi-stage case writing pipeline.

Stage 1  Source analysis     facts, figures, actors, and a suggested teaching context
Stage 2  Case blueprint      learning objectives, protagonist, decision dilemma, options
Stage 3  Case narrative      the student-facing case text
Stage 4  Stakeholders and quantitative exhibits
Stage 5  Teaching note       synopsis, discussion plan, model answers, board plan, rubric
Stage 6  Quality review      consistency and source-fidelity checks

Each stage is one call that returns schema-checked JSON, so the front end can render and edit
every part. Which AI service answers is decided by call_json, from the administrator's list.
"""
from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import Callable

from . import budgets, config, pacing, provider_store, providers, settings

log = logging.getLogger("casewright.ai")

NOT_SET_UP = ("No AI service is set up for this yet. Please ask the administrator to add an AI provider "
              "(or to turn on demo mode).")
# Providers of these kinds are only ever used to screen news.
SCREENING_ONLY_KINDS = ("groq",)
# The jobs that are sent the source text.
SOURCE_JOBS = ("reading", "planning", "drafting", "exhibits", "checking")


class AIError(Exception):
    """The message is safe to show to users. `kind` is a providers error kind ("" if not known);
    rate_limit and unavailable mean that trying again later may work."""

    def __init__(self, message: str, kind: str = "", retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


_attribution: ContextVar[dict | None] = ContextVar("ai_attribution", default=None)
_answered_by: ContextVar[dict | None] = ContextVar("ai_answered_by", default=None)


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


def _env_provider(task: str) -> provider_store.ProviderConfig:
    return provider_store.ProviderConfig(
        id="", name="Anthropic", kind="anthropic", base_url="",
        model=config.SCREEN_MODEL if task == "screening" else config.MODEL, api_key="")


def _chain(task: str, job: str = "") -> list[provider_store.ProviderConfig]:
    """The providers to try for a task, read afresh so that changes apply to the next call.
    A case-writing `job` tries its own providers first, then the rest of the writing order."""
    def allowed(chain):
        return [p for p in chain if p.kind not in SCREENING_ONLY_KINDS]

    def writing():
        return allowed(provider_store.chain("writing"))

    if task == "screening":
        found = provider_store.chain("screening") or writing()
    else:
        found = writing()
        if job:
            first = allowed(provider_store.chain_of(settings.get("job_routes").get(job, [])))
            taken = {p.id for p in first}
            found = first + [p for p in found if p.id not in taken]
    if not found and config.has_ai_credentials() and not provider_store.has_usable("writing"):
        found = [_env_provider(task)]
    return found


def public_info() -> dict:
    """What /api/status says about the AI: the model label and who receives users' material."""
    names: list[str] = []
    model = config.MODEL
    if not settings.demo_mode():
        drafting = _chain("writing", "drafting")
        if drafting:
            model = drafting[0].model or drafting[0].name
        chains = [_chain("writing", job) for job in settings.JOBS] + [_chain("screening")]
        for p in (p for chain in chains for p in chain):
            if p.name not in names:
                names.append(p.name)
    return {"model": model, "providers": names}


def _failure(errors: list[providers.ProviderError]) -> AIError:
    """One message for the user after every provider has failed."""
    waitable = [e for e in errors if e.kind in ("rate_limit", "unavailable")]
    if waitable:
        hints = [e.retry_after for e in waitable if e.retry_after is not None]
        limited = any(e.kind == "rate_limit" for e in waitable)
        message = ("The AI services have reached their usage limit. Please try again later." if limited else
                   "The AI services are not available right now. Please try again in a few minutes.")
        return AIError(message, "rate_limit" if limited else "unavailable", min(hints) if hints else None)
    last = errors[-1]
    advice = {
        "auth": "Please ask the administrator to check the AI provider settings.",
        "config": "Please ask the administrator to check the AI provider settings.",
        "too_large": "Try a shorter source, or ask the administrator to check the provider's size limits.",
        "refused": "Try a different source or adjust the context.",
        "bad_output": "Please try again.",
    }.get(last.kind, "Please try again.")
    return AIError(f"{last} {advice}", last.kind)


def call_json(system: str, user: str, schema: dict, *, task: str = "writing", job: str = "",
              model: str | None = None, effort: str = "high", max_tokens: int = 32000) -> dict:
    """One AI call that must return JSON matching `schema`. The pipeline's only route to a model.
    `task` is "writing" or "screening" and `job` one of settings.JOBS; together they select the
    provider chain. Providers are tried in order, skipping any that has used its daily limit.
    `model` overrides the configured model for Anthropic only (model names differ elsewhere)."""
    chain = _chain(task, job)
    if not chain:
        raise AIError(NOT_SET_UP, "config")
    who = attributed_to()
    errors: list[providers.ProviderError] = []
    for cfg in pacing.rested_first(chain):
        if model and cfg.kind == "anthropic":
            cfg = replace(cfg, model=model)
        if cfg.max_input_chars and len(system) + len(user) > cfg.max_input_chars:
            errors.append(providers.ProviderError("too_large", f"The material is too long for {cfg.name}."))
            continue
        wait = budgets.wait_for(cfg.id)
        if wait is not None:
            errors.append(providers.ProviderError(
                "rate_limit", f"{cfg.name} has reached its daily request limit.", retry_after=wait))
            continue
        adapter = None
        pacing.wait_turn(cfg)
        try:
            adapter = providers.get_adapter(cfg)
            result = adapter.complete_json(system, user, schema, effort=effort, max_tokens=max_tokens)
        except providers.ProviderError as e:
            error = e
        except Exception as e:  # only the class name: the text could hold request details
            log.error("Provider %s failed unexpectedly: %s", cfg.name, e.__class__.__name__)
            error = providers.ProviderError("unavailable", f"{cfg.name} could not be used.")
        else:
            error = None
        pacing.finished(cfg, limited=error is not None and error.kind in ("rate_limit", "unavailable"),
                        retry_after=error.retry_after if error else None)
        if adapter is not None:
            providers.record_attempts(cfg, adapter, task=task, **who)
        if error is None:
            _answered_by.set({"provider": cfg.name, "model": result.model})
            return result.data
        log.warning("AI provider %s: %s (%s)", cfg.name, error.kind, error)
        errors.append(error)
    raise _failure(errors)


# Waits before trying again while someone is watching the screen. Longer limits are reported to them.
INTERACTIVE_WAITS = (8, 20)


def patiently(call: Callable[[], dict]) -> dict:
    """Run an AI call made for a waiting user, sitting out a short limit or outage."""
    for default in INTERACTIVE_WAITS:
        try:
            return call()
        except AIError as e:
            wait = default if e.retry_after is None else e.retry_after + 1
            if e.kind not in ("rate_limit", "unavailable") or wait > max(INTERACTIVE_WAITS) + 1:
                raise
            time.sleep(wait)
    return call()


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
    source_text, _ = condense_source(source_text)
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
    return call_json(WRITER_SYSTEM, user, ANALYSIS_SCHEMA, job="reading", effort="medium", max_tokens=16000)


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
    return call_json(WRITER_SYSTEM, user, BLUEPRINT_SCHEMA, job="planning", effort="high", max_tokens=20000)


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
    return call_json(WRITER_SYSTEM, user, NARRATIVE_SCHEMA, job="drafting", effort="high", max_tokens=48000)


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
    return call_json(WRITER_SYSTEM, user, EXHIBITS_SCHEMA, job="exhibits", effort="high", max_tokens=32000)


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
    return call_json(WRITER_SYSTEM, user, TEACHING_SCHEMA, job="drafting", effort="high", max_tokens=48000)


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
    return call_json(WRITER_SYSTEM, user, QUALITY_SCHEMA, job="checking", effort="medium", max_tokens=16000)


PART_SCHEMAS = {
    "blueprint": BLUEPRINT_SCHEMA,
    "narrative": NARRATIVE_SCHEMA,
    "exhibits": EXHIBITS_SCHEMA,
    "teaching_note": TEACHING_SCHEMA,
}


PART_JOBS = {"blueprint": "planning", "narrative": "drafting", "exhibits": "exhibits", "teaching_note": "drafting"}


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
    return call_json(WRITER_SYSTEM, user, PART_SCHEMAS[part], job=PART_JOBS[part], effort="high",
                     max_tokens=48000)


STAGES = [
    ("analysis", "Reading and analysing your source", 10),
    ("blueprint", "Designing the decision dilemma", 25),
    ("narrative", "Writing the case narrative", 50),
    ("exhibits", "Building stakeholder views and exhibits", 70),
    ("teaching_note", "Writing the teaching note", 88),
    ("quality", "Running quality checks", 97),
]


def generate_package(source_text: str, ctx: dict, on_stage: Callable[[str, str, int], None],
                     analysis: dict | None = None, checkpoints: dict | None = None,
                     on_checkpoint: Callable[[str, object, dict], None] | None = None) -> dict:
    """Run every stage and return the complete case package.

    `checkpoints` holds finished work as {key: {"output", "provider", "model"}}; those stages are
    not run again. `on_checkpoint(key, output, {"provider", "model"})` is called after each new one."""
    saved = checkpoints or {}
    models: dict = {}

    def step(key: str, run: Callable[[], object], record: bool = True):
        if key in saved:
            output, who = saved[key]["output"], {k: saved[key].get(k, "") for k in ("provider", "model")}
        else:
            _answered_by.set(None)
            output = run()
            who = _answered_by.get() or {"provider": "", "model": ""}
            if on_checkpoint:
                on_checkpoint(key, output, who)
        if record and who["model"]:
            models[key] = who
        return output

    pkg: dict = {"context": ctx}
    on_stage(*STAGES[0])
    source_text, notices = condense_source(
        source_text, lambda n, run: step(f"source:{n}", run, record=False))
    pkg["analysis"] = analysis or step("analysis", lambda: analyze_source(source_text, ctx))
    # Fill any context the professor left blank with what the analysis suggests.
    for k, v in pkg["analysis"].get("suggested_context", {}).items():
        if not ctx.get(k):
            ctx[k] = v
    on_stage(*STAGES[1])
    pkg["blueprint"] = step("blueprint", lambda: build_blueprint(source_text, pkg["analysis"], ctx))
    on_stage(*STAGES[2])
    pkg["narrative"] = step("narrative", lambda: write_narrative(source_text, pkg["analysis"], pkg["blueprint"], ctx))
    on_stage(*STAGES[3])
    pkg["exhibits"] = step("exhibits", lambda: build_exhibits(
        source_text, pkg["analysis"], pkg["blueprint"], pkg["narrative"], ctx))
    on_stage(*STAGES[4])
    pkg["teaching_note"] = step("teaching_note", lambda: write_teaching_note(
        pkg["blueprint"], pkg["narrative"], pkg["exhibits"], ctx))
    on_stage(*STAGES[5])
    pkg["quality"] = step("quality", lambda: quality_review(
        source_text, {k: pkg[k] for k in ("blueprint", "narrative", "exhibits", "teaching_note")}))
    pkg["context"] = ctx
    pkg["notices"] = notices
    pkg["models"] = models
    return pkg


# --------------------------------------------------------------------------- long sources

SUMMARY_SCHEMA = obj({"summary": S})


def _source_budget() -> int | None:
    """How much source text fits beside the rest of a request for every job's first provider.
    None when none of them has an input limit."""
    firsts = [chain[0] for job in SOURCE_JOBS if (chain := _chain("writing", job))]
    limit = min((p.max_input_chars for p in firsts if p.max_input_chars), default=None)
    return max(limit // 2, 1000) if limit else None


def _split(text: str, size: int) -> list[str]:
    parts = []
    while len(text) > size:
        cut = max(text.rfind("\n", size // 2, size), text.rfind(". ", size // 2, size) + 1)
        cut = cut if cut > 0 else size
        parts.append(text[:cut])
        text = text[cut:]
    return parts + [text]


def condense_source(source_text: str, step: Callable | None = None) -> tuple[str, list[str]]:
    """(text to work from, notices for the user). A source that is too long for a job's first
    provider is summarised part by part. `step(n, run)` lets the caller checkpoint each part."""
    budget = _source_budget()
    if not budget or len(source_text) <= budget:
        return source_text, []
    parts = _split(source_text, budget)
    target = max(budget // len(parts) - 100, 200)
    step = step or (lambda n, run: run())
    summaries = []
    for n, part in enumerate(parts):
        user = f"""This is part {n + 1} of {len(parts)} of a long source for a teaching case. Condense it to at most \
{target} characters. Keep names, dates, figures with their units and short exact quotations. Add nothing that is \
not in the text.

<source_part>
{part}
</source_part>"""
        out = step(f"{budget}:{n}", lambda user=user: call_json(
            "You condense documents faithfully.", user, SUMMARY_SCHEMA, job="reading", effort="low",
            max_tokens=8000))
        summaries.append(out["summary"])
    text = "\n\n".join(summaries)
    notice = ("The source was long and was summarised before writing. Check figures and quotations "
              "against your original.")
    if len(text) > budget:
        text = text[:budget]
        notice += " The summary was still too long, so its end was left out."
    return text, [notice]


# --------------------------------------------------------------------------- event screening

MAX_SCREEN_WAIT = 60  # seconds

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
    def ask() -> dict:
        return call_json("You are an experienced case-method editor who spots teachable business moments.", user,
                         SCREEN_SCHEMA, task="screening", effort="low", max_tokens=8000)

    try:
        out = ask()
    except AIError as e:
        # A scan sends several batches in a row, so a per-minute limit is worth waiting out once.
        if e.kind != "rate_limit" or e.retry_after is None or e.retry_after > MAX_SCREEN_WAIT:
            raise
        time.sleep(e.retry_after + 1)
        out = ask()
    return out.get("items", [])


# --------------------------------------------------------------------------- event research

MIN_ARTICLE_CHARS = 800
MIN_RELATED_CHARS = 1500   # of summaries that say more than their headline
MIN_DOSSIER_CHARS = 1500   # the job treats anything shorter as not yet researched
MAX_ARTICLE_CHARS = 60_000


def research_event(title: str, url: str, summary: str) -> str:
    """Build a source dossier for a monitored news event from the article itself and matching
    news-feed items. No model is involved, so nothing can be filled in from a model's memory."""
    from . import ingest, monitor  # monitor imports this module

    article = ""
    if url:
        try:
            article = ingest.from_url(url)["text"].strip()[:MAX_ARTICLE_CHARS]
        except ingest.IngestError as e:
            log.info("Event article could not be read: %s", e)
    try:
        related = monitor.related_items(title)
    except Exception as e:
        log.warning("Related news search failed: %s", e.__class__.__name__)
        related = []

    reports, substance = [], 0
    for item in related:
        head, text = (item.get("title") or "").strip(), (item.get("summary") or "").strip()
        if text and head.lower() not in text.lower():
            substance += len(text)
        elif text.lower().startswith(head.lower()):
            text = text[len(head):].strip()
        where = ", ".join(x for x in (item.get("source"), item.get("published")) if x)
        reports.append(f"- {head}" + (f" ({where})" if where else "") + (f"\n  {text}" if text else "")
                       + (f"\n  {item['url']}" if item.get("url") else ""))

    thin = AIError("There isn't enough readable information about this event to write a case from. "
                   "Open the article yourself, then start a new case by pasting its text or uploading a PDF.")
    if len(article) < MIN_ARTICLE_CHARS and substance < MIN_RELATED_CHARS:
        raise thin
    sections = [f"News event: {title}\nLink: {url}", f"Feed summary:\n{summary}" if summary else ""]
    if article:
        sections.append(f"Article text:\n{article}")
    if reports:
        sections.append("Related news items:\n" + "\n".join(reports))
    dossier = "\n\n".join(s for s in sections if s)
    if len(dossier) < MIN_DOSSIER_CHARS:
        raise thin
    return dossier
