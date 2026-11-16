from __future__ import annotations

from datetime import date, timedelta

WEEKEND = {5, 6}  # Saturday, Sunday (UAE)


def is_workday(d: date) -> bool:
    return d.weekday() not in WEEKEND


def last_workday(d: date) -> date:
    while not is_workday(d):
        d -= timedelta(days=1)
    return d


def add_workdays(d: date, n: int) -> date:
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    while remaining:
        d += timedelta(days=step)
        if is_workday(d):
            remaining -= 1
    return d


def workdays_between(start: date, end: date) -> int:
    """Working days elapsed after `start` up to and including `end`."""
    n = 0
    d = start
    while d < end:
        d += timedelta(days=1)
        if is_workday(d):
            n += 1
    return n


def sla_status(entered: date, today: date, sla_wd: int | None = None) -> dict:
    if sla_wd is None:
        from . import rules

        sla_wd = rules.param("slaWorkingDays")
    due = add_workdays(entered, sla_wd)
    if today > due:
        status = "breached"
    elif today == due:
        status = "due_today"
    else:
        status = "on_track"
    return {
        "daysAtStage": workdays_between(entered, today),
        "slaWorkingDays": sla_wd,
        "slaDue": due.isoformat(),
        "slaStatus": status,
    }
