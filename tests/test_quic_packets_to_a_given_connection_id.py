"""Whose packet it is when a peer sends to an ID that the tester gave it.

The tester gives IDs in NEW_CONNECTION_ID frames, and the peer may use them when it
likes: "An endpoint can change the connection ID it uses for a peer to another
available one at any time during the connection." [rfc9000:5.1.2] A packet with a short
header does not name its sender, so the inference finds it by the destination ID.

A test is emitted to C++, as the tester's compile step assembles it. The inference and
the frames that give and retire an ID run in a small harness, one packet after the
other. Every other frame reports only that it was handed on.

A tester that plays the server also has to tell a short packet from an early one. That
decision runs in a harness of its own, for every first byte.

What a run against a live peer does is not tested here.
"""

import re
import subprocess
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

TEST = "quic_server_test_stream"
OF_A_CLIENT = "quic_client_test_stream"
MODELS = Path(__file__).resolve().parents[1] / "protocol-testing"
TREES = {"standard": MODELS / "quic", "attack": MODELS / "apt/apt_protocols/quic"}
# The IDs of the world of the harness. The peer of the tester chose FIRST_ID as the
# destination of its first packet, and nobody ever gave STRANGE.
TESTER, PEER, FIRST_ID, GIVEN, SECOND, PEERS_NEW, STRANGE = 1, 2, 3, 100, 101, 200, 300
# The frames whose own rules run
REAL = ("ping", "new_connection_id", "retire_connection_id")

WORLD = """\
#include <cstdio>
#include <iostream>
#include <map>
#include <string>
#include <tuple>
#include <utility>
#include <vector>
namespace %(test)s {
typedef int cid;
typedef int reset_token;
typedef int stream_data;
typedef int ip__endpoint;
typedef int tls_api__id;
enum quic_packet_type { quic_packet_type__initial, quic_packet_type__handshake,
                        quic_packet_type__one_rtt, quic_packet_type__zero_rtt,
                        quic_packet_type__version_negociation,
                        quic_packet_type__retry };
struct id_limit { unsigned long long stream_pos_32; };
struct trans_params_struct {
    bool active_connection_id_limit__is_set;
    id_limit active_connection_id_limit__value;
};
struct frame__crypto { int data; unsigned long long offset; };
struct frame__stream { unsigned id; int data; unsigned long long offset; bool fin; };
struct frame__new_connection_id {
    unsigned seq_num, retire_prior_to, length; int scid, token;
};
struct frame__retire_connection_id { unsigned seq_num; };
%(other_frames)s
struct frame {
    int tag;
    unsigned n[3];
    template <class T> struct twrap { twrap(const T &) {} };
    frame() : tag(-1) {}
    frame(int tag_, unsigned a, unsigned b, unsigned c) : tag(tag_) {
        n[0] = a, n[1] = b, n[2] = c;
    }
    template <class T> frame(int tag_, twrap<T> *) : tag(tag_) {}
    template <class T> static T unwrap(const frame &) { return T(); }
};
template <> frame__stream frame::unwrap<frame__stream>(const frame &f) {
    return frame__stream{f.n[0], 7, 0, false};
}
template <> frame__new_connection_id frame::unwrap<frame__new_connection_id>(
    const frame &f) {
    return frame__new_connection_id{f.n[0], f.n[1], 8, (int)f.n[2], (int)f.n[2]};
}
template <> frame__retire_connection_id frame::unwrap<frame__retire_connection_id>(
    const frame &f) {
    return frame__retire_connection_id{f.n[0]};
}
typedef std::vector<frame> frame__arr;
unsigned long long frame__arr__begin(const frame__arr &) { return 0; }
unsigned long long frame__arr__end(const frame__arr &a) { return a.size(); }
frame frame__arr__value(const frame__arr &a, unsigned long long i) { return a[i]; }
unsigned long long frame__idx__next(unsigned long long i) { return i + 1; }
struct quic_packet {
    quic_packet_type ptype;
    int src_cid, dst_cid;
    unsigned seq_num;
    frame__arr payload;
};
bool quic_packet__long(const quic_packet &p) {
    return p.ptype != quic_packet_type__one_rtt;
}
typedef std::pair<int, unsigned> __tup__cid__unsigned;
typedef std::tuple<int, int, int> __tup__ip__endpoint__ip__endpoint__cid;
typedef std::tuple<unsigned, unsigned, unsigned, int, int>
    __tup__unsigned__unsigned__unsigned__cid__reset_token;
struct refused {};

bool _generating, zero_rtt_allowed, issued_zero_length_cid, version_negociated,
    need_sent_ack_eliciting_application_packet = true,
    need_sent_ack_eliciting_handshake_packet, need_sent_ack_eliciting_initial_packet;
const int the_cid = %(tester)d;
std::map<int, bool> connected, conn_seen, retry_sent, negocation_of_version, cid_mapped,
    established_1rtt_keys, established_handshake_keys, send_retire_cid,
    stateless_reset__token_sent, stateless_reset__token_known,
    stateless_reset__cid_retired;
std::map<int, int> connected_to, nonce_cid, num_queued_frames, cid_to_aid;
std::map<int, quic_packet_type> queued_level;
std::map<int, unsigned> max_rtp_num, max_seq_num, last_cid_seq, count_rcid_frame;
std::map<int, unsigned long long> num_conn;
std::map<int, trans_params_struct> trans_params;
std::map<__tup__ip__endpoint__ip__endpoint__cid, bool> conn_requested;
std::map<__tup__cid__unsigned, int> seqnum_to_cid;
std::map<__tup__unsigned__unsigned__unsigned__cid__reset_token, int> count_newcid_frame;
const unsigned long long active_connection_id_limit_server_0rtt = 4;

struct { void push_back(int) {} void pop_back() {} } ___ivy_stack;
int ___ivy_choose(int, const char *, int) { return 0; }
void ivy_assert(bool holds, const char *place) {
    if (holds) return;
    std::cerr << place << std::endl;
    throw refused();
}
void ivy_assume(bool holds, const char *place) { ivy_assert(holds, place); }
bool acti_coid_check(int, unsigned long long) { return true; }
void stateless_reset__remember(int, int, int) {}
void enqueue_frame(int by, frame, quic_packet_type, bool, unsigned) {
    std::cout << "frame_of=" << by << std::endl;
}
void enqueue_frame_rtt(int by, frame, quic_packet_type, bool) {
    std::cout << "early_frame_of=" << by << std::endl;
}
// What the inference tells the rest of the model
void show_seqnum(unsigned) {}
void set_encryption_level(int, int by, quic_packet_type) {
    std::cout << "level_of=" << by << std::endl;
}
void tls_keys_established_event(int by, quic_packet_type) {
    std::cout << "keys_of=" << by << std::endl;
}
void app_server_open_event(int, int, int by, int to) {
    std::cout << "opened=" << by << "," << to << std::endl;
}
void app_server_open_event_1rtt(int, int, int, int) {}
void app_send_event(int, int, int to, unsigned id, int, unsigned long long, bool) {
    std::cout << "data=" << to << "," << id << std::endl;
}
void tls_send_event(int, int, int by, int to, int, unsigned long long,
                    quic_packet_type, int) {
    std::cout << "handshake=" << by << "," << to << std::endl;
}
int src_tls_id(int) { return 0; }
void infer_frame(int, int, const frame &) {}
// A frame of no kind
void frame__handle(const frame &, int, int, quic_packet_type, unsigned) {
    throw refused();
}
%(other_actions)s
%(actions)s
}
using namespace %(test)s;
// An argument is <side>,<level>,<from>,<to>[:<kind>[,<field>]..].. where the side is
// 0 for a packet of the peer and 1 for one of the tester.
int main(int argc, char **argv) {
    connected[the_cid] = connected[%(peer)d] = true;
    connected_to[the_cid] = %(peer)d;
    connected_to[%(peer)d] = the_cid;
    conn_seen[the_cid] = conn_seen[%(peer)d] = true;
    established_1rtt_keys[the_cid] = established_1rtt_keys[%(peer)d] = true;
    established_handshake_keys = established_1rtt_keys;
    std::map<std::string, int> tags;
%(tags)s
    for (int i = 1; i < argc; i++) {
        std::string rest = argv[i];
        unsigned by, level, from, to;
        std::sscanf(argv[i], "%%u,%%u,%%u,%%u", &by, &level, &from, &to);
        quic_packet p;
        p.ptype = (quic_packet_type)level;
        p.src_cid = from, p.dst_cid = to, p.seq_num = i;
        for (size_t at = rest.find(':'); at != std::string::npos;) {
            size_t next = rest.find(':', at + 1);
            std::string one = rest.substr(at + 1, next - at - 1);
            unsigned n[3] = {0, 0, 0};
            std::string kind = one.substr(0, one.find(','));
            std::sscanf(one.c_str() + kind.size(), ",%%u,%%u,%%u", n, n + 1, n + 2);
            if (!tags.count(kind)) return 2;
            p.payload.push_back(frame(tags[kind], n[0], n[1], n[2]));
            at = next;
        }
        _generating = by;
        try {
            // The tester infers nothing from its own packets: its frames run alone.
            if (by) {
                for (const frame &f : p.payload)
                    frame__new_connection_id__handle(
                        frame::unwrap<frame__new_connection_id>(f), from, to, p.ptype,
                        i);
            } else
                infer_tls_events(7, 8, p);
        } catch (refused) {
            std::cout << "refused" << std::endl;
        }
        std::cout << "end" << std::endl;
    }
    for (int id : {the_cid, %(peer)d, %(given)d})
        std::cerr << "nonce " << id << " " << nonce_cid[id] << std::endl;
    return 0;
}
"""

# The receive handler of the tester as a server, cut down to what it makes of the first
# byte. An early packet has its own branch there.
FIRST_BYTE = """\
#include <iostream>
typedef int stream_data;
unsigned first_byte;
unsigned stream_data__value(int, unsigned long long) {{ return first_byte; }}
int main() {{
    const int loc__ppkt = 0;
    for (unsigned loc__bversion : {{0u, 1u, 0x90baff01u}})
        for (first_byte = 0; first_byte < 256; first_byte++) {{
            unsigned loc__header, loc__hdr_type, loc__tt;
            bool loc__is_long;
            {values}
            std::cout << (({condition}) ? 1 : 0);
        }}
    return 0;
}}
"""


def _function(emitted, name):
    """Return an emitted action with the names of the harness."""
    found = re.findall(rf"^(\S+) {TEST}::(ext__)?{name}\((.*)\)\{{$", emitted, re.M)
    # An action that the solver may call has a second function, which calls this one.
    head, exported, args = max(found, key=lambda one: one[1])
    body = braced_body(emitted, f"{head} {TEST}::{exported}{name}(")
    body = body.replace("ext__", "")
    body = re.sub(
        r"^\s*loc__tp\.\w+(\.\w+)? = .*___ivy_choose.*\n", "", body, flags=re.M
    )
    return f"{head} {name}({args}) {{{body}}}\n"


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    """Return a function that plays packets in a row and tells what each led to."""
    emitted = emit_quic_tests(tmp_path_factory.mktemp("emitted"), TEST)[TEST]
    infer = _function(emitted, "infer_tls_events")
    tags = dict(
        re.findall(
            r"if\(\(\((?:loc__)?\w+\)\.tag == (\d+)\)\)\{\s*"
            r"___ivy_stack\.push_back\(\d+\);\s*frame__(\w+)__handle",
            infer,
        )
    )
    tags = {kind: tag for tag, kind in tags.items()}
    assert {"stream", "ack", *REAL} <= set(tags)
    # The kinds that the harness only reports
    others = [kind for kind in tags if kind not in REAL]
    known = ("crypto", "stream", "new_connection_id", "retire_connection_id")
    source = WORLD % dict(
        test=TEST,
        tester=TESTER,
        peer=PEER,
        given=GIVEN,
        other_frames="\n".join(
            f"struct frame__{kind} {{}};" for kind in tags if kind not in known
        ),
        other_actions="\n".join(
            f"void frame__{kind}__handle(const frame__{kind} &, int by, int to, "
            f'quic_packet_type, unsigned) {{ std::cout << "{kind}=" << by << "," '
            "<< to << std::endl; }"
            for kind in others
        ),
        actions="".join(_function(emitted, f"frame__{kind}__handle") for kind in REAL)
        + infer,
        tags="\n".join(f'    tags["{kind}"] = {tag};' for kind, tag in tags.items()),
    )
    work = tmp_path_factory.mktemp("given_ids")
    compile_and_run(source, work, flags=("-std=c++11", "-Wno-parentheses-equality"))

    def run(*packets):
        ran = subprocess.run(
            [str(work / "harness"), *packets],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return [one.split() for one in ran.stdout.split("end\n")[:-1]], ran.stderr

    return run


LEVELS = {"initial": 0, "handshake": 1, "one_rtt": 2}


def _packet(own, level, by, to, frames):
    named = [":" + ",".join(map(str, frame)) for frame in frames]
    return f"{own},{LEVELS[level]},{by},{to}" + "".join(named)


def gives(*ids, by=TESTER, to=PEER):
    """The tester gives the peer these IDs, one packet for each."""
    return [
        _packet(1, "one_rtt", by, to, [("new_connection_id", number, 0, one)])
        for number, one in enumerate(ids, start=1)
    ]


def short(to, *frames):
    """A packet of the peer with a short header: its source ID is not there."""
    return _packet(0, "one_rtt", 0, to, frames)


def long(level, by, to, *frames):
    """A packet of the peer with a long header."""
    return _packet(0, level, by, to, frames)


# Every use that the inference makes of the two IDs
OF_THE_PEER = [f"level_of={PEER}", f"keys_of={PEER}"]


def test_a_packet_to_the_first_id_is_the_peers(play):
    """The ID of the handshake needs no lookup, with other IDs given or without."""
    for before in ([], gives(GIVEN)):
        told, _ = play(*before, short(TESTER, ("ping",), ("stream", 0)))
        assert told[-1] == [
            *OF_THE_PEER,
            f"frame_of={PEER}",
            f"data={TESTER},0",
            f"stream={PEER},{TESTER}",
        ]


@pytest.mark.parametrize("to", [GIVEN, SECOND])
def test_a_packet_to_a_given_id_is_the_peers_too(play, to):
    """Nothing in it is told of another sender, or of another receiver."""
    frames = [("ack",), ("ping",), ("crypto",), ("stream", 0)]
    given = gives(GIVEN, SECOND)
    told, _ = play(*given, short(to, *frames), short(TESTER, *frames))
    assert told[-2] == told[-1]
    assert told[-2] == [
        *OF_THE_PEER,
        f"ack={PEER},{TESTER}",
        f"frame_of={PEER}",
        f"handshake={PEER},{TESTER}",
        f"crypto={PEER},{TESTER}",
        f"data={TESTER},0",
        f"stream={PEER},{TESTER}",
    ]


def test_the_peer_may_retire_the_old_id_from_the_new_one(play):
    """The rule of the frame wants an open connection between the two IDs."""
    packet = short(GIVEN, ("retire_connection_id", 0))
    told, _ = play(*gives(GIVEN), packet, short(GIVEN, ("ping",)))
    assert told[-2:] == [[*OF_THE_PEER, f"frame_of={PEER}"]] * 2


def test_a_long_packet_to_a_given_id_names_its_sender_itself(play):
    """The packet's own rules look the ID up for every kind of packet as well."""
    frames = [("ack",), ("crypto",)]
    given = gives(GIVEN)
    told, _ = play(*given, long("handshake", PEER, GIVEN, *frames))
    assert told[-1] == [
        *OF_THE_PEER,
        f"ack={PEER},{TESTER}",
        f"handshake={PEER},{TESTER}",
        f"crypto={PEER},{TESTER}",
    ]


@pytest.mark.parametrize(
    "to, before",
    [
        (STRANGE, []),
        (STRANGE, gives(GIVEN)),
        (GIVEN, []),
        (GIVEN, [*gives(GIVEN), short(TESTER, ("retire_connection_id", 1))]),
    ],
    ids=["none-given", "another-given", "not-given-yet", "retired"],
)
def test_a_packet_to_an_id_that_the_peer_does_not_have_is_refused(play, to, before):
    """No rule gets weaker: the ping is not the peer's, and its rule fails."""
    told, _ = play(*before, short(to, ("ping",)))
    assert told[-1][-1] == "refused"
    assert not set(told[-1]) & {*OF_THE_PEER, f"frame_of={PEER}"}


def test_only_the_retired_id_is_lost(play):
    """The others still lead to the tester."""
    before = [*gives(GIVEN, SECOND), short(TESTER, ("retire_connection_id", 1))]
    told, _ = play(*before, short(GIVEN, ("ping",)), short(SECOND, ("ping",)))
    assert told[-2][-1] == "refused"
    assert told[-1] == [*OF_THE_PEER, f"frame_of={PEER}"]


def test_an_id_that_the_peer_gave_does_not_lead_to_the_tester(play):
    """It leads to the peer: a packet of the peer to it is not taken for its own."""
    gave = short(TESTER, ("new_connection_id", 1, 0, PEERS_NEW))
    told, _ = play(gave, short(PEERS_NEW, ("ping",)))
    assert told[0] == [*OF_THE_PEER, f"frame_of={PEER}"]
    assert not set(told[1]) & {*OF_THE_PEER, f"frame_of={PEER}"}


def test_the_first_packet_keeps_the_id_that_the_client_chose(play):
    """An Initial packet goes to no given ID: the choice is noted as it came."""
    for before in ([], gives(GIVEN)):
        told, noted = play(*before, long("initial", PEER, FIRST_ID, ("crypto",)))
        assert told[-1][-1] == f"crypto={PEER},{FIRST_ID}"
        assert f"nonce {PEER} {FIRST_ID}" in noted.splitlines()


# The text of the two model trees


def _lookup(tree, suffix):
    """Return the code from the packet's IDs to the first use of the receiver's."""
    text = (TREES[tree] / f"tls_stack/quic_infer.{suffix}").read_text()
    text = text.split("action infer_tls_events(", 1)[1]
    code = text.split("var dcid := pkt.dst_cid;", 1)[1].split("nonce_cid(", 1)[0]
    return [line.strip() for line in code.splitlines()]


@pytest.mark.parametrize("suffix", ["ivy", "md"])
@pytest.mark.parametrize("tree", TREES)
def test_both_models_look_the_id_up_before_they_use_it(tree, suffix):
    """With the lines that the packet rules have, and before the sender is found."""
    lines = _lookup(tree, suffix)
    at = lines.index("if cid_mapped(dcid) {")
    assert lines[at + 1 : at + 3] == ["dcid := cid_to_aid(dcid);", "};"]
    assert at < lines.index("if ~pkt.long {")
    rules = (TREES[tree] / "quic_stack/quic_packet.ivy").read_text()
    same = r"if cid_mapped\(dcid\) \{\s*dcid := cid_to_aid\(dcid\);\s*\};"
    assert re.search(same, rules)


def test_only_a_packet_with_a_long_header_is_an_early_one(tmp_path):
    """The type and the version are fields of the long header [rfc9000:17.2].

    In a short packet a bit of the first byte is encrypted, and the next bytes are the
    destination ID. The ID of the handshake starts with zeros, as no version does, but
    a given ID starts with anything.
    """
    emitted = emit_quic_tests(tmp_path, OF_A_CLIENT)[OF_A_CLIENT]
    anchor = "tls_client_0rtt_response(src, loc__dst, loc__res.data);"
    end = emitted.rindex(anchor)
    [condition] = re.findall(r"if\((.*)\)\{", emitted[:end])[-1:]
    assert "loc__tt" in condition
    start = emitted.rindex("__behavior(endpoint_id host", 0, end)
    names = ("header", "hdr_type", "tt", "is_long")
    values = [
        re.search(
            rf"^\s*(loc__{name} = (?!.*ivy_choose).*;)$", emitted[start:end], re.M
        )
        for name in names
    ]
    source = FIRST_BYTE.format(
        values="\n".join(one[1] for one in values), condition=condition
    )
    said = compile_and_run(source, tmp_path, flags=("-std=c++11",))
    early = "".join(str(int(b & 0x80 > 0 and b & 0x30 == 0x10)) for b in range(256))
    assert [said[:256], said[256:512], said[512:]] == ["0" * 256, early, early]


@pytest.mark.parametrize("tree", TREES)
def test_both_models_ask_for_the_long_header(tree):
    """Read as text: the attack model's tests do not compile."""
    for end in (".ivy", ".md"):
        path = TREES[tree] / f"quic_entities_behavior/quic_endpoint{end}"
        asked = re.findall(
            r"else if (.*) \{\n(?:\s*#|```\n)for client test, 0rtt packet",
            path.read_text(),
        )
        assert asked == ["is_long & tt = 0x10  & ~(bversion = 0)"], path.name
