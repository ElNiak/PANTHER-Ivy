"""Tests for panther_ivy._shared pure verdict logic and role helpers."""
import pytest

# `tests` is a package (it has __init__.py), so `._shared` resolved to
# tests/_shared.py, which does not exist -- this whole file was uncollectable.
from .._shared import (
    VERDICT_INCONCLUSIVE,
    VERDICT_IUT_CRASH,
    VERDICT_NO_VIOLATION_FOUND,
    VERDICT_NON_COMPLIANT,
    VERDICT_TESTER_CRASH,
    VERDICT_UNKNOWN,
    classify_endpoint_type,
    detect_role,
    determine_verdict,
    oppose_role,
)


class TestDetermineVerdict:
    def test_assumption_failed_returns_non_compliant(self):
        result = determine_verdict("assumption_failed(test)\n", "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_test_completed_returns_no_violation_found(self):
        result = determine_verdict("test_completed\n", "")
        assert result["verdict"] == VERDICT_NO_VIOLATION_FOUND

    def test_protocol_activity_alone_is_inconclusive(self):
        result = determine_verdict("> quic_connected\n< quic_packet\n", "")
        assert result["verdict"] == VERDICT_INCONCLUSIVE

    def test_tester_crash_segfault(self):
        result = determine_verdict("", "Segmentation fault")
        assert result["verdict"] == VERDICT_TESTER_CRASH

    def test_tester_crash_sigabrt(self):
        result = determine_verdict("", "SIGABRT received")
        assert result["verdict"] == VERDICT_TESTER_CRASH

    def test_iut_crash_connection_reset(self):
        result = determine_verdict("", "connection reset")
        assert result["verdict"] == VERDICT_IUT_CRASH

    def test_iut_crash_timed_out(self):
        result = determine_verdict("", "timed out")
        assert result["verdict"] == VERDICT_IUT_CRASH

    def test_empty_output_returns_unknown(self):
        result = determine_verdict("", "")
        assert result["verdict"] == VERDICT_UNKNOWN

    def test_assumption_failed_takes_precedence_over_test_completed(self):
        stdout = "assumption_failed(test)\ntest_completed\n"
        result = determine_verdict(stdout, "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_multiple_assumption_failures_collected(self):
        stdout = (
            "assumption_failed(test_a)\n"
            "assumption_failed(test_b)\n"
        )
        result = determine_verdict(stdout, "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert len(result["assumption_failures"]) == 2

    def test_crash_only_when_no_verdict_markers(self):
        # Crash indicators should NOT override assumption_failed
        stdout = "assumption_failed(test)\n"
        stderr = "Segmentation fault"
        result = determine_verdict(stdout, stderr)
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_details_populated_on_non_compliant(self):
        result = determine_verdict("assumption_failed(test)\n", "")
        assert len(result["details"]) > 0

    def test_details_populated_on_crash(self):
        result = determine_verdict("", "Segmentation fault")
        assert len(result["details"]) > 0


class TestVerdictEquivalence:
    """Verify _shared.determine_verdict matches mixin behavior."""

    @pytest.mark.parametrize(
        "stdout,stderr,expected_verdict",
        [
            ("assumption_failed(test)\n", "", "NON_COMPLIANT"),
            ("test_completed\n", "", "NO_VIOLATION_FOUND"),
            ("> quic_connected\n< quic_packet\n", "", "INCONCLUSIVE"),
            ("", "Segmentation fault", "TESTER_CRASH"),
            ("", "connection reset", "IUT_CRASH"),
            ("", "", "UNKNOWN"),
        ],
    )
    def test_determine_verdict_matches_mixin(
        self, stdout, stderr, expected_verdict
    ):
        result = determine_verdict(stdout, stderr)
        assert result["verdict"] == expected_verdict


class TestOpposeRole:
    def test_oppose_server_returns_client(self):
        assert oppose_role("server") == "client"

    def test_oppose_client_returns_server(self):
        assert oppose_role("client") == "server"


class TestDetectRole:
    def test_server_in_name(self):
        assert detect_role("quic_server_test_stream") == "server"

    def test_client_in_name(self):
        assert detect_role("quic_client_test_stream") == "client"

    def test_unknown_role(self):
        assert detect_role("quic_test_unknown") == "unknown"

    def test_server_suffix(self):
        assert detect_role("test_server") == "server"


class TestClassifyEndpointType:
    def test_server_in_name(self):
        assert classify_endpoint_type("quic_server_test_xxx", "client") == "server"

    def test_client_in_name(self):
        assert classify_endpoint_type("quic_client_test_xxx", "server") == "client"

    def test_mim_in_name(self):
        assert classify_endpoint_type("quic_mim_test_xxx", "server") == "mim"

    def test_attacker_maps_to_server(self):
        assert classify_endpoint_type("quic_server_test_attacker_xxx", "client") == "server"

    def test_attacker_only_maps_to_server(self):
        # Attacker without server/client in the name should still return server
        assert classify_endpoint_type("quic_attacker_test_xxx", "client") == "server"

    def test_unknown_with_role_server_falls_back_to_client(self):
        assert classify_endpoint_type("quic_test_unknown", "server") == "client"

    def test_unknown_with_role_client_falls_back_to_server(self):
        assert classify_endpoint_type("quic_test_unknown", "client") == "server"

    def test_mim_takes_precedence_over_server(self):
        # "mim" checked before "server" in the name
        assert classify_endpoint_type("quic_mim_server_test", "client") == "mim"

    def test_case_insensitive(self):
        assert classify_endpoint_type("QUIC_SERVER_TEST_STREAM", "client") == "server"
        assert classify_endpoint_type("QUIC_CLIENT_TEST_STREAM", "server") == "client"
        assert classify_endpoint_type("QUIC_MIM_TEST_STREAM", "server") == "mim"

    def test_empty_test_name_falls_back(self):
        # Empty string should fall back to oppose_role, not crash
        assert classify_endpoint_type("", "server") == "client"

    def test_mim_takes_precedence_over_client(self):
        assert classify_endpoint_type("quic_mim_client_test", "server") == "mim"

    def test_attacker_without_server_keyword(self):
        # Pure "attacker" name (no "server"/"client") -> server
        assert classify_endpoint_type("quic_attacker_replay", "client") == "server"

    def test_client_test_with_mim_in_scenario_name(self):
        """Client test about MIM scenario should classify as client, not mim."""
        assert classify_endpoint_type("quic_client_test_0rtt_mim_replay", "server") == "client"

    def test_client_test_with_mim_modify(self):
        assert classify_endpoint_type("quic_client_test_mim_modify", "server") == "client"

    def test_server_test_with_mim_suffix(self):
        """Server test about MIM should classify as server, not mim."""
        assert classify_endpoint_type("quic_server_test_mim", "client") == "server"

    def test_actual_mim_test(self):
        """Real MIM tests use quic_mim_test_* naming convention."""
        assert classify_endpoint_type("quic_mim_test_forward", "server") == "mim"


class TestCrashNeverCertifiesCompliance:
    """A tester that died must never be graded as compliant.

    Measured 2026-09-09 on native arm64: bgp_speaker_test_join segfaulted inside
    Z3 (smt::mam_impl::insert, via Z3_solver_push) after 4 generation cycles.
    Because it had emitted protocol activity first, determine_verdict returned
    NO_VIOLATION_FOUND and PANTHER reported "All tests passed successfully",
    success_rate 100.0 -- a false PASS from a crashed run. Two defects combined:
    the crash check sat behind `if verdict == VERDICT_UNKNOWN`, and the message
    `timeout` actually emits ("dumped core") was not in CRASH_INDICATORS_TESTER.
    """

    # The exact string produced by `timeout 120 ./build/<test>` on a SIGSEGV.
    TIMEOUT_CORE = "timeout: the monitored command dumped core"

    def test_timeout_wording_is_recognised_as_a_crash(self):
        """`timeout(1)` says "dumped core", not the shell's "core dumped"."""
        result = determine_verdict("", self.TIMEOUT_CORE)
        assert result["verdict"] == VERDICT_TESTER_CRASH

    def test_crash_overrides_protocol_activity(self):
        """The false PASS: activity before the crash must not mask it."""
        stdout = "> bgp_open\n< bgp_keepalive\n"
        result = determine_verdict(stdout, self.TIMEOUT_CORE)
        assert result["verdict"] == VERDICT_TESTER_CRASH

    def test_crash_overrides_test_completed(self):
        result = determine_verdict("test_completed\n", "Segmentation fault")
        assert result["verdict"] == VERDICT_TESTER_CRASH

    def test_assumption_failure_still_outranks_a_crash(self):
        """A violation the tester positively observed remains authoritative."""
        stdout = "assumption_failed(rfc4271_6_3)\n> bgp_open\n"
        result = determine_verdict(stdout, self.TIMEOUT_CORE)
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_connection_reset_with_activity_is_not_an_iut_crash(self):
        """Normal BGP teardown [rfc4271:6.7] never blames the implementation.

        IUT indicators are deliberately ranked below the activity rule; a
        session that closes cleanly logs "connection reset" all the time.
        Without test_completed the run is inconclusive, never an IUT crash.
        """
        stdout = "> bgp_open\n< bgp_keepalive\n"
        result = determine_verdict(stdout, "connection reset by peer")
        assert result["verdict"] == VERDICT_INCONCLUSIVE

    def test_crash_detail_names_the_matched_indicator(self):
        result = determine_verdict("", self.TIMEOUT_CORE)
        assert any("dumped core" in d for d in result["details"])


class TestTesterCutOffBeforeItsTestEnded:
    """A tester that never printed test_completed did not test the IUT.

    Ivy's generated test prints test_completed after it finalizes, every time.
    A run torn down before that point (a wait shorter than the tester's start,
    a teardown during solving) leaves only the protocol events it had reached,
    so nothing it saw can certify the implementation under test.
    """

    # The shape of such a run: an accepted connection, an OPEN and a KEEPALIVE
    # received, then nothing more; no failure, no crash, no completion line.
    CUT_OFF = (
        "=== Starting RUNTIME phase ===\n"
        "< show_tcp_accepted\n"
        "< show_net_recv_bgp\n"
        "< recv_bgp_open_message(0xc0a86102,0xc0a86103,{pversion:0x4})\n"
        "< bgp_ivy_instance_b.is_generating(0)\n"
        "< recv_bgp_keepalive_message(0xc0a86102,0xc0a86103,{},{length:0x13})\n"
    )

    def test_events_without_test_completed_are_inconclusive(self):
        result = determine_verdict(self.CUT_OFF, "")
        assert result["verdict"] == VERDICT_INCONCLUSIVE
        assert any("test_completed" in d for d in result["details"])

    def test_events_with_test_completed_are_no_violation_found(self):
        result = determine_verdict(self.CUT_OFF + "test_completed\n", "")
        assert result["verdict"] == VERDICT_NO_VIOLATION_FOUND

    def test_an_iut_indicator_without_events_is_still_an_iut_crash(self):
        result = determine_verdict("=== Starting RUNTIME phase ===\n", "broken pipe")
        assert result["verdict"] == VERDICT_IUT_CRASH

    def test_output_without_events_or_test_completed_stays_unknown(self):
        result = determine_verdict("=== Starting RUNTIME phase ===\n", "")
        assert result["verdict"] == VERDICT_UNKNOWN


class TestIvyFailureLinesRule1:
    """Rule 1 reads both of the failure lines Ivy's generated test prints.

    Ivy's ``ivy_assert`` and ``ivy_assume`` each print two stdout lines when a
    requirement fails, the site and then the requirement's source text, and the
    tester exits with code 1 before it can print test_completed. An assertion
    is a ``require`` in a monitor on a message the tester received: the tester
    rejected a message the IUT sent. An assumption is the tester's own
    generator guard or a ``_finalize`` check.
    """

    # The last stdout lines of a BGP update-withdraw run on 2026-10-09.
    ASSERTION_RUN = (
        "=== Starting RUNTIME phase ===\n"
        "< show_tcp_accepted\n"
        "< recv_bgp_open_message(0xc0a86102,0xc0a86103,{pversion:0x4})\n"
        "< bgp_ivy_instance_b.is_generating(0)\n"
        'assertion_failed("bgp_fsm.ivy: line 120")\n'
        'assertion_failed("require conn_state(src, dst, conn_inst.existing)'
        ' = bgp_connection_state.open_sent")\n'
    )
    ASSERTION_SOURCE = (
        "require conn_state(src, dst, conn_inst.existing)"
        " = bgp_connection_state.open_sent"
    )

    # The last stdout lines of a BGP join run on 2026-04-14.
    ASSUMPTION_RUN = (
        "< bgp_ivy_instance_b.is_generating(1)\n"
        'assumption_failed("ivy_bgp_speaker_behavior.ivy: line 134")\n'
        'assumption_failed("require bgp_message.data = stream_data.empty;")\n'
    )

    def test_an_assertion_without_test_completed_is_non_compliant(self):
        result = determine_verdict(self.ASSERTION_RUN, "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_assertion_lines_have_their_own_key(self):
        result = determine_verdict(self.ASSERTION_RUN, "")
        assert len(result["assertion_failures"]) == 2
        assert result["assumption_failures"] == []

    def test_assertion_detail_names_the_kind_the_site_and_the_source(self):
        result = determine_verdict(self.ASSERTION_RUN, "")
        assert len(result["details"]) == 1
        detail = result["details"][0]
        assert detail.startswith("Assertion failed at bgp_fsm.ivy: line 120")
        assert self.ASSERTION_SOURCE in detail
        assert "message the IUT sent" in detail

    def test_source_text_with_parentheses_is_kept_whole(self):
        result = determine_verdict(self.ASSERTION_RUN, "")
        assert self.ASSERTION_SOURCE in result["assertion_failures"][1]

    def test_assumption_detail_names_the_kind(self):
        result = determine_verdict(self.ASSUMPTION_RUN, "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert len(result["assumption_failures"]) == 2
        assert result["assertion_failures"] == []
        detail = result["details"][0]
        assert detail.startswith(
            "Assumption failed at ivy_bgp_speaker_behavior.ivy: line 134"
        )
        assert "require bgp_message.data = stream_data.empty;" in detail
        assert "generator guard" in detail

    def test_a_lone_failure_line_still_names_its_kind(self):
        result = determine_verdict("assertion_failed(oracle)\n", "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"][0].startswith("Assertion failed: oracle")

    def test_assertion_outranks_the_exit_it_causes(self):
        stderr = "bgp_fsm.ivy: line 120: error: assertion failed\nAborted\n"
        result = determine_verdict(self.ASSERTION_RUN, stderr)
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_empty_output_returns_both_keys(self):
        result = determine_verdict("", "")
        assert result["assumption_failures"] == []
        assert result["assertion_failures"] == []
