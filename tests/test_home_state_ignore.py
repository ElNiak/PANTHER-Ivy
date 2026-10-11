"""Which files under a home's ``.panther-ivy/`` the repository's ignore file tracks.

A home's state directory holds the workflow flag, the journal and its archive,
which stay ignored, and four record directories (``determinations/``,
``tickets/``, ``efforts/`` and ``preserved/``), which are tracked so the
derivation chain survives a clean and travels with the models. Lock sidecars,
temporary files and dossier exports stay ignored even beside a record.

Each case asks ``git check-ignore`` about a path in a scratch repository that
holds a copy of this checkout's ignore file, so a user's own excludes and the
checkout's index play no part. Homes are probed at a protocol directory, at the
plugin home and at the repository root: a pattern anchored to the root would
govern only the last.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

Repo = tuple[Path, dict[str, str]]

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]

HOMES = (
    "protocol-testing/bgp/.panther-ivy",
    "protocol-testing/.panther-ivy",
    ".panther-ivy",
)

DIGEST = "0f" * 32

TRACKED = (
    "determinations/d-0123456789ab.yaml",
    "tickets/t-0123456789ab.yaml",
    "efforts/e-0123456789ab.yaml",
    f"preserved/verify/{DIGEST}",
)

IGNORED = (
    "active-workflow",
    "workflow-journal.yaml",
    "workflow-journal.yaml.lock",
    "workflow-journal.yaml.scvdi8kq.tmp",
    "records.lock",
    "build-state.yaml",
    "askuserquestion-log.jsonl",
    "journal-archive/2000-01-01.yaml",
    "dossiers/2000-01-01T000000Z/dossier.md",
    "determinations/.d-0123456789ab.yaml.k3j2h1.tmp",
    "tickets/.t-0123456789ab.yaml.4242.tmp",
    "efforts/.e-0123456789ab.yaml.x9y8z7.tmp",
    f"preserved/verify/.{DIGEST}.4242.tmp",
    "determinations/records.lock",
)


def _git_env(home: Path) -> dict[str, str]:
    """An environment in which no user or system git configuration applies."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    return env


@pytest.fixture(scope="module")
def scratch_repo(tmp_path_factory: pytest.TempPathFactory) -> Repo:
    """A fresh repository holding a copy of this checkout's ignore file."""
    root = tmp_path_factory.mktemp("ignore-repo")
    env = _git_env(tmp_path_factory.mktemp("git-home"))
    subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
    shutil.copyfile(PANTHER_IVY_ROOT / ".gitignore", root / ".gitignore")
    for home in HOMES:
        for rel in TRACKED + IGNORED:
            path = root / home / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
    return root, env


def _is_ignored(repo: Repo, rel: str) -> bool:
    root, env = repo
    result = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-q", "--no-index", rel],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


@pytest.mark.parametrize("home", HOMES)
@pytest.mark.parametrize("rel", TRACKED)
def test_a_record_is_tracked(scratch_repo: Repo, home: str, rel: str) -> None:
    assert not _is_ignored(scratch_repo, f"{home}/{rel}")


@pytest.mark.parametrize("home", HOMES)
@pytest.mark.parametrize("rel", IGNORED)
def test_everything_else_in_a_home_is_ignored(
    scratch_repo: Repo, home: str, rel: str
) -> None:
    assert _is_ignored(scratch_repo, f"{home}/{rel}")
