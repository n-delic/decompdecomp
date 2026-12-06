'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const context=vm.createContext({console,Map,Set,Array,Object,Math,Number,String,Error,Uint8Array,DataView,Float32Array,btoa:s=>Buffer.from(s,'binary').toString('base64')});vm.runInContext(fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/rom-model-export.js'),'utf8'),context);
context.model={vertices:[[.1,0,0],[1,0,0],[0,1,0],[2,0,0],[3,0,0],[2,1,0]],surfaces:[{indices:[0,1,2],uv:[[0,0],[1,0],[0,1]],colors:[[255,0,0,255],[0,255,0,255],[0,0,255,255]],material:0},{indices:[3,4,5],uv:[[0,0],[1,0],[0,1]],colors:[[255,255,255,255],[255,255,255,255],[255,255,255,255]],material:0}],parts:[{name:'Body',start:0,vertices:3},{name:'Wheel',start:3,vertices:3}],materials:[{name:'Synthetic',state:'linked',image:'data:image/png;base64,synthetic'}],note:'Static source units',omitted_commands:3};
const output=context.romModelGltf(context.model);assert.equal(output.asset.version,'2.0');assert.equal(output.meshes.length,2);assert.equal(output.nodes[1].name,'Wheel');assert.equal(output.images[0].uri,context.model.materials[0].image);assert.equal(output.materials[0].pbrMetallicRoughness.baseColorTexture.index,0);assert.equal(output.samplers[0].wrapS,10497);assert.equal(output.extras.omitted_commands,3);
const data=Buffer.from(output.buffers[0].uri.split(',')[1],'base64');assert.equal(data.length,output.buffers[0].byteLength);const positions=output.accessors[output.meshes[0].primitives[0].attributes.POSITION];const view=output.bufferViews[positions.bufferView];assert.equal(data.readFloatLE(view.byteOffset),Math.fround(.1));assert.equal(positions.max[0],1);assert.equal(positions.min[0],0);assert.ok(output.bufferViews.every(v=>v.byteOffset%4===0));assert.ok(output.accessors.every(a=>a.count===3));
const plain=context.romModelGltf({...context.model,materials:[]});assert.equal(plain.images,undefined);assert.equal(plain.materials,undefined);assert.equal(plain.meshes[0].primitives[0].material,undefined);
assert.throws(()=>context.romModelGltf({}),/no supported triangles/);const bad={...context.model,vertices:[[NaN,0,0],...context.model.vertices.slice(1)]};assert.throws(()=>context.romModelGltf(bad),/not finite/);
console.log('Static glTF exports preserve parts, floats, colours, UVs, embedded PNG links, alignment and explicit omissions');

const upright=context.romModelGltf({...context.model,up_axis:'-Y'});const uvBuffer=Buffer.from(upright.buffers[0].uri.split(',')[1],'base64');const upAccessor=upright.accessors[upright.meshes[0].primitives[0].attributes.POSITION];const at=upright.bufferViews[upAccessor.bufferView].byteOffset;assert.equal(uvBuffer.readFloatLE(at+16),-1);assert.equal(upAccessor.min[1],-1);

const mixed=context.romModelGltf({...context.model,materials:[
  {image:'data:image/png;base64,one',wrap_s:'mirror',wrap_t:'clamp'},
  {image:'data:image/png;base64,two',wrap:'clamp'},
  {image:'data:image/png;base64,three',wrap_s:'mirror',wrap_t:'clamp'},
]});
assert.deepEqual(JSON.parse(JSON.stringify(mixed.samplers)),[
  {magFilter:9728,minFilter:9728,wrapS:33648,wrapT:33071},
  {magFilter:9728,minFilter:9728,wrapS:33071,wrapT:33071},
]);
assert.deepEqual(Array.from(mixed.textures,x=>x.sampler),[0,1,0]);
