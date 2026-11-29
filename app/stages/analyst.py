from pydantic import BaseModel

from app import llm
from app.config import get_settings
from app.contracts import Claim, ClaimTable, Evidence

SYSTEM_PROMPT = (
    "You are a research analyst for a Dubai business-setup research copilot. "
    "You receive the evidence extracted for ONE research question and merge it into a claim table.\n\n"
    "Rules:\n"
    "1. Each claim is ONE factual statement accompanied by the list of source_ids that support it.\n"
    "2. Corroboration: when the same fact is stated by 2 or more sources, merge them into ONE claim "
    "listing ALL supporting source_ids.\n"
    "3. Conflicts: when sources disagree on a fact, number, fee, or requirement, keep ONE claim with "
    "conflict=true and a specific conflict_note describing the exact disagreement (for example: "
    '"IFZA says AED 12,500/yr, DET page says AED 5,750 for e-trader"). NEVER average numbers and '
    "NEVER resolve conflicts silently.\n"
    "4. Only include claims supported by at least one provided evidence entry, and only use exact "
    "source_id values from the provided evidence.\n"
    "5. Set coverage to 'answered' if there are 2 or more solid claims, 'partial' if there is 1 claim, "
    "or 'missing' if there are 0 claims.\n\n"
    'Return ONLY JSON matching: {"claims": [{"text": str, "source_ids": [str], "conflict": bool, '
    '"conflict_note": str|null}], "coverage": "answered"|"partial"|"missing"}.'
)


class _ClaimItem(BaseModel):
    text: str
    source_ids: list[str]
    conflict: bool = False
    conflict_note: str | None = None


class _ClaimTableOut(BaseModel):
    claims: list[_ClaimItem] = []
    coverage: str = "missing"


def _normalize_evidence(evidence: list[Evidence] | list[dict]) -> list[dict]:
    normalized: list[dict] = []
    for item in evidence:
        if isinstance(item, Evidence) or hasattr(item, "model_dump"):
            normalized.append(item.model_dump())
        elif isinstance(item, dict):
            normalized.append(dict(item))
    return normalized


def _resolve_source_ids(
    raw_ids: list[str],
    valid_source_ids: set[str],
    evidence_id_map: dict[str, str],
) -> list[str]:
    resolved: list[str] = []
    for sid in raw_ids:
        target = sid if sid in valid_source_ids else evidence_id_map.get(sid)
        if target and target not in resolved:
            resolved.append(target)
    return resolved


def _compute_coverage(claims: list[Claim]) -> str:
    if len(claims) >= 2:
        return "answered"
    if len(claims) == 1:
        return "partial"
    return "missing"


async def analyze(
    question_id: str,
    question_text: str,
    evidence: list[Evidence] | list[dict],
    steering: list[str] | None = None,
) -> ClaimTable:
    normalized = _normalize_evidence(evidence)
    if not normalized:
        return ClaimTable(
            question_id=question_id,
            question_text=question_text,
            claims=[],
            coverage="missing",
        )

    settings = get_settings()
    if settings.fake_mode:
        return _fake_analyze(question_id, question_text, normalized)

    valid_source_ids = {str(e["source_id"]) for e in normalized if e.get("source_id")}
    evidence_id_map = {
        str(e["id"]): str(e["source_id"]) for e in normalized if e.get("id")
    }
    ordered = sorted(
        normalized, key=lambda e: float(e.get("relevance") or 0), reverse=True
    )
    user = (
        f"Research question: {question_text}\n\n"
        "Evidence entries (source_id | relevance | finding | quote):\n"
        + "\n".join(
            f"- {e.get('source_id', '')} | {float(e.get('relevance') or 0):.2f} | "
            f"{e.get('finding', '')} | quote: {e.get('quote', '')}"
            for e in ordered
        )
        + "\n\nIn each claim's source_ids list, use ONLY source_id values exactly as shown "
        "above (the second field of each entry). Never use any other identifier."
    )
    result = await llm.complete_json(SYSTEM_PROMPT, user, _ClaimTableOut, steering)

    claims: list[Claim] = []
    for item in result.claims:
        text = item.text.strip()
        if not text:
            continue
        filtered_sources = _resolve_source_ids(
            item.source_ids, valid_source_ids, evidence_id_map
        )
        if not filtered_sources:
            continue
        conflict_note = (
            item.conflict_note.strip()
            if (item.conflict and item.conflict_note)
            else None
        )
        if item.conflict and not conflict_note:
            conflict_note = "Sources report conflicting information on this claim."
        claims.append(
            Claim(
                text=text,
                source_ids=filtered_sources,
                conflict=item.conflict,
                conflict_note=conflict_note,
            )
        )

    return ClaimTable(
        question_id=question_id,
        question_text=question_text,
        claims=claims,
        coverage=_compute_coverage(claims),
    )


def _fake_analyze(
    question_id: str, question_text: str, evidence: list[dict]
) -> ClaimTable:
    merged: dict[str, list[str]] = {}
    original_text: dict[str, str] = {}
    for entry in evidence:
        finding = str(entry.get("finding", "")).strip()
        source_id = str(entry.get("source_id", "")).strip()
        if not finding or not source_id:
            continue
        key = finding.lower()
        if key not in merged:
            merged[key] = []
            original_text[key] = finding
        if source_id not in merged[key]:
            merged[key].append(source_id)

    claims = [
        Claim(text=original_text[key], source_ids=sids, conflict=False)
        for key, sids in merged.items()
    ]
    return ClaimTable(
        question_id=question_id,
        question_text=question_text,
        claims=claims,
        coverage=_compute_coverage(claims),
    )
