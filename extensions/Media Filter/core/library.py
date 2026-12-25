from __future__ import annotations
from pathlib import Path
from dataclasses import dataclass
import os, re, json, hashlib, shutil, uuid, time, sqlite3
from core.legacy_renamer import getty_keyword, safe_keyword, is_link_dir, plan, name_key
IMAGES={'.jpg','.jpeg','.png','.webp','.bmp','.gif','.tif','.tiff','.heic','.heif','.avif'}
SKIP={'used','projects','renamed media','_rejected','_review','references','cache','logs','models','core'}
@dataclass(frozen=True)
class Group:
    keyword:str
    folder:Path
    images:tuple
    skipped:int

def scan(root,output=None):
    root=Path(root).resolve(); result=[]; output=Path(output).resolve() if output else None
    if not root.is_dir():raise ValueError('Select an existing main folder')
    for child in sorted(root.iterdir(),key=lambda p:p.name.casefold()):
        if not child.is_dir() or is_link_dir(child) or child.name.casefold() in SKIP or (output and child.resolve().is_relative_to(output)):continue
        keyword=safe_keyword(getty_keyword(child.name) or child.name); files=[]; skipped=0
        for base,dirs,names in os.walk(child,followlinks=False):
            base=Path(base); dirs[:]=[d for d in dirs if d.casefold() not in SKIP and not is_link_dir(base/d) and not (output and (base/d).resolve().is_relative_to(output))]
            for name in sorted(names,key=str.casefold):
                p=base/name
                if p.is_symlink() or not p.is_file():continue
                if p.suffix.lower() in IMAGES:files.append(p)
                else:skipped+=1
        if files:result.append(Group(keyword,child,tuple(files),skipped))
    return result

def digest(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def signature(p):
    s=p.stat();return (s.st_size,s.st_mtime_ns,digest(p))
def safe_id(keyword):return hashlib.sha256(name_key(keyword).encode()).hexdigest()[:24]
class References:
    def __init__(self,base):self.base=Path(base);self.base.mkdir(exist_ok=True,parents=True)
    def directory(self,k):return self.base/safe_id(k)
    def files(self,k):
        d=self.directory(k);return sorted(p for p in d.glob('*') if p.is_file() and p.suffix.lower() in IMAGES)
    def add(self,k,source):
        p=Path(source)
        if p.suffix.lower() not in IMAGES:raise ValueError('Unsupported reference image format')
        # Decode check only; reference suitability is assessed when scanning.
        from PIL import Image, ImageOps
        try:
            import pillow_heif; pillow_heif.register_heif_opener()
        except ImportError:pass
        with Image.open(p) as im:im.load()
        d=self.directory(k);d.mkdir(exist_ok=True); dest=d/(digest(p)+p.suffix.lower())
        if not dest.exists():shutil.copy2(p,dest)
        (d/'keyword.txt').write_text(k,encoding='utf-8');return dest
    def clear(self,k):
        for p in self.files(k):p.unlink()
    def fingerprint(self,k):return hashlib.sha256(''.join(sorted(digest(p) for p in self.files(k))).encode()).hexdigest()

def decode(p):
    from PIL import Image, ImageOps
    import numpy as np
    try:
        import pillow_heif; pillow_heif.register_heif_opener()
    except ImportError:pass
    with Image.open(p) as im:
        im=ImageOps.exif_transpose(im); im.thumbnail((2400,2400)); return np.asarray(im.convert('RGB'))[:,:,::-1].copy()

@dataclass
class Result:
    keyword:str
    path:Path
    signature:tuple
    state:str
    score:float|None
    reason:str=''
    checkpoint:str=''

def classify(score,faces,threshold=.40):
    return 'Keep' if faces and score is not None and score>=threshold else 'Reject'

def connect(path):
    db=sqlite3.connect(path,timeout=30)
    db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA synchronous=FULL')
    db.execute('CREATE TABLE IF NOT EXISTS scores (k TEXT PRIMARY KEY, score REAL, faces INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS decisions (k TEXT PRIMARY KEY, state TEXT, reason TEXT)')
    return db

def decision_key(p,keyword,sig,ref_fp,threshold,size):
    return hashlib.sha256(json.dumps([str(p),keyword,sig,ref_fp,threshold,size]).encode()).hexdigest()

def save_decision(cache_file,r):
    if not r.checkpoint:return
    with connect(cache_file) as db:
        db.execute('INSERT OR REPLACE INTO decisions VALUES(?,?,?)',(r.checkpoint,r.state,r.reason))

def analyze(groups,refs,model_dir,cache_file,threshold,size,wait,emit):
    import numpy as np
    engine=None;total=sum(len(g.images) for g in groups);done=0
    def get_engine():
        nonlocal engine
        if engine is None:
            from core.engine import Engine
            try:engine=Engine(model_dir,size)
            except Exception as e:raise RuntimeError(f'AI engine setup failed: {e}') from e
        return engine
    with connect(cache_file) as db:
        for g in groups:
            if not wait():return False
            ref_files=refs.files(g.keyword);mat=None
            if not ref_files:raise ValueError(f'{g.keyword}: add a reference first')
            ref_fp=refs.fingerprint(g.keyword)
            for p in g.images:
                if not wait():return False
                sig=(); ck=''
                try:
                    sig=signature(p);ck=decision_key(p,g.keyword,sig,ref_fp,threshold,size)
                    k=hashlib.sha256(f'v4-1:{size}:{ref_fp}:{sig[2]}'.encode()).hexdigest()
                    cached=db.execute('SELECT score,faces FROM scores WHERE k=?',(k,)).fetchone()
                    if cached is None:
                        if mat is None:
                            embeddings=[]
                            for ref in ref_files:
                                try:faces=get_engine().get(decode(ref))
                                except Exception as e:raise RuntimeError(f'{g.keyword}: reference validation failed: {e}') from e
                                if len(faces)!=1:raise RuntimeError(f'{g.keyword}: reference {ref.name} needs exactly one clear face.')
                                embeddings.append(faces[0])
                            mat=np.stack(embeddings)
                        faces=get_engine().get(decode(p));count=len(faces);score=float(max((mat @ f).max() for f in faces)) if count else None
                        db.execute('INSERT OR REPLACE INTO scores VALUES(?,?,?)',(k,score,count))
                    else:score,count=cached
                    saved=db.execute('SELECT state,reason FROM decisions WHERE k=?',(ck,)).fetchone()
                    state,reason=saved or (classify(score,count,threshold),'No usable face' if not count else '')
                    db.execute('INSERT OR REPLACE INTO decisions VALUES(?,?,?)',(ck,state,reason));db.commit()
                    result=Result(g.keyword,p,sig,state,score,reason,ck)
                except RuntimeError:
                    raise
                except Exception as e:
                    result=Result(g.keyword,p,(), 'Reject',None,'Analysis error — '+str(e))
                done+=1;emit(result,done,total)
    return True
