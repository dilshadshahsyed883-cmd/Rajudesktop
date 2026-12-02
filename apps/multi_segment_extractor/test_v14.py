import hashlib, json, subprocess, tempfile, unittest
from pathlib import Path
from engine import Job, extract, tool
from queue_model import JobQueue

class V14(unittest.TestCase):
    def test_accuracy_and_audio_and_smart(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); src=root/'source.mp4'; scan=root/'scan.json'
            subprocess.run([tool('ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=25:duration=12','-f','lavfi','-i','sine=frequency=440:duration=12','-c:v','libx264','-g','100','-keyint_min','100','-sc_threshold','0','-threads','2','-c:a','aac',str(src)],check=True)
            scan.write_text(json.dumps({'state':'review','source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'duration_ms':12000,'ranges':[{'start_ms':1600,'end_ms':4600},{'start_ms':4000,'end_ms':8000}]}))
            def frame(path,ss):return subprocess.check_output([tool('ffmpeg'),'-v','error','-ss',str(ss),'-i',str(path),'-frames:v','1','-vf','scale=32:18','-pix_fmt','rgb24','-f','rawvideo','-'])
            for strategy,audio in [('accurate',True),('accurate',False),('smart',True)]:
                r,folder=extract(Job(lambda _:None),str(src),scan,root/'out',parallel=2,cut_mode=strategy,include_audio=audio)
                self.assertEqual(r['status'],'completed',r)
                for clip in r['clips']:
                    self.assertLessEqual(abs(clip['duration_delta_ms']),120);self.assertEqual(bool(clip['actual']['audio_codec']),audio)
                    expected=frame(src,clip['start_ms']/1000);actual=frame(folder/clip['name'],0);self.assertEqual(len(expected),len(actual));self.assertLess(sum(abs(x-y) for x,y in zip(expected,actual))/len(actual),10)
                if strategy=='smart':self.assertEqual(r['clips'][0]['cut_strategy'],'accurate')
                print('CUT_TEST',strategy,audio,[(c['cut_strategy'],c['duration_delta_ms']) for c in r['clips']])
    def test_persistent_history(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); p=root/'scan.json';p.write_text('{}');h=root/'history.json';q=JobQueue(h)
            a=q.add('local','v',p,t,3,False,512,True,2,10,'accurate',False);q.next();q.finish('Completed',t);q.close()
            q=JobQueue(h)
            try:
                self.assertEqual(q.items[a.id].state,'Completed');self.assertEqual(q.items[a.id].folder,t);self.assertEqual(q.items[a.id].cut_mode,'accurate');self.assertFalse(q.items[a.id].include_audio);self.assertIsNone(q.next());self.assertEqual(q.add('local','v',p,t,3,False,512,True,2,10).id,'2')
            finally:q.close()
