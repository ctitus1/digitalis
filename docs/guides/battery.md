# Make the battery last

Most of it happens by itself: on battery the wallpaper draws half as often, and a second graphics card (the discrete GPU) sleeps until something needs
it. This is what's left for you.

## Let the fast graphics card sleep

On a laptop with two cards, look at the bar. `DGPU off` means the discrete one is asleep. A number or `on` means that it's awake.

If it stays awake, rest on **DGPU**. In the **SYSTEM** panel, *used by* lists the programs of yours that hold it open: a game, a model that is loaded, a
program you started with `prime-run`. A screen on its port wakes it too. An empty list doesn't mean that it will sleep at once.

Ollama keeps a model in the card's memory. Rest on **LLM**, click the model, and click again on **SURE?** to unload it.

Looking doesn't wake it: [how Digitalis asks](../reference/hardware.md#how-the-gpu-sleeps).

## Pick a power profile

Rest on **BAT** and take **POWER SAVER** under **POWER PROFILE**. It's the system's own setting, so it stays when you go to GNOME. The panel says how long
the charge will last, and how much power is going out.

## Draw less

- **The wallpaper** goes from 60 to 30 pictures a second on battery, and nearly stops behind a fullscreen window. `Super+W` turns it off altogether.
  [What it draws when](../reference/wallpapers.md#frame-rate-and-power)
- **A screen effect** runs over everything on the screen, and *Glitch* is the heaviest. `Super+Shift+X` takes it off.
- **Performance mode**, `Super+Shift+G`, does without blur, shadows and motion as well, and shows a still in place of the wallpaper.

## Let it sleep sooner

On battery the screen locks after <!--n:idle_lock-->5<!--/n--> minutes and the laptop sleeps after <!--n:idle_sleep-->30<!--/n-->.
[Shorter times](lock-and-sleep.md#choose-when-it-locks-and-sleeps) are in the same panel. A fullscreen window keeps it awake, even if the video in it is
paused.

## When it runs low

**BAT** turns amber at <!--n:battery_low-->25<!--/n-->% and red at <!--n:battery_critical-->12<!--/n-->%. Warnings come at 20%, 10% and 5%, and the
last two stay until you plug in or dismiss them. What happens when the battery is nearly empty, such as hybrid sleep, is up to your system's UPower
settings.

[All pages](../README.md)
