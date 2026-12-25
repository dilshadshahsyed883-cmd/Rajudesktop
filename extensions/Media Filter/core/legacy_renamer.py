"""Standalone Windows-friendly media batch renamer. Python 3.10+; standard library only."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import queue
import uuid
import unicodedata
from pathlib import Path
from dataclasses import dataclass
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

IMAGES = {'.jpg','.jpeg','.png','.webp','.bmp','.gif','.tif','.tiff','.heic','.heif','.avif'}
VIDEOS = {'.mp4','.m4v','.mov','.mkv','.webm','.avi'}
RESERVED = {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}


def key(p: Path) -> str:
    return unicodedata.normalize('NFC', str(p.resolve())).casefold()


def natural(p: Path):
    return tuple((0,int(x)) if x.isdigit() else (1,x.casefold()) for x in re.split(r'(\d+)',p.name)), str(p).casefold(), str(p)


def allowed(kind):
    return IMAGES if kind == 'Images only' else VIDEOS if kind == 'Videos only' else IMAGES | VIDEOS


def collect(folder, files, recursive, kind, exclude=None):
    ext = allowed(kind)
    candidates = list(files)
    if folder:
        base = Path(folder)
        if not base.is_dir():
            raise ValueError('Source folder does not exist.')
        candidates.extend(base.rglob('*') if recursive else base.iterdir())
    found = {}
    excluded = Path(exclude).resolve() if exclude else None
    for p in candidates:
        p = Path(p)
        if not p.is_file() or p.is_symlink() or p.suffix.lower() not in ext:
            continue
        p = p.resolve()
        if excluded and p.is_relative_to(excluded):
            continue
        found[key(p)] = p
    return sorted(found.values(), key=natural)


@dataclass(frozen=True)
class Item:
    source: Path
    target: Path


def name_key(name):
    return unicodedata.normalize('NFC', name).casefold()


def matching_number(path, keyword, separator=' '):
    prefix = name_key(keyword + separator)
    stem = name_key(path.stem)
    digits = stem[len(prefix):] if stem.startswith(prefix) else ''
    return int(digits) if digits.isdecimal() else None


def plan(sources, prefix, start, copy, output=None):
    prefix = prefix.strip()
    if (not prefix or len(prefix) > 100 or re.search(r'[<>:"/\\|?*\x00-\x1f]', prefix)
            or prefix.endswith('.') or prefix.upper() in RESERVED):
        raise ValueError('Enter a valid Windows filename keyword (up to 100 characters).')
    if type(start) is not int or start < 1:
        raise ValueError('Start number must be a positive whole number.')
    if not sources:
        raise ValueError('No supported media selected.')
    if copy and not output:
        raise ValueError('Choose an output folder for copies.')
    dest = Path(output).expanduser().resolve() if copy else None
    if dest and dest.exists() and not dest.is_dir():
        raise ValueError('Output path is not a folder.')
    validated, seen = [], set()
    for source in sources:
        p = Path(source).expanduser()
        if not p.is_file() or p.is_symlink() or p.suffix.lower() not in IMAGES | VIDEOS:
            raise ValueError(f'Unsupported or missing media: {p}')
        p = p.resolve()
        if key(p) in seen:
            raise ValueError(f'Media selected twice: {p}')
        seen.add(key(p)); validated.append(p)
    # Each destination directory has its own shared space-separated media sequence.
    # Image-style allocation skips occupied numbers; video collisions advance
    # past the highest occupied number, as in the cutter publisher.
    states, items, targets = {}, [], set()
    for p in validated:
        parent = dest if copy else p.parent
        if parent not in states:
            entries = list(parent.iterdir()) if parent.is_dir() else []
            used = {n for e in entries if e.suffix.lower() in IMAGES | VIDEOS
                    and (n := matching_number(e, prefix)) is not None}
            states[parent] = [used, {name_key(e.name) for e in entries}, start]
        used, names, number = states[parent]
        original_number = matching_number(p, prefix)
        # Keep correctly numbered originals, including legacy underscore clips.
        if not copy and p.suffix.lower() in VIDEOS and original_number is None:
            original_number = matching_number(p, prefix, '_')
        if not copy and original_number is not None and original_number >= 1:
            target = p
        else:
            if p.suffix.lower() in VIDEOS and number in used:
                number = max(used | {number}) + 1
            while number in used or name_key(f'{prefix} {number}{p.suffix}') in names:
                number += 1
            target = parent / f'{prefix} {number}{p.suffix}'
            used.add(number); names.add(name_key(target.name)); states[parent][2] = number + 1
        if len(target.name) > 240:
            raise ValueError('Resulting filename too long.')
        if key(target) in targets:
            raise ValueError(f'Duplicate output: {target}')
        targets.add(key(target)); items.append(Item(p, target))
    return items


GETTY_FOLDER = re.compile(r"^(?:[\d,]+\s+)?(.+?)\s+(?:Photos and High-Res Pictures|Stock Photos(?:, Pictures & Royalty-Free Images)?)\s*[-–—]\s*Getty Images$", re.I)


def getty_keyword(name):
    match = GETTY_FOLDER.fullmatch(name.strip())
    return match.group(1).strip() if match else None


def is_link_dir(p):
    # Windows junctions/reparse points must not be traversed.
    try:
        return p.is_symlink() or bool(getattr(p.lstat(), 'st_file_attributes', 0) & 0x400)
    except OSError:
        return True


def safe_keyword(name):
    name = name.strip()
    if (not name or len(name) > 100 or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or name.endswith('.') or name.split('.')[0].upper() in RESERVED):
        raise ValueError(f'Invalid person folder name: {name}')
    return name


def person_plan(folder, start, copy, output, kind, recursive):
    if not folder or not Path(folder).is_dir():
        raise ValueError('Choose the parent folder containing the person folders.')
    base = Path(folder).resolve()
    dest = Path(output).resolve() if copy and output else None
    if copy and (not dest or dest == base or base.is_relative_to(dest)):
        raise ValueError('Choose a separate output folder (not the source folder or its parent).')
    if dest and dest.exists() and not dest.is_dir():
        raise ValueError('Output path is not a folder.')
    groups = {}
    for child in sorted(base.iterdir(), key=natural):
        if not child.is_dir() or is_link_dir(child) or child.name.casefold() in {'used', 'renamed media', 'projects'}:
            continue
        if dest and (child == dest or child.is_relative_to(dest)):
            continue
        keyword = safe_keyword(getty_keyword(child.name) or child.name)
        sources = []
        for root, dirs, files in os.walk(child, followlinks=False):
            root = Path(root)
            dirs[:] = [d for d in dirs if not is_link_dir(root/d) and d.casefold() != 'used' and not (dest and (root/d).resolve().is_relative_to(dest))] if recursive else []
            for f in files:
                candidate = root/f
                if candidate.suffix.lower() in allowed(kind) and candidate.is_file() and not candidate.is_symlink():
                    sources.append(candidate.resolve())
        if sources:
            k = name_key(keyword)
            if k not in groups: groups[k] = (keyword, [])
            groups[k][1].extend(sources)
    result=[]
    for keyword,sources in groups.values():
        target_folder = dest/keyword if dest else None
        if target_folder and target_folder.exists() and (is_link_dir(target_folder) or not target_folder.is_dir()):
            raise ValueError(f'Unsafe output folder: {target_folder}')
        result.extend(plan(sorted(sources,key=natural),keyword,start,copy,target_folder))
    if not result: raise ValueError('No supported media found in person subfolders.')
    return result


def folder_plan(folder):
    if not folder or not Path(folder).is_dir():
        raise ValueError('Choose the parent folder containing Getty folders.')
    base=Path(folder).resolve(); names={name_key(p.name) for p in base.iterdir()}; targets=set(); items=[]
    for child in sorted(base.iterdir(),key=natural):
        if not child.is_dir() or is_link_dir(child): continue
        keyword=getty_keyword(child.name)
        if not keyword: continue
        keyword=safe_keyword(keyword); k=name_key(keyword)
        if k in names or k in targets:
            raise ValueError(f'Folder already exists or duplicate person: {keyword}. Nothing renamed.')
        targets.add(k); items.append(Item(child,base/keyword))
    if not items: raise ValueError('No Getty-style folder names found.')
    return items


def folder_transaction(items, progress=lambda n: None):
    # No merges/overwrites. Roll back completed folder renames on failure.
    for it in items:
        if not it.source.is_dir() or is_link_dir(it.source): raise ValueError(f'Unsafe or missing folder: {it.source}')
        if os.path.lexists(it.target): raise FileExistsError(it.target)
    done=[]
    try:
        for i,it in enumerate(items,1):
            move(it.source,it.target); done.append(it); progress(i)
    except Exception as exc:
        failures=[]
        for it in reversed(done):
            try: move(it.target,it.source)
            except Exception as err: failures.append(str(err))
        if failures: raise RuntimeError(f'{exc}\nFolder rollback incomplete: '+ '; '.join(failures)) from exc
        raise
    return [(it,fingerprint(it.target)) for it in done]


def fingerprint(p):
    s = p.stat()
    return (s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino)


def move(src, dst):
    if os.path.lexists(dst):
        raise FileExistsError(f'Target already exists: {dst}')
    src.rename(dst)


def rename_transaction(items, progress=lambda n: None):
    # Stage all sources first so overlapping name sequences are safe.
    active = [it for it in items if str(it.source) != str(it.target)]
    for it in active:
        if not it.source.is_file() or it.source.is_symlink():
            raise FileNotFoundError(it.source)
    active_keys = {key(it.source) for it in active}
    for it in active:
        if os.path.lexists(it.target) and key(it.target) not in active_keys:
            raise FileExistsError(it.target)
    staged, placed = [], []
    try:
        for it in active:
            tmp = it.source.parent / f'.media-renamer-{uuid.uuid4().hex}.tmp'
            move(it.source,tmp)
            staged.append((it,tmp))
        for i,(it,tmp) in enumerate(staged,1):
            move(tmp,it.target)
            placed.append((it,tmp))
            progress(i)
    except Exception as exc:
        failures = []
        for it,tmp in reversed(placed):
            try: move(it.target,tmp)
            except Exception as e: failures.append(str(e))
        for it,tmp in reversed(staged):
            if tmp.exists():
                try: move(tmp,it.source)
                except Exception as e: failures.append(f'{tmp} -> {it.source}: {e}')
        if failures:
            raise RuntimeError(f'{exc}\nRollback incomplete. Recovery paths:\n'+'\n'.join(failures)) from exc
        raise
    return [(it, fingerprint(it.target)) for it in active]


def copy_transaction(items, progress=lambda n: None):
    for it in items:
        if not it.source.is_file() or it.source.is_symlink():
            raise FileNotFoundError(it.source)
        if os.path.lexists(it.target):
            raise FileExistsError(it.target)
    created = []
    try:
        for i,it in enumerate(items,1):
            it.target.parent.mkdir(parents=True,exist_ok=True)
            with it.source.open('rb') as src, it.target.open('xb') as dst:
                created.append(it.target)
                shutil.copyfileobj(src,dst,1024*1024)
            shutil.copystat(it.source,it.target)
            progress(i)
    except Exception as exc:
        failures=[]
        for p in reversed(created):
            try: p.unlink()
            except OSError as e: failures.append(f'{p}: {e}')
        if failures:
            raise RuntimeError(f'{exc}\nCopy cleanup incomplete:\n'+'\n'.join(failures)) from exc
        raise
    return [(it,fingerprint(it.target)) for it in items]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Media Batch Renamer V4 — Rename Only')
        self.geometry('1050x680'); self.minsize(780,530)
        self.folder=tk.StringVar(); self.output=tk.StringVar(); self.prefix=tk.StringVar(value='Media')
        self.start=tk.StringVar(value='1'); self.kind=tk.StringVar(value='Images + videos')
        self.recursive=tk.BooleanVar(value=False); self.mode=tk.StringVar(value='copy'); self.auto_person=tk.BooleanVar(value=False)
        self.status=tk.StringVar(value='Ready'); self.files=[]; self.last=None; self.busy=False
        self.events=queue.Queue(); self.controls=[]; self.preview_items=[]
        self.build(); self.after(80,self.poll); self.protocol('WM_DELETE_WINDOW',self.close)
        for var in (self.folder,self.output,self.prefix,self.start,self.kind,self.recursive,self.mode,self.auto_person):
            var.trace_add('write',self.invalidate)

    def build(self):
        banner=tk.Frame(self,bg='#142337'); banner.pack(fill='x')
        tk.Label(banner,text='MEDIA BATCH RENAMER',bg='#142337',fg='white',font=('Segoe UI',19,'bold')).pack(anchor='w',padx=22,pady=(14,2))
        tk.Label(banner,text='Images and videos • Natural ordering • Local processing',bg='#142337',fg='#c8d5e7',font=('Segoe UI',10)).pack(anchor='w',padx=22,pady=(0,14))
        body=ttk.Frame(self,padding=16); body.pack(fill='both',expand=True); body.columnconfigure(0,weight=1); body.rowconfigure(3,weight=1)
        src=ttk.LabelFrame(body,text='1. Choose folder or individual media',padding=10); src.grid(row=0,column=0,sticky='ew',pady=(0,9)); src.columnconfigure(0,weight=1)
        self.entry(src,self.folder,0,0,sticky='ew'); self.btn(src,'Choose Folder',self.choose_folder,0,1)
        opts=ttk.Frame(src); opts.grid(row=1,column=0,columnspan=2,sticky='ew',pady=(8,0))
        self.btn(opts,'Add Files',self.add_files,0,0); self.btn(opts,'Clear Files',self.clear_files,0,1)
        c=ttk.Checkbutton(opts,text='Include subfolders',variable=self.recursive); c.grid(row=0,column=2,padx=10); self.controls.append(c)
        combo=ttk.Combobox(opts,textvariable=self.kind,values=('Images + videos','Images only','Videos only'),state='readonly',width=17); combo.grid(row=0,column=3,padx=8); self.controls.append(combo)
        self.selected=ttk.Label(opts,text='0 individually selected'); self.selected.grid(row=0,column=4,padx=6)
        settings=ttk.LabelFrame(body,text='2. Keyword, numbering and output',padding=10); settings.grid(row=1,column=0,sticky='ew',pady=(0,9)); settings.columnconfigure(0,weight=1)
        fields=ttk.Frame(settings); fields.grid(row=0,column=0,columnspan=2,sticky='w')
        ttk.Label(fields,text='Keyword').grid(row=0,column=0); self.prefix_entry=self.entry(fields,self.prefix,0,1,width=24)
        ttk.Label(fields,text='Start at').grid(row=0,column=2,padx=(16,0)); self.entry(fields,self.start,0,3,width=8)
        ttk.Label(fields,text='Example: Media 1.jpg / Media 2.mp4').grid(row=0,column=4,padx=15)
        modes=ttk.Frame(settings); modes.grid(row=1,column=0,columnspan=2,sticky='w',pady=7)
        for i,(label,value) in enumerate((('Make renamed copies (safe)','copy'),('Rename originals (undo available)','rename'))):
            r=ttk.Radiobutton(modes,text=label,variable=self.mode,value=value); r.grid(row=0,column=i,padx=(0,16)); self.controls.append(r)
        auto=ttk.Checkbutton(settings,text='Auto person keyword from subfolder names (Getty / clean names)',variable=self.auto_person); auto.grid(row=3,column=0,sticky='w',pady=(6,0)); self.controls.append(auto)
        self.btn(settings,'Clean Getty Folder Names',self.clean_folders,3,1)
        self.out_entry=self.entry(settings,self.output,2,0,sticky='ew'); self.out_button=self.btn(settings,'Change Folder',self.choose_output,2,1)
        toolbar=ttk.Frame(body); toolbar.grid(row=2,column=0,sticky='ew',pady=(0,8)); toolbar.columnconfigure(3,weight=1)
        self.btn(toolbar,'Preview Names',self.preview,0,0); self.btn(toolbar,'Rename Media',self.execute,0,1); self.undo_btn=self.btn(toolbar,'Undo Last Rename',self.undo,0,2); self.undo_btn.configure(state='disabled'); self.btn(toolbar,'Open Output',self.open_output,0,4)
        pane=ttk.Frame(body); pane.grid(row=3,column=0,sticky='nsew'); pane.rowconfigure(0,weight=1); pane.columnconfigure(0,weight=1)
        self.tree=ttk.Treeview(pane,columns=('type','source','target'),show='headings'); self.tree.grid(row=0,column=0,sticky='nsew')
        for col,label,width in [('type','Type',75),('source','Original media',420),('target','Output media',420)]: self.tree.heading(col,text=label); self.tree.column(col,width=width,stretch=(col!='type'))
        sc=ttk.Scrollbar(pane,orient='vertical',command=self.tree.yview); sc.grid(row=0,column=1,sticky='ns'); self.tree.configure(yscrollcommand=sc.set)
        h=ttk.Scrollbar(pane,orient='horizontal',command=self.tree.xview); h.grid(row=1,column=0,sticky='ew'); self.tree.configure(xscrollcommand=h.set)
        self.bar=ttk.Progressbar(body,mode='determinate'); self.bar.grid(row=4,column=0,sticky='ew',pady=(10,3)); ttk.Label(body,textvariable=self.status).grid(row=5,column=0,sticky='w')

    def entry(self,parent,var,row,col,**kwargs):
        sticky=kwargs.pop('sticky','w'); w=ttk.Entry(parent,textvariable=var,**kwargs); w.grid(row=row,column=col,sticky=sticky,padx=(0,6)); self.controls.append(w); return w
    def btn(self,parent,label,cmd,row,col):
        w=ttk.Button(parent,text=label,command=cmd); w.grid(row=row,column=col,padx=(0,6)); self.controls.append(w); return w
    def invalidate(self,*_):
        if self.busy: return
        self.preview_items=[]; self.tree.delete(*self.tree.get_children()); self.status.set('Ready — preview names before processing')
        state='normal' if self.mode.get()=='copy' else 'disabled'
        self.out_entry.configure(state=state); self.out_button.configure(state=state); self.prefix_entry.configure(state='disabled' if self.auto_person.get() else 'normal')
    def choose_folder(self):
        p=filedialog.askdirectory(title='Choose source folder')
        if p:
            self.folder.set(p)
            if not self.output.get(): self.output.set(str(Path(p)/'Renamed Media'))
    def choose_output(self):
        p=filedialog.askdirectory(title='Choose output folder')
        if p: self.output.set(p)
    def add_files(self):
        patterns=' '.join('*'+s for s in sorted(IMAGES|VIDEOS))
        paths=filedialog.askopenfilenames(title='Choose media',filetypes=[('Supported media',patterns),('All files','*.*')])
        if paths:
            self.files=list(dict.fromkeys(self.files+[Path(p) for p in paths])); self.selected.configure(text=f'{len(self.files)} individually selected')
            if not self.output.get(): self.output.set(str(Path(paths[0]).parent/'Renamed Media'))
            self.invalidate()
    def clear_files(self):
        self.files=[]; self.selected.configure(text='0 individually selected'); self.invalidate()
    def get_plan(self):
        copy=self.mode.get()=='copy'; out=self.output.get().strip(); folder=self.folder.get().strip()
        exclude=None
        if copy and out and folder:
            base=Path(folder).resolve(); dest=Path(out).resolve()
            if dest!=base and dest.is_relative_to(base): exclude=dest
        try: start=int(self.start.get())
        except ValueError: raise ValueError('Start at must be a whole number.')
        if self.auto_person.get():
            if self.files: raise ValueError('Clear individually selected files in auto person mode.')
            return person_plan(folder,start,copy,out,self.kind.get(),self.recursive.get())
        sources=collect(folder,self.files,self.recursive.get(),self.kind.get(),exclude)
        return plan(sources,self.prefix.get(),start,copy,out)
    def preview(self):
        try:
            items=self.get_plan(); self.preview_items=items
            self.tree.delete(*self.tree.get_children())
            for it in items: self.tree.insert('','end',values=('Image' if it.source.suffix.lower() in IMAGES else 'Video',str(it.source),str(it.target)))
            images=sum(it.source.suffix.lower() in IMAGES for it in items)
            self.status.set(f'{len(items)} media files • {images} images • {len(items)-images} videos')
            return items
        except Exception as e:
            self.preview_items=[]; self.tree.delete(*self.tree.get_children()); messagebox.showerror('Cannot preview',str(e)); return None
    def execute(self):
        items=self.preview()
        if not items: return
        copy=self.mode.get()=='copy'
        if not copy and not messagebox.askyesno('Rename originals?',f'Rename {len(items)} original files in place?\nUndo is available for the last batch during this session.'): return
        self.run_worker('copy' if copy else 'rename',items)
    def clean_folders(self):
        try:
            items=folder_plan(self.folder.get().strip())
            self.tree.delete(*self.tree.get_children())
            for it in items: self.tree.insert('','end',values=('Folder',str(it.source),str(it.target)))
            self.status.set(f'{len(items)} Getty folders ready to clean')
            if not messagebox.askyesno('Clean Getty folders?',f'Rename {len(items)} folders in place to person names?\nFiles stay inside them. No merges or overwrites.\nThis becomes the latest undoable batch.'): return
            self.run_worker('folders',items)
        except Exception as e: messagebox.showerror('Cannot clean folders',str(e))
    def run_worker(self,mode,items):
        self.busy=True
        for c in self.controls: c.configure(state='disabled')
        self.bar.configure(maximum=max(1,len(items)),value=0); self.status.set('Processing…')
        def work():
            try:
                fn=copy_transaction if mode=='copy' else folder_transaction if mode=='folders' else rename_transaction
                record=fn(items,lambda n:self.events.put(('progress',n)))
                self.events.put(('done',mode,record))
            except Exception as e: self.events.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def undo(self):
        if not self.last: return
        try:
            mode,record=self.last
            for it,mark in record:
                if not (it.target.is_dir() if mode=='folders' else it.target.is_file()) or fingerprint(it.target)!=mark: raise ValueError(f'File changed or missing; undo stopped:\n{it.target}')
            if not messagebox.askyesno('Undo last batch?',f'{"Remove only the generated copies" if mode=="copy" else "Restore original filenames"} for {len(record)} files?'): return
            self.busy=True
            for c in self.controls: c.configure(state='disabled')
            self.bar.configure(maximum=max(1,len(record)),value=0); self.status.set('Undoing…')
            def work():
                try:
                    if mode=='copy':
                        # Move copies aside first, then delete. Originals are never touched.
                        staged=[]
                        try:
                            for it,mark in record:
                                if fingerprint(it.target)!=mark: raise ValueError(f'File changed: {it.target}')
                                tmp=it.target.parent/f'.media-renamer-undo-{uuid.uuid4().hex}.tmp'; move(it.target,tmp); staged.append((it.target,tmp))
                        except Exception:
                            for old,tmp in reversed(staged): move(tmp,old)
                            raise
                        for i,(old,tmp) in enumerate(staged,1): tmp.unlink(); self.events.put(('progress',i))
                    else:
                        fn=folder_transaction if mode=='folders' else rename_transaction
                        fn([Item(it.target,it.source) for it,_ in record],lambda n:self.events.put(('progress',n)))
                    self.events.put(('done','undo',[]))
                except Exception as e: self.events.put(('error',str(e)))
            threading.Thread(target=work,daemon=True).start()
        except Exception as e: messagebox.showerror('Undo unavailable',str(e))
    def poll(self):
        while True:
            try: ev=self.events.get_nowait()
            except queue.Empty: break
            if ev[0]=='progress': self.bar.configure(value=ev[1]); self.status.set(f'Processed {ev[1]} files…'); continue
            self.busy=False
            for c in self.controls: c.configure(state='readonly' if isinstance(c,ttk.Combobox) else 'normal')
            if self.mode.get()=='rename': self.out_entry.configure(state='disabled'); self.out_button.configure(state='disabled')
            self.prefix_entry.configure(state='disabled' if self.auto_person.get() else 'normal')
            if ev[0]=='done':
                _,mode,record=ev
                if mode=='undo':
                    self.last=None; self.tree.delete(*self.tree.get_children()); self.status.set('Undo complete')
                else:
                    self.last=(mode,record) if record else self.last
                    self.status.set(f'Complete — {len(record)} {"folders" if mode=="folders" else "files"} {"copied" if mode=="copy" else "renamed"}')
                self.bar.configure(value=self.bar['maximum'])
            else:
                self.status.set('Operation stopped'); messagebox.showerror('Operation failed',ev[1])
            self.undo_btn.configure(state='normal' if self.last else 'disabled')
        self.after(80,self.poll)
    def open_output(self):
        p=self.output.get().strip() if self.mode.get()=='copy' else self.folder.get().strip() or (str(self.files[0].parent) if self.files else '')
        if not p or not Path(p).is_dir(): messagebox.showinfo('Output','No existing output folder selected.'); return
        try:
            if os.name=='nt': os.startfile(p)
            elif sys.platform=='darwin': subprocess.Popen(['open',p])
            else: subprocess.Popen(['xdg-open',p])
        except OSError as e: messagebox.showerror('Open folder',str(e))
    def close(self):
        if self.busy: messagebox.showinfo('Processing','Please finish the current file operation before closing.'); return
        self.destroy()


if __name__=='__main__':
    App().mainloop()
