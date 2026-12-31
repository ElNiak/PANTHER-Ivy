"""What a generated tester still does between ``test_completed`` and its exit.

The loop that ``ivy_to_cpp target=test`` emits prints ``test_completed``, waits
50 ms and exits with status 0. In that time the threads of the tester still run,
such as those that write TCP connections, and a signal can still wake it.
What a thread hears then belongs to no test: it must not turn a finished test into a
failed one. A message that the test has queued must still leave.

The model below has three threads. One reads a datagram and gives it to an action of
the model, under the lock, as the readers of the network files do. One sends a
message, or a signal, once the test has finished. One tries to get the lock while the
last check is under way.

The binary is built with the host's ``g++`` against the ``z3`` package's library;
without them the tests skip.
"""

import signal

import pytest

from ._ivy_extract_compile import build_ivy_tester

pytestmark = pytest.mark.unit

# `at` says when the bad datagram comes, `sig` which signal comes after the end.
MODEL = """\
#lang ivy1.7

type num
interpret num -> int

parameter at : num = 0
parameter sig : num = 0
var steps : num

# A datagram of any other number breaks the rule.
action heard(x:num) = {
    require x = 0
}

<<< header
    #include <atomic>
    #include <csignal>
    #include <netinet/in.h>
    #include <sys/socket.h>
    #include <unistd.h>
>>>

<<< impl
    static std::atomic<bool> finished(false), checking(false);
    static int sock = -1;
    static struct sockaddr_in here;

    static void say(const char *word, size_t len) {
        if (::write(1, word, len) < 0) _exit(4);
    }
    static void wake(int) {
        if (finished || checking) {
            say("woken\\n", 6);
            _exit(3);
        }
    }
    static void send_datagram(char value) {
        if (::sendto(sock, &value, 1, 0, (sockaddr *)&here, sizeof(here)) != 1) {
            perror("sendto");
            _exit(4);
        }
    }

    class listener : public reader {
        %`heard` heard;
        ivy_class *ivy;
      public:
        listener(const %`heard` &heard, ivy_class *ivy) : heard(heard), ivy(ivy) {}
        virtual int fdes() { return sock; }
        virtual void read() {
            char value;
            if (::recv(sock, &value, 1, 0) != 1) return;
            ivy->__lock();
            heard(value);
            ivy->__unlock();
        }
    };

    // Sends what the test has queued, and needs no lock for it.
    class sender : public reader {
        int sig;
      public:
        sender(int sig) : sig(sig) {}
        virtual int fdes() { return 0; }
        virtual void read() {
            ::usleep(1000);
            if (!finished) return;
            if (sig) {
                ::kill(::getpid(), sig);
                return;
            }
            say("sent\\n", 5);
            while (true) ::pause();
        }
    };

    // Only tries. A repeat cannot stop a thread that waits for the lock, so the
    // listener gets no datagram either in the case of the long check (`at` is 5).
    class intruder : public reader {
        ivy_class *ivy;
      public:
        intruder(ivy_class *ivy) : ivy(ivy) {}
        virtual int fdes() { return 0; }
        virtual void read() {
            ::usleep(1000);
            if (!checking || pthread_mutex_trylock(&ivy->mutex) != 0) return;
            if (checking) say("lock free\\n", 10);
            ivy->__unlock();
        }
    };
>>>

<<< init
    finished = false;
    sock = ::socket(AF_INET, SOCK_DGRAM, 0);
    socklen_t size = sizeof(here);
    here.sin_family = AF_INET;
    here.sin_port = 0;
    here.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (::bind(sock, (sockaddr *)&here, size) != 0 ||
        ::getsockname(sock, (sockaddr *)&here, &size) != 0) {
        perror("bind");
        _exit(4);
    }
    install_thread(new listener(`heard`, this));
    install_thread(new sender(`sig`));
    install_thread(new intruder(this));
>>>

after init {
    steps := 0
}

action take_signal = {
    <<<
    if (`sig`) ::signal(`sig`, wake);
    >>>
}

action send(x:num) = {
    <<<
    send_datagram((char)`x`);
    >>>
}

action step = {
    if steps = 0 {
        call take_signal;
        if at ~= 5 {
            call send(0)
        };
        if at = 1 {
            call send(1)
        };
        if at = 4 {
            call set_limit
        }
    };
    steps := steps + 1
}

action finish = {
    <<<
    finished = true;
    >>>
}

# A time limit of one second, for a last check that is stuck.
action set_limit = {
    <<<
    ::signal(SIGALRM, SIG_DFL);
    ::alarm(1);
    >>>
}

action wait_for_ever = {
    <<<
    while (true) ::pause();
    >>>
}

# The signal comes in the middle of the check.
action take_long = {
    <<<
    checking = true;
    if (`sig`) ::raise(`sig`);
    ::usleep(100000);
    checking = false;
    say("checked\\n", 8);
    >>>
}

action _finalize = {
    require at ~= 2;
    if at = 3 {
        call send(1)
    };
    if at = 4 {
        call wait_for_ever
    };
    if at = 5 {
        call take_long
    };
    call finish
}

export step
export _finalize
"""
IN_THE_RUN, IN_THE_LAST_CHECK, AFTER_THE_LAST_CHECK, STUCK, LONG = 1, 2, 3, 4, 5
SIGNALS = ["SIGALRM", "SIGUSR1", "SIGUSR2", "SIGWINCH"]


@pytest.fixture(scope="module")
def tester(tmp_path_factory):
    """Return a function that runs the model."""
    return build_ivy_tester(MODEL, tmp_path_factory.mktemp("late"), "late")


def test_a_packet_after_the_last_check_does_not_fail_the_test(tester):
    """The thread reads it while the tester waits to exit."""
    done = tester("iters=3", "seed=1", f"at={AFTER_THE_LAST_CHECK}")
    assert "test_completed" in done.stdout
    assert "_failed(" not in done.stdout
    assert done.returncode == 0, done.stderr[-2000:]


@pytest.mark.parametrize("runs", [1, 2], ids=["last", "earlier"])
def test_no_thread_gets_the_lock_during_the_last_check(tester, runs):
    """The model must stand still while it is checked, in each repeat of the run."""
    done = tester("iters=3", "seed=1", f"at={LONG}", f"runs={runs}")
    assert done.stdout.splitlines().count("checked") == runs
    assert "lock free" not in done.stdout
    assert done.returncode == 0, done.stderr[-2000:]


@pytest.mark.parametrize("name", SIGNALS)
def test_no_signal_interrupts_the_last_check(tester, name):
    """Its handler would act on the model that is being checked."""
    number = int(getattr(signal, name))
    done = tester("iters=3", "seed=1", f"at={LONG}", f"sig={number}")
    assert "woken" not in done.stdout
    assert "checked" in done.stdout.splitlines()
    assert done.returncode == 0, done.stderr[-2000:]


@pytest.mark.parametrize("name", SIGNALS)
def test_no_signal_wakes_a_finished_tester(tester, name):
    """The timers of the time library use these four to stop and start the test."""
    done = tester("iters=3", "seed=1", f"sig={int(getattr(signal, name))}")
    assert "woken" not in done.stdout
    assert "test_completed" in done.stdout
    assert done.returncode == 0, done.stderr[-2000:]


def test_a_time_limit_still_kills_a_tester_that_is_stuck_in_its_last_check(tester):
    """A test sets it as an alarm with no handler, once it has been told to stop."""
    done = tester("iters=3", "seed=1", f"at={STUCK}")
    assert "test_completed" not in done.stdout
    assert done.returncode == -signal.SIGALRM


def test_a_queued_message_still_leaves_after_the_end(tester):
    """This is what the tester waits for before it exits."""
    done = tester("iters=3", "seed=1")
    assert done.returncode == 0, done.stderr[-2000:]
    assert "sent" in done.stdout.splitlines()


@pytest.mark.parametrize("at, iters", [(IN_THE_RUN, 1000000), (IN_THE_LAST_CHECK, 3)])
def test_a_rule_broken_before_the_end_still_fails_the_test(tester, at, iters):
    """The packets of the run and its last check are judged as ever."""
    done = tester(f"iters={iters}", "seed=1", f"at={at}")
    assert "_failed(" in done.stdout
    assert "test_completed" not in done.stdout
    assert done.returncode == 1
