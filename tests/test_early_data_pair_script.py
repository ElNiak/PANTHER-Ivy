"""The early-data test's script runs two testers and leaves one right verdict.

``protocol-testing/quic/run_early_data_pair.sh`` runs the tester of an ordinary
connection, then the early-data tester. Both write to the script's stdout and
stderr, which PANTHER keeps in two files and ``determine_verdict`` reads. Small
shell programs stand in for the two testers here; no tester is compiled.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from .._shared import determine_verdict

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "protocol-testing"
    / "quic"
    / "run_early_data_pair.sh"
)
FILE_NAMES = (
    "SESSION_TICKET_FILE",
    "initial_max_stream_id_bidi",
    "initial_max_stream_id_uni",
    "active_connection_id_limit",
    "initial_max_stream_data_bidi_local",
    "initial_max_stream_data_bidi_remote",
    "initial_max_stream_data_uni",
    "initial_max_data",
)
# Words that a shell would split, expand or drop without quotes
FIRST_ARGUMENTS = ("seed=1", "a  b", "$HOME", "*", "")
SECOND_ARGUMENTS = ("seed=2", "c  d", "--", "`id`", "")
TIMEOUT = shutil.which("timeout") or shutil.which("gtimeout")
REFUSED = "test_inconclusive(the server refused the early data)"
RESET = (
    "the tested program reset the connection with a stateless reset, and the test "
    "cannot go on"
)
CLOSED_FIRST = (
    "the server closed the first connection, with the code 0x10c of its application, "
    "before it had confirmed the handshake and answered every request"
)
FAILED_ASSERTION = (
    'assertion_failed("quic_packet.ivy: line 7")\nassertion_failed(x >= y)\n'
)
FAILED_FINAL_CHECK = (
    'assumption_failed("quic_test.ivy: line 9")\nassumption_failed(is_no_error)\n'
)


class Pair:
    """Two stand-in testers, and the files that the script's run leaves."""

    def __init__(self, folder):
        """Give the pair a folder of its own and an environment.

        Args:
            folder: Where the programs, the eight files and the output go.
        """
        self.folder = self.current = folder
        self.kept = folder / "run" / "artifacts"
        self.out = folder / "stdout.log"
        self.err = folder / "stderr.log"
        self.environment = {
            **{k: v for k, v in os.environ.items() if k != "ZERORTT_TEST"},
            **{name: str(self.kept / f"{name}.txt") for name in FILE_NAMES},
            "FOLDER": str(folder),
        }

    def program(self, name, body):
        """Write one stand-in tester and return its path."""
        path = self.folder / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return str(path)

    def command(self, first, second):
        """Return the script's command line for two stand-ins' bodies."""
        return [
            "/bin/bash",
            str(SCRIPT),
            self.program("first", first),
            *FIRST_ARGUMENTS,
            "--",
            self.program("second", second),
            *SECOND_ARGUMENTS,
        ]

    def start(self, command):
        """Start a command with its output in the two files."""
        with self.out.open("wb") as out, self.err.open("wb") as err:
            return subprocess.Popen(
                command, stdout=out, stderr=err, env=self.environment, cwd=self.current
            )

    def run(self, first, second):
        """Run the pair to its end and return the exit status."""
        return self.start(self.command(first, second)).wait(timeout=60)

    def verdict(self):
        """Return the verdict and details that PANTHER reads from the output."""
        result = determine_verdict(self.out.read_text(), self.err.read_text())
        return result["verdict"], result["details"]


@pytest.fixture
def pair(tmp_path):
    """Return a pair of stand-ins in a folder whose name a shell would split."""
    folder = tmp_path / "a  $x *"
    folder.mkdir()
    return Pair(folder)


def wait_for(condition):
    """Wait until a condition holds, at most 20 seconds, and return it."""
    end = time.monotonic() + 20
    while not condition() and time.monotonic() < end:
        time.sleep(0.02)
    return condition()


def says(text, status=0):
    """Return a stand-in's body: it prints a text and exits."""
    return f"cat <<'EOF'\n{text.rstrip()}\nEOF\nexit {status}\n"


def limit_reached(half):
    """Return the cause that the script gives when the time limit ends a half."""
    return (
        "the time limit covers two connections and ended the run during the "
        f"{half} one"
    )


def test_both_testers_run_in_order_with_their_own_arguments(pair):
    body = (
        'printf "[%s]" "$0" "$@"\necho " zerortt=${ZERORTT_TEST:-unset}"\n'
        "echo test_completed\n"
    )

    assert pair.run(body, body) == 0
    first = "".join(f"[{word}]" for word in (f"{pair.folder}/first", *FIRST_ARGUMENTS))
    second = "".join(
        f"[{word}]" for word in (f"{pair.folder}/second", *SECOND_ARGUMENTS)
    )
    assert pair.out.read_text().splitlines() == [
        f"{first} zerortt=1",
        "first_connection_completed",
        "",
        f"{second} zerortt=unset",
        "test_completed",
    ]
    assert pair.verdict()[0] == "NO_VIOLATION_FOUND"
    kept = {file.name for file in pair.kept.iterdir()}
    assert kept == {f"{name}.txt" for name in FILE_NAMES}


@pytest.mark.parametrize("last_words", ["", "< recv()"])
def test_a_second_tester_that_ends_without_a_word_is_no_pass(pair, last_words):
    """The first connection's end must not stand for the second's."""
    assert pair.run(says("> send()\ntest_completed"), says(last_words)) == 0
    assert pair.verdict()[0] == "INCONCLUSIVE"


@pytest.mark.parametrize("last_words", ["", "> send()", "< show(test_completed)"])
def test_a_first_tester_that_does_not_end_its_test_is_inconclusive(pair, last_words):
    """Status 0 alone does not say that the first connection was made."""
    assert pair.run(says(last_words), "echo second\necho test_completed\n") == 0
    assert "second" not in pair.out.read_text()
    cause = "the first connection did not end its test"
    assert pair.verdict() == ("INCONCLUSIVE", [cause])


def test_a_first_tester_that_says_why_it_stopped_gives_the_only_reason(pair):
    """It exits with 0 and without the end of its test, after its own marker."""
    first = says(f"> send()\ntest_inconclusive({RESET})")

    assert pair.run(first, "echo second\necho test_completed\n") == 0
    assert "second" not in pair.out.read_text()
    assert pair.verdict() == ("INCONCLUSIVE", [RESET])


def test_a_reason_does_not_stop_a_first_tester_that_ends_its_test(pair):
    """The first connection was made, so the second one follows."""
    first = says(REFUSED + "\ntest_completed")

    assert pair.run(first, "echo second\necho test_completed\n") == 0
    assert "second" in pair.out.read_text().splitlines()
    assert pair.verdict() == ("INCONCLUSIVE", ["the server refused the early data"])


def test_no_second_connection_follows_a_first_one_that_the_server_closed(pair):
    """The first tester ended its test, but its line says that it was cut short."""
    first = says(f"> send()\ntest_inconclusive({CLOSED_FIRST})\ntest_completed")

    assert pair.run(first, "echo second\necho test_completed\n") == 0
    assert "second" not in pair.out.read_text()
    assert "the second one is not made" in pair.err.read_text()
    assert pair.verdict() == ("INCONCLUSIVE", [CLOSED_FIRST])


def test_the_second_testers_first_line_is_its_own(pair):
    """Its marker is read as a line, also after one the first left unfinished."""
    first = "echo test_completed\nprintf '> send(a'\n"
    second = says("test_inconclusive(no session ticket)")

    assert pair.run(first, second) == 0
    assert "> send(a" in pair.out.read_text().splitlines()
    assert pair.verdict() == ("INCONCLUSIVE", ["no session ticket"])


@pytest.mark.parametrize("half", ["first", "second"])
def test_no_connection_is_made_when_a_tester_is_missing(pair, half):
    """A tester that did not compile: PANTHER then reads the compile's status."""
    command = pair.command("echo first\n", "echo second\n")
    (pair.folder / half).unlink()

    assert pair.start(command).wait(timeout=20) == 127
    assert pair.out.read_text() == ""
    assert f"no tester {pair.folder / half}:" in pair.err.read_text()


@pytest.mark.parametrize("half", ["first", "second"])
def test_only_the_first_testers_marker_is_renamed(pair, half):
    """Every other line passes both filters unchanged, whatever its bytes."""
    lines = [
        "< show(test_completed)",
        "test_completed ",
        " test_completed",
        "test_completed_twice",
        "caf\\351 \\001",
        "test_completed",
    ]
    text = "\\n".join(lines)
    odd, done = f"printf '{text}\\n'\n", "echo test_completed\n"
    bodies = (odd, "exit 0\n") if half == "first" else (done, odd)

    assert pair.run(*bodies) == 0
    unchanged = (
        b"< show(test_completed)\n"
        b"test_completed \n"
        b" test_completed\n"
        b"test_completed_twice\n"
        b"caf\xe9 \x01\n"
    )
    renamed = b"first_connection_completed\n"
    if half == "first":
        assert pair.out.read_bytes() == unchanged + renamed + b"\n"
    else:
        after = unchanged + b"test_completed\n"
        assert pair.out.read_bytes() == renamed + b"\n" + after


@pytest.mark.parametrize("half", ["first", "second"])
def test_a_testers_output_arrives_while_it_runs(pair, half):
    slow = (
        'echo "> send()"\nwhile [ ! -e "$FOLDER/go" ]; do sleep 0.05; done\n'
        "echo test_completed\n"
    )
    done = "echo test_completed\n"
    bodies = (slow, done) if half == "first" else (done, slow)
    process = pair.start(pair.command(*bodies))
    try:
        assert wait_for(lambda: pair.out.read_text().endswith("> send()\n"))
        assert process.poll() is None
    finally:
        (pair.folder / "go").touch()
    assert process.wait(timeout=20) == 0


def test_each_streams_lines_keep_their_order(pair):
    body = (
        "i=0\nwhile [ $i -lt 400 ]; do\n"
        'echo "> out $i"\necho "err $i" >&2\ni=$((i+1))\ndone\n'
    )
    alone = subprocess.run(
        [pair.program("alone", body)], capture_output=True, text=True, check=True
    )

    assert pair.run(body + "echo test_completed\n", "exit 0\n") == 0
    end = "first_connection_completed\n\n"
    assert pair.out.read_text() == alone.stdout + end
    assert pair.err.read_text() == alone.stderr


@pytest.mark.parametrize("status", [1, 3])
def test_a_first_tester_that_fails_ends_the_pair_with_its_status(pair, status):
    first = says(FAILED_ASSERTION + "test_completed", status)

    assert pair.run(first, "echo second\necho test_completed\n") == status
    assert "second" not in pair.out.read_text()
    assert "the second connection is not made" in pair.err.read_text()
    assert pair.verdict()[0] == "NON_COMPLIANT"
    kept = {file.name for file in pair.kept.iterdir()}
    assert kept == {f"{name}.txt" for name in FILE_NAMES}


@pytest.mark.parametrize(
    ("signal", "number", "report"),
    [("SEGV", 11, "Segmentation fault"), ("ABRT", 6, "Abort")],
)
@pytest.mark.parametrize("half", ["first", "second"])
def test_a_crash_leaves_the_shells_report_and_the_signals_status(
    pair, signal, number, report, half
):
    """The analysis reads either one: the text, or a status of 128 or more."""
    crash = f'echo "> send()"\nkill -{signal} $$\n'
    done = "echo test_completed\n"
    bodies = (crash, done) if half == "first" else (done, crash)

    assert pair.run(*bodies) == 128 + number
    assert report in pair.err.read_text()
    if signal == "SEGV":
        assert pair.verdict()[0] == "TESTER_CRASH"


@pytest.mark.parametrize(
    ("second", "status"),
    [
        (says("test_completed"), 0),
        (says(REFUSED + "\ntest_completed"), 0),
        (says("test_inconclusive(no session ticket)", 1), 1),
        ('echo "> send()"\n', 0),
    ],
    ids=["passes", "refused", "no-ticket", "silent"],
)
def test_a_first_testers_failed_final_check_is_the_verdict(pair, second, status):
    """Ivy goes on after a failed final check, prints the marker and exits 0."""
    first = "echo '    is_LineInFinalizeAction: 1' >&2\n" + says(
        FAILED_FINAL_CHECK + "test_completed"
    )

    assert pair.run(first, second) == status
    verdict, details = pair.verdict()
    assert verdict == "NON_COMPLIANT"
    assert "is_no_error" in details[0]


@pytest.mark.parametrize(
    "text",
    [REFUSED + "\n" + FAILED_ASSERTION, FAILED_ASSERTION + REFUSED],
    ids=["refused-then-violated", "violated-then-refused"],
)
def test_a_refusal_never_hides_a_violation(pair, text):
    assert pair.run(says("test_completed"), says(text, 1)) == 1
    assert pair.verdict()[0] == "NON_COMPLIANT"


def test_a_refusal_alone_is_inconclusive_with_its_cause(pair):
    second = says(REFUSED + "\ntest_completed")

    assert pair.run(says("test_completed"), second) == 0
    assert pair.verdict() == ("INCONCLUSIVE", ["the server refused the early data"])


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
@pytest.mark.parametrize("half", ["first", "second"])
def test_the_time_limit_ends_either_half_and_keeps_its_output(pair, half):
    """PANTHER's own form: timeout N <script>, in a session of its own."""
    pids = 'echo $$ >> "$FOLDER/pids"\n'
    endless = (
        pids + "i=0\nwhile :; do\n"
        'echo "> send $i"\necho "$i" > "$FOLDER/last"\ni=$((i+1))\nsleep 0.05\ndone\n'
    )
    done = pids + "echo test_completed\n"
    bodies = (endless, done) if half == "first" else (done, endless)
    process = subprocess.Popen(
        [TIMEOUT, "2", *pair.command(*bodies)],
        stdout=pair.out.open("wb"),
        stderr=pair.err.open("wb"),
        env=pair.environment,
        cwd=pair.folder,
        start_new_session=True,
    )

    assert process.wait(timeout=30) == 124
    printed = pair.out.read_text().splitlines()
    last = int((pair.folder / "last").read_text() or 0)
    assert f"> send {last}" in printed
    started = (pair.folder / "pids").read_text().split()
    assert len(started) == (1 if half == "first" else 2)
    for pid in started:
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)
    with pytest.raises(ProcessLookupError):
        os.killpg(process.pid, 0)
    assert pair.verdict() == ("INCONCLUSIVE", [limit_reached(half)])


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
@pytest.mark.parametrize("half", ["first", "second"])
def test_the_limits_message_follows_a_line_left_unfinished(pair, half):
    stuck = "printf '> send'\nwhile :; do sleep 0.05; done\n"
    done = "echo test_completed\n"
    bodies = (stuck, done) if half == "first" else (done, stuck)

    assert pair.start([TIMEOUT, "1", *pair.command(*bodies)]).wait(timeout=30) == 124
    assert "> send" in pair.out.read_text().splitlines()
    assert pair.verdict() == ("INCONCLUSIVE", [limit_reached(half)])


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
def test_a_second_tester_that_ends_as_the_limit_comes_keeps_its_result(pair):
    first = "echo test_completed\n"
    second = "trap 'echo test_completed; exit 0' TERM\nwhile :; do sleep 0.05; done\n"

    pair.start([TIMEOUT, "1", *pair.command(first, second)]).wait(timeout=30)
    assert "test_inconclusive" not in pair.out.read_text()
    assert pair.verdict()[0] == "NO_VIOLATION_FOUND"


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
@pytest.mark.parametrize(
    ("result", "verdict"),
    [
        ("test_completed\n", "NO_VIOLATION_FOUND"),
        (FAILED_ASSERTION, "NON_COMPLIANT"),
        (FAILED_FINAL_CHECK, "NON_COMPLIANT"),
        ("> send(" + FAILED_ASSERTION.splitlines()[0] + "\n", "NON_COMPLIANT"),
        (REFUSED + "\n", "INCONCLUSIVE"),
    ],
    ids=["completed", "assertion", "final-check", "after-a-cut-line", "refused"],
)
def test_a_result_already_printed_is_not_called_cut_by_the_limit(pair, result, verdict):
    """The tester ends a moment after its last line; the limit may come between."""
    (pair.folder / "result").write_text(result)
    second = 'cat "$FOLDER/result"\nwhile :; do sleep 0.05; done\n'

    process = pair.start([TIMEOUT, "2", *pair.command("echo test_completed\n", second)])
    assert process.wait(timeout=30) == 124
    assert pair.out.read_text() == "first_connection_completed\n\n" + result
    assert "the time limit" not in "".join(pair.verdict()[1])
    assert pair.verdict()[0] == verdict
    assert not list(pair.kept.glob("*completed*")) + list(pair.kept.glob("*result*"))


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
@pytest.mark.parametrize(
    "words",
    ["< show(test_completed)", "test_completed_twice", REFUSED.removesuffix(")")],
)
def test_words_like_a_result_do_not_silence_the_limit(pair, words):
    second = f"echo '{words}'\nwhile :; do sleep 0.05; done\n"

    process = pair.start([TIMEOUT, "2", *pair.command("echo test_completed\n", second)])
    assert process.wait(timeout=30) == 124
    assert pair.verdict() == ("INCONCLUSIVE", [limit_reached("second")])


@pytest.mark.parametrize("half", ["first", "second"])
def test_a_last_line_without_its_end_is_passed_on(pair, half):
    """A tester that ends in the middle of a line loses none of it."""
    cut, done = "echo test_completed\nprintf '> send(a'\n", "echo test_completed\n"
    bodies = (cut, done) if half == "first" else (done, cut)

    assert pair.run(*bodies) == 0
    assert "> send(a" in pair.out.read_text().splitlines()


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
def test_the_time_limit_never_hides_a_violation(pair):
    first = says(FAILED_FINAL_CHECK + "test_completed")
    second = "while :; do sleep 0.05; done\n"

    process = pair.start([TIMEOUT, "1", *pair.command(first, second)])
    assert process.wait(timeout=30) == 124
    assert limit_reached("second") in pair.out.read_text()
    assert pair.verdict()[0] == "NON_COMPLIANT"


@pytest.mark.skipif(TIMEOUT is None, reason="needs coreutils' timeout")
@pytest.mark.parametrize("half", ["first", "second"])
def test_the_run_ends_after_a_stopped_testers_last_line(pair, half):
    """The verdict is read once the command has ended, so nothing may follow."""
    slow = (
        "trap 'sleep 0.5; echo last line; exit 1' TERM\n"
        "while :; do sleep 0.05; done\n"
    )
    done = "echo test_completed\n"
    bodies = (slow, done) if half == "first" else (done, slow)

    process = pair.start([TIMEOUT, "1", *pair.command(*bodies)])
    assert process.wait(timeout=30) == 124
    assert pair.out.read_text().splitlines()[-3:] == [
        "last line",
        "",
        f"test_inconclusive({limit_reached(half)})",
    ]


def test_the_files_start_empty_in_a_folder_the_script_makes(pair):
    pair.kept.mkdir(parents=True)
    ticket = pair.kept / "SESSION_TICKET_FILE.txt"
    ticket.write_text("an earlier run's ticket")
    first = (
        'cat "$SESSION_TICKET_FILE"\nprintf new > "$SESSION_TICKET_FILE"\n'
        "echo test_completed\n"
    )
    second = 'cat "$SESSION_TICKET_FILE"\n'
    printed = "first_connection_completed\n\nnew"

    assert pair.run(first, second) == 0
    assert pair.out.read_text() == printed
    assert sorted(path.name for path in pair.kept.iterdir()) == sorted(
        f"{name}.txt" for name in FILE_NAMES
    )

    for path in pair.kept.iterdir():
        path.unlink()
    pair.kept.rmdir()
    assert pair.run(first, second) == 0
    assert pair.out.read_text() == printed


@pytest.mark.parametrize("name", FILE_NAMES)
def test_a_file_that_cannot_be_written_is_the_cause(pair, name):
    """No connection is made, and the message names the file."""
    in_the_way = pair.folder / "a-file"
    in_the_way.touch()
    file = f"{in_the_way}/folder/{name}.txt"
    pair.environment[name] = file

    assert pair.run("echo first\n", "echo second\n") == 0
    cause = f"cannot write {file}, the file in {name}"
    assert pair.out.read_text() == f"\ntest_inconclusive({cause})\n"
    assert pair.verdict() == ("INCONCLUSIVE", [cause])


def test_a_folder_without_write_permission_is_the_cause(pair):
    if os.geteuid() == 0:
        pytest.skip("root writes in any folder")
    pair.kept.mkdir(parents=True)
    pair.kept.chmod(0o555)
    try:
        assert pair.run("echo first\n", "echo second\n") == 0
    finally:
        pair.kept.chmod(0o755)
    assert pair.verdict()[0] == "INCONCLUSIVE"
    assert "cannot write" in pair.verdict()[1][0]


def test_nothing_is_written_to_the_current_folder(pair):
    """In a container that is the model folder."""
    if os.geteuid() == 0:
        pytest.skip("root writes in any folder")
    pair.current = pair.folder / "model"
    pair.current.mkdir(mode=0o555)
    done = "echo test_completed\n"

    assert pair.run(done, done) == 0
    assert pair.err.read_text() == ""
    assert pair.verdict()[0] == "NO_VIOLATION_FOUND"


def test_a_file_the_environment_does_not_name_is_the_cause(pair):
    del pair.environment["SESSION_TICKET_FILE"]

    assert pair.run("echo first\n", "echo second\n") == 0
    assert pair.verdict() == (
        "INCONCLUSIVE",
        ["the environment names no file in SESSION_TICKET_FILE"],
    )


@pytest.mark.parametrize(
    "arguments", [[], ["first"], ["first", "--"], ["--", "second"]]
)
def test_a_command_line_without_two_testers_is_refused(pair, arguments):
    process = pair.start(["/bin/bash", str(SCRIPT), *arguments])

    assert process.wait(timeout=20) == 2
    assert pair.err.read_text().startswith("usage: run_early_data_pair.sh")
