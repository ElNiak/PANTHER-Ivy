"""The 0-RTT TLS client reads its session ticket from a file, digit by digit.

``create_0rtt`` in ``tls_picotls.ivy`` asks how long the ticket in
``SESSION_TICKET_FILE`` is, makes a buffer of that size, and has the file's
hexadecimal digits decoded into it. The shipped file ends with a newline, and a
file that the tester has saved does not. The ticket ends before the first
character that is no digit. Neither that character nor an odd last digit may
reach the buffer. A file that is not there means no ticket, and a message names
it.

The test takes these lines and the functions they call out of the shim and
compiles them into a harness. Without a C++ compiler it skips.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
SHIM = PANTHER_IVY_ROOT / "ivy/include/1.7/tls_picotls.ivy"
SHIPPED = PANTHER_IVY_ROOT / "protocol-testing/quic/last_session_ticket_cb.txt"

FUNCTIONS = (
    "int convert(const char *hex_str, uint8_t *byte_array, int byte_array_max)",
    "void get_session_ticket(uint8_t* secret, int size)",
    "int get_session_ticket_size()",
    "void vec_to_ptls_iovec(ptls_iovec_t &res, uint8_t* vec, int size)",
)
SIGNATURE = "implement create_0rtt("
START = "uint8_t *bytes;"
END = "ptls_context_t* ctx;"
NO_FILE = "no session ticket: cannot open "

# The buffer gets some bytes more than were asked for, so that a write past its
# end does no harm here and can be seen. At the end of a file getline leaves some
# digits in the line, since nothing promises what is there. The program prints
# the ticket, whether all writes stayed inside, and the message about the file.
HARNESS = """\
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <algorithm>
#include <iostream>
#include <sstream>

struct ptls_iovec_t { uint8_t *base; size_t len; };

static ssize_t careless_getline(char **line, size_t *size, FILE *file) {
    ssize_t got = getline(line, size, file);
    if (got < 0) {
        free(*line);
        *line = strdup("7777");
    }
    return got;
}

#define getline(line, size, file) careless_getline(line, size, file)
FUNCTIONS
#undef getline

static const size_t SPARE = 16;
static const uint8_t FILL = 0xa5;

static void *roomy(size_t size) {
    return memset(malloc(size + SPARE), FILL, size + SPARE);
}

int main() {
    std::ostringstream log;
    std::streambuf *before = std::cerr.rdbuf(log.rdbuf());
#define malloc(size) roomy(size)
BODY
#undef malloc
    std::cerr.rdbuf(before);
    for (size_t i = 0; i < ticket_psk.len; i++) printf("%02x", ticket_psk.base[i]);
    size_t kept = 0;
    while (kept < SPARE && bytes[bbsize + kept] == FILL) kept++;
    printf("\\n%s\\n", kept == SPARE ? "inside" : "past the end");
    size_t at = log.str().find("NO_FILE");
    if (at != std::string::npos)
        printf("%s\\n", log.str().substr(at, log.str().find('\\n', at) - at).c_str());
    return 0;
}
"""


@pytest.fixture
def read_ticket(monkeypatch, tmp_path):
    """Return a function that gives a file's ticket, as digits, and messages."""

    def run(file):
        """Read ``file``, or run without the variable for ``None``."""
        if file is None:
            monkeypatch.delenv("SESSION_TICKET_FILE", raising=False)
        else:
            monkeypatch.setenv("SESSION_TICKET_FILE", str(file))
        shim = SHIM.read_text()
        functions = "\n".join(
            f"{head} {{{braced_body(shim, head)}}}" for head in FUNCTIONS
        )
        action = shim.split(SIGNATURE)[1]
        body = action[action.index(START) : action.index(END)]
        source = HARNESS.replace("FUNCTIONS", functions).replace("BODY", body)
        source = source.replace("NO_FILE", NO_FILE)
        out = compile_and_run(source, tmp_path, flags=("-std=c++11",))
        digits, where, *messages = out.splitlines()
        assert where == "inside"
        return digits, messages

    return run


def test_the_shipped_ticket_is_read_as_it_is_written(read_ticket):
    """PANTHER names this file, and a tester can save another ticket in it."""
    assert read_ticket(SHIPPED) == (SHIPPED.read_text().strip()[:2000], [])


# The shim takes a ticket's first 2000 digits.
@pytest.mark.parametrize(
    ("content", "digits"),
    [
        ("0182ff", "0182ff"),
        ("0182ff\n", "0182ff"),
        ("0182ff\r\n", "0182ff"),
        ("0182ff \n", "0182ff"),
        ("0182ff7", "0182ff"),
        ("0182ff7\n", "0182ff"),
        ("0182ff7\r\n", "0182ff"),
        ("0182ff7 \n", "0182ff"),
        ("018z82ff\n", "01"),
        (" 0182ff\n", ""),
        ("0x0182ff\n", ""),
        ("ABCDEF\n", "abcdef"),
        ("7", ""),
        ("\n", ""),
        ("", ""),
        ("0182ff5d" * 44 + "\n", "0182ff5d" * 44),
        ("ab" * 1200, "ab" * 1000),
    ],
    ids=[
        "saved",
        "newline",
        "carriage_return",
        "blank",
        "odd",
        "odd_newline",
        "odd_carriage_return",
        "odd_blank",
        "no_digit",
        "blank_in_front",
        "0x_in_front",
        "capitals",
        "one_digit",
        "only_newline",
        "empty",
        "as_long_as_the_shipped",
        "long",
    ],
)
def test_only_whole_bytes_reach_the_buffer(read_ticket, tmp_path, content, digits):
    """A file that the tester saved has no newline."""
    file = tmp_path / "ticket.txt"
    file.write_bytes(content.encode())

    assert read_ticket(file) == (digits, [])


def test_a_missing_file_means_no_ticket_and_is_named(read_ticket, tmp_path):
    """A 0-RTT test can be started before any ticket was saved."""
    file = tmp_path / "missing.txt"

    assert read_ticket(file) == ("", [f"{NO_FILE}{file}"])


def test_without_the_variable_there_is_no_ticket_and_no_message(read_ticket):
    """Nothing was asked for, so nothing is missing."""
    assert read_ticket(None) == ("", [])
