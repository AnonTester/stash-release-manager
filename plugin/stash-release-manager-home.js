/**
 * StashReleaseManager - Home (UI v2)
 *
 * The page you land on: what needs a decision from you, what is running right now, what is new on the watchlist, what was imported
 * lately, and how the background jobs are doing. Everything here is a shortcut into the page where the thing is handled; nothing is
 * decided on Home that has no button on its own page. Data: one call (`ui_overview`, sidecar /dashboard/overview), the library
 * task counts (`maintenance_counts`) and the live progress stream.
 */
(function () {
  'use strict';

  let liveDetach = null;
  let renderSeq = 0;

  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || `${one}s`)}`;
  const go = (path) => window.SRW_Shell.go(path);
  const ago = (iso) => {
    if (!iso) return 'never';
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return String(iso);
    const m = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (m < 2) return 'just now';
    if (m < 90) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 36) return `${h} h ago`;
    return `${Math.round(h / 24)} days ago`;
  };

  // [key in maintenance_counts, label, hint, library tool]
  const LIBRARY_TASKS = [
    ['review_open', 'Scenes to identify', 'Sent to "Review: Identify"', 'review'],
    ['pairs_open', 'Scenes to compare', 'Possible duplicates and look-alikes', 'compare'],
    ['library_check_open', 'Fingerprint mismatches', 'Files whose scene id looks wrong', 'library-check'],
    ['upgrades_open', 'Upgrade candidates', 'Files below your quality rules', 'upgrades'],
    ['vr_open', 'VR files to check', '2D or mono files in the VR library', 'vr-check'],
    ['convert_open', 'Files to convert', 'Formats a browser cannot play', 'convert'],
    ['duration_movies_open', 'Movie scenes with a wrong length', 'File and provider disagree', 'duration-movies'],
  ];

  function tile({ n, label, hint, path, tone, kind = null }) {
    const a = window.SRW_Shell.link(path, { className: `srw-home-tile srw-tone-${tone || 'info'}`, title: hint }, [
      window.SRW.el('span', { className: 'srw-home-tile-n', textContent: String(n) }),
      window.SRW.el('span', { className: 'srw-home-tile-label', textContent: label }),
      window.SRW.el('span', { className: 'srw-home-tile-hint', textContent: hint }),
    ]);
    if (kind) a.addEventListener('click', () => window.SRW_Shell.setKind(kind), true); // the queue shows the kind that waits
    return a;
  }

  // The sliders button of "New from what you follow": which providers' finds are shown here (kept in the sidecar, so it holds on every device).
  function providerPicker(o, rerender) {
    const { el, providerKeys, providerLabel, notify } = window.SRW;
    const keys = providerKeys();
    if (keys.length < 2) return null;
    const hidden = new Set(o.hidden_providers || []);
    const boxes = keys.map((key) => {
      const box = el('input', { type: 'checkbox' });
      box.checked = !hidden.has(key);
      box.addEventListener('change', async () => {
        if (box.checked) hidden.delete(key); else hidden.add(key);
        const res = await window.SRW.runOp('home_providers_set', { hidden: [...hidden] });
        if (res && res.error) { notify('Providers', res.error, 'error'); return; }
        await window.SRW_Shell.fetchOverview(true);
        rerender();
      });
      return el('label', { className: 'srw-bulk-menu-item' }, [box, ` ${providerLabel(key)}`]);
    });
    const menu = el('div', { className: 'srw-bulk-menu srw-home-picker-menu' }, boxes);
    menu.hidden = true;
    const btn = window.SRW.iconButton('button', 'faSliders', 'Providers', { className: 'srw-btn srw-btn-sm srw-btn-flat',
      title: hidden.size ? `Providers shown here (${hidden.size} left out)` : 'Choose which providers are shown here', onClick: () => { menu.hidden = !menu.hidden; } });
    return el('span', { className: 'srw-home-picker' }, [btn, menu]);
  }

  function section(title, children, { more = null, className = '', tool = null } = {}) {
    const { el } = window.SRW;
    const head = el('div', { className: 'srw-home-head' }, [el('h3', { textContent: title }), el('span', { className: 'srw-home-tools' }, [more ? window.SRW_Shell.link(more.path, { className: 'srw-home-more', textContent: more.label }) : null, tool])]);
    return el('section', { className: `srw-home-section ${className}` }, [head, ...[].concat(children)]);
  }

  function needsYou(o, lib) {
    const { el } = window.SRW;
    const q = o.queue || {};
    const tiles = [];
    const kindOf = (field) => (((o.scenes || {})[field] || (field === 'stuck' && q.torrent_problems)) ? 'scenes' : 'movies');
    if (q.review) tiles.push(tile({ n: q.review, label: q.review === 1 ? 'release to review' : 'releases to review', hint: 'A release was found, but is not certain: accept or reject it', path: '/queue/review', tone: 'attn', kind: kindOf('review') }));
    if (q.failed) tiles.push(tile({ n: q.failed, label: 'import failed', hint: 'Downloaded, but the file could not be imported', path: '/queue/failed', tone: 'bad', kind: kindOf('failed') }));
    if (q.source_missing) tiles.push(tile({ n: q.source_missing, label: 'download file missing', hint: 'Finished, but the file cannot be found (retried automatically)', path: '/queue/failed', tone: 'attn', kind: kindOf('source_missing') }));
    if (q.stuck) tiles.push(tile({ n: q.stuck, label: q.stuck === 1 ? 'scene stuck' : 'scenes stuck', hint: 'Searched, nothing usable found', path: '/queue/stuck', tone: 'warn', kind: kindOf('stuck') }));
    if (q.torrent_problems) tiles.push(tile({ n: q.torrent_problems, label: q.torrent_problems === 1 ? 'torrent not moving' : 'torrents not moving', hint: 'In error, gone from the client, or without seeds', path: '/queue/stuck', tone: 'warn', kind: 'scenes' }));
    const libTiles = LIBRARY_TASKS.filter(([k]) => lib && lib[k] > 0).map(([k, label, hint, tool]) => tile({ n: lib[k], label, hint, path: `/library/${tool}`, tone: 'info' }));
    if (!tiles.length && !libTiles.length) {
      return section('Needs you', el('div', { className: 'srw-home-clear' }, [
        el('strong', { textContent: 'All clear.' }),
        ` Nothing waits for a decision. ${q.wanted ? `${plural(q.wanted, 'scene')} on the wishlist ${q.wanted === 1 ? 'is' : 'are'} waiting for the next search.` : 'The wishlist is empty.'}`,
      ]));
    }
    const out = [];
    if (tiles.length) out.push(el('div', { className: 'srw-home-tiles' }, tiles));
    if (libTiles.length) out.push(el('div', { className: 'srw-home-subhead srw-hint', textContent: 'Library tasks' }), el('div', { className: 'srw-home-tiles srw-home-tiles-quiet' }, libTiles));
    return section('Needs you', out, { more: tiles.length ? { path: '/queue', label: 'Open the queue' } : null });
  }

  function runningNow(o, detailMap) {
    const { el } = window.SRW;
    const items = o.running || []; // the same entries the Queue button counts and the Downloading stage lists
    const bars = new Map();
    const list = el('ul', { className: 'srw-home-running' });
    items.forEach((x) => {
      const fill = el('div', { className: 'srw-progress-fill' });
      const text = el('span', { className: 'srw-hint srw-home-running-text' });
      const wrap = el('div', { className: 'srw-progress srw-home-progress' }, [el('div', { className: 'srw-progress-track' }, [fill]), text]);
      list.appendChild(el('li', {}, [
        el('div', { className: 'srw-home-running-title' }, [
          el('span', { className: 'srw-film-class', textContent: x.kind === 'movie' ? 'Movie' : 'Scene' }),
          el('strong', { textContent: x.title || x.id }), x.studio ? el('span', { className: 'srw-hint', textContent: ` · ${x.studio}` }) : null,
        ]),
        wrap,
      ]));
      const elements = { fill, text, wrap };
      bars.set(x.id, elements);
      window.SRW.applyProgress(elements, detailMap && detailMap[x.id] ? detailMap[x.id] : { phase: x.phase, percentage: x.percentage });
    });
    if (!items.length) return { node: section('Running now', el('p', { className: 'srw-hint', textContent: 'No download or import is running.' })), bars };
    return { node: section('Running now', list, { more: { path: '/queue/downloading', label: 'Details' } }), bars };
  }

  function newCard(r, onGone) {
    const { el, confirmInline, notify } = window.SRW;
    const thumb = window.SRW.buildReleaseThumb({ ...r, status: 'new' });
    const titleLink = el('a', { className: 'srw-home-card-title', href: window.SRW.sceneUrl(r.provider, r.scene_stashdb_id), target: '_blank', rel: 'noopener noreferrer', textContent: r.title || r.scene_stashdb_id });
    const add = window.SRW.iconButton('button', 'faPlus', 'Add', { className: 'srw-btn srw-btn-sm', title: 'Put it on the wishlist; the scheduled search finds it later' });
    const addSearch = window.SRW.iconButton('button', ['faPlus', 'faMagnifyingGlass'], 'Add + search', { className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Put it on the wishlist and search the indexers right now' });
    const dismiss = el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger-outline', textContent: 'Dismiss', title: 'Not interested: hide it (Queue > Dismissed brings it back)' });
    // row 1: the title over the full width; row 2: the cover on the left, who / which studio / when on the right; row 3: the buttons
    const details = el('div', { className: 'srw-home-card-details' }, [
      r.entity_name ? el('div', { className: 'srw-home-card-line' }, [el('span', { className: 'srw-home-card-key', textContent: r.entity_type === 'performer' ? 'Performer' : 'Followed' }), r.entity_name]) : null,
      r.studio_name ? el('div', { className: 'srw-home-card-line' }, [el('span', { className: 'srw-home-card-key', textContent: 'Studio' }), r.studio_name]) : null,
      r.scene_date ? el('div', { className: 'srw-home-card-line' }, [el('span', { className: 'srw-home-card-key', textContent: 'Released' }), String(r.scene_date).slice(0, 10)]) : null,
    ]);
    const card = el('li', { className: 'srw-home-card', 'data-sid': r.scene_stashdb_id }, [
      titleLink,
      el('div', { className: 'srw-home-card-mid' }, [thumb, details]),
      el('div', { className: 'srw-home-card-actions' }, [add, addSearch, dismiss]),
    ]);
    const handoff = (search, btn) => confirmInline(btn, search ? `Add "${r.title}" and search now?` : `Add "${r.title}" to the wishlist (searched by the schedule)?`, async () => {
      card.classList.add('srw-busy');
      const res = await window.SRW.runOp('releases_handoff', { provider: r.provider, entity_type: r.entity_type, entity_stashdb_id: r.entity_stashdb_id, scene_stashdb_id: r.scene_stashdb_id, search });
      card.classList.remove('srw-busy');
      if (res.error) { notify(`Adding failed: ${r.title || ''}`, res.error, 'error'); return; }
      window.SRW.notifyHandoff(r.title, res);
      card.remove(); onGone();
    });
    add.addEventListener('click', () => handoff(false, add));
    addSearch.addEventListener('click', () => handoff(true, addSearch));
    dismiss.addEventListener('click', async () => {
      card.classList.add('srw-busy');
      const res = await window.SRW.dismissRelease(r);
      card.classList.remove('srw-busy');
      if (res && res.error) { notify('Dismiss', res.error, 'error'); return; }
      card.remove(); onGone();
      window.SRW.releaseDismissedNotice(r, res, onGone); // Undo: the entry comes back into the list (at the end), nothing else moves
    });
    return card;
  }

  // The list of "New from what you follow" that is on the page now (set by newest()), so a change can be applied to it card by card.
  let newestState = null;

  // A card was dismissed / added, or the finds changed: the cards that are gone are removed, the ones that came in are put at the end. The rest
  // of the page and the scroll position are not touched (v0.285.2; redrawing the page made a phone jump back to the top). Returns false when
  // the list is not on the page (the caller then redraws).
  function patchNewest(fresh) {
    const st = newestState;
    if (!st || !st.ul.isConnected) return false;
    const rows = fresh.newest || [];
    if (!rows.length) { st.rerender(); return true; } // the "nothing new" text replaces the list
    const want = new Set(rows.map((r) => r.scene_stashdb_id));
    [...st.ul.children].forEach((c) => { if (!want.has(c.dataset.sid)) c.remove(); });
    const have = new Set([...st.ul.children].map((c) => c.dataset.sid));
    rows.forEach((r) => { if (!have.has(r.scene_stashdb_id)) st.ul.appendChild(newCard(r, st.onGone)); });
    const more = st.section.querySelector('.srw-home-more');
    if (more) more.textContent = `See all ${(fresh.scenes && fresh.scenes.new) || 0} in Discover`;
    return true;
  }

  function newest(o, rerender) {
    const { el } = window.SRW;
    const rows = o.newest || [];
    const total = (o.scenes && o.scenes.new) || 0;
    newestState = null;
    if (!rows.length) return section('New from what you follow', el('p', { className: 'srw-hint', textContent: 'Nothing new right now. Run a scan, or follow more performers and studios.' }), { more: { path: '/following/find', label: 'Find & add' }, tool: providerPicker(o, rerender) });
    const ul = el('ul', { className: 'srw-home-cards' });
    // a card that is gone: ask what takes its place and add that at the end
    const onGone = () => { window.SRW_Shell.fetchOverview(true).then((fresh) => { if (fresh && !patchNewest(fresh)) rerender(); }).catch(() => {}); };
    rows.forEach((r) => ul.appendChild(newCard(r, onGone)));
    const sec = section('New from what you follow', ul, { more: { path: '/discover', label: `See all ${total} in Discover` }, tool: providerPicker(o, rerender) });
    newestState = { ul, section: sec, onGone, rerender };
    return sec;
  }

  function imported(o) {
    const { el } = window.SRW;
    const rows = o.recently_imported || [];
    if (!rows.length) return null;
    const ul = el('ul', { className: 'srw-home-strip' });
    rows.slice(0, 6).forEach((r) => {
      const thumb = window.SRW.buildReleaseThumb({ ...r, status: 'imported' });
      ul.appendChild(el('li', { className: 'srw-home-strip-item' }, [thumb, el('div', { className: 'srw-home-strip-title', title: r.title, textContent: r.title }), el('div', { className: 'srw-hint', textContent: ago(r.imported_at) })]));
    });
    return section('Recently imported', ul, { more: { path: '/queue/done', label: 'All imported' } });
  }

  const JOB_LABELS = [['scan', 'Release scan'], ['film_feed', 'Movie feed'], ['stashdb_favorites', 'StashDB favorites sync'], ['theporndb_identify', 'ThePornDB identify'], ['review_recheck', 'Review re-check'], ['duplicate_check', 'Duplicate check']];
  function systemCard(o) {
    const { el } = window.SRW;
    const jobs = o.jobs || {};
    const rows = JOB_LABELS.filter(([k]) => jobs[k]).map(([k, label]) => el('li', {}, [el('span', { textContent: label }), el('span', { className: 'srw-hint', textContent: ago(jobs[k]) })]));
    const w = o.watchlist || {};
    return section('System', [
      el('p', { className: 'srw-hint' }, [`Following ${plural(w.performer || 0, 'performer')} and ${plural(w.studio || 0, 'studio')}. `, window.SRW_Shell.link('/following', { textContent: 'Manage' }), ' · ', window.SRW_Shell.link('/settings#connections', { textContent: 'Connections' }), ' · ', window.SRW_Shell.link('/settings#jobs', { textContent: 'Schedules' })]),
      rows.length ? el('ul', { className: 'srw-home-jobs' }, rows) : el('p', { className: 'srw-hint', textContent: 'No background job has run yet.' }),
    ], { className: 'srw-home-system' });
  }

  function findBox() {
    const { el } = window.SRW;
    const input = el('input', { type: 'text', className: 'form-control', placeholder: 'Follow a performer or studio — type a name…', 'aria-label': 'Find a performer or studio' });
    const form = el('form', { className: 'srw-home-find' }, [input, window.SRW.iconButton('button', ['faBox', 'faMagnifyingGlass'], 'Search stash-boxes', { className: 'srw-btn srw-btn-primary', type: 'submit' })]);
    form.addEventListener('submit', (e) => { e.preventDefault(); if (input.value.trim()) go(`/discover/find?q=${encodeURIComponent(input.value.trim())}`); });
    return form;
  }

  // `soft` (a redraw of a page that is shown already: a card was dismissed or added, the numbers changed): the page stays as it is until the new
  // one is ready and the scroll position is kept; without it a phone jumped back to the top after every dismiss (v0.285.2).
  async function render(container, { soft = false } = {}) {
    const { el } = window.SRW;
    const mySeq = ++renderSeq;
    if (liveDetach) { liveDetach(); liveDetach = null; }
    soft = soft && !!container.querySelector(':scope > .srw-home');
    if (!soft) container.replaceChildren(window.SRW.buildPageHeader('home'), el('div', { className: 'srw-hint srw-loading-note', textContent: 'Loading…' }));
    const [o, lib, setup, scenesOn] = await Promise.all([
      window.SRW_Shell.fetchOverview(true),
      window.SRW.runOp('maintenance_counts').catch(() => null),
      window.SRW.runOp('setup_status').catch(() => null),
      window.SRW.scopeAllows('scenes'),
      window.SRW.loadProviders(),
    ]);
    if (mySeq !== renderSeq) return;
    const header = container.firstElementChild;
    if (!o) {
      container.replaceChildren(header, el('div', { className: 'srw-home-clear' }, [el('strong', { textContent: 'The sidecar did not answer.' }), ' Check the Sidecar address in the plugin settings of Stash and that the container is running. ', window.SRW_Shell.link('/settings#connections', { textContent: 'Open Connections' })]));
      return;
    }
    const body = el('div', { className: 'srw-home' });
    if (setup && !setup.error && !setup.complete) {
      body.appendChild(el('div', { className: 'srw-setup-banner' }, [`Setup is not finished: ${(setup.missing || []).join(', ')} still missing. `, window.SRW_Shell.link('/setup', { className: 'srw-btn srw-btn-sm', textContent: 'Open the setup guide' })]));
    }
    if (scenesOn) body.appendChild(findBox());
    body.appendChild(needsYou(o, lib));
    const running = runningNow(o, null);
    body.appendChild(running.node);
    const rerender = () => render(container, { soft: true });
    // everything uses the full width, one block under the other; the system card closes the page
    // append() of what exists: a block without content is null (a new installation has no import yet)
    body.append(...[scenesOn ? newest(o, rerender) : null, imported(o)].filter(Boolean));
    body.appendChild(systemCard(o));
    const keepY = soft ? window.scrollY : null;
    container.replaceChildren(header, body);
    if (keepY != null) window.scrollTo(0, keepY);
    // live: progress bars move, anything that changes re-reads the overview (the page redraws only when the numbers differ)
    const hint = window.SRW.buildLiveHint();
    body.appendChild(hint);
    const sigOf = (x) => JSON.stringify([x.queue, (x.recently_imported || []).map((y) => y.scene_stashdb_id)]); // everything but the list of finds
    const newestOf = (x) => JSON.stringify((x.newest || []).map((y) => y.scene_stashdb_id));
    let sig = sigOf(o);
    let sigNewest = newestOf(o);
    const refresh = async () => {
      const fresh = await window.SRW_Shell.fetchOverview(true);
      if (!fresh || mySeq !== renderSeq) return;
      if (sigOf(fresh) !== sig) { sig = sigOf(fresh); sigNewest = newestOf(fresh); render(container, { soft: true }); return; }
      if (newestOf(fresh) !== sigNewest) { sigNewest = newestOf(fresh); if (!patchNewest(fresh)) render(container, { soft: true }); }
    };
    liveDetach = window.SRW.attachLive(body, {
      onProgress: (data) => running.bars.forEach((elements, id) => { if (data && data[id]) window.SRW.applyProgress(elements, data[id]); }),
      onChange: refresh, onResync: refresh, poll: refresh, pollMs: 10000, safetyMs: 45000, hint,
    });
    // full detail of the running rows (speed, seeds, phases) once, then the live stream keeps them current
    window.SRW.runOp('releases_download_progress').then((data) => {
      if (data && !data.error && mySeq === renderSeq) running.bars.forEach((elements, id) => { if (data[id]) window.SRW.applyProgress(elements, data[id]); });
    }).catch(() => {});
  }

  window.SRW_Home = { render };
})();
