'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=require('./gui_scripts.js').family('steering');
const facts=source.slice(source.indexOf('function renderProjectFacts('), source.indexOf('/* What the project covers'));
const sdk=source.slice(source.indexOf('async function renderSdkSelection()'), source.indexOf('$("sdkSelectionSave").onclick'));
const elements={},$=id=>elements[id]??={value:'',innerHTML:'',dataset:{},options:[],hidden:false,replaceChildren(){this.innerHTML='';}};
const pending=[];
const ctx={$,S:{slug:'first',gen:1,st:{}},esc:String,bytes:String,encodeURIComponent,
 projectCompilerFacts:()=>[],refreshReimport(){},renderScope(){},loadDataRegions(){},loadBlockerReviews(){},loadCodeAudit(){},renderDeepSweep(){},refreshCompilerComparison(){},fillCompilers(){},renderCompilerWaiting(){},loadCompilerAnswer(){},
 api(url){return new Promise((resolve,reject)=>pending.push({url,resolve,reject}));}};
// which failures are worth another try is base.js's to say
const base=fs.readFileSync('src/decompnet/app/static/js/base.js','utf8'),poll=base.indexOf('function transientPoll');
vm.createContext(ctx);vm.runInContext(base.slice(poll,base.indexOf('\n}\n',poll)+3)+'\nconst SDK_SELECTION_RETRIES=0;\n'+sdk+'\n'+facts,ctx);
const overview=(title,folder)=>({title,folder,platform_name:'Platform',rom:{game_code:title},functions:10,compiler:{name:'Compiler',flags:[]},compilers:[]});
(async()=>{
 ctx.S.ov=overview('First','/first');const first=ctx.renderProjectSettings();
 assert.match($('projFacts').innerHTML,/First/);
 ctx.S.slug='second';ctx.S.gen++;ctx.S.ov=overview('Second','/second');const second=ctx.renderProjectSettings();
 assert.match($('projFacts').innerHTML,/Second/);assert.doesNotMatch($('projFacts').innerHTML,/First/);
 pending[1].resolve({selection:null,libraries:[{corpus:'new',detected:1,enabled:true}]});await second;
 pending[0].resolve({selection:[],libraries:[{corpus:'old',detected:99,enabled:true}]});await first;
 assert.match($('projFacts').innerHTML,/Second/);assert.match($('sdkChoices').innerHTML,/new/);assert.doesNotMatch($('sdkChoices').innerHTML,/old/);
 ctx.S.slug='third';ctx.S.gen++;ctx.S.ov=overview('Third','/third');const third=ctx.renderProjectSettings();
 assert.match($('projFacts').innerHTML,/Third/);
 // a refusal is the panel's to show: thrown, it ended renderProjectSettings and the rest of Settings with it
 pending[2].reject(new Error('SDK unavailable'));await third;
 assert.equal($('sdkDetected').textContent,"Could not read this game's libraries: SDK unavailable");
 assert.match($('projFacts').innerHTML,/Third/);

ctx.renderProjectFacts({...overview('ROM', '/rom'), bytes:200,rom:{size:1000,byte_order:'z64'}});
assert.match($('projFacts').innerHTML, /Functions[\s\S]*Total ROM size[\s\S]*1000[\s\S]*Estimated non-code data[\s\S]*800/);
ctx.renderProjectFacts({...overview('ELF', '/elf'),bytes:200,rom:{size:1000,byte_order:'elf'}});
assert.match($('projFacts').innerHTML,/Total program size/);
ctx.renderProjectFacts({...overview('Expanded', '/expanded'),bytes:2000,rom:{size:1000}});
assert.match($('projFacts').innerHTML,/Unavailable: detected code exceeds/);
assert.doesNotMatch($('projFacts').innerHTML,/-1000/);
ctx.renderProjectFacts(overview('Unknown','/unknown'));
assert.doesNotMatch($('projFacts').innerHTML,/Total ROM size|Estimated non-code data/);

 console.log('project facts navigation passed');
})().catch(error=>{console.error(error);process.exit(1);});
