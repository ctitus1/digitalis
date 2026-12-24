# The docs

How the pages take their facts from the code, how to add one, and how the site is made from them.

## One source for a fact

A page never repeats what a program already knows. Between two marks, `tools/docs` writes it:

```md
<!-- facts: keys section="Windows" -->
| Shortcut | Action |
|---|---|
<!-- /facts -->
```

A number in a sentence works the same way: `<!--n:effects-->54<!--/n-->` is the count of effects.

| You want to | Run |
|---|---|
| See what can be asked | `python3 tools/docs json` |
| Ask one fact | `python3 tools/docs json effects blocks` |
| Fill every page, and what `Tab` completes in zsh | `python3 tools/docs write` |
| Find what is wrong | `python3 tools/docs check` |
| Look at the pages | `python3 tools/docs site`, then open `build/docs/index.html` |

- Don't edit between the marks. Change the source: a shortcut in `binds.conf`, a command in `commands.py`, a program that keeps running in `services.py`,
  a panel in `panels.py`, a setting in `settings.py`, a message in `protocol.py`, a generated file in `manifest.toml`.
- For a conflict in such a part, take either side and run `write`.
- A new kind of fact is a function in `tools/docs/facts.py`, and a table of it one in `views.py`. Add it only if the desktop runs from the source.
  A list that only the docs read is a second copy, and it goes stale.

The check also finds links to nowhere, commands that don't exist, examples that don't parse, a page without a group, a page that a comment names and
nobody wrote, and private names. It names the file and the line.

On the README and the pages for users, it also looks up the names of things on the screen. Write a title, a section or a button as it's drawn, in bold
capitals (**DISPLAY**, **CUSTOM**), and a menu row in italics (*Screen effect*). The check finds a name that no program shows, and a panel that doesn't
exist. Don't put anything else in capitals or italics there.

## Which page

| Kind | Folder | It answers | Form |
|---|---|---|---|
| First steps | `docs/start/` | How do I begin? | A walk, in order |
| Guide | `docs/guides/` | How do I get this done? | By task, titled as you'd say it. It gives the usual way and links to the rest |
| Reference | `docs/reference/` | What does it do, what is it called? | By subject. The first line says what it is |
| Develop | `docs/develop/` | How does it work inside, how do I change it? | Present tense, names of the code |
| Decisions | `docs/decisions/` | Why is it like this? | [A record](../decisions/README.md) |

Don't mix them. A page that explains and gives steps in turn serves neither reader. A fact has one home, normally the reference page, and the others link
to it. Only a warning about lost work, the lock or a password may stand in both.

1. Give the page a heading, and under it one or two sentences that say what is in it. They become its row in the [list of pages](../README.md).
2. Name it in `docs/docs.toml`, in the group where a reader would look.
3. End it with `[All pages](../README.md)`.
4. Use the words of the code and of the screen in headings. Someone finds a fact by one search, or not at all.
5. `tools/check.sh docs`, then look at the page as part of the site, wide and narrow, in light and dark.

[Writing](writing.md) has the style. The recipes are special: [a test follows each of them](recipes.md#how-the-recipes-stay-true).

## The site

`python3 tools/docs site` makes the same pages into HTML, and `digitalis docs` does that when they've changed and opens them. It needs no network: the
search is an index in a file, and the fonts are the ones Digitalis installs. The bar at the top puts the site into any mode, dark or light, with colours
from the palette.

- `site_build.py` turns Markdown into pages, and links every file named in a page to a copy with line numbers.
- `graph.py` draws the diagrams. On GitHub the same facts are Mermaid, and on a phone they're a list in words. If a drawing needs more than some ten boxes
  or crosses itself, show fewer things: a table says the rest.
- `site/` has the frame of a page, its style sheet and its script.

[All pages](../README.md)
