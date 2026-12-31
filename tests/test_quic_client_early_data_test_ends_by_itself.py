"""The early-data test of a client ends by itself, and says what a run did not show.

``quic_client_test_0rtt`` and its twin with NEW_TOKEN are the server's side of a
connection in which the client sends early data. The run passes when the client
sent early data, finished the handshake, and then either had its requests answered
or closed without an error. When one of these is missing the run is inconclusive,
with the cause.

Two legs read the model files as they are in this checkout:

- The end rule, ``ivy_quic_server_ends_when_answered``, is compiled beside a small
  stand-in for the QUIC model and run through scripts of events.
- Both whole tests are emitted to C++, and the order of the statements that the
  rule relies on is read there.

What a run against a live client does is not tested here.
"""

import re
import shutil
import signal
from pathlib import Path

import pytest

from .._shared import determine_verdict
from ._ivy_extract_compile import braced_body, build_ivy_tester, emit_quic_tests

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
QUIC_MODEL = PANTHER_IVY_ROOT / "protocol-testing" / "quic"
RULE = QUIC_MODEL / "quic_entities_behavior/ivy_quic_server_ends_when_answered.ivy"
FRAMES = QUIC_MODEL / "quic_stack/quic_frame.ivy"
TESTS = ["quic_client_test_0rtt", "quic_client_test_0rtt_add_val"]
BUDGET = 14

# The names that the rule uses, declared as in the QUIC model but with narrower
# sorts. replaces_application_close is the model's own. The tester is 1 and the client
# 2. Each step is one event of a script and then one packet event, of a 0-RTT packet
# when the script says so. A client's frame is handled while _generating is false.
STAND_IN = """\
#lang ivy1.7

type cid
interpret cid -> bv[2]
type stream_id
interpret stream_id -> bv[8]
type stream_pos
interpret stream_pos -> bv[2]
type count
interpret count -> bv[6]
type error_code
interpret error_code -> bv[6]
object bit = {{
    type this
    interpret bit -> bv[1]
    individual one : bit
    definition one = 1
}}
object quic_packet_type = {{
    type this = {{initial, handshake, one_rtt, zero_rtt}}
}}
object role = {{
    type this = {{client, server}}
}}
type stream_kind = {{unidir, bidir}}
object ip = {{
    object endpoint = {{
        type this = {{here, there}}
    }}
}}
type quic_packet = {{some_packet}}
type quic_packet_0rtt = {{early_packet}}

function get_stream_kind(S:stream_id) =
    unidir if bfe[1][1](S) = bit.one else bidir
function get_stream_role(S:stream_id) =
    role.server if bfe[0][0](S) = bit.one else role.client

individual the_cid : cid
function connected_to(C:cid) : cid
relation stream_finished(C:cid,S:stream_id)
function num_queued_frames(C:cid) : count
function crypto_length(C:cid,L:quic_packet_type) : stream_pos
function crypto_data_end(C:cid,L:quic_packet_type) : stream_pos
relation handshake_done_send
relation connection_closed
relation early_packet_ends
var tick : count
parameter script : count = 0

action tls_keys_established_event(scid:cid,e:quic_packet_type) = {{ }}
action packet_event(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet) = {{ }}
action packet_event_0rtt(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet_0rtt) = {{ }}

object frame = {{
    object stream = {{
        type this = struct {{ id : stream_id, fin : bool }}
        action handle(f:frame.stream,scid:cid,dcid:cid,e:quic_packet_type) = {{
            if f.fin {{
                stream_finished(dcid,f.id) := true
            }}
        }}
    }}
    object rst_stream = {{
        type this = struct {{ id : stream_id }}
        action handle(f:frame.rst_stream,scid:cid,dcid:cid) = {{ }}
    }}
    object stop_sending = {{
        type this = struct {{ id : stream_id }}
        action handle(f:frame.stop_sending,scid:cid,dcid:cid) = {{ }}
    }}
    object connection_close = {{
        type this = struct {{ err_code : error_code }}
        action handle(f:frame.connection_close,scid:cid,dcid:cid,
                      e:quic_packet_type) = {{
            connection_closed := true;
            call _finalize
        }}
    }}
    object application_close = {{
        type this = struct {{ err_code : error_code }}
        action handle(f:frame.application_close,scid:cid,dcid:cid) = {{
            connection_closed := true;
            call _finalize
        }}
    }}
}}

after init {{
    the_cid := 1;
    connected_to(C) := 2;
    stream_finished(C,S) := false;
    num_queued_frames(C) := 0;
    crypto_length(C,L) := 1;
    crypto_data_end(C,L) := 1;
    handshake_done_send := true;
    connection_closed := false;
    early_packet_ends := false;
    tick := 0
}}

{replaces}
include {rule}

action _finalize = {{
    call say_what_was_missing
}}

action from_network(yes:bool) = {{
    <<<
    _generating = !yes;
    >>>
}}

action asks(s:stream_id,fin:bool,e:quic_packet_type) = {{
    var f : frame.stream;
    f.id := s;
    f.fin := fin;
    call from_network(true);
    call frame.stream.handle(f,2,1,e);
    call from_network(false)
}}

action answers(s:stream_id,fin:bool,e:quic_packet_type) = {{
    var f : frame.stream;
    f.id := s;
    f.fin := fin;
    call frame.stream.handle(f,1,2,e)
}}

action resets(s:stream_id) = {{
    var f : frame.rst_stream;
    f.id := s;
    call from_network(true);
    call frame.rst_stream.handle(f,2,1);
    call from_network(false)
}}

action stops(s:stream_id) = {{
    var f : frame.stop_sending;
    f.id := s;
    call from_network(true);
    call frame.stop_sending.handle(f,2,1);
    call from_network(false)
}}

action closes_at(code:error_code,e:quic_packet_type) = {{
    var f : frame.connection_close;
    f.err_code := code;
    call from_network(true);
    call frame.connection_close.handle(f,2,1,e);
    call from_network(false)
}}

action closes(code:error_code) = {{
    call closes_at(code,quic_packet_type.one_rtt)
}}

action app_closes(code:error_code) = {{
    var f : frame.application_close;
    f.err_code := code;
    call from_network(true);
    call frame.application_close.handle(f,2,1);
    call from_network(false)
}}

action time_is_up = {{
    <<<
    raise(SIGTERM);
    >>>
}}

action hangs = {{
    <<<
    for (;;) pause();
    >>>
}}

action step = {{
    tick := tick + 1;
{events}
    if early_packet_ends {{
        call packet_event_0rtt(ip.endpoint.there,ip.endpoint.here,early_packet)
    }} else {{
        call packet_event(ip.endpoint.there,ip.endpoint.here,some_packet)
    }};
    early_packet_ends := false
}}

export step
export _finalize
"""

NO_EARLY = "no early request arrived that the tester could read"
NO_HANDSHAKE = "no packet arrived that shows the handshake finished"
WITH_AN_ERROR = "the client closed the connection with an error"
WAITS = "the run ended before every request was finished and answered"
ALL_CANCELLED = "the client cancelled every request and did not close the connection"
NO_REQUEST = "the client made no request to answer and did not close the connection"


def early(stream, fin="true"):
    """Return the event: the client sends stream data in a 0-RTT packet."""
    return f"call asks({stream},{fin},quic_packet_type.zero_rtt)"


def later(stream, fin="true"):
    """Return the event: the client sends stream data in a 1-RTT packet."""
    return f"call asks({stream},{fin},quic_packet_type.one_rtt)"


def answers(stream, fin="true", level="one_rtt"):
    """Return the event: the packet with an answer of the tester's goes out."""
    return f"call answers({stream},{fin},quic_packet_type.{level})"


def queues(stream):
    """Return the event: an answer becomes a queued frame, not sent yet."""
    return f"{answers(stream)}; num_queued_frames(1) := 1"


CLIENT_KEY = "call tls_keys_established_event(2,quic_packet_type.handshake)"
# The close of an application, as it goes out in an Initial or Handshake packet
FOR_THE_APP = "call closes_at(12,quic_packet_type.{})".format
FINISHES = "call tls_keys_established_event(2,quic_packet_type.one_rtt)"
OWN_KEY = "call tls_keys_established_event(1,quic_packet_type.one_rtt)"
SENT = "num_queued_frames(1) := 0"
NOTHING = "tick := tick"
IN_EARLY = "early_packet_ends := true"
LIMIT = "call time_is_up"
# Each script is a list of events, one for a step, the step after which the run ends
# (or the whole budget), and the cause that makes the run inconclusive, if any.
SCRIPTS = {
    # the client stays open
    "the answer ends it": ([early(0), FINISHES, answers(0)], 3, None),
    "the end of the handshake ends it": ([early(0), answers(0), FINISHES], 3, None),
    "every request is waited for": (
        [early(0), FINISHES, later(4), answers(0), NOTHING, answers(4)],
        6,
        None,
    ),
    "a pause cuts off a later request": (
        [early(0), FINISHES, answers(0), later(4)],
        3,
        None,
    ),
    "a queued answer is not sent yet": (
        [early(0), FINISHES, queues(0), NOTHING, SENT],
        5,
        None,
    ),
    "an answer without FIN is not whole": (
        [early(0), FINISHES, answers(0, "false"), NOTHING, answers(0)],
        5,
        None,
    ),
    "a request without FIN is still waited for": (
        [early(0, "false"), FINISHES, answers(0), NOTHING, later(0)],
        5,
        None,
    ),
    "an answer outside a 1-RTT packet is none": (
        [early(0), FINISHES, answers(0, level="handshake"), NOTHING, LIMIT],
        5,
        WAITS,
    ),
    "a lower stream that comes later leaves the higher one waiting": (
        [FINISHES, later(4), early(0), answers(0), LIMIT],
        5,
        WAITS,
    ),
    "a request that comes while a frame waits is waited for": (
        ["handshake_done_send := false", early(0), FINISHES, answers(0)]
        + [f"num_queued_frames(1) := 1; {later(4)}", LIMIT],
        6,
        WAITS,
    ),
    "HANDSHAKE_DONE goes out first": (
        ["handshake_done_send := false", early(0), FINISHES, answers(0)]
        + [NOTHING, "handshake_done_send := true"],
        6,
        None,
    ),
    "the session ticket goes out first": (
        ["crypto_data_end(1,quic_packet_type.one_rtt) := 3", early(0), FINISHES]
        + [answers(0), NOTHING, "crypto_length(1,quic_packet_type.one_rtt) := 3"],
        6,
        None,
    ),
    "a one-way stream is not waited for": (
        [early(2), early(0), FINISHES, answers(0)],
        4,
        None,
    ),
    "the testers own stream is no request": (
        [early(0), FINISHES, answers(1), NOTHING, answers(0)],
        5,
        None,
    ),
    # the client cancels
    "a reset request is not waited for": (
        [early(0), later(4), FINISHES, "call resets(4)", answers(0)],
        5,
        None,
    ),
    "a stopped answer is not waited for": (
        [early(0), later(4), FINISHES, "call stops(4)", answers(0)],
        5,
        None,
    ),
    "the last cancel can end it": (
        [early(0), later(4), FINISHES, answers(0), "call resets(4)"],
        5,
        None,
    ),
    "a cancelled request does not count as answered": (
        [early(0), FINISHES, "call resets(0)", answers(0), NOTHING, LIMIT],
        6,
        ALL_CANCELLED,
    ),
    "a cancel after the answer counts too": (
        [early(0), later(4), FINISHES, answers(0), "call resets(0)"]
        + ["call resets(4)", LIMIT],
        7,
        ALL_CANCELLED,
    ),
    "a request known by its reset alone is cancelled": (
        [early(2), FINISHES, "call resets(4)", LIMIT],
        4,
        ALL_CANCELLED,
    ),
    "all cancelled and then closed": (
        [early(0), FINISHES, "call resets(0)", "call closes(0)"],
        4,
        None,
    ),
    # the client closes
    "a close ends it before the answers": (
        [early(0), FINISHES, "call closes(0)"],
        3,
        None,
    ),
    "a close of the application ends it": (
        [early(0), FINISHES, "call app_closes(0)"],
        3,
        None,
    ),
    "a close before the handshake is finished": (
        [early(0), answers(0), "call closes(0)"],
        3,
        NO_HANDSHAKE,
    ),
    "another key of the client does not show its handshake finished": (
        [early(0), CLIENT_KEY, answers(0), "call closes(0)"],
        4,
        NO_HANDSHAKE,
    ),
    "a close with an error before the handshake is finished": (
        [early(0), "call closes(14)"],
        2,
        NO_HANDSHAKE,
    ),
    "a close while a frame waits": (
        [early(0), FINISHES, "num_queued_frames(1) := 1", "call closes(0)"],
        4,
        None,
    ),
    "a close with an error": (
        [early(0), FINISHES, "call closes(14)"],
        3,
        WITH_AN_ERROR,
    ),
    "a close of the application has no error, whatever its code is": (
        [early(0), FINISHES, "call app_closes(14)"],
        3,
        None,
    ),
    "a close of the application does not undo the error before it": (
        [early(0), FINISHES, "call closes(14); call app_closes(0)"],
        3,
        WITH_AN_ERROR,
    ),
    "QUICs close for the application in an Initial packet": (
        [early(0), FINISHES, FOR_THE_APP("initial")],
        3,
        None,
    ),
    "QUICs close for the application in a Handshake packet": (
        [early(0), FINISHES, FOR_THE_APP("handshake") + "; call app_closes(14)"],
        3,
        None,
    ),
    "the same code in a 1-RTT packet": (
        [early(0), FINISHES, FOR_THE_APP("one_rtt")],
        3,
        WITH_AN_ERROR,
    ),
    "another code in a Handshake packet": (
        [early(0), FINISHES, "call closes_at(14,quic_packet_type.handshake)"],
        3,
        WITH_AN_ERROR,
    ),
    "QUICs close for the application does not undo the error before it": (
        [early(0), FINISHES, "call closes(14); " + FOR_THE_APP("handshake")],
        3,
        WITH_AN_ERROR,
    ),
    "QUICs close for the application before the handshake is finished": (
        [early(0), FOR_THE_APP("initial")],
        2,
        NO_HANDSHAKE,
    ),
    "a close of the application in an early packet ends it": (
        [early(0), f"call app_closes(14); {IN_EARLY}"],
        2,
        NO_HANDSHAKE,
    ),
    "an early packet without a close does not end it": (
        [f"{early(0)}; {IN_EARLY}", FINISHES, f"{answers(0)}; {IN_EARLY}", NOTHING],
        4,
        None,
    ),
    "a close that is sent twice": (
        [early(0), FINISHES, "call closes(14); call closes(14)"],
        3,
        WITH_AN_ERROR,
    ),
    "a close without early data": (
        [later(0), FINISHES, "call closes(0)"],
        3,
        NO_EARLY,
    ),
    # the client sends no early data
    "answered without early data": ([later(0), FINISHES, answers(0)], 3, NO_EARLY),
    # the time is up, or the steps
    "the time is up before the answer": (
        [early(0), FINISHES, NOTHING, LIMIT],
        4,
        WAITS,
    ),
    "the time is up before the handshake is finished": (
        [early(0), answers(0), LIMIT],
        3,
        NO_HANDSHAKE,
    ),
    "the time is up with one-way streams alone": (
        [early(2), FINISHES, LIMIT],
        3,
        NO_REQUEST,
    ),
    "a one-way stream makes no request while a frame waits": (
        [early(2), FINISHES, "num_queued_frames(1) := 1", later(6), LIMIT],
        5,
        NO_REQUEST,
    ),
    "the testers own key says nothing of the client": (
        [early(0), OWN_KEY, answers(0), LIMIT],
        4,
        NO_HANDSHAKE,
    ),
    "the time is up at the start": ([LIMIT], 1, NO_EARLY),
    "the steps are used up": ([early(0), FINISHES], BUDGET, WAITS),
    "some answered and one waits": (
        [early(0), later(4), FINISHES, answers(0), LIMIT],
        5,
        WAITS,
    ),
    "an answer in the queue for early data is none": (
        [early(0), FINISHES, answers(0, level="zero_rtt"), LIMIT],
        4,
        WAITS,
    ),
}
HANGS = [early(0), LIMIT + "; call hangs"]


@pytest.fixture(scope="module")
def tester(tmp_path_factory):
    """Build the rule beside the stand-in once; return a function that runs it."""
    work = tmp_path_factory.mktemp("client_end_rule")
    shutil.copy(RULE, work)
    scripts = [script for script, _, _ in SCRIPTS.values()]
    scripts += [HANGS]
    events = [
        f"    if script = {number} & tick = {tick} {{\n        {event}\n    }};"
        for number, script in enumerate(scripts)
        for tick, event in enumerate(script, start=1)
    ]
    replaces = re.search(
        r"^action replaces_application_close\(.*?^\}$", FRAMES.read_text(), re.M | re.S
    )
    source = STAND_IN.format(
        replaces=replaces[0], rule=RULE.stem, events="\n".join(events)
    )
    run = build_ivy_tester(source, work, "scripts")
    return lambda number: run(f"script={number}", f"iters={BUDGET}", "seed=1")


@pytest.mark.parametrize("name", SCRIPTS)
def test_the_run_ends_in_time_and_says_what_was_missing(tester, name):
    """Each script stops at the packet it names, with the cause it names or none."""
    _, steps, cause = SCRIPTS[name]

    ran = tester(list(SCRIPTS).index(name))

    lines = ran.stdout.splitlines()
    assert ran.returncode == 0, f"{ran.stdout}\n{ran.stderr[-2000:]}"
    assert lines[-1] == "test_completed"
    assert sum(line.startswith("> step") for line in lines) == steps
    result = determine_verdict(ran.stdout, "")
    if cause is None:
        assert result["verdict"] == "NO_VIOLATION_FOUND"
    else:
        assert result["verdict"] == "INCONCLUSIVE"
        assert result["details"] == [cause]


def test_a_tester_that_cannot_stop_is_killed(tester):
    """The time limit still holds when a step never comes back."""
    ran = tester(len(SCRIPTS))

    assert ran.returncode == -signal.SIGALRM
    assert "test_completed" not in ran.stdout


@pytest.fixture(scope="module")
def emitted(tmp_path_factory):
    """Return the C++ of both whole tests, by name."""
    return emit_quic_tests(tmp_path_factory.mktemp("client_end_cpp"), *TESTS)


def function(text, test, name):
    """Return the body of one function, in its exported form if it has one."""
    exported = f"void {test}::ext__{name}("
    plain = f"void {test}::{name}("
    return braced_body(text[test], exported if exported in text[test] else plain)


def in_order(body, *parts):
    """Say whether each part occurs in the body, after the one before it."""
    at = 0
    for part in parts:
        at = body.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return True


@pytest.mark.parametrize("test", TESTS)
def test_the_end_checks_the_error_flag_and_nothing_else(emitted, test):
    """A run that shows nothing is inconclusive, so no other check may fail."""
    body = function(emitted, test, "_finalize")

    checks = re.findall(r"ivy_ass(?:ert|ume)\((.*?), ", body)
    assert checks == ["is_no_error"]
    assert in_order(body, "(is_no_error, ", "say_what_was_missing();")


@pytest.mark.parametrize("test", TESTS)
def test_the_rule_reads_what_the_model_has_just_changed(emitted, test):
    """The rule's part of an action comes after the model's own."""
    stream = function(emitted, test, "frame__stream__handle")
    packet = function(emitted, test, "packet_event")
    keys = function(emitted, test, "tls_keys_established_event")

    data = f"stream_length[{test}::__tup__cid__unsigned(dcid,f.id)] = "
    assert in_order(stream, data, "note_request(f.id);")
    assert in_order(packet, "num_queued_frames[loc__scid] = 0;", "look_at_requests();")
    assert in_order(packet, "if(client_closed){", "request_test_end();")
    assert in_order(keys, "established_1rtt_keys[scid] = true;", "client_finished =")


@pytest.mark.parametrize("test", TESTS)
def test_an_answer_is_a_frame_that_can_leave_the_tester(emitted, test):
    """The model's queue for 0-RTT packets is never sent by a server."""
    stream = function(emitted, test, "frame__stream__handle")
    generated = [braced_body(part, "") for part in stream.split("if(_generating)")[1:]]
    early = r"ivy_as\w+\(zero_rtt_server_test, "
    assert sum(bool(re.search(early, part)) for part in generated) == 1
    assert "zero_rtt_server_test = true;" not in function(emitted, test, "__init")

    level = r"if\(\(f\.fin && \(e == quic_packet_type__one_rtt\)\)\)\s*\{\s*"
    ended = r"answer_ended\[f\.id\] = true;"
    assert len(re.findall(ended, stream)) == 1
    assert re.search(level + ended, stream)
    looked = function(emitted, test, "look_at_requests")
    assert "answer_ended[" in looked and "stream_finished[" not in looked


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize("kind", ["connection_close", "application_close"])
def test_a_close_is_judged_once_the_rule_knows_its_code(emitted, test, kind):
    """The model calls ``_finalize`` before the rule has seen the close."""
    body = function(emitted, test, f"frame__{kind}__handle")

    known = ["client_closed = true;"]
    if kind == "connection_close":
        known.append("closed_with_error = !(f.err_code == ")
    assert in_order(body, "connection_closed = true;", "_finalize();", *known)
    # The application's code is no error of QUIC.
    assert ("closed_with_error" in body) == (kind == "connection_close")


@pytest.mark.parametrize("test", TESTS)
def test_the_time_limit_is_caught_from_the_start(emitted, test):
    """The signal handler is set before the first event."""
    assert "end_test_at_the_time_limit();" in function(emitted, test, "__init")
