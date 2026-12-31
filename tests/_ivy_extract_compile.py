"""Pull a C++ block out of an Ivy model and compile it into a small harness.

Ivy models embed C++ between ``<<<`` and ``>>>``. A test of that C++ takes one
braced block out of the model's text with :func:`braced_body`, wraps it in a
harness of its own that declares what the block uses, and builds and runs the
harness with :func:`compile_and_run`. The model file is read as it is in the
checkout, so the test exercises the text the tester compiles.

The test then needs only a C++ compiler, not Ivy or z3.

A test of the Ivy text itself puts the text into a small model of its own and
builds a tester of it with :func:`build_ivy_tester`. That needs z3 too. A test of
the C++ that Ivy generates for a whole QUIC test gets it from
:func:`emit_quic_tests`.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, Optional, Sequence

import pytest

_COMPILERS = ("g++", "c++", "clang++")

# How long compile_and_run waits for the compiler and for the program
_BUILD_SECONDS = 300
_RUN_SECONDS = 60


def braced_body(text: str, anchor: str) -> str:
    """Return the text inside the first braced block that follows ``anchor``.

    The scan skips braces inside string and character literals and inside
    ``//`` and ``/* */`` comments. Outside ``<<<`` and ``>>>`` it also skips from
    a ``#`` to the end of the line: that is a comment in Ivy, whose apostrophes
    open no literal, and a directive in C++.

    Args:
        text: The model file's text, or a part of it.
        anchor: Text that occurs once in ``text``, before the block, such as a
            method's signature. The empty anchor stands for the start of
            ``text``.

    Returns:
        The text between the block's opening brace and its matching closing
        brace, both excluded.

    Raises:
        ValueError: If ``anchor`` is absent or occurs more than once, no brace
            follows it, or the block never closes.
    """
    if anchor:
        found = text.count(anchor)
        if found == 0:
            raise ValueError(f"anchor not found: {anchor!r}")
        if found > 1:
            raise ValueError(f"anchor occurs {found} times: {anchor!r}")
    i = text.find(anchor) + len(anchor)
    in_cpp = text.rfind("<<<", 0, i) > text.rfind(">>>", 0, i)
    depth = 0
    opened = -1
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if text.startswith(">>>" if in_cpp else "<<<", i):
            in_cpp = not in_cpp
            i += 3
            continue
        if (ch == "/" and nxt == "/") or (ch == "#" and not in_cpp):
            eol = text.find("\n", i)
            i = n if eol < 0 else eol
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            if end < 0:
                break
            i = end + 2
            continue
        if ch in "\"'":
            i += 1
            while i < n and text[i] != ch:
                i += 2 if text[i] == "\\" else 1
            i += 1
            continue
        if ch == "{":
            depth += 1
            if opened < 0:
                opened = i
        elif ch == "}" and opened >= 0:
            depth -= 1
            if depth == 0:
                return text[opened + 1 : i]
        i += 1
    if opened < 0:
        raise ValueError(f"no braced block after anchor: {anchor!r}")
    raise ValueError(f"braced block after {anchor!r} never closes")


def _compiler() -> Optional[str]:
    for name in _COMPILERS:
        path = shutil.which(name)
        if path is not None:
            return path
    return None


def compile_and_run(
    source: str,
    workdir: Path,
    args: Sequence[str] = (),
    flags: Sequence[str] = (),
) -> str:
    """Compile a one-file C++ program, run it, and return its stdout.

    The test is skipped when the host has no C++ compiler, and it fails when
    the program does not compile, exits non-zero, or does not end in time.

    Args:
        source: The program's complete C++ source.
        workdir: An empty directory for the source and the binary.
        args: Command-line arguments for the program.
        flags: Extra compiler flags, such as ``-fsigned-char``.

    Returns:
        The program's stdout.

    Raises:
        Skipped: If the host has no C++ compiler.
        Failed: If the program does not compile or exits non-zero, or if the
            compiler or the program still runs at its time limit.
    """
    cxx = _compiler()
    if cxx is None:
        pytest.skip("no C++ compiler on this host")
    src = workdir / "harness.cpp"
    binary = workdir / "harness"
    src.write_text(source)
    try:
        build = subprocess.run(
            [cxx, *flags, "-o", str(binary), str(src)],
            capture_output=True,
            text=True,
            timeout=_BUILD_SECONDS,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"harness did not compile within {_BUILD_SECONDS} s")
    if build.returncode != 0:
        pytest.fail(f"harness did not compile:\n{build.stderr[-4000:]}")
    try:
        run = subprocess.run(
            [str(binary), *args],
            capture_output=True,
            text=True,
            timeout=_RUN_SECONDS,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"harness did not end within {_RUN_SECONDS} s")
    if run.returncode != 0:
        pytest.fail(
            f"harness exited {run.returncode}:\n{run.stdout}\n{run.stderr[-2000:]}"
        )
    return run.stdout


def emit_quic_tests(workdir: Path, *names: str) -> Dict[str, str]:
    """Emit whole QUIC tests of this checkout to C++, without compiling them.

    The model's files are put side by side, as the tester's compile step does. The
    test is skipped when the host has no ``z3`` package.

    Args:
        workdir: An empty directory for the model's files and the C++.
        names: The names of server and client tests, without ``.ivy``.

    Returns:
        The C++ text of each test, by name.
    """
    pytest.importorskip("z3")
    root = Path(__file__).resolve().parents[1]
    model = root / "protocol-testing" / "quic"
    tests_dir = model / "quic_tests"
    for path in sorted(model.rglob("*.ivy")):
        if tests_dir not in path.parents:
            shutil.copy(path, workdir / path.name)
    for folder in ("server_tests", "client_tests"):
        for path in sorted((tests_dir / folder).glob("*.ivy")):
            shutil.copy(path, workdir / path.name)
    texts = {}
    for name in names:
        code = (
            f"import sys; sys.path.insert(0, {str(root)!r}); "
            "import ivy.ivy_to_cpp as m; "
            f"sys.argv = ['ivy_to_cpp', 'target=test', 'build=false', '{name}.ivy']; "
            "m.main()"
        )
        made = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=600,
        )
        cpp = workdir / f"{name}.cpp"
        assert cpp.exists(), f"no C++ of {name}:\n{made.stdout}\n{made.stderr}"
        texts[name] = cpp.read_text()
    return texts


def build_ivy_tester(
    source: str, workdir: Path, name: str, options: Sequence[str] = ()
) -> Callable[..., subprocess.CompletedProcess]:
    """Build a small Ivy model into a tester with this checkout's compiler.

    The test is skipped when the host has no ``g++`` or no ``z3`` package, and it
    fails when the model does not compile.

    Args:
        source: The model's complete Ivy text.
        workdir: The directory for the model and the tester. A file that the
            model includes can lie there.
        name: The model's file name, without ``.ivy``.
        options: More options for the compiler, such as ``isolate=iso``.

    Returns:
        A function that runs the tester. It takes the command-line arguments,
        and variables to add to the environment as keyword arguments.
    """
    if shutil.which("g++") is None:
        pytest.skip("no g++ on this host")
    z3 = pytest.importorskip("z3")
    root = str(Path(__file__).resolve().parents[1])
    (workdir / f"{name}.ivy").write_text(source)
    runner = (
        f"import sys; sys.path.insert(0, {root!r}); import ivy.ivy_to_cpp as m; "
        "sys.argv = ['ivy_to_cpp', 'target=test', 'build=true', *sys.argv[1:]]; "
        "m.main()"
    )
    built = subprocess.run(
        [sys.executable, "-B", "-c", runner, *options, f"{name}.ivy"],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert (workdir / name).exists(), built.stdout[-4000:] + built.stderr[-4000:]
    libraries = str(Path(z3.__file__).parent / "lib")
    base = dict(os.environ, DYLD_LIBRARY_PATH=libraries, LD_LIBRARY_PATH=libraries)

    def run(*args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(workdir / name), *args],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=60,
            env={**base, **env},
        )

    return run
