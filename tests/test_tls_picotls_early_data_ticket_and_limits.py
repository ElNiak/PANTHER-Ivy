"""The early-data tester says why it cannot test a server, and reads what was saved.

An ordinary connection saves the server's session ticket and limits to files. The
next connection reads them and sends early data. ``tls_picotls.ivy`` checks the
ticket before the first packet: picotls says nothing about one it cannot use, it
just makes no early-data key. Where the tester cannot go on, it prints
``test_inconclusive(<cause>)`` and exits with 0. A crash would name no cause, and
the server is not to blame.

The tests take these parts out of the shim and compile them into harnesses.
Without a C++ compiler they skip.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

SHIM = Path(__file__).resolve().parents[1] / "ivy/include/1.7/tls_picotls.ivy"
FLAGS = ("-std=c++11", "-Wno-format")
STOP = "void stop_inconclusive(const char *cause)"
READ_NUMBER = (
    "static bool read_number(const uint8_t *&p, const uint8_t *end, "
    "int size, uint64_t &number)"
)
PROBLEM = (
    "const char *session_ticket_problem(const uint8_t *p, size_t len, uint64_t now)"
)
WRITE_LIMIT = (
    "void write_saved_limit(const char *name, unsigned long long limit, int base)"
)
READ_LIMIT = "unsigned long long read_saved_limit(const char *name, int base)"
TICKET_SIZE = "int get_session_ticket_size()"
TICKET_SAVED = "bool session_ticket_saved()"
SAVE_TICKET = (
    "static int tls_client_save_ticket_cb(ptls_save_ticket_t* save_ticket_ctx,"
    "ptls_t* tls, ptls_iovec_t input)"
)

HEAD = """\
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <string>
#include <vector>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

static std::ostream &__ivy_out = std::cout;
struct ptls_iovec_t { uint8_t *base; size_t len; };

// The first len bytes that the digits give, right before a page that no one may
// read, so that a read past their end ends the program.
static const uint8_t *guarded(const std::string &digits, size_t len) {
    static const size_t page = sysconf(_SC_PAGESIZE);
    static uint8_t *room = NULL;
    if (room == NULL) {
        room = (uint8_t *)mmap(NULL, 2 * page, PROT_READ | PROT_WRITE,
                               MAP_PRIVATE | MAP_ANON, -1, 0);
        mprotect(room + page, page, PROT_NONE);
    }
    for (size_t i = 0; i < len; i++)
        room[page - len + i] = strtoul(digits.substr(2 * i, 2).c_str(), NULL, 16);
    return room + page - len;
}
"""

NOW = 1_800_000_000_000
DAY = 86_400_000
DAMAGED = "the session ticket is damaged or longer than 1000 bytes"
NO_EARLY_DATA = "the session ticket permits no early data"
EARLY_DATA = b"\x00\x2a\x00\x04"
UNKNOWN_EXTENSION = b"\xff\xf0\x00\x02ab"


def functions(*heads):
    """Return the shim's functions with these signatures, as C++."""
    shim = SHIM.read_text()
    return "\n".join(f"{head} {{{braced_body(shim, head)}}}" for head in heads)


def action(name):
    """Return the C++ of one of the shim's actions."""
    body = braced_body(SHIM.read_text(), f"implement {name}")
    return body.split("<<< impure")[1].split(">>>")[0].replace("`", "")


def ticket(came=NOW, lifetime=7200, extensions=EARLY_DATA + b"\xff" * 4, body_end=b""):
    """Return a ticket as picotls gives it to the callback that saves it."""
    body = lifetime.to_bytes(4, "big") + b"\x01\x02\x03\x04"
    body += b"\x02nn" + (300).to_bytes(2, "big") + b"t" * 300
    body += len(extensions).to_bytes(2, "big") + extensions + body_end
    return (
        came.to_bytes(8, "big")
        + b"\x00\x1d\x13\x01"
        + len(body).to_bytes(3, "big")
        + body
        + (32).to_bytes(2, "big")
        + b"s" * 32
    )


def problem(workdir, data, now=NOW):
    """Return what the shim says about a ticket at a time, or ``usable``."""
    harness = f"""{HEAD}
{functions(READ_NUMBER, PROBLEM)}
int main(int argc, char **argv) {{
    size_t len = strlen(argv[1]) / 2;
    const char *why = session_ticket_problem(
        guarded(argv[1], len), len, strtoull(argv[2], NULL, 10));
    std::cout << (why ? why : "usable") << std::endl;
    return 0;
}}
"""
    out = compile_and_run(harness, workdir, args=(data.hex(), str(now)), flags=FLAGS)
    return out.strip()


@pytest.mark.parametrize(
    ("data", "now", "expected"),
    [
        (ticket(), NOW, "usable"),
        (ticket(), NOW + 7_199_999, "usable"),
        (
            ticket(extensions=UNKNOWN_EXTENSION + EARLY_DATA + b"\0\0\1\0"),
            NOW,
            "usable",
        ),
        (ticket(lifetime=30 * 86_400), NOW + 7 * DAY - 1, "usable"),
        (ticket(lifetime=0xFFFFFFFF), NOW + 7 * DAY - 1, "usable"),
        # 704 ms above 2^32 ms: cut to 32 bits, it would be over by then
        (ticket(lifetime=4_294_968), NOW + 7 * DAY - 1, "usable"),
        (b"", NOW, DAMAGED),
        (ticket(), NOW - 1, "the session ticket is dated in the future"),
        (
            ticket(lifetime=30 * 86_400),
            NOW + 7 * DAY,
            "the session ticket is seven days old or more",
        ),
        (
            ticket(),
            NOW + 7_200_000,
            "the session ticket is older than the server lets it be",
        ),
        (
            ticket(lifetime=0),
            NOW,
            "the session ticket is older than the server lets it be",
        ),
        (ticket(extensions=b""), NOW, NO_EARLY_DATA),
        (ticket(extensions=UNKNOWN_EXTENSION), NOW, NO_EARLY_DATA),
        (ticket(extensions=EARLY_DATA + b"\0" * 4), NOW, NO_EARLY_DATA),
        (ticket(extensions=b"\x00\x2a\x00\x02ab"), NOW, DAMAGED),
        (ticket(extensions=b"\xff\xf0\x00\x09ab"), NOW, DAMAGED),
        (ticket(body_end=UNKNOWN_EXTENSION), NOW, DAMAGED),
        (ticket() + b"x", NOW, DAMAGED),
    ],
    ids=[
        "fresh",
        "last-moment",
        "another-extension-first",
        "almost-seven-days",
        "longest-lifetime",
        "lifetime-above-32-bits-of-ms",
        "no-byte",
        "future",
        "seven-days",
        "lifetime-over",
        "lifetime-zero",
        "no-extension",
        "only-another-extension",
        "size-zero",
        "early-data-too-short",
        "extension-too-long",
        "bytes-after-the-extensions",
        "bytes-after-the-secret",
    ],
)
def test_the_cause_that_a_ticket_carries_no_early_data(tmp_path, data, now, expected):
    assert problem(tmp_path, data, now) == expected


def test_a_ticket_cut_anywhere_is_damaged(tmp_path):
    """The shim reads 1000 bytes at most, so a longer ticket arrives cut."""
    harness = f"""{HEAD}
{functions(READ_NUMBER, PROBLEM)}
int main(int argc, char **argv) {{
    size_t whole = strlen(argv[1]) / 2, damaged = 0;
    for (size_t len = 1; len < whole; len++) {{
        const char *why = session_ticket_problem(guarded(argv[1], len), len, {NOW}ull);
        damaged += why != NULL && !strcmp(why, "{DAMAGED}");
    }}
    std::cout << whole - 1 - damaged << std::endl;
    return 0;
}}
"""
    out = compile_and_run(harness, tmp_path, args=(ticket().hex(),), flags=FLAGS)
    assert out == "0\n"


def test_the_cause_is_on_a_line_that_the_verdict_reads(tmp_path):
    harness = f"""{HEAD}
{functions(STOP)}
int main() {{
    stop_inconclusive("the cause");
    std::cout << "went on" << std::endl;
    return 1;
}}
"""
    out = compile_and_run(harness, tmp_path, flags=FLAGS)
    assert out == "test_inconclusive(the cause)\n"


# create_0rtt's last part, after the connection is made. picotls sets the
# acceptance to rejected when it makes a ClientHello without early data.
START = """\
struct ptls_get_time_t { uint64_t (*cb)(ptls_get_time_t *self); };
struct ptls_context_t { ptls_get_time_t *get_time; };
enum {
    PTLS_EARLY_DATA_ACCEPTANCE_UNKNOWN = 0,
    PTLS_EARLY_DATA_REJECTED,
    PTLS_EARLY_DATA_ACCEPTED
};
struct properties_t { struct { int early_data_acceptance; } client; };
static const char *ticket_problem;
static uint64_t clock_cb(ptls_get_time_t *) { return 42; }
static const char *session_ticket_problem(const uint8_t *, size_t len, uint64_t now) {
    std::cout << "ticket of " << len << " checked at " << now << std::endl;
    return ticket_problem;
}
static properties_t *handshake_properties = new properties_t();
static int acceptance;
static void picotls_do_handshake(int, int, int, int) {
    std::cout << "handshake" << std::endl;
    handshake_properties->client.early_data_acceptance = acceptance;
}
"""


@pytest.mark.parametrize(
    ("role", "why", "acceptance", "lines"),
    [
        ("client", "", 0, ["ticket of 7 checked at 42", "handshake", "went on"]),
        (
            "client",
            "too old",
            0,
            ["ticket of 7 checked at 42", "test_inconclusive(too old)"],
        ),
        (
            "client",
            "",
            1,
            [
                "ticket of 7 checked at 42",
                "handshake",
                "test_inconclusive(the TLS library cannot use the session ticket)",
            ],
        ),
        ("server", "too old", 1, ["went on"]),
    ],
    ids=["usable", "problem", "unused-by-picotls", "server"],
)
def test_the_ticket_is_checked_before_the_first_packet(
    tmp_path, role, why, acceptance, lines
):
    body = action("create_0rtt(c:cid")
    part = body.split("cid_map[c] = s;")[1]
    harness = f"""{HEAD}{START}
static bool session_ticket_saved() {{ return true; }}
{functions(STOP)}
int main(int argc, char **argv) {{
    bool is_server = !strcmp(argv[1], "server");
    ticket_problem = *argv[2] ? argv[2] : NULL;
    acceptance = atoi(argv[3]);
    ptls_get_time_t get_time = {{clock_cb}};
    ptls_context_t context = {{&get_time}}, *ctx = &context;
    uint8_t *bytes = NULL;
    int bbsize = 7, s = 0;
{part}
    std::cout << "went on" << std::endl;
    return 0;
}}
"""
    out = compile_and_run(
        harness, tmp_path, args=(role, why, str(acceptance)), flags=FLAGS
    )
    assert out.splitlines() == lines


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        (None, "no session ticket"),
        ("", "no session ticket"),
        ("\n", DAMAGED),
        ("zz\n", DAMAGED),
        ("a", DAMAGED),
        ("0011", DAMAGED),
        (ticket().hex(), "went on"),
        (ticket().hex() + "\n", "went on"),
    ],
    ids=[
        "missing",
        "empty",
        "newline",
        "no-digit",
        "one-digit",
        "cut",
        "whole",
        "line",
    ],
)
def test_a_ticket_file_that_holds_something_else_is_damaged(
    monkeypatch, tmp_path, saved, expected
):
    """Only a missing or an empty file means that the server sent no ticket."""
    file = tmp_path / "ticket.txt"
    monkeypatch.setenv("SESSION_TICKET_FILE", str(file))
    if saved is not None:
        file.write_text(saved)
    body = action("create_0rtt(c:cid")
    first = body[: body.index("ptls_iovec_t ticket_psk;")]
    last = body.split("cid_map[c] = s;")[1]
    convert = (
        "int convert(const char *hex_str, uint8_t *byte_array, int byte_array_max)"
    )
    helpers = functions(
        convert,
        "void get_session_ticket(uint8_t* secret, int size)",
        TICKET_SIZE,
        TICKET_SAVED,
        READ_NUMBER,
        PROBLEM,
        STOP,
    )
    start = START.replace("session_ticket_problem", "unused_problem")
    harness = f"""{HEAD}{start.replace("return 42", f"return {NOW}ull")}
static bool is_rtt;
{helpers}
int main() {{
    bool is_server = false;
    ptls_get_time_t get_time = {{clock_cb}};
    ptls_context_t context = {{&get_time}}, *ctx = &context;
    int s = 0;
{first}
{last}
    std::cout << "went on" << std::endl;
    return 0;
}}
"""
    out = compile_and_run(harness, tmp_path, flags=FLAGS).splitlines()
    if expected != "went on":
        expected = f"test_inconclusive({expected})"
    assert out[-1] == expected
    assert ("handshake" in out) == (expected == "went on")


def test_only_a_connection_whose_early_data_was_rejected_is_refused(tmp_path):
    """An acceptance that is not known yet is no refusal."""
    harness = f"""{HEAD}{START}
struct picotls_connection {{ properties_t *hsp; }};
static std::map<int, picotls_connection *> cid_map;
static bool early_data_refused(int c) {{
    bool refused = false;
{action("early_data_refused")}
    return refused;
}}
int main() {{
    for (int c = 0; c < 3; c++) {{
        cid_map[c] = new picotls_connection();
        cid_map[c]->hsp = new properties_t();
        cid_map[c]->hsp->client.early_data_acceptance = c;
    }}
    for (int c = 0; c < 4; c++) std::cout << early_data_refused(c);
    std::cout << " " << cid_map.size() << std::endl;
    return 0;
}}
"""
    assert compile_and_run(harness, tmp_path, flags=FLAGS) == "0100 3\n"


NO_KEY = "test_inconclusive(the tester has no key to encrypt early data with)"


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("none", ["crash", NO_KEY, "ended with 0", "crash", "crash"]),
        ("a key", ["16", "ended with 0"] * 4),
    ],
)
def test_only_missing_early_data_keys_end_the_tester_with_a_cause(
    tmp_path, key, expected
):
    """At the levels 0, 2 and 3 a missing key is the tester's own fault.

    Each level is tried in a program of its own, since most of them end it.
    """
    body = action("encrypt_aead(c:cid")
    end = "uint32_t checksum_length = aead->algo->tag_size;"
    part = body[: body.index(end) + len(end)]
    harness = f"""{HEAD}
struct algo_t {{ size_t tag_size; }};
struct ptls_aead_context_t {{ algo_t *algo; }};
struct picotls_connection {{ struct {{ void *aead_encrypt; }} crypto_context[4]; }};
{functions(STOP)}
int main(int argc, char **argv) {{
    algo_t algo = {{16}};
    ptls_aead_context_t key = {{&algo}};
    picotls_connection connection = {{}};
    std::map<int, picotls_connection *> cid_map;
    int c = 0, seq = 0;
    cid_map[c] = &connection;
    for (int l = 0; l < 4; l++) {{
        if (strcmp(argv[1], "none")) connection.crypto_context[l].aead_encrypt = &key;
        if (fork() == 0) {{
{part}
            std::cout << checksum_length << std::endl;
            exit(0);
        }}
        int status = 0;
        wait(&status);
        if (WIFSIGNALED(status)) std::cout << "crash" << std::endl;
        else std::cout << "ended with " << WEXITSTATUS(status) << std::endl;
    }}
    return 0;
}}
"""
    out = compile_and_run(harness, tmp_path, args=(key,), flags=FLAGS)
    assert out.splitlines() == expected


LIMITS = {
    "initial_max_stream_data_uni": "unsigned long long",
    "initial_max_stream_data_bidi_remote": "unsigned long long",
    "initial_max_data": "unsigned long long",
    "initial_max_stream_data_bidi_local": "unsigned long long",
    "initial_max_stream_id_bidi": "unsigned",
    "initial_max_stream_id_uni": "unsigned",
    "active_connection_id_limit": "unsigned long long",
}


@pytest.mark.parametrize("name", LIMITS)
def test_a_limit_is_read_as_it_was_saved(monkeypatch, tmp_path, name):
    """The types are the ones Ivy gives the two actions' numbers in the testers."""
    monkeypatch.setenv(name, str(tmp_path / "limit.txt"))
    kind = LIMITS[name]
    values = ["0", "9", "10", "15", "16", "100", "200", "256", "65535"]
    if kind == "unsigned long long":
        values += ["4294967295", "4294967296", "4611686018427387903"]
    harness = f"""{HEAD}
{functions(WRITE_LIMIT, READ_LIMIT)}
static void save({kind} i) {{
{action(f"save_{name}")}
}}
static {kind} get() {{
    {kind} i = 77;
{action(f"get_{name}")}
    return i;
}}
int main(int argc, char **argv) {{
    for (int n = 1; n < argc; n++) {{
        save(strtoull(argv[n], NULL, 10));
        std::cout << get() << std::endl;
    }}
    return 0;
}}
"""
    out = compile_and_run(harness, tmp_path, args=values, flags=FLAGS)
    assert out.split() == values


def test_an_ordinary_test_saves_no_limit(monkeypatch, tmp_path):
    """Every QUIC test calls the save actions, and most name no file for them."""
    name = "initial_max_data"
    monkeypatch.delenv(name, raising=False)
    harness = f"""{HEAD}
{functions(WRITE_LIMIT)}
int main() {{
    dup2(1, 2);
    unsigned long long i = 5;
{action(f"save_{name}")}
    std::cout << "goes on" << std::endl;
    return 0;
}}
"""
    assert compile_and_run(harness, tmp_path, flags=FLAGS) == "goes on\n"


@pytest.mark.parametrize("name", LIMITS)
@pytest.mark.parametrize("saved", ["empty", "missing", "unnamed"])
def test_without_a_saved_limit_none_is_remembered(monkeypatch, tmp_path, name, saved):
    """No limit of the server is below 0, so the check then says nothing.

    The program prints the limit, and then what went to stderr.
    """
    file = tmp_path / "limit.txt"
    monkeypatch.setenv(name, str(file))
    if saved == "empty":
        file.touch()
    elif saved == "unnamed":
        monkeypatch.delenv(name)
    harness = f"""{HEAD}
#include <sstream>
{functions(READ_LIMIT)}
int main() {{
    std::ostringstream log;
    std::streambuf *before = std::cerr.rdbuf(log.rdbuf());
    {LIMITS[name]} i = 77;
{action(f"get_{name}")}
    std::cerr.rdbuf(before);
    std::cout << i << std::endl << "stderr: " << log.str();
    return 0;
}}
"""
    why = "no valid number in" if saved == "empty" else "cannot open"
    assert compile_and_run(harness, tmp_path, flags=FLAGS).splitlines() == [
        "0",
        f"stderr: no saved limit: {why} the file in {name}",
    ]


# A file's content, and the limit it gives in base 10 and in base 16. None: it
# is not a number as the tester writes one, so it is no limit.
CONTENTS = [
    ("", None, None),
    ("\n", None, None),
    ("zz", None, None),
    ("-1", None, None),
    ("+1", None, None),
    (" 1", None, None),
    ("100 ", None, None),
    ("100zz", None, None),
    ("100\n200", None, None),
    ("100\n\n", None, None),
    ("100\0", None, None),
    ("0x10", None, None),
    ("C8", None, None),
    ("c8", None, 200),
    ("0f", None, 15),
    ("100", 100, 256),
    ("100\n", 100, 256),
    ("4611686018427387903", 2**62 - 1, None),
    ("4611686018427387904", None, None),
    ("3fffffffffffffff", None, 2**62 - 1),
    ("4000000000000000", 4 * 10**15, None),
    ("9" * 40, None, None),
    ("0" * 31 + "zz", None, None),
]


@pytest.mark.parametrize("base", [10, 16])
def test_only_a_number_as_the_tester_writes_it_is_a_limit(monkeypatch, tmp_path, base):
    """A file cut short or changed must not blame a server, or pass one in silence.

    The program prints each limit, and then what went to stderr for it.
    """
    for number, (content, *_) in enumerate(CONTENTS):
        file = tmp_path / f"limit{number}"
        file.write_bytes(content.encode())
        monkeypatch.setenv(f"limit{number}", str(file))
    harness = f"""{HEAD}
#include <sstream>
{functions(READ_LIMIT)}
int main() {{
    std::ostringstream log;
    std::streambuf *before = std::cerr.rdbuf(log.rdbuf());
    for (int n = 0; n < {len(CONTENTS)}; n++) {{
        log.str("");
        std::cout << read_saved_limit(("limit" + std::to_string(n)).c_str(), {base})
                  << std::endl;
        if (!log.str().empty())
            std::cout << "stderr: " << log.str();
    }}
    std::cerr.rdbuf(before);
    return 0;
}}
"""
    expected = []
    for number, (_, *limits) in enumerate(CONTENTS):
        limit = limits[base == 16]
        expected.append(str(limit or 0))
        if limit is None:
            why = "no valid number in the file"
            expected.append(f"stderr: no saved limit: {why} in limit{number}")
    out = compile_and_run(harness, tmp_path, flags=FLAGS)
    assert out.splitlines() == expected


@pytest.mark.parametrize("folder", ["there", "missing"])
def test_a_ticket_that_cannot_be_saved_does_not_end_the_connection(
    monkeypatch, tmp_path, folder
):
    """The program prints the callback's answer, and the message about the file."""
    file = tmp_path / "ticket.txt"
    if folder == "missing":
        file = tmp_path / "missing" / "ticket.txt"
    monkeypatch.setenv("SESSION_TICKET_FILE", str(file))
    harness = f"""{HEAD}
#include <sstream>
typedef int ptls_save_ticket_t;
typedef int ptls_t;
{functions(SAVE_TICKET)}
int main() {{
    uint8_t bytes[] = {{1, 0xab, 0x20, 0}};
    ptls_iovec_t input = {{bytes, 3}};
    std::ostringstream log;
    std::streambuf *before = std::cerr.rdbuf(log.rdbuf());
    int answer = tls_client_save_ticket_cb(NULL, NULL, input);
    std::cerr.rdbuf(before);
    size_t at = log.str().find("session ticket not saved");
    std::cout << answer << " "
              << (at == std::string::npos ? "\\n" : log.str().substr(at));
    return 0;
}}
"""
    out = compile_and_run(harness, tmp_path, flags=FLAGS)
    if folder == "there":
        assert out == "0 \n"
        assert file.read_text() == "01ab20"
    else:
        assert out == f"0 session ticket not saved: cannot open {file}\n"
