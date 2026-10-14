from pathlib import Path
import zipfile
root=Path(r"C:\HCM Project Dashboard")
out=Path(r"C:\lm_hub_export\output\d0-overview-composition")
for path in (root/"attendance-theme.css",root/"AppsScript-Separated/Frontend/Styles.html",root/"AppsScript-Upload/Styles.html"):
    source=path.read_text(encoding="utf-8-sig")
    assert ".design-dark .att-page,.att-overview{" in source
    path.write_text(source.replace(".design-dark .att-page,.att-overview{",".design-dark .att-page,.design-dark .att-overview{"),encoding="utf-8")
(out/"Styles.html").write_bytes((root/"AppsScript-Separated/Frontend/Styles.html").read_bytes())
with zipfile.ZipFile(out/"D0-Overview-Composition.zip","w",zipfile.ZIP_DEFLATED) as archive:
    for name in ("Javascript.html","Styles.html","README.txt"):archive.write(out/name,name)
print("Overview dark theme scoped correctly; package updated.")
