from enum import Enum

from pydantic import BaseModel, Field


class SessionStatus(str, Enum):
    created = "created"
    planning = "planning"
    researching = "researching"
    analyzing = "analyzing"
    coverage_gate = "coverage_gate"
    writing = "writing"
    exporting = "exporting"
    paused = "paused"
    stopped = "stopped"
    completed = "completed"
    failed = "failed"


class ControlType(str, Enum):
    pause = "pause"
    resume = "resume"
    stop = "stop"
    instruction = "instruction"
    block = "block"


class ControlCommand(BaseModel):
    type: ControlType
    payload: str | None = None


class SearchHit(BaseModel):
    url: str
    title: str
    snippet: str = ""
    provider: str = "canned"


class SourceRecord(BaseModel):
    id: str
    session_id: str
    url: str
    title: str
    domain: str
    provider: str
    fetch_status: str = "pending"


class Evidence(BaseModel):
    id: str
    source_id: str
    question_id: str
    finding: str
    quote: str
    relevance: float = Field(ge=0, le=1)


class Claim(BaseModel):
    text: str
    source_ids: list[str]
    conflict: bool = False
    conflict_note: str | None = None


class ClaimTable(BaseModel):
    question_id: str
    question_text: str
    claims: list[Claim] = []
    coverage: str = "missing"


class PlanOutput(BaseModel):
    objective: str
    constraints: list[str] = []
    questions: list[str] = Field(min_length=4, max_length=6)


class CoverageDecision(BaseModel):
    done: bool
    gap_queries: dict[str, list[str]] = {}
    reason: str = ""


class FetchResult(BaseModel):
    url: str
    status: str
    title: str = ""
    markdown: str = ""
    error: str | None = None


class ReportOutput(BaseModel):
    markdown: str


EVENT_TYPES = (
    "session_created",
    "plan_started",
    "plan_ready",
    "iteration_started",
    "query_issued",
    "source_found",
    "source_blocked",
    "source_substituted",
    "fetch_started",
    "fetch_ok",
    "fetch_blocked",
    "fetch_failed",
    "extract_skipped",
    "evidence_added",
    "conflict_found",
    "analyze_done",
    "coverage_decision",
    "circuit_breaker",
    "write_started",
    "report_ready",
    "export_done",
    "control_applied",
    "session_paused",
    "session_resumed",
    "session_stopped",
    "error",
    "token_usage",
)
