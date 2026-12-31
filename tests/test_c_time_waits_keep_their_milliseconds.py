"""The waits of ``c_time_wrapper.ivy`` end after the milliseconds that a test asks for.

A test asks for a wait to stay silent, as with the idle timeout of its peer.
``sleep_signal`` and ``sleep_signal_and_generate`` stop the generation of packets
and set a timer of the system, whose signal starts it again. A timer set to 0 is no
timer: the test would stay silent for ever.

A small model includes the file as it is in this checkout. It is built with the
host's ``g++`` against the ``z3`` package's library; without them the tests skip.
"""

import pytest

from ._ivy_extract_compile import build_ivy_tester

pytestmark = pytest.mark.unit

# The first step waits. With no signal from the timer there is no second one, and
# the watch ends the test.
MODEL = """\
#lang ivy1.7

include c_time

type microseconds
type milliseconds
type seconds
interpret microseconds -> int
interpret milliseconds -> int
interpret seconds -> int

instance clock : c_time(microseconds,milliseconds,seconds)
parameter wait : milliseconds = 300
parameter kind : seconds = 0
var waited : bool

<<< impl
    #include <chrono>
    static std::chrono::steady_clock::time_point asked;
    static long since_asked() {
        return std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - asked).count();
    }
    class watch : public timer {
      public:
        virtual int ms_delay() { return 1000000000; }
        virtual void timeout(int) {
            if (since_asked() < 6000) return;
            __ivy_out << "silent" << std::endl;
            __ivy_request_end();
        }
    };
>>>

<<< init
    asked = std::chrono::steady_clock::now();
    install_timer(new watch());
>>>

after init {
    waited := false;
    call clock.start
}

action mark = {
    <<<
    asked = std::chrono::steady_clock::now();
    >>>
}

action tell_set_timer = {
    <<<
    struct itimerval left, none = {};
    getitimer(ITIMER_REAL, &left);
    setitimer(ITIMER_REAL, &none, NULL);
    __ivy_out << "left " << left.it_value.tv_sec * 1000 + left.it_value.tv_usec / 1000
              << " after " << since_asked() << " again "
              << left.it_interval.tv_sec * 1000000 + left.it_interval.tv_usec
              << std::endl;
    __ivy_request_end();
    >>>
}

action tell_waited = {
    <<<
    __ivy_out << "waited " << since_asked() << std::endl;
    __ivy_request_end();
    >>>
}

action step = {
    if ~waited {
        waited := true;
        call mark;
        var asked_for : milliseconds;
        if kind = 0 {
            asked_for := clock.sleep_signal(wait)
        } else if kind = 1 {
            asked_for := clock.sleep_signal(wait);
            call tell_set_timer
        } else if kind = 2 {
            asked_for := clock.sleep_signal_and_generate(wait);
            call tell_set_timer
        } else {
            asked_for := clock.non_blocking_sleep_signal_and_generate(wait);
            call tell_set_timer
        }
    } else {
        call tell_waited
    }
}

export step

# The program is the whole model, as in a build with ivyc: the timer too.
extract iso = this
"""
WAITS = {
    1: "sleep_signal",
    2: "sleep_signal_and_generate",
    3: "non_blocking_sleep_signal_and_generate",
}


@pytest.fixture(scope="module")
def tester(tmp_path_factory):
    """Return a function that runs the model, and gives the words of its lines."""
    folder = tmp_path_factory.mktemp("waits")
    run = build_ivy_tester(MODEL, folder, "waits", ["isolate=iso"])

    def words(wait, kind, runs=1):
        settings = f"wait={wait}", f"kind={kind}", f"runs={runs}"
        done = run("iters=100000", "seed=1", *settings)
        assert done.returncode == 0, done.stdout + done.stderr[-2000:]
        lines = [line for line in done.stdout.splitlines() if line[0] not in "<>"]
        assert lines[1::2] == ["test_completed"] * runs
        return [line.split() for line in lines[::2]]

    return words


@pytest.mark.parametrize("wait", [300, 1500])
def test_the_test_goes_on_after_the_wait(tester, wait):
    """On a busy host it may go on later, but never before."""
    ((word, waited),) = tester(wait, 0)
    assert word == "waited"
    assert int(waited) >= wait


def test_the_next_repeat_waits_as_well(tester):
    """Only the last repeat stops to listen to the signals when it has finished."""
    repeats = tester(300, 0, runs=2)
    assert [word for word, _ in repeats] == ["waited", "waited"]
    assert all(int(waited) >= 300 for _, waited in repeats)


@pytest.mark.parametrize("kind", WAITS, ids=WAITS.values())
@pytest.mark.parametrize("wait", [1, 300, 999, 1000, 1500, 2999])
def test_each_wait_sets_the_timer_to_its_milliseconds(tester, kind, wait):
    """The timer is read at once: what is left of it and what went by make the wait.

    It rings once: a second signal would come in the middle of what follows.
    """
    ((_, left, _, gone, _, again),) = tester(wait, kind)
    assert again == "0"
    if wait > 1:
        assert wait - int(gone) - 1 <= int(left) <= wait
    else:
        assert int(left) <= wait
