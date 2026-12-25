"""Pinned source setup; no EXE build and no writes to the repository."""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import traceback
import urllib.request
import zipfile

CORE = Path(__file__).resolve().parent
DATA = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local'/'share') / 'SmartMediaManager'
ENV = DATA/'env'
PYTHON = ENV/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
TOOLS = DATA/'tools'/'ffmpeg'
MANIFEST = CORE/'source_manifest.json'

def blob_sha(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode('ascii') + data).hexdigest()

def fetch_source(repo, commit, rel, expected):
    if expected == blob_sha(b''):
        return b''
    url = f'https://raw.githubusercontent.com/{repo}/{commit}/{rel}'
    try:
        req = urllib.request.Request(url, headers={'User-Agent':'SmartMediaManager-SourceSetup'})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read(2_000_001)
        if blob_sha(data) != expected:
            raise ValueError('Source checksum mismatch')
        return data
    except Exception as error:
        gh=shutil.which('gh')
        if not gh:
            raise RuntimeError(f'Could not download {rel}: {error}') from error
        raw=subprocess.check_output([gh,'api',f'repos/{repo}/contents/{rel}?ref={commit}'],timeout=60)
        obj=json.loads(raw)
        data=base64.b64decode(obj['content'])
        if blob_sha(data)!=expected:
            raise ValueError(f'Source checksum mismatch: {rel}')
        return data

def sync_sources(core=CORE, fetch=fetch_source):
    manifest=json.loads((core/'source_manifest.json').read_text(encoding='utf-8'))
    missing=[]
    for rel,sha in manifest['files'].items():
        p=core/rel
        if not p.resolve().is_relative_to(core.resolve()):
            raise ValueError(f'Invalid source path: {rel}')
        if not p.is_file() or blob_sha(p.read_bytes())!=sha:
            if rel in manifest.get('local_overrides', []):
                raise ValueError(f'Bundled source missing or changed: {rel}. Extract a fresh copy of this ZIP.')
            missing.append((rel,sha))
    if not missing:
        return 0
    # Verify every required download before publishing any source changes.
    downloaded=[]
    for i,(rel,sha) in enumerate(missing,1):
        print(f'Source setup {i}/{len(missing)}: {rel}',flush=True)
        data=fetch(manifest['repository'],manifest['commit'],rel,sha)
        if blob_sha(data)!=sha:
            raise ValueError(f'Source checksum mismatch: {rel}')
        downloaded.append((rel,data))
    for rel,data in downloaded:
        p=core/rel
        p.parent.mkdir(parents=True,exist_ok=True)
        fd,temp=tempfile.mkstemp(prefix='.source-',dir=p.parent)
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(data)
            os.replace(temp,p)
        finally:
            if os.path.exists(temp): os.unlink(temp)
    return len(downloaded)

def subprocess_env():
    env=os.environ.copy()
    env['PYTHONDONTWRITEBYTECODE']='1'
    env['PIP_CACHE_DIR']=str(DATA/'cache'/'pip')
    temp=DATA/'temp'
    temp.mkdir(parents=True,exist_ok=True)
    env['TEMP']=env['TMP']=env['TMPDIR']=str(temp)
    env['PATH']=str(TOOLS)+os.pathsep+env.get('PATH','')
    return env

def prepare_python():
    if not PYTHON.is_file():
        print('Creating Python environment in AppData...',flush=True)
        subprocess.run([sys.executable,'-B','-m','venv',str(ENV)],check=True,env=subprocess_env())
    env=subprocess_env()
    result=subprocess.run([str(PYTHON),'-B','-c','import PIL, yt_dlp, tkinter'],env=env)
    if result.returncode:
        subprocess.run([str(PYTHON),'-B','-m','pip','install','-r',str(CORE/'requirements.txt')],check=True,env=env)
        subprocess.run([str(PYTHON),'-B','-c','import PIL, yt_dlp, tkinter'],check=True,env=env)

def ffmpeg_ready():
    env=subprocess_env()
    for name in ('ffmpeg','ffprobe'):
        exe=shutil.which(name,path=env['PATH'])
        if not exe:
            return False
        try:
            subprocess.run([exe,'-version'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=15,env=env)
        except (OSError,subprocess.SubprocessError):
            return False
    return True

def prepare_ffmpeg():
    if ffmpeg_ready(): return
    if os.name!='nt':
        print('FFmpeg not found; install ffmpeg and ffprobe on PATH for video tools.',flush=True)
        return
    print('Installing FFmpeg/FFprobe in AppData from Gyan FFmpeg distribution...',flush=True)
    cache=DATA/'cache'; cache.mkdir(parents=True,exist_ok=True)
    TOOLS.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ffmpeg-',dir=cache) as tmp:
        archive=Path(tmp)/'ffmpeg.zip'
        req=urllib.request.Request('https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip',headers={'User-Agent':'SmartMediaManager-SourceSetup'})
        with urllib.request.urlopen(req,timeout=120) as r, archive.open('wb') as out:
            shutil.copyfileobj(r,out,1024*1024)
        with zipfile.ZipFile(archive) as z:
            for name in ('ffmpeg.exe','ffprobe.exe'):
                matches=[x for x in z.infolist() if Path(x.filename).name.lower()==name and not x.is_dir()]
                if len(matches)!=1: raise RuntimeError(f'Unexpected FFmpeg package: {name}')
                stage=Path(tmp)/name
                with z.open(matches[0]) as src,stage.open('wb') as dst:
                    shutil.copyfileobj(src,dst)
                subprocess.run([str(stage),'-version'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=30)
                os.replace(stage,TOOLS/name)
    if not ffmpeg_ready(): raise RuntimeError('FFmpeg tools did not pass startup checks.')

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA/'logs').mkdir(exist_ok=True)
    sync_sources()
    if '--source-only' in sys.argv:
        return 0
    prepare_python()
    try:
        prepare_ffmpeg()
    except Exception as exc:
        print(f'FFmpeg setup warning: {exc}\nImage and rename tools remain available. Video tools need FFmpeg.',flush=True)
        with (DATA/'logs'/'setup.log').open('a',encoding='utf-8') as f: f.write(f'FFmpeg setup: {exc}\n')
    return subprocess.call([str(PYTHON),'-B',str(CORE/'package_runtime.py')],cwd=CORE,env=subprocess_env())

if __name__=='__main__':
    try:
        raise SystemExit(main())
    except Exception:
        error=traceback.format_exc()
        print(error,file=sys.stderr)
        try:
            (DATA/'logs').mkdir(parents=True,exist_ok=True)
            with (DATA/'logs'/'setup.log').open('a',encoding='utf-8') as f: f.write(error+'\n')
        except OSError: pass
        raise SystemExit(1)
