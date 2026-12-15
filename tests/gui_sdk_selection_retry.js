'use strict';
// The Libraries panel asks again while the app answers 503 (shared metadata still being built), and when it stays
// busy says so in the panel instead of throwing out of renderProjectSettings (a crash report from the page).
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/steering.js'),'utf8');
const block=source.slice(source.indexOf('const SDK_SELECTION_RETRIES'),source.indexOf('/* The check that turning the setting on starts'));
const base=fs.readFileSync(path.join(__dirname,'../src/decompnet/app/static/js/base.js'),'utf8');
const transient=base.slice(base.indexOf('function transientPoll'),base.indexOf('}',base.indexOf('function transientPoll'))+1);
function busy(){const e=new Error('Shared metadata is still being prepared. Try again shortly.');e.status=503;return e;}
async function run(answers){
 const els={},$=id=>els[id]??={value:'',checked:false,hidden:false,textContent:'',innerHTML:'',querySelectorAll:()=>[]};
 let calls=0,slept=0;
 const ctx={$,S:{slug:'game',gen:1},esc:s=>s,followSdkSetAside(){},
  sleep:async()=>{slept++;},
  api:async()=>{const a=answers[Math.min(calls++,answers.length-1)];if(a instanceof Error)throw a;return a;}};
 vm.createContext(ctx);vm.runInContext(transient+'\n'+block,ctx);
 await ctx.renderSdkSelection();
 return {els,calls,slept};
}
const ready={selection:null,libraries:[{corpus:'lib / sha256:1',detected:3,enabled:true}],set_aside_c_available:false,set_aside_c:false,set_aside_c_count:0,job:null};
(async()=>{
 let r=await run([busy(),busy(),ready]);
 assert.equal(r.calls,3);assert.equal(r.slept,2);assert.match(r.els.sdkDetected.textContent,/1 SDK signature/);
 r=await run([busy()]);
 assert.equal(r.calls,6);assert.match(r.els.sdkDetected.textContent,/still being prepared/);
 // any other refusal (a saved-progress error) is shown in the panel, not thrown out of Settings
 const bad=new Error('no project');bad.status=400;
 r=await run([bad]);
 assert.equal(r.calls,1);assert.equal(r.slept,0);assert.match(r.els.sdkDetected.textContent,/Could not read this game's libraries: no project/);
})().catch(e=>{console.error(e);process.exit(1);});
