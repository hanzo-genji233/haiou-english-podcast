import * as gate from './audio-gate.js'
import * as fx from './sfx.js'
import {
  state,
  recordConnectionWin,
  checkAchievements,
  upsertCard,
} from './store.js'
import { btn, esc } from './scenes.js'
const colors = { yellow: '🟨', green: '🟩', blue: '🟦', purple: '🟪' }
function shuffle(a) {
  a = [...a]
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[a[i], a[j]] = [a[j], a[i]]
  }
  return a
}
function random(pool) {
  const buckets = new Map()
  for (const c of pool) {
    if (!buckets.has(c.tag)) buckets.set(c.tag, new Map())
    buckets.get(c.tag).set(c.w.toLowerCase(), c)
  }
  const recent = (c) => /^ep0[89]$/.test(c.ep)
  const choices = shuffle(
    [...buckets.values()]
      .map((b) => shuffle(b.values()).sort((a, b) => recent(b) - recent(a)))
      .filter((b) => b.length >= 4),
  ).sort((a, b) => recent(b[0]) - recent(a[0]))
  const groups = [],
    used = new Set()
  for (const bucket of choices) {
    const cards = bucket.filter((c) => !used.has(c.w.toLowerCase())).slice(0, 4)
    if (cards.length < 4) continue
    cards.forEach((c) => used.add(c.w.toLowerCase()))
    groups.push({
      cards,
      title: cards[0].tag,
      desc: '同主题表达',
      color: Object.keys(colors)[groups.length],
    })
    if (groups.length === 4)
      return { groups, id: 'random', title: '无限随机局' }
  }
}
export async function connections(slug, onHome, onToast, onVault) {
  const app = document.querySelector('main'),
    loading = app.firstChild
  app.className = 'links-game'
  const { puzzles, randomPool } = await fetch(
    'play-data/connections-data.json',
  ).then((r) => r.json())
  if (loading && !loading.isConnected) return
  let index, puzzle, cards, layout, solved, selected, guesses, mistakes
  const group = (i) => puzzle.groups[Math.floor(i / 4)]
  function start(n) {
    gate.stop()
    index = n
    puzzle = puzzles[n] || random(randomPool)
    if (!puzzle) {
      onToast('随机词库暂时不足')
      return start(0)
    }
    cards = puzzle.groups.flatMap((g) => g.cards)
    layout = shuffle(cards.keys())
    solved = []
    selected = []
    guesses = new Map()
    mistakes = 0
    draw()
  }
  function banner(g) {
    return `<div class="group ${g.color}"><b>${esc(g.title)}</b> · ${esc(g.desc)}<div class="chips">${g.cards.map((c) => `<span>${esc(c.w)} · ${esc(c.zh)} ${btn('hear' + cards.indexOf(c), '▶')}${btn('save' + cards.indexOf(c), '+偷师本')}</span>`).join('')}</div></div>`
  }
  const grid = () => [...guesses.values()].join('\n')
  function draw() {
    const won = solved.length === 4,
      ended = won || mistakes === 4
    app.innerHTML = `<header>${btn('home', '← 游乐场')}<select aria-label="切换关卡">${[...puzzles, null].map((p, i) => `<option ${i === index ? 'selected' : ''}>${p ? '第 ' + (i + 1) + ' 关' : '🎲 无限随机局'}</option>`).join('')}</select><span>${'❤️'.repeat(4 - mistakes) || '💔'} · 🐟 <span class="balance">${state.fish}</span></span>${btn('vault', '📖 偷师本')}</header>
 <h2>${esc(puzzle.title)}</h2><p>找出四个有关联的词。点 ▶ 听原声。 ${esc(puzzle.epHint)}</p>
 ${solved.map(banner).join('')}
 ${
   ended
     ? `<h2>${won ? '🎉 全部连线！+' + (mistakes ? 60 : 80) + ' 🐟' : '剩余分组揭晓'}</h2>${puzzle.groups
         .filter((g) => !solved.includes(g))
         .map(banner)
         .join(
           '',
         )}<div class="chips">${won ? btn('copy', '📋 复制战绩网格') : btn('retry', '重试')}${btn('next', '下一关', 'primary')}${btn('random', '再来随机局')}</div><pre>${grid()}</pre>`
     : `<div class="tiles">${layout.map((i) => `<div class="word ${selected.includes(i) ? 'picked' : ''}">${btn('pick' + i, esc(cards[i].w) + '<br><small>' + esc(cards[i].zh) + '</small>')}${btn('hear' + i, '▶', 'sample')}</div>`).join('')}</div><div class="chips submit">${btn('shuffle', '🔀 洗牌')}${btn('clear', '清空选择')}${btn('submit', '提交分组', 'primary', selected.length !== 4)}</div>`
 }`
    app.querySelector('select').onchange = (e) => start(e.target.selectedIndex)
  }
  app.onclick = async (e) => {
    const a = e.target.closest('button')?.dataset.act
    if (!a) return
    if (a === 'home') return onHome()
    if (a === 'vault') return onVault()
    if (a === 'retry') return start(index)
    if (a === 'next') return start(index >= puzzles.length - 1 ? 0 : index + 1)
    if (a === 'random') return start(puzzles.length)
    if (a === 'copy') {
      try {
        await navigator.clipboard.writeText(grid())
        onToast('战绩已复制')
      } catch {
        onToast('请手动复制下方战绩')
      }
      return
    }
    const i = Number(a.slice(4)),
      c = cards[i]
    if (a.startsWith('hear')) {
      e.stopPropagation()
      return gate.play(
        c.audio,
        { startSec: c.start, endSec: c.end },
        { onError: onToast },
      )
    }
    if (a.startsWith('save')) {
      upsertCard({
        slug: c.ep,
        en: c.w,
        zh: c.zh,
        p: c.p,
        startSec: c.start,
        endSec: c.end,
      })
      return onToast('已存入偷师本')
    }
    if (a.startsWith('pick')) {
      if (selected.includes(i)) selected = selected.filter((x) => x !== i)
      else if (selected.length < 4) selected.push(i)
    }
    if (a === 'shuffle') layout = shuffle(layout)
    if (a === 'clear') selected = []
    if (a === 'submit' && selected.length === 4) {
      const key = [...selected].sort().join(',')
      if (guesses.has(key)) return onToast('这组试过了，换个组合！')
      guesses.set(key, selected.map((n) => colors[group(n).color]).join(''))
      const g = group(selected[0])
      if (selected.every((n) => group(n) === g)) {
        fx.tileLock(solved.length)
        solved.push(g)
        layout = layout.filter((n) => group(n) !== g)
        selected = []
        if (solved.length === 4) {
          fx.fanfare()
          recordConnectionWin(puzzle.id, mistakes)
          checkAchievements()
        }
      } else {
        mistakes++
        fx.wrong()
        onToast(
          puzzle.groups.some(
            (x) => selected.filter((n) => group(n) === x).length === 3,
          )
            ? '差 1 个！(One away!)'
            : '再想想，换个组合！',
        )
        if (mistakes < 4) {
          draw()
          app.querySelector('.tiles').animate(
            [0, -5, 5, -4, 4, 0].map((x) => ({
              transform: `translateX(${x}px)`,
            })),
            320,
          )
          return
        }
      }
    }
    draw()
  }
  const idx = puzzles.findIndex((p) =>
    (p.epHint || '').toLowerCase().includes(String(slug || '').toLowerCase()),
  )
  start(idx >= 0 ? idx : 0)
}
