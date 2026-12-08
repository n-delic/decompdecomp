"use strict";
// The saved-project restore watcher asks again after a lost poll instead of reporting an error while the job runs on.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('src/decompnet/app/static/js/home.js','utf8');
const body=source.slice(source.indexOf('async function watchRestore'),source.indexOf('\n}\n',source.indexOf('async function watchRestore'))+3);
function run(failuresBefore,limit){
  let polls=0;
  const lost=()=>Object.assign(new Error('502'),{status:502});
  const context={restorePolling:false,restoreJob:{id:'j',state:'running'},restoreError:'',restoreCancelling:false,
    restoreInput:{},S:{},JOB_POLL_MS:500,JOB_POLL_RETRIES:limit,
    transientPoll:e=>e.status===502,sleep:()=>Promise.resolve(),renderRestore:()=>{},toast:()=>{},
    closeDialog:()=>{},loadNav:()=>{},location:{hash:''},plural:(n,w)=>`${n} ${w}`,Math,
    api:async()=>{if(++polls<=failuresBefore)throw lost();
      return {state:'done',result:{matched:1,slug:'g',lost:[]}};}};
  vm.createContext(context);
  vm.runInContext(body+';this.watchRestore=watchRestore;',context);
  return context.watchRestore('j').then(()=>({context,polls}));
}
(async()=>{
  const ok=await run(3,5);
  assert.equal(ok.context.location.hash,'#/p/g');assert.equal(ok.context.restoreError,'');
  const bad=await run(10,5);
  assert.equal(bad.context.restoreError,'502');
})().catch(e=>{console.error(e);process.exitCode=1;});
