"""``IvyExecutor`` without Docker compiles a test and leaves its source in place.

The generated commands are shell text, and the one that runs ``ivyc`` first deletes
the files of an earlier run. They run here as ``execute`` runs them, with a script
in place of ``ivyc``. No tester is compiled.
"""

import os
import time
from pathlib import Path

import pytest

from ..api.compiler import generate_compile_commands
from ..api.executor import IvyExecutor
from ..api.types import CommandResult

pytestmark = pytest.mark.unit

NAME = "quic_server_test_stream"
MODEL = "#lang ivy1.7\n"


@pytest.fixture
def compiled(tmp_path):
    """Return the folders of a compile that ran natively, and its result."""
    include = tmp_path / "include"
    build = tmp_path / "quic/build"
    tools = tmp_path / "bin"
    for made in (include, build, tools):
        made.mkdir(parents=True)
    source = include / f"{NAME}.ivy"
    source.write_text(MODEL)
    script = tools / "ivyc"
    script.write_text(
        "#!/bin/sh\n"
        f"for f in {NAME} {NAME}.cpp {NAME}.h; do echo new > $f; done\n"
        "echo compiled\n"
    )
    script.chmod(0o755)

    commands = generate_compile_commands(
        Path(f"protocol-testing/quic/quic_tests/server_tests/{NAME}.ivy"),
        base_path=str(tmp_path),
        ivy_include_dir=str(include),
    ).compile_commands
    commands.working_dir = str(include)
    commands.environment = {"PATH": f"{tools}:{os.environ['PATH']}"}
    return source, build, IvyExecutor().execute(commands, timeout=60)


def test_the_source_stays(compiled):
    """The words after ``rm -f`` are not all files to delete."""
    source, _, _ = compiled
    assert source.exists() and source.read_text() == MODEL


def test_the_program_is_made(compiled):
    """The compiler ran, and what it wrote was copied to ``build/``."""
    _, build, result = compiled
    assert (result.exit_code, result.stderr, result.target) == (0, "", "host")
    assert (build / NAME).read_text() == "new\n"


def test_nothing_goes_on_after_the_time_limit(tmp_path):
    """What the shell started is stopped too, and writes nothing later."""
    script = tmp_path / "ivyc"
    script.write_text("#!/bin/sh\necho > started\nsleep 3\necho > late\n")
    script.chmod(0o755)
    commands = CommandResult(
        ["true && ./ivyc; true"], environment={}, working_dir=str(tmp_path)
    )
    result = IvyExecutor().execute(commands, timeout=1)
    assert (result.exit_code, result.target) == (124, "host")
    time.sleep(4)
    assert (tmp_path / "started").exists() and not (tmp_path / "late").exists()
