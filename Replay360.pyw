"""
Replay360 - Windows GUI for import360.py.
Adds MP3/WAV/any audio to a 360 Systems Instant Replay disk image (HD1_512.hda) as 48K Linear cuts.
Double-click to run (pythonw), or:  pythonw Replay360.pyw
"""
import argparse, contextlib, glob, io, os, shutil, string, sys, threading, time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import import360 as ir
import wifi360

BACKUP_DIR = ir.data_dir('backups')
CLIPS_DIR = ir.data_dir('clips')          # drop audio to import here
AUDIO_TYPES = [('Audio files', '*.mp3 *.wav *.aif *.aiff *.flac *.m4a *.ogg *.wma'), ('All files', '*.*')]


def run_core(fn, **kw):
    """call an import360 cmd_* function; return (ok, text output)"""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            fn(argparse.Namespace(**kw))
        return True, buf.getvalue().strip()
    except SystemExit as e:
        return False, (buf.getvalue() + str(e.code or '')).strip()
    except Exception as e:
        return False, (buf.getvalue() + f'{type(e).__name__}: {e}').strip()


def find_images():
    hits = []
    for L in string.ascii_uppercase[2:]:
        p = f'{L}:\\HD1_512.hda'
        try:
            if os.path.isfile(p):
                hits.append(p)
        except OSError:
            pass
    return hits


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'Replay360 {ir.APP_VERSION} - Instant Replay cut importer')
        ico = os.path.join(ir.BUNDLE_DIR, 'replay360.ico')
        if os.path.isfile(ico):
            try:
                self.iconbitmap(ico)
            except tk.TclError:
                pass
        self.geometry('900x580')
        self.minsize(830, 420)
        try:
            ttk.Style().theme_use('vista')
        except tk.TclError:
            pass
        self.busy = False
        self.image = tk.StringVar()
        self.status = tk.StringVar(value='Pick the disk image (HD1_512.hda on the SD card).')
        os.makedirs(CLIPS_DIR, exist_ok=True)
        self.gain = tk.StringVar(value='0')
        self.match = tk.BooleanVar(value=True)       # new audio comes in at the same level as the other cuts

        top = ttk.Frame(self, padding=8); top.pack(fill='x')
        ttk.Label(top, text='Disk image:').pack(side='left')
        self.combo = ttk.Combobox(top, textvariable=self.image, width=60)
        self.combo.pack(side='left', fill='x', expand=True, padx=6)
        self.combo.bind('<<ComboboxSelected>>', lambda e: self.refresh())
        self.combo.bind('<Return>', lambda e: self.refresh())
        ttk.Button(top, text='Browse…', command=self.browse).pack(side='left')
        ttk.Button(top, text='Rescan drives', command=self.scan).pack(side='left', padx=(6, 0))
        ttk.Button(top, text='Eject card', command=self.eject).pack(side='left', padx=(6, 0))
        ttk.Button(top, text='Wi-Fi…', command=self.wifi).pack(side='left', padx=(6, 0))

        self.buttons = []
        cuts = ttk.Frame(self, padding=(8, 0)); cuts.pack(fill='x')       # row 1: working on cuts
        for text, cmd in [('Add audio files…', self.add_files), ('Rename cut…', self.rename), ('Match levels…', self.match_levels),
                          ('Replace cut audio…', self.replace), ('Save cut as WAV…', self.extract)]:
            b = ttk.Button(cuts, text=text, command=cmd); b.pack(side='left', padx=(0, 6), pady=(4, 2))
            self.buttons.append(b)
        ttk.Button(cuts, text='Open clips folder', command=lambda: os.startfile(CLIPS_DIR)).pack(side='right')
        bar = ttk.Frame(self, padding=(8, 0)); bar.pack(fill='x')         # row 2: the card + level settings
        for text, cmd in [('Back up image', self.backup), ('Restore backup…', self.restore),
                          ('Undo an import…', self.undo), ('Refresh', self.refresh)]:
            b = ttk.Button(bar, text=text, command=cmd); b.pack(side='left', padx=(0, 6), pady=(2, 4))
            self.buttons.append(b)
        ttk.Label(bar, text='dB').pack(side='right', padx=(2, 12))
        ttk.Spinbox(bar, from_=-30, to=10, increment=1, width=5, textvariable=self.gain).pack(side='right')
        ttk.Label(bar, text='Level trim:').pack(side='right', padx=(0, 4))
        ttk.Checkbutton(bar, text='Match level (-23 LUFS)', variable=self.match).pack(side='right', padx=(0, 12))

        mid = ttk.Frame(self, padding=8); mid.pack(fill='both', expand=True)
        cols = ('idx', 'name', 'fmt', 'len', 'sector')
        self.tree = ttk.Treeview(mid, columns=cols, show='headings', selectmode='browse')
        for c, t, w, anc in [('idx', 'Cut', 60, 'center'), ('name', 'Name', 220, 'w'), ('fmt', 'Format', 110, 'w'),
                             ('len', 'Length', 90, 'e'), ('sector', 'Disk sector', 110, 'e')]:
            self.tree.heading(c, text=t); self.tree.column(c, width=w, anchor=anc)
        sb = ttk.Scrollbar(mid, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True); sb.pack(side='left', fill='y')
        self.tree.bind('<Double-1>', lambda e: self.extract())
        self.tree.bind('<F2>', lambda e: self.rename())

        self.log = tk.Text(self, height=7, wrap='word', state='disabled', font=('Consolas', 9))
        self.log.pack(fill='x', padx=8)
        self.prog = ttk.Progressbar(self, mode='indeterminate')
        self.prog.pack(fill='x', padx=8, pady=(6, 0))
        ttk.Label(self, textvariable=self.status, padding=(8, 4)).pack(fill='x')

        self.scan()

    # ---- helpers ---------------------------------------------------------
    def say(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', time.strftime('%H:%M:%S  ') + text + '\n')
        self.log.see('end'); self.log.configure(state='disabled')

    def set_busy(self, on, msg=None):
        self.busy = on
        for b in self.buttons:
            b.configure(state='disabled' if on else 'normal')
        if on:
            self.prog.start(12)
        else:
            self.prog.stop()
        if msg:
            self.status.set(msg)

    def background(self, msg, work, done):
        """run work() in a thread, then done(result) on the UI thread"""
        self.set_busy(True, msg)
        def t():
            r = work()
            self.after(0, lambda: (self.set_busy(False), done(r)))
        threading.Thread(target=t, daemon=True).start()

    def need_image(self):
        p = self.image.get().strip().strip('"')
        if wifi360.is_remote(p):
            return p
        if not p or not os.path.isfile(p):
            messagebox.showwarning('Replay360', 'Choose the disk image first (HD1_512.hda on the SD card), '
                                   'or connect over Wi-Fi.')
            return None
        return p

    # ---- actions ---------------------------------------------------------
    def scan(self):
        hits = find_images()
        self.combo['values'] = hits + ['wifi://' + h for h in wifi360.saved_devices()]
        if wifi360.is_remote(self.image.get()):
            self.refresh(); return
        if hits and not os.path.isfile(self.image.get()):
            self.image.set(hits[0])
        if hits:
            self.refresh()
        else:
            self.status.set('No HD1_512.hda found. With the 360 OFF, connect the ZuluSCSI USB cable '
                            '(or put the SD card in a reader), then Rescan.')

    def browse(self):
        p = filedialog.askopenfilename(title='Instant Replay disk image', filetypes=[('ZuluSCSI image', '*.hda *.img'), ('All', '*.*')])
        if p:
            self.image.set(os.path.normpath(p)); self.refresh()

    def refresh(self):
        p = self.need_image()
        if not p:
            return
        self.tree.delete(*self.tree.get_children())
        try:
            d = ir.Disk(p)
        except SystemExit as e:
            self.status.set(str(e.code)); return
        try:
            bm = d.bitmap()
            free = sum(1 for u in range(ir.FIRST_CUT_SECTOR // ir.UNIT, d.sectors // ir.UNIT)
                       if not bm[u // 8] & (0x80 >> (u % 8)))
            fb = free * ir.UNIT * ir.SEC
            cuts = sorted(d.cuts())
            for idx, sec, _ in cuts:
                name, lin, alen, secs = ir.cut_info(d, sec)
                m, s = divmod(secs, 60)
                self.tree.insert('', 'end', iid=str(idx), values=(f'{idx:03d}', name, '48K Linear' if lin else 'AC-2',
                                                                  f'{int(m)}:{s:05.2f}', f'{sec:#x}'))
        finally:
            d.f.close()
        msg = (f'{len(cuts)} cuts  ·  {fb / 1e9:.2f} GB free (about {fb / (ir.RATE * 4) / 60:.0f} min of 48K Linear)'
               f'  ·  {d.sectors * ir.SEC / 1e9:.2f} GB disk')
        if isinstance(d.f, wifi360.RemoteImage):
            n = d.f.pending_sectors()
            if n:
                msg = f'Wi-Fi: CHANGES WAITING ({n} sectors) - power-cycle the 360 to apply  ·  ' + msg
            elif d.f.last_result:
                msg = f'Wi-Fi: last transfer {d.f.last_result}  ·  ' + msg
            else:
                msg = 'Wi-Fi connected  ·  ' + msg
        self.status.set(msg)

    def get_gain(self):
        try:
            g = float(self.gain.get())
        except ValueError:
            messagebox.showwarning('Replay360', 'Level trim must be a number of dB, e.g. -6 or 0.')
            return None
        if not -30 <= g <= 10:
            messagebox.showwarning('Replay360', 'Level trim must be between -30 and +10 dB.')
            return None
        return g

    def add_files(self):
        g = self.get_gain()
        if g is None:
            return
        p = self.need_image()
        if not p:
            return
        files = filedialog.askopenfilenames(title='Audio to add as cuts', filetypes=AUDIO_TYPES, initialdir=CLIPS_DIR)
        if not files:
            return
        jobs = []
        for f in files:
            default = ir.name_from_file(f)
            if len(files) == 1:
                n = self.ask_name('Cut name', f'Name for {os.path.basename(f)} (max {ir.NAME_MAX} characters):', default)
                if n is None:
                    return
                default = n
            jobs.append((f, default))

        m = self.match.get()
        def work():
            out = []
            for f, n in jobs:
                out.append((f, *run_core(ir.cmd_import, image=p, audio=f, name=n, index=None, gain=g, match=m)))
            return out

        def done(results):
            for f, ok, text in results:
                self.say(('OK   ' if ok else 'FAIL ') + os.path.basename(f) + ': ' + text.replace('\n', ' | '))
            bad = [r for r in results if not r[1]]
            self.refresh()
            if bad:
                messagebox.showerror('Replay360', f'{len(bad)} of {len(results)} files failed. See the log.')
        self.background(f'Converting and writing {len(jobs)} file(s)…', work, done)

    def replace(self):
        g = self.get_gain()
        p = self.need_image()
        sel = self.tree.selection()
        if g is None or not p or not sel:
            if p and g is not None:
                messagebox.showinfo('Replay360', 'Select the cut to replace in the list first.')
            return
        idx = int(sel[0]); name = self.tree.item(sel[0])['values'][1]
        f = filedialog.askopenfilename(title=f'New audio for cut {idx:03d} {name}', filetypes=AUDIO_TYPES, initialdir=CLIPS_DIR)
        if not f:
            return
        m = self.match.get()
        lvl = (f'matched to -23 LUFS{f" {g:+g} dB" if g else ""}' if m else f'at {g:+g} dB')
        if not messagebox.askyesno('Replay360', f'Replace the audio of cut {idx:03d} "{name}" with\n{os.path.basename(f)}'
                                   f', {lvl}?\n\nThe cut keeps its number, name and hot-keys. Undo is saved.'):
            return
        def done(r):
            self.say(('OK   ' if r[0] else 'FAIL ') + r[1].replace('\n', ' | '))
            if not r[0]:
                messagebox.showerror('Replay360', r[1])
            self.refresh()
        self.background('Converting and replacing…', lambda: run_core(ir.cmd_replace, image=p, index=idx, audio=f, gain=g, match=m), done)

    def ask_name(self, title, prompt, initial):
        """name dialog with a live preview of what the 360's screen will show; returns cleaned name or None"""
        w = tk.Toplevel(self); w.title(title); w.transient(self); w.resizable(False, False)
        f = ttk.Frame(w, padding=12); f.pack(fill='both')
        ttk.Label(f, text=prompt).pack(anchor='w')
        v = tk.StringVar(value=initial)
        e = ttk.Entry(f, textvariable=v, width=30, font=('Consolas', 11)); e.pack(fill='x', pady=(4, 8))
        ttk.Label(f, text='The 360 will show:').pack(anchor='w')
        prev = tk.Label(f, font=('Consolas', 16, 'bold'), bg='black', fg='#7CFC00', anchor='w', padx=8, pady=4)
        prev.pack(fill='x')
        info = ttk.Label(f, foreground='gray'); info.pack(anchor='w', pady=(4, 0))
        result = []

        def upd(*_):
            raw = v.get()
            n = ir.clean_name(raw) if raw.strip() else ''
            prev.configure(text=n.ljust(ir.NAME_MAX) + '|')
            notes = [f'{len(n)}/{ir.NAME_MAX} characters']
            typed = ''.join(c for c in raw.upper() if c.isalnum() or c in ' _-.').strip()
            if len(typed) > ir.NAME_MAX:
                notes.append('too long, the end is cut off')
            if any(not (c.isalnum() or c in ' _-.') for c in raw):
                notes.append('symbols removed')
            info.configure(text='  ·  '.join(notes))
        v.trace_add('write', upd); upd()

        def ok(*_):
            if v.get().strip():
                result.append(ir.clean_name(v.get()))
            w.destroy()
        b = ttk.Frame(f); b.pack(fill='x', pady=(10, 0))
        ttk.Button(b, text='Cancel', command=w.destroy).pack(side='right')
        ttk.Button(b, text='OK', command=ok).pack(side='right', padx=6)
        e.bind('<Return>', ok); w.bind('<Escape>', lambda _: w.destroy())
        e.focus_set(); e.select_range(0, 'end')
        w.grab_set(); self.wait_window(w)
        return result[0] if result else None

    def rename(self):
        p = self.need_image()
        sel = self.tree.selection()
        if not p or not sel:
            if p:
                messagebox.showinfo('Replay360', 'Select the cut to rename in the list first.')
            return
        idx = int(sel[0]); old = str(self.tree.item(sel[0])['values'][1])
        new = self.ask_name('Rename cut', f'New name for cut {idx:03d} "{old}" (max {ir.NAME_MAX} characters):', old)
        if not new or new == old:
            return
        def done(r):
            self.say(('OK   ' if r[0] else 'FAIL ') + r[1].replace('\n', ' | '))
            if not r[0]:
                messagebox.showerror('Replay360', r[1])
            self.refresh()
            if self.tree.exists(str(idx)):
                self.tree.selection_set(str(idx)); self.tree.see(str(idx))
        self.background('Renaming…', lambda: run_core(ir.cmd_rename, image=p, index=idx, name=new), done)

    def match_levels(self):
        """make every cut (or just the selected one) the same loudness: -23 LUFS, peaks held under -8 dBFS"""
        p = self.need_image()
        if not p:
            return
        sel = self.tree.selection()
        choice = messagebox.askyesnocancel(
            'Match levels',
            'Make cuts the same loudness (-23 LUFS, peaks kept below -8 dBFS)?\n\n'
            'Yes = ALL cuts\nNo = only the selected cut\n\n'
            'Loud clips are turned down, quiet ones up. Undo is saved.')
        if choice is None:
            return
        if choice is False:
            if not sel:
                messagebox.showinfo('Replay360', 'Select a cut in the list first.'); return
            idx = [int(sel[0])]
        else:
            idx = []
        def done(r):
            for line in r[1].splitlines():
                self.say(('OK   ' if r[0] else 'FAIL ') + line.strip())
            if not r[0]:
                messagebox.showerror('Replay360', r[1])
            self.refresh()
        self.background('Measuring and leveling cuts…',
                        lambda: run_core(ir.cmd_level, image=p, index=idx, lufs=ir.MATCH_LUFS, peak=ir.MATCH_PEAK), done)

    def extract(self):
        p = self.need_image()
        sel = self.tree.selection()
        if not p or not sel:
            if p:
                messagebox.showinfo('Replay360', 'Select a cut in the list first.')
            return
        idx = int(sel[0]); name = self.tree.item(sel[0])['values'][1]
        out = filedialog.asksaveasfilename(title='Save cut as WAV', defaultextension='.wav',
                                           initialfile=f'{idx:03d} {name}.wav', filetypes=[('WAV', '*.wav')])
        if not out:
            return
        self.background('Extracting…', lambda: run_core(ir.cmd_extract, image=p, index=idx, out=out),
                        lambda r: (self.say(('OK   ' if r[0] else 'FAIL ') + r[1]),
                                   None if r[0] else messagebox.showerror('Replay360', r[1])))

    def undo(self):
        p = self.need_image()
        if not p:
            return
        cands = sorted(glob.glob(os.path.join(glob.escape(ir.UNDO_DIR), os.path.basename(p) + '.undo-*.bin')), key=os.path.getmtime)
        uf = filedialog.askopenfilename(title='Pick the undo file of the import to reverse (newest first undoes last)',
                                        initialdir=ir.UNDO_DIR,
                                        initialfile=os.path.basename(cands[-1]) if cands else '',
                                        filetypes=[('Undo file', '*.undo-*.bin')])
        if not uf:
            return
        if not messagebox.askyesno('Replay360', 'Put the disk back the way it was before that import?\n\n'
                                   'Undo imports newest-first: reversing an older one while newer imports '
                                   'exist would corrupt them.\n\n' + os.path.basename(uf)):
            return
        def done(r):
            self.say(('OK   ' if r[0] else 'FAIL ') + 'undo ' + os.path.basename(uf) + ': ' + r[1])
            if r[0]:
                try:
                    os.rename(uf, uf + '.used')
                except OSError:
                    pass
            self.refresh()
        self.background('Undoing…', lambda: run_core(ir.cmd_undo, image=p, undofile=uf), done)

    def backup(self):
        p = self.need_image()
        if not p:
            return
        dest_dir = os.path.join(BACKUP_DIR, time.strftime('backup-%Y%m%d-%H%M%S'))
        self.background('Backing up the used parts of the image (about 2 min over the ZuluSCSI USB, seconds from a card reader)…',
                        lambda: run_core(ir.cmd_backup, image=p, dest=dest_dir),
                        lambda r: (self.say(('OK   ' if r[0] else 'FAIL backup: ') + r[1]),
                                   self.status.set('Backup done.' if r[0] else 'Backup failed.')))

    def restore(self):
        p = self.need_image()
        if not p:
            return
        b = filedialog.askopenfilename(title='Backup to restore (the HD1_512.hda inside a backup folder)',
                                       initialdir=BACKUP_DIR, filetypes=[('Disk image', '*.hda'), ('All', '*.*')])
        if not b:
            return
        if os.path.normcase(os.path.abspath(b)) == os.path.normcase(os.path.abspath(p)):
            messagebox.showerror('Replay360', 'That is the card image itself. Pick a backup.'); return
        if not messagebox.askyesno('Restore backup',
                                   f'Put the card back exactly as it was in\n{b}\n\n'
                                   'Every cut added, changed or recorded since that backup will be LOST.\n'
                                   'A fresh backup of the card as it is now is made first, just in case.\n\nRestore?',
                                   icon='warning'):
            return
        safety = os.path.join(BACKUP_DIR, time.strftime('before-restore-%Y%m%d-%H%M%S'))
        def work():
            r1 = run_core(ir.cmd_backup, image=p, dest=safety)
            if not r1[0]:
                return False, 'safety backup failed, nothing restored: ' + r1[1]
            r2 = run_core(ir.cmd_restore, image=p, backup=b)
            return r2[0], r1[1] + '\n' + r2[1]
        def done(r):
            for line in r[1].splitlines():
                self.say(('OK   ' if r[0] else 'FAIL ') + line)
            if not r[0]:
                messagebox.showerror('Replay360', r[1])
            self.refresh()
        self.background('Saving a safety backup, then restoring…', work, done)

    def wifi(self):
        """connect to a Blaster running the Replay360 Wi-Fi firmware (or manage waiting changes)"""
        cur = self.image.get().strip()
        host0 = wifi360.host_of(cur) if wifi360.is_remote(cur) else (next(iter(wifi360.saved_devices()), '') or 'replay360.local')
        w = tk.Toplevel(self); w.title('Wi-Fi transfer'); w.transient(self); w.resizable(False, False)
        f = ttk.Frame(w, padding=12); f.pack(fill='both')
        ttk.Label(f, text='The 360 must be powered ON, with the Replay360 firmware on its ZuluSCSI.\n'
                          'Changes are sent now and applied the next time the 360 is power-cycled.',
                  justify='left').grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        host, key = tk.StringVar(value=host0), tk.StringVar(value=wifi360.key_for(host0))
        ttk.Label(f, text='Address:').grid(row=1, column=0, sticky='e')
        ttk.Entry(f, textvariable=host, width=30).grid(row=1, column=1, sticky='w', padx=6, pady=2)
        ttk.Label(f, text='Transfer key:').grid(row=2, column=0, sticky='e')
        ttk.Entry(f, textvariable=key, width=30, show='•').grid(row=2, column=1, sticky='w', padx=6, pady=2)
        info = ttk.Label(f, foreground='gray', justify='left'); info.grid(row=3, column=0, columnspan=2, sticky='w', pady=6)
        b = ttk.Frame(f); b.grid(row=4, column=0, columnspan=2, sticky='e')

        def connect():
            h = host.get().strip().replace('http://', '').replace('wifi://', '').strip('/')
            if not h:
                return
            wifi360.remember_device(h, key.get().strip())
            try:
                img = wifi360.RemoteImage('wifi://' + h)
            except wifi360.DeviceError as e:
                info.configure(text=str(e), foreground='red'); return
            self.image.set('wifi://' + h)
            self.combo['values'] = list(self.combo['values']) + ['wifi://' + h]
            self.say(f'OK   connected to {h} over Wi-Fi: {img.name}, firmware {img.info.get("firmware")}')
            w.destroy(); self.refresh()

        def cancel_pending():
            h = host.get().strip()
            if not messagebox.askyesno('Wi-Fi transfer', 'Throw away the changes waiting on the Blaster?\n'
                                       'Nothing has been written to the 360 disk yet.', parent=w):
                return
            try:
                wifi360.RemoteImage('wifi://' + h).cancel()
                self.say(f'OK   cancelled the waiting Wi-Fi changes on {h}')
            except wifi360.DeviceError as e:
                info.configure(text=str(e), foreground='red'); return
            w.destroy(); self.refresh()

        ttk.Button(b, text='Close', command=w.destroy).pack(side='right')
        ttk.Button(b, text='Connect', command=connect).pack(side='right', padx=6)
        if wifi360.is_remote(cur):
            ttk.Button(b, text='Cancel waiting changes', command=cancel_pending).pack(side='right')
        w.bind('<Return>', lambda e: connect())
        w.grab_set(); self.wait_window(w)

    def eject(self):
        """safely remove the drive the image is on (card reader or the ZuluSCSI's own USB)"""
        p = self.image.get().strip().strip('"')
        if wifi360.is_remote(p):
            messagebox.showinfo('Replay360', 'Connected over Wi-Fi: nothing to eject.\n\n'
                                'Power-cycle the 360 to apply any waiting changes.')
            return
        drive = os.path.splitdrive(p)[0]
        if not drive:
            messagebox.showinfo('Replay360', 'No card selected.'); return
        import subprocess
        ps = (f"$d=(New-Object -ComObject Shell.Application).Namespace(17).ParseName('{drive}');"
              "if($d){$d.InvokeVerb('Eject')}")
        subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, **ir.NOWIN)
        for _ in range(20):
            if not os.path.exists(drive + '\\'):
                break
            time.sleep(0.25)
        if os.path.exists(drive + '\\'):
            messagebox.showwarning('Replay360', f'{drive} could not be ejected (is a file on it still open?).\n'
                                   'Close other programs using it and try again.')
            return
        self.tree.delete(*self.tree.get_children())
        self.status.set(f'{drive} ejected.')
        self.say(f'OK   ejected {drive}')
        messagebox.showinfo('Replay360', f'{drive} is safe to remove.\n\n'
                            'If the card is connected through the ZuluSCSI\'s USB cable: unplug the USB cable '
                            'BEFORE you power the 360 on. With a computer connected, the ZuluSCSI starts as a '
                            'USB drive and the 360 will not see its disk.')


def selftest(image, log):
    """Replay360.exe --selftest IMAGE LOG : import a generated tone into IMAGE (a COPY!) and list it.
    Checks that the bundled FFmpeg and the import path work on this PC."""
    import subprocess, tempfile
    lines = [f'Replay360 {ir.APP_VERSION}  frozen={ir.FROZEN}  app={ir.APP_DIR}']
    ff = ir.find_ffmpeg()
    lines.append(f'ffmpeg: {ff}')
    tone = os.path.join(tempfile.gettempdir(), 'replay360-selftest.wav')
    subprocess.run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=1000:duration=2', tone],
                   stdin=subprocess.DEVNULL, capture_output=True, **ir.NOWIN)
    for fn, kw in [(ir.cmd_import, dict(image=image, audio=tone, name='SELFTEST', index=None, gain=0.0, match=True)),
                   (ir.cmd_list, dict(image=image))]:
        lines.append(run_core(fn, **kw)[1])
    with open(log, 'w') as f:
        f.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--selftest':
        selftest(sys.argv[2], sys.argv[3])
    else:
        try:
            App().mainloop()
        except Exception:                         # a windowed .exe has no console: log it and say so
            import traceback, tempfile
            log = os.path.join(tempfile.gettempdir(), 'Replay360-error.log')
            with open(log, 'w') as f:
                traceback.print_exc(file=f)
            try:
                messagebox.showerror('Replay360', f'Replay360 hit an error and has to close.\n\nDetails: {log}')
            except Exception:
                pass
            raise
