"""Decides when to roll back. Plain rules, so it works when the LLM does not."""

from enum import StrEnum

from rollback.config import settings


class Action(StrEnum):
    NOTHING = "nothing"
    ROLL_BACK = "roll back"
    CALL_OWNER = "call owner"


def is_failing(requests: int, errors: int, health_failures: int) -> bool:
    if health_failures >= settings.max_health_failures:
        return True
    return errors >= settings.min_errors and errors >= requests * settings.min_error_rate


def decide(
    failing: bool, incident_open: bool, in_watch_period: bool, has_last_good: bool
) -> Action:
    if not failing:
        return Action.NOTHING
    # An open incident means we already acted once. Never switch back and forth.
    if in_watch_period and has_last_good and not incident_open:
        return Action.ROLL_BACK
    return Action.CALL_OWNER
