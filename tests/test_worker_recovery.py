"""A killed worker must not strand the project; a live one must still exclude others."""
import subprocess, sys, tempfile, time, unittest
from pathlib import Path
from studio import Studio, demo
from local_engine import design_claim

ROOT = Path(__file__).resolve().parent.parent
HOLD = ("import sys,time;sys.path.insert(0,sys.argv[1]);from studio import Studio;from local_engine import design_claim\n"
        "s=Studio(sys.argv[2])\nwith s.exclusive_worker():\n design_claim(s);s.claim();print('held',flush=True);time.sleep(60)")


class WorkerRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); self.s = Studio(self.root); demo(self.s, 2)
        self.holder = subprocess.Popen([sys.executable, '-c', HOLD, str(ROOT), str(self.root)], stdout=subprocess.PIPE)
        self.assertEqual(self.holder.stdout.readline().strip(), b'held')

    def tearDown(self):
        self.stop_holder(); self.holder.stdout.close(); self.s.close(); self.tmp.cleanup()

    def stop_holder(self):
        # A venv python.exe is a launcher; its child holds the pipe, so EOF means the worker is truly gone.
        self.holder.kill(); self.holder.wait()
        if not self.holder.stdout.closed: self.holder.stdout.read()

    def run_cli(self):
        return subprocess.run([sys.executable, str(ROOT / 'studio.py'), '--project', str(self.root), 'run', '--min-ram-gb', '0', '--allow-battery'],
                              capture_output=True, text=True, encoding='utf-8', timeout=30)

    def test_killed_worker_leases_are_reclaimed_immediately(self):
        self.stop_holder()
        with self.s.exclusive_worker():
            self.assertIsNotNone(design_claim(self.s))
            self.assertEqual(self.s.claim()[0], 1)

    def test_restarted_cli_finishes_the_book_after_a_kill(self):
        self.stop_holder()
        self.assertEqual(self.run_cli().returncode, 0)
        self.assertEqual(self.s.status()['counts'], {'done': 2})

    def test_live_worker_excludes_a_second_and_keeps_its_leases(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn('already running', result.stderr)
        self.assertEqual(self.s.status()['counts'], {'queued': 1, 'working': 1})


if __name__ == '__main__':
    unittest.main()
