const audio = document.querySelector('audio')
const rangeError = '原声跳转失败，请检查服务器是否支持 HTTP 206 Range。'
let playToken = 0,
  timer,
  drawer = false,
  resume,
  meter,
  gain
export let phase = 'ready',
  waiting = false
export const paused = () => document.hidden || drawer
// The reward clock excludes background time even when browser timers are suspended.
let heldAt = document.hidden ? performance.now() : null,
  heldMs = 0
export const clockNow = () => (heldAt ?? performance.now()) - heldMs
function visibility() {
  if (paused()) heldAt ??= performance.now()
  else if (heldAt !== null) {
    heldMs += performance.now() - heldAt
    heldAt = null
  }
  if (paused()) audio.pause()
  else resume?.()
  document.dispatchEvent(new Event('gatepause'))
}
document.addEventListener('visibilitychange', visibility)
export function drawerOpen(open) {
  drawer = open
  visibility()
}
export function stop() {
  playToken++
  clearInterval(timer)
  resume = null
  audio.onloadedmetadata =
    audio.onwaiting =
    audio.onstalled =
    audio.onseeked =
    audio.onplaying =
    audio.onended =
    audio.onerror =
    audio.onseeking =
      null
  audio.pause()
  if (gain) gain.gain.value = 1
  else audio.volume = 1
  phase = 'ready'
  waiting = false
}
export function prime(src) {
  const url = new URL(src, location.href).href
  if (audio.src !== url || audio.error) {
    audio.src = url
    audio.load()
  }
}
export function connect(ctx) {
  if (!ctx || meter) return
  try {
    meter = ctx.createAnalyser()
    gain = ctx.createGain()
    ctx
      .createMediaElementSource(audio)
      .connect(meter)
      .connect(gain)
      .connect(ctx.destination)
  } catch {
    meter = null
    gain = null
  }
}
export function resolve() {
  if (phase === 'complete') phase = 'resolve'
}
export function play(src, { startSec: start, endSec: end }, opts = {}) {
  stop()
  const token = playToken,
    rate = opts.rate || 1,
    ratio = opts.earlyUnlockRatio,
    custom = Number.isFinite(ratio) && ratio > 0 && ratio < 1
  const owns = () => token === playToken
  let elapsed = 0,
    base = start,
    last = performance.now(),
    stall = 0,
    slow = false,
    unlocked = false,
    verified = false
  phase = 'seeking'
  waiting = true
  function fail(e) {
    if (!owns()) return
    if (!verified && opts.fallbackSrc && opts.fallbackSrc !== src) {
      const { fallbackSrc, ...retry } = opts
      return play(fallbackSrc, { startSec: start, endSec: end }, retry)
    }
    stop()
    opts.onError?.(
      e?.name === 'NotAllowedError'
        ? '点 ▶ 播放原声'
        : typeof e === 'string'
          ? e
          : '电波走丢了，请重试',
    )
  }
  try {
    prime(src)
  } catch (e) {
    return fail(e)
  }
  function startPlaying() {
    if (!owns() || paused() || !verified || !audio.paused) return
    audio.playbackRate = rate
    audio.play().catch((e) => {
      if (!paused()) fail(e)
    })
  }
  resume = () => {
    last = performance.now()
    base = audio.currentTime
    startPlaying()
  }
  function verify() {
    if (!owns() || verified || audio.seeking) return
    if (
      (start > 0 && audio.currentTime === 0) ||
      Math.abs(audio.currentTime - start) > 0.6
    )
      return fail(rangeError)
    verified = true
    base = audio.currentTime
    audio.onseeked = null
    audio.onseeking = () => fail(rangeError)
    startPlaying()
  }
  function seek() {
    if (!owns() || audio.readyState < 1) return
    audio.onloadedmetadata = null
    if (!(start >= 0 && end > start && start < audio.duration))
      return fail(rangeError)
    audio.onseeked = verify
    try {
      // A refused autoplay attempt leaves the verified cue at its start.
      // On retry keep play() in the click gesture when possible.
      if (
        Math.abs(audio.currentTime - start) > 0.001 ||
        (start > 0 && !audio.currentTime)
      )
        audio.currentTime = start
      verify()
    } catch (e) {
      fail(e)
    }
  }
  function active() {
    waiting = false
    stall = 0
    slow = false
    phase = 'playing'
    opts.onPlaying?.()
  }
  audio.onplaying = () => {
    if (owns() && verified && !paused() && !audio.seeking) {
      base = audio.currentTime
      active()
    }
  }
  audio.onwaiting = audio.onstalled = () => {
    if (owns()) {
      waiting = true
      opts.onWaiting?.()
    }
  }
  audio.onerror = fail
  function tick() {
    if (!owns() || paused()) return
    const now = performance.now(),
      delta = now - last,
      t = audio.currentTime
    last = now
    if (
      verified &&
      !audio.seeking &&
      (t < start - 0.6 || (start > 0 && t === 0))
    )
      return fail(rangeError)
    if (
      verified &&
      !audio.seeking &&
      phase === 'playing' &&
      (t >= end || (audio.ended && end - t < 0.06))
    ) {
      stop()
      phase = 'complete'
      opts.onComplete?.()
      return
    }
    if (audio.ended && verified) return fail()
    if (!verified || audio.seeking || audio.paused || t <= base) {
      stall += delta
      if (stall >= 1500 && !slow) {
        slow = true
        waiting = true
        opts.onSlowBuffer?.()
      }
      if (stall >= 15000) fail('电波堵车了，请重试')
      return
    }
    if (waiting || phase !== 'playing') {
      active()
      base = t
      return
    }
    stall = 0
    elapsed += Math.min(t - base, (delta / 1000) * rate + 0.05)
    opts.onProgress?.(t)
    if (!owns()) return
    base = t
    const volume = Math.min(1, (end - t) / 0.09)
    if (gain) gain.gain.value = volume
    else audio.volume = volume
    if (
      !unlocked &&
      opts.first &&
      (custom || rate === 1) &&
      elapsed >= Math.max(1.2, (end - start) * (custom ? ratio : 0.6))
    ) {
      unlocked = true
      opts.onEarlyUnlock?.()
    }
  }
  audio.onended = tick
  timer = setInterval(tick, 16)
  if (audio.readyState >= 1) seek()
  else audio.onloadedmetadata = seek
}
export const getMeter = () => meter

export const audioSrc = (obj) => obj?.gameAudio || obj?.audio || ''
const ranges = new Set()
export function prefetch(src, { startSec, endSec }, kbps = 64) {
  if (!src || !Number.isFinite(startSec) || !(endSec > startSec)) return
  const startByte = Math.max(0, Math.floor((startSec - 1) * (kbps * 125)))
  const endByte =
    startByte +
    Math.min(163840, Math.ceil((endSec - startSec + 2) * (kbps * 125)))
  const Range = 'bytes=' + startByte + '-' + endByte,
    key = src + Range
  if (ranges.has(key)) return
  if (ranges.size >= 64) ranges.delete(ranges.values().next().value)
  ranges.add(key)
  fetch(src, { headers: { Range } })
    .then((r) => {
      if (r.status === 206) return r.arrayBuffer()
      ranges.delete(key)
      return r.body?.cancel()
    })
    .catch(() => ranges.delete(key))
}
