# Keep an eye on Claude and your local models

The bar can show how much of your weekly Claude limit is used, and which model Ollama holds in memory.

## Show your Claude limit

```sh
digitalis claude-usage on
```

**TURN ON** in the **AI** panel (`digitalis quick ai`) does the same.

**CLAUDE** appears on the bar with your weekly limit. Rest on it for the **AI** panel, which also has the 5-hour limit and when each one resets, and
marks the one you're closest to. A click opens Claude Code in a terminal, or its window if it has one. `digitalis claude-usage off` takes the reading
away again.

For this, Digitalis becomes Claude Code's status line (`bin/claude-statusline`), runs the one you had with the same data and shows what it prints.
Switching it off puts yours back.

| On the bar | Means |
|---|---|
| `CLAUDE 67%` | Read within the last hour |
| `CLAUDE 67% · 4h` | Read 4 hours ago |
| `CLAUDE reset` | The week has started afresh since the last reading |

## See who is waiting for you

Each tab of the bar shows the icons of its windows, with the sign that Claude Code puts at the start of its terminal's title. So you can see from
another workspace that it's waiting (`✳`) or working (a half-filled circle). Ghostty and kitty pass that sign on.

In Claude Code, `/theme` has **Digitalis**, which gives it the mode's accent.

## Free the graphics card from a model

**LLM** is there if you have `ollama`. It shows the name of the model in memory, `idle` with none, or `off` if Ollama isn't answering. In the panel,
click the model and then **SURE?** to unload it. If that fails, it says *It's still loaded.*

`digitalis llm` opens a menu of the models on your disk, to chat with one.

<details>
<summary>How it keeps the reading up to date</summary>

Two things do. A Claude Code session reports its limits after each answer. And Digitalis runs Claude Code's own `/usage`: at login as soon as there's a
network, then whenever the reading is 15 minutes old, or 30 on battery, and when you open the panel on one older than 5 minutes. It doesn't ask while
you're offline, while the screen is locked or in performance mode. The last reading survives a restart.

`/usage` runs no model and doesn't count towards your limits. Claude Code signs in and asks Anthropic by itself, so Digitalis never sees your
credentials. Should a version of Claude Code take `/usage` for a prompt, Digitalis stops asking until you update it.

</details>

[All pages](../README.md)
