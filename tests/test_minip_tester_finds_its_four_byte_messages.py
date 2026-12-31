"""A MiniP tester finds the message that it sends, and the message is 4 bytes long.

A tester that plays the client sends ``http_request_file.txt``, one that plays the
server ``http_response_file.txt``. The C++ in ``ping_file.ivy`` opens the file when
the tester starts, and the behaviour files send all of its bytes, while
``ping_frame.ivy`` allows a ping and a pong of 4 bytes only. A file that is not found
stops the tester, and one with a newline at its end leaves it nothing to send.

MiniP's own model and the attack model's copy each have these files. The C++ is taken
out of each ``ping_file.ivy`` and runs in a small program, so these tests need a C++
compiler, and skip without one, but no Ivy. No tester is compiled here.
"""

import re
from pathlib import Path

import pytest
import yaml

from ..ivy_path_template_resolver import PathTemplateResolver
from ._ivy_extract_compile import braced_body, compile_and_run

ROOT = Path(__file__).resolve().parents[1]
STANDARD, ATTACK = "minip", "apt/apt_protocols/minip"
MESSAGES = {"http_request_file": b"ping", "http_response_file": b"pong"}
FOLDERS = ("minip", "minip/minip_stack", "apt/apt_protocols/minip/minip_stack")

PROGRAM = """
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <iostream>
#include <string>
#include <unistd.h>
int request, response;
void open_request() {%s}
void open_response() {%s}
int main() {
    open_request();
    open_response();
    for (int file : {request, response}) {
        char byte;
        std::cout << "[";
        while (::read(file, &byte, 1) == 1) std::cout << byte;
        std::cout << "]";
    }
}
"""


@pytest.fixture
def root(tmp_path):
    """Return a root whose message files each hold their own path.

    The two models' real files are the same, so they do not show which one was
    opened.
    """
    models = tmp_path / "panther_ivy" / "protocol-testing"
    for folder in FOLDERS:
        (models / folder).mkdir(parents=True, exist_ok=True)
        for name in MESSAGES:
            path = f"{folder}/{name}.txt"
            (models / path).write_text(path)
    return tmp_path


def both_messages_of(model):
    """Return what the program prints when it opened this model's files."""
    return "".join(f"[{model}/minip_stack/{name}.txt]" for name in MESSAGES)


def messages_that_the_reader_opens(model, folder):
    """Run the C++ of a model's ``ping_file.ivy`` for both messages.

    Args:
        model: The model's folder, below ``protocol-testing``.
        folder: A folder for the program.

    Returns:
        What the two opened files hold, each in square brackets.
    """
    reader = ROOT / "protocol-testing" / model / "minip_stack" / "ping_file.ivy"
    body = braced_body(reader.read_text(), "<<< init")
    opens = [
        body.replace("`this`", name).replace("`fildes`", variable)
        for name, variable in zip(MESSAGES, ("request", "response"))
    ]
    return compile_and_run(PROGRAM % tuple(opens), folder)


@pytest.mark.parametrize(
    "model, named",
    [(STANDARD, STANDARD), (ATTACK, STANDARD), (ATTACK, ATTACK)],
)
def test_the_reader_opens_the_files_of_the_folder_that_the_variable_names(
    model, named, root, monkeypatch
):
    """The values are those that PANTHER's path resolver has for MiniP.

    PANTHER gives both models the standard model's folder today. The attack
    model's own is the one that the resolver is meant to give it.
    """
    monkeypatch.setenv("PROJECT_ROOT", str(root / "panther_ivy"))
    names = PathTemplateResolver().create_architecture_context(
        use_apt_protocols=named == ATTACK, protocol_name="minip"
    )
    monkeypatch.setenv("PROOTPATH", str(root))
    monkeypatch.setenv("PANTHER_IVY_BASE_DIR", names["PANTHER_IVY_BASE_DIR"])

    assert messages_that_the_reader_opens(model, root) == both_messages_of(named)


@pytest.mark.parametrize("model", [STANDARD, ATTACK])
def test_the_reader_finds_the_files_below_the_root_without_that_variable(
    model, root, monkeypatch
):
    """It then takes the model's own folder below ``$PROOTPATH/panther_ivy``."""
    monkeypatch.setenv("PROOTPATH", str(root))
    monkeypatch.delenv("PANTHER_IVY_BASE_DIR", raising=False)

    assert messages_that_the_reader_opens(model, root) == both_messages_of(model)


@pytest.mark.parametrize("name", sorted(MESSAGES))
@pytest.mark.parametrize("folder", FOLDERS)
def test_a_message_has_the_four_bytes_that_the_model_allows(folder, name):
    """A newline added by an editor or a commit hook makes it five."""
    path = ROOT / "protocol-testing" / folder / f"{name}.txt"

    assert path.read_bytes() == MESSAGES[name]


def test_the_hook_that_adds_a_final_newline_skips_these_six_files_only():
    """The hook still sees every other file of the models.

    Two kinds of folder were left out before: ``apt/test`` and those of
    preserved outputs.
    """
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    [hook] = [
        hook
        for repository in config["repos"]
        for hook in repository["hooks"]
        if hook["id"] == "end-of-file-fixer"
    ]
    models = ROOT / "protocol-testing"
    files = (
        path.relative_to(models).as_posix()
        for path in models.rglob("*")
        if path.is_file()
    )
    skipped = {
        file
        for file in files
        if re.search(hook["exclude"], f"protocol-testing/{file}")
        and not re.search(r"^apt/test/|(^|/)\.panther-ivy/preserved/", file)
    }

    assert skipped == {
        f"{folder}/{name}.txt" for folder in FOLDERS for name in MESSAGES
    }


@pytest.mark.parametrize("model", [STANDARD, ATTACK])
def test_the_text_copy_of_each_reader_holds_the_same_lines(model):
    """``ping_file.md`` repeats the C++ that opens the file."""
    folder = ROOT / "protocol-testing" / model / "minip_stack"
    ivy, text = (
        braced_body((folder / f"ping_file{suffix}").read_text(), "<<< init")
        for suffix in (".ivy", ".md")
    )

    assert text == ivy
