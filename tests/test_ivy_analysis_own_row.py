"""The analysis grades only the tester's own row by its text.

An IUT's output is not the tester's: folly's SIGTERM banner, a crash word or a
line that starts with "> " in it must not give a verdict, so an IUT row stays
UNKNOWN and never fails or passes a run by its words. In the failures, the
tester's own verdict detail comes first: before another row's messages, and
before the error lines on the tester's own stderr.
"""

import logging
from types import SimpleNamespace

from ..ivy_analysis_mixin import IvyAnalysisMixin

TESTER = "ivy_client"
IUT = "mvfst_server"
ENV = "DockerComposeEnvironment"

# The entrypoint opens each runtime stream with this line; a row reads it as
# evidence that its compile finished.
RUNTIME_START = "=== Starting RUNTIME phase ===\n"

TESTER_PASSED = (
    "> frame.crypto.handle\n< quic_packet_event\n< show_socket_debug_event\n"
    "test_completed\n"
)
TESTER_CUT_OFF = "> frame.crypto.handle\n< quic_packet_event\n"
CUT_OFF_DETAIL = "Protocol activity detected"

# What folly prints when the IUT process receives the teardown's SIGTERM.
FOLLY_SIGTERM_BANNER = (
    "*** Aborted at 1796200426 (Unix time, try 'date -d @1796200426') ***\n"
    "*** Signal 15 (SIGTERM) (0x2a0) received by PID 681 (pthread TID"
    " 0x7f3c2a1fe640) (linux TID 681) (maybe from PID 672, UID 0) (code: user),"
    " stack trace: ***\n"
)

# An IUT's post-run copy of a file its image lacks.
CP_MISSING = "cp: cannot stat '/opt/quant/Debug/bin/*': No such file or directory\n"


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    def __init__(self, test_folder=None, service_name: str = TESTER):
        self.logger = logging.getLogger("test_ivy_analysis_own_row")
        self.service_name = service_name
        self.test_case = SimpleNamespace(test_experiment_dir=test_folder)


def _outputs(tmp_path, files):
    """Write each (key, text) in order and return the collected dict.

    The key is PANTHER's output key, ``<phase>_<type>_<service>``; the dict
    keeps the order given, which is the order the rows are graded in.
    """
    collected = {}
    for key, text in files:
        path = tmp_path / f"{key}.txt"
        path.write_text(text)
        collected[key] = {ENV: str(path)}
    return collected


def _tester(stdout=TESTER_PASSED, stderr=""):
    return [
        (f"runtime_stdout_{TESTER}", RUNTIME_START + stdout),
        (f"runtime_stderr_{TESTER}", RUNTIME_START + stderr),
    ]


class TestAnIutRowIsNotGradedByItsText:
    def test_a_sigterm_banner_and_a_crash_word_leave_the_iut_unknown(self, tmp_path):
        collected = _outputs(
            tmp_path,
            [
                (f"runtime_stdout_{IUT}", RUNTIME_START + "Echo server started\n"),
                (
                    f"runtime_stderr_{IUT}",
                    RUNTIME_START + FOLLY_SIGTERM_BANNER + "Segmentation fault\n",
                ),
            ]
            + _tester(),
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        iut = result["detailed_results"][IUT]
        assert iut["verdict"] == "UNKNOWN"
        assert iut["assumption_failures"] == []
        assert iut["assertion_failures"] == []
        assert result["detailed_results"][TESTER]["verdict"] == "NO_VIOLATION_FOUND"
        assert result["passed"] is True

    def test_a_protocol_line_in_the_iuts_stdout_leaves_it_unknown(self, tmp_path):
        collected = _outputs(
            tmp_path,
            [
                (f"runtime_stdout_{IUT}", RUNTIME_START + "> request sent\n"),
                (f"runtime_stderr_{IUT}", RUNTIME_START),
            ]
            + _tester(),
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["detailed_results"][IUT]["verdict"] == "UNKNOWN"
        assert result["passed"] is True


class TestAManagerWithoutAServiceName:
    def test_it_grades_no_row_by_its_text_and_never_passes(self, tmp_path):
        """The row holds all that a passing tester prints, but whose is it?"""
        collected = _outputs(tmp_path, _tester())
        unset = Analyzer(tmp_path)
        del unset.service_name
        for analyzer in (Analyzer(tmp_path, service_name=None), unset):
            result = analyzer.analyze_outputs_with_data(collected)
            assert result["detailed_results"][TESTER]["verdict"] == "UNKNOWN"
            assert result["passed"] is False


class TestAnIutRowNamesItsErrorLines:
    def test_an_error_line_is_all_that_such_a_row_says(self, tmp_path):
        """Not that its compile and its test left no trace, which is no news."""
        collected = _outputs(
            tmp_path, [(f"post_run_stderr_{IUT}", CP_MISSING)] + _tester()
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        row = result["detailed_results"][IUT]
        assert row["compilation_succeeded"] is row["test_executed"] is False
        assert row["error_messages"] == [CP_MISSING.strip()]


class TestTheTestersVerdictDetailComesFirst:
    def test_it_comes_before_an_iut_rows_post_run_error(self, tmp_path):
        iut = "quant_server"
        collected = _outputs(
            tmp_path,
            [
                (f"runtime_stdout_{iut}", RUNTIME_START + "server ready\n"),
                (f"runtime_stderr_{iut}", RUNTIME_START),
                (f"post_run_stderr_{iut}", CP_MISSING),
            ]
            + _tester(stdout=TESTER_CUT_OFF),
        )
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        assert result["passed"] is False
        assert result["failures"][0].startswith(CUT_OFF_DETAIL)
        assert result["analysis_summary"].startswith(f"Tests failed: {CUT_OFF_DETAIL}")
        assert CP_MISSING.strip() in result["failures"]

    def test_it_comes_before_the_testers_own_error_lines(self, tmp_path):
        stderr = "error: no route to host\nERROR: handshake lost\nFailed: send\n"
        collected = _outputs(tmp_path, _tester(stdout=TESTER_CUT_OFF, stderr=stderr))
        result = Analyzer(tmp_path).analyze_outputs_with_data(collected)
        messages = result["detailed_results"][TESTER]["error_messages"]
        assert messages[0].startswith(CUT_OFF_DETAIL)
        assert messages[1:] == [
            "error: no route to host",
            "ERROR: handshake lost",
            "Failed: send",
        ]
        assert result["failures"] == messages
