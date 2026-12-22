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
        def panel(type_, name, *rows):
            return {"type": type_, "title": name, "items": items(*rows)}
        return {"title": title, "question": "(Demo mode) How can the company win its shoppers back without hurting margin?",
                "takeaway": "(Demo mode) Sample figures, not taken from the case.", "panels": [
            panel("snapshot", "Company snapshot", ("Industry", "Grocery retail", ""), ("Stores", "40", ""), ("Region", "Three states", "")),
            panel("timeline", "Background", ("2021", "", "Loyalty programme launched"), ("2023", "", "A rival opens nearby"),
                  ("2025", "", "The board asks for a plan")),
            panel("situation", "The situation now", ("Footfall is falling", "", "Fewer visits each month"),
                  ("A rival is nearby", "", "Lower prices, newer stores"), ("Board deadline", "", "A plan is due in three weeks")),
            panel("problem", "The central problem", ("Win shoppers back or protect margin?", "", "Each fix for one hurts the other.")),
            panel("figures", "Key facts and figures", ("Stores", "40", "Across three states"), ("Annual sales", "120 crore", "Last financial year"),
                  ("Shoppers lost", "18%", "Compared with a year earlier")),
            panel("chart", "Sales (crore)", ("FY2023", "110", ""), ("FY2024", "134", ""), ("FY2025", "120", "")),
            panel("stakeholders", "Who is affected", ("Shoppers", "", "Fair prices and service"), ("Store staff", "", "Secure jobs"),
                  ("The board", "", "A credible plan")),
            panel("challenges", "Key challenges", ("Falling loyalty", "", "Members buy less"), ("Thin margins", "", "Little room to cut prices"),
                  ("Old stores", "", "Costly to refresh")),
            panel("options", "Choices and trade-offs", ("Refresh stores", "", "Better visits; costly and slow"),
                  ("Cut prices", "", "Quick; hurts margin"), ("Home delivery", "", "New reach; new skills needed")),
            panel("constraints", "Constraints", ("Money", "", "Limited budget this year"), ("Time", "", "Board meets in three weeks"),
                  ("Capability", "", "No delivery team yet")),
            panel("task", "Your challenge", ("Your challenge", "", "Take the CEO's position and propose a practical way forward.")),
            panel("output", "What to present", ("Recommendation", "", "Which option, and why"), ("Justification", "", "Evidence from the exhibits"),
                  ("Plan", "", "First 90 days and how to measure success"))]}
    if kind == "snapshot":
        return {"title": title, "situation": "(Demo mode) A short, plain summary of the situation would appear here.",
                "decision": "(Demo mode) Who must decide what, and the main tension, without a recommendation.",
                "facts": [{"fact": "Stores across three states.", "value": "40", "basis": "Opening"},
                          {"fact": "Annual sales last financial year.", "value": "120 crore", "basis": "Exhibit 1"},
                          {"fact": "Shoppers lost compared with a year earlier.", "value": "18%", "basis": "Exhibit 1"},
                          {"fact": "A rival opened nearby in 2023.", "value": "", "basis": "Opening"}],
                "stakeholders": [{"name": "Decision maker", "wants": "A decision the board will back."},
                                 {"name": "Finance head", "wants": "To protect margin."}],
                "before_class": ["What would change your mind?", "Whose interests are left out?"],
                "check": [{"question": "How many stores does the company run?", "answer": "(Demo mode) A sentence taken from the case.", "basis": "Opening"},
                          {"question": "What did the board ask for?", "answer": "(Demo mode) A sentence taken from the case.", "basis": "Opening"}]}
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


def arena_content(case: dict, pkg: dict, reg: list[dict]) -> dict:
    """Case Arena content built deterministically from the package (no AI call, teaching note not used for
    anything students see). Same shape as arena.BLUEPRINT_SCHEMA."""
    bp, ex, a = pkg.get("blueprint") or {}, pkg.get("exhibits") or {}, pkg.get("analysis") or {}
    prot = (bp.get("protagonist") or {}).get("name") or "the protagonist"
    org = (bp.get("organisation") or {}).get("name") or "the company"
    opts = [o for o in bp.get("options") or [] if o.get("name")]
    stakes = [s for s in ex.get("stakeholders") or [] if s.get("name")]
    by_kind = lambda k: [e["id"] for e in reg if e["kind"] == k]  # noqa: E731
    facts, figs, texts = by_kind("fact"), by_kind("figure"), by_kind("case_text")
    ev = (facts + figs)[:4]
    dq = bp.get("decision_question") or "What should the company do?"
    rt = lambda mode, title, instr, evid, clue: {  # noqa: E731
        "mode": mode, "title": title, "purpose": "", "instructions": instr, "evidence": evid, "clue": clue,
        "prep": "Project the case poster while teams work."}
    fig_clue = f"Look closely at {figs[0]}." if figs else "Compare the figures in the exhibits."
    round_texts = [
        rt("first_mover", "First Diagnosis", f"You are {prot}'s advisory team. In one sharp diagnosis, name the root "
           "cause behind the situation at " + org + ", separate it from the symptoms, and give an initial recommendation.",
           ev, fig_clue),
        rt("boardroom", "Boardroom Battle", f"You are the leadership team. {dq} Choose one option or formulate your "
           "own, and defend it with evidence, assumptions, benefits and trade-offs.", ev + texts[-1:], fig_clue),
        rt("plot_twist", "Plot Twist", "Something has just changed. Revisit the decision you committed to: what do you "
           "change, what do you keep, and why?", ev[:2], "Which assumption in your decision does the twist hit?"),
        rt("make_it_work", "Make It Work!", "Turn your recommendation into a plan the organisation could start on "
           "Monday: actions in sequence, owners, resources, timeline, KPIs, dependencies and contingencies.", ev,
           "Which capability does the organisation already have?"),
        rt("pitch", "60-Second Boardroom Pitch", f"Pitch your recommendation to the board of {org} in sixty seconds: "
           "problem, decision, evidence, what it takes, and why now.", ev[:3], "Lead with the single strongest fact."),
        rt("challenge", "Challenge Arena", "Read a rival team's answer. Identify its single most material weakness, "
           "unsupported assumption, overlooked stakeholder or implementation risk, and suggest a correction.", ev,
           "Check whether the rival's numbers are backed by the case."),
        rt("escape", "Crack the Case", "Unlock each puzzle in turn using the case evidence. Fewer attempts score more.",
           ev, "Every answer is in the case or is a clearly marked inference."),
        rt("market_shock", "Market Shock", "Allocate your budget across the levers, explain the strategic logic, then "
           "see the simulated consequences when the market shock hits.", ev, "Balance short-term and long-term effects."),
        rt("negotiation", "Stakeholder Negotiation", "Your team represents one stakeholder. Meet the paired team, "
           "negotiate toward an agreement, then record what was agreed.", ev[:2], "Ask what the other side cannot give up."),
        rt("wildcard", "The Wildcard", "A surprise constraint has been drawn. Respond to it and show why your answer still "
           "holds up.", ev[:2], "Re-read the constraints in the case."),
    ]
    tensions = a.get("tensions") or []
    twists = [
        {"title": "A rival matches your move", "type": "competitor", "evidence": facts[-1:],
         "description": "Hypothetical: within a month, the strongest competitor launches a near-identical offer at a lower price."},
        {"title": "Budget cut by a third", "type": "funding", "evidence": figs[:1],
         "description": "Hypothetical: the board cuts next year's budget for this initiative by a third."},
        {"title": "Customer backlash goes viral", "type": "customer_backlash", "evidence": facts[:1],
         "description": "Hypothetical: a complaint about the current programme goes viral and the press asks for comment."},
    ]
    puzzles = []
    if figs:
        f0 = next((e for e in reg if e["id"] == figs[0]), None)
        if f0:
            puzzles.append({"kind": "evidence_match", "prompt": f"Which evidence item supports the claim: “{f0['text'][:120]}”?",
                            "options": [figs[0]] + [x for x in (facts + texts)[:3] if x != figs[0]],
                            "answer_index": 0, "explanation": f"{figs[0]} states this directly.", "evidence": [figs[0]],
                            "inference": False, "hint": "It is a figure, not a narrative fact."})
    if opts:
        puzzles.append({"kind": "missing_information", "prompt": f"Which option does the case present as a choice for {prot}?",
                        "options": [opts[0]["name"], "Selling the company", "Closing every store", "Doing nothing is not discussed"],
                        "answer_index": 0, "explanation": "It is one of the options listed in the case.",
                        "evidence": texts[-1:], "inference": False, "hint": "Look at the options section."})
    if stakes:
        s0 = stakes[0]
        puzzles.append({"kind": "exposed_stakeholder", "prompt": f"Whose position is described as: “{(s0.get('position') or '')[:90]}”?",
                        "options": [s0["name"]] + [s["name"] for s in stakes[1:4]] or [s0["name"], "Nobody"],
                        "answer_index": 0, "explanation": "See the stakeholder exhibit.", "evidence": [],
                        "inference": False, "hint": "Check the stakeholder map."})
    if tensions:
        puzzles.append({"kind": "root_cause", "prompt": "Which tension does the case identify?",
                        "options": [tensions[0], "Too few stores", "A shortage of products", "Lack of a website"],
                        "answer_index": 0, "explanation": "It is listed as a key tension in the case.", "evidence": facts[:1],
                        "inference": True, "hint": "Think about what the company traded off."})
    while len(puzzles) < 3:
        puzzles.append({"kind": "timeline", "prompt": "What comes first in the case's story?",
                        "options": ["The situation described in the opening", "The board decision", "The outcome"],
                        "answer_index": 0, "explanation": "The decision is still open at the end of the case.",
                        "evidence": texts[:1], "inference": True, "hint": "The case ends before the decision."})
    lever = lambda n, d, **e: {"name": n, "description": d, "effects": {m: e.get(m, 0) for m in  # noqa: E731
                               ("revenue", "cost", "customer_sentiment", "reputation", "market_share", "morale")}}
    levers = [lever(o["name"], o.get("description", ""), revenue=3 - i, cost=-2 + i, customer_sentiment=1 + i,
                    reputation=i, market_share=2 - i, morale=i - 1) for i, o in enumerate(opts[:3])] or [
        lever("Price and promotions", "Spend on discounts", revenue=3, cost=-3, customer_sentiment=1),
        lever("Customer experience", "Spend on service and stores", revenue=1, cost=-1, customer_sentiment=3, morale=2)]
    return {
        "case_type": "decision", "industry": (pkg.get("context") or {}).get("industry", ""),
        "recommended_preset": "classic",
        "recommendation_reason": "The case has a clear decision with several defensible options (demo mode).",
        "extract": {"protagonist": prot, "decision_authority": (bp.get("protagonist") or {}).get("title", ""),
                    "dilemma": bp.get("central_dilemma", ""), "deadline": bp.get("decision_date", ""),
                    "root_problem": (a.get("summary") or "")[:300], "triggers": (a.get("key_facts") or [])[:3],
                    "constraints": tensions[:3], "uncertainties": ["How customers will respond"],
                    "ethical_tensions": ["Fair treatment of customers and employees"],
                    "learning_objectives": (bp.get("learning_objectives") or [])[:4],
                    "options": [{"name": o["name"], "description": o.get("description", ""), "origin": "case",
                                 "evidence": texts[-1:]} for o in opts]},
        "round_texts": round_texts, "twists": twists, "puzzles": puzzles,
        "market": {"levers": levers,
                   "shock": {"title": "Demand shock", "description": "Hypothetical: a new low-price competitor enters "
                             "and demand softens for two quarters.",
                             "effects": {"revenue": -8, "cost": 0, "customer_sentiment": -3, "reputation": 0,
                                         "market_share": -6, "morale": -2}},
                   "assumptions": ["Effects are simple index points per 10% of budget, starting from 100.",
                                   "Effects add up; there are no interactions between levers.",
                                   "The shock applies equally to every team.",
                                   "Illustrative model for discussion, not a forecast."]},
        "roles": [{"stakeholder": s["name"] + (f" ({s.get('role')})" if s.get("role") else ""),
                   "objectives": s.get("interests", ""), "constraints": s.get("position", ""), "evidence": []}
                  for s in stakes[:6]],
        "wildcards": [], "missions": [], "team_names": [],
    }


# ---------------------------------------------------------------------------------------------- live quiz
def _perturb(value: str) -> list[str]:
    """Wrong-looking versions of a figure such as "21%" or "1,150": the same shape, a different number."""
    m = re.search(r"\d[\d,]*(?:\.\d+)?", value or "")
    if not m:
        return []
    raw = m.group(0)
    n = float(raw.replace(",", ""))
    out = []
    for f in (2.0, 0.5, 1.5, 0.75, 3.0):
        v = n * f
        if "." in raw:
            txt = f"{v:,.1f}" if "," in raw else f"{v:.1f}"
        else:
            txt = f"{round(v):,}" if "," in raw else str(round(v))
        cand = value[:m.start()] + txt + value[m.end():]
        if cand != value and cand not in out:
            out.append(cand)
    return out


def quiz_questions(case: dict, pkg: dict, count: int, time_limit: int, avoid=()) -> list[dict]:
    """Sample live-quiz questions built from what students may see (the case narrative, exhibits, stakeholders and
    key facts; never the teaching note). Deterministic: the same case always gives the same questions."""
    import random
    import zlib
    bp, ex, a = pkg.get("blueprint") or {}, pkg.get("exhibits") or {}, pkg.get("analysis") or {}
    rng = random.Random(zlib.crc32((bp.get("title") or case.get("title") or "case").encode("utf-8")))
    prot = (bp.get("protagonist") or {}).get("name") or ""
    org = (bp.get("organisation") or {}).get("name") or ""
    stakes = [s for s in ex.get("stakeholders") or [] if s.get("name")]
    opts = [o["name"] for o in bp.get("options") or [] if o.get("name")]
    kinds: dict[str, list[dict]] = {k: [] for k in ("who", "table", "figure", "fact", "stake", "option")}

    def add(kind, text, correct, pool, why, diff="medium", tf=False):
        kinds[kind].append({"text": text, "correct": correct, "pool": [p for p in pool if p and p != correct],
                            "why": why, "diff": diff, "tf": tf})

    if prot:
        pool = [s["name"] for s in stakes if s["name"] != prot] + ["The chief financial officer", "The head of stores", "An outside consultant"]
        add("who", "Who has to make the decision in this case?", prot, pool, f"{prot} is the protagonist of the case.", "easy")
    if org:
        add("who", "Which organisation is this case about?", org, ["Northwind Traders Ltd.", "Alder and Finch Co.", "Meridian Holdings"],
            f"The case is set at {org}.", "easy")
    for o in opts[:2]:
        add("option", f"Which of these is one of the options the case puts to {prot or 'the decision-maker'}?", o,
            ["Selling the company to a rival", "Laying off half of the workforce", "Ending every customer programme"],
            f"“{o}” is one of the options set out in the case.", "easy")
    for ti, e in enumerate(ex.get("exhibits") or []):
        cols, rows, title = e.get("columns") or [], e.get("rows") or [], e.get("title") or f"Exhibit {ti + 1}"
        for r in rows[:3]:
            for c in range(1, min(len(cols), len(r))):
                if not r[c]:
                    continue
                same_col = [x[c] for x in rows if len(x) > c and x[c] != r[c]]
                add("table", f"In the exhibit “{title}”, what is the value for “{r[0]}” under “{cols[c]}”?", str(r[c]),
                    same_col + [x for i, x in enumerate(r[1:], 1) if i != c] + _perturb(str(r[c])),
                    f"Exhibit {ti + 1} gives {r[c]} for {r[0]} ({cols[c]}).", "medium" if c > 1 else "easy")
    for f in a.get("figures") or []:
        if f.get("label") and f.get("value"):
            add("figure", f"What does the case give as the figure for “{f['label']}”?", str(f["value"]),
                [str(g["value"]) for g in a["figures"] if g is not f and g.get("value")] + _perturb(str(f["value"])),
                f"The case states {f['label']}: {f['value']}.", "easy")
    for i, fact in enumerate(a.get("key_facts") or []):
        fact = re.sub(r"\s+", " ", str(fact)).strip().rstrip(".")
        if not fact:
            continue
        fake = _perturb(fact) if re.search(r"\d", fact) else []
        if i % 2 and fake:
            add("fact", f"True or false: {fake[0]}.", "False", ["True"], f"The case says: {fact}.", "medium", tf=True)
        else:
            add("fact", f"True or false: {fact}.", "True", ["False"], f"The case says: {fact}.", "easy", tf=True)
    for i, s in enumerate(stakes):
        if s.get("role") and len(stakes) > 2:
            add("stake", f"Which stakeholder is described as “{s['role']}”?", s["name"],
                [x["name"] for x in stakes if x is not s] + ["The board", "A rival retailer"],
                f"{s['name']} appears in the case as {s['role']}.", "easy")
        if s.get("position") and len(stakes) > 1:
            other = stakes[(i + 1) % len(stakes)]
            fake = i % 2 and other.get("position") and other["position"] != s["position"]
            add("stake", f"True or false: {s['name']} is described as follows: “{other['position'] if fake else s['position']}”.",
                "False" if fake else "True", ["True" if fake else "False"],
                f"The case describes {s['name']}'s position as “{s['position']}”.", "medium", tf=True)
    # one question of each kind in turn, so the quiz is varied
    order, queues = [], [list(v) for v in kinds.values() if v]
    while any(queues):
        for q in queues:
            if q:
                order.append(q.pop(0))
    seen = {str(x).strip().lower() for x in avoid}
    fresh = [c for c in order if c["text"].strip().lower() not in seen] or order
    out = []
    for c in fresh[:count]:
        if c["tf"]:
            options, correct = ["True", "False"], 0 if c["correct"] == "True" else 1
        else:
            pool, picked = [], []
            for p in c["pool"]:
                if p.lower() not in {x.lower() for x in picked} and len(picked) < 3:
                    picked.append(p)
            for p in ("Not stated in the case", "None of the above", "All of the above"):
                if len(picked) < 3 and p not in picked:
                    picked.append(p)
            options = picked[:]
            correct = rng.randrange(4)
            options.insert(correct, c["correct"])
        out.append({"type": "true_false" if c["tf"] else "multiple_choice", "text": c["text"], "options": options,
                    "correct": correct, "explanation": c["why"] + " (Demo mode sample question.)",
                    "difficulty": c["diff"], "time": time_limit})
    return out

