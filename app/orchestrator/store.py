from sqlalchemy import select

from app.contracts import ControlCommand, ControlType, SourceRecord
from app.db import SessionLocal
from app.models import (
    ControlRow,
    EvidenceRow,
    QuestionRow,
    ReportRow,
    ResearchSession,
    RunEventRow,
    SourceRow,
)
from app.orchestrator.state_machine import assert_transition


class Store:
    def create_session(self, topic: str, constraints: list[str] | None = None) -> str:
        session_id = f"s-{__import__('uuid').uuid4().hex[:10]}"
        with SessionLocal() as db:
            db.add(
                ResearchSession(
                    id=session_id,
                    topic=topic,
                    constraints=constraints or [],
                    status="created",
                )
            )
            db.commit()
        return session_id

    def get_session(self, session_id: str) -> dict:
        with SessionLocal() as db:
            row = db.get(ResearchSession, session_id)
            if row is None:
                raise KeyError(session_id)
            return {
                "id": row.id,
                "topic": row.topic,
                "objective": row.objective,
                "constraints": row.constraints,
                "status": row.status,
                "iteration": row.iteration,
                "steering": row.steering,
                "tokens_used": row.tokens_used,
                "search_calls": row.search_calls,
            }

    def session_row(self, session_id: str) -> ResearchSession:
        with SessionLocal() as db:
            row = db.get(ResearchSession, session_id)
            if row is None:
                raise KeyError(session_id)
            db.expunge(row)
            return row

    def set_status(self, session_id: str, status: str):
        with SessionLocal() as db:
            row = db.get(ResearchSession, session_id)
            if row.status == status:
                return
            assert_transition(row.status, status)
            row.status = status
            db.commit()

    def update_session(self, session_id: str, **fields):
        with SessionLocal() as db:
            row = db.get(ResearchSession, session_id)
            for key, value in fields.items():
                setattr(row, key, value)
            db.commit()

    def append_event(
        self, session_id: str, type_: str, payload: dict | None = None
    ) -> int:
        with SessionLocal() as db:
            last = db.scalar(
                select(RunEventRow.seq)
                .where(RunEventRow.session_id == session_id)
                .order_by(RunEventRow.seq.desc())
                .limit(1)
            )
            seq = (last or 0) + 1
            db.add(
                RunEventRow(
                    session_id=session_id, seq=seq, type=type_, payload=payload or {}
                )
            )
            db.commit()
            return seq

    def list_events(self, session_id: str, after_seq: int = 0) -> list[dict]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(RunEventRow)
                .where(
                    RunEventRow.session_id == session_id, RunEventRow.seq > after_seq
                )
                .order_by(RunEventRow.seq)
            ).all()
            return [
                {
                    "seq": r.seq,
                    "type": r.type,
                    "payload": r.payload,
                    "ts": r.ts.isoformat(),
                }
                for r in rows
            ]

    def push_control(self, session_id: str, cmd: ControlCommand) -> int:
        with SessionLocal() as db:
            row = ControlRow(
                session_id=session_id,
                type=cmd.type.value,
                payload={"payload": cmd.payload} if cmd.payload else {},
            )
            db.add(row)
            db.commit()
            return row.id

    def pop_pending_controls(self, session_id: str) -> list[ControlCommand]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(ControlRow).where(
                    ControlRow.session_id == session_id, ControlRow.applied.is_(False)
                )
            ).all()
            cmds = [
                ControlCommand(
                    type=ControlType(r.type),
                    payload=(r.payload or {}).get("payload"),
                )
                for r in rows
            ]
            for r in rows:
                r.applied = True
            db.commit()
            return cmds

    def upsert_source(
        self, session_id: str, url: str, title: str, domain: str, provider: str
    ) -> SourceRecord:
        with SessionLocal() as db:
            row = db.scalar(
                select(SourceRow).where(
                    SourceRow.session_id == session_id, SourceRow.url == url
                )
            )
            if row is None:
                count = len(
                    db.scalars(
                        select(SourceRow).where(SourceRow.session_id == session_id)
                    ).all()
                )
                row = SourceRow(
                    id=f"{session_id}-s{count + 1}",
                    session_id=session_id,
                    url=url,
                    title=title,
                    domain=domain,
                    provider=provider,
                )
                db.add(row)
                db.commit()
            return SourceRecord(
                id=row.id,
                session_id=row.session_id,
                url=row.url,
                title=row.title,
                domain=row.domain,
                provider=row.provider,
                fetch_status=row.fetch_status,
            )

    def set_source_status(
        self,
        source_id: str,
        status: str,
        title: str | None = None,
        content_md: str | None = None,
    ):
        with SessionLocal() as db:
            row = db.get(SourceRow, source_id)
            row.fetch_status = status
            if title:
                row.title = title
            if content_md is not None:
                row.content_md = content_md
            db.commit()

    def get_source_content(self, source_id: str) -> str:
        with SessionLocal() as db:
            row = db.get(SourceRow, source_id)
            return row.content_md or ""

    def block_source(self, session_id: str, source_id: str) -> bool:
        with SessionLocal() as db:
            row = db.get(SourceRow, source_id)
            if row is None or row.session_id != session_id:
                return False
            row.blocklisted = True
            db.commit()
            return True

    def get_blocked_domains(self, session_id: str) -> list[str]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(SourceRow).where(
                    SourceRow.session_id == session_id, SourceRow.blocklisted.is_(True)
                )
            ).all()
            return sorted({r.domain for r in rows if r.domain})

    def save_question(
        self, session_id: str, idx: int, text: str, status: str = "pending"
    ):
        qid = f"{session_id}-q{idx}"
        with SessionLocal() as db:
            row = db.get(QuestionRow, qid)
            if row is None:
                db.add(
                    QuestionRow(
                        id=qid, session_id=session_id, idx=idx, text=text, status=status
                    )
                )
            else:
                row.text = text
                row.status = status
            db.commit()
        return qid

    def get_questions(self, session_id: str) -> list[QuestionRow]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(QuestionRow)
                .where(QuestionRow.session_id == session_id)
                .order_by(QuestionRow.idx)
            ).all()
            db.expunge_all()
            return list(rows)

    def save_claim_table(self, question_id: str, table: dict):
        with SessionLocal() as db:
            row = db.get(QuestionRow, question_id)
            row.claim_table = table
            row.status = table.get("coverage", "missing")
            db.commit()

    def list_evidence(self, question_id: str) -> list[dict]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(EvidenceRow).where(EvidenceRow.question_id == question_id)
            ).all()
            return [
                {
                    "id": r.id,
                    "source_id": r.source_id,
                    "question_id": r.question_id,
                    "finding": r.finding,
                    "quote": r.quote,
                    "relevance": r.relevance,
                }
                for r in rows
            ]

    def save_evidence(self, evidence) -> str:
        with SessionLocal() as db:
            db.merge(
                EvidenceRow(
                    id=evidence.id,
                    source_id=evidence.source_id,
                    question_id=evidence.question_id,
                    finding=evidence.finding,
                    quote=evidence.quote,
                    relevance=evidence.relevance,
                )
            )
            db.commit()
        return evidence.id

    def save_report(
        self, session_id: str, markdown: str, pdf_path: str = "", partial: bool = False
    ):
        with SessionLocal() as db:
            row = db.get(ReportRow, session_id)
            if row is None:
                db.add(
                    ReportRow(
                        session_id=session_id,
                        markdown=markdown,
                        pdf_path=pdf_path,
                        partial=partial,
                    )
                )
            else:
                row.markdown = markdown
                if pdf_path:
                    row.pdf_path = pdf_path
                row.partial = partial
            db.commit()

    def get_report(self, session_id: str) -> dict | None:
        with SessionLocal() as db:
            row = db.get(ReportRow, session_id)
            if row is None:
                return None
            return {
                "markdown": row.markdown,
                "pdf_path": row.pdf_path,
                "partial": row.partial,
            }

    def bump_usage(self, session_id: str, tokens: int = 0, searches: int = 0):
        with SessionLocal() as db:
            row = db.get(ResearchSession, session_id)
            row.tokens_used += tokens
            row.search_calls += searches
            db.commit()

    def count_sources(self, session_id: str) -> int:
        with SessionLocal() as db:
            return len(
                db.scalars(
                    select(SourceRow).where(SourceRow.session_id == session_id)
                ).all()
            )

    def list_sources(self, session_id: str) -> list[SourceRecord]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(SourceRow)
                .where(SourceRow.session_id == session_id)
                .order_by(SourceRow.id)
            ).all()
            return [
                SourceRecord(
                    id=r.id,
                    session_id=r.session_id,
                    url=r.url,
                    title=r.title,
                    domain=r.domain,
                    provider=r.provider,
                    fetch_status=r.fetch_status,
                )
                for r in rows
            ]
