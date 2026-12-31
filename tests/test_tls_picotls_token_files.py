"""A QUIC tester goes on without the files that hold a server's address tokens.

A server gives a client a token in a NEW_TOKEN frame or in a Retry packet.
``tls_picotls.ivy`` writes the last one of each kind to a file. Every QUIC test
reads the first file while it checks a packet, so a file that is not there must
not end the tester: it means that there is no token. A file that cannot be written
is named on stderr.

Two tests send a stored token on purpose. Without one they say so and stop.

The shim's actions are taken out of the model and compiled into a harness. The two
tests' own lines are built with a small stand-in for the QUIC model. Without a C++
compiler, or for the stand-in without ``z3``, the tests skip.
"""

from pathlib import Path

import pytest

from .._shared import determine_verdict
from ._ivy_extract_compile import braced_body, build_ivy_tester, compile_and_run

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "ivy/include/1.7/tls_picotls.ivy"
SERVER_TESTS = ROOT / "protocol-testing/quic/quic_tests/server_tests"
READERS = {
    "NEW_TOKEN_FILE": "implement get_old_new_token returns",
    "RETRY_TOKEN_FILE": "implement get_old_retry_token returns",
}
WRITERS = {
    "NEW_TOKEN_FILE": "implement save_token(",
    "RETRY_TOKEN_FILE": "implement compute_retry_integrity_tag(",
}
DIGIT = "ws_xton(char ch)"
CLOSE = "void close_saved_token(FILE *fp, const char *file)"
FLAGS = ("-std=c++11",)
HEAD = """\
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <vector>
#include <sys/resource.h>
"""


def function(head):
    """Return one of the shim's functions, as C++."""
    return f"{head} {{{braced_body(SHIM.read_text(), head)}}}"


def action(anchor):
    """Return the C++ of one of the shim's actions."""
    shim = SHIM.read_text()
    code = shim[shim.index(anchor) :]
    return code[code.index("<<< impure") + len("<<< impure") : code.index(">>>")]


def read(workdir, name):
    """Return the token that a reader gives, as hexadecimal digits."""
    harness = f"""{HEAD}
int {function(DIGIT)}
int main() {{
    std::vector<unsigned> b;
    std::cerr.rdbuf(NULL);
    {action(READERS[name])}
    for (unsigned byte : b) printf("%02x", byte);
    printf(".\\n");
    return 0;
}}
"""
    return compile_and_run(harness, workdir, flags=FLAGS).removesuffix(".\n")


@pytest.mark.parametrize("name", READERS)
@pytest.mark.parametrize("state", ["missing", "empty", "a-folder", "unnamed"])
def test_without_a_file_to_read_there_is_no_token(monkeypatch, tmp_path, name, state):
    """The reader returns, with no byte."""
    file = tmp_path / "token.txt"
    monkeypatch.setenv(name, str(file))
    if state == "empty":
        file.touch()
    elif state == "a-folder":
        file.mkdir()
    elif state == "unnamed":
        monkeypatch.delenv(name)
    assert read(tmp_path, name) == ""


@pytest.mark.parametrize("name", READERS)
@pytest.mark.parametrize(
    ("text", "token"),
    [
        ("00a1ff", "00a1ff"),
        ("00a1ff\n", "00a1ff"),
        ("00a1ff\n22", "00a1ff"),
        ("\n", ""),
        ("00zz", ""),
    ],
    ids=["digits", "line", "two-lines", "newline", "no-digits"],
)
def test_a_token_is_read_from_the_first_line(monkeypatch, tmp_path, name, text, token):
    """A file that is there gives the token that it gave before."""
    file = tmp_path / "token.txt"
    file.write_text(text)
    monkeypatch.setenv(name, str(file))
    assert read(tmp_path, name) == token


TOKEN = bytes.fromhex("00a10fff")


def write(workdir, name, tokens=(TOKEN,), received=True, full=False, freed=False):
    """Write tokens, one after the other, and return what the shim says on stderr.

    With ``full``, the file can be opened, but it takes no byte. With ``freed``, it
    takes bytes again when it is closed.
    """
    body = action(WRITERS[name]).split("uint8_t plaintext[]")[0]
    lists = ", ".join("{" + ", ".join(map(str, token)) + "}" for token in tokens)
    harness = f"""{HEAD}
static struct rlimit space;
static int close_file(FILE *fp) {{
    if ({str(freed).lower()}) setrlimit(RLIMIT_FSIZE, &space);
    return fclose(fp);
}}
#define fclose close_file
{function(CLOSE)}
int main() {{
    std::ostringstream log;
    std::streambuf *before = std::cerr.rdbuf(log.rdbuf());
    std::vector<std::vector<unsigned>> tokens = {{{lists}}};
    bool is_recv = {str(received).lower()};
    if ({str(full).lower()}) {{
        getrlimit(RLIMIT_FSIZE, &space);
        struct rlimit none = space;
        none.rlim_cur = 0;
        signal(SIGXFSZ, SIG_IGN);
        setrlimit(RLIMIT_FSIZE, &none);
    }}
    for (std::vector<unsigned> &token : tokens) {{{body}}}
    std::cerr.rdbuf(before);
    std::cout << log.str(); // a pipe, which has no size limit
    return 0;
}}
"""
    return compile_and_run(harness, workdir, flags=FLAGS)


@pytest.mark.parametrize("name", WRITERS)
def test_a_token_is_written_as_digits(monkeypatch, tmp_path, name):
    """Nothing is said about a token that is saved."""
    file = tmp_path / "token.txt"
    monkeypatch.setenv(name, str(file))
    assert write(tmp_path, name) == ""
    assert file.read_text() == "00a10fff"


@pytest.mark.parametrize("name", WRITERS)
def test_a_new_token_takes_the_place_of_the_last_one(monkeypatch, tmp_path, name):
    """The file holds one token, also when the one before was longer."""
    file = tmp_path / "token.txt"
    monkeypatch.setenv(name, str(file))
    assert write(tmp_path, name, tokens=(b"\x0b" * 9, TOKEN)) == ""
    assert file.read_text() == "00a10fff"


@pytest.mark.parametrize("name", WRITERS)
@pytest.mark.parametrize("state", ["no-folder", "full", "full-for-a-while"])
def test_a_token_that_cannot_be_written_is_named(monkeypatch, tmp_path, name, state):
    """The tester goes on: the harness ends with 0.

    A short token fails when the file is closed, a long one while it is written. The
    disk may have room again after that, and the file would hold a part of the token.
    """
    folder = tmp_path / "missing" if state == "no-folder" else tmp_path
    file = folder / "token.txt"
    monkeypatch.setenv(name, str(file))
    long = state == "full-for-a-while"
    token = TOKEN * 5000 if long else TOKEN
    said = write(tmp_path, name, (token,), full=state != "no-folder", freed=long)
    assert said == f"token not saved: cannot write {file}\n"


def test_the_testers_own_retry_packet_writes_no_token(monkeypatch, tmp_path):
    """Only the token of a packet that came from the server is kept."""
    file = tmp_path / "token.txt"
    monkeypatch.setenv("RETRY_TOKEN_FILE", str(file))
    assert write(tmp_path, "RETRY_TOKEN_FILE", received=False) == ""
    assert not file.exists()


# The names that the two tests' lines use, declared as in the QUIC model.
STAND_IN = """\
#lang ivy1.7

include order
include collections

type byte
interpret byte -> bv[8]
instance pos : unbounded_sequence
instance stream_data : array(pos,byte)
type packet = struct {{
    token : stream_data
}}
parameter stored : bool = true

object tls_api = {{
    object upper = {{
        action get_old_new_token returns (b:stream_data) = {{
            if stored {{
                b := b.append(1)
            }}
        }}
        action get_old_retry_token returns (b:stream_data) = {{
            call b := get_old_new_token
        }}
    }}
}}

{ending}

import action sent(bytes:pos)

action initial_packet = {{
    var pkt : packet;
{lines}
    call sent(pkt.token.end)
}}

export initial_packet
"""


@pytest.mark.parametrize(
    "path",
    [
        "quic_server_test_retry_reuse_key.ivy",
        "multiple_client/quic_server_test_retry_reuse_key_multi.ivy",
    ],
    ids=["one", "multi"],
)
def test_a_test_that_sends_a_stored_token_stops_without_one(tmp_path, path):
    """It makes no packet, gives a cause, and leaves the server without blame."""
    text = (SERVER_TESTS / path).read_text()
    anchor = (
        "require dst = server.ep;\n        if pkt.ptype = quic_packet_type.initial "
    )
    lines = braced_body(text, anchor)
    ending = "action end_without_token = "
    ending += f"{{{braced_body(text, ending)}}}"
    model = STAND_IN.format(ending=ending, lines=lines.rstrip())
    run = build_ivy_tester(model, tmp_path, "stored_token")

    stored = run("iters=2", "seed=1", "stored=true")
    assert stored.stdout.count("< sent(1)") == 2
    assert stored.stdout.splitlines()[-1] == "test_completed"

    without = run("iters=2", "seed=1", "stored=false")
    assert without.returncode == 0
    assert "sent(" not in without.stdout
    result = determine_verdict(without.stdout, without.stderr)
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["details"] == ["the tester has no stored token to send"]
