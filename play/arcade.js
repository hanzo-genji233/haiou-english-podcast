import * as sound from './sfx.js'

const $ = selector => document.querySelector(selector)
const app = $('#app'), vault = $('#vault'), audio = $('audio')
const key = 'haiou_arcade_v1'
const modes = ['sniper','court','echo']
const names = ['抢麦截胡','热点法庭','回声节奏大师']
const titles = ['Ear Sniper','Hot Take Court','Echo Karaoke']
const icons = ['🎯','⚖️','🎤']
const esc = v => String(v ?? '').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const shuffle = items => {
  const a = [...items]
  for (let i=a.length-1; i>0; i--) {
    const j = Math.floor(Math.random()*(i+1))
    ;[a[i],a[j]] = [a[j],a[i]]
  }
  return a
}
const today = () => new Date().toLocaleDateString('sv-SE')
const day = date => Date.parse(date)/86400000
const ep = e => 'EP'+String(e.number).padStart(2,'0')
const fresh = () => ({xp:0, streak:0, lastPlayDate:'', cleared:{}, vault:[], muted:false})
let state = fresh(), episodes=[], selected, run, turn, generation=0, toastTimer
try { Object.assign(state, JSON.parse(localStorage.getItem(key))) } catch {}
const rankOrder={S:4,A:3,B:2,C:1}
const phraseKey=({slug,phrase})=>slug+'::'+phrase.trim().toLowerCase()
const seen=new Set()
const unique=state.vault.filter(v=>{
  const id=phraseKey(v)
  if(seen.has(id)) return false
  seen.add(id)
  return true
})
if(unique.length!==state.vault.length) {
  state.vault=unique
  save()
}
function toast(message) {
  const el = vault.open ? $('#drawerNotice') : $('#toast')
  el.textContent = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(()=> el.textContent='',2200)
}
function stats() {
  const streak = day(today())-day(state.lastPlayDate)>1 ? 0 : state.streak
  $('#stats').textContent = '🐟 '+state.xp+' XP　🔥 每日连胜 '+streak+' 天'
  $('#mute').textContent = state.muted ? '🔇 开音效' : '🔊 静音效'
  sound.mute(state.muted)
}
function save() {
  stats()
  try { localStorage.setItem(key, JSON.stringify(state)) }
  catch { toast('本机存储不可用，本次进度仅在页面内保留') }
}
stats()
$('#mute').onclick = ()=> { state.muted=!state.muted; save() }
for (const event of ['pointerdown','keydown','click']) {
  document.addEventListener(event,sound.unlock,{once:true,capture:true})
}
document.addEventListener('pointerover',e=>{
  if(e.pointerType==='mouse' && e.target.matches('button')) sound.buttonHover()
})
document.addEventListener('click',e=>{if(e.target.closest('button')) sound.click()},true)

// One media element. Every callback belongs to a single playback request.
let playToken=0, timer, deadline, boundary, analyser, samples, source, frame
function connectMeter() {
  const ctx = sound.unlock()
  if (!source && ctx?.state==='running' && ctx.createMediaElementSource) {
    try {
      source = ctx.createMediaElementSource(audio)
      source.connect(ctx.destination)
      analyser = ctx.createAnalyser()
      analyser.fftSize=256
      source.connect(analyser)
      samples = new Uint8Array(128)
    } catch { analyser=null }
  }
}
function stop() {
  playToken++
  clearInterval(timer)
  clearTimeout(boundary)
  clearTimeout(deadline)
  audio.onloadedmetadata=audio.oncanplay=audio.onerror=audio.ontimeupdate=null
  audio.onseeked=audio.onwaiting=audio.onplaying=audio.onended=null
  audio.pause()
  audio.volume=1
  if ($('#status')) $('#status').textContent=''
  if ($('#drawerNotice')) $('#drawerNotice').textContent=''
}
function play(item, slow=false) {
  stop()
  connectMeter()
  const token=playToken, start=+item.clipStart, end=+item.clipEnd
  const status = vault.open ? $('#drawerNotice') : $('#status')
  const progress = vault.open ? null : $('#progress')
  const url = new URL(item.audio,location.href).href
  let started=false
  const rangeMessage='当前预览服务不支持音频精切（需 HTTP 206 Range）'
  function fail(error) {
    if(token!==playToken) return
    stop()
    status.textContent=error===rangeMessage ? rangeMessage :
      error?.name==='NotAllowedError' ? '点 ▶ 播放原声（或按空格键）' : '没听到？请点原声重试'
  }
  function waiting() {
    status.textContent='缓冲中…'
    clearTimeout(deadline)
    deadline=setTimeout(fail,15000)
  }
  function check() {
    if(token!==playToken || audio.seeking) return
    if(audio.currentTime<start-.6) return fail(rangeMessage)
    const left=end-audio.currentTime
    if(progress) progress.value=1-left/(end-start)
    if(left<=.008) stop()
    else if(left<.09) audio.volume=left/.09
  }
  function scheduleEnd() {
    if(token!==playToken || audio.paused) return
    check()
    if(token===playToken) boundary=setTimeout(scheduleEnd,Math.max(10,(end-audio.currentTime)*1000/audio.playbackRate))
  }
  function verifiedPlay() {
    if(token!==playToken || audio.seeking || !audio.onseeked) return
    audio.onseeked=null
    const ranges=audio.seekable
    const stuckAtZero=start>0 && (audio.currentTime===0 || (ranges.length && ranges.end(ranges.length-1)===0))
    if(stuckAtZero || Math.abs(audio.currentTime-start)>.6)
      return fail(rangeMessage)
    audio.playbackRate=slow ? .85 : 1
    audio.ontimeupdate=check
    timer=setInterval(check,60)
    audio.play().catch(fail)
  }
  function begin() {
    if(started || token!==playToken || audio.readyState<1) return
    started=true
    if (!(end>start && start>=0 && start<audio.duration)) return fail()
    try {
      audio.onseeked=verifiedPlay
      audio.currentTime=start
      // A no-op seek (e.g. replay at the same position) may emit no event.
      if(!audio.seeking) verifiedPlay()
    } catch (error) { fail(error) }
  }
  waiting()
  audio.onerror=fail
  audio.onwaiting=waiting
  audio.onplaying=()=>{
    clearTimeout(deadline)
    clearTimeout(boundary)
    status.textContent='正在播放 ♫'
    scheduleEnd()
  }
  audio.onended=stop
  audio.onloadedmetadata=audio.oncanplay=begin
  if(audio.src!==url || audio.error) {
    audio.src=url
    audio.load()
  } else begin()
}
function wave(canvas,meter) {
  const c=canvas.getContext('2d'), {width:w,height:h}=canvas
  const data=meter ? new Uint8Array(meter.frequencyBinCount) : samples
  function draw(t) {
    if(!canvas.isConnected) return
    const node=meter || analyser, buf=meter ? data : samples
    node?.getByteFrequencyData(buf)
    c.clearRect(0,0,w,h)
    const active=meter || (!audio.paused && !vault.open)
    for(let i=0;i<96;i++) {
      const amp=(buf?.[i] || 0)/255 || .25+.21*Math.sin(i*.4+t*.007)
      const size=5+h*(active ? .92 : .18)*amp
      c.fillStyle=i%6 ? '#38e8ff' : '#faf6ef'
      c.fillRect(i*w/96,(h-size)/2,w/150,size)
    }
    frame=requestAnimationFrame(draw)
  }
  cancelAnimationFrame(frame)
  draw(0)
}
let burstFrame
function burst() {
  const canvas=$('#fx'), c=canvas.getContext('2d')
  const w=canvas.width=innerWidth,h=canvas.height=innerHeight
  const particles=Array.from({length:65},()=>[Math.random()*16-8,-Math.random()*15])
  let age=0
  function paint() {
    c.clearRect(0,0,w,h)
    if(++age>68) return
    particles.forEach(([x,y],i)=>{
      c.fillStyle=['#38e8ff','#34d399','#d49a4a','#fbbf24'][i%4]
      c.fillRect(w/2+x*age,h*.55+y*age+.21*age*age,9,5)
    })
    burstFrame=requestAnimationFrame(paint)
  }
  cancelAnimationFrame(burstFrame)
  paint()
}
function shake(el=app) {
  el.animate([0,-8,7,-5,4,0].map(x=>({transform:'translateX('+x+'px)'})),260)
}

// Navigation and episode loading
function leave() {
  generation++
  stop()
  stopMic()
  cancelAnimationFrame(frame)
  app.className=''
  turn=null
  window.scrollTo(0,0)
}
function address(mode) {
  const url=new URL(location.href)
  url.searchParams.set('ep',selected.slug)
  if(mode) url.searchParams.set('mode',mode)
  else url.searchParams.delete('mode')
  history.replaceState(null,'',url)
}
async function json(path) {
  const res=await fetch(path)
  if(!res.ok) throw Error(res.status)
  return res.json()
}
function errorPage(retry) {
  app.innerHTML='<section><h2>📡 海鸥还在接收题库</h2><p>暂时连不上这一站。检查网络后再试一次吧。</p><button id="retry">重新连接</button> <button id="home">返回大厅</button></section>'
  $('#retry').onclick=retry
  $('#home').onclick=hub
}
async function init() {
  try {
    const list=(await json('play-data/manifest.json')).episodes
    if(!list.length) throw Error()
    episodes=list.sort((a,b)=>b.number-a.number)
    const q=new URLSearchParams(location.search)
    selected=episodes.find(e=>e.slug===(q.get('ep')||state.lastEpisode))||episodes[0]
    const mode=q.get('mode')
    if([...modes,'rush'].includes(mode)) start(mode)
    else hub()
  } catch { errorPage(init) }
}
function hub() {
  if(!selected) return init()
  leave()
  run=null
  address()
  const badges=e=>modes.map(m=>state.cleared[e.slug]?.[m]!=null?'★':'☆').join('')
  const count=episodes.reduce((n,e)=>n+badges(e).split('★').length-1,0)
  app.innerHTML=`
  <div class="row brand"><div id="logo"></div><div><small>SEAGULL ARCADE</small><h1>海鸥英语游乐场</h1></div>
  <div class="season">全季徽章　${count} / ${episodes.length*3}<progress value="${count}" max="${episodes.length*3}"></progress></div></div>
  <button class="hero" id="rush"><small>★ DAILY BOSS RUSH　 /　全季随机</small>
  <strong>今日盲盒 3 分钟闯关</strong>抢麦 × 2　法庭 × 1　回声 × 1 <b>开盒 ▶</b></button>
  <div class="row"><h2>选一集开玩</h2><small>← 滑动选集 →</small></div>
  <div class="strip">${episodes.map(e=>`<button aria-pressed="${e===selected}"><b>${ep(e)}</b> <em>${esc(e.difficulty)}</em><br>${esc(e.themeTag)} <span>${badges(e)}</span></button>`).join('')}</div>
  <h2>${ep(selected)} · ${esc(selected.shortTitle)}</h2>
  <div class="grid">${modes.map((m,i)=>`<button class="mode ${m}"><strong>${icons[i]}</strong><small>0${i+1} / ${titles[i]}</small><h2>${names[i]} ↗</h2>${['听原声，抓出消失的词','甩出金句，打赢嘴仗','拼出节拍，开口跟唱'][i]}<span>${badges(selected)[i]}</span></button>`).join('')}</div>`
  $('#logo').append($('#badge').content.cloneNode(true))
  const img=$('#logo img')
  img.onerror=()=>img.remove()
  img.onload=()=>{img.hidden=false;$('#logo svg')?.remove()}
  img.src='play/assets/mascot-captain.png'
  $('#rush').onclick=()=>start('rush')
  document.querySelectorAll('.strip button').forEach((b,i)=>b.onclick=()=>{const offset=$('.strip').scrollLeft;selected=episodes[i];hub();$('.strip').scrollLeft=offset})
  $('.strip').scrollLeft=0
  document.querySelectorAll('.mode').forEach((b,i)=>b.onclick=()=>start(modes[i]))
}
const cache=new Map()
async function load(e) {
  if(!cache.has(e.slug)) cache.set(e.slug,{...e,...await json(e.dataFile)})
  return cache.get(e.slug)
}
function pool(e,m) {
  return (m==='court'?e.court?.rounds:e[m])?.map(q=>({e,m,q}))||[]
}
async function start(mode) {
  leave()
  const id=generation
  address(mode)
  app.innerHTML='<section>正在装填关卡…</section>'
  const rush=mode==='rush'
  const data=await Promise.all((rush?episodes:[selected]).map(e=>load(e).catch(()=>null)))
  if(id!==generation) return
  let queue=rush ? modes.flatMap(m=>shuffle(data.filter(Boolean).flatMap(e=>pool(e,m))).slice(0,m==='sniper'?2:1))
    : data[0] && pool(data[0],mode)
  if(!queue?.length) return errorPage(()=>start(mode))
  if(mode==='sniper') queue=shuffle(queue)
  if(data.includes(null)) toast('部分集数暂时离线，已跳过')
  state.lastEpisode=selected.slug
  save()
  run={mode,queue,index:0,lost:0,xp:0,correct:0,combo:0,max:0,hp:100,enemy:100,slow:false}
  render()
}

function render() {
  leave()
  const {e,m,q}=run.queue[run.index], i=modes.indexOf(m)
  const court=m==='court', echo=m==='echo', clip=q.evidenceClip
  turn={e,m,q, done:false, slowUsed:run.slow && m==='sniper', attempts:0, words:[],
    item:{audio:e.audio,clipStart:clip?.start??q.clipStart,clipEnd:clip?.end??q.clipEnd}}
  app.className=m
  app.innerHTML=`
    <div class="row"><button id="home">← 大厅</button><b>${run.mode==='rush'?'盲盒 · ':''}${ep(e)} / ${names[i]}</b>
    <small>${run.index+1} / ${run.queue.length}</small></div>
    <section>
    <div class="row"><b id="score"></b><button id="slow" ${m==='sniper'?'':'hidden'}></button></div>
    <div id="stage"></div>
    <div class="player">
    <button id="play">🔊 ${court?'播放原声证据':'重播原声'}</button>
    <div><canvas width="768" height="72" id="wave"></canvas><progress id="progress" value="0" max="1"></progress></div>
    <small id="status" role="status"></small></div>
    ${court?'<small>'+esc(clip.label)+'</small>':''}
    <div id="choices"></div><div id="result" aria-live="polite"></div>
    </section>
    <div class="row"><a href="${esc(e.notesHtml)}" target="_blank" rel="noopener">看完梗顺手读讲义 ↗</a><small class="keys">数字选牌 · 空格重播 ${i===0?'· S 慢放':''} · Esc 大厅</small></div>`
  $('#home').onclick=hub
  $('#play').onclick=replay
  function slowLabel() {
    $('#slow').ariaPressed=String(run.slow)
    $('#slow').textContent=run.slow?'0.85× 已开 · 得分 ×0.75':'0.85× 慢放（得分 ×0.75）'
  }
  slowLabel()
  $('#slow').onclick=()=>{
    run.slow=!run.slow
    slowLabel()
    replay()
  }
  score()
  if(court) courtStage(e.court,q)
  else if(echo) echoStage(q)
  else {
    $('#stage').innerHTML='<h2 class="sentence">'+esc(q.sentence).replace('____','<mark>____</mark>')+'</h2>'
    cards(q.choices)
    turn.deadline=performance.now()+15000
    $('#stage').insertAdjacentHTML('beforeend','<small id="speedLabel">⚡ 15 秒抢答 · 最多 +60 XP</small><progress id="speed" max="15000" value="15000" aria-label="抢答奖励"></progress>')
    const bar=$('#speed')
    const interval=setInterval(()=>{
      if(!bar.isConnected || turn.done) return clearInterval(interval)
      bar.value=Math.max(0,turn.deadline-performance.now())
      if(!bar.value) {
        clearInterval(interval)
        $('#speedLabel').textContent='奖励时间到 · 继续作答'
      }
    },32)
  }
  wave($('#wave'))
  if(!court && !vault.open && !document.hidden) replay()
}
function replay() {
  if(turn.voice) fingers()
  wave($('#wave'))
  const slow=turn.m==='sniper' && run.slow
  turn.slowUsed ||= slow
  play(turn.item,slow)
}
function score() {
  $('#score').textContent='🐟 '+run.xp+' XP　'+(run.combo>=3?'🔥 FEVER ×2　':'')+'COMBO ×'+run.combo
  app.classList.toggle('fever',run.combo>=3)
}
function cards(list) {
  const options=shuffle(list)
  $('#choices').className=turn.m==='court'?'grid':'grid pair'
  $('#choices').innerHTML=options.map((o,i)=>`<button class="option"><kbd>${i+1}</kbd>
    ${o.phrase?`<em>${esc(o.phrase)}</em><p>${esc(o.cardEn)}</p><small class="zh">${esc(o.cardZh)}</small>`:esc(o.text)}</button>`).join('')
  document.querySelectorAll('.option').forEach((b,i)=>b.onclick=()=>{
    const o=options[i]
    const win=o.tag==='exact'||o.verdict==='hit'
    b.classList.add(win?'good':'bad')
    if(turn.m==='sniper') {
      const q=turn.q
      if(!win) document.querySelectorAll('.option')[options.findIndex(c=>c.tag==='exact')]?.classList.add('good')
      $('.sentence').textContent=q.fullSentence
      const tag={misheard:'空耳陷阱',chinglish:'中式直译社死',context:'语境跑偏'}[o.tag]
      finish(win,win?'精准截胡！':tag, [o.roast,q.answer+' · '+q.meaningZh,q.tipZh],q.answer,q.meaningZh,q.tipZh,q.fullSentence)
    } else verdict(o)
  })
}
function courtStage(c,q) {
  const a=c.opponent
  $('#stage').innerHTML=`
  <div class="bench">
  <small>${esc(c.caseTitle)}　/　${esc(q.roundTitle)}</small>
  <div class="grid pair">${[[a.avatarEmoji+' '+a.name+' · '+a.role,'enemy'],['🧑‍⚖️ 我方辩手','hp']].map(([label,id])=>`
    <div><div class="fighter"><span title="${esc(label)}">${esc(label)}</span><b id="${id}Value">${run[id]}</b></div><progress max="100" value="${run[id]}" id="${id}"></progress></div>`).join('')}</div>
  <p>${esc(q.sceneZh)}</p><h2>“${esc(q.opponentLineEn)}”</h2><div class="zh">${esc(q.opponentLineZh)}</div>
  <button id="hint">看中文</button>
  <details><summary>案情与开场白</summary>${esc(c.caseIntro)}<p>${esc(a.openingLine)}</p></details></div>`
  $('#hint').onclick=()=>$('#hint').textContent=app.classList.toggle('showZh')?'收起中文':'看中文'
  cards(q.options)
}
function verdict(o) {
  const hit=o.verdict==='hit'
  const label={hit:'OBJECTION! 异议！',cringe:'社死警告 CRINGE!',miss:'驳回 OVERRULED!'}[o.verdict]
  for(const [id,d] of [['enemy',o.damage],['hp',o.selfDamage]]) {
    if(!d) continue
    run[id]=Math.max(0,run[id]-d)
    $('#'+id+'Value').textContent=run[id]
    const bar=$('#'+id)
    bar.animate([{filter:'brightness(6)'},{filter:'none'}],550)
    const remaining=run[id]
    setTimeout(()=>bar.value=remaining,180)
  }
  if(hit) {sound.objection();shake()}
  else if(o.verdict==='cringe') sound.cringe()
  else sound.tick()
  const stamp=document.createElement('div')
  stamp.className='stamp'
  const overlay=document.createElement('div')
  overlay.className='overlay'
  stamp.textContent=label
  overlay.append(stamp)
  document.body.append(overlay)
  setTimeout(()=>overlay.remove(),1150)
  finish(hit,label,[o.reactionEn,o.reactionZh,o.explanationZh],o.phrase,o.cardZh,o.explanationZh,o.cardEn)
}
function echoStage(q) {
  $('#stage').innerHTML=`<div class="tracks"><button id="finger">🎧 通勤指尖轨</button><button id="voice">🎤 真开口声波轨</button></div>
    <h2>${esc(q.meaningZh)}</h2><strong id="hearts" aria-live="polite">❤️❤️❤️</strong>
    <div id="slots"></div><div id="nudge" role="status"></div>`
  $('#finger').onclick=()=>fingers()
  $('#voice').onclick=voice
  turn.tiles=q.tiles.length?q.tiles:q.phrase.split(/\s+/)
  fingers()
}
function track(isVoice) {
  stopMic()
  turn.voice=isVoice
  $('#finger').ariaPressed=String(!isVoice)
  $('#voice').ariaPressed=String(isVoice)
  $('#choices').replaceChildren()
  $('#slots').replaceChildren()
}
function fingers(message='') {
  track(false)
  wave($('#wave'))
  turn.words=[]
  turn.start=performance.now()
  $('#nudge').textContent=message
  $('#slots').innerHTML=turn.tiles.map(()=>'<span>＿</span>').join('')
  $('#choices').className='tiles'
  shuffle(turn.tiles).forEach((word,i)=>{
    const b=document.createElement('button')
    b.innerHTML='<kbd>'+(i+1)+'</kbd>'+esc(word)
    $('#choices').append(b)
    b.onclick=()=>{
      const index=turn.words.length
      if(word!==turn.tiles[index]) {
        turn.attempts++
        run.combo=0
        score()
        const lost=Math.min(3,turn.attempts)
        $('#hearts').textContent='❤️'.repeat(3-lost)+'🖤'.repeat(lost)
        shake(b)
        sound.tick()
        $('#nudge').textContent='RETRY · 换个词，接着来！'
        return
      }
      b.disabled=true
      turn.words.push(word)
      sound.tileTap(index)
      const slot=$('#slots').children[index]
      slot.textContent=word
      slot.className='good'
      slot.animate([{boxShadow:'0 0 0 0 #38e8ff'},{boxShadow:'0 0 0 24px transparent'}],360)
      $('#nudge').textContent=''
      if(turn.words.length===turn.tiles.length)
        sing(!turn.attempts && performance.now()-turn.start<4000+1200*index?'PERFECT':'GREAT')
    }
  })
}
function sing(label) {
  const q=turn.q
  $('#finger').disabled=$('#voice').disabled=true
  turn.voice=false
  finish(true,label,[q.phrase,q.phoneticTip,q.exampleEn],q.phrase,q.meaningZh,q.phoneticTip,q.exampleEn)
}
let micId=0, stream, recognizer, micTimeout
function stopMic() {
  clearTimeout(micTimeout)
  micId++
  recognizer?.abort()
  recognizer=null
  stream?.getTracks().forEach(t=>t.stop())
  stream=null
}
async function voice() {
  const Speech=window.SpeechRecognition||window.webkitSpeechRecognition
  const fallback='麦克风暂时没接上，指尖轨也能满分！'
  if(!Speech || !navigator.mediaDevices?.getUserMedia) return fingers(fallback)
  stop()
  track(true)
  const id=micId
  const words=turn.q.phrase.split(/\s+/)
  $('#slots').innerHTML=words.map(w=>'<span>'+esc(w)+'</span>').join('')
  $('#nudge').textContent='正在连接麦克风…'
  micTimeout=setTimeout(()=>{
    if(id===micId) fingers('连接超时，先切回指尖拼词轨。点「真开口声波轨」重试')
  },8000)
  try {
    const ctx=sound.unlock()
    const input=await navigator.mediaDevices.getUserMedia({audio:true})
    if(id!==micId) return input.getTracks().forEach(t=>t.stop())
    clearTimeout(micTimeout)
    stream=input
    const meter=ctx.createAnalyser()
    meter.fftSize=256
    ctx.createMediaStreamSource(input).connect(meter)
    $('#choices').innerHTML='<canvas width="768" height="90"></canvas>'
    wave($('#choices canvas'),meter)
    recognizer=new Speech()
    recognizer.lang='en-US'
    recognizer.interimResults=true
    recognizer.onerror=()=>{if(id===micId) fingers(fallback)}
    recognizer.onend=()=>{
      if(id!==micId) return
      stopMic()
      $('#nudge').textContent+=' · 点声波轨再唱一次'
    }
    recognizer.onresult=event=>{
      if(id!==micId) return
      const norm=w=>w.toLowerCase().replace(/[^a-z0-9]/g,'')
      const heard=Array.from(event.results,r=>r[0].transcript).join(' ').split(/\s+/).map(norm)
      let cursor=0, hits=0
      words.forEach((word,i)=>{
        const pos=heard.indexOf(norm(word),cursor)
        $('#slots').children[i].classList.toggle('good',pos>=0)
        if(pos>=0) {hits++;cursor=pos+1}
      })
      $('#nudge').textContent=Math.round(100*hits/words.length)+'% 匹配'
      if(hits/words.length>=.75) sing('PERFECT')
    }
    recognizer.start()
    $('#nudge').textContent='0% 匹配 · 大声读出来！'
  } catch {if(id===micId) fingers(fallback)}
}

function finish(win,label,lines,phrase,meaningZh,tipZh,exampleEn) {
  if(turn.done) return
  turn.done=true
  stopMic()
  stop()
  document.querySelectorAll('#choices button').forEach(b=>b.disabled=true)
  const date=today()
  if(state.lastPlayDate!==date) {
    state.streak=day(date)-day(state.lastPlayDate)===1?state.streak+1:1
    state.lastPlayDate=date
  }
  const lost=Math.min(3,turn.attempts)
  run.lost+=lost
  run.combo=win && !lost ? run.combo+1 : 0
  run.max=Math.max(run.combo,run.max)
  const speed=win && turn.deadline ? Math.max(0,Math.ceil((turn.deadline-performance.now())/250)) : 0
  if(turn.deadline) $('#speedLabel').textContent='⚡ 抢答奖励 +'+speed+' XP'
  const base=100+20*Math.min(5,run.combo)+speed-20*lost
  const points=win?Math.round(base*(turn.slowUsed ? .75 : 1)*(run.combo>=3?2:1)):0
  run.xp+=points
  state.xp+=points
  if(win) {
    run.correct++
    const slug=turn.e.slug, id=slug+'-'+turn.m+'-'+turn.q.id
    if(!state.vault.some(v=>phraseKey(v)===phraseKey({slug,phrase})))
      state.vault.unshift({...turn.item,slug,id,phrase,meaningZh,tipZh,exampleEn,savedAt:new Date().toISOString()})
    burst()
    if(turn.m!=='court') sound.hit(run.combo)
    if(run.combo===3) sound.feverStart()
    toast((run.combo>=3?'🔥 FEVER　':'')+'COMBO ×'+run.combo+'　🐟 +'+points+' XP')
  } else {
    shake()
    if(turn.m!=='court') sound.cringe()
  }
  score()
  save()
  if(run.mode==='court' && (!run.hp || !run.enemy)) {
    run.finalReaction=lines
    return summary()
  }
  const last=run.index+1===run.queue.length
  $('#result').innerHTML=`<article class="${win?'good':'bad'}"><h2>${esc(label)}　+${points} XP</h2>
    ${lines.filter(Boolean).map(l=>'<p>'+esc(l)+'</p>').join('')}
    <button id="again">🔊 重听</button> <button id="next" class="primary">${last?'结算战绩':'下一题'} →</button></article>`
  $('#again').onclick=replay
  $('#next').onclick=()=>{
    sound.lockIn()
    if(last) summary()
    else {run.index++;render()}
  }
  $('#result').scrollIntoView({behavior:'smooth',block:'nearest'})
}
function summary() {
  leave()
  const {queue,correct,mode,xp,max}=run
  const court=mode==='court'
  const defeated=court && !run.hp
  const ko=court && !defeated && !run.enemy
  const played=run.index+1
  const ratio=(3*correct-run.lost)/(3*played)
  const rank=defeated?'C':ko || ratio===1?'S':ratio>=.75?'A':ratio>=.5?'B':'C'
  const outcome=defeated?'当庭社死败诉！DEFEATED':ko?'全胜 KO 绝杀！':''
  const verdict=court?queue[0].e.court.ranks[rank]:null
  const title=mode==='rush'?'今日盲盒':ep(selected)+' '+names[modes.indexOf(mode)]
  if(mode!=='rush') {
    const best=state.cleared[selected.slug]??={}
    best[mode]=court?(rankOrder[best.court]>rankOrder[rank]?best.court:rank):Math.max(best[mode]||0,mode==='echo'?correct:xp)
    save()
  }
  app.getAnimations().forEach(animation=>animation.cancel())
  $('#toast').textContent=''
  sound.rankReveal(rank)
  if(!defeated) burst()
  const result=title+' · '+rank+' 级 · '+xp+' XP · 命中率 '+Math.round(ratio*100)+'%'
  app.innerHTML=`<section class="summary"><small>${esc(title)}　/　FINAL SCORE</small>${outcome?'<h2 class="outcome">'+outcome+'</h2>':''}<strong>${rank}</strong>
    <h2>${esc(verdict?.title||'本局结算')}</h2>
    ${court?`<p>${esc(verdict.roast)}</p>我方 HP ${run.hp}　对手 HP ${run.enemy}`:''}
    ${(run.finalReaction||[]).map(line=>'<p>'+esc(line)+'</p>').join('')}
    <h2>得分 ${xp}　🐟 +${xp} XP</h2><p>命中率 ${Math.round(ratio*100)}% · ${mode==='echo'?'❤️ '+(3*played-run.lost)+'/'+3*played:correct+'/'+played}　最高连击 ×${max}</p>
    <button id="retry" class="${defeated?'appeal':''}">${defeated?'再上诉一把':'再来一把'}</button> <button class="primary" id="next">冲下一关 →</button>
    <button id="book">偷师本</button> <button id="share">复制战绩去吹牛</button> <button id="home">返回大厅</button></section>`
  $('#home').onclick=hub
  $('#book').onclick=openVault
  $('#retry').onclick=()=>start(mode)
  $('#next').onclick=()=>{
    if(mode==='echo') selected=episodes[(episodes.indexOf(selected)+1)%episodes.length]
    start(modes[(modes.indexOf(mode)+1)%3])
  }
  $('#share').onclick=async()=>{
    const message='海鸥英语游乐场｜'+result+' '+location.href
    try {await navigator.clipboard.writeText(message);toast('战绩已复制！')}
    catch {prompt('长按复制战绩',message)}
  }
}
function silence() {
  stop()
  if(turn?.voice) fingers('麦克风已暂停')
  else stopMic()
}
function openVault() {
  silence()
  vault.showModal()
  $('#search').value=''
  list()
}
function list() {
  const query=$('#search').value.trim().toLowerCase()
  const items=state.vault.filter(v=>[v.slug,v.phrase,v.meaningZh,v.exampleEn].join(' ').toLowerCase().includes(query))
  $('#saved').innerHTML=items.map((v,i)=>`<article><small>${esc(v.slug)}</small><h2>${esc(v.phrase)}</h2>
    ${esc(v.meaningZh)}<p>${esc(v.exampleEn)}</p><p>${esc(v.tipZh)}</p>
    <button data-play="${i}">🔊 播放原声</button> <button data-remove="${i}">移除</button></article>`).join('')||'<p>这里还没有匹配的表达，去闯关捞几句吧！</p>'
  $('#saved').onclick=e=>{
    const {play:index,remove}=e.target.dataset
    if(index!=null) play(items[index])
    if(remove!=null) {
      stop()
      state.vault=state.vault.filter(v=>v!==items[remove])
      save()
      list()
    }
  }
}
$('#open').onclick=openVault
$('#search').oninput=list
$('#close').onclick=()=>vault.close()
vault.onclose=stop
$('#reset').onclick=()=>{
  if(!confirm('清空本机全部鱼干、徽章、连胜和表达？此操作无法撤销。')) return
  state=fresh()
  save()
  vault.close()
  hub()
}
document.addEventListener('visibilitychange',()=>{if(document.hidden) silence()})
window.addEventListener('pagehide',silence)
document.addEventListener('keydown',e=>{
  if(vault.open || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return
  if(e.key==='Escape') return hub()
  if(!turn) return
  if(e.code==='Space') {e.preventDefault();replay()}
  if(e.key.toLowerCase()==='s' && turn.m==='sniper') $('#slow').click()
  if(/^[1-9]$/.test(e.key)) document.querySelectorAll('#choices button')[Number(e.key)-1]?.click()
})
init()
