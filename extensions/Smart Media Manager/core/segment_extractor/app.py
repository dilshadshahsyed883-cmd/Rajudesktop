import queue, threading, tkinter as tk, os, subprocess, shutil, time, json
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from .engine import Job, extract, load_scan, tool, cache_size, prune_cache
from .queue_model import JobQueue
from .manual_ranges import ManualRanges
from .batch_json import load_batch

APP_FOLDER=Path(__file__).resolve().parents[2]

DATA=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local'/'share')/'SmartMediaManager'/'segment_extractor'
CACHE=DATA/'media-cache-v13'

class ExtractorTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master)
        self.mode=tk.StringVar(value='local'); self.source=tk.StringVar(); self.jsonfile=tk.StringVar(); self.output=tk.StringVar(value=str(Path.home()/'Videos'/'ExtractedClips')); self.parallel=tk.IntVar(value=3); self.override=tk.BooleanVar(value=False); self.block=tk.StringVar(value='512'); self.retries=tk.IntVar(value=2); self.use_cache=tk.BooleanVar(value=True); self.cut_mode=tk.StringVar(value='accurate'); self.resolution=tk.StringVar(value='1080'); self.encoder=tk.StringVar(value='auto'); self.include_audio=tk.BooleanVar(value=True)
        self.status=tk.StringVar(value='Ready'); self.progress_text=tk.StringVar(value='No active job'); self.cache_text=tk.StringVar(); self.events=queue.Queue(); self.jobs=JobQueue(CACHE.parent/'history.json'); self.job=None; self.last_folder=None; self.started=0; self.done=0; self.total=0; self.completed=0; self.failed=0; self.downloaded=0; self.cache_hits=0; self.stage="Ready"; self.active_progress={}; self.network_speed=0.0;self.last_network_event=0.0; self.closing=False
        self.range_mode=tk.StringVar(value="json");self.manual_scan=None;self.manual_key=None
        frame=ttk.Frame(self,padding=14); frame.pack(fill='both',expand=True); frame.columnconfigure(1,weight=1); frame.rowconfigure(10,weight=2); frame.rowconfigure(13,weight=1)
        modes=ttk.Frame(frame); modes.grid(row=2,column=0,columnspan=3,sticky='w')
        for label,val in [('Local Video','local'),('YouTube URL','youtube')]:ttk.Radiobutton(modes,text=label,value=val,variable=self.mode,command=self.switch).pack(side='left',padx=(0,20))
        self.source_label=ttk.Label(frame,text='Local video'); self.source_label.grid(row=3,column=0,sticky='w'); self.source_entry=ttk.Entry(frame,textvariable=self.source);self.source_entry.grid(row=3,column=1,sticky='ew',padx=8,pady=3); self.browse=ttk.Button(frame,text='Browse',command=self.pick_source); self.browse.grid(row=3,column=2)
        ranges=ttk.Frame(frame);ranges.grid(row=4,column=0,columnspan=3,sticky='ew');ranges.columnconfigure(3,weight=1)
        ttk.Radiobutton(ranges,text='GPU JSON',value='json',variable=self.range_mode,command=self.switch_ranges).grid(row=0,column=0,sticky='w')
        ttk.Radiobutton(ranges,text='Manual',value='manual',variable=self.range_mode,command=self.switch_ranges).grid(row=0,column=1,sticky='w',padx=8)
        ttk.Radiobutton(ranges,text='Batch JSON',value='batch',variable=self.range_mode,command=self.switch_ranges).grid(row=0,column=2,sticky='w',padx=8)
        self.json_entry=ttk.Entry(ranges,textvariable=self.jsonfile);self.json_entry.grid(row=0,column=3,sticky='ew',padx=8,pady=3)
        self.json_browse=ttk.Button(ranges,text='Browse',command=self.pick_json);self.json_browse.grid(row=0,column=4)
        self.manual_button=ttk.Button(ranges,text='Select Segments…',command=self.open_manual);self.manual_button.grid(row=0,column=3,columnspan=2,sticky='w',padx=8);self.manual_button.grid_remove()
        ttk.Label(frame,text='Output folder').grid(row=5,column=0,sticky='w');ttk.Entry(frame,textvariable=self.output).grid(row=5,column=1,sticky='ew',padx=8,pady=3);ttk.Button(frame,text='Browse',command=self.pick_output).grid(row=5,column=2)
        options=ttk.Frame(frame); options.grid(row=6,column=0,columnspan=3,sticky='ew',pady=5)
        for label,var,lo,hi in [('Parallel clips',self.parallel,1,6),('Clip retries',self.retries,0,3)]:
            ttk.Label(options,text=label+':').pack(side='left'); ttk.Spinbox(options,from_=lo,to=hi,textvariable=var,width=4,state='readonly').pack(side='left',padx=(4,14))
        ttk.Label(options,text='Video block (KiB):').pack(side='left'); ttk.Combobox(options,textvariable=self.block,values=('256','512','1024','2048'),width=6,state='readonly').pack(side='left',padx=4)
        ttk.Label(options,text='Cut:').pack(side='left',padx=(8,0)); ttk.Combobox(options,textvariable=self.cut_mode,values=('fast','accurate','smart'),width=9,state='readonly').pack(side='left',padx=4)
        ttk.Checkbutton(options,text='Audio',variable=self.include_audio).pack(side='left')
        quality=ttk.Frame(frame); quality.grid(row=15,column=0,columnspan=3,sticky='w',pady=3)
        ttk.Label(quality,text='YouTube max height:').pack(side='left'); ttk.Combobox(quality,textvariable=self.resolution,values=('480','720','1080','1440','2160'),width=6,state='readonly').pack(side='left',padx=6)
        ttk.Label(quality,text='Accurate encoder:').pack(side='left'); ttk.Combobox(quality,textvariable=self.encoder,values=('auto','cpu'),width=7,state='readonly').pack(side='left',padx=6)
        ttk.Label(quality,text='Auto = NVENC if usable, otherwise CPU').pack(side='left',padx=6)
        opts=ttk.Frame(frame); opts.grid(row=7,column=0,columnspan=3,sticky='ew')
        self.overridebox=ttk.Checkbutton(opts,text='Allow local SHA256 mismatch',variable=self.override); self.overridebox.pack(side='left'); ttk.Checkbutton(opts,text='Reuse eligible disk cache',variable=self.use_cache).pack(side='left',padx=12)
        ttk.Label(opts,textvariable=self.cache_text).pack(side='left'); ttk.Button(opts,text='Clear cache',command=self.clear_cache).pack(side='right')
        self.summary=ttk.Label(frame,text='Select GPU JSON to load ranges.'); self.summary.grid(row=8,column=0,columnspan=3,sticky='w',pady=3)
        actions=ttk.Frame(frame); actions.grid(row=9,column=0,columnspan=3,sticky='ew',pady=4)
        ttk.Button(actions,text='Add to Queue',command=self.enqueue).pack(side='left'); self.pausebtn=ttk.Button(actions,text='Pause Queue',command=self.toggle_pause); self.pausebtn.pack(side='left',padx=5); ttk.Button(actions,text='Remove Selected',command=self.remove).pack(side='left'); ttk.Button(actions,text='Cancel Active',command=self.cancel).pack(side='left',padx=5); ttk.Button(actions,text='Clear Queue',command=self.clear_queue).pack(side='left'); ttk.Button(actions,text='Open Results',command=self.open_results).pack(side='right')
        qf=ttk.Frame(frame); qf.grid(row=10,column=0,columnspan=3,sticky='nsew'); qf.rowconfigure(0,weight=1); qf.columnconfigure(0,weight=1)
        self.tree=ttk.Treeview(qf,columns=('mode','source','clips','state'),show='headings',height=5,selectmode='browse')
        for c,label,w in [('mode','Source type',90),('source','Video',430),('clips','Clips',80),('state','Status',150)]:self.tree.heading(c,text=label);self.tree.column(c,width=w,stretch=c=='source')
        for item in self.jobs.items.values():self.tree.insert('', 'end',iid=item.id,values=(item.mode,item.source,item.total,item.state))
        self.tree.grid(row=0,column=0,sticky='nsew'); scroll=ttk.Scrollbar(qf,orient='vertical',command=self.tree.yview); scroll.grid(row=0,column=1,sticky='ns');self.tree.configure(yscrollcommand=scroll.set)
        self.bar=ttk.Progressbar(frame,mode='determinate',maximum=100); self.bar.grid(row=11,column=0,columnspan=3,sticky='ew',pady=(8,3)); ttk.Label(frame,textvariable=self.progress_text).grid(row=12,column=0,columnspan=3,sticky='w')
        self.log=tk.Text(frame,height=8,wrap='word',state='disabled',font=('Consolas',10));self.log.grid(row=13,column=0,columnspan=3,sticky='nsew',pady=4)
        ttk.Label(frame,textvariable=self.status).grid(row=14,column=0,columnspan=3,sticky='w');self.refresh_cache();
        if self.jobs.history_error:self.append('History read error: '+self.jobs.history_error)
        self.source.trace_add("write",self.source_changed)
        self._poll_id=self.after(100,self.poll)
    def switch(self):
        local=self.mode.get()=='local';self.source.set('');self.source_label.configure(text='Local video' if local else 'YouTube URL');self.browse.configure(state='normal' if local else 'disabled');self.overridebox.configure(state='normal' if local and self.range_mode.get()=='json' else 'disabled');self.switch_ranges()
    def pick_source(self):
        p=filedialog.askopenfilename(filetypes=[('Video files','*.mp4 *.mkv *.mov *.webm *.avi *.m4v'),('All files','*.*')]);
        if p:self.source.set(p)
    def pick_json(self):
        p=filedialog.askopenfilename(initialdir=str(APP_FOLDER),filetypes=[('JSON files','*.json')]);
        if p:
            self.jsonfile.set(p)
            try:self.json_summary()
            except Exception as e:self.summary.configure(text=str(e));messagebox.showerror('Invalid JSON',str(e))
    def json_summary(self):
        if self.range_mode.get()=='batch':
            jobs=load_batch(self.jsonfile.get());self.summary.configure(text=f'{len(jobs)} videos • {sum(len(x["scan"]["ranges"]) for x in jobs)} clips • Ready to add batch to queue')
        else:
            d=load_scan(self.jsonfile.get());self.summary.configure(text=f'{len(d["ranges"])} clips • Source duration {d["duration_ms"]/1000:.3f}s')
    def source_key(self):return (self.mode.get(),self.source.get().strip())
    def source_changed(self,*_):
        if self.manual_key!=self.source_key():
            self.manual_scan=None;self.manual_key=None
            if self.range_mode.get()=='manual':self.summary.configure(text='Select manual segments for this source.')
    def switch_ranges(self):
        batch=self.range_mode.get()=='batch'
        self.source_entry.configure(state='disabled' if batch else 'normal')
        self.browse.configure(state='normal' if not batch and self.mode.get()=='local' else 'disabled')
        self.source_label.configure(text='Sources in JSON' if batch else ('Local video' if self.mode.get()=='local' else 'YouTube URL'))
        self.overridebox.configure(state='normal' if self.mode.get()=='local' and self.range_mode.get()=='json' else 'disabled')
        if self.range_mode.get()=='manual':
            self.json_entry.grid_remove();self.json_browse.grid_remove();self.manual_button.grid()
            self.manual_summary()
        else:
            self.manual_button.grid_remove();self.json_entry.grid();self.json_browse.grid()
            try:
                self.json_summary()
            except Exception:self.summary.configure(text='Select batch JSON containing video links and timestamps.' if batch else 'Select GPU JSON to load ranges.')
    def manual_summary(self):
        d=self.manual_scan if self.manual_key==self.source_key() else None
        self.summary.configure(text=f'{len(d["ranges"])} manual clips • Source duration {d["duration_ms"]/1000:.3f}s' if d else 'Select manual segments for this source.')
    def open_manual(self):
        mode,source=self.source_key()
        if not source:messagebox.showerror('Source required','Select a local video or enter a YouTube URL first.');return
        key=(mode,source)
        def apply(d):
            if key!=self.source_key():raise ValueError('Source changed; reopen manual selection')
            self.manual_scan=d;self.manual_key=key;self.manual_summary()
        ManualRanges(self,mode,source,self.manual_scan if self.manual_key==key else None,apply)
    def pick_output(self):
        p=filedialog.askdirectory();
        if p:self.output.set(p)
    def append(self,s):
        self.log.configure(state='normal');self.log.insert('end',s+'\n');self.log.see('end');self.log.configure(state='disabled')
    def enqueue(self):
        try:
            if self.range_mode.get()=='batch':
                self.enqueue_batch();return
            mode=self.mode.get();source=self.source.get().strip();scan=self.jsonfile.get().strip();out=self.output.get().strip()
            if not source or not out:raise ValueError('Select source and output folder')
            manual=self.range_mode.get()=='manual'
            if manual:
                if self.manual_key!=self.source_key() or not self.manual_scan:raise ValueError('Select manual segments first')
                d=self.manual_scan
            else:
                if not scan:raise ValueError('Select GPU JSON')
                d=load_scan(scan)
            for name in ('ffmpeg','ffprobe'):
                if not Path(tool(name)).is_file():raise ValueError(f'{name} missing. See README.txt.')
            if mode=='local':source=str(Path(source).resolve(strict=True))
            elif not messagebox.askyesno('Authorized video only','Only extract YouTube videos you own or have permission to download. Continue?'):return
            if manual:
                scan=Path(self.jobs.temp.name)/'manual-input.json';scan.write_text(json.dumps(d),encoding='utf-8');load_scan(scan)
            item=self.jobs.add(mode,source,scan,out,int(self.parallel.get()),False if manual else self.override.get(),int(self.block.get())*1024,self.use_cache.get(),int(self.retries.get()),len(d['ranges']),self.cut_mode.get(),self.include_audio.get(),int(self.resolution.get()),self.encoder.get())
            self.tree.insert('', 'end',iid=item.id,values=(item.mode,item.source,item.total,item.state));self.append(f'Job {item.id}: queued ({item.total} clips)');self.start_next()
        except Exception as e:messagebox.showerror('Input error',str(e))
    def enqueue_batch(self):
        if not self.jsonfile.get().strip() or not self.output.get().strip():
            raise ValueError('Select batch JSON and output folder')
        jobs=load_batch(self.jsonfile.get())
        for name in ('ffmpeg','ffprobe'):
            if not Path(tool(name)).is_file():raise ValueError(f'{name} missing. See README.txt.')
        if not messagebox.askyesno('Authorized videos only',f'Add {len(jobs)} videos ({sum(len(x["scan"]["ranges"]) for x in jobs)} clips)? Only extract videos you own or have permission to download.'):
            return
        items=self.jobs.add_batch(jobs,self.output.get().strip(),int(self.parallel.get()),int(self.block.get())*1024,self.use_cache.get(),int(self.retries.get()),self.cut_mode.get(),self.include_audio.get(),int(self.resolution.get()),self.encoder.get())
        for item in items:
            self.tree.insert('', 'end',iid=item.id,values=(item.mode,item.source,item.total,item.state))
        self.append(f'Batch queued: {len(items)} videos, {sum(x.total for x in items)} clips')
        self.start_next()
    def update_item(self,item):self.tree.item(item.id,values=(item.mode,item.source,item.total,item.state))
    def start_next(self):
        item=self.jobs.next()
        if not item:return
        self.update_item(item);self.tree.selection_set(item.id);self.started=time.monotonic();self.done=0;self.total=item.total;self.completed=0;self.failed=0;self.downloaded=0;self.cache_hits=0;self.stage="Preparing";self.active_progress={};self.network_speed=0.0;self.last_network_event=0.0;self.bar['value']=0;self.status.set(f'Job {item.id}: running • {item.cut_mode}');self.progress_text.set(f'0/{item.total} clips • Preparing')
        self.job=Job(lambda s:self.events.put(('log',s)),lambda e:self.events.put(('progress',e)));job=self.job
        def work():
            try:r,folder=extract(job,item.source,item.scan,item.output,item.mode,item.parallel,item.override,item.block,CACHE if item.cache else None,item.retries,item.cut_mode,item.include_audio,item.max_height,item.encoder_preference);self.events.put(('done',(r,folder)))
            except Exception as e:self.events.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def toggle_pause(self):
        self.jobs.paused=not self.jobs.paused;self.pausebtn.configure(text='Resume Queue' if self.jobs.paused else 'Pause Queue');self.append('Queue paused after active job' if self.jobs.paused else 'Queue resumed');self.start_next()
    def remove(self):
        selection=self.tree.selection()
        if selection and self.jobs.remove(selection[0]):self.update_item(self.jobs.items[selection[0]])
    def clear_queue(self):
        keys=self.jobs.clear()
        for key in keys:
            if self.tree.exists(key):self.tree.delete(key)
        self.append(f'Queue cleared: {len(keys)} entries removed'+(' • active job retained' if self.jobs.active else ''))
        if not self.jobs.active:self.status.set('Queue cleared')
        if self.jobs.history_error:messagebox.showwarning('Queue history',f'Queue cleared in memory, but history could not be saved: {self.jobs.history_error}')
    def cancel(self):
        if self.job:self.status.set('Cancelling active job…');self.job.stop()
    def refresh_cache(self):
        try:self.cache_text.set(f'Cache: {cache_size(CACHE)/1e6:.1f} MB')
        except OSError:self.cache_text.set('Cache: unavailable')
    def clear_cache(self):
        if self.job:messagebox.showinfo('Cache busy','Wait until the active job ends.');return
        if messagebox.askyesno('Clear cache','Delete reusable media cache?'):
            try:
                if CACHE.exists():shutil.rmtree(CACHE)
                self.refresh_cache()
            except OSError as e:messagebox.showerror('Cache error',str(e))
    def poll(self):
        try:
            while True:
                kind,payload=self.events.get_nowait()
                if kind=='log':self.append(payload)
                elif kind=='progress':
                    self.done=payload.get('done',self.done);self.total=payload.get('total',self.total);self.completed=payload.get('completed',self.completed);self.failed=payload.get('failed',self.failed);self.downloaded=max(self.downloaded,payload.get('downloaded',0),payload.get('network_bytes',0));self.cache_hits=payload.get('cache_hits',self.cache_hits)
                    if payload['stage']!='Network':self.stage=payload['stage']
                    if 'active_clip' in payload:self.active_progress[payload['active_clip']]=payload['clip_fraction']
                    if 'clip' in payload:self.active_progress.pop(payload['clip'],None)
                    if 'network_mbps' in payload:self.network_speed=payload['network_mbps'];self.last_network_event=time.monotonic()
                    if time.monotonic()-self.last_network_event>2:self.network_speed=0.0
                    self.bar['value']=100*min(self.total,self.done+sum(self.active_progress.values()))/max(1,self.total)
                    detail=' '.join(f'{name[5:9]}:{fraction*100:.0f}%' for name,fraction in sorted(self.active_progress.items()))
                    self.progress_text.set(f'{self.done}/{self.total} resolved • {self.completed} OK • {self.failed} failed • {self.downloaded/1e6:.2f} MB • {self.network_speed:.2f} MB/s recent • {self.cache_hits} cache hits • {detail or self.stage}')
                    if self.jobs.active:
                        item=self.jobs.items[self.jobs.active];item.state=f'Running {self.done}/{self.total}';self.update_item(item)
                elif kind=='done':
                    r,folder=payload;self.last_folder=folder;item=self.jobs.finish(r['status'].title(),folder);self.update_item(item);self.status.set(f'Job {item.id}: {r["status"]} • {r.get("completed",0)}/{r["requested_ranges"]} clips • {r["wall_seconds"]}s');self.append(f'Job {item.id}: {r["status"]} • {r.get("upstream_payload_bytes",0)/1e6:.2f} MB downloaded');rate=r.get('disk_cache_hit_percent');saving=r.get('estimated_payload_saving_percent');self.append(f'Cache hits: {r.get("disk_cache_hits",0)} • hit rate: {str(rate)+"%" if rate is not None else "N/A"} • disk bytes reused: {r.get("disk_cache_hit_bytes",0)/1e6:.2f} MB'); self.append(f'Media payload saving: {str(saving)+"%" if saving is not None else "N/A"} (selected streams)');self.job=None;self.active_progress={};self.refresh_cache();self.start_next()
                elif kind=='error':
                    self.append(payload);item=self.jobs.finish('Failed');self.update_item(item);self.job=None;self.status.set('Failed');self.refresh_cache();self.start_next()
        except queue.Empty:pass
        self._poll_id=self.after(100,self.poll)
    def open_results(self):
        sel=self.tree.selection();item=self.jobs.items.get(sel[0]) if sel else None;folder=item.folder if item else self.last_folder
        if not folder:return
        if os.name=='nt':os.startfile(folder)
        else:subprocess.Popen(['xdg-open',str(folder)])
    @property
    def running(self):
        return self.job is not None or self.jobs.active is not None

    def dispose(self):
        if self.running:
            raise RuntimeError('Cannot close while extraction is running')
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id=None
        self.jobs.close()
