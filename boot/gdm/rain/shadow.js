// DIGITALIS · the sign-in panel's shadow: the desktop's window shadow, as Hyprland draws it.
//
// Black fades as (1 - d / range) ^ power with the distance d from the panel's rounded edge, moved down
// by an offset. None of it lies under the panel, whose glass would show it. boot/generate.py shadow()
// draws the same for the splash and the lock screen.
//
// A layer under the dialog paints it with cairo, in logical px. The points at distance d from a
// rounded box form that box grown by d, corners included. So filled boxes from the full range inwards,
// each in its own alpha, draw the curve. Then the panel's box is cleared. The layer is painted again
// only if the panel's size changes. It follows the panel's place and opacity and hides with it (the
// user list has no panel).
//
// St's box-shadow, its border-image and a GLSL effect all failed at this:
// docs/decisions/0018-boot-and-login-frame.md
//
// An error removes the layer, and the panel then has no shadow.

import Cairo from 'cairo';
import Graphene from 'gi://Graphene';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const STEP = 0.25;              // logical px between two of the filled boxes (half a pixel at the greeter's scale)

function roundedBox(cr, x, y, w, h, r) {
    cr.newSubPath();
    cr.arc(x + w - r, y + r, r, -Math.PI / 2, 0);
    cr.arc(x + w - r, y + h - r, r, 0, Math.PI / 2);
    cr.arc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
    cr.arc(x + r, y + r, r, Math.PI, 1.5 * Math.PI);
    cr.closePath();
}

export class PanelShadow {
    constructor(params) {
        this._p = params;          // {range, power, dy, alpha, radius}: logical px
        this._actor = null;
        this._ids = [];
        this._size = null;         // the panel size the layer was last painted for
    }

    // Return true once the shadow stands under the panel, false while there is no dialog yet.
    build() {
        if (this._actor)
            return true;
        const dialog = Main.screenShield?._dialog;
        const prompt = dialog?._authPrompt;
        const group = dialog?.get_parent();
        if (!prompt || !group)
            return false;
        const p = this._p;
        this._m = Math.ceil(p.range + p.dy);
        this._actor = new St.DrawingArea({name: 'digitalisPanelShadow', reactive: false});
        this._actor.connect('repaint', area => this._safe(() => this._paint(area)));
        group.insert_child_below(this._actor, dialog);
        this._dialog = dialog;
        this._prompt = prompt;
        this._group = group;
        const follow = () => this._safe(() => this._sync());
        for (const [obj, sig] of [[prompt, 'notify::allocation'], [prompt, 'notify::mapped'],
            [prompt, 'notify::opacity'], [dialog, 'notify::allocation'], [dialog, 'notify::opacity'],
            [dialog, 'notify::translation-y'], [dialog, 'notify::translation-x']])
            this._ids.push([obj, obj.connect(sig, follow)]);
        this._sync();
        return true;
    }

    _sync() {
        const a = this._actor;
        const prompt = this._prompt;
        if (!prompt.mapped || prompt.opacity === 0) {
            a.hide();
            return;
        }
        const box = prompt.get_allocation_box();
        const [w, h] = [box.get_width(), box.get_height()];
        if (w <= 0 || h <= 0) {
            a.hide();
            return;
        }
        const at = prompt.apply_relative_transform_to_point(this._group, new Graphene.Point3D({x: 0, y: 0, z: 0}));
        const m = this._m;
        a.set_position(at.x - m, at.y - m);
        a.set_size(w + 2 * m, h + 2 * m);
        a.opacity = Math.round(prompt.opacity * this._dialog.opacity / 255);
        if (!this._size || this._size[0] !== w || this._size[1] !== h) {
            this._size = [w, h];
            a.queue_repaint();
        }
        a.show();
    }

    _paint(area) {
        const cr = area.get_context();
        try {
            const [w, h] = this._size ?? [0, 0];
            const {range, power, dy, alpha, radius} = this._p;
            const m = this._m;
            cr.setOperator(Cairo.Operator.CLEAR);
            cr.paint();
            if (w > 0 && h > 0) {
                cr.setOperator(Cairo.Operator.SOURCE);
                for (let d = range; d >= 0; d -= STEP) {
                    cr.setSourceRGBA(0, 0, 0, alpha * (1 - d / range) ** power);
                    roundedBox(cr, m - d, m + dy - d, w + 2 * d, h + 2 * d, radius + d);
                    cr.fill();
                }
                cr.setOperator(Cairo.Operator.CLEAR);           // none of it under the panel
                roundedBox(cr, m, m, w, h, radius);
                cr.fill();
            }
        } finally {
            cr.$dispose();
        }
    }

    _safe(fn) {
        try {
            fn();
        } catch (e) {
            console.error(`digitalis-rain: panel shadow: ${e}\n${e.stack ?? ''}`);
            this.destroy();
        }
    }

    destroy() {
        for (const [obj, id] of this._ids) {
            try {
                obj.disconnect(id);
            } catch (_e) {
                // the dialog went first
            }
        }
        this._ids = [];
        this._actor?.destroy();
        this._actor = null;
    }
}
