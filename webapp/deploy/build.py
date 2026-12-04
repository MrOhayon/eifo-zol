"""Build dist/shopping-list-v3.zip (code + catalog + deploy scripts + SHA256SUMS). Never includes db.json.
Run from the repo root:  python deploy/build.py"""
import hashlib, os, pathlib, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
files = {p.as_posix(): p for p in sorted(pathlib.Path('web').rglob('*')) if p.is_file()}
files['server/server.js'] = pathlib.Path('server/server.js')
files['server/data/catalog.json'] = pathlib.Path('server/data/catalog.json')
for n in ('deploy.sh', 'rollback.sh', 'DEPLOY.md'):
    files[n] = pathlib.Path('deploy') / n
assert not any('db.json' in k for k in files), 'db.json must never be packaged'

data = {}
for arc, p in files.items():
    b = p.read_bytes()
    if arc.endswith('.sh'):
        b = b.replace(b'\r\n', b'\n')
    data[arc] = b
sums = ''.join(f'{hashlib.sha256(b).hexdigest()}  {arc}\n' for arc, b in data.items() if arc != 'DEPLOY.md')

os.makedirs('dist', exist_ok=True)
out = pathlib.Path('dist/shopping-list-v3.zip')
stamp = (2026, 12, 4, 12, 0, 0)
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for arc, b in list(data.items()) + [('SHA256SUMS', sums.encode())]:
        zi = zipfile.ZipInfo(arc, stamp)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zi.external_attr = (0o755 if arc.endswith('.sh') else 0o644) << 16
        z.writestr(zi, b)
print(f'{out}  {out.stat().st_size:,} bytes  {len(data) + 1} files')
