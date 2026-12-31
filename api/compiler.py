"""Compiler API: generate ivyc compilation commands and parse output."""
import re
import shlex
from pathlib import Path
from typing import List, Optional

from .discovery import detect_from_path
from .types import CommandResult, CompileResult, DiagnosticItem

# ivyc error patterns (from ivy_analysis_mixin.py:504-526)
# Patterns: "error: file.ivy: line N: message" or "file.ivy: line N: error: message"
_ERROR_PATTERN = re.compile(
    r"(?:error:\s*)?(?P<file>[^\s:]+\.ivy):\s*line\s+(?P<line>\d+):\s*"
    r"(?:error:\s*)?(?P<message>.+)"
)
_WARNING_PATTERN = re.compile(
    r"(?:warning:\s*)?(?P<file>[^\s:]+\.ivy):\s*line\s+(?P<line>\d+):\s*"
    r"(?:warning:\s*)?(?P<message>.+)"
)
_SEVERITY_PREFIX = re.compile(r"^(error|warning):\s*")

# Default Ivy include directory inside Docker containers
_DEFAULT_DOCKER_IVY_INCLUDE_DIR = "$PYTHON_IVY_DIR/ivy/include/1.7"


def _extract_test_directory(test_name: str, role_name: str = "server") -> str:
    """Extract test subdirectory from test name.

    Delegates to classify_endpoint_type() for consistent behavior
    with ivy_command_mixin._extract_test_directory_from_name().
    """
    from ._shared import classify_endpoint_type

    endpoint = classify_endpoint_type(test_name, role_name)
    return f"{endpoint}_tests"


def _detect_ivy_include_dir() -> str:
    """Detect the Ivy include directory from the installed package.

    In Docker: $PYTHON_IVY_DIR/ivy/include/1.7
    Natively: find from panther_ms_ivy package installation path.
    """
    try:
        import ivy.ivy_utils as iu

        ivy_dir = Path(iu.__file__).parent.parent
        include_dir = ivy_dir / "ivy" / "include" / "1.7"
        if include_dir.is_dir():
            return str(include_dir)
    except (ImportError, AttributeError):
        pass

    return _DEFAULT_DOCKER_IVY_INCLUDE_DIR


def _written(name: str) -> str:
    """Return where ivyc writes a file, as the shell in ivyc's folder sees it.

    ivyc writes in the folder it runs in, which is not always the include folder
    that was looked for, or in the ``build`` folder there when there is one.

    Args:
        name: The file's name.

    Returns:
        The file's path, relative to that folder.
    """
    return f'"$([ -d build ] && echo build || echo .)"/{shlex.quote(name)}'


def _copy_command(name: str, build_dir: str, required: bool) -> str:
    """Return the command that copies one of ivyc's files to the build folder.

    It runs in the folder that ivyc ran in.

    Args:
        name: The file's name.
        build_dir: The folder to copy it to.
        required: Whether a file that is not there is a failure.

    Returns:
        The command. It fails, with cp's message, when the copy does. A file
        that lies in the build folder already is not copied onto itself.
    """
    written = _written(name)
    folder = shlex.quote(build_dir)
    there = f"{folder}/{shlex.quote(name)}"
    copy = f"[ {written} -ef {there} ] || cp {written} {folder}/"
    return copy if required else f"[ ! -e {written} ] || {copy}"


def generate_compile_commands(
    ivy_file: Path,
    protocol: Optional[str] = None,
    version: Optional[str] = None,
    build_mode: str = "",
    test_iters: int = 300,
    *,
    base_path: str,
    ivy_include_dir: Optional[str] = None,
) -> CompileResult:
    """Generate ivyc compilation commands for an .ivy file.

    Mirrors the real PANTHER pipeline from ivy_command_mixin.py:536-595.
    ivyc must run from the Ivy include directory, not the tests directory.

    Args:
        ivy_file: Path to the .ivy source file.
        protocol: Protocol name. Auto-detected from path if None.
        version: Not used: a test is compiled the same way for every version.
        build_mode: Z3 build mode ("", "debug-asan", "rel-lto", "release-static-pgo").
        test_iters: Internal Ivy test iterations (default 300).
        base_path: Base protocol-testing path. Required (no default).
        ivy_include_dir: Ivy include directory where ivyc runs.
            Defaults to $PYTHON_IVY_DIR/ivy/include/1.7 (Docker) or
            auto-detected from installed package (native).

    Returns:
        CompileResult with setup and compilation commands. The setup makes the
        build folder and takes the test's older program out of it. The compilation
        is ivyc, the copy of the program to the build folder, and the copies of
        the two source files. The command of ivyc first deletes the three files of
        an earlier run where ivyc writes, so that none is copied as new. A copy
        that fails is a failed compilation; so is a program that is not there, but
        not a source file.

    Raises:
        ValueError: If protocol cannot be determined or base_path is None.
    """
    if base_path is None:
        raise ValueError("base_path is required and cannot be None")

    # Auto-detect if needed
    if protocol is None:
        detected = detect_from_path(ivy_file)
        protocol = str(detected["protocol"])

    test_name = Path(ivy_file).stem

    protocol_dir = f"{base_path}/{protocol}"
    build_dir = f"{protocol_dir}/build"

    # Resolve Ivy include directory
    if ivy_include_dir is None:
        ivy_include_dir = _detect_ivy_include_dir()

    # Setup commands: ensure build directory exists, without the test's older
    # program: when the compile fails, nothing is left that could run in its place
    setup = CommandResult(
        commands=[
            f"mkdir -p {shlex.quote(build_dir)}",
            f"rm -f {shlex.quote(build_dir)}/{shlex.quote(test_name)}",
        ],
        environment={},
        working_dir=protocol_dir,
    )

    # Build environment
    env = {}
    if build_mode:
        env["BUILD_MODE"] = build_mode
        env["Z3_BUILD_MODE"] = build_mode

    # Compile command: mirrors _build_test_compilation_commands()
    # from ivy_command_mixin.py:583 — ivyc runs from Ivy include dir
    names = (test_name, f"{test_name}.cpp", f"{test_name}.h")
    ivyc_cmd = (
        f"rm -f {' '.join(_written(name) for name in names)} && "
        f"ivyc show_compiled=false trace=false target=test "
        f"test_iters={test_iters} {shlex.quote(f'{test_name}.ivy')}"
    )

    # Post-compile: copy binary + generated files to build dir
    post_compile_cmds = [
        _copy_command(name, build_dir, required=name == test_name) for name in names
    ]

    compile_cmds = CommandResult(
        commands=[ivyc_cmd] + post_compile_cmds,
        environment=env,
        working_dir=ivy_include_dir,
    )

    return CompileResult(setup_commands=setup, compile_commands=compile_cmds)


def parse_compile_output(stdout: str, stderr: str) -> List[DiagnosticItem]:
    """Parse ivyc compilation output into structured diagnostics.

    Args:
        stdout: Standard output from ivyc.
        stderr: Standard error from ivyc.

    Returns:
        List of DiagnosticItem objects.
    """
    diagnostics: List[DiagnosticItem] = []
    combined = stderr + "\n" + stdout

    for line in combined.splitlines():
        line = line.strip()
        if not line:
            continue

        # Determine severity from prefix
        severity = "error"
        if line.startswith("warning:") or ": warning:" in line:
            severity = "warning"

        # Try error/warning pattern
        if severity == "error":
            match = _ERROR_PATTERN.search(line)
        else:
            match = _WARNING_PATTERN.search(line)
        if not match:
            # Try generic pattern
            match = _ERROR_PATTERN.search(line) or _WARNING_PATTERN.search(line)

        if match:
            message = match.group("message").strip()
            # Clean up severity prefix from message if duplicated
            message = _SEVERITY_PREFIX.sub("", message)

            diagnostics.append(
                DiagnosticItem(
                    file=match.group("file"),
                    line=int(match.group("line")),
                    column=0,
                    severity=severity,
                    message=message,
                )
            )

    return diagnostics
