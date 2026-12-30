"""The panel's engine room: starts work only when asked, and leaves nothing running after stop or close."""
import json, subprocess, sys, tempfile, time, unittest
from pathlib import Path
import library
from panel import Runner, eta, novels, run_command, snapshot


def alive(pid): return str(pid) in subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True).stdout

CHILD = "import subprocess,sys,time,json;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(json.dumps({'event':'pid','pid':p.pid}),flush=True);time.sleep(60)"


class Panel(unittest.TestCase):
    def wait(self, r, kind, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            for e in r.events():
                if e['event'] == kind: return e
            time.sleep(.05)
        self.fail(f'no {kind} event')

    def test_nothing_runs_until_started_and_stop_ends_the_whole_tree(self):
        r = Runner(); self.assertFalse(r.running); r.start([sys.executable, '-c', CHILD]); pid = self.wait(r, 'pid')['pid']
        self.assertTrue(r.running); self.assertTrue(alive(pid)); r.stop(); self.assertFalse(r.running); time.sleep(.3); self.assertFalse(alive(pid))

    def test_second_start_is_refused_while_running(self):
        r = Runner(); r.start([sys.executable, '-c', 'import time;time.sleep(30)'])
        try:
            with self.assertRaises(ValueError): r.start([sys.executable, '-c', ''])
        finally: r.stop()

    @unittest.skipUnless(sys.platform == 'win32', 'Windows job objects')
    def test_work_dies_even_if_the_panel_is_killed(self):
        code = "import sys,time;from panel import Runner,tie_children_to_me;tie_children_to_me();r=Runner();r.start([sys.executable,'-c'," + repr(CHILD) + "])\nwhile True:\n for e in r.events():\n  if e['event']=='pid':print(e['pid'],flush=True)\n time.sleep(.05)"
        p = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True, cwd=Path(__file__).parents[1]); pid = int(p.stdout.readline()); self.assertTrue(alive(pid))
        p.kill(); p.wait(); p.stdout.close(); time.sleep(1); self.assertFalse(alive(pid))

    def test_unexpected_exit_reports_the_last_message(self):
        r = Runner(); r.start([sys.executable, '-c', "import sys;print('plain words');sys.exit(3)"]); e = self.wait(r, 'exit'); self.assertEqual(e['code'], 3); self.assertIn('plain words', e['text'])

    def test_command_carries_the_chosen_options(self):
        c = run_command(Path('L/Book'), 2, 9, True, False); self.assertIn('--auto', c); self.assertNotIn('--allow-battery', c); self.assertEqual(c[c.index('--first') + 1], '2')

    def test_snapshot_lists_progress_problems_and_reviews(self):
        with tempfile.TemporaryDirectory() as t:
            story = Path(t) / 'b.txt'; story.write_text('Chapter 1\nA cat sat.\n\nChapter 2\nA dog ran.\n', encoding='utf-8'); root = library.add_novel(Path(t) / 'Library', story, 'Book')
            self.assertEqual(novels(Path(t) / 'Library'), ['Book'])
            s = library.open_novel(root); s.db.execute("UPDATE chapters SET state='blocked',reason='too dark' WHERE id=2"); s.close()
            shot = snapshot(root); self.assertEqual((shot['total'], shot['done']), (2, 0)); self.assertEqual(shot['held'], [(2, 'too dark')]); self.assertEqual(shot['review'], []); self.assertEqual(shot['people'], [])

    def test_window_opens_idle_and_shows_what_needs_the_person(self):
        import tkinter as tk
        from tkinter import ttk
        from unittest.mock import patch
        import panel
        with tempfile.TemporaryDirectory() as t:
            story = Path(t) / 'b.txt'; story.write_text('Chapter 1\nA cat sat.\n', encoding='utf-8'); root = library.add_novel(Path(t) / 'Library', story, 'Book')
            s = library.open_novel(root); s.db.execute("UPDATE chapters SET state='blocked',reason='too dark' WHERE id=1"); s.close()
            with patch.object(panel, 'LIBRARY', Path(t) / 'Library'), patch('os.startfile', create=True) as opened:
                w = panel.Window(tk, ttk); w.window.update(); self.assertFalse(w.runner.running); self.assertEqual(w.items.get(0), 'Chapter 1 set aside: too dark'); self.assertEqual(str(w.halt['state']), 'disabled')
                w.open_folder(); self.assertEqual(opened.call_args[0][0].resolve(), root.resolve()); w.close()

    def test_resume_repeats_the_last_run_even_after_reopening(self):
        import tkinter as tk
        from tkinter import ttk
        from unittest.mock import patch
        import panel
        with tempfile.TemporaryDirectory() as t:
            story = Path(t) / 'b.txt'; story.write_text('Chapter 1\nA cat sat.\n\nChapter 2\nA dog ran.\n', encoding='utf-8'); library.add_novel(Path(t) / 'Library', story, 'Book')
            with patch.object(panel, 'LIBRARY', Path(t) / 'Library'), patch.object(panel, 'run_command', lambda *a: seen.append(a[1:]) or [sys.executable, '-c', 'import time;time.sleep(30)']):
                seen = []; w = panel.Window(tk, ttk); self.assertEqual(str(w.more['state']), 'disabled')
                w.first.set('2'); w.last.set('2'); w.auto.set(True); w.start(); self.assertEqual(str(w.more['state']), 'disabled'); w.stop(); self.assertEqual(str(w.more['state']), 'normal'); w.close()
                w = panel.Window(tk, ttk); self.assertEqual((w.first.get(), w.last.get(), w.auto.get()), ('2', '2', True)); w.first.set('1'); w.resume(); w.stop(); w.close()
                self.assertEqual(seen, [(2, 2, True, False)] * 2)

    def test_time_left_uses_measured_chapters_only(self):
        self.assertEqual(eta([], 5), ''); self.assertIn('10 h', eta([1200, 1200], 30))


if __name__ == '__main__':
    unittest.main()
