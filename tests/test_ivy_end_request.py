"""The end request of the loop that ``ivy_to_cpp target=test`` emits.

A generated test ends after ``test_iters`` cycles. An idle tick counts as a
cycle only when some timer's ``ms_delay()`` is at most the 5 ms tick, so a
test paced by a clock that never comes due, such as a BabbleSim clock device,
would never end. The end request lets native library code end the test: it
calls ``__ivy_request_end()``, and the loop stops at its next check, then runs
FINALIZE and prints ``test_completed`` as it does at the end of its cycles.

The request ends one run. A binary started with ``runs=N`` repeats the whole
test N times in one process, and each run starts with the request cleared,
before its tester is built: a run does its own cycles whatever the run before it
requested, and a request made while a run's tester initializes ends that run.

Few models set the flag (the QUIC stream test does), so one test pins that a
model which never sets it still runs exactly ``test_iters`` cycles.

The generator runs in a subprocess with this checkout first on ``sys.path``,
as in ``test_ivy_assume_generating.py``, so the edited ``ivy_to_cpp.py`` is the
one exercised. The binaries are built with the host's ``g++`` against the
``z3`` package's library.
"""

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

LOOP_HEAD = "for(int cycle = 0; cycle < test_iters && !__ivy_end_requested; cycle++) {"
IDLE_CHECK = "if (__ivy_end_requested) break;"

# A clock stub like the BabbleSim one: its delay never comes due, so its idle
# ticks never count as cycles. ON_TICK is what it does on each tick.
CLOCK_STUB = """\
<<< impl
    class end_stub_timer : public timer {
        int ticks;
      public:
        end_stub_timer() : ticks(0) {}
        virtual int ms_delay() { return 1000000000; }
        virtual void timeout(int elapse) {
            ticks++;
            ON_TICK
        }
    };
>>>
<<< init
    install_timer(new end_stub_timer());
>>>
"""

FINALIZE_MARK = """\
action _finalize = {
    <<<
    __ivy_out << "finalize_ran" << std::endl;
    >>>
}

export _finalize
"""

# The clock alone ends the test: no exported action, so every cycle is idle.
CLOCK_ENDS_MODEL = (
    "#lang ivy1.7\n\n"
    + CLOCK_STUB.replace("ON_TICK", "if (ticks >= 3) __ivy_request_end();")
    + "\n"
    + FINALIZE_MARK
)

# A generated action ends the test on its third call.
ACTION_ENDS_MODEL = """\
#lang ivy1.7

type t
interpret t -> bv[4]

action a(x:t) = {
    <<<
    static int calls = 0;
    if (++calls == 3) __ivy_request_end();
    >>>
}

export a
"""

# A generated action ends each run on its third call: calls counts over the
# whole process, so the third, the sixth and the ninth call each request the end.
ACTION_ENDS_EACH_RUN_MODEL = ACTION_ENDS_MODEL.replace(
    "if (++calls == 3)", "if (++calls % 3 == 0)"
)

# Only the first run's tester requests the end, in its constructor: that is where
# the generated C++ puts an init block, before it runs the model's `after init`.
CONSTRUCTOR_ENDS_FIRST_RUN_MODEL = """\
#lang ivy1.7

type t
interpret t -> bv[4]

action a(x:t)

<<< init
    static int testers = 0;
    if (++testers == 1) __ivy_request_end();
>>>

export a
"""

# Nothing requests the end: the clock stub ticks but never names the flag, so
# this model compiles before and after the change.
NEVER_ENDS_MODEL = (
    "#lang ivy1.7\n\n"
    + CLOCK_STUB.replace("ON_TICK", "")
    + """
type t
interpret t -> bv[4]

action a(x:t)

export a
"""
)

RUNNER = """
import sys
sys.path.insert(0, {root!r})
import ivy.ivy_to_cpp as m
sys.argv = ["ivy_to_cpp", "target={target}", "build={build}", "{name}.ivy"]
m.main()
"""


def _generate(
    work: Path, name: str, model: str, build: bool, target: str = "test"
) -> subprocess.CompletedProcess:
    (work / f"{name}.ivy").write_text(model)
    runner = textwrap.dedent(
        RUNNER.format(
            root=str(PANTHER_IVY_ROOT),
            target=target,
            build="true" if build else "false",
            name=name,
        )
    )
    return subprocess.run(
        [sys.executable, "-B", "-c", runner],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=300,
    )


def _build_and_run(work: Path, name: str, model: str, iters: int, runs: int = 1) -> str:
    """Compile ``model`` to a tester binary, run it ``runs`` times ``iters`` cycles.

    Returns:
        The binary's stdout.
    """
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    z3 = pytest.importorskip("z3")
    gen = _generate(work, name, model, build=True)
    binary = work / name
    assert binary.exists(), f"no binary for {name}:\n{gen.stdout}\n{gen.stderr}"
    z3_lib = str(Path(z3.__file__).parent / "lib")
    env = dict(os.environ, DYLD_LIBRARY_PATH=z3_lib, LD_LIBRARY_PATH=z3_lib)
    run = subprocess.run(
        [str(binary), f"iters={iters}", f"runs={runs}", "seed=1"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert (
        run.returncode == 0
    ), f"{name} exited {run.returncode}:\n{run.stdout}\n{run.stderr[-2000:]}"
    return run.stdout


def _calls_per_run(out: str) -> list[int]:
    """Count the calls of ``a`` before each ``test_completed`` of ``out``."""
    counts = [0]
    for line in out.splitlines():
        if line.startswith("> a("):
            counts[-1] += 1
        elif line == "test_completed":
            counts.append(0)
    assert counts.pop() == 0, "calls after the last test_completed"
    return counts


@pytest.fixture(scope="module")
def emitted_cpp(tmp_path_factory):
    """Emit C++ for a tiny model with this checkout's generator."""
    pytest.importorskip("z3")
    work = tmp_path_factory.mktemp("ivy_end_request_text")
    gen = _generate(work, "tiny", NEVER_ENDS_MODEL + "\n" + FINALIZE_MARK, build=False)
    cpp = work / "tiny.cpp"
    assert cpp.exists(), f"ivy_to_cpp emitted no C++:\n{gen.stdout}\n{gen.stderr}"
    return (work / "tiny.h").read_text(), cpp.read_text()


def test_the_header_declares_the_flag_and_its_setter(emitted_cpp):
    header, _ = emitted_cpp
    assert "extern volatile bool __ivy_end_requested;" in header
    assert "void __ivy_request_end();" in header


def test_the_flag_starts_false_and_the_setter_sets_it(emitted_cpp):
    _, cpp = emitted_cpp
    assert "volatile bool __ivy_end_requested = false;" in cpp
    assert "void __ivy_request_end(){__ivy_end_requested = true;}" in cpp


def test_the_loop_checks_the_flag_beside_its_cycle_budget(emitted_cpp):
    _, cpp = emitted_cpp
    assert LOOP_HEAD in cpp


def test_the_idle_branch_checks_the_flag_after_its_timers_fire(emitted_cpp):
    _, cpp = emitted_cpp
    loop = cpp[cpp.index(LOOP_HEAD) :]
    idle = loop[
        loop.index("if (foo == 0){") : loop.index(
            "else {", loop.index("if (foo == 0){")
        )
    ]
    assert idle.index("timers[i]->timeout(timer_min);") < idle.index(IDLE_CHECK)


def test_finalize_and_test_completed_still_follow_the_loop(emitted_cpp):
    _, cpp = emitted_cpp
    after = cpp[cpp.index(LOOP_HEAD) :]
    assert after.index("ivy.ext___finalize();") < after.index(
        '__ivy_out << "test_completed"'
    )


def test_a_clock_that_requests_the_end_ends_an_idle_test(tmp_path):
    """Idle ticks never count, so without the request this run would never end."""
    out = _build_and_run(tmp_path, "clock_ends", CLOCK_ENDS_MODEL, iters=1)
    assert out.splitlines()[-2:] == ["finalize_ran", "test_completed"]


def test_an_action_that_requests_the_end_stops_the_cycles(tmp_path):
    out = _build_and_run(tmp_path, "action_ends", ACTION_ENDS_MODEL, iters=1000)
    lines = out.splitlines()
    assert sum(1 for line in lines if line.startswith("> a(")) == 3
    assert lines[-1] == "test_completed"


def test_a_model_that_never_requests_the_end_runs_every_cycle(tmp_path):
    out = _build_and_run(tmp_path, "never_ends", NEVER_ENDS_MODEL, iters=5)
    lines = out.splitlines()
    assert sum(1 for line in lines if line.startswith("> a(")) == 5
    assert lines[-1] == "test_completed"


def test_each_run_starts_with_the_end_request_cleared(tmp_path):
    """A run that requests the end leaves the next run its cycles."""
    out = _build_and_run(
        tmp_path, "each_run_ends", ACTION_ENDS_EACH_RUN_MODEL, iters=100, runs=3
    )
    assert _calls_per_run(out) == [3, 3, 3]


def test_a_request_while_a_tester_is_built_ends_that_run_only(tmp_path):
    """The request is cleared before the tester is built, not after."""
    out = _build_and_run(
        tmp_path, "built_ends", CONSTRUCTOR_ENDS_FIRST_RUN_MODEL, iters=5, runs=2
    )
    assert _calls_per_run(out) == [0, 5]


def test_only_a_test_target_clears_the_request(tmp_path):
    """A ``target=repl`` program has no runs: it sets the flag false once."""
    pytest.importorskip("z3")
    gen = _generate(tmp_path, "repl", NEVER_ENDS_MODEL, build=False, target="repl")
    cpp = tmp_path / "repl.cpp"
    assert cpp.exists(), f"ivy_to_cpp emitted no C++:\n{gen.stdout}\n{gen.stderr}"
    text = cpp.read_text()
    assert text.count("__ivy_end_requested = false;") == 1
    assert "volatile bool __ivy_end_requested = false;" in text
