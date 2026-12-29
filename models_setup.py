"""Pack the two local models for a GitHub release, or install them from the downloaded parts.

  python models_setup.py check              are both models here and undamaged?
  python models_setup.py install FOLDER     join the downloaded parts in FOLDER into models\\
  python models_setup.py pack FOLDER        make the parts (maintainer only)

Every file is checked against the pinned upstream checksums in examples\\.
"""
from __future__ import annotations
import argparse, hashlib, json, shutil, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS = {'FLUX.2-klein-4B-int4-ov': HERE / 'examples/flux-upstream-inventory.json', 'Qwen3-8B-int4-ov': HERE / 'examples/qwen3-8b-inventory.json'}
SIZE, BLOCK, SUMS = 1_900_000_000, 1 << 22, 'SHA256SUMS.txt'


def matches(path, want):
    """Large files are pinned by SHA-256 and small ones by their Git object id."""
    if not path.is_file() or path.stat().st_size != want['size']: return False
    h = hashlib.sha256() if len(want['digest']) == 64 else hashlib.sha1(b'blob %d\0' % want['size'])
    with path.open('rb') as f:
        while d := f.read(BLOCK): h.update(d)
    return h.hexdigest() == want['digest']


def wrong(folder, inventory):
    return [n for n, want in json.loads(Path(inventory).read_text(encoding='utf-8'))['files'].items() if not matches(folder / n, want)]


def missing(root, models=MODELS): return [n for n, inv in models.items() if wrong(Path(root) / n, inv)]


class Split:
    """Write-only stream cut into numbered files."""
    def __init__(self, base, size): self.base, self.size, self.parts, self.sums, self.f, self.at = base, size, [], [], None, 0
    def next(self):
        self.end(); p = Path(f'{self.base}.{len(self.parts) + 1:03}'); self.parts.append(p); self.f = p.open('wb'); self.h = hashlib.sha256(); self.left = self.size
    def end(self):
        if self.f: self.f.close(); self.sums.append(self.h.hexdigest()); self.f = None
    def write(self, data):
        view = memoryview(data)
        while view:
            if not self.f or not self.left: self.next()
            piece = view[:self.left]; self.f.write(piece); self.h.update(piece); self.left -= len(piece); view = view[len(piece):]
        self.at += len(data); return len(data)
    def flush(self): pass


class Joined:
    """The parts read as one file."""
    def __init__(self, parts): self.parts = [(p, p.stat().st_size) for p in parts]; self.size = sum(n for _, n in self.parts); self.at = 0
    def seekable(self): return True
    def tell(self): return self.at
    def seek(self, to, how=0): self.at = to + (0, self.at, self.size)[how]; return self.at
    def read(self, n=-1):
        n = self.size - self.at if n is None or n < 0 else min(n, self.size - self.at); out = []; start = 0
        for p, size in self.parts:
            if n > 0 and start <= self.at < start + size:
                with p.open('rb') as f: f.seek(self.at - start); d = f.read(min(n, start + size - self.at))
                out.append(d); self.at += len(d); n -= len(d)
            start += size
        return b''.join(out)


def pack(source, out, models=MODELS, size=SIZE):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); parts, lines = [], []
    for name, inv in models.items():
        if bad := wrong(Path(source) / name, inv): raise ValueError(f'{name} does not match its pinned checksums: {", ".join(bad)}')
        split = Split(out / f'{name}.zip', size)
        with zipfile.ZipFile(split, 'w', zipfile.ZIP_STORED) as z:
            for n in json.loads(Path(inv).read_text(encoding='utf-8'))['files']: z.write(Path(source) / name / n, n)
        split.end(); parts += split.parts; lines += [f'{h}  {p.name}' for h, p in zip(split.sums, split.parts)]
    (out / SUMS).write_text('\n'.join(lines) + '\n', encoding='utf-8'); return parts


def install(parts, root, models=MODELS):
    parts, root = Path(parts), Path(root); todo = missing(root, models); done = []
    if not todo: return done
    if not (parts / SUMS).exists(): raise ValueError(f'{SUMS} is missing from {parts}. Download every file of the release into one folder')
    sums = dict(reversed(l.split('  ', 1)) for l in (parts / SUMS).read_text(encoding='utf-8').splitlines() if l)
    for name in todo:
        mine = sorted(p for p in sums if p.startswith(f'{name}.zip.'))
        for p in mine:
            h = hashlib.sha256()
            if not (parts / p).is_file(): raise ValueError(f'{p} is missing. Download it again')
            with (parts / p).open('rb') as f:
                while d := f.read(BLOCK): h.update(d)
            if h.hexdigest() != sums[p]: raise ValueError(f'{p} is damaged. Download it again')
        temp = root / f'{name}.partial'; allowed = set(json.loads(Path(models[name]).read_text(encoding='utf-8'))['files'])
        with zipfile.ZipFile(Joined([parts / p for p in mine])) as z:
            for n in z.namelist():
                if n not in allowed: raise ValueError(f'Unexpected file in {name}: {n}')
                (temp / n).parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as a, (temp / n).open('wb') as b: shutil.copyfileobj(a, b, BLOCK)
        if bad := wrong(temp, models[name]): raise ValueError(f'{name} failed its check: {", ".join(bad)}')
        if (root / name).exists(): raise ValueError(f'{root / name} exists but is damaged. Move it away and run this again')
        temp.rename(root / name); done.append(name)
    return done


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument('command', choices=['check', 'install', 'pack']); p.add_argument('folder', nargs='?', default=str(HERE / 'model-parts')); a = p.parse_args(argv)
    try:
        if a.command == 'pack': print('\n'.join(f'{x.name}  {x.stat().st_size / 1e9:.2f} GB' for x in pack(HERE / 'models', a.folder)))
        elif a.command == 'install': print('Installed:', ', '.join(install(a.folder, HERE / 'models')) or 'nothing to do, both models are already good')
        elif gone := missing(HERE / 'models'): print('Missing or damaged:', ', '.join(gone)); return 1
        else: print('Both models are ready')
        return 0
    except (ValueError, OSError) as e: print(e, file=sys.stderr); return 1


if __name__ == '__main__': raise SystemExit(main())
