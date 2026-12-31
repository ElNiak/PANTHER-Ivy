"""The analysis names what ended a tester that read a session ticket.

The stderr of the tester says that it crashed, or that its own generator could not
go on. A ticket stands there by its length. An older tester prints its bytes, which
are no text; the rest of the file counts all the same. Without it, a failed
generator guard would look like a violation by the server, and a crash like a run
that was cut off or that passed.
"""

import json

import pytest

from .test_ivy_analysis_own_row import (
    ENV,
    RUNTIME_START,
    TESTER,
    TESTER_CUT_OFF,
    TESTER_PASSED,
    Analyzer,
)

pytestmark = pytest.mark.unit

LENGTH = b"vec_to_ptls_iovec 286\n\n"
BYTES = b"vec_to_ptls_iovec 286\n\x00\x00\x01\x9b\x2c\x3d\xf4\xa7\n"
CRASH = "run.sh: line 9: 12 Segmentation fault (core dumped)\n"
SITE = "quic_server_test_0rtt.ivy: line 100"
GUARD_FAILED = f'assumption_failed("{SITE}")\nassumption_failed("x > 0")\n'
GUARD = (
    f"x > 0\n{SITE}: error: assumption failed\n"
    "is_LineInFinalizeAction: 0\nis_generating: 1\n"
)


@pytest.mark.parametrize(
    "stdout, stderr, exit_code, verdict",
    [
        (TESTER_CUT_OFF, CRASH, None, "TESTER_CRASH"),
        (TESTER_PASSED, CRASH, None, "TESTER_CRASH"),
        (TESTER_PASSED, CRASH, 139, "TESTER_CRASH"),
        (TESTER_CUT_OFF + GUARD_FAILED, GUARD, None, "INCONCLUSIVE"),
        (TESTER_PASSED, "", None, "NO_VIOLATION_FOUND"),
    ],
    ids=[
        "crash",
        "crash after the end",
        "crash with an exit code",
        "generator guard",
        "clean",
    ],
)
@pytest.mark.parametrize("ticket", [LENGTH, BYTES], ids=["length", "bytes"])
def test_the_end_of_the_run_is_named_beside_a_ticket(
    tmp_path, stdout, stderr, exit_code, verdict, ticket
):
    if exit_code is not None:
        (tmp_path / f"{TESTER}_inspect.json").write_text(
            json.dumps([{"State": {"Running": False, "ExitCode": exit_code}}])
        )
    out, err = tmp_path / "stdout.log", tmp_path / "stderr.log"
    out.write_text(RUNTIME_START + stdout)
    err.write_bytes(RUNTIME_START.encode() + ticket + stderr.encode())
    result = Analyzer(tmp_path).analyze_outputs_with_data(
        {
            f"runtime_stdout_{TESTER}": {ENV: str(out)},
            f"runtime_stderr_{TESTER}": {ENV: str(err)},
        }
    )["detailed_results"][TESTER]

    assert (result["has_stderr"], result["verdict"]) == (True, verdict)
