"""The QUIC stream test ends once the server has set FIN on every request stream.

``quic_server_test_stream`` sends one request on each of the streams 4 to 56
and is then believed to have nothing left to generate (read from stalled runs):
without an end it spins until the run's timeout. Its model ends the test through the
engine's end request (``__ivy_request_end()``) once ``current_stream`` has
reached 60 and the server's frames have set FIN on every request stream, so
the loop runs ``_finalize`` and prints ``test_completed``.

Two legs read the model file as it is in this checkout:

- The whole QUIC model is assembled as the tester's compile step assembles it
  (every ``.ivy`` file outside ``quic_tests``, then ``quic_tests/server_tests``,
  flattened into one folder) and emitted to C++. The end request must be
  called from the stream frame handler, after the handler records FIN.
- The test file is compiled beside a small stand-in for ``quic_server_test``
  that declares only what the file names, built with the host's ``g++``
  against the ``z3`` package's library, and run: the test ends after the 14th
  response with FIN, not before the last request is sent even if every response
  came first, and runs its whole budget when the first, a middle or the last
  response lacks FIN or when only the tester's own requests carry it.

Both run ``ivy_to_cpp`` in a subprocess with this checkout first on
``sys.path``, as ``test_ivy_end_request.py`` does, so this checkout's
generator and include files are the ones exercised.

Neither leg runs more than one run. The engine clears the end request at the
start of each run of a tester process (``test_ivy_end_request.py`` pins that on
small models), and PANTHER starts a tester for one run.
"""

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
QUIC_MODEL = PANTHER_IVY_ROOT / "protocol-testing" / "quic"
TEST_NAME = "quic_server_test_stream"
TEST_FILE = QUIC_MODEL / "quic_tests" / "server_tests" / f"{TEST_NAME}.ivy"

HANDLER = f"void {TEST_NAME}::frame__stream__handle("
EXT_HANDLER = f"void {TEST_NAME}::ext__frame__stream__handle("
# A call of the model's end action, in its internal or its exported form.
END_CALL = re.compile(r"(?<![\w:])(?:ext__)?request_test_end\(\);")
FIN_RECORDED = f"stream_finished[{TEST_NAME}::__tup__cid__unsigned(dcid,f.id)] = true;"
FIN_READ = f"stream_finished[{TEST_NAME}::__tup__cid__unsigned(the_cid,loc__s)]"

RUNNER = """
import sys
sys.path.insert(0, {root!r})
import ivy.ivy_to_cpp as m
sys.argv = ["ivy_to_cpp", "target=test", "build={build}", "{name}.ivy"]
m.main()
"""

# A stand-in for quic_server_test: the names the stream test uses, a handler
# that records FIN by destination cid as the QUIC model's does, and a driver.
# Each step sends the next request, carrying the tester's own FIN, until
# stream 60; then, if RESPONSES, the server's response on the next stream,
# with FIN when RESPONSE_FIN holds. If LAST_REQUEST_WAITS, the request on stream
# 56 is sent after all the responses. As in the QUIC model's client_send_event,
# current_stream advances before the request's own frame is handled, so the
# handler sees 60 on the last one. The sorts are narrower than the QUIC
# model's (stream ids there are 16 bits) because the binary sets every entry of
# stream_finished at init: 16 bits would take about a minute a run.
STAND_IN = """\
#lang ivy1.7

type cid
interpret cid -> bv[2]
type stream_id
interpret stream_id -> bv[8]
type pkt_num
interpret pkt_num -> bv[2]
object quic_packet_type = {{
    type this = {{one_rtt}}
}}

individual the_cid : cid
individual server_cid : cid
relation stream_finished(C:cid,S:stream_id)
var current_stream : stream_id
var next_response : stream_id

object frame = {{
    object stream = {{
        type this = struct {{
            id : stream_id,
            fin : bool
        }}
        action handle(f:frame.stream,scid:cid,dcid:cid,
                      e:quic_packet_type,seq_num:pkt_num) = {{
            if f.fin {{
                stream_finished(dcid,f.id) := true
            }}
        }}
    }}
    object crypto = {{
        action handle = {{}}
    }}
    object path_response = {{
        action handle = {{}}
    }}
}}

after init {{
    the_cid := 1;
    server_cid := 2;
    current_stream := 4;
    next_response := 4;
    stream_finished(C,S) := false
}}

action step = {{
    var f : frame.stream;
    if current_stream < 60 &
       (~{last_request_waits} | current_stream < 56 | next_response = 60) {{
        f.id := current_stream;
        f.fin := true;
        current_stream := current_stream + 4;
        call frame.stream.handle(f,the_cid,server_cid,quic_packet_type.one_rtt,0)
    }} else if {responses} & next_response < 60 {{
        f.id := next_response;
        f.fin := {response_fin};
        call frame.stream.handle(f,server_cid,the_cid,quic_packet_type.one_rtt,0);
        next_response := next_response + 4
    }}
}}

export step

action _finalize = {{
    <<<
    __ivy_out << "finalize_ran" << std::endl;
    >>>
}}

export _finalize
"""


def _generate(work: Path, name: str, build: bool) -> subprocess.CompletedProcess:
    runner = textwrap.dedent(
        RUNNER.format(
            root=str(PANTHER_IVY_ROOT), build="true" if build else "false", name=name
        )
    )
    return subprocess.run(
        [sys.executable, "-B", "-c", runner],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=600,
    )


@pytest.fixture(scope="module")
def emitted_cpp(tmp_path_factory):
    """Emit C++ for the whole QUIC stream test, assembled as the tester does."""
    pytest.importorskip("z3")
    work = tmp_path_factory.mktemp("quic_stream_cpp")
    tests_dir = QUIC_MODEL / "quic_tests"
    for path in sorted(QUIC_MODEL.rglob("*.ivy")):
        if tests_dir not in path.parents:
            shutil.copy(path, work / path.name)
    for path in sorted((tests_dir / "server_tests").glob("*.ivy")):
        shutil.copy(path, work / path.name)
    gen = _generate(work, TEST_NAME, build=False)
    cpp = work / f"{TEST_NAME}.cpp"
    assert cpp.exists(), f"ivy_to_cpp emitted no C++:\n{gen.stdout}\n{gen.stderr}"
    return cpp.read_text()


def test_the_stream_handler_requests_the_end_after_recording_fin(emitted_cpp):
    for anchor in (HANDLER, EXT_HANDLER):
        body = braced_body(emitted_cpp, anchor)
        calls = [m.start() for m in END_CALL.finditer(body)]
        assert len(calls) == 1, f"{len(calls)} end requests in {anchor}"
        assert body.index(FIN_RECORDED) < calls[0]
        assert body.index(FIN_READ) < calls[0]


def test_only_the_stream_handler_requests_the_end(emitted_cpp):
    in_handlers = sum(
        len(END_CALL.findall(braced_body(emitted_cpp, anchor)))
        for anchor in (HANDLER, EXT_HANDLER)
    )
    assert in_handlers == 2
    assert len(END_CALL.findall(emitted_cpp)) == in_handlers


def _build_and_run(
    work: Path,
    responses: bool,
    response_fin: str,
    iters: int,
    last_request_waits: bool = False,
):
    """Compile the stream test beside the stand-in and run it.

    Args:
        work: Folder to build in.
        responses: Whether the driver sends the server's responses.
        response_fin: Ivy condition under which a response carries FIN.
        iters: The run's budget of steps.
        last_request_waits: Whether the request on stream 56 follows all the
            responses instead of preceding them.

    Returns:
        The binary's stdout lines.
    """
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    z3 = pytest.importorskip("z3")
    shutil.copy(TEST_FILE, work / TEST_FILE.name)
    (work / "quic_server_test.ivy").write_text(
        STAND_IN.format(
            responses="true" if responses else "false",
            response_fin=response_fin,
            last_request_waits="true" if last_request_waits else "false",
        )
    )
    gen = _generate(work, TEST_NAME, build=True)
    binary = work / TEST_NAME
    assert binary.exists(), f"no binary:\n{gen.stdout}\n{gen.stderr}"
    z3_lib = str(Path(z3.__file__).parent / "lib")
    env = dict(os.environ, DYLD_LIBRARY_PATH=z3_lib, LD_LIBRARY_PATH=z3_lib)
    run = subprocess.run(
        [str(binary), f"iters={iters}", "seed=1"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert (
        run.returncode == 0
    ), f"exited {run.returncode}:\n{run.stdout}\n{run.stderr[-2000:]}"
    return run.stdout.splitlines()


def _steps(lines):
    return sum(1 for line in lines if line.startswith("> step"))


def test_the_test_ends_after_the_last_response_with_fin(tmp_path):
    lines = _build_and_run(tmp_path, responses=True, response_fin="true", iters=100)
    assert _steps(lines) == 28
    assert lines[-2:] == ["finalize_ran", "test_completed"]


@pytest.mark.parametrize("stream", [4, 28, 56])
def test_a_response_without_fin_leaves_the_whole_budget(stream, tmp_path):
    lines = _build_and_run(
        tmp_path, responses=True, response_fin=f"next_response ~= {stream}", iters=100
    )
    assert _steps(lines) == 100
    assert lines[-2:] == ["finalize_ran", "test_completed"]


def test_no_end_comes_before_the_last_request(tmp_path):
    """With all 14 responses in, the test still waits for the 14th request."""
    lines = _build_and_run(
        tmp_path,
        responses=True,
        response_fin="true",
        iters=100,
        last_request_waits=True,
    )
    assert _steps(lines) == 28
    assert lines[-2:] == ["finalize_ran", "test_completed"]


def test_the_testers_own_fin_on_its_requests_does_not_end_it(tmp_path):
    lines = _build_and_run(tmp_path, responses=False, response_fin="true", iters=100)
    assert _steps(lines) == 100
    assert lines[-2:] == ["finalize_ran", "test_completed"]
