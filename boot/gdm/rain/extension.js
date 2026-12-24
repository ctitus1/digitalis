// DIGITALIS · the code rain keeps falling behind the login screen (GDM greeter only).
//
// The backdrop is a still, the boot splash's first frame, set in the greeter's dconf
// (com.ubuntu.login-screen) on #lockDialogGroup, which spans every monitor. This extension lays the
// same picture over it as sprites, under the sign-in dialog: a layer for each monitor at its own size
// and scale, with the backdrop's fade and an actor for each stream. The strips and the first state
// are plymouth's, and sim.js has its rules. stylesheet.css (from boot/gdm/gdm.css) styles the prompt.
// GNOME Shell loads and drops it with the extension.
//
// Nothing here may break the login. Every entry point is wrapped, and an error in the rain removes
// only the rain, which leaves the still. The layers are not reactive and lie below every other child,
// so they can't cover the dialog or catch its input.
//
// shadow.js gives the sign-in panel its window shadow. Rain and shadow fail separately.
//
// Design: docs/decisions/0018-boot-and-login-frame.md

import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {PanelShadow} from './shadow.js';
import {Sim} from './sim.js';

const REF_W = 2560, REF_H = 1600;
// If no frame was painted for this long, the screens are off (mutter doesn't paint a monitor in
// power save) or nothing shows the rain. Then it stops until the next painted frame.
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
            // A painted frame means that a screen is on and shows the stage.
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

    // Run a part of the rain. Any error ends the rain for good, and nothing else.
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
                // the still shows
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
        // #lockDialogGroup spans all monitors. A layer for each keeps the picture from being
        // stretched.
        monitors.forEach((mon, i) => {
            const layer = this._layer(mon);
            this._layers.push(layer);
            group.insert_child_at_index(layer.actor, i);
        });
        this._startTimer();
    }

    _layer(mon) {
        const d = this._data;
        // u is one reference pixel in stage units. The picture is drawn for 2560x1600 device pixels
        // and fitted to the monitor as plymouth fits it.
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
        // GNOME Shell can destroy the group first, when the greeter ends. The timer must not
        // outlive the layers.
        layer.actor.connect('destroy', () => {
            const i = this._layers.indexOf(layer);
            if (i >= 0)
                this._layers.splice(i, 1);
            if (!this._layers.length)
                this._stopTimer();
        });
        return layer;
    }

    // Start the timer that steps the rain.
    //
    // Its priority is above the redraw (HIGH_IDLE + 50) and below input and D-Bus. At idle priority
    // the rain stalls for up to half a second at a modifier key: GNOME Shell then eases its
    // caps-lock warning, and at 240 Hz those redraws leave an idle timer no turn.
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

    // A stream's actor is allocated once, at the top of its layer. translation_y only repaints it,
    // while a change of y would lay out the whole layer at every step.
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
