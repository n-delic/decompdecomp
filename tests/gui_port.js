'use strict';
// The port readiness panel: asked for only while open, its bar and Refresh restored on every outcome, and a reply for
// a project the user has left never drawn.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/port.js'),'utf8');
const base=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/base.js'),'utf8');
function element(){return {open:false,disabled:false,hidden:false,textContent:'',dataset:{},children:[],style:{},className:'',
  focused:0,focus(){this.focused++;},classList:{toggle(){},add(){},remove(){},contains(){return false;}},parentElement:null,querySelector(){return this._summary||(this._summary=element());},contains(t){return t===this||t===this._summary;},
  listeners:{},addEventListener(k,f){this.listeners[k]=f;},append(...c){this.children.push(...c);},before(){},remove(){},
  setAttribute(){},replaceChildren(...c){this.children=c;}};}
function setup(){
  const nodes=new Map(),calls=[],bodies=[];
  const values={App:'app',Window:'window',Web:'web',WebSimd:'simd',Ios:'ios',Miyoo:'miyoo',SteamDeck:'steamdeck',Retroid:'retroid',Android:'android'};
  const c=vm.createContext({console,Map,Promise,Error,Number,encodeURIComponent,S:{slug:"a"},renderTraceCard(){},
    $:id=>{if(!nodes.has(id))nodes.set(id,{...element(),value:values[id.slice(10)]});return nodes.get(id);},document:{createElement:element,createDocumentFragment:element,addEventListener(k,f){c.docListeners[k]=f;}},docListeners:{},
    api(url,opts){
      if(url.startsWith('/api/recompile?'))return c.recompileStatus(url);
      if(url.startsWith('/api/port-export-options?'))return c.exportOptions(url);
      if(url.startsWith('/api/dev-boot?'))return c.devBoot(url);
      if(url.startsWith('/api/port-inspector?'))return c.inspectorGet(url);
      if(url.startsWith('/api/render-selftest?'))return c.selftestGet(url);
      calls.push(url);bodies.push(opts&&opts.body);return c.reply(url,opts);
    },recompileStatus:async()=>({recomp_available:false}),exportOptions:async()=>({available:true,mac:true,targets:[]}),devBoot:async()=>({available:false,recipe:null,tries:[]}),inspectorGet:async()=>({}),selftestGet:async()=>({available:false}),reply:async()=>({})});
  vm.runInContext(base.slice(base.indexOf('function beginWork('),base.indexOf('function updateWorkProgress(')),c);
  vm.runInContext(base.slice(base.indexOf('function showJobError('),base.indexOf('/*',base.indexOf('function showJobError('))),c);
  vm.runInContext(source,c);
  return {c,calls,bodies,run:s=>vm.runInContext(s,c)};
}
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const report={console:'Nintendo 64',kit:{name:'libultraship and Torch',summary:'A kit.'},ready:false,
  code:{total:7,c:4,replaced:1,native:1,library_other:0,game_asm:1,open:1,unproven:1},
  data:{symbols:2},addresses:{literals:1,functions:1},rom_data:{bytes:300,scanned:true,unshaped:100},
  graphics:[{name:'F3DEX',variant:'Rej',version:'2.05',support:'rendered'}],audio:{library:'synth',need:'A mixer.'},
  blockers:['Match draw_hud.','Write C for boot_stub.']};
(async()=>{
  {const t=setup();t.c.S.tab='porting';  // the dev boot panel: a recorded recipe is shown, its actions follow what exists
   const recipe={state:'gameplay',redirect:{from:'0x80123450',to:'0x80145670'},writes:[{address:'0x800F1230',size:4,value:'0x00000003',at:120}],
     reach:{vi:600,checks:[{address:'0x800F1234',size:4,equals:'0x00000002'}]},note:'Level 3.'};
   t.c.devBoot=async()=>({available:true,recipe,verdict:{status:'accepted'},tries:[{recipe,verdict:{status:'rejected',reason:'the state was never reached'}}]});
   await t.run('loadDevBoot()');
   assert.equal(t.c.$('devBootPanel').hidden,false);
   assert.match(t.c.$('devBootState').textContent,/calls to 0x80123450 go to 0x80145670; 1 setting written; 1 word of RAM show gameplay\. Level 3\./);
   assert.match(t.c.$('devBootContext').textContent,/gameplay by retrace 600/);
   assert.equal(t.c.$('devBootFind').disabled,true,'a game with a dev boot has nothing to find');
   assert.equal(t.c.$('devBootPlay').disabled,false);assert.equal(t.c.$('devBootTest').disabled,false);
   assert.equal(t.c.$('devBootDetails').hidden,false);
   assert.match(t.c.$('devBootRecipe').textContent,/Try 1 \(newest first\): rejected, the state was never reached/);
   t.c.devBoot=async()=>({available:true,recipe:null,tries:[]});await t.run('loadDevBoot()');
   assert.equal(t.c.$('devBootFind').disabled,false,'no recipe: the agent can look for one');
   assert.equal(t.c.$('devBootPlay').disabled,true);assert.equal(t.c.$('devBootForget').disabled,true);
   assert.match(t.c.$('devBootState').textContent,/No dev boot is recorded/);
   t.c.devBoot=async()=>({available:false,recipe:null,tries:[]});await t.run('loadDevBoot()');
   assert.equal(t.c.$('devBootPanel').hidden,true,'a console with no port kit shows no panel');
   t.c.S.tab='rom';t.c.devBoot=async()=>{throw new Error('asked on another tab');};await t.run('loadDevBoot()');}
  {const t=setup();t.c.S.tab='porting';  // the renderer self-test card: hidden without one, drawn from the last result, run and followed, sortable
   const cells=[{name:'plain quad',col:0,row:1,expected:'(31, 0, 0)',ok:true,detail:''},{name:'G_MODIFYVTX colour',col:1,row:1,expected:'(0, 31, 0)',ok:false,detail:'pixel 44,44 is (31, 0, 0), expected (0, 31, 0)'},
     {name:'empty cells',col:-1,row:-1,expected:'black',ok:true,detail:''}];
   const follow=deferred();let last=null;
   t.c.selftestGet=async()=>({available:true,last,job:null});
   t.c.reply=async(url)=>{if(url==='/api/render-selftest')return {job:'t1'};return report;};
   t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   await t.run('loadSelftest()');
   assert.equal(t.c.$('selftestPanel').hidden,false);assert.equal(t.c.$('selftestResult').hidden,true,'nothing drawn before a run');
   const running=t.run('runSelftest()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(t.c.$('selftestRun').disabled,true,'one run at a time');
   await t.run('runSelftest()');assert.equal(t.calls.filter(u=>u==='/api/render-selftest').length,1,'a second click starts nothing');
   follow.resolve({ok:false,picture:'data:image/png;base64,AA==',cells});await running;
   assert.equal(t.c.$('selftestRun').disabled,false,'the button comes back');
   assert.equal(t.c.$('selftestResult').hidden,false);assert.equal(t.c.$('selftestPicture').src,'data:image/png;base64,AA==');
   assert.match(t.c.$('selftestSummary').textContent,/1 of 3 cells are wrong/);
   const names=()=>t.c.$('selftestRows').children.map(r=>r.dataset.cell);
   assert.deepEqual(names(),['plain quad','G_MODIFYVTX colour','empty cells'],'the grid order');
   assert.match(t.c.$('selftestRows').children[1].children[3].textContent,/^Wrong: pixel 44,44/,'a wrong cell says which pixel');
   t.c.$('selftestHead').children[3].children[0].onclick();assert.deepEqual(names(),['G_MODIFYVTX colour','plain quad','empty cells'],'sorted by result, wrong first');
   assert.equal(t.c.$('selftestHead').children[3].children[0].textContent.includes('↑'),true);
   t.c.S.tab='porting';t.c.selftestGet=async()=>({available:false});await t.run('loadSelftest()');assert.equal(t.c.$('selftestPanel').hidden,true,'a console without one hides the card');}
  {const t=setup();t.c.S.tab='porting';  // the inspector watch list: drawn sorted, saved on every change, a struct's fields read from the code
   const watch=[{name:'gScore',address:0x80123450,type:'s16'},{name:'actors',address:'gActors',type:'ptr',count:4,fields:[{name:'f0',offset:0,type:'u32'}]},{name:'angle',address:0x80100000,type:'f32'}];
   t.c.inspectorGet=async()=>({config:{version:1,enabled:true,watch},types:['u8','s16','u32','f32','ptr']});
   t.c.reply=async(url,opts)=>{
     if(url==='/api/port-inspector'&&opts&&opts.method==='POST')return {config:{...opts.body.config,watch:opts.body.config.watch.map(w=>({...w}))}};
     if(url==='/api/port-inspector-layout')return {layout:{what:'arg0',size:8,fields:[{name:'f0',offset:0,type:'u32'},{name:'f4',offset:4,type:'f32'}]}};
     return {};};
   await t.run('loadInspectorEditor()');
   assert.equal(t.c.$('inspectorPanel').hidden,false);
   assert.equal(t.c.$('inspectorRows').children.length,3);
   assert.deepEqual(t.run("inspectorSorted(inspectorEdit.config.watch).map(x=>x.w.name).join()").split(','),['actors','angle','gScore']);
   t.run("inspectorEdit.sort='address'");  // a symbol not yet resolved goes last
   assert.deepEqual(t.run("inspectorSorted(inspectorEdit.config.watch).map(x=>x.w.name).join()").split(','),['angle','gScore','actors']);
   t.run("inspectorEdit.descending=true");
   assert.deepEqual(t.run("inspectorSorted(inspectorEdit.config.watch).map(x=>x.w.name).join()").split(','),['gScore','angle','actors']);
   assert.match(t.c.$('inspectorContext').textContent,/3 watched/);
   // an empty box is refused before any request
   t.c.$('inspectorAddress').value='';t.run('addWatched()');
   assert.match(t.c.$('inspectorStatus').textContent,/Type a symbol/);assert.equal(t.calls.filter(u=>u==='/api/port-inspector').length,0);
   // fields from the code ride along with the next entry
   t.c.$('inspectorAddress').value='gPlayer';t.c.$('inspectorFunction').value='';t.c.$('inspectorArgument').value='';
   await t.run('guessInspectorFields()');
   assert.match(t.c.$('inspectorFields').textContent,/2 fields of arg0 \(8 bytes seen\): \+0x0 u32, \+0x4 f32/);
   t.c.$('inspectorType').value='ptr';t.c.$('inspectorCount').value='2';t.c.$('inspectorStride').value='';
   await t.run('addWatched()');
   const saved=t.bodies[t.bodies.length-1].config.watch;
   assert.equal(saved.length,4);assert.equal(JSON.stringify(saved[3]),JSON.stringify({name:'gPlayer',address:'gPlayer',type:'ptr',count:2,fields:[{name:'f0',offset:0,type:'u32'},{name:'f4',offset:4,type:'f32'}]}));
   assert.equal(t.c.$('inspectorAddress').value,'');assert.equal(t.c.$('inspectorAdd').disabled,false);
   // a refusal is shown and the box keeps what was typed, the controls come back
   t.c.reply=async()=>{throw new Error("'nope' isn't a symbol of this project or an address like 0x80123456");};
   t.c.$('inspectorAddress').value='nope';await t.run('addWatched()');
   assert.match(t.c.$('inspectorStatus').textContent,/isn't a symbol/);assert.equal(t.c.$('inspectorAddress').value,'nope');assert.equal(t.c.$('inspectorAdd').disabled,false);
   // a reply for a project the user has left is never drawn
   const slow=deferred();t.c.inspectorGet=()=>slow.promise;
   const pending=t.run('loadInspectorEditor()');t.c.S.slug='b';slow.resolve({config:{version:1,enabled:true,watch:[]}});await pending;
   assert.equal(t.run('inspectorEdit.config.watch.length'),4,'the other project\'s list was not drawn');}
  {const t=setup();t.c.S.tab='porting';t.c.reply=async()=>({...report,mode:'project',
    code:{...report.code,unread:3},data:{symbols:0,checked:false},rom_data:{available:false,bytes:0},
    source:{files:4,inferred:2},limitations:{data:'Read project data in its own source files.',
      addresses:'Only readable source was inspected.',compiles:'Needs a project compiler adapter.',
      links:'Needs project port objects.',assets:'Needs project asset mapping.',play:'Needs a project port build.'}});
   await t.run('loadPortReadiness()');
   t.c.projectReport=await t.c.reply();
   const steps=t.run('portSteps(projectReport)');
   for(const title of ['Recompile It',"The game's data as C",'Compiles for a PC','Links for a PC','Assets extracted','Play it']){
     const s=steps.find(x=>x.title===title);
     assert.ok(s,`${title} exists`);
     assert.equal(s.pct,null);
     assert.equal(s.buttons.length,0,'unsupported project actions are not offered');
   }
   assert.match(steps.find(x=>x.title==="The game's code in C").detail,/3 matched without readable C/);
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.includes('Read project data in its own source files')));
   assert.ok(rows.some(r=>r.includes('4 unit files read, 2 paths inferred')));
   assert.ok(rows.some(r=>r.includes('Needs a project compiler adapter')));
   t.c.projectReport={...t.c.projectReport,code:{...t.c.projectReport.code,total:7,c:7,open:0,game_asm:0,unread:0},
     addresses:{literals:0,functions:0}};
   t.run('renderPortReadiness(projectReport)');
   assert.notEqual(t.c.$('portOverall').textContent,'100%','unavailable build steps cannot show a finished port');
   t.c.reply=async()=>report;await t.run('loadPortReadiness()');
   assert.ok(t.run('portSteps(projectReport).length')===14);
   {const s=t.run('portSteps(Object.assign({}, projectReport, {pictures_available: true, state: {frames: 4, differing_frames: 1, differences: 2, first: {frame: 9}, sentence: "Frame 9: p.+0x4 differs", list: [{frame: 9}]}}))').find(x=>x.title==='Game state matches the console');
    assert.ok(s && s.pct===75 && s.detail.startsWith('Frame 9') && s.drawer && s.buttons.includes('portState'));}
   {const s=t.run('portSteps(Object.assign({}, projectReport, {pictures_available: true, sound: {sounding: 8, same: 6, differences: 2, seconds: 12, first: {at: 3.5}, sentence: "At 3.50 s: the port is silent", list: [{at: 3.5, kind: "missing", detail: "x", clip: "14"}]}}))').find(x=>x.title==='Sound matches the console');
    assert.ok(s && s.pct===75 && s.detail.startsWith('At 3.50 s') && s.drawer && s.buttons.includes('portSound'));
    const none=t.run('portSteps(Object.assign({}, projectReport, {pictures_available: true}))').find(x=>x.title==='Sound matches the console');
    assert.ok(none && none.pct===null && none.detail.startsWith('not checked yet'));}
   const playStep=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==='Play it');
   assert.ok(playStep&&playStep.children.some(c=>c.children&&c.children.includes(t.c.$('portPlay'))),
     'returning to a ROM report restores its supported controls');
  }
  {const t=setup();await t.run('loadPortReadiness()');assert.equal(t.calls.length,0,'another tab asks for nothing');}
  {const t=setup();t.c.S.tab='porting';t.c.reply=async()=>report;
   await t.run('loadPortReadiness()');
   // The last saved report is asked for first, drawn at once, then replaced by the fresh one.
   assert.deepEqual(t.calls,['/api/port-readiness?cached=1&slug=a','/api/port-readiness?slug=a']);
   assert.equal(t.c.$('portBlockers').children.length,2);
   const steps=t.c.$('portSteps').children.filter(c=>c.className.startsWith('port-step'));
   assert.equal(steps.length,17,'seventeen steps');
   const byTitle=(name)=>steps.find(s=>s.children[1].children[0].children[0].textContent===name);
   assert.match(byTitle("The game's code in C").className,/part/);
   assert.equal(byTitle("The game's code in C").children[1].children[0].children[1].textContent,'57%');
   assert.ok(byTitle('Play it').children[1].children.some(c=>c.children&&c.children.includes(t.c.$('portPlay'))),'Play sits in its step');
   assert.equal(byTitle('Calls agree with what they call').children[1].children[0].children[1].textContent,'to do','calls: not built yet');
   assert.match(t.c.$('portOverall').textContent,/^\d+%$/);
   assert.match(t.c.$('portKit').textContent,/libultraship and Torch/);
   assert.ok(t.c.$('portFacts').children.some(r=>r.children[1].textContent.includes('F3DEX.Rej 2.05')));
   assert.equal(t.c.$('portReload').disabled,false);
   assert.equal(t.c.$('portWork')._workStatus.textContent,'Read.');
   assert.ok(t.c.$('portFacts').children.some(r=>r.children[1].textContent.startsWith('not yet: Compile for PC')),
     'a game never compiled for a PC says how to');}
  {const t=setup();t.c.S.tab='porting';
   t.c.reply=async()=>({...report,pc:{checked_at:1,target:'x86_64-linux-gnu',total:10,ok:6,warned:3,failed:1,
     kinds:[{kind:'assembly',about:'MIPS assembly',functions:1,examples:['helper']}]}});
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.includes('9 of 10 functions compile, 1 don')),rows.join('\n'));
   assert.ok(rows.some(r=>r.includes('assembly')&&r.includes('helper')));}
  {const t=setup(),pending=deferred();t.c.S.tab='porting';t.c.reply=()=>pending.promise;
   const p=t.run('loadPortReadiness()');assert.equal(t.c.$('portReload').disabled,true,'Refresh waits for the read');
   t.c.S.slug='b';pending.resolve(report);await p;
   assert.equal(t.c.$('portBlockers').children.length,0,'another project\'s report is never drawn');
   assert.equal(t.c.$('portReload').disabled,false);}
  {const t=setup();t.c.S.tab='porting';t.c.reply=async()=>{throw Error('Not a ROM project');};
   await t.run('loadPortReadiness()');
   assert.match(t.c.$('portWork')._errorBox.textContent,/Not a ROM project/);
   assert.equal(t.c.$('portReload').disabled,false);}
  {const t=setup();t.c.S.tab='porting';
   t.c.reply=async()=>({...report,assets:{resources:11,groups:{archive:900,audio:70},unknown:60,written:false,folder:'port/assets'}});
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.startsWith('Asset map: 11 resources, archive 900 bytes')&&r.endsWith('not written yet')),rows.join('\n'));
   t.calls.length=0;
   t.c.reply=async url=>url==='/api/asset-map'?{resources:11,bytes:970,path:'/p/port/assets',files:['config.yml','g/rom.yml']}:report;
   await t.run('writeAssetMap()');
   await new Promise(resolve=>setImmediate(resolve)); // (the fresh read follows the saved one)
   assert.deepEqual(t.calls,['/api/asset-map','/api/port-readiness?cached=1&slug=a','/api/port-readiness?slug=a'],'writing reads the report again');
   assert.match(t.c.$('portAssetsLog').textContent,/11 resources .* written to \/p\/port\/assets: config.yml, g\/rom.yml/);
   assert.equal(t.c.$('portAssets').disabled,false);
   t.c.reply=async()=>{throw Error("ROM Explorer hasn't scanned this ROM yet");};
   await t.run('writeAssetMap()');
   assert.match(t.c.$('portAssetsLog')._errorBox.textContent,/hasn't scanned/);
   assert.equal(t.c.$('portAssets').disabled,false,'the button comes back after a failure');}
  {const t=setup();t.c.S.tab='porting';
   t.c.reply=async()=>({...report,assets:{resources:11,groups:{archive:900},unknown:0,written:true,folder:'port/assets',
     extracted:{current:true,mapped:11,total:11}}});
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.endsWith("extracted: 11 of 11 are the ROM's bytes")),rows.join('\n'));
   const followed=[];t.c.followJob=async(job,log)=>{followed.push(job);};
   t.calls.length=0;t.c.reply=async url=>url==='/api/asset-extract'?{job:'j1'}:report;
   await t.run('extractAssets()');
   await new Promise(resolve=>setImmediate(resolve)); // (the fresh read follows the saved one)
   assert.deepEqual(t.calls,['/api/asset-extract','/api/port-readiness?cached=1&slug=a','/api/port-readiness?slug=a']);
   assert.deepEqual(followed,['j1'],'the job is followed with its progress bar');
   assert.equal(t.c.$('portExtract').disabled,false);assert.equal(t.c.$('portAssets').disabled,false);}
  {const t=setup();t.c.S.tab='porting';
   t.c.reply=async()=>({...report,link:{functions:10,unread:2,undefined:5,zeroed:1300,duplicates:[{name:'tbl',in:['a','b']}],
     groups:[{kind:'renamed',about:'old names',symbols:3,users:4,examples:['func_80000580 (now draw_hud)']}]}});
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.startsWith('Linked for a PC: 5 symbols needed and defined nowhere, 1 defined twice; 1,300 pieces of zeroed memory defined in port/src (2 functions')),rows.join('\n'));
   assert.ok(rows.some(r=>r.includes('renamed')&&r.includes('func_80000580 (now draw_hud), ...')));
   assert.ok(rows.some(r=>r.includes('defined twice')&&r.includes('tbl (a, b)')));}
  {const t=setup();t.c.S.tab='porting';
   t.c.reply=async()=>({...report,calls:{functions:2,calls:3,kinds:[{kind:'void-result',
     about:'takes a result from a function its C declares void',why:'declare its return type',calls:1,functions:1,
     examples:['start_yaw \u2192 wrapper']},{kind:'argument-type',about:'passes an argument of another width',
     why:'how it widens differs',calls:2,functions:1,examples:['draw \u2192 set_uv (argument 3: unsigned i8 for i32)']}]}});
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.startsWith('Matched but suspicious: 3 calls in 2 functions disagree')),rows.join('\n'));
   assert.ok(rows.some(r=>r.includes('declares void')&&r.includes('start_yaw \u2192 wrapper')));
   const step=t.c.$('portSteps').children.find(c=>c.className.startsWith('port-step')&&c.children[1].children[0].children[0].textContent==='Calls agree with what they call');
   assert.equal(step.children[1].children[0].children[0].textContent,'Calls agree with what they call');
   assert.equal(step.children[1].children[0].children[1].textContent,'71%','5 of 7 functions without a disagreeing call');}
  {const t=setup();t.c.S.tab='porting';const follow=deferred(),cancels=[];t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   const checked={...report,behaviour_available:true,behaviour:{same:1200,differs:3,not_reached:800,errors:2,checked:2005,
     at:1,settings:{vis:2700,input:''},examples:['func_8001C444: $v0: recompiled 00000800, decompiled 00000000']}};
   t.c.reply=async(url,opts)=>{if(url==='/api/behaviour-check')return {job:'b1'};if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return checked;};
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.startsWith('Behaves like the original: 1,200 the same, 3 differ, 800 not reached, 2 couldn')),rows.join('\n'));
   assert.ok(rows.some(r=>r.includes('func_8001C444: $v0: recompiled 00000800, decompiled 00000000; ...')));
   const step=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==='Behaves like the original');
   assert.equal(step.children[0].children[0].textContent,'Behaves like the original');
   assert.equal(step.children[0].children[1].textContent,'100%','1,200 of 1,203 compared');
   assert.ok(step.children.some(c=>c.children&&c.children.includes(t.c.$('portBehaviour'))),'Check behaviour sits in its step');
   t.c.$('portBehaviourVis').value='2700';t.c.$('portBehaviourInput').value='20:A';
   const checking=t.run('checkBehaviour()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(JSON.stringify(t.bodies[t.calls.indexOf('/api/behaviour-check')]),'{"slug":"a","vis":2700,"input":"20:A"}');
   assert.equal(t.c.$('portBehaviour').disabled,true,'one check at a time');assert.equal(t.c.$('portBehaviourStop').hidden,false);
   await t.run('stopBehaviour()');assert.deepEqual(cancels,['b1'],'Stop cancels the check');
   follow.resolve({});await checking;
   assert.equal(t.c.$('portBehaviourStop').hidden,true);assert.equal(t.c.$('portBehaviour').disabled,false);}
  {const t=setup();t.c.S.tab='porting';const follow=deferred(),cancels=[];t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   const scanned={...report,render_scan:{at:1,frames:100,flagged:4,runs:2,stopped:null,settings:{seconds:60,every:6,input:''}}};
   t.c.reply=async(url,opts)=>{if(url==='/api/render-scan')return {job:'s1'};if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return scanned;};
   await t.run('loadPortReadiness()');
   const step=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==='Draws without faults');
   assert.equal(step.children[0].children[0].textContent,'Draws without faults');
   assert.equal(step.children[0].children[1].textContent,'96%','96 of 100 frames look right');
   assert.ok(step.children.some(c=>c.children&&c.children.includes(t.c.$('portScan'))),'Scan for rendering faults sits in its step');
   t.c.$('portScanSeconds').value='30';t.c.$('portScanEvery').value='3';t.c.$('portScanInput').value='20:START';
   const scanning=t.run('scanRenderFaults()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(JSON.stringify(t.bodies[t.calls.indexOf('/api/render-scan')]),'{"slug":"a","seconds":30,"every":3,"input":"20:START"}');
   assert.equal(t.c.$('portScan').disabled,true,'one scan at a time');assert.equal(t.c.$('portScanStop').hidden,false);
   await t.run('stopScan()');assert.deepEqual(cancels,['s1'],'Stop cancels the scan');
   follow.resolve({});await scanning;
   assert.equal(t.c.$('portScanStop').hidden,true);assert.equal(t.c.$('portScan').disabled,false);}
  {const t=setup();t.c.S.tab='porting';const follow=deferred(),cancels=[];t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   const checked={...report,pictures_available:true,pictures:{compared:12,exact:8,shifted:2,same:10,differ:2,missing:0,at:1,
     settings:{tasks:6000,input:'',tolerance:3},differing:[{task:900,image:1,differ_pct:9,near_pct:4,file:'f.png'}],examples:[]}};
   t.c.reply=async(url,opts)=>{if(url==='/api/picture-check')return {job:'p1'};if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return checked;};
   await t.run('loadPortReadiness()');
   const step=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==='Pictures match the console');
   assert.ok(step,'the pictures step is listed');assert.equal(step.children[0].children[1].textContent,'83%','10 of 12 pictures match');
   assert.ok(step.children.some(c=>c.children&&c.children.includes(t.c.$('portPictures'))),'Check pictures sits in its step');
   assert.ok(t.calls.includes('/api/picture-check/options?slug=a'),'the saved options are read with the panel');
   t.c.$('portPicturesTasks').value='3000';t.c.$('portPicturesInput').value='300:START';t.c.$('portPicturesTolerance').value='2';t.c.$('portPicturesLockstep').checked=true;
   const checking=t.run('checkPictures()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(JSON.stringify(t.bodies[t.calls.indexOf('/api/picture-check')]),'{"slug":"a","tasks":3000,"input":"300:START","tolerance":2,"lockstep":true,"dev_boot":false}');
   assert.equal(t.c.$('portPictures').disabled,true,'one check at a time');assert.equal(t.c.$('portPicturesStop').hidden,false);
   await t.run('stopPictures()');assert.deepEqual(cancels,['p1'],'Stop cancels the check');
   follow.resolve({});await checking;
   assert.equal(t.c.$('portPicturesStop').hidden,true);assert.equal(t.c.$('portPictures').disabled,false);}
  {const t=setup();t.c.S.tab='porting';const follow=deferred(),cancels=[];t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   t.c.reply=async(url,opts)=>{if(url==='/api/byte-order-check')return {job:'o1'};if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return report;};
   await t.run('loadPortReadiness()');
   const step=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==="Reads agree with the console's byte order");
   assert.ok(step,'the byte-order step is listed before any run');
   assert.ok(step.children.some(c=>c.children&&c.children.includes(t.c.$('portByteOrder'))),'Check byte order sits in its step');
   t.c.$('portByteOrderSeconds').value='30';t.c.$('portByteOrderInput').value='20:START';
   const checking=t.run('checkByteOrder()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(JSON.stringify(t.bodies[t.calls.indexOf('/api/byte-order-check')]),'{"slug":"a","seconds":30,"input":"20:START"}');
   assert.equal(t.c.$('portByteOrder').disabled,true,'one check at a time');assert.equal(t.c.$('portByteOrderStop').hidden,false);
   await t.run('stopByteOrder()');assert.deepEqual(cancels,['o1'],'Stop cancels the check');
   follow.resolve({});await checking;
   assert.equal(t.c.$('portByteOrderStop').hidden,true);assert.equal(t.c.$('portByteOrder').disabled,false);}
  {const t=setup();t.c.S.tab='porting';const followed=[];t.c.followJob=async(job)=>{followed.push(job);};t.c.updateWorkProgress=()=>{};
   let running=true;
   t.c.reply=async()=>{const play=running?{byte_order_job:{id:'o9',progress:{done:1,total:4}}}:{};running=false;return {...report,play};};
   await t.run('loadPortReadiness()');await Promise.resolve();await Promise.resolve();
   assert.deepEqual(followed,['o9'],'a byte-order check running elsewhere is followed, not started again');
   assert.ok(!t.calls.includes('/api/byte-order-check'));}
  {const t=setup();t.c.S.tab='porting';const followed=[];t.c.followJob=async(job)=>{followed.push(job);};t.c.updateWorkProgress=()=>{};
   let running=true;
   t.c.reply=async()=>{const play=running?{pictures_job:{id:'p9',progress:{done:1,total:4}}}:{};running=false;return {...report,pictures_available:true,play};};
   await t.run('loadPortReadiness()');await Promise.resolve();await Promise.resolve();
   assert.deepEqual(followed,['p9'],'a picture check running elsewhere is followed, not started again');
   assert.ok(!t.calls.includes('/api/picture-check'));}
  {const t=setup();t.c.S.tab='porting';const followed=[];t.c.followJob=async(job)=>{followed.push(job);};t.c.updateWorkProgress=()=>{};
   let running=true;
   t.c.reply=async()=>{const play=running?{pictures_job:{id:'p9',progress:{done:1,total:4}}}:{};running=false;return {...report,pictures_available:true,play};};
   await t.run('loadPortReadiness()');await Promise.resolve();await Promise.resolve();
   assert.deepEqual(followed,['p9'],'a picture check running elsewhere is followed, not started again');
   assert.ok(!t.calls.includes('/api/picture-check'));}
  {const t=setup();t.c.S.tab='porting';const followed=[];t.c.followJob=async(job)=>{followed.push(job);};t.c.updateWorkProgress=()=>{};
   let running=true;  // (a server lists only running jobs: once followed to its end, it's gone)
   t.c.reply=async()=>{const play=running?{behaviour_job:{id:'b9',progress:{done:3,total:10}}}:{};running=false;return {...report,behaviour_available:true,play};};
   await t.run('loadPortReadiness()');await Promise.resolve();await Promise.resolve();
   assert.deepEqual(followed,['b9'],'a check running elsewhere is followed, not started again');
   assert.ok(!t.calls.includes('/api/behaviour-check'));}
  {const t=setup();t.c.S.tab='porting';const follow=deferred(),cancels=[];t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   const checked={...report,shiftability_available:true,shiftability:{total:4,passed:3,failed:1,at:1,
     settings:{delta:4096,sections:['text','data','rodata','bss'],tasks:2000,input:'',tolerance:3},
     probes:[{section:'text',delta:4096,status:'passed',passed:true,detail:'All 12 pictures match',pinned_count:0,differing:[]},
             {section:'data',delta:4096,status:'passed',passed:true,detail:'All 12 pictures match',pinned_count:0,differing:[]},
             {section:'rodata',delta:4096,status:'passed',passed:true,detail:'All 12 pictures match',pinned_count:0,differing:[]},
             {section:'bss',delta:4096,status:'stalled',passed:false,detail:'Stalled',pinned_count:2,differing:[]}]}};
   t.c.reply=async(url,opts)=>{if(url==='/api/shiftability-check')return {job:'sh1'};if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return checked;};
   await t.run('loadPortReadiness()');
   const step=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==='Survives size changes');
   assert.ok(step,'the shiftability step is listed');assert.equal(step.children[0].children[1].textContent,'75%','3 of 4 shifted builds pass');
   assert.ok(step.children.some(c=>c.children&&c.children.includes(t.c.$('portShiftability'))),'Check shiftability sits in its step');
   t.c.$('portShiftabilityDelta').value='8192';t.c.$('portShiftabilitySections').value='text,bss,rom';t.c.$('portShiftabilityTasks').value='1500';
   t.c.$('portShiftabilityInput').value='300:START';t.c.$('portShiftabilityTolerance').value='1';t.c.$('portShiftabilityPortData').checked=true;t.c.$('portShiftabilityBisect').checked=true;
   const checking=t.run('checkShiftability()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(JSON.stringify(t.bodies[t.calls.indexOf('/api/shiftability-check')]),'{"slug":"a","delta":8192,"sections":"text,bss,rom,port_data","tasks":1500,"input":"300:START","tolerance":1,"bisect":true}');
   assert.equal(t.c.$('portShiftability').disabled,true,'one shiftability check at a time');assert.equal(t.c.$('portShiftabilityStop').hidden,false);
   await t.run('stopShiftability()');assert.deepEqual(cancels,['sh1'],'Stop cancels the shiftability check');
   follow.resolve({});await checking;
   assert.equal(t.c.$('portShiftabilityStop').hidden,true);assert.equal(t.c.$('portShiftability').disabled,false);}
  {const t=setup();t.c.S.tab='porting';const followed=[];t.c.followJob=async(job)=>{followed.push(job);};t.c.updateWorkProgress=()=>{};
   let running=true;
   t.c.reply=async()=>{const play=running?{shiftability_job:{id:'sh9',progress:{done:1,total:4}}}:{};running=false;return {...report,shiftability_available:true,play};};
   await t.run('loadPortReadiness()');await Promise.resolve();await Promise.resolve();
   assert.deepEqual(followed,['sh9'],'a shiftability check running elsewhere is followed, not started again');
   assert.ok(!t.calls.includes('/api/shiftability-check'));}
  {const t=setup();t.c.S.tab='porting';
   const rich={...report,
     recomp_available:true,
     names:{open:['func_open'],game_asm:['func_asm']},
     addresses:{literals:4,functions:2,examples:['func_addr1','func_addr2']},
     rom_data:{bytes:100,scanned:true,stale:true,unshaped:50},
     link:{undefined:2,provided:0,duplicates:[],zeroed:0,unread:0,groups:[{kind:'renamed',symbols:1,users:1,about:'renamed',examples:['old']}]},
     render_scan:{at:1,frames:0,flagged:0,runs:0,stopped:null,settings:{seconds:10,every:10}},
   };
   t.c.reply=async()=>rich;
   await t.run('loadPortReadiness()');
   const steps=t.run('portSteps(lastPortReport)');
   const idx=(title)=>steps.findIndex(s=>s.title===title);
   assert.ok(idx('Play it')<idx('Calls agree with what they call'),'Play it comes before Calls agree');
   assert.ok(steps.find(s=>s.title==='Links for a PC').buttons.includes('portRenameCalls'),'Fix calls by old names sits in Links for a PC');
   assert.ok(!steps.find(s=>s.title==='Compiles for a PC').buttons.includes('portRenameCalls'),'Compiles for a PC no longer holds Fix calls by old names');
   const scanStep=steps.find(s=>s.title==='Draws without faults');
   assert.equal(scanStep.pct,0,'0-frame scan is not treated as passing');
   assert.match(scanStep.detail,/0 frames drawn in 10 seconds/);
   assert.ok(steps.find(s=>s.title==='No addresses written as numbers').drawer,'numeric addresses step has a drawer');
   assert.ok(steps.find(s=>s.title==="The game's code in C").drawer,'remaining code step has a drawer');
   assert.ok(steps.find(s=>s.title==='Assets extracted').buttons.includes('portOpenRomExplorer'),'stale ROM scan offers ROM Explorer shortcut');
   assert.equal(t.c.$('portNextAction').hidden,false,'recommended next step banner is shown');
   assert.match(t.c.$('portNextAction').children[0].children[0].textContent,/Run N64Recomp/);}
  {const t=setup();t.c.S.tab='porting';const follow=deferred(),cancels=[];t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=()=>{};
   const sheetReport={...report,screenshot_sheet_available:true,
     screenshot_sheet:{at:42,tiles:6,cols:3,rows:2,width:984,height:504,settings:{count:6,interval:3,cols:3,input:'120:A'}}};
   t.c.reply=async(url,opts)=>{
     if(url==='/api/screenshot-sheet')return {job:'ss1'};
     if(url.startsWith('/api/screenshot-sheet/image'))return {url:'data:image/png;base64,AA=='};
     if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}
     return sheetReport;
   };
   await t.run('loadPortReadiness()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(t.c.$('portSheetPanel').hidden,false,'screenshot sheet panel is shown for Wasm-capable consoles');
   assert.equal(t.c.$('portSheetPreview').hidden,false,'saved sheet preview is displayed');
   assert.equal(t.c.$('portSheetDownload').hidden,false,'download link is shown');
   t.c.$('portSheetCount').value='8';t.c.$('portSheetInterval').value='1.5';t.c.$('portSheetCols').value='4';t.c.$('portSheetInput').value='240:START';
   const running=t.run('captureScreenshotSheet()');for(let i=0;i<6;i++)await Promise.resolve();
   assert.equal(JSON.stringify(t.bodies[t.calls.indexOf('/api/screenshot-sheet')]),'{"slug":"a","count":8,"interval":1.5,"cols":4,"input":"240:START"}');
   assert.equal(t.c.$('portSheetRun').disabled,true,'one sheet capture at a time');assert.equal(t.c.$('portSheetStop').hidden,false);
   await t.run('stopScreenshotSheet()');assert.deepEqual(cancels,['ss1'],'Stop cancels sheet capture');
   follow.resolve({});await running;
   assert.equal(t.c.$('portSheetStop').hidden,true);assert.equal(t.c.$('portSheetRun').disabled,false);}
  {const t=setup();t.c.S.tab='porting';
   t.c.reply=async()=>({...report,recomp_available:true,recomp:{functions:2125,found:12,
     succeeded:2100,total:2137,stubs:14,runtime:4,errors:1,error_examples:['generated.c: invalid operand'],files:42,at:1,folder:'/p/build/recomp',stub_examples:['func_8008AE70 (cop0)'],
     found_examples:['func_80000400 (the ROM\'s entry point)']}});
   await t.run('loadPortReadiness()');
   const rows=t.c.$('portFacts').children.map(r=>r.children[0].textContent+r.children[1].textContent);
   assert.ok(rows.some(r=>r.startsWith('Recompiled (N64Recomp): 2,125 of the split\'s functions and 12 it doesn\'t list, as C in 42 files: 14 set aside as stubs, 4 for the runtime to provide, 1 compile error')),rows.join('\n'));
   assert.ok(rows.some(r=>r.includes('set aside')&&r.includes('func_8008AE70 (cop0), ...')));
   assert.ok(rows.some(r=>r.includes('generated.c: invalid operand')));
   const stepRows=t.c.$('portSteps').children.filter(c=>c.className.startsWith('port-step'));
   const play=stepRows.find(c=>c.children[1].children[0].children[0].textContent==='Play it').children[1];
   const buttons=play.children.flatMap(c=>c.children||[]);
   assert.ok(buttons.includes(t.c.$('portPlay')),'Play stays in the Play step');
   assert.ok(!buttons.includes(t.c.$('portRecompile')),'the diagnostic has its own step');
   const [first, second]=stepRows;
   assert.equal(first.children[0].textContent,'1');
   assert.equal(first.children[1].children[0].children[0].textContent,'Recompile It');
   assert.equal(first.children[1].children[0].children[1].textContent,'98%');
   assert.equal(first.children[1].children[1].children[0].style.width,'98%');
   assert.equal(first.children[1].children[2].textContent,'2,100 of 2,137 functions recompiled successfully');
   assert.match(first.children[1].children[3].textContent,/functions the split missed/);
   assert.match(first.children[1].children[4].textContent,/12 functions found outside the split/);
   assert.ok(first.children[1].children.some(row=>row.children.includes(t.c.$('portRecompile'))));
   assert.equal(second.children[0].textContent,'2');
   assert.equal(second.children[1].children[0].children[0].textContent,'Play it');
   const html=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/index.html'),'utf8');
   assert.match(html,/type="checkbox" id="portExportApp"[^>]*><span>Standalone app \(opens in your browser\)/);
   assert.match(html,/type="checkbox" id="portExportWindow"[^>]*><span>Standalone app \(opens in its own Mac window via SDL3\)/);
   assert.match(html,/id="portRecompile"[^>]*>Run N64Recomp/);}
  {const t=setup();t.c.S.tab='porting';
   const discoveries=Array.from({length:13},(_,i)=>({name:`func_${i}`,vram:0x80001000+i*16,rom:0x1000+i*16,
     size:12,unit:'main',why:'called from entry',blocked:i===1?'Overlaps the current split.':''}));
   const result={...report,recomp_available:true,recomp:{at:42,functions:7,found:13,files:1,stubs:0,runtime:0,errors:0,
     stub_examples:[],found_examples:[],discoveries}};
   const pending=deferred();
   t.c.reply=async(url)=>url==='/api/recompile'?{job:'add1'}:result;
   t.c.followJob=()=>pending.promise;
   t.c.recompileStatus=async url=>url.includes('preview=')?{assembly:'80001000  jr $ra'}:{recomp_available:true};
   await t.run('loadPortReadiness()');
   assert.equal(t.c.$('portDiscoveries').hidden,false);
   assert.match(t.c.$('portSteps').children.find(c=>c.className.startsWith('port-step')).children[1].children[2].textContent,/again to measure/);
   const list=t.c.$('portDiscoveryList');
   assert.equal(list.children[0].children.length,13,'all discoveries are available for review');
   const [first, second]=list.children[0].children;
   const check=first.children[0].children[0], preview=first.children[3];
   preview.open=true;preview.ontoggle();
   for(let i=0;i<8;i++)await Promise.resolve();
   assert.match(preview.children[1].textContent,/jr \$ra/);
   assert.equal(second.children[0].children[0].disabled,true);
   assert.match(second.children[2].textContent,/Overlaps/);
   check.checked=true;check.onchange();
   assert.equal(t.c.$('portDiscoveryAdd').disabled,false);
   const adding=t.c.$('portDiscoveryAdd').onclick();
   assert.equal(t.c.$('portDiscoveryAdd').disabled,true,'duplicate confirmation is disabled immediately');
   assert.deepEqual(JSON.parse(JSON.stringify(t.bodies.at(-1))),{slug:'a',revision:42,addresses:[0x80001000]});
   discoveries[0]={...discoveries[0],blocked:'Already in the split as func_0.',added:'func_0'};
   pending.resolve({added:[{name:'func_0'}]});await adding;
   assert.equal(t.c.$('portDiscoveryAdd').disabled,true,'added rows cannot be selected again');
   assert.match(list.children[0].children[0].children[2].textContent,/Already in the split/);}
  {const t=setup(),ready=deferred(),follow=deferred(),stopped=[];
   t.c.S.tab='porting';t.c.followJob=()=>follow.promise;
   t.c.updateWorkProgress=(log,progress)=>{log.seen=progress;};
   t.c.recompileStatus=async()=>({recomp_available:true,job:{id:'rc1',progress:{phase:'Translating'}}});
   t.c.reply=async(url,opts)=>{
     if(url==='/api/job/cancel'){stopped.push(opts.body.id);return {};}
     return ready.promise;
   };
   const loading=t.run('loadPortReadiness()');for(let i=0;i<8;i++)await Promise.resolve();
   assert.equal(t.c.$('portRecompile').disabled,true,'reattaches before the full readiness scan');
   assert.equal(t.c.$('portRecompileLog').seen.phase,'Translating');
   assert.equal(t.c.$('portSteps').children.length,1,'the diagnostic is visible while readiness loads');
   await t.run('stopRecompile()');assert.deepEqual(stopped,['rc1']);
   assert.ok(!t.calls.includes('/api/recompile'),'reattaching never starts another job');
   follow.reject(Error('Recompilation stopped.'));
   ready.resolve({...report,recomp_available:true});await loading;
   assert.match(t.c.$('portRecompileLog')._errorBox.textContent,/Recompilation stopped/);}
  {const t=setup(),start=deferred(),follow=deferred();
   t.c.S.tab='porting';t.c.followJob=()=>follow.promise;
   t.c.reply=async(url)=>url==='/api/recompile'?start.promise:({...report,recomp_available:true});
   const running=t.run('runRecompile()');
   assert.equal(t.c.$('portRecompile').disabled,true,'the first click disables start immediately');
   await t.run('runRecompile()');
   assert.deepEqual(t.calls,['/api/recompile']);
   start.resolve({job:'rc2'});follow.resolve({functions:7});await running;
   assert.equal(t.c.$('portRecompile').disabled,false);
   assert.ok(t.calls.includes('/api/port-readiness?slug=a'),'the results are refreshed after compilation');}
  {const t=setup();t.c.S.tab='porting';const followed=[];t.c.followJob=async(job)=>{followed.push(job);};
   t.c.reply=async url=>url==='/api/rename-calls'?{job:'r1'}:report;
   await t.run('fixRenamedCalls()');
   await new Promise(resolve=>setImmediate(resolve)); // (the fresh read follows the saved one)
   assert.deepEqual(t.calls,['/api/rename-calls','/api/port-readiness?cached=1&slug=a','/api/port-readiness?slug=a'],'the report is read again after');
   assert.deepEqual(followed,['r1']);assert.equal(t.c.$('portRenameCalls').disabled,false);}
  {const t=setup();const opened=[];t.c.window={open:u=>opened.push(u)};t.c.followJob=async()=>({url:'http://127.0.0.1:5/'});
   t.c.reply=async url=>url==='/api/play'?{job:'p1'}:report;
   await t.run('playGame()');
   assert.deepEqual(opened,['http://127.0.0.1:5/'],'the game opens in the browser');
   assert.equal(t.c.$('portStop').hidden,false);assert.equal(t.c.$('portPlay').disabled,false);
   t.c.reply=async()=>{throw new Error('Save the project first');};
   await t.run('playGame()');
   assert.match(t.c.$('portPlayLog').textContent+JSON.stringify(t.c.$('portPlayLog').children),/Save the project first/);
   assert.equal(t.c.$('portPlay').disabled,false,'a failure gives the button back');}
  {const t=setup();const opened=[];t.c.window={open:u=>opened.push(u)};t.c.followJob=async()=>({url:'http://127.0.0.1:5/',window:true});
   t.c.reply=async url=>url==='/api/play'?{job:'p2'}:report;
   await t.run('playGame()');
   assert.deepEqual(opened,[],'a game in its own window opens no browser tab');
   assert.equal(t.c.$('portStop').hidden,false);}
  {// A refresh while the build runs moves its status line and bar into the new step list with the log
   const t=setup(),follow=deferred(),cancels=[];t.c.S.tab='porting';t.c.followJob=()=>follow.promise;
   t.c.updateWorkProgress=()=>{};
   t.c.reply=async(url,opts)=>{if(url==='/api/play')return {job:'p3'};if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return report;};
   const playing=t.run('playGame()');await Promise.resolve();await Promise.resolve();
   const log=t.c.$('portPlayLog');assert.ok(log._workBar,'the build has its bar');
   assert.equal(t.c.$('portStop').hidden,false);assert.equal(t.c.$('portStop').textContent,'Stop the build');
   await t.run('playGame()');assert.deepEqual(t.calls.filter(u=>u==='/api/play'),['/api/play'],'a second click starts nothing');
   await t.run('loadPortReadiness()');
   const body=t.c.$('portSteps').children.map(c=>c.children[1]).find(c=>c&&c.children[0].children[0].textContent==='Play it').children;
   assert.ok(body.includes(log._workStatus)&&body.includes(log._workBar)&&body.includes(log),'status, bar and log move together');
   assert.ok(body.indexOf(log._workBar)<body.indexOf(log));
   await t.run('stopGame()');assert.deepEqual(cancels,['p3'],'Stop cancels the build');
   assert.equal(t.c.$('portStop').textContent,'Stopping the build…');
   follow.reject(new Error('Cancelled.'));await playing;
   assert.equal(t.c.$('portPlay').disabled,false);assert.equal(t.c.$('portStop').hidden,true,'nothing runs any more');
   assert.equal(log._workBar,null,'a finished bar is not moved back in');}
  {// A build started elsewhere (another window, before navigating away) is followed, not started again
   const t=setup(),followed=[];t.c.S.tab='porting';t.c.updateWorkProgress=(log,p)=>{log.seen=p;};
   t.c.followJob=async job=>{followed.push(job);return null;};
   // No saved report yet: this double's job ends at once, so a saved reply naming it would follow it again.
   t.c.reply=async url=>url.includes('cached=1')?{cache_miss:true}:({...report,play:{job:{id:'p4',progress:{phase:'Linking',step:5,steps:8}},url:null}});
   await t.run('loadPortReadiness()');for(let i=0;i<10;i++)await Promise.resolve();
   assert.deepEqual(followed,['p4']);assert.ok(!t.calls.includes('/api/play'));
   assert.equal(t.c.$('portPlayLog').seen.phase,'Linking','its progress shows at once');
   t.c.reply=async()=>({...report,play:{job:null,url:'http://127.0.0.1:6/'}});
   await t.run('loadPortReadiness()');assert.equal(t.c.$('portStop').hidden,false,'a running game can be stopped');
   assert.equal(t.c.$('portStop').textContent,'Stop the game');}
  {// Save by project on change, including before an export, and reload from the server in a new window.
   const t=setup(),saved={a:[],b:['miyoo']},save=deferred();t.c.S.tab='porting';
   t.c.exportOptions=async(url)=>({available:true,mac:true,targets:saved[url.at(-1)]});
   t.c.reply=async(url,opts)=>{
     if(url==='/api/port-export-options'){await save.promise;saved[opts.body.slug]=opts.body.targets;return {targets:opts.body.targets};}
     return report;
   };
   await t.run('loadPortReadiness()');
   assert.equal(t.c.$('portExportStart').disabled,true,'empty selection cannot start');
   t.c.$('portExportIos').checked=true;
   const saving=t.c.$('portExportIos').onchange();
   assert.match(t.c.$('portExportStatus').textContent,/Saving/);
   assert.equal(t.c.$('portExportStart').disabled,true,'waits for the save');
   t.c.$('portExportSteamDeck').checked=true;
   await t.c.$('portExportSteamDeck').onchange();
   save.resolve();await saving;
   assert.equal(t.c.$('portExportStart').disabled,false);
   assert.equal(JSON.stringify(saved.a),'["ios","steamdeck"]');
   t.c.S.slug='b';await t.run('loadPortReadiness()');
   assert.equal(t.c.$('portExportIos').checked,false);
   assert.equal(t.c.$('portExportMiyoo').checked,true);
   const fresh=setup();fresh.c.S.tab='porting';fresh.c.exportOptions=t.c.exportOptions;fresh.c.reply=async()=>report;
   await fresh.run('loadPortReadiness()');
   assert.equal(fresh.c.$('portExportIos').checked,true);
   assert.equal(fresh.c.$('portExportSteamDeck').checked,true);
   fresh.c.reply=async()=>{throw Error('Database unavailable');};
   fresh.c.$('portExportIos').checked=false;await fresh.c.$('portExportIos').onchange();
   assert.equal(fresh.c.$('portExportIos').checked,true,'failed saves restore the saved selection');
   assert.match(fresh.c.$('portExportStatus').textContent,/Database unavailable/);}
  {// One job receives the complete batch. Each result keeps its instructions and folder action.
   const t=setup(),request=deferred(),follow=deferred();t.c.S.tab='porting';t.c.updateWorkProgress=()=>{};
   t.c.exportOptions=async()=>({available:true,mac:false,targets:['window','ios','steamdeck']});
   t.c.reply=async(url,opts)=>url==='/api/play-export'?(opts.body.show?{ok:true}:request.promise):report;
   t.c.followJob=()=>follow.promise;
   await t.run('loadPortReadiness()');
   assert.equal(t.c.$('portExportWindowChoice').hidden,true,'Mac window only appears on a Mac host');
   const exporting=t.c.$('portExportStart').onclick();
   assert.equal(t.c.$('portExportStart').disabled,true);
   assert.equal(t.c.$('portExportSteamDeck').disabled,true);
   assert.equal(t.c.$('portExportStop').hidden,false);
   assert.equal(JSON.stringify(t.bodies.at(-1)),'{"slug":"a","targets":["ios","steamdeck"],"build_mode":"compatibility","runtime":"wasm"}');
   await t.c.$('portExportStart').onclick();
   assert.equal(t.calls.filter(url=>url==='/api/play-export').length,1,'duplicate start suppressed');
   request.resolve({job:'e1'});
   follow.resolve({exports:[{kind:'ios',path:'/save/ios/Game.xcodeproj',instructions:['Open in Xcode.']},
     {kind:'steamdeck',path:'/save/steamdeck/README.txt',instructions:['Copy to Steam Deck.']}]});
   await exporting;
   assert.equal(t.c.$('portExportStop').hidden,true);
   assert.equal(t.c.$('portExportStart').disabled,false);
   const results=t.c.$('portExportNext');
   assert.match(JSON.stringify(results.children),/Open in Xcode.*Copy to Steam Deck/);
   await results.children[1].children[0].children[1].onclick();
   assert.equal(JSON.stringify(t.bodies.at(-1)),'{"slug":"a","kind":"steamdeck","show":true}');
   t.c.followJob=async()=>({exports:[{kind:'steamdeck',path:'/save/steamdeck/README.txt'}],failures:['iOS build failed']});
   await t.c.$('portExportStart').onclick();
   assert.equal(results.children.length,1,'successful exports remain available after a partial failure');
   assert.match(t.c.$('portExportLog')._errorBox.textContent,/iOS build failed/);}
  {// A running batch is discovered independently of slower readiness reads, with Stop and no duplicate start.
   const t=setup(),follow=deferred(),readiness=deferred(),cancels=[];
   t.c.S.tab='porting';t.c.followJob=()=>follow.promise;t.c.updateWorkProgress=(log,value)=>{log.seen=value;};
   t.c.exportOptions=async()=>({available:true,mac:true,targets:['web','simd'],
     job:{id:'e2',progress:{phase:'Linking',done:50,total:200}}});
   t.c.reply=async(url,opts)=>{if(url==='/api/job/cancel'){cancels.push(opts.body.id);return {};}return readiness.promise;};
   const loading=t.run('loadPortReadiness()');for(let i=0;i<5;i++)await Promise.resolve();
   assert.ok(!t.calls.includes('/api/play-export'),'not started again');
   assert.equal(t.c.$('portExportLog').seen.phase,'Linking');
   assert.equal(t.c.$('portExportWebSimd').checked,true);
   await t.run('stopExport()');assert.deepEqual(cancels,['e2']);
   follow.reject(new Error('Export stopped.'));await Promise.resolve();await Promise.resolve();
   assert.match(t.c.$('portExportLog')._errorBox.textContent,/Export stopped/);
   readiness.resolve(report);await loading;}
  {const t=setup();t.c.S.tab='porting';t.c.followJob=async()=>({url:'http://127.0.0.1:5/',window:true});
   const builtin={id:'wasm',name:'decompdecomp runtime',summary:'Built-in host.',built:true,missing:[],playable:true};
   const ship={id:'libultraship',name:'libultraship',summary:'Fast3D.',built:false,missing:[],playable:false};
   const modern={id:'n64modernruntime',name:'N64ModernRuntime',summary:'RT64.',built:false,missing:[],playable:false};
   const build_modes=[
     {id:'compatibility',name:'N64 compatibility (32-bit game memory)',summary:'N64 layouts.',runtimes:[builtin,ship,modern]},
     {id:'direct',name:'Direct 64-bit C port',summary:'Native pointers.',runtimes:[
       {...ship,missing:['Compiles for a PC','Assets extracted']},modern]}];
   t.c.exportOptions=async()=>({available:true,mac:true,targets:['web']});
   t.c.reply=async url=>url==='/api/play'?{job:'p3'}:{...report,build_modes};
   await t.run('loadPortReadiness()');
   const pickers=t.c.$('portBuildPickers');
   const [modes,runtime]=pickers.children;
   const labels=group=>group.children.slice(1).map(row=>row.children[1].children[0].textContent);
   const choose=option=>{option.checked=true;option.listeners.change();};
   assert.equal(modes.children[0].textContent,'Build mode');
   assert.deepEqual(labels(modes),['N64 compatibility (32-bit game memory)','Direct 64-bit C port']);
   assert.deepEqual(labels(runtime),['decompdecomp runtime','libultraship','N64ModernRuntime']);
   assert.equal(runtime.children[1].children[0].checked,true);
   assert.equal(runtime.children[2].children[0].disabled,true);
   assert.match(runtime.children[2].children[1].children[2].textContent,/Planned/);
   assert.doesNotMatch(runtime.children[2].children[1].children[2].textContent,/Compiles for a PC/);
   assert.equal(t.c.$('portExportStart').disabled,false);
   choose(modes.children[2].children[0]);
   assert.deepEqual(labels(runtime),['libultraship','N64ModernRuntime']);
   assert.match(runtime.children[1].children[1].children[2].textContent,/Needs Compiles for a PC, Assets extracted/);
   assert.equal(t.c.$('portPlay').disabled,true);
   assert.equal(t.c.$('portExportStart').disabled,true);
   assert.equal(t.c.$('portExportBuildHint').hidden,false);
   await t.run('playGame()');await t.run('exportGame()');
   assert.ok(!t.calls.includes('/api/play')&&!t.calls.includes('/api/play-export'));
   await t.run('loadPortReadiness()');
   assert.equal(pickers.children[0].children[2].children[0].checked,true,'refresh keeps the build mode');
   choose(pickers.children[0].children[1].children[0]);
   assert.equal(t.c.$('portExportStart').disabled,false);
   assert.equal(t.c.$('portExportWeb').checked,true,'switching modes preserves export targets');
   await t.run('playGame()');
   assert.deepEqual(JSON.parse(JSON.stringify(t.bodies[t.calls.indexOf('/api/play')])),
     {slug:'a',build_mode:'compatibility',runtime:'wasm'});}
  {const t=setup();t.c.S.tab='porting';
   t.c.followJob=async()=>({url:'http://127.0.0.1:5/',native:true});
   const builtin={id:'wasm',name:'decompdecomp runtime',summary:'Built-in host.',built:true,missing:[],playable:true,exportable:true};
   const rt64={id:'n64modernruntime',name:'N64ModernRuntime',summary:'RT64.',built:true,missing:[],playable:true,exportable:false};
   const build_modes=[{id:'compatibility',name:'Compatibility',runtimes:[builtin,rt64]}];
   t.c.exportOptions=async()=>({available:true,mac:true,targets:['web']});
   t.c.reply=async url=>url==='/api/play'?{job:'native1'}:{...report,build_modes};
   await t.run('loadPortReadiness()');
   const original=t.c.$('portBuildPickers').children[1].children[2].children[0];
   original.checked=true;original.listeners.change();
   assert.equal(t.c.$('portPlay').disabled,false);
   assert.equal(t.c.$('portExportStart').disabled,true);
   await t.c.$('portPlay').onclick();
   assert.deepEqual(JSON.parse(JSON.stringify(t.bodies.at(-1))),
     {slug:'a',build_mode:'compatibility',runtime:'n64modernruntime'});
   assert.equal(t.c.$('portStop').hidden,false);
   assert.match(t.c.$('portPlayLog').children.join(' '),/opened in the RT64 window/);}
  {const t=setup();t.c.S.tab='porting';
   const failures=[{name:'b',kinds:['undeclared'],message:'call to undeclared function',line:3,file:''},{name:'a',kinds:[],message:'',line:0,file:''}];
   t.c.dialog=(title,html)=>{t.c.drawer={title,html};return t.c.drawerBody;};
   t.c.drawerBody={...element(),querySelector(){return element();}};
   t.c.closeDialog=()=>{};t.c.openFn=()=>{};
   t.c.projectReport={...report,mode:'rom',pc:{ok:5,warned:1,failed:2,total:8,kinds:[],checked_at:1,failures}};
   const step=t.run('portSteps(projectReport)').find(x=>x.title==='Compiles for a PC');
   assert.equal(step.drawer.label,"2 don't",'the step carries its count for the drawer');
   t.run('renderPortSteps(projectReport)');
   const detail=t.c.$('portSteps').children.find(r=>r.children[1]&&r.children[1].children.some(c=>c.children&&c.children[1]&&c.children[1].textContent==="2 don't")).children[1].children.find(c=>c.children&&c.children[1]&&c.children[1].textContent==="2 don't");
   assert.match(detail.children[0],/6 of 8 functions compile, $/,'the count is a button that follows the text');
   detail.children[1].onclick();
   assert.match(t.c.drawer.title,/2 functions that don't compile/,'clicking the count opens the shared side drawer');}
  {const t=setup();t.c.S.tab='porting';
   const pc={ok:5,warned:0,failed:0,total:5,kinds:[],checked_at:1,failures:[]};
   const link={undefined:3,provided:0,duplicates:[],zeroed:0,unread:0,groups:[{kind:'data',symbols:3,users:1,about:'',examples:[]}]};
   const rename=r=>t.run('portSteps('+JSON.stringify(r)+')').find(x=>x.title==='Links for a PC').buttons.includes('portRenameCalls');
   assert.equal(rename({...report,mode:'rom',pc,link}),false,'no old names or static functions: nothing for Fix calls by old names to do');
   assert.equal(rename({...report,mode:'rom',pc}),false,'before the link check');
   assert.equal(rename({...report,mode:'rom',pc,link:{...link,groups:[{...link.groups[0],kind:'renamed'}]}}),true);
   assert.equal(rename({...report,mode:'rom',pc,link:{...link,groups:[{...link.groups[0],kind:'static'}]}}),true);}
  {const t=setup();t.c.S.tab='porting';
   t.c.dialog=(title,html)=>{t.c.drawer={title,html};return {...element(),querySelector(){return element();}};};
   t.c.closeDialog=()=>{};t.c.openFn=()=>{};
   const callees=[{name:'f',calls:3,callers:2,kinds:['void-result'],refused:'the console build compiles but no longer matches'}];
   t.c.projectReport={...report,mode:'rom',calls:{functions:2,calls:1311,kinds:[],callees}};
   const step=t.run('portSteps(projectReport)').find(x=>x.title==='Calls agree with what they call');
   assert.equal(step.drawer.label,'1,311 calls');
   assert.match(step.help.html,/getScore/,'the ? explains a disagreeing call with an example');
   assert.ok(step.detail.includes(step.drawer.label),'the count is part of the sentence, so it can be the button');
   step.drawer.open();
   assert.match(t.c.drawer.title,/1 functions their callers disagree with/);}
  {const t=setup();t.c.S.tab='porting';let reloaded=0;
   const summary='142 additional calls now agree (476 → 334 left in 210 functions; 87 functions rewritten).';
   t.c.followJob=async()=>({summary,agreed_calls:142,before_calls:476,after_calls:334});
   t.c.reply=async(url)=>{if(url==='/api/fix-calls')return {job:'fc1'};reloaded++;return {...report,calls:{functions:210,calls:334,unmatched_calls:49,unmatched_callees:32,kinds:[],callees:[]}};};
   await t.run('fixDisagreeingCalls()');
   assert.equal(t.c.$('portFixCallsLog')._workStatus.textContent,summary,'shows clear summary of additional calls that now agree');
   assert.ok(reloaded>=1,'reloads port readiness after rebuild');
   const step=t.run('portSteps('+JSON.stringify({...report,calls:{functions:0,calls:0,unmatched_calls:49,unmatched_callees:32,kinds:[],callees:[]}})+')').find(x=>x.title==='Calls agree with what they call');
   assert.equal(step.pct,100,'unmatched callees do not lower matched-C agreement percentage');
   assert.match(step.detail,/49 more to 32 unmatched functions/,'unmatched calls are noted clearly');}
  console.log('Port readiness panel: closed, read, stale reply, failure, asset map, extraction, link, suspicious calls, check behaviour, recompile, renamed calls, play, runtimes, the build bar, Stop, reattaching and export passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
