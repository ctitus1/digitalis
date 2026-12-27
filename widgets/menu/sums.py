"""The sum typed in the launcher: 12*7, 15% of 80, 3,5 x 2, sqrt(2). Nothing typed is ever run as code."""
from __future__ import annotations

import re
from decimal import Context, Decimal, DecimalException, localcontext

TOKEN = re.compile(r"\s*(\d[\d.,]*|\.\d+|sqrt|pi|of|\*\*|[-+*/^()%x])")
WORDS = str.maketrans({"×": "*", "·": "*", "÷": "/", "−": "-", "–": "-", "√": "sqrt", "π": "pi"})
PI = Decimal("3.141592653589793238462643383")


def number(text: str) -> Decimal:
    """Read 1,000.5 and 3,5 as people mean them: a comma before three digits groups, any other is the decimal one."""
    if "." in text or re.fullmatch(r"[1-9]\d{0,2}(,\d{3})+", text):
        return Decimal(text.replace(",", ""))
    return Decimal(text.replace(",", "."))


class Sum:
    """One reading of a line, from left to right. Each method takes what binds tighter than its caller."""

    def __init__(self, line: str) -> None:
        self.left, at = [], 0
        while at < len(line):
            if not (m := TOKEN.match(line, at)):
                raise ValueError(line[at:])
            self.left.append(m[1])
            at = m.end()
        self.plain = len(self.left) < 2                 # a number alone is no sum: 2048 is a game
        self.percent = False                            # the value just read ended in %

    def next(self, *these: str) -> str:
        return self.left.pop(0) if self.left and self.left[0] in these else ""

    def all(self) -> Decimal:
        value = self.total()
        if self.left:
            raise ValueError(self.left)
        return value

    def total(self) -> Decimal:
        value = self.product()
        while sign := self.next("+", "-"):
            more = self.product()
            more = value * more if self.percent else more       # 200 + 10% is 220
            value = value + more if sign == "+" else value - more
            self.percent = False
        return value

    def product(self) -> Decimal:
        value = self.signed()
        while sign := self.next("*", "x", "of", "/"):
            by = self.signed()
            value = value / by if sign == "/" else value * by
            self.percent = False
        return value

    def signed(self) -> Decimal:
        if sign := self.next("-", "+"):
            return -self.signed() if sign == "-" else self.signed()
        return self.power()

    def power(self) -> Decimal:
        value = self.atom()
        self.percent = bool(self.next("%"))
        if self.percent:
            value /= 100
        return value ** self.signed() if self.next("^", "**") else value

    def atom(self) -> Decimal:
        if self.next("("):
            value = self.total()
            self.next(")")                              # not typed yet: the answer is there already
            return value
        if self.next("sqrt"):
            return self.atom().sqrt()
        if self.next("pi"):
            return PI
        if not self.left or not self.left[0][0] in ".0123456789":
            raise ValueError(self.left)
        return number(self.left.pop(0))


def answer(line: str) -> str | None:
    """Return what a line comes to, or None if it is no sum."""
    line = line.lower().translate(WORDS).strip().strip("=").strip()
    if len(line) > 200 or not any(c.isdigit() or c == "p" for c in line):
        return None
    try:
        with localcontext(Context(prec=28, Emax=999, Emin=-999)):
            todo = Sum(line)
            if todo.plain:
                return None
            value = todo.all()
    except (ValueError, IndexError, DecimalException, RecursionError):
        return None
    if not value.is_finite():
        return None
    short = value.normalize(Context(prec=12))
    return f"{short:f}" if -10 <= short.adjusted() < 21 else f"{short:e}".replace("e+", "e")


def grouped(value: str) -> str:
    """Return a result with commas, for reading. What is copied has none."""
    return value if "e" in value else f"{Decimal(value):,f}"
