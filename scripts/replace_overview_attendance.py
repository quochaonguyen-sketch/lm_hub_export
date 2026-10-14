from pathlib import Path
import zipfile
root=Path(r'C:\HCM Project Dashboard')
out=Path(r'C:\lm_hub_export\output\d0-overview-composition')
out.mkdir(parents=True,exist_ok=True)
old="function d0Overview(){return '<div class=\"d0-chart-grid\">'+d0RankChart()+'<div class=\"d0-chart-side\">'+d0InboundChart()+d0FleetChart()+'</div></div>'+d0AttendanceChart()}"
new="function d0Overview(){return '<div class=\"d0-chart-grid\">'+d0RankChart()+'<div class=\"d0-chart-side\">'+d0InboundChart()+d0FleetChart()+'</div></div><section class=\"d0-overview-attendance att-overview\" aria-label=\"Daily workforce breakdown\">'+attComposition('workforce')+attComposition('gender')+'</section>'}"
css_path=root/'attendance-theme.css';css=css_path.read_text(encoding='utf-8-sig')
new_css=css.replace('.att-page{--att-line:', '.att-page,.att-overview{--att-line:', 1).replace('.design-dark .att-page{', '.design-dark .att-page,.design-dark .att-overview{')+'\n/* Overview reuses the two daily attendance composition cards. */\n.att-overview{grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch}.att-overview .att-composition{min-width:0}\n@media(max-width:650px){.att-overview{grid-template-columns:minmax(0,1fr)}}\n'
updates={css_path:new_css}
for path in (root/'d0-ui.js',root/'AppsScript-Separated/Frontend/Javascript.html'):
    source=path.read_text(encoding='utf-8-sig');assert source.count(old)==1,path
    updates[path]=source.replace(old,new)
for path in (root/'AppsScript-Separated/Frontend/Styles.html',):
    source=path.read_text(encoding='utf-8-sig');assert css in source,path
    updates[path]=source.replace(css,new_css)
updates[root/'AppsScript-Upload/Javascript.html']=updates[root/'AppsScript-Separated/Frontend/Javascript.html']
updates[root/'AppsScript-Upload/Styles.html']=updates[root/'AppsScript-Separated/Frontend/Styles.html']
for path,source in updates.items():
    backup=out/'originals'/path.relative_to(root);backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(path.read_bytes())
    path.write_text(source,encoding='utf-8')
for name in ('Javascript.html','Styles.html'):(out/name).write_bytes((root/'AppsScript-Separated/Frontend'/name).read_bytes())
(out/'README.txt').write_text('Overview D0 replaces the Attendance chart with Staff by type and Gender distribution, using existing scoped daily roster totals. Replace Javascript and Styles HTML in the current Apps Script project, save and deploy a new version of the existing web app. The Attendance page retains its shift chart.\n',encoding='utf-8')
with zipfile.ZipFile(out/'D0-Overview-Composition.zip','w',zipfile.ZIP_DEFLATED) as archive:
    for name in ('Javascript.html','Styles.html','README.txt'):archive.write(out/name,name)
print('Updated 6 UI files; package:',out/'D0-Overview-Composition.zip')
