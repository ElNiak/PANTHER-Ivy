"""An assignment to elements of a function changes those elements and no other.

``f(i) := x`` keeps ``f(j)`` for every other ``j``. The verifier turns the
assignment into formulas over placeholders for the indices. When they also spoke of
the other elements, or when they could not hold at all, they contradicted the model,
and the verifier then proved every assertion, ``assert false`` among them.

Each model below holds one action. ``ivy_check`` runs on it in a subprocess with this
checkout first on ``sys.path``: an installed ``ivy`` package elsewhere on the path
would otherwise be tested in its place. The hash seed is fixed, because Ivy's order of
work depends on it.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

# `parent` is a type with two variants; the other declarations are functions of
# the index type to it, to a variant, to an index and to a truth value, and records with
# fields.
DECLARATIONS = """\
#lang ivy1.7

type idx
type parent
variant kid_a of parent
variant kid_b of parent
type mark
type record = struct { cell(I:idx, J:idx) : bool }
type inner = struct { flag(I:idx) : bool, val : mark }
type outer = struct { arr(I:idx) : inner, tag : mark }

individual one : parent
function f(I:idx) : parent
function f2(I:idx, J:idx) : parent
function kid(I:idx) : kid_a
function g(I:idx) : idx
relation r(I:idx, J:idx)
relation r1(I:idx)
individual rec : record
function p(I:idx) : inner
function p2(I:idx, J:idx) : inner
individual one_inner : inner
individual o : outer

action act(i:idx, j:idx, k:idx, x:kid_a, y:kid_b, m:mark, n:mark) = {
"""

# The name of a case, what its action requires, its assignment, an assertion that
# holds afterwards and one that does not.
CASES = {
    "one term": (
        "i ~= j & f(j) *> y",
        "f(i) := x",
        "f(i) *> x & ~(f(i) *> y) & f(j) *> y",
        "false",
    ),
    "one variable": (
        "f(j) *> y",
        "f(I) := x",
        "f(j) *> x & f(k) *> x",
        "f(j) *> y",
    ),
    "a right side with the index": (
        "f(j) *> y",
        "f(I) := kid(I)",
        "f(j) *> kid(j) & f(k) *> kid(k)",
        "f(k) *> kid(j)",
    ),
    "a right side with the term": (
        "i ~= j & f(j) *> y",
        "f(i) := kid(i)",
        "f(i) *> kid(i) & f(j) *> y",
        "false",
    ),
    "two terms": (
        "j ~= k & f2(i,k) *> y",
        "f2(i,j) := x",
        "f2(i,j) *> x & f2(i,k) *> y",
        "false",
    ),
    "a term and a variable": (
        "i ~= j & f2(j,k) *> y",
        "f2(i,J) := kid(J)",
        "f2(i,k) *> kid(k) & f2(j,k) *> y",
        "false",
    ),
    "a variable and a term": (
        "i ~= j & f2(k,j) *> y",
        "f2(I,i) := kid(I)",
        "f2(k,i) *> kid(k) & f2(k,j) *> y",
        "false",
    ),
    "one variable twice": (
        "i ~= j & f2(i,j) *> y",
        "f2(X,X) := x",
        "f2(k,k) *> x & f2(i,j) *> y",
        "f2(i,j) *> x",
    ),
    "a variable inside a term": (
        "g(i) ~= i & g(i) ~= g(j) & f2(i,i) *> y & f2(j,g(j)) *> y",
        "f2(X,g(X)) := x",
        "f2(k,g(k)) *> x & f2(i,i) *> y",
        "false",
    ),
    "a relation, one variable twice": (
        "i ~= j & ~r(i,j)",
        "r(X,X) := true",
        "r(k,k) & ~r(i,j)",
        "r(i,j)",
    ),
    "a relation, a variable inside a term": (
        "g(i) ~= i & g(i) ~= g(j) & ~r(i,i) & ~r(i,g(i)) & ~r(j,g(j))",
        "r(X,g(X)) := true",
        "r(k,g(k)) & ~r(i,i)",
        "false",
    ),
    "a field, one variable twice": (
        "i ~= j & ~rec.cell(i,j)",
        "rec.cell(X,X) := true",
        "rec.cell(k,k) & ~rec.cell(i,j)",
        "rec.cell(i,j)",
    ),
    "a field, a variable inside a term": (
        "g(i) ~= i & g(i) ~= g(j) & ~rec.cell(i,i) & ~rec.cell(j,g(j))",
        "rec.cell(X,g(X)) := true",
        "rec.cell(k,g(k)) & ~rec.cell(i,i)",
        "~rec.cell(k,g(k))",
    ),
    "any value, one variable twice": (
        "i ~= j & r(i,j) & r(k,k)",
        "r(X,X) := *",
        "r(i,j)",
        "r(k,k)",
    ),
    "any value, a variable inside a term": (
        "g(i) ~= i & g(i) ~= g(j) & r(i,i) & r(k,g(k))",
        "r(X,g(X)) := *",
        "r(i,i)",
        "r(k,g(k))",
    ),
}

# The same for `:= *` on a field. It changes the record that is named: another record
# that had the same value stays as it was, and so do the record's other fields.
ANY_VALUE_FOR_A_FIELD = {
    "of one of two equal records": (
        "i ~= k & p(k) = p(i) & p(i).val = m & m ~= n & p(i).flag(j)",
        "p(i).val := *",
        "p(i).flag(j)",
        "p(i).val = p(k).val",
    ),
    "with an index, of one of two equal records": (
        "i ~= k & j ~= k & p(i) = p(k) & p(i).flag(k)",
        "p(i).flag(j) := *",
        "p(i).flag(k)",
        "p(i) = p(k)",
    ),
    "of a record that equals a part of another": (
        "j ~= k & o.arr(i) = one_inner & one_inner.flag(k)",
        "one_inner.flag(j) := *",
        "one_inner.flag(k) & o.arr(i).flag(k)",
        "o.arr(i) = one_inner",
    ),
    "with an index, of every record": (
        "p(i).flag(j) & ~p(k).flag(j) & p(i).val = m",
        "p(X).flag(Y) := *",
        "p(i).val = m",
        "p(i).flag(j)",
    ),
    "of every record": (
        "p(i).val = m & p(k).val = n & m ~= n & p(i).flag(j)",
        "p(X).val := *",
        "p(i).flag(j)",
        "p(i).val = m",
    ),
    "with the record's index inside a term": (
        "g(i) ~= g(j) & p(i).flag(g(i)) & p(i).flag(g(j))",
        "p(X).flag(g(X)) := *",
        "p(i).flag(g(j))",
        "p(i).flag(g(i))",
    ),
}

# An assignment to a field of `p(i)` keeps all that is known of every other `p(j)`.
THE_OTHER_RECORDS = {
    "any value, another field": (
        "i ~= j & p(j).flag(k) & p(j).val = m",
        "p(i).val := *",
        "p(j).flag(k)",
        "false",
    ),
    "any value, the same field": (
        "i ~= j & p(j).val = m & p(i).val = n & m ~= n",
        "p(i).val := *",
        "p(j).val = m",
        "false",
    ),
    "any value for a field with an index": (
        "i ~= j & p(j).val = m & p(i).val = n & m ~= n",
        "p(i).flag(j) := *",
        "p(j).val = m",
        "false",
    ),
    "a given value": (
        "i ~= j & p(j).flag(k) & p(j).val = m",
        "p(i).val := n",
        "p(j).flag(k) & p(j).val = m & p(i).val = n",
        "false",
    ),
}


def check(
    folder: Path, required: str, assignment: str, claim: str, *options: str
) -> subprocess.CompletedProcess:
    """Run ivy_check on an action that assigns and then asserts the claim."""
    require = f"    require {required};\n" if required else ""
    (folder / "model.ivy").write_text(
        f"{DECLARATIONS}{require}    {assignment};\n    assert {claim}\n}}\nexport act\n"
    )
    runner = (
        f"import sys; sys.path.insert(0, {str(PANTHER_IVY_ROOT)!r}); "
        "import ivy.ivy_check as m; "
        f"assert m.__file__.startswith({str(PANTHER_IVY_ROOT)!r}), m.__file__; "
        f"sys.argv = {['ivy_check', *options, 'model.ivy']!r}; m.main()"
    )
    return subprocess.run(
        [sys.executable, "-B", "-c", runner],
        cwd=folder,
        env={**os.environ, "PYTHONHASHSEED": "0"},
        capture_output=True,
        text=True,
        timeout=300,
    )


@pytest.fixture(autouse=True)
def needs_the_solver():
    """Skip where the Z3 solver is not installed."""
    pytest.importorskip("z3")


def check_both(folder: Path, case: tuple) -> None:
    """Check that the first claim of a case is proved and that the second is not.

    The second check must end with a failed assertion and not with another error.
    """
    required, assignment, true_claim, false_claim = case
    result = check(folder, required, assignment, true_claim)
    assert result.stdout.rstrip().endswith("OK"), result.stdout + result.stderr
    result = check(folder, required, assignment, false_claim)
    said = result.stdout + result.stderr
    assert result.returncode != 0 and "failed checks: 1" in said, said


@pytest.mark.parametrize("case", CASES)
def test_the_assigned_elements_change_and_no_other(tmp_path, case):
    """The assigned elements have the new value and the others keep theirs."""
    check_both(tmp_path, CASES[case])


@pytest.mark.parametrize("case", ANY_VALUE_FOR_A_FIELD)
def test_any_value_for_a_field(tmp_path, case):
    """The named record loses the value of the field, and nothing else changes."""
    check_both(tmp_path, ANY_VALUE_FOR_A_FIELD[case])


@pytest.mark.parametrize("case", THE_OTHER_RECORDS)
def test_the_other_records_stay_known(tmp_path, case):
    """The claim about the other record is proved, and `false` is not."""
    check_both(tmp_path, THE_OTHER_RECORDS[case])


@pytest.mark.parametrize(
    "required, assignment, true_claim, false_claim, steps",
    [
        (
            "",
            "one := x",
            "one *> x & ~(one *> y)",
            "one *> y",
            ["one := fml:x"],
        ),
        (
            "i ~= j",
            "f(i) := x; f(j) := y",
            "f(i) *> x & f(j) *> y",
            "f(i) *> y",
            ["f(fml:i) := fml:x", "f(fml:j) := fml:y"],
        ),
    ],
    ids=["no index", "two assignments"],
)
def test_a_counterexample_shows_the_steps(
    tmp_path, required, assignment, true_claim, false_claim, steps
):
    """With trace=true, the trace goes through an assignment to a variant type."""
    check_both(tmp_path, (required, assignment, true_claim, false_claim))
    result = check(tmp_path, required, assignment, false_claim, "trace=true")
    said = result.stdout + result.stderr
    assert "annotation error" not in said, said
    assert all(step in said for step in steps), said


@pytest.mark.parametrize(
    "assignment, claim",
    [
        ("f(g(X)) := x", "f(i) *> y"),
        ("r1(g(X)) := true", "~r1(i)"),
        ("r1(g(X)) := *", "r1(i)"),
        ("rec.cell(i,g(X)) := true", "~rec.cell(i,j)"),
        ("p(g(X)).flag(X) := true", "~p(i).flag(j)"),
        ("p2(Y,g(X)).flag(X) := true", "~p2(i,j).flag(j)"),
        ("o.arr(g(X)).flag(X) := true", "~o.arr(i).flag(j)"),
    ],
)
def test_a_variable_only_inside_a_term_is_an_error(tmp_path, assignment, claim):
    """No formula over the placeholders says which elements are meant."""
    result = check(tmp_path, "g(i) ~= g(j)", assignment, claim)
    said = result.stdout + result.stderr
    assert result.returncode != 0
    assert "variable X of the left-hand side must also be an index by itself" in said
