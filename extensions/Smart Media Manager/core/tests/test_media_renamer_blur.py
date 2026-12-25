import tempfile
import unittest
from pathlib import Path
from PIL import Image
from smart_media_manager.media_renamer import (collect, plan, copy_transaction, rename_transaction,
    undo_batch, detect_groups, plan_groups, DetectedGroup)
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

    def test_detect_groups_getty_cleaning_and_nested_media(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a = root / "12,345 Aaron Rodgers Photos and High-Res Pictures - Getty Images"
            (a / "interviews").mkdir(parents=True)
            (a / "a.jpg").write_bytes(b"a")
            (a / "interviews" / "b.mp4").write_bytes(b"b")
            ignored = root / "Renamed Media"
            ignored.mkdir()
            (ignored / "old.jpg").write_bytes(b"old")
            groups = detect_groups(root, "Images + videos", recursive=True, output=root / "Renamed Media")
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0].keyword, "Aaron Rodgers")
            self.assertEqual({p.suffix for p in groups[0].sources}, {".jpg", ".mp4"})

    def test_editable_group_keyword_and_grouped_copy_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); source = root / "source"; source.mkdir(); output = root / "out"
            folder = source / "Original Person"; folder.mkdir()
            one = folder / "a.jpg"; one.write_bytes(b"a")
            two = folder / "b.mp4"; two.write_bytes(b"b")
            groups = detect_groups(source, recursive=True)
            edited = [DetectedGroup(groups[0].folder, "Edited Keyword", groups[0].sources)]
            items = plan_groups(edited, 1, True, output, source)
            self.assertEqual([item.target.name for item in items], ["Edited Keyword 1.jpg", "Edited Keyword 2.mp4"])
            self.assertTrue(all(item.target.parent == output / "Edited Keyword" for item in items))

    def test_detection_can_exclude_nested_folders(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); folder = root / "Person"; folder.mkdir()
            (folder / "top.jpg").write_bytes(b"top")
            nested = folder / "nested"; nested.mkdir()
            (nested / "inside.jpg").write_bytes(b"inside")
            groups = detect_groups(root, recursive=False)
            self.assertEqual([p.name for p in groups[0].sources], ["top.jpg"])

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
