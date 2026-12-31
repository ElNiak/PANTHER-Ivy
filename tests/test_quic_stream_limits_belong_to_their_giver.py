"""Whose streams a MAX_STREAMS frame limits, and which ones the tester may stop.

An endpoint limits the streams that its peer opens. The first limits come with its
transport parameters, and a MAX_STREAMS frame that it sends raises one of them: "A
MAX_STREAMS frame with a type of 0x12 applies to bidirectional streams, and a
MAX_STREAMS frame with a type of 0x13 applies to unidirectional streams."
[rfc9000:19.11] The number in it is a count: "Only streams with a stream ID less than
"(max_streams * 4 + first_stream_id_of_type)" can be opened" [rfc9000:4.6].

The tester's own STOP_SENDING frame keeps to the streams that exist or that it may open,
as the one of its peer does. One test names another stream, to provoke an error.

A limit on all data that is lower than an earlier one is no fault of the peer either,
in no test: the models are searched for a rule that asks it to rise.

``quic_server_test_max``, whose tester is a client, ``quic_client_test_max``, whose
tester is a server, and ``quic_server_test_stop_sending_error``, which names the other
stream, are emitted to C++ as the tester's compile step assembles them. So is
``quic_server_test_retry_reuse_key``, which has rules of its own for a server's frames.
The actions of the frames run in the harness of
``test_quic_early_frames_of_a_client.py``. The bytes of a frame come from the packet
writer of each model tree and go through the reader of the same tree. The attack model's
rules are read as text, since no test of theirs compiles.

What a run against a live peer does is not tested here.
"""

import re
import subprocess

import pytest

from . import test_quic_connection_ids_keep_every_byte as packets
from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests
from .test_quic_early_frames_of_a_client import CLIENT as PEER
from .test_quic_early_frames_of_a_client import FINISHED, LEVELS
from .test_quic_early_frames_of_a_client import SERVER as TESTER
from .test_quic_early_frames_of_a_client import build_world
from .test_quic_stream_limits_stop_at_their_maximum import varint

pytestmark = pytest.mark.unit

OF_A_SERVER, OF_A_CLIENT = "quic_server_test_max", "quic_client_test_max"
OF_AN_ERROR = "quic_server_test_stop_sending_error"
OF_TWO_CLIENTS = "quic_server_test_retry_reuse_key"
FRAMES = ["max_streams", "max_streams_bidi", "stop_sending", "max_data"]
UNI, BIDI = 0, 1
KINDS = {"max_streams": BIDI, "max_streams_bidi": UNI}
# The largest count that the tester keeps
MOST = 65535
MODELS = packets.MODELS
FRAME_FILES = [
    "quic/quic_stack/quic_frame.ivy",
    "apt/apt_protocols/quic/quic_stack/quic_frame.ivy",
    "apt/apt_lifecycle/quic_apt_lifecycle/malicious_quic_frame.ivy",
]
MODEL_FOLDERS = ["quic", "apt/apt_protocols/quic"]


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """Return the function that runs frames in a row, for each of the tests."""
    emitted = emit_quic_tests(
        tmp_path_factory.mktemp("emitted"),
        OF_A_SERVER,
        OF_A_CLIENT,
        OF_AN_ERROR,
        OF_TWO_CLIENTS,
    )
    return {
        test: build_world(text, test, FRAMES, tmp_path_factory.mktemp("limits"))
        for test, text in emitted.items()
    }


@pytest.fixture(params=[OF_A_SERVER, OF_A_CLIENT], ids=["client", "server"])
def side(request, worlds):
    """Give the tester as a client, then as a server."""
    return Side(worlds[request.param], tester_is_client=request.param == OF_A_SERVER)


class Side:
    """The two ends of a connection whose handshake is finished."""

    def __init__(self, play, tester_is_client):
        """Keep who opens which streams."""
        self.client, self.server = (
            (TESTER, PEER) if tester_is_client else (PEER, TESTER)
        )
        self.play = play
        self.world = ["tester_is_client=1"] * tester_is_client + [FINISHED]

    def stream(self, opener, kind, number):
        """Give the ID of the stream with this number, from 0 on [rfc9000:2.1]."""
        return 4 * number + (opener == self.server) + 2 * (kind == UNI)

    def run(self, *steps):
        """Run the steps in this world."""
        return self.play(*self.world, *steps)

    def may_open(self, opener, kind, number):
        """Ask whether a stream may be opened toward the other end."""
        limits = PEER if opener == TESTER else TESTER
        return f"may_open={limits},{self.stream(opener, kind, number)}"


def limit(giver, kind, count):
    """Let an end state a limit in its transport parameters."""
    return f"limit={giver},{kind},{count}"


def frame(sender, name, *fields):
    """Put a frame into a 1-RTT packet of one of the two ends."""
    own, to = (1, PEER) if sender == TESTER else (0, TESTER)
    values = [own, sender, LEVELS["one_rtt"], to, *fields]
    return f"{name}=" + ",".join(map(str, values))


ENDS = {"peer": (PEER, TESTER), "tester": (TESTER, PEER)}


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("giver, opener", ENDS.values(), ids=ENDS)
def test_a_frame_raises_the_limit_that_its_sender_gives(side, giver, opener, name):
    """It is a count: with 8, the stream with the number 7 is the last one."""
    kind = KINDS[name]
    asked = [side.may_open(opener, kind, number) for number in (1, 2, 7, 8)]
    first = limit(giver, kind, 2)
    assert side.run(first, *asked) == ["1", "0", "0", "0"]
    assert side.run(first, frame(giver, name, 8), *asked) == [
        "ordinary",
        "1",
        "1",
        "1",
        "0",
    ]


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("giver, opener", ENDS.values(), ids=ENDS)
def test_a_frame_raises_no_other_limit(side, giver, opener, name):
    """Neither the one for its sender's own streams nor the one of the other kind."""
    kind, other = KINDS[name], 1 - KINDS[name]
    first = [limit(end, k, 2) for end in (giver, opener) for k in (UNI, BIDI)]
    asked = [
        side.may_open(giver, kind, 2),
        side.may_open(giver, other, 2),
        side.may_open(opener, other, 2),
    ]
    assert side.run(*first, frame(giver, name, 8), *asked) == [
        "ordinary",
        "0",
        "0",
        "0",
    ]


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("giver, opener", ENDS.values(), ids=ENDS)
def test_a_lower_limit_changes_nothing(side, giver, opener, name):
    """It may be lower than an earlier frame's or than the first limit.

    "MAX_STREAMS frames that do not increase the stream limit MUST be ignored."
    [rfc9000:19.11]
    """
    kind = KINDS[name]
    last, beyond = (side.may_open(opener, kind, number) for number in (7, 8))
    lower = [frame(giver, name, count) for count in (0, 3, 8)]
    kept = ["ordinary", "ordinary", "ordinary", "1", "0"]
    assert side.run(limit(giver, kind, 8), *lower, last, beyond) == kept
    raised = [limit(giver, kind, 2), frame(giver, name, 8)]
    assert side.run(*raised, *lower, last, beyond) == ["ordinary", *kept]


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("count", [MOST, MOST + 1, MOST + 6, 2**32 - 1])
def test_a_limit_stops_at_the_largest_number_of_16_bits(side, name, count):
    """The solver sees the last 16 bits only, and 65536 would be 0 for it.

    The reader of the frame stops at 4294967295.
    """
    kind = KINDS[name]
    raised = f"raised={PEER},{kind}"
    steps = [limit(PEER, kind, 2), frame(PEER, name, count), raised]
    assert side.run(*steps, frame(PEER, name, 9), raised) == [
        "ordinary",
        str(MOST),
        "ordinary",
        str(MOST),
    ]


def test_a_lower_limit_on_all_data_is_no_fault(side):
    """The highest one stays, whichever side the peer is.

    "Once a receiver advertises a limit for the connection or a stream, it is not an
    error to advertise a smaller limit, but the smaller limit has no effect."
    [rfc9000:4.1]
    """
    credit = f"credit={PEER}"
    first, lower, same, higher = (
        frame(PEER, "max_data", most) for most in (5000, 4000, 5000, 6000)
    )
    assert side.run(first, lower, credit, same, lower, credit, higher, credit) == [
        "ordinary",
        "ordinary",
        "5000",
        "ordinary",
        "ordinary",
        "5000",
        "ordinary",
        "6000",
    ]


def test_a_test_with_rules_of_its_own_takes_a_lower_limit_too(worlds):
    """Its tester plays two clients, and the server may lower its limit."""
    client = Side(worlds[OF_TWO_CLIENTS], tester_is_client=True)
    first, lower = (frame(PEER, "max_data", most) for most in (5000, 4000))
    assert client.run(first, lower, f"credit={PEER}") == [
        "ordinary",
        "ordinary",
        "5000",
    ]


# The tester's own STOP_SENDING. Both tests ask for stream 4, the client's second one.


def test_the_tester_stops_only_a_stream_that_it_may_open(worlds):
    """As a client, once the server allows two streams, in either way."""
    client = Side(worlds[OF_A_SERVER], tester_is_client=True)
    stop = frame(TESTER, "stop_sending", 4)
    assert client.run(stop) == ["ordinary"]  # the peer of the harness allows three
    assert client.run(limit(PEER, BIDI, 1), stop) == ["refused"]
    assert client.run(limit(PEER, BIDI, 2), stop) == ["ordinary"]
    more = frame(PEER, "max_streams", 2)
    assert client.run(limit(PEER, BIDI, 1), more, stop) == ["ordinary", "ordinary"]
    own = frame(TESTER, "max_streams", 2)
    assert client.run(limit(PEER, BIDI, 1), own, stop) == ["ordinary", "refused"]


def test_the_tester_stops_only_a_stream_that_a_client_opened(worlds):
    """As a server: an earlier frame is an error [rfc9000:19.5]."""
    server = Side(worlds[OF_A_CLIENT], tester_is_client=False)
    allowed, stop = limit(TESTER, BIDI, 200), frame(TESTER, "stop_sending", 4)
    assert server.run(allowed, stop) == ["refused"]
    assert server.run(allowed, f"opened={PEER},4", stop) == ["ordinary"]


def test_a_test_may_ask_for_a_stream_that_is_not_there(worlds):
    """Only for the tester's own frame, and only for the stream that it names."""
    client = Side(worlds[OF_A_SERVER], tester_is_client=True)
    forbidden = client.stream(PEER, BIDI, 250)
    stop = frame(TESTER, "stop_sending", forbidden)
    assert client.run(stop) == ["refused"]
    client = Side(worlds[OF_AN_ERROR], tester_is_client=True)
    assert client.run(stop) == ["ordinary"]
    assert client.run(limit(PEER, BIDI, 1), stop) == ["ordinary"]
    for other in (forbidden - 1, forbidden + 4):
        assert client.run(frame(TESTER, "stop_sending", other)) == ["refused"]
    assert client.run(frame(PEER, "stop_sending", forbidden)) == ["refused"]


@pytest.mark.parametrize("model", MODEL_FOLDERS)
def test_one_test_provokes_an_error_with_its_stop_sending(model):
    """It names a stream of the server's own that no server has opened.

    "Receiving a STOP_SENDING frame for a locally initiated stream that has not yet been
    created MUST be treated as a connection error of type STREAM_STATE_ERROR."
    [rfc9000:19.5]
    """
    folder = MODELS / model / "quic_tests"
    says_so = r"^after stop_sending_in_bad_state\("
    asking = [
        path.stem
        for path in folder.rglob("*.ivy")
        if re.search(says_so, path.read_text(), re.M)
    ]
    assert asking == ["quic_server_test_stop_sending_error"]
    text = (folder / f"server_tests/{asking[0]}.ivy").read_text()
    rule = braced_body(text, "before frame.stop_sending.handle(")
    [stream] = re.findall(r"require f\.id = (\d+);", rule)
    assert f"{{ ok := id = {stream} }}" in text
    assert int(stream) % 4 == 1  # a two-way stream of the server
    assert int(stream) // 4 >= 200


# The bytes of a frame

WRITE_AND_READ = r"""
// For each argument, <place among the frames' names>=<count>: the bytes that the
// tester sends, then the place and the count that a tester reads from them.
int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        int tag, count, head[] = {3, 1, 0, 0};
        std::sscanf(argv[i], "%d=%d", &tag, &count);
        quic_ser s;
        for (int part : head) s.set((int128_t)part);
        s.open_list(0);
        s.close_list();
        s.set((int128_t)0);
        size_t before = s.res.size();
        s.open_tag(tag, "");
        s.set((int128_t)count);
        for (size_t at = before; at < s.res.size(); at++)
            std::printf("%02x", (unsigned char)s.res[at]);
        std::vector<char> packet(s.res);
        packet.resize(packet.size() + 24);
        quic_deser d(packet);
        int128_t value;
        for (int part = 0; part < 4; part++) d.get(value);
        d.close_list();
        d.get(value);
        if (!d.open_list_elem()) return 3;
        std::printf(" %d", d.open_tag(std::vector<std::string>()));
        d.get(value);
        std::printf(" %d\n", (int)value);
    }
    return 0;
}
"""


@pytest.mark.parametrize("tree", sorted(packets.TREES))
def test_each_kind_has_its_own_type_on_the_wire(tree, tmp_path):
    """0x12 is for two-way streams and 0x13 for one-way streams [rfc9000:19.11].

    The tester reads its own bytes back as the same frame.
    """
    source = [packets.PRELUDE, packets._base_classes(), packets._natives(tree)]
    compile_and_run(
        "\n".join([*source, WRITE_AND_READ]), tmp_path, flags=("-std=c++11", "-w")
    )
    ran = subprocess.run(
        [str(tmp_path / "harness"), "10=5", "11=5", "10=300"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stderr
    written = [line.split() for line in ran.stdout.splitlines()]
    size = (len(written[0][0]) - 2) // 2
    assert written == [
        ["12" + varint(5, size), "10", "5"],
        ["13" + varint(5, size), "11", "5"],
        ["12" + varint(300, (len(written[2][0]) - 2) // 2), "10", "300"],
    ]


def test_the_frames_stand_at_these_places_among_the_names():
    """The tags of the writer and the reader count the kinds in the model's order."""
    for path in FRAME_FILES[:2]:
        objects, names = [], []
        for line in (MODELS / path).read_text().splitlines():
            indent = len(line) - len(line.lstrip())
            if found := re.match(r"\s*object (\w+) = \{", line):
                objects.append((indent, found.group(1)))
            elif re.match(r"\s*variant this of frame\b", line):
                # An object inside the frame's own one can stand before this line
                names.append([name for at, name in objects if at < indent][-1])
        assert names[10:12] == list(KINDS)


# The attack model


def test_the_attack_model_has_the_same_rules():
    """Read as text. The attacker's own STOP_SENDING stays free."""
    texts = [(MODELS / path).read_text() for path in FRAME_FILES]
    action = r"^action raise_stream_limit\(.*?^\}$"
    rule, copy = (re.findall(action, text, re.M | re.S) for text in texts[:2])
    assert len(rule) == 1
    assert copy == rule
    for text in texts:
        assert re.findall(r"^\s*call raise_stream_limit\((.*?)\);", text, re.M) == [
            "scid,bidir,f.id",
            "scid,unidir,f.id",
        ]
    # Only that action sets a limit
    sets = [re.findall(r"^\s*max_stream\((.*?)\) :=", text, re.M) for text in texts]
    assert sets == [["giver,kind"], ["giver,kind"], []]
    bound = "if ~(_generating & stop_sending_in_bad_state(f.id)) {"
    assert [text.count(bound) for text in texts] == [1, 1, 0]


def _code(path):
    """Read a model without its comments."""
    return re.sub(r"#.*", "", (MODELS / path).read_text(errors="replace"))


def test_the_attack_model_asks_the_same_of_a_stream():
    """Read as text: the limit is the one of the stream's own kind."""
    action = r"^action stream_id_allowed\(.*?^\}$"
    rule, copy = (
        [line.split() for line in found.splitlines() if line.strip()]
        for path in FRAME_FILES[:2]
        for found in re.findall(action, _code(path), re.M | re.S)
    )
    assert ["ok", ":="] == rule[1][:2]
    assert copy == rule


@pytest.mark.parametrize("model", MODEL_FOLDERS)
def test_a_client_stops_stream_4_or_the_one_that_a_test_names(model):
    """Read as text, for both models."""
    path = f"{model}/quic_entities_behavior/ivy_quic_client_behavior.ivy"
    code = _code(path)
    [start] = re.findall(r"^before \w+\.stop_sending\.handle\(", code, re.M)
    rule = braced_body(code, start)
    assert re.findall(r"require (f\.id .*);", rule) == [
        "f.id = 4 | stop_sending_in_bad_state(f.id)"
    ]


def test_no_model_asks_the_peers_data_limit_to_rise():
    """Only the frames' own files read the limit that they keep, in both models."""
    trees = [MODELS / "quic", MODELS / "apt"]
    paths = [path.relative_to(MODELS) for tree in trees for path in tree.rglob("*.ivy")]
    assert len(paths) > 100
    kept = re.compile(r"max_data_(val|set)")
    readers = [str(path) for path in paths if kept.search(_code(path))]
    assert sorted(readers) == sorted(FRAME_FILES)


@pytest.mark.parametrize("path", FRAME_FILES)
def test_the_kept_data_limit_does_not_fall(path):
    """Read as text: one place writes it, and only a higher one."""
    code = _code(path)
    lines = [line.strip() for line in code.splitlines() if line.strip()]
    [at] = [i for i, line in enumerate(lines) if re.match(r"max_data_val\(.*:=", line)]
    assert lines[at - 2 : at + 1] == [
        "if ~max_data_set(scid) | f.pos > max_data_val(scid) {",
        "max_data_set(scid) := true;",
        "max_data_val(scid) := f.pos;",
    ]
    asks = re.compile(r"(require|assert|assume)\b.*max_data_(val|set)")
    assert [line for line in lines if asks.match(line)] == []
