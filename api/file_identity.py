"""Which file is it? (v0.339.1)

A library file is identified by its Stash file id and its fingerprints (oshash, md5) plus its size -- the path is only a hint: a rename plugin
changes the name of a file within a second of a scan or a merge (and writes Stash's database directly, so Stash keeps the old path for a while).
Everything that recycles, deletes or renames a library file confirms with `confirm()` that the file at the path IS the file it means, and can find
it with `locate()` when the name changed. A file that cannot be confirmed is left alone.

A "ref" is a dict: {"file_id", "path" (as Stash sees it), "size", "fingerprints": {"oshash", "md5", "phash"}} -- `make_ref()` builds it from a Stash
file record, whatever shape the fingerprints have (list of (type, value) pairs, list of {type, value}, or a dict).
"""
import hashlib
import logging
import os
import struct

logger = logging.getLogger(__name__)

CHUNK = 64 * 1024
_cache = {}
_CACHE_MAX = 4000


class RecycleRefused(RuntimeError):
    """The file at the path is not the file Stash has (or it cannot be confirmed): nothing was moved."""


def _fp_dict(fingerprints):
    out = {}
    if isinstance(fingerprints, dict):
        return {str(k).lower(): str(v) for k, v in fingerprints.items() if v}
    for fp in fingerprints or []:
        if isinstance(fp, dict):
            t, v = fp.get("type"), fp.get("value")
        else:
            t, v = fp
        if t and v:
            out[str(t).lower()] = str(v)
    return out


def make_ref(file, path=None):
    """A ref from a Stash file record ({id, path, size, fingerprints})."""
    return {"file_id": None if file.get("id") is None else str(file["id"]), "path": path or file.get("path"), "size": file.get("size"),
            "fingerprints": _fp_dict(file.get("fingerprints"))}


def oshash(local_path):
    """Stash's oshash: the file size plus the sum of the little-endian 64-bit words of its first and last 64 KiB, 16 hex digits. Files under 128 KiB
    have none here (returns None): their md5 is used."""
    size = os.path.getsize(local_path)
    if size < 2 * CHUNK:
        return None
    key = (local_path, size, os.stat(local_path).st_mtime_ns)
    if key in _cache:
        return _cache[key]
    with open(local_path, "rb") as f:
        head = f.read(CHUNK)
        f.seek(size - CHUNK)
        tail = f.read(CHUNK)
    h = size
    for chunk in (head, tail):
        h += sum(struct.unpack("<%dQ" % (len(chunk) // 8), chunk))
    value = "%016x" % (h & 0xFFFFFFFFFFFFFFFF)
    if len(_cache) >= _CACHE_MAX:
        _cache.clear()
    _cache[key] = value
    return value


def md5(local_path):
    h = hashlib.md5()
    with open(local_path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def confirm(local_path, ref, hash_optional=False):
    """(True, how) when the file at `local_path` is the file `ref` describes, else (False, why). The size alone never confirms: the oshash (or, for a
    file Stash has no oshash of, the md5) has to match as well. `hash_optional` (renames only, nothing is destroyed): a file Stash has no hash of yet
    is confirmed by its size."""
    if not ref:
        return False, "no file record to compare with"
    try:
        if not os.path.isfile(local_path):
            return False, "no such file"
        size = os.path.getsize(local_path)
    except OSError as e:
        return False, str(e)
    if ref.get("size") is not None and int(ref["size"]) != size:
        return False, f"size {size} differs from {ref['size']}"
    fps = ref.get("fingerprints") or {}
    try:
        if fps.get("oshash"):
            mine = oshash(local_path)
            if mine is None:  # too small for an oshash: the md5 decides, when there is one
                if fps.get("md5"):
                    return (True, "md5") if md5(local_path) == fps["md5"].lower() else (False, "md5 differs")
                return False, "too small for an oshash and Stash has no md5"
            return (True, "oshash") if mine == fps["oshash"].lower() else (False, f"oshash {mine} differs from {fps['oshash']}")
        if fps.get("md5"):
            return (True, "md5") if md5(local_path) == fps["md5"].lower() else (False, "md5 differs")
    except OSError as e:
        return False, str(e)
    if hash_optional and ref.get("size") is not None:
        return True, "size (Stash has no hash of this file yet)"
    return False, "Stash has no oshash or md5 of this file (yet)"


def ref_for_path(stash, scene_id, path):
    """The ref of the file at `path` in the Stash scene (id, size, hashes as Stash has them now), or None when Stash cannot say (no such file in the
    scene, a stub without the call, Stash unreachable)."""
    getter = getattr(stash, "scene_files_detail", None)
    if getter is None or scene_id is None:
        return None
    try:
        hit = next((f for f in getter(str(scene_id)) or [] if f["path"] == path), None)
    except Exception:
        logger.exception("file identity: the files of scene %s could not be read", scene_id)
        return None
    return make_ref(hit) if hit else None


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return a == b


def locate(ref, to_local, stash=None, extra_dirs=()):
    """Finds the file `ref` describes. Returns {"ok": True, "local", "how"} or {"ok": False, "why": "missing" | "ambiguous" | "unconfirmable", "detail"}.
    Order: the recorded path; the path Stash reports now for the file id; every file of the same size in the folders around (recorded path, Stash's
    path, `extra_dirs`), confirmed by its hash; Stash's own lookup by oshash. Each candidate has to pass confirm()."""
    if not ref:
        return {"ok": False, "why": "unconfirmable", "detail": "no file record"}
    tried, reasons = [], []

    def ok(local, how):
        good, why = confirm(local, ref)
        if not good:
            reasons.append(f"{os.path.basename(local)}: {why}")
        return good

    recorded = to_local(ref["path"]) if ref.get("path") else None
    if recorded and ok(recorded, "path"):
        return {"ok": True, "local": recorded, "how": "recorded path"}
    tried.append(recorded)
    now_path = None
    if stash is not None and ref.get("file_id") and hasattr(stash, "file_path_by_id"):
        try:
            now_path = stash.file_path_by_id(ref["file_id"])
        except Exception:
            logger.exception("file identity: Stash could not give the path of file %s", ref["file_id"])
    if now_path:
        local = to_local(now_path)
        if local not in tried:
            tried.append(local)
            if ok(local, "stash"):
                return {"ok": True, "local": local, "how": "the path Stash has for the file id"}
    if not (ref.get("fingerprints") or {}).get("oshash") and not (ref.get("fingerprints") or {}).get("md5"):
        return {"ok": False, "why": "unconfirmable", "detail": "Stash has no oshash or md5 of this file, so no file can be told to be it"}
    found = []
    folders = []
    for p in (recorded, to_local(now_path) if now_path else None, *extra_dirs):
        d = p if p in extra_dirs else (os.path.dirname(p) if p else None)
        if d and d not in folders and os.path.isdir(d):
            folders.append(d)
    for d in folders:
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_file() and (ref.get("size") is None or e.stat().st_size == int(ref["size"])) and e.path not in tried:
                    tried.append(e.path)
                    if ok(e.path, "folder"):
                        found.append((e.path, "a file of the same size and hash in the folder"))
            except OSError:
                continue
    oshash_value = (ref.get("fingerprints") or {}).get("oshash")
    if not found and stash is not None and oshash_value and hasattr(stash, "other_files_with_oshash"):
        try:
            for hit in stash.other_files_with_oshash(oshash_value):
                local = to_local(hit["path"])
                if local not in tried:
                    tried.append(local)
                    if ok(local, "oshash"):
                        found.append((local, "Stash's lookup by oshash"))
        except Exception:
            logger.exception("file identity: Stash lookup by oshash failed")
    distinct = []
    for path, how in found:
        if not any(_same_file(path, d[0]) for d in distinct):
            distinct.append((path, how))
    if len(distinct) == 1:
        return {"ok": True, "local": distinct[0][0], "how": distinct[0][1]}
    if distinct:
        return {"ok": False, "why": "ambiguous", "detail": [d[0] for d in distinct]}
    return {"ok": False, "why": "missing", "detail": "; ".join(reasons[:4])}


def describe(ref):
    """The identity of a file in one line, for History / logs."""
    fps = (ref or {}).get("fingerprints") or {}
    bits = [f"Stash file {ref['file_id']}" if (ref or {}).get("file_id") else None, f"{ref['size']} bytes" if (ref or {}).get("size") else None,
            f"oshash {fps['oshash']}" if fps.get("oshash") else None, f"md5 {fps['md5']}" if fps.get("md5") else None]
    return ", ".join(b for b in bits if b) or "no file record"


def rename_checked(old_local, new_local, ref):
    """os.rename after confirm(): {"ok": True} or {"ok": False, "why"}. A file that is not the one Stash has at this path is not renamed."""
    good, why = confirm(old_local, ref, hash_optional=True)
    if not good:
        return {"ok": False, "why": f"not confirmed as the file Stash has ({why})"}
    try:
        os.rename(old_local, new_local)
    except OSError as e:
        return {"ok": False, "why": str(e)}
    return {"ok": True}
