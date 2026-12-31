"""The UDP sockets of a tester that repeats its test.

A binary started with ``runs=N`` repeats the whole test N times in one process.
Each repeat builds a new tester, which opens its sockets on the ports that the
command line fixes, so the sockets of the repeat before it must be closed by
then. After every repeat but the last, the generated main loop deletes the
readers; the reader of ``udp_impl.ivy`` closes its socket when it is deleted.

A reader also closes its socket itself when it reads an empty datagram. The
system may then give the same number to another file, which the reader must leave
alone when it is deleted.

The models open their sockets through this checkout's ``udp_impl.ivy``. The
generator runs in a subprocess with this checkout first on ``sys.path``, and the
binaries are built with the host's ``g++`` against the ``z3`` package's library,
as in ``test_ivy_end_request.py``.
"""

import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

# Two sockets on the loopback address. The ports are parameters, as in the
# protocol models, so every repeat of one process asks for the same two.
TWO_SOCKETS = """\
#lang ivy1.7

include udp_impl

type side = {alpha, beta}

type byte
interpret byte -> bv[8]

parameter alpha_port : ip.port
parameter beta_port : ip.port

object plain_ser = {}
object plain_deser = {}

<<< member
    class `plain_ser`;
    class `plain_deser`;
>>>

<<< impl
    class `plain_ser` : public ivy_binary_ser_128 {};

    class `plain_deser` : public ivy_binary_deser_128 {
      public:
        plain_deser(const std::vector<char> &inp) : ivy_binary_deser_128(inp) {}
    };
>>>

instance net : udp_impl(side,byte,plain_ser,plain_deser)

var alpha_sock : net.socket
var beta_sock : net.socket

action loopback(port:ip.port) returns (ep:ip.endpoint) = {
    ep.protocol := ip.udp;
    ep.addr := 0x7f000001;
    ep.port := port;
    ep.interface := ip.lo
}

after init {
    alpha_sock := net.open(alpha,loopback(alpha_port));
    beta_sock := net.open(beta,loopback(beta_port))
}

action step

export step
"""

# Each repeat sends from one socket to the other, and ends when the byte arrives:
# a repeat is complete only if it opened both of its sockets.
SEND_MODEL = (
    TWO_SOCKETS
    + """
implement step {
    call net.send(alpha,alpha_sock,loopback(beta_port),7)
}

implement net.recv(me:side,s:net.socket,src:ip.endpoint,x:byte) {
    <<<
    __ivy_out << "received " << (int)`x` << std::endl;
    __ivy_request_end();
    >>>
}
"""
)

NET_INSTANCE = "instance net : udp_impl(side,byte,plain_ser,plain_deser)\n"

# Around the native code of udp_impl.ivy, close() also counts its calls and its
# failures: a reader that closes a number twice, or closes -1, adds a failure, and
# a count of no calls shows that the counter is not in place.
COUNTED_NET_INSTANCE = f"""\
<<< impl
    static int closes = 0;
    static int failed_closes = 0;
    static int counted_close(int fd) {{
        int res = ::close(fd);
        closes++;
        if (res != 0) failed_closes++;
        return res;
    }}
    #define close counted_close
>>>

{NET_INSTANCE}
<<< impl
    #undef close
>>>
"""

# The first repeat sends one empty datagram to alpha, whose reader then closes its
# socket. Once the number is free, the model takes it for /dev/null and ends the
# repeat. The later repeats look whether that file is still open.
EMPTY_DATAGRAM_MODEL = (
    TWO_SOCKETS.replace(NET_INSTANCE, COUNTED_NET_INSTANCE)
    + """
<<< impl
    #include <fcntl.h>
    #include <sys/stat.h>
    static bool sent_empty = false;
    static int taken = -1;
>>>

implement step {
    <<<
    if (!sent_empty) {
        struct sockaddr_in to = {};
        to.sin_family = AF_INET;
        to.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        to.sin_port = htons(`alpha_port`);
        sent_empty = ::sendto(`beta_sock`, "", 0, 0, (sockaddr *)&to, sizeof(to)) == 0;
    } else if (taken < 0) {
        if (::fcntl(`alpha_sock`, F_GETFD) == -1) {
            int null = ::open("/dev/null", O_RDONLY);
            taken = null == `alpha_sock` ? null : ::fcntl(null, F_DUPFD, `alpha_sock`);
            __ivy_out << "same_number " << (taken == `alpha_sock`) << std::endl;
            __ivy_request_end();
        }
    } else {
        struct stat info;
        bool open = ::fstat(taken, &info) == 0 && S_ISCHR(info.st_mode);
        __ivy_out << "still_open " << open << std::endl;
        __ivy_out << "closes " << closes << " failed " << failed_closes << std::endl;
        __ivy_request_end();
    }
    >>>
}

implement net.recv(me:side,s:net.socket,src:ip.endpoint,x:byte) {}
"""
)

RUNNER = """
import sys
sys.path.insert(0, {root!r})
import ivy.ivy_to_cpp as m
sys.argv = ["ivy_to_cpp", "target=test", "build=true", "{name}.ivy"]
m.main()
"""


def _build(work: Path, name: str, model: str) -> Path:
    """Compile ``model`` to a tester binary with this checkout's generator."""
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    pytest.importorskip("z3")
    (work / f"{name}.ivy").write_text(model)
    gen = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            RUNNER.format(root=str(PANTHER_IVY_ROOT), name=name),
        ],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=300,
    )
    binary = work / name
    assert binary.exists(), f"no binary for {name}:\n{gen.stdout}\n{gen.stderr}"
    return binary


def _free_ports() -> list[int]:
    """Two UDP ports that are free on the loopback address."""
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as one,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as two,
    ):
        one.bind(("127.0.0.1", 0))
        two.bind(("127.0.0.1", 0))
        return [one.getsockname()[1], two.getsockname()[1]]


def _run(binary: Path, runs: int) -> list[str]:
    """Run a tester ``runs`` times over; its output without the generated calls.

    The cycle budget only bounds a repeat that never asks for its end.
    """
    z3 = pytest.importorskip("z3")
    z3_lib = str(Path(z3.__file__).parent / "lib")
    env = dict(os.environ, DYLD_LIBRARY_PATH=z3_lib, LD_LIBRARY_PATH=z3_lib)
    run = subprocess.run(
        [
            str(binary),
            *map(str, _free_ports()),
            "iters=1000",
            f"runs={runs}",
            "seed=1",
        ],
        cwd=binary.parent,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert (
        run.returncode == 0
    ), f"runs={runs} exited {run.returncode}:\n{run.stdout}\n{run.stderr[-2000:]}"
    return [line for line in run.stdout.splitlines() if line[:1] not in "<>"]


@pytest.fixture(scope="module")
def send_tester(tmp_path_factory):
    """A tester that sends one byte between its sockets in each repeat."""
    return _build(tmp_path_factory.mktemp("udp_send"), "udp_send", SEND_MODEL)


@pytest.fixture(scope="module")
def empty_datagram_tester(tmp_path_factory):
    """A tester whose first repeat makes a reader close its own socket."""
    work = tmp_path_factory.mktemp("udp_empty")
    return _build(work, "udp_empty", EMPTY_DATAGRAM_MODEL)


@pytest.mark.parametrize("runs", [2, 3])
def test_each_repeat_opens_the_same_ports_again(send_tester, runs):
    """Without the close, the second repeat ends with status 1 at its first bind."""
    assert _run(send_tester, runs) == ["received 7", "test_completed"] * runs


def test_a_single_run_completes(send_tester):
    """The control: a single run binds each port once."""
    assert _run(send_tester, 1) == ["received 7", "test_completed"]


def test_a_socket_that_its_reader_closed_is_not_closed_again(empty_datagram_tester):
    """The number of the closed socket belongs to another file by then.

    In the first repeat the reader of alpha closes its own socket and the
    destructor that of beta; after the second repeat both are closed by it.
    """
    assert _run(empty_datagram_tester, 3) == [
        "same_number 1",
        "test_completed",
        *["still_open 1", "closes 2 failed 0", "test_completed"],
        *["still_open 1", "closes 4 failed 0", "test_completed"],
    ]
