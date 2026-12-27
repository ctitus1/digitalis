"""When the next frame starts: a beat in step with the screen's refreshes. No GTK, no GL."""
from __future__ import annotations

import collections
import os


class Spare:
    """The frame rate where the processor draws, because the graphics have no driver.

    At 60 a second a scene then takes one to three processors, and an old laptop has two. So the rate
    is the highest that leaves the most of them to the windows. It only goes down while the same is
    drawn, as the cost of a frame hardly changes.
    """

    RATES = (30.0, 15.0, 10.0, 5.0)
    MOST = 0.2                              # the share of all processors that the wallpaper may take
    LOOK = 2.0                              # s of drawing to judge by

    def __init__(self, processors: int = 0) -> None:
        self.processors = processors or os.process_cpu_count() or 1
        self.fps = self.RATES[0]
        self.what: object = None            # what is drawn
        self.since: tuple[float, float] | None = None

    def look(self, now: float, used: float, what: object) -> None:
        """Judge by the processor time in s that this process has used so far. Something new to draw starts afresh."""
        if what != self.what:
            # Loading it costs more than drawing it, so the first LOOK isn't counted.
            self.what, self.fps, self.since = what, self.RATES[0], (now + self.LOOK, -1.0)
        begun, before = self.since
        if now < begun:
            return
        if before >= 0:
            if now - begun < self.LOOK:
                return
            share = (used - before) / (now - begun) / self.processors
            if share > self.MOST:
                self.fps = next((r for r in self.RATES if r < self.fps and r <= self.fps * self.MOST / share), self.RATES[-1])
        self.since = now, used


class Pace:
    """The beat of the frames, in step with one screen.

    The clock alone isn't enough: a 240 Hz panel really runs at 239.995 Hz. For minutes at a time,
    some 60 fps frames would last three refreshes and some five, instead of four.

    saw() learns from the compositor where the refreshes are. after() starts every frame at the same
    place between two of them. If some frames still come a refresh late, that place moves by a
    quarter of a refresh. The beat is the plain clock's without usable times (a variable refresh
    rate) or if the refresh rate isn't near a multiple of the frame rate (60 on 144 Hz).
    """

    # Two frames whose refreshes differ by less than this belong to the same series (s).
    NEAR = 0.0002
    # The most that one frame's beat is stretched to get into place (s).
    STEP = 0.0002
    # How many frames to look back on. GTK passes on about four a second.
    LOOK = 12

    def __init__(self) -> None:
        self.r = 0.0                        # the screen's refresh in s, 0 if unknown
        self.phase: float | None = None     # where they fall: monotonic time % r
        self.maybe: float | None = None     # another place, believed when seen twice
        self.at: float | None = None        # where frames start, s after a refresh
        # How many refreshes each frame took to be shown.
        self.late: collections.deque[int] = collections.deque(maxlen=self.LOOK)
        self.calm = 0.0                     # monotonic time before which nothing moves
        self.moves = 0

    def screen(self, hz: float) -> None:
        """Set the refresh rate of the screen in Hz (0: unknown). A new rate starts afresh."""
        r = 1.0 / hz if hz > 0 else 0.0
        if r != self.r:
            self.__init__()
            self.r = r

    def whole(self, fps: float) -> int:
        """Return how many refreshes a frame lasts at `fps`, or 0 if none is within 0.5 %."""
        n = round(1.0 / (fps * self.r)) if self.r else 0
        return n if n and abs(n * self.r * fps - 1.0) < 0.005 else 0

    def beat(self, fps: float) -> float:
        """Return the time from one frame to the next at `fps`, in seconds."""
        return self.whole(fps) * self.r or 1.0 / fps

    def _off(self, a: float, b: float) -> float:
        """Return the time from b to a, the short way round a refresh."""
        return (a - b + self.r / 2) % self.r - self.r / 2

    def saw(self, begun: float, shown: float) -> None:
        """Learn from a frame that started at `begun` and was shown at `shown` (monotonic s)."""
        if not self.r:
            return
        took = shown - begun
        # WORKAROUND(hyprland 0.53, docs/decisions/0032-drawing-past-gtk.md): the time shown is
        # sometimes whole seconds off.
        took -= round(took)
        if not 0.0 < took < 0.25:
            return
        where = shown % self.r
        if self.phase is None or abs(self._off(where, self.phase)) > self.NEAR:
            if self.maybe is None or abs(self._off(where, self.maybe)) > self.NEAR:
                self.maybe = where
                return
            self.late.clear()
        self.phase, self.maybe = where, None
        if self.at is None:
            self.at = (begun - where) % self.r
        if begun < self.calm:
            return
        # From this frame's place in the beat, which `begun` may miss by a little, to when it was
        # shown.
        self.late.append(round((took + self._off(begun, self.phase + self.at) + self.at) / self.r))
        usual = collections.Counter(self.late).most_common(1)[0][1]
        if len(self.late) - usual >= 2:
            self.at = (self.at + self.r / 4) % self.r
            self.moves += 1
            # Wait twice as long after each move, up to a minute. The inner min() keeps the power
            # finite.
            self.calm = begun + min(60.0, 0.5 * 2 ** min(self.moves, 7))
            self.late.clear()
        elif self.moves and begun > self.calm + 60.0:
            self.moves = 0

    def after(self, due: float, fps: float) -> float:
        """Return when the frame after the one due at `due` is due."""
        due += self.beat(fps)
        if self.at is not None and self.whole(fps):
            due += max(-self.STEP, min(self.STEP, self._off(self.phase + self.at, due)))
        return due
