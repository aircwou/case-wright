"""Word (.docx) export of the student case, the teaching note and the learning materials."""
import io
import re

from docx import Document
from docx.shared import Pt, RGBColor


# Characters that cannot appear in the XML inside a .docx file.
_XML_ILLEGAL = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _clean(value):
    """A copy of `value` with characters that Word cannot store removed from every string."""
    if isinstance(value, str):
        return _XML_ILLEGAL.sub("", value.replace("\r\n", "\n").replace("\x0b", "\n").replace("\x0c", "\n"))
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _table(doc, ex):
    cols = ex.get("columns") or []
    rows = ex.get("rows") or []
    if not cols:
        return
    t = doc.add_table(rows=1, cols=len(cols))
    t.style = "Light Grid Accent 1"
    for i, c in enumerate(cols):
        t.rows[0].cells[i].text = str(c)
    for r in rows:
        cells = t.add_row().cells
        for i in range(len(cols)):
            cells[i].text = str(r[i]) if i < len(r) else ""


def _paras(doc, text):
    for p in (text or "").split("\n\n"):
        if p.strip():
            doc.add_paragraph(p.strip())


def _new_document():
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Georgia"
    st.font.size = Pt(11)
    return doc


def _save(doc) -> bytes:
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _bullets(doc, label, items, level=2):
    if items:
        doc.add_heading(label, level)
        for x in items:
            doc.add_paragraph(x, style="List Bullet")


def _rubric(doc, rows):
    keys = ["criterion", "excellent", "adequate", "weak"]
    _table(doc, {"columns": [k.title() for k in keys], "rows": [[r.get(k, "") for k in keys] for r in rows]})


def build_material_docx(title: str, kind: str, content: dict) -> bytes:
    title, m = _clean(title), _clean(content)
    doc = _new_document()
    if kind == "cards":
        doc.add_heading(f"Study cards: {title}", 0)
        for n, c in enumerate(m["cards"], 1):
            doc.add_heading(f"{n}. {c['type'].replace('_', ' ').title()}", 2)
            doc.add_paragraph().add_run(c["front"]).bold = True
            _paras(doc, c["back"])
            if c.get("basis"):
                doc.add_paragraph(f"From: {c['basis']}").runs[0].font.size = Pt(9)
    elif kind == "infographic":  # the words only: the graphics are downloaded as images from the page
        doc.add_heading(m["title"], 0)
        _paras(doc, m.get("question", ""))
        _paras(doc, m["takeaway"])
        for panel in m["panels"]:
            _bullets(doc, panel["title"], [" - ".join(filter(None, (x["label"], x["value"], x["detail"])))
                                           for x in panel["items"]], 1)
    elif kind == "snapshot":
        doc.add_heading(f"Overview: {m['title']}", 0)
        doc.add_heading("The situation", 1); _paras(doc, m["situation"])
        doc.add_heading("The decision", 1); _paras(doc, m["decision"])
        _bullets(doc, "Key facts", [" - ".join(filter(None, (f["fact"], f["value"]))) for f in m["facts"]], 1)
        _bullets(doc, "Who is involved", [f"{s['name']}: {s['wants']}" for s in m["stakeholders"]], 1)
        _bullets(doc, "Think about before class", m["before_class"], 1)
        _bullets(doc, "Check your reading", [f"{q['question']} {q['answer']}" for q in m.get("check", [])], 1)
    elif kind == "roleplay":
        doc.add_heading(m["title"], 0)
        doc.add_paragraph(f"Role-play for: {title}")
        doc.add_heading("Scenario", 1); _paras(doc, m["scenario"])
        doc.add_heading("Background", 1); _paras(doc, m["background"])
        _bullets(doc, "Learning objectives", m["learning_objectives"], 1)
        for role in m["roles"]:  # one handout per page
            doc.add_page_break()
            doc.add_heading(f"Role: {role['name']}", 1)
            _paras(doc, role["responsibilities"])
            _paras(doc, role["public_context"])
            doc.add_heading("Private brief (only for this role)", 2); _paras(doc, role["private_brief"])
            _bullets(doc, "Your objectives", role["objectives"])
            _bullets(doc, "Your constraints", role["constraints"])
        doc.add_page_break()
        doc.add_heading("For the instructor", 1); _paras(doc, m["instructor_guidance"])
        doc.add_heading("Suggested flow", 2)
        for f in m["flow"]:
            doc.add_paragraph(f"{f['phase']} ({f['minutes']} min): {f['activity']}", style="List Number")
        _bullets(doc, "Decision points", m["decision_points"])
        _bullets(doc, "Conflicting interests", m["tensions"])
        _bullets(doc, "Discussion prompts", m["discussion_prompts"])
        _bullets(doc, "Debrief questions", m["debrief_questions"])
        doc.add_heading("Evaluation criteria", 2); _rubric(doc, m["evaluation"])
    else:
        doc.add_heading(f"Classroom materials: {title}", 0)
        for a in m["activities"]:
            doc.add_heading(f"{a['title']} ({a['minutes']} min)", 1)
            doc.add_paragraph(f"{a['type']}. {a['objective']}")
            _paras(doc, a["instructions"])
            _bullets(doc, "Prompts", a["prompts"])
            if a["guidance"]:
                doc.add_heading("Instructor guidance", 2); _paras(doc, a["guidance"])
        doc.add_heading("Knowledge check", 1)
        for n, q in enumerate(m["quiz"], 1):
            doc.add_paragraph().add_run(f"{n}. {q['question']}").bold = True
            for i, choice in enumerate(q["choices"]):
                doc.add_paragraph(f"{chr(65 + i)}. {choice}")
        _bullets(doc, "Reflection questions", m["reflection_questions"], 1)
        doc.add_page_break()
        doc.add_heading("Answer key (instructor only)", 1)
        for n, q in enumerate(m["quiz"], 1):
            doc.add_paragraph(f"{n}. {chr(65 + q['answer'])}. {q['explanation']}")
    return _save(doc)


def build_docx(case: dict, pkg: dict, include_case=True, include_tn=False, author: str = "") -> bytes:
    case, pkg, author = _clean(dict(case)), _clean(pkg), _clean(author)
    bp, nar = pkg.get("blueprint", {}), pkg.get("narrative", {})
    ex, tn = pkg.get("exhibits", {}), pkg.get("teaching_note", {})
    doc = _new_document()

    if include_case:
        doc.add_heading(bp.get("title", case["title"]), 0)
        if bp.get("subtitle"):
            p = doc.add_paragraph(bp["subtitle"])
            p.runs[0].italic = True
        if author:
            doc.add_paragraph(f"Prepared by {author}")
        note = doc.add_paragraph("This case was developed solely as the basis for class discussion. It is not intended to "
                                 "serve as an endorsement, source of primary data, or illustration of effective or "
                                 "ineffective management.")
        note.runs[0].font.size = Pt(8)
        note.runs[0].font.color.rgb = RGBColor(0x66, 0x66, 0x66)
        _paras(doc, nar.get("opening"))
        for s in nar.get("sections", []):
            doc.add_heading(s.get("heading", ""), 1)
            _paras(doc, s.get("body"))
        if nar.get("closing"):
            doc.add_heading("The Decision", 1)
            _paras(doc, nar["closing"])
        for i, e in enumerate(ex.get("exhibits", []), 1):
            doc.add_page_break()
            doc.add_heading(f"Exhibit {i}: {e.get('title','')}", 2)
            _table(doc, e)
            if e.get("note"):
                doc.add_paragraph(f"Note: {e['note']}").runs[0].font.size = Pt(9)
            if e.get("source"):
                doc.add_paragraph(f"Source: {e['source']}").runs[0].font.size = Pt(9)
        if ex.get("stakeholders"):
            doc.add_page_break()
            doc.add_heading(f"Exhibit {len(ex.get('exhibits', [])) + 1}: Stakeholder Perspectives", 2)
            for s in ex["stakeholders"]:
                p = doc.add_paragraph()
                p.add_run(f"{s.get('name')} ({s.get('role')}). ").bold = True
                p.add_run(f"Interests: {s.get('interests')} Position: {s.get('position')} ")
                if s.get("quote"):
                    p.add_run(s["quote"]).italic = True

    if include_tn and tn:
        if include_case:
            doc.add_page_break()
        doc.add_heading(f"Teaching Note: {bp.get('title', case['title'])}", 0 if not include_case else 1)
        p = doc.add_paragraph("Confidential: for instructors only.")
        p.runs[0].bold = True
        doc.add_heading("Synopsis", 2); _paras(doc, tn.get("synopsis"))
        doc.add_heading("Audience and Positioning", 2); _paras(doc, tn.get("audience"))
        for key, label in (("learning_objectives", "Learning Objectives"), ("assignment_questions", "Assignment Questions"),
                           ("pre_reading", "Suggested Pre-reading")):
            doc.add_heading(label, 2)
            for x in tn.get(key, []):
                doc.add_paragraph(x, style="List Number" if key == "assignment_questions" else "List Bullet")
        doc.add_heading("Session Plan", 2)
        for seg in tn.get("session_plan", []):
            doc.add_heading(f"{seg.get('segment')} ({seg.get('minutes')} min)", 3)
            for q in seg.get("questions", []):
                doc.add_paragraph(q, style="List Bullet")
            _paras(doc, seg.get("instructor_notes"))
        doc.add_heading("Analysis and Model Answers", 2)
        for a in tn.get("analysis", []):
            doc.add_paragraph().add_run(a.get("question", "")).bold = True
            _paras(doc, a.get("model_answer"))
        for key, label in (("quantitative_walkthrough", "Quantitative Walkthrough"), ("board_plan", "Board Plan"),
                           ("epilogue", "Epilogue")):
            if tn.get(key):
                doc.add_heading(label, 2); _paras(doc, tn[key])
        if tn.get("rubric"):
            doc.add_heading("Assessment Rubric", 2)
            t = doc.add_table(rows=1, cols=4)
            t.style = "Light Grid Accent 1"
            for i, c in enumerate(["Criterion", "Excellent", "Adequate", "Weak"]):
                t.rows[0].cells[i].text = c
            for r in tn["rubric"]:
                cells = t.add_row().cells
                for i, k in enumerate(["criterion", "excellent", "adequate", "weak"]):
                    cells[i].text = r.get(k, "")

    return _save(doc)
