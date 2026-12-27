# Digitalis, all pages

<a id="docs"></a>
Guides for what you want to do, and reference pages for what there is.

If you haven't seen it yet, the [README](../README.md) shows it moving. If you've just installed it, start with [Your first day](start/first-day.md).
`digitalis docs` opens these pages in your browser, with a search, and works offline.

## What do you want to do?

| I want to | Look here |
|---|---|
| Find what I know from Windows, macOS or GNOME | [What it's called here](start/from-another-desktop.md) |
| Find a shortcut | `Super+/`, or [all of them](reference/keys.md) on one page |
| Get the keyboard back | `Super+Ctrl+Esc` ([why it can go missing](reference/menus.md#who-has-the-keyboard)) |
| Change a shortcut | [In a file of your own](guides/shortcuts-and-input.md#change-a-shortcut) |
| Have an app always float | [A window rule](guides/shortcuts-and-input.md#have-an-app-always-float) |
| Change the keyboard layout | [Keyboard layout](guides/shortcuts-and-input.md#change-the-keyboard-layout) |
| Scroll the other way, or speed up the pointer | [Touchpad and mouse](guides/shortcuts-and-input.md#turn-the-scrolling-round-or-speed-up-the-pointer) |
| Start a program when I log in | [Switch it on in the menu](guides/settings.md#start-a-program-when-you-log-in) |
| Put two windows side by side | [Drag one onto the other](guides/windows.md#put-two-windows-side-by-side) |
| Join a Wi-Fi network | [NET on the bar](guides/settings.md#join-a-network) |
| Pair headphones | [BT on the bar](guides/settings.md#pair-headphones) |
| Turn down one app | [VOL on the bar](guides/settings.md#turn-one-app-down-or-change-the-output) |
| Lock or sleep later | [Choose the times](guides/lock-and-sleep.md#choose-when-it-locks-and-sleeps) |
| Make the battery last | [What costs power](guides/battery.md) |
| Record the screen with sound | [A button on the capture toolbar](guides/capture.md#record-the-screen) |
| Have my own video as the wallpaper | [Drop it on the manager](guides/wallpapers.md#add-a-file) |
| Mix my own colour | [The hue slider](guides/colour.md#mix-a-colour-of-your-own) |
| Set a second screen's resolution or scale | [Resolution and scale](guides/second-screen.md#set-the-resolution-and-scale) |
| Choose which graphics card runs a game | [Games](guides/games.md) |
| Keep music playing without its window | [The scratchpad](guides/windows.md#keep-music-playing-without-its-window) |
| Skip the check after login | [Start-up check](reference/menus.md#start-up-check) |
| Get back a setting that Digitalis replaced | [It's beside its old place](guides/troubleshooting.md#a-setting-you-had-before-is-gone) |
| Fix something | [When something is wrong](guides/troubleshooting.md) |
| Take it off again | [Undo](start/undo.md) |

<!-- facts: index -->
## Start

| Page | What's in it |
|---|---|
| [Install Digitalis](start/install.md) | One script puts Digitalis beside GNOME. You look at its list first, let it run, and pick Hyprland the next time you log in. |
| [Your first day](start/first-day.md) | Six things to try in your first ten minutes, and how to take each of them back. |
| [Coming from another desktop](start/from-another-desktop.md) | What you know from GNOME, Windows, macOS or i3, and where it is here. |
| [At a glance](start/features.md) | What Digitalis can do, the key for it, and the page that says how. `Super+/` lists every shortcut on the desktop itself. |
| [What it changes](start/what-it-changes.md) | Everything the installer touches on your computer, and why. Its dry run has the list for yours. |
| [Take Digitalis off again](start/undo.md) | One script removes it and puts back what it had moved aside. |

## Every day

| Page | What's in it |
|---|---|
| [Find an app, a window or a shortcut](guides/find-things.md) | Nearly everything here is a search field: open it, type a few letters of what you want, press `Enter`. |
| [Arrange your windows](guides/windows.md) | Windows tile themselves, and you can rearrange them with the mouse: drag one onto another and the tile splits where you drop it. The keys do all of it too. |
| [Change a setting: sound, Wi-Fi, Bluetooth, power](guides/settings.md) | Rest the pointer on a reading in the bar and its panel drops, with the controls. There's no settings window to look for. |
| [Make it easier on the eyes](guides/comfort.md) | Warmer colours in the evening, larger text, a larger pointer, and less motion. |
| [Take a screenshot or record the screen](guides/capture.md) | `Print Screen` freezes the picture and opens the capture toolbar: draw what you want, press `Enter`, and it's a file and on the clipboard. |
| [Control what's playing](guides/music.md) | The title on the bar is the remote control: click it to go to the player, right-click for the next track, middle-click for the one before, and scroll to move 5 seconds. |
| [Use a second screen](guides/second-screen.md) | Plug it in and press `Super+P` until the card says what you want. It's remembered: unplug the screen, come back tomorrow, plug it in, and it's as you left it. |
| [Run games on the fast graphics card](guides/games.md) | If you have an NVIDIA card beside an integrated GPU, games from Steam run on the NVIDIA card without your doing. |
| [Make the battery last](guides/battery.md) | Most of it happens by itself: on battery the wallpaper draws half as often, and a second graphics card (the discrete GPU) sleeps until something needs it. This is what's left for you. |
| [Lock the screen, and choose when it sleeps](guides/lock-and-sleep.md) | `Super+L` locks the screen. Look for the lock screen before you walk away: it's the only proof that nobody else can use the session. |
| [Keep an eye on Claude and your local models](guides/claude.md) | The bar can show how much of your weekly Claude limit is used, and which model Ollama holds in memory. |

## Make it yours

| Page | What's in it |
|---|---|
| [Change the colour of everything](guides/colour.md) | `Super+T` goes to the next mode: bar, windows, terminals, icons and wallpaper, all in about a third of a second. |
| [Use your own video or 3D model as the wallpaper](guides/wallpapers.md) | Press `Super+Alt+W` for the wallpaper manager, and drop the file on it. When it's ready, it's your wallpaper. |
| [Change a shortcut, the touchpad or the keyboard layout](guides/shortcuts-and-input.md) | All of it goes in one file, `~/.config/hypr/local.conf`. Hyprland reads it after its own settings, it takes effect when you save it, and no update writes over it. |
| [Set up the terminal, shell and editor](guides/terminal.md) | Change the mode and everything already printed in the terminal changes with it: old prompts, listings, the greeting. Neovim, btop and Claude Code follow too. |
| [Keyboard lighting on an MSI laptop (experimental)](guides/keyboard-lights.md) | The keys glow, move with your music and ripple as you type. It works on one family of keyboards: MSI's with 26 MysticLight zones (USB `0db0:1605`). |
| [Put the rain on the boot and login screens](guides/boot-screens.md) | The code rain can begin at the boot menu and still be falling at the login screen. |
| [Add a reading, a panel or a menu row of your own](guides/extend.md) | A script of yours can put a reading on the bar, twenty lines of Python give it a panel, and a JSON file adds rows to the menus. |
| [Make another app follow the colour](guides/theme-an-app.md) | Any app that reads its colours from a file can follow the mode. You write a template and one entry, both in your own configuration, and Digitalis writes the file at each change. |
| [Write a wallpaper, an effect or a layer](guides/write-an-effect.md) | Each is one file in GLSL, and the manager finds it by itself. The `//!` lines at its top name it and say which sliders it has. |

## Put it right

| Page | What's in it |
|---|---|
| [When something is wrong](guides/troubleshooting.md) | Find what you see in this list. The first four are the ones you may need from another computer or your phone. |

## Look it up

| Page | What's in it |
|---|---|
| [Shortcuts](reference/keys.md) | Every shortcut, in the order of the cheat sheet, which `Super+/` opens and which can run them too. |
| [Commands](reference/commands.md) | Everything the desktop does, `digitalis` does from a terminal or a script. The keys, the bar and the menus call the same commands. |
| [Bar and panels](reference/panels.md) | What each reading on the bar means, what a click does, and what is in the panel behind it. |
| [Menus and console](reference/menus.md) | What is in each menu, what the system console shows, and which of them has the keyboard when. |
| [Windows and workspaces](reference/windows.md) | How big, how far and under which conditions: what windows do when you drag, snap, resize, group or close them. |
| [Wallpapers](reference/wallpapers.md) | The scenes and cameras there are, which files can be read, how often it all draws, and where the library is. |
| [Wallpaper effects](reference/effects.md) | The 54 effects and layers a wallpaper can have, what they look like, and what each one lets you change. |
| [Modes and colours](reference/colours.md) | Which modes there are, what follows a change and how fast, and the names a template can use. |
| [Lock, sleep and password prompts](reference/lock.md) | What the lock screen, sleep, the end of a session and the password prompt do, step by step and to the second. |
| [Saved settings](reference/settings.md) | What Digitalis remembers between logins, what a new installation starts with, and the options of the screen recorder. |
| [Files](reference/files.md) | Every file that Digitalis reads or writes, starting with the ones that are yours: it reads those last and never writes over them, so they survive every update and every change of mode. |
| [Versions, hardware and graphics cards](reference/hardware.md) | Which system Digitalis is made for, how it finds out what is in your computer, and what it does so that a second graphics card can sleep. |
| [MSI MysticLight keyboard](keyboard/README.md) | How the lighting controller (USB `0db0:1605`) is spoken to, which lights sit under which keys, and how both were measured. |

## Change it

| Page | What's in it |
|---|---|
| [Change Digitalis](develop/README.md) | The desktop runs from its Git checkout with nothing to build. A change is an edit, a picture, a test and a restart. |
| [Concepts](develop/concepts.md) | The words that the code and these pages use, and what happens between a key press and the picture on the screen. |
| [Recipes](develop/recipes.md) | How to add a command, a shortcut, a reading on the bar, a panel, a switch, a menu row, a wallpaper effect, a scene, a template, a setting and a service. |
| [Testing](develop/testing.md) | Which test fits which change, how to run it, and what no test here can show. |
| [Debugging](develop/debugging.md) | Where a program says what went wrong, how to look into a running desktop without disturbing it, and traps that cost others an evening. |
| [Writing](develop/writing.md) | The style of code, comments, commits and text in Digitalis. |
| [The docs](develop/docs.md) | How the pages take their facts from the code, how to add one, and how the site is made from them. |
| [Release](develop/release.md) | How a version gets from `main` to the public repository. |

## How it works inside

| Page | What's in it |
|---|---|
| [Architecture](develop/architecture.md) | Where each part of the code is, what starts it at login, what brings it back when it ends, and in which order the session closes. |
| [State and messages](develop/messages.md) | How a setting is saved, and every word, request and signal that the programs of Digitalis send each other. |
| [Colours and a mode switch](develop/mode-switch.md) | How a colour gets from the palette into an app's configuration, and how a switch changes every surface in the same moment. |
| [The wallpaper engine](develop/wallpaper-engine.md) | One process draws the wallpaper of every screen with OpenGL, in a layer below all windows. This page is for changing what it draws or what it costs. |
| [Windows and the compositor](develop/windows.md) | How Digitalis talks to Hyprland, and what it does about windows that Hyprland doesn't do itself. |
| [Keyboard focus and submaps](develop/keyboard-focus.md) | Hyprland runs a shortcut before a menu sees the key, so `Super+Q` with a menu open would close the window behind it. |
| [Lock and sleep](develop/lock-and-sleep.md) | How the screen gets locked whatever fails, who may unlock it, and why the computer never sleeps while it's open. |
| [Performance](develop/performance.md) | What a key, a frame and an idle minute may cost, how to measure each, and the rules that keep it so. |
| [Security](develop/security.md) | What Digitalis protects, whom it trusts, and the rules for code that touches a password, root or a file from outside. |
| [Upgrading Hyprland](develop/upgrading.md) | What a new Hyprland breaks here, what it makes unnecessary, and the order to go through it. |
| [Decisions](decisions/README.md) | Why Digitalis is built the way it is, one page for each choice that someone would otherwise undo. How it works today is in Architecture and the pages beside it. |
<!-- /facts -->

The [style sheet](style/index.html) shows the colours, type and components as they are drawn. `python3 docs/style/build.py` rebuilds it.
