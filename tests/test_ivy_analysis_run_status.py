"""An IUT device's recorded run status grades its row.

The contract:

- the BabbleSim entrypoint writes the device's ``RUN_STATUS`` to
  ``/app/logs/run_status.txt``;
- the IUT plugin's ``get_output_patterns()`` names that file with the output
  type ``run_status``, so PANTHER collects it under the key
  ``f"{output_type}_{service_name}"`` (``output_environment_mixins.py``,
  ``register_output_file``);
- the analysis reads the key into the IUT's row, which is then graded by the
  status alone: 255 or 128+n is ``IUT_CRASH``, anything else ``UNKNOWN``. Its
  log text is not graded, and the row is left out of the compile check.

The tester's own row is never graded by its run_status, although the shared
entrypoint writes one into its log folder too. Its container's exit is read
from <tester>_inspect.json instead, which docker inspect's State fills.
"""

import json
import logging
from types import SimpleNamespace

import pytest

from ..ivy_analysis_mixin import IvyAnalysisMixin

TESTER = "ivy_tester"
# A realistic BabbleSim IUT service name, with no infix such as _stdout_.
IUT = "zephyr_peripheral_hr"
ENV = "DockerComposeEnvironment"

TESTER_PASSED = "< att_exchange_mtu_rsp(0x0040,{mtu:0x00f7})\ntest_completed\n"
TESTER_FAILED = (
    'assertion_failed("ble_att.ivy: line 12")\n'
    'assertion_failed("require mtu >= 23")\n'
)
# A Zephyr log that holds a tester crash word and no Ivy marker.
ZEPHYR_LOG = "*** Booting Zephyr OS ***\nASSERTION FAIL: aborted\n"


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    def __init__(self, test_folder=None, service_name: str = TESTER):
        self.logger = logging.getLogger("test_ivy_analysis_run_status")
        self.service_name = service_name
        self.test_case = SimpleNamespace(test_experiment_dir=test_folder)


def _key(output_type: str, service_name: str) -> str:
    # The key PANTHER's output collector builds for a registered file.
    return f"{output_type}_{service_name}"


def _outputs(tmp_path, files):
    """Write each (output_type, service, text) and return the collected dict."""
    collected = {}
    for output_type, service, text in files:
        folder = tmp_path / service
        folder.mkdir(exist_ok=True)
        path = folder / f"{output_type}.txt"
        path.write_text(text)
        collected[_key(output_type, service)] = {ENV: str(path)}
    return collected


# The entrypoint opens each runtime stream with this line; the tester's row
# reads it as evidence that its compile finished.
RUNTIME_START = "=== Starting RUNTIME phase ===\n"


def _tester(stdout=TESTER_PASSED, stderr=""):
    return [
        ("stdout", TESTER, RUNTIME_START + stdout),
        ("stderr", TESTER, RUNTIME_START + stderr),
    ]


# ---------------------------------------------------------------------------
# The row contract
# ---------------------------------------------------------------------------


class TestRunStatusKey:
    def test_an_iut_run_status_key_parses_to_its_service(self):
        key = _key("run_status", IUT)
        assert Analyzer()._parse_output_key(key) == (IUT, "run_status")

    def test_the_testers_run_status_key_parses_to_the_tester(self):
        key = _key("run_status", TESTER)
        assert Analyzer()._parse_output_key(key) == (TESTER, "run_status")

    def test_the_status_reaches_the_iuts_outputs(self, tmp_path):
        collected = _outputs(tmp_path, [("run_status", IUT, "255\n")])
        by_service = Analyzer(tmp_path)._organize_outputs_by_service(collected)
        assert by_service == {IUT: {"run_status": "255\n"}}


# ---------------------------------------------------------------------------
# The status-graded IUT row
# ---------------------------------------------------------------------------


class TestStatusGradedIutRow:
    def test_a_zephyr_log_saying_aborted_with_status_0_is_unknown(self, tmp_path):
        collected = _outputs(
            tmp_path,
            _tester()
            + [
                ("stdout", IUT, ZEPHYR_LOG),
                ("stderr", IUT, "ERROR: aborted\n"),
                ("run_status", IUT, "0\n"),
            ],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][IUT]["verdict"] == "UNKNOWN"
        assert result["passed"] is True
        assert result["failures"] == []

    def test_status_255_fails_the_run_and_the_tester_keeps_its_grade(self, tmp_path):
        collected = _outputs(
            tmp_path,
            _tester() + [("stdout", IUT, ZEPHYR_LOG), ("run_status", IUT, "255\n")],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        rows = result["detailed_results"]
        assert rows[IUT]["verdict"] == "IUT_CRASH"
        assert rows[TESTER]["verdict"] == "NO_VIOLATION_FOUND"
        assert result["passed"] is False
        assert any("255" in failure for failure in result["failures"])

    def test_a_violation_the_tester_saw_stays_non_compliant(self, tmp_path):
        collected = _outputs(
            tmp_path,
            _tester(stdout=TESTER_FAILED) + [("run_status", IUT, "137\n")],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        rows = result["detailed_results"]
        assert rows[TESTER]["verdict"] == "NON_COMPLIANT"
        assert rows[IUT]["verdict"] == "IUT_CRASH"
        assert result["passed"] is False

    @pytest.mark.parametrize(
        "status,verdict",
        [
            ("255", "IUT_CRASH"),
            ("129", "IUT_CRASH"),
            ("137", "IUT_CRASH"),
            ("139", "IUT_CRASH"),
            ("254", "IUT_CRASH"),
            ("0", "UNKNOWN"),
            ("1", "UNKNOWN"),
            ("124", "UNKNOWN"),
            ("128", "UNKNOWN"),
            ("256", "UNKNOWN"),
            ("-666", "UNKNOWN"),
            ("", "UNKNOWN"),
            ("not a number", "UNKNOWN"),
        ],
    )
    def test_the_fault_set_is_255_and_128_plus_n(self, tmp_path, status, verdict):
        collected = _outputs(tmp_path, _tester() + [("run_status", IUT, status)])
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][IUT]["verdict"] == verdict
        assert result["passed"] is (verdict != "IUT_CRASH")

    def test_the_row_is_created_when_only_its_status_was_collected(self, tmp_path):
        collected = _outputs(tmp_path, _tester() + [("run_status", IUT, "255\n")])
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][IUT]["verdict"] == "IUT_CRASH"
        assert result["passed"] is False

    def test_the_row_is_left_out_of_the_compile_check(self, tmp_path):
        # The IUT's log carries no compile marker or lifecycle line.
        collected = _outputs(
            tmp_path,
            _tester()
            + [
                ("stdout", IUT, "*** Booting Zephyr OS ***\n"),
                ("run_status", IUT, "0"),
            ],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["passed"] is True

    def test_an_empty_status_does_not_grade_the_log_text(self, tmp_path):
        # The entrypoint touches every declared file at start, so a torn-down
        # or still-running device leaves an empty run_status.txt.
        collected = _outputs(
            tmp_path,
            _tester() + [("stdout", IUT, ZEPHYR_LOG), ("run_status", IUT, "")],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][IUT]["verdict"] == "UNKNOWN"
        assert result["passed"] is True

    def test_the_crash_detail_names_the_signal(self, tmp_path):
        collected = _outputs(tmp_path, _tester() + [("run_status", IUT, "139")])
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        messages = result["detailed_results"][IUT]["error_messages"]
        assert messages == ["The IUT device ended with fault status 139 (signal 11)"]

    @pytest.mark.parametrize(
        "stdout,first",
        [
            ("test_inconclusive(link_lost(reason=0x08))\n", "link_lost(reason=0x08)"),
            (TESTER_FAILED * 3, "Assertion failed at ble_att.ivy: line 12"),
        ],
        ids=["error lines follow", "more failed checks follow"],
    )
    def test_the_fault_follows_the_testers_first_failure(self, tmp_path, stdout, first):
        """The summary names three failures, and the fault is one of them."""
        stderr = "error: h4 socket closed\nERROR: no link\nFailed: send\n"
        fault = "The IUT device ended with fault status 255 (its fatal-error exit)"
        collected = _outputs(
            tmp_path,
            [("run_status", IUT, "255\n")] + _tester(stdout=stdout, stderr=stderr),
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        messages = result["detailed_results"][TESTER]["error_messages"]
        verdict, *others = dict.fromkeys(messages)
        assert verdict.startswith(first)
        assert len(others) > 2
        assert result["failures"] == [verdict, fault, *others]
        assert f"; {fault}; " in result["analysis_summary"]

    def test_the_fault_of_a_device_opens_the_failures_of_a_passing_tester(
        self, tmp_path
    ):
        collected = _outputs(
            tmp_path,
            _tester()
            + [
                ("stderr", "zephyr_observer", "error: no such file\n"),
                ("run_status", IUT, "139\n"),
            ],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["failures"] == [
            "The IUT device ended with fault status 139 (signal 11)",
            "error: no such file",
        ]

    def test_a_second_analysis_gives_the_same_result(self, tmp_path):
        collected = _outputs(
            tmp_path,
            _tester() + [("stdout", IUT, ZEPHYR_LOG), ("run_status", IUT, "255")],
        )
        analyzer = Analyzer(tmp_path)
        first = analyzer.analyze_outputs_with_data(collected)
        assert analyzer.analyze_outputs_with_data(collected) == first


# ---------------------------------------------------------------------------
# The tester's own row
# ---------------------------------------------------------------------------


class TestTesterRowIsNeverStatusGraded:
    def test_a_tester_with_status_255_keeps_its_output_grade(self, tmp_path):
        collected = _outputs(tmp_path, _tester() + [("run_status", TESTER, "255\n")])
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][TESTER]["verdict"] == "NO_VIOLATION_FOUND"
        assert result["passed"] is True

    def test_a_tester_crash_with_status_0_stays_a_tester_crash(self, tmp_path):
        collected = _outputs(
            tmp_path,
            _tester(stderr="Aborted (core dumped)\n") + [("run_status", TESTER, "0")],
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][TESTER]["verdict"] == "TESTER_CRASH"
        assert result["passed"] is False

    def test_the_inspect_file_not_the_run_status_grades_the_testers_exit(
        self, tmp_path
    ):
        # The run_status says 0; the container's inspect State says 139.
        collected = _outputs(tmp_path, _tester() + [("run_status", TESTER, "0\n")])
        (tmp_path / TESTER / f"{TESTER}_inspect.json").write_text(
            json.dumps([{"State": {"Running": False, "ExitCode": 139}}])
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        row = result["detailed_results"][TESTER]
        assert row["verdict"] == "TESTER_CRASH"
        assert row["error_messages"][0] == "The tester exited 139 (signal 11)"
        assert result["passed"] is False
