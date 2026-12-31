"""Tests (v0.218.2): a release naming the performer by the scene's "as" credit or a full-name alias counts. Run: venv/bin/python scripts/test_performer_aliases.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search as ix
from indexer_search import AliasName

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

entry = {"as": "Kitty Wild", "performer": {"name": "Xenia Blondi", "aliases": ["Briana", "Kitty Wild", "Ksenia", "Lexi", "Xenia Virgin", "Ksenia Blonde"]}}
extra = ix.alias_variants(entry)
check("the 'as' credit and full-name aliases are kept, short single words are not, no duplicates",
      [str(a) for a in extra] == ["Kitty Wild", "Xenia Virgin", "Ksenia Blonde"] and all(a.of == "Xenia Blondi" for a in extra))
check("a performer without extras gives none", ix.alias_variants({"as": None, "performer": {"name": "Stanley Johnson", "aliases": ["Stanislav"]}}) == [])

TITLE, DATE = "A businessman and his whore", "2026-10-15"
REL = "Hunt4K.26.10.15.Kitty.Wild.XXX.1080p.MP4-P0RNL0V3R"
plain = ["Xenia Blondi", "Stanley Johnson"]
with_alias = ["Xenia Blondi", *extra, "Stanley Johnson"]
check("without the alias the release is not recognised (the case)", not ix._candidate_plausible(TITLE, DATE, plain, REL))
check("with the alias: same date + a credited name -> plausible", ix._candidate_plausible(TITLE, DATE, with_alias, REL))
check("... but only with the right date", not ix._candidate_plausible(TITLE, "2026-09-01", with_alias, REL.replace("26.10.15", "26.10.15")))
check("a release of another day naming the alias is still no match", not ix._candidate_plausible(TITLE, DATE, with_alias, "Hunt4K.26.10.01.Kitty.Wild.XXX.1080p.MP4-GRP"))
check("primary_names drops the aliases", ix.primary_names(with_alias) == plain)
q = ix._build_queries(TITLE, with_alias, "Hunt 4K", DATE)
check("queries ask for the own names and for the scene's 'as' credit, never for another alias",
      "Xenia Blondi Stanley Johnson" in q and "Kitty Wild Stanley Johnson" in q and "Kitty Wild" in q and not any("Ksenia" in x or "Virgin" in x for x in q))
check("the credit comes after the performer's own name", q.index("Xenia Blondi Stanley Johnson") < q.index("Kitty Wild Stanley Johnson") and q.index("Xenia Blondi") < q.index("Kitty Wild"))
check("without a credit the queries are as before", ix._build_queries(TITLE, plain, "Hunt 4K", DATE) == ix._build_queries(TITLE, ["Xenia Blondi", AliasName("Ksenia Blonde", "Xenia Blondi"), "Stanley Johnson"], "Hunt 4K", DATE))
detail = {"performers": [{"as": None, "performer": {"name": "Stanley Johnson", "gender": "MALE", "aliases": []}}, {**entry, "performer": {**entry["performer"], "gender": "FEMALE"}}]}
names = ix.scene_performer_names(detail)
check("the cast of a scene: women first, men marked, credit and aliases with them", names[0] == "Xenia Blondi" and isinstance(names[1], ix.CreditName) and isinstance(names[-1], ix.MaleName))
check("'all performers named' (the review rule) counts the performers' own names only, never an alias",
      not ix._all_performers_plausible(["Xenia Blondi", AliasName("Kitty Wild", "Xenia Blondi")], "x.Kitty.Wild.y")
      and ix._all_performers_plausible(["Xenia Blondi", AliasName("Kitty Wild", "Xenia Blondi")], "x.Xenia.Blondi.y"))
check("the aliases' words are 'known' words: a release naming just them has no foreign words",
      ix._foreign_words(TITLE, with_alias, REL) == [] and ix._foreign_words(TITLE, plain, REL) != [])

# short and one-word credits (v0.325.3): any "as" counts, but only as whole words
lexi = {"as": "Lexi", "performer": {"name": "Xenia Blondi", "aliases": ["Lexi", "Nik"]}}
short = ix.alias_variants(lexi)
check("a one-word 'as' credit is kept (as a short one), a short alias is not", [str(a) for a in short] == ["Lexi"] and isinstance(short[0], ix.ShortCredit))
cast = ["Xenia Blondi", *short]
check("it counts as a whole word", ix._candidate_plausible(TITLE, DATE, cast, "Hunt4K.26.10.15.Lexi.XXX.1080p-GRP"))
check("never inside another word", not ix._candidate_plausible(TITLE, DATE, cast, "Hunt4K.26.10.15.Alexis.Fawx.XXX.1080p-GRP"))
angie = ix.alias_variants({"as": "Angie C", "performer": {"name": "Angie Moon", "aliases": []}})[0]
check("a short two-part credit matches split and joined, not as a part of a longer name",
      all(ix._performer_name_in(angie, t) for t in ("a.Angie.C.XXX", "a.AngieC.XXX")) and not ix._performer_name_in(angie, "a.Angie.Cole.XXX"))
q = ix._build_queries(TITLE, cast, "Hunt 4K", DATE)
check("a single short word is only asked for together with the studio", "Hunt4K Lexi" in q and "Lexi" not in q)
check("a one-word credit does not take that word out of the scene title",
      ix._title_plausible("Angel", "Some.Angel.XXX", ix.alias_variants({"as": "Angel", "performer": {"name": "Jo Doe", "aliases": []}})))

print("\nALL OK" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
