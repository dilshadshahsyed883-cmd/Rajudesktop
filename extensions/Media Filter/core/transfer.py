"""Durable, collision-safe file operations. Journal before modifying any source."""
from pathlib import Path
import os, json, shutil, uuid, time, re
from core.library import digest, signature, SKIP
from core.legacy_renamer import name_key, is_link_dir, matching_number


def atomic_json(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.tmp')
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(data,f,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)


def safe_path(p):
    if any(x.is_symlink() or is_link_dir(x) for x in (p,*p.parents) if x.exists() or x.is_symlink()):
        raise ValueError(f'Unsafe linked path: {p}')


def validate_output(root,output):
    root=Path(root).resolve();output=Path(output).resolve();safe_path(output)
    if root.is_relative_to(output) or output.is_relative_to(root/'_rejected'):
        raise ValueError('Choose a separate output folder, not the source root or rejected folder.')
    if output.exists() and not output.is_dir():raise ValueError('Output must be a folder')
    return output


def entry(a,b,sha):
    return {'source':str(a),'target':str(b) if b else None,'sha':sha,'phase':'pending','temp':str(b.parent/('.mbr-'+uuid.uuid4().hex+'.part')) if b else None}


def create_journal(logdir,root,entries,kind):
    path=Path(logdir)/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex+'.json')
    atomic_json(path,{'version':5,'kind':kind,'root':str(root),'status':'running','entries':entries});return path


def pending(logdir):
    found=[]
    for p in sorted(Path(logdir).glob('*.json')):
        data=json.loads(p.read_text(encoding='utf-8'))
        if data.get('version')==5 and data.get('status')=='running':found.append(p)
    return found


def check(p,sha):
    safe_path(p)
    if not p.is_file() or digest(p)!=sha:raise ValueError(f'Missing or changed file: {p}')


def execute(path):
    path=Path(path);data=json.loads(path.read_text(encoding='utf-8'))
    def save():atomic_json(path,data)
    for e in data['entries']:
        if e['phase']=='done':continue
        a=Path(e['source']);b=Path(e['target']) if e['target'] else None;sha=e['sha'];safe_path(a)
        if b is None:
            if a.exists():check(a,sha);a.unlink()
            e['phase']='done';save();continue
        safe_path(b);b.parent.mkdir(parents=True,exist_ok=True);temp=Path(e['temp']);safe_path(temp)
        if e['phase']=='pending':
            check(a,sha)
            if b.exists() or b.is_symlink():raise FileExistsError(b)
            # A private temporary copy is retained until publication is journaled.
            if temp.exists():temp.unlink()
            with a.open('rb') as src,temp.open('xb') as dst:
                shutil.copyfileobj(src,dst,1024*1024);dst.flush();os.fsync(dst.fileno())
            check(temp,sha);shutil.copystat(a,temp)
            e['phase']='prepared';save()
        if e['phase']=='prepared':
            check(temp,sha)
            if b.exists():
                if not os.path.samefile(temp,b):raise FileExistsError(b)
            else:
                # Exclusive publish; Windows NTFS supports hardlinks. For FAT/exFAT,
                # Windows rename is exclusive and its crash window is recoverable.
                try:os.link(temp,b)
                except OSError:
                    if os.name!='nt':raise
                    e['phase']='rename_prepared';save()
                    os.rename(temp,b)
            e['phase']='published';save()
        if e['phase']=='rename_prepared':
            if temp.exists():
                check(temp,sha)
                if b.exists():raise FileExistsError(b)
                os.rename(temp,b)
            check(b,sha);e['phase']='published';save()
        if e['phase']=='published':
            check(b,sha)
            if a.exists():check(a,sha);a.unlink()
            if temp.exists():temp.unlink()
            e['phase']='done';save()
    data['status']='complete';save();return path,len(data['entries'])


def apply(root,results,output,logdir):
    root=Path(root).resolve();out=validate_output(root,output);out.mkdir(parents=True,exist_ok=True)
    used={name_key(p.name) for p in out.iterdir()};numbers={};entries=[]
    for r in results:
        if r.state!='Keep':continue
        a=r.path;safe_path(a)
        if not a.resolve().is_relative_to(root) or a.resolve().is_relative_to(out) or signature(a)!=r.signature:raise ValueError(f'Image changed since scan: {a}')
        k=name_key(r.keyword)
        if k not in numbers:numbers[k]={n for p in out.iterdir() if (n:=matching_number(p,r.keyword)) is not None}
        n=1
        while n in numbers[k] or name_key(f'{r.keyword} {n}{a.suffix.lower()}') in used:n+=1
        b=out/f'{r.keyword} {n}{a.suffix.lower()}';used.add(name_key(b.name));numbers[k].add(n);entries.append(entry(a,b,r.signature[2]))
    return execute(create_journal(logdir,root,entries,'output'))


def cleanup_svg(root,output,action,logdir):
    root=Path(root).resolve();out=Path(output).resolve() if output else None;entries=[];reserved=set()
    if action not in ('Move to _rejected','Delete'):raise ValueError('Invalid SVG action')
    for base,dirs,files in os.walk(root,followlinks=False):
        base=Path(base);dirs[:]=[d for d in dirs if d.casefold() not in SKIP and not is_link_dir(base/d) and not (out and (base/d).resolve().is_relative_to(out))]
        for name in files:
            a=base/name
            if a.suffix.lower()!='.svg' or a.is_symlink() or not a.is_file():continue
            safe_path(a);b=None
            if action=='Move to _rejected':
                b=root/'_rejected'/'svg'/a.relative_to(root);i=1
                while b.exists() or name_key(str(b)) in reserved:
                    b=b.with_name(f'{a.stem} ({i}){a.suffix}');i+=1
                reserved.add(name_key(str(b)))
            entries.append(entry(a,b,digest(a)))
    if entries:execute(create_journal(logdir,root,entries,'svg'))
    return len(entries)


def undo(path):
    path=Path(path);data=json.loads(path.read_text(encoding='utf-8'))
    if data.get('version')!=5 or data['status']!='complete':raise ValueError('Choose a completed V5 journal')
    if data['kind']=='undo' or any(not e['target'] for e in data['entries']):raise ValueError('Permanent deletion or undo cannot be undone')
    entries=[]
    for e in reversed(data['entries']):
        a=Path(e['target']);b=Path(e['source']);check(a,e['sha'])
        if b.exists():raise FileExistsError(b)
        entries.append(entry(a,b,e['sha']))
    return execute(create_journal(path.parent,data['root'],entries,'undo'))
