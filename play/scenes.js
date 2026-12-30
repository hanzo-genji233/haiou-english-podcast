import * as gate from './audio-gate.js'
import * as fx from './sfx.js'
import { recordAnswer, state, save, settle, hit, eligible } from './store.js'
export const modes = {
  rush: '今晚值班',
  switch: '串线总机',
  court: '剪刀手公关部',
  stealth: '末班电梯：老板还在吗？',
}
export const esc = (s) =>
  String(s ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
export const btn = (action, label, cls = '', disabled = false) =>
  `<button data-act="${action}" class="${cls}" ${disabled ? 'disabled' : ''}>${label}</button>`
const courtWins = [
  '公关机器人当场抽出《本人仅负责标点》免责声明，法官顺手把它垫在了桌脚下。',
  '庭审速记员憋笑憋到敲错回车，对手的律师函当场卡在打印机里。',
  '对方静音三秒假装信号不好，陪审团海鸥集体举起满分牌。',
]
const courtLosses = [
  '公关反手甩出免责小字，这一锤咱先记在小本本上。',
  '对手笑眯眯擦了擦领带——下轮听清原声再撕回去。',
]
const bit = () => Math.floor(Math.random() * 2)
const pick = (list) => list[Math.floor(Math.random() * list.length)]
const pair = (a, b) => `<div class="pair">${a}${b}</div>`
export function stage(scene, overlay = '') {
  return `<div class="stage ${scene}">${scene === 'switch' ? '<img alt="" src="play/assets/seagull-operator.png">' : ''}${overlay}</div>`
}
export function game(ep, mode, practice, exit, summary, revenge = false) {
  const app = document.querySelector('main'),
    v = ep.v2,
    op = ep.court.opponent
  const r = {
    id: Date.now() + '-' + Math.random(),
    slug: ep.slug,
    rev: v.rev,
    mode,
    practice,
    revenge,
    hits: 0,
    golds: 0,
    bank: 0,
    combo: 0,
    hp: [30, 30],
    clerk: true,
    stamps: 0,
    wonSwitch: false,
    total: 0,
    used: [],
  }
  const pool = mode === 'rush' ? ['switch', 'court', 'stealth'] : [mode]
  let phase,
    d,
    sw,
    court,
    lift,
    early,
    error,
    delay,
    clock,
    last,
    edit,
    protectedPage,
    wrong,
    near,
    report,
    finished,
    oldCombo,
    won
  const current = () => r.draws[r.index]
  const ticket = (x) => v.pairs[x.pairId]
  const clip = (x) => v.clips[ticket(x).clipIds[x.side]]
  const checkpoint = () => {
    if (!practice) {
      state.run = r
      save()
    }
  }
  function leave() {
    clearInterval(clock)
    gate.stop()
    app.onclick = null
    document.onkeydown = null
  }
  function restart(training, bonus = false) {
    leave()
    settle(r)
    game(ep, mode, training, exit, summary, bonus)
  }
  function nextScene() {
    if (!pool.length) {
      leave()
      summary(r, settle(r, true), clip(r.draws.at(-1)))
      return
    }
    r.scene = pool.shift()
    sw = r.scene === 'switch'
    court = r.scene === 'court'
    lift = r.scene === 'stealth'
    r.round = 0
    round()
  }
  // Draw the panel independently of the audio. Only Court needs disjoint cues.
  function round() {
    r.round++
    r.index = 0
    r.stake = 0
    protectedPage = -1
    edit = 0
    near = false
    wrong = null
    error = ''
    let ids = v[r.scene]
    if (lift) {
      const short = ids.filter((id) =>
        v.pairs[id].clipIds.every(
          (c) => v.clips[c].endSec - v.clips[c].startSec <= 5,
        ),
      )
      if (short.length >= 3) ids = short
    }
    const cues = (id) => v.pairs[id].clipIds.flatMap((c) => v.clips[c].cueIds)
    const disjoint = (a, b) =>
      a !== b && !cues(a).some((c) => cues(b).includes(c))
    const chosen = []
    for (let i = 0; i < (sw ? 1 : lift ? 3 : 2); i++) {
      let options = ids.filter((id) =>
        court
          ? i
            ? disjoint(chosen[0], id)
            : ids.some((b) => disjoint(id, b))
          : !chosen.includes(id),
      )
      const fresh = options.filter((id) => !r.used.includes(id))
      if (fresh.length) options = fresh
      const due =
        !practice &&
        !r.total &&
        !i &&
        Object.values(state.cards).find(
          (c) =>
            c.slug === ep.slug && eligible(c) && options.includes(c.pairId),
        )
      const id = due?.pairId || pick(options)
      chosen.push(id)
      r.used.push(id)
    }
    if (sw) chosen.push(chosen[0])
    const left = bit()
    r.draws = chosen.map((pairId) => ({
      pairId,
      side: bit(),
      shown: sw ? left : bit(),
      choice: null,
      replays: 0,
      ms: 0,
    }))
    checkpoint()
    if (sw && r.round === 2) {
      phase = 'preview'
      last = gate.clockNow()
      delay = 2000
      render()
    } else begin()
  }
  function begin() {
    d = current()
    early = false
    error = ''
    if (lift) {
      phase = 'flash'
      last = gate.clockNow()
      delay = 1200
      fx.doorSlide()
      render()
    } else listen()
  }
  function listen() {
    early = false
    error = ''
    if (practice) {
      phase = 'answer'
      render()
      return
    }
    phase = 'tuning'
    render()
    if (r.draws[r.index + 1])
      gate.prefetch(gate.audioSrc(ep), clip(r.draws[r.index + 1]))
    gate.play(gate.audioSrc(ep), clip(d), {
      first: !d.replays && !lift,
      rate: 1,
      onPlaying() {
        phase = 'listen'
        error = ''
        render()
      },
      onWaiting() {
        phase = 'tuning'
        render()
      },
      onSlowBuffer() {
        error = '缓冲中…'
        render()
      },
      onError(msg) {
        error = msg
        phase = 'tuning'
        render()
      },
      onEarlyUnlock() {
        early = true
        render()
      },
      onComplete() {
        gate.resolve()
        if (d.early || (!lift && d.choice !== null)) return submit()
        phase = 'answer'
        last = gate.clockNow()
        if (lift && !d.replays) fx.heartbeat()
        render()
      },
    })
  }
  function submit() {
    d.factor = d.early
      ? 1.4
      : lift
        ? d.ms < 1800
          ? 1.3
          : 1
        : 1 +
          0.25 *
            Math.max(0, 1 - Math.max(0, d.ms - 300) / 8000) *
            (d.replays >= 2 ? 0.8 : 1)
    if (++r.index < r.draws.length) {
      checkpoint()
      begin()
    } else if (lift) judge()
    else {
      phase = 'confirm'
      edit = r.draws.findIndex((x) => !x.early)
      render()
    }
  }
  // The verdict is final before redemption. Protected evidence is revealed but unpaid.
  function judge() {
    gate.stop()
    if (court) fx.gavel()
    const active = r.draws.filter((_, i) => i !== protectedPage)
    wrong = active.find((x) => x.choice !== x.side)
    won = !wrong
    if (protectedPage >= 0) r.clerk = false
    if (court) r.hp[won ? 1 : 0] -= 10
    if (sw && won) r.wonSwitch = true
    if (lift && won && !practice) r.stamps++
    finished = sw ? r.round === 2 : court ? r.hp.includes(0) : true
    near =
      !practice &&
      (court
        ? r.hp[0] === 0 && r.hp[1] === 10
        : active.filter((x) => x.side === x.choice).length ===
          active.length - 1)
    report = []
    oldCombo = r.combo
    for (const x of active) {
      r.total++
      if (!practice) recordAnswer(x.choice === x.side)
      if (x.choice === x.side) {
        if (++r.combo === 3 && !practice) fx.feverChime()

        if (practice) r.hits++
        else {
          const reward = hit(r, v, x, won)
          x.reward = reward.amount
          if (reward.comeback)
            report.push(
              '趁热打铁 ×1.5 · 昨天让你栽跟头的那句原声，今天耳朵 1 秒锁死——这笔旧账连本带利收回。',
            )
        }
      } else {
        if (x === wrong) oldCombo = r.combo
        r.combo = 0
      }
    }
    if (!practice) {
      if (r.stake) {
        r.bank += won ? r.stake : 40 - r.stake
        report.push(
          won
            ? '半仓押中 +' + r.stake + ' 🐟'
            : '打印机吐出一米长纸条：‘您前面还有 1 位您自己’——押金飞了，但这 40 🐟 精神损失费请收好。',
        )
      }
      if (lift) {
        if (won) {
          r.bank += 150
          report.push('下班章 ×' + r.stamps + ' · +150 🐟')
        } else if (r.round === 2) {
          r.bank += 40 - 150
          r.stamps = 0
          report.push('章飞了，保底 +40 🐟')
        }
      }
    }
    if (sw && near)
      report.push(
        r.draws[0] === wrong
          ? '二号线救回来了，一号线把老板接进了智能烤肉店——就差一根线，不服立刻复仇？'
          : '一号线救回来了，二号线把老板接进了智能烤肉店——就差一根线，不服立刻复仇？',
      )
    if (court) {
      const lines = won ? courtWins : courtLosses
      report.push(
        near
          ? '还差一槌，公关已经在收拾纸箱了'
          : lines[(r.round - 1) % lines.length],
      )
    }
    if (lift)
      report.push(
        won && active.some((x) => x.factor === 1.3) && !practice
          ? '门缝合拢前 0.2 秒溜进电梯！老板那句‘简单同步一下’被精准夹在门外。'
          : won
            ? '下班成功！'
            : '电梯楼层突然跳回了周一。',
      )
    if (!won) fx.comedyFail()
    if (near) fx.heartbeat()
    phase = 'result'
    checkpoint()
    render()
  }
  function wash() {
    phase = 'slow'
    error = ''
    render()
    gate.play(gate.audioSrc(ep), clip(wrong), {
      rate: 0.85,
      onComplete() {
        phase = 'wash'
        delay = 4000
        last = gate.clockNow()
        render()
      },
      onError(msg) {
        error = msg
        render()
      },
      onSlowBuffer() {
        error = '缓冲中…'
        render()
      },
      onPlaying() {
        error = ''
        render()
      },
    })
  }
  function redeem(side) {
    if (phase !== 'wash') return
    if (side === wrong.side) {
      r.bank += 40
      r.combo = Math.max(0, oldCombo - 1)
      report.push('洗白成功 +40 🐟')
      fx.chipClink()
    } else {
      r.combo = 0
      report.push('洗白结束 · 原判不变')
    }
    wrong = null
    phase = 'result'
    checkpoint()
    render()
  }
  function panel() {
    const x =
      phase === 'confirm' || phase === 'preview' || phase === 'stake'
        ? r.draws[Math.max(0, edit)]
        : d
    const p = ticket(x),
      locked = phase === 'confirm',
      playing = phase === 'listen',
      answer = phase === 'answer'
    const disabled = !(playing || answer || locked) || x.early || gate.waiting
    let body = ''
    if (sw) {
      const hideOptions = sw && playing && !practice && !x.early
      const jack = (i) => {
        const side = x.shown ^ i
        const label = hideOptions ? '🎧 先盲听原声…' : esc(p.windows[side])
        return btn(
          'pick' + i,
          `<small>JACK 0${i + 1}</small>${label}<span class="slots">${r.draws.map((a, j) => `<i class="${a.choice === side ? 'lit' + j : ''}"></i>`).join('')}</span>`,
          x.choice === side ? 'jack on' : 'jack',
          disabled || hideOptions,
        )
      }
      body =
        pair(jack(0), jack(1)) +
        `<svg class="wires" viewBox="0 0 100 20" preserveAspectRatio="none">${r.draws
          .map((a, j) => {
            const start = j ? 75 : 25,
              end = (a.choice === a.shown ? 25 : 75) + (j ? 4 : -4)
            return a.choice === null
              ? ''
              : `<path d="M${start} 20 C${start} 4 ${end} 16 ${end} 0" stroke="${j ? '#ff947a' : '#57ffef'}"/>`
          })
          .join('')}</svg>` +
        pair(
          ...r.draws.map((a, j) =>
            btn(
              'edit' + j,
              '☎ ' + (j + 1) + ' 号线' + (a.early ? ' 🔒' : ''),
              (locked ? edit : r.index) === j ? 'on' : '',
              !locked || a.early,
            ),
          ),
        )
      if (phase === 'preview')
        return body + '<p>下一轮工单 · 先看两秒，再决定要不要加注。</p>'
      if (phase === 'stake')
        return (
          body +
          pair(
            btn('bet', '半仓押注 ' + Math.floor(r.bank / 2) + ' 🐟', 'primary'),
            btn('skip', '稳稳接线'),
          ) +
          '全对赢押额，失手扣押额返 40 🐟'
        )
    } else if (court) {
      const stepTip = locked
        ? '复核阶段：可点 Ⅰ / Ⅱ 改判，再点「落槌」扣对方血；也能用「书记员保一页」免除一次失误。'
        : `第 ${r.index + 1}/2 页：听原声核对这句「印刷摘录」是否与原声一字不差。`
      body =
        `<article>证物 ${x === r.draws[0] ? 'Ⅰ' : 'Ⅱ'} · 印刷摘录<strong>${esc(p.windows[x.shown])}</strong><br><small>${stepTip}</small></article>` +
        pair(
          btn(
            'pick0',
            'Q 放行（与原声一致）',
            x.choice === x.shown ? 'on' : '',
            disabled,
          ),
          btn(
            'pick1',
            'E 撕页（被篡改造假）',
            x.choice === 1 - x.shown ? 'on' : '',
            disabled,
          ),
        )
      if (locked) {
        body += pair(
          ...r.draws.map((a, i) =>
            btn(
              'edit' + i,
              (i ? 'Ⅱ ' : 'Ⅰ ') + (a.choice === a.shown ? '放行' : '撕页'),
              edit === i ? 'on' : '',
              a.early,
            ),
          ),
        )
        body += btn(
          'clerk',
          r.clerk
            ? '🛡 书记员保一页（免错不计分）· ' + ['未选', 'Ⅰ', 'Ⅱ'][protectedPage + 1]
            : '书记员已下班',
          '',
          !r.clerk,
        )
      }
    } else {
      body =
        `<article class="${phase === 'flash' ? 'flash' : ''}">本门要录<strong>${esc(p.windows[x.shown])}</strong>放行 · ${esc(p.windows[1 - x.shown])}</article>` +
        pair(
          btn(
            'toggle',
            x.choice === x.shown ? '🔴 录下这句' : '🤫 放行跳过',
            x.choice === x.shown ? 'on' : '',
            disabled,
          ),
          btn('submit', '确认关门', 'primary', !answer),
        )
    }
    if (locked)
      return body + btn('judge', sw ? '合闸通电 ↵' : '落槌！ ↵', 'primary')
    return (
      body +
      (practice
        ? `<p>${esc(clip(x).text)}</p>`
        : `<div id="signal">${error ? esc(error) : phase === 'flash' ? '目标闪标' : playing ? (x.early ? '已截胡 ×1.4 · 原声继续' : '● 原声播送中 · 可预选') : answer ? '听完了，请选择' : '正在接通…'}</div><progress max="1" value="1"></progress>` +
          (error
            ? pair(btn('retry', '▶ 重试'), btn('train', '无耳机排练'))
            : answer
              ? btn(
                  'replay',
                  '↻ 重听 · ' + (x.replays ? '速度增量保留 80%' : '首次免费'),
                )
              : !lift
                ? btn(
                    'early',
                    x.early ? '已锁定' : '提前截胡 ×1.4',
                    '',
                    !early || disabled || x.choice === null,
                  )
                : ''))
    )
  }
  function result() {
    const retry = near
      ? btn('revenge', '就差一嘴！立刻复仇 +25% 🐟', 'amber')
      : ''
    if (phase !== 'result') {
      const options = ticket(wrong).windows
      return (
        '<h2>洗白 · 找到刚才的原声</h2>' +
        retry +
        (phase === 'slow'
          ? error
            ? esc(error) + btn('wash', '▶ 重试') + btn('train', '无耳机排练')
            : '0.85× 完整回放中…'
          : '<progress max="4000" value="4000"></progress>' +
            pair(
              ...[1, 0].map((i) =>
                btn('wash' + i, esc(options[wrong.shown ^ i])),
              ),
            )) +
        btn('cancel', '跳过洗白')
      )
    }
    let status = won ? '全线通过' : '线路事故'
    if (sw && finished) {
      status = r.wonSwitch ? '总机过关' : '总机掉线'
      if (!won && r.stake)
        status = r.wonSwitch ? '半仓翻车 · 总机险过' : '半仓翻车 · 总机掉线'
    }
    if (court) {
      status = won ? '证词有效 · 公关 -10 HP' : '公关反扑 · 我方 -10 HP'
      if (finished) status = r.hp[1] ? '败诉' : '胜诉'
    }
    return (
      '<h2>' +
      status +
      '</h2>' +
      retry +
      r.draws
        .map((x, i) => {
          const windows = ticket(x).windows
          const printed = court ? x.shown : x.choice
          const tag =
            i === protectedPage ? '🛡 已保护' : x.side === x.choice ? '✓' : '✕'
          const label = court ? (printed === x.side ? '一致' : '造假') : ''
          const diff =
            printed === x.side
              ? ''
              : '<del>' + esc(windows[printed]) + '</del> → '
          const bonus = x.reward ? '+' + x.reward + ' 🐟' : ''
          const fullClip = clip(x)
          const noteId = ticket(x).noteIds?.[x.side]
          const noteZh = noteId ? v.notes?.[noteId]?.zh || '' : ''
          const meaning = noteZh ? `<div class="hint">💡 ${esc(noteZh)}</div>` : ''
          const sentence = fullClip?.text ? `<div class="hint">🎧 ${esc(fullClip.text)}</div>` : ''
          return `<div class="diff">${i + 1} · ${tag} ${label} ${bonus} ${diff}<b>${esc(windows[x.side])}</b>${sentence}${meaning}</div>`
        })
        .join('') +
      report.map((t) => `<div class="paper">${t}</div>`).join('') +
      (wrong && !practice
        ? btn('wash', '洗白 · 0.85× 重听后 4 秒 +40 🐟')
        : '') +
      (lift && won && r.round === 1 && !practice
        ? btn('push', '再闯一层拿双章，失守保底 +40 🐟')
        : '') +
      btn(
        'next',
        finished
          ? pool.length
            ? '下一站 · ' + modes[pool[0]]
            : '收工看战绩'
          : '下一轮',
        'primary',
      )
    )
  }
  function render() {
    const over = ['result', 'slow', 'wash'].includes(phase)
    const hp = (name, i) =>
      `<div>${name} · ${r.hp[i]} HP<div class="bar"><i style="width:${r.hp[i] / 0.3}%"></i></div></div>`
    const overlay = court
      ? `<div class="op">${esc(op.avatarEmoji)} ${esc(op.name)}<br>${esc(op.role)}</div>${r.round === 1 && !over && op.openingLine ? '<q>' + esc(op.openingLine) + '</q>' : ''}` +
        (over
          ? `<svg class="cut" viewBox="0 0 100 50"><path d="M5 45L95 5"/><text x="8" y="40">✂</text></svg><b class="stamp">${won ? '驳回' : '抗议'}</b>`
          : '')
      : lift
        ? '<div class="boss"></div><div class="doors"></div>'
        : ''
    app.className = r.combo >= 3 && !practice ? 'fever' : ''
    app.innerHTML = `<header>${btn('home', '← 游乐场')}<b>${practice ? '排练 · 不计分' : (r.combo >= 3 ? '🔥 加急热线 FEVER' : '连击 ' + r.combo) + ' · ' + r.bank + ' 🐟'}</b>${btn('train', practice ? '回到直播' : '无耳机排练')}</header>
 <section><div>${stage(r.scene, overlay)}
 ${court ? pair(hp('我方', 0), hp('公关', 1)) : ''}
 <small>${ep.slug.toUpperCase()} / ${lift ? r.round + ' F · 门 ' + Math.min(3, r.index + 1) + '/3' : 'ROUND 0' + r.round}</small>
 <h2>${modes[r.scene]}</h2>
 <div class="hint">${sw ? '① 先盲听整句抓连读 → ② 播完再选正确插孔，通电前可点线路改插 → ③ 结算页查看完整原句和中文释义。' + (r.round === 1 ? '（首轮免扣）' : '') : court ? '玩法：① 听原声对照右侧「印刷摘录」 → ② 一致点【放行】，被篡改点【撕页】 → ③ 两页判完点【落槌】扣对方血（30 HP 清零即胜诉）。' : '按 F 切换录放，听完确认 · 三门全对赢章'}</div></div>
 <div class="console">${over ? result() : panel()}</div></section>`
  }
  function action(a) {
    if (
      gate.paused() ||
      (gate.waiting &&
        !['retry', 'train', 'home', 'cancel', 'revenge', 'wash'].includes(a))
    )
      return
    if (a === 'home') {
      leave()
      settle(r)
      exit()
    }
    if (a === 'train') restart(!practice)
    if (a === 'revenge') restart(false, true)
    if (a === 'next') {
      if (wrong) r.combo = 0
      if (finished) nextScene()
      else round()
    }
    if (a === 'push') round()
    if (a === 'wash') wash()
    if (a === 'cancel') {
      gate.stop()
      r.combo = 0
      checkpoint()
      wrong = null
      phase = 'result'
      render()
    }
    if (a === 'wash0' || a === 'wash1') redeem(wrong.shown ^ Number(a.at(-1)))
    if (a === 'bet' || a === 'skip') {
      if (a === 'bet') {
        r.stake = Math.floor(r.bank / 2)
        fx.chipClink()
      }
      checkpoint()
      begin()
    }
    if (a === 'clerk') {
      protectedPage = ((protectedPage + 2) % 3) - 1
      render()
    }
    if (a === 'judge') judge()
    if (a === 'retry') listen()
    if (a === 'replay') {
      d.replays++
      listen()
    }
    if (a === 'early') {
      d.early = true
      render()
    }
    if (a.startsWith('edit')) {
      edit = Number(a.at(-1))
      render()
    }
    if (a === 'toggle') {
      d.choice = d.choice === d.shown ? 1 - d.shown : d.shown
      fx.click()
      render()
    }
    if (a === 'submit') {
      d.choice ??= 1 - d.shown
      submit()
    }
    if (a.startsWith('pick')) {
      const x = phase === 'confirm' ? r.draws[edit] : d
      x.choice = x.shown ^ Number(a.at(-1))
      fx.plugSnap()
      if (phase === 'answer') submit()
      else render()
    }
  }
  app.onclick = (e) => {
    const b = e.target.closest('button:enabled')
    if (b) action(b.dataset.act)
  }
  document.onkeydown = (e) => {
    if (e.repeat || e.altKey || e.metaKey || e.ctrlKey) return
    if (e.code === 'Space' || e.key === ' ') {
      if (['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName))
        return
      e.preventDefault()
      app
        .querySelector(
          '[data-act="replay"]:enabled, [data-act="retry"]:enabled',
        )
        ?.click()
      return
    }
    const a = {
      1: sw && 'pick0',
      2: sw && 'pick1',
      q: court && 'pick0',
      e: court && 'pick1',
      f: lift && 'toggle',
      enter:
        phase === 'confirm'
          ? 'judge'
          : lift && phase === 'answer'
            ? 'submit'
            : null,
    }[e.key.toLowerCase()]
    if (a) {
      e.preventDefault()
      app.querySelector('[data-act="' + a + '"]:enabled')?.click()
    }
  }
  last = gate.clockNow()
  clock = setInterval(() => {
    const now = gate.clockNow(),
      dt = now - last
    last = now
    if (gate.paused() || gate.waiting || document.hidden) return
    if (['flash', 'preview', 'wash'].includes(phase)) {
      delay -= dt
      if (phase === 'wash')
        app.querySelector('progress').value = Math.max(0, delay)
      if (delay <= 0) {
        if (phase === 'flash') listen()
        else if (phase === 'wash') redeem(-1)
        else if (r.bank >= 40) {
          phase = 'stake'
          render()
        } else begin()
      }
    } else if (phase === 'answer' && !practice) {
      d.ms += dt
      const status = app.querySelector('#signal')
      if (lift) {
        status.textContent =
          d.ms < 1800
            ? '♥ 黄金心跳 ×1.3'
            : d.ms < 4200
              ? '理解保护 · 不扣分'
              : '门已停稳 · 不限时'
        const doors = app.querySelector('.doors')
        doors.style.setProperty(
          '--close',
          42.5 * Math.min(1, d.ms / 1800) + '%',
        )
        doors.classList.toggle('shake', d.ms >= 1800 && d.ms < 4200)
        app.querySelector('.boss').style.transform =
          'scale(' + (1 + Math.min(1, d.ms / 4200) * 0.4) + ')'
      } else
        status.textContent =
          d.ms < 300
            ? '原声结束'
            : d.ms < 8300
              ? '速度奖励 · ' + ((8300 - d.ms) / 1000).toFixed(1) + ' 秒'
              : '不限时 · 底薪保留'
      app.querySelector('progress').value = Math.max(
        0,
        lift ? 1 - d.ms / 4200 : 1 - (d.ms - 300) / 8000,
      )
    }
  }, 32)
  nextScene()
}
