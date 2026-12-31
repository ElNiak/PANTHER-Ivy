"""The TLS shim logs a session ticket's length and none of its bytes.

picotls puts the resumption secret at the end of the ticket that it gives to the
callback, so whoever reads the ticket can resume the session. A tester's stderr
is kept with the other files of a run. ``tls_picotls.ivy`` saves the ticket to
the file named by ``SESSION_TICKET_FILE``, and a later connection reads it there.

The tests take the functions that save and read a ticket out of each copy of the
shim and compile them into a harness. Without a C++ compiler they skip.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

INCLUDE = Path(__file__).resolve().parents[1] / "ivy/include"
COPIES = [path.relative_to(INCLUDE) for path in sorted(INCLUDE.glob("*/tls_picotls.*"))]
SAVE = (
    "static int tls_client_save_ticket_cb(ptls_save_ticket_t* save_ticket_ctx,"
    "ptls_t* tls, ptls_iovec_t input)"
)
READ = (
    "int convert(const char *hex_str, uint8_t *byte_array, int byte_array_max)",
    "void get_session_ticket(uint8_t* secret, int size)",
    "int get_session_ticket_size()",
    "void vec_to_ptls_iovec(ptls_iovec_t &res, uint8_t* vec, int size)",
)
# A copy that dumps the ticket's digits does it with this function
DUMP = "void printt(unsigned char *byte_array, int byte_array_size)"
# Text, so that a byte printed as it is can be found as well as its digits, and
# no word that the log holds anyway
TICKET = b"\x01Qx7Jw2Kz9Vb4Nq8Hd3Fg6Lm1Rp5"
# As picotls makes one: the time comes first, and most bytes are no text
UNREADABLE = bytes.fromhex("0000019b2c3df4a7001d1302") + bytes(range(128, 192))
# Both streams go to the one that the test reads. A program without an argument
# saves the ticket before it reads the file.
HARNESS = """\
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>
#include <unistd.h>

struct ptls_iovec_t { uint8_t *base; size_t len; };
typedef int ptls_save_ticket_t;
typedef int ptls_t;
FUNCTIONS

int main(int argc, char **argv) {
    dup2(1, 2);
    uint8_t given[] = {GIVEN};
    ptls_iovec_t input = {given, sizeof(given) - 1};
    if (argc == 1) tls_client_save_ticket_cb(NULL, NULL, input);
    int size = get_session_ticket_size();
    uint8_t *bytes = (uint8_t *)calloc(size + 16, 1);
    get_session_ticket(bytes, size);
    ptls_iovec_t ticket;
    vec_to_ptls_iovec(ticket, bytes, size);
    bool same = ticket.len == input.len && !memcmp(ticket.base, given, input.len);
    fprintf(stderr, "%s\\n", same ? "the same ticket" : "another ticket");
    return 0;
}
"""


@pytest.fixture(params=COPIES, ids=str)
def log_of(request, monkeypatch, tmp_path):
    """Return a function that gives what one copy logs, and the ticket's file."""
    file = tmp_path / "ticket.txt"
    monkeypatch.setenv("SESSION_TICKET_FILE", str(file))
    shim = (INCLUDE / request.param).read_text()
    heads = (SAVE, *([DUMP] if DUMP in shim else []), *READ)
    source = HARNESS.replace(
        "FUNCTIONS",
        "\n".join(f"{head} {{{braced_body(shim, head)}}}" for head in heads),
    ).replace("GIVEN", ", ".join(map(str, TICKET + b"\0")))

    def run(*arguments):
        """Return the harness's output."""
        return compile_and_run(source, tmp_path, arguments, flags=("-std=c++11",))

    return run, file


def pieces(text):
    """Return each run of four characters of a text, in small letters."""
    return {text[at : at + 4].lower() for at in range(len(text) - 3)}


def assert_no_byte_of_the_ticket(log):
    """Check a log for the ticket's text and its digits, with or without blanks."""
    assert not pieces(TICKET[1:].decode()) & pieces(log)
    digits = TICKET[1:].hex()
    shown = "".join(log.split()).lower()
    assert [
        at for at in range(0, len(digits) - 7, 2) if digits[at : at + 8] in shown
    ] == []


def test_a_ticket_is_saved_and_read_again_by_its_length(log_of):
    """The length stands at each place, and the ticket comes back whole."""
    run, file = log_of
    log = run()

    assert file.read_text() == TICKET.hex()
    assert log.endswith("the same ticket\n")
    assert_no_byte_of_the_ticket(log)
    for line in (
        "tls_client_save_ticket_cb\n{}\n",
        "get_session_ticket_size {}\n",
        "get_session_ticket hex_len {}\n",
        "OK OK {}\n",
        "vec_to_ptls_iovec {}\n",
    ):
        assert line.format(len(TICKET)) in log


def test_a_file_that_cannot_be_read_as_a_ticket_is_not_shown(log_of):
    """Its line can be a ticket with one wrong character in front."""
    run, file = log_of
    text = f"zz{TICKET.hex()}"
    file.write_text(text)
    log = run("read")

    assert "another ticket" in log
    assert_no_byte_of_the_ticket(log)
    assert f" the session ticket's {len(text)} characters\n" in log


def test_the_log_is_text_whatever_bytes_the_ticket_holds(log_of):
    """PANTHER reads no line of a stderr that holds a byte which is no UTF-8."""
    run, file = log_of
    file.write_text(UNREADABLE.hex())
    log = run("read")

    assert log.isascii()
    assert f"vec_to_ptls_iovec {len(UNREADABLE)}\n" in log
