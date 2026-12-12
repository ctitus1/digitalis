// DIGITALIS · the code rain's rules, as boot/plymouth/digitalis.script and boot/generate.py (class
// Rain) have them. No imports: `gjs -m` runs it against the Python twin (boot/generate.py simcheck).
// A stream: {c, li, v, L, spd, pos, nxt, op, glow}. step() returns the streams that changed place
// or picture, so the caller touches only those actors.
//
// rows and cols are the screen's, in cells: frame 0's streams in columns the screen has are kept,
// and a screen wider than the frame was drawn for gets its extra columns started mid-fall, one to
// three streams each, as the splash starts them. With cols = data.ncol nothing is added or left
// out and no random number is spent, so simcheck still compares like with like.

export class Sim {
    constructor(data, rows, cols = data.ncol, random = Math.random) {
        this.k = data.rain;                 // FPS, SPD_MIN, SPD_MAX, P2, P3, GAP, OP_MIN, OP_RNG, BEAT, SWAP
        this.lens = data.lens;
        this.nvar = data.nvar;
        this.ncol = cols;
        this.rows = rows;
        this.random = random;
        this.tick = 0;
        this.surge = 0;
        this.beatN = 0;
        this.st = data.streams.filter(s => s.c < cols).map(s => ({...s, L: data.lens[s.li], glow: 0}));
        for (let c = data.ncol; c < cols; c++) {
            const q = random();
            const n = 1 + (q < this.k.P2) + (q < this.k.P3);
            for (let j = 0; j < n; j++) {
                const s = {c};
                this._spawn(s, true);
                this.st.push(s);
            }
        }
    }

    _spawn(s, first = false) {
        const k = this.k, r = this.random;
        s.li = Math.floor(r() * this.lens.length);
        s.v = s.li * this.nvar + Math.floor(r() * this.nvar);
        s.L = this.lens[s.li];
        s.spd = (k.SPD_MIN + r() * (k.SPD_MAX - k.SPD_MIN)) / k.FPS;
        // nxt: the row whose top the head crosses next; the strip's top sits at row nxt - L
        if (first) {
            s.pos = r() * (this.rows + s.L);
            s.nxt = Math.floor(s.pos) + 1;
        } else {
            s.nxt = -Math.floor(r() * k.GAP);
            s.pos = s.nxt - 0.5;
        }
        s.op = k.OP_MIN + r() * k.OP_RNG;
        s.glow = 0;
    }

    _beat() {
        const r = this.random;
        const amp = this.beatN % 2 === 0 ? 1 : 0.55;
        this.beatN++;
        this.surge = amp;
        const n = 2 + Math.floor(r() * 2);
        for (let p = 0; p < n; p++) {
            const pc = r() * this.ncol;
            const rad = 5 + r() * 8;
            for (const s of this.st) {
                const d = Math.abs(s.c - pc) / rad;
                if (d < 1) {
                    const g = amp * (1 - d * d) * (1 - d * d);
                    if (g > s.glow)
                        s.glow = g;
                }
            }
        }
    }

    step() {
        const changed = [];
        this.tick++;
        if (this.tick % this.k.BEAT === 0)
            this._beat();
        this.surge *= 0.88;
        const kk = 1 + 0.4 * this.surge;
        for (const s of this.st) {
            let moved = false;
            s.pos += s.spd * kk;
            if (s.pos >= s.nxt) {
                const rr = s.nxt;
                s.nxt = rr + 1;
                if (rr - s.L + 1 > this.rows)
                    this._spawn(s);
                else if (this.random() < this.k.SWAP)
                    s.v = s.li * this.nvar + Math.floor(this.random() * this.nvar);
                moved = true;
            }
            if (s.glow > 0.004) {
                s.glow *= 0.9;
                moved = true;
            }
            if (moved)
                changed.push(s);
        }
        return changed;
    }
}
