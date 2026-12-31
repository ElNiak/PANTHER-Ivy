"""The early-data test's two connections end by themselves, with the right checks.

``quic_server_test_0rtt_stream`` makes an ordinary connection and
``quic_server_test_0rtt`` the one that sends early data. One time limit covers
both, so each must end once it has nothing left to do, and once the server has
closed it. The second one also ends when the server refuses the early data, and then
leaves out the checks that hold only for a server that accepted it.

Two legs read the model files as they are in this checkout:

- The end rule, ``ivy_quic_client_ends_when_answered``, is compiled beside a
  small stand-in for the QUIC model, built with the host's ``g++`` against the
  ``z3`` package's library, and run through scripts of events. A run that the
  rule does not end takes its whole budget of steps. A run in which the server
  reset every request, or closed too early, says that it is inconclusive.
- Both whole tests are emitted to C++, as the tester's compile step assembles
  them, and the order and the conditions of the new statements are read there.

What a run against a live server does is not tested here.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from .._shared import determine_verdict
from . import test_quic_stream_limits_stop_at_their_maximum as limits
from ._ivy_extract_compile import braced_body, compile_and_run, emit_quic_tests

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
QUIC_MODEL = PANTHER_IVY_ROOT / "protocol-testing" / "quic"
RULE = QUIC_MODEL / "quic_entities_behavior/ivy_quic_client_ends_when_answered.ivy"
PAIR_SCRIPT = QUIC_MODEL / "run_early_data_pair.sh"
FIRST = "quic_server_test_0rtt_stream"
SECOND = "quic_server_test_0rtt"
BUDGET = 12
# A require is an assertion or an assumption, by the form of its function.
CHECK = r"ivy_ass(?:ert|ume)\("

RUNNER = """
import sys
sys.path.insert(0, {root!r})
import ivy.ivy_to_cpp as m
sys.argv = ["ivy_to_cpp", "target=test", "build=true", "{name}.ivy"]
m.main()
"""


def generate(work, name):
    """Run this checkout's ``ivy_to_cpp`` on a model in a folder."""
    code = RUNNER.format(root=str(PANTHER_IVY_ROOT), name=name)
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=600,
    )


# The names that the rule uses, declared as in the QUIC model but with narrower
# sorts. The tester is 1; its peer's ID is 2, and 3 is the ID that the tester
# made up for the server before it knew that one. A frame of the server's is
# handled while _generating is false, as one that the network brought. `_finalize`
# runs in the middle of a close too, as in the QUIC model. A run that it does not
# excuse fails after an early close or a reset of every request, as one without data
# does there.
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
interpret error_code -> bv[16]
object quic_packet_type = {{
    type this = {{one_rtt, zero_rtt}}
}}

individual the_cid : cid
function connected_to(C:cid) : cid
relation stream_finished(C:cid,S:stream_id)
relation stream_reset(C:cid,S:stream_id)
function stream_length(C:cid,S:stream_id) : stream_pos
function stream_app_data_end(C:cid,S:stream_id) : stream_pos
var current_stream : stream_id
var tick : count
relation handshake_done_recv
relation zero_rtt_allowed
relation zero_rtt_sent
relation connection_closed
parameter script : count = 0

object frame = {{
    object stream = {{
        type this = struct {{
            id : stream_id,
            fin : bool
        }}
        action handle(f:frame.stream,scid:cid,dcid:cid,e:quic_packet_type) = {{
            if f.fin {{
                stream_finished(dcid,f.id) := true
            }}
        }}
    }}
    object rst_stream = {{
        type this = struct {{ id : stream_id }}
        action handle(f:frame.rst_stream,scid:cid,dcid:cid) = {{
            stream_reset(dcid,f.id) := true
        }}
    }}
    object handshake_done = {{
        action handle = {{
            handshake_done_recv := true
        }}
    }}
    object connection_close = {{
        type this = struct {{ err_code : error_code }}
        action handle(f:frame.connection_close,scid:cid,dcid:cid) = {{}}
    }}
    object application_close = {{
        type this = struct {{ err_code : error_code }}
        action handle(f:frame.application_close,scid:cid,dcid:cid) = {{}}
    }}
}}

action packet_event = {{}}

before frame.connection_close.handle(f:frame.connection_close,scid:cid,dcid:cid) {{
    if ~_generating {{
        connection_closed := true
    }}
}}

before frame.application_close.handle(f:frame.application_close,scid:cid,dcid:cid) {{
    if ~_generating {{
        connection_closed := true
    }}
}}

after init {{
    the_cid := 1;
    connected_to(C) := 2;
    stream_finished(C,S) := false;
    stream_reset(C,S) := false;
    stream_length(C,S) := 0;
    stream_app_data_end(C,S) := 0;
    current_stream := 4;
    tick := 0;
    handshake_done_recv := false;
    zero_rtt_allowed := false;
    zero_rtt_sent := false;
    connection_closed := false
}}

action from_network(yes:bool) = {{
    <<<
    _generating = !yes;
    >>>
}}

action sends(s:stream_id,e:quic_packet_type) = {{
    var f : frame.stream;
    f.id := s;
    f.fin := true;
    call frame.stream.handle(f,the_cid,connected_to(the_cid),e)
}}

action answers(s:stream_id,fin:bool) = {{
    var f : frame.stream;
    f.id := s;
    f.fin := fin;
    call from_network(true);
    call frame.stream.handle(f,connected_to(the_cid),the_cid,quic_packet_type.one_rtt);
    call from_network(false)
}}

action resets(s:stream_id) = {{
    var f : frame.rst_stream;
    f.id := s;
    call from_network(true);
    call frame.rst_stream.handle(f,connected_to(the_cid),the_cid);
    call from_network(false)
}}

action server_is_done = {{
    call from_network(true);
    call frame.handshake_done.handle;
    call from_network(false)
}}

action closes(code:error_code,by_server:bool) = {{
    var f : frame.connection_close;
    f.err_code := code;
    call from_network(by_server);
    call frame.connection_close.handle(f,connected_to(the_cid),the_cid);
    call from_network(false)
}}

action application_closes(code:error_code) = {{
    var f : frame.application_close;
    f.err_code := code;
    call from_network(true);
    call frame.application_close.handle(f,connected_to(the_cid),the_cid);
    call from_network(false)
}}

action packet_ends = {{
    call from_network(true);
    call packet_event;
    call from_network(false)
}}

include {rule}

before frame.connection_close.handle(f:frame.connection_close,scid:cid,dcid:cid) {{
    if ~_generating {{
        call _finalize
    }}
}}

before frame.application_close.handle(f:frame.application_close,scid:cid,dcid:cid) {{
    if ~_generating {{
        call _finalize
    }}
}}

action step = {{
    tick := tick + 1;
{events}
}}

action _finalize = {{
    var not_yet := close_is_being_handled;
    if ~not_yet {{
        var closed_early := server_closed_early;
        var all_reset := every_request_was_reset;
        var excused := shows_too_little;
        if ~excused {{
            require ~closed_early & ~all_reset
        }}
    }}
}}

export step
export _finalize
"""


def sends(stream, level="one_rtt"):
    """Return the event: the tester's request goes into a frame."""
    return f"call sends({stream},quic_packet_type.{level})"


def answers(stream, fin="true"):
    """Return the event: a response of the server's on a stream."""
    return f"call answers({stream},{fin})"


def resets(stream):
    """Return the event: the server resets a stream."""
    return f"call resets({stream})"


def books(stream, peer=2):
    """Return the event: a request is made, and is not in a frame yet."""
    return f"stream_app_data_end({peer},{stream}) := 1"


def frames(stream):
    """Return the event: a request that was made goes into a frame."""
    return f"stream_length(2,{stream}) := 1; {sends(stream)}"


def closes(code, before="", after=""):
    """Return the event: a packet with a close of QUIC, and other frames."""
    return "; ".join(
        filter(None, [before, f"call closes({code},true)", after, PACKET_ENDS])
    )


def application_closes(code):
    """Return the event: a packet with a close of the server's application."""
    return f"call application_closes({code}); {PACKET_ENDS}"


PACKET_ENDS = "call packet_ends"
ALL_MADE = "current_stream := 60"
DONE = "call server_is_done"
NOTHING = "tick := tick"
EARLY = "zero_rtt_allowed := true"
EARLY_SENT = "zero_rtt_sent := true"
# Each script is a list of events, one for a step, and the step after which the
# rule ends the run, or the whole budget.
SCRIPTS = {
    "the last answer ends it": (
        [DONE, sends(4), sends(12), ALL_MADE, answers(12), answers(4)],
        6,
    ),
    "the servers HANDSHAKE_DONE ends it": (
        [sends(4), ALL_MADE, answers(4), sends(12), answers(12), DONE],
        6,
    ),
    "not before the last request is made": (
        [DONE, sends(4), answers(4), "current_stream := 59", answers(4)],
        BUDGET,
    ),
    "an answer without FIN is not whole": (
        [DONE, sends(4), sends(56), ALL_MADE, answers(4), answers(56, "false")],
        BUDGET,
    ),
    "without HANDSHAKE_DONE it goes on": (
        [sends(4), ALL_MADE, answers(4)],
        BUDGET,
    ),
    "early data in an ordinary connection is lost": (
        [DONE, sends(4, "zero_rtt"), sends(12), ALL_MADE, answers(12)],
        5,
    ),
    "a request sent as early data is waited for": (
        [EARLY, sends(4, "zero_rtt"), EARLY_SENT, DONE, ALL_MADE, sends(12)]
        + [answers(12), answers(4)],
        8,
    ),
    "early data after the early packet is lost": (
        [EARLY, sends(4), EARLY_SENT, sends(12, "zero_rtt"), ALL_MADE, DONE]
        + [answers(4)],
        7,
    ),
    "a request not yet in a frame is waited for": (
        [DONE, sends(4), books(12), ALL_MADE, answers(4), frames(12), answers(12)],
        7,
    ),
    "a request under the made-up ID is lost": (
        [books(12, peer=3), DONE, sends(4), ALL_MADE, answers(4)],
        5,
    ),
    "no answer at all is no end": (
        [ALL_MADE, sends(4, "zero_rtt"), DONE],
        BUDGET,
    ),
    "the servers own frame is no request": (
        [DONE, sends(4), ALL_MADE, answers(8, "false"), answers(4)],
        5,
    ),
    "a request that was reset is not waited for": (
        [DONE, sends(4), sends(12), ALL_MADE, resets(12), answers(4)],
        6,
    ),
    "the last reset ends it": (
        [DONE, sends(4), sends(12), ALL_MADE, answers(4), resets(12)],
        6,
    ),
    "a reset request leaves the others waiting": (
        [DONE, sends(4), sends(12), sends(20), ALL_MADE, resets(12), answers(4)],
        BUDGET,
    ),
    "the answer on the last stream counts": (
        [DONE, sends(4), sends(52), ALL_MADE, resets(4), answers(52)],
        6,
    ),
    "a reset of a stream without a request is none": (
        [DONE, sends(4), resets(8), ALL_MADE, NOTHING, answers(4)],
        6,
    ),
    "a request not yet in a frame is waited for after a reset": (
        [DONE, sends(4), books(12), ALL_MADE, resets(4), frames(12), answers(12)],
        7,
    ),
    "the last answer comes in the packet of the close": (
        [DONE, sends(4), ALL_MADE, closes(0, before=answers(4))],
        4,
    ),
    "the HANDSHAKE_DONE comes after the close in its packet": (
        [sends(4), ALL_MADE, answers(4), closes(0, after=DONE)],
        4,
    ),
    "the testers own close is not the servers": (
        [sends(4), "call closes(0,false); call packet_ends"],
        BUDGET,
    ),
}
# The server reset every request, so the run shows too little of it.
ALL_RESET = {
    "every request was reset": (
        [DONE, sends(4), sends(12), ALL_MADE, resets(12), resets(4)],
        6,
    ),
    "every request was reset before the handshake was done": (
        [sends(4), ALL_MADE, resets(4), DONE],
        4,
    ),
    "the only answer was reset after its FIN": (
        [sends(4), ALL_MADE, answers(4), resets(4), DONE],
        5,
    ),
    "every request so far was reset": ([DONE, sends(4), resets(4)], BUDGET),
    "every request so far was reset and the server closes": (
        [DONE, sends(4), resets(4), application_closes(268)],
        4,
    ),
    "the last reset comes in the packet of the close": (
        [DONE, sends(4), ALL_MADE, closes(0, before=resets(4))],
        4,
    ),
    "the last reset and two closes come in one datagram": (
        [DONE, sends(4), ALL_MADE]
        + [f"{closes(0, before=resets(4))}; {application_closes(268)}"],
        4,
    ),
}
# The server closed the connection too early: also the connection and the code that
# the cause names.
CLOSED_EARLY = {
    "before any request": ([closes(0)], 1, "first", "0x0 of QUIC"),
    "before any answer": (
        [DONE, sends(4), ALL_MADE, application_closes(268)],
        4,
        "first",
        "0x10c of its application",
    ),
    "after some answers": (
        [DONE, sends(4), sends(12), ALL_MADE, answers(4), closes(0)],
        6,
        "first",
        "0x0 of QUIC",
    ),
    "after some answers and a reset": (
        [DONE, sends(4), sends(12), sends(20), ALL_MADE, answers(4), resets(12)]
        + [application_closes(7)],
        8,
        "first",
        "0x7 of its application",
    ),
    "before the last request is made": (
        [DONE, sends(4), answers(4), closes(0)],
        4,
        "first",
        "0x0 of QUIC",
    ),
    "before HANDSHAKE_DONE": (
        [sends(4), ALL_MADE, answers(4), closes(0)],
        4,
        "first",
        "0x0 of QUIC",
    ),
    "in the connection with early data": (
        [EARLY, sends(4, "zero_rtt"), EARLY_SENT, closes(12)],
        4,
        "second",
        "0xc of QUIC",
    ),
    "twice in one datagram": (
        [EARLY, f"{closes(12)}; {application_closes(268)}"],
        2,
        "second",
        "0xc of QUIC",
    ),
}


@pytest.fixture(scope="module")
def run_script(tmp_path_factory):
    """Build the rule beside the stand-in once; return a function that runs it."""
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    z3 = pytest.importorskip("z3")
    work = tmp_path_factory.mktemp("end_rule")
    shutil.copy(RULE, work)
    events = [
        f"    if script = {number} & tick = {tick} {{\n        {event}\n    }};"
        for number, (script, *_) in enumerate(
            {**SCRIPTS, **ALL_RESET, **CLOSED_EARLY}.values()
        )
        for tick, event in enumerate(script, start=1)
    ]
    text = STAND_IN.format(rule=RULE.stem, events="\n".join(events).rstrip(";"))
    (work / "scripts.ivy").write_text(text)
    built = generate(work, "scripts")
    binary = work / "scripts"
    assert binary.exists(), f"no binary:\n{built.stdout}\n{built.stderr}"
    z3_lib = str(Path(z3.__file__).parent / "lib")

    def run(number):
        """Return the number of steps that a script's run took, and its output."""
        ran = subprocess.run(
            [str(binary), f"script={number}", f"iters={BUDGET}", "seed=1"],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=60,
            env={
                **os.environ,
                "DYLD_LIBRARY_PATH": z3_lib,
                "LD_LIBRARY_PATH": z3_lib,
            },
        )
        lines = ran.stdout.splitlines()
        assert ran.returncode == 0, f"{ran.stdout}\n{ran.stderr[-2000:]}"
        assert lines[-1] == "test_completed"
        return sum(line.startswith("> step") for line in lines), ran.stdout

    return run


@pytest.mark.parametrize("name", SCRIPTS)
def test_the_connection_ends_when_every_sent_request_is_answered(run_script, name):
    _, steps = SCRIPTS[name]
    taken, out = run_script(list(SCRIPTS).index(name))
    assert taken == steps
    assert "test_inconclusive" not in out


@pytest.mark.parametrize("name", ALL_RESET)
def test_a_connection_with_every_request_reset_is_inconclusive(run_script, name):
    """It ends as soon as the server's word of the handshake has come too."""
    _, steps = ALL_RESET[name]
    taken, out = run_script(len(SCRIPTS) + list(ALL_RESET).index(name))
    assert taken == steps
    result = determine_verdict(out, "")
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["details"] == ["the server reset every request"]


@pytest.mark.parametrize("name", CLOSED_EARLY)
def test_a_connection_that_the_server_closes_early_ends_and_says_so(run_script, name):
    """It ends with the packet of the close, and names the close once."""
    _, steps, connection, code = CLOSED_EARLY[name]
    number = len(SCRIPTS) + len(ALL_RESET) + list(CLOSED_EARLY).index(name)
    taken, out = run_script(number)
    assert taken == steps
    result = determine_verdict(out, "")
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["details"] == [
        f"the server closed the {connection} connection, with the code {code}, before "
        "it had confirmed the handshake and answered every request"
    ]
    # After such a first connection the pair's script makes no second one.
    looks_for = re.findall(r'\*"(test_inconclusive\(.*)"\*\)', PAIR_SCRIPT.read_text())
    assert len(looks_for) == 1
    assert (looks_for[0] in out) == (connection == "first")


@pytest.fixture(scope="module")
def emitted(tmp_path_factory):
    """Return the C++ of both whole tests, by name."""
    return emit_quic_tests(tmp_path_factory.mktemp("early_data_cpp"), FIRST, SECOND)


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


@pytest.mark.parametrize("test", [FIRST, SECOND])
def test_the_rule_reads_what_the_frame_has_just_changed(emitted, test):
    stream = function(emitted, test, "frame__stream__handle")
    done = function(emitted, test, "frame__handshake_done__handle")
    reset = function(emitted, test, "frame__rst_stream__handle")

    finished = f"stream_finished[{test}::__tup__cid__unsigned(dcid,f.id)] = true;"
    assert in_order(stream, finished, "request_sent[f.id] = true;", "answered();")
    assert in_order(done, "handshake_done_recv = true;", "end_when_answered();")
    was_reset = f"stream_reset[{test}::__tup__cid__unsigned(dcid,f.id)] = true;"
    assert in_order(reset, was_reset, "end_when_answered();")


@pytest.mark.parametrize("test", [FIRST, SECOND])
@pytest.mark.parametrize("kind", ["connection", "application"])
def test_an_error_of_quic_fails_before_a_close_ends_the_test(emitted, test, kind):
    """The checks of what the server did wait for the end of the close's packet."""
    close = function(emitted, test, f"frame__{kind}_close__handle")
    set_first = "handle_transport_error(" if kind == "connection" else "connection_"
    checked = re.search(CHECK + "is_no_error", close).group()
    assert in_order(close, set_first, checked, "_finalize();", "closing_code = f.err_")
    assert in_order(close, "connection_closed = true;", "_finalize();")
    assert "request_test_end();" not in close

    packet = function(emitted, test, "packet_event")
    ends = braced_body(packet, "if(connection_closed)")
    assert in_order(ends, "server_closed = true;", "request_test_end();")
    assert not re.search(CHECK, packet[packet.index(ends) :])
    final = function(emitted, test, "_finalize")
    assert final.count("is_no_error") == 1
    assert in_order(final, "is_no_error", "close_is_being_handled();")


FINAL = """#include <cstdlib>
#include <iostream>
#include <map>
struct {{ void push_back(int) {{}} void pop_back() {{}} }} ___ivy_stack;
static int ___ivy_choose(int, const char *, int) {{ return 1; }}
static bool failed, all_reset, closed_early, in_a_close;
static void ivy_assert(bool holds, const char *) {{ failed |= !holds; }}
static void ivy_assume(bool holds, const char *) {{ failed |= !holds; }}
static bool shows_too_little() {{
    if (all_reset || closed_early) std::cout << "says so ";
    return all_reset || closed_early;
}}
static bool ext__shows_too_little() {{ return shows_too_little(); }}
static bool server_closed_early() {{ return closed_early; }}
static bool ext__server_closed_early() {{ return closed_early; }}
static bool close_is_being_handled() {{ return in_a_close; }}
static bool ext__close_is_being_handled() {{ return in_a_close; }}
int main(int argc, char **argv) {{
    if (argc != 8) return 0;
    all_reset = std::atoi(argv[1]);
    closed_early = std::atoi(argv[6]);
    in_a_close = std::atoi(argv[7]);
    const int the_cid = 1;
    const bool is_no_error = std::atoi(argv[3]),
               early_data_refused = std::atoi(argv[4]),
               tls_handshake_finished = std::atoi(argv[5]);
    std::map<int, int> conn_total_data;
    conn_total_data[the_cid] = std::atoi(argv[2]);
    {{{body}}}
    std::cout << (failed ? "fails" : "holds");
}}
"""


@pytest.fixture(scope="module")
def final_check(emitted, tmp_path_factory):
    """Return a function that runs the generated ``_finalize`` of a test."""
    folders = {}
    for test in (FIRST, SECOND):
        folders[test] = tmp_path_factory.mktemp("final_check")
        source = FINAL.format(body=function(emitted, test, "_finalize"))
        compile_and_run(source, folders[test], flags=("-std=c++11",))

    def run(
        test,
        all_reset,
        data,
        no_error=True,
        refused=False,
        finished=True,
        closed_early=False,
        in_a_close=False,
    ):
        state = [all_reset, data, no_error, refused, finished, closed_early, in_a_close]
        ran = subprocess.run(
            [str(folders[test] / "harness"), *(str(int(value)) for value in state)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return ran.stdout

    return run


@pytest.mark.parametrize("test", [FIRST, SECOND])
def test_only_reset_requests_excuse_a_server_that_sent_no_data(final_check, test):
    """Every other check of the end still holds for such a server."""
    assert final_check(test, all_reset=False, data=1) == "holds"
    assert final_check(test, all_reset=False, data=0) == "fails"
    for data in (0, 1):
        assert final_check(test, all_reset=True, data=data) == "says so holds"
        assert final_check(test, all_reset=True, data=data, no_error=False) == (
            "says so fails"
        )


def test_reset_requests_do_not_excuse_an_unfinished_handshake(final_check):
    """The other final checks hold, whatever the server resets."""
    assert final_check(SECOND, all_reset=True, data=0, finished=False) == (
        "says so fails"
    )
    # Refused early data is another connection's: its own line says it.
    assert final_check(SECOND, all_reset=True, data=0, refused=True) == "holds"


@pytest.mark.parametrize("test", [FIRST, SECOND])
@pytest.mark.parametrize("data", [0, 1])
def test_an_early_close_excuses_all_but_an_error(final_check, test, data):
    """No data need have come then, and the handshake need not be finished."""
    state = {"all_reset": False, "data": data, "finished": False}
    assert final_check(test, closed_early=True, **state) == "says so holds"
    assert final_check(test, closed_early=True, no_error=False, **state) == (
        "says so fails"
    )


@pytest.mark.parametrize("test", [FIRST, SECOND])
def test_a_close_that_is_being_handled_is_asked_only_for_an_error(final_check, test):
    """The rest of its packet may still bring the data."""
    state = {"all_reset": False, "data": 0, "finished": False, "in_a_close": True}
    assert final_check(test, **state) == "holds"
    assert final_check(test, no_error=False, **state) == "fails"


def test_refused_early_data_stays_the_only_cause_after_a_close(final_check):
    """A refusal and a close in one datagram: the refusal's line has said it."""
    state = {"all_reset": False, "data": 0, "refused": True, "closed_early": True}
    assert final_check(SECOND, **state) == "holds"


def test_the_refusal_is_read_after_the_servers_message_reached_tls(emitted):
    """The tester's own messages pass here too, and mean no refusal."""
    body = function(emitted, SECOND, "tls__handshake_data_event")

    assert in_order(
        body,
        "tls_api__lower__recv(",
        "loc__0 = dst_is_generated_tls(dst);",
        "if((!early_data_refused && loc__0)){",
        "early_data_refused = tls_api__upper__early_data_refused(0);",
        "if(early_data_refused){",
        "announce_refusal();",
        "request_test_end();",
    )
    assert "early_data_refused = false;" in function(emitted, SECOND, "__init")


def test_the_refusals_line_makes_the_verdict_inconclusive(emitted, tmp_path):
    line = function(emitted, SECOND, "announce_refusal")
    out = compile_and_run(
        f"#include <iostream>\n#define __ivy_out std::cout\nint main() {{{line}}}\n",
        tmp_path,
    )

    result = determine_verdict(out + "test_completed\n", "")
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["details"] == ["the server refused the early data"]


# The parameters whose limits a client remembers, the value that the test
# remembers of each, and what a limit that is left out counts for. No two
# remembered values are the same, so that a mix-up is seen.
REMEMBERED = {
    "initial_max_stream_data_uni": (100, 0),
    "initial_max_stream_data_bidi_remote": (200, 0),
    "initial_max_data": (300, 0),
    "initial_max_stream_data_bidi_local": (400, 0),
    "initial_max_stream_id_bidi": (500, 0),
    "initial_max_stream_id_uni": (550, 0),
    "active_connection_id_limit": (600, 2),
}
ACCEPTED = "if((zero_rtt_server_test && !early_data_refused && !is_client_hello))"


def test_only_a_server_that_accepts_must_keep_its_limits(emitted):
    """[rfc9000:7.4.1] binds "a server that accepts 0-RTT data". It names seven."""
    body = function(emitted, SECOND, "handle_client_transport_parameters")
    checked = re.compile(rf"{CHECK}.*?(\w+)_server_0rtt")

    assert sorted(checked.findall(braced_body(body, ACCEPTED))) == sorted(REMEMBERED)
    assert len(checked.findall(body)) == len(REMEMBERED)


@pytest.fixture(scope="module")
def judge(emitted):
    """Return a function that runs the generated end of the parameters' action.

    It gives the limits that the server states in a connection (None: left out)
    and the remembered ones, and gets the number of failed checks and the limits
    that are saved for the next connection. With ``kept``, it gets the two limits
    on streams that the tester keeps for its own requests instead. With ``client``,
    the parameters come in a client's hello, to a tester that plays the server.
    """
    body = function(emitted, SECOND, "handle_client_transport_parameters")
    block = body.rindex("{", 0, body.index("loc__now_"))
    part = braced_body(body[block:], "")

    def run(workdir, stated, remembered, accepts=True, kept=False, client=False):
        fields = "\n".join(
            f"    bool {name}__is_set; value_t {name}__value;" for name in REMEMBERED
        )
        saves = "\n".join(
            f"static void tls_api__upper__save_{name}(unsigned long long limit) "
            f'{{ std::cout << "{name} " << limit << std::endl; }}\n'
            f"static unsigned long long {name}_server_0rtt = {remembered[name]};"
            for name in REMEMBERED
        )
        states = "\n".join(
            f"    trans_params[scid].{name}__is_set = "
            f"{str(limit is not None).lower()};\n"
            f"    trans_params[scid].{name}__value = "
            f"value_t{{{limit or 0}, {limit or 0}}};"
            for name, limit in stated.items()
        )
        harness = f"""#include <iostream>
#include <map>
#include <vector>
struct value_t {{ unsigned long long stream_pos_32; unsigned stream_id_16; }};
struct trans_params_struct {{
{fields}
}};
{saves}
static std::vector<int> ___ivy_stack;
static int ___ivy_choose(int, const char *, int) {{ return 77; }}
static int failed;
static void ivy_assert(bool holds, const char *) {{ failed += !holds; }}
static void ivy_assume(bool holds, const char *) {{ failed += !holds; }}
int main() {{
    const bool zero_rtt_server_test = {str(not client).lower()};
    const bool is_client_hello = {str(client).lower()};
    const bool early_data_refused = {str(not accepts).lower()};
    std::map<int, trans_params_struct> trans_params;
    int scid = 0;
{states}
    {{{part}}}
    std::cout << "failed " << failed << std::endl
              << "bidi " << trans_params[scid].initial_max_stream_id_bidi__value
                                .stream_id_16 << std::endl
              << "uni " << trans_params[scid].initial_max_stream_id_uni__value
                               .stream_id_16 << std::endl;
    return 0;
}}
"""
        out = compile_and_run(harness, workdir, flags=("-std=c++11",))
        saved = dict(line.split() for line in out.splitlines())
        saved = {name: int(value) for name, value in saved.items()}
        streams = saved.pop("bidi"), saved.pop("uni")
        if kept:
            return streams
        return saved.pop("failed"), saved

    return run


@pytest.mark.parametrize("name", REMEMBERED)
@pytest.mark.parametrize("accepts", [True, False], ids=["accepts", "refuses"])
def test_only_a_limit_below_the_remembered_one_is_a_violation(
    judge, tmp_path, name, accepts
):
    """The other six are as they were. A server that refuses is never to blame."""
    before = {limit: value for limit, (value, _) in REMEMBERED.items()}
    for more, failed in ((-1, 1), (0, 0), (1, 0)):
        stated = {**before, name: before[name] + more}
        folder = tmp_path / str(more)
        folder.mkdir()
        assert judge(folder, stated, before, accepts) == (failed * accepts, stated)


@pytest.mark.parametrize("name", REMEMBERED)
def test_a_limit_left_out_counts_with_its_default(judge, tmp_path, name):
    """0, or 2 for active_connection_id_limit [rfc9000:18.2], compared and saved."""
    before = {limit: value for limit, (value, _) in REMEMBERED.items()}
    default = REMEMBERED[name][1]
    for remembered, failed in ((default, 0), (default + 1, 1)):
        folder = tmp_path / str(remembered)
        folder.mkdir()
        now = {**before, name: default}
        found = judge(folder, {**before, name: None}, {**before, name: remembered})
        assert found == (failed, now)


STREAMS = ["initial_max_stream_id_bidi", "initial_max_stream_id_uni"]


@pytest.mark.parametrize("name", STREAMS)
@pytest.mark.parametrize("limit", [0, 1, 200, 40_000, 65535, 65536, 100_000, 2**32 - 1])
def test_the_tester_keeps_no_stream_limit_that_the_solver_would_cut(
    judge, tmp_path, name, limit
):
    """The solver reads the last 16 bits of a limit: 0 of 65536, so no request.

    A stream has a number of 16 bits, so 65535 allows every one of them.
    """
    before = {other: value for other, (value, _) in REMEMBERED.items()}
    other = before[STREAMS[1 - STREAMS.index(name)]]
    kept = judge(tmp_path, {**before, name: limit}, before, kept=True)
    assert kept == (
        (min(limit, 65535), other) if name == STREAMS[0] else (other, min(limit, 65535))
    )


@pytest.mark.parametrize("name", STREAMS)
def test_a_clients_stream_limit_is_kept_in_the_same_way(judge, tmp_path, name):
    """A tester that plays the server opens streams too, within the client's limits."""
    before = {other: value for other, (value, _) in REMEMBERED.items()}
    kept = judge(tmp_path, {**before, name: 65536}, before, kept=True, client=True)
    expected = {**before, name: 65535}
    assert kept == tuple(expected[stream] for stream in STREAMS)


@pytest.mark.parametrize("name", STREAMS)
@pytest.mark.parametrize(
    ("limit", "remembered", "failed"),
    [(65536, 200, 0), (65536, 65536, 0), (65535, 65536, 1), (99_999, 100_000, 1)],
    ids=["raised", "same", "lowered-to-65535", "lowered"],
)
def test_a_stream_limit_above_16_bits_is_compared_and_saved_whole(
    judge, tmp_path, name, limit, remembered, failed
):
    """What the tester cuts for its own requests changes no verdict and no file."""
    before = {other: value for other, (value, _) in REMEMBERED.items()}
    stated = {**before, name: limit}
    assert judge(tmp_path, stated, {**before, name: remembered}) == (failed, stated)


@pytest.fixture(scope="module")
def held(tmp_path_factory):
    """Return a function that gives the number that a tester reads of a stream limit."""
    read = limits.build_reader("quic", tmp_path_factory.mktemp("stream_limits"))

    def run(limit):
        [[number]] = read("parameters", limits.varint(limit), "stream_id_16")
        return number

    return run


@pytest.mark.parametrize("name", STREAMS)
@pytest.mark.parametrize(
    ("first", "later", "failed"),
    [
        (100, 2**60, 0),
        (100, 2**32, 0),
        (2**60, 100, 1),
        (2**32, 65536, 1),
        (2**60, 2**60, 0),
        (2**60, 2**32 - 1, 0),
    ],
)
def test_a_stream_limit_above_32_bits_is_compared_as_the_largest_number(
    judge, held, tmp_path, name, first, later, failed
):
    """2^60 is not taken for 0, on either side of the comparison.

    The last case is the price: the server lowers its limit, which the standard
    forbids, but the number stays at the maximum or above, and no check fails.
    """
    before = {other: value for other, (value, _) in REMEMBERED.items()}
    stated = {**before, name: held(later)}
    assert judge(tmp_path, stated, {**before, name: held(first)}) == (failed, stated)
    assert stated[name] == min(later, 2**32 - 1)


@pytest.mark.parametrize("client", [False, True], ids=["server", "client"])
@pytest.mark.parametrize("name", STREAMS)
@pytest.mark.parametrize("limit", [2**32, 2**60])
def test_a_stream_limit_above_32_bits_lets_the_tester_open_streams(
    judge, held, tmp_path, name, limit, client
):
    """A tester that reads 0 there opens none, whichever side it plays."""
    before = {other: value for other, (value, _) in REMEMBERED.items()}
    kept = judge(tmp_path, {**before, name: held(limit)}, before, True, True, client)
    expected = {**before, name: 65535}
    assert kept == tuple(expected[stream] for stream in STREAMS)


def test_the_testers_own_server_states_the_limits_it_remembers():
    """A tester that lowers one would be the one that breaks [rfc9000:7.4.1].

    Read in both copies of the model: the attack model's tests do not compile. In the
    QUIC model each limit goes through an action, which a test can change.
    """
    models = [QUIC_MODEL.parent / "apt", QUIC_MODEL]
    for model in models:
        states = list(model.rglob("ivy_quic_server_0rtt_tp.ivy"))
        assert len(states) == 1
        text = states[0].read_text()
        if model == QUIC_MODEL:
            same = r"^action (announced_\w+)\(remembered:(\w+)\) returns \(limit:\2\) "
            same += r"= \{\n    limit := remembered\n\}$"
            for name, _ in re.findall(same, text, re.M):
                text = re.sub(rf" := {name}\((\w+)\);", r" := \1;", text)
        given = re.findall(r"^\s*(\w+)\.\w+ := (\w+)_server_0rtt;", text, re.M)
        assert sorted(limit for _, limit in given) == sorted(REMEMBERED)
        for variable, limit in given:
            assert re.search(rf"^    var {variable} : {limit};", text, re.M)
            assert len(re.findall(rf"^\s*{variable}\.\w+ := ", text, re.M)) == 1
            added = rf"^    tp\.transport_parameters := .*\.append\({variable}\);$"
            assert len(re.findall(added, text, re.M)) == 1
            assert re.search(
                added, text.partition(f" := {limit}_server_0rtt;")[2], re.M
            )
        tests = [
            path.read_text()
            for path in model.rglob("*.ivy")
            if "\ninclude ivy_quic_server_0rtt_tp" in path.read_text(errors="replace")
        ]
        assert len(tests) == 8
        for text in tests:
            fixed = re.findall(r"^\s*(\w+)_server_0rtt := \d+;", text, re.M)
            assert sorted(fixed) == sorted(REMEMBERED)


def test_the_attack_models_copy_has_the_same_limits():
    """No test of that copy compiles, so its text is read beside the other's."""
    table = re.compile(r"    # The seven limits that a client.*?\n\n", re.S)
    checks = re.compile(r"^\s*require now_.*;$", re.M)
    saves = re.compile(r"^\s*call tls_api\.upper\.save_.*\(now_.*;$", re.M)
    models = [QUIC_MODEL, QUIC_MODEL.parent / "apt/apt_protocols/quic"]
    texts = [(model / "quic_stack/quic_packet.ivy").read_text() for model in models]
    for part, count in ((table, 1), (checks, 7), (saves, 7)):
        found = [part.findall(text) for text in texts]
        assert found[0] == found[1]
        assert len(found[0]) == count
    # The copy has no name for a server that refuses.
    accepts = ["zero_rtt_server_test & ~early_data_refused", "zero_rtt_server_test"]
    for text, server in zip(texts, accepts):
        conditions = []
        for part in (checks, saves):
            above = text[: part.search(text).start()]
            conditions.append(re.findall(r"^    if (.*) \{$", above, re.M)[-1])
        assert conditions == [f"{server} & ~is_client_hello", "~is_client_hello"]


@pytest.mark.parametrize("model", ["quic", "apt/apt_protocols/quic"])
def test_each_model_declares_and_reads_the_seven_limits(model):
    """Read as text in both: the attack model's tests do not compile."""
    folder = QUIC_MODEL.parent / model
    declared = (folder / "quic_stack/quic_transport_parameters.ivy").read_text()
    names = re.findall(r"^function (\w+)_server_0rtt : \w+$", declared, re.M)
    assert sorted(names) == sorted(REMEMBERED)

    second = (folder / f"quic_tests/server_tests/{SECOND}.ivy").read_text()
    line = r"^    (\w+)_server_0rtt := tls_api\.upper\.get_(\w+)\(\);$"
    read = re.findall(line, second, re.M)
    assert sorted(read) == sorted((name, name) for name in REMEMBERED)


def test_only_the_testers_own_initial_moves_the_level_of_a_frame(emitted, tmp_path):
    """The generated end of packet_event runs on three Initial packets in a row.

    They are received or the tester's own, before or after the early data. A frame
    of the handshake level waits for its packet, which must have the queued level.
    The first and the third packet of a row are stored: an early-data packet of a
    client under test is compared with their identifiers.
    """
    body = function(emitted, SECOND, "packet_event")
    start = body.rindex("if(", 0, body.index("first_initial_send = true;"))
    end = "first_initial_send = false;"
    seen = body[start : body.index(end, start) + len(end)] + "}"
    harness = f"""#include <iostream>
#include <map>
enum {{ quic_packet_type__initial, quic_packet_type__handshake,
       quic_packet_type__zero_rtt }};
static void row(bool _generating, bool zero_rtt_sent) {{
    struct {{ int ptype; }} pkt = {{quic_packet_type__initial}};
    bool first_initial_send = false;
    const bool zero_rtt_allowed = true;
    int the_cid = 1, initial_scid = 0, initial_dcid = 0;
    std::map<int, int> queued_level;
    for (int packet = 1; packet <= 3; packet++) {{
        int loc__scid = 10 * packet, loc__dcid = loc__scid + 1;
        queued_level[the_cid] = quic_packet_type__handshake;
        {seen}
        std::cout << (queued_level[the_cid] == quic_packet_type__zero_rtt)
                  << " " << initial_scid << " " << initial_dcid << ", ";
    }}
    std::cout << std::endl;
}}
int main() {{
    row(false, false);
    row(false, true);
    row(true, true);
    row(true, false);
    return 0;
}}
"""
    out = compile_and_run(harness, tmp_path, flags=("-std=c++11",)).splitlines()

    kept = "0 10 11, 0 10 11, 0 30 31, "
    assert out == [kept, kept, kept, "1 10 11, 0 10 11, 1 30 31, "]


def test_each_packet_action_moves_the_level_only_for_the_testers_own_initial():
    """No early-data test compiles the three send_ack_eliciting actions: read them."""
    text = (QUIC_MODEL / "quic_stack/quic_packet.ivy").read_text()
    lines = [line.strip() for line in text.splitlines()]
    moved = "queued_level(the_cid) := quic_packet_type.zero_rtt;"
    before = [lines[n - 1] for n, line in enumerate(lines) if line.startswith(moved)]

    assert before == ["if _generating & ~zero_rtt_sent {"] * 4


def test_the_early_data_test_turns_the_comparison_on(emitted):
    """The model's own start turns it off; this test's comes after that."""
    init = function(emitted, SECOND, "__init")

    assert re.findall(r"zero_rtt_server_test = (\w+);", init)[-1] == "true"


def test_each_remembered_limit_is_read_from_its_own_file(emitted):
    """The last value that the test's start gives each limit is the saved one."""
    init = function(emitted, SECOND, "__init")
    given = dict(re.findall(r"(\w+)_server_0rtt = (?:ext__)?(.+);", init))

    assert {name: given[name] for name in REMEMBERED} == {
        name: f"tls_api__upper__get_{name}()" for name in REMEMBERED
    }


def test_a_refusal_leaves_out_only_the_checks_of_an_accepted_connection(emitted):
    body = function(emitted, SECOND, "_finalize")
    accepted = braced_body(body, "if((!early_data_refused && !loc__")
    always = body.replace(accepted, "")

    assert "conn_total_data[the_cid]" in accepted
    assert "tls_handshake_finished" in accepted
    assert re.search(CHECK + "is_no_error", always)
    assert len(re.findall(CHECK, body)) == 3


def test_the_early_packets_number_counts_for_the_1rtt_packets(emitted):
    """0-RTT and 1-RTT packets share one packet number space [rfc9000:12.3].

    One statement follows the other, so no condition holds for the second alone.
    """
    body = function(emitted, SECOND, "packet_event_coal_0rtt")
    of_type = f"last_pkt_num[{SECOND}::__tup__cid__quic_packet_type(loc__scid,"
    statements = "".join(line.strip() for line in body.splitlines())

    assert (
        f"{of_type}pkt.ptype)] = pkt.seq_num;"
        f"{of_type}quic_packet_type__one_rtt)] = pkt.seq_num;"
    ) in statements


def test_the_tester_closes_after_the_handshake_and_ends_after_its_close(emitted):
    """The early packet's number alone would let it close at once."""
    close = function(emitted, SECOND, "frame__connection_close__handle")
    generated = [braced_body(close[at:], "") for at in _starts(close)]
    assert any(re.search(CHECK + "handshake_done_recv,", part) for part in generated)

    packet = function(emitted, SECOND, "packet_event")
    sent = "if((_generating && conn_closed[the_cid] && !queued_close[the_cid]))"
    assert "request_test_end();" in braced_body(packet, sent)


def _starts(body):
    return [match.start() for match in re.finditer(r"if\(_generating\)", body)]
