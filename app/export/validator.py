import re

from app.contracts import SourceRecord

CITATION_RE = re.compile(r"\[(\d{1,3}(?:\s*[,\-–]\s*\d{1,3})*)\]")
SOURCES_HEADING_RE = re.compile(
    r"^#{1,6}\s*(sources|references|bibliography|sources appendix)\b", re.IGNORECASE
)
INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (all )?(the )?(previous|prior|above) instructions",
        r"disregard (all )?(the )?(previous instructions|sources|the sources|instructions)",
        r"system prompt",
        r"\bjailbreak\b",
    )
]


def validate_report(markdown: str, sources: list[SourceRecord]) -> tuple[str, dict]:
    valid = set(range(1, len(sources) + 1))
    stats = {
        "total": 0,
        "resolved": 0,
        "orphaned_stripped": 0,
        "orphaned_rewritten": 0,
        "injection_lines_removed": 0,
        "orphans": [],
    }

    out_lines = []
    in_appendix = False
    in_code = False
    for line_no, line in enumerate((markdown or "").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            out_lines.append(line)
            continue
        if SOURCES_HEADING_RE.match(stripped):
            in_appendix = True
        elif in_appendix and re.match(r"^#{1,6}\s", stripped):
            in_appendix = False

        if not in_code and any(p.search(line) for p in INJECTION_PATTERNS):
            stats["injection_lines_removed"] += 1
            continue
        if in_appendix or in_code:
            out_lines.append(line)
            continue
        out_lines.append(_fix_line(line, line_no, valid, stats))

    cleaned = "\n".join(out_lines)
    if markdown.endswith("\n"):
        cleaned += "\n"
    return cleaned, stats


def _fix_line(line: str, line_no: int, valid: set[int], stats: dict) -> str:
    last_valid: int | None = None
    touched = False

    def replace(match: re.Match) -> str:
        nonlocal last_valid, touched
        numbers = _expand(match.group(1))
        kept: list[int] = []
        for n in numbers:
            stats["total"] += 1
            if n in valid:
                stats["resolved"] += 1
                kept.append(n)
                continue
            touched = True
            if last_valid is not None or kept:
                target = kept[-1] if kept else last_valid
                stats["orphaned_rewritten"] += 1
                stats["orphans"].append(
                    {"n": n, "action": f"rewritten->{target}", "line": line_no}
                )
                if target not in kept:
                    kept.append(target)
            else:
                stats["orphaned_stripped"] += 1
                stats["orphans"].append({"n": n, "action": "stripped", "line": line_no})
        if not kept:
            return ""
        last_valid = kept[-1]
        unique = list(dict.fromkeys(kept))
        return "[" + ", ".join(str(n) for n in unique) + "]"

    fixed = CITATION_RE.sub(replace, line)
    if touched:
        fixed = re.sub(r"[ \t]+([.,;:!?])", r"\1", fixed)
        fixed = re.sub(r"[ \t]{2,}", " ", fixed).rstrip()
    return fixed


def _expand(group: str) -> list[int]:
    numbers: list[int] = []
    for part in re.split(r"\s*,\s*", group.strip()):
        if re.search(r"[\-–]", part):
            lo, hi = (int(x) for x in re.split(r"\s*[\-–]\s*", part))
            if 0 <= hi - lo <= 20:
                numbers.extend(range(lo, hi + 1))
            else:
                numbers.extend([lo, hi])
        elif part:
            numbers.append(int(part))
    return numbers
