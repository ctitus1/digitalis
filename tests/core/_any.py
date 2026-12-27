"""Any input is a kind of input: what spoils a right one, and what runs a reader on hundreds of them.

`main` takes a table of checks: a name, what makes a case from a random source, what reads it, and how many.
A reader fails by raising. The case is then cut down to the smallest that fails in the same place, and
printed with the command that repeats it.
"""
from __future__ import annotations

import contextlib
import io
import json
import random
import resource
import signal
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[2]
SMALLER_S = 6           # for one fault
LATE_S = 10             # for one case
# Of address space, for the whole test. What asks for more takes its size from the input unchecked.
MOST_BYTES = 2 << 30
ODD = [None, True, False, 0, -1, 1.5, 10 ** 30, 10 ** 400, float("inf"), float("nan"), "", " ", "\0", "é🎧\u202eשלום", "\ud83c", "²", "x" * 5000, "../..", "~",
       "%", "{", "$mod", "<b>&", "--help", [], {}, [[]], [None], {"": None}, [{}] * 3]
BITS = ["", "\0", "\n", "=", ",", "{", "}", "[", "]", '"', "'", "#", "//", "//!", "$", "%", "\\", "\ufeff", "é", "²", "9" * 400, "nan", "-1", "= =", "../*", "\r\n"]
BYTES = [b"", b"\0", b"\xff", b"\xff" * 4, b"\0" * 4, b"\xff\xff\xff\x7f", b"\0\0\0\x80", b"\n", b"-1", b"9" * 20, b"nan"]


class Late(BaseException):
    """A case isn't done. No reader catches this, as it would a TimeoutError."""


class Check(NamedTuple):
    make: Callable[[random.Random], object]
    read: Callable[[object], object]
    rounds: int
    known: tuple = ()           # cases that come first: the right one, and what once failed


def value(R: random.Random, one: object) -> object:
    """Return a JSON value with one part of it changed, taken out or put in twice."""
    if isinstance(one, dict) and one and R.random() < 0.85:
        key = R.choice(list(one))
        if R.random() < 0.15:
            return {k: v for k, v in one.items() if k != key}
        if R.random() < 0.15:
            return {R.choice(["", "Label", "custom/ü", "\ud83c", key + "s"]) if k == key else k: v for k, v in one.items()}
        return one | {key: value(R, one[key])}
    if isinstance(one, list) and one and R.random() < 0.85:
        i = R.randrange(len(one))
        return [*one[:i], *([value(R, one[i])] if R.random() < 0.9 else []), *one[i + 1:]]
    return R.choice(ODD)


def values(R: random.Random, one: object) -> object:
    """Return a JSON value with one to three parts changed."""
    for _ in range(R.randint(1, 3)):
        one = value(R, one)
    return one


def cut(R: random.Random, one, bits: list):
    """Return a text or bytes with a piece cut out, doubled, moved or written over, up to four times."""
    for _ in range(R.randint(1, 4)):
        a = R.randrange(len(one) + 1)
        b = min(len(one), a + R.choice((0, 1, 1, 2, 5, 40)))
        one = one[:a] + R.choice((*bits, one[a:b] * 2, one[:9])) + one[b:]
        if R.random() < 0.1:
            one = one[:a]                            # the disk was full
    return one


def spoilt(R: random.Random, right: str) -> object:
    """Return a file's text spoilt: a JSON value, or bytes."""
    if R.random() < 0.6:
        with contextlib.suppress(ValueError):
            return values(R, json.loads(right))
    out = cut(R, right, BITS).encode()
    return bytes([*out[:len(out) // 2], 0xff, *out[len(out) // 2:]]) if R.random() < 0.05 else out


def fails(read: Callable, case: object) -> tuple[str, str] | None:
    """Return the fault that a case shows, and what it says, or None.

    A fault is an error at one line of Digitalis, or what the error calls it (`at`) if it happened in another process.
    """
    def late(*_a) -> None:
        raise Late(f"not done after {LATE_S} s")
    signal.signal(signal.SIGALRM, late)
    signal.alarm(LATE_S)
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            read(case)
    except (Exception, SystemExit, Late) as e:             # noqa: BLE001
        if given := getattr(e, "at", ""):
            return given, str(e)
        lines = traceback.extract_tb(e.__traceback__)
        at = next((f for f in reversed(lines) if str(REPO) in f.filename and f.name != "fails"), lines[-1])
        where = "" if isinstance(e, Late) else f" at {Path(at.filename).name}:{at.lineno}"      # a loop stops anywhere in it
        return f"{type(e).__name__}{where}", str(e)[:300]
    finally:
        signal.alarm(0)
    return None


def smaller(one: object) -> Iterator[object]:
    """Yield what is one step simpler: an entry less, a part of a text less, a plainer value."""
    if isinstance(one, dict):
        yield from ({k: v for k, v in one.items() if k != key} for key in one)
        yield from (one | {key: v} for key in one for v in smaller(one[key]))
    elif isinstance(one, (list, tuple)):
        if isinstance(one, list):
            yield from (one[:i] + one[i + 1:] for i in range(len(one)))
        yield from (type(one)([*one[:i], v, *one[i + 1:]]) for i in range(len(one)) for v in smaller(one[i]))
    elif isinstance(one, (str, bytes)):
        size = len(one)
        while size := size // 2:
            yield from (one[:i] + one[i + size:] for i in range(0, len(one), size))
        if len(one) == 1:
            yield one[:0]


def smallest(read: Callable, case: object, fault: str) -> object:
    """Return the simplest case found that shows the same fault."""
    end, going = time.monotonic() + SMALLER_S, True
    while going:
        going = False
        for less in smaller(case):
            if time.monotonic() > end:
                return case
            if (got := fails(read, less)) and got[0] == fault:
                case, going = less, True
                break
    return case


def case_of(check: Check, seed: str) -> object:
    n = int(seed.rpartition("/")[2])
    return check.known[n] if n < len(check.known) else check.make(random.Random(seed))


def rounds(check: Check, times: float) -> int:
    return max(len(check.known), int(check.rounds * times), 1)


def main(checks: dict[str, Check]) -> int:
    """Run the checks as the command line says: nothing, SEED, SEED TIMES, or SEED/NAME/N for one case."""
    resource.setrlimit(resource.RLIMIT_AS, (MOST_BYTES, resource.getrlimit(resource.RLIMIT_AS)[1]))
    args, test = sys.argv[1:], Path(sys.argv[0]).resolve().relative_to(REPO)
    if args and "/" in args[0]:
        name = args[0].split("/", 1)[1].rpartition("/")[0]
        case = case_of(checks[name], args[0])
        print(f"{case!r}")
        checks[name].read(case)
        print("ok")
        return 0
    seed, times = args[0] if args else "1", float(args[1]) if len(args) > 1 else 1
    failed: dict[str, str] = {}
    began = time.monotonic()
    for name, check in checks.items():
        for n in range(rounds(check, times)):
            case = case_of(check, f"{seed}/{name}/{n}")
            if not (got := fails(check.read, case)) or (what := f"{name}: {got[0]}") in failed:
                continue
            said = repr(smallest(check.read, case, got[0]))
            failed[what] = f"{got[1]}\n  smallest: {said[:1500]}{'…' * (len(said) > 1500)}\n  again:    python3 {test} '{seed}/{name}/{n}'"
            print(f"FAIL {what}: {failed[what]}", flush=True)
    print(f"{len(failed)} failed, seed {seed}" if failed else
          f"{', '.join(checks)}: ok, {sum(rounds(c, times) for c in checks.values())} cases in {time.monotonic() - began:.1f} s")
    return bool(failed)
