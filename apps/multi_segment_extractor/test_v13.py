import concurrent.futures, hashlib, http.server, json, re, subprocess, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from engine import RangeStream, Job, extract, tool, prune_cache
from queue_model import JobQueue

class V13(unittest.TestCase):
    def test_queue_snapshot_pause_remove(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'scan.json';p.write_text('one');q=JobQueue()
            try:
                a=q.add('local','v',p,t,3,False,512,True,2,10);p.write_text('two');b=q.add('youtube','u',p,t,3,False,512,True,2,10);c=q.add('local','v',p,t,3,False,512,True,2,10)
                self.assertEqual(Path(a.scan).read_text(),'one');self.assertEqual(Path(b.scan).read_text(),'two');self.assertEqual(q.next(),a);self.assertIsNone(q.next());self.assertFalse(q.remove(a.id));self.assertTrue(q.remove(c.id));q.paused=True;q.finish('Completed',t);self.assertIsNone(q.next());q.paused=False;self.assertEqual(q.next(),b)
            finally:q.close()
    def test_cache_retry_concurrent_and_reuse(self):
        data=bytes(range(256))*8192;counts={};ports=set();lock=threading.Lock()
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def log_message(self,*a):pass
            def do_GET(self):
                a,b=map(int,re.fullmatch(r'bytes=(\d+)-(\d+)',self.headers['Range']).groups());key=(a,b)
                with lock:counts[key]=counts.get(key,0)+1;n=counts[key];ports.add(self.client_address[1])
                self.send_response(206);self.send_header('Content-Range',f'bytes {a}-{b}/{len(data)}');self.send_header('ETag','"stable"');self.send_header('Content-Length',str(b-a+1));self.end_headers()
                if a>0 and n==1:self.wfile.write(data[a:a+5]);self.close_connection=True;return
                self.wfile.write(data[a:b+1])
        srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),H);th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        try:
            with tempfile.TemporaryDirectory() as t:
                root=Path(t);url=f'http://127.0.0.1:{srv.server_port}/file';cache=root/'persistent';s=RangeStream(url,{},root/'tmp',Job(),block=32768,persistent=cache)
                try:
                    with concurrent.futures.ThreadPoolExecutor(3) as pool: results=list(pool.map(lambda a:s.read(a,a+99),[32768,32768,65536]))
                    self.assertEqual(results,[data[32768:32868],data[32768:32868],data[65536:65636]]);self.assertEqual(counts[(32768,65535)],2);self.assertEqual(s.retries,2);self.assertEqual(len(s.cached),2)
                    # Sequential reads reuse existing keep-alive connections where available.
                    s.read(98304,98403);s.read(131072,131171)
                    self.assertLess(len(ports),s.requests)
                finally:s.close()
                s2=RangeStream(url,{},root/'tmp2',Job(),block=32768,persistent=cache)
                try:self.assertEqual(s2.read(32768,32867),data[32768:32868]);self.assertEqual(s2.fetched,1);self.assertEqual(s2.disk_hits,1)
                finally:s2.close()
                self.assertEqual(prune_cache(cache,limit=0),0)
        finally:srv.shutdown();srv.server_close();th.join()
    def test_clip_retry_and_progress(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);src=root/'v.mp4';scan=root/'scan.json'
            subprocess.run([tool('ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=25:duration=8','-c:v','libx264','-g','25','-threads','1',str(src)],check=True)
            scan.write_text(json.dumps({'state':'review','source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'duration_ms':8000,'ranges':[{'start_ms':1000,'end_ms':2000},{'start_ms':3000,'end_ms':4000}]}))
            events=[];job=Job(lambda x:None,events.append);original=job.command;attempts={}
            def command(args,timeout=600):
                if str(args[-1]).endswith('.partial.mp4') and 'ffmpeg' in Path(args[0]).name:
                    name=Path(args[-1]).name;attempts[name]=attempts.get(name,0)+1
                    if name.startswith('clip_0002') and attempts[name]==1:raise RuntimeError('Injected transient failure')
                return original(args,timeout)
            with patch.object(job,'command',side_effect=command):r,folder=extract(job,str(src),scan,root/'out',parallel=2)
            self.assertEqual(r['status'],'completed');self.assertEqual(r['clips'][0]['attempts'],1);self.assertEqual(r['clips'][1]['attempts'],2);self.assertEqual([e['done'] for e in events if e.get('done')],[1,2]);self.assertEqual(len(list(folder.glob('*.mp4'))),2)
if __name__=='__main__':unittest.main()
