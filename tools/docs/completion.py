"""Write config/zsh/_digitalis, what Tab offers after `digitalis`.

It is made from the forms in lib/digitalis/commands.py.
"""
from __future__ import annotations

import facts
import forms
from forms import bare, fixed

FILE = "config/zsh/_digitalis"
WORD = "[^ ]##"                                 # zsh's pattern for one word
ANY = "( *|)"                                   # and for any more of them, or none
SAME_LINE = 3                                   # words that can share a description

HEAD = """#compdef digitalis
# DIGITALIS · what Tab offers after `digitalis`. Filled from lib/digitalis/commands.py: change it there, then run
# python3 tools/docs write
"""
CODE = r"""
# Offer words, each with a line about it. A + in place of the space goes on with a list.
_digitalis_words() {
  local -a words; words=("$@")
  _describe word words -S ' ' -r '+ '
}

# Offer what a command of the desktop lists: an ID, then its name and more. $1 is a pattern of IDs to leave out.
_digitalis_listed() {
  local -a words; local line id
  for line in "${(@f)$(digitalis "${@[2,-1]}" 2>/dev/null)}"; do
    line=${line##[ *]#} id=${line%% *}
    [[ $line == *'  '* && $id != ${~1} ]] && words+=("${id//:/\\:}:${${line#* }##[ ]#}")
  done
  words=("${(@)words//  ##/ · }")
  _describe word words
}

# Offer something where the words before the cursor fit a pattern. A list can have another for what follows a +.
_digitalis_at() {
  [[ $said == ${~1} ]] || return
  here=1
  if [[ $PREFIX == *+* && $2 != (file|open) ]]; then
    [[ -n $4 && $2 == list ]] && compset -P '*+' && _digitalis_list $4 && ret=0
    return
  fi
  case $2 in
    (words)  _digitalis_words "${@[3,-1]}" ;;
    (list)   _digitalis_list $3 ;;
    (listed) _digitalis_listed "${@[3,-1]}" ;;
    (file)   _files ;;
    (open)   _message -e $3 ;;
  esac && ret=0
}

_digitalis() {
  setopt localoptions extendedglob
  local said="${(j: :)words[2,CURRENT-1]}" ret=1 here=
"""


def quoted(text: str) -> str:
    return text if text and fixed(text) else "'" + text.replace("'", "'\\''") + "'"


def words(offered: dict[str, str]) -> str:
    """Return words with a line about each as `_describe` takes them."""
    return " ".join(quoted(word + (":" + about.replace(":", "\\:") if about else "")) for word, about in offered.items())


def pattern(alternatives) -> str:
    """Return a zsh pattern for an argument that was given: one of its words, or any."""
    known = [*forms.stands_for("SCENE", "wall", "")] if alternatives == ("SCENE",) else alternatives
    return f"({'|'.join(known)})" if all(map(fixed, known)) else WORD


def listers(word: str, form) -> list[str]:
    """Return the commands that list what an ID or a NAME can be.

    Each has a pattern of what to leave out.
    """
    first = form.args.split()[0].strip("[")
    if word == "NAME" and form.command == "theme" and first == "remove":
        return [quoted("|".join(m.id for m in facts.modes()).join("()")) + " theme list"]
    if word == "NAME" and first == "playlist" and "new" not in form.args:
        return ["'' wall list playlists"]
    if word == "ID":
        return [f"'' wall list {kind}s" for kind in ((first,) if first in ("video", "model") else ("video", "model"))]
    return []


class Offers:
    """What to offer where, in the order the forms give it."""

    def __init__(self) -> None:
        self.after: dict[str, dict] = {}        # the value of an option, where nothing else fits
        self.at: dict[str, dict] = {}
        self.lists: dict[str, dict[str, str]] = {}

    def name_of(self, word: str, form) -> str:
        """Return the name of the list for a word in capitals, or "" if it can be anything."""
        offered = forms.stands_for(word, form.command, form.args)
        if not offered:
            return ""
        first = form.args.split()[0].strip("[") if form.args else ""
        name = next(n for n in (word.lower(), f"{form.command}-{word.lower()}", f"{first}-{word.lower()}")
                    if self.lists.setdefault(n, offered) == offered)
        return name

    def add(self, to: dict, where: str, alternatives, form, about: str = "") -> None:
        """Offer what one argument can be."""
        here = to.setdefault(where, {})
        lines = {e.id: e.about for e in facts.screen_effects()} if form.command == "fx" else {}
        about = about if sum(map(fixed, alternatives)) <= SAME_LINE else ""
        for word in alternatives:
            if fixed(word):
                here.setdefault("words", {}).setdefault(word, lines.get(word, about))
            elif name := self.name_of(bare(word), form):
                more = self.name_of("LAYER", form) if "[+LAYER" in word else ""
                here[f"list {name} {more}".rstrip()] = None
            elif bare(word) == "FILE":
                here["file"] = None
            elif found := listers(word, form):
                here |= {f"listed {one}": None for one in found}
            elif len(alternatives) == 1 or not any(map(fixed, alternatives)) and word not in ("ID", "NAME"):
                here[f"open {quoted(bare(word))}"] = None

    def form(self, form) -> None:
        """Offer each argument of a form after the ones before it."""
        terms = forms.terms(form.args)
        places, where = [t for t in terms if not t.option], form.command
        while places and not places[0].optional and len(places[0].words) == 1 and fixed(places[0].words[0]):
            self.add(self.at, where, places[0].words, form, form.summary)
            where += f" {places.pop(0).words[0]}"
        free = where + (f" {pattern(places[0].words)}" if places and places[0].words == ("SCENE",) and not places[0].optional else "")
        for option in (t for t in terms if t.option):
            self.add(self.at, free + ANY, option.words, form)
            for value in option.then:
                self.add(self.at if value.option else self.after, f"{free}{ANY} {option.words[0]}", value.words, form)
        settings = forms.settings(form.command, form.args)
        for key, values, _about in settings:
            self.add(self.after, f"{where} {WORD}{ANY} {key}", values, form)
        for t in places:
            if settings and t.words == ("KEY",):
                self.add(self.at, where + ANY, t.words, form)
                break
            self.add(self.at, where, t.words, form, form.summary)
            step = f" {pattern(t.words)}"
            if t.again:
                self.add(self.at, f"{where}({step})##", t.words, form)
            where += step


def fill() -> str:
    """Return the whole file."""
    offers = Offers()
    offers.add(offers.at, "", ("COMMAND",), forms.table()[-1])
    for form in forms.table():
        offers.form(form)
    lists = [f"    ({name}) _digitalis_words {words(offered)} ;;" for name, offered in offers.lists.items()]

    def table(places: dict[str, dict]) -> list[str]:
        return [f"  _digitalis_at {quoted(where)} " + (f"words {words(offered)}" if what == "words" else what)
                for where, here in places.items() for what, offered in here.items()]
    return "\n".join([HEAD, "_digitalis_list() {", "  case $1 in", *lists, "  esac", "}", CODE + "\n".join(table(offers.after)),
                      "  [[ -n $here ]] && return ret", *table(offers.at), "  return ret", "}", "", '_digitalis "$@"', ""])


def behind() -> list[str]:
    """Return a complaint if the file isn't what the forms give."""
    path = facts.REPO / FILE
    return [] if path.exists() and path.read_text() == fill() else [f"{FILE}:1: behind lib/digitalis/commands.py. Run python3 tools/docs write"]
