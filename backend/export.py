"""Word (.docx) export of the student case and the teaching note."""
import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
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


def build_docx(case: dict, pkg: dict, include_case=True, include_tn=False, author: str = "") -> bytes:
    case, pkg, author = _clean(dict(case)), _clean(pkg), _clean(author)
    bp, nar = pkg.get("blueprint", {}), pkg.get("narrative", {})
    ex, tn = pkg.get("exhibits", {}), pkg.get("teaching_note", {})
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Georgia"
    st.font.size = Pt(11)

    if include_case:
        h = doc.add_heading(bp.get("title", case["title"]), 0)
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

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
