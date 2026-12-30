"""Opt-in local FLUX.2 Klein reference-conditioned composite provider.
API contract implemented; actual OpenVINO runtime/weights/inference not verified.
No network downloads or fallback text-only paths. Independent visual QA required.
"""
from __future__ import annotations
import argparse,base64,hashlib,json,os,re,random,shutil
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from PIL import Image,ImageDraw,ImageFilter,ImageStat
from studio import canonical,sha,sha_file,memory_available_gb
from local_engine import W,H,CAMERAS,png_bytes
from mood import style_for
from flux_upstream import MODEL_ID,REVISION,EXPECTED
HEX=re.compile(r'^[0-9a-f]{64}$')

def checked_image(root,ref):
    if not isinstance(ref,dict) or not isinstance(ref.get('file'),str) or not HEX.fullmatch(ref.get('sha256','')):raise ValueError('Invalid reviewed reference')
    assets=root/'assets';raw=root/ref['file'];path=raw.resolve()
    if raw.is_symlink() or not path.is_relative_to(assets) or not path.is_file() or path.stat().st_size>16*1024*1024 or sha_file(path)!=ref['sha256']:raise ValueError('Reference outside approved assets, oversized, or altered')
    with Image.open(path) as im:
        if im.width>4096 or im.height>4096 or im.width*im.height>16_000_000:raise ValueError('Reference dimensions exceed safe cap')
        im.load();return im.convert('RGB')

SHEET=768
def reference_sheet(images):
    """One picture holding every reference side by side: this model accepts a single conditioning image."""
    out=Image.new('RGB',(SHEET,SHEET),'#d0cfce');w=SHEET//len(images)
    for i,im in enumerate(images):
        k=min((w-12)/im.width,(SHEET-20)/im.height);im=im.resize((max(1,round(im.width*k)),max(1,round(im.height*k))),Image.Resampling.LANCZOS)
        out.paste(im,(i*w+(w-im.width)//2,(SHEET-im.height)//2))
    return out

def face_crop(front):
    """Head and shoulders of a full-body front view; keeps skin tone and features stable in close shots."""
    side=round(front.height*.3);x=max(0,(front.width-side)//2);return front.crop((x,0,min(front.width,x+side),side))

MAX_LIGHT_SHIFT=40 # measured: good panels stay within 19 of their location, washed-out ones miss by 51-59
def brightness(im):return ImageStat.Stat(im.convert('L')).mean[0]

def undrawn(text):
    """Drop quoted words: the model draws any speech it is shown as garbled lettering."""
    return re.sub(r'\s+',' ',re.sub(r'"[^"]*"|“[^”]*”','',text)).strip()

TRAVEL=re.compile(r'\b(?:walk|ran|run|running|stride|strode|march|rush|hurr(?:y|ied)|sprint|dash|flee|fled|climb|wander|cross)(?:ed|s|es|ing)?\b',re.I)
AWAY=re.compile(r'\b(?:toward|towards|away|across|into|through|along|cross(?:ed|es|ing)?)\b',re.I)
NOT_TRAVEL=re.compile(r'\bcross(?:ed|es|ing)? (?:his|her|their|my|your) (?:mind|arms|legs|face)|\b(?:river|road|path|street|stream|wall|blood|water)s? runs?\b',re.I)
def reference_view(req):
    """Standing front views make the model pose people; travel needs a side or back view."""
    if req['camera']=='close' or req.get('speaker','narrator')!='narrator':return 'front'
    text=undrawn(req['beat'])
    if not TRAVEL.search(text) or NOT_TRAVEL.search(text):return 'front'
    return 'back' if AWAY.search(text) else 'side'

def moment(req,characters):
    context=undrawn(req.get('context',''));speaker=req.get('speaker','narrator')
    if speaker not in characters:return f'Show this moment: {undrawn(req["beat"]) or context}'
    text=req['beat'];mood='urgently, with an intense expression' if '!' in text else 'with a questioning expression' if '?' in text else 'calmly'
    return f'{characters[speaker]["name"]} is speaking {mood}, mouth slightly open.'+(f' This happens just after: {context}' if context else '')

def motion_overlay(region,seed):
    if not isinstance(region,dict) or set(region)!={'x','y','width','height','kind'} or any(type(region[k])!=int for k in ('x','y','width','height')):raise ValueError('Reviewed scene motion region required')
    x,y,w,h=(region[k] for k in ('x','y','width','height'))
    if region['kind'] not in ('motes','mist') or x<5 or y<5 or w<10 or h<5 or x+w>95 or y+h>95 or w*h>3000:raise ValueError('Motion region unsafe or too broad')
    x,y,w,h=round(W*x/100),round(H*y/100),round(W*w/100),round(H*h/100)
    rng=random.Random(seed);im=Image.new('RGBA',(w,h));draw=ImageDraw.Draw(im)
    if region['kind']=='mist':
        for _ in range(4):
            dy=rng.randrange(max(1,h//4),max(2,h*3//4));draw.ellipse((w//8,dy,w*7//8,min(h,dy+max(1,h//12))),fill=(205,230,243,20))
    else:
        for _ in range(9):
            xx=rng.randint(4,w-5);yy=rng.randint(4,h-5);draw.ellipse((xx-2,yy-2,xx+2,yy+2),fill=(255,217,150,105))
    im=im.filter(ImageFilter.GaussianBlur(1.4));canvas=Image.new('RGBA',(W,H));canvas.alpha_composite(im,(x,y))
    return png_bytes(canvas)

DARKEST=45 # a lit figure standing in a black void measures 66-77; the bare void only 8-10
def closest_light(im,light,limit):
    """For a picture that missed its light on every try: lift the nearest one only gently, so it stays natural."""
    try:return relight(im,light,limit)
    except ValueError:return im if brightness(im)>light else im.convert('RGB').point([round(255*(v/255)**.7) for v in range(256)]*3)

def relight(im,light,limit):
    """Lift a picture that is somewhat too dark for its location. Too bright means day replaced night, which
    darkening would only disguise, so that and anything far off is held."""
    now=brightness(im)
    if abs(now-light)<=limit:return im
    if now>light or light-now>limit*2:raise ValueError(f'Panel light does not match its location after a redraw ({now:.0f} against {light:.0f}); held for review')
    low,high=.2,5.0;goal=light-limit*.6
    for _ in range(24):
        gamma=(low+high)/2;out=im.convert('RGB').point([round(255*(v/255)**gamma) for v in range(256)]*3)
        if brightness(out)>goal:low=gamma
        else:high=gamma
    if abs(brightness(out)-light)>limit:raise ValueError('Panel light could not be matched to its location; held for review')
    return out

def render_request(req,project,scene_manifest,scene_digest,generator):
    root=Path(project).resolve();identity=json.loads((root/'assets'/'identity.json').read_text(encoding='utf-8'));identity_sha=sha(canonical(identity))
    if req.get('schema')!='motion-webtoon-image-v1' or req.get('width')!=W or req.get('height')!=H or not isinstance(req.get('scene'),str) or req.get('camera') not in CAMERAS or req.get('identity_digest')!=identity_sha:raise ValueError('Invalid request or changed identity')
    if not isinstance(req.get('beat'),str) or not 1<=len(req['beat'])<=500 or not isinstance(req.get('context',''),str) or len(req.get('context',''))>500 or not isinstance(req.get('speaker','narrator'),str):raise ValueError('Bounded source beat required')
    characters=identity['characters'];subjects=req.get('subjects')
    if not isinstance(subjects,dict) or len(subjects)>2 or any(k not in characters or v!=characters[k] for k,v in subjects.items()):raise ValueError('Unapproved reference subject')
    if sha(canonical(scene_manifest))!=scene_digest:raise ValueError('Scene manifest changed')
    scene=scene_manifest.get('scenes',{}).get(req['scene'])
    if not isinstance(scene,dict) or not isinstance(scene.get('version'),str) or not scene['version']:raise ValueError('Missing reviewed scene reference')
    look=style_for(req.get('mood','calm'));cells=[];receipt=[];people=[];view=reference_view(req)
    for cid,character in subjects.items():
        images=[checked_image(root,character[v]) for v in ('front','side','back')]
        cells.append(images[('front','side','back').index(view)])
        if req['camera']=='close':cells.append(face_crop(images[0]))
        receipt.append({'character_id':cid,'version':character['version'],'views':[character[v]['sha256'] for v in ('front','side','back')]})
        people.append(character['name']+(f' ({character["appearance"]})' if character.get('appearance') else ''))
    plate=checked_image(root,scene);light=brightness(plate);cells.append(plate);refs=[reference_sheet(cells)]
    tone='Soft dim evening light as in the reference; faces, clothes and background stay clearly visible. ' if light<95 else 'The scene is brightly lit. ' if light>150 else ''
    receipt.append({'scene':req['scene'],'version':scene['version'],'sha256':scene['sha256']})
    shot={'wide':'Wide shot, full bodies in the environment','medium':'Medium shot from the waist up','close':'Close-up portrait of the face'}[req['camera']]
    cast=f'Exactly {len(people)} {"person" if len(people)==1 else "people"}: '+' and '.join(people)+'. Copy each face, skin tone, hairstyle, outfit and accessories exactly from the reference.' if people else 'Nobody is present.'
    travel={'front':'','side':undrawn(req['beat'])+' They are mid-stride, seen from the side, legs apart in motion. ','back':undrawn(req['beat'])+' They are mid-stride, seen from behind, moving away into the scene. '}[view]
    if len(people)==1:travel=travel.replace('They are','The person is')
    prompt=travel+f'One single full-color illustration filling the whole frame, painted cel shading, rich cinematic lighting. {look} {shot}. {cast} The place is the location shown at the right of the reference, same architecture, time of day and light, clearly recognizable around the figures. {tone}{"" if travel else moment(req,characters)} Natural dynamic poses and fitting expressions. No writing anywhere, no borders, no extra people.'
    take=req.get('take',0)
    if type(take)!=int or not 0<=take<=99:raise ValueError('Take must be 0-99')
    seed=int(sha(canonical([req['beat'],req['scene'],req['camera'],receipt]+([take] if take else [])))[:8],16)
    overlay=motion_overlay(scene.get('motion_region'),seed)
    lit=max(light,DARKEST) if people else light;goal=lambda im:min(max(brightness(im),light),lit) # anywhere from the bare dark place up to a lit figure in it
    limit=MAX_LIGHT_SHIFT+(5 if req.get('mood')=='tense' else 0);tries=[] # tense art is meant to run darker
    for attempt in range(2):
        actual=generator(prompt,refs,(seed+attempt*1000003)%2**32)
        if not isinstance(actual,Image.Image) or actual.width<256 or actual.height<256 or actual.width>2048 or actual.height>2048:raise ValueError('Actual generated image missing or invalid')
        if req['camera']=='close' or abs(brightness(actual)-goal(actual))<=limit:break
        tries.append(actual)
    else:
        best=min(tries,key=lambda im:abs(brightness(im)-goal(im)))
        actual=closest_light(best,goal(best),limit) if req.get('any_light') is True else relight(best,goal(best),limit)
    # Preserve original generated aspect rather than stretching faces. Model is asked to render 512x640.
    if abs(actual.width/actual.height-W/H)>.03:raise ValueError('Generated aspect mismatch; hold, no distortive resize')
    actual=actual.convert('RGB').resize((W,H),Image.Resampling.LANCZOS);data=png_bytes(actual)
    ref_digest=sha(canonical({'model':MODEL_ID,'revision':REVISION,'references':receipt,'scene_manifest':scene_digest,'identity_digest':identity_sha}))
    return {'schema':'motion-webtoon-image-v1','identity_digest':identity_sha,'layers':[{'kind':'composite','character_refs':{cid:c['version'] for cid,c in subjects.items()},'reference_receipt':ref_digest,'sha256':sha(data),'png_base64':base64.b64encode(data).decode()},{'kind':'ambient','sha256':sha(overlay),'png_base64':base64.b64encode(overlay).decode()}],'provenance':{'model':MODEL_ID,'revision':REVISION,'references':receipt,'reference_receipt':ref_digest,'scene_manifest':scene_digest,'identity_digest':identity_sha,'visual_qa_required':True}}

def upstream_digest(path,size,scheme):
    h=hashlib.sha1() if scheme=='git' else hashlib.sha256()
    if scheme=='git':h.update(b'blob '+str(size).encode()+b'\0')
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def check_model(path,manifest):
    path=Path(path).resolve();manifest=json.loads(Path(manifest).read_text(encoding='utf-8'))
    if manifest!={'model':MODEL_ID,'revision':REVISION,'files':EXPECTED}:raise ValueError('Inventory must exactly match authoritative pinned upstream metadata')
    if not path.is_dir():raise ValueError('Model directory missing')
    actual=set()
    for p in path.rglob('*'):
        if p.is_symlink():raise ValueError('Unexpected symbolic link in model directory')
        if p.is_file():actual.add(p.relative_to(path).as_posix())
    if actual!=set(EXPECTED):raise ValueError('Local model files differ from official pinned upstream inventory')
    for name,ref in EXPECTED.items():
        p=path/name
        if not p.resolve().is_relative_to(path) or p.stat().st_size!=ref['size'] or upstream_digest(p,ref['size'],ref['scheme'])!=ref['digest']:raise ValueError('Local bytes do not match official pinned metadata: '+name)
    return path

def build_generator(model_dir,device):
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
    try:import openvino as ov;import openvino_genai as genai;import numpy as np
    except ImportError as e:raise ValueError('Missing pre-installed OpenVINO GenAI 2026.5+ runtime; no install/download attempted') from e
    if not hasattr(genai,'Image2ImagePipeline') or not hasattr(ov,'Tensor'):raise ValueError('Reference-conditioned API unavailable')
    if device not in ov.Core().available_devices:raise ValueError('Requested device is not enumerated by local OpenVINO runtime; no implicit fallback')
    pipe=genai.Image2ImagePipeline(str(model_dir),device,CACHE_DIR=str(Path(model_dir).parent/'openvino-cache'))
    def run(prompt,images,seed):
        # The runtime accepts exactly one conditioning image for this model (measured on 2026.5.1).
        if len(images)!=1:raise ValueError('FLUX.2 klein needs one combined reference sheet')
        result=pipe.generate(prompt,ov.Tensor(np.array(images[0].convert('RGB'),dtype=np.uint8)[None,...]),num_inference_steps=4,width=512,height=640,rng_seed=seed)
        return Image.fromarray(result.data[0])
    return run

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True);p.add_argument('--model-dir',required=True);p.add_argument('--model-manifest',required=True);p.add_argument('--scene-manifest',required=True);p.add_argument('--scene-sha256',required=True);p.add_argument('--device',choices=['CPU','GPU'],default='GPU');p.add_argument('--port',type=int,default=8766);p.add_argument('--enable-local-worker',action='store_true');args=p.parse_args()
    if not args.enable_local_worker or not 1024<=args.port<=65535:raise SystemExit('Explicit enable and valid numeric loopback port required')
    scene=json.loads(Path(args.scene_manifest).read_text(encoding='utf-8'))
    if sha(canonical(scene))!=args.scene_sha256:raise SystemExit('Reviewed scene manifest digest mismatch')
    ram=memory_available_gb()
    if ram is None or ram<8:raise SystemExit('Reference model startup requires at least 8 GiB available RAM (conservative guard; not a memory guarantee)')
    if shutil.disk_usage(Path(args.project).resolve()).free<2*1024**3:raise SystemExit('Need at least 2 GiB free project disk')
    model=check_model(args.model_dir,args.model_manifest);generator=build_generator(model,args.device)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            try:
                if self.path!='/render':raise ValueError('Unsupported endpoint')
                n=int(self.headers.get('Content-Length','0'))
                if not 1<=n<=512*1024:raise ValueError('Request exceeds cap')
                self.connection.settimeout(30);req=json.loads(self.rfile.read(n));body=canonical(render_request(req,args.project,scene,args.scene_sha256,generator));code=200
                if len(body)>12*1024*1024:raise ValueError('Response exceeds cap')
            except (OSError,ValueError,TypeError,RuntimeError,KeyError,AttributeError) as e:body=canonical({'error':f'Image held; no fallback. {type(e).__name__}: {str(e)[:200]}'});code=422
            self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=HTTPServer(('127.0.0.1',args.port),Handler)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
