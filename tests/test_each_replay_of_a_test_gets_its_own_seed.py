"""Each replay of a repeated test gives its Ivy tester another seed.

A test with ``iterations`` above 1 runs again as a whole. PANTHER copies its
configuration for each replay and calls ``prepare_replay`` on the services of the
copy. The tester's configuration then sets the replay's own seed where the run
command reads it: a seed that is set counts up from the first replay, and without
one each replay gets a new number. This holds for every protocol.

The managers are built as ``panther run`` builds them, from PANTHER's shipped
examples, without Docker. A test that runs once must keep the command it had.
"""

import re
from pathlib import Path

import pytest
import yaml
from panther.core.template.template_renderer import ServiceTemplateRenderer

from .. import config_schema
from . import test_early_data_test_makes_two_connections as quic
from . import test_minip_tester_gets_its_versions_settings as shipped
from . import test_quic_tester_gets_a_new_seed_for_each_run as single

pytestmark = quic.pytestmark

isolated_environment = quic.isolated_environment
build_case = quic.build_case
build_tester = quic.build_tester
build_shipped = shipped.build_tester
record = single.record
seeds, seed_of, LARGEST = single.seeds, single.seed_of, single.LARGEST
LOADER = quic.ConfigurationManager

EXAMPLES = {
    "quic": shipped.QUIC_EXAMPLE,
    "minip": shipped.MINIP_EXAMPLE,
    "bgp": shipped.BGP_EXAMPLE,
}
CASES = [("quic", "server"), ("quic", "client"), ("minip", "server")]
CASES += [("minip", "client"), ("bgp", "client")]

# The arguments of the shipped examples' testers when their test runs once. For
# MiniP, without its addresses, which its version files choose, and without a
# redirection at the end, which is no argument
ONCE = {
    ("quic", "server"): (
        "seed=7 the_cid=1 server_port=4443 iversion=1 "
        "server_addr=@{ivy_server:ip:decimal}"
    ),
    ("quic", "client"): (
        "seed=7 the_cid=1 server_port=4443 iversion=1 "
        "server_addr=@{picoquic_server:ip:decimal} server_cid=10 client_port=4997 "
        "client_port_alt=4444 client_addr=@{ivy_client:ip:decimal}"
    ),
    ("minip", "server"): "seed=7 server_port=4443 server_addr=",
    ("minip", "client"): (
        "seed=7 server_port=4443 server_addr= client_port=4997 client_addr="
    ),
    ("bgp", "client"): (
        "speaker_b_addr=@{ivy_tester:ip:hex} speaker_b_id=@{ivy_tester:ip:hex} "
        "speaker_b_as=1 speaker_c_addr=@{ivy_tester:ip[bgp_c]:hex} "
        "speaker_c_id=@{ivy_tester:ip[bgp_c]:hex} speaker_c_as=1 "
        "speaker_impl_addr=@{frr_server:ip:hex} "
        "speaker_impl_id=@{frr_server:ip:hex} speaker_impl_as=2"
    ),
}


def ivy_tester(services):
    """Return the Ivy tester among the services of a loaded test."""
    [service] = [
        service
        for service in services.values()
        if service.implementation.name == "panther_ivy"
    ]
    return service


@pytest.fixture
def replay(monkeypatch):
    """Return a function that makes the builders build one replay of their test."""

    def choose(number, count=3, version=None):
        """Choose which replay, and the tester's ``version`` block."""

        class Loader(LOADER):
            """Load the test, and prepare it as TestConfig.replays does."""

            def load_full_config(self, path):
                """Load the file, with the version block written into it."""
                if version is not None:
                    file = Path(path)
                    config = yaml.safe_load(file.read_text())
                    for service in config["tests"][0]["services"].values():
                        if service["implementation"]["name"] == "panther_ivy":
                            service["version"] = version
                    file.write_text(yaml.safe_dump(config))
                loaded = super().load_full_config(path)
                if count > 1:
                    ivy_tester(loaded[1].tests[0].services).prepare_replay(number)
                return loaded

        for module in (quic, shipped):
            monkeypatch.setattr(module, "ConfigurationManager", Loader)
            host = module.CaseHost
            monkeypatch.setattr(host, "replay_number", number, raising=False)
            monkeypatch.setattr(host, "replay_count", count, raising=False)

    return choose


def seed_block(seed):
    """Return a version block that sets a seed."""
    return {"parameters": {"seed": seed}}


@pytest.mark.parametrize(("protocol", "role"), CASES)
def test_a_seed_that_is_set_counts_up_from_the_first_replay(
    build_shipped, replay, record, protocol, role
):
    for number, seed in ((1, "41"), (2, "42"), (3, "43")):
        replay(number, version=seed_block(41))
        manager = build_shipped(EXAMPLES[protocol], role)
        messages = record(manager)

        assert seed_of(manager) == seed_of(manager) == seed
        [message] = messages
        assert f"the random seed {seed} in replay {number} of 3." in message
        assert message.endswith("version: {parameters: {seed: %s}}" % seed)


@pytest.mark.parametrize(("protocol", "role"), CASES)
def test_without_a_seed_each_replay_gets_a_new_number(
    build_shipped, replay, record, protocol, role
):
    """MiniP's version files set 0, BGP's set none."""
    drawn = []
    for number in (1, 2):
        replay(number)
        manager = build_shipped(EXAMPLES[protocol], role)
        messages = record(manager)
        drawn.append(seed_of(manager))
        [message] = messages
        assert f"the random seed {drawn[-1]} in replay {number} of 3." in message

    assert drawn[0] != drawn[1]
    assert all(1 <= int(seed) <= LARGEST for seed in drawn)


@pytest.mark.parametrize(
    ("seed", "number", "expected"),
    [
        ("41", 1, "41"),
        ("41", 3, "43"),
        ("0041", 1, "0041"),
        ("0041", 2, "42"),
        ({"value": "41"}, 2, "42"),
        ({"value": 41, "description": "mine"}, 2, "42"),
        (LARGEST - 1, 2, str(LARGEST)),
        (LARGEST, 1, str(LARGEST)),
        (LARGEST, 2, "1"),
        (str(LARGEST), 3, "2"),
        (LARGEST, 1000, "999"),
        pytest.param("0" * 5000 + "5", 2, "6", id="5000-zeros-and-5"),
    ],
)
def test_the_next_seed_is_a_number_that_the_tester_can_take(
    build_shipped, replay, seed, number, expected
):
    replay(number, count=1000, version=seed_block(seed))

    assert seed_of(build_shipped(shipped.MINIP_EXAMPLE, "client")) == expected


@pytest.mark.parametrize(("protocol", "role"), CASES)
@pytest.mark.parametrize("seed", ["abc", -5, LARGEST + 1])
def test_a_seed_that_is_no_number_stays_the_same_with_a_warning(
    build_shipped, replay, record, protocol, role, seed
):
    replay(2, version=seed_block(seed))
    manager = build_shipped(EXAMPLES[protocol], role)
    messages = record(manager)
    warnings = record(manager, single.logging.WARNING)

    assert seed_of(manager) == str(seed)
    assert messages == []
    [warning] = warnings
    assert f"'{seed}'" in warning and "the same draws" in warning


@pytest.mark.parametrize(
    ("version", "place", "seed"),
    [
        ({"client": {"seed": 41}}, "client", "42"),
        ({"parameters": {"seed": 5}, "client": {"seed": 41}}, "client", "42"),
        ({"parameters": {"seed": 41}, "server": {"seed": 5}}, "parameters", "42"),
        ({"parameters": {"seed": 5}, "client": {"seed": 0}}, "client", None),
    ],
    ids=["role", "role-first", "other-role", "unset-role-first"],
)
def test_the_seed_that_counts_is_the_one_that_moves(
    build_shipped, replay, record, version, place, seed
):
    replay(2, version=version)
    manager = build_shipped(shipped.MINIP_EXAMPLE, "client")
    messages = record(manager)
    given = seed_of(manager)

    assert given == seed if seed else int(given) not in (0, 5, 6)
    assert messages[0].endswith("version: {%s: {seed: %s}}" % (place, given))


def test_both_connections_of_an_early_data_test_get_the_replays_seed(
    build_tester, replay
):
    replay(3, version=seed_block(41))
    command = build_tester(quic.SECOND).generate_run_command()

    assert seeds(command["command_args"]) == ["43", "43"]


def test_a_replaced_command_logs_no_seed(build_tester, replay, record):
    replay(2, version=seed_block(41))
    manager = build_tester(quic.ORDINARY, command_override="./my_tester seed=3")
    messages = record(manager)
    manager.generate_run_command()

    assert messages == []


@pytest.mark.parametrize(("protocol", "role"), CASES)
def test_only_the_seed_differs_from_a_run_that_is_no_replay(
    build_shipped, replay, protocol, role
):
    """The replay's settings are the whole version file and the service's own."""
    version = seed_block(8)
    if protocol == "minip":
        version[role] = {"server_port": 5555}
    replay(1, count=1, version=version)
    alone = build_shipped(EXAMPLES[protocol], role)
    replay(2, version={**version, **seed_block(7)})
    second = build_shipped(EXAMPLES[protocol], role)

    assert second.generate_run_command() == alone.generate_run_command()
    assert second.environments == alone.environments
    settings, expected = (
        manager.service_config_to_test.implementation.version_config
        for manager in (second, alone)
    )
    assert settings == expected


@pytest.mark.parametrize(("protocol", "role"), CASES)
def test_the_tester_of_a_test_that_runs_once_keeps_its_command(
    build_shipped, replay, record, protocol, role
):
    """BGP's command holds no seed, because its version file sets none."""
    replay(1, count=1, version=None if protocol == "bgp" else seed_block(7))
    manager = build_shipped(EXAMPLES[protocol], role)
    messages = record(manager)
    arguments = manager.generate_run_command()["command_args"]

    if protocol == "minip":
        arguments = re.sub(r"(?<=_addr=)\S+| >.*", "", arguments)
    assert arguments == ONCE[protocol, role]
    assert messages == []


def test_a_bgp_tester_gets_a_seed_that_is_set(build_shipped, replay):
    replay(1, count=1, version=seed_block(7))
    manager = build_shipped(shipped.BGP_EXAMPLE, "client")
    arguments = manager.generate_run_command()["command_args"]

    assert arguments == ONCE["bgp", "client"] + " seed=7"


@pytest.mark.parametrize("unset", [0, None])
def test_a_bgp_tester_without_a_seed_keeps_its_own_default(
    build_shipped, replay, unset
):
    replay(1, count=1, version=seed_block(unset))
    manager = build_shipped(shipped.BGP_EXAMPLE, "client")

    assert manager.generate_run_command()["command_args"] == ONCE["bgp", "client"]


@pytest.mark.parametrize("role", ["client", "server"])
@pytest.mark.parametrize(
    ("seed", "end"), [({}, ""), ({"seed": 0}, ""), ({"seed": 7}, " seed=7")]
)
def test_both_of_bgps_commands_end_in_a_seed_that_is_set(role, seed, end):
    """No shipped example has a BGP tester with the role server."""
    renderer = ServiceTemplateRenderer(Path(config_schema.__file__).parent, "bgp")
    names = re.findall(r"(\w+)=", ONCE["bgp", "client"])
    values = {name: place for place, name in enumerate(names)}
    arguments = " ".join(f"{name}={place}" for name, place in values.items())

    rendered = renderer.render_template(f"{role}_command.jinja", {**values, **seed})
    assert rendered.strip() == arguments + end


def test_a_configuration_made_in_code_gets_the_settings_of_its_own_version():
    """Without PANTHER's service builder, ``version`` is QUIC's default one."""
    config = config_schema.PantherIvyConfig(
        protocol={"name": "minip", "version": "flaky", "role": "client", "target": "s"}
    )
    config.prepare_replay(1)
    settings = config.implementation.version_config

    assert settings["version"] == config.version.version == "flaky"
    assert settings["client"]["client_port"] == 4997
    assert 1 <= settings["parameters"]["seed"]["value"] <= LARGEST


def test_the_removed_repeat_setting_is_ignored_with_a_warning(
    build_shipped, monkeypatch
):
    """A file that still sets it loads, and the command repeats nothing."""
    said = []
    monkeypatch.setattr(
        config_schema.logger,
        "warning",
        lambda text, *values: said.append(text % values),
    )
    original = yaml.safe_load

    def with_the_setting(text):
        config = original(text)
        for test in config.get("tests", ()):
            for service in test["services"].values():
                if service["implementation"]["name"] == "panther_ivy":
                    service["implementation"]["iterations_per_test"] = 3
        return config

    monkeypatch.setattr(shipped.yaml, "safe_load", with_the_setting)
    manager = build_shipped(shipped.BGP_EXAMPLE, "client")

    assert manager.generate_run_command()["command_args"] == ONCE["bgp", "client"]
    [warning] = said
    assert warning.startswith("service 'ivy_tester': iterations_per_test has no effect")
    assert "set iterations beside the test's name" in warning
    assert "iterations_per_test" not in config_schema.PantherIvyConfig.model_fields


def test_the_removed_repeat_setting_is_among_the_unknown_names(monkeypatch):
    """PANTHER's loader adds these names to its own warnings."""
    said = []
    monkeypatch.setattr(
        config_schema.logger, "warning", lambda text, *values: said.append(values)
    )
    check = config_schema.PantherIvyConfig.check_extra_fields
    settings = {"iterations_per_test": 3, "mine": 1, "timeout": 5}

    assert sorted(check(settings)) == ["iterations_per_test", "mine"]
    assert len(said) == 1

    assert check(settings, exclude={"iterations_per_test"}) == ["mine"]
    assert len(said) == 1
