"""Optional offline OpenVINO GenAI background worker with approved transparent sprites.
Actual OpenVINO inference requires locally installed runtime and authorized local model directory.
Does not generate new poses/faces; independent character plates remain fixed. Never downloads weights.
"""
from __future__ import annotations
import argparse, base64, hashlib, json, os
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from PIL import Image
from local_engine import W,H,SCENES,CAMERAS,png_bytes
from studio import canonical,sha,sha_file

def make_response(req,project,background_generator):
    if req.get('schema')!='motion-webtoon-image-v1' or req.get('width')!=W or req.get('height')!=H or req.get('scene') not in SCENES or req.get('camera') not in CAMERAS:raise ValueError('Invalid image request')
    if not isinstance(req.get('beat'),str) or len(req['beat'])>500:raise ValueError('Invalid visual context')
    root=Path(project).resolve();assets=root/'assets';locked=json.loads((assets/'identity.json').read_text(encoding='utf-8'));identity_digest=sha(canonical(locked))
    if req.get('identity_digest')!=identity_digest:raise ValueError('Identity lock mismatch')
    subjects=req.get('subjects');characters=locked['characters']
    if not isinstance(subjects,dict) or len(subjects)>2 or any(cid not in characters or subjects[cid]!=characters[cid] for cid in subjects):raise ValueError('Unknown or altered reference identity')
    # Never interpret source text as executable; the inference prompt asks only for an empty scene plate.
    prompt=f'Original full-color cel-shaded illustrated comic background, {req["scene"]}, {req["camera"]} shot, detailed cinematic lighting, depth, coherent perspective, atmospheric composition, no people, no characters, no text, no logo.'
    seed=int(hashlib.sha256(canonical([req['scene'],req['camera'],req['beat']])).hexdigest()[:8],16)
    bg=background_generator(prompt,seed).convert('RGB').resize((W,H),Image.Resampling.LANCZOS)
    def layer(im,kind,**extras):
        b=png_bytes(im);return {'kind':kind,'png_base64':base64.b64encode(b).decode(),'sha256':sha(b),**extras}
    layers=[layer(bg,'background')]
    for i,(cid,c) in enumerate(subjects.items()):
        ref=c['front'];p=(root/ref['file']).resolve()
        if not p.is_relative_to(assets) or not p.is_file() or sha_file(p)!=ref['sha256']:raise ValueError('Reference outside approved project assets or changed')
        with Image.open(p) as src:sprite=src.convert('RGBA')
        if sprite.getchannel('A').getextrema()[0]!=0:raise ValueError('Use an approved transparent character sprite rather than opaque sheet')
        height={'wide':450,'medium':600,'close':770}[req['camera']];height=min(height,570) if len(subjects)>1 else height
        sprite=sprite.resize((round(sprite.width*height/sprite.height),height),Image.Resampling.LANCZOS)
        canvas=Image.new('RGBA',(W,H));x=(W-sprite.width)//2 if len(subjects)==1 else 40 if i==0 else W-sprite.width-40;canvas.alpha_composite(sprite,(x,H-height-25))
        layers.append(layer(canvas,'character',character_id=cid,character_version=c['version']))
    return {'schema':'motion-webtoon-image-v1','identity_digest':identity_digest,'layers':layers,'provenance':'OpenVINO-generated environment plus exact approved sprites'}

def serve(model_dir,project,port,device,steps):
    # Offline package flags set before import. Only local model path accepted.
    model_dir=Path(model_dir).resolve()
    if not model_dir.is_dir() or not any(model_dir.rglob('*.xml')):raise ValueError('Provide already exported, licensed local OpenVINO model files')
    if device not in ('CPU','GPU') or not 1<=steps<=30:raise ValueError('Use CPU or installed Intel GPU and 1–30 steps')
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
    try:import openvino_genai as ov
    except ImportError:raise ValueError('OpenVINO GenAI not installed; no model/package download attempted')
    pipe=ov.Text2ImagePipeline(str(model_dir),device)
    def generator(prompt,seed):
        actual=pipe.generate(prompt,width=512,height=640,num_images_per_prompt=1,num_inference_steps=steps,rng_seed=seed)
        return Image.fromarray(actual.data[0])
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            try:
                if self.path!='/render':raise ValueError('Invalid endpoint')
                n=int(self.headers.get('Content-Length','0'))
                if not 1<=n<=512*1024:raise ValueError('Request size exceeds cap')
                self.connection.settimeout(30);req=json.loads(self.rfile.read(n));body=canonical(make_response(req,project,generator));code=200
                if len(body)>12*1024*1024:raise ValueError('Rendered data exceeds bounded response')
            except (ValueError,OSError,TypeError,KeyError,RuntimeError):body=canonical({'error':'Image generation held; no fallback or fake completion.'});code=422
            self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    h=HTTPServer(('127.0.0.1',port),Handler);print(f'Local image background worker running on 127.0.0.1:{port}/render',flush=True)
    try:h.serve_forever()
    except KeyboardInterrupt:pass
    finally:h.server_close()

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--model-dir',required=True);p.add_argument('--project',required=True);p.add_argument('--port',type=int,default=8766);p.add_argument('--device',choices=['CPU','GPU'],default='CPU');p.add_argument('--steps',type=int,default=12);p.add_argument('--enable-local-worker',action='store_true');a=p.parse_args()
 if not a.enable_local_worker or not 1024<=a.port<=65535:raise SystemExit('Explicit --enable-local-worker and valid port required')
 try:serve(a.model_dir,a.project,a.port,a.device,a.steps)
 except ValueError as e:raise SystemExit(str(e))
if __name__=='__main__':main()
