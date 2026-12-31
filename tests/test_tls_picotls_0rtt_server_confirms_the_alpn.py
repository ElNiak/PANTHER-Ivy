"""The 0-RTT TLS server confirms the application protocol to the programs it lists.

In a 0-RTT test of a client the tester is the server, and ``create_0rtt_client``
in ``tls_picotls.ivy`` sets up its TLS. It confirms the application protocol only
when ``TEST_IMPL`` names a program of its list. Under Docker Compose PANTHER
writes the names of all tested programs there, joined by commas, and calls
quic-go ``quic_go``. So each name between the commas counts, but only as a whole.

The tests take that part of the action out of each copy of the shim and compile
it into a harness, which runs it for every value below. Without a C++ compiler
they skip.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import compile_and_run

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

# Every copy of the shim that carries the action, with the literate mirrors.
COPIES = (
    "ivy/include/1.7/tls_picotls.ivy",
    "ivy/include/1.7-old/tls_picotls.ivy",
    "ivy/include/1.7-old/tls_picotls.md",
    "ivy/include/1.8/tls_picotls.ivy",
    "ivy/include/1.8/tls_picotls.md",
)

SIGNATURE = "implement create_0rtt_client("
START = 'if(const char* env_p = std::getenv("TEST_IMPL"))'
END = "picotls_connection *s = new"

UNSET = "(unset)"
LISTED = ("quic_go", "quic-go", "quiche", "lsquic", "quinn", "aioquic")
CONFIRMED = (
    *LISTED,
    "picoquic,quic_go",
    "quic_go,picoquic",
    "picoquic,quiche,mvfst",
    "picoquic,quant,quic_go",
    "picoquic,quant,mvfst,quiche",
    "quiche,quinn",
)
NOT_CONFIRMED = (
    UNSET,
    "",
    ",",
    "picoquic",
    "picoquic_shadow",
    "quant",
    "mvfst",
    "picoquic,quant",
    "quic",
    "picoquic,quic_go2",
    "quiche_shadow",
    "Quiche",
    *(f"{name}2" for name in LISTED),
    *(f"my_{name}" for name in LISTED),
)

# Runs the block for a server and for a client, first without TEST_IMPL, then with
# each argument as its value. A line holds the value and what each role confirmed.
HARNESS = """\
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>

struct ptls_t {};
struct ptls_iovec_t { uint8_t *base; size_t len; };
struct ptls_handshake_properties_t {
    struct {
        struct { ptls_iovec_t *list; size_t count; } negotiated_protocols;
    } client;
};

static ptls_t own;
static std::string confirmed;

int ptls_set_negotiated_protocol(ptls_t *tls, const char *protocol, size_t len) {
    confirmed += (tls == &own ? "" : "another session ") + std::string(protocol, len);
    return 0;
}

void block(ptls_t *session, bool is_server,
           ptls_handshake_properties_t *handshake_properties) {
BODY
}

static void show(const char *value) {
    char protocol[] = "hq-interop and more";
    ptls_iovec_t alpn = {(uint8_t *)protocol, strlen("hq-interop")};
    ptls_handshake_properties_t properties;
    properties.client.negotiated_protocols.list = &alpn;
    properties.client.negotiated_protocols.count = 1;
    std::cout << value;
    for (int is_server = 1; is_server >= 0; is_server--) {
        confirmed = "";
        block(&own, is_server, &properties);
        std::cout << "|" << confirmed;
    }
    std::cout << std::endl;
}

int main(int argc, char **argv) {
    unsetenv("TEST_IMPL");
    show("(unset)");
    for (int i = 1; i < argc; i++) {
        setenv("TEST_IMPL", argv[i], 1);
        show(argv[i]);
    }
    return 0;
}
"""


@pytest.fixture(scope="module", params=COPIES)
def confirmed(request, tmp_path_factory):
    """Return what one copy confirms, by value: to a server's and a client's peer."""
    action = (PANTHER_IVY_ROOT / request.param).read_text().split(SIGNATURE)[1]
    action = action.split("\n    implement ")[0]
    assert action.count(START) == 1
    block = START + action.split(START)[1].split(END)[0]
    values = [value for value in CONFIRMED + NOT_CONFIRMED if value != UNSET]
    out = compile_and_run(
        HARNESS.replace("BODY", block),
        tmp_path_factory.mktemp("alpn"),
        args=values,
        flags=("-std=c++11",),
    )
    rows = [line.split("|") for line in out.splitlines()]
    assert [row[0] for row in rows] == [UNSET, *values]
    return {value: tuple(roles) for value, *roles in rows}


@pytest.mark.parametrize("value", CONFIRMED)
def test_a_listed_program_gets_the_protocol_confirmed(confirmed, value):
    """Its place in ``TEST_IMPL`` does not matter; a TLS client confirms nothing."""
    assert confirmed[value] == ("hq-interop", "")


@pytest.mark.parametrize("value", NOT_CONFIRMED)
def test_no_other_value_gets_it_confirmed(confirmed, value):
    """A name that only begins or ends like a listed one is another program."""
    assert confirmed[value] == ("", "")
