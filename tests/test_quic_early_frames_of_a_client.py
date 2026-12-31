"""Which frames the tester takes from a client in a 0-RTT packet, and what they change.

A client may send most kinds of frames in early data [rfc9000:12.4]. "Note that it is
not possible to send the following frames in 0-RTT packets for various reasons: ACK,
CRYPTO, HANDSHAKE_DONE, NEW_TOKEN, PATH_RESPONSE, and RETIRE_CONNECTION_ID."
[rfc9000:12.5]

These tests are about PING, the four limits that a client gives or finds in its way, a
new connection ID and a challenge of the path. STREAM has its tests in
``test_quic_early_data_test_ends_by_itself.py``, and RESET_STREAM, STOP_SENDING and the
two kinds of a close in ``test_quic_reset_stop_and_close_frames.py``.

The test ``quic_client_test_0rtt`` is emitted to C++, as the tester's compile step
assembles it. The actions of the frames run in a small harness, one after the other, so
a later frame meets what an early one left. The bytes of an early packet go through the
packet reader of each model tree.

What a run against a live client does is not tested here.
"""

import re
import subprocess

import pytest

from . import test_quic_connection_ids_keep_every_byte as readers
from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests
from .test_quic_stream_limits_stop_at_their_maximum import build_reader, varint

pytestmark = pytest.mark.unit

TEST = "quic_client_test_0rtt"
# The IDs of the world of the harness. The tester is the server. FIRST_ID is the one
# that the client chose for its first packets.
SERVER, CLIENT, FIRST_ID, NEW_ID = 1, 2, 3, 100
# What the client remembers of the server's limits, and what it said of its own now.
STREAMS, UNI_STREAMS, IDS = 10, 5, 4
CLIENTS_STREAMS, CLIENTS_UNI_STREAMS, CLIENTS_IDS = 3, 2, 6

WORLD = """\
#include <cstdio>
#include <iostream>
#include <map>
#include <string>
#include <tuple>
#include <utility>
namespace {test} {{
typedef int cid;
typedef int reset_token;
typedef int stream_data;
enum stream_kind {{ unidir, bidir }};
typedef std::pair<int, unsigned> __tup__cid__unsigned;
typedef std::pair<int, stream_kind> __tup__cid__stream_kind;
typedef std::pair<int, int> __tup__cid__stream_data;
typedef std::tuple<unsigned, unsigned, unsigned, int, int>
    __tup__unsigned__unsigned__unsigned__cid__reset_token;
struct frame__ping {{}};
struct frame__handshake_done {{}};
struct frame__max_data {{ unsigned long long pos; }};
struct frame__data_blocked {{ unsigned long long pos; }};
struct frame__max_stream_data {{ unsigned id; unsigned long long pos; }};
struct frame__stream_data_blocked {{ unsigned id; unsigned long long pos; }};
struct frame__max_streams {{ unsigned id; }};
struct frame__max_streams_bidi {{ unsigned id; }};
struct frame__streams_blocked {{ int id; }};
struct frame__streams_blocked_bidi {{ int id; }};
struct frame__new_connection_id {{
    unsigned seq_num, retire_prior_to, length; int scid, token;
}};
struct frame__retire_connection_id {{ unsigned seq_num; }};
struct frame__path_challenge {{ int data; }};
struct frame__path_response {{ int data; }};
struct frame__new_token {{ unsigned long long length; int data; }};
struct frame__stop_sending {{ unsigned id, err_code; }};
struct frame {{
    template <class T> struct twrap {{ twrap(const T &) {{}} }};
    template <class T> frame(int, twrap<T> *) {{}}
}};
struct stream_limit {{ unsigned stream_id_16; }};
struct id_limit {{ unsigned long long stream_pos_32; }};
struct trans_params_struct {{
    bool initial_max_data__is_set, initial_max_stream_id_uni__is_set,
        initial_max_stream_id_bidi__is_set, active_connection_id_limit__is_set;
    stream_limit initial_max_stream_id_uni__value, initial_max_stream_id_bidi__value;
    id_limit active_connection_id_limit__value;
}};
enum quic_packet_type {{ quic_packet_type__initial, quic_packet_type__handshake,
                        quic_packet_type__one_rtt, quic_packet_type__zero_rtt,
                        quic_packet_type__version_negociation,
                        quic_packet_type__retry }};
enum role {{ role__client, role__server }};
struct refused {{}};

bool _generating, zero_rtt_allowed = true, issued_zero_length_cid,
    tls_handshake_finished, handshake_done_send, handshake_done_recv,
    need_sent_ack_eliciting_application_packet = true,
    need_sent_ack_eliciting_handshake_packet, need_sent_ack_eliciting_initial_packet;
const int the_cid = {server};
const int the_cid_alt = 99;  // the tester's second client, in a test that has one
std::map<int, bool> connected, conn_closed, is_client, established_1rtt_keys,
    established_handshake_keys, max_data_set, cid_mapped, send_retire_cid,
    path_challenge_sent, stateless_reset__token_sent, stateless_reset__token_known,
    stateless_reset__cid_retired;
std::map<int, int> connected_to, num_queued_frames, cid_to_aid;
std::map<int, quic_packet_type> queued_level;
std::map<int, unsigned> max_rtp_num, max_seq_num, last_cid_seq, count_rcid_frame;
std::map<int, unsigned long long> conn_total_data, max_data_val, num_conn;
std::map<int, trans_params_struct> trans_params;
std::map<__tup__cid__unsigned, unsigned long long> stream_length, max_stream_data_val;
std::map<__tup__cid__unsigned, bool> stream_seen, max_stream_data_set;
std::map<__tup__cid__unsigned, int> seqnum_to_cid;
std::map<__tup__cid__stream_kind, bool> max_stream_set;
std::map<__tup__cid__stream_kind, unsigned> max_stream;
std::map<__tup__cid__stream_data, bool> path_challenge_pending;
std::map<__tup__unsigned__unsigned__unsigned__cid__reset_token, int> count_newcid_frame;
const unsigned initial_max_stream_id_uni_server_0rtt = {uni_streams},
    initial_max_stream_id_bidi_server_0rtt = {streams};
const unsigned long long initial_max_stream_data_uni_server_0rtt = 100,
    initial_max_stream_data_bidi_remote_server_0rtt = 100,
    initial_max_data_server_0rtt = 100, active_connection_id_limit_server_0rtt = {ids};
struct {{ unsigned addr; }} client__ep = {{1}};
std::string queue;

struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
void ivy_assert(bool holds, const char *place) {{
    if (holds) return;
    std::cerr << place << std::endl;
    throw refused();
}}
void ivy_assume(bool holds, const char *place) {{ ivy_assert(holds, place); }}
unsigned long long stream_data__end(int data) {{ return data < 100 ? 8 : 7; }}
stream_kind get_stream_kind(unsigned id) {{ return id & 2 ? unidir : bidir; }}
role get_stream_role(unsigned id) {{ return id & 1 ? role__server : role__client; }}
void enqueue_frame(int, frame, quic_packet_type, bool, unsigned) {{
    queue = "ordinary";
}}
void enqueue_frame_rtt(int, frame, quic_packet_type, bool) {{ queue = "early"; }}
void show_generating(bool) {{}}
void show_connected(bool, int) {{}}
void tls_api__upper__save_token(int) {{}}
void stateless_reset__remember(int, int, int) {{}}
void handle_h3_error(unsigned) {{}}
// A kind of frame whose action is not among the actions below
struct no_action {{}};
template <class T> void handle(const T &, int, int, quic_packet_type, unsigned) {{
    throw no_action();
}}
{actions}

// One frame in a packet of its own, as the packet's action hands it on.
template <class T> void event(unsigned *n, T f) {{
    _generating = n[0];
    queue = "";
    try {{
        handle(f, n[1], n[3], (quic_packet_type)n[2], 0);
    }} catch (refused) {{
        queue = "refused";
    }}
    std::cout << queue << std::endl;
}}
}}
using namespace {test};
#define FRAME(kind, ...) else if (what == #kind) event(n, frame__##kind{{__VA_ARGS__}})
// An argument is <kind of frame>=<1: the tester's own>,<from>,<level>,<to>,<fields>, or
// a part of the world to set or to print.
int main(int argc, char **argv) {{
    connected[the_cid] = connected[{client}] = is_client[{client}] = true;
    established_1rtt_keys[the_cid] = established_handshake_keys[{client}] = true;
    connected_to[the_cid] = {client};
    connected_to[{client}] = the_cid;
    num_conn[the_cid] = num_conn[{client}] = num_conn[{first_id}] = 1;
    trans_params[{client}] = {{true, true, true, true, {{{clients_uni_streams}}},
                              {{{clients_streams}}}, {{100}}}};
    trans_params[the_cid].active_connection_id_limit__is_set = true;
    trans_params[the_cid].active_connection_id_limit__value.stream_pos_32 =
        {clients_ids};
    for (int i = 1; i < argc; i++) {{
        std::string what = argv[i];
        what = what.substr(0, what.find('='));
        unsigned n[9] = {{0, 0, 0, 0, 0, 0, 0, 0, 0}};
        std::sscanf(argv[i] + what.size(), "=%u,%u,%u,%u,%u,%u,%u,%u,%u", n, n + 1,
                    n + 2, n + 3, n + 4, n + 5, n + 6, n + 7, n + 8);
        __tup__cid__unsigned pair(n[0], n[1]);
        if (what == "allowed") zero_rtt_allowed = n[0];
        else if (what == "connected") connected[n[0]] = n[1];
        else if (what == "opened") stream_seen[pair] = true;
        else if (what == "limit") {{  // <who gives it>,<0: one-way, 1: two-way>,<count>
            trans_params_struct &tp = trans_params[n[0]];
            (n[1] ? tp.initial_max_stream_id_bidi__is_set
                  : tp.initial_max_stream_id_uni__is_set) = true;
            (n[1] ? tp.initial_max_stream_id_bidi__value
                  : tp.initial_max_stream_id_uni__value).stream_id_16 = n[2];
        }} else if (what == "raised")
            std::cout << max_stream[__tup__cid__stream_kind(
                             n[0], (stream_kind)n[1])] << std::endl;
        else if (what == "finished")
            established_1rtt_keys[{client}] = tls_handshake_finished =
                handshake_done_send = true;
        else if (what == "tester_is_client")
            is_client[the_cid] = true, is_client[{client}] = false;
        else if (what == "empty_id") issued_zero_length_cid = true;
        else if (what == "closed") conn_closed[n[0]] = true;
        else if (what == "waits")
            num_queued_frames[n[0]] = 1, queued_level[n[0]] = (quic_packet_type)n[1];
        else if (what == "may_open")
            std::cout << stream_id_allowed(n[0], n[1], quic_packet_type__one_rtt)
                      << std::endl;
        else if (what == "known") std::cout << stream_seen[pair] << std::endl;
        else if (what == "stream_credit")
            std::cout << max_stream_data_val[pair] << std::endl;
        else if (what == "credit") std::cout << max_data_val[n[0]] << std::endl;
        else if (what == "ids") std::cout << num_conn[n[0]] << std::endl;
        else if (what == "owner")
            std::cout << (cid_mapped[n[0]] ? cid_to_aid[n[0]] : 0) << std::endl;
        FRAME(ping);
        FRAME(handshake_done);
        FRAME(max_data, n[4]);
        FRAME(data_blocked, n[4]);
        FRAME(max_stream_data, n[4], n[5]);
        FRAME(stream_data_blocked, n[4], n[5]);
        FRAME(max_streams, n[4]);
        FRAME(max_streams_bidi, n[4]);
        FRAME(streams_blocked, (int)n[4]);
        FRAME(streams_blocked_bidi, (int)n[4]);
        FRAME(new_connection_id, n[4], n[5], 8, (int)n[6], (int)n[6]);
        FRAME(retire_connection_id, n[4]);
        FRAME(path_challenge, (int)n[4]);
        FRAME(path_response, (int)n[4]);
        FRAME(new_token, 1, (int)n[4]);
        FRAME(stop_sending, n[4], n[5]);
        else return 2;
    }}
    return 0;
}}
"""

LEVELS = {"initial": 0, "handshake": 1, "one_rtt": 2, "zero_rtt": 3}
# One frame of each kind that these tests are about, with its fields
ALLOWED = {
    "ping": (),
    "max_data": (5000,),
    "max_stream_data": (0, 5000),
    "max_streams": (8,),
    "max_streams_bidi": (8,),
    "data_blocked": (100,),
    "stream_data_blocked": (0, 100),
    "streams_blocked": (STREAMS,),
    "streams_blocked_bidi": (UNI_STREAMS,),
    "new_connection_id": (1, 0, NEW_ID),
    "path_challenge": (7,),
}
REFUSED = {
    "handshake_done": (),
    "new_token": (7,),
    "path_response": (7,),
    "retire_connection_id": (0,),
}


def _function(emitted, name, test=TEST):
    """Return an emitted function without the arbitrary first values of a structure."""
    found = re.findall(rf"^(\S+) {test}::(ext__)?{name}\((.*)\)\{{$", emitted, re.M)
    # An action that the solver may call has a second function, which calls this one.
    head, exported, args = max(found, key=lambda one: one[1])
    body = braced_body(emitted, f"{head} {test}::{exported}{name}(")
    body = body.replace("ext__", "")
    body = re.sub(
        r"^\s*loc__tp\.\w+(\.\w+)? = .*___ivy_choose.*\n", "", body, flags=re.M
    )
    short = "handle" if name.startswith("frame__") else name
    return f"{head} {short}({args}) {{{body}}}\n"


@pytest.fixture(scope="module")
def emitted(tmp_path_factory):
    """Return the C++ of the whole test."""
    return emit_quic_tests(tmp_path_factory.mktemp("emitted"), TEST)[TEST]


def build_world(emitted, test, kinds, work):
    """Build the harness of one test; return a function that runs frames in a row.

    It tells what becomes of each frame: it ends in the "early" or in the "ordinary"
    queue, or it is "refused". With ``why``, it gives the places of the failed checks.
    """
    names = ["stream_id_allowed", "acti_coid_check", "early_stream_allowed"]
    names += ["raise_stream_limit", "stop_sending_in_bad_state"]
    names += [f"frame__{kind}__handle" for kind in kinds]
    source = WORLD.format(
        test=test,
        server=SERVER,
        client=CLIENT,
        first_id=FIRST_ID,
        streams=STREAMS,
        uni_streams=UNI_STREAMS,
        ids=IDS,
        clients_streams=CLIENTS_STREAMS,
        clients_uni_streams=CLIENTS_UNI_STREAMS,
        clients_ids=CLIENTS_IDS,
        actions="".join(_function(emitted, name, test) for name in names),
    )
    compile_and_run(source, work, flags=("-std=c++11",))

    def run(*steps, why=False):
        ran = subprocess.run(
            [str(work / "harness"), *steps], capture_output=True, text=True, timeout=60
        )
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return ran.stderr.splitlines() if why else ran.stdout.split()

    return run


@pytest.fixture(scope="module")
def play(emitted, tmp_path_factory):
    """Return the function that runs frames in a row, in this test."""
    work = tmp_path_factory.mktemp("early_frames")
    return build_world(emitted, TEST, [*ALLOWED, *REFUSED], work)


def _step(own, by, level, to, kind, fields):
    return f"{kind}=" + ",".join(map(str, [own, by, LEVELS[level], to, *fields]))


def early(kind, *fields, to=FIRST_ID):
    """Put a frame of the client into a 0-RTT packet."""
    return _step(0, CLIENT, "zero_rtt", to, kind, fields or ALLOWED.get(kind, ()))


def later(kind, *fields, level="one_rtt"):
    """Put a frame of the client into a 1-RTT packet, or into another one."""
    return _step(0, CLIENT, level, SERVER, kind, fields or ALLOWED.get(kind, ()))


def own(kind, *fields, level="one_rtt"):
    """Put a frame of the tester into a 1-RTT packet, or into another one."""
    return _step(1, SERVER, level, CLIENT, kind, fields or ALLOWED.get(kind, ()))


FINISHED = "finished=1"


@pytest.mark.parametrize("kind", ALLOWED)
def test_a_client_may_send_each_in_an_early_packet(play, kind):
    """To its first ID or to the server's, before the connection is open.

    The tester may have a frame of its handshake in the ordinary queue meanwhile.
    """
    closed = [f"connected={SERVER},0", f"connected={CLIENT},0"]
    waits = [f"waits={CLIENT},{LEVELS['handshake']}"]
    for to in (FIRST_ID, SERVER):
        for world in ([], closed, waits):
            assert play(*world, early(kind, to=to)) == ["early"]


@pytest.mark.parametrize("kind", ALLOWED)
def test_the_tester_makes_none_itself(play, kind):
    """Neither as a server nor as the client of a server's early-data test."""
    for role in ([], ["tester_is_client=1"]):
        [place] = play(*role, own(kind, level="zero_rtt"), why=True)
        assert place.startswith("quic_frame.ivy: line ")
        assert play(*role, FINISHED, own(kind, level="zero_rtt")) == ["refused"]


@pytest.mark.parametrize("kind", ALLOWED)
def test_without_an_early_data_test_none_goes_into_the_early_queue(play, kind):
    """A PING passes its own rules, but its packet then finds the early queue empty."""
    [queue] = play("allowed=0", early(kind, to=SERVER))
    assert queue == ("ordinary" if kind == "ping" else "refused")


@pytest.mark.parametrize("kind", ALLOWED)
def test_in_a_later_packet_the_rules_of_an_open_connection_hold(play, kind):
    """The frame goes into the ordinary queue, or it is refused."""
    known = early("max_stream_data")
    assert play(known, FINISHED, later(kind))[1:] == ["ordinary"]
    assert play(known, FINISHED, "allowed=0", later(kind))[1:] == ["ordinary"]
    assert play(known, later(kind))[1:] == ["refused"]
    waits = f"waits={CLIENT},{LEVELS['handshake']}"
    assert play(known, FINISHED, waits, later(kind))[1:] == ["refused"]
    if kind != "ping":
        shut = f"connected={SERVER},0"
        assert play(known, FINISHED, shut, later(kind))[1:] == ["refused"]
        assert play(known, FINISHED, later(kind, level="handshake"))[1:] == ["refused"]


@pytest.mark.parametrize("kind", REFUSED)
def test_no_client_may_send_these_early(play, kind):
    """Not before the handshake is finished, and not after it [rfc9000:12.5]."""
    for world in ([], [FINISHED]):
        for to in (FIRST_ID, SERVER):
            challenge = own("path_challenge", *REFUSED["path_response"])
            frame = _step(0, CLIENT, "zero_rtt", to, kind, REFUSED[kind])
            assert play(FINISHED, challenge, *world, frame) == ["ordinary", "refused"]


@pytest.mark.parametrize("kind", ["ack", "crypto"])
def test_the_rules_of_ack_and_crypto_name_the_early_packet(emitted, kind):
    """Read in the C++, since their actions want much more of the world."""
    body = _function(emitted, f"frame__{kind}__handle")
    level = "e == quic_packet_type__zero_rtt"
    [rule] = [x for x in body.splitlines() if "ivy_assume" in x and level in x]
    assert f"!({level})" in rule
    assert "||" not in rule
    assert "enqueue_frame_rtt" not in body


# A limit on streams


@pytest.mark.parametrize(
    "kind, first, given, other",
    [
        ("max_streams", 1, CLIENTS_STREAMS, 3),
        ("max_streams_bidi", 3, CLIENTS_UNI_STREAMS, 1),
    ],
    ids=["two-way", "one-way"],
)
def test_an_early_limit_lets_the_tester_open_more_streams(
    play, kind, first, given, other
):
    """Of its own kind only: 0x12 is for two-way streams, 0x13 for one-way streams.

    The limit is a count: with 8, the tester's stream number 7 is the last one.
    """
    given_before = f"may_open={CLIENT},{first + 4 * given}"
    last = f"may_open={CLIENT},{first + 4 * 7}"
    beyond = f"may_open={CLIENT},{first + 4 * 8}"
    others = f"may_open={CLIENT},{other + 4 * 7}"
    assert play(given_before, last) == ["0", "0"]
    raised = early(kind, 8)
    assert play(raised, given_before, last, beyond, others) == [
        "early",
        "1",
        "1",
        "0",
        "0",
    ]
    lower = early(kind, 4)
    assert play(raised, lower, last, beyond) == ["early", "early", "1", "0"]


@pytest.mark.parametrize("kind", ["max_streams", "max_streams_bidi"])
def test_no_early_limit_follows_the_clients_close(play, kind):
    """As in a later packet: a client that has closed gives no more streams."""
    closed = f"closed={CLIENT}"
    assert play(closed, early(kind)) == ["refused"]
    assert play(FINISHED, closed, later(kind)) == ["refused"]


def test_an_early_limit_of_the_client_gives_the_client_nothing(play):
    """The client's own requests keep to the limits that the server gave."""
    request = f"may_open={SERVER},0"
    assert play(early("max_streams", 8), request) == ["early", "0"]


# Credit for data


def test_an_early_limit_on_all_data_counts_later(play):
    """It only rises: "the smaller limit has no effect" [rfc9000:4.1]."""
    credit = f"credit={CLIENT}"
    steps = [early("max_data", 5000), credit, early("max_data", 4000), credit]
    assert play(*steps) == ["early", "5000", "early", "5000"]
    assert play(steps[0], FINISHED, later("max_data", 6000), credit) == [
        "early",
        "ordinary",
        "6000",
    ]


def test_early_credit_may_come_before_the_request(play):
    """No STREAM frame has to come first [rfc9000:3.2], and later credit adds to it."""
    credit = f"stream_credit={CLIENT},4"
    first = early("max_stream_data", 4, 5000)
    assert play(first, credit) == ["early", "5000"]
    assert play(first, early("max_stream_data", 4, 4000), credit)[2] == "5000"
    more = later("max_stream_data", 4, 6000)
    assert play(first, FINISHED, more, credit) == ["early", "ordinary", "6000"]


def test_the_tester_does_not_answer_early_credit(play):
    """It waits for the request on that stream, whatever credit came before."""
    known, may_answer = f"known={CLIENT},4", f"may_open={CLIENT},4"
    first = early("max_stream_data", 4, 5000)
    more = later("max_stream_data", 4, 6000)
    before = [first, known, may_answer, FINISHED, more, known, may_answer]
    assert play(*before) == ["early", "0", "0", "ordinary", "0", "0"]
    assert play(first, f"opened={CLIENT},4", may_answer) == ["early", "1"]


def test_early_credit_excuses_no_other_later_credit(play):
    """Neither credit on another stream nor credit that the tester gives."""
    first = early("max_stream_data", 4, 5000)
    other = later("max_stream_data", 8, 6000)
    testers = own("max_stream_data", 4, 6000)
    assert play(first, FINISHED, other, testers) == ["early", "refused", "refused"]


@pytest.mark.parametrize("stream", [1, 2, 3], ids=["servers", "one-way", "servers-one"])
def test_early_credit_is_for_no_other_stream(play, stream):
    """The tester has opened none yet, and it sends nothing on the client's one-way."""
    assert play(early("max_stream_data", stream, 5000)) == ["refused"]


@pytest.mark.parametrize(
    "stream, answer", [(2, "early"), (1, "refused"), (3, "refused")]
)
def test_only_the_sender_of_a_stream_is_blocked_on_it(play, stream, answer):
    """The client's one-way stream may be; it is no send-only stream of the tester."""
    assert play(early("stream_data_blocked", stream, 100)) == [answer]


@pytest.mark.parametrize("kind", ["max_stream_data", "stream_data_blocked"])
def test_an_early_stream_keeps_the_remembered_limit(play, kind):
    """Its number does, whatever the new connection allows [rfc9000:7.4.1]."""
    assert play(early(kind, 4 * (STREAMS - 1), 100)) == ["early"]
    assert play(early(kind, 4 * STREAMS, 100)) == ["refused"]


# A new connection ID


def ids(first, count, frame=early):
    """Give new connection IDs from a sequence number on, one frame for each."""
    return [frame("new_connection_id", n, 0, NEW_ID + n) for n in range(first, count)]


def test_an_early_connection_id_belongs_to_the_client(play):
    """A later packet to it is one to the client, and it counts for the tester."""
    steps = [early("new_connection_id", 1, 0, NEW_ID)]
    steps += [f"owner={NEW_ID}", f"ids={SERVER}", f"ids={FIRST_ID}"]
    assert play(*steps) == ["early", str(CLIENT), "2", "1"]


def test_early_connection_ids_keep_the_remembered_limit(play):
    """The one of the handshake counts too, and so does each only once."""
    allowed = ids(1, IDS)
    assert play(*allowed, *allowed) == ["early"] * 2 * (IDS - 1)
    assert play(*allowed, *ids(IDS, IDS + 1))[-1] == "refused"


def test_later_connection_ids_are_counted_with_the_early_ones(play):
    """The new connection's limit holds for all together."""
    first, more = ids(1, IDS), ids(IDS, CLIENTS_IDS, later)
    assert set(play(*first, FINISHED, *more)) == {"early", "ordinary"}
    beyond = ids(CLIENTS_IDS, CLIENTS_IDS + 1, later)
    assert play(*first, FINISHED, *more, *beyond)[-1] == "refused"


def test_an_early_packet_that_comes_late_is_not_held_to_the_old_limit(play):
    """The client may have used the new one in a 1-RTT packet before it arrives."""
    more = ids(1, CLIENTS_IDS, later)
    late = early("new_connection_id", CLIENTS_IDS, 0, NEW_ID + CLIENTS_IDS)
    assert play(FINISHED, *more, late)[-1] == "early"


def test_a_client_that_retires_ids_may_give_more(play):
    """The excess may go with the same frame [rfc9000:5.1.1]."""
    replaces = early("new_connection_id", IDS, 1, NEW_ID + IDS)
    assert play(*ids(1, IDS), replaces) == ["early"] * IDS


def test_a_client_that_retired_ids_before_may_give_more(play):
    """An earlier frame retired the first one, and it need not say so again."""
    first = early("new_connection_id", 1, 1, NEW_ID + 1)
    assert play(first, *ids(2, IDS + 2)) == ["early"] * (IDS + 1)


def test_an_early_connection_id_keeps_its_own_rules(play):
    """An ID may come after a frame that retires it, but no frame retires itself."""
    assert play(early("new_connection_id", 2, 3, NEW_ID)) == ["refused"]
    assert play(early("new_connection_id", 2, 2, NEW_ID)) == ["early"]
    late = early("new_connection_id", 1, 0, NEW_ID + 1)
    assert play(early("new_connection_id", 2, 2, NEW_ID), late) == ["early", "early"]
    assert play("empty_id=1", early("new_connection_id", 1, 0, NEW_ID)) == ["refused"]


# A challenge of the path


@pytest.mark.parametrize("to", [FIRST_ID, SERVER], ids=["first-id", "servers-id"])
def test_the_tester_answers_an_early_challenge_in_a_later_packet(play, to):
    """Once, with the same data, whatever ID the challenge went to [rfc9000:8.2.2]."""
    challenge = early("path_challenge", 7, to=to)
    answer, wrong = own("path_response", 7), own("path_response", 8)
    assert play(FINISHED, answer) == ["refused"]
    assert play(challenge, FINISHED, wrong, answer, answer) == [
        "early",
        "refused",
        "ordinary",
        "refused",
    ]


def test_an_early_challenge_has_eight_new_bytes(play):
    """The harness gives data from 100 on seven bytes."""
    assert play(early("path_challenge", 100)) == ["refused"]
    for one in (FIRST_ID, SERVER):
        for other in (FIRST_ID, SERVER):
            twice = [early("path_challenge", 7, to=to) for to in (one, other)]
            assert play(*twice) == ["early", "refused"]


# The bytes of an early packet

LISTS = r"""
std::vector<char> unhex(const std::string &text) {
    std::vector<char> bytes;
    for (size_t i = 0; i + 1 < text.size(); i += 2)
        bytes.push_back(strtoul(text.substr(i, 2).c_str(), 0, 16));
    return bytes;
}
int main(int argc, char **argv) {
INIT
    if (argc < 2) return 0;  // it was only built
    // Each frame of a packet: its place among the frames' names, then its numbers, as
    // many as the argument says, and then the bytes of its list.
    quic_deser_zerortt d(unhex(argv[1]));
    int128_t value;
    for (int i = 0; i < 4; i++) d.get(value);
    d.close_list();
    d.get(value);
    for (int i = 2; i < argc; i++) {
        if (!d.open_list_elem()) return 3;
        std::cout << d.open_tag(std::vector<std::string>());
        for (int n = atoi(argv[i]); n > 0; n--) {
            d.get(value);
            std::cout << " " << (unsigned long long)value;
        }
        d.open_list();
        while (d.open_list_elem()) {
            d.get(value);
            std::cout << " " << (unsigned long long)value;
            d.close_list_elem();
        }
        d.close_list();
        d.close_tag();
        d.close_list_elem();
        std::cout << "\n";
    }
    return d.open_list_elem() ? 4 : 0;
}
"""


@pytest.fixture(scope="module", params=sorted(readers.TREES))
def read(request, tmp_path_factory):
    """Return a function that reads an early packet as one model tree does."""
    return build_reader(request.param, tmp_path_factory.mktemp("early_bytes"), LISTS)


@pytest.mark.parametrize(
    "frame, numbers, seen",
    [
        ("1a" + "01020304a0b0c0ff", 0, [18, 1, 2, 3, 4, 0xA0, 0xB0, 0xC0, 0xFF]),
        ("1b" + "0000000000000040", 0, [19, 0, 0, 0, 0, 0, 0, 0, 0x40]),
        ("1d" + varint(268, 2) + "03" + "4080c0", 2, [21, 268, 3, 0x40, 0x80, 0xC0]),
        ("1d" + varint(268, 2) + "00", 2, [21, 268, 0]),
        ("1c" + "01" + "0a" + "02" + "40c0", 3, [20, 1, 10, 2, 0x40, 0xC0]),
        ("1c" + "00" + "00" + "00", 3, [20, 0, 0, 0]),
    ],
    ids=[
        "challenge",
        "response",
        "close",
        "close-without-a-reason",
        "quics-close",
        "quics-close-without-a-reason",
    ],
)
def test_the_reader_takes_each_byte_of_an_early_frame(read, frame, numbers, seen):
    """And it finds the STREAM frame that follows in the same packet."""
    cid = "0000000000000001"
    head = f"d00000000108{cid}08{cid}" + "00" + "00"
    stream = "0a" + "04" + "02" + "cafe"
    packet = head + frame + stream + "00" * 24
    assert read(packet, numbers, 6) == [seen, [7, 0, 1, 0, 4, 0, 2, 0xCA, 0xFE]]
