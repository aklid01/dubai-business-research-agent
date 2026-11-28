from app.contracts import SessionStatus

TRANSITIONS = {
    SessionStatus.created: {SessionStatus.planning, SessionStatus.failed},
    SessionStatus.planning: {
        SessionStatus.researching,
        SessionStatus.paused,
        SessionStatus.stopped,
        SessionStatus.failed,
    },
    SessionStatus.researching: {
        SessionStatus.analyzing,
        SessionStatus.coverage_gate,
        SessionStatus.paused,
        SessionStatus.stopped,
        SessionStatus.failed,
    },
    SessionStatus.analyzing: {
        SessionStatus.coverage_gate,
        SessionStatus.researching,
        SessionStatus.paused,
        SessionStatus.stopped,
        SessionStatus.failed,
    },
    SessionStatus.coverage_gate: {
        SessionStatus.researching,
        SessionStatus.writing,
        SessionStatus.paused,
        SessionStatus.stopped,
        SessionStatus.failed,
    },
    SessionStatus.writing: {
        SessionStatus.exporting,
        SessionStatus.paused,
        SessionStatus.stopped,
        SessionStatus.failed,
    },
    SessionStatus.exporting: {SessionStatus.completed, SessionStatus.failed},
    SessionStatus.paused: {
        SessionStatus.researching,
        SessionStatus.planning,
        SessionStatus.coverage_gate,
        SessionStatus.writing,
        SessionStatus.failed,
    },
    SessionStatus.stopped: set(),
    SessionStatus.completed: {SessionStatus.researching, SessionStatus.failed},
    SessionStatus.failed: set(),
}


class PauseSignal(Exception):
    pass


class StopSignal(Exception):
    pass


def can_transition(current: str, target: str) -> bool:
    cur = SessionStatus(current)
    nxt = SessionStatus(target)
    return nxt in TRANSITIONS[cur]


def assert_transition(current: str, target: str):
    if not can_transition(current, target):
        raise ValueError(f"illegal transition {current} -> {target}")
