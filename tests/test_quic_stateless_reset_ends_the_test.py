"""A QUIC tester stops as inconclusive when the tested program resets the connection.

A program that lost a connection answers with a stateless reset [rfc9000:10.3]: a
datagram that no key opens and that ends in a token the program issued before.
``quic_stateless_reset.ivy`` remembers the tokens and looks for them in every
packet that the tester cannot decrypt.

The model file is compiled as it is, into one small stand-in for the QUIC models
that declares what the file names. It is built with the host's ``g++`` against the
``z3`` package's library. Each case runs a few steps in it, in a process of its
own, because a reset ends the process. The lines with which the endpoint reads
each packet run in it too. In a second build the solver draws the tester's own
NEW_CONNECTION_ID frames. One test runs the decryption's own C++ on packets that
are too short for it. The others read the model files: every shim takes the file
in, and every test that waits for a silent close says so.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, build_ivy_tester, compile_and_run

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "protocol-testing"
TREES = [MODELS / "quic", MODELS / "apt/apt_protocols/quic"]
MODEL = "quic_stack/quic_stateless_reset.ivy"

STOPPED = (
    "test_inconclusive(the tested program reset the connection with a stateless "
    "reset, and the test cannot go on)"
)

# The tested program is a server with the identifier 10, and 1 is the tester's own
# one. What the models do with a frame or a packet is left out.
STAND_IN = """\
#lang ivy1.7

include collections
include order

<<< header
#include <iostream>
>>>

<<< impl
#include <map>
#include "HEADER"
>>>

type byte
interpret byte -> bv[8]
instance stream_pos : unbounded_sequence
instance stream_data : array(stream_pos,byte)
type cid
interpret cid -> longbv[1][100][20]
type cid_length
interpret cid_length -> bv[4]
type cid_seq
interpret cid_seq -> bv[16]
type pkt_num
interpret pkt_num -> bv[16]
type reset_token
RESET_TOKEN
type quic_packet_type = {initial, handshake, one_rtt}
type endpoint_id = {client, server}
object ip = {
    type endpoint
    interpret endpoint -> bv[1]
}
type case_id
interpret case_id -> bv[8]
parameter chosen : case_id = 0

object stateless_reset_token = {
    type this = struct {
        data_8 : reset_token
    }
}
type trans_params_struct
object stateless_reset_token = {
    ...
    destructor is_set(S:trans_params_struct) : bool
    destructor value(S:trans_params_struct) : stateless_reset_token
}
type quic_transport_parameters
interpret quic_transport_parameters -> bv[1]
type quic_packet = struct {
    dst_cid : cid
}
object frame = {
    object new_connection_id = {
        type this = struct {
            seq_num : cid_seq,
            scid : cid,
            token : reset_token
        }
    }
    object retire_connection_id = {
        type this = struct {
            seq_num : cid_seq
        }
    }
}

relation conn_closed(C:cid)
function connected_to(C:cid) : cid
function seqnum_to_cid(C:cid,S:cid_seq) : cid
function trans_params(C:cid) : trans_params_struct

after init {
    conn_closed(C) := false;
    connected_to(1) := 10;
    connected_to(10) := 1;
}

action packet_event(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet) = {}
action handle_client_transport_parameters(
    src:ip.endpoint,dst:ip.endpoint,scid:cid,
    tps:quic_transport_parameters,is_client_hello:bool
) = {}
object frame = {
    ...
    object new_connection_id = {
        ...
        action handle(
            f:frame.new_connection_id,scid:cid,dcid:cid,
            e:quic_packet_type,seq_num:pkt_num
        ) = {
            seqnum_to_cid(scid,f.seq_num) := f.scid;
            if _generating {
                call own_frame(f.token);
            }
        }
    }
    object retire_connection_id = {
        ...
        action handle(
            f:frame.retire_connection_id,scid:cid,dcid:cid,
            e:quic_packet_type,seq_num:pkt_num
        ) = {}
    }
}
import action undecryptable_packet_event(
    host:endpoint_id,src:ip.endpoint,dst:ip.endpoint,pkt:stream_data
)
import action went_on
import action own_frame(t:reset_token)

include quic_stateless_reset

# What the endpoint does with every packet: it takes byte 5 for a length.

individual client_initial_dcil : stream_pos

SHIM

object prot = {
PROTECTION
}

action endpoint_reads(ppkt:stream_data) = {
ENDPOINT
}

# The steps of a case.

action generating(yes:bool) = {
    <<<
        _generating = yes;
    >>>
}

# A token of 16 bytes: `first`, 14 fixed ones and `last`.

action token(first:byte,last:byte) returns (t:reset_token) = {
    <<<
        uint128_t number = first;
        for (int i = 1; i < 15; i++) number = (number << 8) | (0x90 + i);
        t.val = (int128_t)((number << 8) | last);
    >>>
}

# A datagram of `size` bytes that ends in the bytes of that token. The byte before
# the token is another one each time.

action datagram(size:stream_pos,first:byte,last:byte) returns (d:stream_data) = {
    <<<
        static unsigned char calls = 0;
        for (unsigned i = 16; i < size; i++) d.push_back(0x40 + i);
        d.back() = ++calls;
        d.push_back(first);
        for (int i = 1; i < 15; i++) d.push_back(0x90 + i);
        d.push_back(last);
    >>>
}

action server_parameters(first:byte,is_client_hello:bool) = {
    call generating(false);
    stateless_reset_token.is_set(trans_params(10)) := true;
    stateless_reset_token.data_8(stateless_reset_token.value(trans_params(10))) := token(first,0);
    var tps : quic_transport_parameters;
    call handle_client_transport_parameters(0,0,10,tps,is_client_hello);
}

action server_parameters_without_a_token = {
    call generating(false);
    stateless_reset_token.is_set(trans_params(10)) := false;
    var tps : quic_transport_parameters;
    call handle_client_transport_parameters(0,0,10,tps,false);
}

action new_id(c:cid,seq:cid_seq,first:byte) = {
    call generating(false);
    var f : frame.new_connection_id;
    f.scid := c;
    f.seq_num := seq;
    f.token := token(first,0);
    call frame.new_connection_id.handle(f,10,1,one_rtt,0);
}

action own_new_id(c:cid,seq:cid_seq,first:byte) = {
    call generating(true);
    var f : frame.new_connection_id;
    f.scid := c;
    f.seq_num := seq;
    f.token := token(first,0);
    call frame.new_connection_id.handle(f,1,10,one_rtt,0);
}

action retire(seq:cid_seq,by_the_tester:bool) = {
    call generating(by_the_tester);
    var f : frame.retire_connection_id;
    f.seq_num := seq;
    if by_the_tester {
        call frame.retire_connection_id.handle(f,1,10,one_rtt,0);
    } else {
        call frame.retire_connection_id.handle(f,10,1,one_rtt,0);
    }
}

action packet(c:cid,from_the_tester:bool) = {
    call generating(from_the_tester);
    var pkt : quic_packet;
    pkt.dst_cid := c;
    call packet_event(0,0,pkt);
}

action undecryptable(size:stream_pos,first:byte,last:byte) = {
    call generating(false);
    var pkt := datagram(size,first,last);
    call endpoint_reads(pkt);
    call undecryptable_packet_event(client,0,0,pkt);
}

action undecryptable_zeros(size:stream_pos) = {
    call generating(false);
    var pkt : stream_data;
    call undecryptable_packet_event(client,0,0,pkt.resize(size,0));
}

action step = {
CASES
    call went_on;
}

EXPORTS
"""

HANDSHAKE = "server_parameters(0xa1,false)"
SECOND = "new_id(20,1,0xb2)"

# Each case: its steps, and whether the last one ends the test.
CASES = {
    "the token of the handshake": (
        [HANDSHAKE, "packet(10,true)", "undecryptable(40,0xa1,0)"],
        True,
    ),
    "a token whose first bit is not set": (
        ["server_parameters(0x21,false)", "packet(10,true)", "undecryptable(40,0x21,0)"],
        True,
    ),
    "the token of a second identifier": (
        [SECOND, "packet(20,true)", "undecryptable(40,0xb2,0)"],
        True,
    ),
    "either token, both identifiers used": (
        [HANDSHAKE, SECOND, "packet(10,true)", "packet(20,true)", "undecryptable(40,0xa1,0)"],
        True,
    ),
    "one token for two identifiers, and the later one is used": (
        [SECOND, "new_id(21,2,0xb2)", "packet(21,true)", "undecryptable(40,0xb2,0)"],
        True,
    ),
    "the shortest reset": (
        [HANDSHAKE, "packet(10,true)", "undecryptable(21,0xa1,0)"],
        True,
    ),
    "the other identifier is retired": (
        [HANDSHAKE, SECOND, "packet(10,true)", "packet(20,true)", "retire(1,true)",
         "undecryptable(40,0xa1,0)"],
        True,
    ),
    "the tested program retires the tester's identifier with the same bytes": (
        ["own_new_id(20,1,0xc3)", SECOND, "packet(20,true)", "retire(1,false)",
         "undecryptable(40,0xb2,0)"],
        True,
    ),
    "shorter than a reset": (
        [HANDSHAKE, "packet(10,true)", "undecryptable(20,0xa1,0)"],
        False,
    ),
    "another last byte": (
        [HANDSHAKE, "packet(10,true)", "undecryptable(40,0xa1,1)"],
        False,
    ),
    "another first byte": (
        [HANDSHAKE, "packet(10,true)", "undecryptable(40,0xa2,0)"],
        False,
    ),
    "no token was issued": (["packet(10,true)", "undecryptable(40,0xa1,0)"], False),
    "a client issues none in the handshake": (
        ["server_parameters(0xa1,true)", "packet(10,true)", "undecryptable(40,0xa1,0)"],
        False,
    ),
    "the identifier was never used": (
        [HANDSHAKE, SECOND, "packet(10,true)", "undecryptable(40,0xb2,0)"],
        False,
    ),
    "only the tested program used the identifier": (
        [SECOND, "packet(20,false)", "undecryptable(40,0xb2,0)"],
        False,
    ),
    "the tester's own token": (
        ["own_new_id(20,1,0xb2)", "packet(20,true)", "undecryptable(40,0xb2,0)"],
        False,
    ),
    "the first identifier is retired": (
        [HANDSHAKE, "packet(10,true)", "retire(0,true)", "undecryptable(40,0xa1,0)"],
        False,
    ),
    "the second identifier is retired": (
        [SECOND, "packet(20,true)", "retire(1,true)", "undecryptable(40,0xb2,0)"],
        False,
    ),
    "a retired identifier is announced again": (
        [SECOND, "packet(20,true)", "retire(1,true)", SECOND, "undecryptable(40,0xb2,0)"],
        False,
    ),
    "the tested program closed the connection": (
        [HANDSHAKE, "packet(10,true)", "conn_closed(10) := true", "undecryptable(40,0xa1,0)"],
        False,
    ),
    "it closed the connection, and the token is of a second identifier": (
        [SECOND, "packet(20,true)", "conn_closed(10) := true", "undecryptable(40,0xb2,0)"],
        False,
    ),
    "two short resets after a close": (
        [HANDSHAKE, "packet(10,true)", "conn_closed(10) := true",
         "undecryptable(24,0xa1,0)", "undecryptable(24,0xa1,0)"],
        False,
    ),
    "the server's parameters have no token": (
        ["server_parameters_without_a_token", "packet(10,true)", "undecryptable_zeros(40)"],
        False,
    ),
    "the tester closed the connection": (
        [SECOND, "packet(20,true)", "conn_closed(1) := true", "undecryptable(40,0xb2,0)"],
        False,
    ),
    "the test waits for a silent close": (
        [HANDSHAKE, "packet(10,true)", "stateless_reset.silent_close_expected := true",
         "undecryptable(40,0xa1,0)"],
        False,
    ),
    "two short resets while the test waits for a silent close": (
        [HANDSHAKE, "packet(10,true)", "stateless_reset.silent_close_expected := true",
         "undecryptable(24,0xa1,0)", "undecryptable(24,0xa1,0)"],
        False,
    ),
}  # fmt: skip


PLACE = re.compile(
    r"var dcil : stream_pos := bfe\[0\]\[7\]\(ppkt\.value\(5\)\);.*?var dcid : cid := [^;]*;",
    re.DOTALL,
)


def _build(work: Path, cases: list, exports: str):
    """Build the stand-in with the model file and the steps of the cases."""
    tree = TREES[0]
    types = (tree / "quic_stack/quic_types.ivy").read_text()
    token_type = re.search(r"^interpret reset_token -> .*$", types, re.MULTILINE)
    shim = (tree / "quic_shims/quic_shim.ivy").read_text()
    protection = (tree / "quic_stack/quic_protection.ivy").read_text()
    endpoint = (tree / "quic_entities_behavior/quic_endpoint.ivy").read_text()
    conversions = re.findall(r"action \w+\(bytes:stream_data[^{]*:cid\)", protection)
    lines = []
    for number, (steps, _) in enumerate(cases):
        lines.append(f"    if chosen = {number} {{")
        for step in steps:
            lines.append(f"        {step if ':=' in step else 'call ' + step};")
        lines.append("    };")
    source = STAND_IN
    for name, text in {
        "RESET_TOKEN": token_type.group(0),
        "HEADER": str(tree / "quic_utils/quic_ser_deser.h"),
        "SHIM": _action(shim, "action cid_to_bytes(c:cid,len:cid_length)")
        + "\n"
        + _action(shim, "action bytes_to_cid(bytes:stream_data)"),
        "PROTECTION": "\n".join(_action(protection, name) for name in conversions),
        "ENDPOINT": PLACE.search(endpoint).group(0).rstrip(";"),
        "CASES\n": "\n".join(lines) + "\n",
        "EXPORTS": exports,
    }.items():
        assert source.count(name) == 1, name
        source = source.replace(name, text)
    shutil.copy(tree / MODEL, work)
    return build_ivy_tester(source, work, "resets")


def _action(text: str, head: str) -> str:
    """Return the whole text of the action that begins with ``head``."""
    start = text.index(head)
    return f"{text[start:text.index('{', start)]}{{{braced_body(text[start:], head)}}}"


@pytest.fixture(scope="module")
def run_case(tmp_path_factory):
    """Build the stand-in with every case; return a function that runs one."""
    work = tmp_path_factory.mktemp("stateless_reset")
    built = _build(work, list(CASES.values()), "export step")

    def run(name: str) -> subprocess.CompletedProcess:
        number = list(CASES).index(name)
        return built(f"chosen={number}", "iters=1", "runs=2", "seed=1")

    return run


@pytest.mark.parametrize("name", CASES)
def test_a_reset_ends_the_test_and_nothing_else_does(run_case, name):
    """A reset ends the first of two runs; without one, both runs go to their end."""
    done = run_case(name)
    lines = done.stdout.splitlines()
    assert done.returncode == 0, done.stderr[-2000:]
    if CASES[name][1]:
        assert lines[-1] == STOPPED
        assert not [line for line in lines if "went_on" in line]
        assert "test_completed" not in lines
    else:
        assert "test_inconclusive" not in done.stdout
        assert len([line for line in lines if "went_on" in line]) == 2
        assert lines[-1] == "test_completed"


# The solver draws the tester's frames, after one frame of the tested program. With
# `chosen` = 1 a test puts a token of its own into each frame. With 2 it asks for the
# program's token. `nothing` is the other step, for when no frame is possible.
OWN_FRAMES = """\
individual theirs : reset_token

after init {
    theirs := token(0xb2,0);
    call new_id(20,1,0xb2);
}

before frame.new_connection_id.handle(f:frame.new_connection_id,scid:cid,dcid:cid) {
    if _generating & chosen = 1 {
        f.token := 42;
    };
    if _generating & chosen = 2 {
        require f.token = theirs;
    }
}

export action nothing = {}
export frame.new_connection_id.handle"""


@pytest.fixture(scope="module")
def own_tokens(tmp_path_factory):
    """Build the stand-in whose frames the solver draws; return their tokens."""
    built = _build(tmp_path_factory.mktemp("own_tokens"), [], OWN_FRAMES)

    def run(*args: str) -> list:
        done = built(*args, "iters=60", "runs=1")
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.splitlines()[-1] == "test_completed"
        found = re.findall(r"^< own_frame\((-?\d+)\)$", done.stdout, re.MULTILINE)
        return [int(token) for token in found]

    return run


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_each_frame_of_the_tester_has_a_new_token(own_tokens, seed):
    """No two identifiers of the tester have one token [rfc9000:10.3.2]."""
    tokens = own_tokens(f"seed={seed}")
    assert len(set(tokens)) == len(tokens) > 10
    # Random ones from the whole range of 31 bits, not the next free numbers.
    assert min(tokens) > 1000
    assert max(tokens) > 2**29


def test_a_test_can_choose_the_token_of_its_frames(own_tokens):
    """One that sends the same token on purpose is not held up."""
    tokens = own_tokens("seed=1", "chosen=1")
    assert set(tokens) == {42} and len(tokens) > 10


def test_the_tester_does_not_issue_a_token_of_the_program(own_tokens):
    """A token names one identifier, whichever side issued it."""
    assert own_tokens("seed=1", "chosen=2") == []


# The names that the decryption's C++ uses, with a cipher that opens every packet.
DECRYPT = """\
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <map>
#include <vector>

struct ptls_aead_algorithm_t { size_t tag_size; };
struct ptls_aead_context_t { const ptls_aead_algorithm_t *algo; };
struct picotls_connection { struct { void *aead_decrypt; } crypto_context[4]; };
struct result { bool ok; std::vector<unsigned char> data; };

size_t ptls_aead_decrypt(ptls_aead_context_t *, void *, const void *, size_t size,
                         uint64_t, const void *, size_t) { return size - 16; }

int main(int argc, char **argv) {
    static const ptls_aead_algorithm_t algorithm = {16};
    static ptls_aead_context_t context = {&algorithm};
    static picotls_connection connection;
    std::map<int, picotls_connection *> cid_map;
    cid_map[1] = &connection;
    int c = 1, l = 3, seq = 0;
    std::vector<unsigned char> ad(9);
    for (int i = 1; i < argc; i++) {
        int size = atoi(argv[i]);  // Below 0: the key is not there yet.
        connection.crypto_context[3].aead_decrypt = size < 0 ? nullptr : &context;
        std::vector<unsigned char> cipher(abs(size));
        result res;
BODY
        std::cout << res.ok << " " << res.data.size() << std::endl;
    }
}
"""


def test_a_packet_without_a_checksum_or_a_key_is_undecryptable(tmp_path):
    """The shortest resets leave fewer than 16 bytes after the packet's header."""
    shim = (ROOT / "ivy/include/1.7/tls_picotls.ivy").read_text()
    block = braced_body(shim, "implement decrypt_aead(")
    code = block.split("<<< impure", 1)[1].rsplit(">>>", 1)[0].replace("`", "")
    sizes = ("0", "8", "15", "16", "17", "-17")
    said = compile_and_run(DECRYPT.replace("BODY", code), tmp_path, sizes)
    assert said.splitlines() == ["0 0", "0 0", "0 0", "1 0", "1 1", "0 0"]


def test_the_attack_models_have_the_same_file():
    """One text for the two trees."""
    assert (TREES[0] / MODEL).read_text() == (TREES[1] / MODEL).read_text()


@pytest.mark.parametrize("tree", TREES, ids=["quic", "apt"])
def test_every_shim_that_a_test_can_use_ends_the_test(tree):
    """The shims under ``todo`` are not finished, and no model includes them."""
    shims = [
        path
        for path in (tree / "quic_shims").glob("*.ivy")
        if "import action undecryptable_packet_event(" in path.read_text()
    ]
    assert len(shims) == 2
    for shim in shims:
        text = shim.read_text()
        event = text.index("\nimport action undecryptable_packet_event(")
        assert text.index("\ninclude quic_stateless_reset\n") > event, shim.name
    unfinished = {path.stem for path in (tree / "quic_shims/todo").glob("*.ivy")}
    for path in MODELS.rglob("*.ivy"):
        included = re.findall(r"^include (\w+)", path.read_text(errors="replace"), re.M)
        assert not unfinished & set(included), path


@pytest.mark.parametrize("tree", TREES, ids=["quic", "apt"])
def test_a_token_keeps_its_16_bytes(tree):
    """A frame's token and the server's parameter have the type that holds them."""
    line = r"^interpret reset_token -> longbv\[.*$"
    types = [(one / "quic_stack/quic_types.ivy").read_text() for one in TREES]
    drawn = [re.search(line, text, re.MULTILINE).group(0) for text in types]
    # The stand-ins of this file have the type of the first tree.
    assert drawn[0] == drawn[1]
    # The solver draws from a table of 2 to the power of the last number. Each frame
    # of the tester takes another value, and with a small table they run out.
    assert re.search(r"\[(\d+)\]$", drawn[0].rstrip()).group(1) == "20"
    parameters = (tree / "quic_stack/quic_transport_parameters.ivy").read_text()
    token = parameters[parameters.index("object stateless_reset_token") :]
    assert re.search(r"data_8 : (\w+)", token).group(1) == "reset_token"


@pytest.mark.parametrize("tree", TREES, ids=["quic", "apt"])
def test_each_test_that_waits_for_a_silent_close_says_so(tree):
    """These tests expect no close, so a reset after their wait is no surprise."""
    waiting, saying = set(), set()
    for path in (tree / "quic_tests").rglob("*.ivy"):
        text = path.read_text()
        if re.search(r"^ *require ~connection_closed;", text, re.MULTILINE):
            waiting.add(path.name)
        if re.search(
            r"^after init \{[^}]*^    stateless_reset\.silent_close_expected := true;",
            text,
            re.MULTILINE,
        ):
            saying.add(path.name)
    assert len(waiting) == 16
    assert saying == waiting
