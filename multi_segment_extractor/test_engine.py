import hashlib
import http.server
import json
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from engine import Job, RangeStream, Relay, extract, load_scan, tool

class Tests(unittest.TestCase):
    def test_schema(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'scan.json'; d={'state':'review','source_sha256':'0'*64,'duration_ms':5000,'ranges':[{'start_ms':0,'end_ms':1000,'origin':'scan'}]};p.write_text(json.dumps(d));self.assertEqual(len(load_scan(p)['ranges']),1)
            d['ranges'][0]['end_ms']=6000;p.write_text(json.dumps(d));self.assertRaises(ValueError,load_scan,p)
    def test_local_and_remote(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); video=root/'video.mp4'
            subprocess.run([tool('ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=25:duration=40','-f','lavfi','-i','sine=frequency=440:duration=40','-c:v','libx264','-preset','ultrafast','-crf','15','-g','25','-threads','2','-c:a','aac','-movflags','+faststart',str(video)],check=True)
            data=video.read_bytes(); p=root/'scan.json';p.write_text(json.dumps({'state':'review','source_sha256':hashlib.sha256(data).hexdigest(),'duration_ms':40000,'ranges':[{'start_ms':3000,'end_ms':5000,'origin':'scan'},{'start_ms':4000,'end_ms':6000,'origin':'scan'}]}))
            r,folder=extract(Job(),str(video),p,root/'out','local',2); self.assertEqual(r['status'],'completed',r);self.assertTrue(r['source_hash_verified']);self.assertEqual(len(list(folder.glob('*.mp4'))),2)
            # Regression: shorter declared duration does not block valid cuts.
            original=json.loads(p.read_text()); modified={**original,'duration_ms':34000}; p.write_text(json.dumps(modified))
            r,folder=extract(Job(),str(video),p,root/'out','local',2)
            self.assertEqual(r['status'],'completed',r); self.assertEqual(r['duration_delta_ms'],6000); self.assertTrue(r['warnings']); self.assertEqual(r['skipped'],0)
            # Longer declared duration: skip only ranges beyond actual source.
            modified={**original,'duration_ms':50000,'ranges':[original['ranges'][0],{'start_ms':39000,'end_ms':45000},original['ranges'][1]]}; p.write_text(json.dumps(modified))
            r,folder=extract(Job(),str(video),p,root/'out','local',2)
            self.assertEqual(r['status'],'partial',r); self.assertEqual(r['completed'],2); self.assertEqual(r['skipped'],1); self.assertEqual(r['clips'][1]['status'],'skipped'); self.assertEqual(sorted(x.name for x in folder.glob('*.mp4')),['clip_0001.mp4','clip_0003.mp4'])
            # Hash protection remains active even with duration mismatch.
            modified['source_sha256']='0'*64; p.write_text(json.dumps(modified))
            r,_=extract(Job(),str(video),p,root/'out','local',2); self.assertEqual(r['status'],'failed'); self.assertIn('SHA256',r['error'])
            p.write_text(json.dumps(original))
            vp=root/"video-only.mp4"; ap=root/"audio-only.m4a"
            subprocess.run([tool("ffmpeg"),"-v","error","-i",str(video),"-map","0:v:0","-c","copy","-movflags","+faststart",str(vp)],check=True)
            subprocess.run([tool("ffmpeg"),"-v","error","-i",str(video),"-map","0:a:0","-c","copy","-movflags","+faststart",str(ap)],check=True)
            payloads={"/video":data,"/v":vp.read_bytes(),"/a":ap.read_bytes()}
            class Origin(http.server.BaseHTTPRequestHandler):
                def log_message(self,*a):pass
                def do_GET(self):
                    m=re.fullmatch(r'bytes=(\d+)-(\d+)',self.headers.get('Range',''))
                    if not m:self.send_error(400);return
                    body=payloads[self.path]; a,b=map(int,m.groups());self.send_response(206);self.send_header('Content-Range',f'bytes {a}-{b}/{len(body)}');self.send_header('Content-Length',str(b-a+1));self.end_headers();self.wfile.write(body[a:b+1])
            srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),Origin); th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
            try:
                f={'url':f'http://127.0.0.1:{srv.server_port}/video','vcodec':'h264','acodec':'aac','width':640,'height':360};
                with patch('engine.youtube_metadata',return_value=({'duration':40},[f])):
                    r,folder=extract(Job(),'https://www.youtube.com/watch?v=example',p,root/'out','youtube',2)
                self.assertEqual(r['status'],'completed',r); self.assertLess(r['upstream_payload_bytes'],len(data));self.assertEqual(len(list(folder.glob('*.mp4'))),2); print('SIMULATED_HTTP_REPORT:',json.dumps({k:r[k] for k in ('source_bytes','upstream_payload_bytes','estimated_payload_saving_percent','wall_seconds','streams')}))
                p.write_text(json.dumps({**original,'duration_ms':34000}))
                with patch('engine.youtube_metadata',return_value=({'duration':40},[f])):
                    r,folder=extract(Job(),'https://www.youtube.com/watch?v=example',p,root/'out','youtube',2)
                self.assertEqual(r['status'],'completed',r); self.assertTrue(r['warnings']); self.assertEqual(r['duration_delta_ms'],6000)
                p.write_text(json.dumps({**original,'duration_ms':50000,'ranges':[original['ranges'][0],{'start_ms':39000,'end_ms':45000}]}))
                with patch('engine.youtube_metadata',return_value=({'duration':40},[f])):
                    r,folder=extract(Job(),'https://www.youtube.com/watch?v=example',p,root/'out','youtube',2)
                self.assertEqual(r['status'],'partial',r); self.assertEqual(r['skipped'],1); self.assertEqual(r['completed'],1)
                p.write_text(json.dumps(original))
                vf={**f,'url':f'http://127.0.0.1:{srv.server_port}/v','acodec':'none'}; af={'url':f'http://127.0.0.1:{srv.server_port}/a','acodec':'aac','vcodec':'none'}
                with patch('engine.youtube_metadata',return_value=({'duration':40},[vf,af])):
                    r,folder=extract(Job(),'https://www.youtube.com/watch?v=example',p,root/'out','youtube',2)
                self.assertEqual(r['status'],'completed',r);self.assertTrue(all(c['actual']['audio_codec']=='aac' for c in r['clips'])); print('SIMULATED_SPLIT_STREAM_REPORT:',json.dumps({k:r[k] for k in ('source_bytes','upstream_payload_bytes','estimated_payload_saving_percent','wall_seconds','streams')}))
                # Non-keyframe accurate cuts against the split HTTP stream.
                p.write_text(json.dumps({**original,'ranges':[{'start_ms':3300,'end_ms':5500}]}))
                for audio in (True,False):
                    with patch('engine.youtube_metadata',return_value=({'duration':40},[vf,af])):
                        r,folder=extract(Job(),'https://www.youtube.com/watch?v=example',p,root/'out','youtube',2,cut_mode='accurate',include_audio=audio)
                    self.assertEqual(r['status'],'completed',r);self.assertLessEqual(abs(r['clips'][0]['duration_delta_ms']),120);self.assertEqual(bool(r['clips'][0]['actual']['audio_codec']),audio);self.assertEqual(len(r['streams']),2 if audio else 1);self.assertLess(r['upstream_payload_bytes'],r['source_bytes'])
                    def frame(path,ss):return subprocess.check_output([tool('ffmpeg'),'-v','error','-ss',str(ss),'-i',str(path),'-frames:v','1','-vf','scale=32:18','-pix_fmt','rgb24','-f','rawvideo','-'])
                    a=frame(video,3.3);b=frame(folder/'clip_0001.mp4',0);self.assertEqual(len(a),len(b));self.assertLess(sum(abs(x-y) for x,y in zip(a,b))/len(a),12)
                    print('ACCURATE_HTTP',audio,r['clips'][0]['duration_delta_ms'],r['estimated_payload_saving_percent'])
            finally:srv.shutdown();srv.server_close();th.join()
if __name__=='__main__':unittest.main()
