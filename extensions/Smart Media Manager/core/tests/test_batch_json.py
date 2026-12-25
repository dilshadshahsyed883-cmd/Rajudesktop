import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from segment_extractor.batch_json import load_batch
from segment_extractor.engine import load_scan
from segment_extractor.queue_model import JobQueue


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.path=self.root/'batch.json'

    def tearDown(self):
        self.temp.cleanup()

    def load(self, videos):
        self.path.write_text(json.dumps({'version':1,'videos':videos}),encoding='utf-8-sig')
        return load_batch(self.path)

    def video(self, **patches):
        value={'url':'https://youtu.be/9lAOom0WXzc?t=1','segments':[{'start':'00:50','end':'01:12','name':'C1'},{'start':255,'end':'00:04:24.125','name':'C2'}]}
        value.update(patches)
        return value

    def test_multiple_videos_time_formats_queue_snapshots(self):
        batch=self.load([self.video(),self.video(url='https://www.youtube.com/watch?v=uoimLwOO58k')])
        with tempfile.TemporaryDirectory() as d:
            q=JobQueue(Path(d)/'history.json')
            try:
                items=q.add_batch(batch,str(self.root/'out'),3,524288,True,2,'accurate',False,720,'cpu')
                self.assertEqual(len(items),2)
                first=load_scan(items[0].scan)
                self.assertEqual(first['ranges'][0]['start_ms'],50000)
                self.assertEqual(first['ranges'][1]['end_ms'],264125)
                self.assertEqual(items[0].source,'https://www.youtube.com/watch?v=9lAOom0WXzc')
                self.assertEqual((items[0].include_audio,items[0].max_height,items[0].encoder_preference),(False,720,'cpu'))
                self.path.unlink()
                self.assertEqual(load_scan(items[1].scan)['ranges'][0]['name'],'C1')
                self.assertEqual(q.next().id,items[0].id)
                q.finish('Failed')
                self.assertEqual(q.next().id,items[1].id)
            finally:q.close()

    def test_clear_queue_preserves_active_and_output_and_persists(self):
        batch=self.load([self.video(),self.video(),self.video()])
        history=self.root/'history.json'
        output=self.root/'output';output.mkdir()
        clip=output/'clip.mp4';clip.write_bytes(b'clip')
        q=JobQueue(history)
        try:
            items=q.add_batch(batch,str(output),3,524288,True,2)
            q.next();q.finish('Completed',output)
            active=q.next();q.paused=True
            self.assertEqual(q.clear(),[items[0].id,items[2].id])
            self.assertEqual(list(q.items),[active.id])
            self.assertEqual(q.active,active.id)
            self.assertTrue(q.paused)
            self.assertFalse(q.pending)
            self.assertTrue(Path(active.scan).exists())
            self.assertFalse(Path(items[2].scan).exists())
            self.assertEqual(json.loads(history.read_text()),[])
            self.assertEqual(clip.read_bytes(),b'clip')
            self.assertIsNone(q.next())
            q.finish('Completed',output)
            self.assertEqual(q.clear(),[active.id])
            self.assertEqual(q.clear(),[])
            self.assertEqual(json.loads(history.read_text()),[])
            q.paused=False
            fresh=q.add_batch(batch[:1],str(output),1,524288,True,0)[0]
            self.assertGreater(int(fresh.id),int(active.id))
            self.assertEqual(q.next().id,fresh.id)
        finally:q.close()

    def test_invalid_last_video_rejects_entire_batch(self):
        with self.assertRaisesRegex(ValueError,'Video 2: Segment 1'):
            self.load([self.video(),self.video(segments=[{'start':12,'end':5}])])

    def test_reject_invalid_urls_and_times(self):
        for url in ('file:///tmp/a','https://youtube.com.evil.com/watch?v=9lAOom0WXzc','https://youtube.com/playlist?list=123'):
            with self.subTest(url=url),self.assertRaises(ValueError):self.load([self.video(url=url)])
        for value in (True,-1,'01:60','NaN',None,86401):
            with self.subTest(value=value),self.assertRaises(ValueError):self.load([self.video(segments=[{'start':0,'end':value}])])

    def test_snapshot_failure_rolls_back_without_disturbing_queue(self):
        batch=self.load([self.video(),self.video()])
        q=JobQueue()
        try:
            original=Path.write_text
            def fail_second(path,*args,**kwargs):
                if path.name=='2.json':raise OSError('disk full')
                return original(path,*args,**kwargs)
            with patch.object(Path,'write_text',fail_second),self.assertRaises(OSError):
                q.add_batch(batch,'out',3,524288,True,2)
            self.assertEqual(q.seq,0)
            self.assertFalse(q.items)
            self.assertFalse(q.pending)
            self.assertEqual(list(Path(q.temp.name).iterdir()),[])
        finally:q.close()


if __name__=='__main__':unittest.main()
