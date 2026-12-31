"""The QUIC testers write a NEW_TOKEN frame, and its token is as long as it says.

"NEW_TOKEN Frame { Type (i) = 0x07, Token Length (i), Token (..), }" [rfc9000:19.7]

One program per model tree, the QUIC models and the attack models' copy, holds the
tree's own reader and writer of packets. It writes a packet with such a frame and a
PING behind it, the way a tester does, and reads it back. The tests that send the
frame are read as text: a tester chooses the token and its length on their own, unless
the test ties them.
"""

import re
import subprocess
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "protocol-testing"
TREES = {"quic": MODELS / "quic", "apt": MODELS / "apt/apt_protocols/quic"}
SENDERS = [
    "client_tests/quic_client_test_0rtt_add_val",
    "client_tests/quic_client_test_0rtt_max_add_val",
    "client_tests/quic_client_test_new_token_address_validation",
    "client_tests/quic_client_test_new_token_error",
    "server_tests/quic_server_test_new_token_error",
]

PRELUDE = r"""
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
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

# Each argument is the length of a token, whose bytes are 1, 2, 3 and so on.
MAIN = r"""
void hex(const std::vector<char> &bytes, size_t from) {
    for (size_t i = from; i < bytes.size(); i++) printf("%02x", bytes[i] & 0xff);
    printf(" ");
}
int main(int argc, char **argv) {
    for (int n = 1; n < argc; n++) try {
        int length = atoi(argv[n]);
        quic_ser s;
        for (int head : {3, 1, 0, 0}) s.set((int128_t)head);
        s.open_list(0);
        s.close_list();
        s.set((int128_t)0);
        size_t before = s.res.size();
        s.open_tag(6, "");
        s.set((int128_t)length);
        s.open_list(length);
        for (int i = 1; i <= length; i++) {
            s.open_list_elem();
            s.set((int128_t)i);
            s.close_list_elem();
        }
        s.close_list();
        s.close_tag();
        s.open_tag(0, "");
        s.close_tag();
        hex(s.res, before);
        s.close_list();

        quic_deser d(s.res);
        int128_t value;
        for (int i = 0; i < 4; i++) d.get(value);
        d.close_list();
        d.get(value);
        std::vector<std::string> tags;
        if (!d.open_list_elem()) return 3;
        printf("tag %d ", d.open_tag(tags));
        d.get(value);
        printf("length %d ", (int)value);
        std::vector<char> token;
        d.open_list();
        while (d.open_list_elem()) {
            d.get(value);
            token.push_back((char)value);
        }
        d.close_list();
        d.close_tag();
        hex(token, 0);
        if (!d.open_list_elem()) return 4;
        printf("tag %d\n", d.open_tag(tags));
    } catch (deser_err) {
        printf("deser_err\n");
    }
    return 0;
}
"""


def _program(model: Path) -> str:
    """Return the C++ source of one model tree's program."""
    engine = (ROOT / "ivy/ivy_to_cpp.py").read_text()
    start = engine.index("struct ivy_ser_128 {")
    classes = engine[start : engine.index("struct ivy_socket_deser_128", start)]
    source = [PRELUDE, classes.replace("\\\\", "\\")]
    header = f'"{model}/quic_utils/quic_ser_deser.h"'
    for name in ("quic_deser", "quic_ser"):
        text = (model / f"quic_utils/{name}.ivy").read_text()
        [block] = re.findall(r"^<<< impl\n(.*?)>>>", text, re.S | re.M)
        block = block.replace("QUOTEME(QUIC_SER_DESER_HEADER_PATH)", header)
        source.append(block.replace("`", ""))
    return "\n".join([*source, MAIN])


@pytest.mark.parametrize("tree", TREES)
def test_a_written_frame_holds_its_length_and_its_token(tree, tmp_path):
    """And the reader finds the same token, and the frame behind it."""
    compile_and_run(_program(TREES[tree]), tmp_path, flags=("-std=c++11", "-w"))
    lengths = {0: "00", 1: "01", 2: "02", 63: "3f", 64: "4040", 100: "4064"}
    ran = subprocess.run(
        [str(tmp_path / "harness"), *map(str, lengths)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stderr
    expected = []
    for length, written in lengths.items():
        token = bytes(range(1, length + 1)).hex()
        expected.append(f"07{written}{token}01 tag 6 length {length} {token} tag 0")
    assert ran.stdout.splitlines() == expected


@pytest.mark.parametrize("tree", TREES)
def test_every_test_that_sends_the_frame_ties_the_token_to_its_length(tree):
    """With a token of another length the peer reads frames that no test means."""
    folder = TREES[tree] / "quic_tests"
    exports = re.compile(r"^export frame\.new_token\.handle$", re.M)
    texts = {
        str(path.relative_to(folder).with_suffix("")): path.read_text()
        for path in folder.rglob("*.ivy")
    }
    sending = {name: text for name, text in texts.items() if exports.search(text)}
    assert sorted(sending) == SENDERS
    for name, text in sending.items():
        rule = braced_body(text, "before frame.new_token.handle(")
        rule = braced_body(rule, "if _generating")
        [length] = re.findall(r"^\s*require f\.length = (\d+);", rule, re.M)
        drawn = rf"^\s*f\.data := random_stream_data\(0x10,0xfffff,{length}\);"
        tied = r"^\s*require f\.data\.end = f\.length;"
        assert len(re.findall(f"{drawn}|{tied}", rule, re.M)) == 1, name
        # "The token MUST NOT be empty." [rfc9000:19.7]
        named = "expected_error" in text and "client_tests" in name
        assert (length == "0") == named, name
