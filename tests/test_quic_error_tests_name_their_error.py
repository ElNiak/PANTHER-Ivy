"""What a QUIC test says of a peer that closes the connection with an error.

37 tests send something forbidden and expect the peer to close with an error. Each
names it in one line, and one rule in ``quic_transport_error_code`` holds for all: the
named error passes and ends the test, and so does a general one: "In particular, an
endpoint MAY use any applicable error code when it detects an error condition; a
generic error code (such as PROTOCOL_VIOLATION or INTERNAL_ERROR) can always be used in
place of specific error codes." [rfc9000:11] Any other error fails, and so does a run
without a close. In every other test, each error fails.

Two of the 37 give the peer more connection IDs than it takes. While it has room, no
error is right, and a run that ends then is inconclusive. The same holds for the two
that open a stream beyond the peer's limit, until they have opened it.

One more test provokes an error that a server need not report: it repeats a connection
ID, and from then on the server may close for it or go on. Past the server's own limit
of connection IDs, CONNECTION_ID_LIMIT_ERROR is right as well. Its two copies in the
attack model do the same.

One test of a server, one of a client, one with a weaker final check, the two that give
too many connection IDs, the two that open a stream too many, an ordinary one and the
one that repeats a connection ID are emitted to C++, as the tester's compile step
assembles them. Their handling of a close runs in a small harness.
The other tests, and the attack model's copies, are read as text.

What a run against a live peer does is not tested here.
"""

import re
import subprocess
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

MODELS = Path(__file__).resolve().parents[1] / "protocol-testing"
MODEL_FOLDERS = ["quic", "apt/apt_protocols/quic"]
OF_A_SERVER, OF_A_CLIENT, ORDINARY = (
    "quic_server_test_newcoid_rtp_error",
    "quic_client_test_retirecoid_error",
    "quic_server_test_stream",
)
WITH_A_WEAKER_CHECK = "quic_server_test_token_error"
GIVES_TOO_MANY_IDS = [
    "quic_server_test_tp_limit_acticoid_error",
    "quic_client_test_tp_limit_acticoid_error",
]
OPENS_A_STREAM_TOO_MANY = [
    "quic_server_test_max_limit_error",
    "quic_client_test_limit_max_error",
]
FLOW_CONTROL_ERROR, STREAM_LIMIT_ERROR, STREAM_STATE_ERROR = 0x3, 0x4, 0x5
FRAME_ENCODING_ERROR, TRANSPORT_PARAMETER_ERROR = 0x7, 0x8
CONNECTION_ID_LIMIT_ERROR, INVALID_TOKEN, CRYPTO_BUFFER_EXCEEDED = 0x9, 0xB, 0xD
INTERNAL_ERROR, PROTOCOL_VIOLATION = 0x1, 0xA
GENERAL = {INTERNAL_ERROR, PROTOCOL_VIOLATION}
# In these packets the first one stands for an application's close.
APPLICATION_ERROR, EARLIER = 0xC, ["initial", "handshake"]
# Every error of QUIC, the compatible-version one, and two TLS alerts
ERRORS = [*range(0x1, 0x11), 0x53F8, 0x100, 0x128]

EXPECTED = {
    "server_test_blocked_streams_maxstream_error": {
        FRAME_ENCODING_ERROR,
        STREAM_LIMIT_ERROR,
    },
    "server_test_crypto_limit_error": {CRYPTO_BUFFER_EXCEEDED, FRAME_ENCODING_ERROR},
    "server_test_double_tp_error": {TRANSPORT_PARAMETER_ERROR},
    "server_test_handshake_done_error": {PROTOCOL_VIOLATION},
    "server_test_max_error": {FRAME_ENCODING_ERROR},
    "server_test_max_limit_error": {STREAM_LIMIT_ERROR},
    "server_test_new_token_error": {PROTOCOL_VIOLATION},
    "server_test_newcoid_length_error": {FRAME_ENCODING_ERROR},
    "server_test_newcoid_rtp_error": {FRAME_ENCODING_ERROR},
    "server_test_newcoid_zero_error": {PROTOCOL_VIOLATION},
    "server_test_newconnectionid_error": {PROTOCOL_VIOLATION},
    "server_test_no_icid": {TRANSPORT_PARAMETER_ERROR},
    "server_test_retirecoid_error": {PROTOCOL_VIOLATION},
    "server_test_retry_tp_error": {TRANSPORT_PARAMETER_ERROR},
    "server_test_stop_sending_error": {STREAM_STATE_ERROR},
    "server_test_stream_limit_error": {FLOW_CONTROL_ERROR, FRAME_ENCODING_ERROR},
    "server_test_token_error": {INVALID_TOKEN},
    "server_test_tp_acticoid_error": {TRANSPORT_PARAMETER_ERROR},
    "server_test_tp_error": {TRANSPORT_PARAMETER_ERROR},
    "server_test_tp_inv_cid": {TRANSPORT_PARAMETER_ERROR},
    "server_test_tp_limit_acticoid_error": {CONNECTION_ID_LIMIT_ERROR},
    "server_test_unkown": {FRAME_ENCODING_ERROR},
    "client_test_blocked_streams_maxstream_error": {
        FRAME_ENCODING_ERROR,
        STREAM_LIMIT_ERROR,
    },
    "client_test_double_tp_error": {TRANSPORT_PARAMETER_ERROR},
    "client_test_handshake_done_error": {PROTOCOL_VIOLATION},
    "client_test_limit_max_error": {STREAM_LIMIT_ERROR},
    "client_test_new_token_address_validation": {FRAME_ENCODING_ERROR},
    "client_test_new_token_error": {FRAME_ENCODING_ERROR},
    "client_test_newcoid_zero_error": {PROTOCOL_VIOLATION},
    "client_test_no_odci": {TRANSPORT_PARAMETER_ERROR},
    "client_test_retirecoid_error": {PROTOCOL_VIOLATION},
    "client_test_tp_acticoid_error": {TRANSPORT_PARAMETER_ERROR},
    "client_test_tp_error": {TRANSPORT_PARAMETER_ERROR},
    "client_test_tp_inv_cid": {TRANSPORT_PARAMETER_ERROR},
    "client_test_tp_limit_acticoid_error": {CONNECTION_ID_LIMIT_ERROR},
    "client_test_tp_prefadd_error": {TRANSPORT_PARAMETER_ERROR},
    "client_test_unkown": {FRAME_ENCODING_ERROR},
}
# The tester of these does not provoke the named error yet: it sends nothing
# forbidden, or provokes another error. The list comes from reading, from full builds of
# all 37 and from runs, not from the tests below: none of them notices a test that the
# C++ compiler refuses.
NOT_USABLE = {
    "server_test_blocked_streams_maxstream_error",
    "server_test_crypto_limit_error",
    "server_test_max_error",
    "server_test_newcoid_zero_error",
    "server_test_newconnectionid_error",
    "server_test_stream_limit_error",
    "server_test_token_error",
    "client_test_blocked_streams_maxstream_error",
    "client_test_handshake_done_error",
    "client_test_newcoid_zero_error",
}
# The frame that provokes the error, in each usable test that needs one. The other
# usable tests do it with their transport parameters.
PROVOKED_BY = {
    "server_test_handshake_done_error": "handshake_done",
    "server_test_max_limit_error": "stream",
    "server_test_new_token_error": "new_token",
    "server_test_newcoid_length_error": "new_connection_id",
    "server_test_newcoid_rtp_error": "new_connection_id",
    "server_test_retirecoid_error": "retire_connection_id",
    "server_test_stop_sending_error": "stop_sending",
    "server_test_tp_limit_acticoid_error": "new_connection_id",
    "server_test_unkown": "unknown_frame",
    "client_test_limit_max_error": "stream",
    "client_test_new_token_address_validation": "new_token",
    "client_test_new_token_error": "new_token",
    "client_test_retirecoid_error": "retire_connection_id",
    "client_test_tp_limit_acticoid_error": "new_connection_id",
    "client_test_unkown": "unknown_frame",
}
# What these tests need to have done before the named error is right, and the file that
# holds it
CONDITIONS = {
    **dict.fromkeys(
        GIVES_TOO_MANY_IDS,
        ("gave_too_many_ids", "ivy_quic_more_ids_than_the_peer_takes"),
    ),
    **dict.fromkeys(
        OPENS_A_STREAM_TOO_MANY,
        ("opened_a_stream_beyond", "ivy_quic_stream_beyond_the_peers_limit"),
    ),
}
# The final check of the tests that do not insist on a close
OTHER_FINAL_CHECKS = {
    "server_test_max_limit_error": "~is_no_error | ~peer_read_the_stream_beyond",
    "server_test_newconnectionid_error": "conn_total_data(the_cid) > 0 | ~is_no_error",
    "server_test_token_error": "~is_no_error | ~handshake_done_send",
    "server_test_tp_limit_acticoid_error": "~is_no_error | ~peer_read_too_many_ids",
    "client_test_limit_max_error": "~is_no_error | ~peer_read_the_stream_beyond",
    "client_test_tp_limit_acticoid_error": "~is_no_error | ~peer_read_too_many_ids",
}
# The test that repeats a connection ID, and where its three copies lie
REPEATS_AN_ID = "quic_server_test_ncid_quant_vulne"
IN_THE_ATTACK_MODEL = "apt/apt_tests/attacker_server_tests/quic_attacker_server_test"
COPIES = [
    f"quic/quic_tests/server_tests/{REPEATS_AN_ID}.ivy",
    f"{IN_THE_ATTACK_MODEL}_ncid_quant_vulne.ivy",
    f"{IN_THE_ATTACK_MODEL}_ncid_quant_vulne_random.ivy",
]

HARNESS = """\
#include <cstdlib>
#include <iostream>
#include <string>
namespace {test} {{
typedef int cid;
// A part of the state that this test does not ask about: every condition on it holds.
template <class T> struct always {{
    T value;
    T &operator[](int) {{ return value; }}
}};
enum quic_packet_type {{ quic_packet_type__initial, quic_packet_type__handshake,
                        quic_packet_type__one_rtt, quic_packet_type__zero_rtt }};
struct frame__close {{
    unsigned err_code; unsigned long long reason_phrase_length; int reason_phrase;
}};
struct frame__connection_close : frame__close {{}};
struct frame__application_close : frame__close {{}};
struct frame {{
    template <class T> struct twrap {{ twrap(const T &) {{}} }};
    template <class T> frame(int, twrap<T> *) {{}}
}};
struct failed {{}};

const int the_cid = 1, peer = 2;
bool _generating, zero_rtt_allowed, connection_closed, handshake_done_send, ended;
bool is_no_error = true;
always<bool> connected = {{true}}, established_1rtt_keys = {{true}},
    established_handshake_keys = {{true}}, conn_closed = {{false}};
struct {{
    int operator[](int id) {{ return id == the_cid ? peer : the_cid; }}
}} connected_to;
always<int> num_queued_frames = {{0}};
always<quic_packet_type> queued_level = {{quic_packet_type__one_rtt}};
// NO_DATA: the peer closes before it sent any stream data.
always<unsigned long long> conn_total_data = {{
    std::getenv("NO_DATA") ? 0ull : 2000ull}};
struct {{ unsigned addr; }} client__ep = {{1}};
// ANNOUNCED_LIMIT: how many connection IDs the peer takes, when it announced that.
// GIVEN_IDS: how many the tester gave it. RETIRED_IDS: how many of them it retired.
// The tester's own values are a trap.
unsigned long long number(const char *name, unsigned long long otherwise) {{
    const char *value = std::getenv(name);
    return value ? std::atoi(value) : otherwise;
}}
struct parameters {{
    bool active_connection_id_limit__is_set;
    struct {{ unsigned long long stream_pos_32; }} active_connection_id_limit__value;
}};
struct {{
    parameters operator[](int id) {{
        if (id == the_cid) return {{true, {{0}}}};
        const char *name = "ANNOUNCED_LIMIT";
        return {{std::getenv(name) != nullptr, {{number(name, 0)}}}};
    }}
}} trans_params;
struct {{
    unsigned long long operator[](int id) {{
        return id == peer ? number("GIVEN_IDS", 1) : 0;
    }}
}} num_conn;
unsigned long long ids_retired = number("RETIRED_IDS", 0);
// A connection's stream, or the number of its ID
struct __tup__cid__unsigned {{
    int id;
    unsigned stream;
    __tup__cid__unsigned(int id, unsigned stream) : id(id), stream(stream) {{}}
}};
// READ_IDS: how many of the IDs the peer has, with the one of the handshake. The tester
// sent ID n in packet 10 + n, and the peer acknowledged the packets of the later ones.
// READ_STREAM: it acknowledged packet 8. That one and packet 5 held the stream beyond.
// LAST_UNSENT: the tester made the last ID, and did not send it.
struct __tup__cid__quic_packet_type__unsigned {{
    int id;
    quic_packet_type level;
    unsigned number;
    __tup__cid__quic_packet_type__unsigned(int id, quic_packet_type level,
                                           unsigned number)
        : id(id), level(level), number(number) {{}}
}};
struct {{
    bool operator[](const __tup__cid__quic_packet_type__unsigned &one) {{
        // What the tester acknowledged, and other kinds of packets, are a trap.
        if (one.id == peer || one.level != quic_packet_type__one_rtt) return true;
        if (one.number == 8) return std::getenv("READ_STREAM") != nullptr;
        if (one.number == 5) return false;
        if (one.number <= 10) return true;
        const unsigned long long given = number("GIVEN_IDS", 1);
        const unsigned long long read = number("READ_IDS", 1);
        return one.number < 10 + given && one.number > 10 + given - read;
    }}
}} acked_pkt;
struct __tup__cid__quic_packet_type {{
    int id;
    __tup__cid__quic_packet_type(int id, quic_packet_type level)
        : id(level == quic_packet_type__one_rtt ? id : peer) {{}}
}};
struct {{
    unsigned operator[](const __tup__cid__quic_packet_type &one) {{
        return one.id == the_cid ? 8 : 4;
    }}
}} last_pkt_num;
struct {{
    unsigned operator[](int id) {{
        return id == the_cid ? number("GIVEN_IDS", 1) - 1 : 0;
    }}
}} last_cid_seq;
struct {{
    bool operator[](const __tup__cid__unsigned &one) {{
        return !std::getenv("LAST_UNSENT") || one.stream + 1 < number("GIVEN_IDS", 1);
    }}
}} id_was_sent;
struct {{
    unsigned operator[](const __tup__cid__unsigned &one) {{ return 10 + one.stream; }}
}} packet_with_id;
// TAKEN_STREAM: the tester chose this one, beyond the peer's limit. OPENED: it made the
// frame. The peer's record of the same stream is a trap, and so is stream 0.
const unsigned stream_beyond = number("TAKEN_STREAM", 0);
const bool has_stream_beyond = std::getenv("TAKEN_STREAM") != nullptr;
struct {{
    bool operator[](const __tup__cid__unsigned &one) {{
        return one.id == peer || one.stream == 0 || std::getenv("OPENED");
    }}
}} stream_seen;
// The peer has acknowledged every packet with another stream.
struct __tup__cid__unsigned__unsigned {{
    int id;
    unsigned stream, number;
    __tup__cid__unsigned__unsigned(int id, unsigned stream, unsigned number)
        : id(id), stream(stream), number(number) {{}}
}};
struct {{
    bool operator[](const __tup__cid__unsigned__unsigned &one) {{
        if (one.stream != stream_beyond || !has_stream_beyond) return true;
        return std::getenv("OPENED") && (one.number == 5 || one.number == 8);
    }}
}} stream_was_in;
std::ostream &__ivy_out = std::cout;
#define ext__opened_a_stream_beyond opened_a_stream_beyond
#define ext__peer_read_the_stream_beyond peer_read_the_stream_beyond
#define ext__say_the_stream_was_not_read say_the_stream_was_not_read
#define ext__ids_that_the_peer_takes ids_that_the_peer_takes
#define ext__peer_read_too_many_ids peer_read_too_many_ids
#define ext__say_ids_were_not_read say_ids_were_not_read
#define ext__say_when_no_stream_was_beyond say_when_no_stream_was_beyond
#define ext__say_no_stream_was_beyond say_no_stream_was_beyond
#define ext__gave_too_many_ids gave_too_many_ids
#define ext__say_when_ids_were_missing say_when_ids_were_missing
#define ext__say_ids_were_missing say_ids_were_missing

struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
void ivy_assert(bool holds, const char *) {{ if (!holds) throw failed(); }}
void ivy_assume(bool holds, const char *text) {{ ivy_assert(holds, text); }}
unsigned long long stream_data__end(int) {{ return 0; }}
void enqueue_frame(int, frame, quic_packet_type, bool, unsigned) {{}}
void enqueue_frame_rtt(int, frame, quic_packet_type, bool) {{}}
void handle_h3_error(unsigned) {{}}
void __ivy_request_end() {{ ended = true; }}
{actions}
void handle(const frame__connection_close &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{connection_close}}}
void handle(const frame__application_close &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{application_close}}}
template <class T> void close(unsigned code, quic_packet_type level) {{
    T f;
    f.err_code = code;
    f.reason_phrase_length = f.reason_phrase = 0;
    queued_level.value = level;
    handle(f, peer, the_cid, level, 0);
}}
}}
using namespace {test};
// Each argument is a close of the peer: quic=<code>, app=<code>, or quic's own in
// another packet, initial=<code>, handshake=<code> or early=<code>. The test ends after
// the last one, at the latest, and its final check runs.
int main(int argc, char **argv) {{
    try {{
        for (int i = 1; i < argc; i++) {{
            std::string what = argv[i];
            unsigned code = std::atoi(what.c_str() + what.find('=') + 1);
            zero_rtt_allowed = what[0] == 'e';
            if (what[0] == 'a')
                close<frame__application_close>(code, quic_packet_type__one_rtt);
            else close<frame__connection_close>(
                code, what[0] == 'i'   ? quic_packet_type__initial
                      : what[0] == 'h' ? quic_packet_type__handshake
                      : what[0] == 'e' ? quic_packet_type__zero_rtt
                                       : quic_packet_type__one_rtt);
        }}
        std::cout << (ended ? "ends " : "goes on ");
        _finalize();
        std::cout << "and passes";
    }} catch (failed) {{
        std::cout << "and fails";
    }}
    return 0;
}}
"""


def actions(emitted, test):
    """Give the generated C++ of the shared rule and of the final check."""
    parts = []
    for kind, name, given in (
        ("bool", "opened_a_stream_beyond", ""),
        ("bool", "peer_read_the_stream_beyond", ""),
        ("void", "say_no_stream_was_beyond", ""),
        ("void", "say_the_stream_was_not_read", ""),
        ("void", "say_when_no_stream_was_beyond", ""),
        ("unsigned long long", "ids_that_the_peer_takes", ""),
        ("bool", "gave_too_many_ids", ""),
        ("bool", "peer_read_too_many_ids", ""),
        ("void", "say_ids_were_missing", ""),
        ("void", "say_ids_were_not_read", ""),
        ("void", "say_when_ids_were_missing", ""),
        ("bool", "error_fits", "unsigned ec, unsigned expected"),
        ("bool", "expected_error", "unsigned ec"),
        ("void", "end_test_at_expected_close", ""),
        ("bool", "replaces_application_close", "unsigned ec, quic_packet_type e"),
        ("void", "handle_transport_error", "unsigned ec"),
        ("void", "_finalize", ""),
    ):
        anchor = f"{kind} {test}::{name}("
        # An ordinary test has no use for error_fits, and most count no IDs or streams.
        if anchor in emitted:
            body = braced_body(emitted, anchor)
            parts.append(f"{kind} {name}({given}) {{{body}}}")
    flags = set(re.findall(r"\b(is_\w+) = ", "\n".join(parts))) - {"is_no_error"}
    return "".join(f"bool {flag};\n" for flag in sorted(flags)) + "\n".join(parts)


@pytest.fixture(scope="module")
def close(tmp_path_factory):
    """Return a function that lets a peer close, and says what the test makes of it."""
    tests = (OF_A_SERVER, OF_A_CLIENT, WITH_A_WEAKER_CHECK, *GIVES_TOO_MANY_IDS)
    tests += (*OPENS_A_STREAM_TOO_MANY, ORDINARY, REPEATS_AN_ID)
    emitted = emit_quic_tests(tmp_path_factory.mktemp("error_close"), *tests)
    folders = {}
    for test in tests:
        text = emitted[test]
        folders[test] = tmp_path_factory.mktemp("error_close")
        handled = {}
        for kind in ("connection_close", "application_close"):
            exported = f"void {test}::ext__frame__{kind}__handle("
            plain = f"void {test}::frame__{kind}__handle("
            handled[kind] = braced_body(text, exported if exported in text else plain)
        source = HARNESS.format(test=test, actions=actions(text, test), **handled)
        compile_and_run(source, folders[test], flags=("-std=c++11",))

    def run(test, *closes):
        ran = subprocess.run(
            [str(folders[test] / "harness"), *closes],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert ran.returncode == 0, ran.stderr
        return ran.stdout

    return run


ERROR_TESTS = [
    (OF_A_SERVER, FRAME_ENCODING_ERROR),
    (OF_A_CLIENT, PROTOCOL_VIOLATION),
]
SIDES = ["server", "client"]


@pytest.mark.parametrize("test, expected", ERROR_TESTS, ids=SIDES)
def test_the_expected_error_and_the_general_ones_end_the_test(close, test, expected):
    """And the test passes. Each other error fails."""
    for code in ERRORS:
        passes = code in GENERAL | {expected}
        said = "ends and passes" if passes else "and fails"
        assert close(test, f"quic={code}") == said, hex(code)


@pytest.mark.parametrize("test, expected", ERROR_TESTS, ids=SIDES)
def test_a_peer_that_does_not_close_with_the_error_fails(close, test, expected):
    """It goes on, or it closes without an error."""
    assert close(test) == "goes on and fails"
    assert close(test, "quic=0") == "and fails"


@pytest.mark.parametrize("test, expected", ERROR_TESTS, ids=SIDES)
def test_an_applications_close_is_never_the_expected_error(close, test, expected):
    """The number may be equal, but the code is the application's [rfc9000:20.2]."""
    for code in (0, expected, *GENERAL, 268):
        assert close(test, f"app={code}") == "and fails"
    for level in EARLIER:
        assert close(test, f"{level}={APPLICATION_ERROR}") == "and fails"


@pytest.mark.parametrize("test, expected", ERROR_TESTS, ids=SIDES)
@pytest.mark.parametrize("later", ["quic={}", "app=0", "app=8"])
def test_what_a_peer_sends_after_the_expected_close_changes_nothing(
    close, test, expected, later
):
    """The tester still handles a packet that came in the same read.

    A peer may also send its close twice [rfc9000:10.2.3].
    """
    closes = [f"quic={expected}", later.format(expected)]
    assert close(test, *closes) == "ends and passes"


def test_a_weaker_final_check_passes_every_close_without_an_error(close):
    """It asks for no close while no HANDSHAKE_DONE was sent."""
    replacing = [f"{level}={APPLICATION_ERROR}" for level in EARLIER]
    for how in ("quic=0", "app=268", *replacing):
        assert close(WITH_A_WEAKER_CHECK, how) == "goes on and passes", how
    in_one_rtt = close(WITH_A_WEAKER_CHECK, f"quic={APPLICATION_ERROR}")
    assert in_one_rtt == "and fails"


@pytest.mark.parametrize("limit, retired", [(None, 0), (2, 0), (7, 0), (2, 3)])
@pytest.mark.parametrize("test", GIVES_TOO_MANY_IDS, ids=SIDES)
def test_a_peer_reports_too_many_connection_ids_and_only_then(
    close, monkeypatch, test, limit, retired
):
    """The limit is two when the peer announced none [rfc9000:18.2].

    Each ID that the peer retired makes room for one more. While there is room, a
    close with an error is wrong, and a run without one says nothing about the peer.
    Without a close, the peer is to blame only when it acknowledged too many IDs.
    """
    monkeypatch.delenv("LAST_UNSENT", raising=False)
    monkeypatch.delenv("ANNOUNCED_LIMIT", raising=False)
    if limit is not None:
        monkeypatch.setenv("ANNOUNCED_LIMIT", str(limit))
    monkeypatch.setenv("RETIRED_IDS", str(retired))
    room = (limit or 2) + retired
    cause = "the tester did not give more connection IDs than the peer takes"
    for ids in (1, room):
        monkeypatch.setenv("GIVEN_IDS", str(ids))
        monkeypatch.setenv("READ_IDS", str(ids))
        for code in ERRORS:
            assert close(test, f"quic={code}") == "and fails", (ids, hex(code))
        for closes in ([], ["quic=0"], [f"app={CONNECTION_ID_LIMIT_ERROR}"]):
            # The final check also runs at a close, and then says it twice.
            said = close(test, *closes)
            last = f"goes on test_inconclusive({cause})\nand passes"
            assert said.endswith(last)
    cause = "the peer did not acknowledge more connection IDs than it takes"
    unread = f"goes on test_inconclusive({cause})\nand passes"
    for ids in (room + 1, room + 30):
        monkeypatch.setenv("GIVEN_IDS", str(ids))
        for read in (1, room, room + 1, ids):
            monkeypatch.setenv("READ_IDS", str(read))
            for code in ERRORS:
                passes = code in GENERAL | {CONNECTION_ID_LIMIT_ERROR}
                said = "ends and passes" if passes else "and fails"
                assert close(test, f"quic={code}") == said, (ids, hex(code))
            for closes in ([], ["quic=0"], [f"app={CONNECTION_ID_LIMIT_ERROR}"]):
                said = close(test, *closes)
                assert said.endswith("and fails" if read > room else unread), read
        # An ID that the tester made and did not send counts for nothing.
        monkeypatch.setenv("READ_IDS", str(room + 1))
        monkeypatch.setenv("LAST_UNSENT", "1")
        assert close(test) == unread
        monkeypatch.delenv("LAST_UNSENT")


@pytest.mark.parametrize("test", OPENS_A_STREAM_TOO_MANY, ids=SIDES)
def test_a_peer_reports_a_stream_beyond_its_limit_and_only_then(
    close, monkeypatch, test
):
    """Before the tester has opened it, a close with an error is wrong.

    A run without one then says nothing about the peer. It says something only when the
    peer acknowledged one of the packets with that stream.
    """
    monkeypatch.delenv("OPENED", raising=False)
    monkeypatch.setenv("READ_STREAM", "1")
    cause = "the tester did not open a stream beyond the peer's limit"
    for taken in (None, "400"):
        monkeypatch.delenv("TAKEN_STREAM", raising=False)
        if taken:
            monkeypatch.setenv("TAKEN_STREAM", taken)
        for code in ERRORS:
            assert close(test, f"quic={code}") == "and fails", (taken, hex(code))
        for closes in ([], ["quic=0"], [f"app={STREAM_LIMIT_ERROR}"]):
            # The final check also runs at a close, and then says it twice.
            said = close(test, *closes)
            last = f"goes on test_inconclusive({cause})\nand passes"
            assert said.endswith(last)
    monkeypatch.setenv("OPENED", "1")
    for code in ERRORS:
        passes = code in GENERAL | {STREAM_LIMIT_ERROR}
        said = "ends and passes" if passes else "and fails"
        assert close(test, f"quic={code}") == said, hex(code)
    assert close(test) == "goes on and fails"
    for how in ("quic=0", f"app={STREAM_LIMIT_ERROR}"):
        assert close(test, how).endswith("and fails")
    monkeypatch.delenv("READ_STREAM")
    cause = "the peer did not acknowledge the stream beyond its limit"
    for closes in ([], ["quic=0"], [f"app={STREAM_LIMIT_ERROR}"]):
        said = close(test, *closes)
        assert said.endswith(f"goes on test_inconclusive({cause})\nand passes")
    assert close(test, f"quic={STREAM_LIMIT_ERROR}") == "ends and passes"


def test_a_wrong_error_after_the_expected_one_still_fails(close):
    """The expected close opens no door for another error."""
    closes = [f"quic={FRAME_ENCODING_ERROR}", f"quic={TRANSPORT_PARAMETER_ERROR}"]
    assert close(OF_A_SERVER, *closes) == "and fails"


def test_an_ordinary_test_accepts_no_error_of_quic(close):
    """Neither a general one, nor one of the last four of the standard's list."""
    for code in ERRORS:
        assert close(ORDINARY, f"quic={code}") == "and fails", hex(code)
        assert close(ORDINARY, f"early={code}") == "and fails", hex(code)
        for level in EARLIER if code != APPLICATION_ERROR else ():
            assert close(ORDINARY, f"{level}={code}") == "and fails", hex(code)


@pytest.mark.parametrize(
    "how", ["quic=0", "early=0", "app=0", "app=1", "app=13", "app=268"]
)
def test_an_ordinary_test_goes_on_after_a_close_without_an_error(close, how):
    """The shared rule ends no test that names no error."""
    assert close(ORDINARY, how) == "goes on and passes"


@pytest.mark.parametrize("level", EARLIER)
def test_an_ordinary_test_takes_an_applications_close_in_every_packet(close, level):
    """QUIC's own frame stands for it before the handshake is done [rfc9000:10.2.3]."""
    replacing = f"{level}={APPLICATION_ERROR}"
    assert close(ORDINARY, replacing) == "goes on and passes"
    assert close(ORDINARY, replacing, "app=268") == "goes on and passes"
    assert close(ORDINARY, f"quic={INTERNAL_ERROR}", replacing) == "and fails"
    assert close(ORDINARY, replacing, f"quic={INTERNAL_ERROR}") == "and fails"


def text_of(model, test):
    """Read a test of one of the two models."""
    side = test.split("_")[0]
    path = MODELS / model / "quic_tests" / f"{side}_tests" / f"quic_{test}.ivy"
    return path.read_text()


@pytest.mark.parametrize("model", MODEL_FOLDERS)
@pytest.mark.parametrize("test", EXPECTED)
def test_each_error_test_names_its_error_in_one_line(model, test):
    """It has no check of its own at a close, and asks for the close at the end."""
    text = text_of(model, test)
    [line] = re.findall(r"^after expected_error\b.*$", text, re.M)
    given = "(ec:error_code) returns (ok:bool) { ok := "
    fits = line.removeprefix("after expected_error" + given).removesuffix(" }")
    if f"quic_{test}" in CONDITIONS:
        fits, condition = fits.split(" & ")
        assert condition == CONDITIONS[f"quic_{test}"][0]
    codes = [re.fullmatch(r"error_fits\(ec,(0x\w+)\)", x) for x in fits.split(" | ")]

    assert {int(code[1], 16) for code in codes} == EXPECTED[test]
    handler = braced_body(text, "before frame.connection_close.handle(")
    assert "else" not in handler and "is_" not in handler
    final = braced_body(text, "export action _finalize = ")
    checks = re.findall(r"^\s*require (.*?);?\s*$", final, re.M)
    assert checks == [OTHER_FINAL_CHECKS.get(test, "~is_no_error")]


@pytest.mark.parametrize("model", MODEL_FOLDERS)
def test_no_other_test_names_an_error(model):
    """An ordinary test keeps the check that no peer reports an error."""
    folder = MODELS / model / "quic_tests"
    naming = {
        path.stem.removeprefix("quic_")
        for path in folder.rglob("*.ivy")
        if "expected_error" in path.read_text()
    }
    # Its tester breaks the standard, so it takes every error and names none.
    lowered_limits = {"client_test_0rtt_invalid"} if model == "quic" else set()
    # The attack model has this one in another folder.
    repeats = {REPEATS_AN_ID.removeprefix("quic_")} if model == "quic" else set()
    assert naming == set(EXPECTED) | lowered_limits | repeats


@pytest.mark.parametrize("model", MODEL_FOLDERS)
def test_a_test_that_cannot_work_yet_says_so(model):
    """And no other error test does."""
    noted = {test for test in EXPECTED if "NOT USABLE YET" in text_of(model, test)}
    assert noted == NOT_USABLE


@pytest.mark.parametrize("model", MODEL_FOLDERS)
@pytest.mark.parametrize("test", sorted(set(EXPECTED) - NOT_USABLE))
def test_a_usable_test_lets_the_tester_send_the_frame_that_provokes(model, test):
    """The tester makes only the frames that a file exports."""
    text = text_of(model, test)
    if f"quic_{test}" in CONDITIONS:
        shared = CONDITIONS[f"quic_{test}"][1]
        assert f"\ninclude {shared}\n" in text
        folder = MODELS / model / "quic_entities_behavior"
        text += (folder / f"{shared}.ivy").read_text()
    # The attack model's shared files call them quic_frame.
    rule = r"^before (?:quic_)?frame\.(\w+)\.handle\("
    asked = set(re.findall(rule, text, re.M))
    provoking = asked - {"connection_close", "application_close"}

    assert provoking == {PROVOKED_BY[test]} if test in PROVOKED_BY else not provoking
    for frame in provoking:
        assert re.search(rf"^export frame\.{frame}\.handle$", text, re.M)


@pytest.mark.parametrize("model", MODEL_FOLDERS)
def test_each_model_holds_the_same_rule(model):
    """Read as text: the attack model's tests do not compile."""
    files = {
        folder: (MODELS / folder / "quic_stack/quic_transport_error_code.ivy")
        for folder in MODEL_FOLDERS
    }
    assert files[model].read_text() == files["quic"].read_text()
    for side in ("client", "server"):
        name = f"quic_entities_behavior/ivy_quic_{side}_behavior.ivy"
        text = (MODELS / model / name).read_text()
        kind = "frame." if model == "quic" else "quic_frame."
        quic = braced_body(text, f"before {kind}connection_close.handle(")
        assert quic.count("if expected_error(f.err_code) {") == 1
        application = braced_body(text, f"before {kind}application_close.handle(")
        assert "expected_error" not in application and "is_no" not in application


@pytest.mark.parametrize("data", ["data", "no data"])
def test_a_server_may_close_for_a_connection_id_that_comes_again(
    close, monkeypatch, data
):
    """With PROTOCOL_VIOLATION or the other general error [rfc9000:19.15].

    The first of the tester's frames makes two IDs with the one of the handshake, and
    only the second one repeats an ID. A close before that fails, and so does any other
    error. The close can come before any data.
    """
    monkeypatch.setenv("ANNOUNCED_LIMIT", "7")
    if data == "no data":
        monkeypatch.setenv("NO_DATA", "1")
    for ids, repeated in ((1, False), (2, False), (3, True), (7, True)):
        monkeypatch.setenv("GIVEN_IDS", str(ids))
        for code in ERRORS:
            passes = repeated and code in GENERAL
            said = "ends and passes" if passes else "and fails"
            assert close(REPEATS_AN_ID, f"quic={code}") == said, (ids, hex(code))


def test_a_server_may_also_go_on_when_a_connection_id_comes_again(close, monkeypatch):
    """The standard says MAY. The server then has to send data, as in any test."""
    for closes in ([], ["quic=0"], ["app=0"], [f"app={PROTOCOL_VIOLATION}"]):
        assert close(REPEATS_AN_ID, *closes) == "goes on and passes"
    monkeypatch.setenv("NO_DATA", "1")
    assert close(REPEATS_AN_ID) == "goes on and fails"
    assert close(REPEATS_AN_ID, "quic=0") == "and fails"
    assert close(REPEATS_AN_ID, f"app={PROTOCOL_VIOLATION}") == "and fails"


@pytest.mark.parametrize("limit", [None, 2, 7])
def test_too_many_connection_ids_are_an_error_only_past_the_servers_limit(
    close, monkeypatch, limit
):
    """The limit is two when the server announced none [rfc9000:18.2]."""
    monkeypatch.delenv("ANNOUNCED_LIMIT", raising=False)
    if limit is not None:
        monkeypatch.setenv("ANNOUNCED_LIMIT", str(limit))
    allowed = limit or 2
    for ids in (1, allowed):
        monkeypatch.setenv("GIVEN_IDS", str(ids))
        assert close(REPEATS_AN_ID, f"quic={CONNECTION_ID_LIMIT_ERROR}") == "and fails"
    for ids in (allowed + 1, allowed + 30):
        monkeypatch.setenv("GIVEN_IDS", str(ids))
        for code in ERRORS:
            passes = code in GENERAL | {CONNECTION_ID_LIMIT_ERROR}
            said = "ends and passes" if passes else "and fails"
            assert close(REPEATS_AN_ID, f"quic={code}") == said, hex(code)
        assert close(REPEATS_AN_ID, f"app={CONNECTION_ID_LIMIT_ERROR}") == (
            "goes on and passes"
        )


@pytest.mark.parametrize("path", COPIES, ids=lambda path: Path(path).stem)
def test_each_test_that_repeats_a_connection_id_accepts_the_close(path):
    """The two of the attack model are only read: its tests do not compile."""
    anchor = "after expected_error(ec:error_code) returns (ok:bool) "
    compiled, text = ((MODELS / name).read_text() for name in (COPIES[0], path))
    assert text.count("after expected_error(") == 1
    assert braced_body(text, anchor) == braced_body(compiled, anchor)
    final = braced_body(text, "export action _finalize = ")
    checks = re.findall(r"^\s*require (.*?);?\s*$", final, re.M)
    assert checks == ["conn_total_data(the_cid) > 0 | ~is_no_error"]


def test_both_models_count_the_connection_ids_of_the_tester():
    """From 1, the ID of the handshake, and by one for each new frame.

    The attack model has its own handler for these frames, and it counts there.
    """
    for model in ("quic", "apt/apt_protocols/quic"):
        text = (MODELS / model / "quic_stack/quic_packet.ivy").read_text()
        assert re.findall(r"^\s*num_conn\(C\) := (.*);", text, re.M) == ["1"]
    of_the_attacks = "apt/apt_lifecycle/quic_apt_lifecycle/malicious_quic_frame.ivy"
    for path, handler in (
        ("quic/quic_stack/quic_frame.ivy", "action handle("),
        (of_the_attacks, "action handle_maliciously("),
    ):
        text = (MODELS / path).read_text()
        kind = "quic_frame" if path == of_the_attacks else "frame"
        start = text.index(f"{handler}f:{kind}.new_connection_id,")
        body = text[start : text.index("call enqueue_frame(", start)]
        # A client's early frame may go to an ID that it chose for the tester itself.
        to = "dcid" if path == of_the_attacks else "receiver"
        counts = re.findall(rf"^\s*num_conn\({to}\) := (.*);", body, re.M)
        assert counts == [f"num_conn({to}) + 1"]
        if path != of_the_attacks:
            early = "the_cid if e = quic_packet_type.zero_rtt else dcid"
            assert re.findall(r"^\s*var receiver := (.*);", body, re.M) == [early]
            # Counted when the frame is made for the first time, not when it comes again
            first = r"if +count_newcid_frame\(.*\) = (\w+) \{\n(?:\s*(?:#|var ).*\n)*"
            assert re.findall(first + r"\s*num_conn\(receiver\) := ", body) == ["1"]
