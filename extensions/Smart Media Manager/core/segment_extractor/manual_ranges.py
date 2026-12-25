"""Manual range authoring using the existing scan-result extraction contract."""
import json
import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from .engine import Job, probe, sha256, youtube_metadata

MAX_DURATION = 86400000
MAX_RANGES = 1000


def format_time(ms):
    seconds, millis = divmod(int(ms), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}'


def parse_time(value):
    value = value.strip()
    if not re.fullmatch(r'\d+(?::\d{1,2}){0,2}(?:\.\d{1,3})?', value):
        raise ValueError('Use seconds or HH:MM:SS.mmm')
    parts = value.split(':')
    whole, _, frac = parts[-1].partition('.')
    secs = int(whole)
    if len(parts) > 1:
        if secs >= 60 or (len(parts) == 3 and int(parts[1]) >= 60):
            raise ValueError('Minutes and seconds must be below 60 in HH:MM:SS')
        secs += int(parts[-2]) * 60
    if len(parts) == 3:
        secs += int(parts[0]) * 3600
    return secs * 1000 + int(frac.ljust(3, '0') or '0')


def build_scan(duration, digest, ranges):
    if type(duration) is not int or not 0 < duration <= MAX_DURATION:
        raise ValueError('Video duration must be within 24 hours')
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('Invalid source SHA256')
    if not 1 <= len(ranges) <= MAX_RANGES:
        raise ValueError('Add 1–1000 segments')
    for a, b in ranges:
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= duration:
            raise ValueError('Start must be before End, within the video duration')
    return {'source_sha256': digest, 'duration_ms': duration, 'state': 'review',
            'ranges': [{'start_ms': a, 'end_ms': b, 'origin': 'manual'} for a, b in ranges]}


def source_metadata(job, mode, source):
    if mode == 'local':
        path = Path(source).resolve(strict=True)
        before = path.stat()
        duration = probe(job, path)['duration_ms']
        digest = sha256(job, path)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('Source changed while reading; reopen manual selection')
    elif mode == 'youtube':
        data, _ = youtube_metadata(job, source)
        duration = round(float(data['duration']) * 1000)
        # Same contract as GPU JSON; remote full-file hash is not available.
        digest = '0' * 64
    else:
        raise ValueError('Unknown source type')
    if not 0 < duration <= MAX_DURATION:
        raise ValueError('Video duration must be within 24 hours')
    return duration, digest


class ManualRanges(tk.Toplevel):
    def __init__(self, parent, mode, source, existing, on_apply):
        super().__init__(parent)
        self.title('Manual segment selection')
        self.transient(parent.winfo_toplevel())
        self.resizable(True, True)
        self.mode, self.source, self.on_apply = mode, source, on_apply
        self.duration = 0; self.digest = ''; self.ranges = []; self.edit_index = None
        self.existing = existing; self.job = Job(lambda _: None); self.events = queue.Queue()
        self.poll_id = None; self.closed = False; self.syncing = False
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _: self.close())
        self.columnconfigure(0, weight=1); self.rowconfigure(0, weight=1)
        frame = ttk.Frame(self, padding=14); frame.grid(sticky='nsew'); frame.columnconfigure(1, weight=1); frame.rowconfigure(5, weight=1)
        self.status = tk.StringVar(value='Reading video duration and source identity…')
        ttk.Label(frame, textvariable=self.status, wraplength=650).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,8))
        self.values = [tk.StringVar(value='00:00:00.000'), tk.StringVar(value='00:00:00.000')]
        self.sliders = []; self.entries = []
        for i, label in enumerate(('Start', 'End')):
            ttk.Label(frame,text=label).grid(row=i+1,column=0,sticky='w',padx=(0,8))
            scale=ttk.Scale(frame,from_=0,to=1,orient='horizontal',command=lambda value,i=i:self.slide(i,value),state='disabled')
            scale.grid(row=i+1,column=1,sticky='ew',pady=4); self.sliders.append(scale)
            entry=ttk.Entry(frame,textvariable=self.values[i],width=16,state='disabled'); entry.grid(row=i+1,column=2,padx=(10,0))
            entry.bind('<Return>',lambda event,i=i:self.sync_entry(i)); entry.bind('<FocusOut>',lambda event,i=i:self.sync_entry(i,quiet=True)); self.entries.append(entry)
        self.length = tk.StringVar(value='Selected duration: —')
        ttk.Label(frame,textvariable=self.length).grid(row=3,column=0,columnspan=3,sticky='w',pady=4)
        actions=ttk.Frame(frame);actions.grid(row=4,column=0,columnspan=3,sticky='ew',pady=5)
        self.addbtn=ttk.Button(actions,text='Add Segment',command=self.add,state='disabled');self.addbtn.pack(side='left')
        self.updatebtn=ttk.Button(actions,text='Update Selected',command=self.update_range,state='disabled');self.updatebtn.pack(side='left',padx=4)
        self.removebtn=ttk.Button(actions,text='Remove',command=self.remove,state='disabled');self.removebtn.pack(side='left',padx=4)
        self.clearbtn=ttk.Button(actions,text='Clear All',command=self.clear,state='disabled');self.clearbtn.pack(side='left')
        table=ttk.Frame(frame);table.grid(row=5,column=0,columnspan=3,sticky='nsew');table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        self.tree=ttk.Treeview(table,columns=('n','a','b','d'),show='headings',height=6,selectmode='browse')
        for col,label,width in [('n','#',42),('a','Start',125),('b','End',125),('d','Duration',125)]:
            self.tree.heading(col,text=label);self.tree.column(col,width=width,anchor='center',stretch=col!='n')
        self.tree.grid(row=0,column=0,sticky='nsew');sb=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);sb.grid(row=0,column=1,sticky='ns');self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind('<<TreeviewSelect>>',self.select_range)
        self.count=tk.StringVar(value='0 segments');ttk.Label(frame,textvariable=self.count).grid(row=6,column=0,columnspan=3,sticky='w',pady=5)
        footer=ttk.Frame(frame);footer.grid(row=7,column=0,columnspan=3,sticky='ew')
        ttk.Button(footer,text='Cancel',command=self.close).pack(side='right')
        self.applybtn=ttk.Button(footer,text='Use Segments',command=self.apply,state='disabled');self.applybtn.pack(side='right',padx=5)
        self.savebtn=ttk.Button(footer,text='Save JSON',command=self.save,state='disabled');self.savebtn.pack(side='left')
        self.minsize(540,340); self.grab_set(); self.focus_set()
        def worker():
            try:self.events.put((True,source_metadata(self.job,mode,source)))
            except Exception as e:self.events.put((False,str(e)))
        threading.Thread(target=worker,daemon=True).start(); self.poll_id=self.after(80,self.poll)

    def poll(self):
        self.poll_id=None
        try: ok,result=self.events.get_nowait()
        except queue.Empty:
            self.poll_id=self.after(80,self.poll);return
        if not ok:
            self.status.set('Unable to load video: '+result);return
        self.duration,self.digest=result
        self.status.set('Video duration: '+format_time(self.duration)+'  •  Drag Start and End or type exact times')
        for slider in self.sliders: slider.configure(to=self.duration,state='normal')
        for entry in self.entries:entry.configure(state='normal')
        self.addbtn.configure(state='normal')
        if self.existing and self.existing.get('duration_ms')==self.duration and self.existing.get('source_sha256')==self.digest:
            self.ranges=[(r['start_ms'],r['end_ms']) for r in self.existing['ranges']]
        self.set_values(0,min(10000,self.duration));self.refresh()

    def slide(self,i,value):
        if self.syncing or not self.duration:return
        self.values[i].set(format_time(round(float(value))));self.show_length()

    def sync_entry(self,i,quiet=False):
        if not self.duration:return
        try:
            ms=parse_time(self.values[i].get())
            if not 0<=ms<=self.duration:raise ValueError('Time is outside the video duration')
            self.syncing=True
            try:self.sliders[i].set(ms);self.values[i].set(format_time(ms))
            finally:self.syncing=False
            self.show_length()
        except ValueError as e:
            if not quiet:messagebox.showerror('Invalid time',str(e),parent=self)
            self.show_length()

    def set_values(self,a,b):
        self.syncing=True
        try:
            for i,ms in enumerate((a,b)):self.sliders[i].set(ms);self.values[i].set(format_time(ms))
        finally:self.syncing=False
        self.show_length()

    def current(self):
        a,b=(parse_time(v.get()) for v in self.values)
        if not 0<=a<b<=self.duration:raise ValueError('Start must be before End, within the video duration')
        return a,b

    def show_length(self):
        try:a,b=self.current();self.length.set('Selected duration: '+format_time(b-a))
        except ValueError:self.length.set('Selected duration: invalid range')

    def refresh(self):
        self.edit_index=None
        for item in self.tree.get_children():self.tree.delete(item)
        for i,(a,b) in enumerate(self.ranges):self.tree.insert('', 'end',iid=str(i),values=(i+1,format_time(a),format_time(b),format_time(b-a)))
        self.count.set(f'{len(self.ranges)} segment(s) • Total selected: {format_time(sum(b-a for a,b in self.ranges))}')
        for btn in (self.applybtn,self.savebtn,self.clearbtn):btn.configure(state='normal' if self.ranges else 'disabled')
        for btn in (self.updatebtn,self.removebtn):btn.configure(state='disabled')

    def select_range(self,event=None):
        sel=self.tree.selection()
        if not sel:return
        i=int(sel[0])
        if not 0<=i<len(self.ranges):return
        self.edit_index=i;self.set_values(*self.ranges[i]);self.updatebtn.configure(state='normal');self.removebtn.configure(state='normal')

    def add(self):
        try:
            if len(self.ranges)>=MAX_RANGES:raise ValueError('Maximum 1000 segments')
            a,b=self.current();self.ranges.append((a,b));self.refresh()
            if b<self.duration:self.set_values(b,min(self.duration,b+(b-a)))
        except ValueError as e:messagebox.showerror('Invalid segment',str(e),parent=self)

    def update_range(self):
        if self.edit_index is None:return
        try:self.ranges[self.edit_index]=self.current();self.refresh()
        except ValueError as e:messagebox.showerror('Invalid segment',str(e),parent=self)

    def remove(self):
        if self.edit_index is not None:del self.ranges[self.edit_index];self.refresh()

    def clear(self):
        self.ranges.clear();self.refresh()

    def scan(self):return build_scan(self.duration,self.digest,self.ranges)

    def save(self):
        p=filedialog.asksaveasfilename(parent=self,defaultextension='.json',initialfile='manual-segments.json',filetypes=[('JSON','*.json')])
        if p:
            try:Path(p).write_text(json.dumps(self.scan(),indent=2)+'\n',encoding='utf-8')
            except (OSError,ValueError) as e:messagebox.showerror('Save JSON',str(e),parent=self)

    def apply(self):
        try:self.on_apply(self.scan())
        except ValueError as e:messagebox.showerror('Manual segments',str(e),parent=self);return
        self.close()

    def close(self):
        if self.closed:return
        self.closed=True; self.job.stop()
        if self.poll_id is not None:self.after_cancel(self.poll_id)
        self.destroy()
