"""One byte that is no text does not hide a whole output from the grade.

A tester, or a library in it, can print raw bytes. The rest of such a file still
says how the run ended, so the bytes are left out, and the run gets the grade that it
gets without them. A status file is another matter: it holds one number or one
sentence, so a damaged one says nothing, and counts as missing.
"""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ..ivy_analysis_mixin import IvyAnalysisMixin

pytestmark = pytest.mark.unit

TESTER = "ivy_tester"
IUT = "zephyr_peripheral_hr"
RAW = b"\xa2"
START = "Starting RUNTIME phase\n"
PASSED = "> send_open_message\ntest_completed\n"
CUT_OFF = "> send_open_message\n"
CRASH = "Segmentation fault (core dumped)\n"
SITE = "bgp_fsm.ivy: line 120"
FAILED = f'assumption_failed("{SITE}")\nassumption_failed("x > 0")\n'
ASSERTED = f'assertion_failed("{SITE}")\n'


def flags(generating):
    """Return what Ivy writes on stderr for a failed assumption."""
    return (
        f"x > 0\n{SITE}: error: assumption failed\n"
        f"is_LineInFinalizeAction: 0\nis_generating: {generating}\n"
    )


class Analyzer(IvyAnalysisMixin):
    """The mixin as the tester service manager carries it."""

    service_name = TESTER

    def __init__(self, test_folder):
        self.logger = Mock()
        self.test_case = SimpleNamespace(test_experiment_dir=test_folder)

    @property
    def warnings(self):
        """The text of each WARNING."""
        return [call.args[0] for call in self.logger.warning.call_args_list]


def graded(folder, outputs):
    """Grade outputs given as {key: bytes}; return the analysis and its WARNINGs."""
    collected = {}
    for key, content in outputs.items():
        path = folder / f"{key}.log"
        path.write_bytes(content)
        collected[key] = str(path)
    analyzer = Analyzer(folder)
    return analyzer.analyze_outputs_with_data(collected), analyzer.warnings


def left_out(folder, key):
    """Return the WARNING for an output of graded that holds a raw byte."""
    return f"{folder / f'{key}.log'} holds bytes that are no text: they are left out"


def run(stdout=PASSED, stderr="", **tested_program):
    """Return a run's outputs; the tested program's are given as IUT_<kind>=bytes."""
    return {
        f"stdout_{TESTER}": (START + stdout).encode(),
        f"stderr_{TESTER}": (START + stderr).encode(),
        **{f"{key[4:]}_{IUT}": content for key, content in tested_program.items()},
    }


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
@pytest.mark.parametrize(
    "stdout,stderr,verdict,passed",
    [
        (PASSED, "", "NO_VIOLATION_FOUND", True),
        (CUT_OFF, "", "INCONCLUSIVE", False),
        ("test_inconclusive(no ticket)\ntest_completed\n", "", "INCONCLUSIVE", False),
        (ASSERTED, "", "NON_COMPLIANT", False),
        (FAILED, flags(generating=0), "NON_COMPLIANT", False),
        (FAILED, flags(generating=1), "INCONCLUSIVE", False),
        (PASSED, CRASH, "TESTER_CRASH", False),
        (PASSED, "Aborted\n", "TESTER_CRASH", False),
        (PASSED, "run.sh: line 9: 12 Aborted test\n", "TESTER_CRASH", False),
        (CUT_OFF, CRASH, "TESTER_CRASH", False),
        ("", "connection refused\n", "IUT_CRASH", False),
    ],
    ids=[
        "pass",
        "cut off",
        "inconclusive",
        "assertion",
        "received message",
        "generator guard",
        "crash after the end",
        "abort by dash",
        "abort by bash",
        "crash",
        "tested program gone",
    ],
)
def test_a_raw_byte_changes_no_grade_of_the_tester(
    tmp_path, stdout, stderr, verdict, passed, stream
):
    """Wherever it stands: on its own line, or beside or inside a marker."""
    outputs = run(stdout, stderr)
    as_text, warnings = graded(tmp_path, outputs)
    assert as_text["detailed_results"][TESTER]["verdict"] == verdict
    assert as_text["passed"] is passed
    assert warnings == []
    key = f"{stream}_{TESTER}"
    text = outputs[key]

    for place in range(len(text) + 1):
        outputs[key] = text[:place] + RAW + text[place:]
        result, warnings = graded(tmp_path, outputs)

        assert result == as_text, outputs[key]
        assert warnings == [left_out(tmp_path, key)]


@pytest.mark.parametrize("raw", [b"\x80\xa2\xff", bytes(range(0x80, 0x100))])
def test_every_byte_that_is_no_text_is_left_out(tmp_path, raw):
    outputs = run(CUT_OFF, "error: no such file\n")
    as_text, _ = graded(tmp_path, outputs)
    for key in (f"stdout_{TESTER}", f"stderr_{TESTER}"):
        outputs[key] = b"".join(bytes([byte]) + raw for byte in outputs[key])

    result, _ = graded(tmp_path, outputs)

    assert result == as_text


@pytest.mark.parametrize(
    "line",
    [
        RAW + b"kTtest_inconclusive(no ticket)",
        b"test_inconclusive(no ticket)" + RAW + b"kT",
        RAW + b"\nkTtest_inconclusive(no ticket)",
    ],
    ids=["before", "behind", "a line end among them"],
)
def test_raw_letters_on_the_line_of_test_inconclusive_make_no_pass(tmp_path, line):
    """Raw data can hold letters. They stay, and hide what the tester printed there."""
    outputs = run("")
    key = f"stdout_{TESTER}"
    outputs[key] += b"> send\n" + line + b"\ntest_completed\n"

    result, warnings = graded(tmp_path, outputs)

    assert result["passed"] is False
    assert result["detailed_results"][TESTER]["verdict"] == "INCONCLUSIVE"
    assert result["failures"] == [
        "The tester's pass does not count: raw bytes stand on or near the line of "
        f"test_inconclusive in {tmp_path / f'{key}.log'}"
    ]
    assert warnings == [left_out(tmp_path, key)]


@pytest.mark.parametrize("place", ["nowhere", "stderr", "tested program"])
def test_the_word_elsewhere_leaves_a_pass_without_raw_bytes_on_stdout(tmp_path, place):
    outputs = run("a line with test_inconclusive(x)\n" + PASSED)
    outputs[f"stdout_{IUT}"] = b"Compilation succeeded\ntest_inconclusive(x) y\n"
    if place == "stderr":
        outputs[f"stderr_{TESTER}"] += RAW + b"kTtest_inconclusive(x)\n"
    if place == "tested program":
        outputs[f"stdout_{IUT}"] += RAW

    result, _ = graded(tmp_path, outputs)

    assert result["passed"] is True


def test_raw_bytes_beside_a_violation_leave_it(tmp_path):
    outputs = run(ASSERTED)
    outputs[f"stdout_{TESTER}"] += RAW + b"kTtest_inconclusive(x)\n"

    result, _ = graded(tmp_path, outputs)

    assert result["detailed_results"][TESTER]["verdict"] == "NON_COMPLIANT"


def test_a_file_is_named_once_for_all_its_bytes_and_analyses(tmp_path):
    """PANTHER asks for the analysis when it hands over the outputs, and again."""
    path = tmp_path / "stdout.log"
    path.write_bytes(RAW + PASSED.encode() + RAW * 3)
    analyzer = Analyzer(tmp_path)

    for _ in range(2):
        analyzer.analyze_outputs_with_data({f"stdout_{TESTER}": str(path)})

    [warning] = analyzer.warnings
    assert warning == f"{path} holds bytes that are no text: they are left out"


def test_the_text_around_the_bytes_stays_as_it_is(tmp_path):
    """Other letters, a replacement character of the text's own, and line ends."""
    line = "error: \u00e9 \ufffd"
    outputs = run(CUT_OFF)
    outputs[f"stderr_{TESTER}"] += line.encode() + RAW + b" refused\r\n"

    result, _ = graded(tmp_path, outputs)

    assert f"{line} refused" in result["failures"]
    assert json.loads(json.dumps(result)) == result


@pytest.mark.parametrize(
    "said,passed", [(START, True), ("no such file\n", False)], ids=["starts", "fails"]
)
@pytest.mark.parametrize("kind", ["stdout", "stderr"])
def test_the_tested_programs_only_output_counts_with_a_raw_byte(
    tmp_path, kind, said, passed
):
    """It says whether that service came to run; it is not graded by its words."""
    said = said if kind == "stderr" else said.replace(START, "Compilation succeeded\n")
    outputs = run(**{f"IUT_{kind}": said.encode()})
    as_text, _ = graded(tmp_path, outputs)
    outputs[f"{kind}_{IUT}"] += RAW

    result, warnings = graded(tmp_path, outputs)

    assert result["passed"] is passed
    assert result == as_text
    assert warnings == [left_out(tmp_path, f"{kind}_{IUT}")]


@pytest.mark.parametrize(
    "kind,text", [("run_status", "139"), ("compile_status", "Compilation failed")]
)
def test_a_status_file_that_is_no_text_counts_as_missing(tmp_path, kind, text):
    outputs = run(IUT_stderr=START.encode())
    as_missing, _ = graded(tmp_path, outputs)
    outputs[f"{kind}_{IUT}"] = text.encode() + RAW

    result, warnings = graded(tmp_path, outputs)

    assert result == as_missing
    [warning] = warnings
    assert warning.startswith(f"Failed to read {tmp_path / f'{kind}_{IUT}.log'}: ")


def test_a_damaged_device_status_does_not_stand_in_for_a_compile(tmp_path):
    """A row with a device's status needs no compile; a damaged one must not count."""
    outputs = run(IUT_stderr=b"no such file\n", IUT_run_status=b"0" + RAW)

    result, _ = graded(tmp_path, outputs)

    assert result["passed"] is False
