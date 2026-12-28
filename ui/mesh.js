import {num} from './plot.js'

const $=id=>document.getElementById(id)
export function qualityPanel(grid){
  const panel=$('qualityReport'),m=grid?.metrics
  const visible=m?.passed!=null
  panel.hidden=!visible
  $('qualityKey').hidden=!visible||!$('paintQuality').checked||$('stage').parentElement.hidden||
    $('tree').querySelector('[aria-current="step"]')?.dataset.step!=='grid'
  if(!visible)return
  const t=m.targets
  panel.classList.toggle('warning',!m.passed)
  const rows=[
    ['Мин. качество',num(m.min_quality,4),'≥ '+num(t.quality),m.min_quality>=t.quality],
    ['Среднее Q',num(m.mean_quality,4),'идеал 1',true],
    ['Мин. угол',num(m.min_angle,4)+'°','≥ '+t.min_angle+'°',m.min_angle>=t.min_angle],
    ['Макс. угол',num(m.max_angle,4)+'°','≤ '+t.max_angle+'°',m.max_angle<=t.max_angle],
    ['Отношение сторон',num(m.max_ratio,3),'≤ '+t.ratio,m.max_ratio<=t.ratio]
  ]
  panel.innerHTML='<b>'+(m.passed?'Пороги выполнены':'Вне порогов · '+m.failed+' из '+m.triangles)+'</b>'+
    rows.map(([name,value,threshold,ok])=>'<div class="'+(ok?'':'miss')+'"><span>'+name+'</span><strong>'+value+'</strong><small>'+threshold+'</small></div>').join('')+
    (m.passed?'':'<p class="hint">Проверьте красные элементы. Уменьшите шаг или уточните контур около острых углов.</p>')
}

export function stepCase(data){
  const ids=Object.keys(data.edges).sort((a,b)=>Number(data.edges[a].curved)-Number(data.edges[b].curved))
  const straight=ids.filter(id=>!data.edges[id].curved)
  const sides=(straight.length>=2?straight:ids).sort((a,b)=>data.edges[a].x-data.edges[b].x)
  return {name:'cad',mesh:data.spec,material:{E_MPa:70000,nu:.33},thickness_mm:1,force_N:0,
    clamp_left:true,edges:{fixed:sides[0],loaded:sides.at(-1),direction:'x'}}
}

export function edgeSelectors(c,data){
  for(const id of ['fixed','loaded']){
    const element=$(id)
    const value=element.value||c.edges[id]
    const keys=data?Object.keys(data.edges):[value]
    element.replaceChildren(...keys.map(key=>{
      const e=data?.edges[key]
      const info=e?' · '+(e.curved?'Кривая':'Прямая')+' · '+num(e.length,4)+' мм':''
      return new Option('№'+key.slice(5)+info,key)
    }))
    element.value=value
  }
}
