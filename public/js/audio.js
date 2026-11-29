// Synthesized sci-fi SFX. Zero external audio files.
// Lazy AudioContext on first gesture; never throws if audio is blocked.

const STORAGE_KEY = "ec2-audio-muted";

let ctx = null;
let muted = false;
try {
  muted = localStorage.getItem(STORAGE_KEY) === "1";
} catch {
  muted = false;
}

function getCtx() {
  if (muted) return null;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!ctx) ctx = new AC();
    if (ctx.state === "suspended") {
      const p = ctx.resume();
      if (p && typeof p.catch === "function") p.catch(() => {});
    }
    return ctx.state === "closed" ? null : ctx;
  } catch {
    return null;
  }
}

function envGain(ctx, start, peak, attack, release, when = 0) {
  const g = ctx.createGain();
  const t = ctx.currentTime + when;
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(Math.max(0.0002, peak), t + attack);
  g.gain.exponentialRampToValueAtTime(0.0001, t + attack + release);
  return { node: g, start: t };
}

function tone(ctx, { type = "square", freq = 440, freqEnd, dur = 0.08, gain = 0.07, when = 0 }) {
  const osc = ctx.createOscillator();
  osc.type = type;
  const t = ctx.currentTime + when;
  osc.frequency.setValueAtTime(freq, t);
  if (freqEnd != null) osc.frequency.exponentialRampToValueAtTime(Math.max(1, freqEnd), t + dur);
  const eg = envGain(ctx, t, gain, Math.min(0.01, dur / 4), dur, when);
  osc.connect(eg.node);
  eg.node.connect(ctx.destination);
  osc.start(t);
  osc.stop(t + dur + 0.02);
}

function noise(ctx, { dur = 0.2, gain = 0.08, when = 0, lpf = 1800 }) {
  const length = Math.max(1, Math.floor(ctx.sampleRate * dur));
  const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < length; i++) data[i] = Math.random() * 2 - 1;
  const src = ctx.createBufferSource();
  src.buffer = buffer;
  const filter = ctx.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.value = lpf;
  const t = ctx.currentTime + when;
  const eg = envGain(ctx, t, gain, 0.005, dur * 0.9, when);
  src.connect(filter);
  filter.connect(eg.node);
  eg.node.connect(ctx.destination);
  src.start(t);
  src.stop(t + dur + 0.02);
}

const PLAYERS = {
  click() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "square", freq: 1400, dur: 0.04, gain: 0.04 });
  },
  select() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "triangle", freq: 880, freqEnd: 1320, dur: 0.07, gain: 0.05 });
  },
  launch() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "sawtooth", freq: 180, freqEnd: 720, dur: 0.28, gain: 0.06 });
    tone(c, { type: "triangle", freq: 360, freqEnd: 1200, dur: 0.22, gain: 0.03, when: 0.04 });
  },
  warp() {
    const c = getCtx(); if (!c) return;
    noise(c, { dur: 0.45, gain: 0.05, lpf: 900 });
    tone(c, { type: "sine", freq: 90, freqEnd: 320, dur: 0.5, gain: 0.07 });
    tone(c, { type: "triangle", freq: 640, freqEnd: 160, dur: 0.4, gain: 0.03, when: 0.05 });
  },
  "laser-cyan"() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "square", freq: 1680, freqEnd: 920, dur: 0.09, gain: 0.045 });
    tone(c, { type: "sine", freq: 3360, freqEnd: 1800, dur: 0.06, gain: 0.02 });
  },
  "laser-crimson"() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "square", freq: 980, freqEnd: 420, dur: 0.11, gain: 0.05 });
    tone(c, { type: "sawtooth", freq: 490, freqEnd: 220, dur: 0.1, gain: 0.025 });
  },
  shield() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "triangle", freq: 2100, freqEnd: 900, dur: 0.14, gain: 0.05 });
    tone(c, { type: "sine", freq: 4200, freqEnd: 800, dur: 0.08, gain: 0.02 });
  },
  explosion() {
    const c = getCtx(); if (!c) return;
    noise(c, { dur: 0.32, gain: 0.12, lpf: 700 });
    tone(c, { type: "sine", freq: 110, freqEnd: 40, dur: 0.35, gain: 0.1 });
    tone(c, { type: "square", freq: 70, freqEnd: 30, dur: 0.25, gain: 0.04 });
  },
  victory() {
    const c = getCtx(); if (!c) return;
    const notes = [523, 659, 784, 1046];
    notes.forEach((f, i) => tone(c, { type: "triangle", freq: f, dur: 0.22, gain: 0.06, when: i * 0.12 }));
  },
  defeat() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "triangle", freq: 392, freqEnd: 196, dur: 0.45, gain: 0.06 });
    tone(c, { type: "sine", freq: 196, freqEnd: 98, dur: 0.5, gain: 0.05, when: 0.1 });
  },
  turn() {
    const c = getCtx(); if (!c) return;
    tone(c, { type: "triangle", freq: 440, dur: 0.16, gain: 0.05 });
    tone(c, { type: "triangle", freq: 660, dur: 0.22, gain: 0.05, when: 0.12 });
  },
};

export function isMuted() {
  return muted;
}

export function setMuted(value) {
  muted = !!value;
  try { localStorage.setItem(STORAGE_KEY, muted ? "1" : "0"); } catch { /* ignore */ }
  if (muted && ctx && ctx.state === "running") {
    try { ctx.suspend(); } catch { /* ignore */ }
  }
  if (!muted) getCtx();
  notify();
}

export function toggleMute() {
  setMuted(!muted);
  return muted;
}

export function play(name) {
  try {
    const fn = PLAYERS[name];
    if (fn) fn();
  } catch {
    /* audio must never break the UI */
  }
}

/** Prime/resume the context from a user gesture. */
export function unlock() {
  try { getCtx(); } catch { /* ignore */ }
}

const listeners = new Set();
function notify() {
  for (const fn of listeners) {
    try { fn(muted); } catch { /* ignore */ }
  }
}
export function onMuteChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

// Resume on first gesture so later autoplay-like cues (end turn, replay) work.
if (typeof window !== "undefined") {
  const prime = () => unlock();
  window.addEventListener("pointerdown", prime, { once: true, passive: true });
  window.addEventListener("keydown", prime, { once: true });
}
