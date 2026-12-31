"""The QUIC testers send a connection identifier back with every byte it came with.

The standard allows identifiers of up to 20 bytes, and the models hold them as
numbers of 16 bytes. ``quic_ser_deser.h`` keeps the bytes of the long ones and the
length of all of them, and every place that reads or writes an identifier goes
through it.

The tests build one program per model tree, the QUIC models and the attack
models' copy. It holds the C++ of the tree's own packet and TLS readers and
writers, of the shims' and the packet protection's conversions and of the Retry
tag, on top of the classes that ``ivy_to_cpp.py`` puts into every tester. So a
test reads bytes the way a tester does and looks at the bytes a tester sends.

A second program per packet protection is a small Ivy model. It holds the Ivy
text that takes identifiers out of whole packets, the tester's own ones and
those that the endpoints receive, and the lines with which the packet protection
and the shims choose between the two. It also reads and writes whole packets with the
tree's own readers and writers, in the order of a tester: a received packet goes
through the packet protection and then the reader, a sent one through the writer and
then the packet protection.
"""

import re
import subprocess
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, build_ivy_tester, compile_and_run

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "protocol-testing"
TREES = {
    "quic": MODELS / "quic",
    "apt": MODELS / "apt/apt_protocols/quic",
}
RUNTIME = ROOT / "ivy/include/1.7/tls_picotls.ivy"

PRELUDE = r"""
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>
typedef __int128_t int128_t;
typedef __uint128_t uint128_t;
namespace hash_space {
template <class K, class V> struct hash_map : std::map<K, V> {};
}
std::ostream &__ivy_out = std::cout;
struct deser_err {};
"""

# What the natives use: the model's types, and the part of picotls that the Retry
# tag calls. The stand-in cipher prints the data that the tag protects.
TYPES = r"""
struct cid { int128_t val; };
std::ostream &operator<<(std::ostream &s, const cid &c) { return s << c.val; }
typedef std::vector<unsigned> stream_data;

std::string hex(const std::vector<unsigned char> &bytes) {
    std::string text;
    char two[3];
    for (unsigned char byte : bytes) {
        snprintf(two, sizeof two, "%02x", byte);
        text += two;
    }
    return text;
}
template <class S> std::vector<unsigned char> plain(const S &bytes) {
    return std::vector<unsigned char>(bytes.begin(), bytes.end());
}

typedef struct { size_t tag_size; } ptls_aead_algorithm_t;
typedef struct { ptls_aead_algorithm_t *algo; } ptls_aead_context_t;
ptls_aead_algorithm_t ptls_openssl_aes128gcm = {16};
ptls_aead_context_t one_aead = {&ptls_openssl_aes128gcm};
ptls_aead_context_t *ptls_aead_new_direct(ptls_aead_algorithm_t *, int, const void *,
                                          const void *) {
    return &one_aead;
}
size_t ptls_aead_encrypt(ptls_aead_context_t *, void *, const void *, size_t, uint64_t,
                         const void *ad, size_t len) {
    const unsigned char *bytes = (const unsigned char *)ad;
    std::cout << hex(std::vector<unsigned char>(bytes, bytes + len)) << "\n";
    return 16;
}
"""

# Every argument of the program is one step, <step>:<name>:<value>[:<value>...].
# The steps run in order in one tester, so what one reads the next can write.
MAIN = r"""
std::vector<unsigned char> unhex(const std::string &text) {
    std::vector<unsigned char> bytes;
    for (size_t i = 0; i + 1 < text.size(); i += 2)
        bytes.push_back(strtoul(text.substr(i, 2).c_str(), 0, 16));
    return bytes;
}
int128_t number(const std::string &text) {
    uint128_t value = 0;
    for (unsigned char byte : unhex(text)) value = (value << 8) | byte;
    return value;
}
void show(int128_t value) {
    std::vector<unsigned char> bytes;
    for (int i = 15; i >= 0; i--) bytes.push_back((value >> (8 * i)) & 0xff);
    std::cout << hex(bytes) << "\n";
}

// Read the first byte, the version and the two identifiers of a packet.
template <class D> void read_head(D &d) {
    int128_t value;
    for (int i = 0; i < 4; i++) {
        d.get(value);
        if (i > 1) show(value);
    }
}
template <class D> void read_packet(const std::string &packet) {
    std::vector<unsigned char> bytes = unhex(packet);
    D d(std::vector<char>(bytes.begin(), bytes.end()));
    read_head(d);
}
// Read a short packet's first byte and identifier, and write them again.
template <class D, class S> void relay(const std::string &packet) {
    std::vector<unsigned char> bytes = unhex(packet);
    D d(std::vector<char>(bytes.begin(), bytes.end()));
    S s;
    int128_t value;
    for (int i = 0; i < 2; i++) {
        d.get(value);
        s.set(value);
    }
    std::cout << hex(plain(s.res)) << "\n";
}
// Read a short packet with one NEW_CONNECTION_ID frame.
template <class D> void read_frame(const std::string &packet) {
    std::vector<unsigned char> bytes = unhex(packet);
    D d(std::vector<char>(bytes.begin(), bytes.end()));
    read_head(d);
    d.close_list();
    int128_t value;
    d.get(value);
    if (!d.open_list_elem() || d.open_tag(std::vector<std::string>()) != 16) exit(3);
    for (int i = 0; i < 4; i++) d.get(value);
    show(value);
}
template <class S> void write_head(S &s, int type, const std::string &dst,
                                   const std::string &src) {
    s.set((int128_t)type);
    s.set((int128_t)1);
    s.set(number(dst));
    s.set(number(src));
}
template <class S> void write_packet(int type, const std::string &dst,
                                     const std::string &src) {
    S s;
    write_head(s, type, dst, src);
    std::cout << hex(plain(s.res)) << "\n";
}
// Write an Initial packet and a 0-RTT packet after it; print the head of the second
// one, without the 2 bytes that it keeps free for the payload's length.
template <class S> void write_second_head(const std::string &dst,
                                          const std::string &src) {
    S s;
    write_head(s, 0, dst, src);
    s.open_list(0);
    s.close_list();
    s.set((int128_t)0);
    s.close_tag();
    s.close_list();
    size_t before = s.res.size();
    write_head(s, 1, dst, src);
    std::vector<char> head(s.res.begin() + before, s.res.end() - 2);
    std::cout << hex(plain(head)) << "\n";
}
// Write a short packet with one NEW_CONNECTION_ID frame; print the frame's identifier.
template <class S> void write_frame(const std::string &id, int len) {
    S s;
    write_head(s, 3, "00", "00");
    s.open_list(0);
    s.close_list();
    s.set((int128_t)0);
    s.open_tag(16, "");
    s.set((int128_t)1);
    s.set((int128_t)0);
    s.set((int128_t)len);
    size_t before = s.res.size();
    s.set(number(id));
    std::cout << hex(plain(std::vector<char>(s.res.begin() + before, s.res.end()))) << "\n";
}

// What a tester does at the start of each of its runs.
void start_run() {
INIT
}
// What a shim does with the lengths of a packet that it received.
void export_lengths(unsigned long long dcil, unsigned long long scil) {
EXPORT
}
// What it does with them too, before it knows whether the packet can be decrypted.
void take_lengths(unsigned long long dcil, unsigned long long scil) {
TAKE
}

int main(int argc, char **argv) {
    start_run();
    for (int n = 1; n < argc; n++) {
        std::vector<std::string> a;
        std::stringstream parts(argv[n]);
        std::string part;
        while (std::getline(parts, part, ':')) a.push_back(part);
        a.resize(8);
        const std::string &step = a[0], &name = a[1];
        if (step == "run") {
            start_run();
        } else if (step == "sent") {
            std::vector<unsigned char> packet = unhex(a[1]);
            std::cout << quic_sent_cid_len(packet, atoi(a[2].c_str())) << "\n";
        } else if (step == "export") {
            export_lengths(atoi(a[2].c_str()), atoi(a[3].c_str()));
        } else if (step == "take") {
            take_lengths(atoi(a[2].c_str()), atoi(a[3].c_str()));
        } else if (step == "field") {
            tls_field_bytes_map[name] = a[2].size() / 2;
            std::vector<unsigned char> bytes = unhex(a[2]);
            tls_deser d(std::vector<char>(bytes.begin(), bytes.end()));
            int128_t value;
            d.open_field(name);
            d.get(value);
            show(value);
        } else if (step == "message") {
            // One reader and one writer for all the fields, as in a TLS message.
            std::vector<unsigned char> bytes;
            for (size_t f = 1; f + 1 < a.size() && !a[f].empty(); f += 2) {
                std::vector<unsigned char> field = unhex(a[f + 1]);
                bytes.insert(bytes.end(), field.begin(), field.end());
            }
            tls_deser d(std::vector<char>(bytes.begin(), bytes.end()));
            tls_ser s;
            for (size_t f = 1; f + 1 < a.size() && !a[f].empty(); f += 2) {
                int128_t value;
                tls_field_bytes_map[a[f]] = a[f + 1].size() / 2;
                d.open_field(a[f]);
                d.get(value);
                s.open_field(a[f]);
                s.set(value);
                show(value);
            }
            std::cout << hex(plain(s.res)) << "\n";
        } else if (step == "setfield") {
            // Without a length the field has the one that the steps before left.
            if (!a[3].empty()) tls_field_bytes_map[name] = atoi(a[3].c_str());
            tls_ser s;
            s.open_field(name);
            s.set(number(a[2]));
            std::cout << hex(plain(s.res)) << "\n";
        } else if (step == "first") {
            // The parameter in which a server repeats the client's first destination
            // identifier: as it is written, and the number that is read from it.
            const std::string parameter = "original_destination_connection_id";
            tls_ser s;
            s.open_tag(0, parameter);
            s.open_field("dcid");
            s.set(number(a[2]));
            s.close_field();
            s.close_tag();
            std::cout << hex(plain(s.res)) << "\n";
            tls_deser d(s.res);
            int128_t value;
            if (d.open_tag(std::vector<std::string>(1, parameter)) != 0) return 3;
            d.open_field("dcid");
            d.get(value);
            show(value);
        } else if (step == "tag") {
            retry_tag(a[2], a[3], a[4], a[5]);
        }
STEPS
        else return 2;
    }
    return 0;
}
"""

RETRY_TAG = r"""
void retry_tag(const std::string &odcid_hex, const std::string &dcid_hex,
               const std::string &scid_hex, const std::string &token_hex) {
    unsigned long long odcil = odcid_hex.size() / 2, dcil = dcid_hex.size() / 2;
    unsigned long long scil = scid_hex.size() / 2, seq = 0, h = 0xf0;
    unsigned pversion = 1;
    bool is_recv = false;
    cid odcid = {number(odcid_hex)}, dcid = {number(dcid_hex)};
    cid scid = {number(scid_hex)};
    std::vector<unsigned char> cipher;
    stream_data token = stream(token_hex);
BODY
}
"""


# Keep an identifier of 18 bytes. Then print the length that is found in each beginning
# of a short packet to it, from no byte at all to one byte after the identifier.
SHORT_PACKETS = r"""
struct packet_bytes {
    std::vector<unsigned char> bytes;
    size_t size() const { return bytes.size(); }
    unsigned char operator[](size_t n) const {
        if (n >= bytes.size()) {
            std::cout << "read byte " << n << " of " << bytes.size() << "\n";
            exit(4);
        }
        return bytes[n];
    }
};
int main() {
    std::vector<unsigned char> peer, sent(1, 0x43);
    for (int n = 0; n < 18; n++) peer.push_back(0xa1 + n);
    quic_cid_from_bytes(peer);
    sent.insert(sent.end(), peer.begin(), peer.end());
    sent.push_back(0);
    for (size_t size = 0; size <= sent.size(); size++) {
        packet_bytes packet = {{sent.begin(), sent.begin() + size}};
        std::cout << quic_sent_cid_len(packet, 8) << "\n";
    }
}
"""


def _native(text: str, anchor: str) -> str:
    """Return the C++ between the first ``<<<`` from ``anchor`` on and its ``>>>``."""
    assert text.count(anchor) == 1, anchor
    body = text[text.index(anchor) :]
    return body[re.search(r"<<<.*\n", body).end() : body.index(">>>")]


def _base_classes() -> str:
    """Return the reader and the writer that every tester's classes derive from."""
    text = (ROOT / "ivy/ivy_to_cpp.py").read_text()
    start = text.index("struct ivy_ser_128 {")
    part = text[start : text.index("struct ivy_socket_deser_128", start)]
    return part.replace("\\\\", "\\")


def _program(tree: str) -> str:
    """Return the C++ source of one model tree's program."""
    model = TREES[tree]
    header = f'"{model}/quic_utils/quic_ser_deser.h"'
    source = [PRELUDE, _base_classes()]
    steps = []
    names = sorted(
        path.stem
        for path in (model / "quic_utils").glob("quic_*ser*.ivy")
        if "random" not in path.stem
    )
    # quic_deser holds the lengths that the others use.
    names.sort(key=lambda name: name != "quic_deser")
    files = [model / "tls_stack/tls_deser_ser.ivy"]
    files += [model / "quic_utils" / f"{name}.ivy" for name in names]
    for path in files:
        block = _native(path.read_text(), "<<< impl\n")
        block = block.replace("QUOTEME(QUIC_SER_DESER_HEADER_PATH)", header)
        source.append(block.replace("`", ""))
    for name in names:
        if name.startswith("quic_deser"):
            steps.append(f'if (step == "read" && name == "{name}")')
            steps.append(f"    read_packet<{name}>(a[2]);")
        else:
            steps.append(f'if (step == "write" && name == "{name}")')
            steps.append(f"    write_packet<{name}>(atoi(a[2].c_str()), a[3], a[4]);")
    for name in ("quic_deser", "quic_deser_zerortt"):
        steps.append(f'if (step == "frame" && name == "{name}")')
        steps.append(f"    read_frame<{name}>(a[2]);")
    for name in ("quic_ser", "quic_ser_zerortt"):
        steps.append(f'if (step == "setframe" && name == "{name}")')
        steps.append(f"    write_frame<{name}>(a[2], atoi(a[3].c_str()));")
    steps.append('if (step == "second" && name == "quic_ser_zerortt")')
    steps.append("    write_second_head<quic_ser_zerortt>(a[2], a[3]);")
    for name in names:
        if name.startswith("quic_deser_short_enc"):
            writer = name.replace("deser", "ser")
            steps.append(f'if (step == "relay" && name == "{name}")')
            steps.append(f"    relay<{name}, {writer}>(a[2]);")
    source.append(TYPES)
    for path in _conversions(tree):
        text = path.read_text()
        name = re.sub(r"\W", "_", str(path.relative_to(MODELS)))
        read = _native(text, "action bytes_to_cid(bytes:stream_data)")
        source.append(f"cid from_{name}(const stream_data &bytes)")
        source.append(f"{{ cid val; {read} return val; }}")
        steps.append(f'if (step == "from" && name == "{path.relative_to(MODELS)}")')
        steps.append(f"    show(from_{name}(stream(a[2])).val);")
        if "action cid_to_bytes(" in text:
            write = _native(text, "action cid_to_bytes(c:cid,len:cid_length)")
            source.append(f"stream_data to_{name}(cid c, unsigned len)")
            source.append(f"{{ stream_data res; {write} return res; }}")
            steps.append(f'if (step == "to" && name == "{path.relative_to(MODELS)}")')
            steps.append(
                f"    std::cout << hex(plain(to_{name}(cid{{number(a[2])}}, "
                'atoi(a[3].c_str())))) << "\\n";'
            )
    # One chain: each step is an "else if" after the ones that are always there.
    chain = "\n".join(
        " " * 8 + ("else " + line if line.startswith("if") else line) for line in steps
    )
    init = _native(files[0].read_text(), "<<< init\n")
    shim = (model / "quic_shims/quic_shim.ivy").read_text()
    export = _native(shim, "action export_length_cid_extension(")
    take = _native(shim, "action export_length_cid(")
    main = MAIN.replace("STEPS", chain)
    main = main.replace("INIT", init).replace("EXPORT", export)
    main = main.replace("TAKE", take)
    helpers, body = main.split("// Read the first byte", 1)
    runtime = RUNTIME.read_text()
    tag = _native(runtime, "implement compute_retry_integrity_tag(")
    close = "void close_saved_token(FILE *fp, const char *file)"
    source += [
        helpers,
        "stream_data stream(const std::string &text) {\n"
        "    std::vector<unsigned char> bytes = unhex(text);\n"
        "    return stream_data(bytes.begin(), bytes.end());\n}",
        f"{close} {{{braced_body(runtime, close)}}}",
        RETRY_TAG.replace("BODY", tag),
        "// Read the first byte" + body,
    ]
    return "\n".join(source)


def _natives(tree: str) -> str:
    """Return the C++ of the tree's TLS and packet readers and writers."""
    model = TREES[tree]
    header = f'"{model}/quic_utils/quic_ser_deser.h"'
    names = ("tls_stack/tls_deser_ser", "quic_utils/quic_deser", "quic_utils/quic_ser")
    blocks = [
        _native((model / f"{name}.ivy").read_text(), "<<< impl\n") for name in names
    ]
    text = "\n".join(blocks).replace("QUOTEME(QUIC_SER_DESER_HEADER_PATH)", header)
    return text.replace("`", "")


def _conversions(tree: str) -> list:
    """Return the tree's files that turn bytes into an identifier's number."""
    model = TREES[tree]
    files = [model / "quic_stack/quic_protection.ivy"]
    files += sorted((model / "quic_shims").rglob("quic_shim*.ivy"))
    if tree == "apt":
        files.append(MODELS / "apt/apt_stack/protection.ivy")
    return [path for path in files if "action bytes_to_cid(" in path.read_text()]


@pytest.fixture(scope="module", params=sorted(TREES))
def tester(request, tmp_path_factory):
    """Build one tree's program; return a function that runs steps in it."""
    workdir = tmp_path_factory.mktemp(f"cids_{request.param}")
    compile_and_run(_program(request.param), workdir, flags=("-std=c++11", "-w"))

    def run(*steps: str, **env: str) -> list:
        done = subprocess.run(
            [str(workdir / "harness"), *steps],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            env=env,
        )
        assert done.returncode == 0, (steps, done.stdout, done.stderr[-2000:])
        return done.stdout.splitlines()

    run.tree = request.param
    return run


def _id(length: int, first: int = 0xA1) -> str:
    """Return an identifier of ``length`` different bytes, as hexadecimal digits."""
    return bytes((first + 7 * n) & 0xFF for n in range(length)).hex()


def _tail(identifier: str) -> str:
    """Return the number that the model holds for an identifier."""
    return identifier[-32:].rjust(32, "0")


def _long(dst: str, src: str, first: str = "c3") -> str:
    """Return the head of a long packet, with what a reader wants after it."""
    parts = (first, "00000001", f"{len(dst) // 2:02x}", dst, f"{len(src) // 2:02x}")
    return "".join(parts) + src + "00" * 24


OWN = "0000000000000001"  # The tester's own identifier.
# The pairs whose writer answers the packet that the reader read, and the pairs whose
# writer passes that packet on.
ANSWERS = {
    "quic": ["", "_retry", "_vn", "_zerortt"],
    "apt": ["", "_retry", "_vn", "_zerortt", "_enc_server"],
}
RELAYS = {"quic": ["_forged"], "apt": ["_forged", "_enc_client"]}
LENGTHS = [2, 8, 15, 16, 17, 18, 19, 20]


@pytest.mark.parametrize("length", LENGTHS)
@pytest.mark.parametrize("first", [0xA1, 0x00])
def test_an_answer_goes_to_the_identifier_as_it_came(tester, length, first):
    """Every pair of readers and writers, with and without a leading zero byte."""
    peer = _id(length, first)
    number, own = _tail(peer), _tail(OWN)
    for kind in ANSWERS[tester.tree]:
        lines = tester(
            f"read:quic_deser{kind}:{_long(OWN, peer)}",
            # The version negotiation packet's writer takes the lengths from here.
            f"export::8:{length}",
            f"write:quic_ser{kind}:1:{number}:{own}",
        )
        assert lines[:2] == [own, number], kind
        assert lines[2].endswith(f"00000001{length:02x}{peer}08{OWN}"), kind


@pytest.mark.parametrize("length", LENGTHS)
@pytest.mark.parametrize("first", [0xA1, 0x00])
def test_a_relay_passes_the_identifiers_on_as_they_came(tester, length, first):
    """The writers of forged packets and of relayed ones keep both identifiers."""
    peer = _id(length, first)
    number, own = _tail(peer), _tail(OWN)
    for kind in RELAYS[tester.tree]:
        lines = tester(
            f"read:quic_deser{kind}:{_long(peer, OWN)}",
            f"write:quic_ser{kind}:1:{number}:{own}",
        )
        assert lines[:2] == [number, own], kind
        assert lines[2].endswith(f"00000001{length:02x}{peer}08{OWN}"), kind


@pytest.mark.parametrize("sizes", [(20, 20), (20, 17), (17, 20)], ids=str)
def test_two_long_identifiers_in_one_packet_keep_their_bytes(tester, sizes):
    """Each pair of readers and writers; each field has its own length."""
    dst, src = _id(sizes[0]), _id(sizes[1], 0x33)
    pairs = [(kind, src, dst) for kind in ANSWERS[tester.tree]]
    pairs += [(kind, dst, src) for kind in RELAYS[tester.tree]]
    for kind, to, by in pairs:
        lines = tester(
            f"read:quic_deser{kind}:{_long(dst, src)}",
            f"setfield:scid:{_tail(dst)}:{sizes[0]}",
            f"setfield:scid:{_tail(src)}:{sizes[1]}",
            f"export::{sizes[0]}:{sizes[1]}",
            f"write:quic_ser{kind}:1:{_tail(to)}:{_tail(by)}",
        )
        assert lines[:4] == [_tail(dst), _tail(src), dst, src], kind
        # A Retry packet has the tester's own identifier there, always 8 bytes.
        by = by[-16:] if kind == "_retry" else by
        heads = [f"{len(name) // 2:02x}{name}" for name in (to, by)]
        assert lines[4].endswith("00000001" + "".join(heads)), kind


# The tested program can give its identifiers different lengths. The first one is in its
# long packets, the second one comes later. Those of less than 16 bytes are not in the
# table of the bytes.
UNEQUAL = [(20, 18), (18, 20), (20, 16), (16, 20), (18, 17)]
UNEQUAL += [(20, 8), (8, 20), (8, 12), (12, 8), (15, 16), (4, 1)]
# A client's first packet, from the tester's own identifier to one that it made up.
FIRST = f"write:quic_ser:0:{'0a'.rjust(32, '0')}:{OWN.rjust(32, '0')}"
LONG_UNEQUAL = [sizes for sizes in UNEQUAL if min(sizes) >= 16]


def _named(identifier: str) -> str:
    """Return an identifier as a long packet has it, after the byte with its length."""
    return f"{len(identifier) // 2:02x}{identifier}"


@pytest.mark.parametrize("sizes", UNEQUAL, ids=str)
def test_each_identifier_is_written_in_its_own_length(tester, sizes):
    """Two identifiers in use at once, each written after the other one arrived.

    "Destination Connection ID Length: The byte following the version contains the
    length in bytes of the Destination Connection ID field that follows it."
    [rfc9000:17.2]
    """
    first, second = _id(sizes[0]), _id(sizes[1], 0x33)
    frame = f"43{OWN}00000000180100" + _named(second) + "5a" * 16
    own = _tail(OWN)
    lines = tester(
        f"read:quic_deser:{_long(OWN, first)}",
        f"frame:quic_deser:{frame}",
        # The one that came last, and the one before it.
        *(
            f"{step}:{_tail(peer)}:{own}"
            for peer in (second, first)
            for step in (
                "write:quic_ser:1",
                "write:quic_ser:3",
                "write:quic_ser_zerortt:0",
                "second:quic_ser_zerortt",
                "write:quic_ser_retry:1",
            )
        ),
        # A long packet from the second one, and the first one again.
        f"read:quic_deser:{_long(OWN, second)}",
        f"write:quic_ser:1:{_tail(first)}:{own}",
        f"write:quic_ser:3:{_tail(first)}:{own}",
    )
    # The packets' readers print the version or the 0 of a short one, and more numbers.
    written = [line for line in lines if line[:2] in ("43", "c3", "d3", "f6")]
    expected = []
    for peer in (second, first):
        head = f"00000001{_named(peer)}{_named(OWN)}"
        expected += [f"d3{head}", f"43{peer}", f"c3{head}", f"d3{head}", f"f6{head}"]
    head = f"00000001{_named(first)}{_named(OWN)}"
    expected += [f"d3{head}", f"43{first}"]
    assert written == expected


def test_all_pairs_of_lengths_are_told_apart(tester):
    """Every two lengths from 1 to 20 bytes, each identifier written after the other."""
    own = _tail(OWN)
    for one in range(1, 21):
        steps, expected = [], []
        for two in range(1, 21):
            if one == two:
                continue
            first, second = _id(one, 0x21 + two), _id(two, 0x93 + two)
            frame = f"43{OWN}00000000180100" + _named(second) + "5a" * 16
            steps += ["run", FIRST, f"read:quic_deser:{_long(OWN, first)}"]
            steps.append(f"frame:quic_deser:{frame}")
            for peer in (second, first):
                steps.append(f"write:quic_ser:3:{_tail(peer)}:{own}")
                steps.append(f"write:quic_ser:1:{_tail(peer)}:{own}")
                head = f"00000001{_named(peer)}{_named(OWN)}"
                expected += [f"43{peer}", f"d3{head}"]
        lines = tester(*steps)
        # The first packet and 5 numbers stand before the 4 packets of each pair.
        assert [x for n, x in enumerate(lines) if n % 10 > 5] == expected, one


@pytest.mark.parametrize("length", range(16, 21))
@pytest.mark.parametrize("last", ["00", "01"])
@pytest.mark.parametrize("lead", ["00", "a7"])
def test_a_long_identifier_with_the_number_0_or_1(tester, length, last, lead):
    """The other side's one has its own length, the tester's own one keeps its 8 bytes.

    The two can be the same number: 1 in 8 bytes is the tester's own identifier.
    """
    peer = (last.rjust(32, "0")).rjust(2 * length, "0")
    peer = lead * (length - 16) + peer[-32:]
    own, number = _tail(OWN), _tail(peer)
    writes = [f"write:quic_ser:{kind}:{number}:{own}" for kind in (1, 3)]
    writes += [f"write:quic_ser_retry:1:{number}:{own}"]
    writes += [f"write:quic_ser_zerortt:1:{number}:{own}"]
    head = f"00000001{_named(peer)}{_named(OWN)}"
    written = [f"d3{head}", f"43{peer}", f"f6{head}", f"d3{head}"]
    frame = f"43{OWN}00000000180100" + _named(peer) + "5a" * 16
    # It comes in a long packet, or in a frame after one from another identifier. A
    # short packet to the tester comes after it.
    for known in (
        [f"read:quic_deser:{_long(OWN, peer)}"],
        [f"read:quic_deser:{_long(OWN, _id(20))}", f"frame:quic_deser:{frame}"],
    ):
        steps = [FIRST, *known, f"read:quic_deser:43{OWN}" + "00" * 24]
        assert tester(*steps, *writes)[-4:] == written


@pytest.mark.parametrize("last", ["00", "01"])
@pytest.mark.parametrize("length", [1, 4, 7])
def test_a_short_identifier_with_the_number_0_or_1(tester, length, last):
    """A program can count its identifiers from 0 or 1."""
    peer = last.rjust(2 * length, "0")
    lines = tester(
        FIRST,
        f"read:quic_deser:{_long(OWN, peer)}",
        f"read:quic_deser:43{OWN}" + "00" * 24,
        f"write:quic_ser:1:{_tail(peer)}:{_tail(OWN)}",
        f"write:quic_ser:3:{_tail(peer)}:{_tail(OWN)}",
    )
    assert lines[-2:] == [f"d300000001{_named(peer)}{_named(OWN)}", f"43{peer}"]


def test_one_number_in_two_short_lengths_does_not_end_the_test(tester):
    """The model cannot tell them apart; the length that arrived last counts.

    That of the tester's own identifier of the same number does not count.
    """
    lines = tester(
        FIRST,
        f"read:quic_deser:{_long(OWN, '000a')}",
        f"write:quic_ser:3:{_tail('0a')}:00",
        f"read:quic_deser:{_long(OWN, '0a')}",
        f"write:quic_ser:3:{_tail('0a')}:00",
        # As the first destination of the tester, which the other side repeats, too.
        f"field:dcid:{'0a'.rjust(16, '0')}",
        f"field:scid:{'0a'.rjust(16, '0')}",
        f"field:pcid:{'0a'.rjust(16, '0')}",
        f"write:quic_ser:3:{_tail('0a')}:{_tail(OWN)}",
    )
    assert [line for line in lines if line[:2] == "43"] == ["43000a", "430a", "430a"]
    lines = tester(
        FIRST,
        f"read:quic_deser:{_long(OWN, '01')}",
        f"read:quic_deser:{_long(OWN, OWN)}",
        f"write:quic_ser:3:{_tail(OWN)}:{_tail(OWN)}",
        f"read:quic_deser:{_long(OWN, '000001')}",
        f"write:quic_ser:3:{_tail(OWN)}:{_tail(OWN)}",
    )
    assert [line for line in lines if line[:2] == "43"] == ["4301", "43000001"]


@pytest.mark.parametrize("name", ["dcid", "scid", "rcid", "pcid"])
def test_a_parameter_does_not_change_a_length_from_a_packet(tester, name):
    """The tester's own messages are read too, and it can write any number there."""
    peer = _id(5)
    lines = tester(
        f"read:quic_deser:{_long(OWN, peer)}",
        f"field:{name}:{peer.rjust(16, '0')}",
        f"write:quic_ser:3:{_tail(peer)}:00",
    )
    assert lines[-1] == f"43{peer}"


def test_the_identifier_of_a_preferred_address_has_its_own_length(tester):
    """It stands in no packet, only in this transport parameter."""
    peer, other = _id(20), _id(9, 0x33)
    lines = tester(
        f"read:quic_deser:{_long(OWN, peer)}",
        f"field:pcid:{other}",
        f"write:quic_ser:3:{_tail(other)}:00",
        f"write:quic_ser:3:{_tail(peer)}:00",
    )
    assert lines[-2:] == [f"43{other}", f"43{peer}"]


def test_the_first_destination_that_the_tester_made_up_keeps_its_length(tester):
    """A client can still send to it when the server has answered."""
    made_up, own, peer = _tail("0a"), _tail(OWN), _id(20)
    lines = tester(
        f"write:quic_ser:0:{made_up}:{own}",
        f"read:quic_deser:{_long(OWN, peer)}",
        f"write:quic_ser:0:{made_up}:{own}",
        f"write:quic_ser:0:{_tail(peer)}:{own}",
    )
    first = f"c300000001{_named('0a'.rjust(16, '0'))}{_named(OWN)}"
    assert lines[0] == lines[3] == first
    assert lines[4] == f"c300000001{_named(peer)}{_named(OWN)}"


@pytest.mark.parametrize("length", [0, 4, 20])
def test_the_first_packet_of_a_second_client(tester, length):
    """The server has answered the first client before the second one sends."""
    peers = _id(length), _id(length, 0x33)
    clients = [("01", "02"), ("03", "04")]
    for kind in ("quic_ser", "quic_ser_zerortt"):
        steps, expected = [], []
        for (source, made_up), peer in zip(clients, peers):
            source, made_up = source.rjust(16, "0"), made_up.rjust(16, "0")
            first = f"write:{kind}:0:{_tail(made_up)}:{_tail(source)}"
            steps += [first, f"read:quic_deser:{_long(source, peer)}", first]
            steps.append(f"write:{kind}:1:{_tail(peer)}:{_tail(source)}")
            head = f"c300000001{_named(made_up)}{_named(source)}"
            expected += [head, head, f"d300000001{_named(peer)}{_named(source)}"]
        lines = tester(*steps)
        # The reader prints two numbers after the first packet of each client.
        assert [line for n, line in enumerate(lines) if n % 5 not in (1, 2)] == expected


@pytest.mark.parametrize(
    "step",
    [
        "setframe:quic_ser:{}:8",
        "setframe:quic_ser_zerortt:{}:8",
        f"write:quic_ser:1:{_tail(OWN)}:{{}}",
        f"write:quic_ser_zerortt:0:{_tail(OWN)}:{{}}",
        f"write:quic_ser_zerortt:1:{_tail(OWN)}:{{}}",
        f"write:quic_ser_retry:1:{_tail(OWN)}:{{}}",
    ],
)
def test_every_writer_names_the_testers_own_identifier(tester, step):
    """The other side has one of the same number in 4 bytes."""
    own, peer = "05".rjust(16, "0"), "00000005"
    lines = tester(
        step.format(_tail(own)),
        f"frame:quic_deser:{_frame(peer)}",
        # A packet to the tester's own one does not change the length of the other.
        f"read:quic_deser:43{own}" + "00" * 24,
        f"write:quic_ser:3:{_tail(peer)}:{_tail(OWN)}",
    )
    assert lines[-1] == f"43{peer}"


@pytest.mark.parametrize("length", [17, 20])
def test_the_source_is_not_an_identifier_of_the_other_side(tester, length):
    """The second client's own one is 3, and a server's long one has that number."""
    own, peer = "03".rjust(16, "0"), "03".rjust(2 * length, "0")
    made_up = "04".rjust(16, "0")
    lines = tester(
        f"write:quic_ser:0:{_tail(made_up)}:{_tail(own)}",
        f"frame:quic_deser:{_frame(peer)}",
        f"write:quic_ser:1:{_tail(peer)}:{_tail(own)}",
        f"write:quic_ser_zerortt:0:{_tail(peer)}:{_tail(own)}",
        f"write:quic_ser_zerortt:1:{_tail(peer)}:{_tail(own)}",
        f"read:quic_deser:43{own}" + "00" * 24,
        f"write:quic_ser:3:{_tail(peer)}:{_tail(own)}",
    )
    head = f"00000001{_named(peer)}{_named(own)}"
    assert lines[4:7] == [f"d3{head}", f"c3{head}", f"d3{head}"]
    assert lines[-1] == f"43{peer}"


@pytest.mark.parametrize(
    "frames, length",
    [((1,), 1), ((20,), 20), ((0,), 8), ((21,), 8), ((12, 8), 12), ((12, 21), 12)],
    ids=str,
)
def test_the_length_that_a_frame_gives_the_testers_own_identifier(
    tester, frames, length
):
    """The first one counts, but not one that no identifier has.

    A test can put 0 or more than 20 into a NEW_CONNECTION_ID frame on purpose.
    """
    own, peer = _tail("05"), _id(8)
    lines = tester(
        *(f"setframe:quic_ser:{own}:{given}" for given in frames),
        f"read:quic_deser:{_long(OWN, peer)}",
        f"write:quic_ser:1:{_tail(peer)}:{own}",
    )
    source = "05".rjust(2 * length, "0")
    assert lines[-1] == f"d300000001{_named(peer)}{_named(source)}"


@pytest.mark.parametrize("length", [5, 12])
def test_a_frame_leaves_the_source_in_use_alone(tester, length):
    """A random frame can name the number of the tester's source in another length.

    "Once a client has received a valid Initial packet from the server, it MUST discard
    any subsequent packet it receives on that connection with a different Source
    Connection ID." [rfc9000:7.2]
    """
    # The number 1 has 8 bytes as a source whatever was noted, so this one is another.
    source, peer = "05".rjust(16, "0"), _id(4)
    own = _tail(source)
    packet = f"write:quic_ser:2:{_tail(peer)}:{own}"
    lines = tester(
        f"read:quic_deser:{_long(source, peer)}",
        packet,
        f"setframe:quic_ser:{own}:{length}",
        packet,
    )
    written = [line for line in lines if line.startswith("e3")]
    assert written == [f"e300000001{_named(peer)}{_named(source)}"] * 2


@pytest.mark.parametrize("length", [0, 1, 4, 7, 8, 9, 12, 15, 16, 20])
def test_a_retry_goes_to_a_client_that_was_not_decrypted(tester, length):
    """The Retry tests make no keys before their Retry, so no reader sees the client.

    The shim takes both identifiers and their lengths from the bytes of the packet. "The
    server populates the Destination Connection ID with the connection ID that the
    client included in the Source Connection ID of the Initial packet."
    [rfc9000:17.2.5.1]
    """
    chosen, peer, own = _id(8, 0x57), _id(length), "05".rjust(16, "0")
    retry = f"write:quic_ser_retry:1:{_tail(peer)}:{_tail(own)}"
    head = f"00000001{_named(peer)}{_named(own)}"
    for path in _shims(tester.tree):
        shim = path.relative_to(MODELS)
        lines = tester(
            f"from:{shim}:{chosen}",
            # The shim has the number 0, one zero byte, for an empty identifier.
            f"from:{shim}:{peer or '00'}",
            f"export::8:{length}",
            f"take::8:{length}",
            retry,
            # The client answers and is decrypted now.
            f"read:quic_deser:{_long(own, peer)}",
            retry,
            f"write:quic_ser:1:{_tail(peer)}:{_tail(own)}",
            f"write:quic_ser:3:{_tail(peer)}:{_tail(own)}",
        )
        assert lines[2] == lines[5] == f"f6{head}", shim
        assert lines[6:] == [f"d3{head}", f"43{peer}"], shim


@pytest.mark.parametrize("length", [16, 20])
def test_an_identifier_that_only_a_shim_read_keeps_its_length(tester, length):
    """A man in the middle takes it from the bytes and reads no packet."""
    peer = _id(length)
    for path in _shims(tester.tree):
        shim = path.relative_to(MODELS)
        lines = tester(
            f"from:{shim}:{peer}",
            *(
                f"write:{kind}:1:{_tail(peer)}:{_tail(OWN)}"
                for kind in ("quic_ser", "quic_ser_zerortt", "quic_ser_retry")
            ),
        )
        head = f"00000001{_named(peer)}{_named(OWN)}"
        assert lines[1:] == [f"d3{head}", f"d3{head}", f"f6{head}"], shim


@pytest.mark.parametrize("sizes", LONG_UNEQUAL, ids=str)
@pytest.mark.parametrize(
    "step", ["write:quic_ser:1", "write:quic_ser_zerortt:1", "second:quic_ser_zerortt"]
)
def test_the_source_identifier_has_its_own_length_too(tester, sizes, step):
    """The last long packet that arrived went to another identifier."""
    first, second, peer = _id(sizes[0]), _id(sizes[1], 0x33), _id(20, 0x57)
    lines = tester(
        f"read:quic_deser:{_long(first, peer)}",
        f"read:quic_deser:{_long(second, peer)}",
        f"{step}:{_tail(peer)}:{_tail(first)}",
    )
    assert lines[4] == f"d300000001{_named(peer)}{_named(first)}"


def test_an_identifier_that_never_arrived_has_8_bytes(tester):
    """A client made it up, and the keys of its first packet come from 8 bytes.

    "This Destination Connection ID MUST be at least 8 bytes in length."
    [rfc9000:7.2]

    0 is the empty identifier too, which leaves no byte in a packet.
    """
    number, own = _tail(_id(8)), _tail(OWN)
    for kind in ("quic_ser", "quic_ser_zerortt"):
        writes = [f"write:{kind}:1:{number}:{own}", f"write:{kind}:3:{number}:{own}"]
        expected = [f"d30000000108{_id(8)}08{OWN}", f"43{_id(8)}"]
        assert tester(*writes) == expected
        for length in (0, 4, 12, 20):
            lines = tester(f"read:quic_deser:{_long(OWN, _id(length, 0x33))}", *writes)
            assert lines[2:] == expected, length
        lines = tester(
            f"read:quic_deser:{_long(_id(18), _id(20))}", f"write:{kind}:1:{own}:{own}"
        )
        assert lines[2:] == [f"d30000000108{OWN}08{OWN}"]
        lines = tester(
            f"read:quic_deser:{_long(OWN, '')}",
            f"write:{kind}:1:00:{own}",
            f"write:{kind}:3:00:{own}",
        )
        assert lines[2:] == [f"d3000000010008{OWN}", "43"]


def test_a_relay_of_short_packets_keeps_every_byte(tester):
    """A short packet has the length that the last long one had."""
    peer, other = _id(20), _id(20, 0x33)
    if tester.tree == "quic":
        found = list((TREES["quic"] / "quic_utils").glob("quic_*short*.ivy"))
        assert not found, "the QUIC models have such a relay now: test it here"
        return
    for side, packet in (("client", _long(peer, OWN)), ("server", _long(OWN, peer))):
        lines = tester(
            f"read:quic_deser_enc_{side}:{packet}",
            f"relay:quic_deser_short_enc_{side}:43{peer}0000",
            # An identifier that no long packet had.
            f"relay:quic_deser_short_enc_{side}:43{other}0000",
        )
        assert lines[2:] == [f"43{peer}", f"43{other}"], side


def test_the_short_packet_and_the_frame_keep_every_byte(tester):
    """A short packet has no length, and NEW_CONNECTION_ID names its own."""
    peer, other = _id(20), _id(20, 0x33)
    frame = f"43{OWN}00000000180100" + f"14{other}" + "5a" * 16
    lines = tester(
        f"read:quic_deser:{_long(OWN, peer)}",
        f"write:quic_ser:3:{_tail(peer)}:00",
        f"frame:quic_deser:{frame}",
        f"setframe:quic_ser:{_tail(other)}:20",
        f"setframe:quic_ser_zerortt:{_tail(other)}:20",
        f"write:quic_ser:3:{_tail(other)}:00",
    )
    assert lines[2] == f"43{peer}"
    assert lines[5:] == [_tail(other), other, other, f"43{other}"]


def test_the_frame_of_a_0rtt_packet_keeps_every_byte(tester):
    """The reader of these packets is a copy; it knows only long ones."""
    peer, other = _id(20), _id(20, 0x33)
    head = f"d00000000114{peer}08{OWN}" + "00" + "00"
    lines = tester(
        f"frame:quic_deser_zerortt:{head}180100" + f"14{other}" + "5a" * 16,
        f"setframe:quic_ser_zerortt:{_tail(other)}:20",
    )
    assert lines == [_tail(peer), _tail(OWN), _tail(other), other]


@pytest.mark.parametrize("field", ["dcid", "scid", "rcid", "pcid"])
def test_the_transport_parameters_keep_every_byte(tester, field):
    """The TLS reader and writer do for each field that holds an identifier."""
    peer = _id(20)
    lines = tester(f"field:{field}:{peer}", f"setfield:{field}:{_tail(peer)}:20")
    assert lines == [_tail(peer), peer]


@pytest.mark.parametrize("length", [n for n in LENGTHS if n >= 8])
def test_a_server_repeats_the_clients_first_identifier(tester, length):
    """The model gives only its number, and the client refuses any other bytes."""
    peer = _id(length)
    lines = tester(
        f"read:quic_deser:{_long(peer, OWN)}",
        f"export::{length}:8",
        f"first::{_tail(peer)}",
        # PANTHER names the tested side.
        TEST_TYPE="client",
    )
    assert lines[2:] == [f"00{length:02x}{peer}", _tail(peer)]


def test_a_field_that_holds_no_identifier_is_not_kept(tester):
    """Two reset tokens with one value and two lengths are no two identifiers."""
    token = _id(16)
    lines = tester(f"field:data_8:{token}", f"field:data_8:ff{token}")
    assert lines == [token, token]


def test_the_field_after_an_identifier_is_not_taken_for_one(tester):
    """A preferred address holds an identifier and then its reset token."""
    peer = _id(20)
    message = f"message:pcid:{peer}:pref_token:{peer[8:]}"
    assert tester(message) == [_tail(peer), _tail(peer), peer + peer[8:]]


def test_the_shims_and_the_packet_protection_keep_every_byte(tester):
    """An identifier that a native action reads is written like any other."""
    peer = _id(20)
    files = [path.relative_to(MODELS) for path in _conversions(tester.tree)]
    assert len(files) == {"quic": 5, "apt": 6}[tester.tree]
    for file in files:
        lines = tester(f"from:{file}:{peer}", f"setfield:dcid:{_tail(peer)}:20")
        assert lines == [_tail(peer), peer], file
        if "shim" in file.name:
            lines = tester(f"from:{file}:{peer}", f"to:{file}:{_tail(peer)}:20")
            assert lines == [_tail(peer), peer], file


@pytest.mark.parametrize(
    "lengths", [(8, 8, 8), (16, 16, 16), (20, 20, 20), (8, 20, 17)], ids=str
)
def test_the_retry_tag_covers_every_byte(tester, lengths):
    """The tag protects the identifiers as they are on the wire [rfc9001:5.8]."""
    names = [_id(size, start) for size, start in zip(lengths, (0xA1, 0x35, 0x57))]
    steps = [f"field:scid:{name}" for name in names]
    lines = tester(*steps, f"tag::{':'.join(names)}:c0ffee")
    first, dst, src = (f"{len(name) // 2:02x}{name}" for name in names)
    assert lines[3] == f"{first}f000000001{dst}{src}c0ffee"


def test_identifiers_of_up_to_16_bytes_are_written_from_their_number(tester):
    """All lengths from 0 to 16, leading zero bytes included, read before or not."""
    for length in range(17):
        for first in (0xA1, 0x00):
            peer = _id(length, first)
            number = _tail(peer)
            fresh = tester(f"setfield:scid:{number}:{length}")
            assert "".join(fresh) == peer
            kept = tester(f"field:scid:{peer}", f"setfield:scid:{number}:{length}")
            assert "".join(kept[1:]) == peer


def test_the_length_decides_with_the_number(tester):
    """A number that is kept with 20 bytes gives its own bytes at another length."""
    peer = _id(20)
    lines = tester(
        f"field:scid:{peer}",
        f"setfield:scid:{_tail(peer)}:16",
        f"setfield:scid:{_tail(peer)}:8",
        f"setfield:scid:{_tail(peer)}:18",
    )
    assert lines[1:] == [peer[8:], peer[24:], "0000" + peer[8:]]


CLASH = (
    "test_inconclusive(two connection identifiers end in the same 16 bytes, and the "
    "tester cannot tell them apart)"
)


@pytest.mark.parametrize("second", ["b2" * 4, "b2" * 2, ""])
def test_two_identifiers_with_one_tail_end_the_test_as_inconclusive(tester, second):
    """The model cannot tell them apart; the next step is not reached."""
    peer = _id(20)
    lines = tester(
        f"field:scid:{peer}", f"field:scid:{second}{peer[8:]}", "field:scid:0102"
    )
    assert lines == [_tail(peer), CLASH]


def test_the_same_identifier_twice_is_no_clash(tester):
    """Every packet repeats its identifiers."""
    peer = _id(20)
    lines = tester(f"field:scid:{peer}", f"read:quic_deser:{_long(OWN, peer)}")
    assert lines == [_tail(peer), _tail(OWN), _tail(peer)]


def test_each_run_starts_with_no_identifier_kept(tester):
    """An identifier of the next run can end like one of the run before."""
    peer, other = _id(20), "b2" * 4 + _id(20)[8:]
    lines = tester(f"field:scid:{peer}", "run", f"field:scid:{other}")
    assert lines == [_tail(peer), _tail(other)]


def test_each_run_starts_with_the_lengths_of_a_new_tester(tester):
    """The lengths that a run read from packets are not the next run's."""
    # The writers give 8 bytes to the numbers 0 and 1, whatever the lengths are.
    peer, own = _tail(_id(8)), _tail("0a")
    # Two writers that use the lengths, and one that uses what the shims export.
    writes = [
        f"write:quic_ser{kind}:1:{peer}:{own}" for kind in ("", "_zerortt", "_vn")
    ]
    lines = tester(
        f"read:quic_deser:{_long(_id(18), _id(20))}", "export::18:20", "run", *writes
    )
    assert lines[2:] == tester(*writes)


def test_each_run_starts_with_no_length_of_an_identifier(tester):
    """What arrived, the tester's own ones, and what it wrote last are forgotten."""
    peer, made_up, other = _tail(_id(5)), _tail("0a"), _tail("11")
    steps = [
        f"write:quic_ser:3:{peer}:{made_up}",
        f"write:quic_ser:3:{made_up}:{made_up}",
    ]
    before = [
        f"read:quic_deser:{_long(OWN, _id(5))}",
        f"setframe:quic_ser:{made_up}:4",
        f"read:quic_deser:{_long(OWN, '11'.rjust(10, '0'))}",
        f"write:quic_ser:3:{other}:{other}",
    ]
    sent = f"sent:43{'11'.rjust(10, '0')}{'00' * 24}:3"
    new = tester(*steps)
    assert tester(*before, sent, "run", sent, *steps)[-len(new) - 2 :] == [
        "5",
        "3",
        *new,
    ]


def test_each_run_of_a_server_starts_with_the_lengths_of_a_new_tester(tester):
    """A tester that plays the server takes the exported lengths for its parameters."""
    number = _tail(_id(8))
    steps = (f"first::{number}", f"setfield:pcid:{number}")
    lines = tester("export::18:20", "run", *steps, TEST_TYPE="client")
    assert lines == tester(*steps, TEST_TYPE="client")
    # The steps do show the lengths of a run.
    assert lines != tester("export::18:20", *steps, TEST_TYPE="client")


def test_both_trees_have_one_header():
    """The attack models' copy of the header is the QUIC models' one."""
    headers = [model / "quic_utils/quic_ser_deser.h" for model in TREES.values()]
    assert headers[0].read_text() == headers[1].read_text()


def test_no_place_reads_or_writes_an_identifier_by_itself():
    """The calls that lose the bytes are gone from every reader and writer."""
    old = re.compile(
        r"^\s*(getn\(res, ?\(?(dcil|scil)\)?\)|setn\(res, ?(8|\w*(scil|cid_\w+))\))",
        re.MULTILINE,
    )
    for model in TREES.values():
        for path in sorted((model / "quic_utils").glob("quic_*ser*.ivy")):
            assert not old.findall(path.read_text()), path


# The Ivy text that takes identifiers out of whole packets: each packet protection's
# `get_header_info`, and the lines with which an endpoint reads byte 5 of every packet
# it receives. For each tree, the files of the protections and of the endpoints. The
# actions that call `get_header_info` are in it too, up to their last call.
WHOLE_PACKETS = {
    "quic": [
        ("quic/quic_stack/quic_protection.ivy", ["quic/quic_entities_behavior/quic_endpoint.ivy"]),
    ],
    "apt": [
        (
            "apt/apt_protocols/quic/quic_stack/quic_protection.ivy",
            ["apt/apt_protocols/quic/quic_entities_behavior/quic_endpoint.ivy"],
        ),
        (
            "apt/apt_stack/protection.ivy",
            [
                "apt/apt_entities_behavior/quic/apt_quic_endpoint.ivy",
                "apt/apt_entities_behavior/system/apt_system_endpoint.ivy",
            ],
        ),
    ],
}  # fmt: skip

# STEPS in the environment has the steps, <kind>:<bytes in hexadecimal>, with commas
# between them. Each call of `step` takes one and reports the destination identifier.
PACKETS = """\
#lang ivy1.7

include collections
include order

<<< header
#include <iostream>
>>>

<<< impl
#include <cctype>
#include <cstdlib>
#include <map>
#include <fstream>
NATIVES
static const char *next_step = getenv("STEPS");
>>>

type byte
interpret byte -> bv[8]
instance stream_pos : unbounded_sequence
instance stream_data : array(stream_pos,byte)
type type_bits
interpret type_bits -> bv[7]
type cid
interpret cid -> longbv[1][100][20]
type cid_length
interpret cid_length -> bv[4]
type step_kind
interpret step_kind -> bv[8]

individual client_initial_dcil : stream_pos
individual client_initial_scil : stream_pos

after init {
    client_initial_dcil := 8;
    client_initial_scil := 8;
}

SHIM

object PROTECTION = {
PROTECTION_TEXT
}

ENDPOINTS

SHIM_CALLERS

action next_kind returns (kind:step_kind) = {
    <<<
        kind = strtoul(next_step, (char **)&next_step, 10);
        next_step++;
    >>>
}

action next_bytes returns (bytes:stream_data) = {
    <<<
        for (; isxdigit(*next_step); next_step += 2)
            bytes.push_back(strtoul(std::string(next_step, 2).c_str(), 0, 16));
        next_step += *next_step == ',';
    >>>
}

# Read a packet that the packet protection has seen: its head, and the identifier in a
# NEW_CONNECTION_ID frame where a short packet has one.

action read_packet(bytes:stream_data) = {
    <<<
        quic_deser d(std::vector<char>(bytes.begin(), bytes.end()));
        int128_t value;
        for (int i = 0; i < 4; i++) d.get(value);
        if (!(bytes[0] & 0x80) && bytes.size() > 30 && bytes[13] == 0x18) {
            d.close_list();
            d.get(value);
            if (d.open_list_elem() && d.open_tag(std::vector<std::string>()) == 16)
                for (int i = 0; i < 4; i++) d.get(value);
        }
    >>>
}

# Write the head of a packet of a type, 1 or 3, to an identifier. A packet number of 0
# and bytes of a payload come after it.

action write_packet(ptype:step_kind,to:stream_data) returns (bytes:stream_data) = {
    <<<
        quic_ser s;
        s.set((int128_t)ptype);
        s.set((int128_t)1);
        s.set(quic_cid_number(to));
        s.set((int128_t)1);
        bytes.insert(bytes.end(), s.res.begin(), s.res.end());
        for (unsigned i = 0; i < bytes.size(); i++) bytes[i] &= 0xff;
        bytes.resize(bytes.size() + 24, 0);
    >>>
}

import action done(c:cid)
import action found(length:stream_pos,number:stream_pos)

action wrote(bytes:stream_data) = {
    <<<
        __ivy_out << "wrote ";
        for (unsigned i = 0; i < bytes.size(); i++)
            __ivy_out << "0123456789abcdef"[bytes[i] >> 4]
                      << "0123456789abcdef"[bytes[i] & 15];
        __ivy_out << std::endl;
    >>>
}

action step = {
    var kind := next_kind;
    var bytes := next_bytes;
    if kind = 0 {
        call done(PROTECTION.bytes_to_cid(bytes));
    };
    if kind = 1 {
        var h := PROTECTION.get_header_info(bytes,false);
        call done(h.dcid);
    };
    if kind = 2 {
        var h := PROTECTION.get_header_info(bytes,true);
        call done(h.dcid);
    };
    if kind = 200 {
        var h := PROTECTION.get_header_info(bytes,false);
        call found(h.payload_length_pos,h.pkt_num_pos);
    };
    if kind = 201 {
        var h := PROTECTION.get_header_info(bytes,true);
        call found(h.payload_length_pos,h.pkt_num_pos);
    };
    if kind = 210 {
        var h := PROTECTION.get_header_info(bytes,true);
        call read_packet(bytes);
        call done(h.dcid);
    };
    if kind = 211 | kind = 213 {
        var sent := write_packet(kind - 210,bytes);
        var h := PROTECTION.get_header_info(sent,false);
        call wrote(sent);
        call found(h.payload_length_pos,h.pkt_num_pos);
    };
CALLS
}

export step
"""
# "places" takes one of the tester's own packets, like "sent", and reports where the
# payload's length and the packet number are. "arrived" does so for a received packet.
# "reads" takes a packet through the packet protection and the reader. "long" and
# "short" write one to an identifier and take it to the packet protection.
KINDS = {"frame": 0, "sent": 1, "received": 2, "places": 200, "arrived": 201}
KINDS.update({"reads": 210, "long": 211, "short": 213})
PLACE = re.compile(
    r"(var d?dcil : stream_pos := bfe\[0\]\[7\]\(ppkt\.value\(5\)\);"
    r".*?var (d?dcid) : cid := [^;]*;)",
    re.DOTALL,
)


def _actions(text: str, *names: str) -> str:
    """Return the whole text of actions of a model file."""
    found = []
    for name in names:
        start = text.index(f"action {name}(")
        head = text[start : text.index("{", start)]
        found.append(f"{head}{{{braced_body(text[start:], head)}}}")
    return "\n\n".join(found)


def _callers(text: str, prefix: str) -> dict:
    """Return the actions of a model file that call `get_header_info`.

    Args:
        text: The file's text.
        prefix: What the names of the actions in the test's model begin with.

    Returns:
        For each action, by its name in the test's model: its name in the file, the
        names of its parameters, and its Ivy text. The text ends after the action's last
        call, and returns the destination identifier that the first call found.
    """
    parts = re.split(
        r"^ *((?:import |export )?(?:action|implement|object|instance) .*)$",
        re.sub(r"#.*", "", text),
        flags=re.MULTILINE,
    )
    found = {}
    for head, body in zip(parts[1::2], parts[2::2]):
        calls = list(re.finditer(r"^.*get_header_info\(.*$", body, re.M))
        if not calls:
            continue
        kind, name, given = re.match(r"(\w+) (\w+)(?:\(([^)]*)\))?", head).groups()
        # The text that implements an action does not repeat its parameters.
        given = given if kind == "action" else "pkt:stream_data"
        found[f"{prefix}_{name}"] = (
            name,
            [parameter.split(":")[0] for parameter in given.split(",")],
            f"action {prefix}_{name}({given}) returns (val:cid) = {{"
            f"{body[:calls[-1].end()]}\n    val := h.dcid;\n}}",
        )
    return found


@pytest.fixture(scope="module")
def packets(tester, tmp_path_factory):
    """Build the tree's Ivy programs; return one function per packet protection.

    Each runs steps in its program. It also has the number of the endpoints' places,
    and for each action that calls `get_header_info` its name and its steps' numbers:
    one for an action that chooses the kind of read itself, two for one that is told.
    """
    # The native actions that use the header's functions.
    conversions = r"action (\w+)\([^)]*\) returns \([^)]*\) = \{\s*<<<[^>]*\bquic_\w+\("
    shim = (TREES[tester.tree] / "quic_shims/quic_shim.ivy").read_text()
    shim_callers = {}
    for n, path in enumerate(_shims(tester.tree)):
        shim_callers.update(_callers(path.read_text(), f"shim_{n}"))
    runners = []
    for protection, endpoints in WHOLE_PACKETS[tester.tree]:
        text = (MODELS / protection).read_text()
        header = re.search(r"type header_info\w* = struct \{.*?\n *\}", text, re.DOTALL)
        names = re.findall(conversions, text)
        names += ["get_var_int_len", "get_var_int", "get_header_info"]
        places = []
        for endpoint in endpoints:
            places += PLACE.findall((MODELS / endpoint).read_text())
        actions = [
            f"action place_{n}(ppkt:stream_data) returns (val:cid) = {{\n"
            f"{lines}\n    val := {name};\n}}"
            for n, (lines, name) in enumerate(places)
        ]
        calls = [
            f"    if kind = {3 + n} {{ call done(place_{n}(bytes)); }};"
            for n in range(len(places))
        ]
        own_callers = _callers(text, "own")
        kind, callers = 3 + len(places), []
        for owner, group in (("PROTECTION.", own_callers), ("", shim_callers)):
            for model_name, (name, parameters, _) in group.items():
                told = (
                    ["bytes,false", "bytes,true"] if len(parameters) > 1 else ["bytes"]
                )
                callers.append((name, list(range(kind, kind + len(told)))))
                for given in told:
                    call = f"call done({owner}{model_name}({given}));"
                    calls.append(f"    if kind = {kind} {{ {call} }};")
                    kind += 1
        inside = [_actions(text, *names)] + [one[2] for one in own_callers.values()]
        source = PACKETS.replace(
            "PROTECTION_TEXT", "\n\n".join([header.group(0), *inside])
        )
        source = source.replace(
            "SHIM_CALLERS", "\n\n".join(one[2] for one in shim_callers.values())
        )
        source = source.replace("NATIVES", _natives(tester.tree))
        source = source.replace("SHIM", _actions(shim, "cid_to_bytes", "bytes_to_cid"))
        source = source.replace("ENDPOINTS", "\n\n".join(actions))
        source = source.replace("CALLS", "\n".join(calls))
        source = source.replace(
            "PROTECTION", "prot" if tester.tree == "quic" else "net_prot"
        )
        built = build_ivy_tester(source, tmp_path_factory.mktemp("packets"), "packets")

        def run(*steps: tuple, built=built) -> list:
            said = ",".join(f"{KINDS.get(kind, kind)}:{data}" for kind, data in steps)
            done = built(f"iters={len(steps)}", "runs=1", "seed=1", STEPS=said)
            assert done.returncode == 0, done.stderr[-2000:]
            lines = [line for line in done.stdout.splitlines() if line[:1] != ">"]
            return [
                f"{int(line[7:-1]) % 2**128:032x}" if line[:7] == "< done(" else line
                for line in lines
            ]

        run.places = range(3, 3 + len(places))
        run.callers = callers
        runners.append(run)
    return runners


def _written(lines: list) -> list:
    """Return the packets in what a program said: head, and where its number is.

    The head is what stands before the packet number, as hexadecimal digits.
    """
    found = []
    for wrote, place in zip(lines, lines[1:]):
        if wrote.startswith("wrote "):
            data = wrote[6:]
            end = int(re.search(r",(\d+)\)", place).group(1))
            found.append((data[: 2 * end], data[2 * end :]))
    return found


def _frame(identifier: str) -> str:
    """Return a short packet to the tester with one NEW_CONNECTION_ID frame."""
    return f"43{OWN}00000000180100" + _named(identifier) + "5a" * 16


def _shims(tree: str) -> list:
    """Return the tree's shims that find a packet's number, the unfinished ones too."""
    files = sorted((TREES[tree] / "quic_shims").rglob("quic_shim*.ivy"))
    return [path for path in files if "action reference_pkt_num(" in path.read_text()]


@pytest.mark.parametrize("sizes", LONG_UNEQUAL, ids=str)
def test_the_tester_finds_the_end_of_the_identifier_that_it_wrote(
    tester, packets, sizes
):
    """A short packet does not say how long its identifier is.

    "Packets with short headers (Section 17.3) only include the Destination Connection
    ID and omit the explicit length. The length of the Destination Connection ID field
    is expected to be known to endpoints." [rfc9000:5.1] The tester reads its packet
    again to protect it, and looks for the packet number after the identifier.
    """
    first, second = _id(sizes[0]), _id(sizes[1], 0x33)
    received = _long(OWN, first)
    lines = tester(
        f"read:quic_deser:{received}",
        f"frame:quic_deser:{_frame(second)}",
        *(
            f"write:quic_ser:{kind}:{_tail(peer)}:{_tail(OWN)}"
            for peer in (second, first)
            for kind in (3, 1)
        ),
    )
    written = [line + "00" * 24 for line in lines[5:]]
    assert len(written) == 4
    for run in packets:
        for known in (["received", received], ["frame", second]), (
            ["frame", second],
            ["received", received],
        ):
            said = run(
                *known,
                *((kind, packet) for packet in written for kind in ("sent", "places")),
            )
            expected = []
            for peer in (second, first):
                size = len(peer) // 2
                expected += [_tail(peer), f"< found({1 + size},{1 + size})"]
                # Version, two lengths, own identifier, then 1 byte of payload length.
                end = 1 + 4 + 1 + size + 1 + 8
                expected += [_tail(peer), f"< found({end},{end + 1})"]
            assert said[2:] == expected + ["test_completed"]


def _heads(run, peers: list, *known: tuple) -> None:
    """Check short and long packets to each identifier, all in one tester."""
    # A client writes first, to an identifier that it made up.
    first = ("long", "0a".rjust(16, "0"))
    said = run(
        first, *known, *((kind, to) for to in peers for kind in ("short", "long"))
    )
    assert said[-1] == "test_completed"
    written = _written(said)[1:]
    assert len(written) == 2 * len(peers)
    for peer, short, long in zip(peers, written[::2], written[1::2]):
        assert short == (f"43{peer}", "00" * 24), peer
        # The first of the 24 bytes is the payload's length, of 1 byte.
        assert long == (f"d300000001{_named(peer)}{_named(OWN)}00", "00" * 23), peer


@pytest.mark.parametrize("sizes", UNEQUAL, ids=str)
def test_the_tester_protects_each_packet_after_its_identifier(packets, sizes):
    """Writer and packet protection, with two identifiers in use at once."""
    first, second = _id(sizes[0]), _id(sizes[1], 0x33)
    for run in packets:
        known = [("reads", _long(OWN, first)), ("reads", _frame(second))]
        _heads(run, [second, first, second], *known)
        _heads(run, [first, second], *known, ("reads", _long(OWN, second)))


@pytest.mark.parametrize("zeros", [1, 2, 3, 4])
@pytest.mark.parametrize("length", [1, 8, 14, 15, 16])
def test_an_identifier_and_the_same_one_with_zero_bytes_behind_it(
    packets, length, zeros
):
    """The packet number after the shorter one begins with zero bytes too."""
    short = _id(length)
    long = short + "00" * zeros
    for run in packets:
        for one, two in ((short, long), (long, short)):
            _heads(
                run,
                [short, long, short],
                ("reads", _long(OWN, one)),
                ("reads", _frame(two)),
            )


@pytest.mark.parametrize(
    "peer", ["00" * 16, "00" * 15 + "01", "00" * 19 + "01", "a7" + "00" * 16, "01"]
)
def test_a_packet_to_the_number_0_or_1(packets, peer):
    """The other side's identifier, and the tester's own one of the same number.

    Each packet that arrives has the tester's own one, the number 1 in 8 bytes.
    """
    other = _id(20)
    again = ("reads", f"43{OWN}" + "00" * 24)
    for run in packets:
        _heads(run, [peer], ("reads", _long(OWN, peer)), again)
        known = [("reads", _long(OWN, other)), ("reads", _frame(peer))]
        _heads(run, [peer, other], *known, again)


@pytest.mark.parametrize("length", [4, 8, 15])
def test_the_end_of_an_identifier_that_is_not_kept(tester, packets, length):
    """A program that only reads takes the length of the last long packet."""
    peer = _id(length)
    received = _long(OWN, peer)
    short = tester(f"read:quic_deser:{received}", f"write:quic_ser:3:{_tail(peer)}:00")[
        2
    ]
    assert short == f"43{peer}"
    for run in packets:
        said = run(("received", received), ("places", short + "00" * 24))
        assert said[1] == f"< found({1 + length},{1 + length})"


def test_an_empty_identifier_leaves_no_byte_for_the_reader(tester, packets):
    """The number of the packet comes right after the first byte."""
    received = _long(OWN, "")
    short = tester(f"read:quic_deser:{received}", "write:quic_ser:3:00:00")[2]
    for run in packets:
        said = run(("received", received), ("places", short + "00" * 24))
        assert said[1:] == ["< found(1,1)", "test_completed"]


def test_an_identifier_that_begins_like_another_one(packets):
    """In a packet that the tester did not write last, the longest one counts."""
    short = _id(17)
    long = short + "e7"
    for run in packets:
        said = run(
            ("frame", short),
            ("frame", long),
            ("places", f"43{short}" + "00" * 24),
            ("places", f"43{long}" + "00" * 24),
            # Only 16 bytes of both: the length at the start of a run.
            ("places", f"43{short[:32]}" + "00" * 24),
        )
        assert said[2:5] == ["< found(18,18)", "< found(19,19)", "< found(9,9)"]


@pytest.mark.parametrize("last", [1, 4, 8, 20])
def test_a_packet_that_was_not_written_last_has_its_own_length(tester, last):
    """The endpoints of the attack models ask for packets that they received, too."""
    peer = _id(last)
    # The same bytes up to the last one, and other ones from the first byte on.
    near, far = peer[:-2] + "00", _id(12, 0x33)
    lines = tester(
        f"read:quic_deser:{_long(OWN, peer)}",
        f"write:quic_ser:3:{_tail(peer)}:00",
        *(f"sent:43{to}{'00' * 24}:6" for to in (peer, near, far)),
        f"sent:43{peer[:-2]}:6",
    )
    assert lines[-4:] == [str(last), "6", "6", "6"]


@pytest.mark.parametrize("length", [0, 4, 8, 18, 20])
def test_a_short_packet_that_arrives_has_the_testers_own_identifier(packets, length):
    """It has 8 bytes, whatever the length of the other side's identifiers is."""
    peer = _id(length)
    # The second one happens to begin like the other side's identifier.
    for run in packets:
        for own in (OWN, peer):
            packet = f"43{own}" + "00" * 24
            said = run(("received", _long(OWN, peer)), ("arrived", packet))
            assert said[1:] == ["< found(9,9)", "test_completed"], own


def test_the_reader_stops_at_the_end_of_the_packet(tmp_path):
    """A packet that ends inside a kept identifier does not name it.

    The packet is a sequence that reports a read after its last byte.
    """
    header = TREES["quic"] / "quic_utils/quic_ser_deser.h"
    source = [PRELUDE, _base_classes(), f'#include "{header}"', SHORT_PACKETS]
    lines = compile_and_run("\n".join(source), tmp_path, flags=("-std=c++11", "-w"))
    # An empty packet, the first byte, up to 17 of the 18 bytes, all of them, and more.
    assert lines.split() == ["8"] * 19 + ["18"] * 2


@pytest.mark.parametrize("first, second", [(20, 18), (20, 16), (16, 20), (18, 17)])
def test_the_testers_own_packets_are_not_compared(packets, first, second):
    """Bytes in them that only end like an identifier of the other side are no clash."""
    peer, other = _id(first), _id(second, 0x33)
    received = _long(OWN, peer)
    like = other.rjust(40, "0")[-2 * first :]
    for run in packets:
        said = run(
            ("received", received),
            ("frame", other),
            ("sent", f"43{like}" + "00" * 24),
            ("sent", _long(like, OWN)),
        )
        assert said == [_tail(OWN), *[_tail(other)] * 3, "test_completed"]


def test_the_identifiers_of_a_received_packet_are_kept(packets):
    """Both of them, so a second one with the same tail ends the test."""
    peer = _id(20)
    twin = "b2" * 4 + peer[8:]
    for run in packets:
        for packet in (_long(peer, OWN), _long(OWN, peer)):
            said = run(("received", packet), ("frame", twin))
            assert said == [_tail(packet[12 : 12 + 2 * int(packet[10:12], 16)]), CLASH]


@pytest.mark.parametrize("size", [23, 24, 25, 26])
def test_the_bytes_of_a_short_packet_are_no_identifier(packets, size):
    """Byte 5 of a short packet is no length.

    The endpoints take it for one. In a stateless reset of these sizes the 17 to 20
    bytes after it end in the token, and two resets with one token are no clash.
    """
    token = _id(16, 0x59)
    resets = [
        "43" + f"{fill:02x}" * 4 + "ff" + f"{fill:02x}" * (size - 22) + token
        for fill in (0x11, 0x22)
    ]
    for run in packets:
        assert run.places
        for place in run.places:
            said = run(*((place, reset) for reset in resets))
            assert said == [token, token, "test_completed"], place


# The actions that read a packet's header, and whether the packet is a received one.
# `reference_pkt_num` serves both sides and is told which.
READS = {
    "encrypt": False,
    "encrypt_rtt": False,
    "encrypt_quic": False,
    "encrypt_quic_no_checksum": False,
    "encrypt_zrtt_quic": False,
    "decrypt": True,
    "decrypt_quic": True,
    "is_random_padding_packet": True,
}


def test_each_caller_keeps_the_identifiers_of_received_packets_only(tester, packets):
    """The packet protection and the shims choose the kind of read, or pass it on.

    The packet has no token and names no payload length, so the action that protects
    two packets in one datagram reads the same bytes for both.
    """
    peer = _id(20)
    twin = "b2" * 4 + peer[8:]
    for run in packets:
        names = [name for name, _ in run.callers]
        assert names.count("reference_pkt_num") == len(_shims(tester.tree)) == 4
        assert {name[:7] for name in names} >= {"encrypt", "decrypt"}
        for name, steps in run.callers:
            told = [False, True] if name == "reference_pkt_num" else [READS[name]]
            assert len(steps) == len(told), name
            for step, received in zip(steps, told):
                for packet in (_long(peer, OWN), _long(OWN, peer)):
                    said = run((step, packet), ("frame", twin))
                    end = [CLASH] if received else [_tail(peer), "test_completed"]
                    assert said[1:] == end, (name, received)


def test_every_shim_and_endpoint_says_which_side_sent_the_packet():
    """An endpoint reads `ppkt` from the wire, and a shim writes `spkt` to it."""
    call = re.compile(r"^[^#\n]*:= reference_pkt_num\((\w+),(\w+)\)", re.MULTILINE)
    received = {"ppkt": "true", "last_zrtt_pkt": "true", "spkt": "false"}
    found = set()
    for path in sorted(MODELS.rglob("*.ivy")):
        for packet, told in call.findall(path.read_text(errors="replace")):
            assert told == received[packet], path
            found.add(packet)
    assert found == set(received)
