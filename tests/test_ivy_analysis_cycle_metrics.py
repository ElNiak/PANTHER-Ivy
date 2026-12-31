"""The analysis reports the tester's cycle budget and the actions it generated.

Ivy's tester prints its configured budget, "Starting cycles = N", once per run
before its generator loop, and never prints how many cycles it ran. The row
reports that line as cycle_budget, and the "> " lines on the tester's own
stdout, one per generated action, as generated_actions: a lower bound on the
cycles run. An IUT's stdout may hold "> " lines too, so only the tester's own
row counts them.
"""

import logging
from types import SimpleNamespace

import pytest

from ..ivy_analysis_mixin import IvyAnalysisMixin

TESTER = "ivy_client"
IUT = "mvfst_server"
ENV = "DockerComposeEnvironment"

BUDGET_STDERR = "Starting cycles = 300\ncall_generating = 1 -> NOT SLEEPING\n"
ACTION = "> frame.ack.handle(...)\n"
SHOWN = "< show_test\n"
# A "> " inside a line is no action
COMPARED = "< show(x > y)\n"
TRACE = ACTION * 62 + SHOWN * 5 + COMPARED


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    def __init__(self, test_folder=None, service_name: str = TESTER):
        self.logger = logging.getLogger("test_ivy_analysis_cycle_metrics")
        self.service_name = service_name
        self.test_case = SimpleNamespace(test_experiment_dir=test_folder)


def _metrics(service_name, stdout, stderr):
    """Return the performance_metrics of one row, graded by the tester."""
    outputs = {"stdout": stdout, "stderr": stderr}
    row = Analyzer()._analyze_service_outputs(service_name, outputs)
    return row["performance_metrics"]


class TestTheTestersOwnRow:
    def test_it_reports_the_budget_and_the_generated_actions(self):
        assert _metrics(TESTER, TRACE, BUDGET_STDERR) == {
            "cycle_budget": 300,
            "generated_actions": 62,
        }

    def test_the_analysis_of_collected_files_carries_both(self, tmp_path):
        collected = {}
        for key, text in [
            (f"runtime_stdout_{TESTER}", TRACE),
            (f"runtime_stderr_{TESTER}", BUDGET_STDERR),
        ]:
            path = tmp_path / f"{key}.txt"
            path.write_text(text)
            collected[key] = {ENV: str(path)}
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        metrics = result["detailed_results"][TESTER]["performance_metrics"]
        assert metrics == {"cycle_budget": 300, "generated_actions": 62}

    def test_a_budget_each_run_repeats_is_read_once_and_actions_are_summed(self):
        assert _metrics(TESTER, TRACE * 2, BUDGET_STDERR * 2) == {
            "cycle_budget": 300,
            "generated_actions": 124,
        }

    def test_without_stdout_only_the_budget_is_reported(self):
        assert _metrics(TESTER, "", BUDGET_STDERR) == {"cycle_budget": 300}


class TestAnIutRow:
    def test_its_protocol_lines_are_not_counted(self):
        assert _metrics(IUT, TRACE, "") == {}


class TestOnlyTheBudgetLineIsRead:
    @pytest.mark.parametrize(
        "line",
        [
            "foo cycles = 7",
            "max_cycles = 1000",
            "x Starting cycles = 7",
            "Starting cycles = 7 extra",
        ],
    )
    def test_another_cycles_line_gives_no_metric(self, line):
        assert _metrics(TESTER, "", line + "\n") == {}


def test_the_budget_line_still_shows_the_test_ran():
    assert Analyzer()._verify_test_execution({"stderr": "Starting cycles = 300\n"})
