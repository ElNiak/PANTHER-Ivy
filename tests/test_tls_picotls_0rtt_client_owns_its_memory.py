"""The 0-RTT TLS client gives picotls memory that is long enough and stays valid.

Two of the pointers that ``create_0rtt`` in ``tls_picotls.ivy`` hands to picotls
are tested here. picotls uses both in later calls too. One is a list of
extensions, which picotls reads up to an end mark, so the list needs one element
more than it has extensions. The other is a number that picotls writes with each
ClientHello it makes, also after a HelloRetryRequest, so its place must stay
valid after the action has returned.

The test takes that part of the action out of the shim and compiles it into a
harness, which runs it for two connections. Without a C++ compiler it skips. It
sees a place on the stack, but not one on the heap that was freed too early.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import compile_and_run

pytestmark = pytest.mark.unit

SHIM = Path(__file__).resolve().parents[1] / "ivy/include/1.7/tls_picotls.ivy"
SIGNATURE = "implement create_0rtt("
# The line before the list is made, so that the whole statement is taken.
BEFORE = "client.negotiated_protocols.list  = alpn_vec;"
END = "// Read the certificate, if we are a server"

# The arguments are the role, the ticket's length and the number of extensions of
# either kind; the second connection has one extension more. The list's operator
# new[] notes how many elements were asked for, and gives some more, so that a
# write past the end does no harm here. It fills them with a byte that is not
# zero, as new[] promises no zeros. A serializer clears its bytes when it goes.
HARNESS = """\
#include <cstddef>
#include <cstdint>
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <vector>

static const size_t SPARE = 8;
static std::vector<size_t> rooms;

struct ptls_iovec_t { uint8_t *base; size_t len; };
struct ptls_raw_extension_t {
    uint16_t type;
    ptls_iovec_t data;
    static void *operator new[](size_t size) {
        rooms.push_back(size / sizeof(ptls_raw_extension_t));
        size += SPARE * sizeof(ptls_raw_extension_t);
        return memset(malloc(size), 0xee, size);
    }
};
struct ptls_handshake_properties_t {
    struct {
        ptls_iovec_t session_ticket;
        size_t *max_early_data_size;
        int negotiate_before_key_exchange;
    } client;
    ptls_raw_extension_t *additional_extensions;
};

struct exten_ser {
    std::vector<char> &res;
    exten_ser() : res(*new std::vector<char>) {}
    ~exten_ser() { std::fill(res.begin(), res.end(), 0); }
};
static void __ser(exten_ser &ser, int type) {
    const char bytes[] = {0, (char)type, 0, 1, 42};
    ser.res.assign(bytes, bytes + sizeof(bytes));
}

void block(ptls_handshake_properties_t *handshake_properties, bool is_server,
           size_t ticket_length, std::vector<int> e, std::vector<int> he) {
    static uint8_t ticket[1];
    ptls_iovec_t ticket_psk = {ticket, ticket_length};
BODY
}

// Whether p is near a variable of main, as all this program's frames are. The
// heap and the static variables are much further away.
static bool on_stack(const void *p, const void *of_main) {
    uintptr_t a = reinterpret_cast<uintptr_t>(p);
    uintptr_t b = reinterpret_cast<uintptr_t>(of_main);
    return (a < b ? b - a : a - b) < 1024 * 1024;
}

int main(int argc, char **argv) {
    ptls_handshake_properties_t properties[2];
    memset(properties, 0, sizeof(properties));
    std::vector<int> e, he;
    for (int i = 0; i < atoi(argv[3]); i++) e.push_back(1 + i);
    for (int i = 0; i < atoi(argv[4]); i++) he.push_back(101 + i);
    for (int c = 0; c < 2; c++) {
        block(&properties[c], strcmp(argv[1], "server") == 0, atoi(argv[2]), e, he);
        e.push_back(51);
    }

    // Each extension as type, length and first byte.
    for (int c = 0; c < 2; c++) {
        const ptls_raw_extension_t *list = properties[c].additional_extensions;
        size_t room = c < (int)rooms.size() ? rooms[c] : 0;
        size_t end = 0;
        for (; end < room + SPARE && list[end].type != 0xffff; end++)
            std::cout << list[end].type << "/" << list[end].data.len << "/"
                      << (int)list[end].data.base[0] << " ";
        std::cout << "end mark " << (end < room ? "inside" : "outside") << std::endl;
    }
    std::cout << (properties[0].additional_extensions
        == properties[1].additional_extensions ? "one list" : "two lists") << std::endl;
    for (int c = 0; c < 2; c++) {
        const size_t *size = properties[c].client.max_early_data_size;
        std::cout << "early data " << (!size ? "unset"
            : on_stack(size, properties) ? "on the stack" : "kept") << std::endl;
    }
    return 0;
}
"""


def run_block(workdir, role, ticket, extensions, handshake_extensions):
    """Run the part of ``create_0rtt`` and return the lines the harness prints."""
    action = SHIM.read_text().split(SIGNATURE)[1]
    part = action.split(BEFORE)[1].split(END)[0]
    out = compile_and_run(
        HARNESS.replace("BODY", part.replace("`", "")),
        workdir,
        args=(role, str(ticket), str(extensions), str(handshake_extensions)),
        flags=("-std=c++11",),
    )
    return out.splitlines()


@pytest.mark.parametrize(
    ("extensions", "handshake_extensions", "first", "second"),
    [
        (0, 0, "", "51/1/42 "),
        (1, 0, "1/1/42 ", "1/1/42 51/1/42 "),
        (2, 1, "1/1/42 2/1/42 101/1/42 ", "1/1/42 2/1/42 51/1/42 101/1/42 "),
    ],
    ids=["none", "one", "both_kinds"],
)
def test_each_connection_has_a_list_with_room_for_its_end_mark(
    tmp_path, extensions, handshake_extensions, first, second
):
    """The 0-RTT test itself passes one extension and no handshake extension."""
    lines = run_block(tmp_path, "client", 0, extensions, handshake_extensions)

    assert lines[:3] == [
        f"{first}end mark inside",
        f"{second}end mark inside",
        "two lists",
    ]


@pytest.mark.parametrize(
    ("role", "ticket", "early_data"),
    [("client", 0, "kept"), ("client", 1, "kept"), ("server", 0, "unset")],
)
def test_the_early_data_size_outlives_the_action(tmp_path, role, ticket, early_data):
    """Only a client gives picotls a place for the number, with a ticket or not."""
    lines = run_block(tmp_path, role, ticket, 1, 0)

    assert lines[3:] == [f"early data {early_data}"] * 2
