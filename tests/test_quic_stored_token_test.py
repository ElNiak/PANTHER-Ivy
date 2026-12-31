"""The QUIC test that sends a stored token compiles, and its run ends by a rule.

``quic_server_test_retry_reuse_key`` plays two clients in one run. Both send the
stored token: the one kept with the model, or a newer one that a server has given
since. Its clients come from ``ivy_quic_client`` and its helpers from
``ivy_quic_two_clients_behavior``.

All legs read the model files as they are in this checkout:

- The whole test is emitted to C++, as the tester's compile step assembles it. The
  sockets that it opens are read there.
- The lines that make the two clients are compiled beside a small stand-in for
  the endpoint model and run with ports of the caller's choice.
- The rule that gives each packet its port is compiled into a small tester, and
  the packets that this tester makes are read.
- The part of the test from its final check on and its handler of a close are
  compiled beside a stand-in for the frames, and run through stories of answers,
  Retry packets and closes.

What a run against a live server does is not tested here.
"""

import re
from pathlib import Path

import pytest

from .._shared import VERDICT_INCONCLUSIVE, VERDICT_NON_COMPLIANT, determine_verdict
from ._ivy_extract_compile import braced_body, build_ivy_tester, emit_quic_tests

pytestmark = pytest.mark.unit

QUIC_MODEL = Path(__file__).resolve().parents[1] / "protocol-testing" / "quic"
CLIENTS = QUIC_MODEL / "quic_entities" / "ivy_quic_client.ivy"
BEHAVIOR = QUIC_MODEL / "quic_entities_behavior"
NAME = "quic_server_test_retry_reuse_key"
TEST_FILE = QUIC_MODEL / "quic_tests" / "server_tests" / f"{NAME}.ivy"

UNANSWERED = (
    "the server closed a connection, or the steps ran out, before both clients had "
    "a full answer"
)

# The parts of the endpoint model that the lines of the two clients use
CLIENTS_STAND_IN = """\
#lang ivy1.7

object ip = {{
    type addr
    interpret addr -> bv[32]
    type port
    interpret port -> bv[16]
}}

object quic_endpoint = {{
    module client_ep(address:ip.addr,port:ip.port) = {{
        individual ep_port : ip.port
        after init {{
            ep_port := port
        }}
    }}
}}

{lines}

import action ports(first:ip.port,second:ip.port)

action look = {{
    call ports(client.ep_port,second_client.ep_port)
}}

export look
"""

# Two connections: clients 1 and 3, and the server's first IDs 2 and 4. The server
# gave one more ID to each, 5 and 6, which the model maps to its first one.
PORTS_STAND_IN = """\
#lang ivy1.7

type endpoint
interpret endpoint -> bv[2]
type cid
interpret cid -> bv[3]
type quic_packet = struct {{
    dst_cid : cid
}}

object client = {{
    individual ep : endpoint
}}
object second_client = {{
    individual ep : endpoint
}}
individual the_cid : cid
individual the_cid_alt : cid
relation connected(C:cid)
function connected_to(C:cid) : cid
relation cid_mapped(C:cid)
function cid_to_aid(C:cid) : cid

after init {{
    client.ep := 1;
    second_client.ep := 2;
    the_cid := 1;
    the_cid_alt := 3;
    connected(C) := C = 1 | C = 2 | C = 3 | C = 4;
    connected_to(C) := 0;
    connected_to(1) := 2;
    connected_to(2) := 1;
    connected_to(3) := 4;
    connected_to(4) := 3;
    cid_mapped(C) := C = 5 | C = 6;
    cid_to_aid(C) := 0;
    cid_to_aid(5) := 2;
    cid_to_aid(6) := 4
}}

action packet_event(src:endpoint,pkt:quic_packet) = {{}}

before packet_event(src:endpoint,pkt:quic_packet) {{
    if _generating {{
        require src = client.ep | src = second_client.ep;
        require pkt.dst_cid = 2 | (4 <= pkt.dst_cid & pkt.dst_cid <= 6);
{rule}
    }}
}}

export packet_event
"""

# Each client makes one request, on the streams 4 and 8. Then the server sends two
# frames, each to a client, on a stream, with or without FIN, as the parameters say.
# With RETRY it sends a Retry packet instead of the first frame, and with CLOSE it
# closes a connection instead of the second, with an error if CLOSE_ERROR is not 0.
# After that nothing happens.
END_STAND_IN = """\
#lang ivy1.7

type cid
interpret cid -> bv[3]
type stream_id
interpret stream_id -> bv[8]
type pkt_num
interpret pkt_num -> bv[2]
type number
interpret number -> bv[8]
object ip = {{
    type endpoint
    interpret endpoint -> bv[2]
}}
type stream_data
interpret stream_data -> bv[2]
object quic_packet_type = {{
    type this = {{one_rtt}}
}}

parameter first_to : cid = 1
parameter first_on : stream_id = 4
parameter first_fin : number = 1
parameter second_to : cid = 3
parameter second_on : stream_id = 8
parameter second_fin : number = 1
parameter retry : number = 0
parameter close : number = 0
parameter close_error : number = 0

individual the_cid : cid
individual the_cid_alt : cid
relation stream_seen(C:cid,S:stream_id)
relation is_no_error
function conn_total_data(C:cid) : number
var now : number

object frame = {{
    object stream = {{
        type this = struct {{
            id : stream_id,
            fin : bool
        }}
        action handle(f:frame.stream,scid:cid,dcid:cid,
                      e:quic_packet_type,seq_num:pkt_num) = {{
            stream_seen(scid,f.id) := true;
            conn_total_data(dcid) := conn_total_data(dcid) + 1
        }}
    }}
    object connection_close = {{
        type this = struct {{
            err_code : number
        }}
        action handle(f:frame.connection_close,scid:cid,dcid:cid,
                      e:quic_packet_type) = {{}}
    }}
}}

import action retry_was_checked

action tls_client_retry_response(src:ip.endpoint,dst:ip.endpoint,
                                 ppkt:stream_data) = {{
    call retry_was_checked
}}

after init {{
    the_cid := 1;
    the_cid_alt := 3;
    stream_seen(C,S) := false;
    is_no_error := true;
    conn_total_data(C) := 0;
    now := 0
}}

action send(id:stream_id,fin:bool,scid:cid,dcid:cid) = {{
    var f : frame.stream;
    f.id := id;
    f.fin := fin;
    call frame.stream.handle(f,scid,dcid,quic_packet_type.one_rtt,0)
}}

action step = {{
    if now < 2 {{
        if now = 0 {{
            call send(4,true,the_cid,2)
        }} else {{
            call send(8,true,the_cid_alt,4)
        }}
    }} else if now = 2 & retry = 1 {{
        call tls_client_retry_response(0,1,0)
    }} else if now = 2 {{
        call send(first_on,first_fin = 1,2,first_to)
    }} else if now = 3 & close = 1 {{
        var f : frame.connection_close;
        f.err_code := close_error;
        is_no_error := (close_error = 0);
        call frame.connection_close.handle(f,2,first_to,quic_packet_type.one_rtt)
    }} else if now = 3 {{
        call send(second_on,second_fin = 1,4,second_to)
    }};
    if now < 4 {{
        now := now + 1
    }}
}}

export step

{close}

{end}
"""


@pytest.fixture(scope="module")
def emitted(tmp_path_factory):
    """Return the C++ of the whole test."""
    return emit_quic_tests(tmp_path_factory.mktemp("stored_token_cpp"), NAME)[NAME]


def test_each_client_opens_a_socket_on_its_own_endpoint(emitted):
    """The test compiles, and its two sockets belong to the two clients."""
    opened = re.findall(
        r"^ +(sock\w*) = (?:ext__)?net__open\(\w+, (\w+)__ep\);$", emitted, re.M
    )
    assert opened == [("sock", "client"), ("sock_alt", "second_client")]


def test_each_end_of_a_connection_has_a_tls_instance_of_its_own(emitted):
    """Two clients with one TLS instance could not both finish a handshake."""
    given = re.findall(r"^ +(?:ext__)?(\w+)__set_tls_id\((\d+)\);$", emitted, re.M)
    assert given == [
        ("client", "0"),
        ("second_client", "2"),
        ("server", "1"),
        ("second_server", "3"),
    ]


def test_the_two_clients_have_the_two_client_ports(tmp_path):
    """Each client takes its port from a parameter of its own."""
    text = CLIENTS.read_text()
    starts = (
        "parameter client_addr ",
        "parameter client_port ",
        "parameter client_port_alt ",
        "instance client ",
        "instance second_client ",
    )
    lines = [line for line in text.splitlines() if line.startswith(starts)]
    assert len(lines) == len(starts)
    model = CLIENTS_STAND_IN.format(lines="\n".join(lines))
    run = build_ivy_tester(model, tmp_path, "two_clients")

    chosen = run("iters=1", "seed=1", "client_port=5001", "client_port_alt=5002")
    assert "< ports(5001,5002)" in chosen.stdout
    usual = run("iters=1", "seed=1")
    assert "< ports(4987,4988)" in usual.stdout


@pytest.mark.parametrize("name", ["socket_endpoint_mim", "endpoint_to_socket_mim"])
def test_a_man_in_the_middle_finds_its_sockets_as_with_one_client(name):
    """The endpoint model calls these two in every test of a server."""

    def body(file):
        action = braced_body((BEHAVIOR / file).read_text(), f"\naction {name}(")
        return [line.split("#")[0].strip() for line in action.splitlines()]

    two = body("ivy_quic_two_clients_behavior.ivy")
    assert two == body("ivy_quic_client_behavior.ivy")


def test_a_packet_leaves_from_the_port_of_its_connection(tmp_path):
    """Also when it is sent to an ID that the server gave later."""
    monitor = braced_body(TEST_FILE.read_text(), "\nbefore packet_event(")
    before_dst = monitor.split("        require dst = server.ep;")[0]
    # All that is said about the IDs of a connection, whatever its form
    rule = before_dst.split("pkt.dst_cid = server_cid_alt -> src = second_client.ep);")
    assert len(rule) == 2
    model = PORTS_STAND_IN.format(rule=rule[1])
    run = build_ivy_tester(model, tmp_path, "ports")

    made = set()
    for seed in range(1, 4):
        out = run("iters=60", f"seed={seed}").stdout
        made |= set(re.findall(r"^> packet_event\((\d),\{dst_cid:(\d)\}\)$", out, re.M))
    assert made == {("1", "2"), ("1", "5"), ("2", "4"), ("2", "6")}


@pytest.fixture(scope="module")
def story(tmp_path_factory):
    """Return a function that runs the end of the test through one story."""
    text = TEST_FILE.read_text()
    end = text[text.index("export action _finalize = {") :]
    anchor = "before frame.connection_close.handle("
    head = text[text.index(anchor) :].split("{")[0]
    # The small model makes every step itself, but the server sends this frame
    body = braced_body(text, anchor).replace("_generating", "false")
    model = END_STAND_IN.format(end=end, close=f"{head}{{{body}}}")
    run = build_ivy_tester(model, tmp_path_factory.mktemp("stored_token_end"), "ends")

    def tell(status=0, **parameters):
        settings = [f"{name}={value}" for name, value in parameters.items()]
        done = run("iters=20", "seed=1", *settings)
        assert done.returncode == status, done.stdout + done.stderr
        return done.stdout.splitlines()

    return tell


def _steps(lines):
    return sum(1 for line in lines if line.startswith("> step"))


def test_the_run_ends_once_both_clients_have_an_answer(story):
    """The run passes with the second answer, and not with the first."""
    lines = story()
    assert _steps(lines) == 4
    assert lines[-1] == "test_completed"
    assert not [line for line in lines if line.startswith("test_inconclusive")]


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param({"first_fin": 0}, id="the first client's answer has no end"),
        pytest.param({"second_fin": 0}, id="the second client's answer has no end"),
        pytest.param({"first_to": 3}, id="both answers go to the second client"),
        pytest.param({"second_to": 1}, id="both answers go to the first client"),
        pytest.param({"second_on": 7}, id="a stream that the server opened"),
        pytest.param({"second_on": 16}, id="a stream without a request"),
        pytest.param({"first_on": 8}, id="the first answer on the other's stream"),
        pytest.param({"second_on": 4}, id="the second answer on the other's stream"),
    ],
)
def test_a_client_without_a_full_answer_gives_no_result(story, answers):
    """The run uses all its steps, and the server is not blamed."""
    lines = story(**answers)
    assert _steps(lines) == 20
    verdict = determine_verdict("\n".join(lines), "")
    assert verdict["verdict"] == VERDICT_INCONCLUSIVE
    assert verdict["details"] == [UNANSWERED]


def test_a_close_before_both_answers_gives_no_result(story):
    """The run stops when the server closes a connection without an error."""
    lines = story(close=1)
    assert _steps(lines) == 4
    verdict = determine_verdict("\n".join(lines), "")
    assert verdict["verdict"] == VERDICT_INCONCLUSIVE
    assert verdict["details"] == [UNANSWERED]


def test_a_close_with_an_error_is_a_failed_check(story):
    """Also before both answers: the error is judged before the answers are."""
    lines = story(status=1, close=1, close_error=10)
    assert _steps(lines) == 4
    assert not [line for line in lines if line.startswith("test_inconclusive")]
    verdict = determine_verdict("\n".join(lines), "")
    assert verdict["verdict"] == VERDICT_NON_COMPLIANT


def test_a_retry_gives_no_result(story):
    """The run stops at the Retry packet, before the checks that would blame it."""
    lines = story(retry=1)
    assert _steps(lines) == 3
    assert not [line for line in lines if "retry_was_checked" in line]
    verdict = determine_verdict("\n".join(lines), "")
    assert verdict["verdict"] == VERDICT_INCONCLUSIVE
    assert verdict["details"] == ["the server answered the stored token with a Retry"]
