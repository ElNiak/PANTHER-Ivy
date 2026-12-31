"""A QUIC tester gets the seed that the user sets, or a new one for each run.

With a seed of 0, as in the shipped version files, or none at all, PANTHER picks
a number, gives it to the tester and logs it, so that the user can set it later.
The configuration keeps what the user wrote. A seed that is set but is no whole
number that the tester can take is passed on with a warning. The managers are
built as ``panther run`` builds them, from PANTHER's shipped examples, without
Docker.
"""

import logging
import re

import pytest

from .. import _shared
from . import test_early_data_test_makes_two_connections as quic
from . import test_minip_tester_gets_its_versions_settings as shipped

pytestmark = quic.pytestmark

# Fixtures of the two modules: a QUIC tester with settings of its own, and the
# tester of any shipped example.
isolated_environment = quic.isolated_environment
build_case = quic.build_case
build_tester = quic.build_tester
build_shipped = shipped.build_tester

LARGEST = 2**31 - 1


class Recorder(logging.Handler):
    """Keep the message of every record of one level that speaks of a seed."""

    def __init__(self, level):
        """Start with no message."""
        super().__init__(level)
        self.messages = []

    def emit(self, record):
        """Keep the record's message."""
        if record.levelno == self.level and "seed" in record.getMessage():
            self.messages.append(record.getMessage())


@pytest.fixture
def record():
    """Return a function that starts to record a manager's seed messages."""
    attached = []

    def start(manager, level=logging.INFO):
        """Return the list that the manager's messages of one level go to."""
        recorder = Recorder(level)
        attached.append((manager.logger, manager.logger.level, recorder))
        manager.logger.setLevel(logging.DEBUG)
        manager.logger.addHandler(recorder)
        return recorder.messages

    yield start
    for logger, level, recorder in attached:
        logger.removeHandler(recorder)
        logger.setLevel(level)


def seeds(arguments):
    """Return the value of every ``seed=`` option of a command."""
    return re.findall(r"(?:^|\s)seed=(\S*)", arguments)


def seed_of(manager):
    """Return the one seed of a manager's run command."""
    [seed] = seeds(manager.generate_run_command()["command_args"])
    return seed


@pytest.mark.parametrize("version", ["rfc9000", "draft29"])
def test_the_shipped_seed_gives_a_new_number_that_is_logged(
    build_tester, record, version
):
    manager = build_tester(quic.ORDINARY, version=version)
    messages = record(manager)
    seed = seed_of(manager)

    assert 1 <= int(seed) <= LARGEST
    [message] = messages
    assert f"the new random seed {seed}," in message
    assert "'ivy_client'" in message
    assert message.endswith("version: {parameters: {seed: %s}}" % seed)


@pytest.mark.parametrize(
    "unset", [0, "0", " 0 ", "", None, {"value": 0}, {"value": "0"}]
)
def test_every_way_to_set_no_seed_gives_a_new_number(build_tester, record, unset):
    manager = build_tester(quic.ORDINARY, parameters={"seed": unset})
    messages = record(manager)

    assert int(seed_of(manager)) >= 1
    assert len(messages) == 1


def test_a_test_of_the_attack_model_gives_a_new_number(build_tester, record):
    implementation = {
        "name": "panther_ivy",
        "type": "testers",
        "test": quic.ORDINARY,
        "use_system_models": True,
    }
    manager = build_tester(quic.ORDINARY, implementation=implementation)
    messages = record(manager)

    assert manager.env_protocol_model_path.endswith("/apt/apt_protocols/quic")
    assert int(seed_of(manager)) >= 1
    assert len(messages) == 1


def test_a_version_without_a_seed_gives_a_new_number(build_tester, record):
    manager = build_tester(quic.ORDINARY)
    settings = manager.service_config_to_test.implementation.version_config
    del settings["parameters"]["seed"]
    messages = record(manager)

    assert int(seed_of(manager)) >= 1
    assert len(messages) == 1


@pytest.mark.parametrize(
    "seed",
    [
        1,
        1234567,
        LARGEST,
        "42",
        {"value": 5},
        pytest.param("0" * 5000 + "5", id="5000-zeros-and-5"),
    ],
)
def test_a_seed_that_is_set_reaches_the_tester_as_it_is(build_tester, record, seed):
    manager = build_tester(quic.ORDINARY, parameters={"seed": seed})
    messages = record(manager)
    warnings = record(manager, logging.WARNING)

    written = seed["value"] if isinstance(seed, dict) else seed
    assert seed_of(manager) == str(written)
    assert messages == warnings == []


@pytest.mark.parametrize(
    "seed",
    [
        "00",
        "0.0",
        "-0",
        "null",
        "abc",
        -5,
        5.7,
        "0x10",
        LARGEST + 1,
        # Python makes no number of a text of more than 4300 digits
        pytest.param("9" * 5000, id="5000-digits"),
    ],
)
def test_a_seed_that_is_no_number_for_the_tester_is_passed_on_with_one_warning(
    build_tester, record, seed
):
    manager = build_tester(quic.ORDINARY, parameters={"seed": seed})
    messages = record(manager)
    warnings = record(manager, logging.WARNING)

    assert seed_of(manager) == seed_of(manager) == str(seed)
    assert messages == []
    [warning] = warnings
    assert "'ivy_client'" in warning and f"'{seed}'" in warning
    assert "no number as 0" in warning and "the same draws" in warning


def test_no_warning_for_a_seed_that_a_replaced_command_does_not_use(
    build_tester, record
):
    manager = build_tester(
        quic.ORDINARY, parameters={"seed": "abc"}, command_override="./my_tester"
    )
    warnings = record(manager, logging.WARNING)
    manager.generate_run_command()

    assert warnings == []


@pytest.mark.parametrize(
    ("version", "place"),
    [
        ({"parameters": {"seed": 0}}, "parameters"),
        # The tester's role is client; its block goes before the parameters
        ({"client": {"seed": 0}}, "client"),
        ({"parameters": {"seed": 5}, "client": {"seed": 0}}, "client"),
        ({"parameters": {"seed": 5}, "client": {"seed": None}}, "client"),
        ({"server": {"seed": 0}}, "parameters"),
    ],
    ids=["parameters", "role", "role-first", "empty-role-first", "other-role"],
)
def test_the_logged_line_repeats_the_seed_when_it_is_set(
    build_tester, record, version, place
):
    """The setting that the message names is the one that counts."""
    manager = build_tester(quic.ORDINARY, version_block=version)
    messages = record(manager)
    seed = seed_of(manager)
    block = quic.yaml.safe_load(messages[0].split("configuration: ")[1])

    assert block == {"version": {place: {"seed": int(seed)}}}
    followed = {**version, **block["version"]}
    assert seed_of(build_tester(quic.ORDINARY, version_block=followed)) == seed


def test_a_picked_number_is_never_0_and_fits_the_testers_int(monkeypatch):
    for drawn, seed in ((lambda count: 0, 1), (lambda count: count - 1, LARGEST)):
        monkeypatch.setattr(_shared.secrets, "randbelow", drawn)
        assert _shared.pick_seed() == seed


def test_two_runs_get_two_numbers(build_tester):
    first = seed_of(build_tester(quic.ORDINARY))
    second = seed_of(build_tester(quic.ORDINARY))

    assert first != second


def test_one_run_keeps_one_number_wherever_the_command_is_made(build_tester, record):
    manager = build_tester(quic.ORDINARY)
    messages = record(manager)
    commands = [
        manager.generate_run_command()["command_args"],
        manager.generate_run_command()["command_args"],
        manager.generate_deployment_commands(),
        manager.run_cmd["run_cmd"]["command_args"],
    ]

    [seed] = {seed for command in commands for seed in seeds(command)}
    assert [len(seeds(command)) for command in commands] == [1, 1, 1, 1]
    assert int(seed) >= 1
    assert len(messages) == 1


@pytest.mark.parametrize("seed", [0, 77])
def test_both_connections_of_an_early_data_test_get_one_seed(
    build_tester, record, seed
):
    manager = build_tester(quic.SECOND, parameters={"seed": seed})
    messages = record(manager)
    first, second = seeds(manager.generate_run_command()["command_args"])

    assert first == second
    assert (first == "77") if seed else (int(first) >= 1)
    assert len(messages) == (0 if seed else 1)


def test_the_configuration_keeps_what_the_user_wrote(build_tester):
    manager = build_tester(quic.ORDINARY)
    config = manager.service_config_to_test
    before = config.model_dump()
    assert int(seed_of(manager)) >= 1

    assert config.model_dump() == before
    assert config.implementation.version_config["parameters"]["seed"]["value"] == 0


def test_no_seed_is_logged_for_a_command_that_the_user_replaces(build_tester, record):
    manager = build_tester(quic.ORDINARY, command_override="./my_tester seed=3")
    messages = record(manager)
    manager.generate_run_command()

    assert messages == []


@pytest.mark.parametrize(
    "service",
    [
        {},
        {"parameters": {"seed": 5}},
        {"use_system_models": True},
        {"command_override": "./my_tester seed=3"},
    ],
    ids=["picked", "set", "attack-model", "replaced-command"],
)
def test_a_quic_tester_asks_for_the_next_seed_at_each_start(build_tester, service):
    """PANTHER's iterations environment reads this name, with a default of False."""
    assert build_tester(quic.ORDINARY, **service).seed_counts_up_per_start is True


@pytest.mark.parametrize("example", ["MINIP_EXAMPLE", "BGP_EXAMPLE"])
def test_another_protocols_tester_does_not_ask_for_it(build_shipped, example):
    manager = build_shipped(getattr(shipped, example), "client")

    assert manager.seed_counts_up_per_start is False


@pytest.mark.parametrize("role", ["server", "client"])
def test_a_minip_tester_keeps_its_seed_of_0(build_shipped, record, role):
    manager = build_shipped(shipped.MINIP_EXAMPLE, role)
    messages = record(manager)
    warnings = record(manager, logging.WARNING)

    assert seed_of(manager) == "0"
    assert messages == warnings == []


def test_a_minip_testers_seed_is_passed_on_without_a_warning(build_shipped, record):
    manager = build_shipped(shipped.MINIP_EXAMPLE, "client")
    settings = manager.service_config_to_test.implementation.version_config
    settings["parameters"]["seed"]["value"] = "abc"
    messages = record(manager)
    warnings = record(manager, logging.WARNING)

    assert seed_of(manager) == "abc"
    assert messages == warnings == []


def test_a_bgp_tester_still_gets_no_seed(build_shipped, record):
    manager = build_shipped(shipped.BGP_EXAMPLE, "client")
    messages = record(manager)

    assert seeds(manager.generate_run_command()["command_args"]) == []
    assert messages == []
