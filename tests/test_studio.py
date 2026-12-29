import json, tempfile, unittest, zipfile
from pathlib import Path
from studio import Studio, split_story, validate_worker_url, demo, request_local_json, main

class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.s=Studio(self.root)
    def tearDown(self):
        self.s.close(); self.tmp.cleanup()
    def test_import_limits(self):
        self.assertEqual(len(split_story('\n'.join(f'# Chapter {i}\nText {i}' for i in range(1,1018)))),1017)
        with self.assertRaises(ValueError): split_story('\n'.join(f'# Chapter {i}\nText' for i in range(1,1019)))
    def test_missing_plan_pauses_not_done(self):
        self.s.import_story('# Chapter 1\nA real story.')
        self.assertEqual(self.s.run_once(now=100), 'blocked')
        self.assertEqual(self.s.status()['counts'].get('done',0),0)
    def test_resume_expired_lease_and_exclusive(self):
        demo(self.s,2)
        lease=self.s.claim(now=100,seconds=5)
        self.assertIsNotNone(lease)
        self.assertIsNone(self.s.claim(now=104))
        recovered=self.s.claim(now=106,seconds=20)
        self.assertEqual(lease[0],recovered[0]);self.assertNotEqual(lease[1],recovered[1])
        self.assertFalse(self.s.complete(lease[0],lease[1],now=107,receipt='wrong-stale-receipt'))
        self.s.release(recovered[0],recovered[1])
        self.assertEqual(self.s.run_once(now=108),'done')
    def test_ten_chapter_batch_and_immutable_outputs(self):
        demo(self.s,10)
        for i in range(9): self.assertEqual(self.s.run_once(now=100+i),'done')
        self.assertFalse((self.root/'exports'/'chapters_0001-0010.zip').exists())
        self.assertEqual(self.s.run_once(now=109),'done')
        archive=self.root/'exports'/'chapters_0001-0010.zip'
        self.assertTrue(archive.exists());before=archive.read_bytes()
        with zipfile.ZipFile(archive) as z:
            self.assertIsNone(z.testzip()); self.assertEqual(len([n for n in z.namelist() if n.endswith('/index.html')]),10)
        self.assertEqual(self.s.run_once(now=110),'idle');self.assertEqual(archive.read_bytes(),before)
    def test_safe_contextual_bubble_anchor_and_aria(self):
        demo(self.s,1)
        candidate=self.root/'candidates'/'0001.json';candidate.parent.mkdir(exist_ok=True)
        d=json.loads((self.root/'plans'/'0001.json').read_text());d['approved']=False;bubble=d['pages'][0]['dialogue'][0]
        invalid={'x':90,'y':4,'width':60,'style':'speech','tail':'left'}
        bubble['placement']=invalid;candidate.write_text(json.dumps(d))
        with self.assertRaises(ValueError):self.s.approve_plan(1)
        bubble['placement']={'x':17,'y':5,'width':60,'style':'speech','tail':'left'}
        candidate.write_text(json.dumps(d));self.s.approve_plan(1);self.assertEqual(self.s.run_once(now=100),'done')
        html=(self.root/'chapters'/'0001'/'index.html').read_text()
        self.assertIn('class="bubble inset speech tail-left"',html);self.assertIn('left:17%;top:5%;width:60%',html)
        self.assertIn('aria-label=',html)
    def test_modified_asset_blocks_no_fake_output(self):
        demo(self.s,1)
        character=json.loads((self.root/'assets'/'registry.json').read_text())['characters']['mira']
        (self.root/character['front']['file']).write_text('changed')
        self.assertEqual(self.s.run_once(now=1),'blocked')
        self.assertEqual(self.s.status()['counts'].get('done',0),0)
    def test_pause_blocks_claim(self):
        demo(self.s,1); self.s.set_paused(True)
        self.assertIsNone(self.s.claim(now=10));self.assertEqual(self.s.run_once(now=10),'paused')
    def test_worker_url_loopback_only(self):
        self.assertEqual(validate_worker_url('http://127.0.0.1:8765/generate'),'http://127.0.0.1:8765/generate')
        for url in ['https://example.com','http://127.0.0.1.evil.org','file:///foo','http://user@127.0.0.1:4','http://localhost.example.com','http://127.0.0.1:0']:
            with self.subTest(url=url), self.assertRaises(ValueError): validate_worker_url(url)
    def test_static_dialogue_and_reduced_motion(self):
        demo(self.s,1);self.assertEqual(self.s.run_once(now=100),'done')
        page=(self.root/'chapters'/'0001'/'index.html').read_text()
        self.assertIn('prefers-reduced-motion',page);self.assertIn('Pause motion',page)
        self.assertIn('Mira',page);self.assertIn('aria-live',page)
    def test_full_batch_and_final_partial(self):
        demo(self.s,17)
        for i in range(17): self.assertEqual(self.s.run_once(now=100+i),'done')
        self.assertEqual([r['last_id'] for r in self.s.status()['volumes']],[10,17])
        self.assertTrue((self.root/'exports'/'chapters_0011-0017.zip').is_file())
    def test_missing_continuity_versions_block(self):
        demo(self.s,1);p=self.root/'plans'/'0001.json';d=json.loads(p.read_text());del d['pages'][0]['continuity']['lighting'];p.write_text(json.dumps(d))
        self.assertEqual(self.s.run_once(now=100),'blocked')
    def test_local_json_adapter_no_external_or_redirect(self):
        import threading
        from http.server import BaseHTTPRequestHandler,HTTPServer
        class Worker(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                if self.path=='/redirect':self.send_response(302);self.send_header('Location','https://example.com/');self.end_headers();return
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b'{"candidate": true}')
        h=HTTPServer(('127.0.0.1',0),Worker);t=threading.Thread(target=h.serve_forever,daemon=True);t.start()
        try:
            base=f'http://127.0.0.1:{h.server_port}'
            self.assertEqual(request_local_json(base+'/plan',{'story':'fiction'}),{'candidate':True})
            with self.assertRaises(ValueError):request_local_json(base+'/redirect',{})
        finally:h.shutdown();h.server_close();t.join()
    def test_plan_template_and_review_gate(self):
        demo(self.s,1)
        existing=self.root/'plans'/'0001.json';d=json.loads(existing.read_text());existing.unlink()
        self.s.template_plan(1)
        c=self.root/'candidates'/'0001.json';empty=json.loads(c.read_text());self.assertFalse(empty['approved']);self.assertEqual(empty['pages'],[])
        with self.assertRaises(ValueError): self.s.approve_plan(1)
        d['approved']=False;c.write_text(json.dumps(d));self.s.approve_plan(1)
        self.assertEqual(self.s.run_once(now=100),'done')
        with self.assertRaises(ValueError): self.s.approve_plan(1)
    def test_approved_plan_tampering_blocks(self):
        demo(self.s,1);p=self.root/'plans'/'0001.json';d=json.loads(p.read_text());d['pages'][0]['dialogue'][0]['text']='Unauthorized change';p.write_text(json.dumps(d))
        self.assertEqual(self.s.run_once(now=100),'blocked');self.assertEqual(self.s.status()['counts'].get('done',0),0)
    def test_receipt_recompute_blocks_forged_html(self):
        import hashlib
        demo(self.s,1);self.assertEqual(self.s.run_once(now=100),'done');p=self.root/'chapters'/'0001';receipt=self.s.db.execute('SELECT receipt FROM chapters WHERE id=1').fetchone()[0]
        (p/'index.html').write_text('tampered');d=json.loads((p/'receipt.json').read_text());d['html']=hashlib.sha256(b'tampered').hexdigest();(p/'receipt.json').write_text(json.dumps(d))
        with self.assertRaises(ValueError):self.s._verify_chapter(p,receipt)
    def test_existing_dialogue_and_unreceipted_extra_rejected(self):
        demo(self.s,1);self.assertEqual(self.s.run_once(now=100),'done');p=self.root/'chapters'/'0001';receipt=self.s.db.execute('SELECT receipt FROM chapters WHERE id=1').fetchone()[0]
        (p/'unexpected.txt').write_text('extra')
        with self.assertRaises(ValueError):self.s._verify_chapter(p,receipt)
        (p/'unexpected.txt').unlink();(p/'dialogue.json').write_text('[]')
        with self.assertRaises(ValueError):self.s._verify_chapter(p,receipt)
    def test_pause_mid_chapter_requeues_and_resumes(self):
        from unittest.mock import patch
        demo(self.s,1);real=self.s._render
        def pause(*args): self.s.set_paused(True);return real(*args)
        with patch.object(self.s,'_render',side_effect=pause): self.assertEqual(self.s.run_once(now=100),'paused')
        self.assertEqual(self.s.status()['counts'].get('queued'),1);self.assertFalse((self.root/'chapters'/'0001').exists())
        self.s.set_paused(False);self.assertEqual(self.s.run_once(now=101),'done')
if __name__=='__main__': unittest.main()
