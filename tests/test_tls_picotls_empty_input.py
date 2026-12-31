"""The TLS shim never hands picotls the address of an empty input vector.

``lower.recv`` in the picotls shim appends the bytes the QUIC model delivers to
the connection's ``input`` vector and feeds that vector to picotls. The QUIC
models call it for every CRYPTO chunk, with only the bytes their TLS parser
judged to be whole messages, so a chunk that holds no whole message arrives as
an empty ``lower.recv``. On a connection whose vector was never allocated,
``&(s->input[0])`` is then a null pointer: picotls's client treats a null input
as a request to send a ClientHello again, and its server asserts that the input
is not null. The shim must skip picotls when it has no bytes to give it.

Each test takes the C++ body of ``lower.recv`` out of one copy of the shim and
compiles it into a harness whose ``picotls_do_handshake`` counts its calls, and
those that do not get the connection of the chunk's cid, its read epoch and the
chunk's own bytes.

The first test checks the calls made by an empty first chunk, chunks of 3 and 200
bytes, and an empty chunk after them. For the empty ones it counts calls rather
than reading the pointer, so the result does not depend on the C++ library's
choice of address. It also counts the line that says picotls was skipped, the
only sign of it in a run.

Two more things are checked. The 1.7 copy gives picotls nothing in a ``mim`` test
or without ``TEST_TYPE``, and must not keep the bytes then. And a chunk for a cid
that has no connection is dropped with a message, in every copy.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

# Every copy of the shim that carries lower.recv, with the literate mirrors.
COPIES = (
    "ivy/include/1.7/tls_picotls.ivy",
    "ivy/include/1.7-old/tls_picotls.ivy",
    "ivy/include/1.7-old/tls_picotls.md",
    "ivy/include/1.8/tls_picotls.ivy",
    "ivy/include/1.8/tls_picotls.md",
)

# The one copy that looks at TEST_TYPE.
COPY_1_7 = COPIES[0]

ANCHOR = "implement lower.recv(c:cid,data:bytes,lev:lower.level)"

# The names the body reads, with a picotls_do_handshake that records its calls.
HARNESS = """\
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

typedef int cid;
typedef std::vector<unsigned char> bytes;

struct picotls_connection {
    std::vector<char> input;
    void *gs;
};

// The connection that gets the chunks, and another one before it in the map.
static picotls_connection conn, other;
static const size_t read_epoch = 2;
static int calls = 0;
static int wrong = 0;
static size_t last_inlen = 0;

// The bytes of a chunk differ, so that their order counts too.
static bytes chunk(size_t length) {
    bytes data;
    for (size_t i = 0; i < length; i++) data.push_back(0x16 + i);
    return data;
}

int picotls_do_handshake(picotls_connection *s, size_t in_epoch, void *input,
                         size_t inlen) {
    calls++;
    last_inlen = inlen;
    bytes sent = chunk(inlen);
    if (s != &conn || in_epoch != read_epoch || input == 0 ||
        memcmp(input, sent.data(), inlen) != 0) wrong++;
    return 0;
}

size_t ptls_get_read_epoch(void *gs) { return read_epoch; }

std::map<cid, picotls_connection *> cid_map;

void lower_recv(cid c, const bytes &data, int lev) {
BODY
}

static std::ostringstream logged;

// How often the shim has logged this whole line.
static int count(const std::string &line) {
    std::istringstream lines(logged.str());
    int found = 0;
    for (std::string one; std::getline(lines, one);) found += one == line;
    return found;
}

// Each argument after the first is a chunk, as its cid and its length. The first
// is TEST_TYPE, or "-" to leave it unset. Cid 1 has the connection, cid 0 the other
// one, cid 7 none. After each chunk a line tells the calls so far, those with wrong
// arguments, the length picotls received last, the two messages so far, the bytes
// the connection keeps and the map's entries.
int main(int argc, char **argv) {
    unsetenv("TEST_TYPE");
    if (strcmp(argv[1], "-") != 0) setenv("TEST_TYPE", argv[1], 1);
    std::streambuf *old = std::cerr.rdbuf(logged.rdbuf());
    conn.gs = other.gs = 0;
    cid_map[0] = &other;
    cid_map[1] = &conn;
    for (int i = 2; i < argc; i++) {
        lower_recv(argv[i][0] - '0', chunk(atoi(argv[i] + 2)), 0);
        std::cout << "calls=" << calls << " wrong=" << wrong
            << " inlen=" << last_inlen
            << " skipped="
            << count("lower.recv: no handshake bytes, picotls not called")
            << " dropped="
            << count("lower.recv: no connection for cid 7, chunk dropped")
            << " kept=" << conn.input.size() << " entries=" << cid_map.size()
            << std::endl;
    }
    std::cerr.rdbuf(old);
    return 0;
}
"""


def _cpp_body(text):
    """Return lower.recv's C++ code, without Ivy's quoting of model names."""
    block = braced_body(text, ANCHOR)
    code = block.split("<<< impure", 1)[1].rsplit(">>>", 1)[0]
    return code.replace("`", "")


def _after_each_chunk(copy, workdir, test_type, *chunks):
    """Run one copy's lower.recv and return what the harness tells, by name."""
    text = (PANTHER_IVY_ROOT / copy).read_text()
    source = HARNESS.replace("BODY", _cpp_body(text))
    out = compile_and_run(source, workdir, args=(test_type, *chunks))
    return [
        {name: int(value) for name, value in (f.split("=") for f in line.split())}
        for line in out.splitlines()
    ]


@pytest.mark.parametrize(
    ("copy", "test_type"),
    [*((copy, "server") for copy in COPIES), (COPY_1_7, "client")],
)
def test_lower_recv_calls_picotls_only_with_bytes(copy, test_type, tmp_path):
    """An empty chunk is logged instead, whether it is the first one or not."""
    chunks = ("1:0", "1:3", "1:200", "1:0")
    steps = _after_each_chunk(copy, tmp_path, test_type, *chunks)
    assert [(s["calls"], s["inlen"], s["skipped"]) for s in steps] == [
        (0, 0, 1),
        (1, 3, 1),
        (2, 200, 1),
        (2, 200, 2),
    ]
    assert [(s["wrong"], s["kept"]) for s in steps] == [(0, 0)] * 4


@pytest.mark.parametrize("test_type", ["mim", "-"], ids=["mim", "unset"])
def test_1_7_calls_picotls_only_for_a_client_or_server_test(test_type, tmp_path):
    """Neither a chunk with bytes nor an empty one reaches picotls."""
    steps = _after_each_chunk(COPY_1_7, tmp_path, test_type, "1:3", "1:0")
    assert [s["calls"] for s in steps] == [0, 0]


@pytest.mark.parametrize("test_type", ["mim", "-"], ids=["mim", "unset"])
def test_1_7_keeps_no_bytes_that_picotls_does_not_get(test_type, tmp_path):
    """They would pile up for as long as the connection lives."""
    steps = _after_each_chunk(COPY_1_7, tmp_path, test_type, "1:3", "1:2")
    assert [s["kept"] for s in steps] == [0, 0]


@pytest.mark.parametrize("copy", COPIES)
def test_a_chunk_for_an_unknown_cid_is_dropped(copy, tmp_path):
    """It is logged and adds no connection; the known one still gets its bytes."""
    steps = _after_each_chunk(copy, tmp_path, "server", "7:3", "1:3", "7:0")
    assert [(s["dropped"], s["entries"], s["calls"], s["inlen"]) for s in steps] == [
        (1, 2, 0, 0),
        (1, 2, 1, 3),
        (2, 2, 1, 3),
    ]
    assert steps[-1]["wrong"] == 0
