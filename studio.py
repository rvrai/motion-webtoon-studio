"""Portable local-first Motion Webtoon Studio. Python 3.11+ standard library only."""
from __future__ import annotations
import argparse, contextlib, http.client, hashlib, io, html, json, os, re, shutil, sqlite3, sys, tempfile, time, uuid, zipfile
from pathlib import Path
from urllib.parse import urlsplit

MAX_CHAPTERS=1017
MAX_PAGES=400
MAX_STORY=32*1024*1024
MAX_ASSET=16*1024*1024
MAX_CHAPTER_MEDIA=192*1024*1024
BATCH=10
class DeliberatePause(Exception):pass

def sha(data): return hashlib.sha256(data).hexdigest()
def sha_file(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(1024*1024),b''):h.update(data)
    return h.hexdigest()
def canonical(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
def atomic(path:Path,data:bytes):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.tmp-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

_NUMBER_WORD=r'(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)'
_ROMAN=r'(?-i:(?=[MDCLXVI])M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))'
_HEADING=re.compile(r'(?im)^[ \t]*(#{1,6}[ \t]*)?(?:(?:chapter|अध्याय)[ \t]+(?:\d+|'+_ROMAN+r'|'+_NUMBER_WORD+r'(?:(?:[ \t]+and)?[ \t-]+'+_NUMBER_WORD+r')*)|prologue|epilogue|interlude)(?![\w-])([^\n]*)$')
def _headings(text):
    """Heading lines only. Prose such as "Chapter 3 of the old book was torn." continues in lower case."""
    for m in _HEADING.finditer(text):
        rest=m.group(2)
        if m.group(1) or not rest.strip() or rest.lstrip()[0] in ':.-–—|(' or (rest[0] in ' \t' and not rest.lstrip()[0].islower()):yield m

def split_story(text):
    text=text.removeprefix('\ufeff')
    if len(text.encode('utf-8'))>MAX_STORY: raise ValueError('Story exceeds 32 MiB')
    matches=list(_headings(text))
    if not matches:
        if not text.strip():raise ValueError('Story is empty')
        return [('Chapter 1',text.strip())]
    if len(matches)>MAX_CHAPTERS:raise ValueError('Maximum 1017 chapters')
    front=text[:matches[0].start()].strip()
    result=[('Front matter',front)] if front else []
    if len(result)+len(matches)>MAX_CHAPTERS:raise ValueError('Maximum 1017 chapters including front matter')
    for i,m in enumerate(matches):
        body=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)].strip()
        if not body: raise ValueError(f'Chapter {i+1} is empty')
        result.append((m.group().strip().lstrip('# ').strip(),body))
    return result

def validate_worker_url(url):
    p=urlsplit(url)
    if p.scheme!='http' or p.hostname not in ('127.0.0.1','::1') or p.username or p.password or p.query or p.fragment or not p.port or not p.path.startswith('/'):
        raise ValueError('Worker endpoint must be explicitly configured HTTP loopback IP and port, no credentials/query')
    return url

def request_local_json(url,payload,timeout=30,max_response=512*1024):
    """Only numeric loopback. Direct HTTP client, never proxy or follow redirects."""
    p=urlsplit(validate_worker_url(url));body=canonical(payload)
    if not 1<=timeout<=600 or not 1024<=max_response<=12*1024*1024 or len(body)>512*1024:raise ValueError('Worker request too large or timeout outside 1–600s')
    h=http.client.HTTPConnection(p.hostname,p.port,timeout=timeout)
    try:
        h.request('POST',p.path,body=body,headers={'Content-Type':'application/json','Accept':'application/json','Connection':'close'})
        response=h.getresponse()
        if response.status!=200:
            try:why=' '.join(str(json.loads(response.read(4096)).get('error','')).split())[:250]
            except (ValueError,AttributeError):why=''
            raise ValueError(f'Local worker HTTP {response.status}; redirects never followed'+(f': {why}' if why else ''))
        if not response.getheader('Content-Type','').lower().startswith('application/json'):raise ValueError('Local worker must return JSON')
        data=response.read(max_response+1)
        if len(data)>max_response:raise ValueError('Local worker response exceeds bounded limit')
        value=json.loads(data)
        if not isinstance(value,dict):raise ValueError('Expected worker JSON object')
        return value
    finally:h.close()

class Studio:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.root/'checkpoint.sqlite3',isolation_level=None,timeout=10)
        self.db.row_factory=sqlite3.Row
        self._verified_volumes={}
        self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chapters(id INTEGER PRIMARY KEY,title TEXT NOT NULL,body TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'queued',token TEXT,expires REAL,reason TEXT,receipt TEXT);
CREATE TABLE IF NOT EXISTS volumes(first_id INTEGER PRIMARY KEY,last_id INTEGER NOT NULL,digest TEXT NOT NULL);''')
        if 'approved_digest' not in {r[1] for r in self.db.execute('PRAGMA table_info(chapters)')}:self.db.execute('ALTER TABLE chapters ADD COLUMN approved_digest TEXT')
        if 'candidate_digest' not in {r[1] for r in self.db.execute('PRAGMA table_info(chapters)')}:self.db.execute('ALTER TABLE chapters ADD COLUMN candidate_digest TEXT')
        if 'qa_digest' not in {r[1] for r in self.db.execute('PRAGMA table_info(chapters)')}:self.db.execute('ALTER TABLE chapters ADD COLUMN qa_digest TEXT')
    def close(self):self.db.close()
    @contextlib.contextmanager
    def exclusive_worker(self):
        """Hold the project's only worker slot. The OS drops the lock when a process dies, so any
        lease still recorded once we own it belongs to a dead worker and is safe to requeue."""
        with open(self.root/'worker.lock','a+b') as f:
            deadline=time.monotonic()+3 # a just-killed worker can take a moment to exit
            while True:
                f.seek(0)
                try:
                    if os.name=='nt':
                        import msvcrt;msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl;fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except OSError as e:
                    if time.monotonic()>=deadline:raise ValueError('Another worker is already running for this project') from e
                    time.sleep(.1)
            try:
                self.db.execute('BEGIN IMMEDIATE')
                try:
                    self.db.execute("UPDATE chapters SET state='queued',token=NULL,expires=NULL WHERE state='working'")
                    self.setmeta('design_token','');self.setmeta('design_expiry','0');self.db.execute('COMMIT')
                except BaseException:self.db.execute('ROLLBACK');raise
                yield
            finally:
                if os.name=='nt':f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
    def meta(self,k,default=None):
        v=self.db.execute('SELECT v FROM meta WHERE k=?',(k,)).fetchone();return v[0] if v else default
    def setmeta(self,k,v):self.db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,str(v)))
    def set_paused(self,paused):self.setmeta('paused','1' if paused else '0')
    def import_story(self,text):
        items=split_story(text);digest=sha(canonical(items))
        self.db.execute('BEGIN IMMEDIATE')
        try:
            old=self.meta('source_digest')
            if old and old!=digest:raise ValueError('Project already contains a different story; choose a new project folder')
            if not old:
                self.db.executemany('INSERT INTO chapters(id,title,body) VALUES(?,?,?)',[(i+1,t,b) for i,(t,b) in enumerate(items)])
                self.setmeta('source_digest',digest)
            self.db.execute('COMMIT')
        except BaseException:self.db.execute('ROLLBACK');raise
        return len(items)
    def status(self):
        return {'project':str(self.root),'paused':self.meta('paused')=='1','counts':dict(self.db.execute('SELECT state,count(*) FROM chapters GROUP BY state')),'total':self.db.execute('SELECT count(*) FROM chapters').fetchone()[0], 'blocked':[dict(r) for r in self.db.execute("SELECT id,reason FROM chapters WHERE state='blocked' ORDER BY id")], 'volumes':[dict(r) for r in self.db.execute('SELECT * FROM volumes ORDER BY first_id')]}
    def claim(self,now=None,seconds=600,chapter=None):
        """Next chapter in order, or exactly the one asked for (then earlier chapters set aside do not block it)."""
        now=time.time() if now is None else now
        if seconds<=0 or seconds>1800:raise ValueError('Lease must be 1–1800 seconds')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.db.execute("UPDATE chapters SET state='queued',token=NULL,expires=NULL WHERE state='working' AND expires<=?",(now,))
            row=self.db.execute("SELECT id,state FROM chapters WHERE state!='done' AND (? IS NULL OR id=?) ORDER BY id LIMIT 1",(chapter,chapter)).fetchone()
            if self.meta('paused')=='1' or self.db.execute("SELECT 1 FROM chapters WHERE state='working'").fetchone() or not row or row['state']!='queued':
                self.db.execute('COMMIT');return None
            token=uuid.uuid4().hex;self.db.execute("UPDATE chapters SET state='working',token=?,expires=? WHERE id=?",(token,now+seconds,row['id']));self.db.execute('COMMIT');return row['id'],token
        except BaseException:self.db.execute('ROLLBACK');raise
    def release(self,chapter,token):self.db.execute("UPDATE chapters SET state='queued',token=NULL,expires=NULL WHERE id=? AND token=?",(chapter,token))
    def complete(self,chapter,token,now=None,receipt=None):
        now=time.time() if now is None else now
        if not receipt:return False
        return self.db.execute("UPDATE chapters SET state='done',token=NULL,expires=NULL,reason=NULL,receipt=? WHERE id=? AND token=? AND state='working' AND expires>?",(receipt,chapter,token,now)).rowcount==1
    def unblock(self,chapter): self.db.execute("UPDATE chapters SET state='queued',reason=NULL WHERE id=? AND state='blocked'",(chapter,))
    def _block(self,chapter,token,reason):self.db.execute("UPDATE chapters SET state='blocked',reason=?,token=NULL,expires=NULL WHERE id=? AND token=?",(str(reason)[:500],chapter,token))
    def _safe(self,path):
        if not isinstance(path,str) or not path or '\\' in path or ':' in path:raise ValueError('Invalid asset relative path')
        p=(self.root/path).resolve()
        if not p.is_relative_to(self.root/'assets') or not p.is_file():raise ValueError(f'Missing asset: {path}')
        if p.stat().st_size>MAX_ASSET:raise ValueError('Asset exceeds 16 MiB')
        return p
    def _asset(self,ref):
        p=self._safe(ref['file']); data=p.read_bytes(); digest=sha(data)
        if digest!=ref['sha256']:raise ValueError('Locked asset hash changed: '+ref['file'])
        # Only inert raster user assets (SVG allowed for authored demo only, never imported external SVG).
        ext=p.suffix.lower()
        if ext=='.svg' and self.meta('demo')!='1':raise ValueError('SVG disabled for real projects; use PNG/JPEG/WebP')
        if ext not in ('.png','.jpg','.jpeg','.webp','.svg'):raise ValueError('Unsupported image type')
        if ext=='.png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('Invalid PNG signature')
        if ext in ('.jpg','.jpeg') and not data.startswith(b'\xff\xd8'):raise ValueError('Invalid JPEG signature')
        if ext=='.webp' and not (data.startswith(b'RIFF') and data[8:12]==b'WEBP'):raise ValueError('Invalid WebP signature')
        if ext!='.svg':
            try:
                from PIL import Image
                with Image.open(io.BytesIO(data)) as im:
                    if not 1<=im.width<=4096 or not 1<=im.height<=4096 or im.width*im.height>16_000_000:raise ValueError('Image dimensions exceed safe cap')
                    im.verify()
                with Image.open(io.BytesIO(data)) as im:im.load()
            except ImportError:raise ValueError('Validating actual raster requires already-authorized Pillow; no automatic install')
            except (OSError,ValueError,Image.DecompressionBombError) as e:raise ValueError('Raster decode/integrity failed') from e
        return digest+ext,data
    def template_plan(self,chapter):
        row=self.db.execute('SELECT title,body FROM chapters WHERE id=?',(chapter,)).fetchone()
        if not row:raise ValueError('Unknown chapter')
        registry=json.loads((self.root/'assets'/'registry.json').read_text(encoding='utf-8'))
        path=self.root/'candidates'/f'{chapter:04}.json'
        if path.exists():raise ValueError('Candidate already exists; edit it rather than overwrite')
        atomic(path,canonical({'chapter':chapter,'approved':False,'registry_sha256':sha(canonical(registry)),'story_sha256':sha(canonical([row['title'],row['body']])),'pages':[]}));return path
    def approve_plan(self,chapter,expected_candidate_digest=None,qa_receipt=None,design_token=None):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row=self.db.execute('SELECT state,candidate_digest,qa_digest FROM chapters WHERE id=?',(chapter,)).fetchone()
            if not row or row['state'] in ('working','done'):raise ValueError('Chapter missing, actively leased, or already completed; use new project for revision')
            if row['candidate_digest']:
                digest=row['candidate_digest']
                if expected_candidate_digest is not None and (digest!=expected_candidate_digest or self.meta('paused')=='1' or not design_token or self.meta('design_token')!=design_token or float(self.meta('design_expiry','0'))<=time.time()):raise ValueError('Automatic candidate checkpoint, pause, or design lease invalid')
                candidate=json.loads((self.root/'candidates'/f'{chapter:04}-{digest}.json').read_text(encoding='utf-8'))
                if sha(canonical(candidate))!=digest:raise ValueError('Automatic candidate digest mismatch')
            else:
                if expected_candidate_digest is not None:raise ValueError('Automatic candidate missing')
                candidate=json.loads((self.root/'candidates'/f'{chapter:04}.json').read_text(encoding='utf-8'))
            if qa_receipt is not None:
                if expected_candidate_digest is None or not re.fullmatch(r'[0-9a-f]{64}',qa_receipt) or qa_receipt!=row['qa_digest']:raise ValueError('Invalid or unsealed candidate QA receipt')
                candidate['local_qa_result_sha256']=qa_receipt
            if candidate.get('approved') is not False:raise ValueError('Candidate must be unapproved before explicit approval')
            candidate['approved']=True
            self._prepare(chapter,candidate)
            if expected_candidate_digest is not None and (self.meta('design_token')!=design_token or float(self.meta('design_expiry','0'))<=time.time() or self.meta('paused')=='1'):raise ValueError('Design lease expired or paused before approval publication')
            atomic(self.root/'plans'/f'{chapter:04}.json',canonical(candidate))
            if expected_candidate_digest is not None and (self.meta('design_token')!=design_token or float(self.meta('design_expiry','0'))<=time.time() or self.meta('paused')=='1'):raise ValueError('Design lease expired or paused before approval checkpoint')
            self.db.execute('UPDATE chapters SET approved_digest=? WHERE id=?',(sha(canonical(candidate)),chapter));self.unblock(chapter);self.db.execute('COMMIT')
        except BaseException:self.db.execute('ROLLBACK');raise
    def _prepare(self,chapter,plan=None):
        if plan is None:
            plan=json.loads((self.root/'plans'/f'{chapter:04}.json').read_text(encoding='utf-8'))
            approved=self.db.execute('SELECT approved_digest FROM chapters WHERE id=?',(chapter,)).fetchone()
            if not approved or not approved[0] or approved[0]!=sha(canonical(plan)):raise ValueError('Approved plan digest mismatch; explicit reapproval required')
        if plan.get('approved') is not True or plan.get('chapter')!=chapter:raise ValueError('Chapter plan must be explicitly approved and bound to chapter')
        if 'registry_file' in plan:
            digest=plan.get('registry_sha256','')
            if not re.fullmatch(r'[0-9a-f]{64}',digest) or plan['registry_file']!=f'assets/registries/{chapter:04}-{digest}.json':raise ValueError('Invalid immutable registry address')
            rp=self.root/plan['registry_file']
            if rp.is_symlink() or not rp.resolve().is_relative_to(self.root/'assets'/'registries'):raise ValueError('Invalid immutable registry path')
        else:rp=self.root/'assets'/'registry.json'
        registry=json.loads(rp.read_text(encoding='utf-8'))
        # Bind both the plan and character bible to immutable explicit chapter approval.
        if plan.get('registry_sha256')!=sha(canonical(registry)):raise ValueError('Character bible changed; reapproval required')
        if not isinstance(plan.get('pages'),list) or not 1<=len(plan['pages'])<=MAX_PAGES:raise ValueError(f'Plan needs 1–{MAX_PAGES} pages')
        characters=registry['characters']; scene_assets=registry['assets']
        row=self.db.execute('SELECT title,body FROM chapters WHERE id=?',(chapter,)).fetchone()
        if plan.get('story_sha256')!=sha(canonical([row['title'],row['body']])):raise ValueError('Plan not bound to exact story chapter')
        files={}; pages=[]; checked={}
        def add(ref):
            # Decode each distinct file once per pass; published bytes are the ones checked here.
            key=(ref['file'],ref['sha256'])
            if key in checked:return checked[key]
            name,data=self._asset(ref)
            if name not in files and sum(map(len,files.values()))+len(data)>MAX_CHAPTER_MEDIA:raise ValueError('Unique chapter media exceeds 192 MiB cap')
            files[name]=data;checked[key]='media/'+name;return checked[key]
        for page in plan['pages']:
            if not isinstance(page.get('dialogue'),list) or len(page['dialogue'])>12:raise ValueError('Dialogue must be a list of at most 12 bubbles')
            layers=[]
            # Each visible layer references an asset revision; character's approved front/side/back must all exist.
            if not isinstance(page.get('layers'),list) or not 1<=len(page['layers'])<=12:raise ValueError('Each page needs actual rendered image layers')
            for layer in page['layers']:
                asset_id=layer['asset_id']; ref=scene_assets[asset_id]
                if not ref.get('version'):raise ValueError('Asset version missing')
                expected=layer.get('version')
                if expected!=ref.get('version'):raise ValueError('Asset revision mismatch')
                if 'character_id' in layer:
                    cid=layer['character_id'];c=characters[cid]
                    if layer.get('character_version')!=c['version']:raise ValueError('Character version mismatch')
                    for view in ('front','side','back'):add(c[view])
                    # Image provenance must explicitly bind exact approved identity version, not automatic proof of similarity.
                    if ref.get('character_id')!=cid or ref.get('character_version')!=c['version']:raise ValueError('Image lacks matching identity declaration')
                if 'character_refs' in layer:
                    refs=layer['character_refs']
                    if not isinstance(refs,dict) or not refs or ref.get('character_refs')!=refs:raise ValueError('Composite scene lacks exact identity references')
                    for cid,version in refs.items():
                        char=characters[cid]
                        if version!=char['version']:raise ValueError('Composite character identity mismatch')
                        for view in ('front','side','back'):add(char[view])
                motion=layer.get('motion','none')
                if motion not in ('none','drift','breathe','glow'):raise ValueError('Unsupported motion')
                layers.append({'src':add(ref),'motion':motion,'alt':str(layer.get('alt',''))[:200]})
            if not isinstance(page.get('continuity'),dict) or any(not isinstance(page['continuity'].get(k),str) or not page['continuity'][k] for k in ('timeline','clothing','accessories','scenery','lighting')):raise ValueError('Page needs timeline, clothing, accessories, scenery and lighting versions')
            for layer in page['layers']:
                ref=scene_assets[layer['asset_id']]
                if 'character_id' in layer or 'character_refs' in layer:
                    for key,field in [('clothing','clothing_version'),('accessories','accessory_version'),('lighting','lighting_version')]:
                        if ref.get(field)!=page['continuity'][key]:raise ValueError(f'Character render {key} mismatch')
            bubbles=[]
            for bubble in page['dialogue']:
                if bubble['speaker'] not in characters and bubble['speaker'] not in ('narrator','voice'):raise ValueError('Unknown dialogue speaker')
                if not isinstance(bubble['text'],str) or not 0<len(bubble['text'])<=500:raise ValueError('Dialogue text invalid')
                item={'by':bubble['speaker'] if bubble['speaker'] in characters else None,'speaker':characters[bubble['speaker']]['name'] if bubble['speaker'] in characters else '' if bubble['speaker']=='voice' else 'Narrator','text':bubble['text']}
                if 'placement' in bubble:
                    anchor=bubble['placement']
                    if not isinstance(anchor,dict) or set(anchor)!={'x','y','width','style','tail'} or any(type(anchor[k])!=int for k in ('x','y','width')):raise ValueError('Invalid dialogue anchor')
                    if not (3<=anchor['x']<=80 and 3<=anchor['y']<=70 and 25<=anchor['width']<=85 and anchor['x']+anchor['width']<=97):raise ValueError('Dialogue anchor outside safe bounds')
                    if anchor['style'] not in ('speech','caption') or anchor['tail'] not in ('left','right','none') or (anchor['style']=='caption' and anchor['tail']!='none') or len(item['text'])>180:raise ValueError('Unsafe inset dialogue placement')
                    item['placement']=anchor
                bubbles.append(item)
            aspect=page.get('aspect',[4,5])
            if not isinstance(aspect,list) or len(aspect)!=2 or any(type(x)!=int or not 1<=x<=4096 for x in aspect) or not .45<=aspect[0]/aspect[1]<=1.2:raise ValueError('Unsafe aspect ratio')
            cast={cid:{k:characters[cid][k] for k in ('hair','skin') if k in characters[cid]} for layer in page['layers'] for cid in layer.get('character_refs',{})}
            pages.append({'cast':cast,'layers':layers,'dialogue':bubbles,'continuity':page['continuity'],'aspect':aspect})
        return row['title'],pages,files,sha(canonical(plan))
    def _render(self,title,pages):
        esc=lambda v:html.escape(str(v),quote=True)
        sections=[]
        for i,p in enumerate(pages,1):
            layers=''.join(f'<img class="layer {esc(l["motion"])}" src="{esc(l["src"])}" alt="{esc(l["alt"])}">' for l in p['layers'])
            bubbles=''.join(f'<div class="bubble"><strong>{esc(b["speaker"])}</strong><p>{esc(b["text"])}</p></div>' for b in p['dialogue'] if 'placement' not in b)
            inset=[]
            for b in p['dialogue']:
                if 'placement' not in b:continue
                a=b['placement'];inset.append(f'<div class="bubble inset {a["style"]} tail-{a["tail"]}" style="left:{a["x"]}%;top:{a["y"]}%;width:{a["width"]}%" aria-label="{esc(b["speaker"])}"><p>{esc(b["text"])}</p></div>')
            w,h=p['aspect'];inset=''.join(inset);below=f'<div class="dialogue">{bubbles}</div>' if bubbles else ''
            sections.append(f'<section class="page" aria-label="Page {i}"><div class="art" style="aspect-ratio:{w}/{h}">{layers}{inset}</div>{below}</section>')
        css='''*{box-sizing:border-box}body{background:#111722;color:#f6f2eb;font:16px system-ui,sans-serif;margin:0}header{position:sticky;top:0;background:#151d2d;padding:1rem;z-index:5;display:flex;gap:1rem;align-items:center;flex-wrap:wrap}main{max-width:720px;margin:auto}.page{margin:1rem 0 2.2rem;background:#202b3a;overflow:hidden}.art{position:relative;aspect-ratio:4/5;overflow:hidden}.layer{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}.drift{animation:drift 9s ease-in-out infinite}.breathe{animation:breathe 7s ease-in-out infinite}.glow{animation:glow 5s ease-in-out infinite}@keyframes drift{0%,100%{transform:scale(1.025) translateX(-.3%)}50%{transform:scale(1.025) translateX(.7%)}}@keyframes breathe{50%{transform:scale(1.012)}}@keyframes glow{50%{opacity:.92}}.dialogue{margin:-1px 0 0;padding:1rem;display:grid;gap:.6rem}.bubble{background:white;color:#182330;border-radius:22px;padding:.8rem 1rem;max-width:94%;box-shadow:0 4px 8px #0003}.bubble:nth-child(even){margin-left:auto}.bubble p{margin:.3rem 0;white-space:pre-wrap}.inset{position:absolute;z-index:3;font-size:clamp(12px,3.1vw,18px);line-height:1.3;padding:.65em .85em;box-shadow:0 3px 8px #0005;overflow-wrap:break-word;animation:none}.inset p{margin:0}.inset.caption{border-radius:2px;background:#f7efde;border-left:3px solid #cdab70;font-style:italic}.inset.speech{border:1.5px solid #11202a;border-radius:46% / 38%;padding:.85em 1.05em;text-align:center}.inset.speech.tail-left:after,.inset.speech.tail-right:after{content:"";position:absolute;bottom:-10px;width:12px;height:12px;background:white;border-right:1.5px solid #11202a;border-bottom:1.5px solid #11202a;transform:rotate(45deg)}.inset.speech.tail-left:after{left:21%}.inset.speech.tail-right:after{right:21%}.paused .layer{animation-play-state:paused!important}@media(prefers-reduced-motion:reduce){.layer{animation:none!important}}button{background:#87e0bf;color:#102d26;border:0;border-radius:8px;padding:.7rem;font-weight:700}'''
        return ('<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\' file: data:; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'"><title>'+esc(title)+'</title><style>'+css+'</style><header><h1>'+esc(title)+'</h1><button id="motion" aria-pressed="false">Pause motion</button><span id="status" aria-live="polite"></span></header><main>'+''.join(sections)+'</main><script>const b=document.getElementById("motion");b.addEventListener("click",()=>{const p=document.body.classList.toggle("paused");b.textContent=p?"Resume motion":"Pause motion";b.setAttribute("aria-pressed",String(p));document.getElementById("status").textContent=p?"Motion paused":"Motion playing";});</script></html>').encode('utf-8')
    def _commit_chapter(self,chapter,token,now):
        title,pages,files,planhash=self._prepare(chapter)
        rendered=self._render(title,pages)
        dialogue=canonical([p['dialogue'] for p in pages])
        manifest={'chapter':chapter,'plan':planhash,'html':sha(rendered),'assets':sorted(files),'dialogue':sha(dialogue)}
        receipt=sha(canonical(manifest))
        # Stage complete output in unique sibling directory; transaction prevents a stale lease from publishing.
        base=self.root/'chapters';base.mkdir(exist_ok=True);stage=Path(tempfile.mkdtemp(prefix='.stage-',dir=base));final=base/f'{chapter:04}'
        try:
            atomic(stage/'index.html',rendered)
            for name,data in files.items():atomic(stage/'media'/name,data)
            atomic(stage/'receipt.json',canonical({**manifest,'digest':receipt}))
            atomic(stage/'dialogue.json',dialogue)
            self.db.execute('BEGIN IMMEDIATE')
            try:
                row=self.db.execute("SELECT token,expires FROM chapters WHERE id=? AND state='working'",(chapter,)).fetchone()
                publish_time=time.time() if now is None else now
                if not row or row['token']!=token or row['expires']<=publish_time:raise ValueError('Lease lost before publish')
                if self.meta('paused')=='1':raise DeliberatePause('Project paused before publish')
                if final.exists():
                    old=json.loads((final/'receipt.json').read_text(encoding='utf-8'))
                    if old.get('digest')!=receipt:raise ValueError('Existing chapter has conflicting receipt; inspect manually')
                    # Verify all output bytes, rather than trust a receipt alone.
                    self._verify_chapter(final,receipt)
                else:os.replace(stage,final)
                if not self.complete(chapter,token,publish_time,receipt):raise ValueError('Completion lease lost')
                self.db.execute('COMMIT')
            except BaseException:self.db.execute('ROLLBACK');raise
        finally:
            if stage.exists():shutil.rmtree(stage)
    def _verify_chapter(self,path,receipt):
        path=Path(path)
        if path.is_symlink() or not re.fullmatch(r'\d{4}',path.name):raise ValueError('Unexpected chapter directory')
        chapter=int(path.name)
        if (path/'receipt.json').is_symlink():raise ValueError('Unexpected symlink')
        m=json.loads((path/'receipt.json').read_text(encoding='utf-8'))
        if set(m)!={'chapter','plan','html','assets','dialogue','digest'} or m['chapter']!=chapter or not isinstance(m['assets'],list):raise ValueError('Invalid receipt schema')
        expected={k:m[k] for k in ('chapter','plan','html','assets','dialogue')}
        if sha(canonical(expected))!=receipt or m['digest']!=receipt:raise ValueError('Recomputed chapter receipt does not match trusted checkpoint')
        planrow=self.db.execute('SELECT approved_digest FROM chapters WHERE id=?',(chapter,)).fetchone()
        if not planrow or m['plan']!=planrow[0]:raise ValueError('Receipt plan does not match approved checkpoint')
        assets=m['assets']
        if assets!=sorted(set(assets)) or any(not isinstance(a,str) or not re.fullmatch(r'[0-9a-f]{64}\.(?:png|jpg|jpeg|webp|svg)',a) for a in assets):raise ValueError('Unsafe manifest asset names')
        allow={'index.html','dialogue.json','receipt.json',*('media/'+a for a in assets)}
        actual=set()
        for f in path.rglob('*'):
            if f.is_symlink():raise ValueError('Unexpected symlink in chapter output')
            if f.is_dir():
                if f.relative_to(path).as_posix()!='media':raise ValueError('Unexpected directory in chapter output')
            elif f.is_file():actual.add(f.relative_to(path).as_posix())
            else:raise ValueError('Unexpected file type')
        if actual!=allow:raise ValueError('Unreceipted or missing chapter files')
        if sha_file(path/'index.html')!=m['html'] or sha_file(path/'dialogue.json')!=m['dialogue']:raise ValueError('Chapter HTML/dialogue integrity failed')
        for a in assets:
            if sha_file(path/'media'/a)!=a.split('.')[0]:raise ValueError('Chapter asset integrity failed')
        return sorted(allow)
    def export_ready(self):
        total=self.db.execute('SELECT count(*) FROM chapters').fetchone()[0]
        for first in range(1,total+1,BATCH):
            end=min(first+BATCH-1,total)
            rows=list(self.db.execute('SELECT id,state,receipt FROM chapters WHERE id BETWEEN ? AND ? ORDER BY id',(first,end)))
            if len(rows)!=end-first+1 or any(r['state']!='done' for r in rows):break
            dest=self.root/'exports'/f'chapters_{first:04}-{end:04}.zip';dest.parent.mkdir(exist_ok=True)
            old=self.db.execute('SELECT digest FROM volumes WHERE first_id=?',(first,)).fetchone()
            if old and dest.exists():
                stat=dest.stat();stamp=(stat.st_size,stat.st_mtime_ns,old['digest'])
                if self._verified_volumes.get(first)==stamp:continue
                if sha_file(dest)==old['digest']:
                    self._verified_volumes[first]=stamp;continue
            fd,temp=tempfile.mkstemp(prefix='.zip-',dir=dest.parent);os.close(fd)
            try:
                with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
                    for r in rows:
                        chapter=self.root/'chapters'/f'{r["id"]:04}';allowed=self._verify_chapter(chapter,r['receipt'])
                        for rel in allowed:
                            p=chapter/rel
                            name=p.relative_to(self.root/'chapters').as_posix();zi=zipfile.ZipInfo(name,date_time=(2020,1,1,0,0,0));zi.compress_type=zipfile.ZIP_DEFLATED;z.writestr(zi,p.read_bytes())
                    menu='<html><meta charset="utf-8"><h1>Volume '+str(first)+'–'+str(end)+'</h1>'+''.join(f'<p><a href="{r["id"]:04}/index.html">Chapter {r["id"]}</a></p>' for r in rows)+'</html>'
                    zi=zipfile.ZipInfo('volume.html',date_time=(2020,1,1,0,0,0));zi.compress_type=zipfile.ZIP_DEFLATED;z.writestr(zi,menu)
                with zipfile.ZipFile(temp) as z:
                    if z.testzip():raise ValueError('Archive checksum failure')
                digest=sha_file(temp)
                os.replace(temp,dest);self.db.execute('INSERT OR REPLACE INTO volumes VALUES(?,?,?)',(first,end,digest))
            finally:
                if os.path.exists(temp):os.unlink(temp)
    def run_once(self,now=None,min_disk_gb=2,chapter=None):
        actual=time.time() if now is None else now
        if self.meta('paused')=='1':return 'paused'
        if shutil.disk_usage(self.root).free<min_disk_gb*1024**3:return 'low-disk'
        self.export_ready()
        lease=self.claim(actual,chapter=chapter)
        if not lease:
            states=self.status()['counts'];return 'blocked' if states.get('blocked') else 'busy' if states.get('working') else 'idle'
        chapter,token=lease
        try:self._commit_chapter(chapter,token,now)
        except DeliberatePause:
            self.release(chapter,token);return 'paused'
        except (ValueError,OSError,KeyError,TypeError,json.JSONDecodeError) as e:
            self._block(chapter,token,e);return 'blocked'
        self.export_ready();return 'done'

def make_svg(kind):
    if kind=='background':return b'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="900" viewBox="0 0 720 900"><rect width="720" height="900" fill="#152d55"/><circle cx="575" cy="130" r="75" fill="#fdeaa4"/><path d="M0 600 Q180 350 360 600 T720 600V900H0Z" fill="#405879"/><path d="M0 760Q200 680 390 760T720 760V900H0Z" fill="#197267"/></svg>'
    # Authored original vector character; fixed geometry across demo pages, distinct reference views.
    face={'front':'<circle cx="338" cy="367" r="7"/><circle cx="382" cy="367" r="7"/>','side':'<circle cx="378" cy="367" r="7"/><path d="M400 373l12 12-11 5" fill="#a75e47"/>','back':''}[kind]
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="900" viewBox="0 0 720 900"><g transform="translate(0 40)"><path d="M300 420Q260 530 270 680h180q10-150-30-260" fill="#f5b34b"/><path d="M290 680v110h45l25-90 25 90h45V680" fill="#3b4777"/><circle cx="360" cy="360" r="61" fill="#ecb48d"/><path d="M298 355q-8-83 62-82 65 0 65 85l-23-33q-40 24-100 20z" fill="#272b36"/>{face}</g></svg>'
    return svg.encode()

def demo(s,n):
    if not 1<=n<=MAX_CHAPTERS:raise ValueError('Demo chapter count out of range')
    if s.meta('source_digest') and s.meta('demo')!='1':raise ValueError('Choose a new empty project for demo')
    s.setmeta('demo','1');s.import_story('\n'.join(f'# Chapter {i}\nMira studies the moonlit garden, finding a small glowing seed. Chapter {i}.' for i in range(1,n+1)))
    def ref(name,kind,version='v1',**extra):
        data=make_svg(kind);path='assets/'+name+'.svg';atomic(s.root/path,data);return {'file':path,'sha256':sha(data),'version':version,**extra}
    front=ref('mira-front','front');side=ref('mira-side','side');back=ref('mira-back','back');bg=ref('moon-garden','background')
    registry={'characters':{'mira':{'name':'Mira','version':'v1','front':front,'side':side,'back':back,'identity':{'hair':'black short hair','body':'fixed silhouette','proportions':'original geometric vector'}}},'assets':{'garden':{**bg,'type':'scenery'},'mira-panel':{**front,'type':'character_render','character_id':'mira','character_version':'v1','clothing_version':'coat-v1','accessory_version':'none-v1','lighting_version':'moon-v1'}}}
    atomic(s.root/'assets'/'registry.json',canonical(registry))
    for r in s.db.execute('SELECT id,title,body FROM chapters'):
        plan={'chapter':r['id'],'approved':True,'registry_sha256':sha(canonical(registry)),'story_sha256':sha(canonical([r['title'],r['body']])),'pages':[{'continuity':{'timeline':f'moon-garden-{r["id"]}','clothing':'coat-v1','accessories':'none-v1','scenery':'garden-v1','lighting':'moon-v1'},'layers':[{'asset_id':'garden','version':'v1','motion':'drift','alt':'Moonlit garden'},{'asset_id':'mira-panel','version':'v1','character_id':'mira','character_version':'v1','motion':'breathe','alt':'Mira, original demonstration character'}],'dialogue':[{'speaker':'mira','text':f'The little seed is glowing! (Chapter {r["id"]})'},{'speaker':'narrator','text':'A breeze passes through the silver garden.'}]}]}
        atomic(s.root/'plans'/f'{r["id"]:04}.json',canonical(plan));s.db.execute('UPDATE chapters SET approved_digest=? WHERE id=?',(sha(canonical(plan)),r['id']))

def memory_available_gb():
    if os.name=='nt':
        try:
            import ctypes
            class Memory(ctypes.Structure):_fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),('total',ctypes.c_ulonglong),('avail',ctypes.c_ulonglong),('totalpage',ctypes.c_ulonglong),('availpage',ctypes.c_ulonglong),('totalvirtual',ctypes.c_ulonglong),('availvirtual',ctypes.c_ulonglong),('extended',ctypes.c_ulonglong)]
            m=Memory();m.length=ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):return m.avail/1024**3
        except Exception:return None
    else:
        try:
            m=re.search(r'MemAvailable:\s+(\d+)',Path('/proc/meminfo').read_text());return int(m.group(1))/1024**2 if m else None
        except OSError:return None

def ac_connected():
    if os.name!='nt':return None
    try:
        import ctypes
        class Power(ctypes.Structure):_fields_=[('ac',ctypes.c_ubyte),('battery_flag',ctypes.c_ubyte),('battery_percent',ctypes.c_ubyte),('system',ctypes.c_ubyte),('life',ctypes.c_ulong),('full_life',ctypes.c_ulong)]
        p=Power()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)):return {0:False,1:True}.get(p.ac)
    except Exception:return None

def utf8_console():
    """Windows pipes default to a legacy code page that cannot carry Hindi names or paths."""
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8')

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True)
    sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('import');q.add_argument('story')
    q=sub.add_parser('demo');q.add_argument('--chapters',type=int,default=10)
    sub.add_parser('status');sub.add_parser('pause');sub.add_parser('resume')
    q=sub.add_parser('unblock');q.add_argument('chapter',type=int)
    q=sub.add_parser('template-plan');q.add_argument('chapter',type=int)
    q=sub.add_parser('approve-plan');q.add_argument('chapter',type=int);q.add_argument('--reviewed',action='store_true')
    q=sub.add_parser('suggest-plan');q.add_argument('chapter',type=int);q.add_argument('--worker-url',required=True);q.add_argument('--approve-local-worker',action='store_true')
    q=sub.add_parser('run');q.add_argument('--once',action='store_true');q.add_argument('--min-disk-gb',type=float,default=2);q.add_argument('--min-ram-gb',type=float,default=3);q.add_argument('--allow-battery',action='store_true');q.add_argument('--poll-seconds',type=float,default=5);q.add_argument('--wait-resources',action='store_true',help='Stay alive and retry low resource guards; stop on deliberate pause')
    a=p.parse_args(argv);s=Studio(a.project)
    try:
        if a.cmd=='import':
            path=Path(a.story)
            if path.suffix.lower() not in ('.txt','.md'):raise ValueError('Use UTF-8 .txt or .md; EPUB not supported in v0')
            if path.stat().st_size>MAX_STORY:raise ValueError('Story exceeds 32 MiB')
            print('Imported chapters:',s.import_story(path.read_text(encoding='utf-8')))
        elif a.cmd=='demo':demo(s,a.chapters);print('Original demonstration assets and approved demo plans prepared:',a.chapters)
        elif a.cmd=='status':print(json.dumps(s.status(),indent=2,ensure_ascii=False))
        elif a.cmd=='pause':s.set_paused(True);print('Paused')
        elif a.cmd=='resume':s.set_paused(False);print('Resumed; run worker or enable scheduled task')
        elif a.cmd=='unblock':s.unblock(a.chapter);print('Chapter requeued if it was blocked')
        elif a.cmd=='template-plan':print('UNAPPROVED template:',s.template_plan(a.chapter))
        elif a.cmd=='approve-plan':
            if not a.reviewed:raise ValueError('Review source, QA rubric and actual images before using --reviewed')
            s.approve_plan(a.chapter);print('Approved and validated chapter',a.chapter)
        elif a.cmd=='suggest-plan':
            if not a.approve_local_worker:raise ValueError('Explicit --approve-local-worker required; no automatic model invocation')
            row=s.db.execute('SELECT title,body FROM chapters WHERE id=?',(a.chapter,)).fetchone()
            if not row:raise ValueError('Unknown chapter')
            registry=json.loads((s.root/'assets'/'registry.json').read_text(encoding='utf-8'))
            candidate=request_local_json(a.worker_url,{'schema':'motion-webtoon-plan-v0','chapter':a.chapter,'title':row['title'],'story':row['body'],'character_bible':registry})
            candidate.update({'chapter':a.chapter,'approved':False,'registry_sha256':sha(canonical(registry)),'story_sha256':sha(canonical([row['title'],row['body']]))})
            path=s.root/'candidates'/f'{a.chapter:04}.json'
            if path.exists():raise ValueError('Candidate exists; move it aside explicitly before requesting a new one')
            atomic(path,canonical(candidate));print('UNAPPROVED candidate: '+str(path))
        elif a.cmd=='run':
            if min(a.min_disk_gb,a.min_ram_gb)<0 or a.poll_seconds<1:raise ValueError('Invalid guard settings')
            with s.exclusive_worker():run_worker(s,a)
    except (OSError,ValueError,sqlite3.Error) as e:print('Error:',e,file=sys.stderr);return 2
    except KeyboardInterrupt:print('Interrupted; checkpoint preserved');return 130
    finally:s.close()
    return 0

def run_worker(s,a):
    while True:
        ram=memory_available_gb();ac=ac_connected()
        if s.meta('paused')=='1':print('paused',flush=True);break
        guard='low-ram' if ram is None and os.name=='nt' or ram is not None and ram<a.min_ram_gb else 'battery' if os.name=='nt' and not a.allow_battery and ac is not True else None
        state=guard or s.run_once(min_disk_gb=a.min_disk_gb);print(state,flush=True)
        if state in ('low-ram','low-disk','battery') and a.wait_resources and not a.once:time.sleep(max(15,min(120,a.poll_seconds*6)));continue
        if a.once or state not in ('done','busy'):break
        if state=='busy':time.sleep(a.poll_seconds)

if __name__=='__main__':utf8_console();raise SystemExit(main())
