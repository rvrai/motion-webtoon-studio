"""Motion Webtoon Studio control panel. Work starts when you press Start and ends when you press Stop or close
the window. Everything runs on this computer; nothing is installed to start by itself."""
from __future__ import annotations
import collections, json, os, queue, subprocess, sys, threading, time
from pathlib import Path
import library, pipeline
from studio import atomic, canonical

HERE = Path(__file__).resolve().parent
LIBRARY = HERE / 'Library'
QUIET = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def tie_children_to_me():
    """Windows ends every program this process starts when this process ends, even after a crash."""
    if sys.platform != 'win32': return
    import ctypes
    from ctypes import wintypes as w
    class Basic(ctypes.Structure): _fields_ = [('a', ctypes.c_int64), ('b', ctypes.c_int64), ('flags', w.DWORD), ('c', ctypes.c_size_t), ('d', ctypes.c_size_t), ('e', w.DWORD), ('f', ctypes.c_size_t), ('g', w.DWORD), ('h', w.DWORD)]
    class Extended(ctypes.Structure): _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('m', ctypes.c_size_t * 4)]
    k = ctypes.WinDLL('kernel32', use_last_error=True); k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]; k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = k.CreateJobObjectW(None, None); info = Extended(); info.basic.flags = 0x2000 # kill on close
    if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) or not k.AssignProcessToJobObject(job, k.GetCurrentProcess()): raise OSError('Could not tie background work to this window')
    tie_children_to_me.job = job # stays open for as long as this process lives


class Runner:
    """One background run and its messages."""
    def __init__(self): self.process = None; self.inbox = queue.Queue()

    @property
    def running(self): return self.process is not None and self.process.poll() is None

    def start(self, command):
        if self.running: raise ValueError('Work is already running')
        self.process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=QUIET, cwd=HERE)
        threading.Thread(target=self._listen, args=(self.process, self.inbox), daemon=True).start()

    @staticmethod
    def _listen(process, inbox):
        tail = ''
        for line in process.stdout:
            try: e = json.loads(line); assert isinstance(e, dict) and 'event' in e; inbox.put(e)
            except (ValueError, AssertionError): tail = line.strip() or tail
        process.stdout.close(); inbox.put({'event': 'exit', 'code': process.wait(), 'text': tail})

    def events(self):
        while True:
            try: yield self.inbox.get_nowait()
            except queue.Empty: return

    def stop(self):
        if not self.running: return
        if sys.platform == 'win32': subprocess.run(['taskkill', '/PID', str(self.process.pid), '/T', '/F'], capture_output=True, creationflags=QUIET)
        else: self.process.kill()
        self.process.wait()


def python(): return str(Path(sys.executable).with_name('python.exe')) if sys.platform == 'win32' else sys.executable


def run_command(root, first, last, auto, battery):
    return [python(), str(HERE / 'pipeline.py'), 'run', str(root), '--first', str(first), '--last', str(last)] + ['--auto'] * auto + ['--allow-battery'] * battery


def last_run(root):
    try: x = json.loads((Path(root) / 'last-run.json').read_text(encoding='utf-8')); return int(x['first']), int(x['last']), x['auto'] is True, x['battery'] is True
    except (OSError, ValueError, KeyError, TypeError): return None


def novels(folder): return sorted(p.parent.name for p in Path(folder).glob('*/checkpoint.sqlite3'))


def snapshot(root):
    s = library.open_novel(root)
    try:
        rows = s.db.execute('SELECT id,state,reason,candidate_digest,approved_digest FROM chapters ORDER BY id').fetchall(); stuck = [r for r in rows if r['state'] == 'blocked']
        waiting = [r['id'] for r in stuck if r['candidate_digest'] and not r['approved_digest']]
        people = [k for k in pipeline.undesigned(s)[0] if all((s.root / 'designs/pending' / f'{k}-{v}.png').exists() for v in ('front', 'side', 'back'))]
        return {'total': len(rows), 'done': sum(r['state'] == 'done' for r in rows), 'held': [(r['id'], r['reason'] or '') for r in stuck if r['id'] not in waiting], 'review': waiting, 'people': people}
    finally: s.close()


def eta(times, left):
    if not times or not left: return ''
    minutes = sum(times) / len(times) * left / 60
    return f'about {minutes / 1440:.1f} days left' if minutes >= 2880 else f'about {minutes / 60:.0f} h left' if minutes >= 90 else f'about {max(1, round(minutes))} min left'


class Window:
    def __init__(self, tk, ttk):
        from tkinter import filedialog, messagebox, simpledialog
        self.tk, self.dialog, self.box, self.ask = tk, filedialog, messagebox, simpledialog; self.runner = Runner(); self.times = collections.deque(maxlen=10); self.now = None; self.checked = 0; self.busy = False; self.replies = queue.Queue()
        w = self.window = tk.Tk(); w.title('Motion Webtoon Studio'); w.geometry('860x720'); w.minsize(720, 600); w.protocol('WM_DELETE_WINDOW', self.close)
        ttk.Style().configure('.', font=('Segoe UI', 10)); ttk.Style().configure('Big.TButton', font=('Segoe UI', 12, 'bold'), padding=10)
        f = ttk.Frame(w, padding=14); f.pack(fill='both', expand=True)
        a = ttk.LabelFrame(f, text='1  Novel', padding=10); a.pack(fill='x')
        self.novel = tk.StringVar(); self.pick = ttk.Combobox(a, textvariable=self.novel, state='readonly', width=48); self.pick.pack(side='left'); self.pick.bind('<<ComboboxSelected>>', lambda e: (self.recall(), self.refresh()))
        self.add_button = ttk.Button(a, text='Add novel...', command=self.add); self.add_button.pack(side='left', padx=8); ttk.Button(a, text='Open pages folder', command=self.open_folder).pack(side='left')
        b = ttk.LabelFrame(f, text='2  Chapters', padding=10); b.pack(fill='x', pady=10); self.first, self.last = tk.StringVar(value='1'), tk.StringVar(value='10')
        for text, var in (('From', self.first), ('to', self.last)): ttk.Label(b, text=text).pack(side='left'); ttk.Spinbox(b, from_=1, to=1017, width=6, textvariable=var).pack(side='left', padx=6)
        self.auto, self.battery = tk.BooleanVar(), tk.BooleanVar(); ttk.Checkbutton(b, text='Finish without my review', variable=self.auto).pack(side='left', padx=14); ttk.Checkbutton(b, text='Allow on battery', variable=self.battery).pack(side='left')
        c = ttk.LabelFrame(f, text='3  Work', padding=10); c.pack(fill='x'); row = ttk.Frame(c); row.pack(fill='x')
        self.go = ttk.Button(row, text='Start', style='Big.TButton', command=self.start); self.go.pack(side='left'); self.more = ttk.Button(row, text='Resume', style='Big.TButton', command=self.resume, state='disabled'); self.more.pack(side='left', padx=(8, 0)); self.halt = ttk.Button(row, text='Stop', style='Big.TButton', command=self.stop, state='disabled'); self.halt.pack(side='left', padx=8)
        self.state = tk.StringVar(value='Not running'); ttk.Label(row, textvariable=self.state, wraplength=400, font=('Segoe UI', 11)).pack(side='left', padx=10)
        self.bar = ttk.Progressbar(c, maximum=100); self.bar.pack(fill='x', pady=(10, 4)); self.count = tk.StringVar(); ttk.Label(c, textvariable=self.count).pack(anchor='w')
        d = ttk.LabelFrame(f, text='4  Needs you', padding=10); d.pack(fill='both', expand=True, pady=10); self.items = tk.Listbox(d, height=6, font=('Segoe UI', 10), activestyle='none'); self.items.pack(fill='both', expand=True); self.items.bind('<Double-1>', lambda e: self.look()); self.items.bind('<<ListboxSelect>>', lambda e: self.buttons()); self.rows = []
        r = ttk.Frame(d); r.pack(fill='x', pady=(8, 0)); self.acts = {}
        for key, text, act in (('look', 'Look', self.look), ('yes', 'Approve', self.approve), ('no', 'Redraw...', self.redraw)): self.acts[key] = ttk.Button(r, text=text, command=act, state='disabled'); self.acts[key].pack(side='left', padx=(0, 8))
        self.log = tk.Text(f, height=7, state='disabled', wrap='word', font=('Consolas', 9)); self.log.pack(fill='x')
        self.reload(); w.after(300, self.tick)

    @property
    def root(self): return LIBRARY / self.novel.get()

    def note(self, text): self.log.configure(state='normal'); self.log.insert('end', time.strftime('%H:%M  ') + text + '\n'); self.log.see('end'); self.log.configure(state='disabled')

    def fail(self, e): self.note(f'Problem: {e}'); self.box.showerror('Motion Webtoon Studio', str(e))

    def reload(self, choose=None):
        names = novels(LIBRARY); self.pick['values'] = names; self.novel.set(choose or (self.novel.get() if self.novel.get() in names else names[0] if names else '')); self.recall(); self.refresh()

    def recall(self):
        """Show the range and choices of this novel's last run."""
        x = last_run(self.root) if self.novel.get() else None
        if x: self.first.set(str(x[0])); self.last.set(str(x[1])); self.auto.set(x[2]); self.battery.set(x[3])

    def refresh(self):
        self.checked = time.time()
        if not self.novel.get(): self.count.set('Add a novel to begin.'); return
        try: shot = snapshot(self.root)
        except (OSError, ValueError, library.sqlite3.Error) as e: self.note(f'Could not read this novel: {e}'); return
        rows = [('person', k, f'New character: {k}') for k in shot['people']] + [('chapter', n, f'Chapter {n}: drawn, waiting for your review') for n in shot['review']] + [('held', n, f'Chapter {n} set aside: {why}') for n, why in shot['held']]
        if rows != self.rows:
            self.rows = rows; self.items.delete(0, 'end')
            for r in rows: self.items.insert('end', r[2])
        try: a, b = int(self.first.get()), min(int(self.last.get()), shot['total'])
        except ValueError: a, b = 1, shot['total']
        s = library.open_novel(self.root)
        try: left = len(pipeline.todo(s, a, b))
        finally: s.close()
        size = max(1, b - a + 1); part = 0
        if self.now and self.runner.running:
            n, pictures = self.now; part = min(1, len(list((self.root / 'cache' / f'{n:04}').glob('*.json'))) / pictures); self.state.set(f'Drawing chapter {n}: {round(part * pictures)} of {pictures} pictures')
        self.bar['value'] = 100 * (size - left + (part if left else 0)) / size; self.count.set(f"{size - left} of {size} selected chapters finished ({shot['done']} of {shot['total']} in the novel)   {eta(self.times, left)}"); self.buttons()

    def chosen(self): i = self.items.curselection(); return self.rows[i[0]] if i and i[0] < len(self.rows) else None

    def buttons(self):
        r = self.chosen(); free = not self.runner.running and not self.busy; on = lambda x: 'normal' if x else 'disabled'
        self.more['state'] = on(free and self.novel.get() and last_run(self.root)); self.go['state'] = self.add_button['state'] = on(free); self.pick['state'] = 'readonly' if free else 'disabled'; self.halt['state'] = on(self.runner.running)
        self.acts['look']['state'] = on(r and r[0] != 'held' and not self.busy); self.acts['yes']['state'] = on(r and r[0] != 'held' and free); self.acts['no']['state'] = on(r and r[0] != 'held' and free)

    def background(self, text, job, after=lambda x: None):
        """Slow jobs run beside the window so it never freezes."""
        self.busy = True; self.state.set(text); self.buttons()
        def go():
            try: self.replies.put((after, job(), None))
            except Exception as e: self.replies.put((after, None, e))
        threading.Thread(target=go, daemon=True).start()

    def with_novel(self, act):
        root = self.root
        def go():
            s = library.open_novel(root)
            try: return act(s)
            finally: s.close()
        return go

    def add(self):
        path = self.dialog.askopenfilename(title='Choose a novel', filetypes=[('Novels', '*.epub *.pdf *.txt *.md'), ('All files', '*.*')])
        if not path: return
        title = self.ask.askstring('Novel name', 'Name for this novel:', initialvalue=Path(path).stem)
        if title: self.background('Reading the novel...', lambda: library.add_novel(LIBRARY, Path(path), title), lambda root: (self.note(f'Added {root.name}'), self.reload(root.name)))

    def open_folder(self):
        if self.novel.get(): folder = self.root / 'Webtoon'; os.startfile(folder if folder.exists() else self.root)

    def resume(self):
        """Carry on with the last run. Finished chapters and saved pictures are kept; set-aside chapters get another chance."""
        self.recall(); self.start('Resumed')

    def start(self, word='Started'):
        try:
            if not self.novel.get(): raise ValueError('Add a novel first')
            try: a, b = int(self.first.get()), int(self.last.get())
            except ValueError: raise ValueError('Chapter numbers must be whole numbers') from None
            if not 1 <= a <= b: raise ValueError('The first chapter must come before the last')
            choices = a, b, self.auto.get(), self.battery.get(); self.times.clear(); self.now = None; self.runner.start(run_command(self.root, *choices)); atomic(self.root / 'last-run.json', canonical(dict(zip(('first', 'last', 'auto', 'battery'), choices))))
            self.state.set('Starting...'); self.note(f'{word} chapters {a} to {b}'); self.buttons()
        except (OSError, ValueError) as e: self.fail(e)

    def stop(self): self.runner.stop(); self.now = None; self.state.set('Stopped. Finished work is saved; press Resume to continue.'); self.note('Stopped'); self.refresh()

    def look(self):
        r = self.chosen()
        if not r or r[0] == 'held' or self.busy: return
        if r[0] == 'chapter': self.background('Making the preview pages (1-2 minutes)...', self.with_novel(lambda s: library.preview(s, r[1])), lambda folder: os.startfile(folder / 'index.html'))
        else: self.sheet(r[1])

    def sheet(self, cid):
        from PIL import Image, ImageTk
        top = self.tk.Toplevel(self.window); top.title(cid)
        for v in ('front', 'side', 'back'):
            with Image.open(self.root / 'designs/pending' / f'{cid}-{v}.png') as im: photo = ImageTk.PhotoImage(im.resize((320, 400)))
            label = self.tk.Label(top, image=photo); label.image = photo; label.pack(side='left')

    def approve(self):
        r = self.chosen()
        if r: self.background('Saving your approval...', self.with_novel(lambda s: pipeline.approve_characters(s, [r[1]]) if r[0] == 'person' else library.approve_chapter(s, r[1])), lambda x: self.note(f'Approved {r[1]}. Press Resume to continue.'))

    def redraw(self):
        r = self.chosen()
        if not r: return
        if r[0] == 'person': self.background('Clearing that design...', self.with_novel(lambda s: pipeline.redesign(s, r[1])), lambda x: self.note(f'{r[1]} will be designed again. Press Resume.')); return
        page = self.ask.askinteger('Redraw a page', f'Which page of chapter {r[1]} should be redrawn?', minvalue=1, maxvalue=99)
        if not page: return
        words = self.ask.askstring('Redraw a page', 'Describe the picture you want (leave empty to try the same scene again):') or None
        if words is not None and len(words) > 500: self.fail('Keep the description under 500 characters'); return
        self.background('Preparing the redraw...', self.with_novel(lambda s: library.redraw(s, r[1], {page: words})), lambda x: self.note(f'Chapter {r[1]} page {page} will be redrawn. Press Resume.'))

    def handle(self, e):
        kind = e['event']; n = e.get('chapter')
        if kind == 'stage': self.now = None; self.state.set(e['text']); self.note(e['text'])
        elif kind == 'chapter': self.now = (n, e['pictures']); self.note(f'Chapter {n}: drawing {e["pictures"]} pictures')
        elif kind == 'done': self.times.append(e['seconds']); self.note(f'Chapter {n} drawn in {e["seconds"] / 60:.0f} min')
        elif kind == 'published': self.note(f'Chapter {n} is ready to read')
        elif kind == 'held': self.note(f'Chapter {n} was set aside; see "Needs you"')
        elif kind in ('note', 'error'): self.note(e['text'])
        elif kind in ('review', 'stopped', 'finished') and 'text' in e: self.now = None; self.state.set(e['text']); self.note(e['text'])
        elif kind == 'exit':
            self.now = None
            if e['code'] == 2 or e['code'] and e['text']: self.state.set('Stopped by a problem: ' + (e['text'] or 'see the messages below') + '. Press Resume to continue.')
            self.refresh()

    def tick(self):
        for e in self.runner.events(): self.handle(e)
        while not self.replies.empty():
            after, value, error = self.replies.get(); self.busy = False; self.state.set('Not running'); self.fail(error) if error else after(value); self.refresh()
        if time.time() - self.checked > 5: self.refresh()
        self.window.after(300, self.tick)

    def close(self):
        if self.runner.running and not self.box.askokcancel('Motion Webtoon Studio', 'Close and stop the work? Finished pictures are saved and it continues from there next time.'): return
        self.runner.stop(); self.window.destroy()


def main():
    import tkinter as tk
    from tkinter import ttk
    if sys.platform == 'win32': import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(1)
    tie_children_to_me(); Window(tk, ttk).window.mainloop()


if __name__ == '__main__':
    try: main()
    except Exception as e:
        import traceback; (HERE / 'panel-error.log').write_text(traceback.format_exc(), encoding='utf-8')
        from tkinter import messagebox; messagebox.showerror('Motion Webtoon Studio', f'{e}\n\nDetails: panel-error.log')
