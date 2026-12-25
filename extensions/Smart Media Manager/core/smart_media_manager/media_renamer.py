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


# Media Filter-compatible folder discovery. Each immediate child folder is a
# keyword group; media can be collected recursively below that folder.
GETTY_FOLDER = re.compile(
    r"^(?:[\d,]+\s+)?(.+?)\s+(?:Photos and High-Res Pictures|Stock Photos(?:, Pictures & Royalty-Free Images)?)\s*[-–—]\s*Getty Images$",
    re.I,
)
SKIP_FOLDERS = {
    "used", "projects", "renamed media", "_rejected", "_review",
    "references", "cache", "logs", "models", "core",
}

@dataclass(frozen=True)
class DetectedGroup:
    folder: Path
    keyword: str
    sources: tuple[Path, ...]

def getty_keyword(folder_name: str) -> str | None:
    match = GETTY_FOLDER.fullmatch(folder_name.strip())
    return match.group(1).strip() if match else None

def safe_keyword(value: str) -> str:
    value = value.strip()
    if (not value or len(value) > 100 or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
            or value.endswith('.') or value.split('.')[0].upper() in RESERVED):
        raise ValueError(f'Invalid keyword: {value}')
    return value

def is_link_dir(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0) & 0x400)
    except OSError:
        return True

def detect_groups(folder, kind='Images + videos', recursive=True, output=None):
    """Detect immediate subfolders as keyword groups, like Media Filter."""
    if not folder or not Path(folder).is_dir():
        raise ValueError('Choose the main folder containing the media subfolders.')
    base = Path(folder).expanduser().resolve()
    excluded = Path(output).expanduser().resolve() if output else None
    if excluded and excluded.exists() and not excluded.is_dir():
        raise ValueError('Output path is not a folder.')
    ext = allowed(kind)
    groups = []
    for child in sorted(base.iterdir(), key=natural):
        if (not child.is_dir() or is_link_dir(child)
                or child.name.casefold() in SKIP_FOLDERS):
            continue
        child = child.resolve()
        if excluded and (child == excluded or child.is_relative_to(excluded)):
            continue
        keyword = safe_keyword(getty_keyword(child.name) or child.name)
        found = []
        for current, dirs, names in os.walk(child, followlinks=False):
            current = Path(current)
            if recursive:
                dirs[:] = [d for d in dirs if d.casefold() not in SKIP_FOLDERS
                           and not is_link_dir(current / d)
                           and not (excluded and (current / d).resolve().is_relative_to(excluded))]
            else:
                dirs[:] = []
            for name in sorted(names, key=str.casefold):
                item = current / name
                if item.is_symlink() or not item.is_file() or item.suffix.lower() not in ext:
                    continue
                found.append(item.resolve())
        if found:
            groups.append(DetectedGroup(child, keyword, tuple(sorted(found, key=natural))))
    return groups

def plan_groups(groups, start, copy, output=None, source_root=None):
    """Build one plan per keyword; copies are grouped into output/<keyword>."""
    if not groups:
        raise ValueError('No supported media found in detected subfolders.')
    if type(start) is not int or start < 1:
        raise ValueError('Start number must be a positive whole number.')
    dest = Path(output).expanduser().resolve() if copy and output else None
    if copy and not dest:
        raise ValueError('Choose an output folder for copies.')
    if dest and dest.exists() and not dest.is_dir():
        raise ValueError('Output path is not a folder.')
    if copy and source_root:
        base = Path(source_root).expanduser().resolve()
        if dest == base or base.is_relative_to(dest):
            raise ValueError('Choose a separate output folder, not the source folder or its parent.')

    merged = {}
    for group in groups:
        keyword = safe_keyword(group.keyword)
        k = name_key(keyword)
        if k not in merged:
            merged[k] = [keyword, []]
        merged[k][1].extend(group.sources)

    result = []
    for keyword, sources in merged.values():
        unique = {key(p): Path(p) for p in sources}
        ordered = sorted(unique.values(), key=natural)
        target_folder = dest / keyword if copy else None
        if target_folder and target_folder.exists() and (is_link_dir(target_folder) or not target_folder.is_dir()):
            raise ValueError(f'Unsafe output folder: {target_folder}')
        result.extend(plan(ordered, keyword, start, copy, target_folder))
    if not result:
        raise ValueError('No supported media found in detected subfolders.')
    return result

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
