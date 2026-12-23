"""Builds dist/front-desk.zip with only what someone needs to run the app.

python make_zip.py
The models are not in it: start.py downloads them on the first start. data/voice.npz holds the frequent sentences, already spoken.
"""
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
FILES = ['start.py', 'app.py', 'requirements.txt', 'README.md', 'app/page.html', 'data/voice.npz',
         *[str(p.relative_to(HERE)).replace('\\', '/') for folder in ('desk', 'app/example') for p in sorted((HERE / folder).glob('*')) if p.is_file()]]

out = HERE / 'dist' / 'front-desk.zip'
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in FILES:
        z.write(HERE / f, f'front-desk/{f}')
print(out, f'{out.stat().st_size / 2**20:.1f} MB')
