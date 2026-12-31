"""A MiniP tester gets the services' own addresses, and its output is judged.

The tester and the program that it tests run in two containers under Docker
Compose, so 127.0.0.1 reaches only the tester itself. What the tester prints must
stay on its standard output: PANTHER's network environments keep that in the file
that the verdict is read from, and a redirection of its own takes it away.

The testers come from PANTHER's shipped MiniP example, in both roles, and are built
as ``panther run`` builds them. PANTHER's Docker Compose and Localhost environments
render the scripts, and these run whole, with a stand-in for the compiled tester.
No Docker.
"""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from ..config_schema import VERSION_CONFIGS_DIR
from . import test_early_data_test_makes_two_connections as quic
from . import test_minip_tester_gets_its_versions_settings as shipped

pytestmark = pytest.mark.unit
needs_the_example = pytest.mark.skipif(
    not shipped.MINIP_EXAMPLE.is_file(),
    reason="this PANTHER is installed without its experiment-config folder",
)

isolated_environment = shipped.isolated_environment
build_shipped = shipped.build_tester

VERSIONS = ("fail", "flaky", "functional", "random", "vulnerable")
# The MiniP model's test for each role of the tester
TESTS = {"client": "ping_server_test", "server": "ping_client_test"}
# The options that name an address, with the service each belongs to. An Ivy server
# learns the client's address from its first packet, so it gets no client_addr
ADDRESSES = {
    "client": {"server_addr": "ping_pong_server", "client_addr": "ivy_client"},
    "server": {"server_addr": "ivy_server"},
}
# What a tester prints at its end: one that found nothing, and one that refuses a
# pong which came too late (from ping_pong's version "fail")
PASSES = "echo test_completed"
REFUSAL = "ping_frame.ivy: line 97: error: assumption failed"
FAILS = f"""echo 'assumption_failed("ping_frame.ivy: line 97")'
echo '{REFUSAL}' >&2
echo 'is_LineInFinalizeAction: 0' >&2
echo 'is_generating: 0' >&2
exit 1"""


class MinipContainer(quic.Container):
    """The container of a MiniP tester, whose stand-in prints its options."""

    def __init__(self, folder, manager, ending=PASSES):
        """Lay out what the image holds.

        Args:
            folder: The folder that stands for the container's /.
            manager: The tester's service manager.
            ending: The shell commands that the stand-in tester ends with.
        """
        tester = f'#!/bin/bash\necho "> ${{0##*/}} $*"\n{ending}\n'
        ivyc = (
            'name="${@: -1}"; name="${name%.ivy}"\n'
            f"cat > \"$name\" <<'EOF'\n{tester}EOF\n"
            'chmod +x "$name"\ntouch "$name.cpp" "$name.h"\n'
        )
        self.PROGRAMS = {**self.PROGRAMS, "ivyc": ivyc}
        super().__init__(folder, manager.test_case)
        for tests in ("server_tests", "client_tests"):
            (self.model.parent / "minip" / "minip_tests" / tests).mkdir(parents=True)


@pytest.fixture
def build_role(build_shipped, tmp_path):
    """Return a function that builds the example's Ivy tester of one role."""

    def build(role, network, names=None):
        """Build the tester, with a test that the MiniP model holds.

        ``names`` gives a service of the example another name.
        """
        config = yaml.safe_load(shipped.MINIP_EXAMPLE.read_text())
        for test in config["tests"]:
            test["network_environment"] = {"type": network}
            test.pop("execution_environment", None)
            for service in test["services"].values():
                if service["implementation"]["name"] == "panther_ivy":
                    name = TESTS[service["protocol"]["role"]]
                    service["implementation"]["test"] = name
        example = tmp_path / "example.yaml"
        text = yaml.safe_dump(config)
        for old, new in (names or {}).items():
            assert old in text
            text = text.replace(old, new)
        example.write_text(text)
        return build_shipped(example, role)

    return build


def collected(container):
    """Return the tester's log files by the names PANTHER collects them under."""
    manager = container.manager
    return {
        f"{kind}_{manager.service_name}": str(container.logs / name)
        for kind, name in manager.get_output_patterns()
        if (container.logs / name).is_file()
    }


def addresses(arguments):
    """Return the options of a command that name an address, by name."""
    return dict(re.findall(r"\b(\w+_addr)=(\$\([^)]*\)|[^\s\"]+)", arguments))


def check_the_start(script, role, network, names=None):
    """Check the addresses in each line of a script that starts the tester."""
    starts = [line for line in script.splitlines() if " server_addr=" in line]
    assert starts
    for start in starts:
        assert addresses(start) == {
            option: (
                f"$(resolve_hostname {(names or {}).get(service, service)} decimal)"
                if network == "docker_compose"
                else "2130706433"
            )
            for option, service in ADDRESSES[role].items()
        }


def check_what_the_tester_was_given(container, role):
    """Check that the scripts put a number in each address's place."""
    printed = (container.logs / "stdout.log").read_text()
    [said] = [line for line in printed.splitlines() if line.startswith("> ")]
    assert said.startswith(f"> {TESTS[role]} ")
    given = addresses(said)
    assert given.keys() == ADDRESSES[role].keys()
    assert all(value.isdigit() for value in given.values())


@needs_the_example
@pytest.mark.parametrize("network", quic.ENVIRONMENTS)
@pytest.mark.parametrize("role", ["client", "server"])
def test_the_start_command_names_the_address_of_each_service(
    build_role, tmp_path, role, network
):
    """Localhost runs both services in one container, at 127.0.0.1 (2130706433)."""
    manager = build_role(role, network)
    container = MinipContainer(tmp_path / "container", manager)
    scripts = []
    # The scripts are read and not run, so the folder that a run makes is made here
    container.bash = lambda script: scripts.append(script) or 0
    container.logs.mkdir(parents=True)
    getattr(container, network)()

    check_the_start(scripts[-1], role, network)


@needs_the_example
@pytest.mark.parametrize("network", quic.ENVIRONMENTS)
@pytest.mark.parametrize(
    ("role", "service", "name"),
    [
        ("client", "ivy_client", "ivy-client-1"),
        ("client", "ping_pong_server", "my-iut"),
        ("server", "ivy_server", "ivy-server-1"),
    ],
    ids=["tester-as-client", "its-target", "tester-as-server"],
)
def test_a_service_named_with_hyphens_is_found(
    build_role, tmp_path, role, service, name, network
):
    """PANTHER takes such a name, so the tester's own check must too."""
    manager = build_role(role, network, {service: name})
    container = MinipContainer(tmp_path / "container", manager)
    getattr(container, network)()

    # The last script that ran is the one that starts the tester
    script = (container.root / "script.sh").read_text()
    check_the_start(script, role, network, {service: name})
    check_what_the_tester_was_given(container, role)


@needs_the_example
@pytest.mark.parametrize(
    ("ending", "verdict"),
    [(PASSES, "NO_VIOLATION_FOUND"), (FAILS, "NON_COMPLIANT")],
    ids=["passes", "fails"],
)
@pytest.mark.parametrize("network", quic.ENVIRONMENTS)
@pytest.mark.parametrize("role", ["client", "server"])
def test_the_verdict_follows_what_the_tester_prints(
    build_role, tmp_path, role, network, ending, verdict
):
    """A pass and a refused message are read from the file kept for them."""
    manager = build_role(role, network)
    container = MinipContainer(tmp_path / "container", manager, ending)
    getattr(container, network)()

    check_what_the_tester_was_given(container, role)
    outputs = collected(container)
    errors = Path(outputs[f"stderr_{manager.service_name}"]).read_text()
    assert (REFUSAL in errors) is (ending == FAILS)
    manager.test_case = SimpleNamespace(test_experiment_dir=tmp_path)
    analysis = manager.analyze_outputs_with_data(outputs)
    [result] = analysis["detailed_results"].values()
    assert result["verdict"] == verdict
    assert analysis["passed"] is (ending == PASSES)


@pytest.mark.parametrize("version", VERSIONS)
def test_no_block_of_a_version_file_holds_an_address_of_its_own(version):
    """A tester reads one block; a fixed address in the other would go unseen."""
    file = VERSION_CONFIGS_DIR / "minip" / f"{version}.yaml"
    settings = yaml.safe_load(file.read_text())
    expected = {
        f"{side}_addr": "@{%s_service:ip:decimal}" % side
        for side in ("server", "client")
    }

    for block in ("server", "client"):
        assert {name: settings[block][name] for name in expected} == expected
    parameters = settings["parameters"]
    assert {name: parameters[name]["value"] for name in expected} == expected
