"""Folder / file base name of a film: "<Title> (<Year>)" -- the layout of the film import (film_import.folder_name) and of the library's Movies/ folder.
Used for a Stash GROUP (a movie scene that was grouped by hand or by a scraper): the title may already end in " (YYYY)" and may be sorted
("Example Parody, The"); the year comes from that suffix or from the group's date."""
import os
import re

_YEAR_SUFFIX = re.compile(r"\s*\((\d{4})\)\s*$")
_SORTED_ARTICLE = re.compile(r"^(.*),\s*(The|A|An)$", re.I)


def safe(name):
    t = re.sub(r'[\\/:*?"<>|]', " ", name or "")
    return re.sub(r"\s+", " ", t).strip().rstrip(".")


MAX_BASE_BYTES = 150  # "<Title> (<Year>)" is the folder name AND the start of the file name (+ " - part N", the quality, the extension): well below 255 bytes


def with_year(title, year):
    """"<Title> (<Year>)" with the TITLE shortened (at a word boundary, "..." at the end) when the whole would exceed MAX_BASE_BYTES."""
    suffix = f" ({year})" if year else ""
    room = MAX_BASE_BYTES - len(suffix.encode("utf-8"))
    if len(title.encode("utf-8")) > room:
        cut = title.encode("utf-8")[:max(8, room - 3)].decode("utf-8", errors="ignore")
        if " " in cut and len(cut) > room // 2:
            cut = cut[:cut.rfind(" ")]
        title = cut.rstrip(" .-,") + "..."
    return f"{title}{suffix}"


def base_name(group_name, group_date=None):
    """"<Title> (<Year>)", the title shortened to fit (kept for callers that want just that; the templates below are what the library uses)."""
    title, year = split_title_year(group_name, group_date)
    return with_year(title, year)


# ---------- movie naming templates (v0.194.0) ----------
# The same template language as the scene formats (optional parts < >, replace-words rules; see file_naming.py), with movie tokens. The folder format
# starts with the library folder for films ("Movies/...") and may use any token; the defaults reproduce the layout before there were templates.
import file_naming  # noqa: E402

DEFAULT_FOLDER_FORMAT = "Movies/{Movie Title}< ({Movie Year})>"
DEFAULT_FILE_FORMAT = "{Movie Title}< ({Movie Year})>< - part {Part Number}> {Quality Full}"
MOVIE_TOKENS = [
    ("Movie Title", "The film's title (the group's name without a trailing year; \"Foo, The\" becomes \"The Foo\")."),
    ("Movie Year", "The release year (from the title's \"(YYYY)\" or the date); empty when unknown."),
    ("Part Number", "The scene number of a film with several scenes/discs (\"2\"); empty for a one-file film."),
    ("Studio Title", "The studio of the film, when known."),
    ("Quality Full", "Source and resolution, e.g. \"WEBDL-1080p\"."),
    ("Source", "The source part of the quality (\"WEBDL\")."),
    ("Resolution", "The resolution part of the quality (\"1080p\")."),
]


# Edition / format notes in a film's name, e.g. "(DVD + Blu-ray Combo)", "[Unrated]", "(Director's Cut)": no part of the film's title, they are kept
# out of the folder and file names (v0.202.1). Only a (...) or [...] whose words are ALL such notes is removed; "(2010)" or "(Part 2)" stay.
_EDITION_WORDS = {
    "dvd", "blu", "ray", "bluray", "bd", "hd", "uhd", "4k", "combo", "pack", "edition", "version", "unrated", "uncut", "remastered", "directors",
    "director's", "cut", "special", "collectors", "collector's", "digital", "download", "disc", "discs", "set", "box", "limited", "extended", "deluxe",
    "anniversary", "hdtv", "web", "webrip", "dl", "rip", "dvdrip", "1080p", "720p", "2160p", "full", "and", "2disc", "3disc", "xxx", "explicit",
}
_BRACKET_GROUP = re.compile(r"\s*[\(\[]([^\(\)\[\]]*)[\)\]]")


def is_edition_note(text):
    words = re.findall(r"[A-Za-z0-9']+", text or "")
    if not words:
        return False
    keyword = [w for w in words if w.lower() in _EDITION_WORDS]
    rest = [w for w in words if w.lower() not in _EDITION_WORDS]
    return bool(keyword) and all(w.isdigit() and len(w) <= 2 for w in rest)  # "(2 Disc Set)": a small number beside the keywords is fine


def strip_edition_tags(name):
    """The name without its edition/format notes; unchanged when there are none or when nothing would be left."""
    cleaned = _BRACKET_GROUP.sub(lambda m: "" if is_edition_note(m.group(1)) else m.group(0), name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned if cleaned else (name or "")


def split_title_year(group_name, group_date=None):
    """(title, year): the name without a trailing " (YYYY)", a sorted article put back in front; the year from that suffix, else from the date.
    Edition notes like "(DVD + Blu-ray Combo)" are dropped first."""
    name = strip_edition_tags((group_name or "").strip())
    year = None
    m = _YEAR_SUFFIX.search(name)
    if m:
        year, name = m.group(1), name[:m.start()]
    elif group_date and re.match(r"^\d{4}", group_date):
        year = group_date[:4]
    m = _SORTED_ARTICLE.match(name.strip())
    if m:
        name = f"{m.group(2)} {m.group(1)}"
    return safe(name), year


def movie_tokens(title, year, part_number, quality_full, studio="", options=None):
    source, _, resolution = (quality_full or "").partition("-")
    title = strip_edition_tags(title or "")
    tokens = {"Movie Title": title or "", "Movie Year": str(year) if year else "", "Part Number": str(part_number) if part_number else "",
              "Studio Title": studio or "", "Quality Full": quality_full or "", "Source": source if resolution else "", "Resolution": resolution}
    return file_naming.apply_replacements(tokens, (options or {}).get("replacements"))


def render_movie_path(folder_format, filename_format, tokens, extension):
    """The path of a film file RELATIVE to the library root: <folder format>/<file format><extension>."""
    return file_naming.render_path(folder_format or DEFAULT_FOLDER_FORMAT, filename_format or DEFAULT_FILE_FORMAT, tokens, extension, title_token="Movie Title")


def movie_roots(library_root, folder_format):
    """The library folders that hold films: Movies/ and movies/ (as always) plus the first folder of the template, e.g. "/data/Films/"."""
    root = (library_root or "/data").rstrip("/")
    first = (folder_format or DEFAULT_FOLDER_FORMAT).split("/")[0]
    roots = [f"{root}/Movies/", f"{root}/movies/"]
    if first and "{" not in first and "<" not in first and f"{root}/{first}/" not in roots:
        roots.append(f"{root}/{first}/")
    return tuple(roots)


# ---- the name a film FOLDER gives (v0.296.0): a folder that holds one film names it better than a shortened or random file name ----

_COLLECTION_FOLDERS = {"german", "classic", "classics", "foreign", "sample", "samples", "unsorted", "new", "misc", "movies", "vr"}
_RELEASE_TAG = re.compile(r"(?i)(?<![a-z0-9])(?:\d{3,4}p|vr180|web-?dl|web-?rip|dvd-?rip|blu-?ray|bd-?rip|hd-?rip|x26[45]|h26[45]|xvid)(?![a-z0-9])")
_BEFORE_TAG = re.compile(r"(?i)(?:\s(?:xxx|german|french|italian|remastered|split scenes|web|proper|repack))+$")
_PART_TAIL = re.compile(r"(?i)(?:[\s._-]*(?:scene|sc|cd|disc|disk|part|pt))?[\s._-]*\d+$|[\s._-]+[a-d]$")
_EDITION_TAIL = re.compile(r"(?i)\s+(?:(?:pov|special|collector'?s|anniversary|limited|extended)\s+edition|edition|director'?s cut|uncut|remastered)$")


def release_title(name):
    """(title, year) of a folder name; a release name ("Some.Film.3.XXX.720p.WEBRip-GRP") loses its technical tail."""
    text = (name or "").strip()
    year = None
    if " " not in text or _RELEASE_TAG.search(text):
        y = re.search(r"(?<!\d)(19[5-9]\d|20[0-4]\d)(?!\d)", text)
        text = re.sub(r"\[[^\]]*\]", " ", text)
        text = re.sub(r"\s+", " ", re.sub(r"[._]+", " ", text)).strip()
        m = _RELEASE_TAG.search(text)
        if m:
            text = _BEFORE_TAG.sub("", text[:m.start()].rstrip(" -(["))
            year = y.group(1) if y else None
    return text.strip(" -"), year


def folder_title(folder, roots, videos):
    """(title, year) when this folder names ONE film, else None. `videos`: the paths of every video at or below the folder. Not a movie root,
    not a collection ("German", "_UNMATCHED", a folder with sub folders or with different films in it), not a mere code ("XY7_720_2021")."""
    folder = (folder or "").rstrip("/")
    leaf = os.path.basename(folder)
    if not leaf or leaf.startswith("_") or leaf.lower() in _COLLECTION_FOLDERS or any(folder == r.rstrip("/") for r in roots):
        return None
    if not videos or any(os.path.dirname(v) != folder for v in videos):
        return None
    if len({_PART_TAIL.sub("", os.path.splitext(os.path.basename(v))[0]).lower() for v in videos}) > 1:
        return None
    title, year = release_title(leaf)
    return (title, year) if re.search(r"[^\W\d_]{3}", title) else None


def without_edition(title):
    """'Some Film 3 POV Edition' -> 'Some Film 3' (the second try of a movie search that found nothing)."""
    return _EDITION_TAIL.sub("", (title or "").strip())
