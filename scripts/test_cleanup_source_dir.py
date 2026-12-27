"""Tests (v0.263.2): the download folder is cleaned after an import, also when SABnzbd reported the FILE (not the folder) of the job.
Run:  venv/bin/python scripts/test_cleanup_source_dir.py"""
import atexit
import shutil
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

root = tempfile.mkdtemp()
atexit.register(shutil.rmtree, root, True)  # test files can be large, /tmp is a RAM disk
def job(*parts, files=()):  # noqa: E302
    d = os.path.join(root, *parts); os.makedirs(d, exist_ok=True)
    for f in files: open(os.path.join(d, f), "w").write("x")
    return d

d = job("A"); fi._cleanup_source_dir(os.path.join(d, "A.mp4"), root)
check("reported file, moved away: its empty folder goes", not os.path.exists(d))
d = job("B", "B"); fi._cleanup_source_dir(os.path.join(d, "B.mp4"), root)
check("nested job folders go too", not os.path.exists(os.path.join(root, "B")))
d = job("C", files=["C.nfo"]); fi._cleanup_source_dir(os.path.join(d, "C.mp4"), root)
check("a folder with something left stays, nothing deleted", os.path.exists(os.path.join(d, "C.nfo")))
d = job("D"); fi._cleanup_source_dir(d, root)
check("reported folder, empty: goes (as before)", not os.path.exists(d))
d = job("E", files=["E.mp4"]); fi._cleanup_source_dir(os.path.join(d, "E.mp4"), root)
check("a file that still exists is left alone", os.path.exists(os.path.join(d, "E.mp4")))
fi._cleanup_source_dir(os.path.join(root, "gone.mp4"), root)
check("the downloads root is never removed", os.path.isdir(root))
fi._cleanup_source_dir(os.path.join(root, "cat", "F", "F.mp4"), root)
check("a missing path is no error", os.path.isdir(root))
outside = tempfile.mkdtemp(); fi._cleanup_source_dir(os.path.join(outside, "x.mp4"), root)
check("a path outside the root is not touched", os.path.isdir(outside))
d = job("cat2", "G"); fi._cleanup_source_dir(os.path.join(d, "G.mp4"), root)
check("an empty category folder above goes, the root stays", not os.path.exists(os.path.join(root, "cat2")) and os.path.isdir(root))

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
