"""Propagate the HTTP question deadline to synchronous graph and provider workers."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_deadline = ContextVar("question_deadline", default=None)


@contextmanager
def question_budget(seconds):
    token = _deadline.set(monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining(limit=None):
    """Skip late stages. Background indexing and CLI calls keep their own limits."""
    deadline = _deadline.get()
    if deadline is None:
        return limit
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError("Question deadline reached")
    return seconds if limit is None else min(seconds, limit)
