from dataclasses import dataclass, asdict
from collections import deque
from pathlib import Path
import tempfile
import shutil
import json

@dataclass
class Item:
    id: str
    mode: str
    source: str
    scan: str
    output: str
    parallel: int
    override: bool
    block: int
    cache: bool
    retries: int
    total: int
    state: str = 'Queued'
    folder: str = ''
    cut_mode: str = 'fast'
    include_audio: bool = True
    max_height: int = 1080
    encoder_preference: str = "auto"

class JobQueue:
    def __init__(self, history_path=None):
        self.items={}; self.pending=deque(); self.active=None; self.paused=False; self.seq=0
        self.temp=tempfile.TemporaryDirectory(prefix='extractor_queue_')
        self.history_path=Path(history_path) if history_path else None; self.history_error=''
        if self.history_path and self.history_path.is_file():
            try:
                for row in json.loads(self.history_path.read_text(encoding='utf-8'))[-100:]:
                    item=Item(**row); self.items[item.id]=item; self.seq=max(self.seq,int(item.id))
            except (OSError,ValueError,TypeError,KeyError) as e: self.history_error=str(e)
    def save_history(self):
        if not self.history_path:return
        rows=[asdict(x) for x in self.items.values() if x.state in ('Completed','Partial','Failed','Cancelled')]
        for row in rows:row['scan']=''
        try:
            self.history_path.parent.mkdir(parents=True,exist_ok=True); tmp=self.history_path.with_suffix('.tmp');tmp.write_text(json.dumps(rows[-100:],indent=2),encoding='utf-8');tmp.replace(self.history_path);self.history_error=''
        except OSError as e:self.history_error=str(e)
    def add(self, mode,source,scan,output,parallel,override,block,cache,retries,total,cut_mode="fast",include_audio=True,max_height=1080,encoder_preference="auto"):
        self.seq+=1; key=str(self.seq); snapshot=Path(self.temp.name)/f'{key}.json'; shutil.copyfile(scan,snapshot)
        item=Item(key,mode,source,str(snapshot),output,parallel,override,block,cache,retries,total,cut_mode=cut_mode,include_audio=include_audio,max_height=max_height,encoder_preference=encoder_preference)
        self.items[key]=item; self.pending.append(key); return item
    def next(self):
        if self.active or self.paused or not self.pending:return None
        key=self.pending.popleft(); self.active=key; item=self.items[key]; item.state='Running'; return item
    def add_batch(self, jobs, output, parallel, block, cache, retries, cut_mode='accurate', include_audio=True, max_height=1080, encoder_preference='auto'):
        """Publish all prepared snapshots together; roll back on any write failure."""
        prepared=[]
        try:
            for offset, job in enumerate(jobs, 1):
                key=str(self.seq+offset)
                snapshot=Path(self.temp.name)/f'{key}.json'
                # Include even a partial write in rollback.
                prepared.append((key,snapshot,job))
                snapshot.write_text(json.dumps(job['scan']),encoding='utf-8')
            items=[Item(key,'youtube',job['source'],str(path),output,parallel,False,block,cache,retries,len(job['scan']['ranges']),cut_mode=cut_mode,include_audio=include_audio,max_height=max_height,encoder_preference=encoder_preference) for key,path,job in prepared]
        except Exception:
            for _,path,_ in prepared:
                path.unlink(missing_ok=True)
            raise
        for item in items:
            self.items[item.id]=item
            self.pending.append(item.id)
        self.seq+=len(items)
        return items
    def finish(self,state,folder=''):
        if not self.active:return None
        item=self.items[self.active]; item.state=state; item.folder=str(folder); self.active=None; self.save_history(); return item
    def remove(self,key):
        if key not in self.pending:return False
        self.pending.remove(key); self.items[key].state='Removed'; return True
    def clear(self):
        """Clear pending jobs and history without touching an active extraction or output files."""
        keys=[key for key in self.items if key!=self.active]
        self.pending.clear()
        for key in keys:
            self.items.pop(key)
            # Only remove snapshots owned by this queue, never external source files.
            try:(Path(self.temp.name)/f'{key}.json').unlink(missing_ok=True)
            except OSError:pass  # TemporaryDirectory will retry cleanup at close.
        self.save_history()
        return keys
    def close(self):self.temp.cleanup()
