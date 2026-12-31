"""The Ivy tester's log lines hide a password or a token of its configuration.

A user can write a secret in the parameters of a tester's version or in its
environment. Many lines of the tester show these values, or the command that is
made of them, at every level from DEBUG to ERROR. They show them through
PANTHER's masks, and so does a line that shows what a container printed. The
command itself keeps the secret, and a line without one stays as it was.

The managers are built as ``panther run`` builds them, from PANTHER's shipped
QUIC example, without Docker.
"""

import logging
from types import SimpleNamespace

import pytest
from panther.core.utils.logger_factory import LoggerFactory

from .. import (
    ivy_analysis_mixin,
    ivy_command_mixin,
    ivy_network_resolution_mixin,
    panther_ivy,
)
from . import test_early_data_test_makes_two_connections as quic
from . import test_minip_tester_gets_its_versions_settings as shipped

pytestmark = quic.pytestmark

# Fixtures of the two modules: a QUIC client with settings of its own, and the
# tester of any shipped example.
isolated_environment = quic.isolated_environment
build_case = quic.build_case
build_tester = quic.build_tester
build_shipped = shipped.build_tester

LOGGER = f"{panther_ivy.__name__}.PantherIvyServiceManager"
MODULES = (
    ivy_analysis_mixin,
    ivy_command_mixin,
    ivy_network_resolution_mixin,
    panther_ivy,
)
PASSWORD = "pa55-hidden"
TOKEN = "t0k3n-hidden"
OPTION = f"1 --password {PASSWORD}"
SHOWN_OPTION = "1 --password=<MASKED>"
ADDRESS = "@{server_service:ip:decimal}"


class Recorder(logging.Handler):
    """Keep the level and the message of every record."""

    def __init__(self):
        """Start with no record."""
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        """Keep the record."""
        self.lines.append((record.levelname, record.getMessage()))


@pytest.fixture
def recorded():
    """Return the lines of the tester's manager, from before it is built."""
    # The factory clears a logger's handlers when it sets the logger up
    logger = LoggerFactory.get_logger(LOGGER)
    level, recorder = logger.level, Recorder()
    logger.setLevel(logging.DEBUG)
    logger.addHandler(recorder)
    yield recorder.lines
    logger.removeHandler(recorder)
    logger.setLevel(level)


def starting(lines, *starts):
    """Return the first line that starts with each text, without its level."""
    return [
        next((line for _, line in lines if line.startswith(start)), f"no line {start}")
        for start in starts
    ]


def assert_hidden(lines):
    """Check that no line holds one of the two secrets."""
    assert lines
    assert [line for line in lines if PASSWORD in line[1] or TOKEN in line[1]] == []


def settings_of(manager):
    """Return the version settings that a manager reads its parameters from."""
    return manager.service_config_to_test.implementation.version_config


def test_no_line_of_a_run_command_shows_a_secret(build_tester, recorded):
    """The secrets stand in a parameter's value, or under a name that tells it."""
    manager = build_tester(
        quic.ORDINARY,
        version_block={
            "parameters": {
                "seed": {"value": 5},
                "extra": {"value": f"{ADDRESS} --password {PASSWORD}"},
                "api_token": {"value": f"{ADDRESS}{TOKEN}"},
                "peer": {"value": f"{ADDRESS[:-1]} --password {PASSWORD}}}"},
            },
            "client": {"iversion": OPTION},
        },
        environment={"EXTRA_ARGS": f"--token {TOKEN}", "RUST_LOG": "debug"},
    )
    command = manager.generate_run_command()["command_args"]

    assert f"iversion={OPTION}" in command
    assert manager.environments["EXTRA_ARGS"] == f"--token {TOKEN}"
    assert_hidden(recorded)
    extra = f"{ADDRESS} --password=<MASKED>"
    resolved = "@{picoquic_server:ip:decimal} --password=<MASKED>"
    shown = [
        "Processing param extra: ",
        "  -> Set extra = ",
        "Resolving placeholders in extra: ",
        "Resolved extra: ",
        "Processing param api_token: ",
        "  -> Set api_token = ",
        "Resolving placeholders in api_token: ",
        "Resolved api_token: ",
        "Resolved placeholder: @{server_service:ip:decimal --",
        "Added Ivy environment variable EXTRA_ARGS=",
        "Added Ivy environment variable RUST_LOG=",
    ]
    assert starting(recorded, *shown) == [
        f"{shown[0]}{{'value': '{extra}'}} (type: <class 'dict'>)",
        f"{shown[1]}{extra}",
        f"{shown[2]}{extra}",
        f"{shown[3]}{extra} -> {resolved}",
        f"{shown[4]}<TOKEN> (type: <class 'dict'>)",
        f"{shown[5]}<TOKEN>",
        f"{shown[6]}<TOKEN>",
        f"{shown[7]}<TOKEN> -> <TOKEN>",
        f"{shown[8]}password=<MASKED> -> "
        "@{picoquic_server:ip:decimal --password=<MASKED>",
        f"{shown[9]}--token=<MASKED>",
        f"{shown[10]}debug",
    ]
    for start in (
        "Found version_config: ",
        "Extracting version parameters: ",
        "Client parameters: ",
        "Validating command arguments: ",
        "Generated command args from template: ",
        "Generated run command for ivy_client: ",
    ):
        [line] = starting(recorded, start)
        assert "--password=<MASKED>" in line


def test_a_tester_that_is_the_server_hides_a_secret_of_its_block(
    build_shipped, recorded
):
    """A server's command is made of the server's block of the version."""
    manager = build_shipped(shipped.QUIC_EXAMPLE, "server")
    settings_of(manager)["server"]["iversion"] = OPTION

    assert OPTION in manager.generate_run_command()["command_args"]
    assert_hidden(recorded)
    [line] = starting(recorded, "Server parameters: ")
    assert f"'iversion': '{SHOWN_OPTION}'" in line


def test_the_version_and_the_protocol_hide_a_secret(build_tester, recorded):
    """A model shows its own text, which can hold an option with its value."""
    manager = build_tester(quic.ORDINARY)
    config = manager.service_config_to_test
    config.implementation.version = OPTION
    config.protocol.version = OPTION
    manager.generate_run_command()

    assert_hidden(recorded)
    version, protocol = starting(
        recorded, "Version is: ", "Protocol config available: "
    )
    assert version == f"Version is: {SHOWN_OPTION}"
    assert "--password=<MASKED>" in protocol


def test_settings_without_parameters_hide_a_secret(build_tester, recorded):
    """This line is a WARNING, so a log at the usual level holds it too."""
    manager = build_tester(quic.ORDINARY)
    settings = settings_of(manager)
    parameters = settings.pop("parameters")
    settings["client"] = {
        **{name: value["value"] for name, value in parameters.items()},
        **settings["client"],
        "iversion": OPTION,
    }
    manager.generate_run_command()

    assert_hidden(recorded)
    [line] = [
        line
        for level, line in recorded
        if level == "WARNING" and line.startswith("No 'parameters' found")
    ]
    assert SHOWN_OPTION in line


def test_a_refused_command_hides_its_secrets(build_tester, recorded):
    """The two lines are ERRORs; the refused placeholder is quoted in the first."""
    broken = f"@{{a:b --token {TOKEN}}} & {OPTION}"
    manager = build_tester(quic.ORDINARY)
    settings_of(manager)["client"]["iversion"] = broken
    with pytest.raises(ValueError, match="arguments are invalid"):
        manager.generate_ivy_deployment_commands()

    assert_hidden(recorded)
    errors = [line for level, line in recorded if level == "ERROR"]
    assert errors[0].startswith("Command validation failed: Contains malformed ")
    assert "--token=<MASKED>" in errors[0]
    assert errors[1].startswith("Generated command: ")
    assert f"& {SHOWN_OPTION}" in errors[1]
    [decoded] = starting(recorded, "Decoded HTML entities in command: ")
    assert f"& {SHOWN_OPTION}" in decoded


def test_an_error_that_quotes_a_command_hides_its_secret(
    build_tester, recorded, monkeypatch
):
    """The two lines are ERRORs; the exception itself keeps its text."""
    manager = build_tester(quic.ORDINARY)

    def refuse(*_):
        raise ValueError(f"cannot read ./tester {OPTION}")

    monkeypatch.setattr(manager.template_renderer, "render_template", refuse)
    monkeypatch.setattr(manager, "phase_command_processed", refuse)
    for make in (
        manager.generate_ivy_deployment_commands,
        manager.generate_ivy_compile_commands,
    ):
        with pytest.raises(ValueError, match=PASSWORD):
            make()

    assert_hidden(recorded)
    assert [line for level, line in recorded if level == "ERROR"] == [
        f"Failed to generate {phase} commands: cannot read ./tester {SHOWN_OPTION}"
        for phase in ("deployment", "compile")
    ]


def test_the_services_that_a_tester_can_test_hide_a_secret(build_tester, recorded):
    """Each service is shown whole, with the command that it was given."""
    manager = build_tester(quic.ORDINARY)
    service = {"service_name": "iut", "type": "iut", "command": OPTION}
    manager.global_config = SimpleNamespace(services={"iut": service})
    # The configuration that the tester was built from
    object.__setattr__(manager.service_config_to_test, "targets", [service])
    names = manager.get_network_placeholder_summary()["service_targets"]

    assert names.count("iut") == 1
    assert_hidden(recorded)
    lines = [
        line
        for _, line in recorded
        if line.startswith(("Using _original_service_config targets: [{", "Using glob"))
    ]
    assert len(lines) == 2
    assert all(SHOWN_OPTION in line for line in lines)


def test_what_a_container_printed_is_shown_without_its_secrets(
    build_tester, recorded, tmp_path
):
    """The number is longer than Python turns into an integer, so it is logged."""
    file = tmp_path / "stdout.txt"
    file.write_text(f"exit code: {'1' * 5000} --password {PASSWORD}\n")
    collected = {
        "runtime_stdout_ivy_client": {"DockerComposeEnvironment": str(file)},
        "note": f"API_TOKEN={TOKEN}",
    }
    manager = build_tester(quic.ORDINARY)
    manager.test_case = SimpleNamespace(test_experiment_dir=tmp_path)
    manager.analyze_outputs_with_data(collected)

    assert_hidden(recorded)
    outputs, number = starting(
        recorded, "Collected outputs: ", "Could not extract exit code from: "
    )
    assert str(file) in outputs
    assert "'note': 'API_TOKEN=<TOKEN>" in outputs
    assert number.endswith("1 --password=<MASKED>'")


def test_lines_without_a_secret_show_every_value(build_tester, recorded):
    """The shipped settings hold none, and a text with the word key is ordinary."""
    note = "one key per path"
    manager = build_tester(quic.ORDINARY, parameters={"seed": 5, "note": note})
    command = manager.generate_run_command()
    config = manager.service_config_to_test
    settings = config.implementation.version_config

    assert note in str(settings["parameters"]["note"])
    lines = [line for _, line in recorded]
    for name, data in settings["parameters"].items():
        value = data["value"] if isinstance(data, dict) else data
        assert f"Processing param {name}: {data} (type: {type(data)})" in lines
        assert f"  -> Set {name} = {value}" in lines
    for line in (
        f"Found version_config: {type(settings)} - {settings}",
        f"Extracting version parameters: {settings['parameters']}",
        f"Version is: {config.implementation.version}",
        f"Client parameters: {settings['client']}",
        f"Protocol config available: {config.protocol}",
        f"Generated command args from template: {command['command_args']}",
        f"Generated run command for ivy_client: {command['command_binary']} "
        f"with args {command['command_args']}",
    ):
        assert line in lines


@pytest.mark.parametrize("role", ["server", "client"])
def test_nothing_is_masked_for_a_line_that_is_not_logged(
    build_shipped, recorded, monkeypatch, role
):
    """The masks read whole configurations, so a level above DEBUG skips them."""
    manager = build_shipped(shipped.QUIC_EXAMPLE, role)
    settings_of(manager)[role]["iversion"] = "1 &amp; 2"
    service = {"service_name": "iut", "type": "iut"}
    manager.global_config = SimpleNamespace(services={"iut": service})
    object.__setattr__(manager.service_config_to_test, "targets", [service])

    def refuse(*_, **__):
        raise AssertionError("a mask was worked out for a line that is not logged")

    for module in MODULES:
        for name in ("masked_command_text", "masked_commands", "masked_output"):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, refuse)
    manager.logger.setLevel(logging.INFO)
    manager.generate_run_command()
    manager._load_version_environment_variables()
    manager.get_network_placeholder_summary()
    manager.analyze_outputs_with_data({"note": "text"})

    assert {level for level, _ in recorded} >= {"INFO"}
