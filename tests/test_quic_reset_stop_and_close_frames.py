"""What the tester asks of RESET_STREAM, STOP_SENDING and the two kinds of a close.

The code that three of these frames carry belongs to the application: "Application
protocol error codes are used for the RESET_STREAM frame (Section 19.4), the
STOP_SENDING frame (Section 19.5), and the CONNECTION_CLOSE frame with a type of 0x1d
(Section 19.19)." [rfc9000:20.2] So it is never read as one of QUIC's own errors,
even when the number is the same. An application's close may not go out in an Initial or
Handshake packet. QUIC's own frame replaces it there and should carry the code
APPLICATION_ERROR [rfc9000:10.2.3]. With that code it is read in the same way.

A client may send all four in a 0-RTT packet [rfc9000:12.4]. A reset or a stop there
is held to the limits that the client remembers. A client may also stop the answer to
its own request before any of it came [rfc9000:3.2].

The whole test ``quic_client_test_0rtt`` is emitted to C++, as the tester's compile
step assembles it. The actions of the four frames run in a small harness with the
action of the remembered limits. It is built once and takes the frames as arguments.
The text of the attack model's copies is read, since no test of theirs compiles.

What a run against a live client does is not tested here.
"""

import re
import subprocess
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

TEST = "quic_client_test_0rtt"
MODELS = Path(__file__).resolve().parents[1] / "protocol-testing"
FRAME_FILES = [
    "quic/quic_stack/quic_frame.ivy",
    "apt/apt_protocols/quic/quic_stack/quic_frame.ivy",
    "apt/apt_lifecycle/quic_apt_lifecycle/malicious_quic_frame.ivy",
]
# The IDs of the world of the harness. The tester is the server.
SERVER, CLIENT, FIRST_ID, OTHER = 1, 2, 3, 4
# The limits that the client remembers, and the streams that the tester allows now.
STREAMS, UNI_STREAMS, STREAM_DATA, UNI_DATA, ALL_DATA = 10, 5, 100, 80, 150
CURRENT = 50
APPLICATION_ERROR = 12

WORLD = """\
#include <cstdio>
#include <iostream>
#include <map>
#include <string>
#include <utility>
namespace {test} {{
typedef int cid;
typedef std::pair<int, unsigned> __tup__cid__unsigned;
struct frame__rst_stream {{ unsigned id, err_code; unsigned long long final_offset; }};
struct frame__stop_sending {{ unsigned id, err_code; }};
struct frame__application_close {{
    unsigned err_code; unsigned long long reason_phrase_length; int reason_phrase;
}};
struct frame__connection_close {{
    unsigned err_code; unsigned long long reason_phrase_length; int reason_phrase;
}};
struct frame {{
    template <class T> struct twrap {{ twrap(const T &) {{}} }};
    template <class T> frame(int, twrap<T> *) {{}}
}};
enum quic_packet_type {{ quic_packet_type__initial, quic_packet_type__handshake,
                        quic_packet_type__one_rtt, quic_packet_type__zero_rtt }};
enum role {{ role__client, role__server }};
enum stream_kind {{ unidir, bidir }};
struct refused {{}};

bool _generating, zero_rtt_allowed, connection_closed, is_no_error = true;
const int the_cid = {server};
std::map<int, bool> connected, conn_closed, is_client, established_1rtt_keys,
    established_handshake_keys;
std::map<int, int> connected_to, num_queued_frames;
std::map<int, quic_packet_type> queued_level;
std::map<int, unsigned long long> conn_total_data;
std::map<__tup__cid__unsigned, unsigned long long> stream_length;
std::map<__tup__cid__unsigned, bool> stream_reset, stream_seen, stream_finished;
const unsigned initial_max_stream_id_uni_server_0rtt = {uni_streams},
    initial_max_stream_id_bidi_server_0rtt = {streams};
const unsigned long long initial_max_stream_data_uni_server_0rtt = {uni_data},
    initial_max_stream_data_bidi_remote_server_0rtt = {stream_data},
    initial_max_data_server_0rtt = {all_data};
struct {{ unsigned addr; }} client__ep = {{1}};
std::string queue, errors;

struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
void ivy_assert(bool holds, const char *place) {{
    if (holds) return;
    std::cerr << place << std::endl;
    throw refused();
}}
void ivy_assume(bool holds, const char *place) {{ ivy_assert(holds, place); }}
unsigned long long stream_data__end(int) {{ return 0; }}
stream_kind get_stream_kind(unsigned id) {{ return id & 2 ? unidir : bidir; }}
role get_stream_role(unsigned id) {{ return id & 1 ? role__server : role__client; }}
// The limits of the new connection. They are known by the server's own ID only.
bool stop_sending_in_bad_state(unsigned) {{ return false; }}
bool stream_id_allowed(int dcid, unsigned id, quic_packet_type) {{
    return dcid == the_cid && id / 4 < {current};
}}
void enqueue_frame(int, frame, quic_packet_type, bool, unsigned) {{
    queue = "ordinary";
}}
void enqueue_frame_rtt(int, frame, quic_packet_type, bool) {{ queue = "early"; }}
void handle_transport_error(unsigned code) {{ errors += "+" + std::to_string(code); }}
void handle_h3_error(unsigned) {{}}
bool replaces_application_close(unsigned ec, quic_packet_type e) {{{replaces}}}
bool early_stream_allowed(int scid, int dcid, unsigned id,
                          unsigned long long end) {{{limits}}}
// What ivy_quic_server_ends_when_answered keeps has no say here.
bool client_closed, closed_with_error;
std::map<unsigned, bool> request_cancelled;
void note_request(unsigned) {{}}
void _finalize() {{}}
// This test expects no error.
bool expected_error(unsigned) {{ return false; }}
void end_test_at_expected_close() {{}}
void handle(const frame__rst_stream &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{rst_stream}}}
void handle(const frame__stop_sending &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{stop_sending}}}
void handle(const frame__application_close &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{application_close}}}
void handle(const frame__connection_close &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{connection_close}}}

// One frame in a packet of its own, as the packet's action hands it on.
template <class T> void event(bool own, int scid, quic_packet_type e, int dcid, T f) {{
    _generating = own;
    queue = errors = "";
    try {{
        handle(f, scid, dcid, e, 0);
    }} catch (refused) {{
        queue = "refused";
    }}
    std::cout << queue << errors << std::endl;
}}
}}
using namespace {test};
// An argument is <a part of the world>=<ID>,<stream>,<value> or <kind of frame>=<1: the
// tester's own>,<from>,<level>,<to>,<stream>,<code>,<final size>. state=<ID>,<stream>
// prints whether the ID has closed, the connection is closed, the ID knows the stream.
int main(int argc, char **argv) {{
    connected[the_cid] = connected[{client}] = is_client[{client}] = true;
    established_1rtt_keys[the_cid] = established_1rtt_keys[{client}] = true;
    established_handshake_keys[{client}] = true;
    connected_to[the_cid] = {client};
    connected_to[{client}] = the_cid;
    zero_rtt_allowed = true;
    for (int i = 1; i < argc; i++) {{
        std::string what = argv[i];
        what = what.substr(0, what.find('='));
        unsigned n[7] = {{0, 0, 0, 0, 0, 0, 0}};
        std::sscanf(argv[i] + what.size(), "=%u,%u,%u,%u,%u,%u,%u", n, n + 1, n + 2,
                    n + 3, n + 4, n + 5, n + 6);
        __tup__cid__unsigned stream(n[0], n[1]);
        quic_packet_type level = (quic_packet_type)n[2];
        if (what == "allowed") zero_rtt_allowed = n[2];
        else if (what == "connected") connected[n[0]] = n[2];
        else if (what == "connected_to") connected_to[n[0]] = n[2];
        else if (what == "keys") established_1rtt_keys[n[0]] = n[2];
        else if (what == "waits")
            num_queued_frames[n[0]] = 1, queued_level[n[0]] = level;
        else if (what == "seen") stream_seen[stream] = n[2];
        else if (what == "came") stream_length[stream] = conn_total_data[n[0]] = n[2];
        else if (what == "reset")
            event(n[0], n[1], level, n[3], frame__rst_stream{{n[4], n[5], n[6]}});
        else if (what == "stop")
            event(n[0], n[1], level, n[3], frame__stop_sending{{n[4], n[5]}});
        else if (what == "app")
            event(n[0], n[1], level, n[3], frame__application_close{{n[5], 0, 0}});
        else if (what == "close")
            event(n[0], n[1], level, n[3], frame__connection_close{{n[5], 0, 0}});
        else if (what == "state")
            std::cout << conn_closed[n[0]] << connection_closed << stream_seen[stream]
                      << std::endl;
        else return 2;
    }}
    return 0;
}}
"""


# The order of quic_packet_type in the harness
LEVELS = {"initial": 0, "handshake": 1, "one_rtt": 2, "zero_rtt": 3}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    """Build the harness once; return a function that runs frames in a row.

    It tells what becomes of each: a frame ends in the "early" or in the "ordinary"
    queue, or it is "refused". A code that is read as one of QUIC's errors follows, as
    in "ordinary+1". With ``why``, it gives the places of the failed checks instead.
    """
    work = tmp_path_factory.mktemp("reset_stop_close")
    emitted = emit_quic_tests(work, TEST)[TEST]
    kinds = ["rst_stream", "stop_sending", "application_close", "connection_close"]
    bodies = {}
    for kind in kinds:
        exported = f"void {TEST}::ext__frame__{kind}__handle("
        plain = f"void {TEST}::frame__{kind}__handle("
        bodies[kind] = braced_body(emitted, exported if exported in emitted else plain)
    source = WORLD.format(
        test=TEST,
        server=SERVER,
        client=CLIENT,
        streams=STREAMS,
        uni_streams=UNI_STREAMS,
        stream_data=STREAM_DATA,
        uni_data=UNI_DATA,
        all_data=ALL_DATA,
        current=CURRENT,
        limits=braced_body(emitted, f"bool {TEST}::early_stream_allowed("),
        replaces=braced_body(emitted, f"bool {TEST}::replaces_application_close("),
        **bodies,
    )
    compile_and_run(source, work, flags=("-std=c++11",))

    def run(*frames, world=(), why=False):
        ran = subprocess.run(
            [str(work / "harness"), *world, *frames],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return ran.stderr.splitlines() if why else ran.stdout.split()

    return run


def reset(stream, size=0, code=268):
    """Give a RESET_STREAM frame with a final size."""
    return "reset", stream, code, size


def stop(stream, code=268):
    """Give a STOP_SENDING frame."""
    return "stop", stream, code, 0


def app_close(code=268):
    """Give a CONNECTION_CLOSE frame of type 0x1d."""
    return "app", 0, code, 0


def quic_close(code):
    """Give a CONNECTION_CLOSE of QUIC's own type, 0x1c."""
    return ("close", 0, code, 0)


def early(frame, to=FIRST_ID, own=False, by=CLIENT):
    """Put a frame into a 0-RTT packet, of the client by default."""
    kind, *fields = frame
    packet = [int(own), SERVER if own else by, LEVELS["zero_rtt"], to]
    return f"{kind}=" + ",".join(map(str, packet + fields))


def later(frame, level="one_rtt"):
    """Put a frame of the client into a 1-RTT packet, or into another one."""
    kind, *fields = frame
    return f"{kind}=" + ",".join(map(str, [0, CLIENT, LEVELS[level], SERVER] + fields))


def bidi(number):
    """Give the ID of the client's bidirectional stream with this number."""
    return 4 * number


def uni(number):
    """Give the ID of the client's unidirectional stream with this number."""
    return 4 * number + 2


EACH = [reset(bidi(0)), stop(bidi(0)), app_close()]
IDS = ["reset", "stop", "application-close"]


@pytest.mark.parametrize("frame", EACH, ids=IDS)
def test_a_client_may_send_each_in_an_early_packet(play, frame):
    """To its first ID or to the server's, before the connection is open."""
    closed = [f"connected={SERVER},0,0", f"connected={CLIENT},0,0"]
    waits = [f"waits={CLIENT},0,{LEVELS['handshake']}"]
    for to in (FIRST_ID, SERVER):
        for world in ([], closed, waits):
            assert play(early(frame, to=to), world=world) == ["early"]


@pytest.mark.parametrize("frame", EACH, ids=IDS)
def test_only_a_client_under_test_and_only_in_an_early_data_test(play, frame):
    """The tester makes none itself, so its own packets stay as they were.

    The rule for the packet's level refuses it there, as in every other test.
    """
    lines = (MODELS / FRAME_FILES[0]).read_text().splitlines()
    sent = {
        early(frame, to=SERVER): ["allowed=0,0,0"],
        early(frame, to=CLIENT, own=True): [],
    }
    for packet, world in sent.items():
        [place] = play(packet, world=world, why=True)
        name, _, line = place.partition(": line ")
        assert name == "quic_frame.ivy"
        assert "require e = quic_packet_type.one_rtt" in lines[int(line) - 1]


@pytest.mark.parametrize("frame", EACH, ids=IDS)
def test_outside_an_early_packet_the_connection_must_be_open(play, frame):
    """And the packet is a 1-RTT packet."""
    assert play(later(frame)) == ["ordinary"]
    assert play(later(frame), world=["allowed=0,0,0"]) == ["ordinary"]
    for level in ("initial", "handshake"):
        assert play(later(frame, level)) == ["refused"]
    for world in (
        f"connected={SERVER},0,0",
        f"connected_to={SERVER},0,{OTHER}",
        f"connected_to={CLIENT},0,{OTHER}",
        f"keys={CLIENT},0,0",
        f"waits={CLIENT},0,{LEVELS['handshake']}",
    ):
        assert play(later(frame), world=[world]) == ["refused"]


@pytest.mark.parametrize(
    "within, beyond",
    [
        (reset(bidi(STREAMS - 1)), reset(bidi(STREAMS))),
        (reset(uni(UNI_STREAMS - 1)), reset(uni(UNI_STREAMS))),
        (reset(bidi(0), STREAM_DATA), reset(bidi(0), STREAM_DATA + 1)),
        (reset(uni(0), UNI_DATA), reset(uni(0), UNI_DATA + 1)),
        (stop(bidi(STREAMS - 1)), stop(bidi(STREAMS))),
    ],
    ids=["reset", "one-way-reset", "final-size", "one-way-final-size", "stop"],
)
def test_an_early_frame_keeps_the_remembered_limits(play, within, beyond):
    """The new connection's higher limits do not count for it [rfc9000:7.4.1]."""
    assert play(early(within)) == ["early"]
    assert play(early(beyond)) == ["refused"]


@pytest.mark.parametrize("more, last", [(0, "early"), (1, "refused")])
def test_the_final_sizes_count_toward_the_data_of_all_streams(play, more, last):
    """Only the part that did not come in a STREAM frame is new [rfc9000:4.5]."""
    came = [f"came={FIRST_ID},0,40"]
    first, again = early(reset(bidi(0), 90)), early(reset(bidi(0), 90))
    rest = early(reset(bidi(1), ALL_DATA - 90 + more))
    assert play(first, again, rest, world=came) == ["early", "early", last]


def test_an_early_reset_keeps_the_rules_of_a_final_size(play):
    """It is not below what came, and it does not change [rfc9000:4.5]."""
    came = [f"came={FIRST_ID},0,40"]
    assert play(early(reset(bidi(0), 39)), world=came) == ["refused"]
    assert play(early(reset(bidi(0), 50)), early(reset(bidi(0), 51))) == [
        "early",
        "refused",
    ]


@pytest.mark.parametrize("frame", [reset, stop], ids=IDS[:2])
def test_no_early_frame_concerns_a_stream_of_the_server(play, frame):
    """The client has heard of none yet, and a server sends no early packet."""
    assert play(early(frame(1))) == ["refused"]
    assert play(early(frame(bidi(0)), to=CLIENT, by=SERVER)) == ["refused"]


def test_an_early_close_is_the_clients_last_word(play):
    """It closes the connection, and no RESET_STREAM of the client may follow."""
    state = f"state={CLIENT},0"
    assert play(state, early(app_close()), state) == ["000", "early", "110"]
    assert play(early(app_close()), early(reset(bidi(0)))) == ["early", "refused"]


def test_an_early_stop_makes_the_stream_known(play):
    """It leaves the connection open, and says nothing of other streams."""
    known, other = f"state={CLIENT},{bidi(1)}", f"state={CLIENT},{bidi(2)}"
    assert play(early(stop(bidi(1))), known, other) == ["early", "001", "000"]


@pytest.mark.parametrize("when", [early, later], ids=["early", "later"])
def test_a_client_cannot_stop_its_own_one_way_stream(play, when):
    """The stream is receive-only for the tester [rfc9000:19.5]."""
    assert play(when(stop(uni(0)))) == ["refused"]


def test_a_client_may_stop_a_request_that_is_not_answered_yet(play):
    """Its stream number still has a limit."""
    assert play(later(stop(bidi(CURRENT - 1)))) == ["ordinary"]
    assert play(later(stop(bidi(CURRENT)))) == ["refused"]


@pytest.mark.parametrize("stream", [1, 3], ids=["two-way", "one-way"])
def test_a_client_may_stop_a_stream_of_the_server_once_it_is_open(play, stream):
    """Before that it is an error of type STREAM_STATE_ERROR [rfc9000:19.5]."""
    opened = [f"seen={SERVER},{stream},1"]
    assert play(later(stop(stream))) == ["refused"]
    assert play(later(stop(stream)), world=opened) == ["ordinary"]


@pytest.mark.parametrize("code", [0, 1, 8, 12, 16, 268])
def test_only_quics_own_close_carries_an_error_of_quic(play, code):
    """The other three have an application's code, whatever its number is."""
    frames = [reset(bidi(0), code=code), stop(bidi(0), code), app_close(code)]
    for frame in frames:
        assert play(early(frame)) == ["early"]
        assert play(later(frame)) == ["ordinary"]
    assert play(later(quic_close(code))) == [f"ordinary+{code}"]


@pytest.mark.parametrize("level", ["initial", "handshake"])
@pytest.mark.parametrize("code", [0, 1, 11, 12, 13, 268])
def test_quics_close_can_stand_for_an_applications_close(play, level, code):
    """Only with APPLICATION_ERROR, and only where the application has no own frame."""
    error = "" if code == APPLICATION_ERROR else f"+{code}"
    assert play(later(quic_close(code), level)) == [f"ordinary{error}"]


@pytest.mark.parametrize("when, queue", [(later, "ordinary"), (early, "early")])
def test_where_an_application_has_its_own_frame_the_code_is_an_error(play, when, queue):
    """Its close has the type 0x1d there [rfc9000:19.19]."""
    closes = when(quic_close(APPLICATION_ERROR))
    assert play(closes) == [f"{queue}+{APPLICATION_ERROR}"]


@pytest.mark.parametrize("code", [0, 1, 268])
def test_a_client_may_send_quics_close_in_an_early_packet(play, code):
    """Before the connection is open too. The error that it names is still read.

    "CONNECTION_CLOSE frames signaling errors at the QUIC layer (type 0x1c) MAY appear
    in any packet number space." [rfc9000:12.5]
    """
    closed = [f"connected={SERVER},0,0", f"connected={CLIENT},0,0"]
    waits = [f"waits={CLIENT},0,{LEVELS['handshake']}"]
    state = f"state={CLIENT},0"
    for to in (FIRST_ID, SERVER):
        for world in ([], closed, waits):
            closes = early(quic_close(code), to=to)
            assert play(closes, state, world=world) == [f"early+{code}", "110"]


def test_only_a_client_under_test_sends_quics_close_early(play):
    """And only in an early-data test does it reach the queue of an early packet."""
    closes = quic_close(0)
    assert play(early(closes, to=CLIENT, own=True)) == ["refused"]
    assert play(early(closes), world=["allowed=0,0,0"]) == ["refused"]
    assert play(early(closes, to=SERVER), world=["allowed=0,0,0"]) == ["ordinary+0"]


def test_quics_close_in_a_later_packet_wants_an_open_connection(play):
    """The rules of the other packets stay as they were."""
    for world in (
        f"connected={SERVER},0,0",
        f"connected={CLIENT},0,0",
        f"connected_to={SERVER},0,{OTHER}",
        f"connected_to={CLIENT},0,{OTHER}",
        f"keys={CLIENT},0,0",
        f"waits={CLIENT},0,{LEVELS['handshake']}",
    ):
        assert play(later(quic_close(0)), world=[world]) == ["refused"]


def test_a_close_that_stands_for_an_applications_closes_the_connection(play):
    """It differs from another close in nothing but the error."""
    state = f"state={CLIENT},0"
    closes = later(quic_close(APPLICATION_ERROR), "handshake")
    assert play(state, closes, state) == ["000", "ordinary", "110"]


def test_both_models_say_alike_when_a_frame_replaces_an_applications_close():
    """Read as text: no harness runs the attack model's action."""
    action = r"^action replaces_application_close\(.*?^\}$"
    rule, copy = (
        re.findall(action, (MODELS / path).read_text(), re.M | re.S)
        for path in FRAME_FILES[:2]
    )
    assert len(rule) == 1
    assert copy == rule


@pytest.mark.parametrize("path", FRAME_FILES)
def test_each_copy_of_the_model_reads_the_codes_the_same_way(path):
    """Read as text: the attack model's tests do not compile."""
    text = (MODELS / path).read_text()
    parts = re.split(r"^    object (\w+) = \{", text, flags=re.M)
    kinds = dict(zip(parts[1::2], parts[2::2]))
    called = [
        kind
        for kind, part in zip(parts[1::2], parts[2::2])
        if re.search(r"^\s*call handle_transport_error\(f\.err_code\)", part, re.M)
    ]

    assert called == ["connection_close"]
    guarded = "if ~replaces_application_close(f.err_code,e)"
    body = braced_body(kinds["connection_close"], guarded)
    assert body.strip() == "call handle_transport_error(f.err_code);"
    stops = kinds["stop_sending"]
    assert "require stream_seen(dcid,f.id) | senders_own;" in stops
    assert "is_client(scid) <-> get_stream_role(f.id) = role.client" in stops
