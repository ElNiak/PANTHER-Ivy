"""The C++ that ``ivy_to_cpp target=test`` emits for a failed assumption.

When an assumption fails, the tester prints on stderr whether the line sits in
``_finalize`` and whether the tester was generating, so a grader can tell the
tester's own generator guard from a check on a message the implementation sent.

The generator runs in a subprocess with this checkout first on ``sys.path``:
an installed ``ivy`` package elsewhere on the path would otherwise be tested
in its place.
"""

import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

TINY_MODEL = """\
#lang ivy1.7

type t

action a(x:t)

object spec = {
    before a {
        require x = x
    }
}

export a
"""

FLAG_PRINT = 'std::cerr << "is_LineInFinalizeAction: " << is_LineInFinalizeAction << "\\n";'
GENERATING_PRINT = 'std::cerr << "is_generating: " << _generating << "\\n";'
EXIT_ON_FLAG = "if (!is_LineInFinalizeAction) __ivy_exit(1);"


@pytest.fixture(scope="module")
def emitted_cpp(tmp_path_factory):
    """Emit C++ for a one-``require`` model with this checkout's generator."""
    pytest.importorskip("z3")
    work = tmp_path_factory.mktemp("ivy_assume")
    (work / "tiny.ivy").write_text(TINY_MODEL)
    runner = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(PANTHER_IVY_ROOT)!r})
        import ivy.ivy_to_cpp as m
        sys.argv = ["ivy_to_cpp", "target=test", "build=false", "tiny.ivy"]
        m.main()
        """
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", runner],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=300,
    )
    cpp = work / "tiny.cpp"
    assert cpp.exists(), f"ivy_to_cpp emitted no C++:\n{result.stdout}\n{result.stderr}"
    return cpp.read_text()


def _ivy_assume_body(cpp: str) -> str:
    start = cpp.index("virtual void ivy_assume(bool truth,const char *msg){")
    end = cpp.index(EXIT_ON_FLAG, start) + len(EXIT_ON_FLAG)
    return cpp[start:end]


def test_the_models_require_compiles_to_ivy_assume(emitted_cpp):
    assert re.search(r'ivy_assume\(\(x == x\), "tiny\.ivy: line \d+"\);', emitted_cpp)


def test_failed_assumption_prints_whether_the_tester_was_generating(emitted_cpp):
    body = _ivy_assume_body(emitted_cpp)
    assert GENERATING_PRINT in body
    assert body.index(FLAG_PRINT) < body.index(GENERATING_PRINT) < body.index(EXIT_ON_FLAG)


def _init_gen_generate_body(cpp: str) -> str:
    start = cpp.index("bool init_gen::generate(")
    end = cpp.index("return __res;", start)
    return cpp[start:end]


def test_init_gen_leaves_the_generating_flag_alone(emitted_cpp):
    """``main`` clears ``_generating`` before ``init_gen`` runs; init must not redraw it.

    A redrawn flag stayed true until the first generator ran, so a message
    received first was checked against the generator-only requires.
    """
    body = _init_gen_generate_body(emitted_cpp)
    assert "_generating" not in body
    assert "ivy._generating = false;" in emitted_cpp
