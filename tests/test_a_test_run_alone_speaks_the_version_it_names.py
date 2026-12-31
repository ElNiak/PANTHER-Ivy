"""A test that runs without an experiment speaks the QUIC version it is given.

``panther ivy run-test`` and ``panther ivy test`` take a version. For a QUIC test
its file gives the option ``iversion`` and the variables INITIAL_VERSION and
TEST_ALPN, the same as an experiment gives. Without a version the command holds
none of the three. A version that has no file stops everything, and a MiniP or a
BGP test takes nothing from its version. No tester is compiled or run here.
"""

import os
import re
from dataclasses import replace
from pathlib import Path

import pytest

from .. import config_schema
from ..api.compiler import generate_compile_commands
from ..api.discovery import detect_from_path
from ..api.runner import generate_test_commands
from ..config_schema import VERSION_CONFIGS_DIR, PantherIvyConfig
from . import test_quic_draft29_version_file_tests_draft_29 as experiment

pytestmark = pytest.mark.unit

# Fixtures of that module: the shipped example's Ivy tester of either role, built
# as an experiment builds it
isolated_environment = experiment.isolated_environment
build_shipped = experiment.build_shipped
build_role = experiment.build_role

MODELS = VERSION_CONFIGS_DIR.parent / "protocol-testing"
QUIC = "quic/quic_tests"
ATTACK = "apt/apt_protocols/quic/quic_tests"
SERVER_TEST = f"{QUIC}/server_tests/quic_server_test_stream"
CLIENT_TEST = f"{QUIC}/client_tests/quic_client_test_max"
MINIP_TEST = "minip/minip_tests/client_tests/ping_client_test"
BGP_TEST = "bgp/bgp_tests/speaker_tests/bgp_speaker_test_accept"
# Every shipped version, read from the folder: (protocol, version)
SHIPPED = sorted(
    (file.parent.name, file.stem) for file in VERSION_CONFIGS_DIR.glob("*/*.yaml")
)
QUIC_VERSIONS = [version for protocol, version in SHIPPED if protocol == "quic"]
OTHERS = [
    ({"minip": MINIP_TEST, "bgp": BGP_TEST}[protocol], protocol, version)
    for protocol, version in SHIPPED
    if protocol != "quic"
]
VARIABLES = ("INITIAL_VERSION", "TEST_ALPN")


def commands(test, version=None, **settings):
    """Return the commands of a test, by its path below the models."""
    settings.setdefault("seed", 7)
    return generate_test_commands(
        Path("protocol-testing") / f"{test}.ivy",
        version=version,
        base_path="/models",
        **settings,
    )


def run_phase(test, version=None, **settings):
    """Return the run phase of a test: its one command, and its environment."""
    run = commands(test, version, **settings).run_commands
    [command] = run.commands
    return command, run.environment


@pytest.mark.skipif(
    not experiment.quic.QUIC_EXAMPLE.is_file(),
    reason="this PANTHER is installed without its experiment-config folder",
)
@pytest.mark.parametrize(
    ("test", "role"), [(SERVER_TEST, "client"), (CLIENT_TEST, "server")]
)
@pytest.mark.parametrize("version", QUIC_VERSIONS)
def test_it_gets_what_an_experiment_gives(build_role, test, role, version):
    """The tester is the client in a test of a server, and the other way round."""
    manager = build_role(role, version)
    given = experiment.options(manager.generate_run_command()["command_args"])
    command, environment = run_phase(test, version)

    assert experiment.options(command) == {"iversion": given["iversion"], "seed": "7"}
    assert environment == {name: manager.environments[name] for name in VARIABLES}


def test_draft29_is_asked_for_in_the_run_and_not_in_the_compile():
    """The three values as text, once: the other tests read them from the file."""
    drafted, plain = commands(SERVER_TEST, "draft29"), commands(SERVER_TEST)

    [command] = drafted.run_commands.commands
    assert command == "./quic_server_test_stream iversion=29 seed=7"
    assert drafted.run_commands.environment == {
        "INITIAL_VERSION": "29",
        "TEST_ALPN": "hq-29",
    }
    assert drafted.compile == plain.compile


@pytest.mark.parametrize("version", [None, ""])
@pytest.mark.parametrize(
    "test",
    [SERVER_TEST, CLIENT_TEST, SERVER_TEST.replace(QUIC, ATTACK), MINIP_TEST, BGP_TEST],
)
def test_without_a_version_nothing_is_added(test, version, capsys):
    """The command holds the test and its seed, the environment nothing."""
    assert run_phase(test, version) == (f"./{Path(test).name} seed=7", {})
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("protocol", ["quic", "QUIC"])
def test_a_protocol_that_is_named_is_quic_in_any_case(protocol):
    """Its version is not dropped as that of another protocol."""
    command, _ = run_phase(SERVER_TEST, "draft29", protocol=protocol)

    assert experiment.options(command)["iversion"] == "29"


def test_the_attack_models_test_takes_the_version_too():
    """Its path names QUIC, whose version file it is given."""
    assert run_phase(SERVER_TEST.replace(QUIC, ATTACK), "draft29") == run_phase(
        SERVER_TEST, "draft29"
    )


def test_the_other_options_and_the_build_mode_stay():
    """The version comes beside them, and the build mode reaches both phases."""
    command, environment = run_phase(
        SERVER_TEST,
        "rfc9000",
        iterations=3,
        target_addr="1",
        build_mode="rel-lto",
    )

    assert experiment.options(command) == {
        "iversion": "1",
        "seed": "7",
        "server_addr": "1",
        "iters": "3",
    }
    assert environment == {
        "BUILD_MODE": "rel-lto",
        "Z3_BUILD_MODE": "rel-lto",
        "INITIAL_VERSION": "1",
        "TEST_ALPN": "hq-interop",
    }


def test_the_picked_seed_is_still_named(capsys):
    """A QUIC test without a seed names the one it draws, on stderr alone."""
    command, _ = run_phase(SERVER_TEST, "draft29", seed=None)
    seed = experiment.options(command)["seed"]

    assert capsys.readouterr() == (
        "",
        f"quic_server_test_stream runs with the new random seed {seed}\n",
    )


@pytest.fixture
def version_file(tmp_path, monkeypatch):
    """Return a function that writes a version file ``mine``, the only one."""

    def write(protocol, text):
        """Write the file in that protocol's folder."""
        folder = tmp_path / "version_configs" / protocol
        folder.mkdir(parents=True)
        folder.joinpath("mine.yaml").write_text(text)
        monkeypatch.setattr(config_schema, "VERSION_CONFIGS_DIR", folder.parent)

    return write


BOTH_VARIABLES = "env: {INITIAL_VERSION: 5, TEST_ALPN: mine}\n"


def test_the_block_of_the_testers_role_goes_before_the_parameters(version_file):
    """As in an experiment: a client's block does not touch an Ivy server."""
    version_file(
        "quic",
        "parameters: {iversion: {value: 28}}\nserver: {iversion: 29}\n"
        f"{BOTH_VARIABLES}",
    )

    assert "iversion=29 " in run_phase(CLIENT_TEST, "mine")[0]
    command, environment = run_phase(SERVER_TEST, "mine")
    assert "iversion=28 " in command
    # A variable's value is text, whatever the file holds
    assert environment == {"INITIAL_VERSION": "5", "TEST_ALPN": "mine"}


def test_a_test_without_a_role_in_its_name_is_run_by_a_client(version_file):
    """The tester is a server for a test of a client only."""
    version_file(
        "quic",
        f"client: {{iversion: 28}}\nserver: {{iversion: 29}}\n{BOTH_VARIABLES}",
    )

    assert "iversion=28 " in run_phase(f"{QUIC}/quic_test_x", "mine")[0]


@pytest.mark.parametrize("where", ["client", "parameters"])
def test_a_value_in_a_block_of_its_own_is_taken_out(version_file, where):
    """Both places may hold ``{value: N}``, and the command gets the number."""
    version_file("quic", f"{where}: {{iversion: {{value: 29}}}}\n{BOTH_VARIABLES}")

    assert run_phase(SERVER_TEST, "mine")[0].split()[1] == "iversion=29"


@pytest.mark.parametrize("protocol", ["quic", "minip"])
@pytest.mark.parametrize(
    "text",
    ["parameters: {iversion: 1\n", "- a list\n", "just text\n", "client: [1]\n"],
    ids=["no-yaml", "list", "text", "wrong-type"],
)
def test_a_file_that_is_no_version_is_refused(version_file, protocol, text):
    """The refusal is one line that names the version, whatever is wrong."""
    version_file(protocol, text)

    with pytest.raises(ValueError) as refused:
        commands({"quic": SERVER_TEST, "minip": MINIP_TEST}[protocol], "mine")
    message = str(refused.value)
    assert message.startswith(
        "version 'mine': panther_ivy cannot read its version file for protocol "
        f"{protocol}: "
    )
    assert "\n" not in message


@pytest.mark.parametrize(
    "kind",
    [
        pytest.param(
            "locked",
            marks=pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file"),
        ),
        "folder",
        "broken-link",
    ],
)
def test_a_file_that_cannot_be_opened_is_refused(version_file, kind):
    """It is listed, so its name is known, and the refusal is the same line."""
    version_file("quic", BOTH_VARIABLES)
    file = config_schema.VERSION_CONFIGS_DIR / "quic/mine.yaml"
    if kind == "locked":
        file.chmod(0)
    else:
        file.unlink()
        file.mkdir() if kind == "folder" else file.symlink_to("nowhere.yaml")

    with pytest.raises(ValueError) as refused:
        commands(SERVER_TEST, "mine")
    message = str(refused.value)
    assert message.startswith(
        "version 'mine': panther_ivy cannot read its version file for protocol quic: "
    )
    assert "\n" not in message


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("commit: x\n", "iversion, INITIAL_VERSION, TEST_ALPN"),
        (BOTH_VARIABLES, "iversion"),
        ("parameters: {iversion: 1}\nenv: {TEST_ALPN: x}\n", "INITIAL_VERSION"),
        ("parameters: {iversion: 1}\nenv: {INITIAL_VERSION: 1}\n", "TEST_ALPN"),
        (f"parameters: {{iversion: ''}}\n{BOTH_VARIABLES}", "iversion"),
        (f"parameters: {{iversion: {{value: [1]}}}}\n{BOTH_VARIABLES}", "iversion"),
        (
            "parameters: {iversion: 1}\nenv: {INITIAL_VERSION: 1, TEST_ALPN: ''}\n",
            "TEST_ALPN",
        ),
    ],
)
def test_a_quic_file_that_lacks_a_value_is_refused(version_file, text, missing):
    """Another version would run in silence: the refusal names what is not set."""
    version_file("quic", text)

    with pytest.raises(ValueError) as refused:
        commands(SERVER_TEST, "mine")
    assert str(refused.value) == (
        "version 'mine': panther_ivy's version file for protocol quic does not set "
        f"{missing}"
    )


@pytest.mark.parametrize(
    ("test", "protocol", "version", "known"),
    [
        (SERVER_TEST, "quic", "draft28", "draft29, rfc9000"),
        (SERVER_TEST, "quic", "rfc4271", "draft29, rfc9000"),
        # Paths of files that are there, and a name that a Mac's disk finds
        (SERVER_TEST, "quic", "../bgp/rfc4271", "draft29, rfc9000"),
        (SERVER_TEST, "quic", "./draft29", "draft29, rfc9000"),
        (SERVER_TEST, "quic", "RFC9000", "draft29, rfc9000"),
        (BGP_TEST, "bgp", "../quic/rfc9000", "rfc4271"),
        (BGP_TEST, "bgp", "rfc9000", "rfc4271"),
        (MINIP_TEST, "minip", "x", "fail, flaky, functional, random, vulnerable"),
        ("coap/coap_tests/coap_server_test_x", "coap", "rfc7252", "none"),
    ],
)
def test_a_version_without_a_file_is_refused(test, protocol, version, known, capsys):
    """The refusal names both, and the versions there are; no seed is drawn."""
    with pytest.raises(ValueError) as refused:
        commands(test, version, seed=None)
    assert str(refused.value) == (
        f"version {version!r}: panther_ivy has no version file of that name for "
        f"protocol {protocol}; it has: {known}"
    )
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("test", "protocol", "version"), OTHERS)
def test_a_test_of_another_protocol_runs_as_without_a_version(
    test, protocol, version, capsys
):
    """Its version is accepted, and a note says that it changes nothing.

    The note is in the result and on stderr. A MiniP file holds an ``iversion``,
    which no MiniP tester has as an option.
    """
    note = (
        f"{Path(test).name} runs as it does without a version: a test of {protocol} "
        f"that runs alone takes nothing from the version {version}"
    )

    assert commands(test).version_note == ""
    assert commands(test, version) == replace(commands(test), version_note=note)
    assert capsys.readouterr() == ("", f"{note}\n")


@pytest.mark.parametrize("version", ["rfc9000", "draft29", "no-such-version"])
def test_the_compile_is_the_same_for_every_version(version):
    """The option of ``panther ivy compile`` names the output only."""
    file = Path("protocol-testing") / f"{SERVER_TEST}.ivy"

    assert generate_compile_commands(
        file, version=version, base_path="/models"
    ) == generate_compile_commands(file, base_path="/models")


@pytest.mark.parametrize(
    ("test", "default"),
    [(SERVER_TEST, "rfc9000"), (BGP_TEST, "rfc4271"), (MINIP_TEST, "fail")],
)
def test_the_configuration_and_the_command_have_one_default(test, default):
    """What the command's output names is what the tester's configuration loads."""
    found = detect_from_path(Path("protocol-testing") / f"{test}.ivy")
    loaded = PantherIvyConfig.load_version(protocol_name=str(found["protocol"]))

    assert (found["version"], loaded.version) == (default, default)


@pytest.mark.parametrize("suffix", ["ivy", "md"])
@pytest.mark.parametrize("test", ["retry", "retry_notoken", "retry_futur"])
@pytest.mark.parametrize("model", [QUIC, ATTACK])
def test_a_clients_retry_test_accepts_the_version_it_runs(model, test, suffix):
    """A client of draft 29 sends 0xff00001d, not version 1's number.

    The source is read, not run. The check is the one that the ordinary behaviour
    of the tester makes, 0xfaceb002 included.
    """
    file = MODELS / model / "client_tests" / f"quic_client_test_{test}.{suffix}"
    received = file.read_text().split("if _generating {")[1].split("else {")[1]
    [accepted] = re.findall(r"require pkt\.long -> \((.*)\);", received)

    assert accepted == "pkt.pversion = initial_version | pkt.pversion = 0xfaceb002"
