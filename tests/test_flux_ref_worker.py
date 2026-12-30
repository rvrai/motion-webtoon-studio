import tempfile,unittest,json,base64,hashlib
from pathlib import Path
from PIL import Image
from studio import Studio,canonical,sha,atomic
from local_engine import create_identity,lock_identity,png_bytes,provider_panel,W,H
from flux_ref_worker import render_request,check_model,MODEL_ID,REVISION

class FluxReferenceContract(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.s=Studio(self.root)
  self.s.import_story('# Chapter 1\nMira: Hello!')
  self.chars=create_identity(self.s,{'characters':{'mira':{'name':'Mira','hair':'#222222','skin':'#AA8877','clothing':'#BBBBBB','accessory':'#999999'}}})['characters'];self.identity=lock_identity(self.s)
  scene=png_bytes(Image.new('RGB',(256,320),'#224466'));atomic(self.root/'assets'/'scene.png',scene)
  self.scenes={'scenes':{'garden':{'file':'assets/scene.png','sha256':sha(scene),'version':'v1','motion_region':{'x':60,'y':55,'width':30,'height':20,'kind':'mist'}}}};self.scene_digest=sha(canonical(self.scenes))
  self.request={'schema':'motion-webtoon-image-v1','width':W,'height':H,'scene':'garden','camera':'wide','beat':'Hello!','identity_digest':self.identity,'subjects':self.chars}
 def tearDown(self):self.s.close();self.tmp.cleanup()
 def test_reference_conditioned_stub_receipt_and_no_fallback(self):
  calls=[]
  def fake(prompt,refs,seed):
   calls.append((prompt,refs,seed));return Image.new('RGB',(512,640),'#336688')
  r=render_request(self.request,self.root,self.scenes,self.scene_digest,fake)
  self.assertEqual(len(calls),1);prompt,refs,seed=calls[0]
  # OpenVINO rejects more than one image for FLUX.2 klein, so every reference shares one sheet.
  self.assertEqual(len(refs),1);self.assertEqual(refs[0].size,(768,768));self.assertNotIn('Picture',prompt);self.assertIn('Hello!',prompt)
  colors={c for _,c in refs[0].getcolors(768*768)};self.assertIn((0x22,0x44,0x66),colors,'scene plate missing from sheet');self.assertIn((0xBB,0xBB,0xBB),colors,'character missing from sheet')
  layer=r['layers'][0];self.assertEqual(layer['kind'],'composite');self.assertEqual(layer['character_refs'],{'mira':'v1'})
  self.assertEqual(layer['sha256'],sha(base64.b64decode(layer['png_base64'])));self.assertTrue(r['provenance']['visual_qa_required'])
  def unsupported(*args):raise RuntimeError('reference input unsupported')
  with self.assertRaises(RuntimeError):render_request(self.request,self.root,self.scenes,self.scene_digest,unsupported)
 def prompt_for(self,**extra):
  seen=[]
  def fake(prompt,refs,seed):seen.append(prompt);return Image.new('RGB',(512,640),'#336688')
  render_request({**self.request,**extra},self.root,self.scenes,self.scene_digest,fake);return seen[0]
 def test_spoken_words_never_reach_the_image_model(self):
  prompt=self.prompt_for(beat='Tavi, come look!',speaker='mira',context='Mira lifted the lantern and said, "Quiet now."')
  for words in ('come look','Quiet now'):self.assertNotIn(words,prompt)
  self.assertIn('Mira is speaking',prompt);self.assertIn('Mira lifted the lantern',prompt)
 def test_quoted_words_inside_narration_are_not_drawn(self):
  prompt=self.prompt_for(beat='The sign read “Closed” and Mira left.');self.assertNotIn('Closed',prompt);self.assertIn('Mira left',prompt)
 def test_prompt_asks_for_one_full_color_picture(self):
  prompt=self.prompt_for().casefold()
  for trigger in ('panel','line art','webtoon','comic'):self.assertNotIn(trigger,prompt)
  self.assertIn('full-color',prompt)
 def test_engine_sends_speaker_and_scene_context(self):
  import local_engine
  sent=[];real=local_engine.request_local_json
  def capture(url,req,**k):sent.append(req);raise ValueError('stop')
  local_engine.request_local_json=capture
  try:
   for beat in ({'speaker':'mira','text':'Hello!'},{'speaker':'narrator','text':'Mira ran.'}):
    with self.assertRaises(ValueError):provider_panel(self.s,'http://127.0.0.1:9/x',beat,{'scene':'garden','camera':'wide'},self.chars,None,context='Mira ran.')
  finally:local_engine.request_local_json=real
  self.assertEqual([(r['speaker'],r['context']) for r in sent],[('mira','Mira ran.'),('narrator','Mira ran.')]);self.assertEqual(sent[0]['mood'],'calm')
 def test_travel_uses_the_view_that_matches_the_movement(self):
  from flux_ref_worker import reference_view
  narration=lambda beat,camera='wide':reference_view({'beat':beat,'speaker':'narrator','camera':camera})
  self.assertEqual(narration('Mira and Tavi crossed the old stone bridge.'),'back')
  self.assertEqual(narration('Tavi walked toward the gate.'),'back')
  self.assertEqual(narration('Mira ran.'),'side')
  for still in ('Mira noticed a lantern.','A thought crossed her mind.','The river runs deep.'):self.assertEqual(narration(still),'front',still)
  self.assertEqual(narration('Mira walked away.','close'),'front')
  self.assertEqual(reference_view({'beat':'I walked away!','speaker':'mira','camera':'wide'}),'front')
 def test_travel_prompt_leads_with_the_action(self):
  prompt=self.prompt_for(beat='Mira walked across the bridge.');self.assertTrue(prompt.startswith('Mira walked across the bridge.'),prompt[:80]);self.assertIn('seen from behind',prompt)
 def draw(self,shades,**extra):
  seeds=[]
  def fake(prompt,refs,seed):seeds.append(seed);return Image.new('RGB',(512,640),(shades[len(seeds)-1],)*3)
  return render_request({**self.request,**extra},self.root,self.scenes,self.scene_digest,fake),seeds
 def test_washed_out_night_is_redrawn_with_a_new_seed(self):
  # The scene plate (#224466) has brightness 62; a real failed panel measured 140 against 81.
  r,seeds=self.draw([140,60]);self.assertEqual(len(set(seeds)),2)
  import io
  with Image.open(io.BytesIO(base64.b64decode(r['layers'][0]['png_base64']))) as im:self.assertEqual(im.getpixel((9,9)),(60,60,60))
 def test_light_that_never_matches_is_held(self):
  with self.assertRaisesRegex(ValueError,'light'):self.draw([140,150])
 def test_closest_light_is_used_when_the_request_allows_any(self):
  import io
  r,seeds=self.draw([200,150],any_light=True);self.assertEqual(len(seeds),2)
  with Image.open(io.BytesIO(base64.b64decode(r['layers'][0]['png_base64']))) as im:self.assertEqual(im.getpixel((9,9)),(150,150,150))
 def test_people_lit_in_a_black_place_are_not_refused(self):
  black=png_bytes(Image.new('RGB',(256,320),'#0A0A0A'));atomic(self.root/'assets'/'scene.png',black);self.scenes['scenes']['garden']['sha256']=sha(black);self.scene_digest=sha(canonical(self.scenes))
  self.assertEqual(len(self.draw([77])[1]),1) # measured on a real figure standing in the void
  with self.assertRaisesRegex(ValueError,'light'):self.draw([140,150])
 def test_two_people_are_accepted_in_any_order(self):
  from unittest.mock import patch
  import local_engine
  art={'characters':{'ana':{'name':'Ana','hair':'#222222','skin':'#AA8877','clothing':'#BB0000','accessory':'#999999'}}};folder=self.root/'art'
  for v in ('front','side','back'):atomic(folder/f'ana-{v}.png',png_bytes(Image.new('RGB',(256,320),'#884422')))
  chars=local_engine.extend_identity(self.s,art,folder)['characters']
  def worker(url,req,**k):return render_request(json.loads(canonical(req)),self.root,self.scenes,self.scene_digest,lambda *a:Image.new('RGB',(512,640),'#336688'))
  with patch.object(local_engine,'request_local_json',worker):
   for cast in (['ana','mira'],['mira','ana']):
    layers,_=provider_panel(self.s,'http://127.0.0.1:9/render',{'speaker':'narrator','text':'They wait.'},{'scene':'garden','camera':'wide'},chars,None,scene_manifest=self.scenes,scene_digest=self.scene_digest,cast=cast);self.assertEqual(set(layers[0][0]['character_refs']),{'ana','mira'})
 def test_matching_light_is_drawn_once_and_close_faces_are_exempt(self):
  self.assertEqual(len(self.draw([80])[1]),1);self.assertEqual(len(self.draw([140],camera='close')[1]),1)
 def test_dim_location_stays_dim_but_readable(self):
  # Asking for dark, low-key light drew panels at brightness 4-31 for a location of 81.
  prompt=self.prompt_for().casefold();self.assertIn('evening light',prompt);self.assertIn('clearly visible',prompt)
  for word in ('low-key','deep shadows','black shadows'):self.assertNotIn(word,prompt)
  self.assertIn('recognizable',prompt)
 def test_mood_changes_the_look_and_unknown_moods_are_refused(self):
  from mood import style_for
  self.assertIn(style_for('action'),self.prompt_for(mood='action'));self.assertIn(style_for('calm'),self.prompt_for())
  with self.assertRaises(ValueError):self.prompt_for(mood='anything else')
 def test_close_shot_adds_a_face_reference(self):
  seen={}
  def fake(camera):
   def generate(prompt,refs,seed):seen[camera]=refs[0];return Image.new('RGB',(512,640),'#336688')
   return generate
  for camera in ('wide','close'):render_request({**self.request,'camera':camera},self.root,self.scenes,self.scene_digest,fake(camera))
  skin=lambda im:{c:n for n,c in im.getcolors(768*768)}.get((0xAA,0x88,0x77),0)
  self.assertGreater(skin(seen['close']),skin(seen['wide']))
 def test_reference_mutation_and_scene_missing_held_before_model(self):
  def must_not(*args):self.fail('Invalid reference should fail before generation')
  with self.assertRaises(ValueError):render_request(self.request,self.root,self.scenes,'wrong',must_not)
  p=self.root/self.chars['mira']['side']['file'];p.write_bytes(b'alt')
  with self.assertRaises(ValueError):render_request(self.request,self.root,self.scenes,self.scene_digest,must_not)
 def test_local_engine_accepts_exact_composite_rejects_fake_identity(self):
  import threading
  from http.server import HTTPServer,BaseHTTPRequestHandler
  def fake(*args):return Image.new('RGB',(512,640),'#336688')
  res=render_request(self.request,self.root,self.scenes,self.scene_digest,fake)
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_POST(self):
    self.rfile.read(int(self.headers['Content-Length']))
    response=json.loads(json.dumps(res))
    if self.path=='/wrong':response['layers'][0]['character_refs']={'mira':'v2'}
    b=canonical(response);self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b)
  server=HTTPServer(('127.0.0.1',0),Handler);t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
  try:
   url=f'http://127.0.0.1:{server.server_port}';beat={'speaker':'mira','text':'Hello!'};panel={'scene':'garden','camera':'wide'}
   layers,prior=provider_panel(self.s,url+'/ok',beat,panel,self.chars,None,scene_manifest=self.scenes,scene_digest=self.scene_digest);self.assertEqual(layers[0][0]['character_refs'],{'mira':'v1'});self.assertEqual(layers[0][0]['motion'],'none');self.assertEqual(layers[1][0]['motion'],'drift')
   with self.assertRaises(ValueError):provider_panel(self.s,url+'/wrong',beat,panel,self.chars,None,scene_manifest=self.scenes,scene_digest=self.scene_digest)
  finally:server.shutdown();server.server_close();t.join()
 def test_model_manifest_refuses_missing_unexpected_or_mutated_files(self):
  model=self.root/'model';model.mkdir();files={'model_index.json':b'{}','text.xml':b'a','text.bin':b'b'}
  for name,data in files.items():(model/name).write_bytes(data)
  manifest=self.root/'model.json';manifest.write_text(json.dumps({'model':MODEL_ID,'revision':REVISION,'files':{k:sha(v) for k,v in files.items()}}))
  with self.assertRaises(ValueError):check_model(model,manifest)
  (model/'extra.bin').write_bytes(b'z')
  with self.assertRaises(ValueError):check_model(model,manifest)
  (model/'extra.bin').unlink();(model/'text.bin').write_bytes(b'z')
  with self.assertRaises(ValueError):check_model(model,manifest)
if __name__=='__main__':unittest.main()
