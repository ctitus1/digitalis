// DIGITALIS · the code rain keeps falling behind the login screen (GDM greeter only).
//
// The login screen's backdrop is a still: the boot splash's first frame, set through the greeter's
// dconf (com.ubuntu.login-screen) on #lockDialogGroup, which spans every monitor. This lays the
// same picture over it as sprites, one layer per monitor at that monitor's own size and scale (the
// backdrop fade, then one actor per stream, exactly the strips and the starting state plymouth has,
// and on a wider screen the extra columns plymouth adds), at the very bottom of that group, under
// the sign-in dialog, and steps them 25 times a second with the splash's rules (sim.js). Nothing
// else is touched. The extension's stylesheet (stylesheet.css, from boot/gdm/gdm.css) styles the
// prompt; GNOME Shell loads it with the extension and drops it with it.
//
// Fail-safe by construction: every entry point is wrapped, and an error in the rain tears down
// the rain alone, which leaves the still exactly as it was. The layers are not reactive and sit
// below every other child, so they cannot cover or catch input meant for the dialog. The rain plays
// for as long as the login screen is up and ends with the greeter when a session starts.
//
// It also gives the sign-in panel the desktop's window shadow (shadow.js), on its own: either part
// failing leaves the other alone.

import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {PanelShadow} from './shadow.js';
import {Sim} from './sim.js';

const REF_W = 2560, REF_H = 1600;
// With no frame painted for this long the screens are off (mutter stops painting a monitor in
// power save) or nothing shows the rain: it stops stepping until the next frame is painted.
const IDLE_US = 1000 * 1000;

export default class DigitalisRain extends Extension {
    enable() {
        try {
            const [, bytes] = this.dir.get_child('rain.json').load_contents(null);
            this._data = JSON.parse(new TextDecoder().decode(bytes));
        } catch (e) {
            console.error(`digitalis-rain: rain.json: ${e}`);
            return;                                   // nothing to draw with: the still shows
        }
        this._layers = [];
        this._rainOff = false;
        this._shade();                                // first, and on its own: a failing rain leaves it
        this._startupId = Main.layoutManager.connect('startup-complete', () => {
            this._shade();
            this._rain(() => this._build());
        });
        this._rain(() => {
            this._monitorsId = Main.layoutManager.connect('monitors-changed', () => this._rain(() => {
                this._unbuild();
                this._build();
            }));
            // a painted frame means a screen is on and shows the stage: the rain steps while frames come
            this._paintedAt = GLib.get_monotonic_time();
            this._paintId = global.stage.connect('after-paint', () => {
                this._paintedAt = GLib.get_monotonic_time();
                if (!this._timer && this._layers.length)
                    this._rain(() => this._startTimer());
            });
            this._build();
        });
    }

    disable() {
        try {
            this._shadow?.destroy();
            this._shadow = null;
        } catch (e) {
            console.error(`digitalis-rain: ${e}`);
        }
        try {
            if (this._startupId) {
                Main.layoutManager.disconnect(this._startupId);
                this._startupId = 0;
            }
            this._stopRain();
        } catch (e) {
            console.error(`digitalis-rain: ${e}`);
        }
        this._data = null;
    }

    _shade() {
        try {
            if (!this._shadow && this._data?.panel)
                this._shadow = new PanelShadow(this._data.panel);
            if (this._shadow && !this._shadow.build())
                return;                                   // no dialog yet: startup-complete calls again
        } catch (e) {
            console.error(`digitalis-rain: panel shadow: ${e}\n${e.stack ?? ''}`);
            this._shadow?.destroy();
            this._shadow = null;
        }
    }

    // Run part of the rain; any error ends the rain for good (the still shows), and nothing else.
    _rain(fn) {
        if (this._rainOff)
            return;
        try {
            fn();
        } catch (e) {
            console.error(`digitalis-rain: ${e}\n${e.stack ?? ''}`);
            this._rainOff = true;
            try {
                this._stopRain();
            } catch (_e) {
                // nothing left to do: the still is what shows
            }
        }
    }

    _stopRain() {
        if (this._monitorsId) {
            Main.layoutManager.disconnect(this._monitorsId);
            this._monitorsId = 0;
        }
        if (this._paintId) {
            global.stage.disconnect(this._paintId);
            this._paintId = 0;
        }
        this._unbuild();
    }

    _url(name) {
        return `url("${this.dir.get_child(name).get_uri()}")`;
    }

    _build() {
        if (this._layers.length)
            return;
        const group = Main.screenShield?._lockDialogGroup;
        const monitors = Main.layoutManager.monitors;
        if (!group || !monitors?.length || !this._data)
            return;                                   // not ready yet: startup-complete calls again
        const d = this._data;
        this._styles = [];
        for (let v = 0; v < d.lens.length * d.nvar; v++) {
            const name = `rain${String(v).padStart(2, '0')}.png`;
            this._styles.push(`background-image: ${this._url(name)}; background-size: cover;`);
        }
        // #lockDialogGroup spans all monitors (screenShieldGroup is bound to the whole stage): one
        // layer on each, so none is a stretched slice of another's picture
        monitors.forEach((mon, i) => {
            const layer = this._layer(mon);
            this._layers.push(layer);
            group.insert_child_at_index(layer.actor, i);
        });
        this._startTimer();
    }

    _layer(mon) {
        const d = this._data;
        // one reference pixel in stage units: the picture is drawn for 2560x1600 device pixels and
        // fitted to the monitor as plymouth fits it
        const stScale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const monScale = stScale > 1 ? 1 : global.display.get_monitor_scale(mon.index);
        const fit = Math.min(mon.width * monScale / REF_W, mon.height * monScale / REF_H);
        const u = fit / monScale;
        const layer = {cw: d.colw * u, ch: d.cell * u, dim: d.dim};
        layer.sim = new Sim(d, mon.height / layer.ch, Math.floor(mon.width / layer.cw) + 1);
        layer.actor = new St.Widget({
            name: 'digitalisRain',
            reactive: false,
            clip_to_allocation: true,
            x: mon.x, y: mon.y, width: mon.width, height: mon.height,
            style: `background-color: ${d.bg}; background-image: ${this._url('bg.png')}; background-size: cover;`,
        });
        for (const s of layer.sim.st) {
            s.actor = new St.Widget({reactive: false, width: layer.cw, x: s.c * layer.cw, y: 0});
            s.shown = -1;
            layer.actor.add_child(s.actor);
            this._place(layer, s);
        }
        // Shell may destroy the group first (the greeter ending): the timer must not outlive the layers
        layer.actor.connect('destroy', () => {
            const i = this._layers.indexOf(layer);
            if (i >= 0)
                this._layers.splice(i, 1);
            if (!this._layers.length)
                this._stopTimer();
        });
        return layer;
    }

    // Above the redraw (Clutter's is HIGH_IDLE + 50), below input and D-Bus. At idle priority it
    // stalled 200-490 ms at a time while a modifier key was pressed: Shell's caps-lock warning
    // eases its height for 200 ms on every modifier change, even when it is hidden, and at 240 Hz
    // the redraws that keeps due left an idle-priority timer no turn (measured on the real login
    // screen: the main loop stayed free, the rain's steps and frames stopped).
    // It stops itself once no frame has been painted for IDLE_US: the greeter left idle fades out and
    // the monitors go into power save, and the rain stood stepping all night under them. The next
    // painted frame (any redraw: the monitors waking, a key) starts it again.
    _startTimer() {
        if (this._timer || !this._layers.length)
            return;
        this._timer = GLib.timeout_add(GLib.PRIORITY_HIGH_IDLE, Math.round(1000 / this._data.rain.FPS), () => {
            let keep = false;
            this._rain(() => {
                if (GLib.get_monotonic_time() - this._paintedAt > IDLE_US)
                    return;                           // keep = false: wait for a frame
                for (const layer of this._layers) {
                    if (!layer.actor.mapped)
                        continue;
                    for (const s of layer.sim.step())
                        this._place(layer, s);
                }
                keep = true;
            });
            if (!keep)
                this._timer = 0;
            return keep ? GLib.SOURCE_CONTINUE : GLib.SOURCE_REMOVE;
        });
    }

    _stopTimer() {
        if (this._timer) {
            GLib.source_remove(this._timer);
            this._timer = 0;
        }
    }

    // A stream's actor is allocated once at the top of its layer and moved by its transform:
    // translation only repaints, where y relaid out the layer on every step.
    _place(layer, s) {
        const a = s.actor;
        if (s.shown !== s.v) {
            a.set_style(this._styles[s.v]);
            a.height = s.L * layer.ch;
            s.shown = s.v;
        }
        a.translation_y = (s.nxt - s.L) * layer.ch;
        a.opacity = Math.round(255 * Math.min(1, (s.op + (1 - s.op) * s.glow) * layer.dim));
    }

    _unbuild() {
        this._stopTimer();
        const layers = this._layers ?? [];
        this._layers = [];
        for (const layer of layers)
            layer.actor.destroy();
    }
}
