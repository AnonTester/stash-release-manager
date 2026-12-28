"""planReconcile (core.js, v0.285.3): which rows of a list stay when it is drawn again. Run with node."""
import os, re, subprocess, sys, tempfile

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
src = open(os.path.join(root, "plugin", "stash-release-manager-core.js"), encoding="utf8").read()
m = re.search(r"// reconcile begin\n(.*?)// reconcile end", src, re.S)
if not m:
    print("FAIL reconcile block not found"); sys.exit(1)
test = m.group(1) + r"""
const results = [];
const ok = (n, c) => results.push([n, !!c]);
const L = (...pairs) => pairs.map(([key, sig]) => ({ key, sig }));
let p = planReconcile(L(['a', '1'], ['b', '1'], ['c', '1']), L(['a', '1'], ['b', '1'], ['c', '1']));
ok('unchanged rows all stay', p.ok && p.keep.join() === '0,1,2');
p = planReconcile(L(['a', '1'], ['b', '1'], ['c', '1']), L(['a', '1'], ['c', '1'], ['d', '1']));
ok('a removed row is dropped, the next one comes in at the end', p.ok && p.keep.join() === '0,2,' && p.keep[2] === null);
p = planReconcile(L(['a', '1'], ['b', '1']), L(['a', '1'], ['b', '2']));
ok('a changed row is built new, the others stay', p.ok && p.keep[0] === 0 && p.keep[1] === null);
p = planReconcile(L(['a', '1'], ['b', '1'], ['c', '1']), L(['c', '1'], ['a', '1'], ['b', '1']));
ok('a new order keeps every row', p.ok && p.keep.join() === '2,0,1');
p = planReconcile(L(['a', '1'], ['a', '1']), L(['a', '1']));
ok('a key twice in the old list: draw from scratch', !p.ok);
p = planReconcile(L(['a', '1']), L(['a', '1'], ['a', '1']));
ok('a key twice in the new list: draw from scratch', !p.ok);
p = planReconcile(L([undefined, '1']), L(['a', '1']));
ok('a row without a key: draw from scratch', !p.ok);
p = planReconcile(L(['a', undefined]), L(['a', undefined]));
ok('a row whose signature cannot be made is never kept', p.ok && p.keep[0] === null);
p = planReconcile([], L(['a', '1']));
ok('first rows are all new', p.ok && p.keep[0] === null);
p = planReconcile(L(['a', '1']), []);
ok('an empty new list keeps nothing', p.ok && p.keep.length === 0);
results.forEach(([n, v]) => console.log((v ? 'ok   ' : 'FAIL ') + n));
process.exit(results.some((r) => !r[1]) ? 1 : 0);
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf8") as f:
    f.write(test); name = f.name
try:
    rc = subprocess.run(["node", name]).returncode
finally:
    os.unlink(name)
print("ALL OK" if rc == 0 else "FAILED")
sys.exit(rc)
