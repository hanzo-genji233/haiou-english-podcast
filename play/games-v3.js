import { lookupVocab } from './tts.js'
function gloss(container, clip) {
  for (const i of clip.targets) {
    const word = clip.tiles[i]
    lookupVocab(word).then((v) => {
      if (v && container.isConnected)
        container.insertAdjacentHTML(
          'beforeend',
          '<div>' + esc([word, v.p, v.zh].join(' ')) + '</div>',
        )
    })
  }
}
import { btn, esc } from './scenes.js'
import * as gate from './audio-gate.js'
import * as fx from './sfx.js'
import {
  state,
  save,
  settle,
  v3Hit,
  recordAnswer,
  recordV3Rank,
} from './store.js'

export const gamesV3 = {
  press: ['凌晨头版台', '听出三个词，赶印头版'],
  bell: ['海鸥收盘铃', '下一句，值不值得追？'],
}
const relics = {
  mag: ['🔍 放大镜', '全对 +50 · 每版慢听一次'],
  motor: ['⚡ 催稿电机', '首播 1.15× · 不复听 ×1.7'],
  order: ['🔗 顺序链', '按原声顺序选词 ×1.6'],
  snap: ['🎯 抢拍器', '播完前选中两词 ×1.5 · 不换词或复听'],
}
const quotas = [320, 780, 1500],
  pots = [60, 120, 210, 340, 520, 780],
  rates = [1, 1, 1.05, 1.1, 1.15, 1.15]
function shuffle(items) {
  const a = [...items]
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[a[i], a[j]] = [a[j], a[i]]
  }
  return a
}
const cues = (q) => q.cueIds ?? [q.promptCueId, q.answerCueId]
// Backtrack over combinations so a middle pair cannot strand a six-pair pool.
function six(pool, picked = []) {
  if (picked.length === 6) return picked
  const used = new Set(picked.flatMap(cues))
  for (let i = 0; i <= pool.length - (6 - picked.length); i++) {
    const q = pool[i]
    if (cues(q).some((c) => used.has(c))) continue
    const result = six(pool.slice(i + 1), [...picked, q])
    if (result) return result
  }
}
export function ready(ep, meta, id) {
  return (
    Object.hasOwn(gamesV3, id) &&
    !!meta?.[id + 'Ready'] &&
    !!meta.rev &&
    ep?.v3?.rev === meta.rev &&
    Array.isArray(ep.v3[id]) &&
    !!six(ep.v3[id])
  )
}
function draw(pool, history, old) {
  const now = Date.now()
  function bucket(q) {
    const hours = (now - history[q.id]) / 3600000
    return !history[q.id] ? 0 : hours >= 20 && hours <= 72 ? 1 : 2
  }
  const ordered = shuffle(pool).sort((a, b) => bucket(a) - bucket(b))
  const reserved = old ? [old] : []
  // Reserve a hard pair only when five disjoint companions still fit.
  let deck
  for (const hard of ordered) {
    if (
      !hard.topicHard ||
      reserved.some((x) => cues(x).some((c) => cues(hard).includes(c)))
    )
      continue
    deck = six(ordered, [...reserved, hard])
    if (deck) {
      deck.splice(3, 0, ...deck.splice(reserved.length, 1))
      break
    }
  }
  deck ??= six(ordered, reserved)
  if (old) [deck[0], deck[1]] = [deck[1], deck[0]]
  if (deck[0].choices) {
    // Ease into the ladder with a short prompt in the same review bucket.
    const short = deck.findIndex(
      (q, i) =>
        i !== 3 &&
        q !== old &&
        q.id !== history.first &&
        bucket(q) === bucket(deck[0]) &&
        q.promptEndSec - q.promptStartSec <= 3.5,
    )
    if (short > 0) [deck[0], deck[short]] = [deck[short], deck[0]]
  }
  if (deck[0].id === history.first) [deck[0], deck[2]] = [deck[2], deck[0]]
  return deck
}
const prompt = (q) => ({ startSec: q.promptStartSec, endSec: q.promptEndSec })
const pair = (q) => ({ startSec: q.promptStartSec, endSec: q.answerEndSec })
export function midnight(ep, id, home, carry) {
  const app = document.querySelector('main'),
    $ = (s) => app.querySelector(s),
    action = (a) => $('[data-act="' + a + '"]')
  const press = id === 'press',
    slug = ep.slug,
    history = (state.v3History[slug + id] ??= {})
  const deck = draw(ep.v3[id], history, press ? null : carry)
  const run = {
    id: crypto.randomUUID?.() || Date.now() + '-' + Math.random(),
    hits: 0,
    golds: 0,
    forgedSet: new Set(),
  }
  const gear = [],
    has = (r) => gear.includes(r)
  let alive = true,
    index = 0,
    score = 0,
    replayLeft = !press,
    slowReplay = false,
    miss,
    draftOne = [],
    phase,
    q,
    edition,
    selected,
    taps,
    touched,
    layout,
    started,
    complete,
    unlocked,
    replayed,
    early,
    retry,
    review,
    canListen = false,
    paid = false
  const later = (ms, fn) =>
    setTimeout(() => {
      if (alive) fn()
    }, ms)
  const mute = () => (state.muted ? '🔇' : '🔊')
  const header = (label) =>
    `<header>${btn('home', '← 大厅')}<b>${label}</b>${btn('mute', mute())}</header>`
  const stage = () =>
    `<div class="machine"><b></b><div class="signal"><i></i></div></div>`
  const payout = () =>
    Math.min(
      280,
      (press ? Math.round(score / 10) : Math.floor(score / 3)) +
        20 * run.forgedSet.size,
    )
  function leave() {
    alive = false
    gate.stop()
    document.removeEventListener('gatepause', controls)
    document.onkeydown = app.onclick = null
  }
  function controls() {
    for (const b of app.querySelectorAll('button')) {
      const a = b.dataset.act
      let enabled = true
      if (a.startsWith('pick'))
        enabled =
          phase === 'play' && (started || replayed) && (press || unlocked)
      if (a === 'print')
        enabled = phase === 'play' && selected.length === 3 && unlocked
      if (a === 'repeat')
        enabled =
          phase === 'play' &&
          (replayLeft || (press && !replayed)) &&
          complete != null
      if (a === 'listen') enabled = canListen
      if (a === 'again') enabled = phase === 'end'
      b.disabled = gate.paused() || !enabled
    }
  }
  document.addEventListener('gatepause', controls)
  document.onkeydown = (e) => {
    if (e.target.matches('input,textarea,[contenteditable]') || e.repeat) return
    if (e.ctrlKey || e.altKey || e.metaKey) return
    if (press && /^[1-6]$/.test(e.key))
      return action('pick' + (Number(e.key) - 1))?.click()
    if (press && e.key.toLowerCase() === 'r')
      return action(review ? 'listen' : 'repeat')?.click()
    if (
      e.code === 'Space' ||
      (e.key === 'Enter' && phase === 'play' && press)
    ) {
      e.preventDefault()
      action(
        e.code === 'Space' ? (review ? 'listen' : 'repeat') : 'print',
      )?.click()
    }
  }
  app.onclick = (e) => {
    const a = e.target.closest('button:enabled')?.dataset.act
    if (!a || !alive || gate.paused()) return
    if (a === 'home') {
      leave()
      return home()
    }
    if (a === 'mute') {
      state.muted = !state.muted
      fx.configure(state)
      save()
      action(a).textContent = mute()
    }
    if (a === 'retry') return retry()
    if (a === 'listen') return listen()
    if (a === 'again') {
      leave()
      return midnight(
        ep,
        id,
        home,
        press
          ? shuffle(draftOne.filter((r) => r !== 'mag' && r !== gear[0]))[0]
          : run.hits < index + 1
            ? q
            : null,
      )
    }
    if (a === 'next') {
      index++
      return start()
    }
    if (a === 'cash') return finish(true)
    if (a.startsWith('equip')) {
      gear.push(a.slice(5))
      fx.plugSnap()
      index++
      return start()
    }
    if (phase !== 'play') return
    if (a === 'repeat') {
      started = false
      slowReplay = replayLeft
      replayed = true
      replayLeft = false
      return play()
    }
    if (a === 'print') {
      early = complete == null
      phase = 'locked'
      fx.plugSnap()
      controls()
      if (early) $('.feedback').textContent = '已锁版 · 听完出报'
      else tally()
    }
    if (a.startsWith('pick')) {
      const n = layout[+a.slice(4)]
      if (press) toggle(n)
      else answer(n)
    }
  }
  function start() {
    gate.stop()
    q = deck[index]
    if (deck[index + 1])
      gate.prefetch(
        gate.audioSrc(ep),
        press ? deck[index + 1] : prompt(deck[index + 1]),
      )
    history[q.id] = Date.now()
    if (!index) history.first = q.id
    save()
    edition = Math.floor(index / 2)
    if (press && index % 2 === 0) {
      replayLeft = has('mag')
      miss = null
    }
    phase = 'play'
    started = unlocked = replayed = early = false
    complete = null
    selected = []
    taps = new Map()
    touched = new Set()
    layout = shuffle((q.tiles ?? q.choices).keys())
    app.className = 'night ' + id
    const speed = press ? (has('motor') ? 1.15 : 1) : rates[index]
    const repeat = btn(
      'repeat',
      replayLeft ? '复听 0.85×' : press ? '复听 R' : '复听已用',
      '',
      true,
    )
    app.innerHTML = press
      ? header(
          ['早版', '加印', '头版'][edition] + ' · ' + ((index % 2) + 1) + '/2',
        ) +
        `<div class="quota"></div>${stage()}<div class="gear">${[0, 1].map((i) => `<b>${relics[gear[i]]?.[0] ?? '＋ 待改装'}</b>`).join('')}</div>
 <div class="formula">听出三个词，赶印头版<strong>基础 ${edition === 2 ? 250 : 200} 份</strong></div>
 <div class="picks">${layout.map((n, i) => btn('pick' + i, esc(q.tiles[n]), '', true)).join('')}</div>
 <div class="actions">${repeat + btn('print', '印版 ↵', 'primary', true)}</div><div class="feedback"></div>`
      : header(`第 ${index + 1} 档${q === carry ? ' · 旧电报' : ''}`) +
        `<div class="ladder">${pots.map((p, i) => `<b class="${i === index ? 'lit' : ''}">${p}</b>`).join('')}</div>${stage()}
 <div class="row"><b>原声下一句是哪句？</b><small>${index >= 3 ? '保底 33 🐟' : '第 3 档锁底'}</small></div>
 <div class="choices"></div><div class="actions">${repeat}</div><div class="feedback"></div>`
    $('.machine b').textContent = speed.toFixed(2) + '×'
    if (press) quota()
    controls()
    if (!press && index === 5) later(400, play)
    else play()
  }
  function quota() {
    const goal = quotas[edition]
    $('.quota').innerHTML =
      `<div class="row"><b>发行 ${score} / ${goal}</b><span>${score >= goal ? '达标' : '差 ' + (goal - score) + ' 份'}</span></div><progress max="${goal}" value="${score}"></progress>`
  }
  function updateHint() {
    const feedback = $('.feedback')
    if (unlocked && complete == null) {
      feedback.textContent = !press
        ? '原声已过六成 · 选出下一句'
        : selected.length === 3
          ? '可按印版 ↵ 锁定，原声继续播放'
          : '已过六成 · 选满 3 词即可印版'
    } else if (press) {
      feedback.textContent = `已选 ${selected.length}/3 · ${unlocked ? '选满可印版' : '六成后可印版'}`
    }
  }
  function unlock() {
    if (unlocked) return
    unlocked = true
    updateHint()
    if (!press)
      $('.choices').innerHTML = layout
        .map((n, i) => btn('pick' + i, esc(q.choices[n])))
        .join('')
    controls()
  }
  function play() {
    const clip = press ? q : prompt(q),
      rate = replayed
        ? slowReplay
          ? 0.85
          : 1
        : press
          ? has('motor')
            ? 1.15
            : 1
          : rates[index]
    $('.signal i').style.width = '0%'
    const feedback = $('.feedback')
    feedback.textContent = '正在接线…'
    $('.machine b').textContent = rate.toFixed(2) + '×'
    controls()
    gate.play(gate.audioSrc(ep), clip, {
      rate,
      first: !replayed,
      earlyUnlockRatio: 0.6,
      onPlaying() {
        if (started) return
        started = true
        feedback.textContent = replayed
          ? slowReplay
            ? '慢速复听'
            : '原速复听'
          : press
            ? '选 3 个词 · 可撤选'
            : '听原声 · 六成后亮牌'
        controls()
      },
      onProgress(t) {
        $('.signal i').style.width =
          (100 * (t - clip.startSec)) / (clip.endSec - clip.startSec) + '%'
      },
      onEarlyUnlock: unlock,
      onComplete() {
        if (!replayed) complete = gate.clockNow()
        $('.signal i').style.width = '100%'
        unlock()
        feedback.textContent = press ? '选满三个词后印版' : '选出下一句'
        controls()
        if (phase === 'locked') tally()
      },
      onError(msg) {
        const prior = phase
        phase = 'error'
        retry = () => {
          phase = prior
          started = false
          play()
        }
        feedback.innerHTML = btn('retry', esc(msg) + ' · 重试')
        controls()
      },
    })
  }
  function toggle(n) {
    if (taps.has(n)) {
      taps.delete(n)
      selected.splice(selected.indexOf(n), 1)
    } else if (selected.length < 3) {
      selected.push(n)
      taps.set(n, gate.clockNow())
      touched.add(n)
    } else return
    fx.click()
    layout.forEach((word, i) => {
      const b = action('pick' + i),
        num = selected.indexOf(word) + 1
      b.classList.toggle('lit', !!num)
      b.innerHTML =
        (num ? '<small>' + num + '</small>' : '') + esc(q.tiles[word])
    })
    updateHint()
    controls()
  }
  function tally() {
    const submitted = gate.clockNow()
    gate.stop()
    phase = 'tally'
    const count = selected.filter((n) => q.targets.includes(n)).length
    const base = edition === 2 ? 250 : 200
    const speed = early
      ? 60
      : replayed
        ? 0
        : Math.max(0, 60 - Math.floor((submitted - complete) / 100))
    const mag = has('mag') ? 50 : 0
    const mult = {
      motor: !replayed ? 1.7 : 1,
      order: selected.every((n, i) => n === q.targets[i]) ? 1.6 : 1,
      snap:
        !replayed &&
        touched.size <= 3 &&
        selected.filter((n) => taps.get(n) < complete).length >= 2
          ? 1.5
          : 1,
      mag: 1,
    }
    const boosts = gear.map((r) => mult[r]).filter((x) => x > 1)
    const points =
      count === 3
        ? Math.round(boosts.reduce((v, m) => v * m, base + speed + mag))
        : count === 2
          ? 80
          : 0
    recordAnswer(count === 3)
    if (count === 3) v3Hit(run, { slug, en: q.text, ...q })
    else
      miss = {
        clip: q,
        wrong: selected.filter((n) => !q.targets.includes(n)),
        missing: q.targets.filter((n) => !selected.includes(n)),
      }
    layout.forEach(
      (n, i) =>
        (action('pick' + i).className = q.targets.includes(n)
          ? 'lit'
          : selected.includes(n)
            ? 'wrong'
            : ''),
    )
    const formula = $('.formula')
    formula.textContent = count === 3 ? '(' + base : count + '/3 · 固定得分'
    if (count === 3) {
      later(180, () => formula.append('+' + speed))
      later(360, () => formula.append((mag ? '+' + mag : '') + ')'))
      later(540, () => formula.append(boosts.map((m) => '×' + m).join('')))
    }
    later(720, () => {
      score += points
      quota()
      fx.chipClink()
      formula.insertAdjacentHTML(
        'beforeend',
        '<strong>+' + points + ' 份</strong>',
      )
    })
    later(900, () => {
      $('.feedback').textContent = '命中 ' + count + '/3 · 已出报'
      gloss($('.feedback'), q)
      if (index % 2 === 0) {
        $('.actions').innerHTML = btn('next', '下一段 →', 'primary')
        controls()
        return
      }
      if (score < quotas[edition]) {
        fx.comedyFail()
        return finish(false)
      }
      fx.feverChime()
      if (index === 5) return finish(true)
      const rest = shuffle(Object.keys(relics).filter((r) => !has(r)))
      const choices = edition
        ? rest
        : [
            'mag',
            ...rest
              .filter((r) => r !== 'mag')
              .sort((a, b) => Number(b === carry) - Number(a === carry))
              .slice(0, 2),
          ]
      if (!edition) draftOne = choices
      $('.picks').innerHTML = choices
        .map((r) =>
          btn(
            'equip' + r,
            relics[r][0] + '<small>' + relics[r][1] + '</small>',
          ),
        )
        .join('')
      $('.picks').className = 'draft'
      $('.actions').textContent = '本版达标 · 选一件改装'
      $('.feedback').textContent = '下一版起生效'
      controls()
    })
  }

  function answer(n) {
    phase = 'decision'
    gate.stop()
    controls()
    recordAnswer(n === q.answer)
    if (n !== q.answer) return finish(false)
    v3Hit(run, { slug, en: q.promptText + ' ' + q.answerText, ...pair(q) })
    score = pots[index]
    fx.chipClink()
    action('pick' + layout.indexOf(n)).className = 'lit'
    $('.actions').innerHTML = ''
    $('.feedback').textContent = '接对了 · ' + score + ' 点'
    if (index === 0)
      return later(350, () => {
        index++
        start()
      })
    if (index === 5) {
      fx.feverChime()
      return finish(true)
    }
    if (index === 2) {
      fx.gavel()
      $('.feedback').innerHTML = '<b class="bellStamp">锁底 100 点 · 33 🐟</b>'
    }
    later(index === 2 ? 650 : 0, () => {
      $('.actions').innerHTML =
        btn('cash', '💰 落袋 +' + payout() + ' 🐟', 'primary') +
        btn('next', '🔥 冲第 ' + (index + 2) + ' 档', 'primary')
      if (index === 4) $('.feedback').textContent = '下一档答错保留 33 🐟'
      controls()
    })
  }
  function finish(win) {
    if (paid) return
    paid = true
    gate.stop()
    phase = 'end'
    run.bank = win ? payout() : press ? 40 * edition : index >= 3 ? 33 : 0
    const rank =
      run.hits === 6 ? 'S' : run.hits >= 5 ? 'A' : run.hits >= 3 ? 'B' : 'C'
    settle(run, win)
    recordV3Rank(slug, id, rank)
    const gap = quotas[edition] - score
    const msg = win
      ? ''
      : press
        ? gap <= quotas[edition] * 0.15
          ? `差 ${gap} 份！送报车还没出巷口。`
          : '头版空了一块，总编把照片贴上去了。'
        : index >= 3
          ? `离收盘还差 ${6 - index} 句，铃锤都抬起来了。`
          : '行情停了，耳朵申请加班。'
    const title = press
      ? win
        ? '头版付印'
        : '开天窗'
      : win
        ? index === 5
          ? '🔔 收盘大捷'
          : '落袋为安'
        : '爆仓'
    const busted = !press && !win
    canListen = !busted
    review = press && !win ? (miss?.clip ?? q) : q
    app.className = 'night report ' + id
    app.innerHTML =
      header(gamesV3[id][0]) +
      stage() +
      `<div class="receipt"><h1>${title} · ${rank} 级</h1>${msg}
 <p>命中 ${run.hits}/6 · ${score} ${press ? '份' : '点'} · 锻造 ${run.forgedSet.size}</p>
 <strong>到账 +${run.bank} 🐟</strong></div>
 <div class="transcript"></div><div class="feedback"></div>
 <div class="actions">${btn('listen', '▶ 听原声', '', busted) + btn('again', press ? '换机再印' : '不服再开盘', 'primary')}</div>`
    const transcript = $('.transcript')
    if (press) {
      transcript.innerHTML = '<b>' + esc(review.text) + '</b>'
      gloss(transcript, review)
      if (!win)
        transcript.innerHTML +=
          '<p>' +
          (miss
            ? '<s>' +
              miss.wrong.map((i) => esc(review.tiles[i])).join(' ') +
              '</s> → <mark>' +
              miss.missing.map((i) => esc(review.tiles[i])).join(' ') +
              '</mark>'
            : '还差 ' +
              gap +
              ' 份 · 试试 ' +
              relics[has('motor') ? 'order' : 'motor'].join(' ')) +
          '</p>'
      if (!win && miss) listen()
    } else {
      const reveal = () => {
        transcript.innerHTML =
          '<p class="active">' +
          esc(q.promptText) +
          '</p><p>' +
          esc(q.answerText) +
          '</p>'
      }
      if (busted) {
        later(80, () => {
          $('.machine').classList.add('drop')
          fx.comedyFail()
        })
        later(160, reveal)
        later(320, listen)
      } else {
        reveal()
        if (index === 5) $('.machine').classList.add('strike')
      }
    }
    controls()
  }
  let playback = 0
  function listen() {
    const token = ++playback
    const note = $('.feedback')
    let connecting = true
    function highlight(answer) {
      if (press) return
      const lines = app.querySelectorAll('.transcript p')
      lines[0].classList.toggle('active', !answer)
      lines[1].classList.toggle('active', answer)
    }
    highlight(false)
    note.textContent = ''
    if (!press)
      later(250, () => {
        if (token === playback && connecting) note.textContent = '正在接回原声'
      })
    gate.play(gate.audioSrc(ep), press ? review : pair(review), {
      rate: press && miss && score < quotas[edition] ? 0.85 : 1,
      onPlaying() {
        connecting = false
        note.textContent =
          press && miss && score < quotas[edition]
            ? '0.85× 慢速复盘'
            : '原声回放'
      },
      onProgress(t) {
        highlight(t >= review.answerStartSec)
      },
      onError(msg) {
        connecting = false
        note.textContent = msg
        canListen = true
        controls()
      },
      onComplete() {
        connecting = false
        later(120, () => {
          if (token !== playback) return
          note.innerHTML =
            !press && run.bank === 33
              ? '<b class="bellStamp">保底 33 🐟</b>'
              : '回放结束'
          canListen = true
          controls()
        })
      },
    })
  }
  start()
}
