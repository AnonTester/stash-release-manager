"""Tests (v0.265.1): the search knows every name the scene's studio goes by.
Real cases (neutral names): releases led by the studio itself plus an episode code ("Studio.E74.<performer>.<title>"), by a platform
("Platform.2026.Studio.<performer>.<title>"), with only the performer's FIRST name ("Studio.26.12.03.<First>.XXX"), posted under another
studio's name (learned from our own imports), and performer queries that paired the studio's regular male performer with the woman.
Run:  venv/bin/python scripts/test_studio_posting_names.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import indexer_search as ix  # noqa: E402
import release_repo as rr  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

P = lambda t, d, perf, rel, sn=(): ix._candidate_plausible(t, d, perf, rel, sn)  # noqa: E731
STUDIO = ("Quiet Lane",)

# --- 1. the studio's own name, platforms and episode codes are not foreign words
T, D, CAST = "Jane Roe Returns For More", "2021-01-27", ["Jane Roe", "John Doe"]
REL = "QuietLane.E74.Jane.Roe.Returns.For.More.XXX.2160p.MP4-GRP"
check("before: studio + episode code were two foreign words", not P(T, D, CAST, REL))
check("with the studio known: accepted", P(T, D, CAST, REL, STUDIO))
REL2 = "Fansly.2026.QuietLane.Jane.Roe.Returns.For.More.XXX.MP4-GRP"
check("a platform in front of the studio is not foreign", P(T, "2026-01-27", CAST, REL2, STUDIO))
check("... but only with the studio known (old rule unchanged)", not P(T, "2026-01-27", CAST, REL2))
check("... and a year in the name that is not the scene's still refuses", not P(T, D, CAST, REL2, STUDIO))
check("a possessive of a known name is not foreign", P("John Doe Interrupts Jane Roe's Reading", "2026-11-29", ["Jane Roe", "John Doe"],
                                                     "LegalPorno.2026.QuietLane.Jane.Roe.John.Doe.Interrupts.Roes.Reading.XXX", STUDIO))
check("an episode code after the title is not foreign", P("Playing the Piano Ends Well", "2026-09-17", ["Jane Roe"],
                                                         "LegalPorno.Jane.Roe.Playing.the.Piano.Ends.Well.SS023.1080p", STUDIO))

# --- 2. never another name: the one tolerated word must not let ANOTHER performer through
T2 = "omg the latest one"
check("same-title episode of another girl stays refused", not P(T2, "2026-10-14", ["Stella Doe"], "QuietLane.Melody.Omg.The.Latest.One.1080p", STUDIO))
check("an unknown site + siterip stays refused", not P("Horny For More", "2026-09-27", [], "othersite.siterip.part.12_horny.for.more_1080p", STUDIO))
check("a name carrying another date stays refused", not P("v", "2026-10-18", ["Jane Roe", "John Doe"],
                                                        "Fansly.21.07.21.QuietLane.Jane.Roe.and.John.Doe.1080p", STUDIO))

# --- 3. first name only: studio + EXACT date + first name of a credited performer
T3, D3 = "Walked In, Walked Out", "2026-12-03"
check("studio + exact date + first name: accepted", P(T3, D3, ["Annabel West"], "QuietLane.26.12.03.Annabel.XXX.2160p.MP4-GRP", STUDIO))
check("... not without the studio known", not P(T3, D3, ["Annabel West"], "QuietLane.26.12.03.Annabel.XXX.2160p.MP4-GRP"))
check("... not a day off (that stays a review case)", not P(T3, D3, ["Annabel West"], "QuietLane.26.12.04.Annabel.XXX.2160p.MP4-GRP", STUDIO))
check("... not under another studio's name", not P(T3, D3, ["Annabel West"], "OtherPlace.26.12.03.Annabel.XXX.2160p.MP4-GRP", STUDIO))
check("... not with another first name", not P(T3, D3, ["Annabel West"], "QuietLane.26.12.03.Melody.XXX.2160p.MP4-GRP", STUDIO))
check("... not with a short first name (4 letters)", not P(T3, D3, ["Anna West"], "QuietLane.26.12.03.Anna.XXX.2160p.MP4-GRP", STUDIO))
check("... not when something foreign follows", not P(T3, D3, ["Annabel West"], "QuietLane.26.12.03.Annabel.And.Melody.XXX.2160p", STUDIO))

# --- 3b. a performer-only query finds releases of OTHER studios: date + performer there only when nothing else is left
M = ix.MaleName
check("other studio, same day, the performer + another performer: refused",
      not P("Blonde Doll Story", "2026-01-22", ["Jane Roe", M("John Doe")], "OtherPlace.26.01.22.Jane.Roe.And.Kitty.XXX.1080p.MP4-GRP", STUDIO))
check("other studio, same day, another scene's title: refused",
      not P("Some Interview Day", "2026-10-11", ["Jane Roe", "Mary Major"], "OtherPlace.26.10.11.Jane.Roe.Makes.Jane.Roe.Go.Wild.XXX.720p", STUDIO))
check("other studio (a network name), same day, only the performer: accepted",
      P("Cute Blonde Tries It", "2026-08-31", ["Jane Roe", M("John Doe")], "NetworkName.26.08.31.Jane.Roe.XXX.1080p.MP4-GRP", STUDIO))
check("a performer-named studio: her name alone does not make it 'our studio'",
      not P("John Interrupts Her Reading", "2026-11-29", ["Jane Roe", M("John Doe")],
            "LegalPorno.26.11.29.Jane.Roe.Official.Roes.Rough.Home.Day.From.Shower.XXX", ("Jane Roe",)))
check("... but the studio exactly in front of the date is",
      P("Jane's Trip - Scene 3", "2026-12-02", ["Mary Major", M("Jane Roe")], "JaneRoe.26.12.02.Mary.Major.XXX.2160p.MP4-GRP", ("Jane Roe",)))

# --- 4. queries: the studio's regular is left out, the women are asked alone, learned posting names with the date
q = ix._build_queries("Some Title", ["Jane Roe", M("John Doe")], "Quiet Lane", "2026-11-25", (), (), ["BigNetwork"], ["John Doe"])
check("the regular is left out of the performer query", "Jane Roe John Doe" not in q and "Jane Roe" in q)
check("the learned posting name is asked with the date", "BigNetwork 26.11.25" in q)
q2 = ix._build_queries("Some Title", ["Jane Roe", "Mary Major"], "Quiet Lane", "2026-11-25")
check("the single-performer queries come last (widest)", q2[-2:] == ["Jane Roe", "Mary Major"] and q2.index("Jane Roe Mary Major") < q2.index("QuietLane 26.11.25"))
q = ix._build_queries("Some Title", ["Jane Roe", M("John Doe")], "Quiet Lane", "2026-11-25")
check("without regulars: the pair is asked, then the woman alone, never the man alone", "Jane Roe John Doe" in q and "Jane Roe" in q and "John Doe" not in q)
q = ix._build_queries("Some Title", ["Jane Roe", "Mary Major", "Kate Moe"], "Quiet Lane", "2026-11-25")
check("at most two single-performer queries", "Jane Roe" in q and "Mary Major" in q and "Kate Moe" not in q)
q = ix._build_queries("Some Title", [M("John Doe")], "Quiet Lane", "2026-11-25", (), (), (), ["John Doe"])
check("a regular who is the only performer stays", "John Doe" in q)

# --- 5. learned posting names and regular performers from the stored rows
DB = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
with DB.connect() as c:
    for i in range(6):
        rr.insert_release(DB, c, {"id": f"s{i}", "title": f"t{i}", "created": "2026-11-01", "date": "2026-11-0%d" % (i + 1)},
                          "stashdb", "studio", "st1", status="imported" if i < 4 else "sent_to_whisparr")
        c.execute("UPDATE release SET studio_name = 'Quiet Lane', cast_names = ? WHERE scene_stashdb_id = ?",
                  (f"|Girl {i}|John Doe|" + ("Watched Woman|" if i < 5 else ""), f"s{i}"))
    for i, title in enumerate(["BigNetwork.26.11.01.Girl.0.XXX.1080p", "BigNetwork.26.11.02.Girl.1.XXX.1080p", "QuietLane.26.11.03.Girl.2.XXX",
                               "Only.Fans.26.11.04.Girl.3.1080p"]):
        c.execute("UPDATE release SET grabbed_title = ? WHERE scene_stashdb_id = ?", (title, f"s{i}"))
    c.execute("INSERT INTO watchlist (provider, entity_type, stashdb_id, name) VALUES ('stashdb', 'performer', 'w1', 'Watched Woman')")
check("learned: another studio's name from our imports, not the studio itself, not a two-word name",
      rr.learned_posting_names(DB, "Quiet Lane") == ["BigNetwork"])
check("learned: nothing for an unknown studio", rr.learned_posting_names(DB, "Nobody") == [])
reg = rr.studio_regular_performers(DB, "Quiet Lane")
check("regular: in nearly every scene", "John Doe" in reg)
check("regular: a WATCHED performer never is (her scenes are stored because she is watched)", "Watched Woman" not in reg)
check("regular: a one-scene performer is not", "Girl 0" not in reg)
check("regular: needs enough scenes", rr.studio_regular_performers(DB, "Quiet Lane", min_scenes=50) == [])

print("\n%d FAILED" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
