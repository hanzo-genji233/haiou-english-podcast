import { lookupVocab } from './tts.js'
import * as fx from './sfx.js'
import * as gate from './audio-gate.js'
import {
  recordAnswer,
  classicHit,
  recordClassicRank,
  state,
  settle,
  save,
} from './store.js'
import { esc } from './scenes.js'
const app = document.querySelector('main')
const $ = (selector) => document.querySelector(selector)
const modes = ['sniper', 'court', 'echo']
const names = ['抢麦截胡', '热点法庭', '回声节奏大师']
const shuffle = (items) => {
  const a = [...items]
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[a[i], a[j]] = [a[j], a[i]]
  }
  return a
}
const ep = (e) => 'EP' + String(e.number).padStart(2, '0')
let frame
function wave(canvas, meter) {
  const c = canvas.getContext('2d'),
    { width: w, height: h } = canvas
  const data = meter
    ? new Uint8Array(meter.frequencyBinCount)
    : new Uint8Array(1024)
  function draw(t) {
    if (!canvas.isConnected) return
    const node = meter || gate.getMeter()
    node?.getByteFrequencyData(data)
    c.clearRect(0, 0, w, h)
    const active = meter || gate.phase === 'playing'
    for (let i = 0; i < 96; i++) {
      const amp =
        (data[i] || 0) / 255 || 0.25 + 0.21 * Math.sin(i * 0.4 + t * 0.007)
      const size = 5 + h * (active ? 0.92 : 0.18) * amp
      c.fillStyle = i % 6 ? '#38e8ff' : '#faf6ef'
      c.fillRect((i * w) / 96, (h - size) / 2, w / 150, size)
    }
    frame = requestAnimationFrame(draw)
  }
  cancelAnimationFrame(frame)
  draw(0)
}
let burstFrame
function burst() {
  const canvas = $('#fx'),
    c = canvas.getContext('2d')
  const w = (canvas.width = innerWidth),
    h = (canvas.height = innerHeight)
  const particles = Array.from({ length: 65 }, () => [
    Math.random() * 16 - 8,
    -Math.random() * 15,
  ])
  let age = 0
  function paint() {
    c.clearRect(0, 0, w, h)
    if (++age > 68) return
    particles.forEach(([x, y], i) => {
      c.fillStyle = ['#38e8ff', '#34d399', '#d49a4a', '#fbbf24'][i % 4]
      c.fillRect(w / 2 + x * age, h * 0.55 + y * age + 0.21 * age * age, 9, 5)
    })
    burstFrame = requestAnimationFrame(paint)
  }
  cancelAnimationFrame(burstFrame)
  paint()
}
function shake(el = app) {
  el.animate(
    [0, -8, 7, -5, 4, 0].map((x) => ({ transform: 'translateX(' + x + 'px)' })),
    260,
  )
}
function pool(e, m) {
  return (
    (m === 'court' ? e.court?.rounds : e[m])?.map((q) => ({ e, m, q })) || []
  )
}

export function classic(scene, selected, data, exit, launch, openVault, toast) {
  const mode = scene.replace('classic-', '')
  const rush = mode === 'rush'
  const available = shuffle(data)
  const queue = rush
    ? ['sniper', 'sniper', 'court', 'echo'].map(
        (m, i) => shuffle(pool(available[i % available.length], m))[0],
      )
    : pool(selected, mode)
  if (mode === 'sniper') queue.splice(0, queue.length, ...shuffle(queue))
  const run = {
    id: crypto.randomUUID?.() || Date.now() + '-' + Math.random(),
    slug: selected.slug,
    scene,
    hits: 0,
    golds: 0,
    bank: 0,
    practice: false,
  }
  const game = {
    mode,
    queue,
    index: 0,
    lost: 0,
    combo: 0,
    max: 0,
    // Four cringe verdicts at 20 damage each must be lethal.
    hp: 80,
    enemy: 100,
    slow: false,
  }
  state.run = run
  save()
  let turn
  function leave() {
    gate.stop()
    stopMic()
    clearInterval(turn?.timer)
    cancelAnimationFrame(frame)
    document.onkeydown = null
    document.removeEventListener('visibilitychange', silence)
    window.removeEventListener('pagehide', silence)
    window.scrollTo(0, 0)
  }
  function silence() {
    if (turn?.voice && document.hidden) fingers('已暂停麦克风')
  }
  function hub() {
    leave()
    if (state.run === run) settle(run)
    exit()
  }
  function keys(e) {
    if (
      e.repeat ||
      e.ctrlKey ||
      e.metaKey ||
      e.altKey ||
      e.target.matches('input,textarea,[contenteditable]')
    )
      return
    if (e.key === 'Escape') return hub()
    if (!turn) return
    if (e.key.toLowerCase() === 'r') return replay()
    if (e.code === 'Space') {
      if (turn.done && turn.m === 'sniper') {
        e.preventDefault()
        return $('#next')?.click()
      }
      e.preventDefault()
      replay()
    }
    if (e.key.toLowerCase() === 's' && turn.m === 'sniper') $('#slow').click()
    if (!turn.spell && /^[1-9]$/.test(e.key))
      document.querySelectorAll('#choices button')[Number(e.key) - 1]?.click()
  }
  function render() {
    leave()
    const { e, m, q } = game.queue[game.index],
      i = modes.indexOf(m)
    const court = m === 'court',
      echo = m === 'echo',
      clip = q.evidenceClip
    const next = game.queue[game.index + 1]
    if (next) {
      const c = next.q.evidenceClip
      gate.prefetch(gate.audioSrc(next.e), {
        startSec: c?.start ?? next.q.clipStart,
        endSec: c?.end ?? next.q.clipEnd,
      })
    }
    turn = {
      e,
      m,
      q,
      done: false,
      slowUsed: game.slow && m === 'sniper',
      attempts: 0,
      words: [],
      item: {
        audio: gate.audioSrc(e),
        startSec: clip?.start ?? q.clipStart,
        endSec: clip?.end ?? q.clipEnd,
      },
    }
    app.className = 'classic ' + mode
    app.innerHTML = `
    <div class="row"><button id="home">← 游乐场</button><b>${game.mode === 'rush' ? '盲盒 · ' : ''}${ep(e)} / ${names[i]}</b>
    <small>${game.index + 1} / ${game.queue.length}</small></div>
    <section>
    <div class="row"><b id="score"></b><button id="slow" ${m === 'sniper' ? '' : 'hidden'}></button></div>
    <div id="stage"></div>
    <div class="player">
    <button id="play">🔊 ${court ? '播放原声证据' : '重播原声'}</button>
    <div><canvas width="768" height="72" id="wave"></canvas></div>
    <small id="status" role="status"></small></div>
    ${court ? '<small>' + esc(clip.label) + '</small>' : ''}
    <div id="choices"></div><div id="result" aria-live="polite"></div>
    </section>
    <div class="row"><a href="${esc(e.notesHtml)}" target="_blank" rel="noopener">看完梗顺手读讲义 ↗</a><small class="keys">数字选牌 · R 重播 · 空格继续 ${i === 0 ? '· S 慢放' : ''} · Esc 游乐场</small></div>`
    $('#home').onclick = hub
    $('#play').onclick = replay
    function slowLabel() {
      $('#slow').ariaPressed = String(game.slow)
      $('#slow').textContent = game.slow
        ? '0.85× 已开 · 得分 ×0.75'
        : '0.85× 慢放（得分 ×0.75）'
    }
    slowLabel()
    $('#slow').onclick = () => {
      game.slow = !game.slow
      slowLabel()
      replay()
    }
    score()
    if (court) courtStage(e.court, q)
    else if (echo) echoStage(q)
    else {
      $('#stage').innerHTML =
        '<h2 class="sentence">' +
        esc(q.sentence).replace('____', '<mark>____</mark>') +
        '</h2>'
      $('#stage').insertAdjacentHTML(
        'beforeend',
        '<button id="spell">⌨️ 拼写模式 ×1.5</button>',
      )
      function choose() {
        turn.spell = !!game.spell
        $('#spell').classList.toggle('on', turn.spell)
        $('#spell').setAttribute('aria-pressed', turn.spell)
        if (!turn.spell) return cards(q.choices)
        $('#choices').className = ''
        $('#choices').innerHTML =
          '<form class="row"><input required placeholder="拼出听到的英文" autocomplete="off" spellcheck="false"><button class="primary">提交</button></form>'
        const input = $('#choices input')
        input.focus()
        $('#choices form').onsubmit = (e) => {
          e.preventDefault()
          const clean = (t) => t.toLowerCase().replace(/[^a-z0-9]/g, '')
          const win = clean(input.value) === clean(q.answer)
          input.disabled = true
          $('.sentence').textContent = q.fullSentence
          finish(
            win,
            win ? '精准拼写！' : '再听一次',
            [q.answer + ' · ' + q.meaningZh, q.tipZh],
            q.answer,
            q.meaningZh,
          )
          $('#next').focus()
        }
      }
      $('#spell').onclick = () => {
        game.spell = !game.spell
        choose()
      }
      choose()

      $('#stage').insertAdjacentHTML(
        'beforeend',
        '<small id="speedLabel">⚡ 播完开始计时 · 最多 +60 🐟</small><progress id="speed" max="15000" value="15000" aria-label="抢答奖励"></progress>',
      )
    }
    document.onkeydown = keys
    document.addEventListener('visibilitychange', silence)
    window.addEventListener('pagehide', silence)
    replay()
  }
  function replay() {
    if (turn.voice) fingers()
    wave($('#wave'))
    const slow = turn.m === 'sniper' && game.slow
    turn.slowUsed ||= slow
    const status = $('#status')
    status.textContent = '接通中…'
    gate.play(turn.item.audio, turn.item, {
      rate: slow ? 0.85 : 1,
      onPlaying() {
        status.textContent = '正在播放'
      },
      onError(msg) {
        status.textContent = msg
      },
      onComplete() {
        status.textContent = '播放完毕'
        if (turn.done || turn.m !== 'sniper' || turn.deadline) return
        turn.deadline = gate.clockNow() + 15000
        $('#speedLabel').textContent = '⚡ 15 秒抢答 · 最多 +60 🐟'
        turn.timer = setInterval(() => {
          const bar = $('#speed')
          bar.value = Math.max(0, turn.deadline - gate.clockNow())
          if (!bar.value) {
            clearInterval(turn.timer)
            $('#speedLabel').textContent = '奖励时间到 · 继续作答'
          }
        }, 32)
      },
    })
  }
  function score() {
    $('#score').textContent =
      '🐟 ' +
      run.bank +
      '　' +
      (game.combo >= 3 ? '🔥 FEVER ×2　' : '') +
      'COMBO ×' +
      game.combo
    app.classList.toggle('fever', game.combo >= 3)
  }
  function cards(list) {
    const options = shuffle(list)
    $('#choices').className = turn.m === 'court' ? 'grid' : 'grid pair'
    $('#choices').innerHTML = options
      .map(
        (o, i) => `<button class="option"><kbd>${i + 1}</kbd>
    ${o.phrase ? `<em>${esc(o.phrase)}</em><p>${esc(o.cardEn)}</p><small class="zh">${esc(o.cardZh)}</small>` : esc(o.text)}</button>`,
      )
      .join('')
    document.querySelectorAll('.option').forEach(
      (b, i) =>
        (b.onclick = () => {
          const o = options[i]
          const win = o.tag === 'exact' || o.verdict === 'hit'
          b.classList.add(win ? 'good' : 'bad')
          if (turn.m === 'sniper') {
            const q = turn.q
            if (!win)
              document
                .querySelectorAll('.option')
                [
                  options.findIndex((c) => c.tag === 'exact')
                ]?.classList.add('good')
            $('.sentence').textContent = q.fullSentence
            const tag = {
              misheard: '空耳陷阱',
              chinglish: '中式直译社死',
              context: '语境跑偏',
            }[o.tag]
            finish(
              win,
              win ? '精准截胡！' : tag,
              [o.roast, q.answer + ' · ' + q.meaningZh, q.tipZh],
              q.answer,
              q.meaningZh,
            )
          } else verdict(o)
        }),
    )
  }
  function courtStage(c, q) {
    const a = c.opponent
    $('#stage').innerHTML = `
  <div class="bench">
  <small>${esc(c.caseTitle)}　/　${esc(q.roundTitle)}</small>
  <div class="grid pair">${[
    [a.avatarEmoji + ' ' + a.name + ' · ' + a.role, 'enemy'],
    ['🧑‍⚖️ 我方辩手', 'hp'],
  ]
    .map(
      ([label, id]) => `
    <div><div class="fighter"><span title="${esc(label)}">${esc(label)}</span><b id="${id}Value">${game[id]}</b></div><progress max="${id === 'hp' ? 80 : 100}"  value="${game[id]}" id="${id}"></progress></div>`,
    )
    .join('')}</div>
  <p>${esc(q.sceneZh)}</p><h2>“${esc(q.opponentLineEn)}”</h2><div class="zh">${esc(q.opponentLineZh)}</div>
  <button id="hint">看中文</button>
  <details><summary>案情与开场白</summary>${esc(c.caseIntro)}<p>${esc(a.openingLine)}</p></details></div>`
    $('#hint').onclick = () =>
      ($('#hint').textContent = app.classList.toggle('showZh')
        ? '收起中文'
        : '看中文')
    cards(q.options)
  }
  function verdict(o) {
    const hit = o.verdict === 'hit'
    const label = {
      hit: 'OBJECTION! 异议！',
      cringe: '社死警告 CRINGE!',
      miss: '驳回 OVERRULED!',
    }[o.verdict]
    for (const [id, d] of [
      ['enemy', o.damage],
      ['hp', o.selfDamage],
    ]) {
      if (!d) continue
      game[id] = Math.max(0, game[id] - d)
      $('#' + id + 'Value').textContent = game[id]
      const bar = $('#' + id)
      bar.animate([{ filter: 'brightness(6)' }, { filter: 'none' }], 550)
      const remaining = game[id]
      setTimeout(() => (bar.value = remaining), 180)
    }
    if (hit) {
      fx.gavel()
      shake()
    }

    const stamp = document.createElement('div')
    stamp.className = 'stamp'
    const overlay = document.createElement('div')
    overlay.className = 'overlay'
    stamp.textContent = label
    overlay.append(stamp)
    app.append(overlay)
    setTimeout(() => overlay.remove(), 1150)
    finish(
      hit,
      label,
      [o.reactionEn, o.reactionZh, o.explanationZh],
      o.phrase,
      o.cardZh,
    )
  }
  function echoStage(q) {
    $('#stage').innerHTML =
      `<div class="tracks"><button id="finger">🎧 通勤指尖轨</button><button id="voice">🎤 真开口声波轨</button></div>
    <h2>${esc(q.meaningZh)}</h2><strong id="hearts" aria-live="polite">❤️❤️❤️</strong>
    <details><summary>口语贴士 · 展开查看</summary>${esc(q.phoneticTip)} · ${esc(turn.q.tiles.join(' / '))}</details><div id="slots"></div><div id="nudge" role="status"></div>`
    $('#finger').onclick = () => fingers()
    $('#voice').onclick = voice
    turn.tiles = q.tiles.length ? q.tiles : q.phrase.split(/\s+/)
    fingers()
  }
  function track(isVoice) {
    stopMic()
    turn.voice = isVoice
    $('#finger').ariaPressed = String(!isVoice)
    $('#voice').ariaPressed = String(isVoice)
    $('#choices').replaceChildren()
    $('#slots').replaceChildren()
  }
  function fingers(message = '') {
    track(false)
    wave($('#wave'))
    turn.words = []
    turn.start = performance.now()
    $('#nudge').textContent = message
    $('#slots').innerHTML = turn.tiles.map(() => '<span>＿</span>').join('')
    $('#choices').className = 'tiles'
    shuffle(turn.tiles).forEach((word, i) => {
      const b = document.createElement('button')
      b.innerHTML = '<kbd>' + (i + 1) + '</kbd>' + esc(word)
      $('#choices').append(b)
      b.onclick = () => {
        const index = turn.words.length
        if (word !== turn.tiles[index]) {
          turn.attempts++
          game.combo = 0
          score()
          const lost = Math.min(3, turn.attempts)
          $('#hearts').textContent = '❤️'.repeat(3 - lost) + '🖤'.repeat(lost)
          shake(b)
          fx.comedyFail()
          $('#nudge').textContent = 'RETRY · 换个词，接着来！'
          return
        }
        b.disabled = true
        turn.words.push(word)
        fx.plugSnap()
        const slot = $('#slots').children[index]
        slot.textContent = word
        slot.className = 'good'
        slot.animate(
          [
            { boxShadow: '0 0 0 0 #38e8ff' },
            { boxShadow: '0 0 0 24px transparent' },
          ],
          360,
        )
        $('#nudge').textContent = ''
        if (turn.words.length === turn.tiles.length)
          sing(
            !turn.attempts &&
              performance.now() - turn.start < 4000 + 1200 * index
              ? 'PERFECT'
              : 'GREAT',
          )
      }
    })
  }
  function sing(label) {
    const q = turn.q
    $('#finger').disabled = $('#voice').disabled = true
    turn.voice = false
    finish(
      true,
      label,
      [q.phrase, q.phoneticTip, q.exampleEn],
      q.phrase,
      q.meaningZh,
    )
  }
  let micId = 0,
    stream,
    recognizer,
    micTimeout
  function stopMic() {
    clearTimeout(micTimeout)
    micId++
    recognizer?.abort()
    recognizer = null
    stream?.getTracks().forEach((t) => t.stop())
    stream = null
  }
  async function voice() {
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition
    const fallback = '麦克风暂时没接上，指尖轨也能满分！'
    if (!Speech || !navigator.mediaDevices?.getUserMedia)
      return fingers(fallback)
    gate.stop()
    track(true)
    const id = micId
    const words = turn.q.phrase.split(/\s+/)
    $('#slots').innerHTML = words
      .map((w) => '<span>' + esc(w) + '</span>')
      .join('')
    $('#nudge').textContent = '正在连接麦克风…'
    micTimeout = setTimeout(() => {
      if (id === micId)
        fingers('连接超时，先切回指尖拼词轨。点「真开口声波轨」重试')
    }, 8000)
    try {
      const ctx = fx.unlock()
      const input = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (id !== micId) return input.getTracks().forEach((t) => t.stop())
      stream = input
      const meter = ctx.createAnalyser()
      meter.fftSize = 256
      ctx.createMediaStreamSource(input).connect(meter)
      $('#choices').innerHTML = '<canvas width="768" height="90"></canvas>'
      wave($('#choices canvas'), meter)
      recognizer = new Speech()
      recognizer.lang = 'en-US'
      recognizer.interimResults = true
      recognizer.onerror = () => {
        if (id === micId) fingers(fallback)
      }
      recognizer.onend = () => {
        if (id !== micId) return
        stopMic()
        $('#nudge').textContent += ' · 点声波轨再唱一次'
      }
      recognizer.onresult = (event) => {
        if (id !== micId) return
        const norm = (w) => w.toLowerCase().replace(/[^a-z0-9]/g, '')
        const heard = Array.from(event.results, (r) => r[0].transcript)
          .join(' ')
          .split(/\s+/)
          .map(norm)
        let cursor = 0,
          hits = 0
        words.forEach((word, i) => {
          const pos = heard.indexOf(norm(word), cursor)
          $('#slots').children[i].classList.toggle('good', pos >= 0)
          if (pos >= 0) {
            hits++
            cursor = pos + 1
          }
        })
        $('#nudge').textContent =
          Math.round((100 * hits) / words.length) + '% 匹配'
        if (hits / words.length >= 0.75) sing('PERFECT')
      }
      recognizer.onstart = () => {
        if (id === micId) clearTimeout(micTimeout)
      }
      recognizer.start()
      $('#nudge').textContent = '0% 匹配 · 大声读出来！'
    } catch {
      if (id === micId) fingers(fallback)
    }
  }

  function finish(win, label, lines, phrase, meaningZh) {
    if (turn.done) return
    turn.done = true
    clearInterval(turn.timer)
    stopMic()
    gate.stop()
    document
      .querySelectorAll('#choices button')
      .forEach((b) => (b.disabled = true))
    const lost = Math.min(3, turn.attempts)
    game.lost += lost
    game.combo = win && !lost ? game.combo + 1 : 0
    recordAnswer(win && !lost)
    if (turn.spell && win) fx.combo(game.combo)
    if ($('#spell')) $('#spell').disabled = true
    game.max = Math.max(game.combo, game.max)
    const speed =
      win && turn.deadline
        ? Math.max(0, Math.ceil((turn.deadline - gate.clockNow()) / 250))
        : 0
    if (turn.deadline)
      $('#speedLabel').textContent = '⚡ 抢答奖励 +' + speed + ' 🐟'
    const base = 100 + 20 * Math.min(5, game.combo) + speed - 20 * lost

    let points = win
      ? Math.round(
          base *
            (turn.spell ? 1.5 : 1) *
            (turn.slowUsed ? 0.75 : 1) *
            (game.combo >= 3 ? 2 : 1),
        )
      : 0
    if (win) {
      points = classicHit(run, {
        ...turn.item,
        slug: turn.e.slug,
        phrase,
        meaningZh,
        points,
      })
      burst()
      fx.chipClink()
      if (game.combo === 3) fx.feverChime()
      toast(
        (game.combo >= 3 ? '🔥 FEVER　' : '') +
          'COMBO ×' +
          game.combo +
          '　🐟 +' +
          points,
      )
    } else {
      shake()
      fx.comedyFail()
    }
    score()
    save()
    if (game.mode === 'court' && (!game.hp || !game.enemy)) {
      const overlayOwner = $('#stage')
      game.finalReaction = lines
      return setTimeout(() => {
        if (overlayOwner.isConnected) summary()
      }, 1150)
    }
    const last = game.index + 1 === game.queue.length
    $('#result').innerHTML =
      `<article class="${win ? 'good' : 'bad'}"><h2>${esc(label)}　+${points} 🐟</h2>
    ${lines
      .filter(Boolean)
      .map((l) => '<p>' + esc(l) + '</p>')
      .join('')}
    <button id="again">🔊 重听</button> <button id="next" class="primary">${last ? '结算战绩' : '下一题'} →</button></article>`
    if (turn.m === 'sniper') {
      const target = $('#result article')
      lookupVocab(phrase).then(async (v) => {
        if (!target.isConnected) return
        if (v)
          return target.insertAdjacentHTML(
            'afterbegin',
            '<b>' + esc([v.p, v.zh].join(' ')) + '</b>',
          )
        const tokens = phrase.toLowerCase().split(/[^a-zA-Z]+/).filter(Boolean)
        if (tokens.length < 2) return
        const chips = []
        for (const word of new Set(tokens.filter((w) => w.length >= 4))) {
          const entry = await lookupVocab(word)
          if (!target.isConnected) return
          if (!entry) continue
          const gloss = entry.zh.split(/[；;，]/)[0]
          chips.push(
            `<span class="vocab-chip">${esc(word)} ${esc(entry.p)} · ${esc(gloss)}</span>`,
          )
          if (chips.length === 2) break
        }
        if (chips.length) target.insertAdjacentHTML('afterbegin', chips.join(''))
      })
    }
    $('#again').onclick = replay
    const next = $('#next')
    if (turn.m === 'court') {
      next.disabled = true
      setTimeout(() => (next.disabled = false), 1150)
    }
    next.onclick = () => {
      fx.click()
      if (last) summary()
      else {
        game.index++
        render()
      }
    }
    $('#result').scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
  function summary() {
    leave()

    const { max } = game
    const correct = run.hits,
      bank = run.bank
    const court = mode === 'court'
    const defeated = court && !game.hp
    const ko = court && !defeated && !game.enemy
    const played = game.index + 1
    const ratio = (3 * correct - game.lost) / (3 * played)
    const rank = defeated
      ? 'C'
      : ko || ratio === 1
        ? 'S'
        : ratio >= 0.75
          ? 'A'
          : ratio >= 0.5
            ? 'B'
            : 'C'
    const outcome = defeated
      ? '当庭社死败诉！DEFEATED'
      : ko
        ? '全胜 KO 绝杀！'
        : ''
    const verdict = court ? queue[0].e.court.ranks[rank] : null
    const title =
      mode === 'rush'
        ? '今日盲盒'
        : ep(selected) + ' ' + names[modes.indexOf(mode)]

    recordClassicRank(run.slug, scene, rank)
    const msg = settle(run, true)
    app.getAnimations().forEach((animation) => animation.cancel())
    $('#toast').textContent = ''
    fx.rankReveal(rank)
    if (!defeated) burst()
    const result =
      title +
      ' · ' +
      rank +
      ' 级 · ' +
      bank +
      ' 🐟 · 命中率 ' +
      Math.round(ratio * 100) +
      '%'
    app.innerHTML = `<section class="summary"><small>${esc(title)}　/　FINAL SCORE</small>${outcome ? '<h2 class="outcome">' + outcome + '</h2>' : ''}<strong>${rank}</strong>
    <h2>${esc(verdict?.title || '本局结算')}</h2>
    ${court ? `<p>${esc(verdict.roast)}</p>我方 HP ${game.hp}　对手 HP ${game.enemy}` : ''}
    ${(game.finalReaction || []).map((line) => '<p>' + esc(line) + '</p>').join('')}
    <h2>+${bank} 🐟 ${msg}</h2><p>命中率 ${Math.round(ratio * 100)}% · ${mode === 'echo' ? '❤️ ' + (3 * played - game.lost) + '/' + 3 * played : correct + '/' + played}　最高连击 ×${max}</p>
    <button id="retry" class="${defeated ? 'appeal' : ''}">${defeated ? '再上诉一把' : '再来一把'}</button> <button class="primary" id="next">冲下一关 →</button>
    <button id="book">偷师本</button> <button id="share">复制战绩去吹牛</button> <button id="home">← 游乐场</button></section>`

    $('#home').onclick = hub
    $('#book').onclick = openVault
    $('#retry').onclick = () => launch(scene)
    $('#next').onclick = () =>
      launch(['sniper', 'classic-court', 'echo'][(modes.indexOf(mode) + 1) % 3])
    $('#share').onclick = async () => {
      const message = '海鸥英语游乐场｜' + result + ' ' + location.href
      try {
        await navigator.clipboard.writeText(message)
        toast('战绩已复制！')
      } catch {
        prompt('长按复制战绩', message)
      }
    }
  }
  render()
}
