import {setupAssistant} from './agent.js'
import {setupStudies} from './studies.js'
import {show,num} from './plot.js'
const $=id=>document.getElementById(id)
let assistant, defaults, name, active, run, tab='view', busy=false, studies
const fields=[
 ['Геометрия',['length_mm','Длина','мм'],['height_mm','Высота','мм'],['thickness_mm','Толщина','мм'],['diameter_mm','Диаметр','мм']],
 ['Материал',['E_MPa','Модуль Юнга','МПа'],['nu','Коэф. Пуассона','']],
 ['Нагрузка',['force_N','Полная сила','Н']],
 ['Сетка',['bulk_mm','Общий шаг','мм'],['hole_mm','У отверстия','мм']]
]
function load(c){
  name=c.name
  $('model').value=name
  $('title').textContent=$('model').selectedOptions[0].textContent
  const values={...c.mesh.geometry,...c.material,...c.mesh,...c}
  $('inputs').innerHTML=fields.map(([group,...items])=>'<fieldset><legend>'+group+'</legend>'+
    items.filter(([id])=>values[id]!=null).map(([id,title,unit])=>{
      const bounds=id==='nu'?'min="-0.999999" max="0.499999"':id==='force_N'?'min="0"':'min="0.000001"'
      return '<label>'+title+'<span class="box"><input id="'+id+'" type="number" step="any" required '+bounds+
        ' value="'+values[id]+'"><span>'+unit+'</span></span></label>'
    }).join('')+'</fieldset>').join('')
  $('inputs').querySelector('#force_N').closest('label').style.gridColumn='1 / -1'
  edit(true)
}
$('toForm').onclick=()=>$('form').scrollIntoView({behavior:'smooth'})
function scrollUp(){window.scrollTo({top:0,behavior:'smooth'})}
$('toScheme').onclick=()=>{tab='geometry';render(true);scrollUp()}
const val=id=>$(id)?.valueAsNumber??null
function current(){
  return {name,material:{E_MPa:val('E_MPa'),nu:val('nu')},force_N:val('force_N'),thickness_mm:val('thickness_mm'),
    mesh:{geometry:{length_mm:val('length_mm'),height_mm:val('height_mm'),diameter_mm:val('diameter_mm')},
    bulk_mm:val('bulk_mm'),hole_mm:val('hole_mm')}}
}
function issue(msg){
  $('error').hidden=!msg
  $('error').textContent=msg||''
}
function validate(c){
  if(!$('form').checkValidity())return 'Проверьте заполнение полей и допустимые значения.'
  const g=c.mesh.geometry,d=g.diameter_mm,side=Math.min(g.length_mm,g.height_mm)
  if(d>=side)return 'Диаметр должен быть меньше длины и высоты пластины.'
  if(d&&c.mesh.hole_mm>Math.min(c.mesh.bulk_mm,(side-d)/4,Math.PI*d/16))
    return 'Уменьшите шаг сетки у отверстия.'
  if(g.length_mm*g.height_mm/(c.mesh.hole_mm||c.mesh.bulk_mm)**2>500000)
    return 'Сетка слишком мелкая. Увеличьте шаг.'
  return ''
}
function edit(reset=false){
  active=null;run=null;tab='geometry'
  const err=validate(current())
  issue(err);$('submit').disabled=busy||!!err
  render(reset)
  studies?.changed()
}
function metrics(items){
  $('metrics').innerHTML=items.map(([title,v,unit])=>'<div class="metric">'+title+
    '<strong>'+num(v,5)+' <small>'+unit+'</small></strong></div>').join('')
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
  if(s.hole){
    const m=s.hole
    html='<h2>Концентрация напряжений</h2>'+table(['Сечение','Номинал, МПа','Kₜ'],[
      ['Полное',num(m.nominal_gross_MPa),num(m.Kt_gross)],['Ослабленное',num(m.nominal_net_MPa),num(m.Kt_net)]])+
      '<p>На кромке σₓₓ сверху '+num(m.top_MPa,6)+' МПа, снизу '+num(m.bottom_MPa,6)+
      ' МПа. Для коэффициента взято среднее двух значений. Сходимость этой сетки отдельно не проверялась.</p>'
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
  assistant?.context()
  const s=active?.summary, preview=tab==='geometry'
  $('status').textContent=busy?'Расчёт…':s?'Рассчитано':'Предпросмотр'
  $('status').classList.toggle('pending',!s)
  document.querySelectorAll('#tabs button').forEach(btn=>{
    btn.disabled=!s&&btn.dataset.tab!=='geometry'
    btn.setAttribute('aria-pressed',btn.dataset.tab===tab)
  })
  $('verification').hidden=tab!=='checks';$('viewer').hidden=tab==='checks'
  $('field').hidden=preview;$('scheme').hidden=!preview;$('mesh').parentNode.hidden=preview
  $('export').hidden=!s;$('export').open=false
  $('timing').textContent=s?num(s.mesh.triangles)+' эл.  ·  '+num(s.dof,8)+' DOF  ·  '+num(s.elapsed_s,3)+' с':''
  $('note').textContent=!s?'Проверьте схему и запустите расчёт.':name==='beam'?
    'Пики у углов заделки зависят от сетки.':'Плоское напряжённое состояние · элементы P2'
  if(s){
    const last=s.hole?['Kₜ по полному сечению',s.hole.Kt_gross,'']:
      name==='beam'?['Прогиб торца',s.mean_end_along_force_mm,'мм']:['Удлинение',s.mean_end_along_force_mm,'мм']
    metrics([['Макс. по Мизесу',s.max_vertex_mises_MPa,'МПа'],['Макс. перемещение',s.max_nodal_displacement_mm,'мм'],last])
    if(tab==='checks')checks(s)
    $('downloads').innerHTML=[['report.png','Карты · PNG'],['checks.csv','Сравнение · CSV'],
      ['summary.json','Результаты · JSON'],['fields.npz','Поля · NPZ'],['case.json','Параметры · JSON']].map(
      ([file,title])=>'<a href="/run/'+run+'/'+file+'" download>'+title+'</a>').join('')
  }else $('metrics').replaceChildren()
  const input=current()
  const invalid=!!validate(input)
  $('stage').hidden=invalid;$('legend').hidden=invalid
  if(tab!=='checks'&&!invalid)show({input,data:active,field:$('field').value,mesh:$('mesh').checked,preview},reset)
}
async function fetchJson(url,options){
  const res=await fetch(url,options)
  if(!res.headers.get('Content-Type')?.includes('application/json'))throw Error('Сервер недоступен. Перезапустите приложение.')
  const result=await res.json()
  if(!res.ok)throw Error(result.error)
  return result
}
async function solve(saved){
  if(busy||(!saved&&validate(current())))return
  busy=true;issue('')
  const controls=[...$('form').querySelectorAll('button,input,select')]
  controls.forEach(c=>c.disabled=true)
  $('submit').querySelector('span').textContent='Выполняется расчёт…'
  render()
  try{
    const id=saved||(await fetchJson('/solve',{method:'POST',headers:{'Content-Type':'application/json'},
                     body:JSON.stringify(current())})).id
    const data=await fetchJson('/run/'+id+'/view.json')
    if(saved)load(data.summary.case)
    active=data;run=id;tab='view'
    if(!saved)scrollUp()
    sessionStorage.setItem('latest',id)
  }catch(e){
    sessionStorage.removeItem('latest')
    issue(e.message)
  }finally{
    busy=false
    controls.forEach(c=>c.disabled=false)
    $('submit').querySelector('span').textContent='Рассчитать'
    render(true)
  }
}
$('model').onchange=e=>load(defaults[e.target.value])
$('inputs').oninput=()=>edit(true)
$('reset').onclick=()=>load(defaults[name])
$('form').onsubmit=e=>{e.preventDefault();if(!$('single').hidden)solve()}
$('field').onchange=$('mesh').onchange=()=>render()
$('tabs').onclick=e=>{if(e.target.dataset.tab){tab=e.target.dataset.tab;render(true)}}
document.onclick=e=>{if(!e.target.closest('summary'))$('export').open=false}
try{
  defaults=await fetchJson('/examples')
  load(defaults.plate_hole)
  studies=setupStudies({current,validate,load,solve,fetchJson,busy:()=>busy})
  if(!sessionStorage.getItem('study'))await solve(sessionStorage.getItem('latest'))
  await studies.resume()
  assistant=setupAssistant({current,validate,fetchJson,load,solve,studies,
    run:()=>run,busy:()=>busy})
  assistant.context()
}catch(e){issue(e.message)}
