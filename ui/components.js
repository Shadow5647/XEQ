/*
 * XEQ UI components: one flat (2D) style, plain JS, no build step.
 * Behaviour (drag/scroll/keys, stick-to-centre, step arrows on the dropdown) follows eqMac's
 * open-source components (github.com/bitgapp/eqMac, Apache-2.0); the visuals are our own.
 * Icons come from eqMac (ui/icons.js). See ui/NOTICE.
 */
'use strict';

const $ = (id) => document.getElementById(id);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const map = (v, a, b, c, d) => c + ((v - a) * (d - c)) / (b - a);
const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const CHECK_SVG = '<svg viewBox="0 0 12 12"><path d="M2.5 6.3 L5 8.6 L9.6 3.6"/></svg>';

function icon(name, size) {
  const holder = document.createElement('span');
  holder.innerHTML = window.ICONS[name];
  const svg = holder.firstElementChild;
  svg.removeAttribute('id');
  svg.setAttribute('width', size);
  svg.setAttribute('height', size);
  return svg;
}

function throttle(fn, ms) {
  let last = 0, timer = null, pending;
  return (...args) => {
    pending = args;
    const run = () => { last = performance.now(); timer = null; fn(...pending); };
    const wait = ms - (performance.now() - last);
    if (wait <= 0) run();
    else if (!timer) timer = setTimeout(run, wait);
  };
}

/* Shared drag helper: calls move(dx, dy, event) while the pointer is held. */
function draggable(el, { start, move, end }) {
  let last = null;
  el.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || (start && start(e) === false)) return;
    e.preventDefault();
    el.setPointerCapture(e.pointerId);
    last = { x: e.clientX, y: e.clientY };
  });
  el.addEventListener('pointermove', (e) => {
    if (!last) return;
    const dx = e.clientX - last.x, dy = e.clientY - last.y;
    last = { x: e.clientX, y: e.clientY };
    move(dx, dy, e);
  });
  const stop = () => { if (last) { last = null; end && end(); } };
  el.addEventListener('pointerup', stop);
  el.addEventListener('pointercancel', stop);
}

/* ---------------- Toggle ---------------- */

class Toggle {
  constructor(el, onChange) {
    Object.assign(this, { el, onChange, enabled: true });
    el.classList.add('toggle');
    el.setAttribute('role', 'switch');
    el.tabIndex = 0;
    el.innerHTML = '<span class="dot"></span>';
    el.addEventListener('mousedown', (e) => e.stopPropagation()); // never a window drag
    el.addEventListener('click', () => this.flip());
    el.addEventListener('keydown', (e) => {
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); this.flip(); }
    });
  }
  set(on) { this.state = !!on; this.el.classList.toggle('on', this.state); this.el.setAttribute('aria-checked', String(this.state)); }
  flip() { if (!this.enabled) return; this.set(!this.state); this.onChange(this.state); }
}

/* ---------------- Knob: flat ring, 270 degrees ---------------- */

function arcPath(a1, a2, r = 40) {
  const pt = (a) => [50 + r * Math.sin(a * Math.PI / 180), 50 - r * Math.cos(a * Math.PI / 180)];
  const [x1, y1] = pt(a1), [x2, y2] = pt(a2);
  return `M${x1.toFixed(2)},${y1.toFixed(2)} A${r},${r} 0 ${a2 - a1 > 180 ? 1 : 0} 1 ${x2.toFixed(2)},${y2.toFixed(2)}`;
}

class Knob {
  constructor(el, { min = 0, max = 100, value, middle, size = 64, origin = 'min', label, stick = false, step = 1, noReset = false, onInput }) {
    Object.assign(this, { el, min, max, origin, stick, step, noReset, onInput, enabled: true, dragging: false });
    this.middle = middle ?? (min + max) / 2;
    el.className = 'knob';
    el.style.width = el.style.height = `${size}px`;
    el.tabIndex = 0;
    el.setAttribute('role', 'slider');
    el.setAttribute('aria-label', label || 'knob');
    el.innerHTML = `<svg viewBox="0 0 100 100"><path class="track" d="${arcPath(-135, 135)}"/><path class="value"/>
      <circle class="face" cx="50" cy="50" r="29"/><line class="needle" x1="50" y1="50" x2="50" y2="29"/></svg>`;
    this.arc = el.querySelector('.value');
    this.needle = el.querySelector('.needle');
    this.setValue(value ?? this.middle);
    draggable(el, {
      start: () => { if (!this.enabled) return false; el.focus(); this.cancelAnimation(); this.dragging = true; el.classList.add('dragging'); },
      move: (dx, dy, e) => this.userSet(this.value + (dx - dy) * ((this.max - this.min) / 200) * (e.shiftKey ? 0.2 : 1), true),
      end: () => { this.dragging = false; el.classList.remove('dragging'); },
    });
    el.addEventListener('wheel', (e) => {
      if (!this.enabled) return;
      e.preventDefault();
      this.cancelAnimation();
      this.userSet(this.value + ((e.deltaX - e.deltaY) * (this.max - this.min)) / 1000, true);
    }, { passive: false });
    el.addEventListener('dblclick', () => { if (this.enabled && !this.noReset) this.animateTo(this.middle); });
    el.addEventListener('keydown', (e) => {
      if (!this.enabled) return;
      const s = this.step * (e.shiftKey ? 10 : 1);
      const keys = { ArrowUp: s, ArrowRight: s, ArrowDown: -s, ArrowLeft: -s };
      if (e.key in keys) { e.preventDefault(); this.userSet(this.value + keys[e.key]); }
    });
  }
  angle(v) { return map(v, this.min, this.max, -135, 135); }
  setValue(v) {
    this.value = clamp(v, this.min, this.max);
    const a = this.angle(this.value), a0 = this.origin === 'middle' ? this.angle(this.middle) : -135;
    const lo = Math.min(a0, a), hi = Math.max(a0, a);
    this.arc.setAttribute('d', hi - lo < 0.5 ? '' : arcPath(lo, hi));
    this.needle.setAttribute('transform', `rotate(${a.toFixed(2)} 50 50)`);
    this.el.setAttribute('aria-valuenow', String(Math.round(this.value * 100) / 100));
  }
  userSet(v, sticky = false) {
    // stick to the centre while dragging across it (eqMac behaviour)
    if (sticky && this.stick) {
      const near = Math.abs(v - this.middle) < (this.max - this.min) * 0.012;
      const crossed = (this.value - this.middle) * (v - this.middle) < 0;
      if (near || crossed) v = this.middle;
    }
    const before = this.value;
    this.setValue(v);
    if (this.value !== before) this.onInput(this.value);
  }
  setRange(min, max) { this.min = min; this.max = max; this.setValue(this.value); }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); }
  cancelAnimation() { if (this.anim) clearTimeout(this.anim); this.anim = null; }
  animateTo(target, ms = 300) {
    this.cancelAnimation();
    const from = this.value, t0 = performance.now();
    const step = () => {
      const t = Math.min(1, (performance.now() - t0) / ms);
      this.userSet(from + (target - from) * (1 - Math.pow(1 - t, 3)));
      this.anim = t < 1 ? setTimeout(step, 16) : null;
    };
    step();
  }
}

/* ---------------- Dropdown (with ▲▼ to step through items) ---------------- */

class Dropdown {
  constructor(el, { items = [], onChange, placeholder = '' }) {
    Object.assign(this, { el, items, onChange, placeholder, enabled: true });
    el.classList.add('dropdown');
    el.innerHTML = `<div class="dropdown-button" tabindex="0" role="button" aria-haspopup="listbox">
        <span class="lead"></span><div class="value"></div>
        <div class="arrows"><span class="arrow up" title="Previous"></span><span class="arrow down" title="Next"></span></div>
      </div><div class="select-box" role="listbox" hidden></div>`;
    this.button = el.querySelector('.dropdown-button');
    this.label = el.querySelector('.value');
    this.lead = el.querySelector('.lead');
    this.box = el.querySelector('.select-box');
    el.querySelector('.arrow.up').append(icon('triangle', 7));
    el.querySelector('.arrow.down').append(icon('triangle', 7));
    this.button.addEventListener('click', (e) => {
      if (!this.enabled) return;
      const arrow = e.target.closest('.arrow');
      if (arrow) { this.step(arrow.classList.contains('up') ? -1 : 1); return; }
      this.isOpen ? this.close() : this.open();
    });
    this.button.addEventListener('wheel', (e) => {
      if (!this.enabled || this.isOpen) return;
      e.preventDefault();
      const now = performance.now();
      if (now - (this.lastWheel || 0) < 180 || Math.abs(e.deltaY) < 3) return;
      this.lastWheel = now;
      this.step(e.deltaY > 0 ? 1 : -1);
    }, { passive: false });
    this.button.addEventListener('keydown', (e) => this.key(e));
    document.addEventListener('pointerdown', (e) => { if (this.isOpen && !this.el.contains(e.target)) this.close(); }, true);
  }
  get index() { return this.items.findIndex((i) => i.id === this.value); }
  setItems(items) { this.items = items; this.set(this.value); }
  set(value) {
    this.value = value;
    const item = this.items[this.index];
    this.label.textContent = item ? item.label : this.placeholder;
    this.lead.replaceChildren(...(item && item.icon ? [icon(item.icon, 12)] : []));
  }
  choose(value) { if (value === this.value) return; this.set(value); this.onChange(value); }
  step(delta) {
    const list = this.items.filter((i) => !i.disabled);
    const i = list.findIndex((x) => x.id === this.value);
    const next = list[clamp(i + delta, 0, list.length - 1)];
    if (next) this.choose(next.id);
  }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); if (!on) this.close(); }
  open() {
    this.isOpen = true;
    this.active = this.index;
    this.box.innerHTML = '';
    this.items.forEach((item, i) => {
      const row = h('div', 'item' + (item.id === this.value ? ' selected' : '') + (item.disabled ? ' muted' : ''));
      row.setAttribute('role', 'option');
      if (item.icon) row.append(icon(item.icon, 11));
      row.append(h('span', 'text'), h('span', 'hint'));
      row.querySelector('.text').textContent = item.label;
      row.querySelector('.hint').textContent = item.hint || '';
      if (!item.disabled) {
        row.addEventListener('click', () => { this.choose(item.id); this.close(); });
        row.addEventListener('mouseenter', () => this.highlight(i));
      }
      this.box.append(row);
    });
    this.box.hidden = false;
    const rect = this.button.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - 8, above = rect.top - 8;
    const down = below >= this.box.scrollHeight || below >= above;
    this.box.style.top = down ? `${this.button.offsetHeight + 4}px` : '';
    this.box.style.bottom = down ? '' : `${this.button.offsetHeight + 4}px`;
    this.box.style.maxHeight = `${Math.max(80, down ? below : above)}px`;
    this.box.children[this.index]?.scrollIntoView({ block: 'nearest' });
  }
  close() { this.isOpen = false; this.box.hidden = true; }
  highlight(i) { this.active = i; [...this.box.children].forEach((r, j) => r.classList.toggle('active', j === i)); }
  key(e) {
    if (!this.enabled) return;
    if (!this.isOpen) {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); this.step(e.key === 'ArrowUp' ? -1 : 1); }
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); this.open(); }
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Escape') this.close();
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      this.highlight(clamp(this.active + (e.key === 'ArrowDown' ? 1 : -1), 0, this.items.length - 1));
      this.box.children[this.active].scrollIntoView({ block: 'nearest' });
    }
    if ((e.key === 'Enter' || e.key === ' ') && !this.items[this.active]?.disabled) { this.choose(this.items[this.active].id); this.close(); }
  }
}

/* ---------------- VSlider: EQ fader + live loudness bar behind it ---------------- */

class VSlider {
  constructor(el, { min = -24, max = 24, height = 120, onInput }) {
    Object.assign(this, { el, min, max, height, onInput, enabled: true, value: 0 });
    el.className = 'vslider';
    el.style.height = `${height}px`;
    el.innerHTML = '<div class="level"><div class="level-fill"></div></div><div class="track"></div><div class="fill"></div><div class="zero"></div><div class="thumb"></div>';
    this.levelFill = el.querySelector('.level-fill');
    this.fill = el.querySelector('.fill');
    this.thumb = el.querySelector('.thumb');
    el.querySelector('.zero').style.top = `${this.y(0)}px`;
    draggable(el, {
      start: (e) => {
        if (!this.enabled) return false;
        if (!e.target.closest('.thumb')) this.userSet(this.valueAt(e)); // click on the track jumps there
      },
      move: (dx, dy, e) => this.userSet(this.value - dy * ((this.max - this.min) / (this.height - 14)) * (e.shiftKey ? 0.2 : 1)),
    });
    el.addEventListener('wheel', (e) => {
      if (!this.enabled) return;
      e.preventDefault();
      this.userSet(this.value - e.deltaY * (this.max - this.min) / 600);
    }, { passive: false });
    el.addEventListener('dblclick', () => this.enabled && this.userSet((this.min + this.max) / 2));
  }
  y(v) { return map(v, this.min, this.max, this.height - 7, 7); }  // thumb centre
  valueAt(e) { const r = this.el.getBoundingClientRect(); return map(e.clientY - r.top, this.height - 7, 7, this.min, this.max); }
  setValue(v) {
    this.value = clamp(v, this.min, this.max);
    const y = this.y(this.value), y0 = this.y(0);
    this.thumb.style.top = `${y - 6}px`;
    this.fill.style.top = `${Math.min(y, y0)}px`;
    this.fill.style.height = `${Math.abs(y - y0)}px`;
  }
  /* How loud this band is now: -60 dBFS (empty) .. 0 dBFS (full) */
  setLevel(db) { this.levelFill.style.height = `${clamp(map(db, -60, 0, 0, 100), 0, 100)}%`; }
  userSet(v) {
    let nv = clamp(v, this.min, this.max);
    if (Math.abs(nv) < (this.max - this.min) * 0.01) nv = 0; // stick to 0 dB
    if (nv === this.value) return;
    this.setValue(nv);
    this.onInput(this.value);
  }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); }
}

/* ---------------- FlatSlider (horizontal) ---------------- */

class FlatSlider {
  constructor(el, { min = -24, max = 24, fromMin = false, onInput }) {
    Object.assign(this, { el, min, max, fromMin, onInput, enabled: true, value: 0 });
    el.className = 'flat-slider' + (fromMin ? ' from-min' : '');
    el.innerHTML = '<div class="track"></div><div class="fill"></div><div class="notch"></div><div class="thumb"></div>';
    this.fill = el.querySelector('.fill');
    this.knob = el.querySelector('.thumb');
    const toValue = (x) => map(clamp(x, 0, 1), 0, 1, this.min, this.max);
    draggable(el, {
      start: (e) => {
        if (!this.enabled) return false;
        const r = el.getBoundingClientRect();
        if (!e.target.closest('.thumb')) this.userSet(toValue((e.clientX - r.left) / r.width));
      },
      move: (dx, dy, e) => this.userSet(this.value + dx * (this.max - this.min) / this.el.clientWidth * (e.shiftKey ? 0.2 : 1)),
    });
    el.addEventListener('wheel', (e) => {
      if (!this.enabled) return;
      e.preventDefault();
      this.userSet(this.value + (e.deltaX - e.deltaY) * (this.max - this.min) / 800);
    }, { passive: false });
    el.addEventListener('dblclick', () => this.enabled && this.userSet(this.fromMin ? this.max : (this.min + this.max) / 2));
  }
  setValue(v) {
    this.value = clamp(v, this.min, this.max);
    const p = map(this.value, this.min, this.max, 0, 100), mid = this.fromMin ? 0 : 50;
    this.knob.style.left = `${p}%`;
    this.fill.style.left = `${Math.min(p, mid)}%`;
    this.fill.style.width = `${Math.abs(p - mid)}%`;
  }
  userSet(v) {
    let nv = clamp(v, this.min, this.max);
    if (!this.fromMin && Math.abs(nv - (this.min + this.max) / 2) < (this.max - this.min) * 0.01) nv = (this.min + this.max) / 2;
    if (nv === this.value) return;
    this.setValue(nv);
    this.onInput(this.value);
  }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); }
  animateTo(target, ms = 300) {
    clearTimeout(this.anim);
    const from = this.value, t0 = performance.now();
    const step = () => {
      const t = Math.min(1, (performance.now() - t0) / ms);
      this.userSet(from + (target - from) * (1 - Math.pow(1 - t, 3)));
      this.anim = t < 1 ? setTimeout(step, 16) : null;
    };
    step();
  }
}

/* ---------------- Checkbox ---------------- */

class Checkbox {
  constructor(el, { label, onChange }) {
    Object.assign(this, { el, onChange, enabled: true });
    el.className = 'checkbox';
    el.tabIndex = 0;
    el.setAttribute('role', 'checkbox');
    el.innerHTML = `<span class="box">${CHECK_SVG}</span><span class="text"></span>`;
    el.querySelector('.text').textContent = label || '';
    const flip = () => { if (!this.enabled) return; this.set(!this.checked); this.onChange(this.checked); };
    el.addEventListener('click', flip);
    el.addEventListener('keydown', (e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); flip(); } });
  }
  set(on) { this.checked = !!on; this.el.classList.toggle('checked', this.checked); this.el.setAttribute('aria-checked', String(this.checked)); }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); }
}

/* ---------------- Scrub: a value box you drag up/down (or scroll) to change ---------------- */

class Scrub {
  constructor(el, { min, max, format, perPx, log = false, reset, onInput }) {
    Object.assign(this, { el, min, max, format, perPx, log, reset, onInput, enabled: true, value: min });
    el.classList.add('scrub');
    el.title = 'Drag up/down or scroll. Double-click to reset.';
    const nudge = (amount) => {
      if (!this.enabled) return;
      this.userSet(this.log ? this.value * Math.pow(2, amount * this.perPx) : this.value + amount * this.perPx);
    };
    draggable(el, { start: () => this.enabled, move: (dx, dy, e) => nudge(-dy * (e.shiftKey ? 0.2 : 1)) });
    el.addEventListener('wheel', (e) => { e.preventDefault(); nudge(-e.deltaY / 4); }, { passive: false });
    el.addEventListener('dblclick', () => this.enabled && this.reset != null && this.userSet(this.reset));
  }
  setValue(v) { this.value = clamp(v, this.min, this.max); this.el.textContent = this.format(this.value); }
  userSet(v) { const before = this.value; this.setValue(v); if (this.value !== before) this.onInput(this.value); }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); }
}

/* ---------------- EchoScreen (Spatial Audio) ---------------- */
// What the effect does to one click: the dry click at t=0 and the room's echo dying away
// (wet tail, RT60 from our measurements), over 0..8 s.

class EchoScreen {
  constructor(el) {
    Object.assign(this, { el, W: 132, H: 76, x0: 8, x1: 126, top: 8, base: 63, span: 8 });
    const grid = [2, 4, 6, 8].map((s) => {
      const x = this.x(s);
      return `<line class="grid" x1="${x}" y1="${this.top}" x2="${x}" y2="${this.base}"/><text class="axis" x="${x}" y="${this.H - 4}" text-anchor="middle">${s}${s === 8 ? 's' : ''}</text>`;
    }).join('');
    el.innerHTML = `<svg viewBox="0 0 ${this.W} ${this.H}" preserveAspectRatio="none"><line class="grid" x1="${this.x0}" y1="${this.base}" x2="${this.x1}" y2="${this.base}"/>${grid}<path class="tail"/><path class="tail dry"/></svg>`;
    this.tail = el.querySelector('.tail');
    this.dry = el.querySelector('.tail.dry');
  }
  x(s) { return this.x0 + (s / this.span) * (this.x1 - this.x0); }
  draw(decay, mix) {
    const wet = mix / 100, hgt = this.base - this.top, pts = [];
    for (let i = 0; i <= 80; i++) {
      const t = (i / 80) * this.span;
      const amp = Math.pow(10, (-3 * t) / Math.max(decay, 0.05));
      pts.push(`${this.x(t).toFixed(1)},${(this.base - amp * wet * hgt * 0.92).toFixed(1)}`);
    }
    this.tail.setAttribute('d', `M${this.x0},${this.base} L${pts.join(' L')} L${this.x1},${this.base} Z`);
    const top = this.base - (1 - wet) * hgt;
    this.dry.setAttribute('d', `M${this.x0 - 1.5},${this.base} L${this.x0 - 1.5},${top} L${this.x0 + 1.5},${top} L${this.x0 + 1.5},${this.base} Z`);
  }
}

/* ---------------- Meter (IN/OUT peak LEDs) ---------------- */

class Meter {
  constructor(el, leds = 14) {
    this.leds = leds;
    this.shown = { in: -120, out: -120 };
    this.el = el;
    el.innerHTML = ['in', 'out'].map((k) =>
      `<div class="row"><span class="tag">${k.toUpperCase()}</span><div class="leds" data-k="${k}">${'<div class="led"></div>'.repeat(leds)}</div></div>`).join('')
      + '<div class="error-text">ERROR</div>';
    this.rows = { in: el.querySelector('[data-k=in]').children, out: el.querySelector('[data-k=out]').children };
  }
  /* A problem (text) replaces the LEDs with a red ERROR; hovering shows the reason. null = normal. */
  setError(text) {
    this.el.classList.toggle('error', !!text);
    this.el.title = text || '';
  }
  update(levels) {
    for (const k of ['in', 'out']) {
      this.shown[k] = Math.max(levels[k] ?? -120, this.shown[k] - 2); // fast attack, ~20 dB/s release
      const lit = Math.ceil(map(clamp(this.shown[k], -48, 0), -48, 0, 0, this.leds));
      [...this.rows[k]].forEach((led, i) => {
        led.classList.toggle('lit', i < lit);
        led.classList.toggle('hot', i >= this.leds - 3);
        led.classList.toggle('clip', i === this.leds - 1);
      });
    }
  }
}

/* ---------------- EQ maths (same RBJ biquads as src/eq_model.py, checked against Apple's EQ) ---------------- */

const EQ = {
  SR: 48000,
  qToOct(q) { q = clamp(q, 0.1, 30); return (2 / Math.LN2) * Math.asinh(1 / (2 * q)); },
  coeffs(b) {
    const A = Math.pow(10, (b.gain || 0) / 40), w0 = 2 * Math.PI * Math.min(b.freq, this.SR * 0.49) / this.SR;
    const cw = Math.cos(w0), sw = Math.sin(w0);
    const aBw = sw * Math.sinh(Math.LN2 / 2 * this.qToOct(b.q ?? 1) * w0 / sw), aQ = sw / (2 * Math.SQRT1_2);
    switch (b.type) {
      case 'peak': return [[1 + aBw * A, -2 * cw, 1 - aBw * A], [1 + aBw / A, -2 * cw, 1 - aBw / A]];
      case 'low-shelf': case 'high-shelf': {
        const s = b.type === 'low-shelf' ? 1 : -1, sq = 2 * Math.sqrt(A) * aQ;
        return [[A * ((A + 1) - s * (A - 1) * cw + sq), s * 2 * A * ((A - 1) - s * (A + 1) * cw), A * ((A + 1) - s * (A - 1) * cw - sq)],
          [(A + 1) + s * (A - 1) * cw + sq, -s * 2 * ((A - 1) + s * (A + 1) * cw), (A + 1) + s * (A - 1) * cw - sq]];
      }
      case 'low-pass': return [[(1 - cw) / 2, 1 - cw, (1 - cw) / 2], [1 + aQ, -2 * cw, 1 - aQ]];
      case 'high-pass': return [[(1 + cw) / 2, -(1 + cw), (1 + cw) / 2], [1 + aQ, -2 * cw, 1 - aQ]];
      case 'band-pass': return [[aBw, 0, -aBw], [1 + aBw, -2 * cw, 1 - aBw]];
      case 'notch': return [[1, -2 * cw, 1], [1 + aBw, -2 * cw, 1 - aBw]];
    }
    return null;
  },
  bandDb(b, f) {
    const c = this.coeffs(b);
    if (!c) return 0;
    const w = 2 * Math.PI * f / this.SR, cr = Math.cos(w), ci = -Math.sin(w), c2r = Math.cos(2 * w), c2i = -Math.sin(2 * w);
    const mag = (k) => Math.hypot(k[0] + k[1] * cr + k[2] * c2r, k[1] * ci + k[2] * c2i);
    return 20 * Math.log10(mag(c[0]) / mag(c[1]) + 1e-12);
  },
  responseDb(bands, f, globalDb = 0) {
    return bands.reduce((sum, b) => sum + (b.on === false ? 0 : this.bandDb(b, f)), globalDb);
  },
};
const THIRDS = Array.from({ length: 30 }, (_, i) => 1000 * Math.pow(2, (i - 16) / 3)); // = src/spectrum.py

/* ---------------- EqGraph: Expert EQ curve with draggable points + live spectrum ---------------- */

class EqGraph {
  constructor(el, { onChange, onSelect }) {
    Object.assign(this, { el, onChange, onSelect, W: 372, H: 156, padL: 24, padR: 6, padT: 8, padB: 16, range: 18, bands: [], global: 0, selected: 0, enabled: true });
    const freqs = [50, 100, 200, 500, 1000, 2000, 5000, 10000];
    const fLabel = (f) => (f >= 1000 ? `${f / 1000}k` : `${f}`);
    const grid = freqs.map((f) => `<line class="grid" x1="${this.x(f)}" y1="${this.padT}" x2="${this.x(f)}" y2="${this.H - this.padB}"/><text class="axis" x="${this.x(f)}" y="${this.H - 4}" text-anchor="middle">${fLabel(f)}</text>`).join('')
      + [-12, -6, 0, 6, 12].map((d) => `<line class="grid${d === 0 ? ' zero' : ''}" x1="${this.padL}" y1="${this.y(d)}" x2="${this.W - this.padR}" y2="${this.y(d)}"/><text class="axis" x="${this.padL - 4}" y="${this.y(d) + 3}" text-anchor="end">${d > 0 ? '+' : ''}${d}</text>`).join('');
    el.innerHTML = `<svg viewBox="0 0 ${this.W} ${this.H}" preserveAspectRatio="none"><path class="spectrum"/>${grid}<path class="area"/><path class="curve"/><g class="dots"></g></svg>`;
    this.svg = el.querySelector('svg');
    this.spectrum = el.querySelector('.spectrum');
    this.curve = el.querySelector('.curve');
    this.dots = el.querySelector('.dots');
    this.dragging = null;
    this.svg.addEventListener('pointerdown', (e) => {
      if (!this.enabled || e.button !== 0) return;
      const dot = e.target.closest('.dot');
      if (!dot) return;
      e.preventDefault();
      const i = Number(dot.dataset.i);
      this.select(i);
      this.dragging = i;
      this.svg.setPointerCapture(e.pointerId);
    });
    this.svg.addEventListener('pointermove', (e) => {
      if (this.dragging == null) return;
      const p = this.point(e), b = this.bands[this.dragging];
      b.freq = clamp(Math.round(this.f(p.x)), 20, 20000);
      if (this.hasGain(b)) b.gain = Math.round(clamp(this.d(p.y), -this.range, this.range) * 10) / 10;
      this.draw();
      this.onChange(this.bands, this.dragging);
    });
    const stop = () => { this.dragging = null; };
    this.svg.addEventListener('pointerup', stop);
    this.svg.addEventListener('pointercancel', stop);
    this.svg.addEventListener('wheel', (e) => {
      const dot = e.target.closest('.dot');
      if (!this.enabled || !dot) return;
      e.preventDefault();
      const b = this.bands[Number(dot.dataset.i)];
      b.q = Math.round(clamp(b.q * Math.pow(2, -e.deltaY / 200), 0.1, 18) * 100) / 100;
      this.draw();
      this.onChange(this.bands, Number(dot.dataset.i));
    }, { passive: false });
  }
  hasGain(b) { return ['peak', 'low-shelf', 'high-shelf'].includes(b.type); }
  x(f) { return this.padL + (Math.log10(f / 20) / 3) * (this.W - this.padL - this.padR); }
  f(x) { return 20 * Math.pow(10, 3 * (x - this.padL) / (this.W - this.padL - this.padR)); }
  y(d) { return this.padT + (1 - (d + this.range) / (2 * this.range)) * (this.H - this.padT - this.padB); }
  d(y) { return (1 - (y - this.padT) / (this.H - this.padT - this.padB)) * 2 * this.range - this.range; }
  point(e) {
    const r = this.svg.getBoundingClientRect();
    return { x: (e.clientX - r.left) * this.W / r.width, y: (e.clientY - r.top) * this.H / r.height };
  }
  set(bands, global, selected) {
    this.bands = bands.map((b) => ({ ...b }));
    this.global = global;
    this.selected = clamp(selected ?? this.selected, 0, Math.max(0, this.bands.length - 1));
    this.draw();
  }
  select(i) { this.selected = i; this.draw(); this.onSelect(i); }
  /* Live loudness per 1/3 octave (dBFS), drawn behind the curve: -72 dB at the bottom, 0 dB at the top. */
  setSpectrum(levels) {
    if (!levels) { this.spectrum.setAttribute('d', ''); return; }
    const bottom = this.H - this.padB, top = this.padT;
    const pts = levels.map((db, i) => `${this.x(clamp(THIRDS[i], 20, 20000)).toFixed(1)},${map(clamp(db, -72, 0), -72, 0, bottom, top).toFixed(1)}`);
    this.spectrum.setAttribute('d', `M${this.padL},${bottom} L${pts.join(' L')} L${this.W - this.padR},${bottom} Z`);
  }
  draw() {
    const pts = [];
    for (let i = 0; i <= 160; i++) {
      const x = this.padL + (i / 160) * (this.W - this.padL - this.padR);
      const d = clamp(EQ.responseDb(this.bands, this.f(x), this.global), -this.range - 6, this.range + 6);
      pts.push(`${x.toFixed(1)},${this.y(d).toFixed(1)}`);
    }
    this.curve.setAttribute('d', `M${pts.join(' L')}`);
    this.dots.innerHTML = this.bands.map((b, i) => {
      const cx = this.x(b.freq), cy = this.y(this.hasGain(b) ? b.gain : 0);
      return `<g class="dot${i === this.selected ? ' selected' : ''}${b.on === false ? ' off' : ''}" data-i="${i}">
        <circle cx="${cx}" cy="${cy}" r="10" class="hit"/><circle cx="${cx}" cy="${cy}" r="6.5"/>
        <text x="${cx}" y="${cy + 3}" text-anchor="middle">${i + 1}</text></g>`;
    }).join('');
  }
  setEnabled(on) { this.enabled = on; this.el.classList.toggle('disabled', !on); }
}

/* ---------------- Visualizer: 24 bars dancing to what you hear, with a dB scale (new) ---------------- */
// Levels come from Python (spectrum.visual_levels: 24 log-spaced bands, 32 Hz .. 16 kHz, dBFS) ~25x/s;
// the canvas animates at the screen's frame rate: fast rise, falling "gravity", peak caps that hang
// for a moment and drop. Heights are true dBFS per band (-80 at the bottom, -10 at the top), so the
// -20/-40/-60 grid lines and the frequency labels underneath are exact.

const VIZ_BOTTOM_DB = -80, VIZ_TOP_DB = -10;

class Visualizer {
  constructor(canvas, bars = 24) {
    Object.assign(this, { canvas, bars, ctx: canvas.getContext('2d'), lastFrame: 0, idle: false });
    this.target = new Float32Array(bars);
    this.shown = new Float32Array(bars);
    this.peak = new Float32Array(bars);
    this.hold = new Float32Array(bars);
    this.refreshColors();
    this.resize();
    window.addEventListener('resize', () => this.resize());
    const loop = (t) => { this.frame(t); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }
  refreshColors() {
    const css = getComputedStyle(document.documentElement), v = (n) => css.getPropertyValue(n).trim();
    this.colors = { bar: v('--accent'), peak: v('--text'), base: v('--track'), grid: v('--line'), label: v('--faint') };
    this.draw();
  }
  resize() {
    const r = this.canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    if (!r.width) return;
    this.canvas.width = Math.round(r.width * dpr);
    this.canvas.height = Math.round(r.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    Object.assign(this, { w: r.width, h: r.height });
    this.draw();
  }
  /* dBFS per bar (or null when there is no sound to show) */
  setLevels(levels) {
    for (let i = 0; i < this.bars; i++) {
      this.target[i] = levels ? clamp((levels[i] - VIZ_BOTTOM_DB) / (VIZ_TOP_DB - VIZ_BOTTOM_DB), 0, 1) : 0;
    }
    this.idle = false;
    if (performance.now() - this.lastFrame > 150) { // no animation frames (hidden window): jump there
      this.shown.set(this.target);
      this.peak.set(this.target);
      this.draw();
    }
  }
  frame(t) {
    const dt = Math.min(0.05, (t - (this.lastFrame || t)) / 1000);
    this.lastFrame = t;
    if (this.idle) return;
    let moving = false;
    for (let i = 0; i < this.bars; i++) {
      const s = this.shown[i], g = this.target[i];
      this.shown[i] = g > s ? s + (g - s) * 0.55 : Math.max(g, s - 1.5 * dt); // fast up, gravity down
      if (this.shown[i] >= this.peak[i]) { this.peak[i] = this.shown[i]; this.hold[i] = 0.45; }
      else if (this.hold[i] > 0) this.hold[i] -= dt;
      else this.peak[i] = Math.max(this.shown[i], this.peak[i] - 0.45 * dt);
      moving = moving || this.shown[i] > 0.001 || this.peak[i] > 0.001 || g > 0;
    }
    this.draw();
    if (!moving) this.idle = true; // everything rested at the bottom: stop redrawing until new sound
  }
  geometry() {
    const scaleW = 18, labelH = 12, top = 3;
    const plotW = this.w - scaleW, base = this.h - labelH, usable = base - top - 3;
    const gap = 2;
    return { scaleW, labelH, top, plotW, base, usable, gap, bw: (plotW - gap * (this.bars - 1)) / this.bars };
  }
  draw() {
    if (!this.w) return;
    const { ctx, w, h, bars } = this, g = this.geometry();
    const yOf = (db) => g.base - 3 - ((db - VIZ_BOTTOM_DB) / (VIZ_TOP_DB - VIZ_BOTTOM_DB)) * g.usable;
    ctx.clearRect(0, 0, w, h);
    ctx.font = '7.5px -apple-system, system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    // dB grid + labels (right)
    for (const db of [-20, -40, -60]) {
      const y = Math.round(yOf(db)) + 0.5;
      ctx.fillStyle = this.colors.grid;
      ctx.fillRect(0, y, g.plotW, 1);
      ctx.fillStyle = this.colors.label;
      ctx.textAlign = 'right';
      ctx.fillText(String(db), w, y);
    }
    // bars + peak caps
    for (let i = 0; i < bars; i++) {
      const x = i * (g.bw + g.gap);
      ctx.fillStyle = this.colors.base;
      ctx.fillRect(x, g.base - 2, g.bw, 2); // resting line
      const bh = this.shown[i] * g.usable;
      if (bh > 0.5) {
        ctx.fillStyle = this.colors.bar;
        ctx.beginPath();
        ctx.roundRect(x, g.base - 2 - bh, g.bw, bh, [2, 2, 0, 0]);
        ctx.fill();
      }
      if (this.peak[i] > 0.01) {
        ctx.fillStyle = this.colors.peak;
        ctx.fillRect(x, g.base - 2 - this.peak[i] * g.usable - 3, g.bw, 2);
      }
    }
    // frequency labels (bottom)
    ctx.fillStyle = this.colors.label;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'alphabetic';
    const drawn = []; // 100 / 1k / 10k first, then the others only where they fit
    for (const f of [100, 1000, 10000, 50, 500, 5000, 200, 2000]) {
      const i = Math.log2(f / 32) / (9 / bars) - 0.5, x = i * (g.bw + g.gap) + g.bw / 2;
      if (x < 8 || x > g.plotW - 6 || drawn.some((d) => Math.abs(d - x) < 22)) continue;
      ctx.fillText(f >= 1000 ? `${f / 1000}k` : String(f), x, h - 2);
      drawn.push(x);
    }
  }
}

/* ---------------- Prompt: ask for a name (save preset) ---------------- */

function prompt(title, value = '') {
  return new Promise((resolve) => {
    const wrap = h('div', 'modal');
    wrap.innerHTML = `<div class="dialog"><div class="title"></div><input class="input" maxlength="40">
      <div class="actions"><button class="button" data-a="cancel">Cancel</button><button class="button on" data-a="ok">Save</button></div></div>`;
    wrap.querySelector('.title').textContent = title;
    const input = wrap.querySelector('input');
    input.value = value;
    const done = (ok) => { wrap.remove(); resolve(ok ? input.value.trim() : null); };
    wrap.addEventListener('click', (e) => { const a = e.target.dataset.a; if (a) done(a === 'ok'); else if (e.target === wrap) done(false); });
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') done(true); if (e.key === 'Escape') done(false); e.stopPropagation(); });
    document.body.append(wrap);
    input.focus();
    input.select();
  });
}
