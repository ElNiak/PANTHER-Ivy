"""The MQTT list of requirements quotes its standard, and says on whose terms.

The standard may be quoted when its copyright notice goes with the quotes, so the
head of the list holds the notice of the text in ``spec/``.
"""

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

FOLDER = Path(__file__).resolve().parents[1] / "protocol-testing/mqtt"
LIST = (FOLDER / "mqtt311_requirements.yaml").read_text(encoding="utf-8")
STANDARD = (FOLDER / "spec/mqtt-v3.1.1-os.txt").read_text(encoding="utf-8")


def one_line(text: str) -> str:
    """Return the text with each run of blanks and line ends as one blank."""
    return " ".join(text.split())


def head() -> str:
    """Return the comment at the head of the list, as one line."""
    comment = []
    for line in LIST.splitlines():
        if line and not line.startswith("#"):
            break
        comment.append(line.lstrip("#"))
    return one_line(" ".join(comment))


def test_the_head_holds_the_notice_of_the_standard():
    """The whole notice, from the copyright line to its last sentence."""
    notice = re.search(
        r"Copyright © OASIS Open 2014\. All Rights Reserved\..*?"
        r"for above guidance\.",
        one_line(STANDARD),
    ).group()
    assert notice in head()
    assert "not under this repository's MIT licence" in head()


def test_a_prohibition_has_the_level_of_one():
    """A statement that only forbids is no MUST."""
    entries = yaml.safe_load(LIST)["requirements"]
    wrong = [
        name
        for name, entry in entries.items()
        if "MUST NOT" in entry["text"]
        and not re.search(r"MUST(?! NOT)", entry["text"])
        and entry["level"] != "MUST NOT"
    ]
    assert wrong == []
