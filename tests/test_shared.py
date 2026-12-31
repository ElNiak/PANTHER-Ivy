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

    In one run on native arm64, bgp_speaker_test_join segfaulted inside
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
    tester exits with code 1 before it can print test_completed, except after a
    failed ``_finalize`` check. An assertion
    is a ``require`` in a monitor on a message the tester received: the tester
    rejected a message the IUT sent. An assumption is the tester's own
    generator guard or a ``_finalize`` check.
    """

    # The last stdout lines of a BGP update-withdraw run.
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

    # The last stdout lines of a BGP join run.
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


class TestAssumptionCaseFromIvyFlags:
    """Rule 1 names each failed assumption's case from Ivy's stderr flags.

    For each failed assumption Ivy's ``ivy_assume`` prints, on stderr, the
    requirement's source text, "<site>: error: assumption failed" and
    "is_LineInFinalizeAction: 0|1". The k-th failure at a site takes the k-th
    such block at that site. The fixtures are real FRR tester runs.
    """

    OUTSIDE = (
        "outside _finalize: a generator guard or a check on a message the IUT sent"
    )

    # A failed _finalize check: the run goes on to test_completed.
    FINALIZE_STDOUT = (
        'assumption_failed("bgp_speaker_test_generator_guard_probe.ivy: line 97")\n'
        'assumption_failed("require update_sent; # [rfc4271:4.3]")\n'
        "test_completed\n"
    )
    FINALIZE_STDERR = (
        '"require update_sent; # [rfc4271:4.3]"\n'
        "bgp_speaker_test_generator_guard_probe.ivy: line 97:"
        " error: assumption failed\n"
        "is_LineInFinalizeAction: 1\n"
        "is_generating: 0\n"
    )

    # A failure outside _finalize, from a tester that printed no generating
    # line.
    OUTSIDE_STDOUT = (
        'assumption_failed("ivy_bgp_speaker_behavior.ivy: line 107")\n'
        'assumption_failed("require is_ivy_tester(src);")\n'
    )
    OUTSIDE_STDERR = (
        '"require is_ivy_tester(src);"\n'
        "ivy_bgp_speaker_behavior.ivy: line 107: error: assumption failed\n"
        "is_LineInFinalizeAction: 0\n"
    )

    # Two failed _finalize checks in one run, with Ivy's debug lines between
    # the two blocks.
    TWO_STDOUT = (
        'assumption_failed("bgp_speaker_test_update.ivy: line 70")\n'
        'assumption_failed("require conn_state(bgp_impl_instance.bgpid)'
        ' = bgp_connection_state.established;")\n'
        'assumption_failed("bgp_speaker_test_update.ivy: line 71")\n'
        'assumption_failed("require update_sent;'
        ' # Forces solver to generate UPDATE before test completes")\n'
        "test_completed\n"
    )
    TWO_STDERR = (
        '"require conn_state(bgp_impl_instance.bgpid)'
        ' = bgp_connection_state.established;"\n'
        "bgp_speaker_test_update.ivy: line 70: error: assumption failed\n"
        "is_LineInFinalizeAction: 1\n"
        'DEBUG: Constructing Ivy file path for: "bgp_speaker_test_update"\n'
        "DEBUG: File exists: yes\n"
        '"require update_sent;'
        ' # Forces solver to generate UPDATE before test completes"\n'
        "bgp_speaker_test_update.ivy: line 71: error: assumption failed\n"
        "is_LineInFinalizeAction: 1\n"
    )

    def test_a_finalize_check_is_named(self):
        result = determine_verdict(self.FINALIZE_STDOUT, self.FINALIZE_STDERR)
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"] == [
            "Assumption failed at bgp_speaker_test_generator_guard_probe.ivy: line 97"
            ": require update_sent; # [rfc4271:4.3] -- a _finalize check failed"
        ]

    def test_a_failure_outside_finalize_is_named_outside(self):
        result = determine_verdict(self.OUTSIDE_STDOUT, self.OUTSIDE_STDERR)
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"] == [
            "Assumption failed at ivy_bgp_speaker_behavior.ivy: line 107"
            f": require is_ivy_tester(src); -- {self.OUTSIDE}"
        ]

    def test_no_stderr_block_reads_as_outside(self):
        result = determine_verdict(self.FINALIZE_STDOUT, "")
        assert result["details"][0].endswith(f" -- {self.OUTSIDE}")

    def test_each_failure_takes_the_block_at_its_own_site(self):
        result = determine_verdict(self.TWO_STDOUT, self.TWO_STDERR)
        assert [d.rsplit(" -- ", 1)[1] for d in result["details"]] == [
            "a _finalize check failed",
            "a _finalize check failed",
        ]

    def test_a_block_is_matched_by_site_not_by_order(self):
        # Only line 71 has a stderr block: line 70 has no flags of its own.
        stderr = self.TWO_STDERR.split("DEBUG: File exists: yes\n")[1]
        result = determine_verdict(self.TWO_STDOUT, stderr)
        assert [d.rsplit(" -- ", 1)[1] for d in result["details"]] == [
            self.OUTSIDE,
            "a _finalize check failed",
        ]


class TestFailedGeneratorGuardIsInconclusive:
    """A run whose only failures are generator guards did not test the IUT.

    Ivy's ``ivy_assume`` prints "is_generating: 1" after a failure while the
    tester generates its own message, and 0 while it checks one the IUT sent.
    The guard fixture is a real FRR run of a BGP probe test whose generator
    guard fails on the tester's first OPEN.
    """

    GUARD = (
        "a tester generator guard failed while the tester was generating its own"
        " message: the run did not test the IUT"
    )
    GUARD_STDOUT = (
        "> bgp_open_message_event(0xac120003,0xac120002,{pversion:0x4,"
        "my_as_number:0x1,hold_time:0xb4,bgp_identifier:0xac120003,"
        "opt_parm_len:0,opt_params:[]})\n"
        'assumption_failed("bgp_speaker_test_generator_guard_probe.ivy: line 48")\n'
        'assumption_failed("require ok;")\n'
    )
    GUARD_STDERR = (
        '"require ok;"\n'
        "bgp_speaker_test_generator_guard_probe.ivy: line 48:"
        " error: assumption failed\n"
        "is_LineInFinalizeAction: 0\n"
        "is_generating: 1\n"
    )
    RECEIVED_STDERR = GUARD_STDERR.replace("is_generating: 1", "is_generating: 0")

    def test_a_failed_generator_guard_is_inconclusive(self):
        result = determine_verdict(self.GUARD_STDOUT, self.GUARD_STDERR)
        assert result["verdict"] == VERDICT_INCONCLUSIVE
        assert result["details"] == [
            "Assumption failed at bgp_speaker_test_generator_guard_probe.ivy: line 48"
            f": require ok; -- {self.GUARD}"
        ]
        assert len(result["assumption_failures"]) == 2

    def test_a_guard_in_a_folder_with_a_blank_is_inconclusive(self):
        """The site and its flags still meet when the path holds a blank."""
        name = "bgp_speaker_test_generator_guard_probe.ivy"
        result = determine_verdict(
            self.GUARD_STDOUT.replace(name, f"my models/{name}"),
            self.GUARD_STDERR.replace(name, f"my models/{name}"),
        )
        assert result["verdict"] == VERDICT_INCONCLUSIVE

    def test_a_check_on_a_message_the_iut_sent_is_non_compliant(self):
        result = determine_verdict(self.GUARD_STDOUT, self.RECEIVED_STDERR)
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"][0].endswith(
            " -- a check on a message the IUT sent failed"
        )

    def test_no_generating_line_stays_non_compliant(self):
        stderr = self.GUARD_STDERR.replace("is_generating: 1\n", "")
        result = determine_verdict(self.GUARD_STDOUT, stderr)
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"][0].endswith(
            " -- outside _finalize: a generator guard or a check on a message"
            " the IUT sent"
        )

    def test_no_stderr_stays_non_compliant(self):
        result = determine_verdict(self.GUARD_STDOUT, "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_a_finalize_flag_is_never_a_guard(self):
        stderr = self.GUARD_STDERR.replace(
            "is_LineInFinalizeAction: 0", "is_LineInFinalizeAction: 1"
        )
        result = determine_verdict(self.GUARD_STDOUT, stderr)
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"][0].endswith(" -- a _finalize check failed")

    def test_a_guard_beside_an_assertion_failure_is_non_compliant(self):
        stdout = (
            'assertion_failed("bgp_fsm.ivy: line 120")\n'
            'assertion_failed("require conn_state(src, dst) = open_sent")\n'
            + self.GUARD_STDOUT
        )
        result = determine_verdict(stdout, self.GUARD_STDERR)
        assert result["verdict"] == VERDICT_NON_COMPLIANT
        assert result["details"][1].endswith(f" -- {self.GUARD}")


class TestInconclusiveMarker:
    """A BLE run that did not test its target prints its cause.

    The tester prints ``test_inconclusive(<cause>)`` on its own stdout line and
    never ``test_completed``. The rule sits after the failure and tester-crash
    rules and before ``test_completed``, and the cause is the verdict's detail.
    A cause carries its own parentheses, so the marker's outer pair is matched.
    """

    # The causes a BLE tester names, in the form it prints them.
    CAUSES = [
        "link_never_up",
        "link_lost(reason=0x08)",
        "dropped_before_mark(reason=0x13)",
        "target_refused(opcode=0x02,error=0x06)",
        "h4_socket_failed(errno=111)",
        "simulation_ended_early(t_us=1234567)",
        "sim_length_reached(t_us=40000000)",
    ]

    # The end of a client-role run whose link broke under a condition.
    LINK_LOST_RUN = (
        "> att_exchange_mtu_req(0x0040,{mtu:0x0100})\n"
        "< att_exchange_mtu_rsp(0x0040,{mtu:0x00f7})\n"
        "ble: link_down t_us=12000000 hci_reason=0x08\n"
        "test_inconclusive(link_lost(reason=0x08))\n"
    )

    @pytest.mark.parametrize("cause", CAUSES)
    def test_each_cause_is_inconclusive_and_is_the_detail(self, cause):
        result = determine_verdict(f"test_inconclusive({cause})\n", "")
        assert result["verdict"] == VERDICT_INCONCLUSIVE
        assert result["details"] == [cause]

    def test_the_marker_after_protocol_activity_names_its_cause(self):
        result = determine_verdict(self.LINK_LOST_RUN, "")
        assert result["verdict"] == VERDICT_INCONCLUSIVE
        assert result["details"] == ["link_lost(reason=0x08)"]

    def test_the_marker_outranks_test_completed(self):
        result = determine_verdict(
            "test_inconclusive(link_never_up)\ntest_completed\n", ""
        )
        assert result["verdict"] == VERDICT_INCONCLUSIVE
        assert result["details"] == ["link_never_up"]

    def test_a_tester_crash_outranks_the_marker(self):
        result = determine_verdict(self.LINK_LOST_RUN, "Aborted (core dumped)")
        assert result["verdict"] == VERDICT_TESTER_CRASH

    def test_a_failed_check_outranks_the_marker(self):
        stdout = (
            'assertion_failed("ble_att.ivy: line 12")\n'
            'assertion_failed("require mtu >= 23")\n'
            "test_inconclusive(link_lost(reason=0x08))\n"
        )
        result = determine_verdict(stdout, "")
        assert result["verdict"] == VERDICT_NON_COMPLIANT

    def test_an_iut_indicator_does_not_turn_the_marker_into_an_iut_crash(self):
        result = determine_verdict(
            "test_inconclusive(link_never_up)\n", "connection refused"
        )
        assert result["verdict"] == VERDICT_INCONCLUSIVE


class TestAbortWording:
    """An abort is a tester crash only in the two forms a shell reports it in.

    A line that says "Aborted" or "Aborted (core dumped)" and no more is one.
    The other is bash's "<shell>: line N: <pid> Aborted <command>", of which the
    pattern reads "line N: <pid> Aborted" wherever it stands in a line. Any
    other line with the word is none: folly prints "*** Aborted at ..." when a
    process receives SIGTERM, and a peer or a stream can be aborted in a healthy
    run.
    """

    NOT_A_CRASH = [
        "*** Aborted at 1796200426 (Unix time, try 'date -d @1796200426') ***\n"
        "*** Signal 15 (SIGTERM) (0x2a0) received by PID 681 (code: user),"
        " stack trace: ***\n",
        "warning: connection aborted by peer\n",
        "Connection aborted\n",
        "stream 3 Aborted by peer\n",
        "Aborted by user request\n",
        "Aborted: connection to z3 lost\n",
        "Aborted (core dump disabled)\n",
        "aborted\n",
        "aborted by peer\n",
    ]

    # Each report, and the indicator that the detail names: the list of crash
    # words is read before the pattern
    A_CRASH = [
        ("Aborted\n", "Aborted"),
        ("Aborted", "Aborted"),
        ("Aborted \t\r\n", "Aborted"),
        ("Aborted (core dumped)\n", "core dumped"),
        ("bash: line 1:    42 Aborted   timeout 200 ./build/t\n", "Aborted"),
        ("/app/my dir/run.sh: line 3:    12 Aborted   ./build/t\n", "Aborted"),
    ]

    @pytest.mark.parametrize("stderr", NOT_A_CRASH)
    def test_other_abort_wording_after_test_completed_passes(self, stderr):
        result = determine_verdict("test_completed\n", stderr)
        assert result["verdict"] == VERDICT_NO_VIOLATION_FOUND

    @pytest.mark.parametrize("report,indicator", A_CRASH)
    def test_a_shell_abort_report_after_test_completed_is_a_tester_crash(
        self, report, indicator
    ):
        for stdout, stderr in [
            ("test_completed\n", report),
            ("test_completed\n" + report, ""),
        ]:
            result = determine_verdict(stdout, stderr)
            assert result["verdict"] == VERDICT_TESTER_CRASH
            assert result["details"] == [f"Crash indicator: {indicator}"]
