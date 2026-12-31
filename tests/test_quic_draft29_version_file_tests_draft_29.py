"""A QUIC tester whose service names draft29 is told to speak draft 29.

The version files ``draft29.yaml`` and ``rfc9000.yaml`` give an Ivy tester its
QUIC version, the two addresses, and the ALPN and the version that its TLS code
reads from the environment. The testers here come from PANTHER's shipped QUIC
example, for a test of a server and for one of a client, and are built as
``panther run`` builds them. PANTHER's Docker Compose and Localhost environments
render the scripts. No Docker, and no tester is compiled.

The two files must differ in what belongs to the version and in nothing else, so
that a setting repaired in one of them is not forgotten in the other. The model
must know the version that each file names: its source is read, not run.
"""

import re

import pytest
import yaml

from ..config_schema import VERSION_CONFIGS_DIR
from . import test_early_data_test_makes_two_connections as quic
from . import test_minip_tester_gets_its_versions_settings as shipped

pytestmark = pytest.mark.unit
# Only for the cases that build a tester: the others read this plugin's own files
needs_the_example = pytest.mark.skipif(
    not quic.QUIC_EXAMPLE.is_file(),
    reason="this PANTHER is installed without its experiment-config folder",
)

# Fixtures of the two modules: the shipped example's Ivy client with settings of
# its own, and the Ivy tester of either role from an example file.
isolated_environment = quic.isolated_environment
build_case = quic.build_case
build_tester = quic.build_tester
build_shipped = shipped.build_tester

# The number that a tester's iversion option takes for each version file
NUMBER = {"rfc9000": "1", "draft29": "29"}
# The tests of the shipped example, by the Ivy tester's own role, with the
# addresses that its command names. An Ivy server gets no client_addr option
TESTS = {"client": "quic_server_test_stream", "server": "quic_client_test_max"}
ADDRESSES = {
    "client": {"server_addr": "picoquic_server", "client_addr": "ivy_client"},
    "server": {"server_addr": "ivy_server"},
}

# Every setting in which the two files may differ, as (rfc9000, draft29). Each one
# names the version. A tester gets the two iversion settings (a role's block goes
# before the parameters, and only the server's block has one), TEST_ALPN and
# INITIAL_VERSION. The description, initial_version and alpn reach no tester; they
# only have to tell a reader the truth.
DIFFERENCES = {
    "version": ("rfc9000", "draft29"),
    "env.TEST_ALPN": ("hq-interop", "hq-29"),
    "env.INITIAL_VERSION": ("1", "29"),
    "parameters.iversion.value": (1, 29),
    "parameters.iversion.description": (
        "Initial version (default: 1)",
        "Initial version (default: 29)",
    ),
    "server.iversion": ("1", "29"),
    "server.initial_version": ("00000001", "ff00001d"),
    "client.initial_version": ("00000001", "ff00001d"),
    "server.protocol.alpn.value": ("hq-interop", "hq-29"),
    "client.protocol.alpn.value": ("hq-interop", "hq-29"),
}


def options(arguments):
    """Return the name=value options of a tester's command, by name.

    In a script, a value may be a call, $(...), and the last one may end in a quote.
    """
    return dict(re.findall(r"(?:^|\s)(\w+)=(\$\([^)]*\)|[^\s\"]+)", arguments))


@pytest.fixture
def build_role(build_shipped, tmp_path):
    """Return a function that builds the example's Ivy tester of one role."""

    def build(role, version, network="docker_compose"):
        """Build the tester with that version under that network environment."""
        config = yaml.safe_load(quic.QUIC_EXAMPLE.read_text())
        for test in config["tests"]:
            test["network_environment"] = {"type": network}
            test.pop("execution_environment", None)
        example = tmp_path / "example.yaml"
        example.write_text(yaml.safe_dump(config))
        manager = build_shipped(example, role, version)
        assert manager.test_to_compile == TESTS[role]
        return manager

    return build


@needs_the_example
@pytest.mark.parametrize("version", ["rfc9000", "draft29"])
@pytest.mark.parametrize("role", ["client", "server"])
def test_the_command_names_the_version_and_the_two_services(build_role, role, version):
    """PANTHER's network environments put an address in each placeholder's place."""
    manager = build_role(role, version)
    given = options(manager.generate_run_command()["command_args"])

    assert given["iversion"] == NUMBER[version]
    addresses = {name: given[name] for name in given if name.endswith("_addr")}
    assert addresses == {
        name: "@{%s:ip:decimal}" % service for name, service in ADDRESSES[role].items()
    }


@needs_the_example
@pytest.mark.parametrize("role", ["client", "server"])
def test_the_command_differs_from_rfc9000s_in_the_version_alone(build_role, role):
    """The ports and the connection IDs are the same ones."""
    ours, theirs = (
        options(build_role(role, version).generate_run_command()["command_args"])
        for version in ("draft29", "rfc9000")
    )
    # Without a seed of its own, each run gets another number
    assert ours.pop("seed") and theirs.pop("seed")

    assert ours == {**theirs, "iversion": "29"}


@needs_the_example
@pytest.mark.parametrize("role", ["client", "server"])
def test_the_environment_differs_from_rfc9000s_in_the_version_alone(build_role, role):
    """The certificate, the key and the ticket of a tester come from here too."""
    ours, theirs = (
        dict(build_role(role, version).environments)
        for version in ("draft29", "rfc9000")
    )

    assert (theirs["INITIAL_VERSION"], theirs["TEST_ALPN"]) == ("1", "hq-interop")
    assert ours == {**theirs, "INITIAL_VERSION": "29", "TEST_ALPN": "hq-29"}


@needs_the_example
def test_both_connections_of_the_early_data_test_are_started_with_iversion_29(
    build_tester,
):
    """The ticket of the first connection is used in the second one."""
    command = build_tester(quic.SECOND, version="draft29").generate_run_command()
    _, *connections = quic.halves(command)

    for connection in connections:
        given = options(" ".join(connection))
        assert given["iversion"] == "29"
        assert given["server_addr"] == "@{picoquic_server:ip:decimal}"


@needs_the_example
def test_a_tester_of_the_attack_model_is_started_with_iversion_29(build_tester):
    """That model is another folder, with the same version file."""
    manager = build_tester(version="draft29", use_system_models=True)
    given = options(manager.generate_run_command()["command_args"])

    assert manager.env_protocol_model_path.endswith("/apt/apt_protocols/quic")
    assert given["iversion"] == "29"
    assert given["server_addr"] == "@{picoquic_server:ip:decimal}"


def rendered_options(manager, network, folder):
    """Return the options of the start command that a network environment writes."""
    container = quic.Container(folder, manager.test_case)
    scripts = []
    # The scripts are read and not run, so the folder that a run makes is made here
    container.bash = lambda script: scripts.append(script) or 0
    container.logs.mkdir(parents=True)
    getattr(container, network)()
    [command] = [line for line in scripts[-1].splitlines() if " iversion=" in line]
    return options(command)


@needs_the_example
@pytest.mark.parametrize("network", ["docker_compose", "localhost_single_container"])
@pytest.mark.parametrize("role", ["client", "server"])
def test_the_start_command_in_the_container_finds_the_two_services(
    build_role, tmp_path, role, network
):
    """Localhost runs both services in one container, at 127.0.0.1 (2130706433)."""
    manager = build_role(role, "draft29", network)
    given = rendered_options(manager, network, tmp_path / "container")

    assert given["iversion"] == "29"
    addresses = {name: given[name] for name in given if name.endswith("_addr")}
    assert addresses == {
        name: (
            f"$(resolve_hostname {service} decimal)"
            if network == "docker_compose"
            else "2130706433"
        )
        for name, service in ADDRESSES[role].items()
    }


def leaves(node, path=""):
    """Return every setting of a version file, by its path.

    A block or a list stands for what it holds; an empty one is a setting itself.
    """
    if node and isinstance(node, dict):
        pairs = node.items()
    elif node and isinstance(node, list):
        pairs = enumerate(node)
    else:
        return {path: node}
    found = {}
    for key, value in pairs:
        found |= leaves(value, f"{path}.{key}" if path else str(key))
    return found


def settings(version):
    """Return the settings of QUIC's version file of that name, by their paths."""
    file = VERSION_CONFIGS_DIR / "quic" / f"{version}.yaml"
    return leaves(yaml.safe_load(file.read_text()))


def test_the_two_version_files_differ_in_the_version_alone():
    """A setting that is new, gone or changed in one file alone fails here."""
    rfc9000, draft29 = settings("rfc9000"), settings("draft29")

    assert rfc9000.keys() == draft29.keys()
    # The type counts too: 0 and "0" are two settings
    differences = {
        path: (rfc9000[path], draft29[path])
        for path in rfc9000
        if repr(rfc9000[path]) != repr(draft29[path])
    }
    assert differences == DIFFERENCES
    # No command holds this address: a fixed one in both files would go unseen
    assert draft29["server.client_addr"] == "@{client_service:ip:decimal}"


@pytest.mark.parametrize("shim", ["quic_shim", "quic_shim_example_ext"])
@pytest.mark.parametrize("model", ["quic", "apt/apt_protocols/quic"])
@pytest.mark.parametrize("version", ["rfc9000", "draft29"])
def test_the_model_sets_the_wire_version_that_the_file_names(version, model, shim):
    """A number that the model has no branch for would leave the version unset.

    An Ivy client takes its number from the parameters, an Ivy server from its
    own block. ``quic`` is the ordinary model, the other one the attack model. The
    test of the example extension includes a shim of its own.
    """
    shims = VERSION_CONFIGS_DIR.parent / "protocol-testing" / model / "quic_shims"
    code = re.sub("#.*", "", (shims / f"{shim}.ivy").read_text())
    wire_versions = dict(
        re.findall(r"if iversion = (\d+) {[^}]*\binitial_version := 0x(\w+);", code)
    )
    # One write for each number: a second branch or a later write would win unseen
    assert len(re.findall(r"\binitial_version\s*:=", code)) == len(wire_versions)

    given = settings(version)
    assert {
        "client": wire_versions.get(str(given["parameters.iversion.value"])),
        "server": wire_versions.get(given["server.iversion"]),
    } == {role: given[f"{role}.initial_version"] for role in ("client", "server")}
