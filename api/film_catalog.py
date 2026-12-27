"""The movie back catalogue of a studio (v0.279.0): what ThePornDB lists for one studio, loaded by year on request.

The movie counterpart of the scenes' "Missing from Catalog". A loaded movie the library does not have becomes a film_want row
(status 'suggested', source 'catalog'), so accepting and dismissing work like everywhere else; those rows are listed under
Discover > Movies > Back catalogue, not under New releases. What was loaded is kept (kept_lists), so the studio page shows it again
without a request. One request per 25 movies (ThePornDB's limit)."""
import film_feed
import film_repo
import film_series
import film_stashdb
import kept_lists
import watchlist_repo

SOURCE = "catalog"
MAX_PAGES = 40  # per year, or for "all years": 1000 movies


def _name(uuid):
    return f"film_catalog:{uuid}"


def _slim(rec):
    fields = film_feed.movie_fields(rec)
    return {"tpdb_id": rec.get("id"), "title": fields["title"], "year": fields["year"], "date": fields["release_date"],
            "minutes": fields["duration_min"], "image_url": fields["image_url"], "url": film_repo.tpdb_url(rec.get("slug")),
            "description": (rec.get("description") or "")[:1500], "performers": fields["performers"],
            "tags": [t.get("name") for t in (rec.get("tags") or []) if isinstance(t, dict) and t.get("name")]}


def _fetch(client, native_id, year):
    """(records, requests, truncated) of one studio, one year or all of them."""
    records, page = [], 1
    while True:
        params = {"site_id": native_id, "orderBy": "recently_released", "per_page": 25, "page": page}
        if year:
            params["year"] = int(year)
        resp = client._get("/movies", params=params)
        resp.raise_for_status()
        found = resp.json().get("data") or []
        records += found
        if len(found) < 25:
            return records, page, False
        if page >= MAX_PAGES:
            return records, page, True
        page += 1


def _groups(local_groups):
    by_key = {}
    for g in sorted(local_groups, key=lambda g: -g["files"]):  # a group with files wins over an empty one of the same movie
        for key in film_series._local_keys(g["name"]):
            by_key.setdefault(key, g)
    return by_key


def window(db, local_id):
    """The date window of the studio (the same one its scenes use), or None when the studio is not on the watchlist."""
    if not local_id:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM watchlist WHERE entity_type = 'studio' AND local_id = ? "
                           "ORDER BY provider = 'theporndb' DESC LIMIT 1", (int(local_id),)).fetchone()
    if not row:
        return None
    entry = dict(row)
    w_from, w_until, is_default = watchlist_repo.effective_window(db, entry)
    return {"from": w_from, "until": w_until, "own_from": entry.get("auto_handoff_from"), "from_is_default": is_default,
            "provider": entry["provider"], "stashdb_id": entry["stashdb_id"]}


def load(db, client, uuid, years, local_groups, date_window=None):
    """Reads the chosen years (an empty list: all) from ThePornDB, keeps them and adds the missing ones as catalog suggestions."""
    kept = stored(db, uuid)
    native = kept.get("native_id") or client.resolve_native_id("studio", uuid)
    groups = _groups(local_groups)
    records, requests, truncated = [], 0, False
    for year in (sorted(set(years), reverse=True) or [None]):
        found, asked, cut = _fetch(client, native, year)
        records += found
        requests += asked
        truncated = truncated or cut
    added = 0
    movies = dict(kept.get("movies") or {})
    for rec in records:
        slim = _slim(rec)
        if not slim["tpdb_id"] or not slim["title"]:
            continue
        if date_window and not watchlist_repo.in_window(slim["date"], date_window["from"], date_window["until"]):
            continue
        movies[slim["tpdb_id"]] = slim
        group = groups.get(film_stashdb.series_key(slim["title"]))
        if group and group["files"]:
            continue
        fields = film_feed.movie_fields(rec)
        if film_repo.find_duplicate(db, slim["tpdb_id"], slim["title"], slim["year"]):
            continue
        if group:  # an empty Stash group of this movie is used at the import
            fields["stash_group_id"] = str(group["id"])
        _, created = film_repo.add(db, **fields, source=SOURCE, source_ref=str(native), status="suggested")
        added += int(created)
    limited = bool(date_window and (date_window["from"] or date_window["until"]))
    loaded = set(kept.get("years") or []) | {int(y) for y in years}
    if limited and not years:  # "All years" inside a window is not the whole studio: mark the years that came
        loaded |= {m["year"] for m in movies.values() if m.get("year")}
    data = {"native_id": native, "movies": movies, "years": sorted(loaded), "all_years": bool(kept.get("all_years")) or (not years and not limited)}
    kept_lists.get(db, _name(uuid), lambda: data, refresh=True)
    return {"added": added, "requests": requests, "truncated": truncated}


def stored(db, uuid):
    return kept_lists.get(db, _name(uuid), lambda: {})[0] or {}


def view(db, uuid, local_groups):
    """The kept movies of a studio with their state now: library / wishlist / dismissed / missing."""
    kept = stored(db, uuid)
    groups = _groups(local_groups) if kept.get("movies") else {}
    items = []
    for movie in (kept.get("movies") or {}).values():
        group = groups.get(film_stashdb.series_key(movie["title"]))
        row_id = film_repo.find_duplicate(db, movie["tpdb_id"], movie["title"], movie["year"])
        row = film_repo.get(db, row_id) if row_id else None
        status = (row or {}).get("status")
        if status == "imported" or (group and group["files"]):
            state = "library"
        elif status in ("wanted", "grabbed", "import_failed"):
            state = "wishlist"
        elif status == "dismissed":
            state = "dismissed"
        else:
            state = "missing"
        extra = {key: (row or {}).get(key) or movie.get(key) or empty for key, empty in (("description", ""), ("tags", []), ("performers", []))}
        items.append({**movie, **extra, "state": state, "film_id": row["id"] if row else None,
                      "group_id": (row or {}).get("imported_group_id") or (group["id"] if group and group["files"] else None)})
    items.sort(key=lambda m: (m.get("date") or "", m["title"]), reverse=True)
    return {"items": items, "years": kept.get("years") or [], "all_years": bool(kept.get("all_years"))}
