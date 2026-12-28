"""Jump to finds a single setting by its key or its name (v0.285.0): every row built with appendSettingRow() is in the palette's setting list,
and the settings page can find the row by its key."""
import os, re, sys

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin")
settings_js = open(os.path.join(root, "stash-release-manager-settings.js"), encoding="utf8").read()
shell_js = open(os.path.join(root, "stash-release-manager-shell.js"), encoding="utf8").read()
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

listed = set(re.findall(r"\['[a-z_]+', '([a-z_0-9]+)', '[^']+'\]", shell_js.split("const SETTING_ENTRIES")[1].split("function paletteEntries")[0]))
rows = set()
for m in re.finditer(r"appendSettingRow\(\w+, \{", settings_js):  # the calls, not the definition
    hit = re.search(r"key: '([a-z_0-9]+)'", settings_js[m.end():m.end() + 500])
    if hit:
        rows.add(hit.group(1))
check("found the rows built with appendSettingRow", len(rows) >= 12)
missing = sorted(rows - listed)
check(f"every appendSettingRow key is in the palette list (missing: {missing})", not missing)
check("max_grabs_per_day is listed", "max_grabs_per_day" in listed)
check("rows carry data-setting-key", "'data-setting-key': key" in settings_js)
check("the settings page opens #tab:key", "focusKey" in settings_js and "querySelector(`[data-setting-key=" in settings_js)
check("the palette matches the key with underscores and with spaces", "${key} ${key.replace(/_/g, ' ')}" in shell_js)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
