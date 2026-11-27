from app import llm
from app.config import get_settings
from app.contracts import PlanOutput

SYSTEM_PROMPT = (
    "You are a research planner for Dubai and UAE business-setup questions. "
    "Given a user's business-setup topic and optional constraints, produce:\n"
    "1. objective: a precise one-sentence restatement of the user's goal.\n"
    "2. constraints: 0-3 concrete constraints derived from the user's request (budget, residency, activity, jurisdiction, timeline).\n"
    "3. questions: 4-6 independently answerable, specific research questions covering:\n"
    "   - legal structure, licences, and issuing authorities\n"
    "   - total costs (licence fees, visa fees, office/premises or flexi-desk)\n"
    "   - step-by-step setup process and expected timeline\n"
    "   - authority jurisdictions (mainland vs free zone differences)\n"
    "   - eligibility conditions, residency/nationality rules, and activity restrictions\n\n"
    "Every question MUST be concrete and searchable. Never produce vague or generic questions.\n"
    'Bad example: "tell me about licenses"\n'
    'Good example: "which authorities issue e-trader licenses and what are the eligibility conditions"\n\n'
    'Return ONLY a JSON object matching: {"objective": str, "constraints": [str], "questions": [str]}.'
)


async def plan(
    topic: str,
    constraints: list[str] | None = None,
    steering: list[str] | None = None,
) -> PlanOutput:
    settings = get_settings()
    if settings.fake_mode:
        return _fake_plan(topic, constraints)
    user = f"Topic: {topic.strip()}"
    clean_constraints = [c.strip() for c in (constraints or []) if c and c.strip()]
    if clean_constraints:
        user += "\nConstraints: " + "; ".join(clean_constraints)
    result = await llm.complete_json(SYSTEM_PROMPT, user, PlanOutput, steering)
    return _tidy_plan(result)


def _tidy_plan(result: PlanOutput) -> PlanOutput:
    questions = list(
        dict.fromkeys(q.strip() for q in result.questions if q and q.strip())
    )
    if len(questions) < 4:
        questions = [q.strip() for q in result.questions]
    constraints = list(
        dict.fromkeys(c.strip() for c in result.constraints if c and c.strip())
    )[:3]
    return PlanOutput(
        objective=result.objective.strip(), constraints=constraints, questions=questions
    )


_QUESTION_WORDS = {
    "what",
    "which",
    "how",
    "can",
    "do",
    "does",
    "is",
    "are",
    "should",
    "where",
    "when",
    "who",
}


def _fake_plan(topic: str, constraints: list[str] | None = None) -> PlanOutput:
    subject = topic.strip().rstrip(".?") or "set up a business in Dubai"
    clean_constraints = [c.strip() for c in (constraints or []) if c and c.strip()][:3]
    constraint_note = (
        f" (constraints: {'; '.join(clean_constraints)})" if clean_constraints else ""
    )
    first_word = subject.split()[0].lower() if subject.split() else ""
    if topic.strip().endswith("?") or first_word in _QUESTION_WORDS:
        goal, ctx = f'answer: "{subject}?"', f' (case: "{subject}")'
    else:
        goal, ctx = subject, f" to {subject}"
    questions = [
        f"Which Dubai authorities issue the required licences and legal structures{ctx}?",
        f"What are the total costs (licence fees, visa fees, and premises){ctx}?",
        f"What is the step-by-step application process and expected timeline{ctx}?",
        f"Mainland vs free zone: which jurisdiction fits and what key rules differ{ctx}?",
        f"What eligibility conditions, residency rules, or activity restrictions apply{ctx}?",
    ]
    objective_verb = "Determine how to " if goal == subject else "Research and "
    return PlanOutput(
        objective=(
            f"{objective_verb}{goal}, covering issuing authorities, costs, "
            f"process, jurisdiction choice, and eligibility{constraint_note}."
        ),
        constraints=clean_constraints,
        questions=questions,
    )
