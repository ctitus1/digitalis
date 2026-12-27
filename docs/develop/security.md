# Security

What Digitalis protects, whom it trusts, and the rules for code that touches a password, root or a file from outside.

## What is trusted

| Trusted | Not trusted |
|---|---|
| Your account, and every program that runs as you | Videos, 3D models and pictures from outside |
| The checkout, `local.conf` and [the other files of your own](../reference/files.md#your-own-files) | What a window, a player, a Wi-Fi network or a Bluetooth device calls itself |
| Ubuntu's packages | Whoever stands at the locked computer |

A program that runs as you can read your files and send any word to a widget, so the sockets ask for no password. They are in your runtime folder, which only you can open.

## Rules

- **Root stays outside.** No program of the desktop runs as root. The installer asks with `sudo`, and `digitalis wall setup` and the keyboard's setup with `pkexec`.
  Never run `digitalis` with `sudo`: it leaves files behind that you can't change.
- **A program and its arguments are a list.** Use `spawn(…)` or `subprocess.run([…])`, never `shell=True` with something in the string that came from outside.
- **A password never goes on a command line**, where every program can read it. Give it on standard input, as the network panel does with `nmcli --ask`, or through PAM.
- **A password field belongs to one question.** `common/paste.py` takes a paste only if the field that asked is still the one in front.
- **Text from outside is text.** A window's title goes through `GLib.markup_escape_text` before it stands in markup, or into a label without markup.
  In the shell, read `hyprctl -j`, whose strings have no line breaks. In the plain answer, a title with some can pass for any other line.
- **Files are private where they say something about you.** `write_atomic(path, text, mode=0o600)`, and folders with `0o700`. Never a name in `/tmp` that can be guessed.
- **Logs hold no secrets.** No password, no title of a window, no name of a network, nothing that was typed.
- **No network without a reason that shows.** Digitalis itself fetches only the cover of the song that plays, from the address the player gives, and asks Ollama at the address you set.

## Files from outside

A video, a model or a cover can be made to break the program that reads it.

- The wallpaper never parses one. Children do, and they end with it: `ffprobe`, `ffmpeg`, `meshbake.py`.
- With Bubblewrap installed, a child that inspects or converts sees no graphics card at all, and one that decodes sees only the GPU of the screens.
- Every child has a limit of time, and `meshbake.py` one of memory.
- The cover of a song is the exception. The panel and the console decode it themselves with GdkPixbuf, on a thread, and read at most 4 MB of it.
- An effect is GLSL that runs on your GPU, and `quick.local.py` is Python that runs as you. The pages say to use only what you trust, and nothing loads one by itself.

This keeps a broken file from taking the desktop down and the discrete GPU asleep. It isn't a barrier against an attacker: a child still sees your files.

## The password prompt

`widgets/auth/auth.py` answers polkit on D-Bus itself. The ready-made class, `PolkitAgent.Listener`, crashes in libpolkit-agent when it is used from Python.
If the prompt can't register, or crashes three times in a minute, Ubuntu's hyprpolkitagent takes over until the next login.

## The lock

Only a compositor can keep a screen locked, so Digitalis uses `ext-session-lock-v1`. If the lock screen dies, Hyprland stays locked, and a new one starts.
[Lock and sleep](lock-and-sleep.md) has the three lock screens and who may unlock. A change there needs `tests/session/test_lock.py`, `test_sleep.py`,
`test_sleep_guard.py` and `test_sleep_broken.py`, and another pair of eyes.

[All pages](../README.md)
