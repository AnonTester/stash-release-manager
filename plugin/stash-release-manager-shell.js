/**
 * StashReleaseManager - Shell (UI v2)
 *
 * The frame around every page of the plugin: one top bar (brand, health, "jump to", "Run scan"), six destinations that follow what a user
 * wants to DO (Home, Discover, Queue, Following, Library, Settings) and, per destination, one second level (the stages of the Queue, the
 * views of Discover / Following). The pages themselves are still the existing modules; the shell
 *   - maps every address (also the old ones: /activity, /history, /search, /watchlist, /maintenance/...) to a destination and a view,
 *   - tells a module which of its tabs to show (window.SRW.paneControl, read by buildPaneTabs) and hides the module's own tab strip,
 *   - replaces window.SRW.buildPageHeader, which every module already calls, with the header drawn here,
 *   - labels every link by where it goes (your Stash / a stash-box / an indexer) -- see "Link labels" below,
 *   - offers a "jump to" palette (Ctrl+K or /) for every page, tool and setting.
 */
(function () {
  'use strict';

  const SRW = window.SRW;
  if (!SRW) { console.error('[StashReleaseManager] shell loaded before core'); return; }
  const { el, runOp } = SRW;
  const BASE = `/plugins/${SRW.PLUGIN_ID}`;

  // ==================== Destinations and views ====================

  // The six destinations. `scope`: needs this part of Settings > Content (scenes / movies) to be on.
  const HUBS = [
    { key: 'home', label: 'Home', path: '', icons: ['faHouse', 'faHome'], tip: 'What needs you, what is running, what is new' },
    { key: 'discover', label: 'Discover', path: '/discover', icons: ['faCompass', 'faCalendarDays'], tip: 'New releases of what you follow' },
    { key: 'queue', label: 'Queue', path: '/queue', icons: ['faListCheck', 'faDownload'], tip: 'Everything that is wanted, downloading, stuck or done' },
    { key: 'following', label: 'Following', path: '/following', icons: ['faEye'], scope: 'scenes', tip: 'The performers and studios you watch, and finding new ones' },
    { key: 'library', label: 'Library', path: '/library', icons: ['faFolderTree', 'faWrench'], tip: 'Check, identify, organise and upgrade the files you have' },
    { key: 'settings', label: 'Settings', path: '/settings', icons: ['faGear'], tip: 'Connections, quality rules, naming, schedules, backup' },
  ];

  // Second level. `pane` = [storeKey of the module's own tab strip, pane key] -- what the module is told to show.
  // `count(o)` gets the overview (sidecar /dashboard/overview); `tone`: 'attn' = something waits for you.
  const O = (o, ...path) => path.reduce((x, k) => (x == null ? x : x[k]), o);
  const sum = (o, ...paths) => paths.reduce((n, p) => n + (Number(O(o, ...p)) || 0), 0);
  // `count(overview, kind)`: the number of this view for 'scenes' or 'movies' (Discover and Queue show one kind at a time, v0.279.0)
  const num = (o, ...path) => Number(O(o, ...path)) || 0;
  const of = (field) => (o, k) => num(o, k, field);
  const VIEWS = {
    discover: [
      { key: 'new', label: 'New releases', module: 'releases', panes: { 'srw:releases-section': 'new', 'srw:films-section': 'new' },
        count: (o, k) => num(o, k, k === 'movies' ? 'suggested' : 'new'), tip: 'New releases of the performers and studios you follow: add them to the wishlist or dismiss them' },
      { key: 'late', label: 'Back catalogue', module: 'releases', panes: { 'srw:releases-section': 'late', 'srw:films-section': 'late' },
        count: of('late'), tip: 'Older releases, not new but missing (movies: what you loaded on a studio page)' },
      { key: 'find', label: 'Find & add', module: 'search', tip: 'Search StashDB, ThePornDB and other stash-boxes for a performer, studio, scene or movie' },
    ],
    queue: [
      { group: 'Active' },
      { key: 'wanted', label: 'Wanted', module: 'releases', panes: { 'srw:releases-section': 'sent_to_whisparr', 'srw:films-section': 'wanted' },
        count: of('wanted'), tip: 'On the wishlist: waiting for the next search to find them' },
      { key: 'downloading', label: 'Downloading', module: 'activity', panes: { 'srw:activity-section': 'downloading' },
        count: of('downloading'), tip: 'Being downloaded, or downloaded and being imported into the library' },
      { group: 'Action needed' },
      { key: 'review', label: 'Review', module: 'activity', panes: { 'srw:activity-section': 'review' }, tone: 'attn',
        count: of('review'), tip: 'A release was found but is not certain: accept or reject it' },
      { key: 'stuck', label: 'Stuck', module: 'activity', panes: { 'srw:activity-section': 'stuck' }, tone: 'attn',
        count: (o, k) => num(o, k, 'stuck') + (k === 'scenes' ? num(o, 'queue', 'torrent_problems') : 0), tip: 'Searched, nothing usable found (or a torrent that does not move)' },
      { key: 'failed', label: 'Import failed', module: 'activity', panes: { 'srw:activity-section': 'failed' }, tone: 'attn',
        count: (o, k) => num(o, k, 'failed') + num(o, k, 'source_missing'), tip: 'Downloaded, but the file could not be imported or cannot be found' },
      { group: 'Finished' },
      { key: 'done', label: 'Imported', module: 'history', panes: { 'srw:history-section': 'imported' },
        count: of('imported'), tip: 'In your library: everything this plugin imported' },
      { key: 'dismissed', label: 'Dismissed', module: 'releases', panes: { 'srw:releases-section': 'dismissed', 'srw:films-section': 'dismissed' },
        count: of('dismissed'), tip: 'Releases you said no to: restore them here' },
      { key: 'log', label: 'Log', module: 'history', panes: { 'srw:history-section': 'log' }, tip: 'What the plugin did and why: searches, grabs, imports, errors' },
    ],
    following: [
      { key: 'list', label: 'Watchlist', module: 'watchlist', panes: { 'srw:watchlist-tab': 'list' }, count: (o) => sum(o, ['watchlist', 'performer'], ['watchlist', 'studio']),
        tip: 'The performers and studios this plugin looks after' },
      { key: 'inactive', label: 'Probably inactive', module: 'watchlist', panes: { 'srw:watchlist-tab': 'inactive' }, mirror: ['srw:watchlist-tab', 'inactive'],
        tip: 'Followed, but nothing new for a long time: keep or stop following' },
      { key: 'hidden', label: 'Hidden studios', module: 'watchlist', panes: { 'srw:watchlist-tab': 'hidden' }, tip: 'Studios whose releases you chose not to see' },
    ],
  };
  const DEFAULT_VIEW = { discover: 'new', following: 'list' };

  // ==================== Routing ====================

  // subpath ("/queue/stuck", "/activity", ...) -> { hub, view, legacy }; `legacy` = the address to show instead (the old page names keep working).
  function resolve(subpath) {
    const parts = String(subpath || '/').replace(/^\/+|\/+$/g, '').split('/');
    const [a, b] = parts;
    switch (a) {
      case '': return { hub: 'home', view: null };
      case 'discover': return { hub: 'discover', view: b || 'new' };
      case 'queue': return b === 'missing' ? { hub: 'queue', view: 'failed', legacy: '/queue/failed' } : { hub: 'queue', view: b || null }; // File missing is part of Import failed (v0.280.0)
      // Find & add moved from Following to Discover (v0.282.0); old links keep their ?q=
      case 'following': return b === 'find' ? { hub: 'discover', view: 'find', legacy: `/discover/find${window.location.search}` } : { hub: 'following', view: b || 'list' };
      case 'library': return { hub: 'library', view: b || 'overview' };
      case 'settings': return { hub: 'settings', view: null };
      case 'setup': return { hub: 'settings', view: 'setup' };
      case 'activity': return { hub: 'queue', view: null, legacy: '/queue' };
      case 'history': return { hub: 'queue', view: 'log', legacy: '/queue/log' };
      case 'search': return { hub: 'discover', view: 'find', legacy: `/discover/find${window.location.search}` };
      case 'watchlist': return { hub: 'following', view: 'list', legacy: '/following' };
      case 'maintenance': return { hub: 'library', view: b || 'overview', legacy: `/library${b ? `/${b}` : ''}` };
      default: return { hub: 'home', view: null, legacy: '' };
    }
  }

  const state = { route: { hub: 'home', view: null }, overview: null, overviewAt: 0, overviewPromise: null };

  function go(path, { replace = false } = {}) {
    const url = `${BASE}${path}`;
    if (url === window.location.pathname + window.location.search && !replace) return;
    // unsaved Settings: ask first (Save and leave / Discard / Cancel); the question calls go() again once it is answered
    if (url.split('#')[0] !== window.location.pathname + window.location.search && SRW.leaveGuard && !SRW.leaveGuard.allow(() => go(path, { replace }))) return;
    try { (replace ? history.replaceState : history.pushState).call(history, null, '', url); } catch (e) { window.location.href = url; return; }
    // The navigation watcher compares the address on every DOM change and on popstate; this makes it look right now.
    window.dispatchEvent(new PopStateEvent('popstate'));
  }
  const plainClick = (e) => e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;
  function link(path, props, children) {
    const a = el('a', { href: `${BASE}${path}`, ...props }, children);
    a.addEventListener('click', (e) => { if (plainClick(e)) { e.preventDefault(); go(path); } });
    return a;
  }

  // ==================== Shared state: overview, health, scan ====================

  // A tiny publish/subscribe list. A header is built again whenever a page redraws; a subscriber whose node has been in the page and is gone is dropped.
  function makeBus() {
    const subs = new Set();
    return {
      add(fn, node) { const rec = { fn, node }; subs.add(rec); return () => subs.delete(rec); },
      emit(v) {
        subs.forEach((rec) => {
          if (rec.node) { if (rec.node.isConnected) rec.node._srwSeen = true; else if (rec.node._srwSeen) { subs.delete(rec); return; } }
          try { rec.fn(v); } catch (e) { /* a header that is half gone */ }
        });
      },
    };
  }
  const overviewBus = makeBus();
  async function fetchOverview(force = false) {
    if (!force && state.overview && Date.now() - state.overviewAt < 15000) return state.overview;
    if (state.overviewPromise) return state.overviewPromise;
    state.overviewPromise = runOp('ui_overview', { recent: 8 }).then((o) => {
      if (o && !o.error && o.queue) { state.overview = o; state.overviewAt = Date.now(); overviewBus.emit(o); }
      return state.overview;
    }).catch(() => state.overview).finally(() => { state.overviewPromise = null; });
    return state.overviewPromise;
  }
  const onOverview = (fn, node) => { const off = overviewBus.add(fn, node); if (state.overview) fn(state.overview); return off; };
  window.addEventListener('srw:counts-changed', () => fetchOverview(true));

  const health = { stash: null, sidecar: null, version: '', dev: false, at: 0, promise: null, tips: {} };
  const healthBus = makeBus();
  async function checkHealth(force = false) {
    if (!force && Date.now() - health.at < 20000) return health;
    if (health.promise) return health.promise;
    health.promise = (async () => {
      try {
        const r = await runOp('connections_check', { only: 'stash' });
        if (!r || r.error) {
          Object.assign(health, { sidecar: false, stash: null, tips: { sidecar: (r && r.error) || 'Sidecar not reachable', stash: 'Unknown (sidecar not reachable)' } });
        } else {
          const s = r.stash || {};
          Object.assign(health, { sidecar: true, stash: !!s.ok, tips: { sidecar: 'Sidecar reachable', stash: s.ok ? 'Stash reachable' : (s.error || 'Stash not reachable from the sidecar') } });
          if (SRW.askFileHandling) SRW.askFileHandling().catch(() => {}); // v0.339.0: the one-time question, once per page load
          runOp('sidecar_health').then((h) => {
            if (h && h.version) {
              health.version = h.version;
              health.dev = !!h.dev_mode;
              health.mismatch = h.version !== SRW.PLUGIN_VERSION;
              healthBus.emit(health);
            }
          }).catch(() => {});
        }
      } catch (e) {
        Object.assign(health, { sidecar: false, stash: null, tips: { sidecar: e.message, stash: 'Unknown' } });
      }
      health.at = Date.now();
      healthBus.emit(health);
      return health;
    })().finally(() => { health.promise = null; });
    return health.promise;
  }

  const scan = { running: false, text: '', pct: 0 };
  const scanBus = makeBus();
  let scanTimer = null;
  async function pollScan() {
    let st = null;
    try { st = await runOp('scan_status'); } catch (e) { return; }
    const p = (st && st.progress) || {};
    const running = !!(p.phase && p.phase !== 'idle');
    scan.running = running;
    scan.pct = p.total ? Math.round((p.current / p.total) * 100) : 0;
    scan.text = !running ? '' : (p.phase === 'syncing' ? 'Syncing the watchlist…' : `Scanning ${p.current || 0}/${p.total || '?'}${p.entity_name ? ` — ${p.entity_name}` : ''}`);
    scanBus.emit(scan);
    clearTimeout(scanTimer);
    scanTimer = setTimeout(pollScan, running ? 3000 : 20000);
    if (!running && scan.wasRunning) fetchOverview(true);
    scan.wasRunning = running;
  }

  async function runScan(btn) {
    const { notify } = SRW;
    btn.disabled = true;
    try {
      const scenes = await SRW.scopeAllows('scenes');
      const movies = await SRW.scopeAllows('movies');
      const parts = [];
      if (scenes) {
        const p = runOp('scan_run').catch((e) => ({ error: e.message }));
        setTimeout(pollScan, 1200);
        const r = await p;
        parts.push(r && r.error ? `scenes: ${r.error}` : 'scene scan finished');
      }
      if (movies) {
        const r = await runOp('films_feed_run').catch((e) => ({ error: e.message }));
        if (r.error) parts.push(`movies: ${r.error}`);
        else if (r.skipped) parts.push(`movies: ${r.reason}`);
        else if (r.baseline) parts.push('movie feed: starting point set');
        else parts.push(`${r.added} new movie(s) suggested`);
      }
      notify('Scan', parts.join(' · ') || 'Nothing to scan (Settings > Content).', parts.some((x) => /error|:\s*\w+.*fail/i.test(x)) ? 'error' : 'success');
      await fetchOverview(true);
      window.dispatchEvent(new CustomEvent('srw:scan-finished'));
    } finally { btn.disabled = false; pollScan(); }
  }

  // ==================== Header ====================

  const ic = (names) => { for (const n of names) { const i = SRW.icon(n); if (i) return i; } return null; };

  function buildHealth() {
    const mk = (label) => { const dot = el('span', { className: 'srw-status-dot' }); return { dot, label: el('span', { className: 'srw-status-label', textContent: label }), node: null }; };
    const stash = mk('Stash'); const side = mk('Sidecar'); const dev = mk('Dev mode');
    [stash, side, dev].forEach((x) => { x.node = el('span', { className: 'srw-health-item' }, [x.dot, x.label]); });
    dev.node.hidden = true;
    // "Sidecar v0.x" opens the project page on GitHub (as in the old header, v0.257.0; the click does not also run the health check)
    const sideLink = el('a', { className: 'srw-status-label srw-status-link', href: SRW.GITHUB_URL, target: '_blank', rel: 'noopener noreferrer', textContent: 'Sidecar',
      title: 'Open the Release Manager project page on GitHub' });
    sideLink.addEventListener('click', (e) => e.stopPropagation());
    side.label.replaceWith(sideLink);
    side.label = sideLink;
    const pill = el('div', { className: 'srw-health-pill', title: 'Click to check again' }, [stash.node, side.node, dev.node]);
    const paint = (h) => {
      stash.dot.className = `srw-status-dot${h.stash === true ? ' ok' : h.stash === false ? ' down' : ''}`;
      side.dot.className = `srw-status-dot${h.sidecar === true ? (h.mismatch ? ' warn' : ' ok') : h.sidecar === false ? ' down' : ''}`;
      stash.node.title = (h.tips && h.tips.stash) || '';
      side.label.textContent = h.version ? `Sidecar v${h.version}` : 'Sidecar';
      side.node.title = h.mismatch ? `Sidecar v${h.version} but the plugin is v${SRW.PLUGIN_VERSION}: rebuild the sidecar container (docker compose up -d --build) so both match.` : ((h.tips && h.tips.sidecar) || '');
      dev.node.hidden = !h.dev;
      dev.dot.className = 'srw-status-dot warn';
      dev.node.title = 'This sidecar was started with SRM_DEV_MODE: it runs no scan, search, import or sync job (manual actions still work).';
    };
    healthBus.add(paint, pill);
    paint(health);
    pill.addEventListener('click', () => checkHealth(true));
    checkHealth();
    return pill;
  }

  function hubBadges(hub) {
    const out = [];
    if (hub.key === 'queue') {
      // built with the count already in it (kept between pages): an empty hidden badge was filled only by the next live event, so the
      // blue pill vanished on every page change and came back seconds later (v0.284.1)
      const running = SRW.activityBadge();
      const attn = el('span', { className: 'srw-attn-badge', title: 'Waiting for a decision from you (review, stuck, failed, file missing)' });
      attn.hidden = true;
      out.push(running, attn);
    } else if (hub.key === 'discover') {
      const n = el('span', { className: 'srw-count-badge', title: 'New releases' });
      n.hidden = true;
      out.push(n);
    }
    return out;
  }

  function paintHubBadges(root, o) {
    const q = o.queue || {};
    const attn = root.querySelector('.srw-attn-badge');
    if (attn) { attn.textContent = String(q.needs_you || 0); attn.hidden = !q.needs_you; }
    const n = root.querySelector('.srw-hub[data-hub="discover"] .srw-count-badge');
    if (n) { const c = sum(o, ['scenes', 'new'], ['movies', 'suggested']); n.textContent = c > 999 ? '999+' : String(c); n.hidden = !c; }
    if (o.queue && typeof o.queue.running === 'number') SRW.setActivityCount(o.queue.running);
    // this header may not be in the page yet (setActivityCount only reaches nodes that are), so its own badge is set here too
    const run = root.querySelector('.srw-activity-badge');
    if (run && o.queue && typeof o.queue.running === 'number') { run.textContent = String(o.queue.running); run.hidden = !o.queue.running; }
  }

  function viewItems(hubKey) { return (VIEWS[hubKey] || []); }

  // Scenes | Movies (v0.279.0): Discover and Queue show one kind at a time; the choice is kept in this browser.
  const KIND_KEY = 'srw:kind';
  const SPLIT_HUBS = ['discover', 'queue'];
  const ONE_LIST = ['log', 'find'];
  function kind() { try { return localStorage.getItem(KIND_KEY) === 'movies' ? 'movies' : 'scenes'; } catch (e) { return 'scenes'; } }
  function setKind(k) { try { localStorage.setItem(KIND_KEY, k); } catch (e) { /* ignore */ } }
  // what waits per kind, so a movie that needs you is not out of sight while the scenes are shown
  const KIND_TOTAL = { discover: (o, k) => num(o, k, k === 'movies' ? 'suggested' : 'new'),
    queue: (o, k) => ['review', 'stuck', 'failed', 'source_missing'].reduce((n, f) => n + num(o, k, f), 0) + (k === 'scenes' ? num(o, 'queue', 'torrent_problems') : 0) };

  // The switch itself: `onPick(kind)` is told what was clicked; setCounts({scenes, movies}) sets the numbers, setActive(kind) the choice.
  function kindToggle(active, onPick) {
    const row = el('div', { className: 'srw-kind-switch' });
    const parts = ['scenes', 'movies'].map((k) => {
      const badge = el('span', { className: 'srw-subnav-badge' });
      badge.hidden = true;
      const b = el('button', { type: 'button', className: `srw-kind${k === active ? ' active' : ''}` }, [k === 'scenes' ? 'Scenes' : 'Movies', badge]);
      b.addEventListener('click', () => onPick(k));
      row.appendChild(b);
      return { k, b, badge };
    });
    SRW.getContentScope().then((scope) => { row.hidden = scope !== 'both'; });
    return {
      row,
      setActive: (key) => parts.forEach(({ k, b }) => b.classList.toggle('active', k === key)),
      setCounts: (counts) => parts.forEach(({ k, badge }) => { const n = counts[k]; badge.hidden = !n; badge.textContent = n > 9999 ? '9999+' : String(n || ''); }),
    };
  }

  function buildKindSwitch(hubKey) {
    const toggle = kindToggle(SRW.viewKind || kind(), (k) => {
      if (k === SRW.viewKind) return;
      setKind(k);
      mount(document.querySelector('#srw-plugin-root'), { subpath: `/${hubKey}/${state.route.view || ''}` });
    });
    onOverview((o) => toggle.setCounts({ scenes: KIND_TOTAL[hubKey](o, 'scenes'), movies: KIND_TOTAL[hubKey](o, 'movies') }), toggle.row);
    return toggle.row;
  }

  function buildSubnav(hubKey, activeView) {
    const items = viewItems(hubKey);
    if (!items.length) return null;
    const nav = el('nav', { className: 'srw-subnav', 'aria-label': `${hubKey} views` });
    const nodes = new Map();
    let groupEl = null;
    items.forEach((it) => {
      if (it.group) {
        groupEl = el('div', { className: 'srw-subnav-group' }, [el('span', { className: 'srw-subnav-caption', textContent: it.group })]);
        nav.appendChild(groupEl);
        return;
      }
      const badge = el('span', { className: 'srw-subnav-badge' });
      badge.hidden = true;
      const a = link(`${BASE_OF(hubKey)}/${it.key}`.replace(BASE, ''), { className: `srw-subnav-item${it.tone ? ` srw-tone-${it.tone}` : ''}${it.key === activeView ? ' active' : ''}`, title: it.tip || '', 'data-view': it.key }, [it.label, badge]);
      (groupEl || nav).appendChild(a);
      nodes.set(it.key, { a, badge, it });
    });
    const paint = (o) => {
      nodes.forEach(({ a, badge, it }) => {
        let n = it.count ? Number(it.count(o, SRW.viewKind || kind())) || 0 : null;
        if (n == null && it.mirror) n = mirrored(it.mirror);
        badge.hidden = !n;
        badge.textContent = n > 9999 ? '9999+' : String(n || '');
        a.classList.toggle('srw-zero', !n);
      });
    };
    // scope: scene-only / movie-only views are hidden like the old pages were
    items.forEach((it) => { if (it.scope && nodes.has(it.key)) SRW.scopeAllows(it.scope).then((ok) => { if (!ok) nodes.get(it.key).a.hidden = true; }); });
    nav._paint = paint;
    nav._nodes = nodes;
    onOverview(paint, nav);
    // counts the overview does not have come from the module's own tab labels ("Probably inactive (3)")
    const onPanes = () => { if (nav.isConnected) paint(state.overview || {}); else if (nav._srwSeen) window.removeEventListener('srw:panes-changed', onPanes); if (nav.isConnected) nav._srwSeen = true; };
    window.addEventListener('srw:panes-changed', onPanes);
    return nav;
  }
  const BASE_OF = (hubKey) => `${BASE}${(HUBS.find((h) => h.key === hubKey) || {}).path || ''}`;
  function mirrored([storeKey, key]) {
    const reg = window.SRW.panes && window.SRW.panes[storeKey];
    if (!reg) return null;
    const i = reg.items.findIndex((it) => it.key === key);
    if (i < 0) return null;
    const m = (reg.buttons[i].textContent || '').match(/\((\d+)\)/);
    return m ? Number(m[1]) : null;
  }

  function buildHeader() {
    SRW.applyThemeColors();
    SRW.installPageIcons();
    const { hub, view } = state.route;
    const links = HUBS.map((h) => {
      const a = link(h.path, { className: `srw-hub${h.key === hub ? ' active' : ''}`, title: h.tip, 'data-hub': h.key }, [ic(h.icons), el('span', { className: 'srw-hub-label', textContent: h.label }), ...hubBadges(h)]);
      return a;
    });
    HUBS.forEach((h, i) => { if (h.scope && h.key !== hub) SRW.scopeAllows(h.scope).then((ok) => { if (!ok) links[i].hidden = true; }); });

    const find = el('button', { type: 'button', className: 'srw-find', title: 'Jump to any page, tool or setting (Ctrl+K or /)' },
      [ic(['faMagnifyingGlass', 'faSearch']), el('span', { className: 'srw-find-text', textContent: 'Jump to…' }), el('kbd', { textContent: 'Ctrl K' })]);
    find.addEventListener('click', () => openPalette());
    const scanBtn = el('button', { type: 'button', className: 'srw-btn srw-btn-primary srw-scan-btn', title: 'Look up new releases of everything you follow now (otherwise on the schedule from Settings > Jobs)' },
      [ic(['faRotate', 'faArrowsRotate']), el('span', { textContent: 'Run scan' })]);
    scanBtn.addEventListener('click', () => runScan(scanBtn));
    const scanBar = el('div', { className: 'srw-shell-scan', hidden: true }, [el('div', { className: 'srw-progress-track' }, [el('div', { className: 'srw-progress-fill' })]), el('span', { className: 'srw-hint' })]);
    const paintScan = (s) => {
      scanBar.hidden = !s.running;
      scanBar.querySelector('.srw-progress-fill').style.width = `${s.pct}%`;
      scanBar.querySelector('.srw-hint').textContent = s.text;
      scanBtn.classList.toggle('srw-busy', s.running);
    };
    scanBus.add(paintScan, scanBar);
    paintScan(scan);
    pollScan();

    const top = el('div', { className: 'srw-shell-top' }, [
      el('a', { className: 'srw-page-title-link srw-brand', href: BASE, title: 'Release Manager: Home' }, [el('img', { className: 'srw-page-title-icon', src: `${SRW.ICON_BASE}icon.svg`, alt: '' }), 'Release Manager']),
      buildHealth(),
      el('span', { className: 'srw-shell-spacer' }),
      find, scanBtn,
    ]);
    top.querySelector('.srw-brand').addEventListener('click', (e) => { if (plainClick(e)) { e.preventDefault(); go(''); } });
    const nav = el('nav', { className: 'srw-hubnav', role: 'tablist' }, links);
    const header = el('div', { className: 'srw-page-header srw-shell' }, [top, nav]);
    if (SPLIT_HUBS.includes(hub)) {
      const kinds = buildKindSwitch(hub);
      if (ONE_LIST.includes(view)) kinds.style.visibility = 'hidden'; // log and search are for both kinds; the switch's place stays so the menu does not move
      header.appendChild(kinds);
    }
    const sub = buildSubnav(hub, view);
    if (sub) header.appendChild(sub);
    header.appendChild(scanBar);
    // badges + live refresh of the numbers: pushed events from the sidecar, else every 30 s
    onOverview((o) => paintHubBadges(header, o), header);
    SRW.applyActivityCount();
    fetchOverview();
    SRW.attachLive(header, { onChange: () => fetchOverview(true), onResync: () => fetchOverview(true), onProgress: () => {}, poll: () => fetchOverview(true), pollMs: 30000, safetyMs: 60000 });
    return header;
  }

  // every module calls window.SRW.buildPageHeader('<old key>'): the key no longer matters, the route does
  // (v0.280.0: the shell draws the header itself, above the page, so it stays while a page is built; a module's header is an empty anchor)
  SRW.buildPageHeader = () => el('div', { className: 'srw-header-anchor' });

  // ==================== Mounting a destination ====================

  function activeViewDef() {
    const { hub, view } = state.route;
    return viewItems(hub).find((v) => v.key === view) || null;
  }

  async function chooseQueueView() {
    const o = await Promise.race([fetchOverview(), new Promise((r) => setTimeout(() => r(null), 2500))]);
    const q = (o && o[kind()]) || {};
    return ['review', 'failed', 'stuck', 'downloading', 'wanted'].map((k) => [k, k === 'failed' ? (q.failed || 0) + (q.source_missing || 0) : q[k]]).find(([, n]) => n > 0)?.[0] || 'downloading';
  }

  async function mount(container, route) {
    let r = resolve(route.subpath);
    if (r.hub === 'queue' && !r.view) { r.view = await chooseQueueView(); r.legacy = r.legacy || `/queue/${r.view}`; }
    if (r.legacy != null) { try { history.replaceState(null, '', `${BASE}${r.legacy}`); } catch (e) { /* ignore */ } SRW.acknowledgeUrl(); }
    state.route = r;
    document.body.dataset.srwHub = r.hub;
    // Warm what every row needs for its links before any module builds one.
    await SRW.loadMetadataProviderUrls();
    const scope = await SRW.getContentScope();
    await SRW.getSearchCapabilities(); // whether Whisparr's parts are shown
    SRW.viewKind = SPLIT_HUBS.includes(r.hub) && !ONE_LIST.includes(r.view) ? (scope === 'both' ? kind() : scope) : null;
    const def = activeViewDef();
    const force = (def && def.panes) || {};
    const hide = new Set(Object.keys(force));
    // Hubs where the module's own tab strip stays: none of the managed ones. Library and Settings keep their own side navigation.
    SRW.paneControl = def ? { force, hide } : { force: {}, hide: new Set() };
    container.classList.toggle('srw-hub-managed', !!def);
    container.dataset.hub = r.hub;
    container.dataset.view = r.view || '';
    const M = (name) => window[name];
    // A new node for every page: a page still being built when the next one is opened writes into its own, detached one.
    const page = el('div', { className: 'srw-page' });
    container.replaceChildren(buildHeader(), page);
    if (r.hub === 'home') return M('SRW_Home').render(page);
    if (r.hub === 'settings') return r.view === 'setup' ? M('SRW_Settings').renderSetup(page) : M('SRW_Settings').render(page);
    if (r.hub === 'library') return M('SRW_Maintenance').render(page);
    if (r.hub === 'following') return M('SRW_Settings').renderWatchlistPage(page);
    const module = def ? def.module : 'releases';
    if (module === 'search') return M('SRW_Search').render(page);
    if (module === 'activity') return M('SRW_Activity').render(page);
    if (module === 'history') return M('SRW_History').render(page);
    return M('SRW_Releases').render(page);
  }

  // ==================== Jump-to palette ====================

  const SETTINGS_TARGETS = [
    ['General', 'general', 'content scope scenes movies groups watchlist source favorites tag releases page list size setup guide whisparr workflow scope'],
    ['Connections', 'connections', 'stash url api key stashdb theporndb fansdb javstash stash-box download client sabnzbd qbittorrent prowlarr whisparr check connection favorites sync identify colour'],
    ['Search & Quality', 'search_quality', 'search backend prowlarr indexers newznab torznab quality profile max size grabs per day studio gate torrent seeders health fallback encode transcode 1080p hardware'],
    ['Import & Naming', 'import_naming', 'file import downloads mount fingerprints submit safety check organized hook naming format folder hardlinks permissions chmod sabnzbd archive'],
    ['Data & Backup', 'data', 'recycle bin restore history log retention backup move export import transfer zip restart sidecar'],
    ['Schedules', 'jobs', 'schedule scan interval re-scan upgrade search movie search feed inactive probably job hours review recheck'],
  ];
  // Single settings that Jump to finds by name or by key (v0.285.0): [tab it normally sits in, key, label]. The settings page looks the row up by its key
  // and opens the tab that holds it, so the tab here is only the fallback. scripts/test_palette_settings.py checks every row built with
  // appendSettingRow() is listed.
  const SETTING_ENTRIES = [
    ['general', 'film_whisparr_file_auto', 'Tell Whisparr the folder of imported movies'],
    ['general', 'film_library_auto', 'Use the existing file automatically'],
    ['search_quality', 'max_grabs_per_day', 'Maximum grabs per day (all kinds)'],
    ['search_quality', 'studio_gate_enabled', 'Needs review: set aside releases of an unrelated studio'],
    ['search_quality', 'studio_platform_names', 'Platform names (never judged as a different studio)'],
    ['jobs', 'upgrade_search_enabled', 'Automatic upgrade search'],
    ['jobs', 'upgrade_dry_run_button', 'Dry-run button on Upgrade wanted'],
    ['jobs', 'vr_upgrade_min_mbps', 'VR file below this bitrate is an upgrade candidate (Mbit/s)'],
    ['jobs', 'upgrade_search_interval_hours', 'Upgrade search: at most every (hours)'],
    ['jobs', 'upgrade_search_per_run', 'Upgrade search: candidates per run'],
    ['jobs', 'inactive_after_months', 'Probably inactive: no new scene for (months)'],
    ['jobs', 'inactive_check_interval_hours', 'Probably inactive: refresh data every (hours)'],
    ['jobs', 'search_mode', 'Search mode'],
    ['jobs', 'rss_interval_minutes', 'RSS pull every (minutes)'],
    ['import_naming', 'sabnzbd_downloads_root_path', 'Completed downloads folder, as the client calls it'],
    ['import_naming', 'local_downloads_mount', 'Completed downloads folder as this program sees it'],
    ['connections', 'stash_url', 'Stash URL'],
    ['connections', 'stash_api_key', 'Stash API key'],
  ];
  function paletteEntries() {
    const out = [];
    const add = (label, hint, path, extra = '', kind = 'page') => out.push({ label, hint, path, hay: `${label} ${hint} ${extra}`.toLowerCase(), kind });
    add('Home', 'what needs you, what is running', '', 'overview dashboard start');
    add('Discover: New releases', 'calendar and list of new scenes', '/discover', 'calendar releases new add wishlist');
    add('Discover: Back catalogue', 'older scenes of followed entities', '/discover/late', 'late added backlog catalog');
    viewItems('queue').filter((v) => v.key).forEach((v) => add(`Queue: ${v.label}`, v.tip, `/queue/${v.key}`, 'activity history wishlist download', 'queue'));
    add('Following: Watchlist', 'performers and studios you follow', '/following', 'watchlist favorites');
    add('Following: Probably inactive', 'followed but quiet for a long time', '/following/inactive', 'inactive');
    add('Following: Hidden studios', 'studios you hid', '/following/hidden', 'muted hidden');
    add('Find & add a performer, studio, scene or movie', 'search the stash-boxes', '/discover/find', 'search stashdb theporndb add follow');
    add('Library: Overview', 'every check and fix tool, with what waits', '/library', 'maintenance health');
    const areas = (window.SRW_Maintenance && window.SRW_Maintenance.areas) || [];
    areas.forEach((a) => add(`Library: ${a.label}`, a.hint || '', `/library/${a.key}`, `maintenance ${a.group || ''}`, 'library'));
    SETTINGS_TARGETS.forEach(([label, key, words]) => add(`Settings: ${label}`, words.split(' ').slice(0, 7).join(', '), `/settings#${key}`, words, 'settings'));
    SETTING_ENTRIES.filter(([, key]) => SRW.whisparrOn() || !['film_whisparr_file_auto', 'film_library_auto'].includes(key)).forEach(([tab, key, label]) => add(`Setting: ${label}`, key, `/settings#${tab}:${key}`, `${key} ${key.replace(/_/g, ' ')}`, 'settings'));
    add('Settings: Setup guide', 'first steps, step by step', '/setup', 'setup wizard first start');
    return out;
  }

  // The pages for the fold-out of the Plugin Menu (v0.284.0): the destinations, each with its own pages, as in "Jump to".
  let menuScope = 'both';
  function menuPages() {
    SRW.getContentScope().then((s) => { menuScope = s; }); // for the next time the menu opens
    const page = (label, path, extra = {}) => ({ label, path: `${BASE}${path}`, ...extra });
    const views = (hub) => viewItems(hub).filter((v) => v.key).map((v) => page(v.label, `/${hub}/${v.key}`));
    const areas = (window.SRW_Maintenance && window.SRW_Maintenance.areas) || [];
    // a settings tab is read from the #hash when the page is drawn: reload when it is the page already shown
    const setting = (label, key) => page(label, `/settings#${key}`, { open: () => {
      const there = window.location.pathname === `${BASE}/settings`;
      history.pushState(null, '', `${BASE}/settings#${key}`);
      window.dispatchEvent(new PopStateEvent('popstate'));
      if (there) window.location.reload();
    } });
    const inside = {
      discover: views('discover'),
      queue: views('queue'),
      following: views('following'),
      library: [page('Overview', '/library'), ...areas.map((a) => page(a.label, `/library/${a.key}`))],
      settings: [...SETTINGS_TARGETS.map(([label, key]) => setting(label, key)), page('Setup guide', '/setup')],
    };
    return HUBS.filter((h) => !(h.scope === 'scenes' && menuScope === 'movies')).map((h) => page(h.label, h.path, { pages: inside[h.key] }));
  }

  let palette = null;
  function openPalette(prefill = '') {
    if (palette) { palette.input.focus(); return; }
    const entries = paletteEntries();
    const input = el('input', { type: 'text', className: 'srw-palette-input form-control', placeholder: 'Jump to a page, tool or setting — or type a name to search for it…', autocomplete: 'off', spellcheck: 'false' });
    const list = el('ul', { className: 'srw-palette-list', role: 'listbox' });
    const overlay = el('div', { className: 'srw-palette-overlay' }, [el('div', { className: 'srw-palette', role: 'dialog', 'aria-label': 'Jump to' }, [input, list, el('div', { className: 'srw-palette-foot srw-hint', textContent: '↑↓ choose · Enter open · Esc close' })])]);
    let shown = []; let sel = 0;
    const act = (e) => {
      close();
      // leaving the Settings page with unsaved changes: ask first, then run this entry again
      if (e.path && `${BASE}${e.path.split('#')[0]}` !== window.location.pathname && SRW.leaveGuard && !SRW.leaveGuard.allow(() => act(e))) return;
      if (e.run) e.run(); else if (e.path && e.path.includes('#')) { const [p, h] = e.path.split('#'); history.pushState(null, '', `${BASE}${p}#${h}`); window.dispatchEvent(new PopStateEvent('popstate')); if (state.route.hub === 'settings') window.location.reload(); } else go(e.path);
    };
    const draw = () => {
      const q = input.value.trim().toLowerCase();
      const words = q.split(/\s+/).filter(Boolean);
      shown = (words.length ? entries.filter((e) => words.every((w) => e.hay.includes(w))) : entries).slice(0, 12);
      const dynamic = [];
      if (q.length >= 2) {
        dynamic.push({ label: `Find “${input.value.trim()}” on the stash-boxes`, hint: 'performers, studios, scenes, movies', run: () => go(`/discover/find?q=${encodeURIComponent(input.value.trim())}`), kind: 'action' });
        dynamic.push({ label: `Open the scenes of “${input.value.trim()}” in your Stash`, hint: 'opens Stash\'s own search', run: () => { window.location.href = `/scenes?q=${encodeURIComponent(input.value.trim())}`; }, kind: 'action' });
      }
      shown = shown.concat(dynamic);
      if (!words.length) shown = shown.concat([{ label: 'Run scan', hint: 'look up new releases now', run: () => document.querySelector('.srw-scan-btn') && document.querySelector('.srw-scan-btn').click(), kind: 'action' }]);
      sel = Math.min(sel, Math.max(0, shown.length - 1));
      list.replaceChildren(...shown.map((e, i) => {
        const li = el('li', { className: `srw-palette-item${i === sel ? ' active' : ''}`, role: 'option' }, [el('span', { className: `srw-palette-kind srw-palette-kind-${e.kind}`, textContent: e.kind }), el('span', { className: 'srw-palette-label', textContent: e.label }), el('span', { className: 'srw-palette-hint', textContent: e.hint || '' })]);
        li.addEventListener('mousemove', () => { if (sel !== i) { sel = i; draw(); } });
        li.addEventListener('click', () => act(e));
        return li;
      }));
      if (!shown.length) list.appendChild(el('li', { className: 'srw-palette-empty srw-hint', textContent: 'Nothing matches.' }));
    };
    function close() { overlay.remove(); document.removeEventListener('keydown', onKey, true); palette = null; }
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); close(); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); sel = (sel + 1) % Math.max(1, shown.length); draw(); list.querySelector('.active')?.scrollIntoView({ block: 'nearest' }); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); sel = (sel - 1 + shown.length) % Math.max(1, shown.length); draw(); list.querySelector('.active')?.scrollIntoView({ block: 'nearest' }); }
      else if (e.key === 'Enter' && shown[sel]) { e.preventDefault(); act(shown[sel]); }
    }
    overlay.addEventListener('mousedown', (e) => { if (e.target === overlay) close(); });
    input.addEventListener('input', () => { sel = 0; draw(); });
    document.addEventListener('keydown', onKey, true);
    document.body.appendChild(overlay);
    palette = { input, close };
    input.value = prefill;
    draw();
    input.focus();
  }
  document.addEventListener('keydown', (e) => {
    if (!document.querySelector('#srw-plugin-root')) return;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || '') || (e.target && e.target.isContentEditable);
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); }
    else if (e.key === '/' && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); openPalette(); }
  });

  // ==================== Link labels ====================
  //
  // Every link of a plugin page says where it goes (v0.275.0): "Stash" = your own Stash instance (a scene, performer, studio or group page of
  // your library), a coloured provider tag (StashDB, ThePornDB, FansDB, ...) = that stash-box's website (opens in a new tab), a grey arrow = any other
  // outside page (an indexer's details page, a shop). The modules build their links as before; this pass sorts them by address and adds a tooltip
  // ("Opens on StashDB (new tab)"), a class (srw-lnk-local / -box / -ext) and, on scene / movie titles, a small tag after the title.
  let hostMap = null;
  async function buildHostMap() {
    await SRW.loadProviders();
    hostMap = new Map([['stashdb.org', 'stashdb'], ['theporndb.net', 'theporndb'], ['api.theporndb.net', 'theporndb']]);
    SRW.providerKeys().forEach((k) => {
      const url = SRW.providerInfo(k).url;
      if (!url) return;
      try { hostMap.set(new URL(url).host, k); } catch (e) { /* not a URL */ }
    });
  }
  const KIND = { scenes: 'scene', scene: 'scene', performers: 'performer', studios: 'studio', groups: 'group', tags: 'tag', galleries: 'gallery', images: 'image', movies: 'movie' };
  function classifyLink(a) {
    const raw = a.getAttribute('href') || '';
    if (!raw || raw === '#' || raw.startsWith('#') || /^(javascript|mailto|data|blob):/i.test(raw)) return null;
    let u;
    try { u = new URL(raw, window.location.href); } catch (e) { return null; }
    if (u.origin === window.location.origin) {
      if (u.pathname.startsWith(BASE) || u.pathname.startsWith('/plugin/')) return null; // this plugin's own pages / assets
      const m = u.pathname.match(/^\/([a-z]+)(?:\/|$)/);
      return { type: 'local', kind: (m && KIND[m[1]]) || 'page', label: 'Stash' };
    }
    const provider = hostMap && hostMap.get(u.host);
    if (provider) {
      const m = u.pathname.match(/\/([a-z]+)\/[^/]+$/);
      return { type: 'box', provider, kind: (m && KIND[m[1]]) || 'page', label: SRW.providerLabel(provider) };
    }
    return { type: 'ext', host: u.host.replace(/^www\./, ''), label: u.host.replace(/^www\./, '') };
  }
  function decorateLink(a) {
    const raw = a.getAttribute('href') || '';
    if (a.dataset.srwHref === raw) return;
    a.dataset.srwHref = raw;
    a.classList.remove('srw-lnk-local', 'srw-lnk-box', 'srw-lnk-ext', 'srw-has-chip');
    if (a._srwChip) { a._srwChip.remove(); a._srwChip = null; }
    if (a._srwBaseTitle === undefined) a._srwBaseTitle = a.getAttribute('title') || '';
    const c = classifyLink(a);
    if (!c) return;
    a.classList.add('srw-lnk', `srw-lnk-${c.type}`);
    if (c.provider) a.dataset.provider = c.provider; else delete a.dataset.provider;
    const where = c.type === 'local' ? `Opens in your Stash${c.kind !== 'page' ? ` (${c.kind})` : ''}` : c.type === 'box' ? `Opens ${c.label} (${c.kind === 'page' ? 'external site' : `${c.kind} page, external`}) in a new tab` : `Opens ${c.host} (external site) in a new tab`;
    const base = a._srwBaseTitle;
    // the tooltip keeps what the module wrote ("Open this scene in Stash (new tab)") unless it already names the target
    a.title = base && new RegExp(c.type === 'local' ? 'stash' : c.label, 'i').test(base) ? base : (base ? `${where} — ${base}` : where);
    if (c.type !== 'local' && !a.target) { a.target = '_blank'; a.rel = 'noopener noreferrer'; }
    // Thumbnails: the tag sits in the corner of the picture. Titles: right behind the text. Everything else (icon buttons, names, "Play in Stash"): tooltip and colour only.
    const text = (a.textContent || '').trim();
    const isThumb = !text && a.querySelector('img');
    const titleLike = text.length > 6 && c.kind !== 'performer' && c.kind !== 'studio' && !a.closest('button, .srw-btn, .srw-rr-actions, .srw-cal-actions, .srw-sidenav, .srw-subnav, .srw-hubnav, .srw-pager, .srw-chip, .srw-linkchip, .srw-cal-pill, .srw-cal-day')
      && (c.kind === 'scene' || c.kind === 'group' || c.kind === 'movie' || c.type === 'box');
    // A release row names its provider in a pill already: no second tag behind the TITLE (v0.277.0). The cover keeps its corner tag (v0.315.7): without
    // it the cover of such a row got the plain "↗" arrow of the text links instead, and covers looked different from row to row (Stash / StashDB / arrow).
    const rowNamesProvider = c.type === 'box' && !!a.closest('li.srw-release-item')?.querySelector('.srw-provider-badge');
    if (isThumb) { a.dataset.linkLabel = c.type === 'local' ? 'Stash' : `${c.label} ↗`; a.classList.add('srw-lnk-thumb'); }
    else if (rowNamesProvider) return;
    else if (titleLike) {
      const chip = el('span', { className: `srw-linkchip srw-linkchip-${c.type}`, title: where, textContent: c.type === 'local' ? 'Stash' : `${c.label} ↗` });
      if (c.provider) chip.dataset.provider = c.provider;
      // In a flex / grid parent, or when the title is a block of its own, a sibling would land on the next row: the two go into one wrapper
      // (a plain block, the title turned inline) so that the tag always follows the last word of the title.
      const parent = a.parentElement;
      if (parent && !parent.classList.contains('srw-linkwrap')) {
        const pd = getComputedStyle(parent).display;
        if (/flex|grid/.test(pd) || getComputedStyle(a).display === 'block') {
          const wrap = el('span', { className: 'srw-linkwrap' });
          a.replaceWith(wrap);
          wrap.appendChild(a);
        }
      }
      a.after(chip);
      a._srwChip = chip;
      a.classList.add('srw-has-chip');
    }
  }
  let decorateQueued = false;
  function decorateAll(root) {
    if (!hostMap) { buildHostMap().then(() => decorateAll(root)); return; }
    root.querySelectorAll('a[href]').forEach(decorateLink);
  }
  // Picture fit: a picture is cropped (cover) only while it is close to the shape of its box, otherwise it is shown whole (contain) on a dark
  // background -- so a portrait scene is never squeezed into a wide box and a wide performer photo is never cut in a tall one.
  // Round avatars are left to CSS (they always crop, towards the top where the face is).
  const FIT_SELECTOR = '.srw-release-thumb, .srw-search-card-image, .srw-film-thumb, .srw-cal-avatar-movie, .srw-wl-avatar-portrait, .srw-vr-thumb';
  function fitImage(img) {
    if (!img || !img.matches || !img.matches(FIT_SELECTOR) || !img.naturalWidth || !img.clientWidth || !img.clientHeight) return;
    if (img.classList.contains('srw-search-card-image-contain') || img.classList.contains('srw-movie-cover')) return; // already shown whole
    const off = Math.abs(Math.log((img.naturalWidth / img.naturalHeight) / (img.clientWidth / img.clientHeight)));
    img.classList.toggle('srw-fit-whole', off > 0.14); // more than ~15% different in shape: do not crop it
  }
  function fitAll(root) { root.querySelectorAll(FIT_SELECTOR).forEach((img) => { if (img.complete) fitImage(img); }); }
  document.addEventListener('load', (e) => { if (e.target && e.target.tagName === 'IMG') fitImage(e.target); }, true);
  window.addEventListener('resize', () => fitAll(document));

  function observeLinks(root) {
    if (root._srwLinkObserver) return;
    const fit = () => fitAll(root);
    const run = () => { decorateQueued = false; decorateAll(root); fit(); };
    const obs = new MutationObserver(() => { if (!decorateQueued) { decorateQueued = true; requestAnimationFrame(run); } });
    obs.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['href'] });
    root._srwLinkObserver = obs;
    run();
  }

  setInterval(() => { if (document.querySelector('#srw-plugin-root .srw-shell')) checkHealth(true); }, 60000);
  window.addEventListener('srw:scan-finished', () => fetchOverview(true));

  SRW.getContentScope && SRW.getContentScope();
  window.SRW_Shell = { menuPages, kind, kindToggle, setKind, HUBS, VIEWS, resolve, mount, go, link, fetchOverview, onOverview, openPalette, observeLinks, state, DEFAULT_VIEW };
})();
