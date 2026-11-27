from pydantic import BaseModel

from app import llm
from app.config import get_settings
from app.contracts import ClaimTable, CoverageDecision

SYSTEM_PROMPT = (
    "You are a coverage evaluator for a Dubai business-setup research copilot. "
    "You receive the claim tables for all research questions along with the current iteration "
    "and maximum iteration budget.\n\n"
    "Decide whether research is complete:\n"
    "- Set done=true if remaining gaps cannot be resolved by better web search queries.\n"
    "- Otherwise set done=false and, for each partial or missing question, provide 1-2 NEW, "
    "differently-phrased search queries that improve recall (add terms like 'official', 'fees', "
    "'2026', a specific UAE/Dubai authority name such as DET or MOHRE, or free-zone names such as "
    "IFZA, DMCC, or Shams).\n"
    "- Do NOT generate gap queries for questions that are already answered.\n\n"
    'Return ONLY JSON matching: {"done": bool, "gap_queries": {"question_id": [str]}, "reason": str}.'
)


class _CoverageOut(BaseModel):
    done: bool
    gap_queries: dict[str, list[str]] = {}
    reason: str = ""


async def coverage(
    tables: list[ClaimTable],
    iteration: int,
    max_iterations: int = 2,
    steering: list[str] | None = None,
) -> CoverageDecision:
    if iteration >= max_iterations:
        return CoverageDecision(
            done=True,
            gap_queries={},
            reason="Iteration budget exhausted.",
        )

    if tables and all(t.coverage == "answered" for t in tables):
        return CoverageDecision(
            done=True,
            gap_queries={},
            reason="All research questions are answered.",
        )

    settings = get_settings()
    if settings.fake_mode:
        return _fake_coverage(tables, iteration, max_iterations)

    lines: list[str] = []
    for table in tables:
        lines.append(f"- {table.question_id} ({table.coverage}): {table.question_text}")
        for claim in table.claims:
            conflict = f" [CONFLICT: {claim.conflict_note}]" if claim.conflict else ""
            lines.append(f"    * {claim.text}{conflict}")
    user = f"Iteration: {iteration} of {max_iterations}\nQuestion tables:\n" + (
        "\n".join(lines) if lines else "(none)"
    )
    result = await llm.complete_json(SYSTEM_PROMPT, user, _CoverageOut, steering)

    incomplete_ids = {t.question_id for t in tables if t.coverage != "answered"}
    filtered_queries: dict[str, list[str]] = {}
    for qid, queries in result.gap_queries.items():
        if qid not in incomplete_ids:
            continue
        cleaned = list(
            dict.fromkeys(
                q.strip() for q in queries if isinstance(q, str) and q.strip()
            )
        )[:2]
        if cleaned:
            filtered_queries[qid] = cleaned

    done = result.done
    reason = result.reason.strip()
    if not done and not filtered_queries:
        done = True
        if not reason:
            reason = "No actionable gap queries remain."

    return CoverageDecision(
        done=done,
        gap_queries={} if done else filtered_queries,
        reason=reason,
    )


def _fake_coverage(
    tables: list[ClaimTable], iteration: int, max_iterations: int = 2
) -> CoverageDecision:
    if iteration >= max_iterations:
        return CoverageDecision(
            done=True,
            gap_queries={},
            reason="Iteration budget exhausted.",
        )
    if tables and all(t.coverage == "answered" for t in tables):
        return CoverageDecision(
            done=True,
            gap_queries={},
            reason="All research questions are answered.",
        )
    gaps: dict[str, list[str]] = {}
    for table in tables:
        if table.coverage != "answered":
            gaps[table.question_id] = [
                f"{table.question_text} official government page",
                f"{table.question_text} fees 2026",
            ]
    if not gaps:
        return CoverageDecision(
            done=True,
            gap_queries={},
            reason="All research questions are answered.",
        )
    return CoverageDecision(
        done=False,
        gap_queries=gaps,
        reason="Gaps remain and iteration budget is available.",
    )
