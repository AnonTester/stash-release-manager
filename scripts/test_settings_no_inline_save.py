"""Settings page (v0.316.0): every option is saved by the page's single Save bar. A row must register with saveSetting(); a direct
runOp('settings_set') in the settings file is only allowed where it is an action or lives in a connection's own edit window."""
import os, re, sys

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin")
s = open(os.path.join(root, "stash-release-manager-settings.js"), encoding="utf8").read()
core = open(os.path.join(root, "stash-release-manager-core.js"), encoding="utf8").read()
shell = open(os.path.join(root, "stash-release-manager-shell.js"), encoding="utf8").read()
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

ALLOWED = {
    "saveSetting": "the legacy Save button (setup guide, connection edit windows)",
    "buildConnectionPair": "URL + key in a connection's edit window",
    "buildStashDBConnectionSection": "StashDB edit window",
    "buildThePornDBConnectionSection": "ThePornDB edit window",
    "buildConnectionBox": "Remove connection (an action)",
    "buildProviderColorField": "colour of a stash-box in its edit window",
    "buildWatchlistSourceSection": "Switch back to Favorites (an action with a confirmation)",
    "buildWhisparrScopeSection": "the preset's own save(): preset + derived import source + Whisparr sync",
}
bad = []
for m in re.finditer(r"runOp\('settings_set'", s):
    fn = list(re.finditer(r"\n  (?:async )?function (\w+)\(", s[:m.start()]))[-1].group(1)
    if fn not in ALLOWED:
        bad.append((s[:m.start()].count("\n") + 1, fn))
check(f"no row calls settings_set by itself outside the allowed places (found: {bad})", not bad)
check("saveSetting registers with the draft on the Settings page", "draft.field({" in s and "function saveSetting" in s)
check("the Save bar is added to the page", "container.appendChild(buildSaveBar());" in s)
check("the Setup guide and the watchlist page have no draft", s.count("draft = null; painters = [];") >= 3)
check("the leave guard is wired to links, the refresh keys and go()", "document.addEventListener('click'" in core and "e.key === 'F5'" in core and "SRW.leaveGuard.allow" in shell)
check("a trusted popstate only (the shell's own synthetic ones are not Back)", "!e.isTrusted" in core)
check("the backend op is known to the cache-clearing / connection-status check", "settings_set_many" in core)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
