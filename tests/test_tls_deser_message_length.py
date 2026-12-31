"""The TLS parser's check for a whole handshake message reads the 24-bit length.

A TLS handshake message starts with a one-byte type and a three-byte length.
The QUIC models' ``tls_deser.open_list_elem`` asks whether the bytes buffered so
far hold the whole next message, and the model feeds picotls only the messages
its parser consumed. If the check reads the length wrongly, a message cut at a
CRYPTO-frame boundary is judged whole, the parser's position jumps past it, and
the rest of the flight never reaches picotls, so the handshake never finishes.

Each test takes the C++ body of ``open_list_elem`` out of one model copy,
compiles it into a harness with ``-fsigned-char`` (``char`` is signed on the
amd64 tester, so a length byte of 0x80 or more must be read as unsigned), and
checks the verdict on messages that are whole, cut short, or started mid-way.
A host without a C++ compiler skips them.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

# The copies whose parser the QUIC models call, each with its literate mirror.
COPIES = (
    "protocol-testing/quic/tls_stack/tls_deser_ser.ivy",
    "protocol-testing/quic/tls_stack/tls_deser_ser.md",
    "protocol-testing/apt/apt_protocols/quic/tls_stack/tls_deser_ser.ivy",
    "protocol-testing/apt/apt_protocols/quic/tls_stack/tls_deser_ser.md",
)

ANCHOR = "virtual bool open_list_elem()"

# The members of tls_deser and its base class that the body reads.
HARNESS = """\
#include <cstdio>
#include <cstdlib>
#include <vector>

struct deser {
    std::vector<char> inp;
    int pos;
    std::vector<unsigned> fence;
    virtual bool more(unsigned bytes) {
        if (fence.size() > 0 && pos + bytes > fence.back()) {
            return false;
        }
        return inp.size() >= pos + bytes;
    }
    virtual bool open_list_elem() {
BODY
    }
    virtual ~deser() {}
};

// Each case is three arguments: the buffered size, the message's offset, and
// its four header bytes as one hex number. Prints 1 (whole) or 0 per case.
int main(int argc, char **argv) {
    for (int i = 1; i + 2 < argc; i += 3) {
        deser d;
        d.inp.assign(strtoul(argv[i], 0, 10), 0);
        d.pos = (int)strtoul(argv[i + 1], 0, 10);
        unsigned long header = strtoul(argv[i + 2], 0, 16);
        for (int b = 0; b < 4; b++) {
            d.inp[d.pos + b] = (char)((header >> (24 - 8 * b)) & 0xff);
        }
        putchar(d.open_list_elem() ? '1' : '0');
    }
    putchar('\\n');
    return 0;
}
"""

# (name, buffered size, offset, header, whole?). A header is type, then length.
CASES = (
    # A 1281-byte Certificate at byte 122 of a 1188-byte first CRYPTO chunk.
    ("certificate_cut_by_the_chunk", 1188, 122, "0b0004fd", False),
    ("certificate_whole", 1403, 122, "0b0004fd", True),
    # A 36-byte Finished whose last 3 bytes are in the next chunk.
    ("finished_cut_by_3_bytes", 1188, 1155, "14000020", False),
    # A length byte of 0x90 is read as 144, never as a negative char.
    ("low_length_byte_0x90_whole", 148, 0, "0b000090", True),
    ("low_length_byte_0x90_one_short", 147, 0, "0b000090", False),
    # The same for the two higher length bytes: 32768 and 8388608 bytes.
    ("mid_length_byte_0x80_whole", 32772, 0, "0b008000", True),
    ("mid_length_byte_0x80_one_short", 32771, 0, "0b008000", False),
    ("high_length_byte_0x80_whole", 8388612, 0, "0b800000", True),
    ("high_length_byte_0x80_one_short", 8388611, 0, "0b800000", False),
    # A second chunk that starts in the middle of a certificate.
    ("chunk_starting_mid_message", 771, 0, "28e4bc7e", False),
)


@pytest.mark.parametrize("copy", COPIES)
def test_open_list_elem_reads_the_three_length_bytes(copy, tmp_path):
    text = (PANTHER_IVY_ROOT / copy).read_text()
    source = HARNESS.replace("BODY", braced_body(text, ANCHOR))
    args = []
    for _, size, offset, header, _ in CASES:
        args += [str(size), str(offset), header]
    out = compile_and_run(source, tmp_path, args=args, flags=("-fsigned-char",))
    bits = out.strip()
    assert len(bits) == len(CASES), out
    verdicts = {name: bit == "1" for (name, *_), bit in zip(CASES, bits)}
    assert verdicts == {name: whole for name, *_, whole in CASES}
