import tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from studio import Studio,demo,canonical,sha,atomic
from local_engine import create_identity,lock_identity,prepare_auto_chapter,provider_panel,W,H,png_bytes
from flux_ref_worker import check_model,MODEL_ID,REVISION,render_request

class MoreSecurity(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name);self.s=Studio(self.root)
 def tearDown(self):self.s.close();self.t.cleanup()
 def setup_story(self):
  self.s.import_story('# Chapter 1\nMira: Hello!')
  self.chars=create_identity(self.s,{'characters':{'mira':{'name':'Mira','hair':'#222222','skin':'#AA8877','clothing':'#BBBBBB','accessory':'#999999'}}})['characters'];self.identity=lock_identity(self.s)
 def test_self_declared_fake_model_fails(self):
  model=self.root/'fake';model.mkdir();files={'model_index.json':b'{}','text.xml':b'a','text.bin':b'b'}
  for n,v in files.items():(model/n).write_bytes(v)
  manifest=self.root/'fake.json';manifest.write_text(json.dumps({'model':MODEL_ID,'revision':REVISION,'files':{k:sha(v) for k,v in files.items()}}))
  with self.assertRaises(ValueError):check_model(model,manifest)
 def test_expired_stage_cannot_publish_even_without_reclaim(self):
  demo(self.s,1);clock=[100.0];orig=self.s._render
  def slow(*args):clock[0]=900.0;return orig(*args)
  with patch('studio.time.time',side_effect=lambda:clock[0]),patch.object(self.s,'_render',side_effect=slow):
   result=self.s.run_once()
  self.assertNotEqual(result,'done');self.assertFalse((self.root/'chapters'/'0001').exists())
 def test_resume_candidate_does_not_mutate_global_or_regenerate(self):
  self.setup_story();original={'sentinel':'global registry preserved'};atomic(self.root/'assets'/'registry.json',canonical(original))
  with patch.object(self.s,'approve_plan',side_effect=RuntimeError('interrupted approval')):
   with self.assertRaises(RuntimeError):prepare_auto_chapter(self.s,1)
  self.assertEqual(json.loads((self.root/'assets'/'registry.json').read_text()),original)
  with patch('local_engine.panel_layer',side_effect=AssertionError('must replay exact saved candidate, not regenerate')):
   prepare_auto_chapter(self.s,1)
  self.assertIsNotNone(self.s.db.execute('SELECT approved_digest FROM chapters WHERE id=1').fetchone()[0])
 def test_qa_without_same_origin_or_explicit_identity_rejected(self):
  self.setup_story()
  with patch('local_engine.provider_panel',side_effect=AssertionError('reject preflight before rendering')):
   with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1,image_worker_url='http://127.0.0.1:8766/render',qa_worker_url='http://127.0.0.1:8766/grade')
 def test_wrong_composite_pin_rejected(self):
  self.setup_story()
  scene=png_bytes(Image.new('RGB',(256,320),'#224466'));atomic(self.root/'assets'/'scene.png',scene)
  scenes={'scenes':{'garden':{'file':'assets/scene.png','sha256':sha(scene),'version':'v1','motion_region':{'x':60,'y':55,'width':30,'height':20,'kind':'mist'}}}}
  req={'schema':'motion-webtoon-image-v1','width':W,'height':H,'scene':'garden','camera':'wide','beat':'Hello!','identity_digest':self.identity,'subjects':self.chars}
  response=render_request(req,self.root,scenes,sha(canonical(scenes)),lambda *args:Image.new('RGB',(512,640),'#336688'))
  pr=response['provenance'];pr['model']='Unrelated/fake';pr['reference_receipt']=sha(canonical({k:pr[k] for k in ('model','revision','references','scene_manifest','identity_digest')}));response['layers'][0]['reference_receipt']=pr['reference_receipt']
  with patch('local_engine.request_local_json',return_value=response):
   with self.assertRaises(ValueError):provider_panel(self.s,'http://127.0.0.1:8766/render',{'speaker':'mira','text':'Hello!'},{'scene':'garden','camera':'wide'},self.chars,None,scene_manifest=scenes,scene_digest=sha(canonical(scenes)))
 def _fake_provider(self,s,url,beat,panel,characters,prior,**kwargs):
  from local_engine import panel_layer
  return panel_layer(s,panel['scene'],beat,panel,characters,'contract-test-source',prior)
 def _qa(self,url,req,**kwargs):
  keys=('schema','identity_digest','candidate_sha256','registry_sha256','asset_manifest_sha256','reviewer_id','reviewer_endpoint','required_rubric','nonce')
  return {**{k:req[k] for k in keys},'request_sha256':sha(canonical(req)),'scores':{k:2 for k in req['required_rubric']}}
 def test_stale_candidate_or_wrong_reviewer_qa_rejected(self):
  self.setup_story()
  def stale(url,req,**kwargs):
   result=self._qa(url,req);result['candidate_sha256']='0'*64;return result
  with patch('local_engine.provider_panel',side_effect=self._fake_provider),patch('local_engine.request_local_json',side_effect=stale):
   with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1,image_worker_url='http://127.0.0.1:8766/render',qa_worker_url='http://127.0.0.1:8767/grade',qa_worker_id='independent-reviewer')
  self.assertIsNone(self.s.db.execute('SELECT approved_digest FROM chapters').fetchone()[0])
  def wrong_id(url,req,**kwargs):
   result=self._qa(url,req);result['reviewer_id']='untrusted';return result
  with patch('local_engine.provider_panel',side_effect=AssertionError('candidate must be reused')),patch('local_engine.request_local_json',side_effect=wrong_id):
   with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1,image_worker_url='http://127.0.0.1:8766/render',qa_worker_url='http://127.0.0.1:8767/grade',qa_worker_id='independent-reviewer')
 def test_exact_qa_checkpoint_reused_after_interrupted_approval(self):
  self.setup_story();kwargs=dict(image_worker_url='http://127.0.0.1:8766/render',qa_worker_url='http://127.0.0.1:8767/grade',qa_worker_id='independent-reviewer')
  with patch('local_engine.provider_panel',side_effect=self._fake_provider),patch('local_engine.request_local_json',side_effect=self._qa),patch.object(self.s,'approve_plan',side_effect=RuntimeError('simulated crash')):
   with self.assertRaises(RuntimeError):prepare_auto_chapter(self.s,1,**kwargs)
  digest=self.s.db.execute('SELECT candidate_digest FROM chapters').fetchone()[0]
  qa_digest=self.s.db.execute('SELECT qa_digest FROM chapters').fetchone()[0]
  qa=self.root/'candidates'/f'0001-{digest}-qa-{qa_digest}.json';self.assertTrue(qa.is_file())
  with patch('local_engine.provider_panel',side_effect=AssertionError('must not regenerate candidate')),patch('local_engine.request_local_json',side_effect=AssertionError('must not request QA twice')):
   prepare_auto_chapter(self.s,1,**kwargs)
  approved=json.loads((self.root/'plans'/'0001.json').read_text())
  self.assertEqual(approved['local_qa_result_sha256'],sha(canonical(json.loads(qa.read_text()))))
  self.assertEqual(self.s.run_once(now=100),'done')
 def test_tampered_qa_receipt_after_checkpoint_is_held(self):
  self.setup_story();kwargs=dict(image_worker_url='http://127.0.0.1:8766/render',qa_worker_url='http://127.0.0.1:8767/grade',qa_worker_id='independent-reviewer')
  with patch('local_engine.provider_panel',side_effect=self._fake_provider),patch('local_engine.request_local_json',side_effect=self._qa),patch.object(self.s,'approve_plan',side_effect=RuntimeError('interrupted')):
   with self.assertRaises(RuntimeError):prepare_auto_chapter(self.s,1,**kwargs)
  row=self.s.db.execute('SELECT candidate_digest,qa_digest FROM chapters').fetchone();qa=self.root/'candidates'/f'0001-{row[0]}-qa-{row[1]}.json'
  data=json.loads(qa.read_text());data['result']['scores']['continuity']=1;qa.write_text(json.dumps(data))
  with patch('local_engine.provider_panel',side_effect=AssertionError('must not regenerate candidate')),patch('local_engine.request_local_json',side_effect=AssertionError('must not regenerate QA')):
   with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1,**kwargs)
  self.assertIsNone(self.s.db.execute('SELECT approved_digest FROM chapters').fetchone()[0])
 def test_expired_design_lease_cannot_refresh_without_reclaim(self):
  from local_engine import design_claim,design_refresh
  clock=[100.]
  with patch('local_engine.time.time',side_effect=lambda:clock[0]):
   token=design_claim(self.s,seconds=5);clock[0]=106.
   with self.assertRaises(ValueError):design_refresh(self.s,token)
   self.assertEqual(self.s.meta('design_expiry'),'105.0')
   design_refresh(self.s,token,release=True)
   self.assertEqual(self.s.meta('design_token'),'')
 def test_design_expiry_between_final_refresh_and_approval_is_held(self):
  self.setup_story();original=self.s.approve_plan
  def expire(*args,**kwargs):
   self.s.setmeta('design_expiry','1');return original(*args,**kwargs)
  with patch.object(self.s,'approve_plan',side_effect=expire):
   with self.assertRaises(ValueError):prepare_auto_chapter(self.s,1)
  self.assertIsNone(self.s.db.execute('SELECT approved_digest FROM chapters').fetchone()[0])
  self.assertFalse((self.root/'plans'/'0001.json').exists())
 def test_git_sha1_metadata_hash_scheme(self):
  from flux_ref_worker import upstream_digest
  import hashlib
  p=self.root/'small';p.write_bytes(b'abc')
  self.assertEqual(upstream_digest(p,3,'git'),hashlib.sha1(b'blob 3\0abc').hexdigest())
  self.assertEqual(upstream_digest(p,3,'sha256'),hashlib.sha256(b'abc').hexdigest())
if __name__=='__main__':unittest.main()
