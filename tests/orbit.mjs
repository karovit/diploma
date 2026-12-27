import test from 'node:test'
import assert from 'node:assert/strict'
import {Camera, boundary, outline} from '../ui/orbit.js'

const near = (a,b) => assert.ok(Math.abs(a-b)<1e-9, `${a} ≠ ${b}`)
const project = camera => camera.project(true,500,25,5,700,400,1,[350,200])

test('camera preserves orthogonal axes and model centre across rotations',()=>{
  const camera=new Camera()
  for(let k=0;k<1000;k++){
    camera.turn(17,9,k%4===0)
    const {a,b,c,d,e,f,x,y,nz,half}=project(camera)
    near(a*a+c*c+e*e,1)
    near(b*b+d*d+f*f,1)
    near(a*b+c*d+e*f,0)
    near(c*b-a*d,nz)
    near(x(250,12.5,0),350)
    near(y(12.5,250,0),200)
    assert.ok(nz*half>=0)
  }
})

test('front, edge-on and rear use the same physical thickness',()=>{
  const camera=new Camera()
  camera.front()
  const front=project(camera)
  near(front.x(500)-front.x(0),500*front.scale)
  near(front.y(0)-front.y(25),25*front.scale)
  camera.turn(Math.PI/.018,0)
  const edge=project(camera)
  near(edge.x(500),edge.x(0))
  near(edge.x(0,0,2.5)-edge.x(0,0,-2.5),5*edge.scale)
  camera.turn(Math.PI/.018,0)
  const back=project(camera)
  near(back.half,-2.5)
  near(back.x(0),front.x(500))
})

test('no internal wall along a diagonal, hole winding opposes outer contour',()=>{
  const {xy,edges}=outline({length_mm:10,height_mm:6,diameter_mm:2})
  assert.deepEqual(boundary([0,1,2,0,3,2],xy).slice().sort(),edges.slice(0,4))
  const area=segments=>segments.reduce((s,[i,j])=>s+xy[2*i]*xy[2*j+1]-xy[2*i+1]*xy[2*j],0)/2
  near(area(edges.slice(0,4)),60)
  assert.ok(Math.abs(area(edges.slice(4))+Math.PI)<.001)
})
