"""One local selection, one persistent job; the original cutter handles each file."""
from __future__ import annotations
import os
import stat
from pathlib import Path
from smart_media_manager.cutter_queue import VIDEO_TYPES, new_job, safe_name


def path_key(path):
    return os.path.normcase(os.path.normpath(str(Path(path).resolve())))


def scan_folder(root, output=None):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError('Select an existing folder')
    excluded = Path(output).resolve() if output else None
    if excluded == root or (excluded and not excluded.is_relative_to(root)):
        excluded = None
    files, errors = [], []
    def onerror(exc):
        errors.append(str(exc))
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=onerror):
        base = Path(directory)
        keep = []
        for name in sorted(dirs, key=str.casefold):
            p = base / name
            try:
                info = p.lstat()
                if p.is_symlink() or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024):
                    continue
                if excluded is not None and p.resolve() == excluded:
                    continue
                keep.append(name)
            except OSError as exc:
                errors.append(str(exc))
        dirs[:] = keep
        for name in sorted(names, key=str.casefold):
            p = base / name
            if p.suffix.lower() in VIDEO_TYPES:
                try:
                    if p.is_file() and not p.is_symlink():
                        files.append(str(p.resolve()))
                except OSError as exc:
                    errors.append(str(exc))
    return files, errors


def local_group(sources, duration, output, keyword='', quality='720p', root=None):
    children, seen = [], set()
    for source in sources:
        key = path_key(source)
        if key in seen:
            continue
        seen.add(key)
        child = new_job(str(Path(source).resolve()), 'Local', duration, output, keyword, quality)
        children.append(child)
    if not children:
        raise ValueError('No supported videos found in this selection')
    label = keyword or (Path(root).name if root else (Path(children[0]['source']).stem if len(children) == 1 else 'Selected videos'))
    parent = new_job(children[0]['source'], 'Local', duration, output, safe_name(label), quality)
    parent['source'] = str(root) if root else children[0]['source']
    parent['children'] = children
    return parent


def group_progress(job):
    children = job['children']
    return sum(100 if c['status'] == 'Completed' else 0 for c in children) / len(children) if children else 0


def reset_group(job):
    for child in job.get('children', []):
        if child['status'] != 'Completed':
            child['status'] = 'Queued'
            child['progress'] = 0
    if 'children' in job:
        job['progress'] = group_progress(job)
