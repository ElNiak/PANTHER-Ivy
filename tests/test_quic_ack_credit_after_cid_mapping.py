"""A QUIC packet sent to a mapped connection ID is booked to its real sender.

A short-header packet carries no source connection ID, so the QUIC models look
its sender up from the destination ID (``connected_to``). An endpoint can give
out more IDs with NEW_CONNECTION_ID, and the models map such an ID back to the
endpoint's first one (``cid_to_aid``). ``connected_to`` knows only first IDs,
so the mapping has to come before the lookup. When it comes after, the packet
is booked to nobody: its receiver earns no acknowledgement credit, and the
check that an endpoint sends no more ACK-only packets than its credit allows
ends up refusing correct ones.

Two legs read the model files as they are in this checkout:

- The state-update part of each packet event is taken out of its model and
  compiled into one stand-in model, which declares only the state these parts
  name. It is built with the host's ``g++`` against the ``z3`` package's
  library, and run once: each update gets packets sent to the receiver's first
  ID and to an ID mapped to it, each time an ack-eliciting one, an ACK-only one
  and a closing one. Read back are the credits, the sender's queues and queue
  flags, and what is recorded about the sender: a close, a draining packet, the
  address it sent from and its highest non-probing packet number. Among the
  states not read are ``ack_eliciting_threshold_current_val``, because the
  models only print it, and ``last_pkt_num``, because the only updates that
  write it admit no short header. The packet is a short-header one in every
  case, although some of the events admit only long headers, which carry the
  source ID and never reach the lookup.
- Every one-line sender lookup, ``var <sender> := <packet's ID> if <long header>
  else connected_to(<ID>)``, is found by its content, and the mapping of the
  same ID must stand before it. A lookup written in another way, such as an
  ``if`` statement with an assignment in each branch, is not found.
"""

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import NamedTuple

import pytest

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
MODELS = PANTHER_IVY_ROOT / "protocol-testing"

QUIC = "quic/quic_stack"
ATTACKS = "quic/quic_attacks_stack"
APT = "apt/apt_protocols/quic/quic_stack"
APT_LIFECYCLE = "apt/apt_lifecycle/quic_apt_lifecycle"

# Each model file with the packet events whose update looks the sender up.
EVENTS = {
    f"{QUIC}/quic_packet.ivy": (
        "packet_event",
        "send_ack_eliciting_handshake_packet",
        "send_ack_eliciting_application_packet",
        "send_ack_eliciting_initial_packet",
    ),
    f"{QUIC}/quic_packet_0rtt.ivy": ("packet_event_0rtt",),
    f"{QUIC}/quic_packet_coal_0rtt.ivy": ("packet_event_coal_0rtt",),
    f"{ATTACKS}/forged_quic_packet.ivy": ("forged_packet_event",),
    f"{ATTACKS}/forged_initial_protected_quic_packet.ivy": (
        "modify_protected_packet_event",
    ),
    f"{ATTACKS}/forged_sh_protected_quic_packet.ivy": (
        "modify_protected_packet_event",
    ),
    f"{ATTACKS}/replayed_quic_packet_0rtt.ivy": ("replayed_packet_event_0rtt",),
    f"{APT}/quic_packet.ivy": (
        "packet_event",
        "send_ack_eliciting_handshake_packet",
        "send_ack_eliciting_application_packet",
        "send_ack_eliciting_initial_packet",
    ),
    f"{APT}/quic_packet_0rtt.ivy": ("packet_event_0rtt",),
    f"{APT}/quic_packet_coal_0rtt.ivy": ("packet_event_coal_0rtt",),
    f"{APT_LIFECYCLE}/malicious_quic_packet.ivy": (
        "open_connection",
        "malicious_packet_event",
    ),
}
CASES = [(name, event) for name, events in EVENTS.items() for event in events]
CASE_IDS = [f"{name[:-4]}-{event}" for name, event in CASES]

# The coalesced event looks up a sender for each of its two packets. Its update
# clears the sender's queue flags for the first packet, then reads them again
# for the second, so its credit does not tell an ack-eliciting packet from an
# ACK-only one. Its credit is compared between the two IDs only.
COALESCED = "packet_event_coal_0rtt"
SINGLE = [i for i, (_, event) in enumerate(CASES) if event != COALESCED]
SINGLE_IDS = [CASE_IDS[i] for i in SINGLE]

# What the sender's packet holds: ack-eliciting frames, only ACK frames, or a
# CONNECTION_CLOSE from a sender in the draining state.
KINDS = ("eliciting", "ack_only", "closing")


class Booked(NamedTuple):
    """The state one update leaves behind, of the IDs that the test follows."""

    receiver_credit: int
    sender_credit: int
    nobody_credit: int
    sender_queue: int
    sender_queue_rtt: int
    sender_flags_clear: bool
    sender_seen: bool
    close_recorded: bool
    draining_recorded: bool
    address_recorded: bool
    highest_non_probing: int
    close_queued: bool
    malicious_queued: bool

    @property
    def credits(self) -> tuple[int, int, int]:
        """The receiver's, the sender's and nobody's credit."""
        return self.receiver_credit, self.sender_credit, self.nobody_credit


# A one-line sender lookup: the sender is taken from the packet or, on a short
# header, from connected_to.
LOOKUP = re.compile(
    r"var\s+\w+\s*(?::\s*\w+\s*)?:=[^;{}]*?\bif\b[^;{}]*?"
    r"\belse\s+connected_to\s*\(\s*([^()]*?)\s*\)"
)

RUNNER = """
import sys
sys.path.insert(0, {root!r})
import ivy.ivy_to_cpp as m
sys.argv = ["ivy_to_cpp", "target=test", "build=true", "{name}.ivy"]
m.main()
"""

# Connection IDs: 1 is the sender's, 2 the receiver's first one, 3 an ID mapped
# to the receiver, and 0 belongs to nobody: connected_to gives it for an ID it
# does not know.
STAND_IN = """\
#lang ivy1.7

type cid
interpret cid -> bv[2]
type pkt_num
interpret pkt_num -> bv[4]
type update_id
interpret update_id -> bv[8]
type packet_kind = {eliciting, ack_only, closing}
type version
interpret version -> bv[1]
type stream_data
interpret stream_data -> bv[1]
object quic_packet_type = {
    type this = {initial, handshake, zero_rtt, one_rtt}
}
object ip = {
    type endpoint
    interpret endpoint -> bv[1]
}
object frame = {
    object arr = {
        type this
        interpret this -> bv[1]
        individual empty : this
    }
}
object packet = {
    type this = struct {
        ptype : quic_packet_type,
        ptype_i : quic_packet_type,
        pversion : version,
        pversion_i : version,
        dst_cid : cid,
        dst_cid_i : cid,
        src_cid : cid,
        src_cid_i : cid,
        token : stream_data,
        token_i : stream_data,
        seq_num : pkt_num,
        seq_num_i : pkt_num
    }
    action long(pkt:this) returns(res:bool) = {
        res := pkt.ptype ~= quic_packet_type.one_rtt;
    }
}

# What the updates name.

relation conn_seen(C:cid)
relation conn_draining(C:cid)
relation draining_pkt_sent(C:cid)
function last_pkt_num(C:cid,L:quic_packet_type) : pkt_num
function ack_credit(C:cid) : pkt_num
relation connected(C:cid)
function connected_to(C:cid) : cid
relation cid_mapped(C:cid)
function cid_to_aid(C:cid) : cid
function cid_to_token(C:cid) : stream_data
individual initial_token : stream_data
relation conn_requested(S:ip.endpoint,D:ip.endpoint,C:cid)
function hi_non_probing(C:cid) : pkt_num
relation hi_non_probing_endpoint(C:cid,E:ip.endpoint)
relation pkt_has_close(C:cid,L:quic_packet_type,N:pkt_num)
relation first_initial_send
relation zero_rtt_allowed
relation zero_rtt_sent
individual initial_scid : cid
individual initial_dcid : cid
individual the_cid : cid
individual server_cid : cid
function queued_level(C:cid) : quic_packet_type
function queued_frames(C:cid) : frame.arr
function queued_frames_rtt(C:cid) : frame.arr
function num_queued_frames(C:cid) : pkt_num
function num_queued_frames_rtt(C:cid) : pkt_num
relation queued_non_probing(C:cid)
relation queued_non_ack(C:cid)
relation queued_close(C:cid)
relation queued_ack_eliciting(C:cid)
relation malicous_frame_present(C:cid)
individual num_ack_eliciting_pkt : pkt_num
individual num_ack_pkt : pkt_num
function ack_eliciting_threshold_current_val(C:cid) : pkt_num
function number_of_open_connection(E:ip.endpoint) : pkt_num

object time_api = {
    object c_timer = {
        individual now_millis_last_bp : pkt_num
    }
}
object tls_extension = {
    type this
    interpret this -> bv[1]
}
object tls_extensions = {
    type this
    interpret this -> bv[1]
    individual empty : this
    action append(a:this,x:tls_extension) returns (a:this) = {}
}
individual make_transport_parameters : tls_extension
object tls_api = {
    type id
    interpret id -> bv[1]
    object upper = {
        action create(c:tls_api.id,is_client:bool,e:tls_extensions) = {}
    }
}
function src_tls_id(E:ip.endpoint) : tls_api.id
action tls_client_initial_request(src:ip.endpoint,dst:ip.endpoint,
                                  c:cid,v:version,i:tls_api.id) = {}
action show_initial_request_initial = {}
action show_current_time_debug_event(t:pkt_num) = {}
action show_number_of_open_connection(e:ip.endpoint,n:pkt_num) = {}

import action booked(which:update_id,to_mapped_id:bool,kind:packet_kind,
                     receiver_credit:pkt_num,sender_credit:pkt_num,
                     nobody_credit:pkt_num,sender_queue:pkt_num,
                     sender_queue_rtt:pkt_num,sender_flags_clear:bool,
                     sender_seen:bool,close_recorded:bool,
                     draining_recorded:bool,address_recorded:bool,
                     highest_non_probing:pkt_num,
                     close_queued:bool,malicious_queued:bool)

action prepare(kind:packet_kind) = {
    the_cid := 1;
    server_cid := 2;
    connected(C) := C = 1 | C = 2;
    connected_to(C) := 0;
    connected_to(1) := 2;
    connected_to(2) := 1;
    cid_mapped(C) := C = 3;
    cid_to_aid(C) := 0;
    cid_to_aid(3) := 2;
    ack_credit(C) := 4;
    conn_seen(C) := false;
    conn_draining(C) := false;
    conn_draining(1) := kind = closing;
    draining_pkt_sent(C) := false;
    pkt_has_close(C,L,N) := false;
    first_initial_send := false;
    zero_rtt_allowed := false;
    zero_rtt_sent := false;
    hi_non_probing(C) := 0;
    hi_non_probing_endpoint(C,E) := false;
    frame.arr.empty := 0;
    queued_frames(C) := frame.arr.empty;
    queued_frames(1) := 1;
    queued_frames_rtt(C) := frame.arr.empty;
    queued_frames_rtt(1) := 1;
    num_queued_frames(C) := 0;
    num_queued_frames(1) := 1;
    num_queued_frames_rtt(C) := 0;
    num_queued_frames_rtt(1) := 1;
    queued_non_probing(C) := false;
    queued_non_probing(1) := kind = closing;
    queued_close(C) := false;
    queued_close(1) := kind = closing;
    queued_ack_eliciting(C) := false;
    queued_ack_eliciting(1) := kind = eliciting;
    queued_non_ack(C) := false;
    queued_non_ack(1) := kind ~= ack_only;
    malicous_frame_present(C) := false;
    malicous_frame_present(1) := kind = closing;
}

action short_header_packet(c:cid) returns (pkt:packet) = {
    pkt.ptype := quic_packet_type.one_rtt;
    pkt.ptype_i := quic_packet_type.one_rtt;
    pkt.dst_cid := c;
    pkt.dst_cid_i := c;
    pkt.src_cid := 0;
    pkt.src_cid_i := 0;
    pkt.seq_num := 1;
    pkt.seq_num_i := 1;
}

action report(which:update_id,to_mapped_id:bool,kind:packet_kind) = {
    call booked(which,to_mapped_id,kind,
                ack_credit(2),ack_credit(1),ack_credit(0),
                num_queued_frames(1),num_queued_frames_rtt(1),
                ~queued_non_probing(1) & ~queued_non_ack(1)
                    & ~queued_ack_eliciting(1)
                    & (num_queued_frames(1) = 0
                       -> queued_frames(1) = frame.arr.empty)
                    & (num_queued_frames_rtt(1) = 0
                       -> queued_frames_rtt(1) = frame.arr.empty),
                conn_seen(1),
                pkt_has_close(1,quic_packet_type.one_rtt,1),
                draining_pkt_sent(1),hi_non_probing_endpoint(1,0),
                hi_non_probing(1),
                queued_close(1),malicous_frame_present(1));
}
"""

UPDATE = """
action update_{index}(src:ip.endpoint,dst:ip.endpoint,pkt:packet) = {{}}

after update_{index}(src:ip.endpoint,dst:ip.endpoint,pkt:packet) {{
{body}
}}

action try_{index}(to_mapped_id:bool,kind:packet_kind) = {{
    var src : ip.endpoint := 0;
    var dst : ip.endpoint := 1;
    call prepare(kind);
    call update_{index}(src,dst,short_header_packet(3 if to_mapped_id else 2));
    call report({index},to_mapped_id,kind);
}}
"""


def _update_part(name: str, event: str) -> str:
    """Return the state-update part of one packet event.

    The part starts after the ``...`` that ends the event's checks, and is cut
    after its last statement that clears the sender's ack-eliciting flag. What
    follows that statement does not concern the packet: a flag that the event
    resets or, in ``open_connection``, the next connection's set-up.

    Args:
        name: The model file, relative to ``protocol-testing``.
        event: The packet event's action name.

    Returns:
        The part's text, with the APT models' name for a frame array replaced
        by the one the other models use.
    """
    text = (MODELS / name).read_text()
    monitors = re.findall(
        rf"^around {event}\(.*?^\}}", text, flags=re.MULTILINE | re.DOTALL
    )
    assert len(monitors) == 1, f"{len(monitors)} monitors of {event} in {name}"
    checks, dots, update = monitors[0].partition("\n    ...\n")
    assert dots, f"{event} in {name} has no update part"
    ends = list(
        re.finditer(r"^    queued_ack_eliciting\(\w+\) := false;", update, re.MULTILINE)
    )
    assert ends, f"{event} in {name} never clears the sender's queue"
    return update[: ends[-1].end()].replace("quic_frame.arr", "frame.arr")


@pytest.fixture(scope="module")
def booked(tmp_path_factory):
    """Run every update once per packet kind.

    Returns:
        A dict from (update index, sent to the mapped ID, packet kind) to the
        state that the update leaves behind.
    """
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    z3 = pytest.importorskip("z3")
    model = [STAND_IN]
    step = []
    for index, (name, event) in enumerate(CASES):
        model.append(UPDATE.format(index=index, body=_update_part(name, event)))
        for to_mapped_id in ("false", "true"):
            for kind in KINDS:
                step.append(f"    call try_{index}({to_mapped_id},{kind});")
    model.append("action step = {\n" + "\n".join(step) + "\n}\n\nexport step\n")
    work = tmp_path_factory.mktemp("ack_credit")
    stem = "ack_credit_updates"
    (work / f"{stem}.ivy").write_text("\n".join(model))
    runner = textwrap.dedent(RUNNER.format(root=str(PANTHER_IVY_ROOT), name=stem))
    gen = subprocess.run(
        [sys.executable, "-B", "-c", runner],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=600,
    )
    binary = work / stem
    assert binary.exists(), f"no binary:\n{gen.stdout[-4000:]}\n{gen.stderr[-4000:]}"
    z3_lib = str(Path(z3.__file__).parent / "lib")
    run = subprocess.run(
        [str(binary), "iters=1", "seed=1"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
        env=dict(os.environ, DYLD_LIBRARY_PATH=z3_lib, LD_LIBRARY_PATH=z3_lib),
    )
    assert run.returncode == 0, f"{run.stdout[-2000:]}\n{run.stderr[-2000:]}"
    states = {}
    for line in run.stdout.splitlines():
        if not line.startswith("< booked("):
            continue
        index, to_mapped_id, kind, *fields = line[
            len("< booked(") : line.rindex(")")
        ].split(",")
        # The program prints a bool as 0 or 1.
        states[int(index, 0), bool(int(to_mapped_id)), kind] = Booked(
            *(
                convert(int(x, 0))
                for convert, x in zip(
                    Booked.__annotations__.values(), fields, strict=True
                )
            )
        )
    assert len(states) == 2 * len(KINDS) * len(CASES)
    return states


def _check_records_of_a_closing_packet(event, state):
    """Check what an event's update records about the sender of a close.

    The 0-RTT events' updates have no such records, and only the malicious
    packet event's update names malicious frames. The coalesced event's update
    clears the queue flags for its first packet before it reads them for its
    second, so of these records only the draining packet is sure there.

    Args:
        event: The packet event's action name.
        state: The state its update left behind.
    """
    assert not state.close_queued
    assert state.sender_flags_clear
    if event == "malicious_packet_event":
        assert not state.malicious_queued
    if event.endswith("packet_event_0rtt"):
        return
    assert state.draining_recorded
    if event != COALESCED:
        assert state.close_recorded
        assert state.address_recorded
        assert state.highest_non_probing == 1


@pytest.mark.parametrize("index", SINGLE, ids=SINGLE_IDS)
def test_an_ack_eliciting_packet_credits_its_receiver(booked, index):
    """Sent to a mapped ID, it raises only its receiver's credit."""
    assert booked[index, True, "eliciting"].credits == (5, 4, 4)


@pytest.mark.parametrize("index", SINGLE, ids=SINGLE_IDS)
def test_an_ack_only_packet_spends_its_senders_credit(booked, index):
    """Sent to a mapped ID, it lowers only its sender's credit."""
    assert booked[index, True, "ack_only"].credits == (4, 3, 4)


@pytest.mark.parametrize("index", range(len(CASES)), ids=CASE_IDS)
def test_a_closing_packet_is_recorded_for_its_sender(booked, index):
    """Sent to a mapped ID, its close, draining state and address are kept."""
    _check_records_of_a_closing_packet(CASES[index][1], booked[index, True, "closing"])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("index", range(len(CASES)), ids=CASE_IDS)
def test_a_mapped_id_books_the_packet_as_the_first_id_does(booked, index, kind):
    """Both IDs of one endpoint leave the same state behind."""
    assert booked[index, True, kind] == booked[index, False, kind]


@pytest.mark.parametrize("index", range(len(CASES)), ids=CASE_IDS)
def test_a_packet_to_the_first_id_is_booked_to_its_sender(booked, index):
    """The first ID needs no mapping: the stand-in books it correctly."""
    event = CASES[index][1]
    state = booked[index, False, "eliciting"]
    assert state.nobody_credit == 4
    assert state.sender_flags_clear
    _check_records_of_a_closing_packet(event, booked[index, False, "closing"])
    queues = (state.sender_queue, state.sender_queue_rtt)
    if event == COALESCED:
        assert queues == (0, 0)
        return
    assert state.credits == (5, 4, 4)
    if event.endswith("packet_event_0rtt"):
        assert (*queues, state.sender_seen) == (1, 0, False)
    else:
        assert (*queues, state.sender_seen) == (0, 1, True)


def _lookups():
    """Find every one-line sender lookup in the Ivy models.

    Returns:
        A list of (file, line, whether the looked-up ID is mapped before).
    """
    found = []
    for path in sorted(MODELS.rglob("*.ivy")):
        text = path.read_text(errors="replace")
        if "connected_to" not in text:
            continue
        # Comments go, line breaks stay, so that the line numbers hold.
        code = re.sub(r"#[^\n]*", "", text)
        for match in LOOKUP.finditer(code):
            var = re.escape(match.group(1))
            declared = [
                m.end()
                for m in re.finditer(
                    rf"var\s+{var}\s*:=\s*pkt\.dst_cid\w*\s*;", code[: match.start()]
                )
            ]
            mapped = bool(declared) and re.fullmatch(
                rf"\s*if\s+cid_mapped\(\s*{var}\s*\)\s*\{{"
                rf"\s*{var}\s*:=\s*cid_to_aid\(\s*{var}\s*\)\s*;?\s*\}}\s*;\s*",
                code[declared[-1] : match.start()],
            )
            line = code.count("\n", 0, match.start()) + 1
            found.append((str(path.relative_to(MODELS)), line, bool(mapped)))
    return found


def test_every_one_line_sender_lookup_follows_the_mapping():
    """Each one maps the ID first, and they are the known ones."""
    lookups = _lookups()
    per_file = {}
    for name, _, _ in lookups:
        per_file[name] = per_file.get(name, 0) + 1
    # One lookup per event, and a second one in each coalesced event.
    assert per_file == {
        name: len(events) + events.count(COALESCED) for name, events in EVENTS.items()
    }
    assert len(lookups) == 20
    assert [f"{name}:{line}" for name, line, mapped in lookups if not mapped] == []
