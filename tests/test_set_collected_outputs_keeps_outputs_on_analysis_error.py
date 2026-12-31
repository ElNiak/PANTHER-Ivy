"""An Ivy tester keeps its collected outputs when their analysis raises ValueError.

``set_collected_outputs`` stores a dict of outputs and analyzes it. Outputs that
are not a dict are stored as ``{"raw_invalid_outputs": ...}`` and reported as an
invalid type. A ValueError that the analysis of a valid dict raises is an
analysis failure: the outputs stay stored as given, and both errors reported,
the analysis's own and that of ``set_collected_outputs``, name the analysis, not
an invalid type. When the analysis ends, the test results take its ``passed`` and
its ``failures``.

The tester is built through a stand-in host with the two real test-case mixins:
an experiment file is loaded with ``load_full_config`` and the mixins'
``setup_services`` creates its manager through a real ``PluginManager``. Each
test points ``DOCKER_HOST`` at a dead socket and ``HOME`` at a temporary folder,
restores the variables a ``DockerBuilder``'s first initialization writes, and
resets the ``PluginManager``, ``DockerBuilder`` and ``EventManager`` singletons
before and after it. The service-error events are read as the tester sends them, before
the event manager's duplicate check.
"""

import logging

import pytest

from panther.config import ConfigurationManager
from panther.core.docker_builder.docker_builder import DockerBuilder
from panther.core.events.emitter_registry import EmitterRegistry
from panther.core.events.service.events import ServiceErrorEvent
from panther.core.observer.management.event_manager import EventManager
from panther.core.test_cases.mixins.environment_management import (
    EnvironmentManagementMixin,
)
from panther.core.test_cases.mixins.service_management import ServiceManagementMixin
from panther.plugins.plugin_manager import PluginManager

SERVICE = "ivy_server"
INVALID_TYPE = "Outputs must be a dictionary"

EXPERIMENT = """\
tests:
  - name: "Ivy tester outputs"
    network_environment:
      type: "docker_compose"
    services:
      ivy_server:
        name: "ivy_server"
        implementation:
          type: "testers"
          name: "panther_ivy"
          test: quic_client_test_max
        protocol:
          name: "quic"
          version: "rfc9000"
          role: "server"
"""

DEAD_DOCKER_HOST = "unix:///nonexistent-panther-test.sock"

# The variables a DockerBuilder's first initialization writes into os.environ
# when it is built with no config and a non-empty DOCKER_HOST.
DOCKER_BUILDER_ENVIRONMENT = [
    ("DOCKER_BUILDKIT", "1"),
    ("COMPOSE_DOCKER_CLI_BUILD", "1"),
    ("DOCKER_PY_VERBOSE", "1"),
]


class CaseHost(EnvironmentManagementMixin, ServiceManagementMixin):
    """The two real test-case mixins, with the attributes setup_services reads."""


def reset_singletons():
    """Reset the PluginManager, DockerBuilder and EventManager singletons."""
    PluginManager.reset_singleton()
    DockerBuilder.reset_singleton()
    EventManager.reset_instance()


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    """Point HOME at a temporary folder and DOCKER_HOST at a dead socket."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOCKER_HOST", DEAD_DOCKER_HOST)
    for name, value in DOCKER_BUILDER_ENVIRONMENT:
        monkeypatch.setenv(name, value)


@pytest.fixture(autouse=True)
def fresh_singletons():
    """Reset the singletons before and after each test."""
    reset_singletons()
    yield
    reset_singletons()


@pytest.fixture
def tester(tmp_path, monkeypatch):
    """Return the Ivy tester's manager and the service errors it sends.

    The list holds every service-error event the manager hands to the event
    manager, in order, whether or not the event manager drops it as a repeat.
    """
    experiment_file = tmp_path / "experiment.yaml"
    experiment_file.write_text(EXPERIMENT)
    global_config, experiment = ConfigurationManager().load_full_config(
        str(experiment_file)
    )
    test = experiment.tests[0]
    event_manager = EventManager()
    host = CaseHost()
    host.logger = logging.getLogger("ivy-collected-outputs-test")
    host.test_name = test.name
    host.test_config = test
    host.services = test.services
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
    manager = {m.service_name: m for m in host.service_managers}[SERVICE]

    sent = []
    notify = manager.event_emitter.event_manager.notify

    def record(event, *args, **kwargs):
        if isinstance(event, ServiceErrorEvent):
            sent.append(event)
        return notify(event, *args, **kwargs)

    monkeypatch.setattr(manager.event_emitter.event_manager, "notify", record)
    return manager, sent


def test_a_value_error_in_the_analysis_keeps_the_outputs(tester, monkeypatch):
    manager, sent = tester
    outputs = {"ivy_stdout": "x"}

    def analysis_raises(collected):
        raise ValueError("bad analysis value")

    monkeypatch.setattr(manager, "analyze_outputs_with_data", analysis_raises)

    manager.set_collected_outputs(outputs)

    assert manager._collected_outputs == outputs
    messages = [event.data["error_message"] for event in sent]
    assert len(messages) == 2
    own = "Failed to set collected outputs (analysis failed"
    assert [m.startswith(own) for m in messages] == [False, True]
    assert all("ValueError: bad analysis value" in m for m in messages)
    assert not any(INVALID_TYPE in m for m in messages)


def test_outputs_that_are_not_a_dict_are_kept_raw_and_named_invalid(tester):
    manager, sent = tester
    outputs = ["not", "a", "dict"]

    manager.set_collected_outputs(outputs)

    assert manager._collected_outputs == {"raw_invalid_outputs": outputs}
    messages = [event.data["error_message"] for event in sent]
    assert len(messages) == 1
    assert INVALID_TYPE in messages[0]


@pytest.mark.parametrize("passed, failures", [(True, []), (False, ["a check failed"])])
def test_the_results_follow_the_analysis(tester, monkeypatch, passed, failures):
    """Success and errors are the analysis's ``passed`` and ``failures``."""
    manager, _ = tester
    analysis = manager.analyze_outputs_with_data({"ivy_stdout": "x"})
    assert {"passed", "failures"} <= set(analysis)
    analysis.update(passed=passed, failures=failures)
    monkeypatch.setattr(manager, "analyze_outputs_with_data", lambda _: analysis)

    manager.set_collected_outputs({"ivy_stdout": "x"})

    for results in (manager.get_test_results(), manager._do_run_tests()):
        assert (results["success"], results["errors"]) == (passed, failures)
