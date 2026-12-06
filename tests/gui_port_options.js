'use strict';
// The Porting tab's Port options card (js/port-options.js): drawn from the server's rows, saved on change with the control
// unavailable meanwhile, the old choice put back with the reason when the save fails, and never drawn for a project the
// user has left.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/port-options.js'),'utf8');
function element(tag){
  const e={tag,hidden:false,disabled:false,textContent:'',value:'',children:[],attrs:{},listeners:{},className:'',
    append(...c){this.children.push(...c);},replaceChildren(...c){this.children=c;},setAttribute(k,v){this.attrs[k]=v;},
    addEventListener(k,f){this.listeners[k]=f;},
    querySelectorAll(sel){const out=[];const walk=n=>{for(const c of n.children||[]){if(c.tag==='select')out.push(c);walk(c);}};walk(this);return out;}};
  return e;
}
function setup(){
  const nodes=new Map(),calls=[];
  const c=vm.createContext({console,Promise,Error,encodeURIComponent,
    $:id=>{if(!nodes.has(id))nodes.set(id,element('div'));return nodes.get(id);},
    document:{createElement:element},
    api(url,opts){calls.push([url,opts&&opts.body]);return c.reply(url,opts);},reply:async()=>({})});
  vm.runInContext(source+';this.loadPortOptions=loadPortOptions;this.state=()=>portOptionsState;',c);
  return {c,calls,nodes};
}
const rows=[{key:'fps60',label:'60 fps',values:['OFF','ON'],default:'OFF',hint:'Hint.',applies:['web','window']}];
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
(async()=>{
  // hidden where nothing is exportable; drawn from the rows with the saved choice and where it reaches
  let t=setup();
  await t.c.loadPortOptions('a',false);
  assert.equal(t.nodes.get('portOptionsPanel').hidden,true);
  assert.equal(t.calls.length,0);
  t=setup();
  t.c.reply=async()=>({options:{fps60:'ON'},rows});
  await t.c.loadPortOptions('a',true);
  const select=t.nodes.get('portOptionsRows').querySelectorAll('select')[0];
  assert.equal(select.value,'ON');assert.equal(select.children.length,2);
  assert.match(t.nodes.get('portOptionsRows').children[0].children[2].textContent,/Reaches the web build, the Mac window app/);
  assert.equal(t.nodes.get('portOptionsContext').textContent,'1 changed');
  await t.c.loadPortOptions('a',true);assert.equal(t.calls.length,1,'a second look at the same project asks nothing');
  // a change: unavailable while saving, then drawn from the server's answer
  const save=deferred();
  t.c.reply=()=>save.promise;
  select.value='OFF';
  const pending=select.listeners.change();
  assert.equal(t.nodes.get('portOptionsRows').querySelectorAll('select')[0].disabled,true);
  assert.equal(t.nodes.get('portOptionsStatus').textContent,'Saving…');
  assert.equal(JSON.stringify(t.calls[1][1]),JSON.stringify({slug:'a',options:{fps60:'OFF'}}));
  save.resolve({options:{fps60:'OFF'},rows});
  await pending;
  assert.equal(t.nodes.get('portOptionsRows').querySelectorAll('select')[0].disabled,false);
  assert.equal(t.nodes.get('portOptionsRows').querySelectorAll('select')[0].value,'OFF');
  assert.match(t.nodes.get('portOptionsStatus').textContent,/Saved/);
  // a failed save puts the old choice back and says why
  t.c.reply=async()=>{throw new Error('The disk is full.');};
  const again=t.nodes.get('portOptionsRows').querySelectorAll('select')[0];
  again.value='ON';
  await again.listeners.change();
  assert.equal(t.nodes.get('portOptionsRows').querySelectorAll('select')[0].value,'OFF');
  assert.match(t.nodes.get('portOptionsStatus').textContent,/Could not save 60 fps\. The disk is full\./);
  // a reply for a project the user has left is never drawn
  t=setup();
  const slow=deferred();
  t.c.reply=()=>slow.promise;
  const first=t.c.loadPortOptions('a',true);
  t.c.reply=async()=>({options:{fps60:'OFF'},rows});
  await t.c.loadPortOptions('b',true);
  slow.resolve({options:{fps60:'ON'},rows});
  await first;
  assert.equal(t.nodes.get('portOptionsRows').querySelectorAll('select')[0].value,'OFF');
})().catch(e=>{console.error(e);process.exit(1);});
