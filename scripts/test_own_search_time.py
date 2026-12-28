"""When a wishlist release gets its own indexer search in RSS mode, and `own_search_from` on the rows that only the feed looked at (v0.287.0)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
from search_sources import next_own_search_at  # noqa: E402
import routers.releases as releases  # noqa: E402

now = datetime.now(timezone.utc)
stamp = lambda d: d.strftime("%Y-%m-%d %H:%M:%S")
fresh = {"handoff_at": stamp(now - timedelta(hours=2))}
assert next_own_search_at(fresh) - now < timedelta(hours=23)
old = {"handoff_at": stamp(now - timedelta(days=30)), "last_targeted_search_at": stamp(now - timedelta(days=1))}
assert next_own_search_at(old) - now > timedelta(days=5)  # weekly after the first week
assert next_own_search_at({}) is None

settings = {"search_mode": "rss"}
releases.get_setting_value = lambda db, key, default=None: settings.get(key, default)
releases.resolve_whisparr_scope_preset = lambda db: "no_whisparr"
row = lambda **kw: {"status": "sent_to_whisparr", "last_search_result": None, "download_job_id": None, **fresh, **kw}
rows = [row(), row(last_search_result="needs_review"), row(download_job_id="x"), row(status="new")]
releases._add_own_search_times({"rows": rows})
assert rows[0]["own_search_from"].endswith("Z")
assert not any("own_search_from" in r for r in rows[1:])

settings["search_mode"] = "polling"
rows = [row()]
releases._add_own_search_times({"rows": rows})
assert "own_search_from" not in rows[0]
print("OK")
