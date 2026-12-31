"""The QUIC models' random functions draw from the sequence that ``seed=`` starts.

An Ivy tester calls ``srand`` once with its ``seed=`` option, before it builds
the model. The functions of ``random_value.ivy``, and of the attack model's copy,
must go on in that sequence: one that called ``srand`` itself would start the
sequence again, and the option would then decide nothing.

Two legs read the model files as they are in this checkout:

- Each function's C++ is cut out of the model and built, once for each of the two
  models, into a small program that calls ``srand`` as the tester does. ``time``
  is replaced there by a clock that the test sets, so that no result depends on
  when the test runs.
- ``random_value.ivy`` is compiled into a small tester with this checkout's
  ``ivy_to_cpp``, and the tester is started with ``seed=`` options.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
MODELS = PANTHER_IVY_ROOT / "protocol-testing"
QUIC = MODELS / "quic/quic_utils/random_value.ivy"
ATTACK = MODELS / "apt/apt_protocols/quic/quic_utils/quic_random_value.ivy"

FUNCTION = re.compile(r"implement (\w+)\(([^)]*)\) \{")
FUNCTIONS = [
    "random_stream_pos",
    "greater_stream_pos",
    "lower_stream_pos",
    "random_stream_id",
    "greater_stream_id",
    "lower_stream_id",
    "random_stream_data",
    "random_microsecs",
    "greater_microsecs",
    "greater_microseconds",
    "lower_microsecs",
]
# The seed and the clock of each case
FIRST, LATER, OTHER = (7, 1000), (7, 2000), (8, 1000)
MINIMUM, MAXIMUM = 20000, 30000
ARGUMENTS = {"min": str(MINIMUM), "max": str(MAXIMUM), "len": "8"}
# The smallest and the largest value that each function may draw from them. A
# draw without the minimum, 0 to 10000, lies outside every "between" range.
BETWEEN = (MINIMUM, MAXIMUM)
GREATER = (MINIMUM + 1, MINIMUM + 32767)
LOWER = (0, MAXIMUM - 2)
RANGES = {
    "random_stream_pos": BETWEEN,
    "greater_stream_pos": GREATER,
    "lower_stream_pos": LOWER,
    "random_stream_id": BETWEEN,
    "greater_stream_id": GREATER,
    "lower_stream_id": LOWER,
    "random_stream_data": (0, 255),
    "random_microsecs": (MINIMUM * 1000, MINIMUM * 1000 + MAXIMUM - MINIMUM),
    "greater_microsecs": GREATER,
    "greater_microseconds": GREATER,
    "lower_microsecs": LOWER,
}

PROGRAM = """\
#include <cstdlib>
#include <ctime>
#include <iostream>
#include <vector>

struct Bytes : std::vector<int> {{}};
std::ostream &operator<<(std::ostream &out, const Bytes &bytes) {{
    for (int byte : bytes) out << byte << ",";
    return out;
}}

static long the_clock = 0;
#define time(unused) the_clock

{functions}

int main(int argc, char **argv) {{
    for (int i = 1; i + 1 < argc; i += 2) {{
        the_clock = atoi(argv[i + 1]);
        std::cout << "case " << argv[i] << " " << argv[i + 1] << "\\n";
{calls}
    }}
}}
"""

RUNNER = """
import sys
sys.path.insert(0, {root!r})
import ivy.ivy_to_cpp as m
sys.argv = ["ivy_to_cpp", "target=test", "build=true", "seeded.ivy"]
m.main()
"""

# The sorts that random_value.ivy takes from the QUIC model.
TYPES = """\
#lang ivy1.7

include collections

type stream_pos
interpret stream_pos -> bv[16]
type stream_id
interpret stream_id -> bv[16]
type milliseconds
interpret milliseconds -> bv[16]
type microseconds
interpret microseconds -> bv[16]
type byte
interpret byte -> bv[8]
instance idx : unbounded_sequence
instance stream_data : array(idx,byte)
"""

# One draw while the tester starts, as the QUIC model draws its limits, and one
# in each step.
TESTER = """\
#lang ivy1.7

include random_value

individual drawn : stream_pos

after init {
    drawn := random_stream_pos(0,30000)
}

action step = {
    drawn := random_stream_pos(0,30000)
}

export step
"""


@pytest.fixture(scope="module", params=[QUIC, ATTACK], ids=["quic", "attack"])
def draws(request, tmp_path_factory):
    """Return the six draws of each function of one model, by case and name."""
    text = request.param.read_text()
    signatures = FUNCTION.findall(text)
    assert [name for name, _ in signatures] == FUNCTIONS
    functions, calls = [], []
    for name, parameters in signatures:
        names = [parameter.split(":")[0] for parameter in parameters.split(",")]
        body = braced_body(text, f"implement {name}(")
        code = body.replace("<<<", "").replace(">>>", "")
        result = "Bytes" if name == "random_stream_data" else "int"
        declared = ", ".join(f"int {parameter}" for parameter in names)
        functions.append(
            f"{result} {name}({declared}) {{ {result} res; {code} return res; }}"
        )
        passed = ", ".join(ARGUMENTS[parameter] for parameter in names)
        # Each function starts from the seed, so that no other one's draws or
        # clock can hide its own.
        calls.append(
            f"        srand(atoi(argv[i])); for (int n = 0; n < 6; n++) "
            f'std::cout << "{name} " << {name}({passed}) << "\\n";'
        )
    source = PROGRAM.format(functions="\n".join(functions), calls="\n".join(calls))

    cases = (FIRST, LATER, OTHER)
    output = compile_and_run(
        source,
        tmp_path_factory.mktemp("draws"),
        [str(number) for case in cases for number in case],
    )
    drawn = {case: {name: [] for name in FUNCTIONS} for case in cases}
    for line in output.splitlines():
        name, *values = line.split()
        if name == "case":
            case = drawn[tuple(int(value) for value in values)]
        else:
            case[name].extend(values)
    return drawn


def test_the_seed_decides_every_draw_and_the_clock_none(draws):
    first, later, other = draws[FIRST], draws[LATER], draws[OTHER]

    for name in FUNCTIONS:
        assert len(first[name]) == 6
        assert first[name] == later[name], f"{name} draws from the clock"
        assert first[name] != other[name], f"{name} ignores the seed"


def test_every_draw_lies_in_its_functions_range(draws):
    for case in draws.values():
        for name, (low, high) in RANGES.items():
            values = [int(n) for draw in case[name] for n in draw.strip(",").split(",")]
            assert low <= min(values) and max(values) <= high, name


@pytest.mark.parametrize("model", [QUIC, ATTACK], ids=["quic", "attack"])
def test_the_text_copy_of_a_model_says_what_the_model_says(model):
    """Each model has a Markdown twin: its text, but the first line, in a fence."""
    language, text = model.read_text().split("\n", 1)

    assert language == "#lang ivy1.7"
    twin = model.with_suffix(".md").read_text()
    assert twin.strip().removeprefix("```").removesuffix("```").strip() == text.strip()


def test_draws_of_one_second_are_not_all_equal(draws):
    repeated = [name for name in FUNCTIONS if len(set(draws[FIRST][name])) == 1]
    assert repeated == []


def test_a_tester_started_twice_with_one_seed_draws_the_same_values(tmp_path):
    """The draw that the tester makes while it starts follows the seed too."""
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    z3 = pytest.importorskip("z3")
    shutil.copy(QUIC, tmp_path / "random_value.ivy")
    (tmp_path / "quic_types.ivy").write_text(TYPES)
    (tmp_path / "seeded.ivy").write_text(TESTER)
    build = subprocess.run(
        [sys.executable, "-B", "-c", RUNNER.format(root=str(PANTHER_IVY_ROOT))],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=600,
    )
    tester = tmp_path / "seeded"
    assert tester.exists(), f"no tester:\n{build.stdout}\n{build.stderr}"
    z3_lib = str(Path(z3.__file__).parent / "lib")

    def draws(seed):
        """Return the values that a new process of the tester draws."""
        run = subprocess.run(
            [str(tester), "iters=5", f"seed={seed}"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(os.environ, DYLD_LIBRARY_PATH=z3_lib, LD_LIBRARY_PATH=z3_lib),
        )
        assert run.returncode == 0, run.stderr[-2000:]
        lines = run.stderr.splitlines()
        return [line for line in lines if line.startswith("between random: ")]

    first, again, other = draws(7), draws(7), draws(8)
    assert len(first) == 6
    assert first == again
    # The first value is the one drawn while the tester starts
    assert first[0] != other[0]
    assert first != other
    assert len(set(first)) > 1
