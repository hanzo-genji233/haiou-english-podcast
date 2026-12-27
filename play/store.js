import { HAS_API, apiUrl } from './tts.js'
let online = false,
  timer = null,
  serverRev = null,
  syncStatusCallback = null,
  syncPaused = false,
  posting = false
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
  pet: { fedTotal: 0 },
  achievements: [],
  connectionsSolved: [],
  connectionsPerfect: 0,
  debateWins: [],
  debateTurns: 0,
  bestCombo: 0,
  consecutiveAnswers: 0,
  updatedAt: 0,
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
state.pet = { fedTotal: 0, ...saved.pet }
for (const k of [
  'achievements',
  'connectionsSolved',
  'debateWins',
  'unlockedSounds',
  'settled',
]) {
  if (!Array.isArray(state[k])) state[k] = fresh()[k]
}
state.cards ??= {}
state.v3Ranks = {
  press: { ...saved.v3Ranks?.press },
  bell: { ...saved.v3Ranks?.bell },
}
function persist() {
  try {
    localStorage.setItem(key, JSON.stringify(state))
  } catch {
    volatile = true
  }
}
export function save() {
  state.updatedAt = Date.now()
  persist()
  if (online && !syncPaused) queueSync()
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
  // Importing a blank save must not make its balances newer than the cloud.
  persist()
}
export function clear() {
  syncPaused = true
  online = false
  clearTimeout(timer)
  timer = null
  Object.assign(state, fresh())
  try {
    sessionStorage.setItem('haiou_local_cleared', '1')
  } catch {
    volatile = true
  }
  for (const k of [old, key])
    try {
      localStorage.removeItem(k)
    } catch {
      volatile = true
    }
  syncStatusCallback?.({ synced: false, localOnly: true })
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
  checkAchievements()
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
  persist()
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
// ---------------- FSRS v4.5 Scheduler ----------------
// Reference weights (simplified clean defaults calibrated for ~90% target retention)
const FSRS_W = {
  initS: [0.007, 0.5, 1.0, 4.0], // Again=10min, Hard=12h, Good=1d, Easy=4d
  initD: [7.2, 6.0, 5.0, 3.2],
}

export function newFsrs(now) {
  const t = now ?? Date.now()
  return {
    state: 0, // 0=New, 1=Learning, 2=Review, 3=Relearning
    stability: 0,
    difficulty: 5.0,
    reps: 0,
    lapses: 0,
    lastReview: 0,
    due: t,
  }
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v))
}

// FSRS forgetting curve: R(t) = (1 + t / (9 * S))^(-1), R(S) = 0.9
function retrievability(elapsedDays, stability) {
  if (!stability || stability <= 0) return 0
  const t = Math.max(0, elapsedDays)
  return Math.pow(1 + t / (9 * stability), -1)
}

export function scheduleFSRS(fsrsInput, rating, now) {
  // rating: 1=Again, 2=Hard, 3=Good, 4=Easy
  const t = Number.isFinite(now) ? now : Date.now()
  const cur = { ...newFsrs(t), ...(fsrsInput || {}) }
  const r = clamp(Math.round(Number(rating) || 3), 1, 4)
  if (!Number.isFinite(cur.lastReview) || cur.lastReview > t) cur.lastReview = t

  let state = cur.state
  let S = Number(cur.stability) || 0
  let D = clamp(Number(cur.difficulty) || 5.0, 1.0, 10.0)
  let reps = (cur.reps || 0) + 1
  let lapses = cur.lapses || 0
  let nextDays = 1

  if (cur.state === 0 || S <= 0) {
    // First review
    D = clamp(FSRS_W.initD[r - 1], 1.0, 10.0)
    S = FSRS_W.initS[r - 1]
    if (r === 1) {
      state = 1
      lapses += 1
      nextDays = 10 / (24 * 60) // 10 min
    } else if (r === 2) {
      state = 1
      nextDays = 0.5
    } else if (r === 3) {
      state = 2
      nextDays = 1.0
    } else {
      state = 2
      nextDays = 4.0
    }
  } else {
    const elapsedDays = Math.max(0.01, (t - (cur.lastReview || t)) / DAY)
    const R = retrievability(elapsedDays, S)
    // Difficulty update with mean reversion toward 5.0
    D = clamp(D - 0.65 * (r - 3) + 0.08 * (5.0 - D), 1.0, 10.0)

    if (r === 1) {
      // Forgot: stability drops sharply, schedule quick relearn
      lapses += 1
      state = 3
      S = Math.max(0.2, Math.min(S * 0.28, 2.0))
      nextDays = 10 / (24 * 60) // 10 min
    } else {
      // Remembered: FSRS multiplicative growth tuned by difficulty & retrievability
      const hardPenalty = r === 2 ? 0.65 : 1.0
      const easyBonus = r === 4 ? 1.55 : 1.0
      const gainFactor =
        Math.exp(1.25) *
        (11 - D) *
        Math.pow(Math.max(S, 0.2), -0.22) *
        (Math.exp(0.9 * (1 - R)) - 1) *
        hardPenalty *
        easyBonus
      S = clamp(S * (1 + Math.max(0.35, gainFactor * 0.55)), 0.5, 365)
      // Ensure visible progression across Hard / Good / Easy
      if (r === 2) nextDays = Math.max(1, Math.round(S * 0.75 * 10) / 10)
      if (r === 3)
        nextDays = Math.max(
          cur.reps >= 1 ? Math.ceil(Number(cur.stability) + 1) : 1,
          Math.round(S),
        )
      if (r === 4) nextDays = Math.max(3, Math.round(S * 1.35))
      state = 2
    }
  }

  nextDays = Math.min(365, nextDays)
  return {
    state,
    stability: Math.round(S * 1000) / 1000,
    difficulty: Math.round(D * 100) / 100,
    reps,
    lapses,
    lastReview: t,
    due: t + Math.round(nextDays * DAY),
    intervalDays: nextDays,
  }
}

export function formatInterval(days) {
  if (days < 1 / 24) {
    const m = Math.max(1, Math.round(days * 24 * 60))
    return `${m} 分钟`
  }
  if (days < 1) {
    const h = Math.max(1, Math.round(days * 24))
    return `${h} 小时`
  }
  if (days < 30) {
    const d = Math.round(days * 10) / 10
    return `${Number.isInteger(d) ? d : d.toFixed(1)} 天`
  }
  const mo = Math.round((days / 30) * 10) / 10
  return `${mo} 个月`
}

export function formatDue(dueTs, now) {
  const t = now ?? Date.now()
  const diffDays = (dueTs - t) / DAY
  if (diffDays <= 0) {
    const overDays = -diffDays
    if (overDays < 1 / 24) return '现在到期'
    if (overDays < 1) return `已逾期 ${Math.round(overDays * 24)}h`
    return `已逾期 ${Math.round(overDays)} 天`
  }
  return `${formatInterval(diffDays)}后`
}
export function dueCount(now = Date.now()) {
  return Object.values(state.cards).filter(
    (card) => (card.fsrs?.due ?? 0) <= now,
  ).length
}
export function dueCards(now = Date.now()) {
  return Object.entries(state.cards)
    .map(([key, card]) => ({ key, card }))
    .filter(({ card }) => (card.fsrs?.due ?? 0) <= now)
    .sort((a, b) => (a.card.fsrs?.due ?? 0) - (b.card.fsrs?.due ?? 0))
    .slice(0, 100)
}
export function reviewCard(key, rating) {
  const card = state.cards[key]
  if (!card) return
  const nextFsrs = (card.fsrs = scheduleFSRS(card.fsrs, rating))
  awardFish(10)
  return { nextFsrs, intervalLabel: formatInterval(nextFsrs.intervalDays) }
}
export function upsertCard({
  slug,
  en,
  zh,
  startSec,
  endSec,
  pairId = '',
  side = 0,
  p = '',
}) {
  if (!slug || !en || !normalize(en)) return
  const id = normalize(en),
    key =
      Object.keys(state.cards).find(
        (k) =>
          state.cards[k].slug === slug && normalize(state.cards[k].en) === id,
      ) || slug + '::' + id
  const c = (state.cards[key] ??= {
    slug,
    en,
    pairId,
    side,
    forged: false,
    lastRun: '',
  })
  if (endSec > startSec) Object.assign(c, { startSec, endSec })
  if (pairId) Object.assign(c, { pairId, side })
  c.zh = zh || c.zh || ''
  c.p = p || c.p || ''
  c.tier = Math.max(1, c.tier || 0)
  c.lastHitMs = Date.now()
  c.fsrs ??= newFsrs()
  save()
  checkAchievements()
  return c
}
export const SEAGULL_THRESHOLDS = [0, 80, 220, 450, 800, 1300]
export const seagullLevel = (n) =>
  Math.max(1, SEAGULL_THRESHOLDS.filter((x) => n >= x).length)
export function feedSeagull(cost = 20) {
  const before = seagullLevel(state.pet.fedTotal),
    ok = Number.isFinite(cost) && cost > 0 && state.fish >= cost
  if (ok) {
    state.fish -= cost
    state.pet.fedTotal += cost
    save()
  }
  const fedTotal = state.pet.fedTotal,
    level = seagullLevel(fedTotal)
  return { ok, leveledUp: level > before, level, fedTotal, fish: state.fish }
}
export function awardFish(n) {
  if (Number.isFinite(n) && n > 0) {
    state.fish += n
    save()
  }
}
// Six-question games can contribute to a ten-answer streak across rounds.
export function recordAnswer(correct) {
  state.consecutiveAnswers = correct ? state.consecutiveAnswers + 1 : 0
  if (state.consecutiveAnswers > state.bestCombo)
    recordCombo(state.consecutiveAnswers)
  else save()
}
export function recordCombo(n) {
  if (n > state.bestCombo) {
    state.bestCombo = n
    save()
  }
}
export function recordConnectionWin(id, mistakes) {
  if (!state.connectionsSolved.includes(id)) state.connectionsSolved.push(id)
  if (mistakes === 0) state.connectionsPerfect++
  awardFish(mistakes === 0 ? 80 : 60)
}
export function recordDebateWin(id, turns) {
  if (!state.debateWins.includes(id)) state.debateWins.push(id)
  state.debateTurns += turns
  awardFish(80)
}
export function checkAchievements() {
  const ids = unlockAchievements()
  if (ids.length) save()
  return ids
}
function unlockAchievements() {
  const s = state
  const tests = {
    first_run:
      (s.settled.length > 0 && (Object.keys(s.cards).length > 0 || s.fish > 0)) ||
      s.connectionsSolved.length > 0 ||
      s.debateWins.length > 0,
    combo_10: s.bestCombo >= 10,
    debate_1: s.debateWins.length,
    debate_all: s.debateWins.length >= 3,
    conn_1: s.connectionsSolved.length,
    conn_perfect: s.connectionsPerfect,
    gull_lv4: seagullLevel(s.pet.fedTotal) >= 4,
    vocab_20: Object.keys(s.cards).length >= 20,
  }
  const ids = Object.keys(tests).filter(
    (k) => tests[k] && !s.achievements.includes(k),
  )
  s.achievements.push(...ids)
  return ids
}
const counters = ['best', 'connectionsPerfect', 'debateTurns', 'bestCombo']
const collections = [
  'achievements',
  'connectionsSolved',
  'debateWins',
  'unlockedSounds',
]
function hasBetterRank(local, remote) {
  return Object.entries(local).some(([k, v]) =>
    typeof v === 'object' && v
      ? hasBetterRank(v, remote?.[k])
      : order[v] > (order[remote?.[k]] || 0),
  )
}
function hasLocalProgress(remote) {
  return (
    (Number(state.updatedAt) || 0) > (Number(remote.updatedAt) || 0) ||
    counters.some((k) => state[k] > (remote[k] || 0)) ||
    state.pet.fedTotal > (remote.pet?.fedTotal || 0) ||
    (state.firstGift && !remote.firstGift) ||
    state.lastDay > (remote.lastDay || '') ||
    (state.lastDay === remote.lastDay && state.streak > remote.streak) ||
    collections.some((k) => {
      const other = Array.isArray(remote[k]) ? remote[k] : []
      return state[k].some(
        (v) => !(k === 'unlockedSounds' && v === 'radio') && !other.includes(v),
      )
    }) ||
    hasBetterRank(state.classicRanks, remote.classicRanks) ||
    hasBetterRank(state.v3Ranks, remote.v3Ranks) ||
    Object.entries(state.cards).some(([key, c]) => {
      const other = remote.cards?.[key]
      return (
        !other ||
        (c.forged && !other.forged) ||
        c.tier > (other.tier || 1) ||
        c.lastHitMs > (other.lastHitMs || 0) ||
        (c.fsrs && !other.fsrs) ||
        c.fsrs?.lastReview > (other.fsrs?.lastReview || 0)
      )
    })
  )
}
function mergeCloud(remote) {
  const remoteTs = Number(remote.updatedAt) || 0,
    localTs = Number(state.updatedAt) || 0
  if (remoteTs > localTs) {
    for (const k of ['fish', 'shields'])
      if (Number.isFinite(remote[k]) && remote[k] >= 0) state[k] = remote[k]
    if (['radio', 'jazz', 'arcade'].includes(remote.sound))
      state.sound = remote.sound
    state.updatedAt = remoteTs
  }
  const lastDay = remote.lastDay || ''
  if (Number.isFinite(remote.streak)) {
    if (lastDay > state.lastDay) state.streak = remote.streak
    else if (lastDay === state.lastDay)
      state.streak = Math.max(state.streak, remote.streak)
  }
  for (const k of counters)
    if (Number.isFinite(remote[k])) state[k] = Math.max(state[k], remote[k])
  state.pet.fedTotal = Math.max(
    state.pet.fedTotal,
    Number(remote.pet?.fedTotal) || 0,
  )
  for (const k of collections)
    if (Array.isArray(remote[k]))
      state[k] = [...new Set([...state[k], ...remote[k]])]
  for (const [key, c] of Object.entries(remote.cards || {})) {
    if (
      typeof c?.en !== 'string' ||
      !c.en ||
      typeof c.slug !== 'string' ||
      Object.hasOwn(Object.prototype, key)
    )
      continue
    const a = state.cards[key] || {}
    const latest = (c.lastHitMs || 0) > (a.lastHitMs || 0) ? c : a
    const fsrs =
      (c.fsrs?.lastReview || 0) > (a.fsrs?.lastReview || 0)
        ? c.fsrs
        : a.fsrs || c.fsrs
    state.cards[key] = {
      ...c,
      ...a,
      ...latest,
      fsrs,
      tier: Math.max(a.tier || 1, c.tier || 1),
      forged: !!(a.forged || c.forged),
    }
  }
  function ranks(local, other) {
    for (const [k, v] of Object.entries(other || {})) {
      if (
        !/^(ep\d+|press|bell|sniper|echo|classic-rush|classic-court)$/.test(k)
      )
        continue
      if (v && typeof v === 'object') ranks((local[k] ??= {}), v)
      else if (Object.hasOwn(order, v) && order[v] > (order[local[k]] || 0))
        local[k] = v
    }
  }
  ranks(state.classicRanks, remote.classicRanks)
  ranks(state.v3Ranks, remote.v3Ranks)
  if (remote.lastDay > state.lastDay) state.lastDay = remote.lastDay
  state.firstGift ||= !!remote.firstGift
}
function queueSync() {
  clearTimeout(timer)
  timer = setTimeout(async () => {
    timer = null
    if (syncPaused || !online) return
    if (posting) return queueSync()
    posting = true
    try {
      await postState()
    } finally {
      posting = false
    }
  }, 600)
}
async function postState(keepalive = false) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const expectedRev = serverRev
    try {
      const r = await fetch(apiUrl('api/state'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...state, expectedRev }),
        keepalive,
      })
      const body = await r.json()
      // A clear or a faster pagehide flush can supersede this response.
      if (syncPaused || (expectedRev !== serverRev && body.rev !== serverRev))
        return
      if (r.status === 200 && body.ok) {
        serverRev = body.rev
        if (timer === null) syncStatusCallback?.({ online: true, synced: true })
        return
      }
      if (r.status !== 409 || !body.state) break
      serverRev = body.rev
      mergeCloud(body.state)
      persist()
    } catch {
      break
    }
  }
  if (!syncPaused) syncStatusCallback?.({ online: true, synced: false })
}
function flushSync() {
  if (timer === null || !online || syncPaused) return
  clearTimeout(timer)
  timer = null
  postState(true).catch(() => {})
}
if (typeof window !== 'undefined') window.addEventListener('pagehide', flushSync)
if (typeof document !== 'undefined')
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) flushSync()
  })

export async function initCloudSync(onUpdate) {
  syncStatusCallback = onUpdate
  const status = { online: false, llmReady: false, synced: false }
  if (!HAS_API) return status
  async function get(path) {
    const r = await fetch(apiUrl(path), {
      cache: 'no-store',
      signal: AbortSignal.timeout(5000),
    })
    if (!r.ok) throw Error()
    return r.json()
  }
  try {
    const health = await get('api/health')
    if (!health.ok) return status
    status.online = true
    status.llmReady = !!(health.llmReady ?? health.llm_ready)
    try {
      syncPaused ||= sessionStorage.getItem('haiou_local_cleared') === '1'
    } catch {
      // Session storage may be unavailable in private browsing.
    }
    if (!syncPaused) {
      const body = await get('api/state')
      if (body?.ok === false) throw Error()
      if (!syncPaused) {
        serverRev = body.rev ?? 0
        const remote = body.state ?? body.data?.state ?? body.data ?? body
        const needsUpload = hasLocalProgress(remote)
        mergeCloud(remote)
        // Derived badges from a pull are not a new local balance change.
        unlockAchievements()
        persist()
        online = true
        if (needsUpload) queueSync()
        status.synced = !needsUpload
      }
    }
  } catch {
    status.synced = false
  }
  if (syncPaused) status.localOnly = true
  onUpdate?.(status)
  return status
}
