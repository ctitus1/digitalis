"""What a search forgives (widgets/common/find.py), sums, and the files of the home (widgets/menu)."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from _sandbox import REPO, run, sandbox

root = sandbox()
(root / "bin" / "find").symlink_to("/usr/bin/find")
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets" / "menu")]
import files  # noqa: E402
import sums  # noqa: E402
from common import find  # noqa: E402


def test_accents_and_capitals() -> None:
    for text, want in (("Größe", "grosse"), ("Café", "cafe"), ("o\u0308ffnen", "offnen"), ("GRÜSSE", "grusse"), ("Smørrebrød", "smorrebrod"), ("日本", "日本")):
        assert find.fold(text) == want, (text, find.fold(text))


def test_a_slip() -> None:
    for word, name, want in (("fierfox", "firefox", True), ("setings", "settings", True), ("chrmoe", "chrome", True), ("calcluator", "calculator", True), ("termnial", "terminal", True),
                             ("cale", "calculator", False), ("cat", "car", False), ("discord", "disk", False), ("files", "firefox", False)):
        assert find.mistyped(word, name) == want, (word, name)


def test_a_question() -> None:
    items = ["screenshot take", "lock screen", "settings show"]
    got = lambda q: find.sieve(items, find.words(q), str)[0]
    assert got("How do I take a screenshot?") == got("screnshot") == items[:1]
    assert got("show") == items[2:] and got("how do i") == [] and got("") == items


def test_sums() -> None:
    for line, want in (("2+2", "4"), ("0.1+0.2", "0.3"), ("15% of 80", "12"), ("200 + 10%", "220"), ("3,5 × 2", "7"), ("1,000*3", "3000"), ("-2^2", "-4"), ("2^-1", "0.5"),
                       ("(1+2", "3"), ("=6/4=", "1.5"), ("100/3*3", "100"), ("sqrt(16)", "4"), ("2^200", "1.60693804426e60")):
        assert sums.answer(line) == want, (line, sums.answer(line))
    for line in ("2048", "7-zip", "9^9^9^9", "1/0", "3 -", "", "pi", "(" * 150, "__import__('os')", "firefox"):
        assert sums.answer(line) is None, line


def test_files() -> None:
    home = Path.home()
    for name in ("Documents/Tax 2025/report.pdf", "Documents/report old.txt", ".secret/report.txt", "code/node_modules/report.js", "Pictures/Über uns.png", "Pictures/new\nline report.png"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("")
    os.utime(home / "Documents/report old.txt", (1, 1))
    there, ready = files.Files(), threading.Event()
    assert there.search(["report"]) == []
    there.read(ready.set)
    assert ready.wait(10)
    names = lambda text: [path for path, _folder in there.search(find.words(text))]
    assert names("report") == ["Documents/Tax 2025/report.pdf", "Documents/report old.txt", "Pictures/new\nline report.png"], names("report")
    assert names("tax report") == ["Documents/Tax 2025/report.pdf"] and names("uber") == ["Pictures/Über uns.png"]
    assert there.search(["tax"])[0] == ("Documents/Tax 2025", True)
    there.forget()
    assert there.search(["report"]) == []


if __name__ == "__main__":
    run(globals())
