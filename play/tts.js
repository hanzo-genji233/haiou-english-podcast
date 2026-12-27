export const HAS_API =
  typeof location !== 'undefined' &&
  !location.hostname.endsWith('github.io') &&
  location.protocol !== 'file:'
export const apiUrl = (path) =>
  new URL(path.replace(/^\/+/, ''), location.href).href
let audio,
  generation = 0,
  dictionary
export function stopSpeak() {
  generation++
  if (audio) {
    audio.onerror = null
    audio.pause()
    audio = null
  }
  window.speechSynthesis?.cancel()
}
export function speak(text, opts = {}) {
  stopSpeak()
  const clean = String(text || '').trim(),
    id = generation
  if (!clean) return
  let started = false
  function fallback() {
    if (id !== generation || started || !window.speechSynthesis) return
    started = true
    const synth = window.speechSynthesis,
      u = new SpeechSynthesisUtterance(clean)
    const voices = synth
      .getVoices()
      .filter(
        (v) =>
          /^en[-_]US/i.test(v.lang) &&
          !/albert|bad news|bahh|bells|boing|bubbles|cellos|eddy|flo|good news|grandma|grandpa|jester|organ|reed|rocko|sandy|shelley|superstar|trinoids|whisper|wobble|zarvox/i.test(
            v.name,
          ),
      )
    u.lang = 'en-US'
    u.rate = opts.rate || 1
    u.voice =
      voices.find((v) =>
        /Samantha|Aaron|Google US English|Alex/i.test(v.name),
      ) ||
      voices[0] ||
      null
    synth.speak(u)
  }
  if (!HAS_API) return fallback()
  try {
    audio = new Audio()
    audio.onerror = fallback
    audio.src = apiUrl('api/tts?text=' + encodeURIComponent(clean))
    audio.playbackRate = opts.rate || 1
    audio.play().catch(fallback)
  } catch {
    fallback()
  }
}
export async function lookupVocab(word) {
  const key = String(word || '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(/’/g, "'")
    .replace(/^[^a-z0-9]+|[^a-z0-9]+$/g, '')
  dictionary ??= fetch('play-data/vocab-dict.json')
    .then((r) => (r.ok ? r.json() : {}))
    .catch(() => ({}))
  const dict = await dictionary
  return Object.hasOwn(dict, key) ? dict[key] : null
}
