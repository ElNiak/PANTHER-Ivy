"""Tests for panther_ivy runner API."""
from pathlib import Path

import pytest

from ...api._shared import determine_verdict
from ...api.runner import generate_test_commands, parse_test_output
from ...api.types import TestRunResult


class TestGenerateTestCommands:
    """Tests using explicit base_path (required parameter)."""

    BASE_PATH = "/opt/panther_ivy/protocol-testing"

    def test_basic_test_commands(self):
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/"
                "quic_server_test_stream.ivy"
            ),
            protocol="quic",
            base_path=self.BASE_PATH,
        )
        assert isinstance(result, TestRunResult)
        # Should include compile phase
        assert "ivyc" in " ".join(result.compile.compile_commands.commands)
        # Should include run phase
        run_cmd = " ".join(result.run_commands.commands)
        assert "quic_server_test_stream" in run_cmd

    def test_test_commands_with_seed(self):
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/"
                "quic_server_test_stream.ivy"
            ),
            protocol="quic",
            seed=42,
            base_path=self.BASE_PATH,
        )
        run_cmd = " ".join(result.run_commands.commands)
        assert "seed=42" in run_cmd

    def test_test_commands_with_iterations(self):
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/"
                "quic_server_test_stream.ivy"
            ),
            protocol="quic",
            iterations=5,
            base_path=self.BASE_PATH,
        )
        run_cmd = " ".join(result.run_commands.commands)
        assert "iters=5" in run_cmd

    def test_test_commands_with_target_addr(self):
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/"
                "quic_server_test_stream.ivy"
            ),
            protocol="quic",
            target_addr="192.168.1.100",
            base_path=self.BASE_PATH,
        )
        run_cmd = " ".join(result.run_commands.commands)
        assert "192.168.1.100" in run_cmd


class TestParseTestOutput:
    def test_parse_no_violation(self):
        stdout = "test_completed\nNO_VIOLATION_FOUND\n"
        result = parse_test_output(stdout)
        assert result["passed"] is True
        assert result["verdict"] == "NO_VIOLATION_FOUND"

    def test_parse_assumption_failed(self):
        stdout = "assumption_failed(quic_server_test_stream)\n"
        result = parse_test_output(stdout)
        assert result["passed"] is False
        assert result["verdict"] == "NON_COMPLIANT"

    def test_parse_assertion_failed_names_the_kind_and_the_site(self):
        # The last stdout lines of a BGP update-withdraw run on 2026-10-09.
        stdout = (
            "< recv_bgp_open_message(0x1,0x2,{})\n"
            'assertion_failed("bgp_fsm.ivy: line 120")\n'
            'assertion_failed("require conn_state(src, dst, conn_inst.existing)'
            ' = bgp_connection_state.open_sent")\n'
        )
        result = parse_test_output(stdout)
        assert result["passed"] is False
        assert result["verdict"] == "NON_COMPLIANT"
        assert result["details"].startswith(
            "Assertion failed at bgp_fsm.ivy: line 120"
        )

    def test_assertion_pattern_is_exported_beside_the_assumption_one(self):
        from ...api import _shared as api_shared

        assert "ASSERTION_FAILED_PATTERN" in api_shared.__all__
        assert api_shared.ASSERTION_FAILED_PATTERN.search('assertion_failed("x")')

    def test_parse_crash(self):
        stdout = ""
        stderr = "Segmentation fault (core dumped)"
        result = parse_test_output(stdout, stderr)
        assert result["passed"] is False
        assert result["verdict"] == "CRASH"

    def test_parse_empty_output(self):
        result = parse_test_output("")
        assert result["passed"] is False
        assert result["verdict"] == "INCONCLUSIVE"

    def test_parse_iut_crash_maps_to_crash(self):
        result = parse_test_output("", "connection reset by peer")
        assert result["passed"] is False
        assert result["verdict"] == "CRASH"

    def test_parse_protocol_activity_alone_is_inconclusive(self):
        stdout = "> quic_connected\n< quic_packet\n"
        result = parse_test_output(stdout)
        assert result["passed"] is False
        assert result["verdict"] == "INCONCLUSIVE"


class TestGenerateTestCommandsPathAgnostic:
    def test_generate_test_commands_requires_base_path(self):
        """base_path is required; calling without it raises ValueError."""
        with pytest.raises(TypeError):
            generate_test_commands(
                ivy_file=Path(
                    "protocol-testing/quic/quic_tests/"
                    "quic_server_test_stream.ivy"
                ),
                protocol="quic",
            )

    def test_generate_test_commands_with_explicit_base_path(self):
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/"
                "quic_server_test_stream.ivy"
            ),
            protocol="quic",
            base_path="/custom/path",
        )
        run_cmd = " ".join(result.run_commands.commands)
        assert "/custom/path" in result.run_commands.working_dir

    def test_generate_test_commands_raises_without_base_path(self):
        """Passing base_path=None explicitly should raise ValueError."""
        with pytest.raises(ValueError, match="base_path"):
            generate_test_commands(
                ivy_file=Path(
                    "protocol-testing/quic/quic_tests/"
                    "quic_server_test_stream.ivy"
                ),
                protocol="quic",
                base_path=None,
            )


class TestParseTestOutputCutOffTester:
    """A tester that never printed test_completed is not a pass, and says why."""

    CUT_OFF = "< show_tcp_accepted\n< recv_bgp_open_message(0x1,0x2,{})\n"

    def test_cut_off_tester_is_inconclusive_and_names_the_missing_line(self):
        result = parse_test_output(self.CUT_OFF)
        assert result["passed"] is False
        assert result["verdict"] == "INCONCLUSIVE"
        assert "test_completed" in result["details"]

    def test_no_output_keeps_its_own_details(self):
        result = parse_test_output("")
        assert result["verdict"] == "INCONCLUSIVE"
        assert result["details"] == "No test execution evidence found"

    def test_inconclusive_details_are_the_verdicts_own(self):
        # The runner adds no sentence of its own: whichever case the verdict
        # names reaches the caller.
        result = parse_test_output(self.CUT_OFF)
        assert result["details"] == "; ".join(
            determine_verdict(self.CUT_OFF, "")["details"]
        )


class TestParseTestOutputFailedGeneratorGuard:
    """A tester stopped by its own generator guard is not graded against the IUT."""

    STDOUT = (
        'assumption_failed("bgp_speaker_test_generator_guard_probe.ivy: line 48")\n'
        'assumption_failed("require ok;")\n'
    )
    STDERR = (
        '"require ok;"\n'
        "bgp_speaker_test_generator_guard_probe.ivy: line 48:"
        " error: assumption failed\n"
        "is_LineInFinalizeAction: 0\n"
        "is_generating: 1\n"
    )

    def test_a_failed_generator_guard_is_inconclusive_and_says_so(self):
        result = parse_test_output(self.STDOUT, self.STDERR)
        assert result["passed"] is False
        assert result["verdict"] == "INCONCLUSIVE"
        assert "generator guard failed" in result["details"]
        assert "line 48" in result["details"]
