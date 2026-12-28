import {setupAssistant} from './agent.js'
import {setupStudies} from './studies.js'
import {show,num} from './plot.js'
import {icon,settings} from './interface.js'
import {qualityPanel,stepCase,edgeSelectors} from './mesh.js'
const $=id=>document.getElementById(id)
let assistant, initial, name, active, run, tab='geometry', busy=false, studies, grid
let cad,asset,improveQuality=false
const steps={
  geometry:['Геометрия','cube'],material:['Материал','material'],grid:['Сетка','mesh'],
  support:['Закрепление','support'],load:['Нагрузка','force'],view:['Результаты','chart'],checks:['Проверка','verify']
}
const groups=[['Модель','cube','geometry','material','grid'],['Граничные условия','analysis','support','load'],
  ['Решение','solution','view','checks']]
const fields={
  geometry:[['length_mm','Длина','мм'],['height_mm','Высота','мм'],['thickness_mm','Толщина','мм'],['diameter_mm','Диаметр','мм']],
  material:[['E_MPa','Модуль Юнга','МПа'],['nu','Коэф. Пуассона','']],
  grid:[['bulk_mm','Общий шаг','мм'],['hole_mm','У отверстия','мм']],
  load:[['force_N','Полная сила','Н']]
}
const keys=Object.keys(steps)
$('tree').innerHTML=groups.map(([title,image,...list])=>'<details open><summary>'+icon('down')+icon(image)+title+'</summary>'+
  list.map(k=>'<button type="button" data-step="'+k+'">'+icon(steps[k][1])+steps[k][0]+'<span>'+icon('check')+'</span></button>').join('')+'</details>').join('')
$('fold').onclick=()=>{
  const groups=[...$('tree').children],open=!groups.some(d=>d.open)
  groups.forEach(d=>d.open=open)
  $('fold').title=open?'Свернуть все группы':'Развернуть все группы'
  $('fold').setAttribute('aria-label',$('fold').title)
}
function showFileName(){
  const title=cad?.filename||(asset?'Деталь STEP':'Архивный расчёт')
  $('fileName').textContent=title
  $('fileName').title=title
}
function load(c){
  document.body.classList.remove('empty')
  $('studyTab').disabled=false
  $('agentBtn').disabled=!c.edges
  if(!c.edges&&!$('assistant').hidden)$('closeChat').click()
  initial=c
  name=c.name
  asset=c.mesh.geometry.asset
  if(asset)sessionStorage.setItem('geometry',asset)
  else sessionStorage.removeItem('geometry')
  improveQuality=!!c.mesh.improve_quality
  if(cad?.spec.geometry.asset!==asset)cad=null
  showFileName()
  const values={...c.mesh.geometry,...c.material,...c.mesh,...c}
  const beam=name==='beam'
  const note={geometry:c.edges?'Габариты из STEP. Укажите толщину, материал и нагрузку перед расчётом.':'',material:'Изотропный материал. Плоское напряжённое состояние.',
    load:c.edges?'Сила равномерно распределена по выбранной кромке.':'Равномерно по правому торцу, '+(beam?'вниз по оси Y.':'вправо по оси X.')}
  $('inputs').innerHTML=Object.entries(fields).map(([group,items])=>'<fieldset data-group="'+group+'">'+
    items.filter(([id])=>values[id]!=null).map(([id,title,unit])=>{
      const bounds=c.edges&&['length_mm','height_mm'].includes(id)?'readonly':id==='nu'?'min="-0.999999" max="0.499999"':id==='force_N'?'min="0"':'min="0.000001"'
      return '<label>'+title+'<span class="box"><input id="'+id+'" type="number" step="any" required '+bounds+
        ' value="'+values[id]+'"><span>'+unit+'</span></span></label>'
    }).join('')+(note[group]?'<p class="hint">'+note[group]+'</p>':'')+
    (group==='grid'?'<button type="button" id="autoGrid" class="secondary">'+icon('spark')+'Автоподбор по качеству</button>'+
      '<button type="button" id="generate" class="secondary">'+icon('mesh')+'По заданному шагу</button>'+
      '<label class="switch">Карта качества<input type="checkbox" id="paintQuality" checked></label>'+
      '<div id="qualityReport" hidden></div>':'')+'</fieldset>').join('')+
    '<fieldset data-group="support"><label>Левый торец<select id="support" '+(beam?'disabled':'')+'>'+
    (beam?'':'<option value="slide">Скользящая опора</option>')+
    '<option value="fixed">Жёсткая заделка</option></select></label><p class="hint" id="supportNote"></p></fieldset>'
  $('support').value=beam||c.clamp_left?'fixed':'slide'
  if(c.edges){
    $('support').parentElement.innerHTML='Заделка<select id="fixed"></select>'
    $('inputs').querySelector('[data-group="load"]').insertAdjacentHTML('afterbegin',
      '<label>Кромка нагрузки<select id="loaded"></select></label><label>Направление<select id="direction">'+
      ['x','-x','y','-y'].map(v=>'<option value="'+v+'">'+v.toUpperCase()+'</option>').join('')+'</select></label>')
    $('direction').value=c.edges.direction
    edgeSelectors(c,cad)
    if(!cad)fetchJson('/cad/'+asset).then(data=>{
      if(asset!==data.spec.geometry.asset)return
      cad=data;showFileName();edgeSelectors(c,data);render()
    }).catch(e=>issue(e.message))
  }
  $('generate').onclick=()=>buildGrid(false)
  $('autoGrid').onclick=()=>buildGrid(true)
  $('paintQuality').oninput=e=>{e.stopPropagation();render()}
  tab='geometry';angled=false
  if(grid?.key!==JSON.stringify(current().mesh))grid=null
  for(const id of ['length_mm','height_mm','bulk_mm','hole_mm'])if($(id))compactValue($(id),values[id])
  edit()
}
// Short display, exact STEP dimensions and Gmsh sizes until an actual edit.
function compactValue(el,value){
  el.value=Number(value.toPrecision(6))
  el.dataset.exact=value
  el.title=String(value)
}
const val=id=>$(id)?.dataset.exact!=null?Number($(id).dataset.exact):($(id)?.valueAsNumber??null)
function current(){
  if(!initial)return null
  return {name,...(asset?{clamp_left:true,edges:{fixed:$('fixed').value,loaded:$('loaded').value,direction:$('direction').value}}:name!=='beam'&&$('support').value==='fixed'?{clamp_left:true}:{}),material:{E_MPa:val('E_MPa'),nu:val('nu')},force_N:val('force_N'),thickness_mm:val('thickness_mm'),
    mesh:{...(improveQuality?{improve_quality:true}:{}),geometry:{...(asset?{asset}:{}),length_mm:val('length_mm'),height_mm:val('height_mm'),diameter_mm:val('diameter_mm')},
    bulk_mm:val('bulk_mm'),hole_mm:val('hole_mm')}}
}
function issue(msg){
  $('error').hidden=!msg
  $('error').textContent=msg||''
}
function validate(c){
  if(!c)return 'Сначала выберите геометрию.'
  if(!$('form').checkValidity())return 'Проверьте заполнение полей и допустимые значения.'
  if(c.edges&&c.edges.fixed===c.edges.loaded)return 'Для силы и заделки нужны разные кромки.'
  const g=c.mesh.geometry,d=g.diameter_mm,side=Math.min(g.length_mm,g.height_mm)
  if(d>=side)return 'Диаметр должен быть меньше длины и высоты пластины.'
  if(d&&c.mesh.hole_mm>Math.min(c.mesh.bulk_mm,(side-d)/4,Math.PI*d/16))
    return 'Уменьшите шаг сетки у отверстия.'
  if(Math.max(g.length_mm,g.height_mm)/c.mesh.bulk_mm>10000||g.length_mm*g.height_mm/(c.mesh.hole_mm||c.mesh.bulk_mm)**2>500000)
    return 'Сетка слишком мелкая. Увеличьте шаг.'
  return ''
}
function edit(){
  active=null;run=null;sessionStorage.removeItem('latest')
  if(grid?.key!==JSON.stringify(current().mesh))grid=null
  const err=validate(current())
  issue(err)
  render(true)
  studies?.changed()
}
function metrics(items){
  $('metrics').innerHTML=items.map(([id,title,v,unit])=>'<div class="metric"><div class="mIcon">'+icon(id)+
    '</div><div>'+title+'<strong>'+num(v,5)+' <small>'+unit+'</small></strong></div></div>').join('')
}
function table(headers,rows){
  return '<table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+
    rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table>'
}
function residual(x){return x?x.toExponential(2).replace('.',','):'0'}
function checks(s){
  const labels={deflection_mm:'Прогиб, мм',top_midspan_MPa:'Сверху при L/2, МПа',bottom_midspan_MPa:'Снизу при L/2, МПа',
                extension_mm:'Удлинение, мм',sigma_xx_MPa:'Среднее σₓₓ, МПа'}
  let html=''
  if(s.case.edges){
    html='<h2>Плоская деталь STEP</h2><p>Заделка на кромке №'+s.case.edges.fixed.slice(5)+', нагрузка на №'+s.case.edges.loaded.slice(5)+'.</p>'
  }else if(s.hole){
    const m=s.hole
    html='<h2>Концентрация напряжений</h2>'+table(['Сечение','Номинал, МПа','Kₜ'],[
      ['Полное',num(m.nominal_gross_MPa),num(m.Kt_gross)],['Ослабленное',num(m.nominal_net_MPa),num(m.Kt_net)]])+
      '<p>На кромке σₓₓ сверху '+num(m.top_MPa,6)+' МПа, снизу '+num(m.bottom_MPa,6)+
      ' МПа. Для коэффициента взято среднее двух значений. Сходимость этой сетки отдельно не проверялась.</p>'
  }else if(s.case.clamp_left&&name==='plate'){
    html='<h2>Жёсткая заделка</h2><p>Формула для свободного поперечного сужения здесь неприменима.</p>'
  }else{
    html='<h2>Сравнение с аналитикой</h2>'+table(['Показатель','МКЭ','Формула','Разница, %'],
      Object.entries(s.checks).map(([key,m])=>[labels[key],num(m.fem,6),num(m.reference,6),
      m.difference_pct!=null&&m.difference_pct<.0001?'&lt; 0,0001':num(m.difference_pct)]))
    if(name==='beam')html+='<p>Прогиб сравнивается с формулой Эйлера — Бернулли для тонкой балки. Напряжения взяты в среднем сечении, вдали от заделки.</p>'
  }
  const r=s.reaction,b=s.imbalance
  $('verification').innerHTML=html+'<h2>Равновесие</h2>'+table(['Величина','Реакция','Невязка'],[
    ['Ось X, Н',num(r.Fx_N),residual(b.Fx_N)],['Ось Y, Н',num(r.Fy_N),residual(b.Fy_N)],
    ['Момент, Н·мм',num(r.M_origin_Nmm),residual(b.M_Nmm)]])+
    '<p>Момент относительно нижней левой вершины. Минимальное качество треугольника '+num(s.mesh.min_quality)+'.</p>'
}
function render(reset=false){
  if(!initial){
    $('status').textContent=busy||'Геометрия не выбрана'
    $('dropHint').textContent=busy||'Перетащите сюда файл STEP или откройте его с компьютера.'
    $('chooseFile').disabled=!!busy
    return
  }
  const input=current(),invalid=validate(input),s=active?.summary, m=grid?.metrics
  assistant?.context()
  if(asset&&!invalid&&!busy){
    const draft={...workspace(),case:input,filename:cad?.filename}
    localStorage.setItem('diploma-work-'+asset,JSON.stringify(draft))
    localStorage.setItem('diploma-last',asset)
  }
  const result=tab==='view', verify=tab==='checks', fixed=asset||$('support').value==='fixed'
  $('supportNote').textContent=asset?'Зелёная кромка закреплена по X и Y. Проверьте выбор перед расчётом.':fixed?'На всём левом торце uₓ = uᵧ = 0.':'Слева uₓ = 0. В нижней левой точке также uᵧ = 0.'
  const needsLoad=asset&&!input.force_N&&!s
  $('status').textContent=busy|| (s?'Расчёт выполнен':invalid?'Проверьте данные':needsLoad?'Задайте нагрузку':'Готово к расчёту')
  $('status').classList.toggle('pending',!!busy||!!invalid||!!needsLoad)
  $('pending').hidden=!busy&&!invalid
  $('pending').textContent=busy||invalid
  $('plot').hidden=!!invalid
  $('form').querySelectorAll('fieldset').forEach(el=>el.hidden=el.dataset.group!==tab)
  $('resultProps').hidden=!result
  $('checkProps').hidden=!verify
  $('checkProps').textContent='Реакции и невязки вычислены по текущей модели. Для оценки сходимости откройте «Эксперименты».'
  $('stepLabel').textContent=steps[tab][0]
  const next=keys[keys.indexOf(tab)+1]
  $('next').hidden=verify||result
  $('next').disabled=!!invalid||!!busy
  $('next').innerHTML=(tab==='load'&&!s?'Рассчитать':next?steps[next][0]:'')+icon('arrow')
  $('tree').querySelectorAll('button').forEach(btn=>{
    const k=btn.dataset.step
    btn.disabled=!!busy||(!s&&['view','checks'].includes(k))
    btn.setAttribute('aria-current',k===tab?'step':'false')
    btn.querySelector('span').hidden=btn.disabled||!!invalid||(k==='grid'&&!grid)||(k==='load'&&!!needsLoad)
    if(k===tab)btn.parentElement.open=true
  })
  $('viewer').hidden=verify;$('verification').hidden=!verify
  $('export').hidden=!s;$('export').open=false
  $('submit').disabled=!!busy||!!invalid||$('form').inert
  $('submit').querySelector('span').textContent=busy||'Рассчитать'
  $('generate').disabled=!!busy||!!invalid
  $('autoGrid').disabled=!!busy||!!invalid
  qualityPanel(grid)
  $('projection').disabled=verify
  $('projection').setAttribute('aria-pressed',angled)
  $('timing').textContent=m?num(m.nodes,8)+' узлов   ·   '+num(m.triangles,8)+' эл.'+(s?'   ·   '+num(s.dof,8)+' DOF   ·   '+num(s.elapsed_s,3)+' с':''):''
  $('note').textContent=needsLoad?'Сетку можно строить без нагрузки':fixed?'Пики напряжений у заделки зависят от сетки':'Плоское напряжённое состояние'
  $('title').textContent=result?$('field').selectedOptions[0].textContent:steps[tab][0]
  $('subtitle').textContent=result?'Статический анализ  /  '+($('field').value==='u'||$('field').value==='shape'?'мм':'МПа'):
    ({geometry:'Размеры в миллиметрах',material:'Изотропная упругость',grid:m?'Треугольные элементы · P2':'Задайте шаг и постройте сетку',support:fixed?'Жёсткая заделка':'Скользящая опора',load:'Распределённая сила'})[tab]||''
  if(asset&&['geometry','load','support'].includes(tab))$('subtitle').textContent='STEP · Заделка №'+input.edges.fixed.slice(5)+' · Сила №'+input.edges.loaded.slice(5)+' по '+input.edges.direction.toUpperCase()
  if(tab==='grid'&&grid?.quality)$('subtitle').textContent=(improveQuality?'Улучшение формы':'По заданному шагу')+' · '+(m.passed?'Все элементы в допуске':'Вне порогов · '+m.failed)
  $('legend').hidden=!result||!!invalid||!$('colorbar').checked
  $('metrics').hidden=!!invalid
  const g=input.mesh.geometry
  if(s&&(result||verify)){
    const last=s.hole?['focus','Коэффициент Kₜ',s.hole.Kt_gross,'']:
      name==='beam'?['force','Прогиб торца',s.mean_end_along_force_mm,'мм']:['arrow',asset?'По направлению силы':'Удлинение',s.mean_end_along_force_mm,'мм']
    metrics([['gauge','Макс. по Мизесу',s.max_vertex_mises_MPa,'МПа'],['move','Макс. перемещение',s.max_nodal_displacement_mm,'мм'],last])
    if(verify)checks(s)
    $('downloads').innerHTML=[['report.png','Карты · PNG'],['checks.csv','Сравнение · CSV'],
      ['summary.json','Результаты · JSON'],['fields.npz','Поля · NPZ'],['case.json','Параметры · JSON']].map(
      ([file,title])=>'<a href="/run/'+run+'/'+file+'" download>'+title+'</a>').join('')
  }else if(tab==='grid'&&m){
    metrics([['focus','Узлы',m.nodes,''],['mesh','Элементы',m.triangles,''],['verify','Мин. качество',m.min_quality,'']])
  }else if(tab==='material'){
    metrics([['material','Модуль Юнга',input.material.E_MPa,'МПа'],['props','Коэф. Пуассона',input.material.nu,''],['cube','Толщина',input.thickness_mm,'мм']])
  }else if(tab==='support'||tab==='load'){
    const length=cad?.edges[input.edges?.loaded]?.length||g.height_mm
    metrics([['force','Полная сила',input.force_N,'Н'],['chart','По торцу',input.force_N/length,'Н/мм'],['support','Длина торца',length,'мм']])
  }else metrics([['part','Длина',g.length_mm,'мм'],['move','Высота',g.height_mm,'мм'],['material','Толщина',input.thickness_mm,'мм']])
  if(!verify&&!invalid)show({input,data:active,grid,cad,paintQuality:$('paintQuality').checked,field:$('field').value,mesh:$('mesh').checked,
    preview:!result,tab,angled:angled&&!$('projection').disabled,extremes:$('extremes').checked,bar:!$('legend').hidden},reset)
}
let angled=false
async function fetchJson(url,options){
  const res=await fetch(url,options)
  if(!res.headers.get('Content-Type')?.includes('application/json'))throw Error('Сервер недоступен. Перезапустите приложение.')
  const result=await res.json()
  if(!res.ok)throw Error(result.error)
  return result
}
function lock(text=false){
  busy=text
  for(const id of ['reset','inputs','importStep'])$(id).inert=!!busy
  for(const el of [$('reset'),$('importStep')])el.disabled=!!busy||$('form').inert
  render(!text)
}
function useGrid(data){
  improveQuality=!!data.spec.improve_quality
  compactValue($('bulk_mm'),data.spec.bulk_mm)
  if($('hole_mm'))compactValue($('hole_mm'),data.spec.hole_mm)
  if(JSON.stringify(current().mesh)!==grid?.key)edit()
  grid={...data,key:JSON.stringify(current().mesh)}
  tab='grid'
  render()
  $('qualityReport').scrollIntoView({block:'nearest'})
}
function workspace(){
  const page=document.body.dataset.page
  return {run:run||null,grid:grid?.id||null,stage:page==='model'?tab:page,
    field:tab==='view'?$('field').value:null}
}
async function savedGrid(c,id){
  if(!/^(import|(run:)?[a-f0-9]{32})$/.test(id))throw Error('Неверный номер сетки.')
  let data
  if(id==='import')data=await fetchJson('/cad/'+c.mesh.geometry.asset)
  else if(id.startsWith('run:')){
    const r=await fetchJson('/run/'+id.slice(4)+'/view.json')
    data={spec:r.summary.case.mesh,xy:r.xy,tri:r.tri,metrics:r.summary.mesh,quality:r.quality,bad:r.bad}
  }else data=await fetchJson('/grid/'+id)
  if(data.spec.geometry.asset!==c.mesh.geometry.asset||data.spec.bulk_mm!==c.mesh.bulk_mm||
    !!data.spec.improve_quality!==!!c.mesh.improve_quality)throw Error('Сетка не соответствует детали.')
  return {...data,id}
}
async function openGrid(c,id){
  const data=await savedGrid(c,id)
  load(c);useGrid(data)
}
async function buildGrid(auto=false){
  if(busy||validate(current()))return
  const mesh=current().mesh
  issue('');lock('Строим сетку…')
  try{
    const data=await fetchJson(auto?'/mesh/quality':'/mesh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(auto?mesh.geometry:{...mesh,improve_quality:false})})
    useGrid(data)
    return true
  }catch(e){issue(e.message);return false}
  finally{lock()}
}
function step(k){
  if(!initial||busy||!k)return
  if($('single').hidden)studies.route('model')
  if(tab!==k)angled=k==='view'
  tab=k;render(true)
  if(tab==='grid'&&grid)$('qualityReport').scrollIntoView({block:'nearest'})
  if(innerWidth<=760){
    if(k==='checks')document.body.classList.remove('drawer')
    else $('properties').scrollIntoView({block:'nearest'})
  }
}
async function solve(saved){
  if(busy||(!saved&&validate(current())))return
  if(!saved&&asset&&!current().force_N){
    step('load')
    if(innerWidth<=760)document.body.classList.add('drawer')
    $('force_N').select()
    return
  }
  issue('');lock(saved?'Открываем…':'Расчёт…')
  try{
    const id=saved||(await fetchJson('/solve',{method:'POST',headers:{'Content-Type':'application/json'},
                     body:JSON.stringify(current())})).id
    const data=await fetchJson('/run/'+id+'/view.json')
    if(saved)load(data.summary.case)
    active=data;run=id;tab='view';angled=true
    grid={id:'run:'+id,key:JSON.stringify(current().mesh),xy:data.xy,tri:data.tri,metrics:data.summary.mesh,quality:data.quality,bad:data.bad}
    sessionStorage.setItem('latest',id)
    if(innerWidth<=760)document.body.classList.remove('drawer')
  }catch(e){
    sessionStorage.removeItem('latest')
    issue(e.message)
  }finally{lock()}
}
$('tree').onclick=e=>step(e.target.closest('button')?.dataset.step)
$('next').onclick=async()=>{
  if(tab==='grid'&&!grid&&!await buildGrid())return
  if(tab==='load'&&!active)return solve()
  step(keys[keys.indexOf(tab)+1])
}
$('treeBtn').onclick=()=>document.body.classList.toggle(innerWidth<=760?'drawer':'noTree')
$('wide').onclick=()=>document.body.classList.toggle('wide')
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.body.classList.remove('drawer','wide')})
$('projection').onclick=()=>{angled=!angled;render(true)}
$('orbit').onclick=()=>{angled=true;render()}
$('inputs').oninput=e=>{
  delete e.target.dataset.exact
  e.target.removeAttribute('title')
  if(['bulk_mm','hole_mm'].includes(e.target.id))improveQuality=false
  edit()
}
$('chooseFile').onclick=$('importStep').onclick=()=>{if(!busy&&!$('form').inert)$('cadFile').click()}
$('cadFile').onchange=e=>{
  const file=e.target.files[0]
  e.target.value=''
  importFile(file)
}
const drop=$('dropZone')
drop.ondragover=e=>{e.preventDefault();drop.classList.add('dragging')}
drop.ondragleave=e=>{if(!drop.contains(e.relatedTarget))drop.classList.remove('dragging')}
drop.ondrop=e=>{
  e.preventDefault()
  drop.classList.remove('dragging')
  if(e.dataTransfer.files.length!==1){issue('Выберите один файл STEP.');return}
  importFile(e.dataTransfer.files[0])
}
function openGeometry(data){
  cad=data
  load(stepCase(data))
  grid={...data,id:'import',key:JSON.stringify(current().mesh)}
  render()
}
async function importFile(file){
  if(!file||busy||$('form').inert||studies.running())return
  if(!/\.st(e)?p$/i.test(file.name)){issue('Нужен файл .step или .stp.');return}
  if(!file.size||file.size>5000000){issue('Выберите STEP до 5 МБ.');return}
  issue('');lock('Импорт STEP…')
  try{
    const data=await fetchJson('/cad',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Geometry-Name':encodeURIComponent(file.name)},body:file})
    openGeometry(data)
    document.body.classList.remove('drawer','noTree')
    studies.route('model')
  }catch(e){issue(e.message)}
  finally{lock()}
}
$('reset').onclick=()=>{
  studies.route('model')
  if(asset&&cad)openGeometry(cad)
  else load(initial)
  if(innerWidth<=760)document.body.classList.add('drawer')
}
$('form').onsubmit=e=>{e.preventDefault();if(!$('single').hidden&&!$('form').inert)solve()}
$('resultProps').onchange=()=>render()
document.addEventListener('click',e=>{if(!e.target.closest('summary'))$('export').open=false})
new MutationObserver(()=>{
  for(const id of ['importStep','reset'])$(id).disabled=!!busy||$('form').inert
  $('submit').disabled=!!busy||$('form').inert||!!validate(current())
}).observe($('form'),{attributes:true,attributeFilter:['inert']})
async function resumeGeometry(key){
  if(busy||!key||!/^[a-f0-9]{32}$/.test(key))return
  issue('')
  lock('Открываем деталь…')
  $('resumeProject').disabled=true
  let latest
  try{
    const data=await fetchJson('/cad/'+key)
    const draft=JSON.parse(localStorage.getItem('diploma-work-'+key)||'null')
    if(!draft||draft.case?.mesh?.geometry?.asset!==key)openGeometry(data)
    else{
      const c=await fetchJson('/workspace',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(draft.case)})
      cad=data
      load(c)
      if(keys.includes(draft.stage)&&!['view','checks'].includes(draft.stage))tab=draft.stage
      if(draft.grid)grid={...await savedGrid(c,draft.grid),key:JSON.stringify(current().mesh)}
      if(/^[a-f0-9]{32}$/.test(draft.run)&&draft.grid==='run:'+draft.run)latest=draft.run
    }
  }catch(e){sessionStorage.removeItem('geometry');issue(e.message)}
  finally{lock();$('resumeProject').disabled=false}
  if(latest)await solve(latest)
}
settings(fetchJson)
try{
  const savedAsset=sessionStorage.getItem('geometry')
  studies=setupStudies({current,validate,load,solve,fetchJson,busy:()=>busy})
  assistant=setupAssistant({current,validate,fetchJson,load,solve,studies,openGrid,
    workspace,busy:()=>busy})
  render()
  await studies.resume()
  const last=localStorage.getItem('diploma-last')
  if(last){
    const draft=JSON.parse(localStorage.getItem('diploma-work-'+last)||'null')
    $('resumeProject').hidden=false
    $('resumeProject').textContent='Продолжить · '+(draft?.filename||'Последняя деталь')
    $('resumeProject').onclick=()=>resumeGeometry(last)
  }
  if(!initial&&savedAsset)await resumeGeometry(savedAsset)
}catch(e){issue(e.message)}
