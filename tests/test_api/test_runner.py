"""Tests for panther_ivy runner API."""
import sys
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

    @pytest.mark.parametrize("seed", [None, 0])
    def test_a_quic_test_without_a_seed_gets_a_new_one(self, seed, capsys):
        def generate():
            """Return the seed of a new command, which stderr alone must name."""
            capsys.readouterr()
            result = generate_test_commands(
                ivy_file=Path(
                    "protocol-testing/quic/quic_tests/quic_server_test_stream.ivy"
                ),
                protocol="quic",
                seed=seed,
                base_path=self.BASE_PATH,
            )
            [command] = result.run_commands.commands
            number = int(command.split("seed=")[1])
            written = capsys.readouterr()
            assert written.out == ""
            assert written.err == (
                f"quic_server_test_stream runs with the new random seed {number}\n"
            )
            return number

        first, second = generate(), generate()
        assert 1 <= first <= 2**31 - 1
        assert first != second

    @pytest.mark.parametrize(
        ("seed", "warned"), [(1, False), (2**31 - 1, False), (-5, True), (2**31, True)]
    )
    def test_a_set_seed_is_passed_on_with_a_warning_when_it_is_out_of_range(
        self, seed, warned, capsys
    ):
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/quic_server_test_stream.ivy"
            ),
            protocol="quic",
            seed=seed,
            base_path=self.BASE_PATH,
        )
        written = capsys.readouterr()

        [command] = result.run_commands.commands
        assert command.endswith(f" seed={seed}")
        assert written.out == ""
        assert written.err.startswith("warning: ") is warned
        assert (f"'{seed}'" in written.err) is warned

    @pytest.mark.parametrize("seed", [None, -5])
    def test_without_a_stderr_no_line_goes_to_stdout(self, seed, capsys, monkeypatch):
        monkeypatch.setattr(sys, "stderr", None)
        result = generate_test_commands(
            ivy_file=Path(
                "protocol-testing/quic/quic_tests/quic_server_test_stream.ivy"
            ),
            protocol="quic",
            seed=seed,
            base_path=self.BASE_PATH,
        )

        assert "seed=" in result.run_commands.commands[0]
        assert capsys.readouterr().out == ""

    @pytest.mark.parametrize(("seed", "expected"), [(None, []), (0, ["seed=0"])])
    def test_another_protocols_test_keeps_its_seed(self, seed, expected, capsys):
        result = generate_test_commands(
            ivy_file=Path("protocol-testing/minip/minip_tests/minip_test.ivy"),
            protocol="minip",
            seed=seed,
            base_path=self.BASE_PATH,
        )
        [command] = result.run_commands.commands
        assert [word for word in command.split() if "seed" in word] == expected
        assert capsys.readouterr().err == ""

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


class TestParseTestOutputInconclusiveMarker:
    """A BLE run's ``test_inconclusive(<cause>)`` reaches the caller with its cause."""

    STDOUT = (
        "< att_exchange_mtu_rsp(0x0040,{mtu:0x00f7})\n"
        "test_inconclusive(target_refused(opcode=0x02,error=0x06))\n"
    )

    def test_the_marker_is_inconclusive_and_its_details_are_the_cause(self):
        result = parse_test_output(self.STDOUT)
        assert result["passed"] is False
        assert result["verdict"] == "INCONCLUSIVE"
        assert result["details"] == "target_refused(opcode=0x02,error=0x06)"

    def test_the_api_reexport_grades_the_marker(self):
        result = determine_verdict("test_inconclusive(link_never_up)\n", "")
        assert result["verdict"] == "INCONCLUSIVE"
        assert result["details"] == ["link_never_up"]
