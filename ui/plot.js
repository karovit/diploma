const canvas=document.querySelector('#plot'), ctx=canvas.getContext('2d')
const legend=document.querySelector('#legend'), tip=document.querySelector('#tip')
const palette=['#183679','#185dbe','#148dc5','#18b4b3','#55cda0','#b1df76','#f3dd55','#f7a639','#ed592d','#b21837']
const colors=palette.map(c=>[1,3,5].map(i=>parseInt(c.slice(i,i+2),16)))
const lut=Array.from({length:1024},(_,n)=>{
  const p=n/1023*(colors.length-1), a=Math.min(colors.length-2,Math.floor(p))
  return colors[a].map((v,k)=>Math.round(v+(colors[a+1][k]-v)*(p-a)))
})
export function num(v,d=4){
  return v==null?'—':v.toLocaleString('ru-RU',{maximumSignificantDigits:d})
}
let state, zoom=1, pan=[0,0], drag, samples, unit, ratio, origin, scale
export function show(options,reset=false){
  state=options
  if(reset){zoom=1;pan=[0,0]}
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
function draw(){
  if(!state || !canvas.clientWidth) return
  const {input,data,field,mesh,preview}=state
  const g=input.mesh.geometry, L=g.length_mm,H=g.height_mm
  const w=canvas.clientWidth,h=canvas.clientHeight
  ratio=Math.min(2,window.devicePixelRatio||1)
  canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio)
  const W=canvas.width, B=canvas.height
  ctx.setTransform(ratio,0,0,ratio,0,0)
  const shape=!preview&&field==='shape'
  const amplitude=shape&&data.summary.max_nodal_displacement_mm ? .06*L : 0
  const amp=amplitude ? amplitude/data.summary.max_nodal_displacement_mm : 0
  scale=Math.min(w*.81/L,h*.80/H,h*.94/(H+2*amplitude))*zoom
  origin=[w/2+pan[0],h/2+pan[1]]
  const x=v=>origin[0]+(v-L/2)*scale,y=v=>origin[1]-(v-H/2)*scale
  document.querySelector('#fit').textContent=Math.round(100*zoom)+'%'
  tip.hidden=true;samples=null
  if(preview){
    const beam=input.name==='beam'
    const path=referencePath(g,x,y,scale)
    ctx.fillStyle='#e3eef6';ctx.fill(path,'evenodd');ctx.strokeStyle='#285675';ctx.stroke(path)
    ctx.strokeStyle='#00796e';ctx.lineWidth=4
    ctx.beginPath();ctx.moveTo(x(0),y(0));ctx.lineTo(x(0),y(H));ctx.stroke()
    if(!beam){ctx.beginPath();ctx.arc(x(0),y(0),5,0,2*Math.PI);ctx.fillStyle='#00796e';ctx.fill()}
    ctx.fillStyle='#294962';ctx.textAlign='center';ctx.font='13px sans-serif'
    ctx.fillText(num(L)+' × '+num(H)+' мм'+(g.diameter_mm?'   Ø '+num(g.diameter_mm):''),x(L/2),y(H)-12)
    if(input.force_N){
      const n=beam?1:5
      for(let i=0;i<n;i++){
        ctx.save();ctx.translate(x(L)+5,y(H*(i+.5)/n));if(beam)ctx.rotate(Math.PI/2)
        const len=Math.min(35,w*.07)
        ctx.fillStyle='#da5423';ctx.fillRect(0,-1,len-6,2)
        ctx.beginPath();ctx.moveTo(len,0);ctx.lineTo(len-8,5);ctx.lineTo(len-8,-5);ctx.fill();ctx.restore()
      }
    }
    legend.innerHTML=(beam?'Заделка слева. Нагрузка вниз':'Слева uₓ = 0, внизу слева uᵧ = 0. Нагрузка вправо')+
      '<br>Сила '+num(input.force_N)+' Н распределена по правому торцу'
    return
  }
  const disp=field==='shape'||field==='u'
  const tri=disp?data.fine:data.tri
  const xy=new Float64Array(data.xy.length)
  for(let i=0;i<xy.length;i+=2){
    xy[i]=ratio*x(data.xy[i]+amp*data.uv[i])
    xy[i+1]=ratio*y(data.xy[i+1]+amp*data.uv[i+1])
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
  for(let k=0;k<tri.length;k+=3){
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
  if(mesh){
    ctx.beginPath()
    for(let k=0;k<data.tri.length;k+=3){
      for(let j=0;j<3;j++){
        const i=2*data.tri[k+j]
        if(!j)ctx.moveTo(xy[i]/ratio,xy[i+1]/ratio)
        else ctx.lineTo(xy[i]/ratio,xy[i+1]/ratio)
      }
      ctx.closePath()
    }
    ctx.strokeStyle='rgba(6,26,50,.55)';ctx.lineWidth=.6;ctx.stroke()
  }
  if(shape)drawReference(referencePath(g,x,y,scale))
  const ticks=Array.from({length:6},(_,i)=>'<span>'+num(lo+(hi-lo)*i/5)+'</span>').join('')
  const key=shape?'<span class="reference-key">Исходная форма</span> · '+
    (amp?'Масштаб формы ×'+num(amp):'Формы совпадают')+' · ':''
  legend.innerHTML=key+unit+
    (flat?'<div class="scale" style="background:#189598"></div>Однородное поле · '+num(constant):
    '<div class="scale" style="background:linear-gradient(90deg,'+palette.join(',')+')"></div><div class="ticks row">'+ticks+'</div>')
}
let frame
function queue(){cancelAnimationFrame(frame);frame=requestAnimationFrame(draw)}
function resize(mult,x=0,y=0){
  const next=Math.max(1,Math.min(12,zoom*mult))
  pan=next===1?[0,0]:pan.map((p,i)=>p*next/zoom+(i?y:x)*(1-next/zoom))
  zoom=next;queue()
}
document.querySelector('#fit').onclick=()=>resize(0)
document.querySelector('#plus').onclick=()=>resize(1.5)
document.querySelector('#minus').onclick=()=>resize(1/1.5)
canvas.onwheel=e=>{
  e.preventDefault();resize(e.deltaY>0?1/1.15:1.15,e.offsetX-canvas.clientWidth/2,e.offsetY-canvas.clientHeight/2)
}
canvas.onpointerdown=e=>{
  canvas.setPointerCapture(e.pointerId);drag=[e.clientX-pan[0],e.clientY-pan[1]]
}
canvas.onlostpointercapture=()=>drag=null
canvas.onpointerleave=()=>tip.hidden=true
canvas.onpointermove=e=>{
  if(drag&&zoom>1){pan=[e.clientX-drag[0],e.clientY-drag[1]];queue();return}
  const v=samples?.[Math.floor(e.offsetY*ratio)*canvas.width+Math.floor(e.offsetX*ratio)]
  tip.hidden=!Number.isFinite(v)
  if(!tip.hidden){
    tip.textContent=num(v,5)+' '+unit
    tip.style.left=Math.max(0,Math.min(e.offsetX+12,canvas.clientWidth-tip.offsetWidth-5))+'px'
    tip.style.top=Math.max(0,e.offsetY-40)+'px'
  }
}
new ResizeObserver(queue).observe(canvas)
