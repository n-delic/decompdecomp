'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const calls=[];let shader='';
const gl=new Proxy({
  getShaderParameter:()=>true,getProgramParameter:()=>true,getUniformLocation:(_,name)=>name,getAttribLocation:()=>1,
  shaderSource:(_,text)=>{shader+=text;},uniform2f:(name,x,y)=>calls.push([name,x,y]),
  createShader:()=>({}),createProgram:()=>({}),createBuffer:()=>({}),createTexture:()=>({}),
},{get:(target,key)=>key in target?target[key]:(()=>{})});
const canvas={width:100,height:100,getContext:()=>gl,dispatchEvent:()=>{}};
const pixel={fillStyle:'',fillRect:()=>{},getImageData:()=>({data:[0,0,0,255]})};
const context=vm.createContext({console,Map,Set,Array,Object,Math,Number,Float32Array,Uint8Array,Image:class {},
  getComputedStyle:()=>({getPropertyValue:()=>''}),document:{documentElement:{},createElement:()=>({getContext:()=>pixel})}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/rom-model-surface.js'),'utf8'),context);
context.canvas=canvas;context.model={vertices:[[0,0,0],[1,0,0],[0,1,0]],edges:[[0,1]],
  surfaces:[{material:0,indices:[0,1,2],uv:[[0,0],[1,0],[0,1]],colors:[[255,255,255,255],[255,255,255,255],[255,255,255,255]]}],
  materials:[{wrap_s:'mirror',wrap_t:'clamp'}]};
vm.runInContext("createRomModelSurface(canvas,model,()=>true,()=>{}).draw(0,0,1,100,100,'textured')",context);
assert.match(shader,/uniform vec2 wrapmode/);
assert.deepEqual(calls.find(x=>x[0]==='wrapmode'),['wrapmode',1,2]);
context.model.materials=[{wrap:'clamp'}];calls.length=0;
vm.runInContext("createRomModelSurface(canvas,model,()=>true,()=>{}).draw(0,0,1,100,100,'textured')",context);
assert.deepEqual(calls.find(x=>x[0]==='wrapmode'),['wrapmode',2,2]);
console.log('Model surfaces preserve separate texture wrapping on each axis');
