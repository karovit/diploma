import {num} from './plot.js'

const $=id=>document.getElementById(id)
const uuid=()=>crypto.randomUUID().replaceAll('-','')
const names={beam:'Балка',plate:'Пластина',plate_hole:'Пластина с отверстием'}
const cloudWelcome='Опишите задачу своими словами. Для первой проверки попросите показать параметры. Сверьте выбранную модель и размеры перед расчётом.'
const welcome='Работаю локально по шаблонам команд. Беру параметры из формы. При смене модели использую учебный пример.\n\nВыберите пример, отредактируйте и отправьте его.'
function element(type,text,css=''){
  const el=document.createElement(type)
  el.textContent=text
  if(css)el.className=css
  return el
}
function button(text,click){
  const b=element('button',text)
  b.type='button'
  b.onclick=click
  return b
}
export function setupAssistant({current,validate,fetchJson,load,solve,studies,run,busy}){
  const panel=$('assistant'), log=$('transcript'), prompt=$('prompt')
  let id=localStorage.getItem('kontur-chat')||uuid(),timer,working=false,lastPaint=''
  const provider=$('provider')
  let turnsShown=[]
  const cloud=()=>provider.value==='openrouter'
  async function checkKey(){
    $('keyStatus').textContent='Проверяю настройки…'
    try{
      const config=await fetchJson('/agent/config')
      $('keyStatus').textContent=config.openrouter?'Ключ найден · openrouter/free':'Добавьте ключ в настройках'
    }catch(e){$('keyStatus').textContent=e.message}
  }
  provider.onchange=()=>{
    error()
    $('cloudNote').hidden=!cloud()
    if(cloud())checkKey()
    paint(turnsShown)
  }
  $('recheck').onclick=()=>$('settingsBtn').click()
  document.addEventListener('keySaved',()=>{if(cloud())checkKey()})
  const storage=()=>localStorage.setItem('kontur-chat',id)
  const post=(url,body)=>fetchJson(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  function error(msg=''){
    $('chatError').textContent=msg
    $('chatError').hidden=!msg
  }
  function lock(enabled){
    working=enabled
    provider.disabled=enabled
    $('send').disabled=enabled
    $('newChat').disabled=enabled
    $('commands').disabled=enabled
    $('form').inert=enabled||studies.running()
    $('plan').inert=enabled
  }
  function toggle(open){
    panel.hidden=!open
    document.body.classList.toggle('chatOpen',open)
    $('agentBtn').setAttribute('aria-expanded',String(open))
    if(open){log.scrollTop=log.scrollHeight;prompt.focus({preventScroll:true})}
  }
  function context(){
    const c=current(),g=c.mesh.geometry
    $('context').textContent=names[c.name]+' · '+num(g.length_mm)+' × '+num(g.height_mm)+' × '+num(c.thickness_mm)+' мм · '+num(c.force_N)+' Н'
  }
  function suggest(text){
    prompt.value=text
    prompt.focus({preventScroll:true})
  }
  async function display(t,manual){
    if(busy()||studies.running())return
    if(t.study){
      await studies.restore(await fetchJson('/study/'+t.study+'/experiment.json'))
    }else{
      studies.route('model')
      if(t.run)await solve(t.run)
      else if(t.preview)load(t.preview)
    }
    if(manual&&window.innerWidth<=1100)toggle(false)
  }
  function paint(turns){
    turnsShown=turns
    const key=provider.value+JSON.stringify(turns.at(-1))
    if(lastPaint===key)return
    lastPaint=key
    const atBottom=log.scrollTop+log.clientHeight>=log.scrollHeight-45
    log.replaceChildren()
    if(!turns.length){
      const intro=element('article',cloud()?cloudWelcome:welcome)
      for(const cmd of ['Рассчитай балку 500×25×5 мм сила 10 Н','Удвой толщину и сравни','Сила от 2 до 8 кН с шагом 2 кН']){
        intro.append(button(cmd,()=>suggest(cmd)))
      }
      log.append(intro)
    }
    for(const t of turns){
      log.append(element('article',t.text,'userMsg'))
      if(t.provider==='openrouter'){
        const label=['OpenRouter', t.model, t.tokens? t.tokens+' токенов':''].filter(Boolean).join(' · ')
        log.append(element('div',label,'providerInfo'))
      }
      if(t.events.length)log.append(element('div',t.events.map(e=>'✓ '+e).join('\n'),'steps'))
      if(t.status==='working'){
        log.append(element('div',t.study?'Выполнено '+(t.progress??0)+' из '+(t.total??'…'):
          t.events.length?'Расчёт выполняется…':t.provider==='openrouter'?'Жду ответ OpenRouter…':'Проверяю запрос…','steps pendingStep'))
        if(t.study)log.append(button('Остановить после точки',async e=>{
          e.target.disabled=true
          try{await post('/study/'+t.study+'/stop',{})}catch(ex){error(ex.message)}
        }))
        continue
      }
      const a=element('article',t.answer,t.status==='error'?'warning':'')
      const link=(label,target)=>a.append(button(label,()=>display(target,true).catch(ex=>error(ex.message))))
      if(t.run)link('Открыть расчёт',t)
      if(t.study)link('Открыть эксперимент',t)
      if(t.preview)link('Показать схему',t)
      for(const item of t.links||[])link(item.title,{run:item.id})
      log.append(a)
    }
    if(atBottom||working)log.scrollTop=log.scrollHeight
  }
  async function refresh(request){
    clearTimeout(timer)
    try{
      const snapshot=await fetchJson('/agent/'+id)
      if(snapshot.id!==id)return
      const last=snapshot.turns.at(-1)
      paint(snapshot.turns)
      if(last?.status==='working'){
        lock(true)
        timer=setTimeout(()=>refresh(request||last.id),400)
        return
      }
      if(last?.id===request&&last&&last.status==='done'&&(last.run||last.preview||last.study)){
        await display(last,false)
      }
      lock(false)
    }catch(e){lock(false);error(e.message)}
  }
  async function send(text){
    if(working||!text)return
    if(busy()||studies.running()){error('Дождитесь завершения текущего расчёта.');return}
    const c=current(),issue=validate(c)
    if(issue){error(issue);return}
    const request=uuid()
    lock(true);error()
    try{
      await post('/agent',{conversation:id,request,text,case:c,run:run(),provider:provider.value})
      prompt.value=''
      log.scrollTop=log.scrollHeight
      await refresh(request)
    }catch(e){lock(false);error(e.message)}
  }
  $('quick').append(button('Параметры',()=>suggest('Покажи параметры')),
    button('Расчёт',()=>suggest('Рассчитай')),button('Сходимость',()=>suggest('Проверь сходимость 2%')))
  $('agentBtn').disabled=false
  $('agentBtn').onclick=()=>toggle(panel.hidden)
  $('closeChat').onclick=()=>toggle(false)
  $('newChat').onclick=()=>{id=uuid();storage();lastPaint='';prompt.value='';error();paint([])}
  $('commands').onclick=()=>suggest('Помощь')
  $('chatForm').onsubmit=e=>{e.preventDefault();send(prompt.value.trim())}
  prompt.onkeydown=e=>{
    if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send(prompt.value.trim())}
  }
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden)toggle(false)})
  storage()
  refresh()
  return {context}
}
