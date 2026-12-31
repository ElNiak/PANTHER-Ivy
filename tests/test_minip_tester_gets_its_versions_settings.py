"""An Ivy tester for MiniP gets the settings of its MiniP version.

PANTHER registers a plugin's version files only for the protocols that the
plugin says it supports, and an Ivy tester's run command cannot be made without
the ``server`` or ``client`` block of a version file. The testers here come from
PANTHER's shipped example files, one test at a time, with only the version names
and the output folder changed. They are built as ``panther run`` builds them,
without Docker.

Version settings are registered by the plugin's name and the version's name,
without the protocol. A QUIC tester that names a MiniP version must therefore be
refused by PANTHER, or it would run with MiniP's settings.
"""

import logging
from pathlib import Path

import panther
import pytest
import yaml
from panther.config import ConfigurationManager
from panther.core.docker_builder.docker_builder import DockerBuilder
from panther.core.events.emitter_registry import EmitterRegistry
from panther.core.observer.management.event_manager import EventManager
from panther.core.test_cases.mixins.environment_management import (
    EnvironmentManagementMixin,
)
from panther.core.test_cases.mixins.service_management import ServiceManagementMixin
from panther.plugins.plugin_manager import PluginManager

EXAMPLES = Path(panther.__file__).resolve().parents[1] / "experiment-config"
MINIP_EXAMPLE = (
    EXAMPLES / "protocols/minip/experiment_config_example_minimal_minip.yaml"
)
QUIC_EXAMPLE = EXAMPLES / "base/experiment_config_example_minimal.yaml"
BGP_EXAMPLE = EXAMPLES / "protocols/bgp/experiment_config_bgp.yaml"

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(
        not EXAMPLES.is_dir(),
        reason="this PANTHER is installed without its experiment-config folder",
    ),
]

# What the version file of each protocol gives the command of a tester with that
# role. PANTHER's network environments put an address in each placeholder's place.
MINIP_SERVER = {"server_port=4443", "server_addr=@{ivy_server:ip:decimal}"}
MINIP_CLIENT = {
    "server_port=4443",
    "server_addr=@{ping_pong_server:ip:decimal}",
    "client_port=4997",
    "client_addr=@{ivy_client:ip:decimal}",
}
QUIC_SERVER = {"server_port=4443", "server_addr=@{ivy_server:ip:decimal}"}
QUIC_CLIENT = {
    "server_addr=@{picoquic_server:ip:decimal}",
    "client_port=4997",
    "client_addr=@{ivy_client:ip:decimal}",
}
BGP_CLIENT = {
    "speaker_b_addr=@{ivy_tester:ip:hex}",
    "speaker_b_as=1",
    "speaker_impl_as=2",
}


class CaseHost(EnvironmentManagementMixin, ServiceManagementMixin):
    """The two real test-case mixins, with the attributes setup_services reads."""


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    """Point HOME and Docker away from this machine, with new singletons."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOCKER_HOST", "unix:///nonexistent-panther-test.sock")
    # A DockerBuilder writes these three; set here, they are put back afterwards
    for name in ("DOCKER_BUILDKIT", "COMPOSE_DOCKER_CLI_BUILD", "DOCKER_PY_VERBOSE"):
        monkeypatch.setenv(name, "1")
    singletons = (
        PluginManager.reset_singleton,
        DockerBuilder.reset_singleton,
        EventManager.reset_instance,
    )
    for reset in singletons:
        reset()
    yield
    for reset in singletons:
        reset()


@pytest.fixture
def build_tester(tmp_path):
    """Return a function that builds the Ivy tester of one shipped test."""

    def build(example, role, version=None, iut_version=None):
        """Build the managers of the first test whose tester has ``role``.

        Each version name replaces the shipped one, and ``None`` keeps it.
        """
        config = yaml.safe_load(example.read_text())
        config["paths"] = {"output_dir": str(tmp_path / "outputs")}
        for test in config["tests"]:
            [tester] = [
                service
                for service in test["services"].values()
                if service["implementation"]["name"] == "panther_ivy"
            ]
            if tester["protocol"]["role"] == role:
                break
        else:
            pytest.fail(f"{example.name} has no Ivy tester with the role {role}")
        for service in test["services"].values():
            name = version if service is tester else iut_version
            if name is not None:
                service["protocol"]["version"] = name
        config["tests"] = [test]
        file = tmp_path / "experiment.yaml"
        file.write_text(yaml.safe_dump(config))

        global_config, experiment = ConfigurationManager().load_full_config(str(file))
        event_manager = EventManager()
        host = CaseHost()
        host.logger = logging.getLogger("minip-tester-settings-test")
        host.test_config = experiment.tests[0]
        host.test_name = host.test_config.name
        host.services = host.test_config.services
        host.global_config = global_config
        host.event_manager = event_manager
        host.emitter_registry = EmitterRegistry(event_manager)
        host.plugin_manager = PluginManager(
            plugin_directories=None,
            event_manager=event_manager,
            global_config=global_config,
        )
        host.service_managers = []
        host.environment_plugin_manager = []
        host.execution_environment_plugins = []
        host.test_experiment_dir = str(tmp_path / "experiment")
        host.setup_services()
        [manager] = [
            manager
            for manager in host.service_managers
            if manager.implementation_name == "panther_ivy"
        ]
        assert manager.test_to_compile == tester["implementation"]["test"]
        return manager

    return build


def check_minip_command(manager, role, version):
    """Check that a tester's run command is made, from that MiniP version."""
    command = manager.generate_run_command()

    assert command["command_binary"] == f"./build/{manager.test_to_compile}"
    assert Path(command["working_dir"]).name == "minip"
    expected = {"server": MINIP_SERVER, "client": MINIP_CLIENT}[role]
    assert expected <= set(command["command_args"].split())
    settings = manager.service_config_to_test.implementation.version_config
    assert settings["version"] == version
    assert settings["parameters"]["tests_dir"]["value"] == "minip_tests/"


@pytest.mark.parametrize("role", ["server", "client"])
@pytest.mark.parametrize(
    "version", ["fail", "flaky", "functional", "random", "vulnerable"]
)
def test_a_minip_tester_that_names_a_version_gets_a_run_command(
    build_tester, role, version
):
    """Each of the five versions has a file with both roles' blocks."""
    manager = build_tester(MINIP_EXAMPLE, role, version, iut_version=version)

    check_minip_command(manager, role, version)


@pytest.mark.parametrize("role", ["server", "client"])
def test_a_minip_tester_that_names_no_version_gets_the_functional_one(
    build_tester, role
):
    """The example names no version: PANTHER takes MiniP's declared default."""
    check_minip_command(build_tester(MINIP_EXAMPLE, role), role, "functional")


@pytest.mark.parametrize(
    ("example", "role", "version", "expected"),
    [
        (QUIC_EXAMPLE, "server", "rfc9000", QUIC_SERVER),
        (QUIC_EXAMPLE, "client", "rfc9000", QUIC_CLIENT),
        (BGP_EXAMPLE, "client", "rfc4271", BGP_CLIENT),
    ],
    ids=["quic-server", "quic-client", "bgp-client"],
)
def test_the_other_protocols_testers_get_their_run_commands(
    build_tester, example, role, version, expected
):
    """So the next test's tester is refused for its version, not for its file."""
    manager = build_tester(example, role, version)

    assert expected <= set(manager.generate_run_command()["command_args"].split())
    settings = manager.service_config_to_test.implementation.version_config
    assert settings["version"] == version


@pytest.mark.parametrize(
    ("example", "role", "expected"),
    [
        (QUIC_EXAMPLE, "server", QUIC_SERVER),
        (QUIC_EXAMPLE, "client", QUIC_CLIENT),
        (BGP_EXAMPLE, "client", BGP_CLIENT),
    ],
    ids=["quic-server", "quic-client", "bgp-client"],
)
def test_the_other_protocols_services_may_have_hyphens_in_their_names(
    build_tester, tmp_path, example, role, expected
):
    """Each service of the example has a hyphen for every underscore."""
    text = yaml.safe_dump(yaml.safe_load(example.read_text()))
    expected = sorted(expected)
    for test in yaml.safe_load(text)["tests"]:
        for name in test["services"]:
            text = text.replace(name, name.replace("_", "-"))
            expected = [
                option.replace(name, name.replace("_", "-")) for option in expected
            ]
    renamed = tmp_path / "renamed.yaml"
    renamed.write_text(text)
    manager = build_tester(renamed, role)

    assert "-" in manager.service_name
    given = manager.generate_run_command()["command_args"].split()
    assert set(expected) <= set(given)


@pytest.mark.parametrize("role", ["server", "client"])
def test_a_quic_tester_that_names_a_minip_version_gets_no_run_command(
    build_tester, role
):
    """PANTHER refuses the name: its registry would give MiniP's settings."""
    refusal = (
        f"service 'ivy_{role}': protocol.version 'functional': panther_ivy has no "
        "version file of that name for protocol quic; "
    )
    with pytest.raises(ValueError, match=refusal):
        build_tester(QUIC_EXAMPLE, role, "functional")
