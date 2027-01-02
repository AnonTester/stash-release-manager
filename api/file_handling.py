"""File handling (v0.339.0): does this sidecar name and move the files of the library, or only deliver downloads to an inbox?

"on": a finished download is named after the scene's data and moved into the library's folder scheme; Import folder, Organize
      library and the Organized hook rename / move files.
"off": downloads are verified and tagged but stay in an INBOX folder inside a Stash library (default <library root>/srm-inbox, beside the scenes folder), one folder per
      download named after the release, with the original file name. Import folder and Organize library can still make plans (dry run), Apply is refused;
      the Organized hook cannot move. Another tool (a renamer plugin) names the files.
Not answered yet ("" / unset): behaves as "on", so an existing install changes nothing until the user decides (one-time question in the plugin).
A NEW installation starts with "off" (seed_new_install).

The inbox is never the folder a download client writes to: it is a copy (hardlink) of the video and its subtitles only, and the client keeps its own files.
"""
import os
import re

OFF_TEXT = ("File handling is off (Settings > Import & Naming > File handling): downloads stay in the inbox and nothing here renames or moves files. "
            "Switch it on to use this.")
SUBTITLE_EXTENSIONS = (".srt", ".ass", ".ssa", ".vtt", ".sub", ".idx", ".sup")
_WORD = re.compile(r"[A-Za-z]{3,}")


def mode(setting):
    """"on" or "off"; a question nobody answered yet counts as "on"."""
    return "off" if (setting("file_handling") or "").strip() == "off" else "on"


def seed_new_install(db):
    """A new installation (no database existed before) starts with file handling OFF: downloads go to the inbox until the user switches naming and moving on.
    An existing installation is never touched (its unanswered state keeps counting as "on")."""
    with db.connect() as conn:
        conn.execute("INSERT INTO setting (key, value) VALUES ('file_handling', 'off') ON CONFLICT (key) DO NOTHING")


def answered(setting):
    return (setting("file_handling") or "").strip() in ("on", "off")


def enabled(setting):
    return mode(setting) == "on"


def refusal(setting):
    """None when files may be named / moved; else {"error"} -- for every function that renames or moves library files (Apply, hook, manual moves)."""
    return None if enabled(setting) else {"error": OFF_TEXT}


def upgrade_placement(setting):
    """Where an upgrade goes while file handling is off: "target" = next to the file it replaces (default), "inbox" = stays in the inbox."""
    return "inbox" if (setting("upgrade_placement") or "").strip() == "inbox" else "target"


def _root(setting):
    return (setting("whisparr_root_folder_path") or "/data").rstrip("/")


def default_inbox(setting):
    """<library root>/srm-inbox: next to the scenes folder, never inside it (the user's own folder structure stays untouched)."""
    return f"{_root(setting)}/srm-inbox"


def inbox_remote(setting):
    """The inbox as Stash sees it (the same path space as the library root setting)."""
    return (setting("inbox_folder") or "").strip().rstrip("/") or default_inbox(setting)


def inbox_local(setting, local_media_mount):
    """The inbox on this machine, or None when it is not below the library root (then it cannot be mapped)."""
    remote, root = inbox_remote(setting), _root(setting)
    if not remote.startswith(root + "/") or ".." in remote.split("/"):
        return None
    return local_media_mount.rstrip("/") + remote[len(root):]


def _safe_name(text, limit=200):
    """A release title as a folder / file name: no characters a name cannot have, no trailing dots or spaces, at most `limit` bytes."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    while len(name.encode("utf-8")) > limit:
        name = name[:-1]
    return name.strip(" .")


def _stem_words(text):
    return {w.lower() for w in _WORD.findall(text or "")}


def is_obfuscated(file_name, release_title):
    """True when the file's name has nothing to do with the release (usenet posts are often renamed to random letters): no shared word of 3+ letters."""
    if not release_title:
        return False
    return not (_stem_words(os.path.splitext(file_name)[0]) & _stem_words(release_title))


def file_name_for(file_name, release_title):
    """The name the video keeps in the inbox: its own, unless it is obfuscated, then the release title."""
    ext = os.path.splitext(file_name)[1]
    if release_title and is_obfuscated(file_name, release_title):
        return (_safe_name(release_title) or os.path.splitext(file_name)[0]) + ext
    return file_name


def unique_folder(inbox_dir, release_title, fallback, exists=os.path.exists):
    """<inbox>/<release title>, or " (2)", " (3)" ... when that folder exists (another download of the same name: never merged or overwritten)."""
    base = _safe_name(release_title) or _safe_name(fallback) or "download"
    candidate, n = base, 1
    while exists(os.path.join(inbox_dir, candidate)):
        n += 1
        candidate = f"{base} ({n})"
    return os.path.join(inbox_dir, candidate)


def subtitle_files(search_dir):
    """Subtitle files under the download's folder (two levels deep), sorted; a single-file download has none."""
    if not os.path.isdir(search_dir):
        return []
    found = []
    base_depth = search_dir.rstrip("/").count("/")
    for folder, dirs, names in os.walk(search_dir):
        if folder.rstrip("/").count("/") - base_depth >= 2:
            dirs[:] = []
        found += [os.path.join(folder, n) for n in names if n.lower().endswith(SUBTITLE_EXTENSIONS)]
    return sorted(found)


def subtitle_target_name(subtitle_name, source_video_name, target_video_name):
    """A subtitle that belongs to the video (same stem start) follows the video's new name; others keep theirs."""
    src_stem, new_stem = os.path.splitext(source_video_name)[0], os.path.splitext(target_video_name)[0]
    if src_stem != new_stem and subtitle_name.startswith(src_stem):
        return new_stem + subtitle_name[len(src_stem):]
    return subtitle_name


def sweep_inbox(inbox_dir):
    """Removes the empty folders below the inbox (a renamer or Organize moved the file out), never the inbox itself. Returns the folders removed."""
    removed = []
    if not inbox_dir or not os.path.isdir(inbox_dir):
        return removed
    for folder, _dirs, _names in os.walk(inbox_dir, topdown=False):
        if os.path.abspath(folder) == os.path.abspath(inbox_dir):
            continue
        try:
            if not os.listdir(folder):
                os.rmdir(folder)
                removed.append(folder)
        except OSError:
            pass
    return removed
