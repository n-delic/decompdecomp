'use strict';
// The Porting tab's Port options card (js/port-options.js): drawn from the server's rows, saved on change with the control
// unavailable meanwhile, the old choice put back with the reason when the save fails, and never drawn for a project the
// user has left.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/port-options.js'),'utf8');
function element(tag){
  const e={tag,style:{},hidden:false,disabled:false,textContent:'',value:'',children:[],attrs:{},listeners:{},className:'',
    append(...c){this.children.push(...c);},replaceChildren(...c){this.children=c;},setAttribute(k,v){this.attrs[k]=v;},
    addEventListener(k,f){this.listeners[k]=f;},
    querySelectorAll(sel){const out=[];const walk=n=>{for(const c of n.children||[]){if(['select','input','button'].includes(c.tag))out.push(c);walk(c);}};walk(this);return out;}};
  return e;
}
function setup(){
  const nodes=new Map(),calls=[];
  const c=vm.createContext({console,Promise,Error,encodeURIComponent,
    $:id=>{if(!nodes.has(id))nodes.set(id,element('div'));return nodes.get(id);},
    document:{createElement:element},
    api(url,opts){calls.push([url,opts&&opts.body]);return c.reply(url,opts);},reply:async()=>({})});
  vm.runInContext(source+';this.loadPortOptions=loadPortOptions;this.state=()=>portOptionsState;this.portOptionsSave=portOptionsSave;',c);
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
  // the splash's words and picture appear once a splash is chosen; a text row saves its words, an image row can be removed
  t=setup();
  const splashRows=[{key:'splash',label:'Splash screen',values:['ORIGINAL','BEFORE'],default:'ORIGINAL',hint:'h',applies:[]},
    {key:'splash_text',label:'Splash text',kind:'text',max:60,default:'',hint:'h',applies:[],when:'splash'},
    {key:'splash_image',label:'Splash image',kind:'image',default:'',hint:'h',applies:[],when:'splash'}];
  t.c.reply=async()=>({options:{splash:'ORIGINAL',splash_text:'',splash_image:''},rows:splashRows});
  await t.c.loadPortOptions('a',true);
  let fields=t.nodes.get('portOptionsRows').children;
  assert.deepEqual([...fields.map(f=>f.hidden)],[false,true,true]);
  t.c.reply=async(u,o)=>({options:o.body.options,rows:splashRows});
  t.nodes.get('portOptionsRows').querySelectorAll('select')[0].value='BEFORE';
  await t.nodes.get('portOptionsRows').querySelectorAll('select')[0].listeners.change();
  fields=t.nodes.get('portOptionsRows').children;
  assert.deepEqual([...fields.map(f=>f.hidden)],[false,false,false]);
  const words=fields[1].children[1];
  assert.equal(words.type,'text');
  words.value='My port';
  await words.listeners.change();
  assert.equal(t.calls[t.calls.length-1][1].options.splash_text,'My port');
  t.c.reply=async(u,o)=>({options:o.body.options,rows:splashRows});
  await t.c.portOptionsSave(t.c.state(),splashRows[2],'data:image/png;base64,AAAA');
  const withImage=t.nodes.get('portOptionsRows').children[2];
  const remove=withImage.children.find(c=>c.tag==='button');
  assert.ok(remove,'a chosen image can be removed');
  await remove.listeners.click();
  assert.equal(t.calls[t.calls.length-1][1].options.splash_image,'');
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
