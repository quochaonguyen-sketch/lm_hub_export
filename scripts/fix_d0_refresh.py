from pathlib import Path
import re
import zipfile

root = Path(r'C:\HCM Project Dashboard')
output = Path(r'C:\lm_hub_export\output\d0-refresh-fix')
output.mkdir(parents=True, exist_ok=True)

request_local = "fetch('/d0-data.json',{cache:'no-store'}).then(function(r){if(!r.ok)throw Error('Could not load the backend snapshot');return r.json()})"
request_gas = "new Promise(function(resolve,reject){google.script.run.withSuccessHandler(resolve).withFailureHandler(reject).getD0Snapshot(force===true)})"
replacement = '''function d0SnapshotRequest(force){
 return new Promise(function(resolve,reject){
  var settled=false,timer=setTimeout(function(){finish(Error('D0 snapshot did not respond within 90 seconds. Please retry. If it continues, check getD0Snapshot in Apps Script Executions.'))},90000);
  function finish(err,data){if(settled)return;settled=true;clearTimeout(timer);if(err)reject(err);else resolve(data)}
  try{REQUEST.then(function(data){finish(null,data)},function(err){finish(err||Error('Could not load the backend snapshot'))})}catch(err){finish(err)}
 });
}
function d0Fetch(force){
 if(!state.bootReady||D0.loading||(!force&&D0.data&&Date.now()-D0.loadedAt<60000))return;
 D0.loading=true;D0.error='';
 return Promise.resolve().then(function(){
  if(d0IsPage())render();
  return d0SnapshotRequest(force);
 }).then(function(data){
  if(!data||typeof data!=='object'||!data.sheets||typeof data.sheets!=='object'||Array.isArray(data.sheets))throw Error('The D0 snapshot response was empty or invalid. Please retry.');
  D0.data=data;D0.model=null;D0.loadedAt=Date.now();D0.generation++;D0.riderCache={};D0.riderDisplay=null;D0.riderError={};D0.riderLoading={};D0.loading=false;
  if(d0IsPage()){render();if(state.page==='d0'&&D0.ridersOpened)d0FetchRiders(force===true)}
 }).catch(function(err){
  D0.loading=false;D0.error=err&&err.message?err.message:String(err||'Could not load the backend snapshot');
  if(d0IsPage())render();
 });
}
'''

targets = [root/'d0-ui.js', root/'AppsScript-Separated/Frontend/Javascript.html', root/'AppsScript-Upload/Javascript.html']
updates = {}
for path in targets:
    original = path.read_text(encoding='utf-8-sig')
    assert original.count('function d0Fetch(force){') == 1, path
    request = request_local if path.name == 'd0-ui.js' else request_gas
    changed, count = re.subn(r'function d0Fetch\(force\)\{.*?(?=function d0Model\(\))', lambda _: replacement.replace('REQUEST', request), original, flags=re.S)
    assert count == 1
    updates[path] = changed

exporter = root/'export-appsscript.py'
original = exporter.read_text(encoding='utf-8-sig')
start = original.index('old = "fetch(\'/d0-data.json\'')
end = original.index('rider_fetch = ', start)
updates[exporter] = original[:start] + 'old = ' + repr(request_local) + '\nassert old in d0\nd0 = d0.replace(old, ' + repr(request_gas) + ')\n' + original[end:]

for path, changed in updates.items():
    backup = output/'originals'/path.relative_to(root)
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(path.read_bytes())
    path.write_text(changed, encoding='utf-8')

frontend = targets[1]
(output/'Javascript.html').write_bytes(frontend.read_bytes())
(output/'README.txt').write_text('D0 Refresh fix: replace the Javascript HTML file in the existing Apps Script project with Javascript.html. Save and deploy a NEW VERSION of the existing web app deployment. The D0 request now stops waiting after 90 seconds, reports an error and enables Retry. This does not cancel an already running Apps Script execution. If the timeout repeats, inspect getD0Snapshot in Apps Script Executions for the server-side error/duration. No database or cookie changes.\n', encoding='utf-8')
with zipfile.ZipFile(output/'D0-Refresh-Fix.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for name in ['Javascript.html', 'README.txt']:
        archive.write(output/name, name)
print('Updated D0 source, exporter and both generated frontends; originals backed up. Delivery: ' + str(output/'D0-Refresh-Fix.zip'))
