"""How the Ivy tester processes the commands of one phase.

A phase's list holds strings and may hold ShellCommand objects. A blank one is
left out, the others go to PANTHER's command builder, and without a usable
builder the phase falls back to each command's text as its author wrote it. In a
compile phase every command is critical but one whose first word is ls or echo.
"""

import logging

import pytest
from panther.config.core.models import ProtocolRole
from panther.core.command_processor.models.shell_command import (
    CommandMetadata,
    ShellCommand,
)

from ..ivy_command_mixin import IvyCommandMixin

pytestmark = pytest.mark.unit


class Host(IvyCommandMixin):
    """A server-role service that mixes in IvyCommandMixin."""

    role = ProtocolRole.SERVER

    def __init__(self):
        """Give the mixin a logger before it builds its command builder."""
        self.logger = logging.getLogger("test_a_phases_commands_are_processed")
        super().__init__()


class BrokenBuilder:
    """A command builder whose reset raises an error the mixin falls back on."""

    def reset(self):
        """Raise as a builder that cannot start would."""
        raise TypeError("builder cannot start")


def unchecked(text):
    """Return a ShellCommand as from_dict makes it: its text is not checked."""
    return ShellCommand.from_dict({"command": text})


BLANKS = {
    "empty string": lambda: "",
    "blank string": lambda: "   ",
    "newline": lambda: "\n",
    "empty ShellCommand": lambda: unchecked(""),
    "blank ShellCommand": lambda: unchecked("  \n"),
}


@pytest.mark.parametrize("blank", BLANKS.values(), ids=BLANKS.keys())
@pytest.mark.parametrize("phase", ["compile", "post-run"])
def test_a_blank_command_is_left_out(blank, phase):
    processed = Host().phase_command_processed([blank(), "mkdir -p /a"], phase)

    assert [command["command"] for command in processed] == ["mkdir -p /a"]


@pytest.mark.parametrize("blank", BLANKS.values(), ids=BLANKS.keys())
def test_a_phase_of_blank_commands_is_empty(blank):
    assert Host().phase_command_processed([blank()], "compile") == []


@pytest.mark.parametrize("builder", [None, BrokenBuilder()], ids=["none", "broken"])
@pytest.mark.parametrize("text", ["sleep 10 &", "sleep 10;", "sleep 10 &&", "sleep 10"])
def test_the_fallback_keeps_a_commands_own_text(builder, text):
    host = Host()
    host.command_builder = builder

    processed = host.phase_command_processed([ShellCommand(text), text], "post-run")

    assert processed == [text, text]


@pytest.mark.parametrize("builder", [None, BrokenBuilder()], ids=["none", "broken"])
def test_the_fallback_leaves_out_blank_commands(builder):
    host = Host()
    host.command_builder = builder
    commands = [make() for make in BLANKS.values()]

    assert host.phase_command_processed([*commands, " ls "], "compile") == ["ls"]


def test_a_processed_command_has_an_environment_of_its_own():
    environment = {"A": "1"}
    command = ShellCommand("mkdir -p /a", CommandMetadata(environment=environment))

    [processed] = Host().phase_command_processed([command], "compile")
    processed["metadata"]["environment"]["B"] = "2"

    assert processed["metadata"]["environment"] == {"A": "1", "B": "2"}
    assert environment == {"A": "1"}


def test_a_command_without_an_environment_is_processed():
    command = ShellCommand("mkdir -p /a", CommandMetadata(environment=None))

    [processed] = Host().phase_command_processed([command], "compile")

    assert processed["metadata"]["environment"] == {}


@pytest.mark.parametrize("make", [str, ShellCommand], ids=["string", "ShellCommand"])
@pytest.mark.parametrize(
    ("text", "critical"),
    [
        ("ls", False),
        ("ls -l /a", False),
        ("ls\t-l", False),
        ("echo hi", False),
        ("lsmod | grep x", True),
        ("lsof -i", True),
        ("echoserver", True),
        ("/bin/ls x", True),
        ("utils --build", True),
        ("mkdir -p /a", True),
    ],
)
def test_only_ls_and_echo_may_fail_in_a_compile_phase(make, text, critical):
    for phase, expected in [
        ("compile", critical),
        ("pre-compile", critical),
        ("post-run", False),
    ]:
        [processed] = Host().phase_command_processed([make(text)], phase)
        assert processed["metadata"]["is_critical"] is expected, phase
