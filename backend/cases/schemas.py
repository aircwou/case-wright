"""The JSON shapes the AI must return. The front end and the Word export rely on these field names."""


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

SUMMARY_SCHEMA = obj({"summary": S})

SCREEN_SCHEMA = obj({
    "items": {"type": "array", "items": obj({
        "index": I, "score": I, "industry": S, "dilemma": S, "rationale": S})},
})

# Learning materials made from a finished case (materials.py).
CARDS_SCHEMA = obj({
    "cards": {"type": "array", "items": obj({"type": S, "front": S, "back": S, "basis": S})},
})

ROLEPLAY_SCHEMA = obj({
    "title": S,
    "scenario": S,
    "background": S,
    "learning_objectives": SL,
    "roles": {"type": "array", "items": obj({
        "name": S, "responsibilities": S, "public_context": S, "private_brief": S,
        "objectives": SL, "constraints": SL})},
    "decision_points": SL,
    "tensions": SL,
    "discussion_prompts": SL,
    "flow": {"type": "array", "items": obj({"phase": S, "minutes": I, "activity": S})},
    "instructor_guidance": S,
    "debrief_questions": SL,
    "evaluation": {"type": "array", "items": obj({"criterion": S, "excellent": S, "adequate": S, "weak": S})},
})

CLASSROOM_SCHEMA = obj({
    "activities": {"type": "array", "items": obj({
        "type": S, "title": S, "objective": S, "minutes": I, "instructions": S, "prompts": SL, "guidance": S})},
    "quiz": {"type": "array", "items": obj({"question": S, "choices": SL, "answer": I, "explanation": S, "basis": S})},
    "reflection_questions": SL,
})

INFOGRAPHIC_SCHEMA = obj({
    "title": S,
    "question": S,
    "takeaway": S,
    "panels": {"type": "array", "items": obj({
        "type": S, "title": S, "items": {"type": "array", "items": obj({"label": S, "value": S, "detail": S})},
    })},
})

SNAPSHOT_SCHEMA = obj({
    "title": S,
    "situation": S,
    "decision": S,
    "facts": {"type": "array", "items": obj({"fact": S, "value": S, "basis": S})},
    "stakeholders": {"type": "array", "items": obj({"name": S, "wants": S})},
    "before_class": SL,
    "check": {"type": "array", "items": obj({"question": S, "answer": S, "basis": S})},
})

# Case ideas suggested from the latest news about a topic (ai.suggest_case_ideas).
IDEAS_SCHEMA = obj({
    "ideas": {"type": "array", "items": obj({
        "title": S, "protagonist": S, "dilemma": S, "why": S, "concepts": SL, "industry": S,
        "lead": I, "also": {"type": "array", "items": I}})},
})
