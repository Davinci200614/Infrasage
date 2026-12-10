"""The optional per-run progress observer every application's probes report to.

The API sets it per thread to stream probe events to the console; every other caller
leaves it unset, and a progress failure never stops a diagnosis.
"""
from contextvars import ContextVar
from typing import Any, Callable

PROGRESS_CALLBACK: ContextVar[Callable[[dict[str, Any]], None] | None] = ContextVar('lab_progress', default=None)


def report_progress(**event: Any) -> None:
    callback = PROGRESS_CALLBACK.get()
    if callback is None:
        return
    try:
        callback(event)
    except Exception:
        pass
