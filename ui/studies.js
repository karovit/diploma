import {num} from './plot.js'

const $=id=>document.getElementById(id)
const names={cad:'Деталь STEP',plate:'Сплошная пластина',plate_hole:'Пластина с отверстием',beam:'Консольная балка'}
const parameters={diameter_mm:'Диаметр, мм',thickness_mm:'Толщина, мм',length_mm:'Длина, мм',
  height_mm:'Высота, мм',force_N:'Сила, Н',E_MPa:'Модуль Юнга, МПа',nu:'Коэф. Пуассона'}
const metrics={mises:'Макс. по Мизесу, МПа',displacement:'Макс. |u|, мм',end:'Перемещение торца, мм',
  pole:'σₓₓ у отверстия, МПа',kt:'Kₜ по полному сечению',net:'Kₜ по ослабленному сечению',change:'Изменение, %'}
const statuses={running:'Идёт расчёт',stable:'Критерий выполнен',limit:'Достигнут лимит сеток',
  done:'Серия завершена',partial:'Выполнено частично',cancelled:'Остановлено',failed:'Ошибка расчёта',interrupted:'Прервано'}
const escape=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const option=(k,text)=>'<option value="'+k+'">'+text+'</option>'
const label=(key,text,v)=>'<label>'+text+'<input id="'+key+'" type="number" required step="any" value="'+v+'"></label>'
const date=d=>new Date(d).toLocaleString('ru-RU')
const fmt=v=>num(v,6)
const action=(id,text)=>'<button type="button" data-open="'+id+'">'+text+'</button>'
const table=(headers,rows)=>'<table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join('')+
  '</tr></thead><tbody>'+rows.map(cells=>'<tr>'+cells.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table>'
function pressed(root,key,value){
  $(root).querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b.dataset[key]===value))
}
function chart(rows,metric){
  const pts=rows.filter(r=>r[metric]!=null)
  if(!pts.length){$('chart').innerHTML='<p>Пока нет значений для графика.</p>';return}
  const xs=pts.map(r=>r.x),ys=pts.map(r=>r[metric])
  const xmin=Math.min(...xs),xmax=Math.max(...xs)
  let low=Math.min(...ys),high=Math.max(...ys)
  const pad=high-low<Math.max(1e-10,Math.abs(high)*1e-7)?Math.max(0.01,Math.abs(high)*.05):(high-low)*.12
  low-=pad;high+=pad
  const x=r=>xmin===xmax?404:90+638*(r.x-xmin)/(xmax-xmin)
  const y=r=>212-178*(r[metric]-low)/(high-low)
  const text=(cx,cy,v,anchor='middle')=>'<text x="'+cx+'" y="'+cy+'" text-anchor="'+anchor+'">'+v+'</text>'
  let svg='<svg viewBox="0 0 775 254" aria-label="'+metrics[metric]+'">'
  for(let i=0;i<=4;i++){
    const y0=212-178*i/4
    svg+='<path stroke="#dce6ec" d="M90 '+y0+'H730"/>'+text(79,y0+4,num(low+(high-low)*i/4,5),'end')
  }
  let path='',move=true
  for(const r of rows){
    if(r[metric]==null){move=true;continue}
    path+=(move?'M':'L')+x(r)+' '+y(r);move=false
  }
  svg+='<path fill="none" stroke="#087c75" stroke-width="2.5" d="'+path+'"/>'
  for(const r of pts){
    const title=fmt(r.x)+' → '+fmt(r[metric])
    svg+=text(x(r),235,num(r.x,4))+'<g class="dot" role="button" tabindex="0" data-open="'+r.run+
      '" aria-label="Открыть '+title+'" transform="translate('+x(r)+' '+y(r)+')"><title>'+title+
      '</title><circle r="13" fill="transparent"/><circle class="mark" r="5.2" stroke="white" stroke-width="2" fill="#00796e"/>'+
      text(0,-12,num(r[metric],4))+'</g>'
  }
  $('chart').innerHTML=svg+'</svg>'
}
export function setupStudies({current,validate,load,solve,fetchJson,busy}){
  let page='model',mode='sweep',model,study=null,syncing=false,poll=0,waiting=false
  let baseChanged=false,archive, list='runs',chosen=new Set(),asset
  const running=()=>waiting||study?.status==='running'
  const post=(url,data)=>fetchJson(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
  function message(text=''){
    $('studyError').hidden=!text
    $('studyError').textContent=text
  }
  function route(to){
    if(to==='studies'&&!current())return
    if(to==='studies'&&study&&baseChanged){
      baseChanged=false
      syncing=true
      load(study.plan.case)
      configure(study.plan)
      syncing=false
    }
    document.body.classList.remove('wide','drawer')
    page=to;document.body.dataset.page=to
    pressed('pages','page',to)
    $('single').hidden=to!=='model';$('studies').hidden=to!=='studies'
    $('archive').hidden=to!=='history'
    document.querySelector('main').hidden=to==='history'
    if(to==='history')refresh()
    if(to==='studies'&&!study)hint()
    window.scrollTo(0,0)
  }
  $('pages').onclick=e=>{const page=e.target.closest('[data-page]')?.dataset.page;if(page)route(page)}
  function clear(){
    if(running())return
    study=null
    baseChanged=false
    $('results').hidden=true
    message()
  }
  function configure(saved){
    const c=current()
    if(!c)return
    model=c.name
    asset=c.mesh.geometry.asset
    $('baseModel').textContent=names[model]
    pressed('modes','mode',mode)
    const hole=model==='plate_hole'
    if(mode==='sweep'){
      const param=saved?.parameter||(hole?'diameter_mm':'thickness_mm')
      const opts=Object.keys(parameters).filter(k=>(hole||k!=='diameter_mm')&&(!c.edges||!['length_mm','height_mm'].includes(k)))
      $('controls').innerHTML='<label>Изменяемая величина<select id="parameter">'+
        opts.map(k=>option(k,parameters[k])).join('')+'</select></label>'+
        label('start','От',0)+label('stopValue','До',0)+label('step','Шаг',1)+
        (hole?label('seriesHole','Шаг у отверстия, мм',saved?.case.mesh.hole_mm??Math.min(c.mesh.hole_mm,0.75)):'')
      $('parameter').value=param
      if(saved){
        $('start').value=saved.start;$('stopValue').value=saved.stop;$('step').value=saved.step
      }else range()
      $('parameter').onchange=()=>{range();clear();hint()}
    }else{
      $('controls').innerHTML=label('initial','Общий шаг, мм',c.mesh.bulk_mm)+
        (hole?label('initialHole','У отверстия, мм',c.mesh.hole_mm):'')+
        label('factor','Делитель шага',saved?.factor??1.5)+label('tolerance','Допуск, %',saved?.tolerance??2)+
        label('levels','Макс. сеток',saved?.levels??5)
      Object.assign($('levels'),{min:3,max:5,step:1})
      Object.assign($('factor'),{min:1.000001,max:4})
      Object.assign($('tolerance'),{min:.000001,max:100})
    }
    hint()
  }
  function range(){
    const k=$('parameter').value,c=current()
    const a={...c.mesh.geometry,...c,...c.material}[k]||1
    const values=k==='diameter_mm'?[10,100,10]:k==='nu'?[.2,.4,.05]:[.5*a,1.5*a,.25*a]
    ;['start','stopValue','step'].forEach((id,i)=>$(id).value=Number(values[i].toPrecision(12)))
    if($('seriesHole'))$('seriesHole').value=k==='diameter_mm'?Math.min(c.mesh.hole_mm,0.75):c.mesh.hole_mm
  }
  const read=id=>$(id).valueAsNumber
  function request(){
    const c=current()
    if(mode==='sweep'){
      if($('seriesHole'))c.mesh.hole_mm=read('seriesHole')
      return {kind:mode,case:c,parameter:$('parameter').value,start:read('start'),stop:read('stopValue'),step:read('step')}
    }
    c.mesh.bulk_mm=read('initial')
    if($('initialHole'))c.mesh.hole_mm=read('initialHole')
    return {kind:mode,case:c,factor:read('factor'),tolerance:read('tolerance'),levels:read('levels')}
  }
  function hint(){
    if(!$('controls').children.length)return
    const p=request()
    if(mode==='sweep'){
      const n=(p.stop-p.start)/p.step
      $('count').textContent=n>0&&n<=9.00000001&&Math.abs(n-Math.round(n))<1e-8?
        'Точек в серии · '+(Math.round(n)+1):'От 2 до 10 точек с равным шагом'
      $('hint').textContent='Меняется только выбранная величина. Остальные данные берутся из формы модели.'+
        (model==='plate_hole'?' Шаг у отверстия фиксирован для всей серии и задан здесь.':'')
    }else{
      $('count').textContent='Лимит сеток · '+(p.levels||'—')
      $('hint').textContent='Контролируем '+({cad:'среднее перемещение по силе',beam:'прогиб свободного торца',plate:'удлинение пластины',plate_hole:'среднее σₓₓ в полюсах отверстия'})[model]+
        '. Делим шаг сетки на заданный коэффициент до двух последовательных изменений в пределах допуска.'
    }
  }
  $('modes').onclick=e=>{
    const kind=e.target.dataset.mode
    if(!kind||running()||kind===mode)return
    clear();mode=kind;configure()
  }
  $('controls').oninput=()=>{clear();hint()}
  function changed(){
    if(syncing||running())return
    const c=current()
    const reset=model!==c.name||asset!==c.mesh.geometry.asset
    clear()
    if(reset||mode==='refine')configure()
    else hint()
  }
  function lock(){
    const on=running()
    $('form').inert=on
    $('controls').inert=on
    $('modes').inert=on
    $('launch').hidden=on
    $('stop').hidden=!on
    if(!on)$('stop').disabled=false
  }
  function showResult(first=false){
    const {rows,status,plan,id,total}=study, refine=plan.kind==='refine'
    const hole=plan.case.name==='plate_hole'
    const xname=refine?'Общий шаг, мм':parameters[plan.parameter]
    $('results').hidden=false
    $('outcome').textContent=statuses[status]+' · '+rows.length+' / '+total
    $('progress').hidden=status!=='running'
    $('progress').max=total;$('progress').value=rows.length
    $('csv').hidden=['running','interrupted'].includes(status)
    $('csv').href='/study/'+id+'/series.csv'
    $('axis').textContent=xname
    $('chartTitle').textContent=refine?'Сгущение сетки':'По точкам серии'
    if(first){
      const keys=Object.keys(metrics).filter(k=>(hole||!['net','kt','pole'].includes(k))&&(refine||k!=='change'))
      $('metric').innerHTML=keys.map(k=>option(k,metrics[k])).join('')
      $('metric').value=refine?(hole?'pole':'end'):hole?'kt':'mises'
    }
    $('metric').onchange=()=>chart(rows,$('metric').value)
    $('metric').onchange()
    $('graphPanel').hidden=!rows.some(r=>r.run)
    $('seriesTable').hidden=!rows.length
    const cols=[xname,'Элементы','Мизес, МПа','Макс. |u|, мм','Торец, мм']
    if(hole)cols.push('σₓₓ, МПа','Kₜ')
    if(hole&&refine)cols.push('У отверстия, мм')
    if(refine)cols.push('DOF','Δ, %')
    cols.push('Модель')
    $('seriesTable').innerHTML=table(cols,rows.map(r=>{
      if(r.error)return [fmt(r.x),escape(r.error),...Array(cols.length-2).fill('—')]
      const line=[fmt(r.x),num(r.triangles,8),fmt(r.mises),fmt(r.displacement),fmt(r.end)]
      if(hole)line.push(fmt(r.pole),fmt(r.kt))
      if(hole&&refine)line.push(fmt(r.local))
      if(refine)line.push(num(r.dof,8),r.finer===false?'Без сгущения':fmt(r.change))
      return [...line,action(r.run,'Открыть')]
    }))
    let note=study.message||''
    if(refine){
      note+=' '+(status==='stable'?'Два изменения подряд в пределах '+num(plan.tolerance)+' %. Это не оценка абсолютной погрешности.':
        status==='running'?'Сравниваются соседние сетки.':'Стабилизация не подтверждена.')
    }else if(hole)note+=' Kₜ рассчитан по полному сечению. σₓₓ взято в полюсах отверстия.'
    if(plan.case.name==='beam')note+=' Пиковые напряжения у заделки зависят от сетки.'
    $('conclusion').textContent=note
    lock()
  }
  async function track(id,first){
    clearTimeout(poll)
    try{
      study=await fetchJson('/study/'+id+'/experiment.json')
      waiting=false
      showResult(first)
      if(study.status==='running')poll=setTimeout(()=>track(id,false),650)
      else sessionStorage.removeItem('study')
    }catch(e){
      message(e.message);waiting=false;study=null;lock()
    }
  }
  $('plan').onsubmit=async e=>{
    e.preventDefault()
    if(running()||busy()){message('Дождитесь завершения текущего расчёта.');return}
    clear()
    const plan=request()
    const err=validate(plan.case)
    if(err){message(err);return}
    waiting=true;lock()
    try{
      const {id}=await post('/study',plan)
      sessionStorage.setItem('study',id)
      await track(id,true)
    }catch(e){message(e.message);waiting=false;lock()}
  }
  $('stop').onclick=async()=>{
    if(!study)return
    try{
      $('stop').disabled=true
      await post('/study/'+study.id+'/stop',{})
    }catch(e){message(e.message)}
  }
  async function restore(item){
    syncing=true
    try{
      baseChanged=false
      mode=item.plan.kind
      load(item.plan.case)
      configure(item.plan)
      study=item
      route('studies')
      message();showResult(true)
      if(item.status==='running'){
        sessionStorage.setItem('study',item.id)
        await track(item.id,false)
      }
    }finally{syncing=false}
  }
  async function open(id){
    if(busy())return
    syncing=true
    try{
      route('model')
      baseChanged=!!study
      await solve(id)
    }finally{syncing=false}
  }
  function selectRow(e){
    const id=e.target.closest('[data-open]')?.dataset.open
    if(id)open(id)
  }
  $('results').onclick=selectRow
  $('chart').onkeydown=e=>{
    if(e.key==='Enter'||e.key===' '){e.preventDefault();selectRow(e)}
  }
  function compare(){
    const items=archive.runs.filter(r=>chosen.has(r.id))
    $('comparison').hidden=items.length!==2||list!=='runs'
    if(items.length!==2)return
    const [a,b]=items
    const values=r=>[r.case.mesh.geometry.length_mm,r.case.mesh.geometry.height_mm,r.case.mesh.geometry.diameter_mm,
      r.case.thickness_mm,r.case.force_N,r.case.material.E_MPa,r.case.material.nu,r.bulk,r.local,r.triangles,
      r.dof,r.mises,r.displacement,r.end,r.pole,r.kt,r.net]
    const labels=['Длина, мм','Высота, мм','Диаметр, мм','Толщина, мм','Сила, Н','Модуль Юнга, МПа','Коэф. Пуассона',
      'Общий шаг, мм','У отверстия, мм','Элементы','DOF',metrics.mises,metrics.displacement,metrics.end,metrics.pole,metrics.kt,metrics.net]
    const v=values(a),w=values(b)
    const rows=labels.map((k,i)=>[k,fmt(v[i]),fmt(w[i]),v[i]==null||w[i]==null?'—':fmt(v[i]-w[i])])
    $('comparison').innerHTML='<h2>Сравнение расчётов</h2>'+table(['Параметр',names[a.case.name]+' · '+a.id.slice(0,6),
      names[b.case.name]+' · '+b.id.slice(0,6),'Первый − второй'],rows.filter(r=>r[1]!=='—'||r[2]!=='—'))
  }
  function archiveTable(){
    pressed('archiveTabs','list',list)
    const runs=list==='runs'
    const hasFile=item=>!!(runs?item.case:item.plan.case).mesh.geometry.asset
    $('legacyLabel').hidden=!archive[list].some(item=>!hasFile(item))
    const items=archive[list].filter(item=>$('legacy').checked||hasFile(item))
    $('archiveMessage').textContent=runs?'Выберите два расчёта для сравнения. Выбрано '+chosen.size+' из 2.':
      'Откройте серию, чтобы посмотреть график, восстановить настройки или запустить её заново.'
    const headers=runs?['Сравнить','Дата и модель','Сила, Н','Шаг, мм','Мизес, МПа','Макс. |u|, мм','Действия']:
      ['Дата','Модель','Исследование','Точек','Статус','Действия']
    $('archiveList').innerHTML=items.length?table(headers,items.map(r=>{
      if(!runs)return [date(r.created),names[r.plan.case.name],r.plan.kind==='sweep'?parameters[r.plan.parameter]:'Сходимость',
        r.rows.length+' / '+r.total,statuses[r.status],'<button data-study="'+r.id+'">Открыть</button>']
      const c=r.case,g=c.mesh.geometry
      return ['<input type="checkbox" aria-label="Сравнить '+r.id.slice(0,6)+'" value="'+r.id+'" '+(chosen.has(r.id)?'checked':'')+'>',
        names[c.name]+(c.clamp_left?' · заделка':'')+' · '+r.id.slice(0,6)+'<div class="sub">'+date(r.created)+' · '+[g.length_mm,g.height_mm,c.thickness_mm].map(fmt).join(' × ')+
        (g.diameter_mm?' · Ø '+fmt(g.diameter_mm):'')+'</div>',fmt(c.force_N),fmt(r.bulk),fmt(r.mises),fmt(r.displacement),
        action(r.id,'Открыть')+'<button data-repeat="'+r.id+'">Повторить</button>']
    })):'<p>Здесь появятся сохранённые результаты.</p>'
    compare()
  }
  async function refresh(){
    try{
      archive=await fetchJson('/history')
      archiveTable()
    }catch(e){$('archiveMessage').textContent=e.message}
  }
  $('legacy').onchange=()=>{chosen.clear();archiveTable()}
  $('refresh').onclick=refresh
  $('archiveTabs').onclick=e=>{if(e.target.dataset.list&&archive){list=e.target.dataset.list;archiveTable()}}
  $('archiveList').onchange=e=>{
    const id=e.target.value
    if(e.target.checked){
      if(chosen.size===2)chosen.delete(chosen.values().next().value)
      chosen.add(id)
    }else chosen.delete(id)
    archiveTable()
    if(chosen.size===2)$('comparison').scrollIntoView({behavior:'smooth',block:'start'})
  }
  $('archiveList').onclick=async e=>{
    const d=e.target.dataset
    if(d.open){
      if(!running()){clear();model=archive.runs.find(v=>v.id===d.open).case.name}
      await open(d.open)
      if(!running())configure()
      return
    }
    if(!d.study&&!d.repeat)return
    if(running()||busy()){
      $('archiveMessage').textContent='Дождитесь завершения текущего расчёта.'
      return
    }
    if(d.study)await restore(archive.studies.find(v=>v.id===d.study))
    if(d.repeat){
      load(archive.runs.find(v=>v.id===d.repeat).case)
      configure()
      route('model')
      await solve()
    }
  }
  return {changed,route,restore,running,async resume(){
    configure()
    const id=sessionStorage.getItem('study')
    if(id){
      try{
        const saved=await fetchJson('/study/'+id+'/experiment.json')
        if(saved.plan.case.edges)await restore(saved)
        else sessionStorage.removeItem('study')
      }
      catch{sessionStorage.removeItem('study')}
    }
  }}
}
