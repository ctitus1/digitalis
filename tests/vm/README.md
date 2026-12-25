# Digitalis on a new computer

`tools/check --vm` installs Digitalis on a new Ubuntu Desktop in a virtual machine, as the README says and by hand: commands in a terminal, the login by
the keyboard. The other tests run beside a desktop that works already, so they can't see a missing package, a login that fails, or a wrong font.

```sh
tools/check --vm              # every case, one after another
tools/check --vm new boot     # these two
tools/check --vm list         # the cases, and what each does
```

The first run says what it needs: QEMU, a computer that can use KVM, 40 GB of disk, and Ubuntu's ISO, with the commands that get them. It then installs
Ubuntu once, which takes about ten minutes. Every case starts from a copy of that and throws it away.

**Commit first.** A machine gets the last commit of this checkout. What isn't committed isn't tested.

**Look at the pictures** in `~/.cache/digitalis/vm/pictures`. The cases check what can be checked, and nobody but you can say whether it looks right.

## What it can't show

- NVIDIA cards, and laptops with two graphics cards. The machine has one virtual GPU, drawn by this computer's integrated one or by its processor.
- A laptop's own screen, lid, battery and brightness, sleep, Bluetooth, Wi-Fi and sound that can be heard.
- How fast it feels.

## Add a case

A case is a function in `cases.py` whose name starts with `case_`. Its first line says what it does. `check("what must be true", whether_it_is, "what to
show if not")` is all it needs, and `_machine.py` has the hands: `tty` for a command as a person types it, `desk` for one inside Hyprland, `key`, `type`
and `shot`.
