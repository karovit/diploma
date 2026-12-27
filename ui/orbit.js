// Orthographic camera. Rows map model coordinates into right, up and depth.
const I=[1,0,0,0,1,0,0,0,1]
function mix(m,i,j,t){
  const c=Math.cos(t),s=Math.sin(t)
  for(let k=0;k<3;k++){
    const a=m[i+k],b=m[j+k]
    m[i+k]=a*c-b*s
    m[j+k]=a*s+b*c
  }
}
export class Camera{
  constructor(){this.reset()}
  front(){this.rows=I.slice()}
  reset(){
    this.rows=I.slice()
    mix(this.rows,0,3,.26)
    mix(this.rows,3,6,-.63)
    mix(this.rows,6,0,.25)
  }
  turn(dx,dy,roll=false){
    if(roll)mix(this.rows,0,3,dx*.009)
    else{
      mix(this.rows,6,0,dx*.009)
      mix(this.rows,3,6,dy*.009)
    }
  }
  project(orbit,L,H,T,width,height,zoom,pan){
    const [a,c,e,upX,upY,upZ,nx,ny,nz]=orbit?this.rows:I
    const b=-upX,d=-upY,f=-upZ
    const thickness=orbit?T:0
    const sx=Math.abs(a)*L+Math.abs(c)*H+Math.abs(e)*thickness
    const sy=Math.abs(b)*L+Math.abs(d)*H+Math.abs(f)*thickness
    // Limit auto-fit near an edge-on view, especially for slender beams.
    const scale=zoom*Math.min(width/sx,height/sy,1.3*Math.max(width,height)/Math.max(L,H,thickness))
    const half=Math.sign(nz||1)*thickness/2
    const x=(u,v=H/2,z=half)=>pan[0]+((u-L/2)*a+(v-H/2)*c+e*z)*scale
    const y=(v,u=L/2,z=half)=>pan[1]+((u-L/2)*b+(v-H/2)*d+f*z)*scale
    return {x,y,a,b,c,d,e,f,nx,ny,nz,half,scale}
  }
}

// Use the actual boundary of the triangular surface, including the hole.
// Shared internal edges cancel. Each edge is directed with material on the left.
const boundaries=new WeakMap()
export function boundary(tri,xy){
  if(boundaries.has(tri))return boundaries.get(tri)
  const edges=new Map(),n=xy.length/2
  for(let i=0;i<tri.length;i+=3){
    const a=2*tri[i],b=2*tri[i+1],c=2*tri[i+2]
    const ccw=(xy[b]-xy[a])*(xy[c+1]-xy[a+1])>(xy[b+1]-xy[a+1])*(xy[c]-xy[a])
    for(let j=0;j<3;j++){
      const u=tri[i+j],v=tri[i+(j+1)%3]
      const key=Math.min(u,v)*n+Math.max(u,v)
      if(!edges.delete(key))edges.set(key,ccw?[u,v]:[v,u])
    }
  }
  const result=Array.from(edges.values())
  boundaries.set(tri,result)
  return result
}
export function outline(geometry){
  const {length_mm:L,height_mm:H,diameter_mm:D}=geometry
  const xy=[0,0,L,0,L,H,0,H],edges=[[0,1],[1,2],[2,3],[3,0]]
  if(D)for(let i=0;i<160;i++){
    const t=-i*Math.PI/80
    xy.push((L+D*Math.cos(t))/2,(H+D*Math.sin(t))/2)
    edges.push([4+i,4+(i+1)%160])
  }
  return {xy,edges}
}
export function walls(ctx,view,coords,edges){
  const {x,y,nx,ny,half}=view
  if(!half)return
  ctx.save()
  // The nearest cap already covers hidden wall fragments. Draw visible
  // outer walls before internal ones in destination-over order.
  ctx.globalCompositeOperation='destination-over'
  const faces=[]
  for(const [i,j] of edges){
    const u=coords[2*i],v=coords[2*i+1],p=coords[2*j],q=coords[2*j+1]
    const dx=p-u,dy=q-v
    const facing=dy*nx-dx*ny
    if(facing<=0)continue
    const light=facing/Math.hypot(dx,dy)
    faces.push({u,v,p,q,light,z:(u+p)*nx+(v+q)*ny})
  }
  faces.sort((a,b)=>b.z-a.z)
  for(const {u,v,p,q,light} of faces){
    ctx.beginPath()
    ctx.moveTo(x(u,v),y(v,u))
    ctx.lineTo(x(p,q),y(q,p))
    ctx.lineTo(x(p,q,-half),y(q,p,-half))
    ctx.lineTo(x(u,v,-half),y(v,u,-half))
    ctx.closePath()
    ctx.fillStyle=ctx.strokeStyle='hsl(213 28% '+(28+27*light)+'%)'
    ctx.lineWidth=.7;ctx.fill();ctx.stroke()
  }
  ctx.restore()
}
