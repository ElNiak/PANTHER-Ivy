"""How the early-data test with lowered limits judges a client.

In ``quic_client_test_0rtt_invalid`` the tester is a server that accepts early data and
then gives lower limits than the client remembers. That breaks the standard, and it is
the tester that does so: "If 0-RTT data is accepted by the server, the server MUST NOT
reduce any limits or alter any values that might be violated by the client with its
0-RTT data." [rfc9000:7.4.1] The client is held to the limits that it remembers. The
run passes when early data arrived and the client then closed with one of three errors.
Any other end is inconclusive, since the standard names no reaction.

This test and the ordinary one, ``quic_client_test_0rtt``, are emitted to C++, as the
tester's compile step assembles them. Their limits, their handling of a close and the
final check run in a small harness. How early data is held to the limits, and when the
test ends, is tested in the files on these two rules.

What a run against a live client does is not tested here.
"""

import re
import subprocess
from pathlib import Path

import pytest

from .._shared import determine_verdict
from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

QUIC_MODEL = Path(__file__).resolve().parents[1] / "protocol-testing" / "quic"
LOWERED, ORDINARY = "quic_client_test_0rtt_invalid", "quic_client_test_0rtt"
LIMITS = [
    "initial_max_data",
    "initial_max_stream_data_bidi_local",
    "initial_max_stream_data_bidi_remote",
    "initial_max_stream_data_uni",
    "initial_max_stream_id_bidi",
    "initial_max_stream_id_uni",
    "active_connection_id_limit",
]
INTERNAL_ERROR, TRANSPORT_PARAMETER_ERROR, PROTOCOL_VIOLATION = 0x1, 0x8, 0xA

NO_EARLY = "no early request arrived that the tester could read"
STAYS = "the client did not close the connection although its limits were lowered"
CLEAN = "the client closed the connection without an error"
OTHER = "the client closed the connection with an error that says nothing of the limits"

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
enum role {{ role__client, role__server }};
enum stream_kind {{ unidir, bidir }};
{enums}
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
bool _generating, zero_rtt_allowed, connection_closed;
bool early_data_arrived, client_closed, closed_with_error, cause_said, ended;
bool closed_as_expected, is_no_error = true;
always<bool> connected = {{true}}, established_1rtt_keys = {{true}},
    established_handshake_keys = {{true}}, conn_closed = {{false}};
struct {{
    int operator[](int id) {{ return id == the_cid ? peer : the_cid; }}
}} connected_to;
always<int> num_queued_frames = {{0}};
always<quic_packet_type> queued_level = {{quic_packet_type__one_rtt}};
struct {{ unsigned addr; }} client__ep = {{1}};
unsigned long long {remembered};
std::ostream &__ivy_out = std::cout;

struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
void ivy_assert(bool holds, const char *) {{ if (!holds) throw failed(); }}
void ivy_assume(bool holds, const char *text) {{ ivy_assert(holds, text); }}
unsigned long long stream_data__end(int) {{ return 0; }}
stream_kind get_stream_kind(unsigned id) {{ return id & 2 ? unidir : bidir; }}
role get_stream_role(unsigned id) {{ return id & 1 ? role__server : role__client; }}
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
void set_limits() {{
{init}
}}
// Whether the test's own rule lets the number of a stream through, of a packet to dcid
bool number_allowed(int dcid, unsigned id) {{
    bool ok = false;
    {{ {number_rule}
}}
}}
using namespace {test};
// What happened, in a row: early (data arrived), or a close: quic=<code>, app=<code>,
// or quic's own in another packet, initial=<code> or handshake=<code>.
// Then the test ends. Or: limits (what is remembered and announced), stream=<id>.
int main(int argc, char **argv) {{
    set_limits();
    try {{
        for (int i = 1; i < argc; i++) {{
            std::string what = argv[i];
            unsigned value = std::atoi(what.c_str() + what.find('=') + 1);
            if (what == "limits") {{
                {limits}
                return 0;
            }}
            if (what[0] == 's') {{
                std::cout << number_allowed(the_cid, value)
                          << number_allowed(peer, value);
                return 0;
            }}
            if (what == "early") early_data_arrived = true;
            else if (what[0] == 'a')
                close<frame__application_close>(value, quic_packet_type__one_rtt);
            else close<frame__connection_close>(
                value, what[0] == 'i'   ? quic_packet_type__initial
                       : what[0] == 'h' ? quic_packet_type__handshake
                                        : quic_packet_type__one_rtt);
        }}
        _finalize();
        std::cout << "test_completed" << std::endl;
    }} catch (failed) {{
        std::cout << "assumption_failed" << std::endl;
    }}
    return 0;
}}
"""


def harness(test, text, header):
    """Fill the harness with the generated C++ of one test."""
    parts = []
    for kind, name, given in (
        ("bool", "error_fits", "unsigned ec, unsigned expected"),
        ("bool", "expected_error", "unsigned ec"),
        ("void", "end_test_at_expected_close", ""),
        ("bool", "replaces_application_close", "unsigned ec, quic_packet_type e"),
        ("void", "handle_transport_error", "unsigned ec"),
        ("unsigned long long", "announced_data_limit", "unsigned remembered"),
        ("unsigned", "announced_stream_limit", "unsigned remembered"),
        ("unsigned long long", "announced_cid_limit", "unsigned remembered"),
        ("void", "say_missing", "missing what"),
        ("void", "say_reaction", "reaction what"),
        ("void", "_finalize", ""),
    ):
        # The generated code can hold a function in its exported form, in its plain
        # one, or in both. The ordinary test has no use for some of them.
        for form in (name, f"ext__{name}"):
            anchor = f"{kind} {test}::{form}("
            if anchor in text:
                body = braced_body(text, anchor)
                parts.append(f"{kind} {form}({given}) {{{body}}}")
    flags = set(re.findall(r"\b(is_\w+) = ", "\n".join(parts))) - {"is_no_error"}
    parts = [f"bool {flag};" for flag in sorted(flags)] + parts
    if test == ORDINARY:
        parts.insert(0, "void ext__say_what_was_missing() {}")
        parts.insert(0, "void say_what_was_missing() {}")
    init = braced_body(text, f"void {test}::__init(")
    numbers = braced_body(text, f"bool {test}::stream_id_allowed(")
    own_rule = "if(((dcid == the_cid) && "
    announced = {name: "data" for name in LIMITS}
    announced.update({name: "stream" for name in LIMITS if "stream_id" in name})
    announced["active_connection_id_limit"] = "cid"
    form = "" if f" {test}::announced_cid_limit(" in text else "ext__"
    handled = {}
    for kind in ("connection_close", "application_close"):
        exported = f"void {test}::ext__frame__{kind}__handle("
        plain = f"void {test}::frame__{kind}__handle("
        handled[kind] = braced_body(text, exported if exported in text else plain)
    return HARNESS.format(
        test=test,
        enums="\n".join(re.findall(r"^ *enum (?:missing|reaction)\{.*$", header, re.M)),
        remembered=", ".join(f"{name}_server_0rtt" for name in LIMITS),
        actions="\n".join(parts),
        init="\n".join(re.findall(r"^ *\w+_server_0rtt = .*;$", init, re.M)),
        number_rule=(
            numbers[numbers.index(own_rule) :]
            if own_rule in numbers
            else "} return ok;"
        ),
        limits="\n".join(
            f'std::cout << {name}_server_0rtt << " " '
            f'<< {form}announced_{kind}_limit({name}_server_0rtt) << "\\n";'
            for name, kind in announced.items()
        ),
        **handled,
    )


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    """Return a function that plays events in one of the two tests, for its output."""
    work = tmp_path_factory.mktemp("lowered_limits")
    emitted = emit_quic_tests(work, LOWERED, ORDINARY)
    folders = {}
    for test, text in emitted.items():
        folders[test] = tmp_path_factory.mktemp("lowered_limits")
        source = harness(test, text, (work / f"{test}.h").read_text())
        compile_and_run(source, folders[test], flags=("-std=c++11",))

    def run(*events, test=LOWERED):
        ran = subprocess.run(
            [str(folders[test] / "harness"), *events],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert ran.returncode == 0, ran.stderr
        return ran.stdout

    return run


@pytest.mark.parametrize(
    "code", [TRANSPORT_PARAMETER_ERROR, PROTOCOL_VIOLATION, INTERNAL_ERROR]
)
def test_early_data_and_then_one_of_three_errors_is_a_pass(play, code):
    """A general error may stand for the specific one [rfc9000:11]."""
    result = determine_verdict(play("early", f"quic={code}"), "")
    assert result["verdict"] == "NO_VIOLATION_FOUND"


OTHER_ERRORS = sorted({*range(0x2, 0x11), 0x10A, 0x128} - {0x8, 0xA})


@pytest.mark.parametrize(
    "events, cause",
    [
        (["early"], STAYS),
        (["early", "quic=0"], CLEAN),
        *((["early", f"quic={code}"], OTHER) for code in OTHER_ERRORS),
        *((["early", f"app={code}"], CLEAN) for code in (0, 1, 8, 10, 268)),
        # An application's close, as it goes out in these packets [rfc9000:10.2.3]
        (["early", "initial=12"], CLEAN),
        (["early", "handshake=12"], CLEAN),
        (["early", "handshake=12", "app=268"], CLEAN),
        (["early", "handshake=7"], OTHER),
        ([], NO_EARLY),
        *(([f"quic={code}"], NO_EARLY) for code in (0, 1, 7, 8, 10)),
    ],
    ids=lambda value: "-".join(value) or "nothing" if isinstance(value, list) else "",
)
def test_every_other_end_shows_nothing_and_says_why(play, events, cause):
    """None is a violation: the standard does not say how a client must react."""
    said = play(*events)

    result = determine_verdict(said, "")
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["details"] == [cause]
    assert said.count("test_inconclusive") == 1


@pytest.mark.parametrize("later", ["quic=7", "quic=0", "app=0", "handshake=12"])
def test_a_close_that_is_sent_again_gets_no_second_cause(play, later):
    """The cause of the first one stands, and it is said once."""
    said = play("early", "quic=7", later)

    assert determine_verdict(said, "")["details"] == [OTHER]
    assert said.count("test_inconclusive") == 1


@pytest.mark.parametrize("later", ["quic=8", "quic=0", "app=0", "handshake=12"])
def test_a_close_that_is_sent_again_takes_no_pass_away(play, later):
    """A client may close at two levels at once [rfc9000:10.2.3]."""
    result = determine_verdict(play("early", "quic=8", later), "")
    assert result["verdict"] == "NO_VIOLATION_FOUND"


@pytest.mark.parametrize(
    "test, lowered", [(LOWERED, True), (ORDINARY, False)], ids=["lowered", "ordinary"]
)
def test_only_what_this_test_announces_is_lowered(play, test, lowered):
    """Both tests judge by the same limits. The ticket comes from the ordinary one."""
    numbers = {name: 200 for name in LIMITS if "stream_id" in name}
    numbers["active_connection_id_limit"] = 200
    given = [line.split() for line in play("limits", test=test).splitlines()]
    assert len(given) == len(LIMITS)
    for name, (remembered, announced) in zip(LIMITS, given):
        kept = numbers.get(name, 5000)
        assert int(remembered) == kept, name
        assert int(announced) == ({5000: 4000, 200: 100}[kept] if lowered else kept)


def test_each_limit_is_announced_through_the_action_that_a_test_can_change():
    """A limit given as it is remembered would not be lowered."""
    text = (QUIC_MODEL / "quic_config/ivy_quic_server_0rtt_tp.ivy").read_text()
    for name in LIMITS:
        kind = "stream" if "stream_id" in name else "data"
        kind = "cid" if name == "active_connection_id_limit" else kind
        line = f" := announced_{kind}_limit({name}_server_0rtt);"
        assert text.count(line) == text.count(f"{name}_server_0rtt") == 1


@pytest.mark.parametrize("last", [4 * 199, 4 * 199 + 2], ids=["both-ways", "one-way"])
def test_no_stream_below_the_remembered_number_is_blamed(play, last):
    """Early data that got lost may have opened a stream above the lowered limit.

    The rule for the tester's own packets, which go to the client, stays as it is.
    """
    assert play(f"stream={last}") == "10"
    assert play(f"stream={last + 4}") == "00"


def test_the_tester_as_a_server_opens_no_stream_of_the_client(play):
    """A stream of the server's own gets no leave from this rule."""
    assert play("stream=1") == play("stream=3") == "00"
