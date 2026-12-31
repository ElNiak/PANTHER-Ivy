"""The helper that the tests of a model's C++ use refuses what it cannot read.

A wrong block, or a block that is too long, would let such a test pass on text
that is not the text it names; a harness that never ends must fail its test and
not only stop it.
"""

import pytest

from . import _ivy_extract_compile as helper
from ._ivy_extract_compile import braced_body, compile_and_run

pytestmark = pytest.mark.unit

RECV = "implement lower.recv("


def _model(comment, cpp=" impure\n    if (x) { y(); }\n"):
    """Return an Ivy text with a handler, a comment in it and a block after it."""
    return (
        "object shim = {\n"
        f"    {RECV}host:endpoint_id,x:stream_data) {{\n"
        f"        {comment}\n"
        f"        <<<{cpp}    >>>\n"
        "    }\n"
        "    # the server's part\n"
        "    implement next { z }\n"
        "}\n"
    )


@pytest.mark.parametrize(
    "comment",
    [
        "# the server's data",
        "# the server's data isn't read",
        "# don't open a {",
        "x := y; # the peer's }",
        '# a "quoted word',
    ],
)
def test_an_ivy_comment_opens_no_literal_and_no_block(comment):
    body = braced_body(_model(comment), RECV)
    assert body.strip().startswith(comment)
    assert body.strip().endswith(">>>")


def test_a_comment_between_the_anchor_and_its_block_is_skipped():
    text = "implement f # the peer's { block\n{ a }\n# isn't {\n"
    assert braced_body(text, "implement f") == " a "


def test_a_hash_in_the_cpp_is_no_comment():
    """The braces of a macro count, on its first line too."""
    cpp = " impure\n    #define J(a,b) { \\\n a b; }\n    if (x) { y('#'); }\n"
    text = _model("skip", cpp)
    assert braced_body(text, RECV).strip().endswith(">>>")
    assert braced_body(text, "#define J(a,b)") == " \\\n a b; "
    assert braced_body(text, "if (x)") == " y('#'); "
    inside = "<<< member\n    int f() { int a[] = J(#) {1}; }\n>>>\n"
    assert braced_body(inside, "int f()") == " int a[] = J(#) {1}; "


def test_after_the_cpp_a_hash_is_a_comment_again():
    text = "action f = {\n<<< a >>>  # the peer's }\n b }\n# isn't }\n"
    assert braced_body(text, "action f") == "\n<<< a >>>  # the peer's }\n b "


def test_an_anchor_that_occurs_twice_is_refused():
    text = "bool f() { first }\nbool f() { second }\n"
    with pytest.raises(ValueError, match=r"occurs 2 times: 'bool f\(\)'"):
        braced_body(text, "bool f()")
    assert braced_body(text[text.rindex("bool") :], "bool f()") == " second "


def test_an_absent_anchor_is_refused():
    with pytest.raises(ValueError, match="anchor not found"):
        braced_body("bool g() { }", "bool f()")


def test_the_empty_anchor_is_the_start_of_the_text():
    assert braced_body("if (x) { a } else { b }", "") == " a "


def test_a_program_that_does_not_end_fails_its_test(tmp_path, monkeypatch):
    monkeypatch.setattr(helper, "_RUN_SECONDS", 1)
    source = "int main() { volatile int x = 1; while (x) { } return 0; }\n"
    with pytest.raises(pytest.fail.Exception, match="did not end within 1 s"):
        compile_and_run(source, tmp_path)


def test_a_compiler_that_does_not_end_fails_its_test(tmp_path, monkeypatch):
    compiler = tmp_path / "slow-compiler"
    compiler.write_text("#!/bin/sh\nexec sleep 30\n")
    compiler.chmod(0o755)
    monkeypatch.setattr(helper, "_compiler", lambda: str(compiler))
    monkeypatch.setattr(helper, "_BUILD_SECONDS", 1)
    with pytest.raises(pytest.fail.Exception, match="did not compile within 1 s"):
        compile_and_run("int main() { return 0; }\n", tmp_path)
