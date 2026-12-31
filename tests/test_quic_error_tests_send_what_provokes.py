"""What the tester sends in eight of the QUIC tests that expect an error.

"An endpoint MUST treat receipt of a transport parameter with an invalid value as a
connection error of type TRANSPORT_PARAMETER_ERROR." [rfc9000:7.4]

Two tests announce an ``ack_delay_exponent`` above 20. The rule of the model that
forbids it is emitted to C++ in four tests and runs in a small harness: the tested
program never may, and the tester only in these two.

Two more tests announce a connection ID that is not the one in their packets. A small
program per model tree, the QUIC models and the attack models' copy, holds the tree's
own functions, and says what bytes come out for identifiers of every length.

Two more give the peer more connection IDs than it takes. The rules for the tester's
frames, and the count of the IDs that the peer retired, run in small harnesses too.

The last two open one stream more than the peer allows. "An endpoint that receives a
frame with a stream ID exceeding the limit it has sent MUST treat this as a connection
error of type STREAM_LIMIT_ERROR; see Section 11 for details on error handling."
[rfc9000:4.6] Which stream that is, and who may open it, runs in a harness as well.

These four tests blame a silent peer only for what it has acknowledged. What each packet
held, and which of them the peer has read, runs in the last harness.

Whether a test compiles as a whole is not tested here: that takes minutes for each.
"""

import re
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "protocol-testing"
TREES = {"quic": MODELS / "quic", "apt": MODELS / "apt/apt_protocols/quic"}
SIDES = ["server", "client"]
WRONG_EXPONENT = [f"quic_{side}_test_tp_error" for side in SIDES]
TOO_MANY_IDS = [f"quic_{side}_test_tp_limit_acticoid_error" for side in SIDES]
A_STREAM_TOO_MANY = [
    "quic_server_test_max_limit_error",
    "quic_client_test_limit_max_error",
]

EXPONENTS = """\
#include <cstdlib>
#include <iostream>
typedef int cid;
const int the_cid = 1, peer = 2;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
bool allowed(int scid, unsigned long long exponent) {{{body}}}
int main() {{
    for (int id : {{the_cid, peer}})
        for (int exponent : {{0, 3, 20, 21, 255, 32787}})
            std::cout << allowed(id, exponent);
    return 0;
}}
"""

# Three proposals of the solver and the rules that they meet. last_cid_seq is 6.
NEW_IDS = """\
#include <iostream>
#include <vector>
typedef int cid;
typedef int stream_data;
struct failed {{}};
struct always {{
    bool value;
    template <class K> bool operator[](K) {{ return value; }}
}} connected = {{true}}, established_1rtt_keys = {{true}}, send_retire_cid = {{true}},
  stateless_reset__token_sent = {{false}}, stateless_reset__token_known = {{false}};
struct {{ template <class K> int operator[](K) {{ return 6; }} }} last_cid_seq;
struct {{ template <class K> int operator[](K) {{ return 0; }} }} num_queued_frames,
    max_rtp_num, queued_level;
struct {{ int operator[](int id) {{ return 3 - id; }} }} connected_to;
struct {{ unsigned addr; }} client__ep = {{1}};
struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
struct frame {{ unsigned seq_num, retire_prior_to, length; int scid, token; }};
const int the_cid = 1, peer = 2, quic_packet_type__one_rtt = 0;
const int quic_packet_type__zero_rtt = 1;
bool _generating = true, issued_zero_length_cid = false, connection_closed;
bool zero_rtt_allowed = false;
std::vector<int> made;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
void ivy_assume(bool holds, const char *) {{ if (!holds) throw failed(); }}
void ivy_assert(bool holds, const char *) {{ if (!holds) throw failed(); }}
// An identifier stands for its number of bytes, and for the draw that it comes from:
// 100 for each step in the range of a byte.
int random_stream_data(int min, int max, int length) {{
    static int draws = 0;
    return length + 100 * ((min + draws++ % (max - min + 1)) & 0xff);
}}
int bytes_to_cid(int bytes) {{ return bytes; }}
void handle(frame f, int scid, int dcid) {{
    const int e = quic_packet_type__one_rtt;
    {body}
    std::cout << f.seq_num << "/" << f.scid % 100 << " ";
    made.push_back(f.scid);
}}
// The argument says whether the peer has closed the connection. "two" asks for the
// frames of two IDs in a row instead, and says whether they are the same ID.
int main(int argc, char **argv) {{
    if (argv[1][0] == 't') {{
        for (int n = 0; n < 2; n++) handle({{40, 0, 8, 99, 5}}, the_cid, peer);
        std::cout << (made[0] == made[1] ? "same" : "another");
        return 0;
    }}
    connection_closed = argv[1][0] == 'y';
    for (int giver : {{the_cid, peer}})
        for (unsigned length : {{0, 7, 8, 9}})
            for (unsigned retire_prior_to : {{0, 1, 7, 9}})
                try {{
                    handle({{40, retire_prior_to, length, 99, 5}}, giver, 3 - giver);
                }} catch (failed) {{
                    std::cout << "-";
                }}
    return 0;
}}
"""

# Each argument is a RETIRE_CONNECTION_ID frame: its sequence number, with a minus sign
# when the tester sends it.
RETIRED = """\
#include <cstdlib>
#include <iostream>
#include <map>
namespace {test} {{
typedef int cid;
struct __tup__cid__unsigned {{ __tup__cid__unsigned(int, unsigned) {{}} }};
struct any {{
    bool value = true;
    template <class K> bool &operator[](K) {{ return value; }}
}} connected, established_1rtt_keys, cid_mapped, stateless_reset__cid_retired;
struct {{ int operator[](int id) {{ return 3 - id; }} }} connected_to;
struct {{ template <class K> int operator[](K) {{ return 0; }} }} num_queued_frames,
    queued_level, seqnum_to_cid;
struct {{ unsigned operator[](int) {{ return 9; }} }} max_seq_num;
std::map<unsigned, unsigned> count_rcid_frame;
std::map<int, unsigned long long> num_conn;
struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
struct frame__retire_connection_id {{ unsigned seq_num; }};
struct frame {{
    template <class T> struct twrap {{ twrap(const T &) {{}} }};
    template <class T> frame(int, twrap<T> *) {{}}
}};
const int the_cid = 1, peer = 2, quic_packet_type__one_rtt = 0;
bool _generating;
unsigned long long ids_retired = 0;
void ivy_assume(bool holds, const char *) {{ if (!holds) std::exit(3); }}
void ivy_assert(bool holds, const char *) {{ if (!holds) std::exit(3); }}
void enqueue_frame(int, frame, int, bool, unsigned) {{}}
void handle(const frame__retire_connection_id &f, int scid, int dcid) {{
    const int e = quic_packet_type__one_rtt;
    const unsigned seq_num = 0;
    {body}
}}
}}
using namespace {test};
int main(int argc, char **argv) {{
    for (int n = 1; n < argc; n++) {{
        int given = std::atoi(argv[n]);
        _generating = given < 0;
        const int scid = _generating ? the_cid : peer;
        handle({{(unsigned)std::abs(given)}}, scid, 3 - scid);
        std::cout << ids_retired << " ";
    }}
    return 0;
}}
"""

# The first argument is the limit that the peer announced, "-" for none. Each other one
# is a limit that the peer raised it to. After each, the harness says what the tester
# has in hand: the stream, the application's data for it, and who may use it.
STREAMS = """\
#include <cstdlib>
#include <iostream>
#include <map>
#include <string>
#include <utility>
#include <vector>
namespace {test} {{
typedef int cid;
typedef std::vector<int> stream_data;
enum stream_kind {{ unidir, bidir }};
enum role {{ role__client, role__server }};
enum quic_packet_type {{ quic_packet_type__one_rtt }};
struct __tup__cid__stream_kind : std::pair<int, int> {{
    __tup__cid__stream_kind(int id, int kind) : std::pair<int, int>(id, kind) {{}}
}};
struct __tup__cid__unsigned : std::pair<int, unsigned> {{
    __tup__cid__unsigned(int id, unsigned s) : std::pair<int, unsigned>(id, s) {{}}
}};
struct limit {{ unsigned stream_id_16; }};
struct trans_params_struct {{
    bool initial_max_stream_id_bidi__is_set = false;
    limit initial_max_stream_id_bidi__value = {{9}};
    bool initial_max_stream_id_uni__is_set = true;
    limit initial_max_stream_id_uni__value = {{9}};
}};
std::map<int, trans_params_struct> trans_params;
std::map<std::pair<int, int>, bool> max_stream_set;
std::map<std::pair<int, int>, unsigned> max_stream;
std::map<std::pair<int, unsigned>, bool> stream_seen;
const int the_cid = 1, peer = 2, client__ep = 0, server__ep = 0;
struct {{ int operator[](int id) {{ return 3 - id; }} }} connected_to;
struct {{
    bool operator[](int id) {{ return (id == the_cid) == {tester_is_client}; }}
}} is_client;
struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
bool has_stream_beyond = false;
unsigned stream_beyond = 0;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
stream_kind get_stream_kind(unsigned id) {{ return id & 2 ? unidir : bidir; }}
role get_stream_role(unsigned id) {{ return id & 1 ? role__server : role__client; }}
stream_data stream_data__empty() {{ return stream_data(); }}
void stream_data__append(stream_data &data, int byte) {{ data.push_back(byte); }}
void app_send_event(int, int, int to, unsigned s, stream_data data, int, bool end) {{
    std::cout << "data=" << s << (to == peer && data.size() && end ? " " : "? ");
}}
void take_a_stream_beyond() {{{take}}}
bool stream_id_allowed(int dcid, unsigned id, quic_packet_type e) {{{allowed}}}
}}
using namespace {test};
int main(int argc, char **argv) {{
    for (int n = 1; n < argc; n++) {{
        std::string text = argv[n];
        if (n > 1) {{
            max_stream_set[std::make_pair(peer, (int)bidir)] = true;
            max_stream[std::make_pair(peer, (int)bidir)] = std::stoul(text);
        }} else if (text != "-") {{
            trans_params[peer].initial_max_stream_id_bidi__is_set = true;
            trans_params[peer].initial_max_stream_id_bidi__value = {{
                (unsigned)std::stoul(text)}};
        }}
        // The tester's own limit is a trap.
        trans_params[the_cid].initial_max_stream_id_bidi__is_set = true;
        take_a_stream_beyond();
        if (!has_stream_beyond) {{
            std::cout << "none\\n";
            continue;
        }}
        std::cout << stream_beyond;
        for (int to : {{peer, the_cid}})
            for (int step : {{-4, 0, 4}})
                if ((int)stream_beyond + step >= 0 && stream_beyond + step < 65536)
                    std::cout << (step == -4 ? " " : "") << stream_id_allowed(
                        to, stream_beyond + step, quic_packet_type__one_rtt);
                else std::cout << (step == -4 ? " -" : "-");
        std::cout << "\\n";
    }}
    return 0;
}}
"""

# An argument is a packet of the tester, <number>=<frame>[,<frame>].., or the peer's
# acknowledgement of one, a<number>. A frame is a kind and a number: i for a new
# connection ID, s for a stream, p for a ping. After each argument the harness says
# whether the peer has read too much.
READ = """\
#include <cstdlib>
#include <iostream>
#include <map>
#include <string>
#include <tuple>
#include <utility>
#include <vector>
namespace {test} {{
typedef int cid;
enum quic_packet_type {{ quic_packet_type__initial, quic_packet_type__one_rtt }};
struct frame__stream {{ unsigned id; }};
struct frame__new_connection_id {{ unsigned seq_num; }};
struct frame {{
    int tag;
    unsigned number;
    template <class T> static T unwrap(const frame &f) {{ return T{{f.number}}; }}
}};
typedef std::vector<frame> frame__arr;
unsigned long long frame__arr__begin(const frame__arr &) {{ return 0; }}
unsigned long long frame__arr__end(const frame__arr &a) {{ return a.size(); }}
frame frame__arr__value(const frame__arr &a, unsigned long long i) {{ return a[i]; }}
unsigned long long frame__idx__next(unsigned long long i) {{ return i + 1; }}
typedef std::tuple<int, int, unsigned> __tup__cid__quic_packet_type__unsigned;
typedef std::pair<int, int> __tup__cid__quic_packet_type;
typedef std::pair<int, unsigned> __tup__cid__unsigned;
typedef std::tuple<int, unsigned, unsigned> __tup__cid__unsigned__unsigned;
struct limit {{ unsigned long long stream_pos_32; }};
struct parameters {{
    bool active_connection_id_limit__is_set;
    limit active_connection_id_limit__value;
}};
const int the_cid = 1, peer = 2;
std::map<int, parameters> trans_params;
struct {{ int operator[](int id) {{ return 3 - id; }} }} connected_to;
std::map<__tup__cid__quic_packet_type__unsigned, bool> acked_pkt;
std::map<__tup__cid__quic_packet_type, unsigned> last_pkt_num;
std::map<__tup__cid__unsigned__unsigned, bool> stream_was_in;
std::map<__tup__cid__unsigned, bool> id_was_sent;
std::map<__tup__cid__unsigned, unsigned> packet_with_id;
std::map<int, unsigned> last_cid_seq;
unsigned long long ids_retired = 0;
bool has_stream_beyond = true;
unsigned stream_beyond = 400;
struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
int ___ivy_choose(int, const char *, int) {{ return 1; }}
{actions}
}}
using namespace {test};
int main(int argc, char **argv) {{
    for (int n = 1; n < argc; n++) {{
        std::string text = argv[n];
        if (text[0] == 'a') {{
            const unsigned number = std::atoi(text.c_str() + 1);
            acked_pkt[std::make_tuple(
                the_cid, (int)quic_packet_type__one_rtt, number)] = true;
        }} else {{
            const unsigned number = std::atoi(text.c_str());
            frame__arr payload;
            for (size_t at = text.find('='); at != std::string::npos;
                 at = text.find(',', at + 1)) {{
                const unsigned id = std::atoi(text.c_str() + at + 2);
                const char kind = text[at + 1];
                if (kind == 'i') last_cid_seq[the_cid] = id;
                payload.push_back({{kind == '{kind}' ? {tag} : -1, id}});
            }}
            const int level = quic_packet_type__one_rtt;
            last_pkt_num[std::make_pair(the_cid, level)] = number;
            {note}(payload, number);
        }}
        std::cout << {read}();
    }}
    return 0;
}}
"""

PRELUDE = r"""
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <string>
#include <vector>
typedef __int128_t int128_t;
typedef __uint128_t uint128_t;
namespace hash_space {
template <class K, class V> struct hash_map : std::map<K, V> {};
}
std::ostream &__ivy_out = std::cout;
struct deser_err {};
struct cid { int128_t val; };
"""

# Read each identifier as from a packet of a new run, take the one that the tests
# announce, and write it in the same length.
NEXT_IDS = r"""
cid inc_cid(cid c, unsigned long long inc) { cid res; BODY return res; }
int main(int argc, char **argv) {
    for (int n = 1; n < argc; n++) {
        std::string text = argv[n];
        std::vector<char> bytes;
        for (size_t i = 0; i < text.size(); i += 2)
            bytes.push_back(strtoul(text.substr(i, 2).c_str(), 0, 16));
        quic_forget_cids();
        cid given;
        given.val = quic_cid_from_bytes(bytes);
        cid next = inc_cid(given, 1);
        for (unsigned char byte : quic_cid_to_bytes(next.val, bytes.size()))
            printf("%02x", byte);
        printf("\n");
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def emitted(tmp_path_factory):
    """Return the generated C++ of the six tests, by name."""
    workdir = tmp_path_factory.mktemp("emitted")
    tests = (*WRONG_EXPONENT, *TOO_MANY_IDS, *A_STREAM_TOO_MANY)
    return emit_quic_tests(workdir, *tests)


def allowed_exponents(emitted, test, workdir):
    """Say which exponents a test allows, the tester's six and then the peer's."""
    body = braced_body(emitted[test], f"bool {test}::ack_delay_exponent_allowed(")
    source = EXPONENTS.format(body=body)
    return compile_and_run(source, workdir, flags=("-std=c++11",))


def handler(emitted, test, frame):
    """Give the generated C++ that handles one kind of frame."""
    # The compiler gives some actions a second name, not the same ones each time.
    text = emitted[test].replace("::ext__frame__", "::frame__")
    start = text.rindex(f"void {test}::frame__{frame}__handle(")
    return braced_body(text[start:], "").replace("ext__", "")


@pytest.mark.parametrize("test", WRONG_EXPONENT)
def test_the_tester_alone_may_announce_an_exponent_above_20(emitted, tmp_path, test):
    """The tested program still may not, in the same test."""
    assert allowed_exponents(emitted, test, tmp_path) == "111111" + "111000"


@pytest.mark.parametrize("test", TOO_MANY_IDS)
def test_another_test_allows_no_exponent_above_20(emitted, tmp_path, test):
    """Neither to the tester nor to the tested program."""
    assert allowed_exponents(emitted, test, tmp_path) == "111000" + "111000"


@pytest.mark.parametrize("test", TOO_MANY_IDS)
def test_each_new_connection_id_of_the_tester_is_well_formed(emitted, tmp_path, test):
    """So a peer can object to their number only.

    The tester gives its own IDs, retires none, and writes 8 bytes into a frame that
    says 8. Each frame has the next sequence number: the last one was 6. After the
    peer's close there is no frame.
    """
    body = handler(emitted, test, "new_connection_id")
    rules = body[: body.index("cid_mapped[")] + "}"
    source = NEW_IDS.format(body=rules)
    # 4 lengths by 4 values of Retire Prior To, from the tester and then from the peer
    for closed, expected in (("no", "-" * 8 + "7/8 " + "-" * 23), ("yes", "-" * 32)):
        said = compile_and_run(source, tmp_path, [closed], ("-std=c++11",))
        assert said == expected
    # A peer may close for an old ID that comes with a new number [rfc9000:19.15].
    said = compile_and_run(source, tmp_path, ["two"], ("-std=c++11",))
    assert said == "7/8 7/8 another"


@pytest.mark.parametrize("test", TOO_MANY_IDS)
def test_each_id_that_the_peer_retires_counts_once(emitted, tmp_path, test):
    """A frame that comes again retires nothing, and neither does the tester's own."""
    body = handler(emitted, test, "retire_connection_id")
    source = RETIRED.format(test=test, body=body)
    frames = ["1", "1", "2", "-3", "4", "2"]
    said = compile_and_run(source, tmp_path, frames, flags=("-std=c++11",))
    assert said.split() == ["1", "1", "2", "2", "3", "3"]


def streams(emitted, test, workdir, limits):
    """Say what the tester has in hand after each of the peer's limits."""
    bodies = []
    for anchor in ("void {}::take_a_stream_beyond(", "bool {}::stream_id_allowed("):
        body = braced_body(emitted[test], anchor.format(test))
        # The compiler fills every field of a new record. The harness knows only two.
        body = re.sub(r"loc__tp\.\S+ = \(.*?\)___ivy_choose\(.*?\);", "", body)
        bodies.append(body.replace("ext__", ""))
    source = STREAMS.format(
        test=test,
        tester_is_client="true" if test in A_STREAM_TOO_MANY[:1] else "false",
        take=bodies[0],
        allowed=bodies[1],
    )
    said = compile_and_run(source, workdir, limits, flags=("-std=c++11",))
    return said.splitlines()


@pytest.mark.parametrize("test", A_STREAM_TOO_MANY)
def test_the_tester_takes_the_first_stream_beyond_the_limit(emitted, tmp_path, test):
    """The limit counts streams [rfc9000:4.6], and none are allowed when it is absent.

    The tester may open that stream and the ones below, not the next one. The peer may
    not send on it before the tester did.
    """
    own = 0 if test in A_STREAM_TOO_MANY[:1] else 1
    for limit in ("-", "0", "1", "2", "100", "16383"):
        count = 0 if limit == "-" else int(limit)
        first = 4 * count + own
        below = "1" if count else "-"
        above = "0" if count < 16383 else "-"
        others = ("0" if count else "-") + "0" + above
        said = streams(emitted, test, tmp_path, [limit])
        assert said == [f"data={first} {first} {below}1{above} {others}"], limit
    for limit in ("16384", "65535"):
        assert streams(emitted, test, tmp_path, [limit]) == ["none"]


@pytest.mark.parametrize("test", A_STREAM_TOO_MANY)
def test_a_raised_limit_moves_the_stream_that_is_too_many(emitted, tmp_path, test):
    """A lower limit changes nothing [rfc9000:19.11], and the data come once each.

    With a limit so high that no number is left, the tester keeps no stream: the old
    one is allowed by then.
    """
    own = 0 if test in A_STREAM_TOO_MANY[:1] else 1
    said = streams(emitted, test, tmp_path, ["100", "100", "7", "101", "150", "16384"])
    first, second, third = (str(4 * count + own) for count in (100, 101, 150))
    may = "110 000"
    assert said == [
        f"data={first} {first} {may}",
        f"{first} {may}",
        f"{first} {may}",
        f"data={second} {second} {may}",
        f"data={third} {third} {may}",
        "none",
    ]


def test_another_test_opens_no_stream_of_its_own_as_a_server(emitted, tmp_path):
    """There, the tester only answers on the streams of the client."""
    answers = {}
    for test in (A_STREAM_TOO_MANY[1], TOO_MANY_IDS[1]):
        body = braced_body(emitted[test], f"bool {test}::opens_its_own_stream(")
        source = (
            "#include <iostream>\n"
            "int ___ivy_choose(int, const char *, int) { return 1; }\n"
            "bool has_stream_beyond; unsigned stream_beyond = 401;\n"
            f"bool may(unsigned id) {{{body}}}\n"
            "int main() {\n"
            "    for (bool has : {false, true}) {\n"
            "        has_stream_beyond = has;\n"
            "        for (unsigned id : {397, 400, 401, 405}) std::cout << may(id);\n"
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        answers[test] = compile_and_run(source, tmp_path, flags=("-std=c++11",))
    assert list(answers.values()) == ["00000010", "00000000"]


def what_the_peer_read(emitted, test, workdir, steps):
    """Say after each step whether the peer has read too much."""
    if test in TOO_MANY_IDS:
        kind, note, read = "i", "note_the_ids", "peer_read_too_many_ids"
        others = [("unsigned long long", "ids_that_the_peer_takes")]
    else:
        kind, note, read = "s", "note_the_streams", "peer_read_the_stream_beyond"
        others = []
    actions = []
    for given, name in [*others, ("void", note), ("bool", read)]:
        # An action that the solver may call has a second function, which calls it.
        exported = f"{given} {test}::ext__{name}("
        plain = f"{given} {test}::{name}("
        anchor = exported if exported in emitted[test] else plain
        parameters = ""
        if name == note:
            parameters = "const frame__arr &payload, unsigned number"
        body = braced_body(emitted[test], anchor).replace("ext__", "")
        actions.append(f"{given} {name}({parameters}) {{{body}}}")
    [tag] = set(re.findall(r"\.tag == (\d+)", actions[-2]))
    source = READ.format(
        test=test, actions="\n".join(actions), kind=kind, tag=tag, note=note, read=read
    )
    flags = ("-std=c++11", "-Wno-parentheses-equality")
    return compile_and_run(source, workdir, steps, flags=flags)


@pytest.mark.parametrize("test", TOO_MANY_IDS)
def test_the_peer_has_read_an_id_when_it_acknowledged_the_packet(
    emitted, tmp_path, test
):
    """It takes two here, and it has the one of the handshake.

    Each ID counts once, by the last packet that held it. Other frames are no IDs.
    """
    for steps, said in (
        ("4=i1 5=p1,i2 6=i3 a4 a5", "00001"),
        ("4=i1 5=i2 a5 a6 a4", "00001"),
        ("4=i1,i2 a4", "01"),
        ("4=i1 5=i2 7=i2 a4 a5 a7", "000001"),
        ("4=i1 5=i1 a4 a5", "0000"),
        ("4=p1,s2 5=s1,p2 a4 a5", "0000"),
    ):
        assert what_the_peer_read(emitted, test, tmp_path, steps.split()) == said, steps


@pytest.mark.parametrize("test", A_STREAM_TOO_MANY)
def test_the_peer_has_read_the_stream_when_it_acknowledged_a_packet(
    emitted, tmp_path, test
):
    """One of those that held it, whichever. 400 is the stream beyond the limit."""
    for steps, said in (
        ("4=s0 5=p1,s400 6=s396 a4 a6 a5", "000001"),
        ("0=s400 1=s400 a1", "001"),
        ("0=s400 1=p1 a1 a0", "0001"),
        ("4=i400,p400 5=s404 a4 a5", "0000"),
    ):
        assert what_the_peer_read(emitted, test, tmp_path, steps.split()) == said, steps


@pytest.mark.parametrize("test", [*TOO_MANY_IDS, *A_STREAM_TOO_MANY])
def test_no_loop_runs_over_every_packet_number(emitted, test):
    """The compiler makes one for a relation whose first argument is no connection.

    Such a tester never gets past its own start.
    """
    assert "< 4294967296;" not in emitted[test]


def named_as_the_attack_model_does(text):
    """Give a shared file of the QUIC model the names of the attack model."""
    text = re.sub(r"\bframe\.(\w+)", r"quic_frame.\1", text)
    text = text.replace("pkt:quic_packet)", "pkt:packet.quic_packet)")
    text = text.replace("call app_send_event(", "call quic_app_send_event(")
    # Its handlers also say where the packet comes from.
    return re.sub(
        r"^((?:before|after) quic_frame\.\w+\.handle\(.*,seq_num:pkt_num)\)",
        r"\1, src:ip.endpoint)",
        text,
        flags=re.M,
    )


def test_the_attack_model_has_the_names_that_its_two_files_use():
    """Else a rule there would belong to no action."""
    tree = TREES["apt"]
    folder = tree / "quic_entities_behavior"
    names = ("more_ids_than_the_peer_takes", "stream_beyond_the_peers_limit")
    others = "\n".join(
        path.read_text()
        for path in folder.glob("*.ivy")
        if path.stem.removeprefix("ivy_quic_") not in names
    )
    application = (tree / "quic_stack/quic_application.ivy").read_text()
    assert "action quic_app_send_event(" in application
    for name in names:
        rules = re.findall(
            r"^(?:before|after) (quic_frame\.\w+\.handle\(.*\)) \{$",
            (folder / f"ivy_quic_{name}.ivy").read_text(),
            flags=re.M,
        )
        assert rules
        for rule in rules:
            assert f"\nbefore {rule} {{\n" in others


def test_both_models_open_the_same_stream():
    """Read as text: the attack model's tests do not compile."""
    name = "quic_entities_behavior/ivy_quic_stream_beyond_the_peers_limit.ivy"
    shared = (TREES["quic"] / name).read_text()
    assert (TREES["apt"] / name).read_text() == named_as_the_attack_model_does(shared)
    # The tester looks for its stream at each packet of the peer, once it can use one,
    # and notes what each of its own packets holds.
    hook = """
        if ~_generating & connected(the_cid) & established_1rtt_keys(the_cid)
           & ~connection_closed {
            call take_a_stream_beyond
        };
        if _generating & pkt.ptype = quic_packet_type.one_rtt {
            call note_the_streams(pkt.payload,pkt.seq_num)
        }
    """
    assert braced_body(shared, "after packet_event(").split() == hook.split()
    # The rule binds the tester's frames only.
    rule = "if _generating { require has_stream_beyond & f.id = stream_beyond; }"
    body = braced_body(shared, "before frame.stream.handle(")
    assert body.split() == rule.split()
    for tree in TREES.values():
        behaviour = tree / "quic_entities_behavior/ivy_quic_server_behavior.ivy"
        rule = "= bidir | opens_its_own_stream(f.id);"
        assert behaviour.read_text().count(rule) == 1
        for test in A_STREAM_TOO_MANY:
            folder = f"quic_tests/{test.split('_')[1]}_tests"
            text = (tree / folder / f"{test}.ivy").read_text()
            assert "\ninclude ivy_quic_stream_beyond_the_peers_limit\n" in text
            # The application of the tester opens no other stream.
            assert "\nexport client_send_event\n" not in text


def test_both_models_give_the_same_connection_ids():
    """Read as text: the attack model's tests do not compile."""
    name = "quic_entities_behavior/ivy_quic_more_ids_than_the_peer_takes.ivy"
    shared = (TREES["quic"] / name).read_text()
    assert (TREES["apt"] / name).read_text() == named_as_the_attack_model_does(shared)
    hook = """
        if _generating & pkt.ptype = quic_packet_type.one_rtt {
            call note_the_ids(pkt.payload,pkt.seq_num)
        }
    """
    assert braced_body(shared, "after packet_event(").split() == hook.split()
    for test in TOO_MANY_IDS:
        folder = f"quic_tests/{test.split('_')[1]}_tests"
        for tree in TREES.values():
            text = (tree / folder / f"{test}.ivy").read_text()
            assert "\nexport frame.new_connection_id.handle\n" in text
            if test in TOO_MANY_IDS[:1]:
                # On a new path a server goes to one of the new IDs.
                address = braced_body(text, "before packet_event(")
                rule = """
                    if _generating & ~version_negociated {
                        require src = client.ep;
                    }
                """
                assert address.split() == rule.split()


@pytest.mark.parametrize("tree", TREES)
def test_only_the_two_tests_loosen_the_rule(tree):
    """And they announce such a value, each for its own side."""
    loosening = {}
    for path in (TREES[tree]).rglob("*.ivy"):
        text = path.read_text()
        if "after ack_delay_exponent_allowed(" in text:
            loosening[path.stem] = text
    assert sorted(loosening) == sorted(WRONG_EXPONENT)
    for text in loosening.values():
        body = braced_body(text, "after ack_delay_exponent_allowed(")
        assert body.strip() == "ok := ok | scid = the_cid"
        parameters = braced_body(text, "action make_transport_parameters ")
        assert "acl_del.exponent_8 := greater_microseconds(20);" in parameters
        assert "parameters.append(acl_del);" in parameters
    packet = (TREES[tree] / "quic_stack/quic_packet.ivy").read_text()
    # The tester must not decode by a value that no peer accepts.
    kept = """
        if ack_delay_exponent.is_set(trans_params(scid)) {
            var exponent := ack_delay_exponent.value(trans_params(scid)).exponent_8;
            require ack_delay_exponent_allowed(scid,exponent);
            # An invalid one decodes nothing
            if exponent <= 20 {
                ack_delay_exponent_tp := exponent;
                call show_ack_delay_exponent(ack_delay_exponent_tp);
            }
        }
    """
    assert " ".join(packet.split()).count(" ".join(kept.split())) == 1


@pytest.mark.parametrize("tree", TREES)
def test_the_announced_identifier_never_matches(tree, tmp_path):
    """It has the same length as the right one, from 1 to 20 bytes."""
    engine = (ROOT / "ivy/ivy_to_cpp.py").read_text()
    start = engine.index("struct ivy_ser_128 {")
    classes = engine[start : engine.index("struct ivy_socket_deser_128", start)]
    header = f'\n#include "{TREES[tree]}/quic_utils/quic_ser_deser.h"\n'
    action = (TREES[tree] / "quic_stack/quic_packet_vn.ivy").read_text()
    body = braced_body(action, "action inc_cid(")
    code = body.replace("<<<", "").replace(">>>", "")
    source = PRELUDE + classes.replace("\\\\", "\\") + header
    source += NEXT_IDS.replace("BODY", code)
    given = [
        text * length if len(text) == 2 else text[: 2 * length]
        for length in range(1, 21)
        for text in ("00", "ff", "7f", "80", bytes(range(1, 21)).hex())
    ]
    said = compile_and_run(source, tmp_path, given, flags=("-std=c++11", "-w"))
    announced = said.splitlines()
    assert len(announced) == len(given)
    for right, wrong in zip(given, announced):
        assert len(wrong) == len(right) and wrong != right


@pytest.mark.parametrize("tree", TREES)
def test_every_identifier_of_the_two_tests_is_a_wrong_one(tree):
    """A client announces one of its own. A server also has the client's first one."""
    for side, names in (
        ("client", ["the_cid"]),
        ("server", ["the_cid", "client_initial_dcid"]),
    ):
        name = f"ivy_quic_{side}_standard_inv_cid_tp"
        text = (TREES[tree] / f"quic_config/{name}.ivy").read_text()
        given = re.findall(r"^    \w+\.[sd]cid := (.*?);", text, re.M)
        assert given == [f"inc_cid({name},1)" for name in names]
        # The tester plays the other side than the one that the test names.
        tested = {"client": "server", "server": "client"}[side]
        path = f"quic_tests/{tested}_tests/quic_{tested}_test_tp_inv_cid.ivy"
        assert f"\ninclude {name}\n" in (TREES[tree] / path).read_text()
