let ctx, bus, muted
export function mute(value) {
  muted = value
  if (bus) bus.gain.value = value ? 0 : .25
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
  } catch { /* Sound effects are optional. */ }
  return ctx
}

function tone(hz, duration, type='sine', delay=0, end=hz, volume=.45) {
  if (!bus || muted || ctx.state !== 'running') return
  const osc = ctx.createOscillator(), gain = ctx.createGain()
  const t = ctx.currentTime + delay
  osc.type = type
  osc.frequency.setValueAtTime(hz,t)
  osc.frequency.exponentialRampToValueAtTime(end,t+duration)
  gain.gain.setValueAtTime(0,t)
  gain.gain.linearRampToValueAtTime(volume,t+.006)
  gain.gain.exponentialRampToValueAtTime(.0001,t+duration)
  osc.connect(gain).connect(bus)
  osc.start(t)
  osc.stop(t+duration)
}
export const tick = () => tone(920,.06)
export const buttonHover = () => tone(600,.04,'sine',0,850,.14)
export const click = () => tone(450,.08,'triangle',0,210)
export const lockIn = () => tone(280,.22,'triangle',0,1050)
export const tileTap = i => tone(360*2**(i%12/12),.24)
export function hit(combo) {
  const f = 460*2**(Math.min(12,combo)/12)
  tone(f,.2)
  tone(f*1.5,.28,'triangle',.065)
}
export function feverStart() {
  tone(220,.52,'sawtooth',0,1760,.22)
  tone(880,.5,'sine',.14,1760)
}
export function objection() {
  for (const f of [98,147,196]) tone(f,.65,'sawtooth',0,f*.91,.34)
  tone(1100,.08,'square',.07,100,.5)
  tone(230,.32,'sine',.07,42,1)
}
export const cringe = () => tone(294,.95,'sawtooth',0,85,.4)
export function rankReveal(rank) {
  tone(150,.35,'triangle',0,70)
  hit(({S:12,A:9,B:6,C:3})[rank])
}
