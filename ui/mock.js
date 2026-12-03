/*
 * Stand-in for the Python API (src/app.py: class Api), so the UI runs without Python:
 * open ui/index.html#mock in a browser, or let scripts/ui_snapshot.py render it.
 * Hash options, e.g. #mock&eq=expert&power=0&status=eqmac&spatial=0&menu=output&boost=1.4
 */
'use strict';

window.MockApi = function () {
  const opts = Object.fromEntries(location.hash.slice(1).split('&').map((kv) => kv.split('=')));
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const spatialPresets = [
    ['small-room', 'Small Room', 0.33], ['large-room', 'Large Room', 1.91], ['medium-hall', 'Medium Hall', 2.79],
    ['large-hall', 'Large Hall', 2.54], ['plate', 'Plate', 0.32], ['medium-chamber', 'Medium Chamber', 2.01],
    ['large-chamber', 'Large Chamber', 2.16], ['cathedral', 'Cathedral', 7.52], ['large-room-v2', 'Large Room v2', 0.78],
    ['medium-hall-v2', 'Medium Hall v2', 1.14], ['medium-hall-v3', 'Medium Hall v3', 1.55], ['large-hall-v2', 'Large Hall v2', 2.63],
  ].map(([id, label, decay]) => ({ id, label, decay }));
  const builtins = {
    advanced: {
      flat: ['Flat', { global: 0, bands: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] }],
      'bass-booster': ['Bass Booster', { global: 0, bands: [11, 8.5, 7, 5, 2.5, 0, 0, 0, 0, 0] }],
      rock: ['Rock', { global: 0, bands: [8, 6.5, 3, -2, -5, -2, 3, 6, 8, 9] }],
    },
    expert: {
      flat: ['Flat', { global: 0, bands: [
        { type: 'low-shelf', freq: 80, gain: 0, q: 0.7, on: true }, { type: 'peak', freq: 250, gain: 0, q: 1, on: true },
        { type: 'peak', freq: 1000, gain: 0, q: 1, on: true }, { type: 'peak', freq: 4000, gain: 0, q: 1, on: true },
        { type: 'high-shelf', freq: 10000, gain: 0, q: 0.7, on: true }] }],
      clarity: ['Clarity', { global: -1, bands: [
        { type: 'high-pass', freq: 35, gain: 0, q: 0.7, on: true }, { type: 'peak', freq: 250, gain: -2, q: 1.2, on: true },
        { type: 'peak', freq: 3000, gain: 2, q: 1, on: true }, { type: 'high-shelf', freq: 10000, gain: 3, q: 0.7, on: true }] }],
    },
  };
  const user = { advanced: [{ id: 'user-1', name: 'My headphones', values: { global: -2, bands: [4, 3, 1, 0, -1, 0, 1, 2, 3, 2] } }], expert: [] };
  const presetList = (k) => [...Object.entries(builtins[k]).map(([id, [name]]) => ({ id, name, builtin: true })), ...user[k].map((p) => ({ id: p.id, name: p.name, builtin: false }))];
  const presetValues = (k, id) => (builtins[k][id] ? builtins[k][id][1] : (user[k].find((p) => p.id === id) || {}).values);

  const expertDemo = [
    { type: 'high-pass', freq: 30, gain: 0, q: 0.7, on: true }, { type: 'low-shelf', freq: 110, gain: 4.5, q: 0.7, on: true },
    { type: 'peak', freq: 420, gain: -3, q: 1.4, on: true }, { type: 'peak', freq: 2800, gain: 2.5, q: 1.1, on: true },
    { type: 'high-shelf', freq: 9500, gain: 3.5, q: 0.7, on: true }];
  const state = {
    app: 'XEQ', version: '0.1', audio: true, theme: { accent: opts.theme || 'green' },
    power: opts.power !== '0',
    status: opts.status || (opts.power === '0' ? 'off' : 'running'),
    error: '', rate: 44100,
    device: { name: 'Aika', uid: 'aika', icon: 'bluetooth' },
    outputs: [{ name: 'Aika', uid: 'aika', icon: 'bluetooth' }, { name: 'MacBook Air Speakers', uid: 'builtin', icon: 'speaker' }, { name: 'LG HDR 4K', uid: 'hdmi', icon: 'hdmi' }],
    volume: { gain: Number(opts.boost ?? 0.875), boost: true, balance: Number(opts.balance ?? 0), open: true, hardware: true, width: Number(opts.width ?? 1), },
    eq: {
      enabled: opts.eqon !== '0', type: opts.eq || 'advanced', open: opts.eqopen !== '0',
      advanced: { preset: 'rock', ...copy(builtins.advanced.rock[1]) },
      expert: { preset: 'manual', global: -1.5, bands: expertDemo },
    },
    eq_presets: { advanced: presetList('advanced'), expert: presetList('expert') },
    frequencies: [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000],
    spatial: { enabled: opts.spatial !== '0', preset: 'cathedral', mix: 40, open: opts.spopen !== '0' },
    mixer: { open: opts.mixopen !== '0', version: 1, apps: opts.noapps ? [] : [
      { id: 'com.spotify.client', name: 'Spotify', volume: 0.8, muted: false, playing: true, icon: '' },
      { id: 'com.google.Chrome', name: 'Google Chrome', volume: 1, muted: false, playing: true, icon: '' },
      { id: 'com.hnc.Discord', name: 'Discord', volume: 0.45, muted: true, playing: false, icon: '' }] },
    presets: spatialPresets,
    shortcuts: { enabled: opts.keys !== '0' },
    device_eq: { enabled: opts.deviceeq === '1' },
    outside: 0,
  };
  const settings = {
    login: { available: opts.login !== 'na', enabled: opts.login === '1', approval: opts.login === 'approval' },
    keys: [['⌃⌥⌘X', 'Show / hide XEQ'], ['⌃⌥⌘P', 'Turn XEQ on / off'], ['⌃⌥⌘E', 'Equalizer on / off'],
      ['⌃⌥⌘]', 'Next EQ preset'], ['⌃⌥⌘[', 'Previous EQ preset'], ['⌃⌥⌘S', 'Spatial Audio on / off']]
      .map(([keys, text], i) => ({ keys, text, ok: !(opts.taken && Number(opts.taken) === i) })),
  };
  const settingsView = () => copy({ login: settings.login, shortcuts: { ...state.shortcuts, keys: settings.keys }, device_eq: state.device_eq });
  const eqView = () => ({ eq: copy(state.eq), eq_presets: { advanced: presetList('advanced'), expert: presetList('expert') } });
  const t0 = performance.now();

  if (opts.menu) window.addEventListener('xeq-ready', () => document.querySelector(`#${opts.menu} .dropdown-button .value`).click());
  if (opts.colors === '1') window.addEventListener('xeq-ready', () => document.getElementById('btn-color').click());
  if (opts.escape === '1') window.addEventListener('xeq-ready', () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })));
  if (opts.dialog === '1') window.addEventListener('xeq-ready', () => document.getElementById('preset-save').click());

  return {
    async get_state() { return copy(state); },
    async get_levels() {
      const on = state.power && state.status === 'running', t = (performance.now() - t0) / 1000;
      const music = on ? -14 + 4 * Math.sin(t * 2.1) + 2 * Math.sin(t * 7.3) : -120;
      const shape = (f) => -14 - 4.5 * Math.log2(Math.max(f, 30) / 60) + 3 * Math.sin(t * 3 + f / 700);
      const bands = on ? state.frequencies.map(shape) : null;
      const thirds = on ? Array.from({ length: 30 }, (_, i) => shape(1000 * Math.pow(2, (i - 16) / 3))) : null;
      const visual = on ? Array.from({ length: 24 }, (_, i) => {
        const f = 32 * Math.pow(2, (9 / 24) * (i + 0.5));
        return shape(f) - 16 + 9 * Math.sin(i * 0.9 + t * 4) * Math.sin(i * 0.31 + t * 1.7);
      }) : null;
      return { in: music, out: on ? music - 1.5 : -120, bands, thirds, visual, volume: state.volume.gain, mixer_version: state.mixer.version, status: state.status, error: state.error, device: state.device, rate: state.rate };
    },
    async set_power(on) { state.power = on; state.status = on ? 'running' : 'off'; return copy(state); },
    async set_open(section, open) { state[section].open = open; },
    async set_volume(ch) { Object.assign(state.volume, ch); if (!state.volume.boost) state.volume.gain = Math.min(1, state.volume.gain); return copy(state.volume); },
    async set_eq(ch) { Object.assign(state.eq, ch); return eqView(); },
    async set_eq_values(kind, values) { Object.assign(state.eq[kind], copy(values), { preset: 'manual' }); return eqView(); },
    async select_eq_preset(kind, id) { state.eq[kind] = { preset: id, ...copy(presetValues(kind, id)) }; return eqView(); },
    async save_eq_preset(kind, name) {
      const { preset, ...values } = state.eq[kind];
      const p = { id: `user-${Date.now()}`, name, values: copy(values) };
      user[kind].push(p); state.eq[kind].preset = p.id; return eqView();
    },
    async delete_eq_preset(kind, id) { user[kind] = user[kind].filter((p) => p.id !== id); state.eq[kind].preset = 'manual'; return eqView(); },
    async set_spatial(ch) { Object.assign(state.spatial, ch); return copy(state.spatial); },
    async set_theme(accent) { state.theme = { accent }; return copy(state.theme); },
    async get_mixer() { return copy(state.mixer); },
    async set_app_volume(id, ch) { const a = state.mixer.apps.find((x) => x.id === id); Object.assign(a, ch); state.mixer.version += 1; return copy(state.mixer); },
    async set_output(uid) { state.device = state.outputs.find((o) => o.uid === uid); return copy(state); },
    async get_settings() { return settingsView(); },
    async set_login(on) { if (settings.login.available) settings.login.enabled = on; return settingsView(); },
    async set_shortcuts(on) { state.shortcuts.enabled = on; return settingsView(); },
    async set_device_eq(on) { state.device_eq.enabled = on; return settingsView(); },
    async fit_height(hgt) { window.__fitHeight = hgt; },
    async minimize() {},
    async quit() { window.__hidden = (window.__hidden || 0) + 1; },
  };
};
