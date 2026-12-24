# Writing

The style of code, comments, commits and text in Digitalis.

Write for the next person who has to change this line. They don't know what happened here, and they're in a hurry.

1. Say what the reader can't see: a reason, a contract, a hazard, a unit, a bug elsewhere. Leave out the rest.
2. State what is true now. What was wrong before belongs in the commit.
3. One idea in a sentence. Active voice, present tense, everyday words, one name for one thing.
4. Fix the name or split the function before you explain it.
5. Never lose a fact that took work to find. Move it to where people look for it.

## Code

Python is Ubuntu's, 3.14, and nothing comes from pip. `ruff` finds real mistakes only, and lines have 130 characters.

- **Look before you write a helper.** [`widgets/common`](architecture.md#widgetscommon) and `lib/digitalis/base.py` and `proc.py` have most of them.
- **Functions** start with a verb: `set_bar_layer()`. One that answers yes or no reads like a claim: `is_locked()`.
- **Variables** say what they hold: `releasable_since`, not `done`. A name is as long as its scope. `m` is fine for a monitor in a loop of three lines.
- **Units** end the name: `FADE_S`, `width_px`, `load_pct`.
- **A constant** has its unit in the name and, if the number isn't obvious, its reason beside it.
- **Boolean arguments** are given by name: `set_bar_layer(pid, overlay=True)`.
- **An exception** is caught where something can be done about it, and by its own type. Keep the cause with `raise … from e`.
- **One place for a fact.** If a script and a module need the same list, one of them reads it from the other, or a test compares them.

## Comments

Write one for these reasons:

| Reason | Example |
|---|---|
| Why, when the obvious way is wrong | `# Not notify-send -A: version 0.8.8 drops the actions.` |
| A contract that the types don't show | `# Called on the watcher's thread.` |
| A hazard for whoever edits this | `# Keep in step with the copy in dg.sh.` |
| A unit, a range or a clock | `SETTLE_S = 0.06  # after the first event` |
| A limit of another program | `# WORKAROUND(hyprland 0.53, docs/decisions/0004-modal-submap.md): …` |
| A map of a long algorithm | `# 1. Cut the frames into rows and columns.` |

Don't write one that says what the next line does, tells the story of a bug, reports a test run, describes another module's inside, or repeats a page. Don't keep old code: Git has it.

- Put the fact first and the mechanism second.
- Name who acts. "Hyprland closes the workspace", not "it goes".
- Use the names in the code. Two words for one thing are two things to a reader.
- Use neither "we" nor "you", and no Latin abbreviations.
- Parentheses hold a unit, a value or a reference. An aside that matters gets a sentence.
- Five lines are the most, and 60 characters after code. A longer one is a design note: move it to a page or a [decision](../decisions/README.md) and link to it.
- A link is a path from the root of the repository, with its anchor: `docs/develop/messages.md#signals`. The check follows it. Never give a line number.

Before:

```python
# Hyprland shows a colour keyword on its next frame, the bar ~55-60 ms after its style file is
# replaced (waybar reloads and restyles every module): sent at once, the borders led the bar and the
# terminals by 54-75 ms in 9 switches (L2-tl-r3d..f). [...]
```

After:

```python
# Waybar needs about 55 ms to show new colours, Hyprland one frame. Delay the borders, the
# pointer and the widgets by this much, so that everything changes together.
```

### Workarounds

Whatever exists because of someone else's code has one form, so that [an upgrade](upgrading.md) can list all of it:

```python
# WORKAROUND(hyprland<0.55, hyprwm/Hyprland#14227): one state per change confuses GTK 4.
```

Give the program, the versions (`<0.55`, or the one you saw it on), a link and the effect. If nobody has reported it, link to the decision record.

## Docstrings

The first line is one sentence of at most 100 characters. Stop there, unless the caller needs more.

| Of a | First line | Then, only if needed |
|---|---|---|
| Module | What it's for: "Snap zones shown while a window is dragged." | What starts it, its threads, the files it owns, a link to the design. At most 20 lines |
| Script | The same | How to call it. `--help` prints this |
| Class | What one of them stands for: "One lock attempt." | Its life and its thread. At most 12 lines |
| Function | An order: "Return …", "Send …" | What `None` means, whether it blocks, what it raises. At most 10 lines |
| Yes or no | "Return whether …" | What `None` means, if there are three answers |
| Test | Nothing, if its name says it | A setup that isn't obvious |

Always say whether something blocks, on which thread it runs and what `None` means. Most mistakes in a GTK program are one of these three.
Don't add a docstring for its own sake.

## Errors and logs

To a person, say what is so, then what they can do. Say it once, and don't blame:

```text
digitalis: There's no mode called 'purpel'.
  digitalis theme list shows them all.
```

Raise `Fail` with these two lines, and `cli.py` prints them. To the log, say `component: what failed: value`, in lower case:

- Name the operation: `quick: could not read the bar's layout: timed out`.
- Give a value an `=` or quotes, so that a search finds it: `screen='eDP-1'`.
- Say what happens next if the program goes on: `restarting (attempt 2)`.
- Log a failure once, where it's handled. Never log a password, a window's title or a network's name.

## Commits

```text
wall: draw rain first

A video that fails to open left the screen black until its two retries were
over. Draw the scene that was there before, and fade to the video once it has
a picture.

Tested: tests/wall/test_engine.py, and a broken file by hand.
```

- The first line is `area: what changes`, at most 72 characters, without a full stop. The area is a folder or a feature: `wall`, `bar`, `lock`, `docs`.
- Then the problem, its cause, why this way, and what it doesn't cover. The history that a comment must not have goes here, with its figures.
- One subject for each commit. If the line needs an "and", make two.
- Say what you tested, and what you didn't.

## Text on the screen and in the pages

- Short sentences, British spelling, contractions. No "please", no "simply", no exclamation marks.
- The interface says what something is or does: `Window gaps`, not `Enable window gaps`. A button is a verb.
- Say what the reader sees before you say why. A page for users has no module names.
- One word for one thing, on the screen, in a command and on a page: *mode*, *panel*, *reading*, *playlist*.
- A page says where to click or what to type. If it takes two paragraphs to explain, the thing itself may need the work.
- [The docs](docs.md#which-page) says which page a text belongs on.

## What checks it

| Tool | Finds |
|---|---|
| `ruff check .` | Names that don't exist, imports that nobody uses, likely mistakes |
| `tools/comments.py FILE` | Sentences over 30 words, long blocks, history, asides, a limit of another program without a link |
| `tools/same_code.py main` | Any change of code in a commit that should only change comments |
| `python3 tools/docs check` | Links, commands, examples and private names on the pages, and links in comments |

`tools/comments.json` has the number of findings that each file had. `tools/check.sh` fails if a file gets more, so new code follows the rules and old code improves when someone touches it.
About 150 words of comment for 100 lines of code is normal here. It's a figure to think about, not one to reach.

## Where this comes from

- Comments and docstrings: the [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html), [PEP 257](https://peps.python.org/pep-0257/), and John Ousterhout's
  test for a comment, "[not obvious from the code](https://web.stanford.edu/~ouster/cgi-bin/cs190-winter18/lecture.php?topic=comments)".
- Commits: the [Linux kernel](https://docs.kernel.org/process/submitting-patches.html) and [Go](https://go.dev/wiki/CommitMessage). Not Conventional Commits: nothing here reads the types, and a person writes the changelog.
- Text: one meaning for a word and short sentences from [Simplified Technical English](https://www.asd-ste100.org/), without its closed dictionary, and the tone of the
  [GNOME guidelines](https://developer.gnome.org/hig/guidelines/writing-style.html).
- Pages by kind: [Diátaxis](https://diataxis.fr/). Decision records: [Michael Nygard](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions).

[All pages](../README.md)
