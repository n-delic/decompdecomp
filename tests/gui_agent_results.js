const fs=require('fs'), vm=require('vm'), assert=require('assert');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.parts={};this.isConnected=true;this.events={};}
  append(...nodes){this.children.push(...nodes);}
  querySelector(q){return this.parts[q] ||= new Element(q);}
  setAttribute(){}
  addEventListener(n,fn){this.events[n]=fn;}
}
const dialogs=[], calls=[], opened=[];
let drawerOpen=false;
const subtitle=new Element('p');
const context={document:{createElement:t=>new Element(t),addEventListener(){}},S:{slug:'demo'},
 $:id=>id==='dialogSubtitle'?subtitle:null,
 dialog:(title,html,kind)=>{const body=new Element('div');body.title=title;body.innerHTML=html;body.kind=kind;drawerOpen=true;dialogs.push(body);return body;},
 closeDialog:()=>{drawerOpen=false;},
 esc:s=>String(s).replaceAll('<','&lt;'),beginWork:()=>()=>{},toast:()=>{},openFn:n=>opened.push(n),
 compactAgentNumber:n=>String(n), agentRuntime:()=>60,agentTokenRate:()=>null,LIVE:['working'],
 api:async url=>{
   calls.push(url);
   if (calls.length===1) return {functions:[
     {id:7,name:'function<one>',status:'open',best_score:250,n_insns:10,improved_from:600,improved_to:250},
     {id:6,name:'function_later_matched',status:'matched',best_score:0,n_insns:10,improved_from:1000,improved_to:300},
     {id:5,name:'function_direct_match',status:'matched',best_score:0,n_insns:10,improved_from:400,improved_to:0},
   ],more:true};
   return {functions:[{id:3,name:'function<two>',status:'open',best_score:250,n_insns:10,improved_from:500,improved_to:400}],more:false};
 }};
vm.createContext(context);
const base=fs.readFileSync(require('path').join(__dirname,'../src/decompnet/app/static/js/base.js'),'utf8');
vm.runInContext(base.split('\n').filter(line=>line.startsWith('const pctOf =') || line.startsWith('const pctText =')).join('\n'),context);
const source=fs.readFileSync(require('path').join(__dirname,'../src/decompnet/app/static/js/agents.js'),'utf8');
vm.runInContext(source.slice(source.indexOf('async function showAgentResults'),source.indexOf('$("agentSort")')),context);
(async()=>{
 await context.showAgentResults({agent:'worker & one',label:'<label>',metrics_after:42},'improved');
 const panel=dialogs[0], list=panel.querySelector('[data-results]'), more=panel.querySelector('[data-more]');
 assert.equal(panel.title,'Improved functions');
 assert.equal(panel.kind,'agent-results');
 assert.equal(subtitle.textContent,'<label>');
 assert.equal(subtitle.hidden,false);
 assert(calls[0].includes('after=42'));
 assert(calls[0].includes('agent=worker%20%26%20one') && calls[0].includes('kind=improved'));
 assert.equal(list.children[0].children[0].textContent,'function<one>');
 assert.equal(list.children[0].children[1].textContent,'40% → 75%');
 assert.equal(list.children[1].children[1].textContent,'0% → 70% · now Matched (100%)');
 assert.equal(list.children[2].children[1].textContent,'60% → 100% · Matched');
 assert(panel.innerHTML.includes('Shows what this agent improved from and to'));
 assert.equal(vm.runInContext('pctText(pctOf(1,10))',context),'99.9%');
 assert.equal(vm.runInContext('pctOf(null,10)',context),null);
 assert.equal(more.hidden,false);await more.onclick();assert(calls[1].includes('before=5'));assert(more.hidden);
 assert.equal(list.children[3].children[1].textContent,'50% → 60% · now 75%');
 list.children[0].children[0].onclick();assert.deepEqual(opened,['function<one>']);assert.equal(drawerOpen,false);
 const metrics=context.agentMetrics({id:'one',label:'Worker',state:'working',tokens:123456}, {matched:2,improved:3,last_improvement:Date.now()/1000-120});
 assert(metrics.includes('data-result-kind="matched"') && metrics.includes('data-result-kind="improved"'));
 assert(metrics.includes('View 3 improved functions'));
 const usage=context.agentUsage({tokens:123456});
 assert(usage.includes('123.5k reported tokens') && usage.includes('Includes cache reads and writes'));
 await context.showAgentResults({agent:'worker',label:'Worker'},'worked');
 assert(calls.at(-1).includes('kind=worked'));
 assert.equal(dialogs.at(-1).title,'Functions worked on');
 assert(dialogs.at(-1).innerHTML.includes('Repeated submissions count once'));
 assert(metrics.includes('Last improvement') && metrics.includes('2m'));
 // A polishing agent's card times its latest polish, not a score improvement.
 const polish=context.agentMetrics({id:'two',label:'Polisher',state:'working',task:'readable'}, {polished:4,last_improvement:null,last_polish:Date.now()/1000-300});
 assert(polish.includes('Last polish') && polish.includes('5m ago') && !polish.includes('Last improvement'));
 assert(context.agentMetrics({id:'three',label:'Polisher',state:'working',task:'readable'}, {polished:0}).includes('Last polish</span> None yet'));
 console.log('Agent metric links, paged results, safe names and function navigation passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
