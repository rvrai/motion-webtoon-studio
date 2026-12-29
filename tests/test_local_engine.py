import json,tempfile,unittest
from pathlib import Path
from studio import Studio
from local_engine import create_identity,lock_identity,prepare_auto_chapter,auto_run,source_beats

class LocalEngineTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.s=Studio(self.root)
 def tearDown(self):self.s.close();self.tmp.cleanup()
 def test_source_beats_keep_exact_dialogue_and_speaker(self):
  beats=source_beats('Mira waited.\nMira: "Run to the bridge!"\nTavi: "I am ready."',{'mira':{'name':'Mira'},'tavi':{'name':'Tavi'}})
  self.assertEqual([b['speaker'] for b in beats],['narrator','mira','tavi']);self.assertEqual(beats[1]['text'],'Run to the bridge!')
 def test_identity_lock_and_real_png_auto_render(self):
  self.s.import_story('# Chapter 1\nMira stepped into the garden.\nMira: "The lantern is bright."\nTavi: "Let us follow it."')
  create_identity(self.s,{'characters':{'mira':{'name':'Mira','hair':'#252738','skin':'#E9AD87','clothing':'#EAA849','accessory':'#68CFC7'},'tavi':{'name':'Tavi','hair':'#59382F','skin':'#C98A64','clothing':'#4F87BA','accessory':'#F5D66E'}}})
  self.assertIsNone(self.s.meta('identity_digest'))
  with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1)
  lock_identity(self.s)
  prepare_auto_chapter(self.s,1)
  self.assertEqual(self.s.run_once(now=100),'done')
  chapter=self.root/'chapters'/'0001';self.assertTrue((chapter/'index.html').is_file());self.assertGreaterEqual(len(list((chapter/'media').glob('*.png'))),4)
  d=json.loads((chapter/'dialogue.json').read_text());self.assertEqual(d[1][0]['text'],'The lantern is bright.')
 def test_character_identity_altered_fails(self):
  self.s.import_story('# Chapter 1\nMira: Hello.')
  create_identity(self.s,{'characters':{'mira':{'name':'Mira','hair':'#222222','skin':'#E9AD87','clothing':'#FFFFFF','accessory':'#666666'}}});lock_identity(self.s)
  p=self.root/'assets'/'identity.json';d=json.loads(p.read_text());d['characters']['mira']['name']='Someone';p.write_text(json.dumps(d))
  with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1)
 def test_malformed_raster_rejected_even_with_signature(self):
  from studio import sha,atomic
  data=b'\x89PNG\r\n\x1a\n'+b'not a decoded PNG';p=self.root/'assets'/'bad.png';atomic(p,data)
  with self.assertRaises(ValueError):self.s._asset({'file':'assets/bad.png','sha256':sha(data)})
 def test_strict_model_layout_no_reordered_or_new_dialogue(self):
  from local_engine import validate_layout
  self.assertEqual(validate_layout([{'beat':1,'scene':'garden','camera':'wide'}],1)[0]['scene'],'garden')
  for bad in [[{'beat':2,'scene':'garden','camera':'wide'}],[{'beat':1,'scene':'garden','camera':'wide','dialogue':'invented'}],[{'beat':1,'scene':'other','camera':'wide'}]]:
   with self.assertRaises(ValueError):validate_layout(bad,1)
 def test_local_image_provider_decodes_layers_and_refuses_wrong_identity(self):
  import base64,threading
  from http.server import BaseHTTPRequestHandler,HTTPServer
  from local_engine import png_bytes,provider_panel
  from studio import sha,canonical
  from PIL import Image,ImageDraw
  self.s.import_story('# Chapter 1\nMira: Hello.')
  chars=create_identity(self.s,{'characters':{'mira':{'name':'Mira','hair':'#222222','skin':'#E9AD87','clothing':'#FFFFFF','accessory':'#666666'}}})['characters'];lock_identity(self.s)
  bg=png_bytes(Image.new('RGB',(720,900),'#111111'));ch=Image.new('RGBA',(720,900));ImageDraw.Draw(ch).rectangle((100,100,300,600),fill='#AA4455');fg=png_bytes(ch)
  def item(data,kind,**extra):return {'kind':kind,'png_base64':base64.b64encode(data).decode(),'sha256':sha(data),**extra}
  class Worker(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_POST(self):
    d=json.loads(self.rfile.read(int(self.headers['Content-Length'])));response={'schema':'motion-webtoon-image-v1','identity_digest':d['identity_digest'] if self.path=='/ok' else 'wrong','layers':[item(bg,'background'),item(fg,'character',character_id='mira',character_version='v1')]};b=canonical(response);self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b)
  h=HTTPServer(('127.0.0.1',0),Worker);t=threading.Thread(target=h.serve_forever,daemon=True);t.start()
  try:
   base=f'http://127.0.0.1:{h.server_port}';beat={'speaker':'mira','text':'Hello.'};panel={'beat':1,'scene':'garden','camera':'medium'}
   layers,who=provider_panel(self.s,base+'/ok',beat,panel,chars,None);self.assertEqual(len(layers),2);self.assertEqual(who,'mira')
   with self.assertRaises(ValueError):provider_panel(self.s,base+'/bad',beat,panel,chars,None)
  finally:h.shutdown();h.server_close();t.join()
 def test_design_lease_excludes_second_connection(self):
  from local_engine import design_claim,design_refresh
  other=Studio(self.root);token=design_claim(self.s)
  try:
   with self.assertRaises(ValueError):design_claim(other)
   design_refresh(self.s,token,release=True);new=design_claim(other);self.assertNotEqual(new,token);design_refresh(other,new,release=True)
  finally:other.close()
if __name__=='__main__':unittest.main()
