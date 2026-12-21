'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const js=fs.readFileSync('src/decompnet/app/static/js/project-settings.js','utf8');
const source=js.slice(js.indexOf('$("reimportAttemptHistory").onclick'),js.indexOf('$("reimportBtn").onclick'));
const elements=new Map(), calls=[];
function node(){return {hidden:false,disabled:false,isConnected:true,textContent:'',children:[],
  append(child){this.children.push(child);},replaceChildren(){this.children=[];},
  querySelector(){return this.pre ||= node();}};}
const $=id=>{if(!elements.has(id))elements.set(id,node());return elements.get(id);};
const ctx={$,S:{slug:'game',dialogKind:''},encodeURIComponent,document:{createElement:node},
  dialog(_title,_body,kind){ctx.S.dialogKind=kind;},clock:()=>'<date>',
  beginWork(_log,_text,buttons){buttons.forEach(b=>b.disabled=true);return()=>buttons.forEach(b=>b.disabled=false);},
  showJobError(log,message){log.error=message;},
  async api(url){calls.push(url);if(url.includes('&attempt=9'))return {source:'<source>',header:'<header>'};
    if(url.includes('&attempt=8'))return {source:null,header:null,details:{example:'evidence'}};
    if(url.includes('&before=7'))return {attempts:[],before:null};
    return {attempts:[{id:9,function_name:'<removed>',attempted_at:1,agent:'agent',score:5},
      {id:8,function_name:'<orphan>',attempted_at:1,kind:'repair_evidence'}],before:7};}};
vm.createContext(ctx);vm.runInContext(source,ctx);
(async()=>{
  await $('reimportAttemptHistory').onclick();
  const rows=$('reimportHistoryRows'), older=$('reimportHistoryOlder');
  assert.equal(rows.children.length,2);assert.match(rows.children[0].children[0].textContent,/<removed>/);
  assert.match(rows.children[0].children[0].textContent,/Earlier score 5/);
  await rows.children[0].children[1].onclick();
  assert.equal($('reimportHistorySource').textContent,'<source>');
  assert.equal($('reimportHistoryHeader').querySelector('pre').textContent,'<header>');
  assert.equal($('reimportHistoryHeader').hidden,false);
  assert.match(rows.children[1].children[0].textContent,/Saved repair evidence/);
  assert.equal(rows.children[1].children[1].textContent,'View evidence');
  await rows.children[1].children[1].onclick();
  assert.equal($('reimportHistorySource').hidden,true);
  assert.equal($('reimportHistoryDetails').hidden,false);
  await older.onclick();assert.equal(older.hidden,true);assert.match(rows.textContent,/No earlier attempts/);
  assert(calls.some(url=>url.includes('slug=game') && url.includes('before=7')));
})().catch(error=>{console.error(error);process.exitCode=1;});
