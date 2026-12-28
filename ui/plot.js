import {Camera,boundary,outline,walls} from './orbit.js'
const camera=new Camera()
function transformPath(path,a,b,c,d,e,f){
  const target=new Path2D()
  target.addPath(path,new DOMMatrix([a,b,c,d,e,f]))
  return target
}
const canvas=document.querySelector('#plot'), ctx=canvas.getContext('2d')
const legend=document.querySelector('#legend'), tip=document.querySelector('#tip')
const palette=['#182187','#1645d8','#087dff','#02b7fc','#00d9d3','#21d790','#84de49','#e0ec30','#ffcf15','#ff7a11','#f1390c','#bd1023']
const colors=palette.map(c=>[1,3,5].map(i=>parseInt(c.slice(i,i+2),16)))
const lut=Array.from({length:1024},(_,n)=>{
  const p=n/1023*(colors.length-1), a=Math.min(colors.length-2,Math.floor(p))
  return colors[a].map((v,k)=>Math.round(v+(colors[a+1][k]-v)*(p-a)))
})
export function num(v,d=4){
  return v==null?'—':v.toLocaleString('ru-RU',{maximumSignificantDigits:d})
}
let state, zoom=1, pan=[0,0], drag, samples, unit, ratio, probe
export function show(options,reset=false){
  state=options
  mode()
  if(reset){zoom=1;pan=[0,0];camera.reset()}
  draw()
}
// Reference geometry shares the viewport transform, never the displacement.
function referencePath(g,x,y,scale){
  const path=new Path2D()
  path.rect(x(0),y(g.height_mm),g.length_mm*scale,g.height_mm*scale)
  if(g.diameter_mm){
    const cx=x(g.length_mm/2),cy=y(g.height_mm/2),r=scale*g.diameter_mm/2
    path.moveTo(cx+r,cy)
    path.arc(cx,cy,r,0,2*Math.PI)
  }
  return path
}
function drawReference(path){
  ctx.save()
  ctx.setLineDash([7,5])
  ctx.lineJoin='round'
  // Light casing keeps the dashed line visible over the field and the mesh.
  ctx.strokeStyle='rgba(255,255,255,.94)'
  ctx.lineWidth=3.5
  ctx.stroke(path)
  ctx.strokeStyle='#11293c'
  ctx.lineWidth=1.65
  ctx.stroke(path)
  ctx.restore()
}
// Hit test in the camera projection, measure the actual unprojected element.
function inspectTriangle(grid,xy,x,y){
  for(let j=0;j<grid.tri.length;j+=3){
    const a=2*grid.tri[j],b=2*grid.tri[j+1],c=2*grid.tri[j+2]
    if(x<Math.min(xy[a],xy[b],xy[c])||x>Math.max(xy[a],xy[b],xy[c]))continue
    const u=(xy[b]-xy[a])*(y-xy[a+1])-(xy[b+1]-xy[a+1])*(x-xy[a])
    const v=(xy[c]-xy[b])*(y-xy[b+1])-(xy[c+1]-xy[b+1])*(x-xy[b])
    const w=(xy[a]-xy[c])*(y-xy[c+1])-(xy[a+1]-xy[c+1])*(x-xy[c])
    if(Math.min(u,v,w)<0&&Math.max(u,v,w)>0)continue
    const p=grid.xy,length=(i,k)=>Math.hypot(p[i]-p[k],p[i+1]-p[k+1])
    const [s,m,l]=[length(a,b),length(b,c),length(c,a)].sort((a,b)=>a-b)
    const angle=(r,t,f)=>num(Math.acos(Math.max(-1,Math.min(1,(r*r+t*t-f*f)/(2*r*t))))*180/Math.PI,3)
    return '№'+(j/3+1)+' · Q '+num(grid.quality[j/3],4)+' · '+angle(m,l,s)+'–'+angle(s,m,l)+'° · Lmax/Lmin '+num(l/s,3)
  }
}
function drawQuality(ctx,grid,xy,ratio){
  const failed=new Set(grid.bad)
  const palette=['#f5bd58','#65b9be','#41a58e','#e34435']
  for(let j=0;j<grid.quality.length;j++){
    const q=grid.quality[j]
    ctx.fillStyle=palette[failed.has(j)?3:q<.8?0:q<.95?1:2]
    ctx.beginPath()
    for(let k=0;k<3;k++){
      const i=grid.tri[3*j+k]*2
      ctx.lineTo(xy[i]/ratio,xy[i+1]/ratio)
    }
    ctx.closePath()
    ctx.fill()
  }
}

function cadOutline(data,view){
  const {x,y}=view,path=new Path2D(),next=new Map(boundary(data.tri,data.xy))
  const point=i=>[x(data.xy[2*i],data.xy[2*i+1]),y(data.xy[2*i+1],data.xy[2*i])]
  while(next.size){
    let index=next.keys().next().value
    path.moveTo(...point(index))
    while(next.has(index)){
      const following=next.get(index)
      next.delete(index)
      index=following
      path.lineTo(...point(index))
    }
    path.closePath()
  }
  return path
}
function conditions(data,input,view){
  const {x,y,a,b,c,d}=view
  const dir=input.edges.direction
  const sign=dir.startsWith('-')?-1:1
  const angle=dir.endsWith('x')?Math.atan2(sign*b,sign*a):Math.atan2(sign*d,sign*c)
  for(const [id,color] of [['fixed','#087961'],['loaded','#df5229']]){
    const pairs=data.groups[input.edges[id]]
    if(!pairs)continue
    const at=i=>[x(data.xy[2*i],data.xy[2*i+1]),y(data.xy[2*i+1],data.xy[2*i])]
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=4
    for(let k=0;k<pairs.length;k+=2){
      ctx.moveTo(...at(pairs[k]))
      ctx.lineTo(...at(pairs[k+1]))
    }
    ctx.stroke()
    if(id==='loaded'&&input.force_N){
      const n=pairs.length/2
      for(let j=0;j<Math.min(n,4);j++){
        const k=2*Math.floor((j+.5)*n/Math.min(n,4))
        const [x1,y1]=at(pairs[k]),[x2,y2]=at(pairs[k+1])
        ctx.save();ctx.translate((x1+x2)/2,(y1+y2)/2);ctx.rotate(angle)
        ctx.fillStyle=color;ctx.fillRect(0,-1,23,2)
        ctx.beginPath();ctx.moveTo(30,0);ctx.lineTo(21,5);ctx.lineTo(21,-5);ctx.fill();ctx.restore()
      }
    }
  }
}
function wire(data,xy,color,width){
  ctx.beginPath()
  for(let k=0;k<data.tri.length;k+=3){
    for(let j=0;j<3;j++){
      const i=2*data.tri[k+j]
      if(!j)ctx.moveTo(xy[i]/ratio,xy[i+1]/ratio)
      else ctx.lineTo(xy[i]/ratio,xy[i+1]/ratio)
    }
    ctx.closePath()
  }
  ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()
}
function marker(x,y,v,high,w,h){
  if(x<0||x>w||y<0||y>h)return
  ctx.save()
  const color=high?'#d93f37':'#2458bc',text=(high?'Макс.  ':'Мин.  ')+num(v,4)
  ctx.font='600 12px -apple-system, sans-serif'
  const len=ctx.measureText(text).width+20
  const right=high?x+len+50<w:x-len-50<65
  const left=Math.min(w-len-4,Math.max(5,x+(right?1:-1)*Math.min(60,w*.06)-(right?0:len)))
  const narrow=innerWidth<=760
  const cy=Math.max(narrow&&state.bar?120:62,Math.min(h-(narrow?70:25),y+(high?-1:1)*Math.min(86,h*.16)))
  ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(right?left+5:left+len-5,cy)
  ctx.lineWidth=2.5;ctx.strokeStyle='white';ctx.stroke()
  ctx.lineWidth=1.2;ctx.strokeStyle=color;ctx.stroke()
  ctx.beginPath();ctx.arc(x,y,4.5,0,2*Math.PI);ctx.fillStyle=color;ctx.fill()
  ctx.strokeStyle='white';ctx.lineWidth=1.8;ctx.stroke()
  ctx.beginPath();ctx.roundRect(left,cy-13,len,26,5)
  ctx.shadowColor='#112b5244';ctx.shadowBlur=7;ctx.shadowOffsetY=2;ctx.fillStyle='white';ctx.fill()
  ctx.shadowBlur=0;ctx.shadowOffsetY=0;ctx.fillStyle=color;ctx.fillText(text,left+10,cy+4)
  ctx.restore()
}
function decorations(a,b,c,d,e,f,scale){
  const axis=(dx,dy,text,color)=>'<path d="M35 43l'+dx+' '+dy+'" stroke="'+color+'" stroke-width="2"/><path transform="translate('+(35+dx)+' '+(43+dy)+') rotate('+(Math.atan2(dy,dx)*180/Math.PI)+')" d="M4 0-4-3V3Z" fill="'+color+'"/><text x="'+(35+dx*1.36)+'" y="'+(47+dy*1.36)+'" fill="'+color+'">'+text+'</text>'
  $('axes').innerHTML='<svg width="94" height="84" text-anchor="middle">'+axis(31*a,31*b,'X','#de4b47')+axis(28*c,28*d,'Y','#169264')+(Math.hypot(e,f)>.18?axis(26*e,26*f,'Z','#3161c8'):'')+'<circle cx="35" cy="43" r="3" fill="#42516b"/></svg>'
  const px=scale,base=10**Math.floor(Math.log10(110/px))
  const mm=base*([5,2,1].find(t=>t*base*px<=110)||1)
  $('ruler').innerHTML='<span>'+num(mm)+' мм</span><b style="width:'+mm*px+'px"></b>'
}
const $=id=>document.getElementById(id)
function draw(){
  if(!state||!canvas.clientWidth||!canvas.clientHeight)return
  const {input,data,grid,field,mesh,preview,tab,angled,extremes,bar}=state
  const g=input.mesh.geometry,L=g.length_mm,H=g.height_mm
  const w=canvas.clientWidth,h=canvas.clientHeight
  ratio=drag?1:Math.min(2,window.devicePixelRatio||1)
  canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio)
  const W=canvas.width,B=canvas.height
  ctx.setTransform(ratio,0,0,ratio,0,0)
  const shape=!preview&&field==='shape'
  const amplitude=shape&&data.summary.max_nodal_displacement_mm ? .06*L : 0
  const amp=amplitude?amplitude/data.summary.max_nodal_displacement_mm:0
  const narrow=innerWidth<=760
  const pad=!preview&&bar&&!narrow ? 55 : 0
  const availableHeight=narrow?Math.max(50,h-(bar?176:130)):h*.75
  const center=[w/2+pad*.4+pan[0],h*.51+(narrow&&bar?21:0)+pan[1]]
  const view=camera.project(angled,L,H,input.thickness_mm,
    (w-2*pad)*(preview ? .76 : .84),availableHeight,zoom,center)
  const {x,y,a,b,c,d,e,f,nz,scale}=view
  const face=preview?(tab==='grid'&&grid?grid:state.cad):data
  function cap(){
    if(g.asset)return face?cadOutline(face,view):new Path2D()
    const local=referencePath(g,u=>(u-L/2)*scale,v=>(H/2-v)*scale,scale)
    return transformPath(local,a,b,-c,-d,x(L/2),y(H/2))
  }
  decorations(a,b,c,d,e,f,scale)
  tip.hidden=true;samples=null;probe=null
  $('fit').title='Исходный ракурс · '+Math.round(100*zoom)+'%'
  if(preview){
    const beam=input.name==='beam',data=tab==='grid'?grid:null
    if(g.asset&&!face)return
    const geometry=face?{xy:face.xy,edges:boundary(face.tri,face.xy)}:outline(g)
    const path=cap()
    const grad=ctx.createLinearGradient(0,0,0,h)
    grad.addColorStop(0,'#e2edf9');grad.addColorStop(1,'#92afcf')
    ctx.fillStyle=grad;ctx.fill(path,'evenodd');ctx.strokeStyle='#3c6393';ctx.lineWidth=1.4;ctx.stroke(path)
    if(angled)walls(ctx,view,geometry.xy,geometry.edges)
    if(data&&Math.abs(nz)>.003){
      const xy=new Float64Array(data.xy.length)
      for(let i=0;i<xy.length;i+=2){
        xy[i]=ratio*x(data.xy[i],data.xy[i+1]);xy[i+1]=ratio*y(data.xy[i+1],data.xy[i])
      }
      const paint=state.paintQuality&&data.quality
      if(data.quality)probe=(x,y)=>inspectTriangle(data,xy,x*ratio,y*ratio)
      if(paint)drawQuality(ctx,data,xy,ratio)
      wire(data,xy,paint?'#173e54aa':'#2d5278',paint ? .65 : .75)
    }
    if(input.edges&&['geometry','support','load'].includes(tab)&&state.cad)conditions(state.cad,input,view)
    if(!input.edges&&(tab==='load'||tab==='support')){
      ctx.strokeStyle='#087961';ctx.lineWidth=4
      ctx.beginPath();ctx.moveTo(x(0,0),y(0,0));ctx.lineTo(x(0,H),y(H,0));ctx.stroke()
      ctx.lineWidth=1.4
      const count=Math.max(1,Math.ceil(H*scale*Math.hypot(c,d)/9))
      for(let i=0;i<count;i++){
        const v=H*i/count
        ctx.beginPath();ctx.moveTo(x(0,v),y(v,0))
        ctx.lineTo(x(0,v)-11*a-7*c,y(v,0)-11*b-7*d);ctx.stroke()
      }
      if(!beam&&!input.clamp_left){ctx.beginPath();ctx.arc(x(0,0),y(0,0),5,0,2*Math.PI);ctx.fillStyle='#00796e';ctx.fill()}
      if(tab==='load'&&input.force_N){
        const n=beam?1:5
        for(let i=0;i<n;i++){
          const v=H*(i+.5)/n
          ctx.save();ctx.translate(x(L,v)+5*a,y(v,L)+5*b)
          ctx.rotate(beam?Math.atan2(-d,-c):Math.atan2(b,a))
          const len=Math.min(41,w*.075)
          ctx.fillStyle='#e45125';ctx.fillRect(0,-1,len-6,2)
          ctx.beginPath();ctx.moveTo(len,0);ctx.lineTo(len-8,5);ctx.lineTo(len-8,-5);ctx.fill();ctx.restore()
        }
        ctx.fillStyle='#b73a12';ctx.font='600 13px sans-serif';ctx.textAlign='right'
        ctx.fillText(num(input.force_N)+' Н',x(L,H)+18,y(H,L)-12)
      }
    }
    if(tab==='geometry'&&!angled){
      ctx.strokeStyle='#516985';ctx.fillStyle='#263e5a';ctx.lineWidth=1;ctx.font='13px sans-serif';ctx.textAlign='center'
      function dimension(len,text){
        ctx.beginPath()
        for(const i of [0,len]){ctx.moveTo(i,0);ctx.lineTo(i,-30);ctx.moveTo(i-4,-17);ctx.lineTo(i+4,-25)}
        ctx.moveTo(0,-21);ctx.lineTo(len,-21);ctx.stroke()
        ctx.fillText(text,len/2,-28)
      }
      ctx.save();ctx.translate(x(0),y(H));dimension(L*scale,num(L));ctx.restore()
      ctx.save();ctx.translate(x(0),y(0));ctx.rotate(-Math.PI/2);dimension(H*scale,num(H));ctx.restore()
      if(g.diameter_mm){
        const r=g.diameter_mm*scale/2
        ctx.translate(x(L/2)+.707*r,y(H/2)-.707*r);ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(26,-26);ctx.lineTo(85,-26);ctx.stroke()
        ctx.fillText('Ø '+num(g.diameter_mm),55,-32)
      }
    }
    return
  }
  const disp=field==='shape'||field==='u'
  const tri=disp?data.fine:data.tri
  const xy=new Float64Array(data.xy.length)
  const surface=shape?new Float64Array(xy.length):data.xy
  for(let i=0;i<xy.length;i+=2){
    const u=data.xy[i]+amp*data.uv[i],v=data.xy[i+1]+amp*data.uv[i+1]
    if(shape){surface[i]=u;surface[i+1]=v}
    xy[i]=ratio*x(u,v);xy[i+1]=ratio*y(v,u)
  }
  const values=disp?tri.map(k=>Math.hypot(data.uv[2*k],data.uv[2*k+1])):data.values[field]
  unit=disp?'мм':'МПа'
  let lo=Infinity,hi=-Infinity
  for(const v of values){lo=Math.min(lo,v);hi=Math.max(hi,v)}
  const flat=hi-lo<Math.max(1e-10,Math.max(Math.abs(lo),Math.abs(hi))*1e-8)
  const constant=Math.abs(hi)<1e-10?0:(lo+hi)/2
  const image=ctx.createImageData(W,B)
  samples=new Float64Array(W*B).fill(NaN)
  // Discontinuous element-local samples, interpolated in screen space.
  for(let k=0;Math.abs(nz)>1e-7&&k<tri.length;k+=3){
    const a=2*tri[k],b=2*tri[k+1],c=2*tri[k+2]
    const x0=xy[a],y0=xy[a+1],x1=xy[b],y1=xy[b+1],x2=xy[c],y2=xy[c+1]
    const left=Math.max(0,Math.floor(Math.min(x0,x1,x2))),right=Math.min(W-1,Math.ceil(Math.max(x0,x1,x2)))
    const top=Math.max(0,Math.floor(Math.min(y0,y1,y2))),bottom=Math.min(B-1,Math.ceil(Math.max(y0,y1,y2)))
    const det=(x1-x0)*(y2-y0)-(x2-x0)*(y1-y0)
    if(!det)continue
    for(let j=top;j<=bottom;j++)for(let i=left;i<=right;i++){
      const u=((i+.5-x0)*(y2-y0)-(j+.5-y0)*(x2-x0))/det
      const v=((j+.5-y0)*(x1-x0)-(i+.5-x0)*(y1-y0))/det
      if(u< -1e-8||v< -1e-8||u+v>1.00000001)continue
      const val=flat?constant:(1-u-v)*values[k]+u*values[k+1]+v*values[k+2]
      const at=j*W+i
      samples[at]=val
      const rgb=flat?[24,149,152]:lut[Math.max(0,Math.min(1023,Math.round(1023*(val-lo)/(hi-lo))))]
      const off=4*at
      image.data[off]=rgb[0];image.data[off+1]=rgb[1];image.data[off+2]=rgb[2];image.data[off+3]=255
    }
  }
  ctx.putImageData(image,0,0)
  if(angled)walls(ctx,view,surface,boundary(tri,data.xy))
  if(mesh&&Math.abs(nz)>.003)wire(data,xy,'rgba(5,28,70,.43)',.55)
  if(shape)drawReference(cap())
  if(!flat&&extremes&&Math.abs(nz)>.02&&(!narrow||h>270)){
    for(const value of [lo,hi]){
      const i=2*tri[values.indexOf(value)]
      marker(xy[i]/ratio,xy[i+1]/ratio,value,value===hi,w,h)
    }
  }
  const ticks=Array.from({length:9},(_,i)=>'<span>'+num(hi-(hi-lo)*i/8,4)+'</span>').join('')
  legend.innerHTML=flat?'<b>'+num(constant)+' '+unit+'</b>':
    '<div class="scale" style="background:linear-gradient('+(narrow?90:0)+'deg,'+palette.join(',')+')"></div><div class="ticks">'+ticks+'</div>'
  if(shape)$('subtitle').textContent='мм · Пунктир — исходная форма · '+(amp?'Масштаб ×'+num(amp):'Формы совпадают')
}
let frame
function queue(){cancelAnimationFrame(frame);frame=requestAnimationFrame(draw)}
function resize(mult,x=0,y=0){
  const next=Math.max(.2,Math.min(12,zoom*mult))
  pan=pan.map((p,i)=>p*next/zoom+(i?y:x)*(1-next/zoom))
  zoom=next;queue()
}
function resetView(){
  camera.reset();zoom=1;pan=[0,0];queue()
}
$('fit').onclick=resetView
$('plus').onclick=()=>resize(1.3)
$('minus').onclick=()=>resize(1/1.3)
canvas.onwheel=e=>{
  e.preventDefault()
  resize(Math.exp(-Math.max(-100,Math.min(100,e.deltaY))*.004),e.offsetX-canvas.clientWidth/2,e.offsetY-canvas.clientHeight/2)
}
let panning=false
function mode(){
  $('pan').setAttribute('aria-pressed',panning)
  $('orbit').setAttribute('aria-pressed',!panning&&state.angled)
  canvas.style.cursor=drag?'grabbing':panning||state.angled?'grab':'crosshair'
  $('gestureHint').textContent=panning?'Сдвиг модели':state.angled?'Вращайте мышью · Shift для сдвига':'Вид сверху · Перетащите для вращения'
}
$('pan').onclick=()=>{panning=!panning;mode()}
$('orbit').addEventListener('click',()=>{panning=false;mode()})
canvas.oncontextmenu=e=>e.preventDefault()
canvas.ondblclick=resetView
canvas.onpointerdown=e=>{
  if(drag)return
  canvas.setPointerCapture(e.pointerId)
  drag={id:e.pointerId,x:e.clientX,y:e.clientY,move:panning||e.shiftKey||e.button!==0}
  tip.hidden=true;mode()
}
canvas.onlostpointercapture=e=>{if(drag?.id===e.pointerId){drag=null;mode();queue()}}
canvas.onpointerleave=()=>tip.hidden=true
canvas.onpointermove=e=>{
  if(drag){
    if(drag.id!==e.pointerId)return
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y
    if(!dx&&!dy)return
    if(drag.move){pan[0]+=dx;pan[1]+=dy}
    else{
      if(!state.angled){
        camera.front()
        $('orbit').click()
      }
      camera.turn(dx,dy,e.altKey)
    }
    drag.x=e.clientX;drag.y=e.clientY
    queue();return
  }
  const v=samples?.[Math.floor(e.offsetY*ratio)*canvas.width+Math.floor(e.offsetX*ratio)]
  const detail=probe?.(e.offsetX,e.offsetY)
  tip.hidden=!detail&&!Number.isFinite(v)
  if(!tip.hidden){
    tip.textContent=detail||num(v,5)+' '+unit
    tip.style.left=Math.max(0,Math.min(e.offsetX+12,canvas.clientWidth-tip.offsetWidth-5))+'px'
    tip.style.top=Math.max(0,e.offsetY-40)+'px'
  }
}
new ResizeObserver(queue).observe(canvas)
