"""A client test sends its Retry packet only after the client's first packet.

The Retry packet answers that packet: it takes the client's connection IDs from it,
and the model then removes the TLS object that was made for this client. A tester that
sends it before the client is there crashes, and the run has no verdict.

Every model file that lets the tester send a Retry packet is read here as text, in the
QUIC model and in the attack model, so a new one is checked as well. The mark that the
tests wait for is set in each model's shim, which is read too.
"""

import re
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body

pytestmark = pytest.mark.unit

MODELS = Path(__file__).resolve().parents[1] / "protocol-testing"
FOLDERS = ("quic", "apt/apt_protocols/quic")
SENDS_IT = re.compile(r"^\s*export\s+packet_event_retry\b", re.M)
SETS_IT = re.compile(r"^\s*tp_client_set\s*:=\s*(\w+)", re.M)
TESTS = [
    path.relative_to(MODELS).as_posix()
    for path in sorted(MODELS.rglob("*.ivy"))
    if SENDS_IT.search(path.read_text())
]


def test_the_known_retry_tests_are_among_them():
    """Three in each model. Without them the test below could read nothing at all."""
    names = ("retry", "retry_futur", "retry_notoken")
    known = {
        f"{folder}/quic_tests/client_tests/quic_client_test_{name}.ivy"
        for folder in FOLDERS
        for name in names
    }
    assert known <= set(TESTS)


@pytest.mark.parametrize("path", TESTS)
def test_the_tester_waits_for_the_client_with_its_retry_packet(path):
    """The condition is on the tester's own packet, so it can never blame a client."""
    rule = braced_body((MODELS / path).read_text(), "before packet_event_retry(")
    own = braced_body(rule, "if _generating ")
    assert re.search(r"^\s*require tp_client_set;", own, re.M)


@pytest.mark.parametrize("folder", FOLDERS)
def test_the_shim_marks_the_client_at_its_first_initial_packet(folder):
    """Never marked, the tests would wait for ever; marked at the start, not at all."""
    shim = (MODELS / folder / "quic_shims/quic_shim.ivy").read_text()
    starts = re.finditer(r"^after init \{", shim, re.M)
    at_start = "".join(braced_body(shim[start.start() :], "") for start in starts)
    assert SETS_IT.findall(at_start) == ["false"]
    first_packet = braced_body(shim, "after tls_client_initial_response(")
    assert SETS_IT.findall(first_packet)[-1:] == ["true"]
