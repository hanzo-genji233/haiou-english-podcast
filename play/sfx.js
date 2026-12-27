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

function tone(hz, duration, type = 'sine', delay = 0, end = hz, volume = 0.45) {
  if (!bus || muted || ctx.state !== 'running') return
  const osc = ctx.createOscillator(),
    gain = ctx.createGain()
  const t = ctx.currentTime + delay
  osc.type = type
  osc.frequency.setValueAtTime(hz, t)
  osc.frequency.exponentialRampToValueAtTime(end, t + duration)
  gain.gain.setValueAtTime(0, t)
  gain.gain.linearRampToValueAtTime(volume, t + 0.006)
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
