"""Series list for the Group page tab (v0.120.0): every movie of the series a group belongs to ("Breakin' 'Em In #14" -> all "Breakin' 'Em In N"),
each marked in the library / on the Movies wishlist / available. One or two ThePornDB /movies requests per lookup (the series name without its
number, up to 50 results); "same series" = the title without its trailing number equals the group's AND the studio fits (v0.334.1): short names are
used by several studios for series that have nothing to do with each other. Those are given apart ("others")."""
import re
from datetime import date

import film_repo
import film_stashdb

_NUMBER = re.compile(r"(\d+)\s*$")


def _number(title):
    m = _NUMBER.search((title or "").replace("#", " ").strip())
    return int(m.group(1)) if m else None


_LOCAL_KEY = re.compile(r"^(.*?\S)(?:\s*#\s*|\s+(?:vol(?:ume)?\.?|part|no\.?)\s*|\s+)(\d+)\b", re.I)


def _local_keys(name):
    """Comparable keys of a local group name: the whole name, and -- the shop imports left junk behind the number ("Breakin' 'Em In #7
    - On Sale! One Day Flash Sale") -- the series plus the FIRST number."""
    keys = {film_stashdb.series_key(name)}
    m = _LOCAL_KEY.match((name or "").strip())
    if m:
        keys.add(film_stashdb.series_key(f"{m.group(1)} {m.group(2)}"))
    return keys


# Words of studio names that say nothing about who it is ("Vouyer Media" and "Vouyer Productions" are one, "Rosebud Video" and "Vivid Video" are not).
_GENERIC = set("the a and of video videos media production productions picture pictures entertainment film films movie movies studio studios "
               "porn xxx adult classic classics network group inc llc ltd com digital home company co international dvd".split())


def _studio_words(name):
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return frozenset(w for w in words if w not in _GENERIC and len(w) > 2) or frozenset(["".join(words)] if words else [])


def _site_names(rec):
    """The studio of a ThePornDB record with its parent and network."""
    site = rec.get("site") or {}
    return [n for n in [site.get("name"), *((site.get(k) or {}).get("name") for k in ("parent", "network") if isinstance(site.get(k), dict))] if n]


def _rec_words(rec):
    return frozenset().union(*(_studio_words(n) for n in _site_names(rec)))


def _day(text):
    try:
        d = date.fromisoformat((text or "")[:10])
        return d if d.year > 1900 else None
    except ValueError:
        return None


def _own_record(records, group):
    """Which record is the group's own movie when the studio does not say it: the same number and a date at most a year away, else the only one
    with the same number and nearly the same length."""
    same = [r for r in records if _number(r.get("title")) == _number(group.get("name"))]
    day = _day(group.get("date"))
    dated = sorted(((abs((_day(r.get("date")) - day).days), i) for i, r in enumerate(same) if day and _day(r.get("date"))))
    if dated and dated[0][0] <= 366:
        return same[dated[0][1]]
    minutes = group.get("group_minutes") or group.get("file_minutes")
    fits = [r for r in same if minutes and r.get("duration") and abs(r["duration"] / 60 / minutes - 1) <= 0.05]
    return fits[0] if len(fits) == 1 else None


def own_record(found, group):
    """The record of the group's own movie in a lookup(), None when it is not certain."""
    if not found["studio_known"]:
        return None
    same = [r for r in found["records"] if _number(r.get("title")) == _number(group.get("name"))]
    return _own_record(same, group) or (same[0] if len(same) == 1 else None)


def split_by_studio(records, group):
    """(records of the group's series, records of other studios, known?). Studios belong together when they share a parent / network or a telling
    word of their names; a series goes on under a new label ("Vouyer Media" -> "Vince Vouyer Unleashed"), so this is followed from record to record.
    known False = neither the studio nor the movie itself tells which of the series it is: everything is returned as its own."""
    words = set(_studio_words(group.get("studio")))
    if not any(words & _rec_words(r) for r in records):
        own = _own_record(records, group)
        words = set(_rec_words(own)) if own else set()
    if not words:
        return list(records), [], False
    left, grew = list(records), True
    while grew:
        hit = [r for r in left if not _rec_words(r) or words & _rec_words(r)]
        left = [r for r in left if r not in hit]
        grew = bool(hit)
        for r in hit:
            words |= _rec_words(r)
    return [r for r in records if r not in left], left, True


def _fold(records, studio=None):
    """ThePornDB often has a second, thinner entry for the same number (no apostrophe in the title, 0 min, few performers, a later date): the best one
    per number stays -- the group's own studio unless it is much shorter, then the longest, then most performers -- with how many were folded away.
    Without a number: one per year."""
    groups = {}
    for r in records:
        n = _number(r.get("title"))
        groups.setdefault((n is None, n if n is not None else (r.get("date") or "")[:4]), []).append(r)
    own, out = film_repo.norm_title(studio or ""), []
    for key in sorted(groups):
        rows = groups[key]
        longest = max((r.get("duration") or 0) for r in rows)
        best = max(rows, key=lambda r: (bool(own) and film_repo.norm_title((r.get("site") or {}).get("name") or "") == own
                                        and (r.get("duration") or 0) >= 0.6 * longest, r.get("duration") or 0, len(r.get("performers") or [])))
        best["_folded"] = len(rows) - 1
        out.append(best)
    return out


def lookup(client, group_name, per_page=25, pages=2, group=None):
    """The raw ThePornDB records of the same series, sorted by number then year. `group`: {name, studio, date, group_minutes, file_minutes} tells the
    series of its studio from namesakes. Returns {"text", "records", "others", "studio_known", "more"}; others = the same name from other studios."""
    text = film_stashdb.search_text(group_name)
    results = []
    for page in range(1, pages + 1):  # ThePornDB gives at most 25 a page
        resp = client._get("/movies", params={"q": text, "per_page": per_page, "page": page})
        resp.raise_for_status()
        found = resp.json().get("data") or []
        results += found
        if len(found) < per_page:
            break
    key = film_repo.norm_title(text)
    same = [r for r in results if key and film_repo.norm_title(film_stashdb.search_text(r.get("title"))) == key]
    own, others, known = split_by_studio(same, {"name": group_name, **(group or {})})
    by_studio = {}
    for r in others:
        by_studio.setdefault(film_repo.norm_title((r.get("site") or {}).get("name") or ""), []).append(r)
    return {"text": text, "records": _fold(own, (group or {}).get("studio")), "others": [r for k in sorted(by_studio) for r in _fold(by_studio[k])],
            "studio_known": known, "more": len(results) >= per_page * pages}


def groups_by_key(local_groups):
    by_key = {}
    for g in sorted(local_groups, key=lambda g: -g["files"]):  # a group with files wins over an empty one of the same movie
        for key in _local_keys(g["name"]):
            by_key.setdefault(key, []).append(g)
    return by_key


def local_group(by_key, rec):
    """The Stash group of a record: the same series key + number. A namesake is passed over: another studio AND a year that does not fit (both known;
    one of them alone is often just written differently)."""
    day, words = _day(rec.get("date")), _rec_words(rec)
    for g in by_key.get(film_stashdb.series_key((rec.get("title") or "").strip()), []):
        gday, gwords = _day(g.get("date")), _studio_words(g.get("studio"))
        if day and gday and words and gwords and not words & gwords and abs(day.year - gday.year) > 1:
            continue
        return g
    return None


def describe(db, records, local_groups):
    """Rows for the UI. `local_groups`: [{id, name, files, studio, date}] of the Stash groups. state: library (a group with the same series key + number
    exists; files 0 = an empty group), wishlist (a Movies wishlist row), available."""
    by_key = groups_by_key(local_groups)
    items = []
    for rec in records:
        title = (rec.get("title") or "").strip()
        date = rec.get("date") or ""
        year = int(date[:4]) if date[:4].isdigit() else None
        group = local_group(by_key, rec)
        wanted = film_repo.find_duplicate(db, rec.get("id"), title, year)
        state = "library" if group and group["files"] else ("wishlist" if wanted else ("empty-group" if group else "available"))
        items.append({"tpdb_id": rec.get("id"), "title": title, "year": year, "number": _number(title),
                      "minutes": round((rec.get("duration") or 0) / 60, 1) or None, "site": (rec.get("site") or {}).get("name"),
                      "image_url": rec.get("poster") if isinstance(rec.get("poster"), str) else None,
                      "url": film_repo.tpdb_url(rec.get("slug")), "state": state, "folded": rec.get("_folded") or 0,
                      "group_id": group["id"] if group else None, "group_files": group["files"] if group else None, "film_id": wanted})
    return items
