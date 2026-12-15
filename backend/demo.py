"""Demo mode: realistic sample output without calling the AI service.

Lets a department try every screen of Casewright (and train colleagues) before an
AI provider is configured. All content here is illustrative.
"""
import re
import time


def _first_sentence(text: str, n: int = 220) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    return (t[:n] + "…") if len(t) > n else t


def analysis(source_text: str, ctx: dict) -> dict:
    return {
        "headline": "Retailer's loyalty slides despite a growing digital footprint",
        "summary": _first_sentence(source_text, 400) or "Sample analysis of the submitted source.",
        "key_facts": [
            "A large Indian omnichannel retailer expanded its app and e-commerce presence over three years.",
            "Repeat-purchase rates and loyalty-programme activity fell over the same period.",
            "Competitors from quick-commerce and marketplace platforms intensified price and speed competition.",
        ],
        "figures": [
            {"label": "Stores", "value": "1,150", "source_quote": "Illustrative (demo mode)"},
            {"label": "Loyalty members", "value": "38 million", "source_quote": "Illustrative (demo mode)"},
        ],
        "actors": [
            {"name": "Chief Customer Officer", "type": "executive", "relevance": "Owns loyalty strategy"},
            {"name": "Quick-commerce rivals", "type": "competitor", "relevance": "Erode basket share"},
        ],
        "tensions": ["Digital scale vs. customer intimacy", "Discount-led vs. experience-led loyalty"],
        "suggested_context": {
            "industry": ctx.get("industry") or "Retail",
            "function": ctx.get("function") or "Marketing",
            "role": ctx.get("role") or "Chief Customer Officer",
            "maturity": ctx.get("maturity") or "Mature incumbent",
            "geography": ctx.get("geography") or "India",
        },
        "case_worthiness": 82,
        "case_worthiness_reason": "Clear protagonist, open decision, rich trade-offs and data.",
    }


def package(source_text: str, ctx: dict, on_stage=None) -> dict:
    from .ai import STAGES
    for s in STAGES:
        if on_stage:
            on_stage(*s)
        time.sleep(0.4)
    a = analysis(source_text, ctx)
    for k, v in a["suggested_context"].items():
        ctx.setdefault(k, v)
        if not ctx.get(k):
            ctx[k] = v
    return {
        "demo": True,
        "context": ctx,
        "analysis": a,
        "blueprint": {
            "title": "Bharat Bazaar: Winning Back the Loyal Shopper",
            "subtitle": "Rethinking loyalty at an omnichannel retailer",
            "protagonist": {"name": "Meera Iyer", "title": "Chief Customer Officer",
                            "background": "Illustrative protagonist. Joined from a consumer-goods company in 2021 to lead loyalty and CRM."},
            "organisation": {"name": "Bharat Bazaar Retail Ltd.", "description": "A disguised Indian omnichannel retailer with 1,150 stores, an app and a 38-million-member loyalty programme.", "disguised": True},
            "decision_date": "March 2026",
            "central_dilemma": "Digital investment grew reach but not loyalty. Should the company double down on discounts, rebuild loyalty around paid membership, or redirect spend to in-store experience?",
            "decision_question": "Which loyalty strategy should Meera recommend to the board for FY2027, and how should she fund it?",
            "options": [
                {"name": "Deeper points and discounts", "description": "Raise earn rates and run app-only offers.", "pros": ["Fast to launch", "Directly counters rivals' prices"], "cons": ["Margin erosion", "Trains deal-seeking"]},
                {"name": "Paid membership (Bazaar Plus)", "description": "A ₹999/year tier with free delivery, early access and exclusive brands.", "pros": ["Locks in high-value shoppers", "New revenue stream"], "cons": ["Adoption risk", "Delivery cost"]},
                {"name": "Store-led experience", "description": "Redirect digital spend to assisted selling, community events and returns convenience.", "pros": ["Uses the store network advantage"], "cons": ["Slow, hard to measure"]},
            ],
            "learning_objectives": [
                "Diagnose why customer acquisition and loyalty can move in opposite directions.",
                "Evaluate loyalty programme economics using customer lifetime value.",
                "Compare discount-led and value-led retention strategies.",
                "Build a board-ready recommendation under budget constraints.",
            ],
            "frameworks": ["Customer lifetime value", "Loyalty ladder", "Omnichannel customer journey", "Jobs to be done"],
            "outline": ["The board meeting", "India's retail landscape", "Bharat Bazaar's journey", "The loyalty puzzle", "Three options", "Meera's decision"],
            "courses": ["Marketing Management", "Retail Management", "Customer Analytics"],
        },
        "narrative": {
            "opening": "On a humid March evening in 2026, Meera Iyer, Chief Customer Officer of Bharat Bazaar Retail, looked at the dashboard that had cost her a good night's sleep. App downloads had doubled in two years. Online orders were up 64 percent. Yet the share of customers who returned within 90 days had slipped for the sixth quarter in a row.\n\nThe board would meet in three weeks. The chairman's question to her had been short: \"We built the digital store you asked for. Why are our customers leaving?\"",
            "sections": [
                {"heading": "India's Retail Landscape", "body": "India's organised retail market had grown quickly after 2020, driven by rising incomes, smartphone adoption and digital payments. Quick-commerce players promised delivery in ten minutes, and marketplaces competed with deep discounts (Exhibit 1).\n\n(Demo mode: this section would contain several paragraphs written from your source.)"},
                {"heading": "Bharat Bazaar's Journey", "body": "Founded as a single department store in 1998, Bharat Bazaar grew to 1,150 stores across 210 cities. Its 'Bazaar Points' programme, launched in 2012, had 38 million members (Exhibit 2)."},
                {"heading": "The Loyalty Puzzle", "body": "Internal analysis showed that customers acquired through app discounts had a 90-day repeat rate of 21 percent, against 46 percent for store-acquired customers (Exhibit 3)."},
                {"heading": "Three Options", "body": "Meera's team had narrowed the choices to three: deepen points and discounts, launch a paid membership called Bazaar Plus, or redirect spend to the in-store experience (Exhibit 4)."},
            ],
            "closing": "As she closed her laptop, Meera knew the board wanted a clear answer and a budget that added up. Whatever she chose would shape how 38 million members thought about Bharat Bazaar for years to come.",
        },
        "exhibits": {
            "stakeholders": [
                {"name": "Meera Iyer", "role": "Chief Customer Officer", "interests": "Restore repeat purchase", "position": "Leans to paid membership", "influence": "High", "quote": "\"We bought traffic. We didn't build relationships.\" (illustrative)"},
                {"name": "CFO", "role": "Finance", "interests": "Protect gross margin", "position": "Opposes deeper discounts", "influence": "High", "quote": "\"Every extra point is margin we never see again.\" (illustrative)"},
                {"name": "Head of Stores", "role": "Operations", "interests": "Footfall and store relevance", "position": "Favours store-led option", "influence": "Medium", "quote": "\"Our stores are our moat.\" (illustrative)"},
                {"name": "Loyal shoppers", "role": "Customers", "interests": "Value, convenience, recognition", "position": "Mixed", "influence": "High", "quote": "\"The app keeps sending offers I don't need.\" (illustrative)"},
            ],
            "exhibits": [
                {"title": "Indian organised retail by channel (₹ '000 crore)", "kind": "market", "columns": ["Channel", "FY2023", "FY2025", "CAGR"], "rows": [["Modern trade stores", "520", "610", "8.3%"], ["E-commerce marketplaces", "310", "430", "17.8%"], ["Quick commerce", "35", "110", "77.3%"]], "note": "Illustrative figures (demo mode).", "source": "Illustrative, prepared by case writer"},
                {"title": "Bharat Bazaar key metrics", "kind": "financials", "columns": ["Metric", "FY2023", "FY2024", "FY2025"], "rows": [["Revenue (₹ crore)", "18,400", "19,900", "21,050"], ["Online share of revenue", "9%", "14%", "19%"], ["Loyalty members (m)", "31", "35", "38"], ["Active members (%)", "58%", "51%", "44%"]], "note": "Illustrative figures (demo mode).", "source": "Illustrative, prepared by case writer"},
                {"title": "90-day repeat rate by acquisition channel", "kind": "customer", "columns": ["Acquisition channel", "Share of new customers", "90-day repeat rate"], "rows": [["App discount campaign", "52%", "21%"], ["Store walk-in", "33%", "46%"], ["Referral", "15%", "39%"]], "note": "Illustrative figures (demo mode).", "source": "Illustrative, prepared by case writer"},
                {"title": "Option economics (Year 1, ₹ crore)", "kind": "financials", "columns": ["Option", "Investment", "Expected incremental gross margin", "Payback (months)"], "rows": [["Deeper points", "420", "310", "16"], ["Bazaar Plus", "260", "290", "11"], ["Store experience", "300", "240", "15"]], "note": "Illustrative figures (demo mode).", "source": "Illustrative, prepared by case writer"},
            ],
        },
        "teaching_note": {
            "synopsis": "Meera Iyer must recommend a loyalty strategy after digital growth failed to lift repeat purchase. Students weigh discount-led, membership-led and store-led options using customer and financial data.",
            "audience": "MBA core marketing or retail management; also executive education.",
            "learning_objectives": ["Diagnose acquisition-retention trade-offs", "Apply CLV to loyalty choices", "Structure a board recommendation"],
            "assignment_questions": [
                "Why has loyalty declined even as digital reach grew?",
                "Using Exhibits 3 and 4, which option creates the most value over two years?",
                "What should Meera recommend, and how should she measure success?",
            ],
            "pre_reading": ["A primer on customer lifetime value", "An article on designing paid membership programmes"],
            "session_plan": [
                {"segment": "Opening vote", "minutes": 5, "questions": ["Which option would you pick right now?"], "instructor_notes": "Record the vote on the board."},
                {"segment": "Diagnosis", "minutes": 20, "questions": ["What is really driving churn?"], "instructor_notes": "Push students to Exhibit 3."},
                {"segment": "Option analysis", "minutes": 35, "questions": ["What are the economics of each option?"], "instructor_notes": "Compute payback and CLV uplift."},
                {"segment": "Recommendation and wrap-up", "minutes": 20, "questions": ["What would you tell the board?"], "instructor_notes": "Re-vote and close with key takeaways."},
            ],
            "analysis": [
                {"question": "Why has loyalty declined?", "model_answer": "Discount-acquired customers repeat at less than half the rate of store-acquired customers, so the mix shift towards app campaigns lowered average loyalty."},
                {"question": "Which option creates most value?", "model_answer": "Bazaar Plus has the shortest payback (11 months) and lowest investment, but depends on adoption assumptions students should stress-test."},
            ],
            "board_plan": "Left board: diagnosis. Centre: three options with economics. Right: recommendation and KPIs.",
            "quantitative_walkthrough": "Compute payback = investment / (incremental margin / 12) for each option and compare.",
            "epilogue": "Professors can describe a hypothetical pilot of Bazaar Plus in two cities as a follow-up.",
            "rubric": [
                {"criterion": "Diagnosis", "excellent": "Links mix shift to repeat rate with data", "adequate": "Identifies discounts as an issue", "weak": "Generic statements"},
                {"criterion": "Use of data", "excellent": "Correct calculations from exhibits", "adequate": "Some numbers used", "weak": "No numbers"},
                {"criterion": "Recommendation", "excellent": "Clear, funded, measurable", "adequate": "Clear but unfunded", "weak": "Vague"},
            ],
        },
        "quality": {
            "overall_score": 0,
            "checks": [{"name": "Demo mode", "passed": False, "note": "This is sample content. Ask your administrator to add an AI provider to generate real cases."}],
            "source_fidelity": "Demo mode: the case is a sample and is not based on your source.",
            "illustrative_elements": ["All names, figures and quotes in this demo case."],
            "suggestions": ["Add an AI provider in the admin panel to generate a real case."],
        },
    }


def screen(items, industries, keywords):
    out = []
    terms = [t.lower() for t in (industries or []) + (keywords or [])]
    decision_words = ("plans", "considers", "weighs", "struggl", "decline", "launch", "acquir", "merger", "layoff",
                      "expan", "exit", "strategy", "pivot", "crisis", "loss", "turnaround", "invest")
    for i, it in enumerate(items):
        text = (it["title"] + " " + it.get("summary", "")).lower()
        score = 35 + 12 * sum(t in text for t in terms) + 10 * sum(w in text for w in decision_words)
        out.append({"index": i, "score": min(score, 95), "industry": (industries or ["General"])[0],
                    "dilemma": "What should leadership decide next? (demo scoring)",
                    "rationale": "Keyword-based demo score; add an AI provider for AI screening."})
    return out


def materials(kind: str, pkg: dict) -> dict:
    """Sample learning materials for the demo case or any other."""
    time.sleep(0.2)
    title = str((pkg.get("blueprint") or {}).get("title") or "this case")
    if kind == "cards":
        types = ["concept", "fact", "framework", "question", "scenario", "critical_thinking", "application", "takeaway"]
        return {"cards": [{"type": t, "front": f"Sample {t.replace('_', ' ')} card on {title}",
                           "back": "(Demo mode) An answer written from the case would appear here.",
                           "basis": "Opening"} for t in types]}
    if kind == "roleplay":
        role = {"responsibilities": "Argue this view in the meeting.", "public_context": "Known to everyone.",
                "private_brief": "(Demo mode, illustrative) Only this player knows this.",
                "objectives": ["Protect your area"], "constraints": ["No extra budget"]}
        return {"title": f"Sample role-play: {title}", "scenario": "The leadership team meets to decide.",
                "background": "(Demo mode) Background drawn from the case.",
                "learning_objectives": ["Argue a decision from another point of view"],
                "roles": [{"name": "Decision maker", **role}, {"name": "Finance head", **role}],
                "decision_points": ["Which option to recommend"], "tensions": ["Growth against margin"],
                "discussion_prompts": ["What would change your mind?"],
                "flow": [{"phase": "Preparation", "minutes": 15, "activity": "Read your brief"},
                         {"phase": "Meeting", "minutes": 40, "activity": "Reach a decision"}],
                "instructor_guidance": "Let the groups disagree before steering.",
                "debrief_questions": ["Whose interests were left out?"],
                "evaluation": [{"criterion": "Use of evidence", "excellent": "Cites exhibits",
                                "adequate": "Some evidence", "weak": "Opinion only"}]}
    if kind == "infographic":
        def items(*rows):
            return [{"label": a, "value": b, "detail": c} for a, b, c in rows]
        return {"title": title, "takeaway": "(Demo mode) Sample figures, not taken from the case.", "panels": [
            {"type": "figures", "title": "Key figures", "items": items(
                ("Stores", "40", "Across three states"), ("Annual sales", "120 crore", "Last financial year"),
                ("Shoppers lost", "18%", "Compared with a year earlier"))},
            {"type": "chart", "title": "Sales (crore)", "items": items(
                ("FY2023", "110", ""), ("FY2024", "134", ""), ("FY2025", "120", ""))},
            {"type": "timeline", "title": "How it happened", "items": items(
                ("2021", "", "Loyalty programme launched"), ("2023", "", "A rival opens nearby"),
                ("2025", "", "The board asks for a plan"))},
            {"type": "options", "title": "Options", "items": items(
                ("Refresh stores", "", "Costly and slow"), ("Cut prices", "", "Hurts margin"),
                ("Home delivery", "", "New skills needed"))}]}
    activity = {"objective": "Apply the case", "minutes": 20, "instructions": "(Demo mode) Work in groups of four.",
                "prompts": ["What matters most?"], "guidance": "Collect views on the board."}
    return {"activities": [{"type": "Discussion", "title": "Opening discussion", **activity},
                           {"type": "Debate", "title": "Option debate", **activity}],
            "quiz": [{"question": f"Sample question {n}", "choices": ["First", "Second", "Third"], "answer": 0,
                      "explanation": "(Demo mode) Why the first is right.", "basis": "Opening"} for n in (1, 2, 3)],
            "reflection_questions": ["What would you have done?"]}


def ideas(topic: str, items: list[dict]) -> list[dict]:
    """Sample case ideas for demo mode: one per news item, with a placeholder decision."""
    return [{"title": f"{it['title'].split(' - ')[0][:120]}: what should the company do next?",
             "protagonist": "A senior manager of the company in the story",
             "dilemma": "What should leadership decide next? (demo mode: a sample, not written from the news)",
             "why": "Students weigh the trade-offs the story raises. Add an AI provider for ideas written from the news.",
             "concepts": ["Strategy", "Decision-making"], "industry": "General", "lead": i, "also": []}
            for i, it in enumerate(items[:3])]
