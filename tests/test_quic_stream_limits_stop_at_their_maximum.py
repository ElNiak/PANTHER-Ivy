"""A stream limit above 4,294,967,295 counts as that number, not as its last 32 bits.

A peer may allow up to 2^60 streams [rfc9000:4.6]. The models hold a stream limit as a
``stream_id``, which has 32 bits in a tester's C++, so 2^32 and 2^60 became 0: no stream
allowed, and a limit lowered to nothing. The readers of the two transport parameters
and of the MAX_STREAMS frames now stop the number at the largest one that fits.

The tests build one program per model tree, the QUIC models and the attack models'
copy, with the C++ of the tree's own readers and with the lines that put a number into
a ``stream_id``. They look at the number that arrives there. A tester that plays the
client reads a server's limits with the same code as one that plays the server reads a
client's. What a tester does with the number is tested in
``test_quic_early_data_test_ends_by_itself.py``.
"""

import re
import subprocess

import pytest

from . import test_quic_connection_ids_keep_every_byte as readers
from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

MAXIMUM = 2**32 - 1
LARGEST = 2**62 - 1  # of all numbers that QUIC can write

# Each limit that a peer can state, and the number that the model shall hold.
LIMITS = [(n, n) for n in (0, 1, 200, 65535, 65536, 2**31, MAXIMUM - 1, MAXIMUM)]
LIMITS += [(n, MAXIMUM) for n in (2**32, 2**32 + 100, 2**33 - 1, 2**60, LARGEST)]

MAIN = r"""
std::vector<char> unhex(const std::string &text) {
    std::vector<char> bytes;
    for (size_t i = 0; i + 1 < text.size(); i += 2)
        bytes.push_back(strtoul(text.substr(i, 2).c_str(), 0, 16));
    return bytes;
}
void to_stream_id(ivy_deser_128 &inp, unsigned &res) {
TO_STREAM_ID
}
void to_stream_pos(ivy_deser_128 &inp, unsigned long long &res) {
TO_STREAM_POS
}
// The fields of transport parameters, one after the other: <name> <name> ...
void read_parameters(const std::string &bytes, char **names, int count) {
    tls_deser d(unhex(bytes));
    for (int i = 0; i < count; i++) {
        d.open_field(names[i]);
        if (std::string(names[i]) == "stream_id_16") {
            unsigned limit;
            to_stream_id(d, limit);
            std::cout << limit << "\n";
        } else {
            unsigned long long limit;
            to_stream_pos(d, limit);
            std::cout << limit << "\n";
        }
        d.close_field();
    }
}
// The first number of each frame of a packet: its place among the frames' names, and
// the number as a stream_id.
template <class D> void read_frames(const std::string &packet, int count) {
    D d(unhex(packet));
    int128_t value;
    for (int i = 0; i < 4; i++) d.get(value);
    d.close_list();
    d.get(value);
    for (int i = 0; i < count; i++) {
        if (!d.open_list_elem()) exit(3);
        std::cout << d.open_tag(std::vector<std::string>()) << " ";
        unsigned limit;
        to_stream_id(d, limit);
        std::cout << limit << "\n";
        d.close_tag();
        d.close_list_elem();
    }
}
// One number of each frame of a packet, as the reader gives it, before the model's type
// can cut it: the frame's place among the names, and its number at the place given.
template <class D> void read_whole(const std::string &packet, char **places,
                                    int count) {
    D d(unhex(packet));
    int128_t value;
    for (int i = 0; i < 4; i++) d.get(value);
    d.close_list();
    d.get(value);
    for (int i = 0; i < count; i++) {
        if (!d.open_list_elem()) exit(3);
        std::cout << d.open_tag(std::vector<std::string>()) << " ";
        for (int n = atoi(places[i]); n > 0; n--) d.get(value);
        std::cout << (unsigned long long)value << "\n";
        d.close_tag();
        d.close_list_elem();
    }
}
int main(int argc, char **argv) {
INIT
    if (argc < 2) return 0;  // it was only built
    const std::string step = argv[1], bytes = argv[2];
    if (step == "parameters") read_parameters(bytes, argv + 3, argc - 3);
    else if (step == "quic_deser") read_frames<quic_deser>(bytes, atoi(argv[3]));
    else if (step == "quic_deser_zerortt")
        read_frames<quic_deser_zerortt>(bytes, atoi(argv[3]));
    else if (step == "whole quic_deser")
        read_whole<quic_deser>(bytes, argv + 3, argc - 3);
    else if (step == "whole quic_deser_zerortt")
        read_whole<quic_deser_zerortt>(bytes, argv + 3, argc - 3);
    else return 2;
}
"""


def _program(tree, main):
    """Return the C++ source of one model tree's program, with this ``main``."""
    model = readers.TREES[tree]
    header = f'"{model}/quic_utils/quic_ser_deser.h"'
    source = [readers.PRELUDE, readers._base_classes()]
    # quic_deser holds the lengths that the others use.
    for name in (
        "quic_utils/quic_deser",
        "quic_utils/quic_deser_zerortt",
        "tls_stack/tls_deser_ser",
    ):
        block = readers._native((model / f"{name}.ivy").read_text(), "<<< impl\n")
        block = block.replace("QUOTEME(QUIC_SER_DESER_HEADER_PATH)", header)
        source.append(block.replace("`", ""))
    engine = (readers.ROOT / "ivy/ivy_to_cpp.py").read_text()
    tls = (model / "tls_stack/tls_deser_ser.ivy").read_text()
    main = main.replace("INIT", readers._native(tls, "<<< init\n"))
    for part, kind in (("ID", "unsigned"), ("POS", "unsigned long long")):
        anchor = f"void __deser<{kind}>(ivy_deser_128 &inp, {kind} &res)"
        main = main.replace(f"TO_STREAM_{part}", braced_body(engine, anchor))
    return "\n".join([*source, main])


def build_reader(tree, workdir, main=MAIN):
    """Build one tree's program; return a function that gives what one step reads."""
    compile_and_run(_program(tree, main), workdir, flags=("-std=c++11", "-w"))

    def run(*step):
        done = subprocess.run(
            [str(workdir / "harness"), *map(str, step)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, (step, done.stdout, done.stderr[-2000:])
        return [[int(n) for n in line.split()] for line in done.stdout.splitlines()]

    return run


@pytest.fixture(scope="module", params=sorted(readers.TREES))
def read(request, tmp_path_factory):
    """Return that function for each model tree."""
    return build_reader(request.param, tmp_path_factory.mktemp("stream_limits"))


def varint(number, size=8):
    """Return a number as QUIC writes it in 1, 2, 4 or 8 bytes [rfc9000:16]."""
    prefix = {1: 0, 2: 1, 4: 2, 8: 3}[size] << (8 * size - 2)
    return (prefix | number).to_bytes(size, "big").hex()


def _packet(reader, frames):
    """Return a packet with these frames, after what its reader wants before them."""
    own = "0000000000000001"
    heads = {
        "quic_deser": f"43{own}00000000",
        "quic_deser_zerortt": f"d00000000108{own}08{own}" + "00" + "00",
    }
    return heads[reader] + frames + "00" * 24


@pytest.mark.parametrize(("stated", "kept"), LIMITS)
def test_a_transport_parameters_stream_limit_stops_at_the_maximum(read, stated, kept):
    """Both limits have this field; the program reads one after the other."""
    both = varint(stated) + varint(100)
    assert read("parameters", both, "stream_id_16", "stream_id_16") == [[kept], [100]]
    both = varint(100) + varint(stated)
    assert read("parameters", both, "stream_id_16", "stream_id_16") == [[100], [kept]]


def test_both_stream_limits_have_the_field_that_the_reader_knows():
    """And no other parameter has it, in both model trees."""
    for model in readers.TREES.values():
        text = (model / "quic_stack/quic_transport_parameters.ivy").read_text()
        text = re.sub(r"#.*", "", text)
        parameters = re.findall(
            r"^object (\w+) = \{\s*variant this of transport_parameter = struct \{"
            r"\s*stream_id_16 : stream_id\s*\}",
            text,
            re.M,
        )
        assert sorted(parameters) == [
            "initial_max_stream_id_bidi",
            "initial_max_stream_id_uni",
        ]
        assert text.count("stream_id_16") == 2


def test_the_other_transport_parameters_keep_their_whole_number(read):
    """A limit on data is held in 64 bits, before and after a stream limit."""
    names = ["stream_pos_32", "stream_id_16", "stream_pos_32"]
    values = [2**60, 2**60 + 1, LARGEST]
    assert read("parameters", "".join(map(varint, values)), *names) == [
        [2**60],
        [MAXIMUM],
        [LARGEST],
    ]


@pytest.mark.parametrize("reader", ["quic_deser", "quic_deser_zerortt"])
@pytest.mark.parametrize(("stated", "kept"), LIMITS)
def test_a_max_streams_frame_stops_at_the_maximum(read, reader, stated, kept):
    """The frame of each kind of streams: 0x12 bidirectional, 0x13 unidirectional."""
    frames = "12" + varint(stated) + "13" + varint(stated)
    assert read(reader, _packet(reader, frames), 2) == [[10, kept], [11, kept]]


@pytest.mark.parametrize("size", [1, 2, 4])
def test_a_small_limit_is_read_from_its_short_forms(read, size):
    """The size of the number on the wire changes nothing."""
    number = varint(63, size)
    assert read("parameters", number, "stream_id_16") == [[63]]
    assert read("quic_deser", _packet("quic_deser", "12" + number), 1) == [[10, 63]]


@pytest.mark.parametrize("reader", ["quic_deser", "quic_deser_zerortt"])
def test_a_streams_number_is_no_limit(read, reader):
    """A RESET_STREAM frame has its stream's number where MAX_STREAMS has the limit.

    A number above 32 bits is still cut there, so that it is not taken for the stream
    with the largest number.
    """
    for stream, held in ((4, 4), (2**32 + 4, 4)):
        packet = _packet(reader, "04" + varint(stream) + varint(0) + varint(0))
        assert read(reader, packet, 1) == [[3, held]]


@pytest.mark.parametrize("reader", ["quic_deser", "quic_deser_zerortt"])
def test_the_other_frames_numbers_do_not_stop(read, reader):
    """Beside two MAX_STREAMS frames, a limit on data and a stream's number stay whole.

    A STREAM frame gives three flags before its stream's number.
    """
    max_streams = varint(2**60)
    max_data, stream = varint(2**60), varint(2**32 + 4)
    frames = f"12{max_streams}10{max_data}13{max_streams}08{stream}"
    assert read(f"whole {reader}", _packet(reader, frames), 1, 1, 1, 4) == [
        [10, MAXIMUM],
        [8, 2**60],
        [11, MAXIMUM],
        [7, 2**32 + 4],
    ]
