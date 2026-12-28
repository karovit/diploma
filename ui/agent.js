import {icon} from './interface.js'
import {num} from './plot.js'

const $=id=>document.getElementById(id)
const uuid=()=>crypto.randomUUID().replaceAll('-','')
const welcome='Могу оценить сетку и объяснить расчёт. Учитываю текущие параметры и переписку в этом чате.'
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
export function setupAssistant({current,validate,fetchJson,load,solve,studies,workspace,busy,openGrid}){
  const panel=$('assistant'), log=$('transcript'), prompt=$('prompt')
  let id,storageKey,timer,working=false,lastPaint=''
  const chats=$('chatList')
  const profileKey='diploma-api-profile'
  const profile=$('chatProfile')
  let profiles=[]
  function keyHint(){
    const item=profiles.find(p=>p.id===profile.value)
    $('keyStatus').textContent=item?.configured?'API получит сообщение, контекст чата и сводку проекта.':'Укажите ключ в настройках.'
  }
  profile.onchange=()=>{localStorage.setItem(profileKey,profile.value);keyHint()}
  async function checkKey(){
    $('keyStatus').textContent='Проверяю настройки…'
    try{
      const config=await fetchJson('/agent/config')
      profiles=config.profiles
      profile.replaceChildren(...profiles.map(p=>new Option(p.name,p.id)))
      const saved=localStorage.getItem(profileKey)
      profile.value=profiles.some(p=>p.id===saved)?saved:config.active
      keyHint()
    }catch(e){$('keyStatus').textContent=e.message}
  }
  checkKey()
  $('recheck').onclick=()=>$('settingsBtn').click()
  document.addEventListener('keySaved',()=>{localStorage.removeItem(profileKey);checkKey()})
  const storage=()=>localStorage.setItem(storageKey,id)
  const post=(url,body)=>fetchJson(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  function error(msg=''){
    $('chatError').textContent=msg
    $('chatError').hidden=!msg
  }
  function lock(enabled){
    working=enabled
    chats.disabled=profile.disabled=enabled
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
  async function listChats(){
    const key=id, asset=current()?.mesh.geometry.asset
    if(!asset)return
    try{
      const rows=await fetchJson('/chats/'+asset)
      if(id!==key)return
      if(!rows.some(row=>row.id===id))rows.unshift({title:'Текущий чат',id})
      chats.replaceChildren(...rows.map(row=>new Option(row.title,row.id)))
      chats.value=id
      chats.hidden=rows.length<2
    }catch(e){error(e.message)}
  }
  function selectChat(key){
    clearTimeout(timer)
    id=key
    storage();lastPaint='';prompt.value='';expanded.clear();error();paint([]);refresh();listChats()
  }
  chats.onchange=()=>selectChat(chats.value)
  function context(){
    const c=current()
    if(!c?.edges)return
    const g=c.mesh.geometry
    const key='diploma-chat-'+g.asset
    if(storageKey!==key){
      storageKey=key
      selectChat(localStorage.getItem(key)||uuid())
    }
    $('context').textContent=$('fileName').textContent+' · '+num(g.length_mm)+' × '+num(g.height_mm)+' × '+num(c.thickness_mm)+' мм · '+num(c.force_N)+' Н'
  }
  function suggest(text){
    prompt.value=text
    prompt.focus({preventScroll:true})
  }
  async function display(t,manual){
    if(busy()||studies.running()||(manual&&working))return
    if(t.study){
      await studies.restore(await fetchJson('/study/'+t.study+'/experiment.json'))
    }else{
      studies.route('model')
      if(t.run)await solve(t.run)
      else if(t.grid)await openGrid(t.preview, t.grid)
      else if(t.preview)load(t.preview)
    }
    if(manual&&window.innerWidth<=1100)toggle(false)
  }
  const expanded=new Map()
  const elapsed=ms=>ms<1?'<1 мс':ms<1000?Math.round(ms)+' мс':num(ms/1000,3)+' с'
  function timeline(t){
    const running=t.status==='working',ok=t.status==='done'
    const steps=t.steps||t.events.map(label=>({label}))
    if(!steps.length)return
    const block=element('details','','timeline '+(running?'running':ok?'success':'stopped'))
    block.open=expanded.get(t.id)??true
    const summary=element('summary','')
    summary.innerHTML=icon(running?'clock':ok?'check':'stop')
    const title=running?'Выполняется':ok?'Выполнено':t.status==='cancelled'?'Остановлено':t.status==='partial'?'Частично':'Ошибка'
    summary.append(element('b',title))
    const end=steps.at(-1).ended
    if(end)summary.append(element('span',elapsed(Date.parse(end)-Date.parse(t.created))))
    else if(running){
      const time=element('span','')
      time.dataset.since=t.created;summary.append(time)
    }
    summary.insertAdjacentHTML('beforeend',icon('down'))
    summary.onclick=()=>expanded.set(t.id,!block.open)
    const list=element('ol','')
    steps.forEach((step,i)=>{
      const last=i===steps.length-1
      const row=element('li','',last&&!ok?running?'current':'failed':'complete')
      const dot=element('span','','dot')
      dot.innerHTML=last&&!ok?running?'':icon('close'):icon('check')
      row.append(dot,element('span',step.label))
      if(step.ended)row.append(element('small',elapsed(Date.parse(step.ended)-Date.parse(step.started))))
      list.append(row)
    })
    block.append(summary,list)
    if(t.total){
      const progress=element('progress','')
      progress.max=t.total;progress.value=t.progress||0
      block.append(element('div','Точек выполнено · '+(t.progress||0)+' из '+t.total,'pointCount'),progress)
    }
    return block
  }
  function tick(){
    for(const clock of log.querySelectorAll('[data-since]'))clock.textContent=elapsed(Math.max(0,Date.now()-Date.parse(clock.dataset.since)))
  }
  const remote=t=>t.provider&&t.provider!=='local'
  const count=n=>n.toLocaleString('ru-RU')
  const pending=t=>t.status==='working'&&t.tokens==null
  function tokenMeter(turns){
    const meter=$('tokenMeter'),calls=turns.filter(remote)
    meter.hidden=!calls.length
    const last=calls.at(-1)
    const sum=calls.reduce((total,t)=>total+(t.tokens??0),0)
    const incomplete=calls.some(t=>t.tokens==null&&!pending(t))
    const current=!last?'—':pending(last)?'ожидание…':last.tokens==null?'нет данных':count(last.tokens)
    const total=incomplete?(sum?'≥ '+count(sum):'нет данных'):count(sum)
    meter.replaceChildren(element('b','Токены'),element('span','За запрос · '+current),element('span','За чат · '+total))
    meter.title='Расход по данным API для текущего диалога. Включает инструкции и описание функций.'
  }
  function tokenLine(t){
    const parts=[]
    if(t.input_tokens!=null)parts.push('Вход '+count(t.input_tokens))
    if(t.output_tokens!=null)parts.push('Выход '+count(t.output_tokens))
    if(t.tokens!=null)parts.push('Всего '+count(t.tokens))
    return element('div',parts.length?'Токены · '+parts.join(' · '):pending(t)?'Ожидаю расход токенов от API…':'API не сообщил расход токенов','tokenLine')
  }
  function paint(turns){
    const key=JSON.stringify(turns.at(-1))
    if(lastPaint===key){tick();return}
    lastPaint=key
    const atBottom=log.scrollTop+log.clientHeight>=log.scrollHeight-64
    const original=log.scrollTop
    tokenMeter(turns)
    log.replaceChildren()
    if(!turns.length){
      const intro=element('div','','intro')
      intro.innerHTML='<span class="agentMark">'+icon('spark')+'</span><h3>Что рассчитаем?</h3>'
      intro.append(element('p',welcome))
      for(const [symbol,label,cmd] of [['cube','Показать параметры','Покажи параметры'],
        ['mesh','Проверить качество сетки','Оцени качество текущей сетки без перестроения'],['chart','Исследовать нагрузку','Сила от 2 до 8 кН с шагом 2 кН']]){
        const b=button(label,()=>suggest(cmd))
        b.insertAdjacentHTML('afterbegin',icon(symbol))
        b.insertAdjacentHTML('beforeend',icon('corner'))
        intro.append(b)
      }
      log.append(intro)
    }
    for(const [i,t] of turns.entries()){
      log.append(element('article',t.text,'userMsg'))
      const reply=element('article','','agentReply')
      const header=element('div','','replyHead')
      header.innerHTML=icon('spark')+'<b>Агент</b>'
      const info=t.history_messages?' · Контекст '+t.history_messages+' сообщ.'+(t.summary_items?' + сводка':''):''
      header.append(element('span',remote(t)?'API'+info:'Архив'))
      reply.append(header)
      if(i!==turns.length-1&&!expanded.has(t.id))expanded.set(t.id,false)
      const track=timeline(t)
      if(track)reply.append(track)
      log.append(reply)
      if(t.status==='working'){
        if(remote(t))reply.append(tokenLine(t))
        if(t.study)reply.append(button('Остановить после точки',async e=>{
          e.currentTarget.disabled=true
          try{await post('/study/'+t.study+'/stop',{})}catch(ex){error(ex.message)}
        }))
        continue
      }
      const answer=t.provider==='openrouter'?t.answer.replace(/openrouter/gi,'API'):t.answer
      if(t.tool==='reply')reply.append(element('div','Ответ модели · без запуска инструментов','tokenLine'))
      reply.append(element('div',answer,t.status==='error'?'warning':'answer'))
      if(remote(t))reply.append(tokenLine(t))
      const link=(label,target)=>{
        const b=button(label,()=>display(target,true).catch(ex=>error(ex.message)))
        b.insertAdjacentHTML('beforeend',icon('arrow'))
        reply.append(b)
      }
      if(t.version)reply.append(element('div','Сетка №'+t.version,'tokenLine'))
      if(t.run)link('Открыть расчёт',t)
      if(t.study)link('Открыть эксперимент',t)
      if(t.preview)link(t.grid?'Открыть сетку':'Показать схему',t)
      for(const item of t.links||[])link(item.title,{run:item.id})
    }
    tick()
    log.scrollTop=atBottom?log.scrollHeight:original
  }
  async function refresh(request){
    clearTimeout(timer)
    try{
      const snapshot=await fetchJson('/agent/'+id)
      if(snapshot.id!==id)return
      if(snapshot.asset&&snapshot.asset!==current()?.mesh.geometry.asset){
        selectChat(uuid())
        return
      }
      const last=snapshot.turns.at(-1)
      paint(snapshot.turns)
      if(last?.status==='working'){
        lock(true)
        timer=setTimeout(()=>refresh(request||last.id),220)
        return
      }
      if(last?.id===request&&last&&['done','partial','cancelled'].includes(last.status)&&(last.run||last.preview||last.study)){
        await display(last,false)
      }
      lock(false)
      if(request)listChats()
    }catch(e){lock(false);error(e.message)}
  }
  async function send(text){
    if(working||!text)return
    if(busy()||studies.running()){error('Дождитесь завершения текущего расчёта.');return}
    const c=current(),issue=validate(c)
    if(issue){error(issue);return}
    if(!profiles.find(p=>p.id===profile.value)?.configured){error('Настройте подключение API.');return}
    const request=uuid()
    lock(true);error()
    try{
      await post('/agent',{conversation:id,request,text,case:c,...workspace(),provider:"api",profile:profile.value})
      prompt.value=''
      log.scrollTop=log.scrollHeight
      await refresh(request)
    }catch(e){lock(false);error(e.message)}
  }
  for(const [image,label,cmd] of [['mesh','Сетка','Построй качественную сетку'],['play','Расчёт','Рассчитай'],['chart','Сходимость','Проверь сходимость 2%']]){
    const b=button(label,()=>suggest(cmd))
    b.insertAdjacentHTML('afterbegin',icon(image))
    $('quick').append(b)
  }
  $('agentBtn').onclick=()=>toggle(panel.hidden)
  $('closeChat').onclick=()=>toggle(false)
  $('newChat').onclick=()=>selectChat(uuid())
  $('commands').onclick=()=>suggest('Помощь')
  $('chatForm').onsubmit=e=>{e.preventDefault();send(prompt.value.trim())}
  prompt.onkeydown=e=>{
    if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send(prompt.value.trim())}
  }
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden)toggle(false)})
  return {context}
}
