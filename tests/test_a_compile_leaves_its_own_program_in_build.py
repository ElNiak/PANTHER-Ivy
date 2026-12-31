"""After a compile, ``build/`` holds the program just made, or the compile failed.

``panther ivy test`` runs the program in ``build/`` when the compile phase ends
well, so a program that could not be copied there must end it badly. The commands
run in a shell here, joined as PANTHER joins them, with a stand-in for ``ivyc``.
No tester is compiled.
"""

import os
import subprocess
from pathlib import Path

import pytest

from ..api.compiler import generate_compile_commands
from ..api.discovery import detect_from_path, list_tests
from ..api.runner import generate_test_commands

pytestmark = pytest.mark.unit

NAME = "quic_server_test_stream"
MODELS = Path(__file__).resolve().parents[1] / "protocol-testing"
LISTED = [test.ivy_file for test in list_tests()]


class Compile:
    """A compile whose folders are temporary and whose ``ivyc`` is a script."""

    def __init__(self, folder: Path, name: str = NAME):
        """Make the folders and the commands of the compile."""
        self.include = folder / "include"
        self.build = folder / "quic/build"
        self.tools = folder / "bin"
        for made in (self.include, self.build, self.tools):
            made.mkdir(parents=True)
        generated = generate_compile_commands(
            Path(f"protocol-testing/quic/quic_tests/server_tests/{name}.ivy"),
            protocol="quic",
            base_path=str(folder),
            ivy_include_dir=str(self.include),
        )
        self.setup = " && ".join(generated.setup_commands.commands)
        self.commands = generated.compile_commands
        self.ivyc_makes(f"'{name}' '{name}.cpp' '{name}.h'")

    def ivyc_makes(self, files: str) -> None:
        """Let ``ivyc`` write "new" to each of the files, from its own folder."""
        script = self.tools / "ivyc"
        script.write_text(f'#!/bin/sh\nfor f in {files}; do echo new > "$f"; done\n')
        script.chmod(0o755)

    def run(self, folder: Path = None) -> subprocess.CompletedProcess:
        """Run the commands in a folder, the include folder if none is given."""
        return subprocess.run(
            [
                "bash",
                "-c",
                " && ".join(f"{{ {line}\n}}" for line in self.commands.commands),
            ],
            cwd=folder or self.include,
            env={**os.environ, "PATH": f"{self.tools}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
        )

    def built(self) -> dict:
        """Return the name and the text of each file in ``build/``."""
        return {file.name: file.read_text().strip() for file in self.build.iterdir()}


@pytest.fixture
def compiled(tmp_path):
    """Yield a compile with an older program in ``build/``."""
    made = Compile(tmp_path)
    (made.build / NAME).write_text("old")
    yield made
    made.build.chmod(0o755)


def test_the_three_files_replace_the_older_ones(compiled):
    """The program and its two source files are all copied."""
    assert compiled.run().returncode == 0
    assert compiled.built() == {NAME: "new", f"{NAME}.cpp": "new", f"{NAME}.h": "new"}


def test_a_folder_with_a_blank_in_its_name(tmp_path):
    """Each command takes the path as one word."""
    made = Compile(tmp_path / "my models")
    made.build.rmdir()
    setup = subprocess.run(["sh", "-c", made.setup], capture_output=True, text=True)
    assert (setup.returncode, setup.stderr) == (0, "")
    result = made.run()
    assert (result.returncode, result.stderr) == (0, "")
    assert made.built() == {NAME: "new", f"{NAME}.cpp": "new", f"{NAME}.h": "new"}


def test_a_test_with_a_blank_in_its_name(tmp_path):
    """No command takes the words of the name for several files."""
    made = Compile(tmp_path, "my test")
    for folder in (made.build, made.include):
        (folder / "my test").write_text("old")
        (folder / "test").write_text("another file")
    setup = subprocess.run(
        ["sh", "-c", made.setup], cwd=made.include, capture_output=True, text=True
    )
    assert (setup.returncode, setup.stderr) == (0, "")
    assert made.built() == {"test": "another file"}
    script = made.tools / "ivyc"
    script.write_text(
        script.read_text() + 'for last; do :; done; echo "$last" > said\n'
    )
    result = made.run()
    assert (result.returncode, result.stderr) == (0, "")
    assert (made.include / "said").read_text() == "my test.ivy\n"
    assert (made.include / "test").read_text() == "another file"
    assert made.built() == {
        "test": "another file",
        "my test": "new",
        "my test.cpp": "new",
        "my test.h": "new",
    }


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes to a locked folder")
def test_a_program_that_cannot_be_copied_is_a_failure(compiled):
    """The older program stays, so the compile must not end well."""
    (compiled.build / NAME).chmod(0o444)
    compiled.build.chmod(0o555)
    result = compiled.run()
    assert result.returncode != 0
    assert "Permission denied" in result.stderr
    assert compiled.built() == {NAME: "old"}


@pytest.mark.parametrize("suffix", ["", ".cpp", ".h"])
def test_each_copy_that_fails_is_a_failure(compiled, suffix):
    """A folder of the same name, with a file of that name in it, stops cp."""
    (compiled.build / NAME).unlink()
    (compiled.build / f"{NAME}{suffix}" / f"{NAME}{suffix}").mkdir(parents=True)
    result = compiled.run()
    assert result.returncode != 0
    assert f"{NAME}{suffix}" in result.stderr


@pytest.mark.parametrize("place", [".", "build"])
def test_a_program_that_is_not_there_is_a_failure(compiled, place):
    """The compiler ended well, and an older program lies where it writes."""
    (compiled.include / place).mkdir(exist_ok=True)
    (compiled.include / place / NAME).write_text("old")
    compiled.ivyc_makes(f"{place}/{NAME}.cpp")
    result = compiled.run()
    assert result.returncode != 0
    assert NAME in result.stderr


def test_a_source_file_that_is_not_there_is_none(compiled):
    """Nothing is said of it: ivyc does not write each of them every time."""
    compiled.ivyc_makes(NAME)
    result = compiled.run()
    assert (result.returncode, result.stderr) == (0, "")
    assert compiled.built() == {NAME: "new"}


def test_an_older_source_file_is_not_copied_as_new(compiled):
    """It would stand beside a program that was not made from it."""
    (compiled.include / f"{NAME}.h").write_text("old")
    compiled.ivyc_makes(f"{NAME} {NAME}.cpp")
    assert compiled.run().returncode == 0
    assert compiled.built() == {NAME: "new", f"{NAME}.cpp": "new"}


def test_the_setup_takes_only_the_tests_older_program_away(compiled, tmp_path):
    """It also makes the folder; a program that is not there is no failure."""
    (compiled.build / "another_test").write_text("old")
    for _ in range(2):
        done = subprocess.run(compiled.setup, shell=True, capture_output=True)
        assert (done.returncode, done.stderr) == (0, b"")
    assert compiled.built() == {"another_test": "old"}


def test_the_program_is_taken_from_where_ivyc_ran(compiled, tmp_path):
    """Not from the include folder, which holds an older one here."""
    (compiled.include / NAME).write_text("old")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert compiled.run(elsewhere).returncode == 0
    assert compiled.built()[NAME] == "new"


def test_the_program_is_taken_from_ivycs_own_build_folder(compiled):
    """The compiler writes to ``build`` when the folder it runs in has one."""
    (compiled.include / "build").mkdir()
    (compiled.include / NAME).write_text("old")
    compiled.ivyc_makes(f"build/{NAME} build/{NAME}.cpp")
    assert compiled.run().returncode == 0
    assert compiled.built() == {NAME: "new", f"{NAME}.cpp": "new"}


def test_a_program_that_is_in_place_already_is_no_failure(compiled):
    """The compiler ran beside ``build/`` and wrote the program there."""
    compiled.ivyc_makes(f"build/{NAME}")
    result = compiled.run(compiled.build.parent)
    assert (result.returncode, result.stderr) == (0, "")
    assert compiled.built() == {NAME: "new"}


def test_ivyc_is_the_first_of_four_commands(compiled):
    """PANTHER keeps the source of a failed compile by the place of its copies."""
    ivyc, program, *sources = compiled.commands.commands
    assert " && ivyc " in ivyc
    assert f"{NAME}.cpp" not in program and f"{NAME}.h" not in program
    assert [f"{NAME}{end}" in line for end, line in zip((".cpp", ".h"), sources)] == [
        True,
        True,
    ]


@pytest.mark.parametrize("model", ["quic", "apt/apt_protocols/quic"])
def test_a_test_two_folders_deep_is_found_in_both_models(model):
    """The attack model has a pattern of its own."""
    file = f"protocol-testing/{model}/quic_tests/server_tests/a/b/{NAME}.ivy"
    found = detect_from_path(Path(file))
    assert (found["protocol"], found["test_name"]) == ("quic", NAME)


def test_there_are_nested_tests():
    """Otherwise the next test says nothing of them."""
    assert any(len(Path(file).relative_to(MODELS).parts) > 4 for file in LISTED)


@pytest.mark.parametrize(
    "file", LISTED, ids=lambda file: str(Path(file).relative_to(MODELS))
)
def test_a_listed_test_can_be_compiled_and_run(file):
    """What ``list_tests`` names, the other two functions take."""
    name = Path(file).stem
    assert detect_from_path(Path(file))["test_name"] == name
    compiling = generate_compile_commands(Path(file), base_path="/models")
    assert f" {name}.ivy" in compiling.compile_commands.commands[0]
    [command] = generate_test_commands(
        Path(file), base_path="/models", seed=7
    ).run_commands.commands
    assert command.startswith(f"./{name} ")
