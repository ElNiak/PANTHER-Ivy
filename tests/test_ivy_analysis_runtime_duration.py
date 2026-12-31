"""runtime_duration is how long the tester's container ran, by Docker's record.

docker inspect gives State.StartedAt and State.FinishedAt of the container's last
start, in UTC with up to nine digits of a second, and the year 1 for a time that
has not come. The tester's own row holds the seconds between them, its compile
included. Nothing that a service prints sets the field.
"""

import json
import logging
from types import SimpleNamespace

import pytest

from ..ivy_analysis_mixin import IvyAnalysisMixin

TESTER = "ivy_client"
IUT = "mvfst_server"
START = "2026-10-30T05:52:15.61234596Z"
END = "2026-10-30T05:54:00.741622343Z"
NEVER = "0001-01-01T00:00:00Z"


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    def __init__(self, test_folder):
        self.logger = logging.getLogger("test_ivy_analysis_runtime_duration")
        self.service_name = TESTER
        self.test_case = SimpleNamespace(test_experiment_dir=test_folder)


def _durations(folder, state, stdout="> client.hello\ntest_completed\n"):
    """Return each row's runtime_duration after a run of a tester and an IUT.

    Both services' folders hold the same docker inspect state; None writes no
    inspect file.
    """
    collected = {}
    for service in (TESTER, IUT):
        logs = folder / service
        logs.mkdir()
        (logs / "stdout.log").write_text(stdout)
        collected[f"stdout_{service}"] = str(logs / "stdout.log")
        if state is not None:
            (logs / f"{service}_inspect.json").write_text(
                json.dumps([{"State": state}])
            )
    rows = Analyzer(folder).analyze_outputs_with_data(collected)["detailed_results"]
    return {service: row["runtime_duration"] for service, row in rows.items()}


def _exited(start, end):
    """Return the state of a container that ended."""
    return {"Running": False, "ExitCode": 0, "StartedAt": start, "FinishedAt": end}


@pytest.mark.parametrize(
    "start,end,seconds",
    [
        (START, END, 105.1),
        ("2026-12-31T23:59:59Z", "2027-01-01T00:01:27Z", 88),
        ("2026-10-30T05:52:15.9Z", "2026-10-30T05:52:16.1Z", 0.2),
        ("2026-10-30T06:52:15+01:00", "2026-10-30T05:52:18Z", 3),
        (START, START, 0),
    ],
)
def test_the_testers_row_holds_the_seconds_its_container_ran(
    tmp_path, start, end, seconds
):
    durations = _durations(tmp_path, _exited(start, end))
    assert durations == {TESTER: seconds, IUT: None}


def test_a_record_that_does_not_say_whether_it_runs_is_read(tmp_path):
    state = {"StartedAt": START, "FinishedAt": END}
    assert _durations(tmp_path, state) == {TESTER: 105.1, IUT: None}


@pytest.mark.parametrize(
    "state",
    [
        None,
        {},
        _exited(START, NEVER),
        _exited(NEVER, NEVER),
        _exited(NEVER, END),
        _exited(END, START),
        _exited(START, None),
        _exited(START, "2026-13-30T05:54:00Z"),
        _exited(START, "2026-10-30 05:54:00"),
        _exited(START, 1793339640),
        {**_exited(START, END), "Running": True},
    ],
    ids=[
        "no inspect file",
        "no times",
        "not ended",
        "never started",
        "ended without a start",
        "ended before its start",
        "no end",
        "no such month",
        "another format",
        "a number",
        "still running",
    ],
)
def test_without_two_times_of_one_run_it_is_none(tmp_path, state):
    assert _durations(tmp_path, state) == {TESTER: None, IUT: None}


@pytest.mark.parametrize("line", ["elapsed 1500 ms", "duration: 12 s"])
def test_a_printed_time_does_not_set_it(tmp_path, line):
    stdout = f"> client.hello\n{line}\ntest_completed\n"
    assert _durations(tmp_path, None, stdout) == {TESTER: None, IUT: None}


def test_a_printed_time_does_not_replace_it(tmp_path):
    durations = _durations(tmp_path, _exited(START, END), "elapsed 1500 ms\n")
    assert durations == {TESTER: 105.1, IUT: None}
