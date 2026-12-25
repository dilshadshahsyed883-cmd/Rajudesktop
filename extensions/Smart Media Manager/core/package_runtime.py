"""Source-package runtime: keep new snapshot source caches in AppData."""
from pathlib import Path
import os
import shutil
import tempfile

DATA=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local'/'share')/'SmartMediaManager'

def snapshot_cache(job, cache_root, data=DATA):
    legacy=Path(cache_root)
    if legacy.name!='.snapshot_cache':
        return legacy
    target=data/'snapshot_sources'
    job_id=job['id']
    if not isinstance(job_id,str) or not job_id or Path(job_id).name!=job_id or job_id in ('.','..') or '/' in job_id or '\\' in job_id:
        raise ValueError('Invalid snapshot cache ID')
    # Reuse existing completed/partial source files only when this ID has no
    # AppData cache yet. Originals are preserved as a migration backup.
    old,new=legacy/job_id,target/job_id
    if old.is_dir() and not old.is_symlink() and not new.exists():
        target.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.import-',dir=target) as tmp:
            stage=Path(tmp)/job_id
            stage.mkdir()
            for p in old.iterdir():
                if p.is_file() and not p.is_symlink() and p.name.startswith('source.'):
                    shutil.copy2(p,stage/p.name)
            try:
                if not new.exists(): stage.rename(new)
            except FileExistsError: pass
    return target

def migrate_extractor(data=DATA, legacy=None):
    """Import old completed history and reusable cache once; never overwrite or delete originals."""
    legacy=Path(legacy) if legacy is not None else data.parent/'MultiSegmentExtractor'
    dest=data/'segment_extractor'
    dest.mkdir(parents=True,exist_ok=True)
    for name in ('history.json','media-cache-v13'):
        old,new=legacy/name,dest/name
        if not old.exists() or old.is_symlink() or new.exists():
            continue
        with tempfile.TemporaryDirectory(prefix='.import-',dir=dest) as tmp:
            stage=Path(tmp)/name
            if old.is_dir():
                shutil.copytree(old,stage,ignore=lambda folder,names:[n for n in names if (Path(folder)/n).is_symlink()])
            else:
                shutil.copy2(old,stage)
            if not new.exists():
                stage.rename(new)


def main():
    migrate_extractor()
    from smart_media_manager import cutter_queue
    original=cutter_queue.download_source
    def download(job,cache_root,cancel,notify):
        return original(job,snapshot_cache(job,cache_root),cancel,notify)
    cutter_queue.download_source=download
    from smart_media_manager.app import SmartMediaManager
    SmartMediaManager().mainloop()

if __name__=='__main__': main()
