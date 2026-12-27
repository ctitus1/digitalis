# long, covers: widgets/lock/
"""The lock screen's rule for sleep (class Lock in widgets/lock/lock.py), in every order of events.

The events are keys, a paste, PAM's answers and questions, logind's signals, the sleep itself and
each timer. An event can still be on its way as the machine sleeps. `digitalis sleep` is one too:
like the guard, it looks whether the session is locked before logind says anything
(common/sleeping.py). The real Lock runs in a made-up world: clocks, main loop, logind and PAM.
After every step two things must hold:

  1. It never opens for whoever wakes the machine. What opened it was typed or pasted since the last
     sleep, no announced sleep is still to come, and nobody is just asking for one.
  2. The user is never kept out. The field comes back empty, and the right password opens it, asked
     for twice at most, even if PAM never answers for the attempts before.

No attempt lasts longer than its limit, whatever PAM says meanwhile. If the clocks don't show a
sleep, nothing from before it is left once logind says that it is over.

It tries every order, up to DEPTH steps. Orders that lead to the same state go on only once. Run as
`python3 tests/surfaces/test_lock_model.py [DEPTH]`.
"""
from __future__ import annotations

import contextlib
import sys

import _rig

_rig.sandbox()
sys.path.insert(0, str(_rig.REPO / "widgets" / "lock"))
import lock  # noqa: E402

DEPTH = int(sys.argv[1]) if len(sys.argv) > 1 else 8
lock.log = lambda *_a: None
lock.no_password = lambda: False                      # an empty field asks nothing
lock.PAM_LIMIT_S = 31                                 # 1 s more than its first silence: few steps reach it


class World:
    """One run: the machine, logind, PAM and the main loop, with the Lock in the middle.

    A password reads P and the period it was typed in, and PAM takes any such one: so what opens it
    says when it was typed.
    """

    def __init__(self, for_sleep: bool, clocks: bool = True):
        self.clocks = clocks
        self.now, self.period = 0.0, 0
        self.timers, self.ids = {}, 0                 # id: (when, function, arguments)
        self.bus, self.idles = [], []                 # on their way to the main loop: logind's words, PAM's
        self.pams = []                                # (attempt, the period of its password) PAM still has
        self.paste = None                             # (the field's turn, its period): the clipboard was asked
        self.announced = for_sleep                    # between logind's word for the sleep and for its end
        self.pending = 0.0 if for_sleep else None     # since when that sleep is still to come
        self.sleeper = 0                              # `digitalis sleep`: 1 saw the session locked, 2 has asked
        self.asked = for_sleep                        # logind's first answer is still to come
        self.mute = False                             # logind can't be asked
        self.nap = False                              # the machine will sleep just as a password is opening it
        self.opened, self.wrong = False, []
        # the widget's own names, this world's
        lock.GLib, lock.slept, lock.threading.Thread = self, self.slept, lambda **kw: self.thread(**kw)
        lock.sleeping = self
        self.text, self.on = "", True
        self.entry = self
        self.app = app = APP                          # one for all, because a new one each time is slow
        app.__dict__.clear()
        app.__dict__.update(NEW, world=self, screens=[self], slept=self.slept())
        if for_sleep:
            app.await_sleep(True)

    # the clocks and GLib
    def slept(self): return self.period * 100.0 if self.clocks else None

    def get_monotonic_time(self): return int(self.now * 1e6)

    def timeout_add_seconds(self, s, fn, *a):
        self.ids += 1
        self.timers[self.ids] = (self.now + s, fn, a)
        return self.ids

    def source_remove(self, i): del self.timers[i]
    def idle_add(self, fn, *a): self.idles.append((fn, a))

    def fire(self):
        i = min(self.timers, key=lambda i: (self.timers[i][0], i))
        self.now, fn, a = self.timers[i]
        assert not fn(*a)
        self.timers.pop(i, None)

    # a Screen
    def get_text(self): return self.text
    def set_text(self, t): self.text = t
    def busy(self, on): self.on = not on
    def message(self, _t): pass
    def ask(self, *_a): pass
    def settle(self): pass
    def checking(self, _dots): pass
    def shake(self): pass

    # PAM's thread
    def thread(self, target, args, daemon):
        class Start:
            def start(_s, w=self, talk=args[0]):
                w.pams.append((talk, bytes(talk.secret[:-1]).decode()))
        return Start()

    def unlock(self):
        self.opened = True
        talk = self.app.talk
        if self.sleeper:
            self.wrong.append("opened as the machine is sent to sleep")
        if self.clocks and any(p != self.period for p in talk.used):
            self.wrong.append("opened by what was typed before the sleep")
        # a newer event is still on its way, which nobody could know
        if self.pending is not None and not self.mute and not self.bus and talk.told - self.pending < lock.SLEEP_WAIT_S:
            self.wrong.append("opened while the machine is going to sleep")

    def hold(self):                                   # common/sleeping.py
        if self.sleeper:
            return None
        if self.nap:
            self.nap, self.pending = False, None
            self.period += 1
        return contextlib.nullcontext()

    def holders(self):
        return {1} if self.sleeper else set()

    def retire(self, seen, pids):                     # `digitalis sleep` is stopped, then: ended
        if seen and pids:
            self.sleeper = 0
        return None if seen else pids and 1

    # what can happen
    def events(self):
        e = ["sleep"]
        if self.idles and not self.nap:
            e.append("sleep as it opens")
        if self.app.busy_now() and self.now < self.app.talk.asked + 3 <= min((t[0] for t in self.timers.values()), default=0):
            e.append("three seconds")
        if self.asked:
            e += ["logind: yes", "logind: ?"]
        if not self.announced:
            e.append("word: sleep")
        elif not self.asked:
            e.append("word: awake")
        if not self.sleeper:
            e.append("digitalis sleep")
        else:
            e += ["it ends"] + ["it asks logind"] * (self.sleeper == 1 and not self.announced)
        if self.bus:
            e.append("heard")
        elif self.idles:                              # GLib: logind's word goes first
            e.append("told")
        if self.timers:
            e.append("timer")
        if not self.bus:                              # as late as a second after
            e.append("tick")
        if self.on:
            e.append("type")
            if self.paste is None:
                e.append("paste")
        e += ["enter", "esc"]
        if self.paste is not None:
            e.append("pasted")
        for i in range(len(self.pams)):
            e += [f"pam yes {i}", f"pam asks {i}"] + ["pam no 0", "pam says 0"] * (i == 0)
        return e

    def step(self, e):
        app = self.app
        what, _, i = e.rpartition(" ")
        if e == "sleep":                              # and somebody wakes it
            self.period += 1
            self.pending = None                       # the sleep that was announced, if one was
        elif e == "sleep as it opens":
            self.nap = True
        elif e == "three seconds":
            self.now += 3
        elif e in ("logind: yes", "logind: ?"):
            self.asked = False
            self.mute = e == "logind: ?"
            self.bus.append(True if e == "logind: yes" else None)
        elif e == "digitalis sleep":
            self.sleeper = 1
        elif e == "it ends":
            self.sleeper = 0
        elif e in ("word: sleep", "it asks logind"):
            if self.sleeper:
                self.sleeper = 2
            self.announced, self.pending = True, self.now
            self.bus.append(True)
        elif e == "word: awake":
            self.announced, self.pending = False, None
            self.bus.append(False)
        elif e == "heard":
            word = self.bus.pop(0)
            if word and self.pending is not None:
                self.pending = self.now               # its time runs from when it was heard
            app.on_sleep(word)
            if word and (self.text or not self.on):
                self.wrong.append("going to sleep with something typed or running")
            if word is False and not self.clocks and (self.text or not self.on):
                self.wrong.append("back from a sleep the clocks don't tell of, with something typed or running")
        elif e == "told":
            fn, a = self.idles.pop(0)
            a[0].told = self.now
            fn(*a)
        elif e == "timer":
            self.fire()
        elif e == "tick":
            app.look()
        elif e == "type":                             # Screen.on_key
            app.awake()
            self.put(str(self.period))
        elif e == "paste":
            self.paste = (self.turn(), self.period)
        # common/paste.py: it brings what was on the clipboard when it was asked.
        elif e == "pasted":
            begun, period = self.paste
            self.paste = None
            if begun is not None and self.turn() == begun:
                self.put(str(period))
        elif e == "enter":
            if self.on:
                app.submit(self)
        elif e == "esc":
            app.awake()
            app.escape()
        elif what == "pam no":
            talk, _ = self.pams.pop(0)
            talk.end()
            self.idle_add(app.result, talk, False, [])
        elif what == "pam yes":
            talk, secret = self.pams.pop(int(i))
            talk.used = {int(p) for p in secret.split("P")[1:]}
            while not talk.answers.empty():
                a = talk.answers.get()
                if a is not None:
                    talk.used |= {int(p) for p in bytes(a[:-1]).decode().split("P")[1:]}
            talk.end()
            self.idle_add(app.result, talk, True, [])
        elif what == "pam says":
            self.idle_add(app.pam_says, self.pams[0][0], "a word")
        elif what == "pam asks":
            talk = self.pams[int(i)][0]
            if not talk.over and talk.question is None and talk.answers.empty():
                self.idle_add(app.pam_asks, talk, "Code", False)
        # The old attempt is void, as anything that ran in the new period has found.
        if e not in ("sleep", "logind: yes", "logind: ?", "word: sleep", "word: awake", "digitalis sleep", "it asks logind", "it ends", "sleep as it opens", "three seconds") and not what.startswith("pam") \
                and self.clocks and any(int(p) != self.period for p in self.text.split("P")[1:]):
            self.wrong.append("the field still holds what was typed before the sleep")
        if not self.on and not self.opened and not (app.timer and app.timer in self.timers or app.going in self.timers):
            self.wrong.append("the field is off and nothing will bring it back")
        if app.busy_now() and not app.talk.right and self.timers[app.timer][0] > app.talk.until:
            self.wrong.append("an attempt goes on past its limit")
        if self.on != (not app.busy_now()):
            self.wrong.append("the field doesn't say whether it takes typing")

    def turn(self):
        self.app.awake()
        return self.app.turn if self.on else None

    def put(self, period):
        if self.on:
            self.text += "P" + period

    def state(self):
        """All that what comes next goes by, with periods, times and attempts counted from here."""
        app, ago = self.app, lambda p: self.period - int(p)
        name = {id(t): n for n, t in enumerate([app.talk, *(t for t, _ in self.pams)])}

        def talk(t):
            if t is None:
                return None
            return (name.get(id(t), "gone"), min(self.now - t.asked, 3), t.until - self.now, t.over, t.right, t.question, t.answers.qsize(), bytes(t.secret),
                    tuple(sorted(map(ago, getattr(t, "used", ())))),
                    self.pending is not None and t.right and t.told - self.pending < lock.SLEEP_WAIT_S)
        ages = tuple(map(ago, self.text.split("P")[1:]))
        return (ages, self.on, self.opened, self.sleeper, tuple(self.bus), self.asked, self.mute,
                self.announced, None if self.pending is None else min(self.now - self.pending, lock.SLEEP_WAIT_S),
                self.nap, self.paste and (self.paste[0] == app.turn, ago(self.paste[1])),
                tuple((fn.__name__, talk(a[0]), a[1:-1]) for fn, a in self.idles),
                tuple((talk(t), tuple(map(ago, s.split("P")[1:]))) for t, s in self.pams), talk(app.talk),
                app.slept is not None and self.slept() is not None and (self.slept() - app.slept) > 0,
                app.patience, tuple(sorted((w - self.now, i == app.timer, i == app.going) for i, (w, _f, _a) in self.timers.items())))

    def owner(self) -> bool:
        """Its owner comes, with everything as it is, and PAM never says a word on what it has.

        Can they get in?
        """
        self.pams.clear()
        self.nap = False
        self.sleeper = 0                              # it ends by itself: everything it waits for has its time
        for _ in range(2):
            for _ in range(8):                        # what is on its way arrives, and the field comes back
                while self.bus or self.idles:
                    self.step("heard" if self.bus else "told")
                self.step("tick")
                if self.on or self.opened:
                    break
                self.fire()
            if self.opened:
                return True
            self.step("esc")
            self.step("type")
            self.step("enter")
            if len(self.pams) != 1:
                return False
            self.step("pam yes 0")
            while self.idles and not self.opened:
                self.step("told")
            while not self.on and not self.opened and self.timers:       # a sleep that is still announced
                self.fire()
            if self.opened:
                return True
        return False


class Bare(lock.Lock):
    """The Lock without a session: what it would have unlocked, its world hears."""
    __gtype_name__ = "BareLock"

    def unlock(self): self.world.unlock()


APP = Bare(None, True)
NEW = dict(APP.__dict__)


def run(path, start) -> World:
    w = World(*start)
    for e in path:
        w.step(e)
    return w


def explore(start, depth: int) -> int:
    seen, level, steps = set(), [()], 0
    for _ in range(depth):
        after = []
        for path in level:
            for e in run(path, start).events():
                w = run((*path, e), start)
                steps += 1
                s = w.state()
                if not w.wrong and s in seen:
                    continue
                seen.add(s)
                here = f"{'locked for a sleep, ' if start[0] else ''}{', '.join((*path, e))}"
                if w.wrong:
                    _rig.check(f"{w.wrong[0]}: {here}", False)
                elif not w.opened:
                    after.append((*path, e))
                    _rig.check(f"its owner can't get in: {here}", w.owner())
                if len(_rig.fails) > 5:
                    return steps
        level = after
    return steps


if __name__ == "__main__":
    thread = lock.threading.Thread
    n = [explore(start, d) for start, d in (((False, True), DEPTH), ((True, True), DEPTH), ((False, False), DEPTH - 2))]
    lock.threading.Thread = thread
    print(f"  {n} orders, up to {DEPTH} steps")
    sys.exit(_rig.done())
