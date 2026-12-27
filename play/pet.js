import {
  state,
  feedSeagull,
  seagullLevel,
  SEAGULL_THRESHOLDS,
  checkAchievements,
} from './store.js'
import { esc } from './scenes.js'
let data
function gull(level) {
  const accessory = [
    '',
    '<path fill="#a3e5eb" d="M22 59l14 7 8-9 12 9 9-10 14 5Q72 104 33 86Z"/>',
    '<path stroke="#ffbe38" stroke-width="5" d="M74 70l2-21m5 22 4-20m2 23 7-18"/><path fill="#ec533e" d="M70 64h23l-5 21H75Z"/>',
    '<path d="M37 32h42l-4 11H62l-4-8-5 8H41Z"/>',
    '<path fill="#ed5044" d="M44 56h14l-3 7 4 16-8 6-7-6 4-16Z"/><text x="64" y="77" font-size="30">🔨</text>',
    '<path fill="none" stroke-width="6" d="M30 37a22 24 0 0 1 44 0"/><rect x="24" y="33" width="13" height="20" rx="6"/><text x="62" y="78" font-size="29">🎙️</text>',
    '<circle cx="50" cy="50" r="45" fill="none" stroke="#ffcd60" stroke-dasharray="4 6"/><path d="M28 22Q13 3 53 4T76 22Z" fill="white"/><path d="M29 21h48q-8 12-47 5Z"/><text x="46" y="19" fill="gold">★</text>',
  ]
  return `<svg viewBox="0 0 100 100" fill="#102338" stroke="#102338" stroke-width="2"><path stroke="orange" stroke-width="5" d="M41 76v13h8m9-13v13h8"/><path fill="ivory" d="M28 49C12 4 88 4 74 49Q89 91 42 81L9 65l13-1Z"/><path fill="#91bace" d="M44 56Q30 48 18 66Q43 78 44 56Z"/><circle cx="47" cy="36" r="3"/><circle cx="68" cy="36" r="3"/><path fill="orange" d="M53 45l8-5 16 6-17 5Z"/>${accessory[level]}</svg>`
}
export async function mountPet(
  container,
  { slug, gate, fx, toast, onFishChange, onBadges },
) {
  try {
    data ??= await fetch('play-data/pet-data.json').then((r) => r.json())
  } catch {
    return
  }
  if (!container.isConnected) return
  const { stages, achievements, quips } = data
  function draw() {
    const n = state.pet.fedTotal,
      l = seagullLevel(n),
      next = SEAGULL_THRESHOLDS[l],
      stage = stages[l - 1]
    const open = container.querySelector('details')?.open
    container.innerHTML = `<div class="pod"><button class="gull" aria-label="点海鸥听原声">${gull(l)}</button><div><b>🐾 6 阶海鸥搭子进化舱</b><div><small>Lv.${l} · ${esc(stage.name)}　${n} / ${next || '满级'}</small><progress max="${next || n}" value="${n}"></progress></div><div class="quip">${esc(stage.lines?.[0] || '点我偷听一句原声')}</div></div><button class="feed">🐟 投喂 (-20)</button></div>
 <details class="badge-drawer" ${open ? 'open' : ''}><summary>🏆 勋章墙 (${state.achievements.length}/8)</summary><div class="badges">${achievements.map((a) => `<div class="${state.achievements.includes(a.id) ? 'earned' : ''}">${esc(a.icon + ' ' + a.name)}<br>${esc(a.desc)}</div>`).join('')}</div></details>`
    const bird = container.querySelector('.gull')
    bird.onclick = () => {
      fx.chirp()
      bird.animate(
        [{ transform: 'translateY(-8px)' }, { transform: 'none' }],
        300,
      )
      const local = quips.filter((q) => q.ep === slug),
        pool = local.length && Math.random() < 0.5 ? local : quips,
        q = pool[Math.floor(Math.random() * pool.length)]
      const i = q.en.toLowerCase().indexOf(q.highlight?.toLowerCase())
      container.querySelector('.quip').innerHTML =
        (i < 0
          ? esc(q.en)
          : esc(q.en.slice(0, i)) +
            '<mark>' +
            esc(q.en.slice(i, i + q.highlight.length)) +
            '</mark>' +
            esc(q.en.slice(i + q.highlight.length))) +
        '<br>' +
        esc(q.zh)
      gate.play(
        q.audio,
        { startSec: q.start, endSec: q.end },
        { fallbackSrc: q.audioFallback, onError: toast },
      )
    }
    container.querySelector('.feed').onclick = () => {
      const r = feedSeagull()
      if (!r.ok) return toast('鱼干不够，去闯关或复习吧！')
      fx.feed()
      if (r.leveledUp) {
        fx.fanfare()
        toast('进化成功！Lv.' + r.level)
      }
      const ids = checkAchievements()
      if (ids.length) onBadges?.(ids)
      onFishChange?.()
      draw()
      for (let i = 0; i < 8; i++) {
        const p = document.createElement('span')
        p.textContent = i % 2 ? '🐟' : '✨'
        container.querySelector('.gull').append(p)
        p.animate(
          [
            { transform: 'translate(0,0)' },
            { transform: `translate(${i * 11 - 38}px,-60px)`, opacity: 0 },
          ],
          700,
        ).onfinish = () => p.remove()
      }
    }
  }
  draw()
}
