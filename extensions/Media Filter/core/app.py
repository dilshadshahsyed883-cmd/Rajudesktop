from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import os,sys,subprocess,threading,queue,time,csv,logging
from logging.handlers import RotatingFileHandler
from collections import Counter
from dataclasses import replace
from core.legacy_renamer import safe_keyword
from core.library import scan,References,analyze,save_decision,IMAGES
from core.transfer import apply,undo,cleanup_svg,pending,execute,validate_output
from core.storage import DATA,CACHE,settings,save_settings,migrate,bootstrap,archive_local_data
BASE=Path(__file__).resolve().parents[1]
logger=logging.getLogger('MediaFilter');logger.setLevel(logging.INFO)
if not logger.handlers:
    handler=RotatingFileHandler(DATA/'logs'/'app.log',maxBytes=1_000_000,backupCount=3,encoding='utf-8');handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'));logger.addHandler(handler)
class App(tk.Tk):
    def __init__(self):
        super().__init__();self.title('Media Filter V5.3');self.geometry('1180x760');self.minsize(900,600)
        self.saved=settings();self.rootpath=None;self.outputpath=None;self.groups=[];self.results=[];self.refs=References(DATA/'references');self.events=queue.Queue();self.stop=threading.Event();self.pause=threading.Event();self.pause.set();self.busy=False;self.complete=False;self.started=0;self.buttons=[];self.result_rows={}
        self.overrides=self.saved.get('keyword_overrides',{});self.active_filter='All';self.legacy_process=None;self.skipped_groups=[]
        self.threshold=tk.StringVar(value=self.saved.get('threshold','0.40'));self.size=tk.StringVar(value=self.saved.get('size','640'));self.svg=tk.StringVar(value=self.saved.get('svg','Move to _rejected'))
        self.pathvar=tk.StringVar(value='No folder selected');self.outputvar=tk.StringVar(value='Select output folder');self.ref_label=tk.StringVar(value='Select a keyword');self.status=tk.StringVar(value='Choose a source folder to begin.');self.summary=tk.StringVar(value='0 images');self.review_summary=tk.StringVar(value='No scan results');self.search=tk.StringVar();self.filter_var=tk.StringVar(value='All')
        self.configure(bg='#f3f5f8');style=ttk.Style(self);style.theme_use('clam')
        style.configure('.',font=('Segoe UI',10),background='#f3f5f8',foreground='#203047')
        style.configure('TFrame',background='#f3f5f8');style.configure('TLabel',background='#f3f5f8');style.configure('TButton',padding=(12,7),background='#e3e9f0',borderwidth=0);style.map('TButton',background=[('active','#cdd9e7')]);style.configure('Primary.TButton',background='#2359a8',foreground='white');style.map('Primary.TButton',background=[('disabled','#c4cfdd'),('active','#17447f')],foreground=[('disabled','#66788d')]);style.configure('Treeview',rowheight=32,font=('Segoe UI',10),background='white',fieldbackground='white',borderwidth=0);style.configure('Treeview.Heading',font=('Segoe UI',10,'bold'),background='#e4eaf2',padding=7);style.map('Treeview',background=[('selected','#d5e5fa')],foreground=[('selected','#173e72')]);style.configure('Title.TLabel',font=('Segoe UI',23,'bold'));style.configure('Sub.TLabel',foreground='#526579');style.configure('Section.TLabel',font=('Segoe UI',12,'bold'));style.configure('TNotebook',borderwidth=0);style.configure('TNotebook.Tab',padding=(20,10),font=('Segoe UI',10,'bold'));style.map('TNotebook.Tab',background=[('selected','#ffffff'),('!selected','#e3e9f0')]);style.configure('Horizontal.TProgressbar',background='#2359a8',troughcolor='#dce4ee')
        outer=ttk.Frame(self,padding=18);outer.pack(fill='both',expand=True);outer.columnconfigure(0,weight=1);outer.rowconfigure(2,weight=1)
        header=ttk.Frame(outer);header.grid(row=0,column=0,sticky='ew',pady=(0,12));header.columnconfigure(0,weight=1)
        ttk.Label(header,text='Media Filter',style='Title.TLabel').grid(row=0,column=0,sticky='w');ttk.Label(header,text='V5.3  /  Local media preparation',style='Sub.TLabel').grid(row=1,column=0,sticky='w');self.btn(header,'Settings',self.open_settings,0,1)
        top=ttk.Frame(outer);top.grid(row=1,column=0,sticky='ew',pady=(0,12));top.columnconfigure(1,weight=1)
        self.btn(top,'Source folder',self.choose,0,0);ttk.Entry(top,textvariable=self.pathvar,state='readonly').grid(row=0,column=1,sticky='ew',padx=6,pady=3);self.btn(top,'Refresh',self.rescan,0,2)
        self.btn(top,'Output folder',self.choose_output,1,0);ttk.Entry(top,textvariable=self.outputvar,state='readonly').grid(row=1,column=1,sticky='ew',padx=6,pady=3)
        self.tabs=ttk.Notebook(outer);self.tabs.grid(row=2,column=0,sticky='nsew');gframe=ttk.Frame(self.tabs,padding=12);rframe=ttk.Frame(self.tabs,padding=12);self.tabs.add(gframe,text='1  Media Filter');self.tabs.add(rframe,text='2  Review & Output')
        ghead=ttk.Frame(gframe);ghead.pack(fill='x',pady=(0,8));ttk.Label(ghead,text='Keyword folders',style='Section.TLabel').pack(side='left');ttk.Label(ghead,textvariable=self.summary,style='Sub.TLabel').pack(side='right')
        self.gt=self.tree(gframe,[('keyword','Keyword',210),('images','Images',75),('refs','References',100),('status','Status',115),('folder','Source folder',340)],'browse');self.gt.bind('<<TreeviewSelect>>',lambda e:self.update_ref_label());self.gt.bind('<Double-1>',lambda e:self.edit_keyword() if not self.busy and self.gt.identify_row(e.y) else None);self.gt.tag_configure('missing',foreground='#a45a13')
        gbar=ttk.Frame(gframe);gbar.pack(fill='x',pady=9);self.btn(gbar,'Edit keyword',self.edit_keyword,0,0);self.btn(gbar,'Add references',self.add_ref,0,1);self.btn(gbar,'Manage references',self.manage_refs,0,2);ttk.Label(gbar,textvariable=self.ref_label,style='Sub.TLabel').grid(row=0,column=3,padx=8,sticky='w')
        ttk.Label(gframe,text='Add reference images to each keyword, then scan. Cached results are reused automatically.',style='Sub.TLabel').pack(anchor='w',pady=(0,8))
        scanbar=ttk.Frame(outer);scanbar.grid(row=3,column=0,sticky='ew',pady=(10,0));self.btn(scanbar,'Start / Resume scan',self.start,0,0).configure(style='Primary.TButton');self.pause_btn=ttk.Button(scanbar,text='Pause',command=self.toggle_pause,state='disabled');self.pause_btn.grid(row=0,column=1,padx=4);self.cancel_btn=ttk.Button(scanbar,text='Stop',command=self.cancel,state='disabled');self.cancel_btn.grid(row=0,column=2,padx=4)
        rhead=ttk.Frame(rframe);rhead.pack(fill='x',pady=(0,8));ttk.Label(rhead,text='Scan results',style='Section.TLabel').pack(side='left');ttk.Label(rhead,textvariable=self.review_summary,style='Sub.TLabel').pack(side='right')
        filters=ttk.Frame(rframe);filters.pack(fill='x',pady=(0,8));ttk.Label(filters,text='Decision').pack(side='left');self.filter_box=ttk.Combobox(filters,textvariable=self.filter_var,values=['All','Keep','Reject','Error'],state='readonly',width=12);self.filter_box.pack(side='left',padx=6);self.filter_box.bind('<<ComboboxSelected>>',lambda e:self.filter(self.filter_var.get()));ttk.Label(filters,text='Search').pack(side='left',padx=(10,0));self.search_entry=ttk.Entry(filters,textvariable=self.search);self.search_entry.pack(side='left',fill='x',expand=True,padx=6);self.search.trace_add('write',lambda *_:self.filter(self.filter_var.get()))
        self.rt=self.tree(rframe,[('keyword','Keyword',155),('state','Decision',90),('score','Score',75),('file','Image',280),('reason','Notes',230)],'extended');self.rt.bind('<Double-1>',self.preview_selected);self.rt.tag_configure('Keep',foreground='#177345');self.rt.tag_configure('Reject',foreground='#b43a36')
        rbar=ttk.Frame(rframe);rbar.pack(fill='x',pady=8)
        for i,(name,fn) in enumerate([('Select all',lambda:self.rt.selection_set(self.rt.get_children())),('Preview',self.preview_selected),('Mark keep',lambda:self.mark('Keep')),('Mark reject',lambda:self.mark('Reject')),('Export CSV',self.export)]):self.btn(rbar,name,fn,0,i)
        bottom=ttk.Frame(rframe);bottom.pack(fill='x',pady=(4,0));self.btn(bottom,'Move kept media',self.apply_results,0,0).configure(style='Primary.TButton');self.btn(bottom,'Undo batch',self.undo_batch,0,1);ttk.Label(bottom,text='Rejected files remain in source.',style='Sub.TLabel').grid(row=0,column=2,padx=10)
        self.progress=ttk.Progressbar(outer);self.progress.grid(row=4,column=0,sticky='ew',pady=(12,6));ttk.Label(outer,textvariable=self.status,style='Sub.TLabel',wraplength=850).grid(row=5,column=0,sticky='w');self.protocol('WM_DELETE_WINDOW',self.close);self.after(80,self.poll);self.after_idle(self.restore)
    def open_settings(self):
        if self.busy:return
        w=tk.Toplevel(self);w.title('Media Filter settings');w.transient(self);w.grab_set();w.resizable(False,False);f=ttk.Frame(w,padding=18);f.pack(fill='both',expand=True)
        ttk.Label(f,text='Analysis settings',style='Section.TLabel').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,8))
        threshold=tk.StringVar(value=self.threshold.get());size=tk.StringVar(value=self.size.get());svg=tk.StringVar(value=self.svg.get())
        for i,(label,var,values) in enumerate([('Similarity threshold',threshold,None),('Detection resolution',size,['320','640','1280']),('SVG handling',svg,['Move to _rejected','Delete','Skip'])],1):
            ttk.Label(f,text=label).grid(row=i,column=0,sticky='w',pady=4,padx=(0,12));control=ttk.Entry(f,textvariable=var) if values is None else ttk.Combobox(f,textvariable=var,values=values,state='readonly');control.grid(row=i,column=1,sticky='ew')
        ttk.Label(f,text='CPU • 1 worker • Local AppData',style='Sub.TLabel').grid(row=4,column=0,columnspan=2,sticky='w',pady=8)
        def save():
            try:
                if not .1<=float(threshold.get())<=.95:raise ValueError('Threshold must be 0.10–0.95')
                changed=(self.threshold.get(),self.size.get())!=(threshold.get(),size.get());self.threshold.set(threshold.get());self.size.set(size.get());self.svg.set(svg.get());self.persist()
                if changed:self.invalidate_results()
                w.destroy()
            except Exception as e:messagebox.showerror('Settings',str(e),parent=w)
        ttk.Button(f,text='Save settings',command=save,style='Primary.TButton').grid(row=5,column=1,sticky='e',pady=8)
        advanced=ttk.Frame(f);visible=tk.BooleanVar(value=False)
        def toggle():
            if visible.get():advanced.grid(row=7,column=0,columnspan=2,sticky='ew')
            else:advanced.grid_remove()
        ttk.Checkbutton(f,text='Show advanced tools',variable=visible,command=toggle).grid(row=6,column=0,columnspan=2,sticky='w',pady=6)
        def launch(fn):w.destroy();fn()
        for i,(name,fn) in enumerate([('Media Renamer',self.legacy),('Import legacy data',self.import_v4),('Clean Getty folders',self.clean),('Recover interrupted operations',self.recover),('Open data folder',lambda:os.startfile(str(DATA)) if os.name=='nt' else subprocess.Popen(['xdg-open',str(DATA)]))]):
            ttk.Button(advanced,text=name,command=lambda fn=fn:launch(fn)).grid(row=i,column=0,sticky='ew',pady=3)
    def invalidate_results(self):
        self.complete=False;self.results=[];self.rt.delete(*self.rt.get_children());self.progress.configure(value=0);self.update_review_summary()
    def edit_keyword(self):
        if self.busy:return
        try:
            g=self.group();value=simpledialog.askstring('Edit keyword','Keyword used for references and output filenames:',initialvalue=g.keyword,parent=self)
            if value is None:return
            if not value.strip():raise ValueError('Keyword cannot be empty')
            k=safe_keyword(value.strip())
            if not k:raise ValueError('Invalid keyword')
            if k!=g.keyword:
                self.overrides[str(g.folder)]=k;self.groups[self.groups.index(g)]=replace(g,keyword=k);self.persist();self.invalidate_results();self.show_groups(g.folder);self.status.set('Keyword updated. Add references if needed, then scan.')
        except Exception as e:messagebox.showerror('Keyword',str(e))
    def manage_refs(self):
        if self.busy:return
        try:g=self.group()
        except Exception as e:messagebox.showerror('References',str(e));return
        w=tk.Toplevel(self);w.title('References — '+g.keyword);w.transient(self);w.grab_set();w.geometry('550x340');f=ttk.Frame(w,padding=12);f.pack(fill='both',expand=True);lb=tk.Listbox(f,selectmode='extended');lb.pack(fill='both',expand=True);files=[]
        def refresh():
            files[:]=self.refs.files(g.keyword);lb.delete(0,'end')
            for i,p in enumerate(files,1):lb.insert('end',f'Reference {i}  •  {p.name[:12]}{p.suffix}')
            self.show_groups(g.folder)
        def picked():return [files[i] for i in lb.curselection()]
        def remove():
            selected=picked()
            if selected and messagebox.askyesno('Remove references?',f'Remove {len(selected)} saved copies? Source media is untouched.',parent=w):
                try:
                    for p in selected:p.unlink()
                    self.invalidate_results();refresh()
                except Exception as e:messagebox.showerror('References',str(e),parent=w)
        def add(replace_old=False):
            selected=picked() if replace_old else []
            if replace_old and len(selected)!=1:messagebox.showinfo('Replace','Select exactly one reference.',parent=w);return
            paths=filedialog.askopenfilenames(parent=w,title='Choose reference images',initialdir=g.folder,filetypes=[('Images',' '.join('*'+e for e in sorted(IMAGES)))])
            if not paths:return
            try:
                self.invalidate_results();added=[self.refs.add(g.keyword,p) for p in paths]
                for p in selected:
                    if p not in added:p.unlink()
            except Exception as e:messagebox.showerror('References',str(e),parent=w)
            finally:refresh()
        bar=ttk.Frame(f);bar.pack(fill='x',pady=8)
        for name,fn in [('Add',add),('Preview',lambda:self.gallery(picked() or files,g.keyword) if files else None),('Replace',lambda:add(True)),('Remove',remove)]:ttk.Button(bar,text=name,command=fn).pack(side='left',padx=3)
        refresh()
    def btn(self,p,label,fn,r,c):
        w=ttk.Button(p,text=label,command=fn);w.grid(row=r,column=c,padx=(0,5));self.buttons.append(w);return w
    def tree(self,parent,cols,select):
        f=ttk.Frame(parent);f.pack(fill='both',expand=True);f.rowconfigure(0,weight=1);f.columnconfigure(0,weight=1)
        t=ttk.Treeview(f,columns=[c[0] for c in cols],show='headings',selectmode=select);t.grid(row=0,column=0,sticky='nsew')
        for c,label,width in cols:t.heading(c,text=label);t.column(c,width=width,stretch=c in ('folder','file','reason','keyword'))
        s=ttk.Scrollbar(f,orient='vertical',command=t.yview);s.grid(row=0,column=1,sticky='ns');t.configure(yscrollcommand=s.set);return t
    def persist(self):
        save_settings({'root':str(self.rootpath or ''),'output':str(self.outputpath or ''),'threshold':self.threshold.get(),'size':self.size.get(),'svg':self.svg.get(),'keyword_overrides':self.overrides})
    def restore(self):
        try:
            archive_local_data(BASE)
            marker=DATA/'v4_auto_import_done'
            if not marker.exists():
                for source in (BASE,BASE.parent/'Media_Batch_Renamer_V4'):
                    if (source/'models').exists():migrate(source)
                marker.touch()
            root=self.saved.get('root');out=self.saved.get('output')
            if root and Path(root).is_dir():self.rootpath=Path(root);self.pathvar.set(root)
            if out:self.outputpath=Path(out);self.outputvar.set(out)
            if pending(DATA/'logs'):
                self.status.set('Recovering interrupted file operations…');self.recover();return
            if self.rootpath:self.rescan()
        except Exception as e:messagebox.showerror('Restore',str(e))
    def import_v4(self):
        p=filedialog.askdirectory(title='Select your old V4 app folder')
        if p:self.run('import',lambda:migrate(p))
    def choose(self):
        p=filedialog.askdirectory(title='Select main media folder')
        if p:
            self.rootpath=Path(p).resolve();self.pathvar.set(str(self.rootpath));self.persist();self.rescan()
    def choose_output(self):
        p=filedialog.askdirectory(title='Select flat output folder')
        if p:
            try:
                out=Path(p).resolve()
                if self.rootpath:out=validate_output(self.rootpath,out)
                self.outputpath=out;self.outputvar.set(str(out));self.persist()
                if self.rootpath:self.rescan()
            except Exception as e:messagebox.showerror('Output',str(e))
    def rescan(self):
        if not self.rootpath:return
        if pending(DATA/'logs'):self.recover();return
        try:
            if self.outputpath:validate_output(self.rootpath,self.outputpath)
            action=self.svg.get()
            if action=='Delete' and not messagebox.askyesno('Permanent SVG deletion','Permanently delete all SVG files in source and nested folders during this scan?'):
                self.svg.set('Move to _rejected');action=self.svg.get()
            self.persist();self.invalidate_results();self.groups=[];self.show_groups();self.active_filter='All';self.filter_var.set('All')
            root=self.rootpath;out=self.outputpath
            def inventory():
                n=0 if action=='Skip' else cleanup_svg(root,out,action,DATA/'logs');return scan(root,out),n
            self.run('inventory',inventory)
        except Exception as e:messagebox.showerror('Scan',str(e))
    def recover(self):
        journals=pending(DATA/'logs')
        if not journals:messagebox.showinfo('Recovery','No interrupted file operations.');return
        def resume():
            for j in journals:execute(j)
            return len(journals)
        self.run('recover',resume)
    def show_groups(self,selected=None):
        if selected is None:
            try:selected=self.group().folder
            except Exception:pass
        self.gt.delete(*self.gt.get_children());missing=0
        for i,g in enumerate(self.groups):
            count=len(self.refs.files(g.keyword));missing+=not count;self.gt.insert('','end',iid=str(i),values=(g.keyword,len(g.images),count,'Ready' if count else 'Needs reference',g.folder.name),tags=() if count else ('missing',))
            if g.folder==selected:self.gt.selection_set(str(i))
        self.summary.set(f'{len(self.groups)} folders  •  {sum(len(g.images) for g in self.groups)} images  •  {missing} need references');self.update_ref_label()
    def group(self):
        s=self.gt.selection()
        if not s:raise ValueError('Select a keyword row first')
        return self.groups[int(s[0])]
    def update_ref_label(self):
        try:g=self.group();self.ref_label.set(f'{g.keyword}: {len(self.refs.files(g.keyword))} saved')
        except Exception:self.ref_label.set('Select a keyword')
    def add_ref(self):
        try:
            g=self.group();paths=filedialog.askopenfilenames(title=f'Choose reference(s) for {g.keyword}',initialdir=g.folder,filetypes=[('SceneBuilder images',' '.join('*'+e for e in sorted(IMAGES))),('All files','*.*')]);n=0
            if paths:self.invalidate_results()
            for p in paths:self.refs.add(g.keyword,p);n+=1
            if n:self.invalidate_results();self.show_groups(g.folder);self.status.set(f'{n} reference(s) saved locally. Analysis will validate them.')
        except Exception as e:messagebox.showerror('Reference',str(e));self.show_groups()
    def view_ref(self):
        try:
            g=self.group();files=self.refs.files(g.keyword)
            if not files:raise ValueError('No references saved')
            self.gallery(files,g.keyword+' — saved references')
        except Exception as e:messagebox.showerror('References',str(e))
    def gallery(self,files,title):
        from PIL import Image,ImageTk,ImageOps
        try:import pillow_heif;pillow_heif.register_heif_opener()
        except ImportError:pass
        if not files:return
        parent=self.grab_current() or self;w=tk.Toplevel(parent);w.transient(parent);w.title(title);w.geometry('750x600');
        if parent is not self:
            w.grab_set()
            def close_preview():
                w.destroy();parent.grab_set()
            w.protocol('WM_DELETE_WINDOW',close_preview)
        i=[0];label=ttk.Label(w);label.pack(expand=True,fill='both');caption=ttk.Label(w);caption.pack();bar=ttk.Frame(w);bar.pack(pady=5)
        def show():
            try:
                with Image.open(files[i[0]]) as im:im=ImageOps.exif_transpose(im);im.thumbnail((700,500));pic=ImageTk.PhotoImage(im.convert('RGB'));label.configure(image=pic,text='');label.image=pic
            except Exception as e:label.configure(image='',text=str(e))
            caption.configure(text=f'{i[0]+1}/{len(files)}  {files[i[0]].name}')
        def advance(d):i[0]=(i[0]+d)%len(files);show()
        ttk.Button(bar,text='Previous',command=lambda:advance(-1)).pack(side='left');ttk.Button(bar,text='Next',command=lambda:advance(1)).pack(side='left');show()
    def clear_ref(self):
        try:
            g=self.group()
            if messagebox.askyesno('Clear saved references?',f'Remove local reference copies for {g.keyword}? Source media untouched.'):self.refs.clear(g.keyword);self.complete=False;self.show_groups()
        except Exception as e:messagebox.showerror('Reference',str(e))
    def run(self,kind,fn):
        if self.busy:return
        self.busy=True;self.filter_box.configure(state='disabled');self.search_entry.configure(state='disabled');self.stop.clear();self.pause.set();self.started=time.monotonic();self.status.set('Working…')
        for b in self.buttons:b.configure(state='disabled')
        if kind=='analysis':self.pause_btn.configure(state='normal',text='Pause');self.cancel_btn.configure(state='normal')
        def worker():
            try:self.events.put(('done',kind,fn()))
            except Exception as e:logger.exception('Operation failed: %s',kind);self.events.put(('error',kind,str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def start(self):
        try:
            if pending(DATA/'logs'):raise ValueError('Resume interrupted file operations first')
            if not self.groups:raise ValueError('Select and scan a main folder first')
            missing=[g.keyword for g in self.groups if not self.refs.files(g.keyword)]
            ready=[g for g in self.groups if self.refs.files(g.keyword)]
            if not ready:raise ValueError('Add at least one reference to a keyword first.')
            if missing and not messagebox.askyesno('Missing references',f'{len(missing)} folders need references. Scan only the {len(ready)} ready folders? Unscanned files stay untouched.'):return
            self.skipped_groups=missing
            threshold=float(self.threshold.get());size=int(self.size.get())
            if not .1<=threshold<=.95:raise ValueError('Threshold must be 0.10–0.95')
            self.persist();self.filter_var.set('All');self.search.set('');self.active_filter='All';self.invalidate_results();self.tabs.select(1)
            def wait():
                while not self.pause.wait(.2):
                    if self.stop.is_set():return False
                return not self.stop.is_set()
            self.run('analysis',lambda:analyze(ready,self.refs,DATA/'models',CACHE,threshold,size,wait,lambda r,n,t:self.events.put(('result',r,n,t))))
        except Exception as e:messagebox.showerror('Start analysis',str(e))
    def toggle_pause(self):
        if self.pause.is_set():self.pause.clear();self.pause_btn.configure(text='Resume');self.status.set('Paused after current image')
        else:self.pause.set();self.pause_btn.configure(text='Pause')
    def cancel(self):self.stop.set();self.pause.set();self.status.set('Cancelling after current image…')
    def insert(self,i):
        r=self.results[i];self.rt.insert('','end',iid=str(i),values=(r.keyword,r.state,'' if r.score is None else f'{r.score:.3f}',r.path.name,r.reason),tags=(r.state,))
    def matches(self,r):
        state=self.active_filter;term=self.search.get().strip().casefold();return (state=='All' or state==r.state or (state=='Error' and not r.checkpoint)) and (not term or term in (r.keyword+' '+r.path.name+' '+r.reason).casefold())
    def update_review_summary(self):
        c=Counter(r.state for r in self.results);self.review_summary.set(f'{len(self.results)} scanned  •  {c["Keep"]} keep  •  {c["Reject"]} reject')
    def filter(self,state):
        self.active_filter=state;self.rt.delete(*self.rt.get_children())
        for i,r in enumerate(self.results):
            if self.matches(r):self.insert(i)
    def mark(self,state):
        if self.busy:return
        try:
            for key in self.rt.selection():
                r=self.results[int(key)]
                if not r.checkpoint:continue
                old=(r.state,r.reason);r.state=state;r.reason='Manual decision'
                try:save_decision(CACHE,r)
                except Exception:r.state,r.reason=old;raise
        except Exception as e:messagebox.showerror('Decision',str(e))
        finally:self.filter(self.active_filter);self.update_review_summary()
    def preview_selected(self,_=None):
        s=self.rt.selection()
        if s:self.gallery([self.results[int(i)].path for i in s],'Selected images')
    def export(self):
        if not self.results:return
        p=filedialog.asksaveasfilename(defaultextension='.csv',filetypes=[('CSV','*.csv')]);
        if p:
            with open(p,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f);w.writerow(['Keyword','Decision','Score','Path','Reason']);w.writerows((r.keyword,r.state,r.score,str(r.path),r.reason) for r in self.results)
    def apply_results(self):
        if not self.complete:messagebox.showerror('Apply','Complete a scan before applying results.');return
        if not any(r.state=='Keep' for r in self.results):messagebox.showinfo('Output','No kept media to move.');return
        if not self.outputpath:messagebox.showerror('Apply','Select an output folder first.');return
        if pending(DATA/'logs'):messagebox.showerror('Apply','Resume interrupted file operations first.');return
        try:validate_output(self.rootpath,self.outputpath)
        except Exception as e:messagebox.showerror('Output',str(e));return
        counts=Counter(r.state for r in self.results)
        if not messagebox.askyesno('Move kept images?',f'Keep: {counts["Keep"]}; Reject: {counts["Reject"]}\nMove kept images into {self.outputpath} with keyword numbering? Rejected photos remain in source.'):return
        self.run('apply',lambda:apply(self.rootpath,self.results,self.outputpath,DATA/'logs'))
    def undo_batch(self):
        p=filedialog.askopenfilename(initialdir=DATA/'logs',filetypes=[('Batch journal','*.json')]);
        if p and messagebox.askyesno('Undo','Restore paths recorded in this journal?'):self.run('undo',lambda:undo(p))
    def clean(self):
        if not self.rootpath:return
        if pending(DATA/'logs'):messagebox.showerror('Clean','Resume interrupted file operations first.');return
        from core.legacy_renamer import folder_plan,folder_transaction
        try:
            items=folder_plan(self.rootpath)
            if messagebox.askyesno('Clean folders',f'Rename {len(items)} Getty folders? No merges or overwrites. Rescan required.'):self.run('clean',lambda:folder_transaction(items))
        except Exception as e:messagebox.showerror('Clean folders',str(e))
    def legacy(self):
        if self.busy or pending(DATA/'logs'):messagebox.showinfo('Media Renamer','Finish recovery or the current operation first.');return
        self.legacy_process=subprocess.Popen([sys.executable,'-B','-m','core.legacy_renamer'],cwd=str(BASE));self.busy=True
        for b in self.buttons:b.configure(state='disabled')
        self.status.set('Media Renamer open — main workflow temporarily locked.')
        def check():
            if self.legacy_process.poll() is None:self.after(300,check);return
            self.busy=False
            for b in self.buttons:b.configure(state='normal')
            self.invalidate_results();self.rescan()
        self.after(300,check)
    def close(self):
        if self.busy:messagebox.showinfo('Busy','Cancel analysis or wait for file operations to finish.');return
        self.persist();self.destroy()
    def poll(self):
        for _ in range(200):
            try:e=self.events.get_nowait()
            except queue.Empty:break
            if e[0]=='result':
                _,r,n,t=e;self.results.append(r)
                if self.matches(r):self.insert(len(self.results)-1)
                self.update_review_summary();self.progress.configure(maximum=t,value=n);elapsed=time.monotonic()-self.started;rate=n/max(elapsed,.1);self.status.set(f'{n}/{t}  •  '+('Stopping…' if self.stop.is_set() else 'Paused' if not self.pause.is_set() else f'{rate:.1f} images/s  •  ETA ~{int((t-n)/max(rate,.01)/60)} min'));continue
            self.busy=False;self.filter_box.configure(state='readonly');self.search_entry.configure(state='normal')
            for b in self.buttons:b.configure(state='normal')
            self.pause_btn.configure(state='disabled',text='Pause');self.cancel_btn.configure(state='disabled')
            _,kind,value=e
            if e[0]=='error':self.complete=False;self.status.set('Stopped — see error');messagebox.showerror(kind,str(value));continue
            if kind=='inventory':
                groups,n=value;self.groups=[replace(g,keyword=self.overrides.get(str(g.folder),g.keyword)) for g in groups];self.show_groups();self.status.set(f'{len(self.groups)} keyword folders • {sum(len(g.images) for g in self.groups)} images • {n} SVG cleaned • Start / Resume Scan')
            elif kind=='analysis':self.complete=bool(value);counts=Counter(r.state for r in self.results);self.status.set(('Analysis complete' if value else 'Stopped; cached results can be reused')+' • '+', '.join(f'{k}: {v}' for k,v in counts.items())+(f' • {len(self.skipped_groups)} folders skipped' if self.skipped_groups else ''))
            elif kind=='apply':self.complete=False;self.status.set(f'Applied {value[1]} moves. Undo journal: {value[0].name}');messagebox.showinfo('Complete',self.status.get());self.rescan()
            elif kind=='undo':self.complete=False;self.status.set('Undo complete.');self.rescan()
            elif kind in ('clean','recover','import'):
                if self.rootpath:self.rescan()
                else:self.status.set('Operation complete. Select a source folder.')
        self.after(80,self.poll)
if __name__=='__main__':
    bootstrap();App().mainloop()
