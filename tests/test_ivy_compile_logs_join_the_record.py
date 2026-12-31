"""The record of a run names an Ivy tester's compile logs, which grade nothing.

PANTHER collects a service's files by its general list and by the additional
files that the service names. The Ivy tester names its compile logs as
additional ones. Its analysis gets every collected file, so what a compile log
holds, however much it looks like a tester's output, must not change a result.

The files are registered and collected by PANTHER's own collector, on a folder
laid out as a Docker Compose run leaves it, and the tester is the real class.
"""

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from panther.core.outputs.output_environment_mixins import StandardOutputCollectorMixin
from panther.plugins.services.testers.panther_ivy.panther_ivy import (
    PantherIvyServiceManager,
)

TESTER = "ivy_tester"
OTHER_TESTER = "ivy_client"

PASSED = "< show_tcp_accepted\n> send_open_message\ntest_completed\n"
CUT_OFF = "< show_tcp_accepted\n"
VIOLATION = 'assertion_failed("bgp_fsm.ivy: line 120")\n'

# The tester's own files and the output type each one is collected under
OWN_FILES = {
    "pre_compile_output": "pre-compile/stdout.log",
    "pre_compile_errors": "pre-compile/stderr.log",
    "pre_compile_setup_log": "pre-compile/ivy_setup.log",
    "compile_output": "compile/stdout.log",
    "compile_errors": "compile/stderr.log",
    "compile_setup_log": "compile/ivy_setup.log",
    "compile_log": "compile/ivy_compile.log",
    "compile_result": "compile/compilation_status.txt",
    "post_compile_output": "post-compile/stdout.log",
    "post_compile_errors": "post-compile/stderr.log",
    "post_compile_log": "ivy_post_compile.log",
    "sslkeylog": "artifacts/sslkeylogfile.txt",
    "pcap": "{service_name}.pcap",
}

# Lines that would change a grade if they stood in the tester's own output
MISLEADING = (
    "Compilation failed\nerror: no such file\nSegmentation fault\n"
    'assumption_failed("x.ivy: line 1")\nassertion_failed("x.ivy: line 2")\n'
    "test_completed\nCompilation succeeded\n"
)


class Environment(StandardOutputCollectorMixin):
    """PANTHER's collector, as a network environment carries it."""

    def __init__(self, output_dir):
        self.logger = logging.getLogger("test_ivy_compile_logs_join_the_record")
        super().__init__()
        self.output_dir = str(output_dir)
        self.env_sub_type = "docker_compose"

    def collected(self, managers):
        """Return what the environment collects from the managers' folders."""
        self.register_service_outputs(managers, self.log_folder)
        return self.collect_outputs()

    def log_folder(self, service_name):
        """Return a service's log folder."""
        return Path(self.output_dir) / "logs" / service_name


def _tester(name=TESTER, protocol="bgp"):
    """Return an Ivy tester's manager that holds what collecting reads."""
    manager = PantherIvyServiceManager.__new__(PantherIvyServiceManager)
    manager.service_name = name
    manager.service_type_normalized = "TESTERS"
    manager.service_protocol = SimpleNamespace(name=protocol)
    manager._output_patterns = manager._get_default_output_patterns()
    return manager


def _run_folder(environment, stdout, name=TESTER, own_text="made\n"):
    """Write a finished run's files into a tester's log folder.

    Every file of the tester's own holds own_text but the compile's result,
    which says that the compile succeeded.
    """
    folder = environment.log_folder(name)
    for file in OWN_FILES.values():
        path = folder / file.format(service_name=name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(own_text)
    (folder / "compile" / "compilation_status.txt").write_text(
        "Compilation succeeded\n"
    )
    (folder / "stdout.log").write_text(stdout)
    (folder / "stderr.log").write_text("")
    state = {"Status": "exited", "Running": False, "ExitCode": 0}
    (folder / f"{name}_inspect.json").write_text(json.dumps([{"State": state}]))
    return folder


@pytest.mark.parametrize("protocol", ["quic", "bgp", "minip"])
def test_the_record_names_each_of_the_testers_own_files(tmp_path, protocol):
    environment = Environment(tmp_path)
    folder = _run_folder(environment, PASSED)

    collected = environment.collected([_tester(protocol=protocol)])

    expected = {"stdout": "stdout.log", "stderr": "stderr.log", **OWN_FILES}
    assert collected == {
        f"{output_type}_{TESTER}": str(folder / file.format(service_name=TESTER))
        for output_type, file in expected.items()
    }


def test_a_file_that_a_run_did_not_leave_is_not_named(tmp_path):
    environment = Environment(tmp_path)
    folder = environment.log_folder(TESTER)
    (folder / "compile").mkdir(parents=True)
    (folder / "stdout.log").write_text("")
    (folder / "compile" / "stderr.log").write_text("error\n")

    assert environment.collected([_tester()]) == {
        f"stdout_{TESTER}": str(folder / "stdout.log"),
        f"compile_errors_{TESTER}": str(folder / "compile" / "stderr.log"),
    }


def test_a_service_name_is_no_pattern(tmp_path):
    environment = Environment(tmp_path)
    folder = environment.log_folder("ivy[1]")
    folder.mkdir(parents=True)
    (folder / "ivy1.pcap").write_text("another capture")
    (folder / "ivy[1].pcap").write_text("capture")

    assert environment.collected([_tester("ivy[1]")]) == {
        "pcap_ivy[1]": str(folder / "ivy[1].pcap")
    }


def test_the_general_list_stays_and_gains_no_compile_file():
    """An entrypoint makes each file of that list, empty, before the compile."""
    paths = _tester().get_output_file_paths()

    assert paths["stdout"] == "/app/logs/stdout.log"
    assert paths["stderr"] == "/app/logs/stderr.log"
    assert not [path for path in paths.values() if "compile" in path]


@pytest.mark.parametrize("stdout", [PASSED, CUT_OFF, VIOLATION, ""])
def test_what_the_compile_logs_hold_changes_no_result(tmp_path, stdout):
    results = []
    for number, own_text in enumerate(["made\n", MISLEADING]):
        environment = Environment(tmp_path / str(number))
        _run_folder(environment, stdout, own_text=own_text)
        tester = _tester()
        tester.test_case = SimpleNamespace(test_experiment_dir=tmp_path)
        collected = environment.collected([tester])
        assert f"compile_log_{TESTER}" in collected
        results.append(tester.analyze_outputs_with_data(collected))
        # The same as when only the general list's files are collected
        graded = {
            key: path
            for key, path in collected.items()
            if key in (f"stdout_{TESTER}", f"stderr_{TESTER}")
        }
        assert tester.analyze_outputs_with_data(graded) == results[-1]

    assert results[0] == results[1]
    assert results[0]["passed"] is (stdout == PASSED)


def test_a_second_testers_compile_logs_change_no_result(tmp_path):
    """Its row is not graded by its text, but its compile markers count."""
    environment = Environment(tmp_path)
    _run_folder(environment, PASSED)
    _run_folder(environment, PASSED, OTHER_TESTER, MISLEADING)
    tester = _tester()
    tester.test_case = SimpleNamespace(test_experiment_dir=tmp_path)
    collected = environment.collected([tester, _tester(OTHER_TESTER)])
    assert f"compile_result_{OTHER_TESTER}" in collected
    graded = {k: v for k, v in collected.items() if k.startswith("std")}

    result = tester.analyze_outputs_with_data(collected)

    assert result == tester.analyze_outputs_with_data(graded)
    assert result["detailed_results"][OTHER_TESTER]["compilation_succeeded"] is False


def test_the_testers_log_folder_is_the_one_that_holds_its_plain_stdout(tmp_path):
    """There lie docker inspect's record and compile/, which the grade reads."""
    environment = Environment(tmp_path)
    folder = _run_folder(environment, PASSED)
    tester = _tester()
    collected = environment.collected([tester])
    own_files_first = dict(reversed(list(collected.items())))

    for outputs in (collected, own_files_first):
        assert tester._service_log_folder(outputs, TESTER) == str(folder)
