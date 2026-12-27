import * as gate from './audio-gate.js'
import * as fx from './sfx.js'
import { btn, esc } from './scenes.js'
import {
  recordDebateWin,
  checkAchievements,
  upsertCard,
  normalize,
} from './store.js'
import { HAS_API, apiUrl, speak, stopSpeak } from './tts.js'
const portraits = {
  smug: '😏',
  nervous: '😬',
  sweating: '😰',
  shocked: '😱',
  defeated: '🏳️',
}
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
export async function debate(slug, onHome, onToast, onVault, serverStatus) {
  const app = document.querySelector('main'),
    loading = app.firstChild
  const { scenarios } = await fetch('play-data/debate-data.json').then((r) =>
    r.json(),
  )
  if (loading && !loading.isConnected) return
  app.className = 'trial'
  const ids = Object.keys(scenarios).sort().reverse()
  let ep,
    s,
    score,
    log,
    used,
    mood,
    turns,
    busy,
    mic,
    request
  const isLive = () => HAS_API && serverStatus?.online && serverStatus?.llmReady
  function stopMic() {
    if (mic) {
      mic.onresult = null
      mic.abort()
      mic = null
    }
  }
  function stop() {
    stopMic()
    gate.stop()
    stopSpeak()
    request?.abort()
    request = null
  }
  function start(id) {
    stop()
    ep = id
    s = scenarios[id]
    score = turns = 0
    used = new Set()
    mood = 'smug'
    busy = false
    log = [{ role: 'opponent', text: s.openingLine, zh: s.openingZh }]
    draw()
    window.scrollTo(0, 0)
  }
  function clip(i) {
    return (
      s.ammoClips.find(
        (c) => normalize(c.phrase) === normalize(s.missionPhrases[i]),
      ) || s.ammoClips[i]
    )
  }
  function draw() {
    const live = isLive()
    app.innerHTML = `<header>${btn('home', '← 游乐场')}<small class="mode-badge">${live ? '⚡ DeepSeek 实时AI对线' : '📻 离线街机剧本模式'}</small>${btn('vault', '📖 偷师本')}</header>
 <div class="strip">${ids.map((id) => btn(id, id.toUpperCase(), id === ep ? 'primary' : '')).join('')}</div>
 <div class="case"><span class="portrait">${portraits[mood] || '😏'}</span><h2>${esc(s.title)}</h2>${esc(s.setting)}<p>${esc(s.playerRole)} vs ${esc(s.opponentName)} · ${esc(s.opponentRole)}</p><b>说服度 ${score}%</b><progress value="${score}" max="100"></progress></div>
 <h3>王牌弹药表达卡</h3><div class="ammo">${s.missionPhrases.map((p, i) => `<div><b>${esc(p)} ${used.has(p) ? '✓ 已用' : ''}</b><div class="chips">${btn('hear' + i, '▶ 原声')}${btn('fill' + i, '⚡ 填入起手式', '', busy || score >= 100)}</div></div>`).join('')}</div>
 <div class="log" aria-live="polite">${log.map((l, i) => `<div class="${l.role}">${l.role === 'opponent' ? btn('read' + i, '🔊 朗读') : ''}<b>${esc(l.text)}</b><p>${esc(l.zh)}</p>${l.coach ? `<div class="coach"><small>✨ 更地道怼法 · ${esc(l.reason)}</small><p>${esc(l.coach)}</p>${esc(l.tip)}<div class="chips">${btn('talk' + i, '🔊 朗读')}${btn('save' + i, '📌 存入偷师本')}</div></div>` : ''}</div>`).join('')}</div>
 ${score >= 100 ? `<h2>🏆 胜诉！+80 🐟</h2><div class="chips">${btn('retry', '重试')}${btn('next', '下一案', 'primary')}</div>` : `<textarea maxlength="600" rows="2" placeholder="用英文反驳…  Ctrl / ⌘ + Enter" ${busy ? 'disabled' : ''}></textarea><div class="chips"><span title="${Recognition ? '英语听写' : '浏览器不支持语音识别'}">${btn('mic', '🎙️ 语音输入', '', !Recognition || busy)}</span>${btn('send', busy ? '对方思考中…' : '⚡ 提交反驳', 'primary', busy)}</div>`}`
    const box = app.querySelector('.log')
    box.scrollTop = box.scrollHeight
    const input = app.querySelector('textarea')
    if (input)
      input.onkeydown = (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
          e.preventDefault()
          send()
        }
      }
  }
  function dictate(button) {
    if (mic) {
      stopMic()
      button.textContent = '🎙️ 语音输入'
      return
    }
    try {
      const r = (mic = new Recognition())
      r.lang = 'en-US'
      r.onresult = (e) => {
        app.querySelector('textarea').value = e.results[0][0].transcript
      }
      r.onerror = () => {
        if (mic === r) onToast('无法听写，请直接输入')
      }
      r.onend = () => {
        if (mic === r) mic = null
        button.textContent = '🎙️ 语音输入'
      }
      r.start()
      button.textContent = '停止听写'
    } catch {
      mic = null
      onToast('无法启动语音输入')
    }
  }
  async function send() {
    if (busy || score >= 100) return
    const userMessage = app.querySelector('textarea').value.trim()
    if (!/[a-z]{2}/i.test(userMessage)) return onToast('请用英文反驳')
    stop()
    busy = true
    const hits = s.missionPhrases.filter((p) =>
      (' ' + normalize(userMessage) + ' ').includes(' ' + normalize(p) + ' '),
    )
    const payload = {
      scenarioId: s.id,
      userMessage,
      history: log.slice(-10).map(({ role, text }) => ({ role, text })),
      currentPersuasion: score,
      usedPhrasesSoFar: [...used],
    }
    log.push({ role: 'user', text: userMessage })
    draw()
    let d
    if (isLive()) {
      const controller = (request = new AbortController()),
        timeout = setTimeout(() => controller.abort(), 28000)
      try {
        const r = await fetch(apiUrl('api/roleplay'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: controller.signal,
        })
        const body = await r.json().catch(() => null)
        if (request !== controller) return
        if (r.status === 400 || r.status === 429) {
          onToast(
            r.status === 429
              ? '操作太快啦，稍等片刻再反驳'
              : body?.error || '输入格式有误，请控制在 600 字符以内',
          )
          log.pop()
          busy = false
          draw()
          app.querySelector('textarea').value = userMessage
          return
        }
        const v = body?.data || body
        if (
          !r.ok ||
          body?.ok === false ||
          !v?.opponentReply ||
          !Number.isFinite(v.newPersuasion)
        )
          throw Error()
        d = v
      } catch {
        if (request !== controller) return
        onToast('AI 法官信号抖动，本回合暂用离线台词')
      } finally {
        clearTimeout(timeout)
        if (request === controller) request = null
      }
    }
    turns++
    if (!d) {
      const isCrit = hits.some((p) => !used.has(p)),
        delta = isCrit
          ? 34
          : hits.length
            ? 16
            : userMessage.split(/\s+/).length >= 7
              ? 14
              : 6
      const reply = s.offlineReplies[(turns - 1) % s.offlineReplies.length]
      d = {
        ...reply,
        opponentReply: reply.reply,
        opponentReplyZh: reply.zh,
        opponentMood: reply.mood,
        isCrit,
        newPersuasion: score + delta,
      }
    }
    const old = score
    score = Math.min(100, Math.max(0, d.newPersuasion))
    busy = false
    mood = score === 100 ? 'defeated' : d.opponentMood
    for (const p of hits.concat(d.usedPhrases || []))
      if (s.missionPhrases.includes(p)) used.add(p)
    log.push({
      role: 'opponent',
      text: d.opponentReply,
      zh: d.opponentReplyZh,
      coach: d.coachUpgrade,
      tip: d.coachTip,
      reason: d.critReason,
    })
    if (score === 100) {
      recordDebateWin(ep, turns)
      checkAchievements()
      fx.fanfare()
    }
    draw()
    if (d.isCrit) {
      fx.objection()
      fx.crit()
      const slash = document.createElement('div')
      slash.className = 'objection'
      slash.textContent = 'OBJECTION! 暴击 +' + (score - old) + '%'
      app.append(slash)
      setTimeout(() => slash.remove(), 1100)
      app.querySelector('.case').animate(
        [0, 6, -6, 5, -4, 0].map((x) => ({ transform: `translateX(${x}px)` })),
        360,
      )
    }
  }
  app.onclick = (e) => {
    const b = e.target.closest('button'),
      a = b?.dataset.act
    if (!a) return
    if (a === 'home') {
      stop()
      return onHome()
    }
    if (a === 'vault') {
      stopMic()
      stopSpeak()
      return onVault()
    }
    if (ids.includes(a)) return start(a)
    if (a === 'next') return start(ids[(ids.indexOf(ep) + 1) % ids.length])
    if (a === 'retry') return start(ep)
    if (a === 'send') return send()
    if (a === 'mic') return dictate(b)
    const i = Number(a.slice(4))
    if (a.startsWith('hear')) {
      stopSpeak()
      const c = clip(i)
      gate.play(
        c.audio,
        { startSec: c.start, endSec: c.end },
        { fallbackSrc: c.audioFallback, onError: onToast },
      )
    }
    if (a.startsWith('fill')) {
      const input = app.querySelector('textarea')
      input.value = s.starterChips[i]
      input.focus()
    }
    if (a.startsWith('read') || a.startsWith('talk')) {
      gate.stop()
      speak(a.startsWith('read') ? log[i].text : log[i].coach)
    }
    if (a.startsWith('save')) {
      upsertCard({ slug: ep, en: log[i].coach, zh: log[i].tip })
      onToast('已存入偷师本')
    }
  }
  start(scenarios[slug] ? slug : ids[0])
}
