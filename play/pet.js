import {
  state,
  feedSeagull,
  feedToNextLevel,
  getActivePerk,
  setActivePerk,
  PET_PERKS,
  getTodayAdventure,
  adventureReady,
  claimAdventure,
  POSTCARDS,
  getNestItems,
  seagullLevel,
  SEAGULL_THRESHOLDS,
  checkAchievements,
} from './store.js'
import { esc } from './scenes.js'

let data, openDrawer = ''
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches

function showCard(kind, content, label) {
  const modal = document.createElement('dialog')
  modal.className = 'pet-modal ' + kind
  modal.setAttribute('aria-label', label)
  modal.innerHTML = content + '<button class="primary">收好啦</button>'
  modal.querySelector('button').onclick = () => modal.close()
  modal.onclick = e => {
    if (e.target !== modal) return
    const r = modal.getBoundingClientRect()
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
      modal.close()
  }
  modal.onclose = () => modal.remove()
  document.body.append(modal)
  modal.showModal()
}

function showPostcard(p, reward = '') {
  showCard('postcard-modal', `
    <div class="coast-art"><span>${p.icon}</span></div>
    <small>${reward}海鸥邮局 · 海岸来信</small>
    <h2>${p.titleZh}<br><small>${p.titleEn}</small></h2>
    <p>${p.textZh}<br>${p.textEn}</p>`, p.titleZh)
}

function renderHat(hat, ring) {
  switch (hat) {
    case 'shell':
      return `<path fill="#a3e5eb" d="M20 58l14 7 9-9 12 9 9-10 15 5Q72 100 30 84Z"/>`
    case 'sprout':
      return `<path d="M51 22Q48 11 40 12Q45 20 51 22ZM51 22Q56 10 64 13Q58 21 51 22Z" fill="#52c41a" stroke="#1b4332" stroke-width="1.6"/>`
    case 'beanie':
      return `<path d="M31 28Q51 6 71 28Z" fill="#ff7675"/><rect x="29" y="25" width="44" height="7" rx="3.5" fill="#d63031"/><circle cx="51" cy="8" r="4" fill="#ffeaa7"/>`
    case 'cap':
      return `<path d="M31 28Q51 9 71 28Z" fill="#3498db"/><path d="M32 27h46q-3 6-14 6H32Z" fill="#1d4ed8"/><circle cx="51" cy="18" r="3" fill="#fde047"/>`
    case 'beret':
      return `<ellipse cx="48" cy="21" rx="22" ry="9" fill="#9b59b6" transform="rotate(-10 48 21)"/><path d="M48 12l2-5" stroke="#5b21b6" stroke-width="3" stroke-linecap="round"/>`
    case 'detective':
      return `<path d="M33 28h36l-4-15H37Z" fill="#8d6e63"/><path d="M24 28h54q-6 6-27 6t-27-6Z" fill="#5d4037"/><rect x="36" y="23" width="30" height="4" fill="#2c1e1a"/>`
    case 'judge':
      return `<path d="M29 29Q26 11 51 11Q76 11 73 29Z" fill="#e5e7eb"/><path d="M27 29q-5 12 4 14t5-12M75 29q5 12-4 14t-5-12" fill="#d1d5db"/>`
    case 'crown':
      return `<path d="M32 27L35 10l9 9 7-12 7 12 9-9 3 17Z" fill="#fbbf24" stroke="#92400e" stroke-width="1.8"/><circle cx="51" cy="14" r="2.6" fill="#ef4444"/><circle cx="40" cy="22" r="2" fill="#38bdf8"/><circle cx="62" cy="22" r="2" fill="#38bdf8"/>`
    case 'captain':
      return `<path d="M26 24Q16 5 51 6T76 24Z" fill="#fffdf7"/><path d="M27 23h48q-8 10-48 4Z" fill="#0f2942"/><circle cx="51" cy="16" r="4.5" fill="#fbbf24" stroke="#92400e" stroke-width="1.2"/><path d="M48 16l2.2-1.8 1-2.2 1 2.2 2.2 1.8" fill="#fff"/>`
    default:
      return `<path d="M47 16q4-6 8 0" fill="none" stroke="${ring}" stroke-width="2.5" stroke-linecap="round"/>`
  }
}

function renderEyes(eye) {
  switch (eye) {
    case 'happy':
      return `<path d="M41 37q5-6 10 0M61 37q5-6 10 0" fill="none" stroke="#102338" stroke-width="3" stroke-linecap="round"/>`
    case 'wink':
      return `<circle cx="46" cy="36" r="3.2" fill="#102338"/><path d="M61 36q5-5 10 0" fill="none" stroke="#102338" stroke-width="3" stroke-linecap="round"/>`
    case 'shades':
      return `<rect x="37" y="30" width="16" height="10" rx="3" fill="#0f172a"/><rect x="57" y="30" width="16" height="10" rx="3" fill="#0f172a"/><path d="M53 34h4M32 33l5 1M73 34l4-1" stroke="#0f172a" stroke-width="2.4"/><path d="M40 32l4 5M60 32l4 5" stroke="#94a3b8" stroke-width="1.5" stroke-linecap="round"/>`
    case 'monocle':
      return `<circle cx="46" cy="36" r="3" fill="#102338"/><circle cx="65" cy="36" r="7.5" fill="rgba(255,255,255,0.22)" stroke="#fbbf24" stroke-width="2.4"/><circle cx="65" cy="36" r="3" fill="#102338"/><path d="M72 39q5 12-4 22" fill="none" stroke="#fbbf24" stroke-width="1.5"/>`
    case 'star':
      return `<text x="41" y="40" font-size="11" fill="#f59e0b" stroke="none">★</text><text x="61" y="40" font-size="11" fill="#f59e0b" stroke="none">★</text>`
    default:
      return `<circle cx="46" cy="36" r="3.1" fill="#102338"/><circle cx="66" cy="36" r="3.1" fill="#102338"/><circle cx="47.2" cy="34.8" r="1.1" fill="#fff" stroke="none"/><circle cx="67.2" cy="34.8" r="1.1" fill="#fff" stroke="none"/>`
  }
}

function renderNeck(neck) {
  switch (neck) {
    case 'bib':
      return `<path d="M39 51q12 10 26 0l-4 14q-9 6-18 0Z" fill="#fff" stroke="#38bdf8" stroke-width="1.8"/><text x="47" y="61" font-size="8" stroke="none">🐟</text>`
    case 'scarf':
      return `<path d="M32 51q20 10 40 0l2 7q-22 10-44 0Z" fill="#ef4444"/><path d="M58 55l6 17-9 2-4-16Z" fill="#dc2626"/>`
    case 'bowtie':
      return `<path d="M44 54l10 5-10 5ZM64 54l-10 5 10 5Z" fill="#ec4899"/><circle cx="54" cy="59" r="3" fill="#be185d"/>`
    case 'tie':
      return `<path d="M48 53h12l-3 7 4 15-7 6-7-6 4-15Z" fill="#dc2626" stroke="#7f1d1d" stroke-width="1.2"/>`
    case 'cape':
      return `<path d="M29 52q-14 20-8 34l18-7q-4-16-2-27Z" fill="#dc2626" stroke="#fbbf24" stroke-width="1.6"/>`
    default:
      return ''
  }
}

function renderProp(prop) {
  switch (prop) {
    case 'egg':
      return `<ellipse cx="79" cy="75" rx="7" ry="9" fill="#fef3c7" stroke="#b45309" stroke-width="1.6"/>`
    case 'fries':
      return `<path stroke="#fbbf24" stroke-width="4" d="M74 68l2-15m5 16 3-14m2 16 6-12"/><path fill="#ef4444" d="M71 64h20l-4 17H75Z"/>`
    case 'bucket':
      return `<path fill="#38bdf8" d="M70 67h20l-3 15H73Z"/><path d="M71 67q9-10 18 0" fill="none" stroke="#0284c7" stroke-width="2"/>`
    case 'lifebuoy':
      return `<circle cx="79" cy="73" r="10" fill="#fff" stroke="#ef4444" stroke-width="4.5"/>`
    case 'lens':
      return `<circle cx="78" cy="67" r="7" fill="rgba(186,230,253,0.7)" stroke="#334155" stroke-width="2.5"/><path d="M83 72l7 8" stroke="#334155" stroke-width="3.5" stroke-linecap="round"/>`
    case 'gavel':
      return `<text x="64" y="80" font-size="23" stroke="none">🔨</text>`
    case 'mic':
      return `<text x="65" y="80" font-size="23" stroke="none">🎙️</text>`
    case 'chart':
      return `<rect x="69" y="61" width="22" height="17" rx="3" fill="#0f172a"/><path d="M72 74l5-5 4 3 7-7" fill="none" stroke="#34d399" stroke-width="2.2" stroke-linecap="round"/>`
    case 'rocket':
      return `<text x="65" y="80" font-size="22" stroke="none">🚀</text>`
    case 'starwand':
      return `<path d="M68 82l16-20" stroke="#fbbf24" stroke-width="2.8" stroke-linecap="round"/><text x="76" y="66" font-size="16" stroke="none">✨</text>`
    default:
      return ''
  }
}

function renderAura(aura, ring) {
  if (!aura) return ''
  let out = `<circle cx="50" cy="50" r="45" fill="none" stroke="${ring}" stroke-width="${aura >= 2 ? 2.6 : 1.8}" stroke-dasharray="${aura >= 3 ? '2 4' : '6 5'}" opacity="0.9"/>`
  if (aura >= 2) {
    out += `<circle cx="14" cy="24" r="2.2" fill="#fde047" stroke="none"/><circle cx="87" cy="22" r="2.6" fill="#fde047" stroke="none"/>`
  }
  if (aura >= 3) {
    out += `<path d="M12 52h6m-3-3v6M82 54h6m-3-3v6" stroke="#fde047" stroke-width="1.8" stroke-linecap="round"/>`
  }
  return out
}

export function gullSticker(stage, { mini = false, ceremony = false } = {}) {
  const s = stage.style || {}
  const bg = s.bg || ['#dff6ff', '#8fd3ea']
  const ring = s.ring || '#7ed6df'
  const body = s.body || '#fffdf7'
  const wing = s.wing || '#91bace'
  const cheek = s.cheek || '#ff9f8e'
  const gid = `sg-bg-${stage.level}-${mini ? 'm' : ceremony ? 'c' : 'b'}`
  return `<svg viewBox="0 0 100 100" fill="#102338" stroke="#102338" stroke-width="2">
    <defs>
      <linearGradient id="${gid}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="${bg[0]}"/>
        <stop offset="100%" stop-color="${bg[1]}"/>
      </linearGradient>
    </defs>
    <circle cx="50" cy="50" r="46" fill="url(#${gid})" stroke="${ring}" stroke-width="2.5"/>
    ${renderAura(s.aura || 0, ring)}
    <path stroke="orange" stroke-width="4.5" stroke-linecap="round" d="M41 75v12h7m9-12v12h7"/>
    <path fill="${body}" d="M29 49C14 8 86 8 73 49Q88 89 43 80L11 65l12-1Z"/>
    <path fill="${wing}" d="M44 56Q30 48 18 65Q42 77 44 56Z"/>
    <circle cx="38" cy="44" r="3.4" fill="${cheek}" opacity="0.72" stroke="none"/>
    <circle cx="71" cy="44" r="3.2" fill="${cheek}" opacity="0.72" stroke="none"/>
    ${renderEyes(s.eye)}
    <path fill="#f59e0b" d="M52 45l8-5 15 6-16 5Z"/>
    ${renderNeck(s.neck)}
    ${renderHat(s.hat, ring)}
    ${renderProp(s.prop)}
    ${mini ? '' : `<rect x="33" y="83" width="34" height="13" rx="6.5" fill="#0f2942" stroke="${ring}" stroke-width="1.2"/><text x="50" y="92.5" font-size="8.2" font-weight="700" text-anchor="middle" fill="#fde68a" stroke="none">Lv.${stage.level}</text>`}
  </svg>`
}

export async function mountPet(
  container,
  { slug, gate, fx, toast, onFishChange, onBadges, onLaunch, onListen },
) {
  try {
    data ??= await fetch('play-data/pet-data.json').then((r) => r.json())
  } catch {
    return
  }
  if (!container.isConnected) return
  const { stages, achievements, quips } = data

  function draw() {
    const n = state.pet.fedTotal
    const l = Math.min(stages.length, seagullLevel(n))
    const next = SEAGULL_THRESHOLDS[l]
    const stage = stages[l - 1]
    const prevMin = stage.minFed || 0
    const maxed = l === stages.length
    const need = maxed ? 1 : next - prevMin
    const inLevel = maxed ? 1 : Math.max(0, n - prevMin)
    const remaining = maxed ? 0 : Math.max(0, next - n)
    const progress = maxed ? '满级' : `本级 ${inLevel} / ${need} 🐟`
    const perk = getActivePerk()
    const adv = getTodayAdventure()
    const items = getNestItems()
    const album = state.pet.postcards.map(id => POSTCARDS.find(p => p.id === id)).filter(Boolean)
    const owned = items.filter(item => item.tier !== 'locked').length
    const nextPerk = PET_PERKS.find(p => p.level > l)
    const batch = state.fish >= remaining ? '喂到升级' : '全部投喂'
    const drawers = {
      badges: `🏆 勋章墙 (${state.achievements.length}/${achievements.length})`,
      dex: `🖼️ 进化足迹（已解锁 ${l} 个形态）`,
      perks: '⚡ 海鸥天赋',
      nest: `🏠 海鸥小窝 (${owned}/12)`,
    }

    const eras = new Map()
    for (const st of stages.slice(0, l)) {
      if (!eras.has(st.era)) eras.set(st.era, [])
      eras.get(st.era).push(st)
    }
    const eraGroups = () => Array.from(eras, ([era, cards]) => {
      const current = era === stage.era
      const stickers = cards.map((st) =>
        `<button type="button" class="dex-card unlocked${st.level === l ? ' current' : ''}" data-lv="${st.level}">
          ${gullSticker(st, { mini: true })}
          <small>Lv.${st.level}</small><span>${esc(st.name)}</span>
        </button>`,
      )
      if (current && !maxed) {
        stickers.push(`<button type="button" class="dex-card mystery">
          <svg viewBox="0 0 100 100" aria-hidden="true">
            <circle cx="50" cy="50" r="48" fill="#304963"/>
            <path d="M13 51 29 55Q27 42 41 36C40 6 78 6 78 31L95 39 79 44C86 85 35 93 22 66Z" fill="#061222"/>
            <text x="54" y="67" text-anchor="middle" fill="#ffd56b" font-size="46" font-weight="900">?</text>
          </svg>
          <small>Lv.${l + 1}</small><span>???</span><small>差 ${remaining} 🐟</small>
        </button>`)
      }
      return `<div class="dex-era"><h4>${esc(cards[0].eraName)}</h4><div class="dex-grid">${stickers.join('')}</div></div>`
    })

    const panels = {
      badges: () => `<div class="badges">${achievements.map(a =>
        `<div class="${state.achievements.includes(a.id) ? 'earned' : ''}">${esc(a.icon + ' ' + a.name)}<br>${esc(a.desc)}</div>`
      ).join('')}</div>`,
      dex: () => `<div class="dex-eras">${eraGroups().join('')}</div>`,
      perks: () => `<div class="pet-grid perks">
        <button data-perk="auto" aria-pressed="${state.pet.perk === 'auto'}">自动装备<br>最新天赋</button>
        ${PET_PERKS.filter(p => p.level <= l).map(p => `
          <button data-perk="${p.id}" aria-pressed="${perk.id === p.id}">
            ${p.icon} ${p.name}<small>Lv.${p.level} · ${p.desc}</small>
          </button>`).join('')}
        ${nextPerk ? `<div>🔒 Lv.${nextPerk.level} 解锁神秘天赋</div>` : ''}
      </div>`,
      nest: () => `<div class="pet-grid">${items.map(item => `
        <div class="souvenir ${item.tier}">
          <span>${item.icon}</span>${item.tier === 'locked' ? '🔒' : item.name}
          <small>${item.gameName}</small>
        </div>`).join('')}</div>
        <h4>海岸来信</h4><div class="pet-grid">${album.map(p =>
          `<button data-post="${p.id}">${p.icon} ${p.titleZh}<small>${p.titleEn}</small></button>`
        ).join('') || '<small>完成今日出门任务，收下第一张明信片。</small>'}</div>`,
    }
    container.innerHTML = `
      <div class="pod">
        <button class="gull" aria-label="点海鸥听原声">${gullSticker(stage)}</button>
        <div><b>${esc(stage.badge)} ${esc(stage.name)}</b>
          <button class="perk-chip" data-drawer="perks">${perk.icon} ${perk.name}</button>
          <div><small>Lv.${l} · ${esc(stage.eraName)} · ${progress}</small>
            <progress max="${need}" value="${inLevel}"></progress></div>
          <div class="quip">${esc(stage.lines?.[0] || '点我偷听一句原声')}</div>
        </div>
        <div class="pet-actions">
          <button class="feed" ${maxed || state.fish < 100 ? 'disabled' : ''}>🐟 投喂 (-100)</button>
          ${remaining > 100 ? `<button class="batch" ${!state.fish ? 'disabled' : ''}>⚡ ${batch} (-${Math.min(remaining, state.fish)})</button>` : ''}
        </div>
      </div>
      <div class="adventure-bar"><b>🧭 今日带鸥出门</b>
        ${adv.games.map(id => `<button data-game="${id}">${items.find(i => i.id === id).gameName}</button>`).join('')}
        <span>游戏 ${Math.min(1, adv.gamesDone)}/1</span><span>复习 ${Math.min(3, adv.reviewsDone)}/3</span>
        ${adventureReady(adv) ? '<button class="claim">🎁 领明信片 (+50🐟)</button>' :
          `<em>${adv.claimed ? '✓ 今日已领取' : '达标领明信片'}</em>`}
      </div>
      <div class="pet-tabs">${Object.entries(drawers).map(([id, label]) =>
        `<button data-drawer="${id}" aria-controls="pet-panel">${label}</button>`
      ).join('')}</div>
      <div id="pet-panel"></div>`

    const panel = container.querySelector('#pet-panel')
    function expand(id) {
      openDrawer = id
      for (const button of container.querySelectorAll('[data-drawer]'))
        button.setAttribute('aria-expanded', button.dataset.drawer === id)
      panel.innerHTML = id ? panels[id]() : ''
    }
    expand(openDrawer)
    container.onclick = e => {
      const button = e.target.closest('button:enabled')
      if (!button) return
      const { drawer, game, perk, post, lv } = button.dataset
      if (drawer) expand(openDrawer === drawer ? '' : drawer)
      if (game) onLaunch?.(game)
      if (perk && setActivePerk(perk)) draw()
      if (post) showPostcard(album.find(p => p.id === post))
      if (button.classList.contains('claim')) {
        const result = claimAdventure()
        draw()
        if (!result.ok) return
        onFishChange?.()
        fx.chipClink()
        showPostcard(result.postcard, '+50 🐟 · ')
      }
      if (button.classList.contains('mystery')) toast(`再投喂 ${remaining} 🐟 即可解锁下一神秘形态！`)
      if (lv) {
        const st = stages[Number(lv) - 1]
        gate.stop()
        fx.chirp(st.era, st.rank)
        toast(`Lv.${st.level} ${st.name}：「${st.lines?.[0] || ''}」`)
      }
    }

    const bird = container.querySelector('.gull')
    bird.onclick = () => {
      gate.stop()
      fx.chirp(stage.era, stage.rank)
      if (!calm()) bird.animate(
        [{ transform: 'translateY(-8px) scale(1.04)' }, { transform: 'none' }],
        300,
      )
      const words = state.pet.learnedWords
      if (words.length && Math.random() < 0.5) {
        const word = words[Math.floor(Math.random() * words.length)]
        const quiz = container.querySelector('.quip')
        quiz.innerHTML = `<div class="gull-quiz">🐦 海鸥学到了你教的词
          <b>${esc(word.en)}</b><button>▶ 听原声</button><button>💡 看中文</button></div>`
        const [listen, reveal] = quiz.querySelectorAll('button')
        listen.onclick = () => onListen?.(word, listen)
        reveal.onclick = () => reveal.replaceWith(word.zh || '这句还没记下中文，听听上下文吧！')
        return
      }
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

    function feed(r) {
      if (!r.ok) return toast('鱼干不够，去闯关或复习吧！')
      gate.stop()
      if (r.leveledUp) {
        fx.evolve(r.newEra || r.level === stages.length)
        const st = stages[r.level - 1]
        const unlocked = PET_PERKS.find(p => p.level === r.level)
        showCard('evolve-modal', `
          <small>✨ 进化成功</small>
          ${gullSticker(st, { ceremony: true })}
          <h2>Lv.${r.level} · ${esc(st.name)}</h2>
          <p>「${esc(st.lines?.[0] || '')}」</p>
          ${r.welcomeBonus ? '<small>首次投喂 +20 🐟</small>' : ''}
          ${r.newEra && unlocked ? `<strong>✨ 解锁新纪元天赋：${unlocked.icon} ${unlocked.name}（${unlocked.desc}）</strong>` : ''}`, '海鸥进化')
      } else {
        fx.feed()
        if (r.welcomeBonus) toast('首次投喂 +20 🐟')
      }
      const ids = checkAchievements()
      if (ids.length) onBadges?.(ids)
      onFishChange?.()
      draw()
      if (calm() || r.leveledUp) return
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
    container.querySelector('.feed').onclick = () => feed(feedSeagull())
    const batchButton = container.querySelector('.batch')
    if (batchButton) batchButton.onclick = () => feed(feedToNextLevel())
  }
  container.addEventListener('pet-refresh', draw)
  draw()
}
