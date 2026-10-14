const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const root='C:/HCM Project Dashboard/';
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve()};
function harness(file){
 const source=fs.readFileSync(root+file,'utf8');
 const match=source.match(/function d0SnapshotRequest\(force\)\{[\s\S]*?(?=function d0Model\(\))/);assert(match);
 const timers=new Map(),requests=[];let next=0;
 const context={Promise,Date,Error,String,Array,setTimeout(fn,ms){assert.equal(ms,90000);timers.set(++next,fn);return next},clearTimeout(id){timers.delete(id)},state:{bootReady:true,page:'d0'},D0:{loading:false,data:null,error:'',loadedAt:0,generation:0},d0IsPage:()=>true,render:()=>{},d0FetchRiders:()=>{}};
 context.fetch=()=>new Promise((resolve,reject)=>requests.push({resolve:data=>resolve({ok:true,json:()=>Promise.resolve(data)}),reject}));
 context.google={script:{run:{withSuccessHandler(resolve){return {withFailureHandler(reject){return {getD0Snapshot(force){requests.push({resolve,reject,force})}}}}}}}};
 vm.createContext(context);vm.runInContext(match[0],context);
 return {context,requests,timers};
}
async function check(file){
 let h=harness(file),c=h.context;
 const first=c.d0Fetch(true);await flush();assert(c.D0.loading);assert.equal(h.requests.length,1);
 c.d0Fetch(true);await flush();assert.equal(h.requests.length,1,'avoid duplicate calls');
 const old=h.requests[0];[...h.timers.values()][0]();await first;
 assert.equal(c.D0.loading,false);assert.match(c.D0.error,/90 seconds/);assert.equal(h.timers.size,0);
 const retry=c.d0Fetch(true);await flush();const data={sheets:{'Roster D0':[]}};h.requests[1].resolve(data);await retry;
 assert.equal(c.D0.data,data);assert.equal(c.D0.loading,false);assert.equal(c.D0.error,'');assert.equal(h.timers.size,0);
 old.resolve({sheets:{stale:[]}});await flush();assert.equal(c.D0.data,data,'late timed-out response must not overwrite retry');
 const failure=c.d0Fetch(true);await flush();h.requests[2].reject(Error('ACCESS_DENIED'));await failure;
 assert.match(c.D0.error,/ACCESS_DENIED/);assert.equal(c.D0.loading,false);assert.equal(c.D0.data,data,'failed refresh retains snapshot');assert.equal(h.timers.size,0);
 const invalid=c.d0Fetch(true);await flush();h.requests[3].resolve(null);await invalid;assert.match(c.D0.error,/empty or invalid/);assert.equal(c.D0.loading,false);
 h=harness(file);c=h.context;let renders=0;c.render=()=>{if(++renders===1)throw Error('render failed')};await c.d0Fetch(true);
 assert.equal(c.D0.loading,false);assert.match(c.D0.error,/render failed/);assert.equal(h.requests.length,0);
 if(file.endsWith('.html')){const full=fs.readFileSync(root+file,'utf8');for(const match of full.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/gi))new vm.Script(match[1]);}
 console.log('PASS '+file+': timeout, retry, late response, failure, invalid payload, render failure, syntax');
}
(async()=>{for(const file of ['d0-ui.js','AppsScript-Separated/Frontend/Javascript.html','AppsScript-Upload/Javascript.html'])await check(file)})().catch(err=>{console.error(err);process.exitCode=1});
