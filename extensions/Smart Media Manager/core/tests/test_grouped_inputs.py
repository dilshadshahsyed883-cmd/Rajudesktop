import tempfile, unittest, threading, queue
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from smart_media_manager.grouped_inputs import scan_folder, local_group, reset_group
from smart_media_manager.cutter_queue_ui import BatchCutterTab

class GroupedInputsTests(unittest.TestCase):
    def test_nested_large_selection_one_job(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); sub = root/'a'/'b'; sub.mkdir(parents=True)
            out = root/'output'; out.mkdir(); (out/'old.mp4').touch()
            for i in range(520): (sub/f'{i:04}.mp4').touch()
            (root/'ignore.txt').touch(); (root/'one.MOV').touch()
            files, errors = scan_folder(root, out)
            self.assertEqual(len(files), 521); self.assertEqual(errors, [])
            job = local_group(files + files[:2], '2.5', str(out), root=root)
            self.assertEqual(len(job['children']), 521)
            self.assertEqual(job['keyword'], root.name)
    def test_retry_skips_completed_children(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); sources = [root/f'{i}.mp4' for i in range(3)]
            for p in sources: p.touch()
            job = local_group(sources, '2.5', str(root/'out'))
            job['children'][0]['status'] = 'Completed'
            job['children'][1]['status'] = 'Failed: test'
            reset_group(job)
            self.assertEqual([c['status'] for c in job['children']], ['Completed','Queued','Queued'])
            mock = SimpleNamespace(cancel=threading.Event(), events=queue.Queue())
            with patch('smart_media_manager.cutter_queue_ui.cut_source', return_value=(1,root)) as cut:
                self.assertTrue(BatchCutterTab._cut_group(mock,job))
                self.assertEqual(cut.call_count,2)
            self.assertEqual(mock.events.queue[-1][2], 'Completed')
