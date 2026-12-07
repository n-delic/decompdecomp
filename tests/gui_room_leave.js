'use strict';
// A guest whose overview predates joining still gets the guest panel (with Leave room), and leaving clears it.
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
let html='';const els={};const calls=[];
const box={querySelectorAll:()=>[],querySelector:()=>({})};
const room={role:'guest',connected:true,member:'Sam',host:'http://host',members:[]};
const ctx={S:{ov:{kind:'rom'},slug:'game'},esc:String,setHtml:(_,t)=>html=t,cmdBox:t=>t,wireCopies(){},wireRoomMatchReview(){},
 toast(){},confirm:()=>true,openJoin(){},openReconnect(){},teamOpen:()=>true,setInterval:()=>0,clearInterval(){},
 TEAM_GUEST_EVERY_MS:1,TEAM_HOST_EVERY_MS:1,renderHost(){html='HOST';},$:id=>(els[id]??={}),
 api:async(url,opts)=>{calls.push(url);if(url.startsWith('/api/collab?'))return ctx.S.ov.room?{room:ctx.S.ov.room}:{room}; return {ok:true};}};
vm.createContext(ctx);const src=fs.readFileSync('src/decompnet/app/static/js/project.js','utf8');
vm.runInContext('var teamTimer;'+src.slice(src.indexOf('function teamJoinHtml('),src.indexOf('// Per-function permuter')),ctx);
vm.runInContext(src.slice(src.indexOf('function roomAgentSummary('),src.indexOf('function renderHost(')),ctx);
ctx.box=box;
(async()=>{
 await vm.runInContext('renderTeam(box)',ctx);
 assert.match(html,/Leave room/);
 ctx.api=async(url)=>{calls.push(url);return url.startsWith('/api/collab?')?{room:null}:{ok:true};};
 await els.roomLeave.onclick();
 assert.ok(calls.includes('/api/collab/leave'));
 assert.equal(ctx.S.ov.room,null);
 await new Promise(r=>setTimeout(r,0));
 assert.equal(html,'HOST');
})().catch(e=>{console.error(e);process.exit(1);});
