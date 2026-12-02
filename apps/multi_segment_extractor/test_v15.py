import hashlib,json,tempfile,time,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
from engine import Job, RangeStream, candidate_formats, select_encoder, extract, tool
from queue_model import JobQueue

class V15(unittest.TestCase):
    def test_resolution_cap_and_h264(self):
        def v(id,h,codec,tbr):return dict(format_id=id,protocol='https',url='https://example.com/'+id,ext='mp4',height=h,vcodec=codec,acodec='none',tbr=tbr)
        audio=dict(format_id='140',protocol='https',url='https://example.com/a',ext='m4a',vcodec='none',acodec='mp4a',abr=128)
        d={'formats':[v('720',720,'avc1',1000),v('137',1080,'avc1',2000),v('399',1080,'av01',3000),v('401',2160,'av01',10000),audio]}
        self.assertEqual(candidate_formats(d)[0][0]['format_id'],'137')
        self.assertTrue(all(pair[0]['height']<=1080 for pair in candidate_formats(d)))
        self.assertEqual(candidate_formats(d,2160)[0][0]['format_id'],'401')
        self.assertEqual(candidate_formats(d,720)[0][0]['format_id'],'720')
    def test_rotating_signed_cache_and_version_isolation(self):
        data=bytes(range(256))*8192; now=int(time.time())+3600
        def fetch(self,a,b,discover=False):
            self.total=len(data); self.fetched+=b-a+1
            return data[a:b+1]
        def url(token,lmt='123456'):
            return f'https://rr1.googlevideo.com/videoplayback?id=immutable&itag=137&lmt={lmt}&clen={len(data)}&expire={now}&sig={token}'
        with tempfile.TemporaryDirectory() as t, patch.object(RangeStream,'_fetch_retry',fetch):
            root=Path(t); cache=root/'cache'
            a=RangeStream(url('abc'),{},root/'a',Job(),32768,cache); self.assertEqual(a.read(32768,32867),data[32768:32868]); a.close()
            b=RangeStream(url('xyz'),{},root/'b',Job(),32768,cache); self.assertEqual(a.directory,b.directory); self.assertEqual(b.read(32768,32867),data[32768:32868]); self.assertEqual(b.disk_hits,1); self.assertEqual(b.fetched,8193); b.close()
            c=RangeStream(url('xyz','98765'),{},root/'c',Job(),32768,cache); self.assertNotEqual(c.directory,b.directory); c.read(32768,32867); self.assertEqual(c.disk_hits,0); c.close()
    def test_encoder_and_queue_settings(self):
        j=Job(); self.assertEqual(select_encoder(j,'cpu')[0],'libx264')
        with patch.object(j,'command',return_value=''):self.assertEqual(select_encoder(j,'auto')[0],'h264_nvenc')
        with patch.object(j,'command',side_effect=RuntimeError('no GPU')):self.assertEqual(select_encoder(j,'auto')[0],'libx264')
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'scan.json';p.write_text('{}');q=JobQueue(Path(t)/'history.json');a=q.add('youtube','url',p,t,3,False,512,True,2,10,'accurate',True,720,'cpu');q.next();q.finish('Cancelled',t);q.close();q=JobQueue(Path(t)/'history.json');self.assertEqual(q.items[a.id].max_height,720);self.assertEqual(q.items[a.id].encoder_preference,'cpu');self.assertEqual(q.items[a.id].state,'Cancelled');q.close()
    def test_runtime_nvenc_fallback_progress_and_timing(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);src=root/'src.mp4';scan=root/'scan.json'
            subprocess.run([tool('ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=25:duration=8','-c:v','libx264','-g','25','-threads','1',str(src)],check=True)
            scan.write_text(json.dumps({'state':'review','source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'duration_ms':8000,'ranges':[{'start_ms':1200,'end_ms':4200}]}))
            events=[];job=Job(lambda _:None,events.append);original=job.command
            def command(args,timeout=600):
                if 'h264_nvenc' in args:
                    if str(args[-1]).endswith('.partial.mp4'):raise RuntimeError('NVENC session rejected')
                    return ''
                return original(args,timeout)
            with patch.object(job,'command',side_effect=command):r,_=extract(job,str(src),scan,root/'out',cut_mode='accurate',retries=0)
            self.assertEqual(r['status'],'completed',r);self.assertEqual(r['clips'][0]['encoder'],'libx264');self.assertEqual(r['clips'][0]['attempts'],1);self.assertLessEqual(abs(r['clips'][0]['duration_delta_ms']),120);self.assertTrue(any(e.get('clip_fraction',0)>0 for e in events));self.assertGreater(r['timing_sums']['ffmpeg_seconds'],0)
if __name__=='__main__':unittest.main()
