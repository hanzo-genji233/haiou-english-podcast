import { connections } from './connections.js'
import { debate } from './debate.js'
import { mountPet } from './pet.js'
import { speak, stopSpeak, lookupVocab } from './tts.js'
import {
  checkAchievements,
  dueCards,
  dueCount,
  reviewCard,
  reviewReward,
  scheduleFSRS,
  formatInterval,
  initCloudSync,
} from './store.js'
const extras = {
  connections: ['四色连线', '16 个词，找出四组隐藏关联'],
  debate: ['王牌辩论庭', '用播客金句反驳，赢下九场辩论'],
}
const serverStatus = {}
import { midnight, ready, gamesV3 } from './games-v3.js'
import { classic } from './classic.js'
import { game, modes, btn, esc, stage } from './scenes.js'
import {
  state,
  save,
  clear,
  buy,
  week,
  volatile,
  settle,
  normalize,
} from './store.js'
import * as fx from './sfx.js'
import * as gate from './audio-gate.js'
const $ = (s) => document.querySelector(s),
  app = $('main'),
  dialog = $('dialog')
const params = new URLSearchParams(location.search),
  initial = params.get('mode')
let mode
let slug = params.get('ep'),
  episodes = [],
  ep,
  notice,
  version = 0
const cache = new Map()
fx.configure(state)
settle(state.run)
document.addEventListener('click', () => gate.connect(fx.unlock()), true)
document.addEventListener(
  'error',
  (e) => {
    if (e.target instanceof HTMLImageElement) e.target.hidden = true
  },
  true,
)
window.addEventListener('pet-bonus', e => toast('天赋额外 +' + e.detail + ' 🐟'))
function toast(msg) {
  clearTimeout(notice)
  const el = dialog.open ? $('#notice') : $('#toast')
  el.textContent = msg
  notice = setTimeout(() => (el.textContent = ''), 3500)
}
async function json(path, cache = 'default') {
  const res = await fetch(path, { cache })
  if (!res.ok) throw Error()
  return res.json()
}
async function load(id) {
  const entry = episodes.find((e) => e.slug === id)
  if (!entry || entry.arcadeV2?.ready === false) throw Error()
  if (cache.has(id)) return cache.get(id)
  const rev = entry.arcadeV2?.rev,
    url = entry.dataFile + '?rev=' + encodeURIComponent(rev || '')
  let pack = await json(url)
  const stale = (data) =>
    entry.arcadeV3?.rev && data.v3?.rev !== entry.arcadeV3.rev
  if (rev && pack.v2?.rev !== rev) pack = await json(url, 'reload')
  else if (stale(pack)) pack = await json(url, 'reload').catch(() => pack)
  if (stale(pack)) delete pack.v3
  const v = pack.v2
  if (
    !v ||
    (rev && rev !== v.rev) ||
    !v.pairs[v.starter] ||
    !v.switch.length ||
    new Set(v.stealth).size < 3 ||
    v.court.length < 2
  )
    throw Error()
  const cues = (id) => v.pairs[id].clipIds.flatMap((c) => v.clips[c].cueIds)
  if (
    !v.court.some((a) =>
      v.court.some((b) => a !== b && !cues(a).some((c) => cues(b).includes(c))),
    )
  )
    throw Error()
  cache.set(id, pack)
  return pack
}
async function boot() {
  try {
    const manifest = await json('play-data/manifest.json', 'no-cache')
    episodes = manifest.episodes
    if (!episodes.some((x) => x.slug === slug))
      slug = manifest.v2?.featured || 'ep07'
    await tune(initial)
  } catch {
    app.innerHTML = btn('reload', '信号中断 · 重新连接')
    app.onclick = boot
  }
}
async function tune(id) {
  const token = ++version
  gate.stop()
  ep = null
  app.innerHTML = '正在接线…'
  try {
    const pack = await load(slug)
    if (version !== token) return
    ep = pack
    gate.prime(gate.audioSrc(ep))
    const v = ep.v2
    gate.prefetch(gate.audioSrc(ep), v.clips[v.pairs[v.starter].clipIds[0]])
  } catch {
    if (version !== token) return
  }
  if (
    ep &&
    (Object.hasOwn(modes, id) ||
      Object.hasOwn(classics, id) ||
      Object.hasOwn(extras, id) ||
      available(id))
  )
    return launch(id)
  hub()
}
const scenes = [
  ['switch', '🔌', 'switchboard', '两通来电，别把老板接进烤肉店。'],
  ['court', '✂️', 'court', '公关说只改了标点，你信吗？'],
  ['stealth', '🛗', 'elevator', '关门要快，下班要静。'],
]
const classics = {
  sniper: ['🎯', '抢麦截胡', '6 题原声抢答 · 含拼写×1.5 · FEVER 连击'],
  'classic-court': [
    '⚖️',
    '热点法庭 · 经典版',
    '中式尬聊对决地道嘴替，拍桌打出 KO！',
  ],
  echo: ['🎤', '回声节奏大师', '开口跟读或盲排词块，守住三颗心。'],
  'classic-rush': [
    '🎲',
    '今日盲盒 Boss Rush',
    '全季 9 期混战，下一句来自哪一集？',
  ],
}
function available(id) {
  return ready(ep, episodes.find((e) => e.slug === slug)?.arcadeV3, id)
}
function syncLabel() {
  if (serverStatus.localOnly) return '仅本机保存'
  if (!serverStatus.online) return ''
  return serverStatus.synced ? '☁️ 已同步' : '☁️ 待同步'
}
function hub() {
  stopSpeak()
  checkAchievements()
  document.onkeydown = null
  version++
  gate.stop()
  mode = null
  address()
  window.scrollTo(0, 0)
  app.className = 'hub'
  app.innerHTML = `<header><b>◉ HAI OU · 海鸥英语游乐场</b><small id="sync">${syncLabel()}</small><span>🐟 <span class="balance">${state.fish}</span> · 🔥 ${state.streak}</span>
  ${btn('vault', '📖 偷师本 (' + Object.keys(state.cards).length + ' · 待复习 ' + dueCount() + ')')}${btn('mute', state.muted ? '🔇' : '🔊')}<a href="index.html">播客首页 ↗</a></header>
  <div id="pet"></div><div class="strip">${episodes.map((e) => btn(e.slug, e.slug.toUpperCase(), slug === e.slug ? 'primary' : '')).join('')}</div>
  <div class="tuned">${ep ? esc(ep.title) + ' <small>' + esc(ep.sourceLabel) + '</small>' : '信号中断，点选集数重试。'}</div>
  <h2>🔥 午夜特辑 · 4 款高上瘾王牌</h2>
  <div class="midnight">${Object.entries({ ...gamesV3, ...extras })
    .map(([id, [title, hook]]) => {
      const rank = state.v3Ranks[id]?.[slug]
      return btn(
        id,
        `<img alt="" src="play/assets/${id}-bg.png"><strong>${title} ${rank ? '<em>★ ' + esc(rank) + '</em>' : ''}</strong><span>${hook}</span>`,
        'feature',
        !Object.hasOwn(extras, id) && !available(id),
      )
    })
    .join('')}</div>
  ${volatile ? '存储不可用，本次仅在内存保存。' : ''}
  <h2>🌙 深夜电台 <small>· 剧情新场</small></h2>
  <div class="hero">${stage('switch', '<span class="live">● ON AIR</span>')}<div>
  <h1>今晚值班 · 三连闯</h1><div class="row">${btn('rush', '接今晚的线 ▶', 'primary', !ep) + btn('practice', '无耳机排练', '', !ep)}</div></div></div>
  <div class="shows">${scenes.map(([id, icon, img, hook]) => btn(id, `<img alt="" src="play/assets/${img}-bg.png"><strong>${icon} ${modes[id]}</strong><span>${hook}</span>`, 'entry', !ep)).join('')}</div>
  <h2><img alt="" src="play/assets/mascot-captain.png"> 🕹️ 经典街机馆 <small>· 原汁原味回归</small></h2>
  <div class="retro">${Object.entries(classics)
    .map(([id, [icon, name, hook]]) => {
      const rank =
        id === 'classic-rush'
          ? state.classicRanks[id]
          : state.classicRanks[slug]?.[id]
      return btn(
        id,
        `<b>${icon}</b>${rank ? '<em>★ ' + rank + '</em>' : ''}<strong>${name}</strong><span>${hook}</span>`,
        'entry',
        !ep,
      )
    })
    .join('')}</div>`
  mountPet($('#pet'), {
    slug,
    gate,
    fx,
    toast,
    onLaunch: (id) => launch(id),
    async onListen(word, button) {
      gate.stop()
      const token = ++version
      try {
        const { pack, cue } = await cardAudio(word)
        if (token === version && button.isConnected && !dialog.open)
          gate.play(gate.audioSrc(pack), cue, { onError: toast })
      } catch {
        if (token === version && button.isConnected) toast('这句暂时没有对应原声')
      }
    },
    onFishChange() {
      $('.balance').textContent = state.fish
    },
  })
  app.onclick = (e) => {
    const a = e.target.closest('button:enabled')?.dataset.act
    if (!a) return
    fx.click()
    if (a === 'vault') return drawer()
    if (a === 'mute') {
      state.muted = !state.muted
      save()
      fx.configure(state)
      return hub()
    }
    if (episodes.some((x) => x.slug === a)) {
      slug = a
      address()
      return tune()
    }
    launch(a === 'practice' ? 'rush' : a, a === 'practice')
  }
}
async function launch(id, practice = false) {
  if (Object.hasOwn(gamesV3, id) && !available(id)) {
    const alternate = episodes.find(e => e.slug !== slug && e.arcadeV3?.[id + 'Ready'])
    if (!alternate) return toast('本期暂时没有这个游戏，请换一集试试')
    slug = alternate.slug
    return tune(id)
  }
  if (!ep && !Object.hasOwn(extras, id)) return toast('信号中断，请重新选集')
  version++
  mode = id
  address()
  app.onclick = null
  window.scrollTo(0, 0)
  gate.stop()
  if (Object.hasOwn(extras, id)) {
    const owner = ++version
    app.innerHTML = btn('home', '← 游乐场') + '正在装填关卡…'
    $('main button').onclick = hub
    try {
      return await (id === 'debate' ? debate : connections)(
        slug,
        hub,
        toast,
        drawer,
        serverStatus,
      )
    } catch {
      if (owner === version) {
        hub()
        toast('关卡数据暂不可用，请重试')
      }
      return
    }
  }
  if (available(id)) return midnight(ep, id, hub)
  if (Object.hasOwn(modes, id)) return game(ep, id, practice, hub, summary)
  const token = ++version
  app.innerHTML = btn('home', '← 游乐场') + '正在装填关卡…'
  $('main button').onclick = hub
  const data =
    id === 'classic-rush'
      ? await Promise.all(episodes.map((e) => load(e.slug).catch(() => null)))
      : [ep]
  if (token !== version) return
  if (data.includes(null)) toast('部分集数暂时离线，已跳过')
  classic(id, ep, data.filter(Boolean), hub, launch, drawer, toast)
}
function address() {
  history.replaceState(
    null,
    '',
    '?' + new URLSearchParams(mode ? { ep: slug, mode } : { ep: slug }),
  )
}
async function cardAudio(c) {
  const pack = await load(c.slug)
  const v = pack.v2,
    p = v.pairs[c.pairId]
  let cue = c.endSec > c.startSec ? c : v.clips[p?.clipIds[c.side]]
  if (!cue)
    for (const x of Object.values(v.pairs)) {
      const side = x.windows.findIndex(
        (w, i) =>
          normalize(v.notes[x.noteIds[i]]?.en || w) === normalize(c.en),
      )
      if (side >= 0) {
        cue = v.clips[x.clipIds[side]]
        break
      }
    }
  if (!cue) throw Error()
  return { pack, cue }
}
function drawer() {
  let review = false,
    revealed = false,
    current
  stopSpeak()
  gate.stop()
  gate.drawerOpen(true)
  dialog.showModal()
  dialog.onclose = () => {
    stopSpeak()
    if ($('.balance')) $('.balance').textContent = state.fish
    version++
    gate.stop()
    gate.drawerOpen(false)
    if (ep) gate.prime(gate.audioSrc(ep))
    if (app.classList.contains('hub')) hub()
  }
  function draw() {
    const count = dueCount()
    const head = `<header><h2>偷师本</h2>${btn('close', '关闭 ×')}</header><div role="status" id="notice"></div>
      <div class="pair">${btn('library', '📖 表达库', review ? '' : 'primary')}${btn('review', '📚 科学复习 (FSRS) · 待复习 ' + count, review ? 'primary' : '')}</div>`
    if (review) {
      if (!revealed) current = dueCards()[0]
      if (!current) {
        dialog.innerHTML =
          head + '<p>今天的复习完成了！ · 🐟 ' + state.fish + '</p>'
        return
      }
      const { key, card: c } = current,
        i = Object.keys(state.cards).indexOf(key),
        hasClip = c.endSec > c.startSec || Boolean(c.pairId)
      dialog.innerHTML =
        head +
        `<div class="flash"><small>待复习 ${count} · 每张 +${reviewReward()} 🐟</small><h2${c.en.length > 70 ? ' class="long"' : ''}>${esc(c.en)}</h2>
        <div${hasClip ? ' class="pair"' : ''}>${hasClip ? btn('play' + i, '▶ 原声') : ''}${btn('speak' + i, '🔊 朗读')}</div>
        ${
          revealed
            ? `<p>${esc(c.zh)}</p><small id="phonetic">${esc(c.p)}</small> · ${esc(c.slug)}
        <div class="pair">${['忘了', '困难', '记得', '秒杀'].map((l, n) => btn('rate' + (n + 1), l + '<br><small>' + formatInterval(scheduleFSRS(c.fsrs, n + 1).intervalDays) + '</small>')).join('')}</div>`
            : btn('flip', '显示答案', 'primary')
        }</div>`
      const phonetic = $('#phonetic')
      if (phonetic && !c.p)
        lookupVocab(c.en).then((v) => (phonetic.textContent = v?.p || ''))
      return
    }
    dialog.innerHTML =
      head +
      `<p>近七日听对 ${week().reduce((n, [, d]) => n + d.hits, 0)} 段 · 升金 ${week().reduce((n, [, d]) => n + d.golds, 0)} 张</p>
 <small>${state.fish} 🐟 · 连班 ${state.streak} · 最佳 ${state.best} · 🛡 ${state.shields}</small>
 <input type="search" placeholder="搜索表达、中文或集数" aria-label="搜索表达"><div id="cards"></div>
 <details><summary>供给角 · 仅使用已结算鱼干</summary>
 ${Object.entries({ radio: '深夜电台', arcade: '街机', jazz: '爵士咖啡馆' })
   .map(([id, name]) =>
     btn(
       id,
       (state.sound === id ? '✓ ' : '') +
         name +
         (state.unlockedSounds.includes(id) ? ' · 免费切换' : ' · 300 🐟'),
     ),
   )
   .join('')}
 ${btn('shield', '🛡️ 断签护身符 · 450 🐟', '', state.shields >= 2)}
 <p>锻造嘴替 · 500 🐟，后续命中 +20 🐟</p>
 ${Object.values(state.cards)
   .map((c, i) =>
     c.tier === 3 && !c.forged ? btn('forge' + i, '锻造 ' + esc(c.en)) : '',
   )
   .join('')}</details>
 ${btn('clear', '清空本机存档')}`
    $('dialog input').oninput = cards
    cards()
  }
  function cards() {
    const q = $('dialog input').value.toLowerCase()
    $('#cards').innerHTML =
      Object.values(state.cards)
        .map((c, i) =>
          [c.slug, c.en, c.zh].join(' ').toLowerCase().includes(q)
            ? btn(
                'play' + i,
                `▶ 原声 · ${c.forged ? '🥇 金牌' : ['', '🥉 听过', '🥈 接住', '🥇 嘴替'][c.tier]} · ${esc(c.slug)}<strong>${esc(c.en)}</strong>${esc(c.zh)}`,
              ) + btn('speak' + i, '🔊 朗读')
            : '',
        )
        .join('') || '<p>听对一句，就能收藏原声。</p>'
  }
  dialog.onclick = async (e) => {
    const a = e.target.closest('button')?.dataset.act
    if (!a) return
    // Every Vault action invalidates pending clip loads, including a flip or rating.
    version++
    if (a === 'close') return dialog.close()
    if (a === 'review' || a === 'library') {
      gate.stop()
      stopSpeak()
      review = a === 'review'
      revealed = false
      return draw()
    }
    if (a === 'flip') {
      revealed = true
      return draw()
    }
    if (a.startsWith('rate')) {
      const result = reviewCard(current.key, Number(a.slice(4)))
      gate.stop()
      stopSpeak()
      fx.scoreTick()
      revealed = false
      draw()
      if (result) {
        if ($('.balance')) $('.balance').textContent = state.fish
        $('#pet')?.dispatchEvent(new Event('pet-refresh'))
        toast('+' + result.fishAwarded + ' 🐟 · ' + result.intervalLabel + '后再见')
      }
      return
    }
    if (a.startsWith('speak')) {
      gate.stop()
      return speak(Object.values(state.cards)[Number(a.slice(5))].en)
    }
    if (a === 'clear') {
      if (confirm('清除本机新旧存档？')) {
        gate.stop()
        clear()
        fx.configure(state)
        draw()
      }
      return
    }
    const k = Object.keys(state.cards)[Number(a.slice(5))]
    if (a.startsWith('play')) {
      stopSpeak()
      const c = Object.values(state.cards)[Number(a.slice(4))],
        token = version
      gate.stop()
      gate.drawerOpen(false)
      try {
        const { pack, cue } = await cardAudio(c)
        if (token !== version || !dialog.open) return
        gate.play(gate.audioSrc(pack), cue, { onError: toast })
      } catch {
        if (token === version && dialog.open) toast('旧版收藏 · 暂无对应原声')
      }
      return
    }
    if (!buy(a.startsWith('forge') ? 'forge' : a, k))
      return toast('已结算鱼干不足')
    fx.configure(state)
    fx.chipClink()
    draw()
    $('dialog details').open = true
  }
  draw()
}
function highlight(text, phrase) {
  const index = text.toLowerCase().indexOf(phrase.toLowerCase())
  if (!phrase || index < 0) return esc(text)
  const end = index + phrase.length
  return (
    esc(text.slice(0, index)) +
    '<mark>' +
    esc(text.slice(index, end)) +
    '</mark>' +
    esc(text.slice(end))
  )
}
function summary(r, msg, last) {
  const teaser = '▶ 偷听下期 4 秒原声预告'
  const rank =
    r.hits === r.total
      ? 'S'
      : r.hits >= r.total * 0.8
        ? 'A'
        : r.hits >= r.total * 0.5
          ? 'B'
          : 'C'
  const line = `海鸥夜班 ${slug.toUpperCase()} · ${modes[mode]} · ${rank} 级，听对 ${r.hits}/${r.total} 段，赚了 ${r.bank} 🐟`
  const phrase = ep.v2.pairs[r.draws.at(-1).pairId].windows[r.draws.at(-1).side]
  fx.rankReveal(rank)
  app.className = ''
  app.innerHTML = `<header>${btn('home', '← 游乐场')}<small>SHIFT REPORT</small></header><section><div><small>${r.practice ? '排练结束' : '下班打卡'}</small><h1>${rank} 级 · +${r.bank} 🐟</h1><p>${esc(line)}</p><article>${highlight(last?.text || phrase, phrase)}</article><p>老板正在输入… 电台已下班。<br>${msg}</p></div><div class="console">
 ${btn('again', '再接一班', 'primary') + btn('copy', '复制一句话战绩') + btn('png', '导出海报 PNG')}
 <a href="${esc(ep.notesHtml)}" target="_blank" rel="noopener">读本期讲义 ↗</a>
 ${btn('echo', '▶ 原声跟读')}
 ${btn('preview', teaser)}</div></section>`
  document.onkeydown = (e) => {
    if (
      e.code === 'Space' &&
      !e.repeat &&
      !e.target.matches('input,textarea,[contenteditable]')
    ) {
      e.preventDefault()
      app.querySelector('[data-act="echo"]').click()
    }
  }
  const preview = app.querySelector('[data-act="preview"]')
  const resetPreview = () => {
    preview.textContent = teaser
  }
  app.onclick = async (e) => {
    const a = e.target.closest('button')?.dataset.act
    if (!a) return
    const token = ++version
    gate.stop()
    resetPreview()
    if (a === 'home') hub()
    if (a === 'again') game(ep, mode, false, hub, summary)
    if (a === 'echo') gate.play(gate.audioSrc(ep), last, { onError: toast })
    if (a === 'copy')
      try {
        await navigator.clipboard.writeText(line)
        toast('已复制战绩')
      } catch {
        toast('请选中战绩文字复制')
      }
    if (a === 'png') {
      const canvas = document.createElement('canvas')
      canvas.width = 1080
      canvas.height = 720
      const ctx = canvas.getContext('2d')
      ctx.fillStyle = '#10273b'
      ctx.fillRect(0, 0, 1080, 720)
      ctx.strokeStyle = '#ffc65a'
      ctx.lineWidth = 12
      ctx.strokeRect(30, 30, 1020, 660)
      const print = (t, y, size, color) => {
        ctx.fillStyle = color
        ctx.font = '900 ' + size + 'px system-ui'
        ctx.fillText(t, 75, y, 930)
      }
      print('★ 海鸥夜班 / ' + slug.toUpperCase(), 125, 55, '#57ffee')
      print(ep.title, 210, 36, 'white')
      print(rank + ' 级！  +' + r.bank + ' 🐟', 385, 125, '#ffc65a')
      print('“ ' + phrase + ' ”', 515, 60, 'white')
      print(line, 620, 28, '#57ffee')
      const link = document.createElement('a')
      link.download = slug + '-night.png'
      link.href = canvas.toDataURL()
      link.click()
    }
    if (a === 'preview')
      try {
        const next = await load(
          episodes[episodes.findIndex((x) => x.slug === slug) - 1]?.slug,
        )
        if (token !== version) return
        const v = next.v2,
          c = v.clips[v.pairs[v.starter].clipIds[0]]
        gate.play(
          gate.audioSrc(next),
          { ...c, endSec: Math.min(c.endSec, c.startSec + 4) },
          {
            onPlaying() {
              preview.textContent =
                '🔊 正在偷听 ' + next.slug.toUpperCase() + ' 4 秒预告…'
            },
            onComplete: resetPreview,
            onError(message) {
              resetPreview()
              toast(message)
            },
          },
        )
      } catch {
        if (token === version) toast('下期电波还在路上')
      }
  }
}
initCloudSync((status) => {
  Object.assign(serverStatus, status)
  if (
    'llmReady' in status &&
    app.classList.contains('hub') &&
    !dialog.open &&
    $('#pet')
  )
    hub()
  const sync = $('#sync')
  if (sync) sync.textContent = syncLabel()
  const badge = $('.mode-badge')
  if (badge && serverStatus.online && serverStatus.llmReady)
    badge.textContent = '⚡ DeepSeek 实时AI对线'
})
boot()
