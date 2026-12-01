"""Media Batch Renamer V2 logic adapted for the manager notebook."""
from __future__ import annotations
import os, re, shutil, unicodedata, uuid
from dataclasses import dataclass
from pathlib import Path

IMAGES = {'.jpg','.jpeg','.png','.webp','.bmp','.gif','.tif','.tiff','.heic','.heif','.avif','.jfif','.dng','.raw','.cr2','.cr3','.nef','.arw','.svg'}
VIDEOS = {'.mp4','.mov','.mkv','.avi','.webm','.m4v','.wmv','.flv','.mpeg','.mpg','.mts','.m2ts','.ts','.3gp','.3g2','.vob','.mxf','.ogv'}
RESERVED = {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}

def name_key(s):
    return unicodedata.normalize('NFC',s).casefold()

def key(p):
    return name_key(str(p.resolve()))

def natural(p):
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

def matching_number(path, keyword, separator=' '):
    prefix = name_key(keyword + separator)
    stem = name_key(path.stem)
    digits = stem[len(prefix):] if stem.startswith(prefix) else ''
    return int(digits) if digits.isdecimal() else None

def plan(sources, prefix, start, copy, output=None):
    prefix = prefix.strip()
    if (not prefix or len(prefix)>100 or re.search(r'[<>:"/\\|?*\x00-\x1f]',prefix)
            or prefix.endswith('.') or prefix.split('.')[0].upper() in RESERVED):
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
    states, items, targets = {}, [], set()
    for p in validated:
        parent = dest if copy else p.parent
        if parent not in states:
            entries = list(parent.iterdir()) if parent.is_dir() else []
            used = {n for e in entries if e.suffix.lower() in IMAGES | VIDEOS
                    and (n := matching_number(e,prefix)) is not None}
            states[parent] = [used,{name_key(e.name) for e in entries},start]
        used,names,number = states[parent]
        original_number = matching_number(p,prefix)
        if not copy and p.suffix.lower() in VIDEOS and original_number is None:
            original_number = matching_number(p,prefix,'_')
        if not copy and original_number is not None and original_number >= 1:
            target = p
        else:
            if p.suffix.lower() in VIDEOS and number in used:
                number = max(used | {number}) + 1
            while number in used or name_key(f'{prefix} {number}{p.suffix}') in names:
                number += 1
            target = parent / f'{prefix} {number}{p.suffix}'
            used.add(number); names.add(name_key(target.name)); states[parent][2] = number+1
        if len(target.name)>240 or key(target) in targets:
            raise ValueError(f'Invalid or duplicate output: {target}')
        targets.add(key(target)); items.append(Item(p,target))
    return items

def fingerprint(p):
    s=p.stat()
    return s.st_size,s.st_mtime_ns,s.st_dev,s.st_ino

def move(src,dst):
    # Windows rename is exclusive; use a hard link on other platforms to avoid overwrite.
    if os.name=='nt':
        src.rename(dst)
    else:
        os.link(src,dst)
        try:
            src.unlink()
        except BaseException:
            dst.unlink()
            raise

def rename_transaction(items,progress=lambda n:None):
    active=[it for it in items if str(it.source)!=str(it.target)]
    active_keys={key(it.source) for it in active}
    for it in active:
        if not it.source.is_file() or it.source.is_symlink():
            raise FileNotFoundError(it.source)
        if os.path.lexists(it.target) and key(it.target) not in active_keys:
            raise FileExistsError(it.target)
    staged,placed=[],[]
    try:
        for it in active:
            tmp=it.source.parent/f'.media-renamer-{uuid.uuid4().hex}.tmp'
            move(it.source,tmp); staged.append((it,tmp))
        for i,(it,tmp) in enumerate(staged,1):
            move(tmp,it.target); placed.append((it,tmp)); progress(i)
    except Exception as exc:
        failures=[]
        for it,tmp in reversed(placed):
            try: move(it.target,tmp)
            except Exception as e: failures.append(str(e))
        for it,tmp in reversed(staged):
            if tmp.exists():
                try: move(tmp,it.source)
                except Exception as e: failures.append(f'{tmp} -> {it.source}: {e}')
        if failures:
            raise RuntimeError(f'{exc}\nRollback incomplete:\n'+'\n'.join(failures)) from exc
        raise
    return [(it,fingerprint(it.target)) for it in active]

def copy_transaction(items,progress=lambda n:None):
    created=[]
    try:
        for i,it in enumerate(items,1):
            if not it.source.is_file() or it.source.is_symlink():
                raise FileNotFoundError(it.source)
            it.target.parent.mkdir(parents=True,exist_ok=True)
            with it.source.open('rb') as src,it.target.open('xb') as dst:
                created.append(it.target)
                shutil.copyfileobj(src,dst,1024*1024)
            shutil.copystat(it.source,it.target); progress(i)
    except Exception as exc:
        failures=[]
        for p in reversed(created):
            try: p.unlink()
            except OSError as e: failures.append(f'{p}: {e}')
        if failures:
            raise RuntimeError(f'{exc}\nCopy cleanup incomplete:\n'+'\n'.join(failures)) from exc
        raise
    return [(it,fingerprint(it.target)) for it in items]

def undo_batch(mode,record,progress=lambda n:None):
    for it,mark in record:
        if not it.target.is_file() or it.target.is_symlink() or fingerprint(it.target)!=mark:
            raise ValueError(f'File changed or missing: {it.target}')
    if mode=='rename':
        return rename_transaction([Item(it.target,it.source) for it,_ in record],progress)
    staged=[]
    try:
        for it,mark in record:
            if fingerprint(it.target)!=mark:
                raise ValueError(f'File changed: {it.target}')
            tmp=it.target.parent/f'.media-renamer-undo-{uuid.uuid4().hex}.tmp'
            move(it.target,tmp); staged.append((it.target,tmp))
    except Exception:
        for old,tmp in reversed(staged):
            move(tmp,old)
        raise
    for i,(_,tmp) in enumerate(staged,1):
        tmp.unlink(); progress(i)
