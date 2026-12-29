/**
 * StashReleaseManager - the scene page of Stash (v0.275.2).
 * A small status next to the frame rate / resolution under the title: is this scene being downloaded, waiting, failed ...,
 * and a button to upgrade it (fetch a better file; the old one goes to the recycle bin after a verified download).
 */
(function () {
  'use strict';

  const BOX_ID = 'srw-scene-status';
  let token = 0;
  let observer = null;
  let timer = null;
  let onVisible = null;

  const STATES = {
    downloading: { tone: 'busy', path: '/queue/downloading', label: (s) => `Downloading${s.percentage != null ? ` ${Math.round(s.percentage)}%` : ''}`,
      tip: (s) => `SRM is downloading this scene${s.time_left ? ` (${s.time_left} left)` : ''}. Click to open the Queue.` },
    importing: { tone: 'busy', path: '/queue/downloading', label: () => 'Importing', tip: () => 'SRM has the download and is importing it. Click to open the Queue.' },
    problem: { tone: 'warn', path: '/queue/stuck', label: () => 'Download problem', tip: (s) => `The torrent needs a look${s.detail ? `: ${s.detail}` : ''}. Click to open the Queue.` },
    review: { tone: 'warn', path: '/queue/review', label: () => 'Needs review', tip: () => 'A possible release was found; accept or reject it in the Queue.' },
    failed: { tone: 'bad', path: '/queue/failed', label: () => 'Import failed', tip: (s) => `The download could not be imported${s.detail ? `: ${s.detail}` : ''}. Click to open the Queue.` },
    wanted: { tone: 'info', path: '/queue/wanted', label: () => 'On the wishlist', tip: (s) => `SRM is looking for this scene${s.detail ? ` (${s.detail})` : ''}. Click to open the Queue.` },
    upgrade_wanted: { tone: 'info', path: '/library/upgrades', label: () => 'Upgrade wanted', tip: (s) => `SRM looks for a better file${s.detail ? ` (last search: ${s.detail})` : ''}. Click to open Upgrade wanted.` },
  };

  function clear() {
    token += 1;
    if (observer) { observer.disconnect(); observer = null; }
    if (timer) { clearTimeout(timer); timer = null; }
    if (onVisible) { document.removeEventListener('visibilitychange', onVisible); onVisible = null; }
    document.getElementById(BOX_ID)?.remove();
  }

  // "Compare with…" (v0.308.0): a pair of this scene and another one, opened right here in the Compare dialog.
  function sceneIdFrom(text) {
    const t = String(text || '').trim();
    const m = t.match(/scenes\/(\d+)/) || t.match(/^#?(\d+)$/);
    return m ? m[1] : null;
  }

  function askCompare(sceneId) {
    const { el } = window.SRW;
    const input = el('input', { type: 'text', placeholder: 'Scene number or link', style: 'width: 18rem; max-width: 100%' });
    const status = el('p', { className: 'srw-hint' });
    let modal = null;
    const start = async () => {
      const other = sceneIdFrom(input.value);
      if (!other) { status.textContent = 'Enter the number of the other scene, or paste the address of its page.'; return; }
      if (other === String(sceneId)) { status.textContent = 'That is this scene.'; return; }
      status.textContent = 'adding…';
      const r = await window.SRW.runOp('compare_add', { a: String(sceneId), b: other });
      if (r.error || !r.id) { status.textContent = `error: ${r.error || 'the pair could not be added'}`; return; }
      modal.close();
      window.SRW_Maintenance.openCompare(r.id);
    };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') start(); });
    const node = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: 'Which scene do you want to compare this one with? The pair also appears under Library > Compare scenes until you mark it done.' }),
      el('div', { className: 'srw-toolbar' }, [input, el('button', { type: 'button', className: 'srw-btn srw-btn-primary', textContent: 'Compare', onClick: start })]),
      status,
    ]);
    modal = window.SRW.openModal('Compare with…', node, { size: 'modal-md' });
    input.focus();
  }

  function build(status, onUpgrade, sceneId) {
    const { el } = window.SRW;
    const box = el('span', { id: BOX_ID, className: 'srw-scene-status' });
    const def = STATES[status.state];
    if (def) {
      const chip = el('a', { className: `srw-scene-chip srw-scene-chip-${def.tone}`, href: `/plugins/stash-release-manager${def.path}`, title: def.tip(status), textContent: def.label(status) });
      chip.addEventListener('click', (e) => {
        if (e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && window.SRW_Shell) { e.preventDefault(); window.SRW_Shell.go(def.path); }
      });
      box.appendChild(chip);
    }
    if (status.can_upgrade) {
      const label = status.state === 'upgrade_wanted' ? 'Search now' : (status.state === 'failed' ? 'Try again' : 'Upgrade');
      const btn = el('button', {
        type: 'button', className: 'srw-scene-upgrade', textContent: `${label} ↑`,
        title: 'SRM searches your indexers for a better release of this scene. After a verified download the file is replaced; the old one goes to the recycle bin.',
      });
      btn.addEventListener('click', () => onUpgrade(btn));
      box.appendChild(btn);
    }
    box.appendChild(el('button', {
      type: 'button', className: 'srw-scene-upgrade', textContent: 'Compare with…', title: 'SRM: play this scene side by side with another one', onClick: () => askCompare(sceneId),
    }));
    return box;
  }

  function place(box) {
    const sub = document.querySelector('.scene-subheader');
    if (!sub || !box) return false;
    const right = sub.children[1];
    if (right) right.insertBefore(box, right.firstChild); else sub.appendChild(box);
    return true;
  }

  async function inject(route) {
    clear();
    if (route.type !== 'scene') return;
    const { runOp, notify } = window.SRW;
    if (!(await window.SRW.scopeAllows('scenes'))) return;
    const my = token;
    const sub = await window.SRW.waitForElement('.scene-subheader', { timeout: 8000 });
    if (my !== token || !sub) return;

    let last = null;
    let stale = false;
    let loadedAt = 0;
    async function load() {
      // A tab in the background does not ask: browsers slow its timers down anyway, and it would show the state of the last visit. It asks as soon
      // as the tab is shown again (so the button does not claim "Search now" for a scene whose upgrade was done meanwhile).
      if (document.hidden) { stale = true; return; }
      stale = false;
      loadedAt = Date.now();
      let status;
      try { status = await runOp('scene_page_status', { scene_id: route.id }); } catch (e) { return; }
      if (my !== token || !status || status.error) return;
      last = status;
      document.getElementById(BOX_ID)?.remove();
      place(build(status, upgrade, route.id));
      // while something is going on the status follows it
      const active = ['downloading', 'importing', 'problem'].includes(status.state);
      timer = setTimeout(load, active ? 8000 : 60000);
    }
    async function upgrade(btn) {
      btn.disabled = true;
      const before = btn.textContent;
      btn.textContent = 'Searching…';
      try {
        const res = await runOp('scene_page_upgrade', { scene_id: route.id });
        if (res.error) notify('Upgrade', res.error, 'error');
        else if (res.grabbed) notify('Upgrade', 'A better release was found and is downloading.', 'success');
        else if (res.search_running) notify('Upgrade', 'The search takes a moment and goes on in the background.', 'info');
        else if (res.search_error) notify('Upgrade', `Added to Upgrade wanted, the search failed: ${res.search_error}`, 'warning');
        else notify('Upgrade', 'Added to Upgrade wanted. No better release was found yet; the scheduled search keeps looking.', 'info');
      } catch (e) {
        notify('Upgrade', `Failed: ${e.message || e}`, 'error');
      }
      btn.disabled = false; btn.textContent = before;
      if (timer) clearTimeout(timer);
      load();
    }
    onVisible = () => { if (!document.hidden && my === token && (stale || Date.now() - loadedAt > 15000)) { if (timer) clearTimeout(timer); load(); } };
    document.addEventListener('visibilitychange', onVisible);
    await load();
    // Stash redraws the header when the scene changes or is saved: put the status back
    const host = document.querySelector('.scene-tabs') || sub.parentElement;
    if (host && my === token) {
      observer = new MutationObserver(() => {
        if (my === token && last && !document.getElementById(BOX_ID) && document.querySelector('.scene-subheader')) place(build(last, upgrade, route.id));
      });
      observer.observe(host, { childList: true, subtree: true });
    }
  }

  window.SRW_ScenePanel = { inject, clear };
})();
