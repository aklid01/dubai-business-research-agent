import re

from pydantic import BaseModel

from app import llm
from app.config import get_settings
from app.contracts import ClaimTable, PlanOutput, ReportOutput, SourceRecord

SYSTEM_PROMPT = (
    "You are a report writer for a Dubai business-setup research copilot. "
    "You receive the research objective, the claim tables for every research question (with exact "
    "[n] citation numbers already mapped for each claim), and the numbered Sources list.\n\n"
    "Write a structured markdown report with these exact sections in order:\n"
    "1. `# <Descriptive Title>`\n"
    "2. An objective line: `**Objective:** <objective>`\n"
    "3. `## Executive Summary` (maximum 150 words, every factual sentence cited)\n"
    "4. One `## <Question>` section for every research question, in the order given. Every factual "
    "sentence MUST end with one or more `[n]` citations taken from the claims it restates. Hedged "
    "sentences describing conflicting claims MUST also end with `[n]` citations and must present "
    "both sides without choosing or averaging. If a question has no claims, say plainly that this "
    "run found no evidence for it (no citation needed).\n\n"
    "Do NOT write a Conflicts section or a Sources section: both are appended automatically from "
    "the claim tables and source list.\n\n"
    "Strict citation and grounding rules:\n"
    "- ONLY cite `[n]` numbers that exist in the provided Sources list (`1` to `N`). Never invent "
    "citation numbers outside `1..N`.\n"
    "- Do NOT invent facts, numbers, fees, or authorities that are not present in the claim tables.\n\n"
    'Return ONLY JSON matching: {"markdown": str}.'
)

DISCLAIMER = (
    "This report is generated from public web sources for research purposes only. It is not legal, "
    "tax, or licensing advice. Confirm current requirements and fees with the issuing authority."
)
EXEC_SUMMARY_MAX_WORDS = 150
FALLBACK_NOTE = "_Note: the writer model call failed, so this report was assembled directly from the claim tables._"


class _ReportOut(BaseModel):
    markdown: str


def _extract_objective(objective: str | dict | PlanOutput) -> str:
    if hasattr(objective, "objective"):
        return str(objective.objective)
    if isinstance(objective, dict):
        return str(objective.get("objective", objective))
    return str(objective)


def _format_citations(source_ids: list[str], source_index: dict[str, int]) -> str:
    nums = list(
        dict.fromkeys(source_index[sid] for sid in source_ids if sid in source_index)
    )
    return " ".join(f"[{n}]" for n in nums)


async def write(
    objective: str | dict | PlanOutput,
    tables: list[ClaimTable],
    sources: list[SourceRecord],
    steering: list[str] | None = None,
) -> ReportOutput:
    objective_text = _extract_objective(objective)
    settings = get_settings()
    if settings.fake_mode:
        return ReportOutput(markdown=_fake_write(objective_text, tables, sources))

    source_index = {s.id: n for n, s in enumerate(sources, start=1)}
    table_lines: list[str] = []
    for table in tables:
        table_lines.append(f"Question ({table.coverage}): {table.question_text}")
        if not table.claims:
            table_lines.append("  - (no claims recorded)")
            continue
        for claim in table.claims:
            cites = _format_citations(claim.source_ids, source_index)
            cite_part = f" {cites}" if cites else ""
            conflict_part = (
                f" [CONFLICT: {claim.conflict_note}]" if claim.conflict else ""
            )
            table_lines.append(f"  - {claim.text}{cite_part}{conflict_part}")

    source_lines = [
        f"[{n}] {s.title} - {s.url} ({s.provider})"
        for n, s in enumerate(sources, start=1)
    ]
    valid_range = f"[1]..[{len(sources)}]" if sources else "(none)"
    user = (
        f"Objective: {objective_text}\n\n"
        "Claim tables:\n"
        + ("\n".join(table_lines) if table_lines else "(none)")
        + f"\n\nSources (ONLY cite numbers in {valid_range}):\n"
        + ("\n".join(source_lines) if source_lines else "(none)")
    )
    try:
        result = await llm.complete_json(SYSTEM_PROMPT, user, _ReportOut, steering)
        body = result.markdown
    except Exception:
        body = (
            FALLBACK_NOTE
            + "\n\n"
            + _template_body(objective_text, tables, source_index)
        )
    return ReportOutput(markdown=finalize_report(body, tables, sources))


def finalize_report(
    body: str, tables: list[ClaimTable], sources: list[SourceRecord]
) -> str:
    source_index = {s.id: n for n, s in enumerate(sources, start=1)}
    text = _drop_sections(
        body, ("conflict", "source", "reference", "disclaimer", "bibliograph")
    )
    text = _strip_invalid_citations(text, len(sources))
    text = _trim_executive_summary(text, EXEC_SUMMARY_MAX_WORDS)
    tail = (
        _conflicts_section(tables, source_index)
        + ["", "## Disclaimer", "", DISCLAIMER, ""]
        + _sources_section(sources)
    )
    return text.rstrip() + "\n\n" + "\n".join(tail).rstrip() + "\n"


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_CITE_RE = re.compile(r"\[(\d{1,3})\]")


def _drop_sections(markdown: str, prefixes: tuple[str, ...]) -> str:
    out: list[str] = []
    skip_level: int | None = None
    for line in markdown.splitlines():
        m = _HEADING_RE.match(line.strip())
        if m:
            level = len(m.group(1))
            if skip_level is not None and level <= skip_level:
                skip_level = None
            title = m.group(2).strip().strip("*_ ").lower()
            if skip_level is None and level >= 2 and title.startswith(prefixes):
                skip_level = level
                continue
        if skip_level is None:
            out.append(line)
    return "\n".join(out)


def _strip_invalid_citations(markdown: str, n_sources: int) -> str:
    def repl(match: re.Match) -> str:
        n = int(match.group(1))
        return match.group(0) if 1 <= n <= n_sources else ""

    text = _CITE_RE.sub(repl, markdown)
    return re.sub(r"[ \t]+([.,;:])", r"\1", text)


def _trim_executive_summary(markdown: str, max_words: int) -> str:
    lines = markdown.splitlines()
    start = None
    for i, line in enumerate(lines):
        m = _HEADING_RE.match(line.strip())
        if m and m.group(2).strip().lower().startswith("executive summary"):
            start = i
            break
    if start is None:
        return markdown
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if _HEADING_RE.match(lines[j].strip()):
            end = j
            break
    section = " ".join(l.strip() for l in lines[start + 1 : end] if l.strip())
    if len(section.split()) <= max_words:
        return markdown
    kept: list[str] = []
    count = 0
    for sentence in re.split(r"(?<=[.!?\]])\s+(?=[A-Z])", section):
        words = len(sentence.split())
        if count + words > max_words:
            break
        kept.append(sentence)
        count += words
    if not kept:
        kept = [" ".join(section.split()[:max_words])]
    return "\n".join(lines[: start + 1] + ["", " ".join(kept), ""] + lines[end:])


def _conflicts_section(
    tables: list[ClaimTable], source_index: dict[str, int]
) -> list[str]:
    lines = ["## Conflicts", ""]
    conflicts = [(t, c) for t in tables for c in t.claims if c.conflict]
    if not conflicts:
        return lines + ["No conflicting claims were found in this run.", ""]
    for _table, claim in conflicts:
        cites = _format_citations(claim.source_ids, source_index)
        note = claim.conflict_note or "Sources report conflicting information."
        lines.append(f"- {claim.text} ({note}) {cites}".rstrip())
    return lines + [""]


def _sources_section(sources: list[SourceRecord]) -> list[str]:
    lines = ["## Sources", ""]
    if not sources:
        return lines + ["No sources recorded in this run."]
    for n, source in enumerate(sources, start=1):
        lines.append(f"[{n}] {source.title} - {source.url} ({source.provider})")
    return lines


def _template_body(
    objective_text: str, tables: list[ClaimTable], source_index: dict[str, int]
) -> str:
    lines = [
        "# Dubai Business Setup Research Report",
        "",
        f"**Objective:** {objective_text}",
        "",
        "## Executive Summary",
        "",
        (
            f"This report collects the findings for {len(tables)} research questions from "
            f"{len(source_index)} consulted sources."
        ),
        "",
    ]
    for table in tables:
        lines.append(f"## {table.question_text}")
        lines.append("")
        if not table.claims:
            lines.append("_No evidence was found for this question in this run._")
            lines.append("")
            continue
        for claim in table.claims:
            cites = _format_citations(claim.source_ids, source_index)
            lines.append(f"- {claim.text} {cites}".rstrip())
        lines.append("")
    return "\n".join(lines)


def _fake_write(
    objective: str | dict | PlanOutput,
    tables: list[ClaimTable],
    sources: list[SourceRecord],
) -> str:
    objective_text = _extract_objective(objective)
    source_index = {s.id: n for n, s in enumerate(sources, start=1)}
    return finalize_report(
        _template_body(objective_text, tables, source_index), tables, sources
    )
