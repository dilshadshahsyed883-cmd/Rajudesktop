import tempfile
import unittest
from pathlib import Path
from PIL import Image
from smart_media_manager.media_renamer import collect,plan,copy_transaction,rename_transaction,undo_batch
from smart_media_manager.snapshot_blur import apply_blur,save_batch

class MediaTests(unittest.TestCase):
    def test_mixed_copy_and_collision(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/"src"; src.mkdir(); dest=root/"out"; dest.mkdir()
            (src/"a.jpg").write_bytes(b"a")
            (src/"b.mp4").write_bytes(b"b")
            (dest/"Media 2.png").write_bytes(b"old")
            items=plan(collect(src,[],False,"Images + videos"),"Media",1,True,dest)
            self.assertEqual([p.target.name for p in items],["Media 1.jpg","Media 3.mp4"])
            record=copy_transaction(items)
            undo_batch("copy",record)
            self.assertEqual((dest/"Media 2.png").read_bytes(),b"old")
            self.assertEqual(len(list(src.iterdir())),2)

    def test_rename_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/"Media_7.mp4").write_bytes(b"keep")
            (root/"other.jpg").write_bytes(b"image")
            items=plan(collect(root,[],False,"Images + videos"),"Media",1,False)
            record=rename_transaction(items)
            self.assertTrue((root/"Media_7.mp4").exists())
            undo_batch("rename",record)
            self.assertTrue((root/"other.jpg").exists())

    def test_blur_selected_region_and_export(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); p=root/"a.png"
            im=Image.new("RGB",(20,20),"white"); im.putpixel((5,5),(0,0,0)); im.save(p)
            result=apply_blur(im,[(0,0,.5,.5)],3)
            self.assertNotEqual(result.getpixel((5,5)),im.getpixel((5,5)))
            self.assertEqual(result.getpixel((15,15)),im.getpixel((15,15)))
            output=root/"output_blurred"
            self.assertEqual(save_batch([p],output,[(0,0,.5,.5)],3),1)
            with self.assertRaises(FileExistsError):
                save_batch([p],output,[(0,0,.5,.5)],3)
            with Image.open(p) as original:
                self.assertEqual(original.getpixel((5,5)),(0,0,0))
