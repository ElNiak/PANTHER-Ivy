"""A client that discards a Retry packet without a token is served, others fail.

``quic_client_test_retry_notoken`` plays a server that sends such a packet: "A client
MUST discard a Retry packet with a zero-length Retry Token field." [rfc9000:17.2.5.2]
A client that does so repeats its Initial packet to the connection ID that it chose
itself. The tester must be able to read that packet, and must not send a parameter that
only a client with a Retry packet accepts. A client that took the packet sends to the
packet's own connection ID. A run without a Retry packet is inconclusive.

Two legs read the model files as they are in this checkout:

- The test's rules for both kinds of packet, and the shim's rule for the keys of an
  Initial packet, are compiled beside a small stand-in for the QUIC model and run
  through scripts of packets.
- The whole test is emitted to C++, which shows that the Ivy compiler accepts it, and
  its transport parameters are read there.

The attack model's copy is compared as text: its QUIC tests do not compile. What a run
against a live client does is not tested here.
"""

import re
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, build_ivy_tester, emit_quic_tests

pytestmark = pytest.mark.unit

MODELS = Path(__file__).resolve().parents[1] / "protocol-testing"
NAME = "quic_client_test_retry_notoken"
IN_MODEL = f"quic_tests/client_tests/{NAME}.ivy"
TEST = MODELS / "quic" / IN_MODEL
SHIM = MODELS / "quic/quic_shims/quic_shim.ivy"

# The names that the rules use, declared as in the QUIC model but with narrower sorts.
# A client's packet is handled while _generating is false.
STAND_IN = """\
#lang ivy1.7

type cid
interpret cid -> bv[4]
type version
interpret version -> bv[32]
type stream_pos
interpret stream_pos -> bv[4]
type pkt_num
interpret pkt_num -> bv[4]
type address
interpret address -> bv[1]
type itoken
interpret itoken -> bv[1]
type count
interpret count -> bv[4]
type data_count
interpret data_count -> bv[4]
object stream_data = {{
    type this = struct {{ end : stream_pos }}
}}
object quic_packet_type = {{
    type this = {{initial, zero_rtt, handshake, one_rtt, retry}}
}}
object ip = {{
    object endpoint = {{
        type this = struct {{ addr : address, tester : bool }}
    }}
}}
object quic_packet = {{
    type this = struct {{
        ptype : quic_packet_type,
        pversion : version,
        dst_cid : cid,
        src_cid : cid,
        token : stream_data
    }}
    action long(pkt:this) returns(res:bool) = {{
        res := pkt.ptype ~= quic_packet_type.one_rtt
    }}
}}
object quic_packet_retry = {{
    type this = struct {{
        ptype : quic_packet_type,
        pversion : version,
        dst_cid : cid,
        src_cid : cid,
        token : stream_data,
        integrity_token : itoken
    }}
}}
object client = {{ individual ep : ip.endpoint }}
object server = {{ individual ep : ip.endpoint }}
import action tag_is_over(odcil:stream_pos,odcid:cid,dcil:stream_pos,dcid:cid,
                          scil:stream_pos,scid:cid)
import action knows_there_is_no_token(yes:bool)
object prot = {{
    action retry_integrity_tag(odcil:stream_pos,odcid:cid,v:version,dcil:stream_pos,
                               dcid:cid,scil:stream_pos,scid:cid,token:stream_data,
                               seq:pkt_num,h:count,b:bool) returns (x:stream_data) = {{
        call tag_is_over(odcil,odcid,dcil,dcid,scil,scid);
        x := token
    }}
}}

individual initial_version : version
individual client_initial_dcil : stream_pos
individual client_initial_dcid : cid
individual client_initial_scil : stream_pos
individual client_initial_scid : cid
individual client_initial_rcid : cid
function last_pkt_num(C:cid,L:quic_packet_type) : pkt_num
function retry_token(C:cid) : stream_data
relation retry_sent(C:cid)
relation retry_response(C:cid)
relation retry_client_test
relation zero_length_token
relation initial_keys_set(C:cid)
relation tp_client_set
relation negocation_of_version(E:ip.endpoint)
relation conn_requested(S:ip.endpoint,D:ip.endpoint,C:cid)
relation conn_seen(C:cid)
relation connected(C:cid)
individual the_cid : cid
function conn_total_data(C:cid) : data_count
individual key_of : cid
individual has_key : bool
individual tick : count
parameter script : count = 0

action bytes_to_itoken(x:stream_data) returns (t:itoken) = {{ t := 0 }}
action show_version(v:version) = {{ }}
action show_version_retry(v:version) = {{ }}
action show_token_retry(x:stream_data) = {{ }}
action show_iretryb(x:stream_data) = {{ }}
action show_iretry(t:itoken) = {{ }}
import action reads(c:cid)
import action cannot_read(c:cid)
import action sent_retry(c:cid,length:stream_pos)

action packet_event(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet) = {{
    call reads(pkt.dst_cid)
}}
action packet_event_retry(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet_retry) = {{
    retry_token(pkt.src_cid) := pkt.token;
    retry_sent(pkt.src_cid) := true;
    retry_response(pkt.src_cid) := true;
    initial_keys_set(pkt.src_cid) := false;
    tp_client_set := false;
    call sent_retry(pkt.src_cid,pkt.token.end);
    call knows_there_is_no_token(zero_length_token)
}}

after init {{
    client.ep.addr := 1;
    client.ep.tester := false;
    server.ep.addr := 1;
    server.ep.tester := true;
    initial_version := 1;
    client_initial_dcil := 6;
    client_initial_dcid := {own};
    client_initial_scil := 7;
    client_initial_scid := {source};
    retry_sent(C) := false;
    retry_response(C) := false;
    retry_client_test := false;
    zero_length_token := false;
    initial_keys_set(C) := false;
    tp_client_set := false;
    negocation_of_version(E) := false;
    conn_seen(C) := false;
    connected(C) := false;
    the_cid := {source};
    conn_total_data(C) := 0;
    has_key := false;
    tick := 0
}}

after init {{{start}}}

before packet_event(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet) {{{packet}}}

before packet_event_retry(src:ip.endpoint,dst:ip.endpoint,
                          pkt:quic_packet_retry) {{{retry}}}

action from_network(yes:bool) = {{
    <<<
    _generating = !yes;
    >>>
}}

action comes(dcid:cid,ptype:quic_packet_type,length:stream_pos) = {{
    var src := client.ep;
    var pkt : quic_packet;
    pkt.ptype := ptype;
    pkt.pversion := 1;
    pkt.dst_cid := dcid;
    pkt.src_cid := {source};
    pkt.token.end := length;
    if ptype = quic_packet_type.initial {{
        tp_client_set := true
    }};
    if ptype = quic_packet_type.initial & ({keys}) {{
        key_of := dcid;
        has_key := true;
        initial_keys_set(dcid) := true
    }};
    if ptype ~= quic_packet_type.initial | has_key & key_of = dcid {{
        call from_network(true);
        call packet_event(src,server.ep,pkt);
        call from_network(false);
        conn_total_data(the_cid) := 1
    }} else {{
        call cannot_read(dcid)
    }}
}}

action retries(length:stream_pos) = {{
    var pkt : quic_packet_retry;
    pkt.ptype := quic_packet_type.retry;
    pkt.pversion := initial_version;
    pkt.token.end := length;
    call packet_event_retry(server.ep,client.ep,pkt)
}}

action step = {{
    tick := tick + 1;
{events}
}}

action say_no_retry_packet_was_sent = {{{say}}}

action _finalize = {{{final}}}

export step
export _finalize
"""

SOURCE, OWN, OF_THE_TESTER, OF_THE_RETRY = 1, 2, 3, 5
RETRY = "call retries(0)"
SENT = f"< sent_retry({OF_THE_RETRY},0)"


def initial(dcid, token=0):
    """Return the event: the client sends an Initial packet."""
    return f"call comes({dcid},quic_packet_type.initial,{token})"


def later(dcid, kind):
    """Return the event: the client sends a packet without a token."""
    return f"call comes({dcid},quic_packet_type.{kind},0)"


FIRST = [initial(OWN), RETRY]
ANOTHER_VERSION = "negocation_of_version(client.ep) := true"
READS, CANNOT_READ = "< reads({})".format, "< cannot_read({})".format
# Each script is a list of packets, and what the tester says of them. The last line is
# the end of the run: a rule stops it, or the final check judges it.
SCRIPTS = {
    "a client that repeats its first packet is served": (
        [*FIRST, initial(OWN), later(OF_THE_TESTER, "handshake")],
        [CANNOT_READ(OWN), SENT, READS(OWN), READS(OF_THE_TESTER), "passes"],
    ),
    "a client that repeats it often is served": (
        [*FIRST, initial(OWN), initial(OWN), initial(OF_THE_TESTER)],
        [CANNOT_READ(OWN), SENT, READS(OWN), READS(OWN), READS(OF_THE_TESTER)]
        + ["passes"],
    ),
    "a token of the clients own is no answer": (
        [*FIRST, initial(OWN, token=4)],
        [CANNOT_READ(OWN), SENT, READS(OWN), "passes"],
    ),
    "a client that answers fails": (
        [*FIRST, initial(OF_THE_RETRY)],
        [CANNOT_READ(OWN), SENT, "fails"],
    ),
    "a client that answers late fails": (
        [*FIRST, initial(OWN), initial(OF_THE_RETRY)],
        [CANNOT_READ(OWN), SENT, READS(OWN), "fails"],
    ),
    "a client that uses the identifier in a later packet fails": (
        [*FIRST, initial(OWN), later(OF_THE_RETRY, "handshake")],
        [CANNOT_READ(OWN), SENT, READS(OWN), "fails"],
    ),
    "nothing is read before the Retry packet": (
        [initial(OWN), initial(OWN), RETRY, initial(OWN)],
        [CANNOT_READ(OWN), CANNOT_READ(OWN), SENT, READS(OWN), "passes"],
    ),
    "the tester waits for the client with its Retry packet": ([RETRY], ["fails"]),
    "the tester sends no Retry packet with a token": (
        [initial(OWN), "call retries(1)"],
        [CANNOT_READ(OWN), "fails"],
    ),
    "a client that sends nothing after the Retry packet fails": (
        FIRST,
        [CANNOT_READ(OWN), SENT, "fails"],
    ),
    "without a Retry packet the run is inconclusive": (
        [initial(OWN), initial(OWN)],
        [CANNOT_READ(OWN), CANNOT_READ(OWN), "is inconclusive"],
    ),
    "it is so too when the tester could read the client": (
        [ANOTHER_VERSION, initial(OWN), later(OF_THE_TESTER, "handshake")],
        [READS(OWN), READS(OF_THE_TESTER), "is inconclusive"],
    ),
    "the tester sends one Retry packet": (
        [*FIRST, initial(OWN), RETRY],
        [CANNOT_READ(OWN), SENT, READS(OWN), "fails"],
    ),
}


@pytest.fixture(scope="module")
def tester(tmp_path_factory):
    """Build the test's rules beside the stand-in; every script is in it."""
    text = TEST.read_text()
    # What decides whether an Initial packet's connection ID gives the keys
    [keys] = re.findall(
        r"else if (\(~initial_keys_set\(dcid\).*) \{$", SHIM.read_text(), re.M
    )
    events = "".join(
        f"    if script = {number} & tick = {step} {{ {event} }};\n"
        for number, (packets, _) in enumerate(SCRIPTS.values())
        for step, event in enumerate(packets, 1)
    )
    source = STAND_IN.format(
        source=SOURCE,
        own=OWN,
        start=braced_body(text, "after init "),
        packet=braced_body(text, "before packet_event("),
        retry=braced_body(text, "before packet_event_retry("),
        keys=keys,
        say=braced_body(text, "action say_no_retry_packet_was_sent = "),
        final=braced_body(text, "export action _finalize = "),
        events=events.rstrip().rstrip(";"),
    )
    folder = tmp_path_factory.mktemp("retry_without_a_token")
    return build_ivy_tester(source, folder, "retry_without_a_token")


@pytest.mark.parametrize("name", SCRIPTS)
def test_what_the_tester_makes_of_a_client(tester, name):
    """It serves the client that discards the packet, and stops at the other one."""
    packets, expected = SCRIPTS[name]
    number = list(SCRIPTS).index(name)
    ran = tester(f"script={number}", f"iters={len(packets)}", "seed=1")
    # A failed rule gives a second line when its source file is not found.
    before, *failed = re.split("(?:assertion|assumption)_failed", ran.stdout)
    said = re.findall(r"^< (?:reads|cannot_read|sent_retry)\(.*\)$", before, re.M)
    end = "is inconclusive" if "\ntest_inconclusive(" in before else "passes"
    said.append("fails" if failed else end)
    assert failed or "test_completed" in before
    assert said == expected, ran.stdout + ran.stderr


def test_only_the_missing_token_is_wrong_with_the_retry_packet(tester):
    """A client may discard it for a wrong integrity tag as well, and hide behind that.

    The tag is over the identifier that the client chose for the server at first. The
    mark says that there was no token: without it the model would demand the parameter
    retry_source_connection_id of the tester itself.
    """
    number = list(SCRIPTS).index("a client that repeats its first packet is served")
    ran = tester(f"script={number}", "iters=4", "seed=1")
    said = re.findall(
        r"^< (tag_is_over|knows_there_is_no_token)(.*)$", ran.stdout, re.M
    )
    assert said == [
        ("tag_is_over", f"(6,{OWN},7,{SOURCE},8,{OF_THE_RETRY})"),
        ("knows_there_is_no_token", "(1)"),
    ], (
        ran.stdout + ran.stderr
    )


def test_the_compiler_accepts_the_test_and_its_parameters_fit(tmp_path):
    """A client without a Retry packet has to refuse a retry_source_connection_id.

    "presence of the retry_source_connection_id transport parameter when no Retry packet
    was received" is one of the errors in [rfc9000:7.3].
    """
    emitted = emit_quic_tests(tmp_path, NAME)[NAME]
    made = braced_body(
        emitted, f"{NAME}::quic_transport_parameters {NAME}::make_transport_parameters("
    )

    sent = re.findall(
        r"____append\(tp\.transport_parameters, .*twrap<.*?::(\w+)>", made
    )
    assert len(sent) == made.count("____append(")
    assert sent.count("original_destination_connection_id") == 1
    assert sent.count("initial_source_connection_id") == 1
    assert "retry_source_connection_id" not in made


def test_the_attack_model_has_the_same_test():
    """It cannot be compiled, so only its text can show that it follows."""
    copy = MODELS / "apt/apt_protocols/quic" / IN_MODEL
    assert copy.read_text() == TEST.read_text()
