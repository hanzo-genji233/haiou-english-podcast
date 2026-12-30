let ctx, bus, muted
export function mute(value) {
  muted = value
  if (bus) bus.gain.value = value ? 0 : 0.25
}
export function unlock() {
  try {
    if (!ctx) {
      ctx = new (window.AudioContext || window.webkitAudioContext)()
      bus = ctx.createGain()
      bus.connect(ctx.destination)
      mute(muted)
    }
    if (ctx.state !== 'running') ctx.resume().catch(() => {})
  } catch {
    /* Sound effects are optional. */
  }
  return ctx
}

function tone(
  hz,
  duration,
  type = 'sine',
  delay = 0,
  end = hz,
  volume = 0.45,
  fm = 0,
  attack = 0.006,
) {
  if (!bus || muted || ctx.state !== 'running') return
  const osc = ctx.createOscillator(),
    gain = ctx.createGain()
  const t = ctx.currentTime + delay
  osc.type = type
  osc.frequency.setValueAtTime(hz, t)
  osc.frequency.exponentialRampToValueAtTime(end, t + duration)
  if (fm) {
    const m = ctx.createOscillator(),
      v = ctx.createGain()
    m.frequency.value = 23
    v.gain.value = fm
    m.connect(v).connect(osc.frequency)
    m.start(t)
    m.stop(t + duration)
  }
  gain.gain.setValueAtTime(0, t)
  gain.gain.linearRampToValueAtTime(volume, t + attack)
  gain.gain.exponentialRampToValueAtTime(0.0001, t + duration)
  osc.connect(gain).connect(bus)
  osc.start(t)
  osc.stop(t + duration)
}
let theme = 'radio'
export function configure(state) {
  theme = state.sound
  mute(state.muted)
}
function accent(f, d, end = f, delay = 0) {
  if (theme === 'jazz') {
    for (const ratio of [1, 1.25, 1.875])
      tone(f * ratio * 0.65, d * 1.6, 'sine', delay, end * ratio * 0.65, 0.16)
  } else
    tone(
      f,
      d,
      theme === 'arcade' ? 'square' : 'triangle',
      delay,
      end,
      theme === 'arcade' ? 0.13 : 0.36,
    )
}
export const click = () => accent(450, 0.08, 210)
export const plugSnap = () => accent(870, 0.09, 115)
export function gavel() {
  accent(240, 0.15, 60)
  accent(135, 0.11, 55, 0.095)
}
export const doorSlide = () => accent(210, 0.35, 74)
export function comedyFail() {
  tone(330, 0.12, 'triangle', 0, 185, 0.18)
  tone(185, 0.1, 'triangle', 0.12, 240, 0.18)
}
export function heartbeat() {
  for (const t of [0, 0.24]) tone(65, 0.16, 'sine', t, 65, 0.7)
}
export function chipClink() {
  for (const f of [1850, 3120]) tone(f, 0.12, 'sine', 0, f, 0.2)
}
export function feverChime() {
  ;[523, 659, 1046].forEach((f, i) =>
    tone(f, [0.08, 0.08, 0.12][i], 'sine', i * 0.08),
  )
}
export function rankReveal(rank) {
  accent(150, 0.25, 70)
  accent({ S: 920, A: 770, B: 620, C: 460 }[rank], 0.3, undefined, 0.12)
}
function play(fn) {
  const note = (
    hz,
    offset,
    duration,
    vol = 0.055,
    type = 'sine',
    end = hz,
    fm = 0,
  ) => tone(hz, duration, type, offset, end, vol * 3, fm)
  const arp = (root, steps, delay = 0.065, type = 'triangle') =>
    steps.forEach((s, i) => {
      const f = root * 2 ** (s / 12)
      note(f, i * delay, 0.39, 0.065, type)
      note(f * 2.01, i * delay, 0.15, 0.019)
    })
  try {
    fn(note, arp)
  } catch {}
}
export const {
  combo,
  scoreTick,
  objection,
  crit,
  wrong,
  tileLock,
  feed,
  fanfare,
} = {
  combo(n) {
    play((t, a) => {
      const f = [523, 587, 659, 784, 880, 1047][Math.max(0, Math.min(5, n - 1))]
      a(f, [0, 7, 12], 0.032)
      if (n >= 5) t(f * 3, 0.1, 0.32, 0.026)
    })
  },
  scoreTick: () => play((t) => t(1660, 0, 0.047, 0.035, 'triangle', 800)),
  objection: () =>
    play((t) => {
      t(330, 0, 0.11, 0.17, 'triangle', 76)
      t(142, 0, 0.56, 0.16, 'sine', 34)
      t(900, 0, 0.042, 0.045, 'square', 170)
    }),
  crit: () =>
    play((t, a) => {
      t(2430, 0, 0.41)
      t(3372, 0, 0.28, 0.025)
      a(660, [0, 4, 7, 12])
    }),
  wrong: () => play((t) => t(148, 0, 0.23, 0.038, 'sawtooth', 89)),
  tileLock: (i) =>
    play((t, a) => a(330 * 2 ** (i / 6), [0, 4, 7, 12], 0.055, 'sine')),
  feed: () =>
    play((t, a) => {
      ;[0, 0.044, 0.09].forEach((s) => t(490, s, 0.048, 0.033, 'square', 88))
      a(620, [0, 5, 12], 0.083)
    }),
  fanfare: () =>
    play((t, a) => {
      a(392, [0, 7, 12, 16, 19, 24], 0.098)
      a(196, [0, 12, 19], 0.19, 'sawtooth')
    }),
}

export function chirp(era = 1, rank = 1) {
  const age = (Math.min(10, Math.max(1, rank)) - 1) / 9
  const pitch = 1 - age * 0.13
  const call = (hz, end, delay, duration, type = 'sine', volume = 0.18, fm = 0) =>
    tone(hz * pitch, duration, type, delay * (1 + age * 0.08), end * pitch, volume, fm)
  switch (era) {
    case 2:
      call(680, 1640, 0, 0.12, 'triangle', 0.31, 65)
      call(1530, 580, 0.1, 0.16, 'triangle', 0.27, 84)
      break
    case 3:
      call(1320, 760, 0, 0.16, 'sine', 0.19, 14)
      call(970, 1910, 0.15, 0.1, 'triangle', 0.22)
      break
    case 4:
      call(410, 80, 0, 0.075, 'triangle', 0.44)
      call(1340, 320, 0, 0.028, 'square', 0.06)
      call(890, 420, 0.075, 0.19, 'triangle', 0.32, 52)
      break
    case 5:
      call(220, 52, 0, 0.05, 'sine', 0.45)
      call(840, 1270, 0.042, 0.09)
      call(1260, 920, 0.14, 0.115)
      break
    case 6:
      for (const f of [880, 1320, 1760, 2640])
        call(f, f * 1.12, 0, 0.21, 'sine', 0.085)
      call(1760, 2930, 0.16, 0.09, 'triangle', 0.15)
      break
    default:
      if (rank <= 2) {
        for (const t of [0, 0.065]) call(620, 190, t, 0.05, 'triangle', 0.24)
        call(1620, 2210, 0.15, 0.085, 'sine', 0.12)
      } else {
        call(1280, 2320, 0, 0.11, 'sine', 0.19, 35)
        call(1930, 1350, 0.125, 0.125, 'sine', 0.17, 48)
      }
  }
}

export function evolve(isNewEra = false) {
  if (!isNewEra) return play((_, arp) => arp(659, [0, 4, 7, 12], 0.07))
  tone(196, 0.54, 'triangle', 0, 784, 0.24, 0, 0.36)
  for (const [i, hz] of [392, 494, 587, 784].entries()) {
    tone(hz, 0.64, 'triangle', 0.36 + i * 0.03, hz, 0.19)
    tone(hz * 2, 0.24, 'sine', 0.46 + i * 0.11, hz * 2, 0.12)
  }
}
