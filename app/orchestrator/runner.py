import asyncio

from app import llm, stages
from app.contracts import ControlType, SessionStatus
from app.discovery import provider as discovery
from app.orchestrator.state_machine import PauseSignal, StopSignal
from app.orchestrator.store import Store

MAX_SOURCES_PER_QUESTION = 4
MAX_PAGE_CHARS = 40000
MAX_TOKENS_PER_SESSION = 350_000
MAX_SEARCHES_PER_SESSION = 40
MAX_CONSECUTIVE_FETCH_FAILURES = 3


class Runner:
    def __init__(self, store: Store | None = None):
        self.store = store or Store()

    def emit(self, session_id: str, type_: str, payload: dict | None = None):
        self.store.append_event(session_id, type_, payload or {})

    def check_budget(self, session_id: str):
        session = self.store.session_row(session_id)
        if (
            session.tokens_used > MAX_TOKENS_PER_SESSION
            or session.search_calls > MAX_SEARCHES_PER_SESSION
        ):
            self.emit(
                session_id,
                "error",
                {
                    "budget_exceeded": True,
                    "tokens": session.tokens_used,
                    "searches": session.search_calls,
                },
            )
            self.store.set_status(session_id, SessionStatus.stopped.value)
            raise StopSignal()

    def consume_controls(self, session_id: str):
        store = self.store
        session = store.session_row(session_id)
        for cmd in store.pop_pending_controls(session_id):
            if cmd.type == ControlType.instruction and cmd.payload:
                steering = list(session.steering) + [cmd.payload]
                store.update_session(session_id, steering=steering)
                self.emit(
                    session_id,
                    "control_applied",
                    {"type": "instruction", "payload": cmd.payload},
                )
            elif cmd.type == ControlType.block and cmd.payload:
                ok = store.block_source(session_id, cmd.payload)
                if ok:
                    self.emit(session_id, "source_blocked", {"source_id": cmd.payload})
            elif cmd.type == ControlType.resume:
                self.emit(session_id, "session_resumed", {})
            elif cmd.type == ControlType.pause:
                store.set_status(session_id, SessionStatus.paused.value)
                self.emit(session_id, "session_paused", {})
                raise PauseSignal()
            elif cmd.type == ControlType.stop:
                store.set_status(session_id, SessionStatus.stopped.value)
                self.emit(session_id, "session_stopped", {})
                raise StopSignal()

    async def run_session(self, session_id: str):
        store = self.store
        try:
            session = store.session_row(session_id)
            topic = session.topic
            constraints = list(session.constraints or [])

            plan = session.objective or None
            if not plan:
                store.set_status(session_id, SessionStatus.planning.value)
                self.emit(session_id, "plan_started", {"topic": topic})
                plan = await stages.plan(
                    topic, constraints, list(session.steering or [])
                )
                store.update_session(session_id, objective=plan.model_dump())
                for idx, q in enumerate(plan.questions, start=1):
                    store.save_question(session_id, idx, q)
                self.emit(
                    session_id,
                    "plan_ready",
                    {"objective": plan.objective, "questions": plan.questions},
                )

            questions = store.get_questions(session_id)
            max_iter = 2
            decision = None

            for iteration in range(max(session.iteration, 1), max_iter + 1):
                store.update_session(session_id, iteration=iteration)
                store.set_status(session_id, SessionStatus.researching.value)
                self.emit(session_id, "iteration_started", {"iteration": iteration})

                for q in questions:
                    self.consume_controls(session_id)
                    self.check_budget(session_id)
                    await asyncio.sleep(0)
                    if q.claim_table and q.claim_table.get("coverage") == "answered":
                        continue

                    queries = self.build_queries(q.text, iteration)
                    if decision and q.id in decision.gap_queries:
                        queries = decision.gap_queries[q.id][:3]
                    for n, query in enumerate(queries, start=1):
                        self.emit(
                            session_id,
                            "query_issued",
                            {"question_id": q.id, "query": query},
                        )
                    store.bump_usage(session_id, searches=len(queries))

                    try:
                        hits = await discovery.search(
                            queries,
                            session_id,
                            max_results=MAX_SOURCES_PER_QUESTION + 4,
                            blocked_domains=store.get_blocked_domains(session_id),
                        )
                    except Exception as exc:
                        self.emit(
                            session_id, "error", {"message": f"discovery failed: {exc}"}
                        )
                        hits = []
                    hits = hits[:MAX_SOURCES_PER_QUESTION]

                    source_count = 0
                    consecutive_failures = 0
                    for hit in hits:
                        self.consume_controls(session_id)
                        await asyncio.sleep(0)
                        if source_count >= MAX_SOURCES_PER_QUESTION:
                            break
                        source = store.upsert_source(
                            session_id,
                            hit.url,
                            hit.title,
                            _domain_of(hit.url),
                            hit.provider,
                        )
                        if source.fetch_status == "ok":
                            page_markdown = store.get_source_content(source.id)
                            consecutive_failures = 0
                        else:
                            self.emit(
                                session_id,
                                "fetch_started",
                                {"source_id": source.id, "url": source.url},
                            )
                            from app.retrieval.fetcher import fetch

                            result = await fetch(source.url)
                            store.set_source_status(
                                source.id,
                                result.status,
                                result.title or source.title,
                                content_md=result.markdown
                                if result.status == "ok"
                                else None,
                            )
                            if result.status == "ok":
                                self.emit(
                                    session_id,
                                    "fetch_ok",
                                    {
                                        "source_id": source.id,
                                        "chars": len(result.markdown),
                                    },
                                )
                                page_markdown = result.markdown
                                consecutive_failures = 0
                            elif result.status == "blocked":
                                self.emit(
                                    session_id,
                                    "fetch_blocked",
                                    {"source_id": source.id, "error": result.error},
                                )
                                consecutive_failures += 1
                                continue
                            else:
                                self.emit(
                                    session_id,
                                    "fetch_failed",
                                    {"source_id": source.id, "error": result.error},
                                )
                                consecutive_failures += 1
                                if (
                                    consecutive_failures
                                    >= MAX_CONSECUTIVE_FETCH_FAILURES
                                ):
                                    self.emit(
                                        session_id,
                                        "circuit_breaker",
                                        {
                                            "question_id": q.id,
                                            "consecutive": consecutive_failures,
                                        },
                                    )
                                    break
                                continue

                        try:
                            evidence = await stages.extract(
                                question_id=q.id,
                                question_text=q.text,
                                source_id=source.id,
                                page_title=source.title,
                                page_markdown=page_markdown[:MAX_PAGE_CHARS],
                                steering=list(
                                    self.store.session_row(session_id).steering or []
                                ),
                            )
                        except llm.ContentFilteredError as exc:
                            self.emit(
                                session_id,
                                "extract_skipped",
                                {
                                    "source_id": source.id,
                                    "reason": "content_filter",
                                    "error": str(exc)[:300],
                                },
                            )
                            continue
                        for ev in evidence:
                            store.save_evidence(ev)
                            self.emit(
                                session_id,
                                "evidence_added",
                                {
                                    "evidence_id": ev.id,
                                    "source_id": source.id,
                                    "finding": ev.finding,
                                },
                            )
                        source_count += 1

                    stored = store.list_evidence(q.id)
                    store.set_status(session_id, SessionStatus.analyzing.value)
                    table = await stages.analyze(
                        q.id,
                        q.text,
                        stored,
                        list(self.store.session_row(session_id).steering or []),
                    )
                    store.save_claim_table(q.id, table.model_dump())
                    self.emit(
                        session_id,
                        "analyze_done",
                        {
                            "question_id": q.id,
                            "claims": len(table.claims),
                            "coverage": table.coverage,
                        },
                    )
                    for claim in table.claims:
                        if claim.conflict:
                            self.emit(
                                session_id,
                                "conflict_found",
                                {
                                    "question_id": q.id,
                                    "claim": claim.text,
                                    "note": claim.conflict_note,
                                },
                            )
                    store.set_status(session_id, SessionStatus.researching.value)

                store.set_status(session_id, SessionStatus.coverage_gate.value)
                tables = [_table_of(store, q) for q in store.get_questions(session_id)]
                decision = await stages.coverage(
                    [t for t in tables if t],
                    iteration,
                    max_iter,
                    list(self.store.session_row(session_id).steering or []),
                )
                self.emit(session_id, "coverage_decision", decision.model_dump())
                if decision.done:
                    break
                store.set_status(session_id, SessionStatus.researching.value)

            store.set_status(session_id, SessionStatus.writing.value)
            self.check_budget(session_id)
            self.emit(session_id, "write_started", {})
            sources = store.list_sources(session_id)
            tables = [_table_of(store, q) for q in store.get_questions(session_id)]
            session = store.session_row(session_id)
            report = await stages.write(
                plan if plan else {"objective": topic},
                [t for t in tables if t],
                sources,
                list(session.steering or []),
            )
            self.emit(session_id, "report_ready", {"chars": len(report.markdown)})

            store.set_status(session_id, SessionStatus.exporting.value)
            from app.export.render import render
            from app.export.validator import validate_report

            cleaned, stats = validate_report(report.markdown, sources)
            pdf_path = await render(cleaned, sources, f"artifacts/{session_id}")
            store.save_report(session_id, cleaned, pdf_path)
            self.emit(session_id, "export_done", {"pdf": pdf_path, "stats": stats})
            usage = llm.LAST_USAGE
            store.bump_usage(session_id, tokens=usage.get("tokens", 0))
            self.emit(session_id, "token_usage", dict(usage))
            store.set_status(session_id, SessionStatus.completed.value)
        except PauseSignal:
            return
        except StopSignal:
            await self.write_partial(session_id)
            return
        except Exception as exc:
            store.set_status(session_id, SessionStatus.failed.value)
            self.emit(session_id, "error", {"message": str(exc)})
            raise

    async def write_partial(self, session_id: str):
        store = self.store
        try:
            tables = [
                _table_of(store, q)
                for q in store.get_questions(session_id)
                if q.claim_table
            ]
            sources = store.list_sources(session_id)
            session = store.session_row(session_id)
            report = await stages.write(
                session.topic,
                [t for t in tables if t],
                sources,
                list(session.steering or []),
            )
            store.save_report(session_id, report.markdown, partial=True)
        except Exception:
            store.save_report(
                session_id,
                "Research stopped before any findings were recorded.",
                partial=True,
            )

    def build_queries(self, question: str, iteration: int) -> list[str]:
        base = [question]
        if iteration == 1:
            base.append(f"{question} official requirements Dubai")
        else:
            base.append(f"{question} fees cost steps 2026")
            base.append(f"{question} free zone mainland comparison")
        return base[:3]


def _domain_of(url: str) -> str:
    from urllib.parse import urlparse

    host = urlparse(url).netloc.lower()
    return host.removeprefix("www.")


def _table_of(store: Store, q):
    if q.claim_table:
        from app.contracts import ClaimTable

        return ClaimTable.model_validate(q.claim_table)
    return None


runner = Runner()
