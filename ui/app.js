/*
 * XEQ UI: sections and wiring to Python (window.pywebview.api = src/app.py: class Api).
 * Components live in components.js. Open ui/index.html#mock in a browser to run on mock.js.
 */
'use strict';

const FILTER_TYPES = [
  ['peak', 'Peak'], ['low-shelf', 'Low Shelf'], ['high-shelf', 'High Shelf'], ['low-pass', 'Low Pass'],
  ['high-pass', 'High Pass'], ['band-pass', 'Band Pass'], ['notch', 'Notch'],
];
const STATUS_TEXT = {
  off: 'Off · apps play normally',
  disabled: 'Audio disabled (--no-audio)',
  starting: 'Starting…',
  waiting: 'On · waiting for sound',
  eqmac: 'eqMac is using the output. Quit eqMac.',
  denied: 'XEQ may not record system audio. Click to open System Settings, then allow XEQ under Screen & System Audio Recording.',
};
const fmtDb = (v) => `${v > 0 ? '+' : ''}${(Math.round(v * 10) / 10).toFixed(Math.abs(v) < 10 ? 1 : 0)} dB`;
const fmtHz = (f) => (f >= 1000 ? `${(f / 1000).toFixed(f >= 10000 ? 1 : 2)}k` : `${Math.round(f)}`);
const fmtFreqLabel = (f) => (f >= 1000 ? `${f / 1000}k` : `${f}`);
// EQ fader value: "+8", "-12.5", "0" (whole numbers without ".0" so it stays short)
const fmtBand = (v) => {
  const r = Math.round(v * 10) / 10, txt = Number.isInteger(r) ? String(r) : r.toFixed(1);
  return r > 0 ? `+${txt}` : txt;
};

function getApi() {
  return new Promise((resolve) => {
    if (location.hash.includes('mock')) return resolve(window.MockApi());
    const ready = () => resolve(window.pywebview.api);
    if (window.pywebview && window.pywebview.api && window.pywebview.api.get_state) return ready();
    window.addEventListener('pywebviewready', ready, { once: true });
    setTimeout(() => { if (!window.pywebview) resolve(window.MockApi()); }, 1500); // plain browser
  });
}

/* Collapse buttons (chevron) for every section that can fold */
function collapseButton(id, onClick) {
  const b = $(id);
  b.append(icon('triangle', 8));
  b.addEventListener('click', onClick);
  return (open) => b.classList.toggle('closed', !open);
}

const App = {
  polls: 0,

  async init() {
    this.api = await getApi();
    this.xpSelected = 0;
    this.bandShown = new Array(10).fill(-100);

    for (const b of document.querySelectorAll('[data-icon]')) b.append(icon(b.dataset.icon, Number(b.dataset.size)));
    for (const b of document.querySelectorAll('.header button')) b.addEventListener('mousedown', (e) => e.stopPropagation());
    $('btn-quit').addEventListener('click', () => this.api.quit());
    $('btn-minimize').addEventListener('click', () => this.api.minimize());
    document.addEventListener('keydown', (e) => this.escape(e));
    this.power = new Toggle($('power'), (on) => this.setPower(on));
    this.buildThemeMenu();

    this.state = await this.api.get_state();
    this.buildVisualizer();
    this.buildVolume();
    this.buildExtras();
    this.buildResets();
    this.buildMixer();
    this.buildEq();
    this.buildSpatial();
    this.buildOutputs();
    this.render();
    this.fit();
    // The window always matches the content height, whatever changes it (a mixer row appears, a
    // section opens, a warning line shows...). Only taller than the screen does it scroll.
    new ResizeObserver(() => this.fit()).observe($('app'));
    document.addEventListener('visibilitychange', () => this.pollNow());
    this.poll();
    window.dispatchEvent(new Event('xeq-ready'));
  },

  /* ---------- theme colour ---------- */

  buildThemeMenu() {
    const menu = $('color-menu'), button = $('btn-color'), swatches = h('div', 'swatches');
    menu.prepend(swatches);
    this.themes = [['green', '#4dad82'], ['red', '#e5484d'], ['yellow', '#e3b341'], ['blue', '#4a90e2'], ['white', '#e6e7e9']];
    for (const [name, hex] of this.themes) {
      const b = h('button');
      b.title = name[0].toUpperCase() + name.slice(1);
      b.dataset.theme = name;
      b.innerHTML = `<span style="background:${hex}"></span>`;
      b.addEventListener('click', async () => {
        this.applyTheme(name);
        menu.hidden = true;
        this.state.theme = await this.api.set_theme(name);
      });
      swatches.append(b);
    }
    button.addEventListener('mousedown', (e) => e.stopPropagation()); // not a window drag
    button.addEventListener('click', (e) => {
      e.stopPropagation();
      menu.hidden = !menu.hidden;
      if (!menu.hidden) this.refreshSettings();
    });
    menu.addEventListener('mousedown', (e) => e.stopPropagation());
    document.addEventListener('pointerdown', (e) => { if (!menu.hidden && !menu.contains(e.target) && !button.contains(e.target)) menu.hidden = true; });
    this.buildSettings();
  },

  /* ---------- settings (under the colours): open at login, keyboard shortcuts, EQ per output ---------- */

  buildSettings() {
    this.setLogin = new Checkbox($('set-login'), { label: 'Open at login', onChange: async (on) => this.renderSettings(await this.api.set_login(on)) });
    this.setShortcuts = new Checkbox($('set-shortcuts'), { label: 'Keyboard shortcuts', onChange: async (on) => this.renderSettings(await this.api.set_shortcuts(on)) });
    this.setDeviceEq = new Checkbox($('set-device-eq'), {
      label: 'EQ per output device',
      onChange: async (on) => {
        this.renderSettings(await this.api.set_device_eq(on));
        this.state.device_eq = { enabled: on };
        this.renderEq(false);
      },
    });
    this.setShortcuts.el.title = 'Work in every app, also while this window is hidden';
    this.setDeviceEq.el.title = 'Speakers, headphones… each keep their own equalizer: switch the output and its EQ comes back';
  },

  async refreshSettings() {
    this.renderSettings(await this.api.get_settings());
  },

  renderSettings(s) {
    const login = s.login || {};
    this.setLogin.set(login.enabled);
    this.setLogin.setEnabled(!!login.available);
    this.setLogin.el.title = login.available ? 'Start XEQ when you log in to your Mac' : 'Works in the installed XEQ.app (not when run from source)';
    const hint = login.error || (login.approval ? 'Allow XEQ in System Settings › Login Items' : '');
    $('login-hint').textContent = hint;
    $('login-hint').hidden = !hint;
    $('login-hint').classList.toggle('error', !!login.error);

    this.setShortcuts.set(s.shortcuts.enabled);
    const list = $('shortcut-list');
    list.hidden = !s.shortcuts.enabled;
    list.replaceChildren(...s.shortcuts.keys.flatMap((k) => {
      const keys = h('span', 'keys' + (k.ok ? '' : ' taken')), text = h('span', 'what');
      keys.textContent = k.keys;
      text.textContent = k.ok ? k.text : `${k.text} (used by another app)`;
      return [keys, text];
    }));
    this.setDeviceEq.set(s.device_eq.enabled);
  },

  applyTheme(name) {
    document.documentElement.dataset.accent = name;
    if (this.viz) this.viz.refreshColors();
    for (const b of $('color-menu').querySelectorAll('.swatches button')) b.classList.toggle('selected', b.dataset.theme === name);
  },

  /* ---------- visualizer ---------- */

  buildVisualizer() {
    this.viz = new Visualizer($('viz'));

    this.info = { level: -120, peak: -120, peakAt: 0, freq: null, shownAt: 0 };
  },

  /* Numbers above the bars: LEVEL (output now), LOUDEST (frequency), PEAK (highest in the last 3 s) */
  renderScopeInfo(lv) {
    const on = this.state.power && lv.out > -119, now = performance.now(), info = this.info;
    info.level = on ? Math.max(lv.out, info.level - 1.2) : -120;           // fast up, ~30 dB/s down
    if (on && (lv.out >= info.peak || now - info.peakAt > 3000)) { info.peak = lv.out; info.peakAt = now; }
    if (!on) info.peak = -120;
    if (lv.visual) {
      let best = 0;
      lv.visual.forEach((db, i) => { if (db > lv.visual[best]) best = i; });
      info.freq = lv.visual[best] > -75 ? 32 * Math.pow(2, (9 / lv.visual.length) * (best + 0.5)) : null;
    } else info.freq = null;
    if (now - info.shownAt < 150) return; // readable: ~7 text updates per second
    info.shownAt = now;
    const dbText = (v) => (v > -119 ? `${v.toFixed(1)} dB` : '–');
    $('info-peak').textContent = dbText(info.peak);
    $('info-level').textContent = dbText(info.level);
    $('info-freq').textContent = info.freq ? `${fmtHz(info.freq)} Hz` : '–';
  },

  /* ---------- volume + balance ---------- */

  buildVolume() {
    // one throttle per control: a shared one let the last value of one knob be overwritten by the other
    const sendGain = throttle((changes) => this.api.set_volume(changes), 40);
    const sendBalance = throttle((changes) => this.api.set_volume(changes), 40);
    this.volKnob = new Knob($('vol-knob'), {
      size: 58, min: 0, max: 2, middle: 1, stick: true, step: 0.01, noReset: true, label: 'Volume',
      onInput: (v) => { this.state.volume.gain = v; this.renderVolume(); sendGain({ gain: v }); },
    });
    this.balKnob = new Knob($('bal-knob'), {
      size: 58, min: -1, max: 1, middle: 0, origin: 'middle', stick: true, step: 0.01, label: 'Balance',
      onInput: (v) => { this.state.volume.balance = v; this.renderVolume(); sendBalance({ balance: v }); },
    });
  },

  buildExtras() { // Stereo Width card
    const send = throttle((changes) => this.api.set_volume(changes), 40);
    this.widthSlider = new FlatSlider($('width-slider'), {
      min: 0, max: 200, // 0 = mono, 100 = as recorded, 200 = extra wide; double-click = 100
      onInput: (v) => { this.state.volume.width = v / 100; this.renderExtras(); send({ width: v / 100 }); },
    });
  },

  /* Click a value box to reset it: volume 100%, balance centre, width 100% (mixer rows: see mixerRow) */
  buildResets() {
    const reset = (id, title, fn) => {
      const el = $(id);
      el.classList.add('resettable');
      el.title = title;
      el.addEventListener('click', () => { if (this.state.power) fn(); });
    };
    reset('vol-chip', 'Click: 100%', () => this.volKnob.animateTo(1));
    reset('bal-chip', 'Click: center', () => this.balKnob.animateTo(0));
    reset('width-chip', 'Click: 100%', () => this.widthSlider.animateTo(100));
  },

  renderExtras() {
    const v = this.state.volume, on = this.state.power, w = Math.round((v.width ?? 1) * 100);
    this.widthSlider.setValue(w);
    this.widthSlider.setEnabled(on);
    $('width-chip').textContent = w === 0 ? 'Mono' : `${w}%`;
  },

  renderVolume() {
    const v = this.state.volume, on = this.state.power;
    // 0..2: past the middle (100%) is boost, always available (a limiter stops distortion)
    if (!this.volKnob.dragging) this.volKnob.setValue(v.gain);
    if (!this.balKnob.dragging && !this.balKnob.anim) this.balKnob.setValue(v.balance);
    [this.volKnob, this.balKnob].forEach((c) => c.setEnabled(on));
    $('vol-chip').textContent = `${Math.round(v.gain * 100)}%`;
    if (this.widthSlider) this.renderExtras();
    const side = Math.round(Math.abs(v.balance) * 100); // how far toward one side
    $('bal-chip').textContent = side === 0 ? 'Center' : `${side}% ${v.balance < 0 ? 'L' : 'R'}`;
  },

  /* ---------- volume mixer ---------- */

  buildMixer() {
    this.mixerCollapse = collapseButton('mixer-collapse', () => this.setOpen('mixer', !this.state.mixer.open));
    $('mixer-list').addEventListener('pointerdown', () => { this.mixerBusy = true; });
    window.addEventListener('pointerup', () => {
      if (!this.mixerBusy) return;
      this.mixerBusy = false;
      if (this.mixerStale) this.renderMixer(true);
    });
  },

  renderMixer(rebuild = false) {
    const m = this.state.mixer, on = this.state.power;
    $('mixer-body').hidden = !m.open;
    this.mixerCollapse(m.open);
    $('mixer-empty').hidden = m.apps.length > 0;
    if (this.mixerBusy) { this.mixerStale = true; return; }
    this.mixerStale = false;
    const key = JSON.stringify(m.apps.map((a) => [a.id, a.playing, !!a.icon]));
    if (rebuild || key !== this.mixerKey) {
      this.mixerKey = key;
      this.mixerRows = new Map();
      $('mixer-list').replaceChildren(...m.apps.map((a) => this.mixerRow(a)));
      this.fit();
    }
    for (const a of m.apps) {
      const r = this.mixerRows.get(a.id);
      if (!r) continue;
      r.slider.setValue(a.volume * 100);
      r.chip.textContent = `${Math.round(a.volume * 100)}%`;
      r.mute.classList.toggle('on', a.muted);
      r.el.classList.toggle('muted', a.muted);
      r.slider.setEnabled(on);
      r.mute.classList.toggle('off-state', !on);
    }
  },

  mixerRow(a) {
    const el = h('div', 'mixer-row');
    const img = a.icon ? Object.assign(h('img', 'app-icon'), { src: a.icon, alt: '' }) : h('div', 'app-icon blank');
    const name = h('div', 'name' + (a.playing ? '' : ' idle'));
    name.textContent = a.name;
    name.title = a.playing ? `${a.name} (playing)` : `${a.name} (silent now)`;
    const sliderEl = h('div');
    const chip = h('div', 'chip resettable');
    chip.title = 'Click: 100%';
    const mute = h('button', 'icon-btn mute');
    mute.title = 'Mute this app';
    mute.append(icon('volume', 12));
    el.append(img, name, sliderEl, chip, mute);
    const send = throttle((changes) => this.api.set_app_volume(a.id, changes).then((v) => { this.state.mixer.version = v.version; }), 50);
    const slider = new FlatSlider(sliderEl, {
      min: 0, max: 100, fromMin: true,
      onInput: (v) => {
        const app = this.state.mixer.apps.find((x) => x.id === a.id);
        if (app) app.volume = v / 100;
        chip.textContent = `${Math.round(v)}%`;
        send({ volume: v / 100 });
      },
    });
    chip.addEventListener('click', () => { if (this.state.power) slider.animateTo(100); });
    mute.addEventListener('click', async () => {
      if (!this.state.power) return;
      const app = this.state.mixer.apps.find((x) => x.id === a.id);
      app.muted = !app.muted;
      this.renderMixer();
      const v = await this.api.set_app_volume(a.id, { muted: app.muted });
      this.state.mixer.version = v.version;
    });
    this.mixerRows.set(a.id, { el, slider, chip, mute });
    return el;
  },

  async refreshMixer() {
    this.state.mixer = await this.api.get_mixer();
    this.renderMixer();
  },

  /* ---------- equalizer (Advanced + Expert) ---------- */

  buildEq() {
    this.eqToggle = new Toggle($('eq-toggle'), (on) => this.setEq({ enabled: on }));
    for (const tab of document.querySelectorAll('#eq-tabs button')) tab.addEventListener('click', () => this.setEq({ type: tab.dataset.kind }));
    this.eqCollapse = collapseButton('eq-collapse', () => this.setOpen('eq', !this.state.eq.open));
    this.presetDropdown = new Dropdown($('eq-preset'), {
      placeholder: 'Select preset',
      onChange: async (id) => this.applyEq(await this.api.select_eq_preset(this.state.eq.type, id), true),
    });
    $('preset-save').addEventListener('click', async () => {
      if ($('preset-save').classList.contains('disabled')) return;
      const name = await prompt('Save preset as');
      if (name) this.applyEq(await this.api.save_eq_preset(this.state.eq.type, name), false);
    });
    $('preset-delete').addEventListener('click', async () => {
      if ($('preset-delete').classList.contains('disabled')) return;
      const kind = this.state.eq.type;
      this.applyEq(await this.api.delete_eq_preset(kind, this.state.eq[kind].preset), false);
    });
    this.sendEq = throttle(async (kind, values) => this.applyEq(await this.api.set_eq_values(kind, values), false), 40);

    // Advanced
    this.advGlobal = new FlatSlider($('adv-global'), {
      onInput: (v) => { this.state.eq.advanced.global = v; $('adv-global-chip').textContent = fmtDb(v); this.sendEq('advanced', { global: v }); },
    });
    this.faders = this.state.frequencies.map((f, i) => {
      const col = h('div', 'fader');
      col.innerHTML = `<div class="caption">${fmtFreqLabel(f)}</div><div class="vs"></div><div class="fader-value">0</div>`;
      $('adv-faders').append(col);
      const chip = col.querySelector('.fader-value');
      const s = new VSlider(col.querySelector('.vs'), {
        height: 128, onInput: (v) => {
          this.state.eq.advanced.bands[i] = v;
          chip.textContent = fmtBand(v);
          this.sendEq('advanced', { bands: this.state.eq.advanced.bands });
        },
      });
      return { s, chip };
    });

    // Expert
    const sendBands = () => this.sendEq('expert', { bands: this.state.eq.expert.bands });
    this.graph = new EqGraph($('xp-graph'), {
      onChange: (bands, i) => { this.state.eq.expert.bands = bands.map((b) => ({ ...b })); this.xpSelected = i; this.renderBandEditor(); sendBands(); },
      onSelect: (i) => { this.xpSelected = i; this.renderBandEditor(); },
    });
    const edit = (key, v) => {
      const b = this.state.eq.expert.bands[this.xpSelected];
      if (!b) return;
      b[key] = v;
      this.graph.set(this.state.eq.expert.bands, this.state.eq.expert.global, this.xpSelected);
      this.renderBandEditor();
      sendBands();
    };
    this.xpType = new Dropdown($('xp-type'), { items: FILTER_TYPES.map(([id, label]) => ({ id, label })), onChange: (t) => edit('type', t) });
    this.xpFreq = new Scrub($('xp-freq'), { min: 20, max: 20000, log: true, perPx: 1 / 60, reset: 1000, format: (f) => `${fmtHz(f)} Hz`, onInput: (v) => edit('freq', Math.round(v)) });
    this.xpGain = new Scrub($('xp-gain'), { min: -24, max: 24, perPx: 0.1, reset: 0, format: fmtDb, onInput: (v) => edit('gain', Math.round(v * 10) / 10) });
    this.xpQ = new Scrub($('xp-q'), { min: 0.1, max: 18, log: true, perPx: 1 / 80, reset: 1, format: (q) => q.toFixed(2), onInput: (v) => edit('q', Math.round(v * 100) / 100) });
    this.xpOn = new Checkbox($('xp-on'), { label: 'On', onChange: (on) => edit('on', on) });
    this.xpOn.el.title = 'Switch this band on/off';
    this.xpGlobal = new Scrub($('xp-global'), {
      min: -24, max: 24, perPx: 0.1, reset: 0, format: fmtDb,
      onInput: (v) => { this.state.eq.expert.global = v; this.graph.set(this.state.eq.expert.bands, v, this.xpSelected); this.sendEq('expert', { global: v }); },
    });
    $('xp-prev').addEventListener('click', () => this.selectBand(this.xpSelected - 1));
    $('xp-next').addEventListener('click', () => this.selectBand(this.xpSelected + 1));
    $('xp-add').addEventListener('click', () => {
      const bands = this.state.eq.expert.bands;
      if (bands.length >= 16 || !this.graph.enabled) return;
      const used = new Set(bands.map((b) => Math.round(Math.log2(b.freq))));
      const freq = [1000, 2000, 500, 4000, 250, 8000, 125, 63].find((f) => !used.has(Math.round(Math.log2(f)))) || 1000;
      bands.push({ type: 'peak', freq, gain: 0, q: 1, on: true });
      this.xpSelected = bands.length - 1;
      this.renderExpert();
      sendBands();
    });
    $('xp-remove').addEventListener('click', () => {
      const bands = this.state.eq.expert.bands;
      if (!bands.length || !this.graph.enabled) return;
      bands.splice(this.xpSelected, 1);
      this.xpSelected = Math.max(0, this.xpSelected - 1);
      this.renderExpert();
      sendBands();
    });
  },

  selectBand(i) {
    const n = this.state.eq.expert.bands.length;
    if (!n) return;
    this.xpSelected = (i + n) % n;
    this.graph.select(this.xpSelected);
    this.renderBandEditor();
  },

  applyEq(view, renderValues) {
    // Python's answer to an EQ change: presets list + selected preset ("Manual" after edits).
    // Values being dragged right now are kept, unless a preset was loaded.
    const kind = this.state.eq.type;
    this.state.eq_presets = view.eq_presets;
    for (const k of ['advanced', 'expert']) {
      if (renderValues || k !== kind) this.state.eq[k] = view.eq[k];
      else this.state.eq[k].preset = view.eq[k].preset;
    }
    this.state.eq.enabled = view.eq.enabled;
    this.state.eq.type = view.eq.type;
    this.renderEq(renderValues);
  },

  async setEq(changes) {
    Object.assign(this.state.eq, changes);
    this.renderEq(true);
    this.fit();
    this.applyEq(await this.api.set_eq(changes), false);
  },

  renderEq(values = true) {
    const eq = this.state.eq, kind = eq.type, active = this.state.power && eq.enabled;
    this.eqToggle.set(eq.enabled);
    this.eqToggle.enabled = this.state.power;
    for (const tab of document.querySelectorAll('#eq-tabs button')) tab.classList.toggle('active', tab.dataset.kind === kind);
    $('eq-body').hidden = !eq.open;
    this.eqCollapse(eq.open);
    $('eq-body').classList.toggle('disabled', !eq.enabled);
    for (const k of ['advanced', 'expert']) $(`eq-${k}`).hidden = k !== kind;

    const current = eq[kind].preset;
    const items = this.state.eq_presets[kind].map((p) => ({ id: p.id, label: p.name, hint: p.builtin ? '' : 'yours' }));
    if (current === 'manual') items.unshift({ id: 'manual', label: 'Manual', disabled: true });
    this.presetDropdown.setItems(items);
    this.presetDropdown.set(current);
    this.presetDropdown.setEnabled(active);
    const perDevice = this.state.device_eq && this.state.device_eq.enabled && this.state.device;
    $('eq-preset').title = perDevice ? `This EQ is kept for ${this.state.device.name}` : '';
    const userPreset = this.state.eq_presets[kind].some((p) => p.id === current && !p.builtin);
    $('preset-delete').classList.toggle('disabled', !(active && userPreset));
    $('preset-save').classList.toggle('disabled', !active);

    if (values) kind === 'advanced' ? this.renderAdvanced() : this.renderExpert();
    [this.advGlobal, ...this.faders.map((f) => f.s), this.graph,
      this.xpType, this.xpFreq, this.xpGain, this.xpQ, this.xpOn, this.xpGlobal].forEach((c) => c.setEnabled(active));
    ['xp-prev', 'xp-next', 'xp-add', 'xp-remove'].forEach((id) => $(id).classList.toggle('off-state', !active));
  },

  renderAdvanced() {
    const a = this.state.eq.advanced;
    this.advGlobal.setValue(a.global);
    $('adv-global-chip').textContent = fmtDb(a.global);
    a.bands.forEach((v, i) => {
      this.faders[i].s.setValue(v);
      this.faders[i].chip.textContent = fmtBand(v);
    });
  },

  renderExpert() {
    const x = this.state.eq.expert;
    this.xpSelected = clamp(this.xpSelected, 0, Math.max(0, x.bands.length - 1));
    this.graph.set(x.bands, x.global, this.xpSelected);
    this.xpGlobal.setValue(x.global);
    this.renderBandEditor();
  },

  renderBandEditor() {
    const x = this.state.eq.expert, b = x.bands[this.xpSelected];
    $('xp-band').textContent = b ? `${this.xpSelected + 1}/${x.bands.length}` : '–';
    $('xp-add').classList.toggle('disabled', x.bands.length >= 16);
    $('xp-remove').classList.toggle('disabled', !b);
    if (!b) return;
    this.xpType.set(b.type);
    this.xpFreq.setValue(b.freq);
    this.xpGain.setValue(b.gain);
    this.xpQ.setValue(b.q);
    this.xpOn.set(b.on !== false);
    this.xpGain.el.classList.toggle('na', !['peak', 'low-shelf', 'high-shelf'].includes(b.type));
    this.xpQ.el.classList.toggle('na', !['peak', 'band-pass', 'notch'].includes(b.type));
  },

  /* How loud each frequency is now (from Python, ~12x per second) */
  renderSpectrum(lv) {
    const bands = lv.bands || new Array(10).fill(-100);
    bands.forEach((db, i) => {
      this.bandShown[i] = Math.max(db, this.bandShown[i] - 3); // fast rise, smooth fall
      this.faders[i].s.setLevel(this.bandShown[i]);
    });
    if (!this.thirdShown || !lv.thirds) this.thirdShown = lv.thirds ? [...lv.thirds] : null;
    else this.thirdShown = lv.thirds.map((db, i) => Math.max(db, this.thirdShown[i] - 3));
    this.graph.setSpectrum(this.thirdShown);
  },

  /* ---------- spatial ---------- */

  buildSpatial() {
    this.spatialToggle = new Toggle($('spatial-toggle'), (on) => this.setSpatial({ enabled: on }));
    this.spatialCollapse = collapseButton('spatial-collapse', () => this.setSpatial({ open: !this.state.spatial.open }));
    const send = throttle((mix) => this.api.set_spatial({ mix }), 40);
    this.mixKnob = new Knob($('mix-knob'), {
      size: 76, min: 0, max: 100, label: 'Dry / Wet',
      onInput: (v) => { this.state.spatial.mix = v; this.renderMix(); send(Math.round(v * 10) / 10); },
    });
    this.echo = new EchoScreen($('decay'));
    this.decay = Object.fromEntries(this.state.presets.map((p) => [p.id, p.decay]));
    this.environment = new Dropdown($('environment'), {
      items: this.state.presets.map((p) => ({ id: p.id, label: p.label, hint: `${p.decay.toFixed(1)} s` })),
      onChange: (id) => this.setSpatial({ preset: id }),
    });
  },

  async setSpatial(changes) {
    Object.assign(this.state.spatial, changes);
    this.renderSpatial();
    if ('open' in changes) this.fit();
    Object.assign(this.state.spatial, await this.api.set_spatial(changes));
  },

  renderSpatial() {
    const sp = this.state.spatial, active = this.state.power && sp.enabled;
    this.spatialToggle.set(sp.enabled);
    this.spatialToggle.enabled = this.state.power;
    $('spatial-body').hidden = !sp.open;
    this.spatialCollapse(sp.open);
    $('spatial-body').classList.toggle('disabled', !sp.enabled);
    this.environment.set(sp.preset);
    this.environment.setEnabled(active);
    if (!this.mixKnob.dragging && !this.mixKnob.anim) this.mixKnob.setValue(sp.mix);
    this.mixKnob.setEnabled(active);
    this.renderMix();
  },

  renderMix() {
    const sp = this.state.spatial, decay = this.decay[sp.preset] ?? 0;
    $('mix-chip').textContent = `${Math.round(sp.mix)}%`;
    $('decay-chip').textContent = decay ? `${decay.toFixed(decay < 1 ? 2 : 1)} s` : '–';
    this.echo.draw(decay || 0.1, sp.enabled ? sp.mix : 0);
  },

  /* ---------- outputs + status ---------- */

  buildOutputs() {
    this.output = new Dropdown($('output'), {
      placeholder: 'No output',
      onChange: async (uid) => { this.state = { ...this.state, ...(await this.api.set_output(uid)) }; this.render(); },
    });
    this.meter = new Meter($('meter'));
    $('meter').addEventListener('click', () => { if (this.state.status === 'denied') this.api.open_privacy_settings(); });
  },

  renderOutputs() {
    const s = this.state, items = (s.outputs || []).map((d) => ({ id: d.uid, label: d.name, icon: d.icon }));
    if (s.device && s.device.uid && !items.some((i) => i.id === s.device.uid)) items.unshift({ id: s.device.uid, label: s.device.name, icon: s.device.icon });
    const key = JSON.stringify(items);
    if (key !== this.outputsKey) { this.output.setItems(items); this.outputsKey = key; }
    if (!this.output.isOpen) this.output.set(s.device ? s.device.uid : null);
    // A problem turns the IN/OUT meter into a red ERROR (hover = reason). Normal: the meter itself
    // shows that the app is working.
    let problem = null;
    if (s.status === 'eqmac') problem = STATUS_TEXT.eqmac;
    if (s.status === 'denied') problem = STATUS_TEXT.denied;
    if (s.status === 'error') problem = `Error: ${s.error}`;
    this.meter.setError(problem);
  },

  /* ---------- app ---------- */

  /* Esc: close what is open (a list, the colour menu), else hide the window like its x button.
     A focused list and the name dialog handle Esc themselves first (defaultPrevented / stopped). */
  escape(e) {
    if (e.key !== 'Escape' || e.defaultPrevented || document.querySelector('.modal')) return;
    const list = [this.presetDropdown, this.xpType, this.environment, this.output].find((d) => d && d.isOpen);
    if (list) list.close();
    else if (!$('color-menu').hidden) $('color-menu').hidden = true;
    else this.api.quit();
  },

  async setPower(on) {
    this.state.power = on;
    this.render();
    this.state = await this.api.set_power(on);
    this.render();
  },

  async setOpen(section, open) {
    this.state[section].open = open;
    this.render();
    this.fit();
    await this.api.set_open(section, open);
  },

  fit() {
    // setTimeout, not requestAnimationFrame: WebKit pauses rAF while the window is hidden/minimized.
    // Coalesced: many layout changes in a row resize the window once.
    clearTimeout(this.fitTimer);
    this.fitTimer = setTimeout(() => {
      const hgt = $('app').offsetHeight;
      if (hgt !== this.lastFit) { this.lastFit = hgt; this.api.fit_height(hgt); }
    }, 0);
  },

  render() {
    const s = this.state;
    this.applyTheme((s.theme && s.theme.accent) || 'green');
    $('title').textContent = s.app;
    $('version').textContent = s.version ? `ver. ${s.version}` : '';
    document.title = s.app;
    $('app').classList.toggle('off', !s.power);
    this.power.set(s.power);
    this.viz.resize();
    this.renderVolume();
    this.renderMixer();
    this.renderEq(true);
    this.renderSpatial();
    this.renderOutputs();
  },

  /* Hidden or covered, WebKit slows our timers to one every few seconds. When the window shows
     again (menu-bar click, a shortcut), poll right away so it never shows old values. */
  pollNow() {
    if (document.hidden || this.polling) return; // one in flight: it reschedules at full speed
    clearTimeout(this.pollTimer);
    this.poll();
  },

  async poll() {
    this.polling = true;
    try {
      const wantSpectrum = this.state.power && !document.hidden; // the Visualizer is always shown
      const lv = await this.api.get_levels(wantSpectrum);
      Object.assign(this.state, { status: lv.status, error: lv.error, device: lv.device, rate: lv.rate });
      if (lv.outside != null && lv.outside !== this.state.outside) {
        // changed outside this window: menu-bar icon, keyboard shortcut, EQ following a new output
        this.state = await this.api.get_state();
        this.render();
      }
      if (lv.volume != null && !this.volKnob.dragging && Math.abs(lv.volume - this.state.volume.gain) > 0.004) {
        this.state.volume.gain = lv.volume; // the volume keys moved it
        this.renderVolume();
      }
      if (lv.mixer_version != null && lv.mixer_version !== this.state.mixer.version && !this.mixerBusy) {
        this.state.mixer.version = lv.mixer_version;
        this.refreshMixer();
      }
      this.meter.update(lv);
      this.renderSpectrum(lv);
      this.viz.setLevels(this.state.power ? lv.visual : null);
      this.renderScopeInfo(lv);
      this.renderOutputs();
      if (++this.polls % 15 === 0) this.state.outputs = (await this.api.get_state()).outputs; // ~1.2 s
    } catch (e) {
      console.error(e);
    }
    // 25 updates/s while on (the Visualizer), 12/s while off; slow when the window is hidden
    this.polling = false;
    this.pollTimer = setTimeout(() => this.poll(), document.hidden ? 500 : (this.state.power ? 40 : 80));
  },
};

App.init();
