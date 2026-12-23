import pytest

from rollback.rules import Action, decide, is_failing


@pytest.mark.parametrize(
    ("requests", "errors", "health_failures", "expected"),
    [
        (0, 0, 0, False),
        (4, 4, 0, False),  # too few errors
        (5, 5, 0, True),
        (25, 5, 0, True),  # exactly 20%
        (26, 5, 0, False),  # just under 20%
        (0, 0, 2, False),
        (0, 0, 3, True),
    ],
)
def test_is_failing(requests, errors, health_failures, expected):
    assert is_failing(requests, errors, health_failures) is expected


@pytest.mark.parametrize("incident_open", [True, False])
@pytest.mark.parametrize("in_watch_period", [True, False])
@pytest.mark.parametrize("has_last_good", [True, False])
def test_healthy_version_is_left_alone(incident_open, in_watch_period, has_last_good):
    assert decide(False, incident_open, in_watch_period, has_last_good) == Action.NOTHING


@pytest.mark.parametrize(
    ("incident_open", "in_watch_period", "has_last_good", "expected"),
    [
        (False, True, True, Action.ROLL_BACK),
        (False, True, False, Action.CALL_OWNER),
        (False, False, True, Action.CALL_OWNER),
        (False, False, False, Action.CALL_OWNER),
        (True, True, True, Action.CALL_OWNER),
        (True, True, False, Action.CALL_OWNER),
        (True, False, True, Action.CALL_OWNER),
        (True, False, False, Action.CALL_OWNER),
    ],
)
def test_failing_version(incident_open, in_watch_period, has_last_good, expected):
    assert decide(True, incident_open, in_watch_period, has_last_good) == expected
