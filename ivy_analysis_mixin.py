import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, TextIO, Tuple

from panther.core.command_processor import masked_output
from panther.plugins.environments.network_environment.link_safe_copy import (
    RefusedPlaceError,
    names_below,
    opener_below,
)

from ._shared import determine_verdict

# compile/cmd-N-status.txt: the exit code of compile command N, written by the
# Docker Compose entrypoint.
_COMMAND_STATUS_FILE = re.compile(r"cmd-(\d+)-status\.txt")

# The tester's configured cycle budget (test_iters), which ivy_to_cpp.py's
# generated main prints once per run before its generator loop. The tester never
# prints how many cycles it ran. With several runs (the iterations execution
# environment, the two connections of an early-data test, or a command_override
# with runs=N) the line repeats with the same value, so the row holds it once.
_CYCLE_BUDGET_LINE = re.compile(r"Starting cycles = (\d+)")

# Phase folders written only after the compile ends; any file in one shows the
# compile finished.
_PHASES_AFTER_COMPILE = ("post-compile", "runtime")

# A BabbleSim device's exit status, as its entrypoint records it:
# 255 is a fatal-error exit, 128+n a death by signal n. Any other status is no
# fault: 0 a normal end, 124 a run timeout, an empty file a teardown.
_FATAL_ERROR_STATUS = 255
_SIGNAL_STATUS_BASE = 128
# The exit status of the timeout command: the one that bounds the run, or
# another inside it. The status alone does not tell them apart.
_TIMEOUT_STATUS = 124


# A byte that is no text, as open reads it with errors="surrogateescape"
_NO_TEXT = re.compile("[\udc80-\udcff]")

# The output types whose text grades the tester's own row.
_GRADED_OUTPUTS = ("stdout", "stderr", "compile_status")
# The status files. Only they can fail a run from another service's row: its
# stdout and stderr can only confirm its compile, so one of them missing helps
# no pass.
_STATUS_OUTPUTS = ("run_status", "compile_status")
# The files that a row of any other service can come from, with their output types
_SERVICE_FILES = {
    "stdout.log": "stdout",
    "stderr.log": "stderr",
    "run_status.txt": "run_status",
}


class _PassedOverError(FileNotFoundError):
    """A file or folder that is not read, and so counts as a missing one."""


def _integer_or_none(value: Any) -> Optional[int]:
    """Return an inspect field that holds an integer, else None.

    Args:
        value: The field's value; JSON's true and false are not integers.

    Returns:
        The integer, or None.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


# A time in docker inspect: seconds, a fraction of up to nine digits, a zone
_DOCKER_TIME = re.compile(
    r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(?:Z|([+-]\d\d:\d\d))"
)


def _seconds_run(state: Dict[str, Any]) -> Optional[float]:
    """Return how long a container ran, by docker inspect's State.

    Args:
        state: The State object. StartedAt and FinishedAt are those of the
            container's last start; Docker writes the year 1 for a time that
            has not come.

    Returns:
        The seconds between the two times, to a tenth, or None when the
        container still runs, never started, or one of the times cannot be
        read.
    """
    if state.get("Running") is True:
        return None
    times = []
    for field in ("StartedAt", "FinishedAt"):
        value = state.get(field)
        parts = _DOCKER_TIME.fullmatch(value) if isinstance(value, str) else None
        if parts is None:
            return None
        seconds, fraction, zone = parts.groups()
        try:
            time = datetime.fromisoformat(seconds + (zone or "+00:00"))
        except ValueError:
            return None
        if time.year == 1:
            return None
        times.append((time, float(fraction or 0)))
    (start, start_fraction), (end, end_fraction) = times
    ran = (end - start).total_seconds() + end_fraction - start_fraction
    return round(ran, 1) if ran >= 0 else None


class IvyAnalysisMixin:
    """
    Mixin for Ivy test output analysis with refactored methods.

    This mixin extracts and refactors the massive 241-line analyze_outputs()
    method into smaller, focused methods following PANTHER conventions.

    A container can write in the folders read here, so it can put a link in the
    place of a file or a folder. What the analysis reads is opened through no
    link below the test's folder: test_case.test_experiment_dir, which no
    container can replace. A place that holds a link, or anything else that cannot
    be opened as a file, counts as missing.
    """

    # For the current analysis, why files were not read that could have said that
    # the run is no pass
    _denials_passed_over: Sequence[str] = ()
    # For the current analysis, the files that bytes were left out of
    _files_with_raw_bytes: Sequence[str] = ()

    def analyze_outputs_with_data(
        self, collected_outputs: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Analyze collected outputs to determine test success/failure.

        Only the row of the manager's own service (service_name) is graded by
        its text. A manager without a service_name grades no row by its text,
        so its run never passes.

        A file that is a link, that lies below one, or that is there but cannot be
        opened counts as missing. One WARNING names the place, however many files it
        keeps out. A pass of the tester's own row becomes INCONCLUSIVE when such a
        file, of the tester or of another service, could have failed the run. When
        the test's folder is not known nothing is read, so no run passes.

        Args:
            collected_outputs: Dictionary of collected outputs from services

        Returns:
            Dict[str, Any]: Analysis results
        """
        self.logger.info("Analyzing outputs from test execution")
        if self.logger.isEnabledFor(logging.DEBUG):
            self.logger.debug(
                "Collected outputs: %s", masked_output(str(collected_outputs))
            )

        self._denials_passed_over = []
        self._files_with_raw_bytes = []

        # Organize outputs by service
        service_outputs = self._organize_outputs_by_service(collected_outputs)
        self._note_what_was_not_collected(collected_outputs, service_outputs)

        # Analyze each service
        detailed_results = {}
        all_failures = []
        device_faults = []
        seen_failures = set()

        own_name = getattr(self, "service_name", None)
        for service_name, outputs in service_outputs.items():
            # Only the tester's own compile files are read; every other row
            # takes its compile markers from its output alone.
            log_folder = (
                self._service_log_folder(collected_outputs, service_name)
                if service_name == own_name
                else None
            )
            detailed_results[service_name] = self._analyze_service_outputs(
                service_name, outputs, log_folder
            )

        # The tester's own row is read first, so its verdict detail opens the
        # failures; the other rows follow in their order. A device's recorded
        # fault goes right after that detail: it is a likely cause of the
        # tester's trouble, and the summary names only the first failures.
        after_verdict = 0
        for service_name in sorted(detailed_results, key=lambda n: n != own_name):
            service_result = detailed_results[service_name]
            verdict = service_result.get("verdict", "UNKNOWN")
            by_device_status = service_result.get("graded_by_device_status", False)
            row_failures = device_faults if by_device_status else all_failures
            if verdict != "UNKNOWN":
                # Decisive IVY verdict — only NO_VIOLATION_FOUND is a pass
                if verdict != "NO_VIOLATION_FOUND":
                    for msg in service_result["error_messages"]:
                        if msg not in seen_failures:
                            seen_failures.add(msg)
                            row_failures.append(msg)
            elif not service_result["execution_successful"]:
                for msg in service_result["error_messages"]:
                    if msg not in seen_failures:
                        seen_failures.add(msg)
                        row_failures.append(msg)
            if service_name == own_name and all_failures:
                after_verdict = 1
        all_failures[after_verdict:after_verdict] = device_faults

        # Test passes only if at least one decisive verdict is NO_VIOLATION_FOUND,
        # no decisive verdict is negative, and all compilations succeeded
        decisive = {
            name: r.get("verdict", "UNKNOWN")
            for name, r in detailed_results.items()
            if r.get("verdict", "UNKNOWN") != "UNKNOWN"
        }
        # A row graded by its device status has no compile of its own to check.
        all_compilations_succeeded = all(
            r.get("compilation_succeeded", False)
            for r in detailed_results.values()
            if not r.get("graded_by_device_status", False)
        )
        if decisive:
            passed = (
                all(v == "NO_VIOLATION_FOUND" for v in decisive.values())
                and all_compilations_succeeded
            )
        else:
            # No IVY-specific verdict — cannot positively confirm success
            passed = False

        # Generate summary
        analysis_summary = self._generate_analysis_summary(passed, all_failures)

        return {
            "passed": passed,
            "analysis_summary": analysis_summary,
            "detailed_results": detailed_results,
            "failures": all_failures,
        }

    def analyze_ivy_outputs(self) -> Dict[str, Any]:
        """
        Analyze collected outputs for Ivy tests.

        Wrapper method that uses the collected_outputs from the service manager
        and delegates to the core analyze_outputs_with_data method.

        Returns:
            Dict[str, Any]: Analysis results with passed/failed status
        """
        if not hasattr(self, "collected_outputs") or not self.collected_outputs:
            self.logger.warning("No collected outputs available for analysis")
            return {
                "passed": False,
                "analysis_summary": "No outputs to analyze",
                "detailed_results": {},
                "failures": ["No collected outputs available"],
            }

        return self.analyze_outputs_with_data(self.collected_outputs)

    def _organize_outputs_by_service(
        self, collected_outputs: Dict[str, Any]
    ) -> Dict[str, Dict[str, str]]:
        """
        Reorganize outputs by service name for easier analysis.

        Bytes that are no text do not hide the rest of an output: they are left
        out. A status file that holds one is not read.

        Args:
            collected_outputs: Raw collected outputs

        Returns:
            Dict organized by service name
        """
        service_outputs = {}
        passed_over: Dict[str, List[_PassedOverError]] = {}

        for output_key, env_data in collected_outputs.items():
            # Extract service name and output type from key
            service_name, output_type = self._parse_output_key(output_key)

            if not service_name:
                continue

            # Get file content. A damaged status must not be taken for a sound one
            strict = output_type in _STATUS_OUTPUTS
            own_row = service_name == getattr(self, "service_name", None)
            try:
                content = self._read_output_content(env_data, strict)
            except _PassedOverError as e:
                if output_type in (_GRADED_OUTPUTS if own_row else _STATUS_OUTPUTS):
                    self._note_denial_passed_over(e)
                passed_over.setdefault(service_name, []).append(e)
                continue
            if content is not None:
                if own_row and output_type == "stdout":
                    self._note_a_hidden_mark(self._output_path(env_data), content)
                if service_name not in service_outputs:
                    service_outputs[service_name] = {}
                if output_type in service_outputs[service_name]:
                    service_outputs[service_name][output_type] += "\n" + content
                else:
                    service_outputs[service_name][output_type] = content

        # A row that confirms no compile fails the run; a row that is gone does not
        for service_name, errors in passed_over.items():
            if service_name not in service_outputs:
                for error in errors:
                    self._note_denial_passed_over(error)

        return service_outputs

    def _note_a_hidden_mark(self, path: Optional[str], text: str) -> None:
        """Note a test_inconclusive line that raw data can hide in the tester's stdout.

        Letters among the raw bytes stay in the text. On the line of that mark they
        keep it from being read, and a test_completed after it would then pass. A
        mark that is read outranks a pass, so noting it too changes nothing.

        Args:
            path: The file's path
            text: Its text, without the bytes that are no text
        """
        if path in self._files_with_raw_bytes and "test_inconclusive(" in text:
            reason = (
                f"raw bytes stand on or near the line of test_inconclusive in {path}"
            )
            self._note_denial_passed_over(_PassedOverError(reason))

    def _note_what_was_not_collected(
        self,
        collected_outputs: Dict[str, Any],
        service_outputs: Dict[str, Dict[str, str]],
    ) -> None:
        """Note the links to nothing that could hide a failure.

        PANTHER collects no link that leads nowhere, so the outputs do not tell of
        one. It is looked for by name, in logs/<service> of the test's folder. The
        tester's stderr is looked for beside its stdout too: Shadow can collect both
        from another folder.

        Args:
            collected_outputs: Raw collected outputs
            service_outputs: What was read of them, by service
        """
        own_name = getattr(self, "service_name", None)
        log_folder = self._service_log_folder(collected_outputs, own_name)
        if not log_folder:
            return  # Without its stdout the tester does not pass
        stderr = os.path.join(log_folder, "stderr.log")
        try:
            logs = self._test_folder_of(stderr) / "logs"
        except _PassedOverError:
            return  # Nor when its stdout was not read
        self._note_if_passed_over(stderr)
        self._note_if_passed_over(str(logs / own_name / "stderr.log"))
        for manager in getattr(self.test_case, "service_managers", ()):
            name = manager.service_name
            if name == own_name:
                continue
            for file, output_type in self._files_of_a_row(manager).items():
                if name not in service_outputs or output_type in _STATUS_OUTPUTS:
                    self._note_if_passed_over(str(logs / name / file))

    def _files_of_a_row(self, manager: Any) -> Dict[str, str]:
        """Return the files that another service's row can come from.

        They are those that every service has and those that the service's manager
        names itself: PANTHER's QUIC programs keep theirs in a folder for each
        phase.

        Args:
            manager: The service's manager

        Returns:
            The output type of each file, by its name in the service's log folder.
        """
        files = dict(_SERVICE_FILES)
        if hasattr(manager, "get_output_patterns"):
            name = manager.service_name
            for kind, file in manager.get_output_patterns():
                _, output_type = self._parse_output_key(f"{kind}_{name}")
                if output_type:
                    files[file.replace("{service_name}", name)] = output_type
        return files

    def _parse_output_key(self, output_key: str) -> Tuple[Optional[str], Optional[str]]:
        """
        Parse output key to extract service name and output type.

        Keys from Docker Compose output collector follow the format
        ``{phase}_{type}_{service_name}`` – for example:
        - ``runtime_stdout_ivy_server``
        - ``compilation_status_ivy_server``
        - ``compile_stderr_ivy_server``
        - ``run_status_<iut service>``: a BabbleSim device's recorded exit
          status, from ``run_status.txt``

        Args:
            output_key: Key like "runtime_stderr_ivy_server" or
                "compilation_status_ivy_server"

        Returns:
            Tuple of (service_name, output_type) or (None, None)
        """
        # Infix patterns – matched as substrings inside the key.
        # Order matters: more specific patterns first to avoid partial matches.
        infix_patterns = [
            ("_compilation_status_", "compile_status"),
            ("_compile_status_", "compile_status"),
            ("_test_results_", "test_results"),
            ("_ivy_log_", "ivy_log"),
            ("_stderr_", "stderr"),
            ("_stdout_", "stdout"),
        ]

        for pattern, output_type in infix_patterns:
            if pattern in output_key:
                parts = output_key.split(pattern)
                if len(parts) > 1:
                    return parts[1], output_type

        # Prefix patterns – keys that start with the type directly.
        prefix_patterns = [
            ("run_status_", "run_status"),
            ("compilation_status_", "compile_status"),
            ("compile_status_", "compile_status"),
            ("runtime_stdout_", "stdout"),
            ("runtime_stderr_", "stderr"),
            ("compile_stdout_", "stdout"),
            ("compile_stderr_", "stderr"),
            ("stderr_", "stderr"),
            ("stdout_", "stdout"),
            ("test_results_", "test_results"),
        ]

        for prefix, output_type in prefix_patterns:
            if output_key.startswith(prefix):
                return output_key[len(prefix) :], output_type

        return None, None

    def _read_output_content(self, env_data: Any, strict: bool) -> Optional[str]:
        """
        Read content from output file.

        Args:
            env_data: Environment data containing file path
            strict: As for _read_text

        Returns:
            File content or None

        Raises:
            _PassedOverError: When the file is not read because of what stands in
                its place.
        """
        file_path = self._output_path(env_data)

        if file_path:
            try:
                return self._read_text(file_path, strict)
            except _PassedOverError:
                raise
            except Exception as e:
                self.logger.warning(f"Failed to read {file_path}: {e}")

        return None

    def _read_text(self, path: str, strict: bool = True) -> str:
        """Return a file's text, read through no link below the test's folder.

        Args:
            path: File path
            strict: Whether a byte that is no text makes the whole file no text.
                Otherwise such bytes are left out, and one WARNING names the file.

        Returns:
            The text.

        Raises:
            _PassedOverError: When a link or anything else that cannot be opened as
                a file stands there, when a folder on the way is a link, or when the
                file is not known to lie in the test's folder. A WARNING names it.
            OSError: When the file is missing or cannot be read.
            UnicodeDecodeError: When it is no text and strict is true.
        """
        with self._open(path, "strict" if strict else "surrogateescape") as f:
            text = f.read()
        if strict:
            return text
        readable = _NO_TEXT.sub("", text)
        if len(readable) < len(text):
            self._files_with_raw_bytes = [*self._files_with_raw_bytes, path]
            self._warn_once(f"{path} holds bytes that are no text: they are left out")
        return readable

    def _open(self, path: str, errors: str = "strict") -> TextIO:
        """Open a file for reading, through no link below the test's folder.

        Args:
            path: File path
            errors: What reading does with a byte that is no text, as open takes it

        Returns:
            The open file.

        Raises:
            _PassedOverError: As for _read_text.
            FileNotFoundError: When the file is missing.
        """
        opener = opener_below(self._test_folder_of(path))
        try:
            return open(path, "r", errors=errors, opener=opener)
        except RefusedPlaceError as e:
            raise self._pass_over(e.reason) from e
        except FileNotFoundError:
            raise
        except OSError as e:
            # Such as a folder, or a file that only its owner may read
            raise self._pass_over(f"{path} cannot be opened ({e.strerror})") from e

    def _names_in(self, folder: str) -> List[str]:
        """Return the names in a folder, listed as _read_text reads a file.

        Args:
            folder: Folder path

        Returns:
            The names.

        Raises:
            _PassedOverError: When the folder or one on the way to it is a link, or
                when it is not known to lie in the test's folder. A WARNING names it.
            OSError: When the folder is missing or cannot be listed.
        """
        test_folder = self._test_folder_of(folder)
        try:
            return names_below(test_folder, Path(folder))
        except RefusedPlaceError as e:
            raise self._pass_over(e.reason) from e
        except OSError as e:
            # The system was given one name at a time: the error names the path
            raise OSError(e.errno, e.strerror, folder) from None

    def _test_folder_of(self, path: str) -> Path:
        """Return the test's folder, when a path lies below it.

        The network environments write their paths as the test case writes its
        folder; the execution environments resolve it first.

        Args:
            path: The path of a file or folder

        Returns:
            The folder, in the form that the path begins with.

        Raises:
            _PassedOverError: When the folder is not known or the path does not
                lie below it. A WARNING says so.
        """
        test_case = getattr(self, "test_case", None)
        folder = getattr(test_case, "test_experiment_dir", None)
        if folder is None:
            raise self._pass_over("The folder of the test is not known")
        for form in (Path(folder), Path(folder).resolve()):
            if form in Path(path).parents:
                return form
        raise self._pass_over(f"{path} is not in the folder of the test")

    def _pass_over(self, reason: str) -> _PassedOverError:
        """Name what is not read in a WARNING, unless one did before.

        Args:
            reason: The place and what stands there.

        Returns:
            The error to raise.
        """
        self._warn_once(f"{reason}: it is not read, and counts as missing")
        return _PassedOverError(reason)

    def _warn_once(self, text: str) -> None:
        """Give a WARNING, unless the same one was given in an earlier analysis."""
        # PANTHER asks for the analysis more than once
        given: Set[str] = vars(self).setdefault("_warnings_given", set())
        if text not in given:
            given.add(text)
            self.logger.warning(text)

    def _note_denial_passed_over(self, error: _PassedOverError) -> None:
        """Keep why a file was not read that could have kept the run from passing."""
        reason = str(error)
        if reason not in self._denials_passed_over:
            self._denials_passed_over = [*self._denials_passed_over, reason]

    def _output_path(self, env_data: Any) -> Optional[str]:
        """Return an output's file path.

        Args:
            env_data: A path, or {environment: path} as collected live.

        Returns:
            The path, or None when there is none.
        """
        if isinstance(env_data, dict):
            file_path = list(env_data.values())[0] if env_data else None
        else:
            file_path = env_data
        return file_path if file_path and isinstance(file_path, str) else None

    def _service_log_folder(
        self, collected_outputs: Dict[str, Any], service_name: str
    ) -> Optional[str]:
        """Return a service's log folder: the folder holding its stdout file.

        Args:
            collected_outputs: Raw collected outputs
            service_name: Name of the service

        Returns:
            The folder, or None when no stdout path is collected for the service.
        """
        for output_key, env_data in collected_outputs.items():
            name, output_type = self._parse_output_key(output_key)
            if name == service_name and output_type == "stdout":
                file_path = self._output_path(env_data)
                if file_path:
                    return os.path.dirname(file_path)
        return None

    def _read_small_file(self, path: str) -> Optional[str]:
        """Read a status file of the tester's own; a missing one is not an error.

        Args:
            path: File path

        Returns:
            The content, or None when the file is missing, unreadable or no
            text. All but a missing file are named in a WARNING.
        """
        try:
            return self._read_text(path)
        except _PassedOverError as e:
            self._note_denial_passed_over(e)
            return None
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as e:
            self.logger.warning(f"Failed to read {path}: {e}")
            return None

    def _read_compile_evidence(self, log_folder: str) -> Optional[Dict[str, Any]]:
        """Read how far a tester's compile got from its compile/ status files.

        compilation_status.txt is written by the command that runs the Ivy
        compile, right after it, and says how the compile ended;
        cmd-N-status.txt holds compile command N's exit code. A failing command
        stops the script, so one that fails before the compile leaves no
        compilation_status.txt. Some runs keep no status file for the last
        compile command although the compile finished; a later phase folder
        holding files shows that it did.

        Args:
            log_folder: The tester's log folder

        Returns:
            None when the folder holds no status file, or cannot be listed and
            shows none, which a WARNING names. Otherwise a dict whose
            "state" is "compiled"; "failed", with "command" and "exit_code" (or
            "status", the status file's text); or "unfinished", with "command",
            the last command that exited.
        """
        compile_dir = os.path.join(log_folder, "compile")
        status_text = self._read_small_file(
            os.path.join(compile_dir, "compilation_status.txt")
        )
        if status_text is not None and "compilation succeeded" in status_text.lower():
            return {"state": "compiled"}

        commands = []
        try:
            names = self._names_in(compile_dir)
        except FileNotFoundError:
            names = []
        except OSError as e:
            self.logger.warning(f"Failed to list {compile_dir}: {e}")
            # The status of a command that failed can be among its files
            self._note_denial_passed_over(
                _PassedOverError(f"{compile_dir} cannot be listed ({e.strerror})")
            )
            names = []
        for name in names:
            match = _COMMAND_STATUS_FILE.fullmatch(name)
            if match:
                code = self._read_small_file(os.path.join(compile_dir, name))
                if code is not None:
                    commands.append((int(match.group(1)), code.strip()))
        commands.sort()

        for number, code in commands:
            if code != "0":
                return {"state": "failed", "command": number, "exit_code": code}
        if status_text is not None and status_text.strip():
            return {"state": "failed", "status": status_text.strip()}
        if commands:
            if self._later_phase_began(log_folder):
                return {"state": "compiled"}
            return {"state": "unfinished", "command": commands[-1][0]}
        return None

    def _later_phase_began(self, log_folder: str) -> bool:
        """Say whether a phase after the compile left any file.

        Args:
            log_folder: The tester's log folder

        Returns:
            True when post-compile/ or runtime/ holds at least one entry.
        """
        for phase in _PHASES_AFTER_COMPILE:
            try:
                if self._names_in(os.path.join(log_folder, phase)):
                    return True
            except OSError:
                continue
        return False

    def _read_container_state(
        self, log_folder: Optional[str], service_name: str
    ) -> Optional[Dict[str, Any]]:
        """Read a service's container state when it was graded.

        <service>_inspect.json holds docker inspect's list of one object and is
        rewritten in each collection round, so at grading time it holds the
        last round's state. Whether it runs is read from Running, not from
        Status: a restarting container reports Running under another Status.
        ExitCode is the last run's exit; while the container runs again after
        a restart it is the previous run's. A container that never started
        has an ExitCode too, often 128, under the Status "created".

        Args:
            log_folder: The service's log folder, or None when none is known
            service_name: Name of the service

        Returns:
            None when the file is missing or unreadable. Otherwise a dict:
            "running" (State.Running), "exit_code" (State.ExitCode) and
            "restart_count" (RestartCount), each None when absent or of
            another type, "never_started" (State.Status is "created"),
            "oom_killed" (State.OOMKilled is true) and
            "seconds_run", the length of the container's last run, as
            _seconds_run reads it.
        """
        if not log_folder:
            return None
        text = self._read_small_file(
            os.path.join(log_folder, f"{service_name}_inspect.json")
        )
        if text is None:
            return None
        try:
            inspect = json.loads(text)
        except ValueError:
            return None
        if isinstance(inspect, list):
            inspect = inspect[0] if inspect else None
        if not isinstance(inspect, dict):
            return None
        state = inspect.get("State")
        if not isinstance(state, dict):
            state = {}
        running = state.get("Running")
        return {
            "running": running if isinstance(running, bool) else None,
            "never_started": state.get("Status") == "created",
            "exit_code": _integer_or_none(state.get("ExitCode")),
            "restart_count": _integer_or_none(inspect.get("RestartCount")),
            "oom_killed": state.get("OOMKilled") is True,
            "seconds_run": _seconds_run(state),
        }

    def _grade_by_container_exit(
        self, verdict_info: Dict[str, Any], container_state: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Check the tester's own text verdict against its container's exit.

        NON_COMPLIANT never changes: the tester saw a violation before it
        ended. Otherwise a pass whose container still ran when graded, or
        exited 1-127, did not end its test: it becomes INCONCLUSIVE; and an
        exit of 128 or more becomes TESTER_CRASH whatever the text verdict.
        When Docker reports an out-of-memory kill, the detail names that kill
        in place of the plain exit text. The text verdict stays when there is
        no inspect file, when the file does not say whether the container
        runs, and when a stopped container has no exit code. The exit code of
        a container that never started is not that of a tester, so it stays
        then too; but a pass beside such a code is no pass, as above.

        Args:
            verdict_info: The tester row's verdict, as determine_verdict gives it
            container_state: What _read_container_state found, or None

        Returns:
            The verdict info, a new dict when its verdict or details change.
        """
        verdict = verdict_info["verdict"]
        if container_state is None or verdict == "NON_COMPLIANT":
            return verdict_info
        passed = verdict == "NO_VIOLATION_FOUND"
        exit_code = container_state["exit_code"]

        if container_state["running"] is True:
            # ExitCode is stale while the container runs.
            if not passed:
                return verdict_info
            new_verdict, detail = (
                "INCONCLUSIVE",
                "The tester was still running when graded",
            )
        elif container_state["running"] is not False or exit_code is None:
            return verdict_info
        elif container_state["never_started"] and not passed:
            return verdict_info
        elif exit_code >= _SIGNAL_STATUS_BASE:
            new_verdict = "TESTER_CRASH"
            if container_state["oom_killed"]:
                detail = (
                    "Docker killed the tester for running out of memory "
                    f"(exit {exit_code})"
                )
            else:
                detail = f"The tester exited {exit_code}"
                if _SIGNAL_STATUS_BASE < exit_code < _FATAL_ERROR_STATUS:
                    detail += f" (signal {exit_code - _SIGNAL_STATUS_BASE})"
        elif exit_code >= 1 and passed:
            new_verdict = "INCONCLUSIVE"
            cause = " (a timeout)" if exit_code == _TIMEOUT_STATUS else ""
            detail = f"The tester exited {exit_code}{cause} after test_completed"
        else:
            return verdict_info

        # A pass's own detail only says that it passed.
        kept = [] if passed else list(verdict_info["details"])
        return {**verdict_info, "verdict": new_verdict, "details": [detail] + kept}

    def _note_if_passed_over(self, path: str) -> None:
        """Note a file that would be passed over and could deny a pass; read nothing.

        Args:
            path: File path
        """
        try:
            self._open(path).close()
        except _PassedOverError as e:
            self._note_denial_passed_over(e)
        except FileNotFoundError:
            pass  # A missing file says nothing

    def _refuse_a_pass_not_read_whole(
        self, verdict_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Make a pass INCONCLUSIVE when a file that could deny it was passed over.

        A container can put a link in the place of the file that says that its
        tester, or the device it runs, failed. Every other verdict stays.

        Args:
            verdict_info: The tester row's verdict, after its container's exit

        Returns:
            The verdict info, a new dict when its verdict changes.
        """
        reasons = self._denials_passed_over
        if verdict_info["verdict"] != "NO_VIOLATION_FOUND" or not reasons:
            return verdict_info
        details = [f"The tester's pass does not count: {reason}" for reason in reasons]
        return {**verdict_info, "verdict": "INCONCLUSIVE", "details": details}

    def _restart_note(self, container_state: Optional[Dict[str, Any]]) -> Optional[str]:
        """Name the tester container's restarts, when Docker restarted it.

        Each pass that starts the test empties the two files that are graded,
        so they hold the last such pass. The compile adds to ivy_compile.log.

        Args:
            container_state: What _read_container_state found, or None

        Returns:
            One sentence, or None when the container never restarted.
        """
        if container_state is None:
            return None
        restarts = container_state["restart_count"]
        if restarts is None or restarts < 1:
            return None
        times = "time" if restarts == 1 else "times"
        return (
            f"Docker restarted the tester {restarts} {times}; the verdict comes "
            "from the last pass that started the test, and the compile log may "
            "hold earlier ones too"
        )

    def _silent_tester_detail(
        self,
        compile_evidence: Optional[Dict[str, Any]],
        running_when_graded: Optional[bool] = None,
    ) -> str:
        """Name why the tester's own output holds no verdict.

        A tester still running when graded comes first: its compile files
        then describe a run that had not ended.

        Args:
            compile_evidence: What _read_compile_evidence found, or None
            running_when_graded: State.Running, as _read_container_state found
                it

        Returns:
            One sentence naming the case.
        """
        if running_when_graded is True:
            return "The tester was still running when graded"
        if compile_evidence is None:
            return "The tester printed nothing the grader reads"
        state = compile_evidence["state"]
        if state == "failed":
            if "command" in compile_evidence:
                return (
                    f"The compile failed: command {compile_evidence['command']} "
                    f"exited {compile_evidence['exit_code']}"
                )
            return f"The compile failed: {compile_evidence['status']}"
        if state == "unfinished":
            return (
                "The compile did not finish "
                f"(last command {compile_evidence['command']} exited 0)"
            )
        return "The tester ran but printed nothing the grader reads"

    def _analyze_service_outputs(
        self,
        service_name: str,
        outputs: Dict[str, str],
        log_folder: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Analyze outputs for a single service with enhanced details.

        The text gives a verdict only when the row is the manager's own, that
        is when service_name equals the manager's. Any other row is UNKNOWN,
        or takes its verdict from a BabbleSim device's recorded status.

        Args:
            service_name: Name of the service
            outputs: Service outputs by type
            log_folder: The service's log folder, given for the tester's own
                row only; its compile/ status files then decide
                compilation_succeeded.

        Returns:
            Enhanced analysis result for the service. In the performance_metrics
            of the tester's own row, cycle_budget is the budget of one run of
            the test and generated_actions the total over every run in the
            output, so it can be above the budget when the iterations execution
            environment repeats the tester's command, with the two connections
            of an early-data test, or with a command_override with runs=N.
            Its runtime_duration is the seconds
            that the tester's container ran, compile included; it is None when
            Docker's record of the container does not say, and on every other
            row.
        """
        result = {
            "has_stderr": False,
            "has_errors": False,
            "execution_successful": False,
            "compilation_succeeded": False,
            "test_executed": False,
            "error_messages": [],
            # Enhanced details
            "service_status": "unknown",
            "return_code": None,
            "exit_status": None,
            "runtime_duration": None,
            "connection_events": [],
            "performance_metrics": {},
            "detailed_errors": [],
            "process_lifecycle": {
                "started": False,
                "running": False,
                "completed": False,
                "terminated": False,
            },
        }

        # A BabbleSim device's row is graded by its recorded status alone, before
        # any text is read: a Zephyr or driver-app line must never grade it.
        # The tester's own row is never graded by its run_status,
        # although the shared entrypoint writes one for it too; its container's
        # exit is read from its inspect file instead, below.
        own_row = service_name == getattr(self, "service_name", None)
        if "run_status" in outputs and not own_row:
            return self._grade_by_device_status(result, outputs["run_status"])

        # Check for errors and extract detailed information. The error lines
        # are held aside and placed once the verdict detail is known.
        stderr_errors: List[str] = []
        if "stderr" in outputs and outputs["stderr"]:
            result["has_stderr"] = True

            # Extract basic errors
            stderr_errors = self._check_error_patterns(outputs["stderr"])
            if stderr_errors:
                result["has_errors"] = True

            # Enhanced stderr analysis
            stderr_analysis = self._analyze_stderr_details(
                outputs["stderr"], service_name
            )
            result.update(stderr_analysis)

        # Analyze stdout for additional details
        if "stdout" in outputs and outputs["stdout"]:
            stdout_analysis = self._analyze_stdout_details(
                outputs["stdout"], service_name
            )
            result.update(stdout_analysis)

        # Check compilation and test execution markers. The tester's own compile
        # status files, when there are any, say more than any output marker.
        compile_evidence = (
            self._read_compile_evidence(log_folder) if log_folder else None
        )
        if compile_evidence is not None:
            result["compilation_succeeded"] = compile_evidence["state"] == "compiled"
        else:
            result["compilation_succeeded"] = self._check_compilation_status(outputs)
        result["test_executed"] = self._verify_test_execution(outputs)

        container_state = None
        if own_row:
            container_state = self._read_container_state(log_folder, service_name)
            result["running_when_graded"] = (
                container_state["running"] if container_state else None
            )
            result["runtime_duration"] = (
                container_state["seconds_run"] if container_state else None
            )
            # Each "> " line is one action a generator ran, so the count is a
            # lower bound on the cycles the tester ran: the total over all its
            # runs and every collected stdout file of the row. An IUT's stdout
            # may hold such lines too, so only the tester's own row counts them.
            if outputs.get("stdout"):
                result["performance_metrics"]["generated_actions"] = len(
                    re.findall(r"^> ", outputs["stdout"], re.MULTILINE)
                )

        # --- IVY verdict determination (primary decision logic) ---
        # Only the tester's own output is graded by its text; any other row is
        # UNKNOWN here and takes the fallback below.
        if own_row:
            verdict_info = self._determine_ivy_verdict(
                outputs.get("stdout", ""), outputs.get("stderr", "")
            )
            if verdict_info["verdict"] == "UNKNOWN":
                # The tester's own output holds no verdict: whatever the reason,
                # the run did not test the IUT. Other services' rows keep the
                # fallback below, so an IUT's own output never sets the run's
                # verdict; its compile markers still count toward
                # all_compilations_succeeded.
                verdict_info = {
                    **verdict_info,
                    "verdict": "INCONCLUSIVE",
                    "details": [
                        self._silent_tester_detail(
                            compile_evidence, result["running_when_graded"]
                        )
                    ],
                }
            verdict_info = self._grade_by_container_exit(verdict_info, container_state)
            verdict_info = self._refuse_a_pass_not_read_whole(verdict_info)
        else:
            verdict_info = {
                "verdict": "UNKNOWN",
                "details": [],
                "assumption_failures": [],
                "assertion_failures": [],
            }
        result["verdict"] = verdict_info["verdict"]
        result["assumption_failures"] = verdict_info["assumption_failures"]
        result["assertion_failures"] = verdict_info["assertion_failures"]

        verdict = verdict_info["verdict"]

        if verdict == "NO_VIOLATION_FOUND":
            result["execution_successful"] = True
            result["service_status"] = "no_violation_found"
        elif verdict == "NON_COMPLIANT":
            result["execution_successful"] = False
            result["service_status"] = "non_compliant"
            # The details name each failure's kind, site and source text; the
            # raw lines follow them.
            result["error_messages"].extend(verdict_info["details"])
            for af in verdict_info["assertion_failures"]:
                result["error_messages"].append(af)
            for af in verdict_info["assumption_failures"]:
                result["error_messages"].append(af)
        elif verdict == "TESTER_CRASH":
            result["execution_successful"] = False
            result["service_status"] = "tester_crash"
            result["error_messages"].extend(verdict_info["details"])
        elif verdict == "IUT_CRASH":
            result["execution_successful"] = False
            result["service_status"] = "iut_crash"
            result["error_messages"].extend(verdict_info["details"])
        elif verdict == "INCONCLUSIVE":
            # The tester did not end its test (no test_completed, or its
            # container had not exited cleanly): it did not test the IUT, so
            # the lifecycle heuristics below must not call it successful.
            result["execution_successful"] = False
            result["service_status"] = "inconclusive"
            result["error_messages"].extend(verdict_info["details"])
        else:
            # UNKNOWN – fall back to compilation + lifecycle heuristics
            if result["has_errors"]:
                result["service_status"] = "error_detected"
            elif result["compilation_succeeded"] and result["test_executed"]:
                result["execution_successful"] = True
                result["service_status"] = "completed_successfully"
            else:
                # Fallback: infer success from process lifecycle when explicit
                # markers are absent. The Ivy container doesn't always produce
                # "compilation succeeded" / "test started" text, but stderr
                # lifecycle events (started, running) plus a clean exit are
                # strong evidence that the test ran without issues.
                lifecycle = result.get("process_lifecycle", {})
                exit_code = result.get("return_code")
                process_completed_cleanly = (
                    lifecycle.get("started", False)
                    and not result["has_errors"]
                    and (exit_code is None or exit_code == 0)
                )
                if process_completed_cleanly:
                    result["execution_successful"] = True
                    result["service_status"] = "completed_inferred"
                else:
                    if not result["compilation_succeeded"]:
                        result["error_messages"].append(
                            "No confirmation of successful compilation"
                        )
                        result["service_status"] = "compilation_failed"
                    if not result["test_executed"]:
                        result["error_messages"].append(
                            "No confirmation of test execution"
                        )
                        if result["service_status"] == "unknown":
                            result["service_status"] = "execution_failed"

        # The tester's verdict detail comes before its restart note and its
        # stderr error lines; on any other row those lines stay in front.
        if own_row:
            restart_note = self._restart_note(container_state)
            if restart_note:
                result["error_messages"].append(restart_note)
            result["error_messages"].extend(stderr_errors)
        else:
            result["error_messages"][:0] = stderr_errors

        return result

    def _grade_by_device_status(
        self, result: Dict[str, Any], status_text: str
    ) -> Dict[str, Any]:
        """Grade a BabbleSim device's row by its recorded exit status alone.

        A fault status, 255 or 128+n, grades IUT_CRASH. Any other status,
        including an empty or unreadable one, leaves the row UNKNOWN, which
        never fails a run. The row is marked so that the compile check leaves
        it out.

        Args:
            result: The row's initial result dict; it is updated and returned.
            status_text: The content of the device's run_status.txt.

        Returns:
            The row's result.
        """
        result["graded_by_device_status"] = True
        result["assumption_failures"] = []
        result["assertion_failures"] = []
        try:
            status: Optional[int] = int(status_text.strip())
        except ValueError:
            status = None
        result["device_status"] = status

        if status == _FATAL_ERROR_STATUS:
            detail = f"status {status} (its fatal-error exit)"
        elif status is not None and _SIGNAL_STATUS_BASE < status < _FATAL_ERROR_STATUS:
            detail = f"status {status} (signal {status - _SIGNAL_STATUS_BASE})"
        else:
            detail = None

        if detail is None:
            result["verdict"] = "UNKNOWN"
            result["execution_successful"] = status == 0
            result["service_status"] = "device_status_no_fault"
        else:
            result["verdict"] = "IUT_CRASH"
            result["execution_successful"] = False
            result["service_status"] = "iut_crash"
            result["error_messages"].append(f"The IUT device ended with fault {detail}")
        return result

    def _analyze_stderr_details(
        self, stderr_content: str, service_name: str
    ) -> Dict[str, Any]:
        """
        Extract detailed information from stderr content.

        Args:
            stderr_content: Content of stderr
            service_name: Name of the service

        Returns:
            Dictionary with detailed stderr analysis
        """
        details = {
            "connection_events": [],
            "detailed_errors": [],
            "performance_metrics": {},
            "process_lifecycle": {
                "started": False,
                "running": False,
                "completed": False,
                "terminated": False,
            },
        }

        lines = stderr_content.split("\n")

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Extract connection events
            if "binding client id" in line.lower():
                details["connection_events"].append(
                    {
                        "type": "client_binding",
                        "details": line,
                        "timestamp": self._extract_timestamp(line),
                    }
                )
            elif "socket" in line.lower():
                details["connection_events"].append(
                    {
                        "type": "socket_event",
                        "details": line,
                        "timestamp": self._extract_timestamp(line),
                    }
                )

            # Extract process lifecycle events
            if "starting runtime phase" in line.lower():
                details["process_lifecycle"]["started"] = True
            elif "call_generating" in line.lower():
                details["process_lifecycle"]["running"] = True
            elif budget := _CYCLE_BUDGET_LINE.fullmatch(line):
                details["performance_metrics"]["cycle_budget"] = int(budget.group(1))

            # Extract detailed error information
            if any(
                error_word in line.lower()
                for error_word in ["error", "failed", "timeout"]
            ):
                details["detailed_errors"].append(
                    {
                        "message": line,
                        "timestamp": self._extract_timestamp(line),
                        "severity": self._determine_error_severity(line),
                    }
                )

        return details

    def _analyze_stdout_details(
        self, stdout_content: str, service_name: str
    ) -> Dict[str, Any]:
        """
        Extract detailed information from stdout content.

        Args:
            stdout_content: Content of stdout
            service_name: Name of the service

        Returns:
            Dictionary with detailed stdout analysis
        """
        details: Dict[str, Any] = {"return_code": None, "exit_status": None}

        lines = stdout_content.split("\n")

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Extract return codes and exit status
            if "exit code" in line.lower() or "return code" in line.lower():
                try:
                    # Try to extract numeric exit code
                    code_match = re.search(
                        r"(?:exit|return)\s+code[:\s]+(\d+)", line, re.IGNORECASE
                    )
                    if code_match:
                        details["return_code"] = int(code_match.group(1))
                        details["exit_status"] = (
                            "success" if details["return_code"] == 0 else "failure"
                        )
                except (ValueError, IndexError, AttributeError):
                    self.logger.debug(
                        "Could not extract exit code from: %r", masked_output(line)
                    )

        return details

    # ------------------------------------------------------------------
    # IVY verdict determination
    # ------------------------------------------------------------------

    def _determine_ivy_verdict(
        self, stdout_content: str, stderr_content: str
    ) -> Dict[str, Any]:
        """Determine IVY test verdict from stdout/stderr markers.

        Delegates to the shared pure function ``determine_verdict()``
        in ``panther_ivy._shared``, which is the single source of truth
        for verdict logic, regex patterns, and crash indicators.

        Returns:
            Dict with keys: verdict, details, assumption_failures,
            assertion_failures
        """
        return determine_verdict(stdout_content, stderr_content)

    def _extract_timestamp(self, line: str) -> Optional[str]:
        """
        Extract timestamp from log line if present.

        Args:
            line: Log line

        Returns:
            Timestamp string or None
        """
        # Look for timestamp patterns like [2025-06-24 03:53:47]
        timestamp_match = re.search(
            r"\[(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\]", line
        )
        if timestamp_match:
            return timestamp_match.group(1)
        return None

    def _determine_error_severity(self, error_line: str) -> str:
        """
        Determine error severity based on keywords.

        Args:
            error_line: Error message line

        Returns:
            Severity level: critical, high, medium, low
        """
        error_line_lower = error_line.lower()

        if any(
            word in error_line_lower for word in ["critical", "fatal", "abort", "crash"]
        ):
            return "critical"
        elif any(word in error_line_lower for word in ["error", "failed", "timeout"]):
            return "high"
        elif any(word in error_line_lower for word in ["warning", "warn"]):
            return "medium"
        else:
            return "low"

    def _check_error_patterns(self, stderr_content: str) -> List[str]:
        """
        Check stderr for error patterns.

        Args:
            stderr_content: Content of stderr

        Returns:
            List of error messages found
        """
        error_patterns = [
            "No such file or directory",
            "timeout: failed to run command",
            "error:",
            "Error:",
            "ERROR:",
            "failed:",
            "Failed:",
            "FAILED:",
        ]

        errors = []
        for pattern in error_patterns:
            if pattern in stderr_content:
                # Extract the line containing the error
                for line in stderr_content.split("\n"):
                    if pattern in line:
                        errors.append(line.strip())
                        break

        return errors

    def _check_compilation_status(self, outputs: Dict[str, str]) -> bool:
        """
        Check if compilation succeeded.

        Args:
            outputs: Service outputs

        Returns:
            True if compilation succeeded
        """
        # Check compilation_status / compile_status key (both variants)
        # Accept multiple status formats for flexibility:
        # - Full status messages like "Compilation succeeded" / "Compilation failed
        #   with code X"
        # - Short status values like "succeeded", "success", "ok", "failed", "error"
        for key in ("compile_status", "compilation_status"):
            if key in outputs and outputs[key]:
                status = outputs[key].strip().lower()
                failure_patterns = [
                    "compilation failed",
                    "failed",
                    "error",
                ]
                success_patterns = [
                    "compilation succeeded",
                    "succeeded",
                    "success",
                    "ok",
                ]
                # Check failure first to avoid masking by partial matches
                if any(status == p or p in status for p in failure_patterns):
                    return False
                elif any(status == p or p in status for p in success_patterns):
                    return True

        # Check stdout for compilation success patterns
        if "stdout" in outputs and outputs["stdout"]:
            success_patterns = [
                "compilation succeeded",
                "compilation complete",
                "successfully built",
                "test executable created",
            ]

            stdout_lower = outputs["stdout"].lower()
            for pattern in success_patterns:
                if pattern in stdout_lower:
                    return True

        # Fallback: check stderr for lifecycle evidence of successful compilation
        if "stderr" in outputs and outputs["stderr"]:
            stderr_lower = outputs["stderr"].lower()
            if (
                "starting runtime phase" in stderr_lower
                or "call_generating" in stderr_lower
            ):
                return True

        return False

    def _verify_test_execution(self, outputs: Dict[str, str]) -> bool:
        """
        Verify if test was actually executed.

        IVY tests don't emit generic "test started" / "running test" messages.
        Instead we look for IVY-specific evidence:
        - Protocol event markers (``<`` or ``>``) in stdout
        - ``assumption_failed`` in stdout (proves the test ran)
        - ``test_completed`` in stdout
        - ``call_generating`` / ``cycles =`` in stderr

        Args:
            outputs: Service outputs

        Returns:
            True if test was executed
        """
        # Check stdout for IVY-specific execution evidence
        if "stdout" in outputs and outputs["stdout"]:
            stdout = outputs["stdout"]
            # Protocol event markers (e.g. "> quic_connected" or "< quic_packet")
            if re.search(r"^[<>]\s", stdout, re.MULTILINE):
                return True
            if "assumption_failed" in stdout:
                return True
            if "test_completed" in stdout:
                return True

        # Fallback: check stderr for evidence the test actually ran
        if "stderr" in outputs and outputs["stderr"]:
            stderr_lower = outputs["stderr"].lower()
            if "call_generating" in stderr_lower or "cycles =" in stderr_lower:
                return True

        return False

    def _generate_analysis_summary(self, passed: bool, failures: List[str]) -> str:
        """
        Generate human-readable analysis summary.

        Args:
            passed: Whether tests passed
            failures: List of failure messages

        Returns:
            Summary string
        """
        if passed:
            return "All tests passed successfully"
        else:
            if not failures:
                return "Tests failed: No positive confirmation of test success"
            else:
                # Limit to first 3 failures
                return f"Tests failed: {'; '.join(failures[:3])}"
