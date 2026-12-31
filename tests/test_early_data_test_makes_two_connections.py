"""PANTHER runs the early-data test as two connections of one tester service.

``quic_server_test_0rtt`` sends early data, so it needs a session ticket from an
earlier connection to the same server. Its tester service compiles two tests,
runs them in order under one command, and keeps the ticket and the server's
limits in the run's output folder. The managers are built as ``panther run``
builds them, from PANTHER's shipped QUIC example, and PANTHER's Docker Compose
and Localhost environments render the scripts that these tests run. No Docker.
"""

import copy
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import panther
import pytest
import yaml
from panther.config import ConfigurationManager
from panther.core.docker_builder.docker_builder import DockerBuilder
from panther.core.events.emitter_registry import EmitterRegistry
from panther.core.exceptions.fast_fail import PluginLoadException
from panther.core.observer.management.event_manager import EventManager
from panther.core.test_cases.mixins.environment_management import (
    EnvironmentManagementMixin,
)
from panther.core.test_cases.mixins.service_management import ServiceManagementMixin
from panther.plugins.environments.network_environment.docker_compose.config_schema import (  # noqa: E501
    DockerComposeConfig,
)
from panther.plugins.environments.network_environment.docker_compose.docker_compose import (  # noqa: E501
    DockerComposeEnvironment,
)
from panther.plugins.environments.network_environment.localhost_single_container.config_schema import (  # noqa: E501
    LocalhostSingleContainerConfig,
)
from panther.plugins.environments.network_environment.localhost_single_container.localhost_single_container import (  # noqa: E501
    LocalhostSingleContainerEnvironment,
)
from panther.plugins.plugin_manager import PluginManager

from ..config_schema import DEFAULT_ENVIRONMENT_VARIABLES

EXAMPLES = Path(panther.__file__).resolve().parents[1] / "experiment-config"
QUIC_EXAMPLE = EXAMPLES / "base/experiment_config_example_minimal.yaml"
MODEL = "/opt/panther_ivy/protocol-testing/quic"
SHIPPED_MODEL = Path(__file__).resolve().parents[1] / "protocol-testing" / "quic"
FIRST = "quic_server_test_0rtt_stream"
SECOND = "quic_server_test_0rtt"
ORDINARY = "quic_server_test_stream"
FILES = {
    "SESSION_TICKET_FILE": "last_session_ticket_cb.txt",
    "initial_max_stream_id_bidi": "initial_max_stream_id_bidi.txt",
    "initial_max_stream_id_uni": "initial_max_stream_id_uni.txt",
    "active_connection_id_limit": "active_connection_id_limit.txt",
    "initial_max_stream_data_bidi_local": "initial_max_stream_data_bidi_local.txt",
    "initial_max_stream_data_bidi_remote": "initial_max_stream_data_bidi_remote.txt",
    "initial_max_stream_data_uni": "initial_max_stream_data_uni.txt",
    "initial_max_data": "initial_max_data.txt",
}

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(
        not EXAMPLES.is_dir(),
        reason="this PANTHER is installed without its experiment-config folder",
    ),
]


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


def ivy_tester(host):
    """Return the Ivy tester's manager of a test case."""
    [manager] = [
        manager
        for manager in host.service_managers
        if manager.implementation_name == "panther_ivy"
    ]
    return manager


@pytest.fixture
def build_case(tmp_path):
    """Return a function that builds a test case of the shipped example."""

    def build(
        test=SECOND,
        version="rfc9000",
        network="docker_compose",
        parameters=None,
        version_block=None,
        **service,
    ):
        """Build the managers of one test, and return the test case.

        Args:
            test: The Ivy test that the tester's service names.
            version: The QUIC version of the tester.
            network: The type of the test's network environment.
            parameters: The parameters of the service's ``version`` block.
            version_block: That whole block, in place of ``parameters``.
            **service: More keys of the tester's service.
        """
        config = yaml.safe_load(QUIC_EXAMPLE.read_text())
        config["paths"] = {"output_dir": str(tmp_path / "outputs")}
        [case] = [
            case
            for case in config["tests"]
            if case["name"] == "QUIC Server-Client Communication Test"
        ]
        case = copy.deepcopy(case)
        case["network_environment"] = {"type": network}
        case.pop("execution_environment")
        tester = case["services"]["ivy_client"]
        tester["implementation"]["test"] = test
        tester["protocol"]["version"] = version
        if parameters is not None:
            tester["version"] = {"parameters": parameters}
        if version_block is not None:
            tester["version"] = version_block
        tester.update(service)
        config["tests"] = [case]
        file = tmp_path / "experiment.yaml"
        file.write_text(yaml.safe_dump(config))

        global_config, experiment = ConfigurationManager().load_full_config(str(file))
        event_manager = EventManager()
        host = CaseHost()
        host.logger = logging.getLogger("early-data-pair-test")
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
        assert ivy_tester(host).test_to_compile == test
        return host

    return build


@pytest.fixture
def build_tester(build_case):
    """Return a function that builds a test case and returns its Ivy tester."""

    def build(*arguments, **keywords):
        """Build with build_case's arguments."""
        return ivy_tester(build_case(*arguments, **keywords))

    return build


def halves(command):
    """Split a pair's arguments: the script, then each tester with its options."""
    script, *words = command["command_args"].split()
    middle = words.index("--")
    return script, words[:middle], words[middle + 1 :]


@pytest.mark.parametrize("version", ["rfc9000", "draft29"])
def test_the_two_testers_run_in_order_under_one_command(build_tester, version):
    manager = build_tester(version=version, timeout=77)
    command = manager.generate_run_command()
    script, first, second = halves(command)

    assert command["command_binary"] == "/bin/bash"
    assert command["timeout"] == 77
    assert script == f"{MODEL}/run_early_data_pair.sh"
    assert (SHIPPED_MODEL / Path(script).name).is_file()
    assert first[0] == f"{MODEL}/build/{FIRST}"
    assert second[0] == f"{MODEL}/build/{SECOND}"

    first_options = dict(word.split("=", 1) for word in first[1:])
    second_options = dict(word.split("=", 1) for word in second[1:])
    changed = {
        name: (first_options[name], second_options[name])
        for name in first_options
        if first_options[name] != second_options[name]
    }
    assert first_options.keys() == second_options.keys()
    assert changed == {
        "the_cid": ("1", "2"),
        "server_cid": ("10", "11"),
        "client_port": ("4997", "4999"),
        "client_port_alt": ("4444", "4446"),
    }


def test_the_first_connection_runs_with_an_ordinary_tests_options(build_tester):
    # Without a seed of its own, each run gets another number
    seed = {"seed": 5}
    pair = build_tester(parameters=seed).generate_run_command()
    ordinary = build_tester(ORDINARY, parameters=seed).generate_run_command()

    assert ordinary["command_binary"] == f"./build/{ORDINARY}"
    assert halves(pair)[1][1:] == ordinary["command_args"].split()
    assert pair["working_dir"] == ordinary["working_dir"] == MODEL


def test_a_system_model_makes_one_connection(build_tester):
    """Its folder holds no script for a pair, so nothing of the pair applies."""
    manager = build_tester(use_system_models=True)
    command = manager.generate_run_command()

    assert command["command_binary"] == f"./build/{SECOND}"
    assert "run_early_data_pair.sh" not in command["command_args"]
    assert "/apt/" in command["working_dir"]
    assert manager.tests_to_compile() == [SECOND]


def test_the_pair_belongs_to_quic_alone(build_tester):
    bgp = {"name": "bgp", "version": "rfc4271", "role": "client"}
    bgp["target"] = "picoquic_server"
    manager = build_tester(protocol=bgp)

    assert manager.get_protocol_name() == "bgp"
    assert manager.first_connection_test() is None
    assert manager.tests_to_compile() == [SECOND]


def test_a_version_without_a_second_connections_value_is_refused(build_tester):
    manager = build_tester()
    settings = manager.service_config_to_test.implementation.version_config
    del settings["parameters"]["client_port_2"]

    with pytest.raises(ValueError, match="must give client_port_2"):
        manager.generate_run_command()


def test_shadow_is_refused(build_tester):
    with pytest.raises(PluginLoadException, match="cannot run under shadow_ns"):
        build_tester(network="shadow_ns")
    assert build_tester(ORDINARY, network="shadow_ns")


@pytest.mark.parametrize("test", [SECOND, ORDINARY])
def test_the_ticket_and_the_limits_go_to_the_runs_output_folder(build_tester, test):
    environment = build_tester(test).environments

    values = {name: environment[name] for name in FILES}
    folder = {name: f"$EARLY_DATA_PATH/{file}" for name, file in FILES.items()}
    assert values == folder
    assert environment["EARLY_DATA_PATH"] == "/app/logs/artifacts"
    names = list(environment)
    assert names.index("EARLY_DATA_PATH") < min(names.index(name) for name in FILES)


def test_the_address_token_stays_where_every_tester_finds_it(build_tester):
    """Every QUIC tester reads this file, and crashes when it is missing."""
    environment = build_tester(ORDINARY).environments

    assert environment["NEW_TOKEN_FILE"] == "$PROTOCOL_PATH/last_new_token.txt"
    assert (SHIPPED_MODEL / "last_new_token.txt").is_file()


def test_a_path_that_the_configuration_names_is_kept(build_tester):
    environment = build_tester(
        environment={"SESSION_TICKET_FILE": "/opt/ticket/mine.txt"}
    ).environments

    assert environment["SESSION_TICKET_FILE"] == "/opt/ticket/mine.txt"
    assert environment["initial_max_data"] == "$EARLY_DATA_PATH/initial_max_data.txt"


def test_no_default_puts_the_pairs_files_in_the_model_folder():
    for name in FILES:
        assert "PROTOCOL_PATH" not in DEFAULT_ENVIRONMENT_VARIABLES[name]


class Container:
    """A folder in place of a container's /, with stand-ins for its programs.

    PANTHER's own environment plugins render the scripts, and these run whole: a
    Docker Compose entrypoint gives each command a shell of its own and ends at
    the first critical one that fails, while Localhost builds its image with all
    the compile commands in one shell and starts the tester whatever came of it.
    """

    # The stand-in ivyc writes a shell program as the tester
    IVYC = r"""name="${@: -1}"; name="${name%.ivy}"
echo "$name $*" >> "$CALLS"
[ "$name" = "$BROKEN" ] && eval "$FAILURE"
cat > "$name" <<'EOF'
#!/bin/bash
echo "> $(basename "$0") reads '$(cat "$SESSION_TICKET_FILE")'"
[ -z "$ZERORTT_TEST" ] || echo ticket > "$SESSION_TICKET_FILE"
echo test_completed
EOF
chmod +x "$name"
echo "$name" > "$name.cpp"
echo "$name" > "$name.h"
"""
    PROGRAMS = {
        "ivyc": IVYC,
        "sudo": "exit 0\n",
        "python3.10": "exit 0\n",
        "ldd": "exit 0\n",
        "ping": "exit 0\n",
        "tshark": "exit 0\n",
        "sleep": "exit 0\n",
        "hostname": "echo 10.0.0.9\n",
        "getent": "echo '10.0.0.5 name'\n",
        "setsid": 'exec "$@"\n',
        "timeout": 'shift\nexec "$@"\n',
    }
    # The folders of the image that the scripts name, where a path starts
    IMAGE_PATH = re.compile(
        r"(?<![\w$}/.-])(?=/(?:app|opt|root|tmp|etc/hosts|usr/local/lib/python3)\b)"
    )

    def __init__(self, folder, host, broken="", failure="exit 3"):
        """Lay out what the image holds.

        Args:
            folder: The folder that stands for the container's /.
            host: The test case that holds the service managers.
            broken: The test that the stand-in ivyc cannot compile.
            failure: The shell command that the stand-in runs for that test.
        """
        self.root = folder
        self.host = host
        # A run's logs lie in the test's folder; the analysis reads no others
        host.test_experiment_dir = folder
        self.manager = ivy_tester(host)
        self.model = Path(f"{folder}{MODEL}")
        for name in ("quic_tests/server_tests", "quic_utils"):
            (self.model / name).mkdir(parents=True)
        (self.model / "quic_utils" / "quic_ser_deser.h").touch()
        shutil.copy(SHIPPED_MODEL / "run_early_data_pair.sh", self.model)
        engine = folder / "opt" / "panther_ivy"
        for name in ("ivy/include/1.7", "ivy/lib", "lib"):
            (engine / name).mkdir(parents=True)
        picotls = folder / "opt" / "picotls"
        (picotls / "include" / "picotls").mkdir(parents=True)
        (picotls / "include" / "picotls.h").touch()
        (picotls / "libpicotls.a").touch()
        (folder / "app" / "coordination").mkdir(parents=True)
        for name in ("etc", "home", "tmp"):
            (folder / name).mkdir()
        (folder / "home" / ".bashrc").touch()
        programs = folder / "bin"
        programs.mkdir()
        for name, body in self.PROGRAMS.items():
            (programs / name).write_text("#!/bin/bash\n" + body)
            (programs / name).chmod(0o755)
        self.calls = folder / "calls"
        self.calls.touch()
        self.environment = {
            "PATH": f"{programs}:{os.environ['PATH']}",
            "HOME": str(folder / "home"),
            "TMPDIR": str(folder),
            "CALLS": str(self.calls),
            "BROKEN": broken,
            "FAILURE": failure,
        }
        self.logs = folder / "app" / "logs"

    def bash(self, script):
        """Run a rendered script, its image paths moved into the folder."""
        file = self.root / "script.sh"
        file.write_text(self.IMAGE_PATH.sub(str(self.root), script))
        return subprocess.run(
            ["/bin/bash", str(file)],
            env=self.environment,
            cwd=self.root,
            capture_output=True,
            timeout=120,
            check=False,
        ).returncode

    def docker_compose(self):
        """Run the tester's whole Docker Compose entrypoint."""
        rendered = self.root / "rendered"
        rendered.mkdir()
        environment = DockerComposeEnvironment(
            env_config_to_test=DockerComposeConfig(),
            output_dir=str(rendered),
            env_type="network_environment",
            env_sub_type="docker_compose",
            event_manager=self.host.event_manager,
        )
        environment.services_managers = self.host.service_managers
        environment.initialize(
            self.host.test_config,
            rendered,
            self.host.event_manager,
            self.host.global_config,
        )
        entrypoint = rendered / "entrypoint.sh"
        environment.generate_entrypoint_with_structured_args(
            self.manager,
            {"output_dir": str(rendered), "log_dir": str(rendered / "logs")},
            "now",
            entrypoint,
            rendered / "entrypoint_now.sh",
        )
        self.environment["ROLE"] = self.manager.role
        return self.bash(entrypoint.read_text())

    def localhost_single_container(self):
        """Run the tester's part of the image build, then the container's run.sh."""
        rendered = self.root / "rendered"
        rendered.mkdir()
        environment = LocalhostSingleContainerEnvironment(
            LocalhostSingleContainerConfig(),
            str(rendered),
            "network_environment",
            "localhost_single_container",
            self.host.event_manager,
        )
        environment.initialize(
            self.host.test_config,
            str(rendered),
            self.host.event_manager,
            self.host.global_config,
        )
        environment.ensure_service_images_available = lambda services: {
            service.service_name: "image:latest" for service in services
        }
        # Localhost builds its image in every test. Here nothing is built: the
        # Dockerfile's part for the tester and run.sh are run by hand below
        environment.build_environment_image = lambda dockerfile_path, image_name: None
        with patch(
            "panther.core.docker_builder.plugin_mixin"
            ".environment_manager_docker_mixin.DockerBuilder"
        ) as builder:
            builder.get_instance.return_value.build_image.return_value = "base:latest"
            environment.setup_environment(
                execution_environment=[],
                services_managers=self.host.service_managers,
                test_config=self.host.test_config,
                global_config=self.host.global_config,
                timestamp="now",
                plugin_manager=self.host.plugin_manager,
            )
        mark = "END_OF_THE_SERVICE_BUILD"
        builds = re.findall(
            rf"^RUN <<'{mark}'\n(.*?\n){mark}$",
            (rendered / "Dockerfile").read_text(),
            re.MULTILINE | re.DOTALL,
        )
        [build] = [build for build in builds if "ivyc " in build]
        built = self.bash(build)
        # As COPY --from=<service>_stage /app/logs /app/logs/<service>
        kept = self.root / "stage-logs"
        self.logs.rename(kept)
        self.logs.mkdir()
        self.logs = kept.rename(self.logs / self.manager.service_name)
        # The server is not here; its sign lets the tester's wait end
        for service in self.host.service_managers:
            if service is not self.manager:
                sign = f"server_ready_{service.service_name}"
                (self.root / "app/coordination" / sign).touch()
        self.bash((rendered / "run.sh").read_text())
        return built

    def compiled(self):
        """Return the tests that ivyc was called for, in order."""
        return [line.split()[0] for line in self.calls.read_text().splitlines()]

    def result(self):
        """Return PANTHER's own analysis of the tester's log folder."""
        outputs = {
            name: (self.logs / f"{name}.log").read_text()
            for name in ("stdout", "stderr")
            if (self.logs / f"{name}.log").exists()
        }
        return self.manager._analyze_service_outputs(
            self.manager.service_name, outputs, str(self.logs)
        )


ENVIRONMENTS = ("docker_compose", "localhost_single_container")


@pytest.mark.parametrize("network", ENVIRONMENTS)
@pytest.mark.parametrize(
    ("test", "tests"), [(SECOND, [FIRST, SECOND]), (ORDINARY, [ORDINARY])]
)
def test_a_run_compiles_runs_and_keeps_each_test(
    build_case, tmp_path, network, test, tests
):
    container = Container(tmp_path / "container", build_case(test, network=network))

    getattr(container, network)()
    assert container.compiled() == tests
    status = container.logs / "compile" / "compilation_status.txt"
    assert status.read_text() == "Compilation succeeded\n"
    log = (container.logs / "compile" / "ivy_compile.log").read_text()
    assert re.findall(r"^Compiling test (\S+) into ", log, re.MULTILINE) == tests
    printed = (container.logs / "stdout.log").read_text()
    said = [line for line in printed.splitlines() if line.startswith("> ")]
    tickets = ["", "ticket"] if test == SECOND else [""]
    assert said == [
        f"> {name} reads '{ticket}'" for name, ticket in zip(tests, tickets)
    ]
    result = container.result()
    assert result["compilation_succeeded"] is True
    assert result["verdict"] == "NO_VIOLATION_FOUND"

    kept = {path.name for path in (container.logs / "compile").iterdir()}
    assert {f"{name}{end}" for name in tests for end in ("", ".cpp", ".h")} <= kept
    artifacts = {path.name for path in (container.logs / "artifacts").iterdir()}
    assert {name for name in artifacts if "test" in name} == set(tests)
    if test == SECOND:
        assert set(FILES.values()) <= artifacts
    assert list((container.model / "build").iterdir()) == []


@pytest.mark.parametrize("network", ENVIRONMENTS)
@pytest.mark.parametrize(
    ("test", "broken", "called"),
    [
        (SECOND, FIRST, [FIRST]),
        (SECOND, SECOND, [FIRST, SECOND]),
        (ORDINARY, ORDINARY, [ORDINARY]),
    ],
)
@pytest.mark.parametrize(
    ("failure", "code"), [("exit 3", 3), ("kill -9 $$", 137)], ids=["fails", "killed"]
)
def test_a_test_that_does_not_compile_is_the_reason_of_the_result(
    build_case, tmp_path, network, test, broken, called, failure, code
):
    """No connection is made, and PANTHER's analysis says which compile failed."""
    container = Container(
        tmp_path / "container", build_case(test, network=network), broken, failure
    )

    getattr(container, network)()
    assert container.compiled() == called
    result = container.result()
    assert result["compilation_succeeded"] is False
    assert result["verdict"] == "INCONCLUSIVE"
    detail = result["error_messages"][0]
    status = container.logs / "compile" / "compilation_status.txt"
    said = f"Compilation failed with code {code}"
    if test == SECOND:
        said += f": {broken}"
    assert status.read_text() == f"{said}\n"
    if network == "docker_compose":
        # The failed command ends the entrypoint
        number = re.fullmatch(
            rf"The compile failed: command (\d+) exited {code}", detail
        ).group(1)
        steps = (container.logs / "compile" / "stdout.log").read_text()
        step = steps.split(f"=== Command {number} ===")[1].split("=== Command")[0]
        assert f" {broken}.ivy " in step
    else:
        assert detail == f"The compile failed: {said}"


@pytest.mark.parametrize("network", ENVIRONMENTS)
def test_the_first_tests_success_is_not_the_status_of_both(
    build_case, tmp_path, network
):
    """A run stopped during the second compile must not read as compiled."""
    no_status_yet = '[ ! -e "$HOME/../app/logs/compile/compilation_status.txt" ]'
    container = Container(
        tmp_path / "container",
        build_case(network=network),
        broken=SECOND,
        failure=f"{no_status_yet} || exit 3",
    )

    getattr(container, network)()
    assert container.compiled() == [FIRST, SECOND]
    status = container.logs / "compile" / "compilation_status.txt"
    assert status.read_text() == "Compilation succeeded\n"


def test_both_tests_are_compiled_with_the_services_iterations(build_tester):
    manager = build_tester(internal_iterations_per_test=77)
    commands = "\n".join(manager._build_test_compilation_commands())

    assert re.findall(r"test_iters=(\S+) (\S+)\.ivy", commands) == [
        ("77", FIRST),
        ("77", SECOND),
    ]


def test_an_ordinary_tests_compile_steps_name_only_that_test(build_tester):
    commands = build_tester(ORDINARY)._build_test_compilation_commands()

    assert not any(FIRST in command or SECOND in command for command in commands)
    [compile_line] = [command for command in commands if "ivyc " in command]
    assert compile_line.startswith("cd $PYTHON_IVY_DIR/ivy/include/1.7 && ")
    assert f" {ORDINARY}.ivy >> " in compile_line
