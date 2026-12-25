from pathlib import Path
import os, shutil, sqlite3, sys, venv, subprocess, importlib.util
from core.transfer import atomic_json
import json
from contextlib import closing
from datetime import datetime
from uuid import uuid4
from core.legacy_renamer import is_link_dir

BASE=Path(__file__).resolve().parents[1]
DATA=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local'/'share')))/'MediaFilter'
for sub in ('references','cache','models','logs','env','pycache'):
    (DATA/sub).mkdir(parents=True,exist_ok=True)
SETTINGS=DATA/'settings.json'
CACHE=DATA/'cache'/'scores.sqlite3'

def settings():
    return json.loads(SETTINGS.read_text(encoding='utf-8')) if SETTINGS.exists() else {}

def save_settings(data):atomic_json(SETTINGS,data)

def migrate(source):
    source=Path(source).resolve()
    if source==DATA.resolve():return 0
    count=0
    for sub in ('references','models'):
        for p in (source/sub).rglob('*'):
            if not p.is_file() or p.is_symlink() or p.name=='PUT_MODELS_HERE.txt':continue
            target=DATA/sub/p.relative_to(source/sub)
            if target.exists():continue
            target.parent.mkdir(parents=True,exist_ok=True)
            tmp=target.with_suffix(target.suffix+'.importing');shutil.copy2(p,tmp);os.replace(tmp,target);count+=1
    old=source/'cache'/'scores.sqlite3'
    if old.is_file():
        from core.library import connect
        with closing(sqlite3.connect(old.resolve().as_uri()+'?mode=ro',uri=True)) as src,closing(connect(CACHE)) as dst, dst:
            for table,columns in [('scores','k,score,faces'),('decisions','k,state,reason')]:
                if src.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?',(table,)).fetchone():
                    before=dst.total_changes
                    dst.executemany(f'INSERT OR IGNORE INTO {table} VALUES(?,?,?)',src.execute(f'SELECT {columns} FROM {table}'))
                    count+=dst.total_changes-before
    return count

def archive_local_data(source=BASE):
    """Import first, then preserve old install-local data in a unique AppData backup."""
    source=Path(source).resolve()
    data=DATA.resolve()
    if source==data or source.is_relative_to(data) or data.is_relative_to(source):
        return None
    names=('references','models','cache','logs','__pycache__','env','.venv')
    paths=[source/name for name in names if (source/name).is_dir() and not is_link_dir(source/name)]
    if not paths:return None
    migrate(source)
    backup=DATA/('LegacyBackup_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8])
    backup.mkdir()
    for path in paths:
        shutil.move(str(path),str(backup/path.name))
    return backup

def bootstrap():
    if os.name!='nt':return
    python=DATA/'env'/'Scripts'/'python.exe'
    if Path(sys.executable).resolve()==python.resolve():
        missing=[m for m in ('numpy','PIL','cv2','onnxruntime','pillow_heif') if importlib.util.find_spec(m) is None]
        if missing:
            from tkinter import Tk, messagebox
            window=Tk();window.withdraw()
            agreed=messagebox.askyesno('MediaFilter setup','Install required Python libraries into the MediaFilter AppData environment? Internet access may be needed.',parent=window)
            window.destroy()
            if not agreed:raise SystemExit('Dependencies not installed. Run again to set up.')
            subprocess.check_call([str(python),'-m','pip','install','-r',str(BASE/'core'/'requirements.txt')])
        return
    if not python.is_file():venv.EnvBuilder(with_pip=True).create(DATA/'env')
    # subprocess handles Windows quoting for paths containing spaces; os.execv did not.
    raise SystemExit(subprocess.call([str(python),'-B','-m','core.app',*sys.argv[1:]],cwd=str(BASE)))
