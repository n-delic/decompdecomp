const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const nodes=new Map(),posts=[];
const get=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,querySelectorAll(){return [];},disabled:false,checked:false,value:'0',textContent:'',firstElementChild:{style:{}},setAttribute(){},classList:{toggle(){},add(){},remove(){}}});return nodes.get(id);};
let finished=0,errors=[];
const releases={};  // job id -> resolve
const running={};   // slug -> job id the server reports for GET /api/drafts
const flush=()=>new Promise(setImmediate);
const ctx={renderReleases:()=>{},renderSavedMatchRecovery:()=>{},plural:()=>'',esc:s=>s,$:get,S:{slug:'overlay-demo'},cFunctions:()=>10,
 encodeURIComponent,
 beginWork:(log,label,buttons)=>{log._workStatus={textContent:'',dataset:{}};assert.match(label,/Regenerating/);buttons.forEach(b=>b.disabled=true);return ()=>{finished++;buttons.forEach(b=>b.disabled=false);};},
 showJobError:(_,e)=>errors.push(e),
 api:async(url,options)=>{
  if(url.startsWith('/api/drafts?')){const slug=(assert.match(url,/&job=1$/),decodeURIComponent(url.split('slug=')[1].split('&')[0]));return {job:running[slug]||null};}
  if(url.startsWith('/api/job?'))return {state:'running'};
  posts.push([url,options]);
  if(url==='/api/drafts'){const job=`job-${options.body.slug}-${posts.length}`;running[options.body.slug]=job;return {job};}
  return {};},
 followJob:(id,log,onUpdate,active=()=>true)=>{assert.equal(log._showJobProgress,true);return new Promise(resolve=>{releases[id]=value=>{clearInterval(poll);resolve(active()?value:null);};const poll=setInterval(()=>{if(!active()){clearInterval(poll);resolve(null);}},1);});}};
vm.createContext(ctx);
const code=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/steering.js'),'utf8');
vm.runInContext(code.slice(code.indexOf('function renderAutopilot('),code.indexOf('async function renderSdkSelection(')),ctx);
(async()=>{
 ctx.renderAutopilot({kind:'rom',matched:0});await flush();
 get('machineDraftThreads').value='6';
 const pending=get('regenerateMachineDrafts').onclick();await flush();
 assert.equal(posts[0][0],'/api/drafts');assert.equal(posts[0][1].body.slug,'overlay-demo');assert.equal(posts[0][1].body.include_all,false);assert.equal(posts[0][1].body.threads,6);
 assert.equal(get('regenerateMachineDrafts').disabled,true);assert.equal(get('machineDraftStop').hidden,false);
 const first=posts[0][1]&&running['overlay-demo'];
 await get('machineDraftStop').onclick();assert.equal(posts[1][0],'/api/job/cancel');assert.equal(posts[1][1].body.id,first);
 releases[first]({completed:2,total:2,compiled:1,matched:0,skipped:1,failed:0});await pending;
 delete running['overlay-demo'];
 assert.match(get('machineDraftLog')._workStatus.textContent,/2 \/ 2 functions reviewed.*1 compiling.*0 matched.*1 skipped.*0 failed/);
 assert.equal(get('machineDraftLog').hidden,true);
 assert.equal(finished,1);assert.equal(get('regenerateMachineDrafts').disabled,false);assert.equal(get('machineDraftStop').hidden,true);
 get('machineDraftIncludeAll').checked=true;
 const full=get('regenerateMachineDrafts').onclick();await flush();
 assert.equal(posts[2][1].body.include_all,true);
 releases[running['overlay-demo']]({completed:0,total:0,compiled:0,matched:0,skipped:0,failed:0});await full;
 delete running['overlay-demo'];
 ctx.renderAutopilot({kind:'rom',matched:0});assert.equal(get('machineDraftIncludeAll').checked,true);
 ctx.S.slug='another-project';ctx.renderAutopilot({kind:'rom',matched:0});await flush();
 assert.equal(get('machineDraftIncludeAll').checked,false);

 // Two projects regenerate at once: the panel shows only the open project's run, and reattaches on the way back.
 ctx.S.slug='game-a';ctx.renderAutopilot({kind:'rom',matched:0});await flush();
 const runA=get('regenerateMachineDrafts').onclick();await flush();
 const jobA=running['game-a'];assert(jobA);
 assert.equal(get('regenerateMachineDrafts').disabled,true);
 ctx.S.slug='game-b';ctx.renderAutopilot({kind:'rom',matched:0});await flush();
 assert.equal(get('regenerateMachineDrafts').disabled,false,'another project can start its own run');
 assert.equal(get('machineDraftStop').hidden,true);assert.equal(get('machineDraftLog').hidden,true);
 const runB=get('regenerateMachineDrafts').onclick();await flush();
 const jobB=running['game-b'];assert(jobB&&jobB!==jobA);
 assert.equal(posts.filter(p=>p[0]==='/api/drafts').at(-1)[1].body.slug,'game-b');
 const before=finished;
 releases[jobA]({completed:5,total:5,compiled:5,matched:1,skipped:0,failed:0});await runA;
 assert.equal(finished,before,"game A's finish leaves game B's panel alone");
 assert.equal(get('regenerateMachineDrafts').disabled,true);assert.equal(get('machineDraftStop').hidden,false);
 delete running['game-a'];
 // Back to A (finished, nothing to attach), then back to B: its running job is followed again.
 ctx.S.slug='game-a';ctx.renderAutopilot({kind:'rom',matched:0});await flush();
 assert.equal(get('regenerateMachineDrafts').disabled,false);
 await runB;  // B's first follower gave up when the panel switched away
 ctx.S.slug='game-b';ctx.renderAutopilot({kind:'rom',matched:0});await flush();
 assert.equal(get('regenerateMachineDrafts').disabled,true,"B's running job is reattached");
 assert.equal(get('machineDraftStop').hidden,false);
 assert.equal(posts.filter(p=>p[0]==='/api/drafts').length,4,'reattaching never starts another run');
 await get('machineDraftStop').onclick();assert.deepEqual(posts.at(-1),['/api/job/cancel',{method:'POST',body:{id:jobB}}]);
 releases[jobB]({completed:1,total:1,compiled:1,matched:0,skipped:0,failed:0});await flush();await flush();
 delete running['game-b'];
 assert.equal(get('regenerateMachineDrafts').disabled,false);

 // A missing draft decompiler installs m2c and retries, instead of sending the user to Setup.
 const calls=[];let missing=true;ctx.loadState=async()=>{};
 ctx.api=async(url,options)=>{calls.push([url,options]);if(url==='/api/drafts'&&missing){missing=false;throw Error('Install the draft decompiler in Setup before regenerating this project.');}return {job:url==='/api/toolchain'?'install-job':'draft-job2'};};
 ctx.followJob=async id=>id==='install-job'?{}:{completed:1,total:1,compiled:1,matched:0,skipped:0,failed:0};
 const done=finished;
 await get('regenerateMachineDrafts').onclick();
 assert.deepEqual(calls.map(c=>c[0]),['/api/drafts','/api/toolchain','/api/drafts']);
 assert.equal(calls[1][1].body.id,'m2c');assert.equal(calls[1][1].body.accept_license,false);
 assert(!errors.some(e=>/draft decompiler/.test(e)));assert.equal(finished,done+1);
 ctx.api=async()=>{throw Error('decompiler unavailable');};
 await get('regenerateMachineDrafts').onclick();assert.equal(finished,done+2);assert(errors.includes('decompiler unavailable'));
})().catch(error=>{console.error(error);process.exitCode=1;});
