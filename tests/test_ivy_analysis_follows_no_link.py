"""The Ivy tester's analysis reads a run's files through no link in the test's folder.

A container can write in the folders that hold its logs, so it can put a link in
the place of a file or a folder. What stands behind such a link is another file of
the host: it is not read, and counts as missing. A pass of the tester does not stand
beside such a file when the file may have said that the run failed.
"""

import json
import os
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from panther.plugins.environments.network_environment.shadow_ns.shadow_ns import (
    ShadowNsEnvironment,
)
from panther.plugins.services.iut.quic.picoquic.picoquic import PicoquicServiceManager

from ..ivy_analysis_mixin import IvyAnalysisMixin
from . import test_minip_tester_gets_its_versions_settings as shipped

isolated_environment = shipped.isolated_environment
build_shipped = shipped.build_tester

TESTER = "ivy_tester"
IUT = "frr_server"
PASSED = "< show_tcp_accepted\n> send_open_message\ntest_completed\n"
HOST_LINE = "ERROR: a line of another file of the host"
CRASHED = "Segmentation fault (core dumped)\n"
NO_PASS = "The tester's pass does not count: "

# What a passing run leaves in the tester's log folder
TESTER_FILES = {
    "stdout.log": PASSED,
    "stderr.log": "Starting cycles = 100\n",
    "compile/compilation_status.txt": "Compilation succeeded\n",
    "compile/cmd-1-status.txt": "0\n",
    "runtime/stdout.log": "ran\n",
    f"{TESTER}_inspect.json": json.dumps(
        [{"State": {"Status": "exited", "Running": False, "ExitCode": 0}}]
    ),
}
IUT_FILES = {
    "stdout.log": "Starting RUNTIME phase\n",
    "stderr.log": "Starting RUNTIME phase\n",
}


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    service_name = TESTER

    def __init__(self, test_folder):
        self.logger = Mock()
        self.test_case = SimpleNamespace(
            test_experiment_dir=test_folder,
            service_managers=[self, SimpleNamespace(service_name=IUT)],
        )

    @property
    def warnings(self):
        """The text of each WARNING."""
        return [call.args[0] for call in self.logger.warning.call_args_list]


class Run:
    """The folder of a test whose tester passed, beside files outside it."""

    def __init__(self, root):
        self.folder = root / "run" / "0_test"
        self.outside = root / "outside"
        self.outside.mkdir()
        self.logs = self.folder / "logs"
        for service, files in ((TESTER, TESTER_FILES), (IUT, IUT_FILES)):
            for name, text in files.items():
                path = self.logs / service / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.analyzer = Analyzer(self.folder)
        # What the tested program's own manager names
        self.patterns = []

    def path(self, name, service=TESTER):
        """Return the path of a file or folder of a service."""
        return self.logs / service / name

    def move_behind_a_link(self, place):
        """Move a file or folder out of the test's folder and link it back."""
        target = self.outside / place.name
        shutil.move(str(place), str(target))
        place.symlink_to(target)

    def graded(self):
        """Return the analysis of what PANTHER collects: each output that exists."""
        collected = {}
        for kind, name in self.patterns:
            if os.path.exists(self.path(name, IUT)):
                collected[f"{kind}_{IUT}"] = {"Environment": str(self.path(name, IUT))}
        for service in (TESTER, IUT):
            for kind, name in (
                ("stdout", "stdout.log"),
                ("stderr", "stderr.log"),
                ("run_status", "run_status.txt"),
                ("test_results", "test_results.json"),
            ):
                path = self.path(name, service)
                if os.path.exists(path):
                    collected[f"{kind}_{service}"] = {"Environment": str(path)}
        return self.analyzer.analyze_outputs_with_data(collected)

    def assert_one_warning(self, place):
        """Check that a single WARNING was given, and that it names the place."""
        [warning] = self.analyzer.warnings
        assert warning.startswith(f"{place} ")
        assert warning.endswith(": it is not read, and counts as missing")


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)


def in_time(function):
    """Return a function's result; fail when it waits for a named pipe's writer."""
    results = []
    thread = threading.Thread(target=lambda: results.append(function()), daemon=True)
    thread.start()
    thread.join(20)
    assert results, "the analysis did not end"
    return results[0]


def test_a_run_without_links_passes_and_warns_of_nothing(run):
    result = run.graded()

    assert result["passed"] is True
    assert result["failures"] == []
    assert run.analyzer.warnings == []


@pytest.mark.parametrize("name", ["stdout.log", "stderr.log"])
def test_a_tested_programs_linked_log_brings_no_line_into_the_results(run, name):
    place = run.path(name, IUT)
    (run.outside / "file").write_text(f"{HOST_LINE}\nerror: exit code: 7\n")
    place.unlink()
    as_missing = run.graded()
    place.symlink_to(run.outside / "file")

    result = run.graded()

    assert HOST_LINE not in json.dumps(result)
    assert result == as_missing
    run.assert_one_warning(place)


# Each place that the grade of the tester's own row rests on, with the files that
# must be missing for the place to be asked, and the verdict when it is a link
OWN_PLACES = [
    ("stdout.log", (), "INCONCLUSIVE"),
    ("stderr.log", (), "INCONCLUSIVE"),
    (f"{TESTER}_inspect.json", (), "INCONCLUSIVE"),
    ("compile/compilation_status.txt", (), "INCONCLUSIVE"),
    (
        "compile/cmd-1-status.txt",
        ("compile/compilation_status.txt",),
        "INCONCLUSIVE",
    ),
    ("compile", (), "INCONCLUSIVE"),
    # Its files only show that the compile ended: without them it did not
    ("runtime", ("compile/compilation_status.txt",), "NO_VIOLATION_FOUND"),
]


@pytest.mark.parametrize("name,missing,verdict", OWN_PLACES)
def test_a_link_to_what_a_passing_tester_writes_makes_no_pass(
    run, name, missing, verdict
):
    for file in missing:
        run.path(file).unlink()
    assert run.graded()["passed"] is True
    run.move_behind_a_link(run.path(name))

    result = run.graded()

    assert result["passed"] is False
    assert result["detailed_results"][TESTER]["verdict"] == verdict
    run.assert_one_warning(run.path(name))


@pytest.mark.parametrize("level", ["logs", f"logs/{TESTER}"])
def test_a_link_in_place_of_the_log_folder_leaves_nothing_to_grade(run, level):
    run.move_behind_a_link(run.folder / level)

    result = run.graded()

    assert result["passed"] is False
    assert TESTER not in result["detailed_results"]
    run.assert_one_warning(run.folder / level)


FAILING = {
    "stderr.log": CRASHED,
    f"{TESTER}_inspect.json": json.dumps(
        [{"State": {"Status": "exited", "Running": False, "ExitCode": 139}}]
    ),
    "compile/compilation_status.txt": "Compilation failed with code 1\n",
}


@pytest.mark.parametrize("name", FAILING)
def test_a_failure_moved_behind_a_link_does_not_become_a_pass(run, name):
    """The rest of the tester's files say that it passed."""
    place = run.path(name)
    place.write_text(FAILING[name])
    # Only the file named here says how the compile ended
    run.path("compile/cmd-1-status.txt").unlink()
    run.path("stdout.log").write_text("Compilation succeeded\n" + PASSED)
    assert run.graded()["passed"] is False
    run.move_behind_a_link(place)

    result = run.graded()

    assert result["passed"] is False
    assert result["failures"] == [f"{NO_PASS}{place} is a link"]
    run.assert_one_warning(place)


def test_a_linked_phase_folder_beside_one_that_holds_files_leaves_the_pass(run):
    """Either folder shows that the compile ended."""
    run.path("compile/compilation_status.txt").unlink()
    run.path("post-compile").symlink_to(run.outside)
    (run.outside / "file").write_text("made\n")

    assert run.graded()["passed"] is True
    run.assert_one_warning(run.path("post-compile"))


@pytest.mark.parametrize(
    "kind,text",
    [("stderr", CRASHED), ("compile_status", "Compilation failed with code 1\n")],
)
def test_a_graded_output_is_known_by_its_key_and_not_by_its_name(run, kind, text):
    """An entrypoint may keep the tester's outputs in the folder of a phase."""
    shutil.move(str(run.path("compile")), str(run.outside / "compile"))
    run.path("stdout.log").write_text("Compilation succeeded\n" + PASSED)
    place = run.path("runtime/output")
    place.write_text(text)
    outputs = {
        f"stdout_{TESTER}": str(run.path("stdout.log")),
        f"{kind}_{TESTER}": str(place),
    }
    assert run.analyzer.analyze_outputs_with_data(outputs)["passed"] is False
    run.move_behind_a_link(place)

    result = run.analyzer.analyze_outputs_with_data(outputs)

    assert_the_pass_does_not_count(run, result, place)


@pytest.mark.skipif(os.geteuid() == 0, reason="root lists every folder")
def test_a_compile_folder_that_cannot_be_listed_hides_no_failed_command(run):
    """Its files can still be opened by their names, so only the listing fails."""
    place = run.path("compile")
    run.path("compile/compilation_status.txt").unlink()
    run.path("compile/cmd-1-status.txt").write_text("1\n")
    run.path("stdout.log").write_text("Compilation succeeded\n" + PASSED)
    assert run.graded()["passed"] is False
    place.chmod(0o100)

    result = run.graded()

    place.chmod(0o700)
    assert result["detailed_results"][TESTER]["verdict"] == "INCONCLUSIVE"
    assert result["failures"] == [
        f"{NO_PASS}{place} cannot be listed (Permission denied)"
    ]


def test_a_folder_that_cannot_be_listed_is_named_with_its_whole_path(run):
    compile_folder = run.path("compile")
    shutil.move(str(compile_folder), str(run.outside / "compile"))
    compile_folder.write_text("no folder")

    run.graded()

    reason = f"[Errno 20] Not a directory: '{compile_folder}'"
    assert f"Failed to list {compile_folder}: {reason}" in run.analyzer.warnings


def link_outside(run, place):
    place.symlink_to(run.outside / "file")


def link_inside(run, place):
    (run.folder / "file").write_text((run.outside / "file").read_text())
    place.symlink_to(run.folder / "file")


def chain_of_links(run, place):
    (run.outside / "first").symlink_to(run.outside / "file")
    place.symlink_to(run.outside / "first")


def link_to_nothing(run, place):
    place.symlink_to(run.outside / "nothing")


def named_pipe(run, place):
    os.mkfifo(place)


def folder(run, place):
    """PANTHER saves its record of a container by a rename, which replaces no folder."""
    place.mkdir()


def closed_file(run, place):
    if os.geteuid() == 0:
        pytest.skip("root opens every file")
    place.write_text("Starting RUNTIME phase\n")
    place.chmod(0)


PUTS = [
    link_outside,
    link_inside,
    chain_of_links,
    link_to_nothing,
    named_pipe,
    folder,
    closed_file,
]


@pytest.mark.parametrize("put", PUTS)
@pytest.mark.parametrize("name", ["stderr.log", f"{TESTER}_inspect.json"])
def test_whatever_stands_in_the_place_is_not_followed(run, name, put):
    place = run.path(name)
    (run.outside / "file").write_text(place.read_text())
    place.unlink()
    put(run, place)

    result = in_time(run.graded)

    assert result["passed"] is False
    assert result["detailed_results"][TESTER]["verdict"] == "INCONCLUSIVE"
    [failure] = result["failures"]
    assert failure.startswith(f"{NO_PASS}{place} ")
    run.assert_one_warning(place)


@pytest.mark.parametrize(
    "stdout,verdict",
    [
        ('assertion_failed("bgp_fsm.ivy: line 120")\n', "NON_COMPLIANT"),
        ("test_inconclusive(link_lost)\n", "INCONCLUSIVE"),
        (CRASHED, "TESTER_CRASH"),
    ],
)
def test_only_a_pass_changes_its_verdict(run, stdout, verdict):
    run.path("stdout.log").write_text(stdout)
    run.path("stderr.log").unlink()
    as_missing = run.graded()
    run.path("stderr.log").symlink_to(run.outside)

    result = run.graded()

    assert result["detailed_results"][TESTER]["verdict"] == verdict
    assert result == as_missing


def test_a_crash_that_the_container_shows_stays_a_crash(run):
    run.path(f"{TESTER}_inspect.json").write_text(FAILING[f"{TESTER}_inspect.json"])
    run.move_behind_a_link(run.path("stderr.log"))

    result = run.graded()

    assert result["detailed_results"][TESTER]["verdict"] == "TESTER_CRASH"
    assert result["failures"] == ["The tester exited 139 (signal 11)"]


def test_a_place_is_named_once_for_all_its_files_and_analyses(run):
    """PANTHER asks for the analysis when it hands over the outputs, and again."""
    run.move_behind_a_link(run.logs / IUT)
    run.move_behind_a_link(run.path("compile"))

    results = [run.graded(), run.graded()]

    assert results[0] == results[1]
    assert sorted(run.analyzer.warnings) == [
        f"{place} is a link: it is not read, and counts as missing"
        for place in (run.logs / IUT, run.path("compile"))
    ]


def test_a_place_that_was_refused_once_does_not_spoil_a_later_analysis(run):
    place = run.path("stderr.log")
    run.move_behind_a_link(place)
    assert run.graded()["passed"] is False
    place.unlink()
    place.write_text("")

    assert run.graded()["passed"] is True


@pytest.mark.parametrize("name", ["test_results.json", "run_status.txt"])
def test_a_linked_file_that_grades_nothing_leaves_the_pass(run, name):
    place = run.path(name)
    (run.outside / "file").write_text("{}")
    place.symlink_to(run.outside / "file")

    assert run.graded()["passed"] is True
    run.assert_one_warning(place)


def assert_the_pass_does_not_count(run, result, place):
    """Check that the tester passed, but for the place that was passed over."""
    assert result["passed"] is False
    assert result["detailed_results"][TESTER]["verdict"] == "INCONCLUSIVE"
    [failure] = result["failures"]
    assert failure.startswith(f"{NO_PASS}{place} ")
    run.assert_one_warning(place)


@pytest.mark.parametrize("put", PUTS)
def test_a_devices_fault_that_is_passed_over_does_not_become_a_pass(run, put):
    place = run.path("run_status.txt", IUT)
    place.write_text("139\n")
    assert run.graded()["detailed_results"][IUT]["verdict"] == "IUT_CRASH"
    place.rename(run.outside / "file")
    assert run.graded()["passed"] is True, "a missing one says nothing"
    put(run, place)

    assert_the_pass_does_not_count(run, in_time(run.graded), place)


@pytest.mark.parametrize(
    "kind,text",
    [("run_status", "139\n"), ("compile_status", "Compilation failed with code 1\n")],
)
def test_a_failure_of_another_service_is_known_by_its_key(run, kind, text):
    """Its file may have any name, in any folder."""
    place = run.path("runtime/status", IUT)
    place.parent.mkdir()
    place.write_text(text)
    outputs = {
        f"stdout_{TESTER}": str(run.path("stdout.log")),
        f"stderr_{IUT}": str(run.path("stderr.log", IUT)),
        f"{kind}_{IUT}": str(place),
    }
    assert run.analyzer.analyze_outputs_with_data(outputs)["passed"] is False
    run.move_behind_a_link(place)

    result = run.analyzer.analyze_outputs_with_data(outputs)

    assert_the_pass_does_not_count(run, result, place)


@pytest.mark.parametrize("put", PUTS)
@pytest.mark.parametrize("name", ["stdout.log", "stderr.log"])
def test_a_service_does_not_vanish_with_its_last_output(run, name, put):
    """An output that confirms no compile fails the run; no output at all does not."""
    for file in IUT_FILES:
        run.path(file, IUT).unlink()
    place = run.path(name, IUT)
    place.write_text("no such file\n")
    assert run.graded()["passed"] is False
    place.rename(run.outside / "file")
    assert run.graded()["passed"] is True, "a missing one says nothing"
    put(run, place)

    assert_the_pass_does_not_count(run, in_time(run.graded), place)


def test_a_service_does_not_vanish_with_the_output_of_a_phase(run):
    place = run.path("runtime/stdout.log", IUT)
    place.parent.mkdir()
    place.write_text("no such file\n")
    outputs = {
        f"stdout_{TESTER}": str(run.path("stdout.log")),
        f"runtime_stdout_{IUT}": str(place),
    }
    assert run.analyzer.analyze_outputs_with_data(outputs)["passed"] is False
    run.move_behind_a_link(place)

    result = run.analyzer.analyze_outputs_with_data(outputs)

    assert_the_pass_does_not_count(run, result, place)


@pytest.fixture
def quic_run(run):
    """A run against picoquic, whose outputs lie in the folders of its phases."""
    shutil.rmtree(run.logs / IUT)
    for name, text in (
        ("compile/stdout.log", ""),
        ("runtime/stdout.log", "a line\n"),
        ("runtime/stderr.log", "Starting RUNTIME phase\n"),
    ):
        run.path(name, IUT).parent.mkdir(parents=True, exist_ok=True)
        run.path(name, IUT).write_text(text)
    program = PicoquicServiceManager.__new__(PicoquicServiceManager)
    program.service_name = IUT
    run.analyzer.test_case.service_managers = [run.analyzer, program]
    run.patterns = [
        pair for pair in program.get_output_patterns() if "*" not in pair[1]
    ]
    return run


def test_a_quic_program_that_came_to_run_leaves_the_pass(quic_run):
    assert quic_run.graded()["passed"] is True
    assert quic_run.analyzer.warnings == []


@pytest.mark.parametrize(
    "name", ["runtime", "runtime/stderr.log", "compile/stdout.log"]
)
def test_a_quic_programs_outputs_do_not_vanish_behind_links_to_nothing(quic_run, name):
    run = quic_run
    run.path("runtime/stderr.log", IUT).write_text("no such file\n")
    assert run.graded()["passed"] is False
    for phase in ("compile", "runtime"):
        shutil.rmtree(run.path(phase, IUT))
    assert run.graded()["passed"] is True, "a missing one says nothing"
    place = run.path(name, IUT)
    place.parent.mkdir(exist_ok=True)
    link_to_nothing(run, place)

    assert_the_pass_does_not_count(run, run.graded(), place)


def test_a_quic_programs_outputs_do_not_vanish_behind_a_file(quic_run):
    """A plain file stands in the place of the folder that held them."""
    for phase in ("compile", "runtime"):
        shutil.rmtree(quic_run.path(phase, IUT))
    quic_run.path("runtime", IUT).write_text("no folder")

    result = quic_run.graded()

    assert result["detailed_results"][TESTER]["verdict"] == "INCONCLUSIVE"
    assert sorted(result["failures"]) == [
        f"{NO_PASS}{quic_run.path(name, IUT)} cannot be opened (Not a directory)"
        for name in ("runtime/stderr.log", "runtime/stdout.log")
    ]


def test_a_quic_programs_file_that_grades_nothing_leaves_the_pass(quic_run):
    for phase in ("compile", "runtime"):
        shutil.rmtree(quic_run.path(phase, IUT))
    place = quic_run.path("artifacts/sslkeylogfile.txt", IUT)
    place.parent.mkdir()
    link_to_nothing(quic_run, place)

    assert quic_run.graded()["passed"] is True
    assert quic_run.analyzer.warnings == []


def test_a_quic_programs_link_to_nothing_beside_a_read_output_leaves_the_pass(quic_run):
    place = quic_run.path("compile/stdout.log", IUT)
    place.unlink()
    link_to_nothing(quic_run, place)

    assert quic_run.graded()["passed"] is True


@pytest.mark.parametrize(
    "name",
    [f"logs/{TESTER}", f"logs/{TESTER}/stderr.log", "shadow-results/stderr.log"],
)
def test_shadows_own_folder_does_not_hide_a_link_to_nothing(run, name):
    """Without logs/<service> Shadow takes what lies in shadow-results/."""
    environment = SimpleNamespace(output_dir=run.folder)
    place = run.folder / name
    results = run.folder / "shadow-results"
    results.mkdir()
    (results / "stdout.log").write_text("Compilation succeeded\n" + PASSED)
    shutil.rmtree(run.logs / TESTER)
    assert (
        ShadowNsEnvironment._get_service_log_directory(environment, TESTER) == results
    )
    outputs = {
        f"stdout_{TESTER}": str(results / "stdout.log"),
        f"stderr_{IUT}": str(run.path("stderr.log", IUT)),
    }
    assert run.analyzer.analyze_outputs_with_data(outputs)["passed"] is True
    place.parent.mkdir(exist_ok=True)
    link_to_nothing(run, place)

    result = run.analyzer.analyze_outputs_with_data(outputs)

    assert_the_pass_does_not_count(run, result, place)


def test_shadows_own_folder_does_not_hide_another_services_link(run):
    results = run.folder / "shadow-results"
    results.mkdir()
    (results / "stdout.log").write_text("Compilation succeeded\n" + PASSED)
    place = run.path("run_status.txt", IUT)
    link_to_nothing(run, place)
    outputs = {
        f"stdout_{TESTER}": str(results / "stdout.log"),
        f"stderr_{IUT}": str(run.path("stderr.log", IUT)),
    }

    result = run.analyzer.analyze_outputs_with_data(outputs)

    assert_the_pass_does_not_count(run, result, place)


def test_a_log_that_leads_nowhere_leaves_the_pass_beside_a_read_one(run):
    place = run.path("stdout.log", IUT)
    place.unlink()
    link_to_nothing(run, place)

    assert run.graded()["passed"] is True


@pytest.mark.parametrize("target", ["folder", "nothing"])
def test_a_service_does_not_vanish_with_its_log_folder(run, target):
    place = run.logs / IUT
    shutil.move(str(place), str(run.outside / "folder"))
    assert run.graded()["passed"] is True, "a missing one says nothing"
    place.symlink_to(run.outside / target)

    assert_the_pass_does_not_count(run, run.graded(), place)


@pytest.mark.parametrize(
    "test_case", [None, SimpleNamespace(), SimpleNamespace(test_experiment_dir=None)]
)
def test_without_the_tests_folder_nothing_is_read_and_no_run_passes(run, test_case):
    run.analyzer.test_case = test_case

    result = run.graded()

    assert result["passed"] is False
    assert result["detailed_results"] == {}
    [warning] = run.analyzer.warnings
    assert warning.startswith("The folder of the test is not known")


def test_a_path_outside_the_tests_folder_is_not_read(run):
    file = run.outside / "stderr.log"
    file.write_text(HOST_LINE)

    result = run.analyzer.analyze_outputs_with_data({f"stderr_{IUT}": str(file)})

    assert result["detailed_results"] == {}
    [warning] = run.analyzer.warnings
    assert warning.startswith(f"{file} is not in the folder of the test")


def test_a_link_above_the_tests_folder_is_followed(run, tmp_path):
    """The user's own link, such as an outputs folder on another disk."""
    (tmp_path / "outputs").symlink_to(run.folder.parent)
    run.folder = tmp_path / "outputs" / run.folder.name
    run.logs = run.folder / "logs"
    run.analyzer = Analyzer(run.folder)

    assert run.graded()["passed"] is True
    assert run.analyzer.warnings == []


def test_the_folder_and_the_outputs_may_be_written_differently(run, monkeypatch):
    """The folder is relative to the working folder, some outputs are not."""
    monkeypatch.chdir(run.folder.parent)
    run.analyzer = Analyzer(Path(run.folder.name))
    run.logs = run.logs.resolve()

    assert run.graded()["passed"] is True
    assert run.analyzer.warnings == []


@pytest.mark.skipif(
    not shipped.BGP_EXAMPLE.is_file(),
    reason="this PANTHER is installed without its experiment-config folder",
)
def test_panther_gives_the_tester_the_folder_of_its_test(
    build_shipped, tmp_path, monkeypatch
):
    """The tester is built from a shipped example, and gets its outputs as in a run."""
    manager = build_shipped(shipped.BGP_EXAMPLE, "client")
    folder = Path(manager.test_case.test_experiment_dir)
    logs = folder / "logs" / manager.service_name
    logs.mkdir(parents=True)
    (logs / "stdout.log").write_text("Compilation succeeded\n" + PASSED)
    outputs = {f"stdout_{manager.service_name}": {"E": str(logs / "stdout.log")}}
    said = []
    monkeypatch.setattr(manager.logger, "warning", said.append)

    manager.set_collected_outputs(outputs)
    assert manager.analyze_outputs()["passed"] is True
    assert said == []

    (tmp_path / "file").write_text(CRASHED)
    (logs / "stderr.log").symlink_to(tmp_path / "file")
    outputs[f"stderr_{manager.service_name}"] = {"E": str(logs / "stderr.log")}
    manager.set_collected_outputs(outputs)
    assert manager.analyze_outputs()["passed"] is False
    [warning] = said
    assert warning.startswith(f"{logs / 'stderr.log'} is a link")
