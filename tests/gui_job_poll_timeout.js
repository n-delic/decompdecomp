"use strict";
// A poll that stalls must be asked again (the job runs on in the app), and only a long run of stalls gives up.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('src/decompnet/app/static/js/base.js','utf8');
function load(api){
  const timers=[],sleeps=[];
  const context={AbortController,Promise,Error,Math,Boolean,document:{hidden:false},api,
    JOB_POLL_MS:500,
    setTimeout:(callback,delay)=>{assert.equal(delay,10000);timers.push(callback);return timers.length;},
    clearTimeout:()=>{},
    sleep:ms=>{sleeps.push(ms);return Promise.resolve();}};
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('async function followJob'),source.indexOf('/* A job started'))
    +';this.followJob=followJob;this.STALLS=JOB_STALL_RETRIES;',context);
  return {context,timers,sleeps};
}
(async()=>{
  // Stalls twice, then the app answers: the follow carries on to the job's result.
  let polls=0,signals=[];
  const a=load((_url,options)=>{
    polls++;signals.push(options.signal);
    return polls<=2?new Promise(()=>{}):Promise.resolve({state:'done',log:[],progress:{},result:42});});
  const status={textContent:''};
  const following=a.context.followJob('job',{_workStatus:status});
  for(let i=0;i<2;i++){while(a.timers.length<=i)await new Promise(r=>setImmediate(r));a.timers[i]();}
  assert.equal(await following,42);
  assert.equal(polls,3);assert.ok(signals[0].aborted&&signals[1].aborted);
  assert.equal(status.textContent,'Reconnecting…');
  assert.ok(Math.max(...a.sleeps)<=5000);
  // Never answers: gives up with the timeout error after the allowed run of stalls, not before.
  const b=load(()=>new Promise(()=>{}));
  const stuck=b.context.followJob('job',null);
  let expired=0;
  const outcome=stuck.then(()=>'done',error=>error);
  for(;;){
    while(b.timers.length<=expired)await new Promise(r=>setImmediate(r));
    b.timers[expired++]();
    const settled=await Promise.race([outcome,new Promise(r=>setImmediate(()=>r(null)))]);
    if(settled)break;
  }
  const error=await outcome;
  assert.match(error.message,/timed out/);assert.equal(expired,b.context.STALLS+1);
})().catch(error=>{console.error(error);process.exitCode=1;});
