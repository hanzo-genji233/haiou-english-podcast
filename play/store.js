const key = 'haiou_arcade_v2',
  old = 'haiou_arcade_v1'
export let volatile = false
function read(k) {
  try {
    return JSON.parse(localStorage.getItem(k)) || {}
  } catch {
    volatile = true
    return {}
  }
}
export const normalize = (s) =>
  s
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[’‘]/g, "'")
    .replace(/[^a-z0-9'一-龥]+/g, ' ')
    .trim()
const fresh = () => ({
  v: 2,
  imported: true,
  muted: false,
  fish: 0,
  shields: 0,
  sound: 'radio',
  unlockedSounds: ['radio'],
  streak: 0,
  best: 0,
  lastDay: '',
  firstGift: false,
  cards: {},
  classicRanks: {},
  v3Ranks: { press: {}, bell: {} },
  v3History: {},
  ranksImported: true,
  daily: {},
  settled: [],
  run: null,
})
const saved = read(key)
export const state = { ...fresh(), ...saved }
state.v3Ranks = {
  press: { ...saved.v3Ranks?.press },
  bell: { ...saved.v3Ranks?.bell },
}
export function save() {
  try {
    localStorage.setItem(key, JSON.stringify(state))
  } catch {
    volatile = true
  }
}
if (!saved.imported) {
  const legacy = read(old)
  state.muted = !!legacy.muted
  for (const {
    slug,
    phrase: en,
    meaningZh: zh = '',
    clipStart: startSec,
    clipEnd: endSec,
  } of legacy.vault || []) {
    if (!slug || !en) continue
    state.cards[slug + '::' + normalize(en)] ??= {
      slug,
      en,
      zh,
      pairId: '',
      side: 0,
      tier: 1,
      lastHitMs: 0,
      lastRun: '',
      forged: false,
      startSec,
      endSec,
    }
  }
  save()
}
export function clear() {
  Object.assign(state, fresh())
  for (const k of [old, key])
    try {
      localStorage.removeItem(k)
    } catch {
      volatile = true
    }
}
const day = () => {
  let d = new Date()
  return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())
}
const date = (t) => new Date(t).toISOString().slice(0, 10)
const DAY = 86400000
export function week() {
  return Object.entries(state.daily).filter(
    ([d]) => Date.parse(d) > day() - 7 * DAY,
  )
}
export function eligible(card) {
  const hours = (Date.now() - card?.lastHitMs) / 3600000
  return hours >= 20 && hours <= 72
}
export function hit(run, v, d, won) {
  const { side, pairId } = d,
    p = v.pairs[pairId],
    id = p.noteIds[side],
    note = v.notes[id],
    en = note?.en || p.windows[side]
  const prefix = run.slug + '::',
    alias = prefix + normalize(en),
    k = prefix + (id || normalize(en))
  const card = state.cards[k] ??
    state.cards[alias] ?? { tier: 0, forged: false }
  if (alias !== k && state.cards[alias] === card) delete state.cards[alias]
  const comeback = eligible(card)
  if (
    card.lastRun !== run.id &&
    (card.tier < 2 || (card.tier === 2 && won && run.scene === 'court'))
  ) {
    if (++card.tier === 3) run.golds++
  }
  state.cards[k] = Object.assign(card, {
    slug: run.slug,
    pairId,
    side,
    en,
    zh: note?.zh || card.zh || '',
    lastHitMs: Date.now(),
    lastRun: run.id,
  })
  run.hits++
  const factor = Math.max(
    d.factor,
    run.combo >= 3 || comeback ? 1.5 : 1,
    run.revenge ? 1.25 : 1,
  )
  const amount = Math.round(100 * factor) + (card.forged ? 20 : 0)
  run.bank += amount
  return { amount, comeback }
}
export function settle(run, finished = false) {
  if (!run || run.practice || state.settled.includes(run.id)) return ''
  state.settled = [...state.settled, run.id].slice(-32)
  state.fish += run.bank
  state.run = null
  let msg = ''
  const today = date(day()),
    gap = (day() - Date.parse(state.lastDay)) / DAY
  state.daily = Object.fromEntries(week())
  const record = (state.daily[today] ??= { hits: 0, golds: 0 })
  record.hits += run.hits
  record.golds += run.golds
  if (finished) {
    if (today !== state.lastDay) {
      if (gap === 2 && state.shields) {
        state.shields--
        state.streak++
        msg = '昨天忙成狗了吧？护身符替你顶了班，连胜火种毫发无伤。'
      } else state.streak = gap === 1 ? state.streak + 1 : 1
      state.best = Math.max(state.best, state.streak)
      state.lastDay = today
    }
    if (!state.firstGift) {
      state.firstGift = true
      state.shields = Math.min(2, state.shields + 1)
      msg += ' 首班礼物 · 🛡️ 断签护身符'
    }
  }
  save()
  return msg
}
export function buy(item, k) {
  const card = state.cards[k]
  let cost
  if (item === 'shield' && state.shields < 2) cost = 450
  else if (item === 'forge' && card?.tier === 3 && !card.forged) cost = 500
  else if (['radio', 'jazz', 'arcade'].includes(item))
    cost = state.unlockedSounds.includes(item) ? 0 : 300
  else return false
  if (state.fish < cost) return false
  state.fish -= cost
  if (item === 'shield') state.shields++
  else if (item === 'forge') card.forged = true
  else {
    if (cost) state.unlockedSounds.push(item)
    state.sound = item
  }
  save()
  return true
}

const order = { S: 4, A: 3, B: 2, C: 1 }
function updateRank(slug, mode, rank) {
  if (!Object.hasOwn(order, rank)) return
  const ranks =
    mode === 'classic-rush'
      ? state.classicRanks
      : (state.classicRanks[slug] ??= {})
  if (order[rank] > (order[ranks[mode]] || 0)) ranks[mode] = rank
}
export function recordClassicRank(slug, mode, rank) {
  updateRank(slug, mode, rank)
  save()
}
if (!saved.ranksImported) {
  for (const [slug, grades] of Object.entries(read(old).cleared || {})) {
    if (slug === 'rush') updateRank('', 'classic-rush', grades)
    if (!/^ep\d+$/.test(slug) || !grades) continue
    for (const mode of ['sniper', 'court', 'echo', 'rush']) {
      const grade = grades[mode]
      // v1 kept only points or completion counts for some games.
      updateRank(
        slug,
        ['court', 'rush'].includes(mode) ? 'classic-' + mode : mode,
        Number.isFinite(grade) ? 'C' : grade,
      )
    }
  }
  save()
}
export function classicHit(
  run,
  { slug, phrase, meaningZh, startSec, endSec, points },
) {
  const key = slug + '::' + normalize(phrase)
  const prior = Object.keys(state.cards).find(
    (k) =>
      k.startsWith(slug + '::') &&
      normalize(state.cards[k].en) === normalize(phrase),
  )
  const card = state.cards[prior] || { tier: 0, forged: false }
  if (prior && prior !== key) delete state.cards[prior]
  if (
    card.lastRun !== run.id &&
    (card.tier < 2 || (card.tier === 2 && run.scene === 'classic-court'))
  ) {
    if (++card.tier === 3) run.golds++
  }
  state.cards[key] = Object.assign(card, {
    slug,
    en: phrase,
    zh: meaningZh,
    startSec,
    endSec,
    lastRun: run.id,
    lastHitMs: Date.now(),
  })
  run.hits++
  points += card.forged ? 20 : 0
  run.bank += points
  return points
}

export function recordV3Rank(slug, game, rank) {
  if (!['press', 'bell'].includes(game) || !Object.hasOwn(order, rank)) return
  const ranks = state.v3Ranks[game]
  if (order[rank] > (order[ranks[slug]] || 0)) {
    ranks[slug] = rank
    save()
  }
}

export function v3Hit(run, { slug, en, zh = '', startSec, endSec }) {
  const key = slug + '::' + normalize(en)
  const card = (state.cards[key] ??= { tier: 0, forged: false })
  if (card.lastRun !== run.id) {
    if (card.tier < 3 && ++card.tier === 3) run.golds++
    run.hits++
  }
  if (card.forged) run.forgedSet.add(key)
  Object.assign(card, {
    slug,
    en,
    zh: zh || card.zh || '',
    startSec,
    endSec,
    lastRun: run.id,
    lastHitMs: Date.now(),
  })
  save()
}
