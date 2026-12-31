"""The tester's container record grades only an exit, and claims only what it knows.

Docker gives a container that never started an exit code too. The status 124
says that a timeout ended the tester, not which one. After a restart the graded
output is that of the last pass that started the test. A record that is no text,
or a compile folder that cannot be read, is named and skipped.
"""

import json
import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from ..ivy_analysis_mixin import IvyAnalysisMixin

TESTER = "ivy_tester"
PASSED = "< show_tcp_accepted\ntest_completed\n"
CUT_OFF = "< show_tcp_accepted\n"
NOT_TEXT = b"\xff\xfe[{}]"
COMPILED = "Compilation succeeded\n"
SILENT = "The tester printed nothing the grader reads"


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    service_name = TESTER

    def __init__(self, logger, test_folder):
        self.logger = logger
        self.test_case = SimpleNamespace(test_experiment_dir=test_folder)


def _graded(folder, stdout, inspect=None, compile_status=COMPILED, logger=None):
    """Grade a run whose files are given; None writes no such file."""
    (folder / "stdout.log").write_text(stdout)
    if compile_status is not None:
        (folder / "compile").mkdir()
        path = folder / "compile" / "compilation_status.txt"
        if isinstance(compile_status, bytes):
            path.write_bytes(compile_status)
        else:
            path.write_text(compile_status)
    if inspect is not None:
        path = folder / f"{TESTER}_inspect.json"
        if isinstance(inspect, bytes):
            path.write_bytes(inspect)
        else:
            path.write_text(json.dumps([inspect]))
    result = Analyzer(logger or Mock(), folder).analyze_outputs_with_data(
        {f"stdout_{TESTER}": str(folder / "stdout.log")}
    )
    return result, result["detailed_results"][TESTER]


def _ended(code, status="exited", restarts=0):
    """Return docker inspect's object of a container that does not run."""
    state = {"Status": status, "Running": False, "ExitCode": code}
    return {"State": state, "RestartCount": restarts}


def test_a_container_that_never_started_is_no_crash(tmp_path):
    never_started = {
        "State": {
            "Status": "created",
            "Running": False,
            "OOMKilled": False,
            "Pid": 0,
            "ExitCode": 128,
            "Error": "failed to set up container networking: network not found",
            "StartedAt": "0001-01-01T00:00:00Z",
            "FinishedAt": "0001-01-01T00:00:00Z",
        },
        "RestartCount": 0,
    }

    result, tester = _graded(tmp_path, "", never_started, compile_status=None)

    assert tester["verdict"] == "INCONCLUSIVE"
    assert tester["error_messages"] == [SILENT]
    assert result["passed"] is False


@pytest.mark.parametrize("status", ["exited", "dead", "removing", "", None])
@pytest.mark.parametrize("stdout", [PASSED, CUT_OFF, ""])
def test_a_tester_that_ran_and_crashed_is_a_crash_under_any_status(
    tmp_path, status, stdout
):
    result, tester = _graded(tmp_path, stdout, _ended(139, status))

    assert tester["verdict"] == "TESTER_CRASH"
    assert tester["error_messages"][0] == "The tester exited 139 (signal 11)"
    assert result["passed"] is False


@pytest.mark.parametrize("status", ["exited", "dead", "removing", "created", "", None])
@pytest.mark.parametrize("code", [1, 124, 128, 139])
def test_no_status_lets_a_pass_stand_beside_a_failing_exit(tmp_path, status, code):
    result, tester = _graded(tmp_path, PASSED, _ended(code, status))

    assert tester["verdict"] in ("INCONCLUSIVE", "TESTER_CRASH")
    assert result["passed"] is False


def test_a_status_is_not_needed_to_read_an_exit(tmp_path):
    no_status = {"State": {"Running": False, "ExitCode": 139}}

    assert _graded(tmp_path, PASSED, no_status)[1]["verdict"] == "TESTER_CRASH"


@pytest.mark.parametrize("status", ["running", "restarting", "paused"])
def test_a_tester_that_still_runs_did_not_end_its_test(tmp_path, status):
    """Its exit code is that of an earlier run, so it is not read."""
    running = {"State": {"Status": status, "Running": True, "ExitCode": 139}}

    result, tester = _graded(tmp_path, PASSED, running)

    assert tester["verdict"] == "INCONCLUSIVE"
    assert tester["error_messages"] == ["The tester was still running when graded"]
    assert result["passed"] is False


def test_the_status_124_names_no_cause(tmp_path):
    result, tester = _graded(tmp_path, PASSED, _ended(124))

    assert tester["verdict"] == "INCONCLUSIVE"
    assert result["failures"] == [
        "The tester exited 124 (a timeout) after test_completed"
    ]


@pytest.mark.parametrize("restarts,times", [(1, "1 time"), (3, "3 times")])
def test_a_restarts_note_says_that_the_last_pass_is_graded(tmp_path, restarts, times):
    result, tester = _graded(tmp_path, PASSED, _ended(0, restarts=restarts))

    assert result["passed"] is True
    assert tester["error_messages"] == [
        f"Docker restarted the tester {times}; the verdict comes from the last pass "
        "that started the test, and the compile log may hold earlier ones too"
    ]


def test_an_inspect_file_that_is_no_text_is_named_and_skipped(tmp_path):
    logger = Mock()
    result, tester = _graded(tmp_path, PASSED, NOT_TEXT, logger=logger)

    assert result["passed"] is True
    assert tester["running_when_graded"] is None
    [warning] = logger.warning.call_args_list
    assert f"{TESTER}_inspect.json" in warning.args[0]


def test_a_compile_status_that_is_no_text_is_named_and_skipped(tmp_path):
    logger = Mock()
    result, tester = _graded(tmp_path, "", _ended(0), NOT_TEXT, logger)

    assert tester["verdict"] == "INCONCLUSIVE"
    assert tester["error_messages"] == [SILENT]
    [warning] = logger.warning.call_args_list
    assert "compilation_status.txt" in warning.args[0]


def test_a_compile_folder_that_cannot_be_listed_is_named_and_skipped(tmp_path):
    compile_folder = tmp_path / "compile"
    logger = Mock()
    listdir = os.listdir

    def refuse(path):
        # The folder is listed by its name or, once it is open, by its descriptor
        if os.path.samestat(os.stat(path), os.stat(compile_folder)):
            raise PermissionError(13, "Permission denied")
        return listdir(path)

    status = "Compilation failed with code 1"
    with patch("os.listdir", refuse):
        result, tester = _graded(tmp_path, "", _ended(0), status, logger)

    assert tester["verdict"] == "INCONCLUSIVE"
    assert tester["error_messages"] == [f"The compile failed: {status}"]
    [warning] = logger.warning.call_args_list
    assert str(compile_folder) in warning.args[0]


def test_a_file_named_compile_is_named_and_skipped(tmp_path):
    (tmp_path / "compile").write_text("no folder")
    logger = Mock()

    result, tester = _graded(tmp_path, "", _ended(0), None, logger)

    assert tester["verdict"] == "INCONCLUSIVE"
    assert tester["error_messages"] == [SILENT]
    named = [call.args[0] for call in logger.warning.call_args_list]
    assert any(f"Failed to list {tmp_path / 'compile'}" in line for line in named)
