"""Independent Image Renamer launcher."""
from pathlib import Path
import sys

# Allow direct launch from this directory while keeping shared app imports rooted at the repository.
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from image_renamer.window import main
if __name__ == "__main__":
    raise SystemExit(main())
