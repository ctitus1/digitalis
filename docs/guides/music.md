# Control what's playing

The title on the bar is the remote control: click it to go to the player, right-click for the next track, middle-click for the one before, and scroll to
move 5 seconds. The media keys do their part on the lock screen too.

## Pick the player

The bar and the media keys act on one player. The **MEDIA** panel, which drops from the song's title, has two rows, one for music and one for video,
each with its own buttons. So a paused song and a film can both be there.

**The bar** follows what `playerctl` calls the default, for players that offer controls to the desktop (MPRIS). With `playerctld` running that's
normally the one used last. A paused song can stay up. Without a title or artist you see the player's name.

**The panels** pick the player that last started, went on, or changed its title, for each of the two rows. If two are level, the one that is playing
wins. Only something with a title counts.

Spotify, the music sites they know, and local files with an audio ending are music. A browser is otherwise video, unless it names an album. VLC and
mpv are video, any other app is music.

[Your own player](extend.md#your-music-player-in-media) can take the empty music row, so that one click starts it.

## See the music

Put something on, and the wallpaper, the system console and the keyboard follow it. Nothing has to be set up: they listen to what the computer plays,
never to the microphone.

- The [wallpaper](../reference/wallpapers.md#scenes): every scene, and most effects, layers and cameras. Their **Music** slider in the wallpaper
  manager says how much.
- The [system console](../reference/menus.md#system-console), with 48 bars from bass to treble.
- The keyboard's [Music layer](keyboard-lights.md#combine-layers), with bass on the left.

They follow everything on the default output together, so a game moves them as well, even while the song on the bar is paused. If nothing moves, look
in the **SOUND** panel whether the right output is the default.

## Rhythmbox

Rhythmbox takes on the desktop's look by itself, through a plugin called **Digitalis look**: graphite panels, an accent on the row you're on, and the
mode's colours as they change, with the classic toolbar or the Alternative one. To do without, clear it under **Plugins**. It uses the colours of the
Digitalis GTK theme, and does nothing under another.

### Volume slider

With the Alternative Toolbar (`rhythmbox-plugin-alternative-toolbar`) you also get a volume slider beside the playback buttons. If it isn't there,
switch off the toolbar's own volume button.

Click the speaker to mute. The wheel over either one changes 5 points a notch, and so do the arrow keys once `Tab` has brought you there. Rest on it
to read the percentage.

It follows changes made elsewhere. When a song starts, your level is set again, in case the sound server brought back another. While you drag and
shortly after, late reports are ignored, or the slider would jump.

<details>
<summary>Why it's like this</summary>

**The slider has a scale of its own.** Rhythmbox's playback engines count volume in different ways. For the one with several streams the plugin cubes
the slider's value, so that its percentage is the one pavucontrol shows. At 50% the gain is 0.125, about −18 dB.

**What counts as a beat.** The wallpaper measures 20 bands for each stereo channel, the keyboard 32 in all. A strong bass peak well above what came
before is a kick drum, and the next one counts after 200 ms at the earliest.

**One `cava` each.** Every visualiser runs its own copy, so a change of mode can recolour a `cava` in your terminal without stopping the others.

**Elapsed time** is worked out from what the player last said and how fast it plays. Without a length there's no progress bar.

</details>

[All pages](../README.md)
