"""What the tester, as the server, asks of the early data that a client sends.

A client whose early data is accepted may send as many early-data packets as the
limits that it remembers allow, and no more: "When sending frames in 0-RTT packets,
a client MUST only use remembered transport parameters; importantly, it MUST NOT use
updated values that it learns from the server's updated transport parameters or from
frames received in 1-RTT packets." [rfc9000:7.4.1] Stream data outside such a packet is
ordinary data, whether or not early data came before it.

The whole test ``quic_client_test_0rtt`` is emitted to C++, as the tester's compile
step assembles it. Three generated pieces run in small harnesses, on the events that
a test case gives: the action of a STREAM frame with the action of the remembered
limits, and the connection IDs of an early-data packet, checked and remembered.

The rule for the frames that the tester makes runs in the action of
``quic_client_test_0rtt_invalid``, another early-data test of a client.

What a run against a live client does is not tested here.
"""

import re

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

TEST = "quic_client_test_0rtt"
LOWERED = "quic_client_test_0rtt_invalid"
# The IDs of the world of the harness. The tester is the server.
SERVER, CLIENT, FIRST_ID, OTHER = 1, 2, 3, 4
# The limits that the client remembers. In the new connection the tester allows more:
# CURRENT streams.
STREAMS, UNI_STREAMS, STREAM_DATA, UNI_DATA, ALL_DATA = 10, 5, 100, 80, 150
CURRENT = 50

WORLD = """\
#include <iostream>
#include <map>
#include <string>
#include <utility>
#include <vector>
namespace {test} {{
typedef int cid;
typedef std::pair<int, unsigned> __tup__cid__unsigned;
typedef std::vector<int> stream_data;
struct frame__stream {{
    bool off, len, fin; unsigned id; unsigned long long offset, length;
    stream_data data;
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
typedef std::map<__tup__cid__unsigned, unsigned long long> by_stream;

bool _generating, zero_rtt_allowed, zero_rtt_sent, tls_handshake_finished;
bool zero_rtt_server_test;  // the tester is the client of an early-data test
const int the_cid = {server};
std::map<int, bool> connected, conn_seen, conn_closed, is_client,
    established_1rtt_keys;
std::map<int, int> connected_to, num_queued_frames;
std::map<int, quic_packet_type> queued_level;
std::map<int, unsigned long long> conn_total_data;
by_stream stream_app_data_end, stream_length;
std::map<__tup__cid__unsigned, bool> stream_app_data_finished, stream_reset,
    stream_seen, stream_finished;
std::map<__tup__cid__unsigned, stream_data> stream_app_data;
const unsigned initial_max_stream_id_uni_server_0rtt = {uni_streams},
    initial_max_stream_id_bidi_server_0rtt = {streams};
const unsigned long long initial_max_stream_data_uni_server_0rtt = {uni_data},
    initial_max_stream_data_bidi_remote_server_0rtt = {stream_data},
    initial_max_data_server_0rtt = {all_data};
struct {{ unsigned addr; }} client__ep = {{1}};
int first_zrtt_pkt;
std::string queue;

struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
void ivy_assert(bool holds, const char *) {{ if (!holds) throw refused(); }}
void ivy_assume(bool holds, const char *text) {{ ivy_assert(holds, text); }}
stream_data stream_data__segment(const stream_data &, unsigned long long,
                                 unsigned long long) {{ return stream_data(); }}
stream_kind get_stream_kind(unsigned id) {{ return id & 2 ? unidir : bidir; }}
role get_stream_role(unsigned id) {{ return id & 1 ? role__server : role__client; }}
bool opens_its_own_stream(unsigned id) {{{opens}}}
// The limits of the new connection. They are known by the server's own ID only. A
// case about a frame of the tester's own says whether its stream is open.
bool own_stream_open;
bool stream_id_allowed(int dcid, unsigned id, quic_packet_type) {{
    return dcid == the_cid ? id / 4 < {current} : own_stream_open;
}}
void enqueue_frame(int scid, frame, quic_packet_type e, bool, unsigned) {{
    queue = "ordinary";
    num_queued_frames[scid]++;
    queued_level[scid] = e;
}}
void enqueue_frame_rtt(int, frame, quic_packet_type, bool) {{ queue = "early"; }}
bool early_stream_allowed(int scid, int dcid, unsigned id,
                          unsigned long long end) {{{limits}}}
// What ivy_quic_server_ends_when_answered keeps has no say here.
bool early_data_arrived;
std::map<unsigned, bool> request_ended, answer_ended;
void note_request(unsigned) {{}}
void handle(const frame__stream &f, int scid, int dcid, quic_packet_type e,
            unsigned seq_num) {{{handler}}}

// One frame in a packet of its own, as the packet's action hands it on.
void event(bool own, int scid, quic_packet_type e, int dcid, unsigned id,
           unsigned long long offset, unsigned long long length) {{
    _generating = own;
    if (e == quic_packet_type__one_rtt)
        established_1rtt_keys[scid] = true;
    frame__stream f = {{true, true, false, id, offset, length, stream_data()}};
    stream_app_data_end[__tup__cid__unsigned(dcid, id)] = offset + length;
    queue = "";
    try {{
        handle(f, scid, dcid, e, 0);
    }} catch (refused) {{
        queue = "refused";
    }}
    num_queued_frames[scid] = 0;
    conn_seen[scid] = true;
    zero_rtt_sent |= e == quic_packet_type__zero_rtt;
    std::cout << queue << std::endl;
}}
}}
using namespace {test};
int main() {{
    // The client's Initial packet came before every frame here.
    connected[the_cid] = connected[{client}] = conn_seen[{client}] = true;
    is_client[{client}] = true;
    connected_to[the_cid] = {client};
    connected_to[{client}] = the_cid;
    zero_rtt_allowed = {allowed};
    tls_handshake_finished = {finished};
    {world}
{events}
    return 0;
}}
"""


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    """Return the C++ of both whole tests, by name."""
    work = tmp_path_factory.mktemp("client_early_data")
    return emit_quic_tests(work, TEST, LOWERED)


@pytest.fixture(scope="module")
def emitted(both):
    """Return the C++ of the whole test."""
    return both[TEST]


@pytest.fixture
def play(both, tmp_path):
    """Return a function that runs frames in a row and tells what becomes of each.

    A frame ends in the "early" or in the "ordinary" queue, or it is "refused".
    """

    def run(*events, allowed=True, finished=True, world="", test=TEST):
        handler = braced_body(both[test], f"void {test}::frame__stream__handle(")
        opens = braced_body(both[test], f"bool {test}::opens_its_own_stream(")
        limits = braced_body(both[test], f"bool {test}::early_stream_allowed(")
        source = WORLD.format(
            test=test,
            server=SERVER,
            client=CLIENT,
            streams=STREAMS,
            uni_streams=UNI_STREAMS,
            stream_data=STREAM_DATA,
            uni_data=UNI_DATA,
            all_data=ALL_DATA,
            current=CURRENT,
            handler=handler,
            opens=opens,
            limits=limits,
            allowed=str(allowed).lower(),
            finished=str(finished).lower(),
            world=world,
            events="\n".join(f"    event({event});" for event in events),
        )
        return compile_and_run(source, tmp_path, flags=("-std=c++11",)).split()

    return run


def early(stream, end=10, start=0, to=FIRST_ID, own=False, by=CLIENT):
    """Give a STREAM frame in an early-data packet, of the client by default."""
    sender = f"true, {SERVER}" if own else f"false, {by}"
    level = "quic_packet_type__zero_rtt"
    return f"{sender}, {level}, {to}, {stream}, {start}, {end - start}"


def later(stream, end=10, start=0):
    """Give a STREAM frame that the client sends after the handshake."""
    level = "quic_packet_type__one_rtt"
    return f"false, {CLIENT}, {level}, {SERVER}, {stream}, {start}, {end - start}"


def bidi(number):
    """Give the ID of the client's bidirectional stream with this number."""
    return 4 * number


def uni(number):
    """Give the ID of the client's unidirectional stream with this number."""
    return 4 * number + 2


def test_a_client_may_send_many_early_packets(play):
    """To its first ID or, once it heard from the server, to the server's."""
    events = [early(bidi(0)), early(bidi(1)), early(uni(0)), early(bidi(2), to=SERVER)]
    assert play(*events) == ["early"] * 4


@pytest.mark.parametrize("before", [0, 1], ids=["first", "second"])
@pytest.mark.parametrize("to", [FIRST_ID, SERVER], ids=["first-id", "servers-id"])
@pytest.mark.parametrize(
    "within, beyond",
    [
        (early(bidi(STREAMS - 1)), early(bidi(STREAMS))),
        (early(uni(UNI_STREAMS - 1)), early(uni(UNI_STREAMS))),
        (early(bidi(1), STREAM_DATA), early(bidi(1), STREAM_DATA + 1)),
        (early(uni(1), UNI_DATA), early(uni(1), UNI_DATA + 1)),
    ],
    ids=["streams", "unidirectional-streams", "stream-data", "unidirectional-data"],
)
def test_every_early_packet_keeps_each_remembered_limit(
    play, before, to, within, beyond
):
    """The first one too. The new connection's higher limits do not count for it."""
    events = [early(bidi(0), to=to)] * before
    for last, result in ((within, "early"), (beyond, "refused")):
        last = last.replace(f"zero_rtt, {FIRST_ID},", f"zero_rtt, {to},")
        assert play(*events, last) == ["early"] * before + [result]


@pytest.mark.parametrize("more, last", [(0, "early"), (1, "refused")])
def test_the_data_of_all_early_streams_has_one_limit(play, more, last):
    """No stream is above its own limit here."""
    rest = ALL_DATA - 90 + more
    assert play(early(bidi(0), 90), early(bidi(1), rest)) == ["early", last]


def test_early_data_that_comes_again_counts_once(play):
    """A client repeats what it takes for lost, in whole or in part."""
    events = [early(bidi(0), 90), early(bidi(0), 90), early(bidi(0), 95, start=50)]
    assert play(*events, early(bidi(1), ALL_DATA - 95)) == ["early"] * 4


@pytest.mark.parametrize("stream", [1, 3], ids=["bidirectional", "unidirectional"])
def test_no_early_packet_opens_a_stream_of_the_server(play, stream):
    """An odd stream ID is one of the server's."""
    assert play(early(stream)) == ["refused"]


def test_a_server_sends_no_early_packet(play):
    """Not even on a stream that the client opened. Its answers are 1-RTT data."""
    assert play(early(bidi(0), to=CLIENT, by=SERVER)) == ["refused"]


@pytest.mark.parametrize(
    "world",
    [
        f"conn_seen[{CLIENT}] = false;",
        f"connected[{SERVER}] = false;",
        f"connected_to[{SERVER}] = {OTHER};",
        f"num_queued_frames[{CLIENT}] = 1; "
        f"queued_level[{CLIENT}] = quic_packet_type__handshake;",
    ],
    ids=["unseen", "not-connected", "connected-to-another", "another-level-waits"],
)
def test_only_an_early_packet_comes_before_the_connection_is_open(play, world):
    """The guards of an open connection hold for all other data of the client."""
    assert play(later(bidi(0)), world=world) == ["refused"]
    for to in (FIRST_ID, SERVER):
        assert play(early(bidi(0), to=to), world=world) == ["early"]


def test_data_outside_an_early_packet_is_ordinary(play):
    """In a connection without early data, and before and after an early packet."""
    assert play(later(bidi(0)), later(bidi(1))) == ["ordinary"] * 2
    assert play(early(bidi(0)), later(bidi(1))) == ["early", "ordinary"]
    assert play(later(bidi(0)), allowed=False) == ["ordinary"]


def test_data_outside_an_early_packet_waits_for_the_handshake(play):
    """Also in an early-data test that has seen no early packet yet."""
    assert play(later(bidi(0)), finished=False) == ["refused"]
    assert play(early(bidi(0)), later(bidi(1)), finished=False) == ["early", "refused"]


def test_a_test_without_early_data_takes_none(play):
    """The remembered limits are those of an early-data test only."""
    assert play(early(bidi(0)), allowed=False) == ["refused"]


def test_data_outside_an_early_packet_has_the_new_limits(play):
    """The remembered ones end with the handshake [rfc9000:7.4.1]."""
    allowed, beyond = later(bidi(CURRENT - 1), 1000), later(bidi(CURRENT))
    assert play(allowed, beyond) == ["ordinary", "refused"]


@pytest.mark.parametrize("stream, result", [(4, "early"), (0, "refused")])
def test_the_tester_sends_one_early_request_on_its_own_stream(play, stream, result):
    """As a client the tester's one early request is on stream 4.

    This test's tester is a server and makes none, but its action has the condition.
    """
    first = early(stream, to=CLIENT, own=True)
    second = early(stream, end=20, start=10, to=CLIENT, own=True)
    as_client = "zero_rtt_server_test = true;"
    assert play(first, second, world=as_client) == [result, "refused"]


@pytest.mark.parametrize("allowed", [False, True], ids=["ordinary", "early-data"])
def test_the_tester_makes_no_early_frame_unless_it_is_the_early_client(play, allowed):
    """Such a frame waits for an early-data packet, which the tester never sends.

    Neither in an ordinary test, nor as the server in an early-data test: also not once
    the client's early data came. A frame of the client under test is judged as before.
    """
    own = early(4, to=CLIENT, own=True)
    ordinary = own.replace("zero_rtt", "one_rtt")
    clients = early(bidi(0), to=SERVER)
    case = {
        "allowed": allowed,
        "world": f"conn_seen[{SERVER}] = own_stream_open = true;",
        "test": LOWERED,
    }
    assert play(own, **case) == ["refused"]
    assert play(ordinary, **case) == ["ordinary"]
    assert play(clients, own, **case) == ["early", "refused"]


IDS = """\
#include <iostream>
#include <map>
enum {{ quic_packet_type__zero_rtt }};
static bool failed;
static void ivy_assert(bool holds, const char *) {{ failed |= !holds; }}
static void ivy_assume(bool holds, const char *) {{ failed |= !holds; }}
int main() {{
    const bool _generating = {own};
    const int initial_scid = {initial_from}, initial_dcid = {initial_to};
    std::map<int, bool> connected, conn_seen, is_client;
    std::map<int, int> connected_to, nonce_cid;
    connected[{server}] = connected[{client}] = true;
    conn_seen[{client}] = is_client[{client}] = true;
    connected_to[{server}] = {client};
    connected_to[{client}] = {server};
    nonce_cid[{client}] = {first_id};
    struct {{ int ptype; }} pkt = {{quic_packet_type__zero_rtt}};
    int loc__scid = {source}, loc__dcid = {to};
    {remember}
    {check}
    std::cout << failed << " " << nonce_cid[{client}] << std::endl;
    return 0;
}}
"""


@pytest.fixture
def ids_of(emitted, tmp_path):
    """Return a function that hands an early-data packet with these IDs over.

    It tells whether a check fails, and the ID that then counts as the one that the
    client chose for its first packet.
    """
    inferred = braced_body(emitted, f"void {TEST}::infer_tls_events_0rtt(")
    remember = _statement(inferred, inferred.index("nonce_cid["))
    packet = braced_body(emitted, f"void {TEST}::packet_event_0rtt(")
    check = _statement(packet, packet.index("initial_scid"))

    def run(source, to, own=False, initial=(CLIENT, FIRST_ID)):
        text = IDS.format(
            own=str(own).lower(),
            initial_from=initial[0],
            initial_to=initial[1],
            server=SERVER,
            client=CLIENT,
            first_id=FIRST_ID,
            source=source,
            to=to,
            remember=remember,
            check=check,
        )
        out = compile_and_run(text, tmp_path, flags=("-std=c++11",)).split()
        return ("refused" if int(out[0]) else "fine", int(out[1]))

    return run


def _statement(body, at):
    """Return the ``if`` that holds this place, with its ``else``."""
    start = body.rindex("if(", 0, body.rindex("{", 0, at))
    block = braced_body(body[start:], "")
    end = body.index(block, start) + len(block) + 1
    follow = re.match(r"\s*else\s*", body[end:])
    if follow:
        other = braced_body(body[end:], "")
        end = body.index(other, end) + len(other) + 1
    return body[start:end]


@pytest.mark.parametrize(
    "source, to, result",
    [
        (CLIENT, FIRST_ID, "fine"),
        (CLIENT, SERVER, "fine"),
        (CLIENT, OTHER, "refused"),
        (OTHER, FIRST_ID, "refused"),
        (OTHER, SERVER, "refused"),
        (SERVER, CLIENT, "refused"),
    ],
)
@pytest.mark.parametrize("initial", [(CLIENT, FIRST_ID), (SERVER, CLIENT)])
def test_a_clients_early_packet_goes_to_its_first_id_or_the_servers(
    ids_of, source, to, result, initial
):
    """And it does not change which ID was the first [rfc9000:7.2].

    The IDs of the last Initial that the model stored, a client's or the tester's
    own, have no say. A server sends no such packet, whatever its IDs.
    """
    assert ids_of(source, to, initial=initial) == (result, FIRST_ID)


@pytest.mark.parametrize("to, result", [(FIRST_ID, "fine"), (SERVER, "refused")])
def test_the_testers_own_early_packet_has_its_initials_ids(ids_of, to, result):
    """It goes out in the first flight [rfc9000:7.2]."""
    assert ids_of(CLIENT, to, own=True)[0] == result
