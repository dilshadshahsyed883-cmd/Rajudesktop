import tempfile
import unittest
from pathlib import Path

from content_planner.store import Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "test.db")

    def test_enqueue_claim_and_complete(self):
        job = self.store.enqueue("https://youtu.be/abc123")
        self.assertEqual(job["status"], "queued")
        claimed = self.store.claim_next()
        self.assertEqual(claimed["id"], job["id"])
        self.assertEqual(claimed["status"], "downloading")
        self.store.set_transcribing(job["id"], "audio/test.mp3")
        self.store.complete(job["id"], {
            "text": "Hello world",
            "segments": [{"start": 0.0, "end": 1.2, "text": "Hello world"}],
            "words": [],
        }, "transcripts/test.json")
        saved = self.store.get_job(job["id"])
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(self.store.get_transcript(job["id"])["text"], "Hello world")

    def test_fail_job(self):
        job = self.store.enqueue("https://youtu.be/abc123")
        self.store.fail(job["id"], "sample error")
        self.assertEqual(self.store.get_job(job["id"])["status"], "failed")

    def test_list_limit_is_bounded(self):
        for i in range(4):
            self.store.enqueue(f"https://youtu.be/{i}")
        self.assertEqual(len(self.store.list_jobs(2)), 2)

    def test_restart_requeues_download_but_does_not_repeat_groq(self):
        downloading = self.store.enqueue("https://youtu.be/downloading")
        self.store.claim_next()
        transcribing = self.store.enqueue("https://youtu.be/transcribing")
        self.store.claim_next()
        self.store.set_transcribing(transcribing["id"], "audio/uncertain.mp3")
        self.store.recover_interrupted()
        self.assertEqual(self.store.get_job(downloading["id"])["status"], "queued")
        recovered = self.store.get_job(transcribing["id"])
        self.assertEqual(recovered["status"], "failed")
        self.assertIn("may have been billed", recovered["error"])


if __name__ == "__main__":
    unittest.main()
