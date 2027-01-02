/**
 * StashReleaseManager - Maintenance page
 * Reachable at /plugins/stash-release-manager/maintenance.
 *
 * Anchors scripts/audit_library_fingerprints.py +
 * scripts/fix_library_mismatches.py's retroactive-mismatch workflow
 * permanently in the plugin itself (2026-09-16 request), instead of
 * only being runnable by hand from the terminal. A "Library Check"
 * (full library, or scoped to one or more directories picked via
 * Stash's own real directory browser -- see buildFolderTree()
 * below) checks every local scene carrying a StashDB stash_id against
 * StashDB's own registered fingerprints (api/library_check.py,
 * api/routers/maintenance.py). Confirmed mismatches (exactly one
 * alternative candidate) can be selected individually or all at once
 * and corrected in bulk, Scene-Tagger-style; ambiguous/unverifiable
 * findings are shown for information only, same "never guess" rule
 * the CLI scripts follow.
 */
(function () {
  'use strict';

  let pollTimer = null;

  // Maintenance areas (2026-10-04, UI review): every tool is its own page with its own address
  // (/plugins/<id>/maintenance/<key>), reached through the side navigation -- no more collapsed sections on one long page.
  const MAINTENANCE_PATH = '/plugins/stash-release-manager/library'; // UI v2: "Maintenance" is the Library destination (the old /maintenance/<key> addresses are rewritten by the shell)
  // Groups of the side menu, by what the user wants to do (UI v2): the order here is the order in the menu. Tool keys are unchanged.
  const AREA_GROUPS = [
    { key: 'identify', label: 'Identify', blurb: 'Find out which scene a file really is' },
    { key: 'files', label: 'Organise files', blurb: 'Bring files in, name them, move them, make them play' },
    { key: 'quality', label: 'Quality', blurb: 'Find files that are worse than they should be' },
    { key: 'movies', label: 'Movies & groups', blurb: 'Films that are made of one or several files' },
    { key: 'clean', label: 'Clean up', blurb: 'Entries that point at nothing' },
  ];
  const AREAS = [
    { key: 'unidentified', group: 'identify', icon: 'faCircleQuestion', label: 'Unidentified scenes', hint: 'Scenes without a provider id: look them up by fingerprint and assign the clear matches', build: (c) => c.appendChild(buildUnidentifiedPage()) },
    { key: 'review', group: 'identify', icon: 'faFingerprint', label: 'Review: Identify', hint: 'Scenes you tagged for review: play them, compare, and pick the right provider scene', build: (c) => buildReviewArea(c) },
    { key: 'untitled', group: 'identify', icon: 'faTags', label: 'Not organized', hint: 'Identified scenes you have not marked Organized yet', build: (c) => c.appendChild(buildNotOrganizedArea()) },
    { key: 'compare', group: 'identify', icon: 'faCodeCompare', label: 'Compare scenes', hint: 'Two scenes that may be the same video: play them side by side and decide', build: (c) => { addSenseNotice(c); c.appendChild(flatten(buildCompareSection('compare'))); } },
    { key: 'library-check', group: 'identify', icon: 'faClipboardCheck', label: 'Fingerprint check', hint: 'Scenes whose StashDB id is wrong, and files registered at several scenes, found by their fingerprints', build: (c) => renderLibraryCheck(c) },
    { key: 'incomplete-metadata', group: 'identify', icon: 'faWandMagicSparkles', label: 'Incomplete metadata', hint: 'Identified scenes whose title is still the file name, or that have no studio or date: fill them from the provider', build: (c) => c.appendChild(buildIncompleteMetadataSection()) },
    { key: 'leftover-files', group: 'quality', icon: 'faBroom', label: 'Left-over old files', hint: 'Old files an upgrade could not move to the recycle bin (a renamer had renamed them): look at them and recycle', build: (c) => c.appendChild(buildLeftoverFilesSection()) },
    { key: 'import', group: 'files', icon: 'faFileImport', label: 'Import folder', hint: 'Bring a folder of videos into the library: identify, rename, move', build: (c) => { c.appendChild(window.SRW.buildSafetyPanel({ compact: true })); c.appendChild(buildImportSection()); } },
    { key: 'organize', group: 'files', icon: 'faFolderTree', label: 'Organize library', hint: 'Naming check of the scene files, studio by studio', build: (c) => { c.appendChild(window.SRW.buildSafetyPanel({ compact: true })); c.appendChild(buildOrganizeSection()); } },
    { key: 'unknown-quality', group: 'files', icon: 'faQuestion', label: 'Unknown quality', hint: 'Files with "Unknown" in their name (an old naming): rename them properly', build: (c) => { c.appendChild(window.SRW.el('p', { className: 'srw-hint', textContent: unknownQualityReason })); c.appendChild(buildUnknownQualitySection()); } },
    { key: 'convert', group: 'files', icon: 'faRightLeft', label: 'Convert', hint: 'Re-encode or repack files that no browser can play', build: (c) => c.appendChild(buildConvertSection()) },
    { key: 'upgrades', group: 'quality', icon: 'faCircleUp', label: 'Upgrade wanted', hint: 'Files below your quality rules, 2D or mono VR, wrong length: search for a better release', build: (c) => c.appendChild(flatten(buildUpgradeSection())) },
    { key: 'vr-check', group: 'quality', icon: 'faVrCardboard', label: 'VR: 2D / mono files', hint: 'VR scenes that are really flat or mono: check the frames and set the verdict', build: (c) => c.appendChild(flatten(buildVrCheckSection())) },
    { key: 'movies', group: 'movies', icon: 'faFilm', label: 'Movies & groups', get hint() { return `Videos without a group, groups that look alike, films already in the library${window.SRW && window.SRW.whisparrOn() ? ', Whisparr tools' : ''}`; }, build: (c) => c.appendChild(buildMoviesSection()) },
    { key: 'duration-movies', group: 'movies', icon: 'faStopwatch', label: 'Duration: movie scenes', hint: 'Movie files whose length does not match the provider: shorter, longer, or the whole film', build: (c) => c.appendChild(buildDurationArea(true)) },
    { key: 'movie-upgrades', group: 'movies', icon: 'faCircleUp', label: 'Upgrade: movies', hint: 'Movie files below your quality profile: a better release is searched', build: (c) => c.appendChild(window.SRW_Films.buildPane('upgrade')) },
    { key: 'multi-file', group: 'movies', icon: 'faLayerGroup', label: 'Multi-file groups', hint: 'Stash groups with more than three files and movies in parts: match their scenes to StashDB or name them', build: (c) => c.appendChild(window.SRW_Films.buildPane('groups')) },
    { key: 'performers', group: 'clean', icon: 'faUserSlash', label: 'Performers without scenes', hint: 'Performers in Stash that have no scene: stop following or delete them', build: (c) => c.appendChild(buildPerformersArea()) },
  ];
  const OVERVIEW_AREA = { key: 'overview', icon: 'faTableCells', label: 'Overview', hint: 'Every tool of the library, with what waits in it' };

  // A tool that used to be a collapsible <details> panel is shown open and without the fold-away behaviour.
  function flatten(node) {
    if (node && node.tagName === 'DETAILS') {
      node.open = true;
      node.classList.add('srw-panel-flat');
    }
    return node;
  }

  let visibleAreas = AREAS;
  // "Unknown quality" (v0.106.2) only matters where Whisparr names/imports files itself (preset full_whisparr -- every other preset
  // imports with this sidecar's own naming, which no longer writes "Unknown"), or when such files are still in the library.
  let unknownQualityReason = '';
  try { unknownQualityReason = window.localStorage.getItem('srw:unknown-quality') || ''; } catch (e) { /* no storage */ }
  // The badge of Organize library: the files of the checked studio list (v0.240.25). The list the page keeps in the browser is the newest (it is lowered
  // by every rename / move at once); the sidecar's number serves when this browser has none. No badge before the first Recount.
  function organizeBadge(fromSidecar) {
    try {
      const last = JSON.parse(window.localStorage.getItem('srw:organize-studios') || 'null');
      if (last && last.verified && Array.isArray(last.studios)) return last.studios.reduce((n, x) => n + (x.total || 0), 0);
    } catch (e) { /* no storage */ }
    return fromSidecar;
  }
  // Which tools exist here: ONE rule for the Library page, the Plugin Menu and "Jump to" (v0.325.5: the menu listed hidden tools, which opened the Overview).
  // Settings > Content hides the areas of the switched-off kind (Review, Import folder and Organize library serve both).
  const SCENE_AREAS = ['library-check', 'compare', 'unknown-quality', 'upgrades', 'vr-check'];
  const MOVIE_AREAS = ['movies', 'duration-movies', 'movie-upgrades', 'multi-file'];
  const areaShown = (a, scope) => (a.key !== 'unknown-quality' || Boolean(unknownQualityReason))
    && !(scope === 'movies' && SCENE_AREAS.includes(a.key)) && !(scope === 'scenes' && MOVIE_AREAS.includes(a.key));
  // Returns the number of "Unknown" files; keeps the reason, also in the browser for the menu after a reload.
  async function checkUnknownQuality(settings) {
    let reason = '';
    let count = 0;
    if (settings.whisparr_scope_preset === 'full_whisparr') {
      reason = 'Shown because Whisparr imports files itself (Settings > Whisparr scope: full Whisparr management) -- its naming can write "Unknown".';
    } else {
      const found = (await window.SRW.runOp('unknown_quality_list')) || {};
      count = (found.items || []).length;
      if (count) reason = `Shown because ${count} file(s) with "Unknown" in the name are still in the library.`;
    }
    unknownQualityReason = reason;
    try { window.localStorage.setItem('srw:unknown-quality', reason); } catch (e) { /* no storage */ }
    return count;
  }
  // For the menu: what it needs to know is read in the background, at most once a page load (the Library page reads it each time it is drawn).
  let areasAsked = false;
  function refreshAreas() {
    window.SRW.getContentScope().then((s) => { contentScope = s; });
    if (areasAsked) return;
    areasAsked = true;
    window.SRW.runOp('settings_get_all').then((s) => checkUnknownQuality(s || {})).catch(() => { areasAsked = false; });
  }
  let watchSource = 'favorites'; // Settings > Watchlist source, read when the page is drawn: decides which button / icon a performer card shows

  // The area named in the address; without one the first area where something waits for a decision (Review, then Compare), else the first.
  let defaultAreaKey = null;
  function areaFromRoute() {
    const m = window.location.pathname.match(/\/(?:library|maintenance)\/([^/]+)/);
    if (m && m[1] === 'overview') return 'overview';
    const found = m && visibleAreas.find((a) => a.key === m[1]);
    return found ? found.key : 'overview';
  }

  // Face recognition is NOT built in (v0.172.0): the separate Stash-Sense 2 plugin does it on Stash's own scene page, and a call from here
  // could break with any update of that plugin. This plugin only points to it.
  const FACE_HINT = 'Face recognition: run Stash-Sense 2 on the scene page in Stash.';
  let senseOn = false; // the plugin "stash-sense2" is installed and enabled (asked by render())
  async function senseInstalled() {
    try {
      const r = await fetch('/graphql', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: '{ plugins { id enabled } }' }) });
      const j = await r.json();
      return ((j.data && j.data.plugins) || []).some((p) => p.id === 'stash-sense2' && p.enabled);
    } catch (e) { return false; }
  }
  function buildFaceHint(s) {
    if (!senseOn) return null;
    const { el } = window.SRW;
    return el('div', { className: 'srw-hint srw-face-hint' }, [
      `${FACE_HINT} `,
      el('a', { href: `/scenes/${s.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `Open scene #${s.id} in Stash ↗` }),
    ]);
  }

  // Notice at the top of Review / Compare.
  function buildSenseNotice() {
    if (!senseOn) return null;
    const { el } = window.SRW;
    return el('div', { className: 'srw-sense-notice' }, [
      el('strong', { textContent: 'Face recognition: ' }),
      'open the scene in Stash (link under the player) and run Stash-Sense 2 there.',
    ]);
  }
  const addSenseNotice = (content) => { const n = buildSenseNotice(); if (n) content.appendChild(n); };

  let contentScope = 'both'; // Settings > Content, set by render() before any area is built
  function buildReviewArea(content) {
    addSenseNotice(content);
    content.appendChild(flatten(buildCompareSection('review')));
  }

  async function render(container) {
    const { el } = window.SRW;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    container.innerHTML = '';
    container.appendChild(window.SRW.buildPageHeader('maintenance'));

    let unknownQualityCount = 0;
    try {
      const settings = (await window.SRW.runOp('settings_get_all')) || {};
      watchSource = settings.watchlist_source === 'tag' ? 'tag' : 'favorites';
      unknownQualityCount = await checkUnknownQuality(settings);
    } catch (e) { /* as before */ }
    const scope = await window.SRW.getContentScope();
    contentScope = scope;
    senseOn = await senseInstalled();
    visibleAreas = AREAS.filter((a) => areaShown(a, scope));

    // What waits for a decision (one cheap local request): numbers behind Review, Compare and Upgrade wanted, and the area opened when the
    // address names none -- the first of Review, Compare that has something open.
    const countFor = (counts) => ({ review: counts && counts.review_open, compare: counts && counts.pairs_open, upgrades: counts && counts.upgrades_open, convert: counts && counts.convert_open,
      'library-check': counts && counts.library_check_open, 'vr-check': counts && counts.vr_open,
      'duration-movies': counts && counts.duration_movies_open, organize: organizeBadge(counts && counts.organize_open) });
    let badges = { ...countFor(null), 'unknown-quality': unknownQualityCount };
    try { badges = countFor(await window.SRW.runOp('maintenance_counts')); } catch (e) { /* no badges */ }

    const navItems = [{ key: OVERVIEW_AREA.key, icon: OVERVIEW_AREA.icon, label: OVERVIEW_AREA.label, href: `${MAINTENANCE_PATH}/overview` }];
    AREA_GROUPS.forEach((g) => {
      const inGroup = visibleAreas.filter((a) => a.group === g.key);
      if (!inGroup.length) return;
      navItems.push({ heading: g.label });
      inGroup.forEach((a) => navItems.push({ key: a.key, icon: a.icon, label: a.label, href: `${MAINTENANCE_PATH}/${a.key}`, badge: badges[a.key] }));
    });
    const badgeState = { ...badges }; // what each tool shows behind its name; the overview cards read the same numbers
    const overviewCards = new Map();
    const content = el('div', { className: 'srw-maintenance-area' });
    let current = null;
    const side = window.SRW.buildSideNav(
      navItems,
      areaFromRoute(),
      (key) => {
        // Own address per area, drawn here without rebuilding the whole page (the watcher is told about the new address).
        try { history.pushState(null, '', `${MAINTENANCE_PATH}/${key}`); } catch (e) { /* ignore */ }
        window.SRW.acknowledgeUrl();
        showArea(key);
      },
    );
    container.appendChild(side.layout(content));

    // The numbers behind the links and on the overview cards are set together.
    const setBadge = (key, n) => {
      side.setBadge(key, n);
      badgeState[key] = n;
      const card = overviewCards.get(key);
      if (card) { card.badge.textContent = n ? String(n) : ''; card.badge.hidden = !n; card.node.classList.toggle('srw-lib-card-open', !!n); }
    };
    function showArea(key) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      const isOverview = key === OVERVIEW_AREA.key;
      const area = isOverview ? OVERVIEW_AREA : (visibleAreas.find((a) => a.key === key) || OVERVIEW_AREA);
      current = area.key;
      side.setActive(area.key);
      content.innerHTML = '';
      if (area === OVERVIEW_AREA) content.appendChild(buildOverview());
      else {
        content.appendChild(el('div', { className: 'srw-lib-crumb' }, [
          el('a', { href: `${MAINTENANCE_PATH}/overview`, textContent: 'Library', onClick: (e) => { e.preventDefault(); openArea('overview'); } }), ' › ', el('strong', { textContent: area.label }),
          area.hint ? el('span', { className: 'srw-hint', textContent: ` — ${area.hint}` }) : null,
        ]));
        area.build(content);
      }
      refreshBadges();
    }
    function openArea(key) {
      try { history.pushState(null, '', `${MAINTENANCE_PATH}/${key}`); } catch (e) { /* ignore */ }
      window.SRW.acknowledgeUrl();
      showArea(key);
    }
    // The overview: every tool as a card under the heading of what it is for, with what waits in it.
    function buildOverview() {
      overviewCards.clear();
      const wrap = el('div', { className: 'srw-lib-overview' }, [
        el('p', { className: 'srw-hint', textContent: 'Tools to check and repair the files you already have. Nothing runs by itself here: open a tool, look at what it finds, and decide.' }),
      ]);
      const attention = visibleAreas.filter((a) => badgeState[a.key] > 0 && ['review', 'compare', 'library-check', 'upgrades', 'vr-check', 'convert', 'duration-movies'].includes(a.key));
      AREA_GROUPS.forEach((g) => {
        const inGroup = visibleAreas.filter((a) => a.group === g.key);
        if (!inGroup.length) return;
        const cards = inGroup.map((a) => {
          const badge = el('span', { className: 'srw-lib-card-badge' });
          const n = badgeState[a.key];
          badge.textContent = n ? String(n) : ''; badge.hidden = !n;
          const node = el('a', { className: `srw-lib-card${n ? ' srw-lib-card-open' : ''}`, href: `${MAINTENANCE_PATH}/${a.key}` }, [
            el('div', { className: 'srw-lib-card-top' }, [window.SRW.icon(a.icon), el('strong', { textContent: a.label }), badge]),
            el('div', { className: 'srw-hint', textContent: a.hint || '' }),
          ]);
          node.addEventListener('click', (e) => { if (e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); openArea(a.key); } });
          overviewCards.set(a.key, { node, badge });
          return node;
        });
        wrap.appendChild(el('section', { className: 'srw-lib-group' }, [el('h3', { textContent: g.label }), el('div', { className: 'srw-hint', textContent: g.blurb }), el('div', { className: 'srw-lib-cards' }, cards)]));
      });
      if (attention.length) wrap.insertBefore(el('p', { className: 'srw-lib-attn' }, [el('strong', { textContent: 'Waiting for you: ' }), attention.map((a) => `${a.label} (${badgeState[a.key]})`).join(' · ')]), wrap.children[1]);
      return wrap;
    }
    // The numbers change while the areas are worked through: asked again whenever an area is opened.
    async function refreshBadges() {
      try {
        const fresh = countFor(await window.SRW.runOp('maintenance_counts'));
        ['review', 'compare', 'upgrades', 'convert', 'library-check', 'vr-check', 'duration-movies', 'organize'].forEach((k) => setBadge(k, fresh[k]));
      } catch (e) { /* keep the old numbers */ }
      refreshSlowBadges();
    }
    // The numbers that need Stash (performers, unidentified scenes, compare groups) come after the page is drawn; the sidecar keeps them for a minute.
    async function refreshSlowBadges() {
      try {
        const slow = (await window.SRW.runOp('maintenance_counts_slow')) || {};
        ['performers', 'unidentified', 'movies', 'untitled'].forEach((k) => { if (slow[k] != null) setBadge(k, slow[k]); });
      } catch (e) { /* no badge */ }
    }
    // Review (and others) tell the page when they changed what is open: the numbers behind the links follow at once.
    window.addEventListener('srw:counts-changed', refreshBadges);
    const start = areaFromRoute();
    // An address of an area that is not offered (e.g. a scene area while only movies are on) is corrected to the area shown.
    const asked = (window.location.pathname.match(/\/(?:library|maintenance)\/([^/]+)/) || [])[1];
    if (asked && asked !== start) {
      try { history.replaceState(null, '', `${MAINTENANCE_PATH}/${start}`); } catch (e) { /* ignore */ }
      window.SRW.acknowledgeUrl();
    }
    showArea(current || start);
  }

  async function renderLibraryCheck(content) {
    const { el } = window.SRW;
    let providers = [];
    let defaultProvider = 'stashdb';
    let own = { include: false, count: 0 };
    try {
      const pr = await window.SRW.runOp('maintenance_check_providers');
      providers = pr.providers || [];
      own = { include: !!pr.include_own, count: pr.own_count || 0 };
      defaultProvider = pr.default || 'stashdb';
    } catch (e) { providers = [{ key: 'stashdb', name: 'StashDB', batch: true, submit: true }]; } // an older sidecar: StashDB as before
    fpProviders = Object.fromEntries(providers.map((p) => [p.key, p]));
    const providerSelect = el('select', { className: 'srw-filter-select', title: 'The metadata provider whose fingerprints your files are compared with' },
      providers.map((p) => el('option', { value: p.key, textContent: p.name })));
    providerSelect.value = defaultProvider;
    const chosen = () => fpProviders[providerSelect.value] || { key: 'stashdb', name: 'StashDB', batch: true };
    const heading = el('h3');
    const hint = el('p', { className: 'srw-hint' });
    const slowNote = el('p', { className: 'srw-hint', hidden: true });
    const fillTexts = () => {
      const n = chosen().name;
      // With several providers the drop-down names the one in use, the heading stays neutral (the findings below can come from either).
      heading.textContent = providers.length > 1 ? 'Fingerprint check: wrong scene IDs' : `Fingerprint check: wrong ${n} IDs`;
      hint.textContent = `Compares the fingerprints of your files with the ones ${n} has registered and finds scenes whose ${n} ID is wrong `
        + `-- a local scene pointing at the wrong ${n} scene -- and says what the file really is. A wrong ID can be corrected here (title, `
        + 'date, performers, studio and tags are taken over from the right scene); files are never touched. '
        + `Scenes ${n} cannot judge (no fingerprints registered yet, or only other scenes than the tagged one) are listed as “Unclear”. `
        + 'Files registered at the tagged scene AND at others stand under “Several matches”.';
      slowNote.hidden = chosen().batch !== false;
      slowNote.textContent = `${n} is asked one file at a time, so a check of the whole library takes long (about one request per second per file). `
        + 'Pick directories below to check a part, or re-check single scenes listed as “Unclear”.';
    };
    fillTexts();
    providerSelect.addEventListener('change', fillTexts);
    content.appendChild(heading);
    const checkPane = el('div');
    const severalCount = el('span', { className: 'srw-hint' });
    const severalPane = buildSharedPane(severalCount);
    const checkCount = el('span', { className: 'srw-hint' });
    const panes = [
      { key: 'check', label: () => `Check ${checkCount.textContent}`.trim(), watch: checkCount, pane: checkPane, onShow: () => content.classList.remove('srw-fp-several') },
      // the Scenes | Movies switch belongs to the findings of the check, not to this list
      { key: 'several', label: () => `Several matches ${severalCount.textContent}`.trim(), watch: severalCount, pane: severalPane,
        onShow: () => { content.classList.add('srw-fp-several'); severalPane.srwReload(); } },
    ];
    content.append(window.SRW.buildPaneTabs(panes, 'srw:fingerprint-tab'), checkPane, severalPane);
    if (providers.length > 1) checkPane.appendChild(el('div', { className: 'srw-toolbar' }, [el('span', { textContent: 'Check against:' }), providerSelect]));
    checkPane.appendChild(hint);
    checkPane.appendChild(slowNote);
    if (!providers.length) {
      content.appendChild(el('p', { className: 'srw-release-mismatch-warning', textContent: 'No metadata provider is set up. Add StashDB, ThePornDB or another stash-box under Settings > Connections.' }));
    }

    const startBtn = window.SRW.iconButton('button', 'faFingerprint', 'Start fingerprint check', { className: 'srw-btn srw-btn-primary', disabled: !providers.length || undefined });
    const progressWrap = el('div', { className: 'srw-maintenance-progress' });
    const resultsWrap = el('div', { className: 'srw-maintenance-results' });
    resultsWrap.srwCount = (n) => { checkCount.textContent = n ? `(${n})` : ''; };

    const picker = buildFolderChoice(buildFolderTree(), { title: 'Folders to check', action: { label: 'Start fingerprint check', icon: 'faFingerprint', run: () => { if (!startBtn.disabled) startBtn.click(); } } });
    checkPane.appendChild(el('div', { className: 'srw-toolbar' }, [picker.button, picker.text, startBtn]));
    // Ids assigned by hand in SRM are left out of the check and of both lists, unless this is ticked (kept by the sidecar, so the badge agrees).
    const ownBox = el('input', { type: 'checkbox' });
    ownBox.checked = own.include;
    ownBox.addEventListener('change', async () => {
      ownBox.disabled = true;
      try {
        const res = await window.SRW.runOp('maintenance_check_own', { include: ownBox.checked });
        if (res.error) throw new Error(res.error);
        await renderFindings(resultsWrap);
        await severalPane.srwReload();
      } catch (e) {
        ownBox.checked = !ownBox.checked;
        window.SRW.notify('Fingerprint check', e.message, 'error');
      }
      ownBox.disabled = false;
    });
    checkPane.appendChild(el('label', { className: 'srw-maintenance-path-label', title: 'Also check and list the scenes whose id you chose yourself in SRM. Ids set directly in Stash cannot be told apart and are always checked.' },
      [ownBox, ` Also check the ids I assigned myself (${own.count})`]));
    checkPane.appendChild(progressWrap);
    checkPane.appendChild(resultsWrap);
    // Opened on an empty tab while the other one has something to decide: show that one.
    const showWhatIsOpen = async () => {
      const [shared, ...found] = await Promise.all([window.SRW.runOp('organize_shared', { status: 'open' }),
        ...['mismatch', 'ambiguous', 'unverifiable'].map((kind) => window.SRW.runOp('maintenance_check_findings', { status: 'pending', kind }))]);
      const checkOpen = found.reduce((sum, r) => sum + (r.findings || []).length, 0);
      const severalOpen = ((shared && shared.counts) || {}).open || 0;
      resultsWrap.srwCount(checkOpen);
      const tabs = window.SRW.panes && window.SRW.panes['srw:fingerprint-tab'];
      if (!tabs) return;
      if (!checkOpen && severalOpen && !checkPane.hidden) tabs.select('several');
      else if (checkOpen && !severalOpen && !severalPane.hidden) tabs.select('check');
    };
    showWhatIsOpen().catch(() => { /* the tabs load their own lists */ });

    startBtn.addEventListener('click', async () => {
      const scopedPaths = picker.getSelection();
      if (!scopedPaths) {
        progressWrap.replaceChildren(el('span', { className: 'srw-release-mismatch-warning', textContent: 'Tick at least one folder, or choose “All folders”.' }));
        return;
      }
      startBtn.disabled = true;
      resultsWrap.innerHTML = '';
      try {
        const started = await window.SRW.runOp('maintenance_check_run', { paths: scopedPaths, provider: providerSelect.value });
        if (started.skipped) {
          progressWrap.innerHTML = '';
          progressWrap.appendChild(el('span', { className: 'srw-hint', textContent: started.reason || 'A check is already running.' }));
          pollStatus(progressWrap, resultsWrap, startBtn);
          return;
        }
      } catch (e) {
        progressWrap.innerHTML = '';
        progressWrap.appendChild(el('span', { className: 'srw-release-mismatch-warning', textContent: `Failed to start: ${e.message}` }));
        startBtn.disabled = false;
        return;
      }
      pollStatus(progressWrap, resultsWrap, startBtn);
    });

    // Also reflect an already-running or already-finished check on
    // plain page load, not only right after clicking Start -- e.g.
    // reopening this page after navigating away mid-run.
    let status = {};
    try {
      status = await window.SRW.runOp('maintenance_check_status') || {};
    } catch (e) { /* the findings are shown all the same */ }
    // What is open is listed whatever the last run did (v0.322.2): before, only after a finished one, while the badge counted it anyway.
    const finished = status.phase === 'done' || status.phase === 'failed';
    if (status.phase === 'running') {
      startBtn.disabled = true;
      pollStatus(progressWrap, resultsWrap, startBtn);
    } else if (finished) renderProgress(progressWrap, status);
    const counts = await renderFindings(resultsWrap, finished ? (c) => renderProgress(progressWrap, status, c) : null);
    if (finished) renderProgress(progressWrap, status, counts);
    else if (!counts.mismatchCount && !counts.reviewCount) resultsWrap.innerHTML = ''; // no "No issues found" before a finished check
  }

  // The one folder tree of the plugin (v0.314.0; before: three of its own). Fingerprint check, the sources of Import folder and "Add folder" use it.
  //  folders = null  -> read from Stash, one level per opened folder; the roots are Stash's library folders
  //  folders = list  -> a fixed list [{name: "a/b" below the source ("" = the source itself), scenes}], with file counts
  //  single  = true  -> one folder is picked (radio), from the file system root (also folders Stash does not know yet)
  // Returns {el, getSelection()}: [] = everything, a list = the chosen folders, null = "Selected folders" with nothing ticked.
  // A lazy tree answers with path prefixes (a tick takes everything below), a fixed list with exactly the folders that hold files.
  let treeSeq = 0;
  function buildFolderTree({ folders = null, single = false, onPick = null, storageKey = null, openKeys = new Set(), keyPrefix = '', rootLabel = null } = {}) {
    const { el } = window.SRW;
    const fixed = Array.isArray(folders);
    const group = `srw-tree-${treeSeq += 1}`;
    const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true });
    let kept = {};
    try { kept = (storageKey && JSON.parse(window.localStorage.getItem(storageKey) || 'null')) || {}; } catch (e) { kept = {}; }
    const keptOn = new Set(kept.ticked || []);
    let mode = single ? 'selective' : (kept.mode || 'full');
    const summary = el('p', { className: 'srw-hint' });
    const treeList = el('ul', { className: 'srw-tree' });
    const folderIcon = () => window.SRW.icon('srwFolderLine', 'srw-tree-folder');
    // the folder the tree is about stands on top, its subfolders below it
    let topList = treeList;
    if (rootLabel) {
      topList = el('ul', {});
      treeList.appendChild(el('li', {}, [el('div', { className: 'srw-tree-row' }, [folderIcon(), el('span', { textContent: rootLabel })].filter(Boolean)), topList]));
    }
    const roots = [];
    let asked = false;

    const newNode = (path, name, extra = {}) => ({ path, name, on: false, kids: null, open: false, box: null, scenes: null, ...extra });
    const isFull = (n) => (n.kids && n.kids.length ? n.kids.every(isFull) : n.on);
    const isSome = (n) => (n.kids && n.kids.length ? n.kids.some(isSome) : n.on);
    const setAll = (n, on) => { n.on = on; (n.kids || []).forEach((k) => setAll(k, on)); };
    const leaves = () => { const out = []; const walk = (n) => (n.kids ? n.kids.forEach(walk) : out.push(n)); roots.forEach(walk); return out; };
    const picked = () => {
      if (fixed) return leaves().filter((n) => n.on).map((n) => n.path);
      const out = [];
      const walk = (n) => { if (isFull(n)) out.push(n.path); else (n.kids || []).forEach(walk); };
      roots.forEach(walk);
      return out;
    };
    const keep = () => {
      if (!storageKey) return;
      try { window.localStorage.setItem(storageKey, JSON.stringify({ mode, ticked: picked() })); } catch (e) { /* blocked: not remembered */ }
    };
    function show() {
      if (single) { summary.textContent = ''; return; }
      const walk = (n) => {
        if (n.box) { n.box.checked = isFull(n); n.box.indeterminate = !n.box.checked && isSome(n); }
        (n.kids || []).forEach(walk);
      };
      roots.forEach(walk);
      const n = picked().length;
      const files = fixed ? leaves().filter((x) => x.on).reduce((sum, x) => sum + x.scenes, 0) : null;
      summary.textContent = n ? `${n} folder(s) chosen${fixed ? `, ${files} file(s)` : ''}. A tick takes everything below the folder.` : 'Tick the folders. A tick takes everything below the folder.';
    }

    function row(node) {
      const toggle = el('button', { type: 'button', className: 'srw-tree-toggle' });
      const list = el('ul', {});
      const note = el('span', { className: 'srw-release-date', textContent: node.scenes === null ? '' : String(node.scenes) });
      if (single) {
        node.box = el('input', { type: 'radio', name: group });
        node.box.addEventListener('change', () => { if (node.box.checked && onPick) onPick(node.path); });
      } else {
        node.box = el('input', { type: 'checkbox' });
        node.box.addEventListener('change', () => { setAll(node, node.box.checked); show(); keep(); });
      }
      const key = `${keyPrefix}${node.path}`;
      const none = () => { toggle.textContent = ''; toggle.disabled = true; };
      const draw = () => {
        list.style.display = node.open ? '' : 'none';
        toggle.textContent = node.open ? '▾' : '▸';
        toggle.title = node.open ? 'Close' : 'Open';
        toggle.setAttribute('aria-expanded', String(node.open));
      };
      node.openNow = async () => {
        if (node.kids === null) {
          if (fixed) return;
          note.textContent = 'loading…';
          let dirs;
          try {
            const res = await window.SRW.runOp('maintenance_directory_browse', { path: node.path });
            if (res.error) throw new Error(res.error);
            dirs = res.directories || [];
          } catch (e) { note.textContent = `could not be read: ${e.message}`; return; }
          note.textContent = '';
          node.kids = dirs.map((d) => newNode(d, d.split('/').filter(Boolean).pop() || d, { on: node.on })).sort(byName);
          node.kids.forEach((k) => list.appendChild(row(k)));
          show();
          if (!node.kids.length) { none(); note.textContent = 'no subfolders'; return; }
        }
        node.open = true;
        openKeys.add(key);
        draw();
      };
      toggle.addEventListener('click', () => {
        if (node.open) { node.open = false; openKeys.delete(key); draw(); } else node.openNow();
      });
      if (fixed && !node.kids) none(); else { node.open = fixed && openKeys.has(key); draw(); }
      if (node.kids) node.kids.forEach((k) => list.appendChild(row(k)));
      return el('li', {}, [el('div', { className: 'srw-tree-row' }, [toggle, el('label', {}, [node.box, folderIcon(), ` ${node.name}`].filter(Boolean)), note]), list]);
    }

    // The fixed list as a tree: a folder that has files of its own AND subfolders gets an entry for its own files.
    function fixedRoots() {
      const top = { name: '', path: '', kids: new Map(), own: null };
      folders.forEach((f) => {
        let node = top;
        (f.name ? f.name.split('/') : []).forEach((part) => {
          if (!node.kids.has(part)) node.kids.set(part, { name: part, path: node.path ? `${node.path}/${part}` : part, kids: new Map(), own: null });
          node = node.kids.get(part);
        });
        node.own = f;
      });
      const build = (node) => {
        if (!node.kids.size) return newNode(node.path, node.name, { scenes: node.own.scenes, on: keptOn.has(node.path) });
        const kids = [...node.kids.values()].map(build).sort(byName);
        if (node.own) kids.unshift(newNode(node.path, '(files directly in this folder)', { scenes: node.own.scenes, on: keptOn.has(node.path) }));
        const count = (n) => (n.kids ? n.kids.reduce((sum, k) => sum + count(k), 0) : n.scenes);
        const made = newNode(node.path, node.name, { kids });
        made.scenes = count(made);
        return made;
      };
      const all = build(top);
      return all.kids || [{ ...all, name: '(files directly in this folder)' }];
    }

    async function loadRoots() {
      if (asked) return;
      asked = true;
      if (fixed) {
        fixedRoots().forEach((n) => { roots.push(n); topList.appendChild(row(n)); });
        show();
        return;
      }
      summary.textContent = 'loading…';
      let paths = [];
      let library = null;
      try {
        paths = (await window.SRW.runOp('maintenance_library_paths')).paths || [];
        if (single) { library = paths[0] || null; paths = (await window.SRW.runOp('maintenance_directory_browse', { path: '/' })).directories || []; }
      } catch (e) { paths = []; }
      if (!paths.length) { summary.textContent = 'Stash’s folders could not be read.'; asked = false; return; }
      paths.forEach((p) => { const node = newNode(p, single ? p.split('/').filter(Boolean).pop() || p : p); roots.push(node); treeList.appendChild(row(node)); });
      show();
      // one folder to pick: open the way to the first library folder
      let level = roots;
      while (library) {
        const next = level.find((n) => library === n.path || library.startsWith(`${n.path.replace(/\/$/, '')}/`));
        if (!next || next.path === library) break;
        await next.openNow();
        level = (next.kids || []).filter((k) => k.path.length > next.path.length); // always deeper, so it ends
      }
    }

    const box = el('div', { className: 'srw-import-folders' }, [treeList]);
    const detail = el('div', { className: 'srw-maintenance-selective' }, [summary, box]);
    let wrap = detail;
    if (!single) {
      const radio = (value, text) => {
        const input = el('input', { type: 'radio', name: `${group}-mode` });
        input.checked = mode === value;
        input.addEventListener('change', () => { if (input.checked) { setMode(value); keep(); } });
        return el('label', { className: 'srw-maintenance-path-label' }, [input, ` ${text}`]);
      };
      wrap = el('div', { className: 'srw-maintenance-paths' }, [radio('full', 'All folders'), radio('selective', 'Selected folders…'), detail]);
    }
    function setMode(next) {
      mode = next;
      detail.hidden = mode !== 'selective';
      if (mode === 'selective') loadRoots();
    }
    setMode(mode);

    return {
      el: wrap,
      // null: nothing ticked (an empty list would mean everything). A fixed tree that is not built yet has its kept ticks.
      getSelection: () => { if (mode === 'full') return []; const p = picked(); return p.length ? p : null; },
    };
  }

  // The folder tree of a page lives in a window (v0.319.0), so that it never pushes the results down. The page shows the choice as text
  // next to a folder button. `action` = {label, run(): called after the window closed}. Returns {button, text, getSelection()}.
  function buildFolderChoice(tree, { title, subtitle = null, action = null }) {
    const { el } = window.SRW;
    const text = el('span', { className: 'srw-release-date srw-folder-choice' });
    const describe = () => {
      const chosen = tree.getSelection();
      let what = 'All folders';
      if (!chosen) what = 'no folder ticked';
      else if (chosen.length > 3) what = `${chosen.length} folders`;
      else if (chosen.length) what = chosen.map((p) => p.split('/').filter(Boolean).pop() || '(files directly in the source)').join(', ');
      text.textContent = `Folders: ${what}`;
      text.title = chosen && chosen.length ? chosen.join('\n') : '';
    };
    const open = () => {
      let modal = null;
      const run = action ? window.SRW.iconButton('button', action.icon, action.label, {
        className: 'srw-btn srw-btn-primary',
        onClick: () => { if (!tree.getSelection()) return; modal.close(); action.run(); },
      }) : null;
      const apply = window.SRW.iconButton('button', 'faCheck', 'Apply', { className: 'srw-btn', title: 'Apply: keep this choice', onClick: () => modal.close() });
      modal = window.SRW.openModal(title, el('div', {}, [tree.el, el('div', { className: 'srw-toolbar' }, [run, apply].filter(Boolean))]),
        { size: 'modal-lg', subtitle, onClose: describe });
    };
    const button = window.SRW.iconButton('button', 'faFolderTree', 'Choose folders', { className: 'srw-btn srw-btn-sm', title: 'Choose the folders', onClick: open });
    describe();
    return { button, text, getSelection: tree.getSelection };
  }

  // `pendingCounts` (optional {mismatchCount, reviewCount}) overrides
  // status.mismatch_count/unverifiable_count once known -- those two
  // status fields are just a tally of what THIS run itself found, but
  // the findings list below is the true CURRENT pending backlog across
  // every run ever (older findings from a differently-scoped run stay
  // pending until resolved, see library_check_repo.insert_finding()'s
  // per-scene dedup). Showing the run-scoped number here while the box
  // below shows the true total was confusing (user report 2026-09-16:
  // "unter der Progressbar steht 2 need review und in dem Kasten
  // Needs manual review steht 3") -- `match_count` alone stays
  // run-scoped, worded as such, since there's no comparable persisted
  // "matches" list anywhere else to disagree with it.
  function renderProgress(progressWrap, status, pendingCounts) {
    const { el } = window.SRW;
    progressWrap.innerHTML = '';
    if (!status.phase || status.phase === 'idle') return;
    // The bar belongs to a running check only; afterwards one line says when the last one ran, over what and what came out (v0.308.1).
    if (status.phase === 'running') {
      const pct = status.total ? Math.round((status.current / status.total) * 100) : 0;
      progressWrap.appendChild(el('div', { className: 'srw-progress-track' }, [el('div', { className: 'srw-progress-fill', style: `width: ${pct}%` })]));
      progressWrap.appendChild(busyNote('div', `Checking... ${status.current}/${status.total}`));
      return;
    }
    const stamp = status.finished_at || status.started_at;
    const when = stamp ? new Date(`${stamp.replace(' ', 'T')}Z`).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : null;
    const scope = status.scope_paths ? (status.scope_paths.length ? status.scope_paths.join(', ') : 'full library') : null;
    const name = (fpProviders[status.provider] || {}).name || null;
    let label;
    if (status.phase === 'failed') {
      label = [`Last check failed${when ? ` (${when})` : ''}: ${status.error || 'unknown error'}`, name, scope].filter(Boolean).join(' · ');
    } else {
      const mismatchCount = pendingCounts ? pendingCounts.mismatchCount : status.mismatch_count;
      const reviewCount = pendingCounts ? pendingCounts.reviewCount : status.unverifiable_count;
      label = `${[`Last check: ${when || 'unknown date'}`, name, scope, `${status.total} file(s), ${status.match_count} match`].filter(Boolean).join(' · ')}. `
        + `Still open: ${mismatchCount} wrong ID, ${reviewCount} unclear.`;
    }
    progressWrap.appendChild(el('div', { className: 'srw-hint', textContent: label }));
  }

  function pollStatus(progressWrap, resultsWrap, startBtn) {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(async () => {
      let status;
      try {
        status = await window.SRW.runOp('maintenance_check_status');
      } catch (e) {
        return;
      }
      renderProgress(progressWrap, status);
      if (status.phase !== 'running') {
        clearInterval(pollTimer);
        pollTimer = null;
        startBtn.disabled = false;
        const counts = await renderFindings(resultsWrap, (c) => renderProgress(progressWrap, status, c));
        renderProgress(progressWrap, status, counts);
      }
    }, 2000);
  }

  // Returns {mismatchCount, reviewCount} -- the TRUE current pending
  // totals (see renderProgress()'s docstring above), so the caller can
  // reconcile the progress summary with what this function just
  // rendered.
  let fpProviders = {}; // Fingerprint check: provider key -> {key, name, batch, submit}, set by renderLibraryCheck()
  const fpName = (key) => (fpProviders[key || 'stashdb'] || {}).name || (key === 'theporndb' ? 'ThePornDB' : 'StashDB');
  let uploadEnabled = false; // Settings > fingerprint_upload_enabled, set by renderFindings(), read by the Needs-manual-review rows
  // "Compare and decide" for one file against provider scenes (v0.321.1: built on the shared compare dialog, SRW.compareView): your file on top,
  // the matches as boxes under it, what concerns the whole file at the bottom.
  function openMatchDialog(title, subtitle, waiting = 'Asking the providers about the matches…') {
    const { el } = window.SRW;
    const dialog = window.SRW.compareDialog(title, { subtitle, waiting });
    // show(): draws player and file; returns the area for the boxes (a line or a toolbar appended there takes the full width)
    const show = ({ sceneId, path, seconds, facts = null }) => {
      const boxes = el('div', { className: 'srw-cv-boxes' });
      const column = window.SRW.compareColumn({
          heading: ['Your file: ', el('a', { href: `/scenes/${sceneId}`, target: '_blank', rel: 'noopener noreferrer', textContent: `#${sceneId} open in Stash` })],
          sceneId, path, seconds,
          facts: [['File', el('span', { title: path, textContent: (path || '').split('/').pop() || '?' })], facts ? ['In Stash', document.createTextNode(facts)] : null],
          extras: [window.SRW.buildSceneFrames(sceneId)] });
      boxes.srwFile = column; // a page puts what concerns the file itself there
      dialog.show(window.SRW.compareView({ columns: [column], below: [boxes] }));
      return boxes;
    };
    return { modal: dialog.modal, body: dialog.body, show };
  }

  const plainTitle = (t) => ` ${(t || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()} `;
  // What speaks for and against a match; `own` = {minutes, date, title, studio, file}
  function matchVerdicts(m, own) {
    const out = [];
    const minutes = m.minutes ? Math.round(m.minutes) : 0;
    if (!minutes) out.push(['unknown', 'Length not given there']);
    else if (own.minutes && Math.abs(m.minutes / own.minutes - 1) <= 0.1) out.push(['good', `Length fits (${minutes} min)`]);
    else if (own.minutes) out.push(['bad', `Length differs: ${minutes} min there, your file ${Math.round(own.minutes)} min`]);
    if (m.date && m.date === own.date) out.push(['good', 'Same release date']);
    if (m.studio && plainTitle(m.studio) === plainTitle(own.studio)) out.push(['good', 'Same studio']);
    if (plainTitle(m.title).trim().length >= 4 && plainTitle(m.title) === plainTitle(own.title)) out.push(['good', 'Same title']);
    else if (plainTitle(m.title).trim().length >= 4 && plainTitle(own.file).includes(plainTitle(m.title))) out.push(['good', 'Title fits the file name']);
    return out;
  }

  // "Not this one" for every match of a dialog at once (v0.321.2). `reject(args)` -> {error?}, `undo(args)`, `after()` redraws.
  function rejectAll(list, reject, after, undo, reload) {
    const text = 'None of these matches is this file: they are not offered for it again.';
    const button = window.SRW.iconButton('button', ['faXmark', 'faCopy'], 'None of these', { className: 'srw-btn',
      onClick: (e) => window.SRW.confirmInline(e.currentTarget, `None of these ${list.length} matches is this file?`, async () => {
        button.disabled = true;
        const done = [];
        for (const args of list) {
          const res = await reject(args);
          if (res.error) { window.SRW.notify('None of these', res.error, 'error'); break; }
          done.push(args);
        }
        after();
        if (done.length) window.SRW.dismissedNotice('None of these', `${done.length} match(es) are not offered for this file again.`,
          async () => { let last = {}; for (const args of done) last = await undo(args); return last; }, reload || (() => {}));
      }) });
    return window.SRW.compareOption(button, text);
  }

  function matchCard({ provider, url, image, title, studio, date, minutes, cast, verdicts, notes = [], actions }) {
    const facts = [['Studio', studio], ['Date', date], ['Length', minutes ? `${Math.round(minutes)} min` : ''], ['Cast', (cast || []).join(', ')]];
    return window.SRW.compareBox({ provider, url, image, title, verdicts, notes, actions,
      facts: facts.map(([k, v]) => [k, document.createTextNode(v || '—')]) });
  }

  // The open findings of all runs as ONE list, like the other review lists (v0.309.0; before: two folding boxes with text rows): All | Wrong ID | Unclear,
  // the filter bar, the bulk bar, the pager. Every candidate is a card of its own with "That's it". `onCounts` keeps the line above in step.
  let fpKind = 'all';
  let fpReason = '';
  const FP_REASONS = [['mismatch', 'wrong ID'], ['ambiguous', 'id not among matches'], ['unverifiable', 'no match']];
  async function renderFindings(resultsWrap, onCounts) {
    const { el, confirmInline } = window.SRW;
    if (onCounts) resultsWrap.srwOnCounts = onCounts;
    resultsWrap.innerHTML = '';
    const items = [];
    const details = new Map(); // finding id -> what the sidecar says about scene and candidates (asked when a row is first shown)
    const notes = new Map(); // finding id -> result text of its last action
    const picked = new Map();
    const selection = {
      has: (k) => picked.has(k), add: (k, item) => picked.set(k, item), delete: (k) => picked.delete(k), clear: () => picked.clear(),
      items: () => [...picked.values()], get size() { return picked.size; },
    };
    const counts = () => {
      const mismatchCount = items.filter((f) => f.kind === 'mismatch').length;
      return { mismatchCount, reviewCount: items.length - mismatchCount };
    };
    const read = async () => {
      const res = await Promise.all(['mismatch', 'ambiguous', 'unverifiable'].map((kind) => window.SRW.runOp('maintenance_check_findings', { status: 'pending', kind })));
      items.splice(0, items.length, ...res.flatMap((r) => r.findings || []));
      if (resultsWrap.srwCount) resultsWrap.srwCount(items.length);
      const open = new Set(items.map((f) => String(f.id)));
      [...picked.keys()].forEach((k) => { if (!open.has(k)) picked.delete(k); });
    };
    try {
      await read();
      // Settings > Schedule & Import: may the fingerprints of a confirmed file be submitted to StashDB?
      const appSettings = await window.SRW.runOp('settings_get_all').catch(() => ({}));
      uploadEnabled = !!appSettings && appSettings.fingerprint_upload_enabled === 'true';
    } catch (e) {
      resultsWrap.appendChild(el('span', { className: 'srw-release-mismatch-warning', textContent: `Failed to load findings: ${e.message}` }));
      return { mismatchCount: 0, reviewCount: 0 };
    }
    if (!items.length) {
      resultsWrap.appendChild(el('p', { className: 'srw-hint', textContent: 'No issues found.' }));
      return counts();
    }

    // Scenes | Movies above the page, as on the other pages: a movie scene has a group or lies in a movie folder.
    const scope = await window.SRW.getContentScope();
    let side = scope === 'both' ? window.SRW_Shell.kind() : scope;
    const onSide = (f) => Boolean(f.movie) === (side === 'movies');
    const folderOf = (f) => ((f.file_paths || [])[0] || '').split('/').slice(0, -1).pop() || '';
    const movieText = (f) => ((f.groups || []).length ? `Movie: ${f.groups.join(', ')}` : `no group · folder ${folderOf(f)}`);
    const sideItems = () => {
      const list = items.filter(onSide);
      // the parts of one movie stand together
      return side === 'movies' ? list.sort((a, b) => (a.file_paths || [''])[0].localeCompare((b.file_paths || [''])[0], undefined, { numeric: true })) : list;
    };
    const inKind = (f) => (fpKind === 'all' || (fpKind === 'wrong') === (f.kind === 'mismatch')) && (!fpReason || f.kind === fpReason);
    const kindButtons = [['all', 'All'], ['wrong', 'Wrong ID'], ['unclear', 'Unclear']].map(([value, label]) => {
      const b = el('button', { className: 'srw-btn srw-btn-sm' });
      b.addEventListener('click', () => { fpKind = value; fpReason = ''; if (reasonSel) reasonSel.value = ''; picked.clear(); view.reset(); drawKinds(); });
      return { value, label, b };
    });
    let sideSwitch = null;
    const drawKinds = () => {
      const list = items.filter(onSide);
      const wrong = list.filter((f) => f.kind === 'mismatch').length;
      const numbers = { all: list.length, wrong, unclear: list.length - wrong };
      if (sideSwitch) {
        sideSwitch.setActive(side);
        const movies = items.filter((f) => f.movie).length;
        sideSwitch.setCounts({ scenes: items.length - movies, movies });
      }
      kindButtons.forEach((k) => { k.b.textContent = `${k.label} (${numbers[k.value]})`; k.b.classList.toggle('srw-btn-primary', k.value === fpKind); });
    };
    let view = null;
    let bulk = null;
    let pageRows = [];
    const refresh = async () => {
      await read();
      drawKinds();
      view.reload(); // the list is in the browser: page and search stay
      bulk.update();
      if (resultsWrap.srwOnCounts) resultsWrap.srwOnCounts(counts());
    };
    const fields = {
      text: (f) => `${f.scene_title} ${f.scene_studio || ''} ${(f.groups || []).join(' ')} ${(f.candidates || []).map((c) => c.title).join(' ')} ${(f.file_paths || []).join(' ')} ${f.reason || ''}`,
      description: (f) => f.scene_details, tags: (f) => f.scene_tags, date: (f) => f.scene_date, provider: (f) => f.provider || 'stashdb',
    };
    // Behind the funnel, as on Not organized: why a finding is there.
    let reasonSel = null;
    const extraFilters = {
      label: 'Result',
      nodes: (apply) => {
        reasonSel = el('select', { title: 'Why the scene is listed', onChange: (e) => { fpReason = e.target.value; fpKind = 'all'; drawKinds(); picked.clear(); apply(); } },
          [['', 'all'], ...FP_REASONS].map(([v, t]) => el('option', { value: v, textContent: v ? `${t} (${items.filter((f) => onSide(f) && f.kind === v).length})` : t })));
        reasonSel.value = fpReason;
        return [reasonSel];
      },
      describe: (add) => { if (fpReason) add(FP_REASONS.find(([v]) => v === fpReason)[1], () => { fpReason = ''; }); },
      clear: () => { fpReason = ''; },
    };
    const shownFindings = () => sideItems().filter(inKind);
    const matching = () => window.SRW.filterLocally(shownFindings(), view.state, fields);

    bulk = window.SRW.buildBulkDismissBar({
      getPage: () => pageRows, getTotal: () => (view ? matching().length : 0), loadAll: async () => matching(), noun: 'findings', selection, known: () => items,
      keyOf: (f) => String(f.id), pick: (f) => ({ id: f.id, kind: f.kind }),
      dismissChunk: (chunk) => window.SRW.runOp('check_bulk_dismiss', { ids: chunk.map((x) => x.id) }),
      undo: (rows) => window.SRW.runOp('check_bulk_restore', { rows }),
      redraw: () => view.reload(), onDone: async () => { await refresh(); },
      extraActions: [{
        label: (n) => `Apply ${n}`, icon: 'faSquareCheck', primary: true, accepts: (it) => it.kind === 'mismatch', skippedWhy: 'only a wrong ID can be applied, not the',
        title: 'Correct the ticked wrong IDs',
        run: (rows, btn) => confirmInline(btn, `Correct ${rows.length} scene(s)? Title, date, details, studio, performers, tags and id are taken over from the matched scene. `
          + 'Only Stash metadata changes, never a file.', async () => {
          btn.style.display = '';
          btn.disabled = true;
          const failures = [];
          for (let i = 0; i < rows.length; i += 1) {
            const f = items.find((x) => x.id === rows[i].id);
            window.SRW.setBusy(btn, `Correcting... (${i + 1}/${rows.length})`);
            try {
              const result = await window.SRW.runOp('maintenance_check_apply', { finding_id: rows[i].id });
              if (result.error) failures.push(`${f ? f.scene_title : rows[i].id}: ${result.error}`);
            } catch (e) { failures.push(`${f ? f.scene_title : rows[i].id}: ${e.message}`); }
          }
          if (failures.length) window.SRW.notify('Fingerprint check', `Corrected ${rows.length - failures.length} of ${rows.length} scene(s). ${failures.length} failed:\n\n${failures.join('\n')}`, 'warning');
          picked.clear();
          await refresh();
        }, { danger: true }),
      }],
    });

    const loadDetails = (f) => {
      if (!details.has(f.id)) {
        details.set(f.id, window.SRW.runOp('maintenance_check_details', { finding_id: f.id }).then((d) => (d.error ? null : d)).catch(() => null));
      }
      return details.get(f.id);
    };
    const reasonText = (f) => {
      if (f.kind === 'mismatch') return 'Wrong ID: the file is registered at another scene than the one your scene has.';
      const t = (f.reason || '').replace(/^ambiguous: /, '');
      return t ? t[0].toUpperCase() + t.slice(1) : '';
    };

    const plain = (t) => ` ${(t || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()} `;
    const card = (f, c, d, dialog) => {
      const provider = f.provider || 'stashdb';
      const take = window.SRW.iconButton('button', 'faCheck', 'That’s it', { className: 'srw-btn srw-btn-sm srw-btn-primary',
        title: c.current ? 'Keep this id; the finding closes' : 'Compare with your scene and choose what to take over' });
      const finished = async () => {
        await refresh();
        // The finding is gone with its "Add to group" button: a movie scene without a group is offered one right here (v0.312.1).
        if (f.movie && !(f.groups || []).length) addToGroup(f);
      };
      take.addEventListener('click', () => {
        if (!c.current) { window.SRW.takeOver({ dialog, args: { kind: 'finding', ref: f.id, candidate_id: c.id }, label: 'Fingerprint check', onSaved: finished }); return; }
        confirmInline(take, `“${f.scene_title}” keeps its id and the finding closes. Correct?`, async () => {
          take.style.display = '';
          take.disabled = true;
          const res = await window.SRW.runOp('maintenance_check_choose', { finding_id: f.id, candidate_id: c.id });
          if (res.error) { take.disabled = false; window.SRW.notify('Fingerprint check', res.error, 'error'); return; }
          window.SRW.notify('Fingerprint check', `"${f.scene_title}" keeps its id.`, 'success');
          dialog.modal.close();
          await finished();
        });
      });
      if (c.held_by) { take.disabled = true; take.title = `Held by scene #${c.held_by}`; }
      return matchCard({ provider, url: window.SRW.sceneUrl(provider, c.id), image: c.image_url, title: c.title || c.id,
        studio: c.studio, date: c.date, minutes: c.minutes, cast: c.performers,
        verdicts: matchVerdicts(c, { minutes: d.minutes, date: d.date, studio: d.studio, title: f.scene_title }),
        notes: [c.current ? el('span', { className: 'srw-unid-state srw-unid-held', textContent: 'your scene has this id' }) : null,
          c.held_by ? el('div', { className: 'srw-held-note' }, ['Another scene of yours has this id: ',
            el('a', { href: `/scenes/${c.held_by}`, target: '_blank', rel: 'noopener noreferrer', textContent: `#${c.held_by} open in Stash` })]) : null],
        actions: [take] });
    };

    // "Compare and decide", as on Unidentified scenes: your file plays on the left, the candidates stand on the right.
    async function compare(f) {
      const dialog = openMatchDialog(f.kind === 'mismatch' ? 'Wrong ID: is it this one?' : 'Several matches: which one is it?', f.scene_title, 'Asking the provider about the matches…');
      const { modal, body, show } = dialog;
      const d = await loadDetails(f);
      if (!d || d.missing) {
        details.delete(f.id);
        body.replaceChildren(el('p', { className: 'srw-hint', textContent: d ? 'Stash has no scene with this id any more.' : 'The matches could not be read.' }));
        return;
      }
      const right = show({ sceneId: f.scene_id, path: (f.file_paths || [])[0] || '', seconds: d.seconds, facts: [d.studio, d.date, d.minutes ? `${d.minutes} min` : null].filter(Boolean).join(' · ') });
      right.append(...[
        el('div', { className: 'srw-hint', textContent: `${d.candidates.length} match(es). Play the video and check the performers; at most one is right.` }),
        f.movie ? el('div', { className: 'srw-toolbar' }, [el('span', { className: 'srw-hint', textContent: longMovie(f) ? `${Math.round(f.seconds / 60)} min: probably the whole film.` : 'Not one scene but the whole film?' }),
          window.SRW.iconButton('button', ['faFilm', 'faRotateLeft'], 'This is the whole film', { className: 'srw-btn srw-btn-sm', onClick: () => { modal.close(); wholeFilmDialog(f); } })]) : null,
        ...d.candidates.map((c) => card(f, c, d, dialog))].filter(Boolean));
    }

    // "Add to group" for a movie scene without one: the same tools as on Movies & groups, for its movie folder.
    async function addToGroup(f) {
      const body = el('div', {}, [busyNote('p', 'Looking at the movie folder…')]);
      window.SRW.openModal('Add to group', body, { size: 'modal-lg', subtitle: folderOf(f) });
      let r;
      try { r = await window.SRW.runOp('maintenance_check_group', { finding_id: f.id }); } catch (e) { r = { error: e.message }; }
      if (r.error) { body.replaceChildren(el('p', { className: 'srw-hint', textContent: r.error })); return; }
      const titleInput = el('input', { type: 'text', value: r.title, className: 'srw-input' });
      body.replaceChildren(
        el('div', { className: 'srw-toolbar' }, [titleInput, el('span', { className: 'srw-release-date', textContent: `${r.year || 'no year'} · ${r.videos.length} video(s) · ${r.minutes} min` }),
          ...(r.flags || []).map((x) => el('span', { className: 'srw-history-category', textContent: x }))]),
        buildGroupTools({ videos: r.videos, groups: r.groups || [], titleInput, onDone: () => refresh() }));
    }

    // "This is the whole film": the same part as on Duration: movie scenes. The finding closes with it.
    function wholeFilmDialog(f) {
      window.SRW.openModal('This is the whole film', buildWholeFilm({ sceneId: f.scene_id, path: (f.file_paths || [])[0], seconds: f.seconds,
        groupName: (f.groups || []).length === 1 ? f.groups[0] : null, onDone: () => refresh() }), { size: 'modal-lg', subtitle: f.scene_title });
    }
    const longMovie = (f) => f.movie && f.seconds >= 45 * 60;

    const STATES = { mismatch: ['unid-name', 'wrong ID'], ambiguous: ['unid-ambiguous', 'id not among matches'], unverifiable: ['unid-none', 'no match'] };
    const buildRow = (f) => {
      const note = el('span', { className: 'srw-key-status', textContent: notes.get(f.id) || '' });
      const say = (text) => { notes.set(f.id, text); note.textContent = text; };
      const meta = el('div', { textContent: [f.scene_studio, f.scene_date].filter(Boolean).join(' · ') }); // the length follows with the details
      loadDetails(f).then((d) => { if (d) meta.textContent = [d.studio, d.date, d.minutes ? `${d.minutes} min` : null].filter(Boolean).join(' · '); });
      const [tone, stateText] = STATES[f.kind] || ['unid-none', f.kind];
      const provider = f.provider || 'stashdb';
      const found = el('div', { className: 'srw-unid-result' }, [el('span', { className: `srw-unid-state srw-${tone}`, textContent: stateText }),
        // the page of the id your scene carries: a row without matches had no way to the provider (v0.325.2)
        f.expected_stashdb_id ? el('span', { title: `Open the id your scene has at ${fpName(f.provider)} (new tab)` }, [' your id: ', window.SRW.providerBadge(provider, window.SRW.sceneUrl(provider, f.expected_stashdb_id)), ' ']) : null,
        ...(f.candidates || []).map((c) => el('span', {}, [' ', el('a', { href: window.SRW.sceneUrl(provider, c.id), target: '_blank', rel: 'noopener noreferrer', textContent: c.title || c.id })]))].filter(Boolean));
      const dismissBtn = el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss' });
      dismissBtn.addEventListener('click', async () => {
        dismissBtn.disabled = true;
        try {
          const res = await window.SRW.runOp('maintenance_check_dismiss', { finding_id: f.id });
          if (res && res.error) throw new Error(res.error);
          window.SRW.dismissedNotice(`Dismissed: ${f.scene_title || 'finding'}`, '',
            () => window.SRW.runOp('check_bulk_restore', { rows: [{ id: f.id }] }), () => refresh(), { bar: bulk, items: [f] });
          await refresh();
        } catch (e) {
          window.SRW.notify('Dismiss', `Dismiss failed: ${e.message}`, 'error');
          dismissBtn.disabled = false;
        }
      });
      // "Re-check fingerprints": ask again what the file is -- fingerprints may have been registered since the check ran.
      const recheckBtn = f.kind === 'mismatch' ? null : window.SRW.iconButton('button', 'faFingerprint', 'Re-check fingerprints', {
        title: `Ask ${fpName(f.provider)} again what this file is (fingerprints may have been registered since the check ran)`,
        onClick: async (e) => {
          const b = e.currentTarget;
          b.disabled = true;
          window.SRW.setBusy(note, `asking ${fpName(f.provider)}…`);
          try {
            const res = await window.SRW.runOp('maintenance_check_recheck', { finding_id: f.id });
            if (res.error) { say(` error: ${res.error}`); return; }
            say(` ${res.message}`);
            if (res.result !== 'unverifiable') {
              window.SRW.notify('Re-check fingerprints', `"${f.scene_title}": ${res.message}`, 'success');
              details.delete(f.id);
              await refresh();
            }
          } catch (err) {
            say(` error: ${err.message}`);
          } finally {
            b.disabled = false;
          }
        },
      });
      // "File is correct" / "+ submit to StashDB" (v0.238.2, as on Queue > Import failed): only where the provider simply has no fingerprint for the file.
      const noMatch = f.kind === 'unverifiable' && /no fingerprint match/.test(f.reason || '');
      const confirmOp = (submit) => async () => {
        window.SRW.setBusy(note, submit ? 'submitting…' : 'applying…');
        const res = await window.SRW.runOp('maintenance_check_confirm', { finding_id: f.id, submit });
        if (res.error) { say(` error: ${res.error}`); window.SRW.notify('File is correct', res.error, 'error'); return; }
        window.SRW.notify('File is correct', submit ? `"${f.scene_title}" is confirmed and its fingerprints were submitted to ${fpName(f.provider)}.`
          : `"${f.scene_title}" is confirmed.`, 'success');
        await refresh();
      };
      const confirmBtn = noMatch ? window.SRW.iconButton('button', 'srwFileCheck', 'File is correct', {
        title: `The scene's ${fpName(f.provider)} id is right (nobody registered a fingerprint for this file): close the finding`,
        onClick: (e) => confirmInline(e.currentTarget, `Mark "${f.scene_title}" as correct and close the finding?`, confirmOp(false)),
      }) : null;
      const canSubmit = (fpProviders[f.provider || 'stashdb'] || { submit: true }).submit;
      const submitBtn = noMatch && uploadEnabled && canSubmit ? window.SRW.iconButton('button', 'faCloudArrowUp', `Correct + submit to ${fpName(f.provider)}`, {
        title: `Like "File is correct", and the fingerprints of the file are submitted to ${fpName(f.provider)} (public, cannot be undone)`,
        onClick: (e) => confirmInline(e.currentTarget, `Mark "${f.scene_title}" as correct AND submit its fingerprints to ${fpName(f.provider)}? That is public and cannot be undone.`, confirmOp(true), { danger: true }),
      }) : null;
      const sceneHref = { href: `/scenes/${f.scene_id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open the scene in Stash (new tab)' };
      return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
        bulk.checkbox(f),
        el('a', { className: 'srw-release-thumb-link', ...sceneHref }, [el('img', { className: 'srw-release-thumb', src: `/scene/${f.scene_id}/screenshot`, alt: '', loading: 'lazy' })]),
        el('a', { className: 'srw-release-title', ...sceneHref, textContent: f.scene_title || `Scene ${f.scene_id}` }),
        el('div', { className: 'srw-fp-meta' }, [meta, f.movie ? el('div', { textContent: movieText(f) }) : null, longMovie(f) ? el('div', { className: 'srw-release-mismatch-warning', textContent: `${Math.round(f.seconds / 60)} min: probably the whole film` }) : null, found, el('div', { textContent: reasonText(f) }), ...(f.file_paths || []).map((path) => el('div', { className: 'srw-maintenance-file-path', textContent: path }))]),
        window.SRW.buildStashLink('scene', f.scene_id),
        (f.candidates || []).length ? window.SRW.iconButton('button', 'faCodeCompare', 'Compare and decide', { className: 'srw-btn srw-btn-sm srw-btn-primary',
          title: 'Play the file next to the matches and take the right one', onClick: () => compare(f) }) : null,
        f.movie ? window.SRW.iconButton('button', ['faFilm', 'faRotateLeft'], 'This is the whole film', {
          title: 'The file is a whole film that carries the id of one scene: reset the scene and keep or make the film\'s Group', onClick: () => wholeFilmDialog(f) }) : null,
        f.movie && !(f.groups || []).length ? window.SRW.iconButton('button', ['faLayerGroup', 'faPlus'], 'Add to group', {
          title: 'Put the videos of this movie folder into a group', onClick: () => addToGroup(f) }) : null,
        recheckBtn,
        confirmBtn,
        submitBtn,
        dismissBtn,
        note,
      ]), {});
    };

    view = window.SRW.buildFilteredPagedList({
      filters: ['search', 'description', 'dates', 'providers'], extraFilters, perPage: 50, emptyText: 'Nothing here.', bulkBar: bulk.node,
      onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
      fetchPage: window.SRW.localPageFetcher(shownFindings, fields),
      reuseRows: true, rowSig: (f) => JSON.stringify([f.kind, f.reason, (f.candidates || []).map((c) => c.id), bulk.isSelected(f)]),
      renderItems: (page) => { pageRows = page; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, page.map(buildRow)); },
    });
    const page = resultsWrap.closest('.srw-maintenance-area');
    if (page) {
      page.querySelectorAll(':scope > .srw-fp-side').forEach((n) => n.remove()); // a new check draws the findings again
      sideSwitch = window.SRW_Shell.kindToggle(side, (k) => {
        if (k === side) return;
        window.SRW_Shell.setKind(k);
        side = k;
        picked.clear(); view.reset(); drawKinds();
      });
      sideSwitch.row.classList.add('srw-lib-kinds', 'srw-fp-side');
      page.prepend(sideSwitch.row);
    }
    drawKinds();
    resultsWrap.appendChild(el('div', { className: 'srw-toolbar' }, [el('span', { className: 'srw-view-toggle' }, kindButtons.map((k) => k.b))]));
    resultsWrap.appendChild(view.node);
    view.reset();
    return counts();
  }

  // "Dismiss N on this page" / "Dismiss all N matching" for a findings list whose rows are all in the browser (v0.250.1): the matching ones are what the
  // list's own search leaves (the same filter function as the list); `onRemoved(items)` takes them out of the list's data; an Undo calls `reread()`.
  function localBulkBar({ getRows, getView, fields, shown, keyOf, pick, dismissChunk, undo, onRemoved, reread, noun = 'findings', selection = null, selectUi = true, extraActions = null }) {
    const matching = () => { const v = getView(); return v ? window.SRW.filterLocally(getRows(), v.state, fields) : []; };
    return window.SRW.buildBulkDismissBar({
      getPage: shown, getTotal: () => matching().length,
      filterActive: () => { const v = getView(); return Boolean(v && (v.state.search || '').trim()); },
      loadAll: async () => matching(), keyOf, pick, dismissChunk, undo, noun, selection, selectUi, extraActions, known: getRows,
      redraw: () => { const v = getView(); if (v) v.reload(); }, // the lists are in the browser: no request
      onDone: async (items, all) => {
        if (all && !items.length) { await reread(); return; } // an Undo: read the list again
        onRemoved(items);
      },
    });
  }

  // ==================== VR check (2026-09-26, api/vr_check.py) ====================
  //
  // "VR scene, but the file is 2D": compares the left/right (and top/
  // bottom) halves of three frames per file -- both eyes of a real VR file
  // show nearly the same picture. Quick = only files with an unusual
  // aspect ratio; Full = every VR-tagged file (cached per file, so a
  // repeat only analyses new/changed files).
  let vrPollTimer = null;

  function buildVrCheckSection() {
    const { el, confirmInline } = window.SRW;
    const status = el('span', { className: 'srw-key-status' });
    const list = el('div');
    const dismissedList = el('div');
    let findings = []; // declared before the tabs: their labels read the counts straight away
    let dismissed = [];
    let vrBulk = null; // "Dismiss N on this page" / "all N matching" of the findings list (v0.250.1)
    const plainNote = el('span'); // how many of those there are
    const counts = el('span', { hidden: true }); // text changes -> the tab labels follow (buildPaneTabs `watch`)
    // vr frames begin
    // "Frame from file" for one row or the selection (v0.331.0). The pictures are kept while the page is open: a row is built anew when it is ticked.
    const frames = new Map(); // finding id -> { url } | { busy: true } | { error }
    const framePaint = new Map(); // finding id -> repaints the row shown now
    const frameStatus = el('p', { className: 'srw-hint', hidden: true });
    const setFrame = (id, state) => { frames.set(id, state); (framePaint.get(id) || (() => {}))(); };
    async function loadFrame(f) {
      setFrame(f.id, { busy: true });
      let r;
      try { r = await window.SRW.runOp('vr_check_frame', { finding_id: f.id }); } catch (e) { r = { error: e.message || String(e) }; }
      const state = r && r.data_url ? { url: r.data_url } : { error: (r && r.error) || 'no picture' };
      setFrame(f.id, state);
      return state;
    }
    const FRAMES_AT_ONCE = 2; // each one is an ffmpeg run that reads from the NAS
    const noFrameYet = (f) => { const x = frames.get(f.id); return !x || Boolean(x.error); };
    let frameRun = null; // a second click while it runs adds to it
    async function loadFrames(picked) {
      const ids = new Set(picked.map((x) => x.id)); // the selection holds only ids
      const todo = findings.filter((f) => ids.has(f.id) && noFrameYet(f) && !(frameRun && frameRun.queue.some((q) => q.id === f.id)));
      if (!todo.length) return;
      if (frameRun) { frameRun.queue.push(...todo); frameRun.total += todo.length; frameRun.show(); return; }
      const run = { queue: [...todo], total: todo.length, done: 0, failed: [] };
      run.show = () => { frameStatus.hidden = false; window.SRW.setRunning(frameStatus, `Frames from the files: ${run.done} / ${run.total}`, run.done); };
      frameRun = run;
      run.show();
      const timer = window.setInterval(run.show, 3000); // says when nothing moves
      const worker = async () => {
        while (run.queue.length && frameStatus.isConnected) { // the page was left: no further files are read
          const f = run.queue.shift();
          const state = findings.some((x) => x.id === f.id) ? await loadFrame(f) : {}; // decided in the meantime: not needed any more
          run.done += 1;
          if (state.error) run.failed.push(`${f.scene_title || f.file_path}: ${state.error}`);
          run.show();
        }
      };
      await Promise.all(Array.from({ length: FRAMES_AT_ONCE }, worker));
      window.clearInterval(timer);
      frameRun = null;
      frameStatus.textContent = run.failed.length ? `${run.failed.length} of ${run.total} frame(s) could not be read: ${run.failed.join(' · ')}` : '';
      frameStatus.hidden = !run.failed.length;
      if (vrBulk) vrBulk.update();
    }
    // vr frames end
    // vr verdicts begin
    // what the user can say about a file; the row buttons and the selection (v0.332.0) use the same three
    const VERDICTS = [['mono', '2D', ['fa2', 'faD']], ['vr_mono', 'VR mono', ['faVrCardboard', 'fa1']], ['stereo', 'Stereo (3D)', ['fa3', 'faD']]];
    const verdictNote = (value) => (value === 'stereo' ? 'Kept when the check runs again. A stereo file is fine; it is only an upgrade candidate when its bitrate is low.'
      : 'Kept when the check runs again. What is 2D or VR mono shows up in Upgrade wanted at its next refresh.');
    async function setVerdicts(picked, value, label) {
      const ids = picked.map((x) => x.id);
      const rows = [], failed = [];
      let error = '';
      for (let i = 0; i < ids.length && !error; i += 100) {
        let r;
        try { r = await window.SRW.runOp('vr_check_bulk_verdict', { ids: ids.slice(i, i + 100), verdict: value }); } catch (e) { r = { error: e.message || String(e) }; }
        if (!r || r.error) { error = (r && r.error) || 'no answer'; break; }
        rows.push(...(r.previous || [])); failed.push(...(r.failed || []));
      }
      const byId = new Map(findings.map((f) => [f.id, f])); // before the list is read again: the titles for the undo list
      if (rows.length) {
        window.SRW.dismissedNotice(`Marked as ${label}: ${rows.length} file${rows.length === 1 ? '' : 's'}`, verdictNote(value),
          () => window.SRW.runOp('vr_check_bulk_verdict_restore', { rows }), () => loadFindings(),
          { bar: vrBulk, items: rows.map((x) => byId.get(x.id) || { id: x.id }) });
      }
      if (error || failed.length) { // those rows stay in the list and selected
        window.SRW.notify('VR check', `${ids.length - rows.length} of ${ids.length} file(s) not marked as ${label}: ${error
          || failed.map((x) => `${(byId.get(x.id) || {}).scene_title || x.id}: ${x.error}`).join(' · ')}`, 'error');
      }
      await loadFindings();
      vrBulk.update();
    }
    // vr verdicts end
    const quickBtn = window.SRW.iconButton('button', ['faMagnifyingGlassChart', 'faBolt'], 'Quick check', {
      className: 'srw-btn srw-btn-primary',
      title: 'Quick check: only VR files whose aspect ratio is neither ~2:1 nor ~1:1 (a few minutes)',
      onClick: () => start('quick'),
    });
    const fullBtn = window.SRW.iconButton('button', ['faMagnifyingGlassChart', 'faList'], 'Full check', {
      className: 'srw-btn',
      title: 'Full check: every VR-tagged file (~1.7 s each, already checked files are skipped)',
      onClick: () => start('full'),
    });
    const section = el('details', { className: 'srw-settings-section srw-panel srw-vr-check' }, [
      el('summary', { textContent: 'VR scenes with a 2D or mono file' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Finds scenes tagged "Virtual Reality" whose file is actually flat (no left/right or top/bottom '
          + 'eye pair). Aspect ratio alone isn\'t enough -- "half SBS" VR files are 16:9 too -- so it compares the '
          + 'picture halves of three frames per file. For 2D/unclear files the local phash is also compared with '
          + 'the provider\'s fingerprints -- a match usually means an official 2D version of the scene. '
          + 'Monoscopic 360°/180° VR (single image, "VR mono") is listed as an upgrade candidate.',
      }),
      // What the pills lead to (v0.103.4): this page only LISTS findings; the search for a better file is a separate area.
      el('p', { className: 'srw-hint' }, [
        el('strong', { textContent: 'What happens with a finding: ' }),
        'This list holds the files the check could not judge (“unclear”) and the ones it judged flat although the scene is tagged VR: it is a suspicion until you say what the file is (Frame from file). ',
        '“2D” and “VR mono” make the file an upgrade candidate in ',
        el('a', { href: '/plugins/stash-release-manager/maintenance/upgrades', textContent: 'Upgrade wanted' }),
        ' (searched there); “Stereo (3D)” says it is fine as it is. “Dismiss” also means fine, without a verdict (it stays under “Dismissed”, with Restore). A file the check judged “VR mono” by its name goes to Upgrade wanted without waiting here.',
      ]),
      el('p', { className: 'srw-hint' }, ['The check also looks at scenes without the VR tag when most scenes of their studio are VR. One that StashDB does not call VR either is an ordinary 2D scene: it is not listed here and not searched as an upgrade.', plainNote]),
      el('div', { className: 'srw-toolbar' }, [quickBtn, fullBtn, status]),
      window.SRW.buildPaneTabs([
        { key: 'findings', label: () => `Findings (${findings.length})`, pane: list, watch: counts },
        { key: 'dismissed', label: () => `Dismissed (${dismissed.length})`, pane: dismissedList, watch: counts },
      ], 'srw:vr-section'),
      list,
      dismissedList,
      counts,
    ]);

    async function start(mode) {
      quickBtn.disabled = true; fullBtn.disabled = true;
      window.SRW.setBusy(status, 'starting…');
      let error = '';
      // `check`, not `mode`: that name is the operation itself (v0.330.1)
      try { error = ((await window.SRW.runOp('vr_check_run', { check: mode })) || {}).error || ''; } catch (e) { error = e.message || String(e); }
      await poll();
      if (error) status.textContent = ` The ${mode} check did not start: ${error}`; // after poll(), which writes the last run there
    }

    async function poll() {
      clearTimeout(vrPollTimer);
      let st;
      try { st = await window.SRW.runOp('vr_check_status'); } catch (e) { st = { error: e.message || String(e) }; }
      if (!st || st.error) { // no spinner: nobody knows whether it is still working
        status.textContent = ` no answer (${(st && st.error) || 'empty'}), asking again…`;
        vrPollTimer = setTimeout(poll, 5000);
        return;
      }
      const job = st.job || {};
      quickBtn.disabled = !!job.running; fullBtn.disabled = !!job.running;
      if (job.running) {
        window.SRW.setRunning(status, job.phase === 'checking'
          ? `${job.mode} check: ${job.current} / ${job.total}${job.title ? ` — ${job.title}` : ''}`
          : 'preparing…', `${job.phase} ${job.current}`);
        vrPollTimer = setTimeout(poll, 3000);
      } else {
        const last = st && st.last_run;
        status.textContent = last
          ? ` last ${last.mode} check ${String(last.finished_at || '').replace('T', ' ').slice(0, 16)} UTC: `
            + `${last.files} file(s), ${last.analysed} newly analysed -- ${last.stereo} stereo, ${last.mono} 2D, `
            + `${last.vr_mono || 0} VR mono, ${last.unclear} unclear, ${last.error} error(s)`
          : ' not run yet';
      }
      await loadFindings();
    }

    let view = null;
    let dismissedView = null;
    async function loadFindings() {
      const [res, resDismissed] = await Promise.all([
        window.SRW.runOp('vr_check_findings', { status: 'pending' }),
        window.SRW.runOp('vr_check_findings', { status: 'dismissed' }),
      ]);
      findings = (res && res.findings) || [];
      plainNote.textContent = res && res.plain_2d ? ` Left out now: ${res.plain_2d}.` : '';
      dismissed = (resDismissed && resDismissed.findings) || [];
      counts.textContent = `${findings.length}/${dismissed.length}`;
      if (!dismissedView) {
        dismissedView = window.SRW.buildFilteredPagedList({
          filters: ['search'],
          perPage: 40,
          showFilterBarFrom: 10,
          emptyText: 'Nothing dismissed.',
          fetchPage: window.SRW.localPageFetcher(() => dismissed, {
            text: (f) => `${f.scene_title} ${f.file_path}`,
          }),
          renderItems: (items) => el('ul', { className: 'srw-release-list' }, items.map((f) => buildRow(f, true))),
        });
        dismissedList.appendChild(dismissedView.node);
      }
      dismissedView.reload();
      if (!view) {
        const fields = { text: (f) => `${f.scene_title} ${f.file_path}` };
        let shown = [];
        vrBulk = localBulkBar({
          getRows: () => findings, getView: () => view, fields, shown: () => shown, keyOf: (f) => String(f.id), pick: (f) => ({ id: f.id }),
          dismissChunk: (chunk) => window.SRW.runOp('vr_check_bulk_dismiss', { ids: chunk.map((x) => x.id) }),
          undo: (rows) => window.SRW.runOp('vr_check_bulk_restore', { rows }),
          onRemoved: (items) => {
            const gone = new Set(items.map((x) => x.id));
            const out = findings.filter((x) => gone.has(x.id));
            findings = findings.filter((x) => !gone.has(x.id));
            dismissed = [...out.map((x) => ({ ...x, finding_status: 'dismissed' })), ...dismissed];
            counts.textContent = `${findings.length}/${dismissed.length}`;
            view.reload(); if (dismissedView) dismissedView.reload();
          },
          reread: () => loadFindings(),
          extraActions: [...VERDICTS.map(([value, label, glyph]) => ({
            label: (n) => `${label} ${n}`, icon: glyph, group: 'verdict', className: glyph[1] === 'faD' ? 'srw-btn-letters' : '',
            title: `${label}: say that every selected file is ${label}`,
            run: (items, btn) => confirmInline(btn, `Mark the ${items.length} selected file(s) as ${label}?`, () => setVerdicts(items, value, label)),
          })), { label: (n) => `Frame from file ${n}`, icon: 'faImage', title: 'Frame from file: show a frame from the middle of every selected file (two eyes side by side = VR)',
            accepts: noFrameYet, skippedWhy: 'it is there already for the other', run: (items) => loadFrames(items) }],
        });
        view = window.SRW.buildFilteredPagedList({
          filters: ['search'],
          perPage: 40,
          showFilterBarFrom: 10,
          emptyText: 'No 2D files found (among the files checked so far).', bulkBar: vrBulk.node, // named: the progress line stands right before the list
          fetchPage: window.SRW.localPageFetcher(() => findings, fields),
          reuseRows: true, rowSig: (f) => (vrBulk.isSelected(f) ? '1' : '0'),
          renderItems: (items) => { shown = items; const ul = el('ul', { className: 'srw-release-list' }, items.map((f) => buildRow(f))); vrBulk.update(); return ul; },
        });
        list.appendChild(frameStatus);
        list.appendChild(view.node);
      }
      view.reload();
    }

    function buildRow(f, isDismissed = false) {
      const verdict = f.verdict === 'mono' ? '2D' : (f.verdict === 'vr_mono' ? 'VR mono' : 'unclear');
      // phash (checked live 2026-09-26): most flat files DO match a provider
      // fingerprint -- the providers also list the studios' official 2D
      // versions -- so a match means "known 2D version of this scene",
      // not "correct VR file"; NO match hints at an unknown re-encode.
      const phash = f.phash_match === 1 ? 'phash matches a provider fingerprint (likely an official 2D version)'
        : (f.phash_match === 0 ? 'phash matches NO provider fingerprint (unknown encode)' : 'phash not compared');
      const scores = `L/R ${f.lr_score != null ? f.lr_score.toFixed(2) : '?'}, T/B ${f.tb_score != null ? f.tb_score.toFixed(2) : '?'}`;
      const remove = () => {
        const at = findings.findIndex((x) => x.id === f.id);
        findings = findings.filter((x) => x.id !== f.id);
        view.reload();
        return at;
      };
      const dismissBtn = el('button', {
        className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', title: 'The file is fine -- don\'t show it again (a 2D file then gets no upgrade search)',
        onClick: async () => {
          const r = await window.SRW.runOp('vr_check_dismiss', { finding_id: f.id });
          if (r.error) { window.SRW.notify('VR check', r.error, 'error'); return; }
          window.SRW.dismissedNotice(`Dismissed: ${f.scene_title || 'VR finding'}`, 'Find it again under “Dismissed”.',
            () => window.SRW.runOp('vr_check_bulk_restore', { rows: [{ id: f.id, status: r.previous || 'pending' }] }),
            () => loadFindings(), { bar: vrBulk, items: [f] });
          await loadFindings();
        },
      });
      // Stash's screenshot is often the scene's cover, not a frame of this
      // file -- this grabs a real frame from the middle of the file.
      const frameBtn = window.SRW.iconButton('button', 'faImage', 'Frame from file', {
        className: 'srw-btn srw-btn-sm',
        title: 'Frame from file: show a frame from the middle of this file (two eyes side by side = VR)',
        onClick: async () => {
          const r = await loadFrame(f);
          if (r.error) window.SRW.notify('Frame from file', r.error, 'error');
          if (vrBulk) vrBulk.update();
        },
      });
      const frameGlyph = [...frameBtn.childNodes];
      const paintFrame = () => {
        const x = frames.get(f.id) || {};
        frameBtn.disabled = Boolean(x.busy);
        if (x.busy) window.SRW.busyIcon(frameBtn); else frameBtn.replaceChildren(...frameGlyph);
        if (!x.url) return;
        const img = thumb.querySelector('img');
        img.src = x.url;
        img.classList.add('srw-vr-thumb-frame');
        thumb.title = 'Frame from the file -- click to open the scene in Stash';
      };
      // Own verdict (v0.105.0): the check can be wrong (a 360° mono file judged "2D"). Kept over re-checks of the same file.
      const verdictBtns = VERDICTS.map(([value, label, glyph]) => window.SRW.iconButton('button', glyph, label, {
        // The check's own judgement ("2D") is only a suspicion: the same button confirms it (v0.239.0). Disabled only once it is YOUR verdict.
        className: `srw-btn srw-btn-sm${glyph[1] === 'faD' ? ' srw-btn-letters' : ''}${f.verdict === value && f.verdict_manual ? ' srw-btn-primary' : ''}`,
        title: f.verdict === value && f.verdict_manual ? `Currently: ${label} (set by you)`
          : (f.verdict === value ? `The check judged this file ${label}: click to confirm` : `This file is: ${label}`),
        ...(f.verdict === value && f.verdict_manual ? { disabled: true } : {}),
        onClick: async () => {
          const r = await window.SRW.runOp('vr_check_set_verdict', { finding_id: f.id, verdict: value });
          if (r.error) { window.SRW.notify('VR check', r.error, 'error'); return; }
          const prev = r.previous || {};
          // The finding is decided: it leaves this list (loadFindings below), 2D / VR mono go on to Upgrade wanted.
          await loadFindings();
          window.SRW.dismissedNotice(`Marked as ${label}: ${f.scene_title || 'file'}`, verdictNote(value),
            () => window.SRW.runOp('vr_check_restore_verdict', { finding_id: f.id, verdict: prev.verdict, manual: !!prev.verdict_manual,
              finding_status: prev.finding_status || 'pending' }),
            () => loadFindings(), { bar: vrBulk, items: [f] });
        },
      }));
      const identifyBtn = window.SRW.iconButton('button', ['faTag', 'faPlus'], 'Send to Review: Identify', {
        className: 'srw-btn srw-btn-sm',
        title: 'Send to Review: Identify: the file is not the scene it is filed under',
        onClick: async () => {
          const r = await window.SRW.runOp('compare_review_add', { scene_id: f.scene_id });
          if (r.error) { window.SRW.notify('Review: Identify', r.error, 'error'); return; }
          if (r.already) { window.SRW.notify('Review: Identify', 'The scene is already in the Review list.', 'info'); return; }
          window.SRW.dismissedNotice(`Sent to “Review: Identify”: ${f.scene_title || 'scene'}`, 'Tag “Review: Identify Scene” added (nothing else changed).',
            () => window.SRW.runOp('compare_review_done', { scene_id: f.scene_id }), null);
        },
      });
      const restoreBtn = window.SRW.iconButton('button', 'faRotateLeft', 'Restore', {
        className: 'srw-btn srw-btn-sm srw-btn-primary',
        title: 'Back to the findings (the file is judged as a finding again)',
        onClick: async () => {
          const r = await window.SRW.runOp('vr_check_restore', { finding_id: f.id, status: 'pending' });
          if (r.error) { window.SRW.notify('Restore', r.error, 'error'); return; }
          window.SRW.notify('Restore', `“${f.scene_title || 'file'}” is back under Findings.`, 'success');
          await loadFindings();
        },
      });
      const actions = isDismissed ? [restoreBtn, identifyBtn, frameBtn] : [...verdictBtns, identifyBtn, frameBtn, dismissBtn];
      if (!isDismissed && f.sidecar_release) {
        actions.unshift(el('button', {
          className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Fix wrong download',
          onClick: (e) => confirmInline(e.currentTarget,
            `Blocklist this download of "${f.scene_title}", move the file to the recycle bin and search again?`,
            async () => {
              const r = await window.SRW.runOp('vr_check_fix', { finding_id: f.id });
              if (r.error) { window.SRW.notify('Fix wrong download', r.error, 'error'); return; }
              window.SRW.notify('Fix wrong download', `"${f.scene_title}": blocklisted${r.blocklisted_title ? ` (${r.blocklisted_title})` : ''}, file moved to the recycle bin.`, 'success');
              remove();
            }, { danger: true }),
        }));
      }
      // Quick visual check (2026-09-26, user request): Stash's own scene
      // screenshot as thumbnail -- a real VR file shows two eyes side by
      // side (or stacked) right there -- and a clearly styled title link;
      // both open the scene in a new tab so this list stays put.
      const sceneHref = `/scenes/${f.scene_id}`;
      const thumb = el('a', {
        className: 'srw-vr-thumb-link', href: sceneHref, target: '_blank', rel: 'noopener noreferrer',
        title: 'Open the scene in Stash (new tab)',
      }, [el('img', { className: 'srw-vr-thumb', src: `/scene/${f.scene_id}/screenshot`, loading: 'lazy', alt: '' })]);
      framePaint.set(f.id, paintFrame);
      paintFrame();
      return el('li', { className: 'srw-release-item' }, [
        !isDismissed && vrBulk ? vrBulk.checkbox(f) : null, // the tick box of the bulk Dismiss bar
        el('span', { className: `srw-vr-verdict srw-vr-verdict-${f.verdict}`, textContent: verdict }),
        thumb,
        el('div', { className: 'srw-row-info' }, [
          el('a', {
            className: 'srw-release-title', href: sceneHref, target: '_blank', rel: 'noopener noreferrer',
            textContent: f.scene_title || `Scene ${f.scene_id}`,
          }),
          el('div', { className: 'srw-hint', textContent: `${f.width}×${f.height} — ${scores}`
            + `${f.verdict === 'vr_mono' ? '' : ` — ${phash}`}` }),
          // Monoscopic 360/180 VR (2026-09-26, user decision): fine to keep,
          // but should be replaced by a stereoscopic version as an upgrade.
          f.verdict === 'vr_mono' ? el('div', {
            className: 'srw-hint srw-vr-mono-note',
            textContent: 'Monoscopic 360°/180° VR -- OK to keep, upgrade candidate: replace with a stereoscopic '
              + 'version when one is available.',
          }) : null,
          // No phash match at all (2026-09-26, user-confirmed on candlj.mpg):
          // the file may not even be the scene Stash links it to.
          f.phash_match === 0 ? el('div', {
            className: 'srw-hint srw-vr-misid',
            textContent: 'Possibly misidentified in Stash (file matches none of the scene\'s fingerprints) -- '
              + 'use “Review: Identify” (or the Fingerprint check above) to find the right scene.',
          }) : null,
          el('div', { className: 'srw-maintenance-file-path', textContent: f.file_path }),
        ]),
        el('div', { className: 'srw-row-actions' }, actions),
      ]);
    }

    poll();
    return window.SRW.rememberOpen(section, 'maintenance:vr-check', false);
  }

  // ==================== Upgrade search (2026-09-26, api/upgrades.py) ====================
  const UPGRADE_REASON = {
    // Badge = current file → upgrade target (2026-09-26: "VR → real VR" read
    // as if the file were already VR).
    vr_2d: ['2D → VR', 'VR scene, but the file is 2D -- replace with real stereoscopic VR'],
    vr_mono: ['mono → stereo', 'monoscopic 360°/180° VR, should become stereoscopic'],
    vr_low_quality: ['VR quality', 'VR below 4K or below the minimum bitrate'],
    below_cutoff: ['below cutoff', 'below the quality profile\'s cutoff resolution'],
    readd: ['re-added', 'you asked for this scene again (Search page: Re-add)'],
    duration: ['wrong length', 'the file is clearly shorter or longer than the provider\'s length (a cut or partial rip, a sample, or a wrong length at the provider)'],
  };

  // Duration mismatch (v0.209.0, api/duration_check.py): library scenes whose file is clearly shorter / longer than the provider says.
  function buildDurationArea(inGroup = false) {
    const { el, confirmInline, notify } = window.SRW;
    let findings = [];
    let direction = '';
    let threshold = 5;
    let showIgnored = false;
    const DIRECTIONS = [['', 'file shorter or longer'], ['shorter', 'file shorter (samples, cut files)'], ['longer', 'file longer']];
    const status = el('span', { className: 'srw-key-status' });
    const summary = el('div', { className: 'srw-hint' });
    // [h:]mm:ss
    const fmt = (sec) => {
      const t = Math.round(sec || 0);
      const h = Math.floor(t / 3600);
      const mm = String(Math.floor((t % 3600) / 60)).padStart(2, '0');
      const ss = String(t % 60).padStart(2, '0');
      return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
    };
    // "Dismiss N on this page" / "Dismiss all N matching" (v0.250.1): only rows that are not dismissed yet; one Undo restores them.
    let view = null;
    let shownFindings = [];
    const durationFields = { text: (x) => `${x.scene_title} ${x.file_path}` };
    const open = (x) => x.status !== 'ignored';
    const bulkBar = window.SRW.buildBulkDismissBar({
      getPage: () => shownFindings.filter(open),
      getTotal: () => (view ? window.SRW.filterLocally(findings, view.state, durationFields).filter(open).length : 0),
      filterActive: () => Boolean(view && (view.state.search || '').trim()),
      loadAll: async () => window.SRW.filterLocally(findings, view.state, durationFields).filter(open),
      keyOf: (x) => String(x.scene_id), pick: (x) => ({ scene_id: x.scene_id }), noun: 'scenes', known: () => findings,
      redraw: () => view.reload(), // local data: no request
      dismissChunk: (chunk) => window.SRW.runOp('duration_check_bulk_ignore', { scene_ids: chunk.map((x) => x.scene_id) }),
      undo: (rows) => window.SRW.runOp('duration_check_bulk_ignore', { scene_ids: rows.map((x) => x.scene_id), restore: true }),
      onDone: async (items, all) => {
        if (all && !items.length) { await load(); return; } // an Undo: read the list again
        const gone = new Set(items.map((x) => x.scene_id));
        findings = findings.filter((f) => !gone.has(f.scene_id));
        view.reload(); updateSummary(); // local data: no request
      },
    });
    view = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 30, showFilterBarFrom: -1, bulkBar: bulkBar.node, // the bar is always there: its filters decide what is listed at all
      extraFilters: {
        label: 'Length',
        nodes: (changed) => {
          const dirSel = el('select', { title: 'Only files shorter / longer than the provider says', onChange: (e) => { direction = e.target.value; changed(); load(); } },
            DIRECTIONS.map(([v, t]) => el('option', { value: v, textContent: t })));
          dirSel.value = direction;
          return [dirSel];
        },
        also: (changed) => [el('label', { className: 'srw-provider-filter-item', title: 'Also list the scenes you dismissed (with Restore)' }, [
          el('input', { type: 'checkbox', checked: showIgnored, onChange: (e) => { showIgnored = e.target.checked; changed(); load(); } }), ' Show dismissed'])],
        describe: (add) => {
          if (direction) add(DIRECTIONS.find((d) => d[0] === direction)[1], () => { direction = ''; load(); });
          if (showIgnored) add('Dismissed shown', () => { showIgnored = false; load(); });
        },
        clear: () => { if (direction || showIgnored) { direction = ''; showIgnored = false; load(); } },
      },
      onTotal: (n) => { if (!n) { shownFindings = []; bulkBar.update(); } },
      emptyText: inGroup ? 'No scene of a movie deviates from the provider\'s length by more than the threshold.' : 'No scene deviates from the provider\'s length by more than the threshold.',
      fetchPage: window.SRW.localPageFetcher(() => findings, { text: (x) => `${x.scene_title} ${x.file_path}` }),
      reuseRows: true, rowKey: (x) => `scene:${x.scene_id}`, rowSig: (x) => (bulkBar.isSelected(x) ? '1' : '0'),
      renderItems: (page) => { shownFindings = page; bulkBar.update(); return el('ul', { className: 'srw-release-list' }, page.map((x) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        const pct = Math.round(Math.abs(x.deviation) * 100);
        const shorter = x.deviation < 0;
        const providerUrl = window.SRW.sceneUrl(x.provider, x.provider_scene_id);
        const sceneHref = `/scenes/${x.scene_id}`;
        const busy = x.upgrade_status ? ` — ${x.upgrade_status === 'wanted' ? 'queued for a better file' : x.upgrade_status}` : '';
        const queued = x.upgrade_status === 'wanted' || x.upgrade_status === 'grabbed';
        const run = async (search) => {
          window.SRW.setBusy(rowStatus, search ? 're-adding and searching...' : 're-adding...');
          const res = await window.SRW.runOp('duration_check_readd', { scene_id: x.scene_id, search });
          if (res.error) { rowStatus.textContent = ` error: ${res.error}`; return; }
          window.SRW.notifyReadd(x.scene_title, res);
          rowStatus.textContent = '';
          x.upgrade_status = res.grabbed ? 'grabbed' : 'wanted';
          view.reload();
        };
        // "Dismiss" / "Restore" like everywhere else (v0.239.2; it was "Ignore" / "Show again"), with the usual Undo.
        const wasDismissed = x.status === 'ignored';
        const ignoreBtn = (wasDismissed ? (o) => window.SRW.iconButton('button', 'faRotateLeft', 'Restore', { className: 'srw-btn srw-btn-sm', ...o })
          : (o) => el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', ...o }))({
          title: wasDismissed ? 'Restore: put it back on the list' : 'The length is right (or does not matter): take it off the list',
          onClick: async () => {
            const res = await window.SRW.runOp('duration_check_ignore', { scene_id: x.scene_id, restore: wasDismissed });
            if (res.error) { rowStatus.textContent = ` error: ${res.error}`; return; }
            findings = findings.filter((f) => f.scene_id !== x.scene_id); view.reload(); updateSummary();
            if (!wasDismissed) {
              window.SRW.dismissedNotice(`Dismissed: ${x.scene_title || 'scene'}`, 'Find it again with “show dismissed”.',
                () => window.SRW.runOp('duration_check_bulk_ignore', { scene_ids: [x.scene_id], restore: true }), () => load(), { bar: bulkBar, items: [x] });
            }
          } });
        // A film file that carries the id of ONE of its scenes (v0.271.0): reset the scene and make the film's Group from a ThePornDB movie
        // (or a name: StashDB has no movie type). Only on the movie scenes page.
        const wholePanel = el('div', { className: 'srw-manual-search-panel' });
        const wholeFilm = () => {
          if (wholePanel.childNodes.length) { wholePanel.replaceChildren(); return; }
          wholePanel.replaceChildren(buildWholeFilm({ sceneId: x.scene_id, path: x.file_path, seconds: x.file_sec,
            onDone: () => { findings = findings.filter((f) => f.scene_id !== x.scene_id); view.reload(); updateSummary(); } }));
        };
        const actions = [
          inGroup && x.status !== 'ignored' ? window.SRW.iconButton('button', ['faFilm', 'faRotateLeft'], 'This is the whole film', { className: 'srw-btn srw-btn-sm srw-btn-primary',
            title: 'The file is a whole film that carries the id of one scene: reset the scene and make the film\'s Group', onClick: wholeFilm }) : null,
          window.SRW.iconButton('a', 'faArrowUpRightFromSquare', 'Provider page', { className: 'srw-btn srw-btn-sm', href: providerUrl, target: '_blank', rel: 'noopener noreferrer',
            title: 'Open the scene on the provider\'s website (new tab)' }),
          queued || inGroup ? null : window.SRW.iconButton('button', 'faRotateRight', 'Re-add', { className: 'srw-btn srw-btn-sm',
            title: 'Put it on the upgrade list: the scheduled search looks for a release of the right length; a verified download replaces this file (the old one goes to the recycle bin)',
            onClick: (e) => confirmInline(e.currentTarget, `Re-add “${x.scene_title}”? A release of the right length replaces this file after a verified download; the old file goes to the recycle bin. It is searched by the schedule, not right now.`, () => run(false)) }),
          queued || inGroup ? null : window.SRW.iconButton('button', ['faRotateRight', 'faMagnifyingGlass'], 'Re-add + search', { className: 'srw-btn srw-btn-sm srw-btn-primary',
            title: 'The same, and ask the indexers right now',
            onClick: (e) => confirmInline(e.currentTarget, `Re-add “${x.scene_title}” and search now? A release of the right length replaces this file after a verified download; the old file goes to the recycle bin.`, () => run(true)) }),
          ignoreBtn,
        ].filter(Boolean);
        return el('li', { className: 'srw-release-item' }, [
          open(x) ? bulkBar.checkbox(x) : null, // the tick box of the bulk Dismiss bar
          el('span', { className: `srw-upgrade-reason srw-upgrade-reason-${shorter ? 'dur_short' : 'dur_long'}`, textContent: shorter ? 'file shorter' : 'file longer',
            title: shorter ? 'The file is shorter than the provider\'s length: a sample or a cut / broken download' : 'The file is longer than the provider\'s length' }),
          el('a', { className: 'srw-vr-thumb-link', href: sceneHref, target: '_blank', rel: 'noopener noreferrer' },
            [el('img', { className: 'srw-vr-thumb', src: `/scene/${x.scene_id}/screenshot`, loading: 'lazy', alt: '' })]),
          el('div', {}, [
            el('a', { className: 'srw-release-title', href: sceneHref, target: '_blank', rel: 'noopener noreferrer',
              textContent: x.scene_title || x.file_path || `Scene ${x.scene_id}` }),
            el('div', { className: 'srw-hint', textContent: `file ${fmt(x.file_sec)} · ${window.SRW.providerLabel(x.provider)} ${fmt(x.provider_sec)} — `
              + `${shorter ? 'shorter' : 'longer'} by ${fmt(Math.abs(x.file_sec - x.provider_sec))} (${pct}%)${busy}` }),
            el('div', { className: 'srw-maintenance-file-path', textContent: x.file_path }),
            rowStatus, wholePanel,
          ]),
          el('div', { className: 'srw-upgrade-actions' }, actions),
        ]);
      })); },
    });
    const thrInput = el('input', { type: 'number', min: '1', max: '90', value: String(threshold), className: 'srw-input-narrow',
      title: 'Deviation in percent', onChange: (e) => { threshold = Math.max(1, Math.min(90, Number(e.target.value) || 5)); load(); } });
    const runBtn = window.SRW.iconButton('button', 'faStopwatch', 'Run duration check', { className: 'srw-btn srw-btn-primary',
      title: 'Run duration check: compares the length of every library file with the provider\'s length (StashDB / ThePornDB). The first run asks the providers about every scene and takes a while; later runs only ask about new ones.' });
    let wasRunning = false;
    function updateSummary(job, total) {
      const j = job || {};
      if (j.running) {
        window.SRW.setRunning(status, `checking: ${j.phase || ''} ${j.done || 0} / ${j.total || '?'}${j.errors ? `, ${j.errors} lookup error(s)` : ''}`, `${j.phase} ${j.done}`);
      } else if (job && wasRunning) status.textContent = '';
      if (job) wasRunning = Boolean(j.running); // without a job only the numbers of the list changed
      summary.textContent = `${findings.length} scene(s) over ${threshold} %${total ? ` — ${total.with_provider_length} of ${total.checked} checked scenes have a provider length` : ''}`
        + (total && total.last_checked ? ` (last answer ${total.last_checked} UTC)` : '');
    }
    async function load() {
      const [f, st] = await Promise.all([
        window.SRW.runOp('duration_check_findings', { threshold, direction, ignored: showIgnored, groups: inGroup ? 'only' : 'exclude' }),
        window.SRW.runOp('duration_check_status'),
      ]);
      if (f.error) { status.textContent = ` error: ${f.error}`; return; }
      findings = f.findings || [];
      view.reset(); updateSummary(st.job || {}, st.error ? null : st);
      return st.job && st.job.running;
    }
    let timer = null;
    async function poll() {
      clearTimeout(timer);
      const running = await load();
      runBtn.disabled = Boolean(running);
      if (running) timer = setTimeout(poll, 4000);
    }
    runBtn.addEventListener('click', async () => {
      const r = await window.SRW.runOp('duration_check_run', {});
      status.textContent = r.error ? ` error: ${r.error}` : (r.skipped ? ` ${r.reason}` : ' started');
      poll();
    });
    poll();
    return el('div', { className: 'srw-settings-section' }, [
      el('p', { className: 'srw-hint', textContent: inGroup
        ? 'Scenes that belong to a movie (a group) whose file is clearly shorter or longer than the length the provider has. They are kept apart from the library list because a movie’s scenes are cut and numbered differently from a normal scene; there is no “Re-add” here — look at the file and the movie yourself. “Run duration check” is the same run as the duration check in Upgrade wanted (reason: wrong length).'
        : 'Library scenes whose file is clearly shorter or longer than the length the provider has — samples, cut or broken downloads. Scenes that are part of a movie are checked under Movies > Duration: movie scenes. Scenes the provider has no length for are not checked. “Re-add” puts the scene on the upgrade list: a release of about the right length replaces the file (the old one goes to the recycle bin).' }),
      el('div', { className: 'srw-toolbar' }, [runBtn, el('label', {}, ['deviation over ', thrInput, ' %']), status]),
      summary, view.node,
    ]);
  }

  function buildOrganizeSection() {
    const { el, confirmInline } = window.SRW;
    let studios = [];
    const status = el('span', { className: 'srw-key-status' });
    // The plan of one studio opens in a modal (v0.240.10); planSlot is its content.
    const planSlot = el('div');
    let planModal = null;
    const short = (p) => p.replace(/^.*?\/scenes\//, '');
    let pairCompare = null; // the compare dialog of two files, made on first use
    let action = ''; // filter: only studios with something to rename / to move / to check
    const ACTIONS = [['rename', 'to rename'], ['move', 'to move'], ['other', 'to check']];
    const listed = () => (action ? studios.filter((x) => x[action]) : studios);
    const bulkStatus = el('span', { className: 'srw-key-status' });
    let pageRows = [];
    const ticked = new Map();
    const selection = {
      has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
      items: () => [...ticked.values()], get size() { return ticked.size; },
    };
    // Rename / move the verified files of several studios, one studio after the other (the plan of each is read first).
    async function applyStudios(rows, kind) {
      let done = 0;
      let failed = 0;
      let error = null;
      for (let i = 0; i < rows.length && !error; i += 1) {
        window.SRW.setBusy(bulkStatus, ` ${rows[i].studio} (${i + 1} / ${rows.length}) -- Stash rescans the folders, this can take a while…`);
        const plan = await window.SRW.runOp('organize_plan', { studio_id: rows[i].studio_id });
        const ids = (plan[kind] || []).map((x) => x.file_id);
        if (plan.error) { error = plan.error; break; }
        if (!ids.length) continue;
        const r = await window.SRW.runOp('organize_apply', { studio_id: rows[i].studio_id, file_ids: ids, kinds: [kind] });
        if (r.error) error = r.error;
        done += (r.done || []).length;
        failed += (r.failed || []).length;
      }
      const text = `${kind === 'rename' ? 'Renamed' : 'Moved'} ${done} file(s)${failed ? `, ${failed} failed (details in History)` : ''}${error ? `; stopped: ${error}` : ''}.`;
      bulkStatus.textContent = ` ${text}`;
      window.SRW.notify('Organize library', text, error || failed ? 'error' : 'success');
      ticked.clear();
      await loadStudios();
    }
    async function checkStudios(rows) {
      for (let i = 0; i < rows.length; i += 1) {
        window.SRW.setBusy(bulkStatus, ` checking ${rows[i].studio} (${i + 1} / ${rows.length})…`);
        const r = await window.SRW.runOp('organize_plan', { studio_id: rows[i].studio_id, fresh: true });
        if (r.error) { bulkStatus.textContent = ` error: ${r.error}`; window.SRW.notify('Organize library', r.error, 'error'); return; }
      }
      bulkStatus.textContent = ` ${rows.length} studio(s) checked again.`;
      ticked.clear();
      await loadStudios();
    }
    const bulkAction = (kind, label, icon) => ({
      label: (n) => `${label} ${n}`, icon, title: `${label} the verified files of the ticked studios`, accepts: (x) => x[kind] > 0,
      run: (rows, btn) => {
        const files = rows.reduce((n, x) => n + x[kind], 0);
        confirmInline(btn, `${label} ${files} file(s) of ${rows.length} studio(s)? Only files whose fingerprints fit are touched; Stash keeps each scene.`, () => applyStudios(rows, kind));
      },
    });
    const bulk = window.SRW.buildBulkDismissBar({
      noDismiss: true, selection, keyOf: (x) => String(x.studio_id), pick: (x) => x, noun: 'studios',
      getPage: () => pageRows, getTotal: () => listed().length, loadAll: async () => listed(),
      onDone: () => {}, redraw: () => studioView.reload(),
      extraActions: [bulkAction('rename', 'Rename', 'faPen'), bulkAction('move', 'Move', 'faFolderOpen'),
        { label: (n) => `Check again ${n}`, icon: 'faRotateRight', title: 'Ask the providers again about the ticked studios', accepts: () => true, run: (rows) => checkStudios(rows) }],
    });
    const studioRow = (x) => window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
      bulk.checkbox(x),
      el('span', { className: 'srw-release-title', textContent: x.studio }),
      el('span', { className: 'srw-release-date', textContent: `${x.rename} rename · ${x.move} move${x.other ? ` · ${x.other} to check` : ''}` }),
      window.SRW.iconButton('button', 'faList', 'Details…', { className: 'srw-btn srw-btn-sm', title: 'Details: show which files would be renamed / moved, and rename or move them', onClick: () => showPlan(x, false) }),
    ]), {});
    const studioView = window.SRW.buildFilteredPagedList({
      filters: ['search'],
      perPage: 25,
      bulkBar: bulk.node,
      emptyText: 'Nothing to organize.',
      extraFilters: {
        label: 'Action',
        nodes: (apply) => {
          const select = el('select', { title: 'Only studios with something to do of this kind', onChange: (e) => { action = e.target.value; apply(); } },
            [el('option', { value: '', textContent: 'all studios' }), ...ACTIONS.map(([v, t]) => el('option', { value: v, textContent: `${t} (${studios.filter((x) => x[v]).length})` }))]);
          select.value = action;
          return [select];
        },
        describe: (add) => { if (action) add(ACTIONS.find((x) => x[0] === action)[1], () => { action = ''; }); },
        clear: () => { action = ''; },
      },
      onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
      fetchPage: window.SRW.localPageFetcher(listed, { text: (x) => x.studio }),
      renderItems: (page) => { pageRows = page; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, page.map(studioRow)); },
    });

    // "Load studios" reads the sidecar's list (the rough local count until the first Recount); "Recount" runs in the background (v0.240.17): every studio
    // with local candidates gets its real plan -- provider data and fingerprints -- and only studios with something to do stay in the list.
    let studiosVerified = false;
    const recountBtn = window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Recount', {
      title: 'Recount: check every studio against StashDB (takes a few minutes, runs in the background); studios with nothing to do leave the list', onClick: () => recount() });
    async function loadStudios() {
      window.SRW.setBusy(status, ' loading…');
      const r = await window.SRW.runOp('organize_studios', { refresh: false });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      studios = r.studios || [];
      studiosVerified = Boolean(r.verified);
      const at = Date.now();
      try { window.localStorage.setItem(STUDIOS_KEY, JSON.stringify({ studios, at, verified: studiosVerified })); } catch (e) { /* too big or blocked: just not remembered */ }
      showStudios(at);
    }
    async function pollRecount() {
      recountBtn.disabled = true;
      for (;;) {
        const st = await window.SRW.runOp('organize_recount_status');
        if (st.error) { status.textContent = ` error: ${st.error}`; break; }
        if (!st.running) {
          if (st.error) status.textContent = ` Recount failed: ${st.error}`;
          else await loadStudios();
          break;
        }
        window.SRW.setBusy(status, st.studio ? `checking ${st.studio} (${st.done || 0} / ${st.total || '?'})…`
          : `${st.phase || 'starting'}…${st.total ? ` (${st.total} studios to check)` : ''}`);
        await new Promise((resolve) => setTimeout(resolve, 2000));
      }
      recountBtn.disabled = false;
    }
    async function recount() {
      const r = await window.SRW.runOp('organize_recount_start');
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      pollRecount();
    }

    // The list is kept in the browser between visits (v0.240.9), like the analysis on Import folder.
    const STUDIOS_KEY = 'srw:organize-studios';
    function showStudios(at) {
      const files = studios.reduce((n, x) => n + x.total, 0);
      status.textContent = ` ${studios.length} studio(s), ${files} file(s) to organize (counted ${new Date(at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })})`
        + (studiosVerified ? '' : ' — a rough count from the local titles; "Recount" checks every studio against StashDB');
      studioView.reset();
      window.dispatchEvent(new Event('srw:counts-changed')); // the badge of the side menu follows
    }

    function itemRow(x, kind, studio) {
      const rowStatus = el('span', { className: 'srw-key-status' });
      const parts = [
        el('a', {
          className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank',
          rel: 'noopener noreferrer', textContent: x.title,
        }),
        x.duplicate ? el('span', { className: 'srw-history-category', textContent: 'identical copy elsewhere' }) : null,
        el('div', { className: 'srw-review-box' }, [
          el('span', { className: 'srw-history-message', textContent: `${short(x.path)}\n→ ${short(x.new_path)}` }),
        ]),
        window.SRW.buildStashLink('scene', x.scene_id),
      ];
      if (kind === 'rename' || kind === 'move') {
        parts.push(window.SRW.iconButton('button', kind === 'rename' ? 'faPen' : 'faFolderOpen', kind === 'rename' ? 'Rename' : 'Move', {
          className: 'srw-btn srw-btn-sm',
          onClick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true;
            window.SRW.setBusy(rowStatus, ' working…');
            const r = await window.SRW.runOp('organize_apply', { studio_id: studio.studio_id, file_ids: [x.file_id], kinds: [kind] });
            const failed = (r.failed || [])[0];
            rowStatus.textContent = r.error ? ` error: ${r.error}` : failed ? ` failed: ${failed.reason}` : ' done';
            if (!r.error && !failed) showPlan(studio, true);
            else btn.disabled = false;
          },
        }), rowStatus);
      } else {
        parts.push(el('span', { className: 'srw-release-date', textContent: x.reason || x.check }), rowStatus);
        if (kind === 'conflict' && x.other_scene_id) {
          parts.push(window.SRW.iconButton('button', 'faCodeCompare', 'Compare both files', {
            className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Compare: this file and the one that has the target name, side by side',
            onClick: () => { if (!pairCompare) pairCompare = buildCompareSection('viewer'); pairCompare.showTwo(x.scene_id, x.other_scene_id, { names: { a: 'This file', b: 'Has the target name' } }); },
          }));
        }
        if (kind === 'check') {
          // A file the fingerprints could not confirm (v0.240.15): find out what it is, send it to Identify Scene, or say it is the right one.
          const sameFolder = x.path.slice(0, x.path.lastIndexOf('/')) === x.new_path.slice(0, x.new_path.lastIndexOf('/'));
          const verb = sameFolder ? 'Rename' : 'Move';
          parts.push(window.SRW.iconButton('button', 'faFingerprint', 'Check what the file is', {
            className: 'srw-btn srw-btn-sm', title: 'Ask the metadata provider what this file is, by its fingerprints (nothing is changed)',
            onClick: async (e) => {
              const b = e.currentTarget;
              b.disabled = true; window.SRW.setBusy(rowStatus, 'asking the provider…');
              try {
                const r = await window.SRW.runOp('organize_check_file', { scene_id: x.scene_id });
                rowStatus.textContent = r.error ? ` error: ${r.error}` : ` ${r.message}`;
              } finally { b.disabled = false; }
            },
          }));
          parts.push(window.SRW.iconButton('button', ['faTag', 'faPlus'], 'Send to Review: Identify', {
            className: 'srw-btn srw-btn-sm', title: 'The file is not the scene it is tagged with: send this scene to Review: Identify',
            onClick: async (e) => {
              const b = e.currentTarget;
              b.disabled = true;
              const r = await window.SRW.runOp('compare_review_add', { scene_id: x.scene_id });
              if (r.error) { rowStatus.textContent = ` error: ${r.error}`; b.disabled = false; return; }
              rowStatus.textContent = r.already ? ' is in Review: Identify already' : ' sent to Review: Identify';
            },
          }));
          parts.push(window.SRW.iconButton('button', 'faCheck', `${verb} anyway`, {
            className: 'srw-btn srw-btn-sm',
            title: `${verb} anyway: the file is the right one although the fingerprints could not confirm it: ${verb.toLowerCase()} it to the name shown`,
            onClick: (e) => confirmInline(e.currentTarget, `${verb} "${x.title}" although its fingerprints could not confirm it? Stash keeps the scene.`, async () => {
              window.SRW.setBusy(rowStatus, ' working…');
              const r = await window.SRW.runOp('organize_apply', { studio_id: studio.studio_id, file_ids: [x.file_id], kinds: ['check'] });
              const failed = (r.failed || [])[0];
              rowStatus.textContent = r.error ? ` error: ${r.error}` : failed ? ` failed: ${failed.reason}` : ' done';
              if (!r.error && !failed) showPlan(studio, true);
            }),
          }));
        }
      }
      return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, parts), {});
    }

    // One list of the plan: the pane of a tab (v0.240.14; it was a fold-away panel).
    function group(label, items, kind, studio, hint) {
      const g = el('div', { className: 'srw-tab-pane-body' });
      if (hint) g.appendChild(el('p', { className: 'srw-hint', textContent: hint }));
      if ((kind === 'rename' || kind === 'move') && items.length) {
        const bulkStatus = el('span', { className: 'srw-key-status' });
        const allBtn = window.SRW.iconButton('button', [kind === 'rename' ? 'faPen' : 'faFolderOpen', 'faList'], `${kind === 'rename' ? 'Rename' : 'Move'} all`, {
            className: 'srw-btn srw-btn-primary',
            onClick: (e) => confirmInline(e.currentTarget, `${kind === 'rename' ? 'Rename' : 'Move'} ${items.length} file(s)? Stash keeps each scene.`, async () => {
              window.SRW.setBusy(bulkStatus, ' working -- the folders are rescanned afterwards, this can take a while…');
              const r = await window.SRW.runOp('organize_apply', {
                studio_id: studio.studio_id, file_ids: items.map((x) => x.file_id), kinds: [kind],
              });
              bulkStatus.textContent = r.error ? ` error: ${r.error}`
                : ` done ${(r.done || []).length}, failed ${(r.failed || []).length} (details in History); Stash scans in the background`;
              showPlan(studio, true);
            }),
          });
        setButtonCount(allBtn, items.length, `${kind === 'rename' ? 'Rename' : 'Move'} all ${items.length}`);
        g.appendChild(el('div', { className: 'srw-toolbar' }, [allBtn, bulkStatus]));
      }
      const view = window.SRW.buildFilteredPagedList({
        filters: ['search'], perPage: 50, emptyText: 'None.',
        fetchPage: window.SRW.localPageFetcher(() => items, { text: (x) => `${x.title || ''} ${x.path || ''}` }),
        renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((x) => (kind === 'multi'
          ? window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
            el('a', { className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.title }),
            el('div', { className: 'srw-review-box' }, [el('span', { className: 'srw-history-message', textContent: x.paths.map(short).join('\n') })]),
            window.SRW.buildStashLink('scene', x.scene_id),
          ]), {})
          : itemRow(x, kind, studio)))),
      });
      g.appendChild(view.node);
      view.reset();
      return g;
    }

    const planYears = {}; // studio id -> chosen year, kept across re-plans
    // The plan of a studio is kept by the sidecar (v0.240.27, table organize_plan) until a rename / move or a reload changes it: opening "Details…" reads it,
    // nothing is asked of StashDB; "Reload" makes a new one. A rename / move takes its files out of the stored plan on the server. The studio's row in
    // the list is read again from there (cheap), so its numbers and the badge follow.
    async function showPlan(studio, keepStatus, fresh = false) {
      if (!planModal) {
        planModal = window.SRW.openModal(`Organize: ${studio.studio}`, planSlot, { size: 'modal-xl srw-modal-wide', onClose: () => { planModal = null; planSlot.replaceChildren(); } });
      }
      if (!keepStatus) planSlot.replaceChildren(el('p', { className: 'srw-hint', textContent: fresh ? `Checking ${studio.studio} against StashDB (fingerprints, titles, studios)…` : 'Loading…' }));
      const p = await window.SRW.runOp('organize_plan', { studio_id: studio.studio_id, fresh });
      if (p.error) { planSlot.replaceChildren(el('p', { textContent: `Error: ${p.error}` })); return; }
      const checkedAt = p.checked_at ? new Date(`${p.checked_at.replace(' ', 'T')}Z`).getTime() : Date.now();
      if (studiosVerified) loadStudios(); // the list, its numbers and the badge from the stored plans (before the first Recount that would be the slow rough count)
      // Quick per-studio / per-year view (2026-09-29): the same plan, filtered by the scene's year.
      const years = [...new Set(['rename', 'move', 'conflict', 'needs_check'].flatMap((k) => (p[k] || []).map((x) => (x.date || '').slice(0, 4)).filter(Boolean)))].sort();
      let year = planYears[studio.studio_id] || '';
      if (year && !years.includes(year)) year = '';
      const byYear = (items) => (year ? (items || []).filter((x) => (x.date || '').startsWith(year)) : (items || []));
      const body = el('div');
      // The lists are tabs with their counts (v0.240.14), like the other pages; the chosen tab is remembered.
      const render = () => {
        const specs = [
          ['rename', 'Rename', byYear(p.rename), 'rename', 'In the same folder, fingerprints verified.'],
          ['move', 'Move', byYear(p.move), 'move', 'To another folder, fingerprints verified.'],
          ['conflict', 'Name conflict', byYear(p.conflict), 'conflict',
            'Not touched. The target name is already taken (usually two versions of one scene in a folder). Decide which file to keep.'],
          ['check', 'Check first', byYear(p.needs_check), 'check',
            'Not touched: the fingerprints don\'t match the tag -- the file doesn\'t match the scene it\'s tagged with, and a wrong tag must not end up in the file name. Use the Fingerprint check to fix the tag first.'],
          ['multi', 'Several files', p.multi_file || [], 'multi', 'Not touched: scenes with more than one file.'],
        ];
        const panes = specs.map(([key, label, items, kind, hint]) => ({ key, label: () => `${label} (${items.length})`, pane: group(label, items, kind, studio, hint) }));
        const first = specs.find((sp) => sp[2].length);
        body.replaceChildren(window.SRW.buildPaneTabs(panes, 'srw:organize-plan-tab', first && first[0]), ...panes.map((x) => x.pane));
      };
      const yearSelect = el('select', {
        className: 'srw-input', onChange: (e) => { year = e.target.value; planYears[studio.studio_id] = year; render(); },
      }, [el('option', { value: '', textContent: 'All years' }), ...years.map((y) => el('option', { value: y, textContent: y }))]);
      yearSelect.value = year;
      const nothing = !['rename', 'move', 'conflict', 'needs_check', 'multi_file'].some((k) => (p[k] || []).length);
      planSlot.replaceChildren(...[
        el('h4', { textContent: `${studio.studio} → folder "${p.studio}"` }),
        nothing ? el('p', { className: 'srw-hint', textContent: 'Nothing to organize: with the provider\'s title and date every file of this studio already sits where it belongs. '
          + 'The count in the list is made from the local title and date and does not know that.' }) : null,
        el('div', { className: 'srw-toolbar' }, [el('label', {}, ['Year: ', yearSelect]),
          el('span', { className: 'srw-hint', textContent: ' narrows the lists below and the "all" buttons to one release year' }),
          window.SRW.iconButton('button', 'faRotate', 'Reload', { title: 'Reload: ask StashDB about the fingerprints, titles and studios again (the plan shown was made at the time next to it)',
            onClick: () => showPlan(studio, false, true) }),
          el('span', { className: 'srw-hint', textContent: `checked ${new Date(checkedAt).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}` })]),
        body,
      ].filter(Boolean)); // (replaceChildren would turn a null into the text "null")
      render();
    }

    // The two tools are tabs (v0.240.8), like Movies & groups and Import folder: scenes by studio, and the film files against the movie templates.
    const scenesPane = el('div', {}, [
      el('p', {
        className: 'srw-hint',
        textContent: 'Brings the library folder scenes/ in line with the naming scheme, studio by studio: '
          + 'the scene\'s own studio in StashDB\'s spelling, then title and date. Only files whose fingerprints match '
          + 'their tag are offered. .funscript/.nfo with the same name are renamed along; if the file is the only video '
          + 'in its folder, folder.jpg etc. move with it and the empty folder is removed. Stash keeps every scene '
          + '(rating, history); each change is logged in History. Suggested order: renames first, then moves.',
      }),
      el('div', { className: 'srw-toolbar' }, [
        window.SRW.iconButton('button', 'faRotate', 'Load studios', { title: 'Load studios: read the list again', onClick: () => loadStudios() }),
        recountBtn,
        status,
        bulkStatus,
      ]),
      studioView.node,
    ]);
    try {
      const last = JSON.parse(window.localStorage.getItem(STUDIOS_KEY) || 'null');
      if (last && Array.isArray(last.studios)) { studios = last.studios; studiosVerified = Boolean(last.verified); showStudios(last.at); }
    } catch (e) { /* nothing remembered */ }
    // A Recount that is still running (the page was reloaded meanwhile) is picked up again.
    window.SRW.runOp('organize_recount_status').then((st) => { if (st && st.running) pollRecount(); }).catch(() => {});
    const section = el('div', { className: 'srw-settings-section' }, [
      el('h3', { textContent: 'Organize library: naming check' }),
      scenesPane,
    ]);
    return section;
  }

  // Five real frames cut from THIS file (shared: SRW.buildSceneFrames in core.js)
  const buildSceneFrames = (sceneId) => window.SRW.buildSceneFrames(sceneId);

  // Files registered at several provider scenes (v0.246.0, api/shared_fingerprint.py): the same fingerprint sits on more than one scene (a re-release of the
  // same footage), so "the tag is one of them" proves little. The list stays until the user has settled each scene (or a scan finds it fine).
  function buildSharedPane(countSpan) {
    const { el, confirmInline, notify } = window.SRW;
    const status = el('span', { className: 'srw-key-status' });
    const scanLine = el('p', { className: 'srw-hint' });
    const list = el('div');
    const STATES = [['open', 'To decide'], ['kept', 'Id kept'], ['retagged', 'Changed'], ['dismissed', 'Dismissed'], ['resolved', 'Settled by a scan']];
    const stateSelect = el('select', { title: 'Which scenes to show' }, STATES.map(([k, t]) => el('option', { value: k, textContent: t })));
    let showState = async () => {};
    const fmtMin = (sec) => (sec ? `${Math.round(sec / 60)} min` : 'no length');
    const fits = (a, b) => Boolean(a && b && Math.abs(a - b) / Math.max(a, b) <= 0.06);
    let rows = [];
    let counts = {};
    let view = null;
    let studioPair = '';
    let pageRows = [];
    const ticked = new Map();
    const selection = {
      has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
      items: () => [...ticked.values()], get size() { return ticked.size; },
    };
    const studiosOf = (c) => [...new Set(c.candidates.filter((x) => !x.near).map((x) => x.studio || '?'))].sort().join(' · ');
    const listed = () => (studioPair ? rows.filter((c) => studiosOf(c) === studioPair) : rows);
    // Only "Keep this id" for several rows: giving a file another scene stays one decision at a time.
    const bulk = window.SRW.buildBulkDismissBar({
      noDismiss: true, selection, keyOf: (c) => String(c.scene_id), pick: (c) => c, noun: 'scenes',
      getPage: () => pageRows, getTotal: () => listed().length, loadAll: async () => listed(),
      onDone: () => {}, redraw: () => view.reload(),
      extraActions: [{ label: (n) => `Keep this id ${n}`, icon: 'faCheck', title: 'Keep this id: the ticked scenes are not listed again', accepts: (c) => c.status === 'open',
        run: (chosen, btn) => confirmInline(btn, `Keep the current tag of ${chosen.length} scene(s)? They are not listed again.`, async () => {
          for (let i = 0; i < chosen.length; i += 1) {
            window.SRW.setBusy(status, ` confirming ${i + 1} / ${chosen.length}…`);
            const res = await window.SRW.runOp('organize_shared_keep', { scene_id: chosen[i].scene_id });
            if (res.error) { notify('Several matches', res.error, 'error'); break; }
          }
          status.textContent = '';
          ticked.clear();
          await load();
        }) }],
    });

    async function load() {
      const r = await window.SRW.runOp('organize_shared', { status: stateSelect.value });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      rows = r.rows || [];
      counts = r.counts || {};
      countSpan.textContent = counts.open ? `(${counts.open})` : '';
      [...stateSelect.options].forEach((o) => { o.textContent = `${STATES.find((x) => x[0] === o.value)[1]} (${counts[o.value] || 0})`; });
      const sc = r.scan || {};
      if (sc.running) window.SRW.setBusy(scanLine, `Scan running: ${sc.provider || ''} ${sc.done} / ${sc.total}, ${sc.found} to decide so far…`);
      else scanLine.textContent = r.scanned_at ? `Last scan: ${r.scanned_at} UTC${sc.error ? ` (error: ${sc.error})` : ''}.` : 'No scan yet: press "Scan the library" (a few minutes: every scene with a provider id is looked up once).';
      if (!view) {
        view = window.SRW.buildFilteredPagedList({
          filters: ['search'], perPage: 25, bulkBar: bulk.node,
          emptyText: 'Nothing to decide here.',
          extraFilters: {
            label: 'Status / studios',
            nodes: (apply) => {
              const count = new Map();
              rows.forEach((c) => count.set(studiosOf(c), (count.get(studiosOf(c)) || 0) + 1));
              const select = el('select', { title: 'The studios the file is registered at', onChange: (e) => { studioPair = e.target.value; apply(); } },
                [el('option', { value: '', textContent: 'all studios' }), ...[...count.entries()].sort((m, n) => n[1] - m[1]).map(([k, n]) => el('option', { value: k, textContent: `${k} (${n})` }))]);
              select.value = studioPair;
              return [stateSelect, select];
            },
            describe: (add) => {
              if (stateSelect.value !== 'open') add(STATES.find((x) => x[0] === stateSelect.value)[1], () => { stateSelect.value = 'open'; showState(); });
              if (studioPair) add(studioPair, () => { studioPair = ''; });
            },
            clear: () => { studioPair = ''; if (stateSelect.value !== 'open') { stateSelect.value = 'open'; showState(); } },
          },
          onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
          fetchPage: window.SRW.localPageFetcher(listed, { text: (c) => `${c.local_title} ${c.file_path} ${c.candidates.filter((x) => !x.near).map((x) => `${x.title} ${x.studio}`).join(' ')}` }),
          renderItems: (items) => { pageRows = items; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, items.map(buildRow)); },
        });
        list.appendChild(view.node);
        showState = async () => { ticked.clear(); studioPair = ''; await load(); view.setFilter({}); }; // the bar is built again: chip and counts
        stateSelect.addEventListener('change', () => showState());
      }
      view.reload();
      if (sc.running) setTimeout(() => { if (list.isConnected) load(); }, 4000);
    }

    const titleOf = (c) => c.local_title || c.file_path.split('/').pop();
    const decide = async (mode, c) => {
      const res = await window.SRW.runOp(mode, { scene_id: c.scene_id });
      if (res.error) { notify('Several matches', res.error, 'error'); return; }
      ticked.delete(String(c.scene_id));
      await load();
    };

    // "Compare": your file on the left, the scenes it is registered at as cards on the right.
    async function compare(c) {
      const dialog = openMatchDialog(`Several matches: ${titleOf(c)}`, c.how, 'Reading the scenes at the provider…');
      const r = await window.SRW.runOp('organize_shared_candidates', { scene_id: c.scene_id });
      if (r.error) { dialog.body.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${r.error}` })); return; }
      const mine = r.own || {};
      const right = dialog.show({ sceneId: c.scene_id, path: c.file_path, seconds: c.file_seconds,
        facts: [mine.studio, mine.date, fmtMin(c.file_seconds), (mine.performers || []).join(', ')].filter(Boolean).join(' · ') });
      const own = { minutes: c.file_seconds ? c.file_seconds / 60 : 0, date: mine.date, title: c.local_title, studio: mine.studio, file: c.file_path.split('/').pop() };
      const provider = c.provider || 'stashdb';
      const near = c.candidates.filter((x) => x.near);
      right.replaceChildren(...r.candidates.map((x) => {
        const isTag = x.id === c.tag_id;
        const take = c.status !== 'open' ? null : window.SRW.iconButton('button', 'faCheck', 'That’s it', { className: 'srw-btn srw-btn-sm srw-btn-primary',
          title: isTag ? 'Keep this id; the scene is not listed again'
            : 'Compare with your scene and choose what to take over; your scene is saved first.' });
        if (take && isTag) {
          take.addEventListener('click', () => confirmInline(take, `“${titleOf(c)}” keeps its id and is not listed again. Correct?`, async () => { dialog.modal.close(); await decide('organize_shared_keep', c); }));
        }
        else if (take) {
          take.addEventListener('click', () => window.SRW.takeOver({ dialog, args: { kind: 'shared', ref: c.scene_id, candidate_id: x.id }, label: 'Several matches', onSaved: () => load() }));
        }
        return matchCard({
          provider, url: window.SRW.sceneUrl(provider, x.id), image: x.image_url, title: x.title || x.id,
          studio: x.studio, date: x.date, minutes: x.seconds ? x.seconds / 60 : 0, cast: x.performers,
          verdicts: matchVerdicts({ minutes: x.seconds ? x.seconds / 60 : 0, date: x.date, title: x.title, studio: x.studio }, own),
          notes: isTag ? [el('span', { className: 'srw-unid-state srw-unid-held', textContent: 'your scene has this id' })] : [],
          actions: take ? [take] : [],
        });
      }), ...(c.status === 'open' ? [el('div', { className: 'srw-wf-options srw-wf-decide' }, [window.SRW.compareOption(
        el('button', { type: 'button', className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', onClick: async () => { dialog.modal.close(); await decide('organize_shared_dismiss', c); } }),
        'Leave it as it is and take it off the list')])] : []), ...(near.length ? [el('p', { className: 'srw-hint' }, [`Similar picture only, not counted: `,
        ...near.flatMap((x, i) => [i ? ', ' : '', el('a', { href: window.SRW.sceneUrl(provider, x.id), target: '_blank', rel: 'noopener noreferrer', textContent: x.title || x.id })])])] : []));
    }

    function buildRow(c) {
      const open = c.status === 'open';
      return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
        open ? bulk.checkbox(c) : null,
        el('a', { className: 'srw-release-title', href: `/scenes/${c.scene_id}`, target: '_blank', rel: 'noopener noreferrer', title: c.file_path, textContent: titleOf(c) }),
        el('span', { className: 'srw-release-date', textContent: `${fmtMin(c.file_seconds)} · ${studiosOf(c)}` }),
        el('span', { className: 'srw-release-date', textContent: c.how }),
        window.SRW.iconButton('button', 'faCodeCompare', 'Compare and decide', { className: 'srw-btn srw-btn-sm srw-btn-primary', onClick: () => compare(c) }),
        window.SRW.buildStashLink('scene', c.scene_id, 'Play in Stash'),
        open ? window.SRW.iconButton('button', 'faCheck', 'Keep this id', { className: 'srw-btn srw-btn-sm', title: 'Keep this id: the scene is not listed again', onClick: () => decide('organize_shared_keep', c) }) : null,
        open ? el('button', { type: 'button', className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', title: 'Leave it as it is and take it off the list', onClick: () => decide('organize_shared_dismiss', c) }) : null,
      ].filter(Boolean)), {});
    }

    const scanBtn = window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Scan the library', {
      title: 'Scan the library: looks up every scene with a provider id and lists those whose file is registered at several provider scenes and where the length cannot confirm the tag. Changes nothing.',
      onClick: async () => { const r = await window.SRW.runOp('organize_shared_scan'); if (r.error) { notify('Scan', r.error, 'error'); return; } load(); } });
    const safeBtn = window.SRW.iconButton('button', 'faCheckDouble', 'Confirm the harmless ones', {
      title: 'Confirm the harmless ones: marks "Keep this id" for every scene where the length fits the tag, all other scenes the file is registered at belong to the SAME studio, the file already sits in that studio\'s folder and the scene carries the tag\'s title',
      onClick: async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        const dry = await window.SRW.runOp('organize_shared_keep_safe', { dry: true });
        btn.disabled = false;
        if (dry.error) { notify('Several matches', dry.error, 'error'); return; }
        if (!dry.count) { notify('Several matches', 'No scene qualifies as harmless.', 'info'); return; }
        confirmInline(btn, `Confirm the tag of ${dry.count} scene(s)? Their file is registered at other scenes of the same studio only, the length fits the tag, the folder is right and the title is the tag's.`, async () => {
          const r = await window.SRW.runOp('organize_shared_keep_safe', {});
          if (r.error) { notify('Several matches', r.error, 'error'); return; }
          notify('Several matches', `${r.count} scene(s) confirmed.`, 'success');
          await load();
        });
      } });
    const pane = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: 'Fingerprints are crowd-sourced: when the same footage was released twice (another site re-sold it), the same fingerprint sits on two or more provider scenes. '
        + 'Then "the tag is one of the matches" proves little, and a file can be filed under the wrong studio. Here are the scenes where the length of the file does not settle it. '
        + 'Pick the right scene, keep the id, or dismiss. A scene stays here until you have decided or a scan finds it fine.' }),
      el('div', { className: 'srw-toolbar' }, [scanBtn, safeBtn,
        window.SRW.iconButton('button', 'faLink', 'Coupled studios', { title: 'Coupled studios: the same video at two studios is not "missing" at the second one', onClick: openCouplingDialog }),
        status]),
      scanLine,
      list,
    ]);
    pane.srwReload = () => load();
    load();
    return pane;
  }

  // Coupled studios (v0.321.0, api/studio_coupling.py): the same video sold by two studios is not "missing" at the second one.
  function openCouplingDialog() {
    const { el, notify, confirmInline } = window.SRW;
    const body = el('div', {}, [busyNote('p', 'Reading the studios…')]);
    let open = true;
    window.SRW.openModal('Coupled studios', body, { size: 'modal-xl srw-modal-wide', onClose: () => { open = false; } });
    let data = { studios: [], links: [], groups: [], matches: [], check: {} };
    const status = el('span', { className: 'srw-key-status' });
    const linkList = el('ul', { className: 'srw-release-list' });
    const groupLine = el('p', { className: 'srw-hint' });
    const pick = (label) => el('select', { className: 'srw-filter-select', title: label });
    const first = pick('A studio');
    const second = pick('The studio that sells the same videos');
    let view = null;
    let studios = '';
    let proof = '';
    let barSig = '';
    let pageRows = [];
    const PROOF = { fingerprint: 'same fingerprint and length', 'title and performers': 'same title and performers' };
    const pairOf = (m) => `${m.studio || '?'} ← ${m.via || '?'}`;
    const listed = () => data.matches.filter((m) => (!studios || pairOf(m) === studios) && (!proof || m.how === proof));
    const ticked = new Map();
    const selection = {
      has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
      items: () => [...ticked.values()], get size() { return ticked.size; },
    };
    const bulk = window.SRW.buildBulkDismissBar({
      noDismiss: true, selection, keyOf: (m) => String(m.scene_id), pick: (m) => m, noun: 'entries',
      getPage: () => pageRows, getTotal: () => listed().length, loadAll: async () => listed(),
      onDone: () => {}, redraw: () => view.reload(),
      extraActions: [{ label: (n) => `Not the same ${n}`, icon: 'faBan', title: 'Not the same video: count the ticked entries as missing again',
        run: (chosen, btn) => confirmInline(btn, `Count ${chosen.length} entr(ies) as missing again?`, async () => {
          for (let i = 0; i < chosen.length; i += 1) {
            window.SRW.setBusy(status, ` ${i + 1} / ${chosen.length}…`);
            if (!await send('coupling_refuse', { scene_id: chosen[i].scene_id })) break;
          }
          ticked.clear();
          await load();
        }) }],
    });

    async function send(mode, args) {
      const r = await window.SRW.runOp(mode, args);
      if (r.error) { notify('Coupled studios', r.error, 'error'); return false; }
      return true;
    }
    function show() {
      [first, second].forEach((select) => {
        const chosen = select.value;
        select.replaceChildren(el('option', { value: '', textContent: select.title }), ...data.studios.map((s) => el('option', { value: s.id, textContent: s.name })));
        select.value = chosen;
      });
      linkList.replaceChildren(...data.links.map((l) => el('li', { className: 'srw-release-item' }, [
        el('span', { textContent: `${l.a_name} ↔ ${l.b_name}` }),
        window.SRW.iconButton('button', 'faXmark', 'Uncouple', { className: 'srw-btn srw-btn-sm', title: 'Uncouple: the two studios count on their own again (after the next check)',
          onClick: async () => { if (await send('coupling_unlink', { a_id: l.a_id, b_id: l.b_id })) await load(); } }),
      ])));
      const named = data.groups.filter((g) => g.length > 1);
      groupLine.textContent = `${named.length} group(s) with scenes are coupled`
        + (named.length ? `, for example ${named.slice(0, 3).map((g) => g.slice(0, 4).join(' + ') + (g.length > 4 ? ' + …' : '')).join('; ')}.` : '.');
      const c = data.check || {};
      if (c.running) window.SRW.setRunning(status, `checking: ${c.done} / ${c.total || '?'} scenes…`, c.done);
      else status.textContent = c.error ? ` error: ${c.error}` : data.checked_at ? ` ${data.matches.length} entr(ies) found, checked ${data.checked_at} UTC` : ' not checked yet';
      const left = new Set(data.matches.map((m) => String(m.scene_id)));
      [...ticked.keys()].forEach((k) => { if (!left.has(k)) ticked.delete(k); });
      // the studio choices are part of the bar: built again only when they changed
      const sig = [...new Set(data.matches.map(pairOf))].sort().join('|');
      if (sig !== barSig) { barSig = sig; view.setFilter({}); } else view.reload();
    }
    async function load() {
      const r = await window.SRW.runOp('coupling_overview');
      if (!open) return;
      if (r.error) { body.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${r.error}` })); return; }
      data = r;
      show();
      if (r.check && r.check.running) window.setTimeout(load, 3000);
    }
    const row = (m) => window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
      bulk.checkbox(m),
      el('a', { className: 'srw-release-title', href: window.SRW.sceneUrl('stashdb', m.scene_id), target: '_blank', rel: 'noopener noreferrer', title: 'Open the entry at StashDB (new tab)', textContent: m.title || m.scene_id }),
      el('span', { className: 'srw-release-date', textContent: `listed at ${m.studio || '?'} · in your library under ${m.via || '?'}` }),
      el('span', { className: 'srw-release-date', textContent: PROOF[m.how] || m.how }),
      window.SRW.buildStashLink('scene', m.local_id, 'Play in Stash'),
      window.SRW.iconButton('button', 'faBan', 'Not the same', { className: 'srw-btn srw-btn-sm', title: 'Not the same video: count it as missing again and do not match it any more',
        onClick: (e) => confirmInline(e.currentTarget, `Count "${m.title || m.scene_id}" as missing again?`, async () => { if (await send('coupling_refuse', { scene_id: m.scene_id })) await load(); }) }),
    ]), {});
    view = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 25, showFilterBarFrom: 0, emptyText: 'Nothing found yet.', bulkBar: bulk.node,
      extraFilters: {
        label: 'Studios / proof',
        nodes: (apply) => {
          const count = new Map();
          data.matches.forEach((m) => count.set(pairOf(m), (count.get(pairOf(m)) || 0) + 1));
          const pairSelect = el('select', { title: 'Listed at ← in your library under', onChange: (e) => { studios = e.target.value; ticked.clear(); apply(); } },
            [el('option', { value: '', textContent: 'all studios' }), ...[...count.entries()].sort((a, b) => b[1] - a[1]).map(([k, n]) => el('option', { value: k, textContent: `${k} (${n})` }))]);
          pairSelect.value = studios;
          const proofSelect = el('select', { title: 'How the entry was matched', onChange: (e) => { proof = e.target.value; ticked.clear(); apply(); } },
            [el('option', { value: '', textContent: 'any proof' }), ...Object.entries(PROOF).map(([k, t]) => el('option', { value: k, textContent: `${t} (${data.matches.filter((m) => m.how === k).length})` }))]);
          proofSelect.value = proof;
          return [pairSelect, proofSelect];
        },
        describe: (add) => {
          if (studios) add(studios, () => { studios = ''; ticked.clear(); });
          if (proof) add(PROOF[proof], () => { proof = ''; ticked.clear(); });
        },
        clear: () => { studios = ''; proof = ''; ticked.clear(); },
      },
      onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
      fetchPage: window.SRW.localPageFetcher(listed, { text: (m) => `${m.title || ''} ${m.studio || ''} ${m.via || ''}` }),
      renderItems: (items) => { pageRows = items; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, items.map(row)); },
    });
    const coupleBtn = window.SRW.iconButton('button', 'faLink', 'Couple', { title: 'Couple the two studios', onClick: async () => {
      if (!first.value || !second.value) { notify('Coupled studios', 'Pick two studios.', 'info'); return; }
      const name = (select) => select.options[select.selectedIndex].textContent;
      if (await send('coupling_link', { a_id: first.value, a_name: name(first), b_id: second.value, b_name: name(second) })) { first.value = ''; second.value = ''; await load(); }
    } });
    const checkBtn = window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Check now', {
      title: 'Check now: looks up the fingerprints of the coupled studios\' scenes (a few minutes, in the background; also runs once a day). Nothing in Stash changes.',
      onClick: async () => { if (await send('coupling_check')) await load(); } });
    load().then(() => {
      if (!open || !view) return;
      body.replaceChildren(
        el('p', { className: 'srw-hint', textContent: 'A studio and its sub-studios in Stash are coupled already; couple others here (a label that sells the same videos). '
          + 'An entry at the second studio counts as "in your library" when it shares a fingerprint with your file and the length fits, or has the same title and performers. '
          + 'The title alone is not enough. Nothing in Stash changes.' }),
        el('div', { className: 'srw-toolbar' }, [first, second, coupleBtn]),
        linkList, groupLine,
        el('div', { className: 'srw-toolbar' }, [checkBtn, status]),
        view.node,
      );
      view.reset();
    });
  }

  // Existing films against the movie templates (v0.202.0, api/library_organize.py movies_plan): the film files in the movie folders that do not
  // sit where Settings > Import & Naming > Movies/Groups would put them. Rename / move per row or all at once; every row can be played first.
  function buildOrganizeMoviesSection() {
    const { el, confirmInline } = window.SRW;
    const status = el('span', { className: 'srw-key-status' });
    const slot = el('div');
    const short = (p) => p.replace(/^\/data\//, '');

    function itemRow(x, kind) {
      const rowStatus = el('span', { className: 'srw-key-status' });
      const parts = [
        el('a', { className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.title }),
        x.diff ? el('span', { className: 'srw-history-category', textContent: x.diff }) : null,
        el('div', { className: 'srw-review-box' }, [
          el('span', { className: 'srw-history-message', textContent: x.new_path ? `${short(x.path)}\n→ ${short(x.new_path)}` : short(x.path) }),
        ]),
        window.SRW.buildStashLink('scene', x.scene_id),
      ];
      if (kind === 'rename' || kind === 'move') {
        parts.push(window.SRW.iconButton('button', kind === 'rename' ? 'faPen' : 'faFolderOpen', kind === 'rename' ? 'Rename' : 'Move', {
          className: 'srw-btn srw-btn-sm',
          onClick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true; window.SRW.setBusy(rowStatus, ' working…');
            const r = await window.SRW.runOp('organize_movies_apply', { file_ids: [x.file_id], kinds: [kind] });
            const failed = (r.failed || [])[0];
            rowStatus.textContent = r.error ? ` error: ${r.error}` : failed ? ` failed: ${failed.reason}` : ' done';
            if (!r.error && !failed) check(true); else btn.disabled = false;
          },
        }), rowStatus);
      } else {
        parts.push(el('span', { className: 'srw-release-date', textContent: x.reason || x.check || '' }), rowStatus);
      }
      return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, parts), {});
    }

    // One list of the check: the pane of a tab (v0.240.14; it was a fold-away panel).
    function group(label, items, kind, hint) {
      const g = el('div', { className: 'srw-tab-pane-body' });
      if (hint) g.appendChild(el('p', { className: 'srw-hint', textContent: hint }));
      if ((kind === 'rename' || kind === 'move') && items.length) {
        // "All at once" works one KIND of difference at a time (year, capitals, title, ...): the kinds differ a lot in how safe a bulk change is.
        const counts = {};
        items.forEach((x) => { counts[x.diff || 'other'] = (counts[x.diff || 'other'] || 0) + 1; });
        const kindSelect = el('select', {}, [
          el('option', { value: '', textContent: 'Apply all of one kind…' }),
          ...Object.keys(counts).sort().map((k) => el('option', { value: k, textContent: `${k} (${counts[k]})` })),
        ]);
        const bulkStatus = el('span', { className: 'srw-key-status' });
        const verb = kind === 'rename' ? 'Rename' : 'Move';
        const bulkBtn = window.SRW.iconButton('button', kind === 'rename' ? 'faPen' : 'faFolderOpen', `${verb} all of the chosen kind`, { className: 'srw-btn srw-btn-primary' });
        bulkBtn.disabled = true;
        kindSelect.addEventListener('change', () => {
          bulkBtn.disabled = !kindSelect.value;
          bulkBtn.title = kindSelect.value ? `${verb} all ${counts[kindSelect.value]} (${kindSelect.value})` : `${verb} all of the chosen kind`;
          bulkBtn.setAttribute('aria-label', bulkBtn.title);
        });
        bulkBtn.addEventListener('click', () => confirmInline(bulkBtn, `${verb} ${counts[kindSelect.value]} film file(s) (${kindSelect.value})? Stash keeps each scene and group.`, async () => {
          const chosen = items.filter((x) => (x.diff || 'other') === kindSelect.value);
          window.SRW.setBusy(bulkStatus, ' working -- the folders are rescanned afterwards, this can take a while…');
          const r = await window.SRW.runOp('organize_movies_apply', { file_ids: chosen.map((x) => x.file_id), kinds: [kind] });
          bulkStatus.textContent = r.error ? ` error: ${r.error}` : ` done ${(r.done || []).length}, failed ${(r.failed || []).length} (details in History)`;
          check(true);
        }));
        g.appendChild(el('div', { className: 'srw-toolbar' }, [kindSelect, bulkBtn, bulkStatus]));
      }
      const view = window.SRW.buildFilteredPagedList({
        filters: ['search'], perPage: 50, emptyText: 'None.',
        fetchPage: window.SRW.localPageFetcher(() => items, { text: (x) => `${x.title || ''} ${x.path || ''}` }),
        renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((x) => (kind === 'multi'
          ? window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
            el('a', { className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.title }),
            el('div', { className: 'srw-review-box' }, [el('span', { className: 'srw-history-message', textContent: x.paths.map(short).join('\n') })]),
            window.SRW.buildStashLink('scene', x.scene_id),
          ]), {})
          : itemRow(x, kind)))),
      });
      g.appendChild(view.node);
      view.reset();
      return g;
    }

    // The files of the check open in a modal (v0.240.11); the page keeps the counts and a "Details…" button to open it again.
    const detailSlot = el('div');
    let detailModal = null;
    let lastPlan = null;
    function renderDetails() {
      const p = lastPlan;
      if (!p) return;
      const specs = [
        ['rename', 'Rename', p.rename || [], 'rename', 'In the same folder.'],
        ['move', 'Move', p.move || [], 'move', 'To another folder.'],
        ['conflict', 'Name conflict', p.conflict || [], 'conflict', 'Not touched. The target name is already taken, or two files want the same name. Decide which file to keep.'],
        ['check', 'Check first', p.needs_check || [], 'check',
          'Not touched. A film of several scenes where a scene has no scene number in its group, or a scene in several groups. Fix it in Stash (Group > scene number), then check again.'],
        ['multi', 'Several files', p.multi_file || [], 'multi', 'Not touched: scenes with more than one file.'],
      ];
      const panes = specs.map(([key, label, items, kind, hint]) => ({ key, label: () => `${label} (${items.length})`, pane: group(label, items, kind, hint) }));
      const first = specs.find((sp) => sp[2].length);
      detailSlot.replaceChildren(window.SRW.buildPaneTabs(panes, 'srw:organize-films-tab', first && first[0]), ...panes.map((x) => x.pane));
    }
    function openDetails() {
      if (!lastPlan) return;
      if (!detailModal) {
        detailModal = window.SRW.openModal('Naming check: films', detailSlot, { size: 'modal-xl srw-modal-wide', onClose: () => { detailModal = null; detailSlot.replaceChildren(); } });
      }
      renderDetails();
    }

    async function check(keep) {
      if (!keep) slot.replaceChildren(busyNote('p', 'Checking the film files…'));
      status.textContent = '';
      const p = await window.SRW.runOp('organize_movies_plan');
      if (p.error) { slot.replaceChildren(el('p', { textContent: `Error: ${p.error}` })); return; }
      const at = Date.now();
      try { window.localStorage.setItem(FILMS_KEY, JSON.stringify({ plan: p, at })); } catch (e) { /* too big or blocked: not remembered */ }
      showSummary(p, at);
      if (detailModal) renderDetails(); // after a rename / move the open list is refreshed
      else if (!keep) openDetails();
    }

    // The last check is kept in the browser (v0.240.12): the page shows it when it is opened again; "Check films" makes a new one.
    const FILMS_KEY = 'srw:organize-films';
    function showSummary(p, at) {
      lastPlan = p;
      const differing = ['rename', 'move', 'conflict', 'needs_check'].reduce((n, k) => n + (p[k] || []).length, 0);
      const counts = [['rename', 'rename'], ['move', 'move'], ['conflict', 'name conflict'], ['needs_check', 'to check first'], ['multi_file', 'with several files']]
        .map(([k, label]) => `${(p[k] || []).length} ${label}`).join(' · ');
      slot.replaceChildren(
        el('p', { className: 'srw-hint', textContent: `${p.in_place || 0} film file(s) already sit where the templates put them; ${differing} differ (${counts}); checked ${new Date(at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}.` }),
        el('div', { className: 'srw-toolbar' }, [window.SRW.iconButton('button', 'faList', 'Details…', { className: 'srw-btn srw-btn-primary',
          title: 'Details: show which files would be renamed / moved, and rename or move them', onClick: openDetails })]),
      );
    }
    try {
      const last = JSON.parse(window.localStorage.getItem(FILMS_KEY) || 'null');
      if (last && last.plan) showSummary(last.plan, last.at);
    } catch (e) { /* nothing remembered */ }

    return el('div', { className: 'srw-settings-section' }, [
      el('p', {
        className: 'srw-hint',
        textContent: 'Checks every film file in the movie folders (Movies/, movies/ and the first folder of the movie template) against Settings > Import & Naming > '
          + 'Movies/Groups: title and year come from the Stash group, the part number from the scene number. Rename / move per file, or all files of one kind of difference at once (year, capitals, title, file name ...); Stash keeps the '
          + 'scenes and groups, same-name .nfo/.srt files go along, and a genre folder (e.g. Movies/Anal/) is left when it still holds other files. Nothing changes until you click.',
      }),
      el('div', { className: 'srw-toolbar' }, [
        window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Check films', { className: 'srw-btn',
          title: 'Check films: compare every film file with the movie templates. Nothing changes.', onClick: () => check(false) }),
        status,
      ]),
      slot,
    ]);
  }

  // ==================== Import folder (2026-09-29, api/library_import.py) ====================
  function buildImportSection() {
    const { el, confirmInline } = window.SRW;
    const status = el('span', { className: 'srw-key-status' });
    const sourcesSlot = el('div');
    const resultSlot = el('div');
    const short = (p) => p.replace(/^\/data\//, '');
    const order = (node, place) => { if (node) node.dataset.srwOrder = place; return node; }; // a row button's place in the button column
    const picks = {}; // scene_id -> {provider, provider_id} confirmed from the name suggestions
    let sideBySide = null; // the compare dialog, made on first use

    async function loadSources() {
      window.SRW.setBusy(status, ' loading…');
      const r = await window.SRW.runOp('import_sources');
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      status.textContent = '';
      // "Refresh" also checks the analysis on screen: a changed folder (Organized, a move, a new Group) means it is made again (v0.228.4)
      const src = shown && (r.sources || []).find((x) => x.root === shown.root);
      if (shown && !src) { resultSlot.replaceChildren(); shown = null; }
      else if (src && src.signature && src.signature !== shown.signature && !analysing) markStale();
      restoreAnalysis(r.sources || []);
      sourcesSlot.replaceChildren(el('ul', { className: 'srw-release-list' }, (r.sources || []).map((s) => { const choice = folderChoice(s); return foldActions(el('li', { className: 'srw-release-item' }, [
        el('strong', { textContent: s.root }),
        el('span', { className: 'srw-release-date', textContent: s.exists ? `${s.scenes} scene(s) in Stash · ${s.with_id} already identified` : 'folder not found' }),
        choice ? choice.text : null,
        choice ? choice.button : null,
        s.exists ? window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Analyse', { className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Analyse: what is each file in the chosen folders (nothing is changed)', onClick: () => analyse(s.root) }) : null,
        s.exists && s.saved_at ? window.SRW.iconButton('button', 'faClockRotateLeft', 'Show last analysis', {
          hidden: shown && shown.root === s.root ? true : undefined, 'data-srw-last': s.root, // gone while that analysis is on screen
          className: 'srw-btn srw-btn-sm',
          title: `Show the last analysis (${new Date(s.saved_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}); it is kept, nothing is analysed again`,
          onClick: async () => { resultSlot.replaceChildren(); shown = null; if (await showSaved(s.root, s.signature)) loadSources(); },
        }) : null,
        s.exists ? window.SRW.iconButton('button', 'faFlagCheckered', 'Finish source', {
          className: 'srw-btn srw-btn-sm', title: 'Finish source: checks what is left, then takes the folder out of Stash (asks first)', onClick: () => finishSource(s.root) }) : null,
        window.SRW.iconButton('button', 'faXmark', 'Remove from list', {
          className: 'srw-btn srw-btn-sm',
          title: 'Remove from list: only takes the folder off this list; Stash\'s libraries and the files stay as they are',
          onClick: async (e) => {
            const rm = await window.SRW.runOp('import_remove', { root: s.root });
            if (rm.error || rm.removed === false) { status.textContent = ` error: ${rm.error || 'not removed'}`; return; }
            resultSlot.replaceChildren();
            forgetAnalysis(s.root);
            loadSources();
          },
        }),
      ])); })));
      if (!(r.sources || []).length) sourcesSlot.appendChild(el('p', { className: 'srw-hint', textContent: 'No source folder yet. "Add folder" picks one.' }));
    }

    // The buttons of a source row in one box; on a narrow screen all but "Analyse" go into "⋯".
    function foldActions(li) {
      const box = el('div', { className: 'srw-rr-actions' }, [...li.children].filter((c) => c.tagName === 'BUTTON'));
      box.appendChild(window.SRW.moreButton(box));
      li.classList.add('srw-source-row');
      li.append(el('div', { className: 'srw-source-info' }, [...li.children]), box);
      return li;
    }

    // Which folders "Analyse" takes: the shared folder tree over the source's subfolders, in a window; the choice is kept in this browser.
    const chosenFolders = {}; // root -> () => [] everything, a list, or null (nothing ticked)
    const openNodes = new Set(); // the opened folders, kept while the page is open
    function folderChoice(s) {
      const folders = s.folders || [];
      delete chosenFolders[s.root];
      if (folders.length < 2) return null;
      const tree = buildFolderTree({ folders, rootLabel: s.root, storageKey: `srw:import-folders:${s.root}`, openKeys: openNodes, keyPrefix: `${s.root}\n` });
      chosenFolders[s.root] = tree.getSelection;
      return buildFolderChoice(tree, { title: 'Folders to analyse', subtitle: s.root, action: { label: 'Analyse', icon: 'faMagnifyingGlass', run: () => analyse(s.root) } });
    }

    // Add folder (v0.226.0): pick a folder in the shared tree (also one Stash does not know yet), dry run, then add.
    function openAddFolder() {
      let modal = null;
      const checkSlot = el('div');
      let asked = 0;

      async function check(path) {
        const mine = asked += 1;
        checkSlot.replaceChildren(busyNote('span', 'Checking…'));
        const r = await window.SRW.runOp('import_add_check', { path });
        if (mine !== asked) return; // another folder was picked meanwhile
        if (r.error) { checkSlot.replaceChildren(el('p', { textContent: `Error: ${r.error}` })); return; }
        const addStatus = el('span', { className: 'srw-key-status' });
        checkSlot.replaceChildren(el('div', {}, [
          el('p', {
            className: 'srw-hint',
            textContent: `${r.path}: ${r.videos} video file(s). ` + (r.can_add
              ? (r.will_add_library ? 'Stash gets this folder as a library path (the old list is saved first) and scans it.'
                : `Stash already scans it (library ${r.covered_by}); only a scan of this folder is started.`)
              : ''),
          }),
          (r.problems || []).length ? el('ul', {}, r.problems.map((p) => el('li', { textContent: p }))) : null,
          r.can_add ? el('div', { className: 'srw-toolbar' }, [
            window.SRW.iconButton('button', ['faFolder', 'faCheck'], 'Add as import source', {
              className: 'srw-btn srw-btn-primary',
              onClick: (e) => confirmInline(e.currentTarget, `Add ${r.path} as an import source${r.will_add_library ? ' and as a Stash library path' : ''}, then scan it?`, async () => {
                window.SRW.setBusy(addStatus, ' working…');
                const f = await window.SRW.runOp('import_add', { path: r.path });
                if (f.error || !f.done) { addStatus.textContent = ` not done: ${f.error || (f.problems || []).join('; ')}`; return; }
                modal.close();
                status.textContent = ' added -- Stash is scanning it; "Reload" shows the scenes as they appear';
                loadSources();
              }),
            }),
            addStatus,
          ]) : null,
        ].filter(Boolean)));
      }

      // the check's answer stands above the tree: below a long tree it would be out of sight
      modal = window.SRW.openModal('Add import folder', el('div', {}, [el('div', { className: 'srw-hint', textContent: 'Pick the folder (as Stash sees it); it is checked first, nothing is changed yet.' }),
        checkSlot, buildFolderTree({ single: true, onPick: check }).el]), { size: 'modal-lg' });
    }

    async function finishSource(root) {
      resultSlot.replaceChildren(busyNote('p', `Checking ${root}…`));
      const r = await window.SRW.runOp('import_finish_check', { root });
      if (r.error) { resultSlot.replaceChildren(el('p', { textContent: `Error: ${r.error}` })); return; }
      const doneStatus = el('span', { className: 'srw-key-status' });
      const rest = [...(r.videos || []), ...(r.unknown || [])].slice(0, 15);
      resultSlot.replaceChildren(el('div', {}, [
        el('h4', { textContent: `Finish ${root}` }),
        el('p', {
          className: 'srw-hint',
          textContent: `${(r.videos || []).length} video(s), ${(r.junk || []).length} junk file(s) (recycle bin), ${(r.unknown || []).length} other file(s), `
            + `${r.stash_scenes || 0} scene(s) still listed in Stash below it.`,
        }),
        (r.problems || []).length ? el('ul', {}, r.problems.map((p) => el('li', { textContent: p }))) : null,
        rest.length ? el('pre', { className: 'srw-maintenance-file-path', textContent: rest.join('\n') }) : null,
        r.can_finish ? el('div', { className: 'srw-toolbar' }, [
          el('button', {
            className: 'srw-btn srw-btn-danger', textContent: 'Finish: remove from Stash, folder to the recycle bin',
            onClick: (e) => confirmInline(e.currentTarget,
              `Remove ${root} from Stash's libraries and move the empty folder to the recycle bin (deleted after 7 days)?`, async () => {
                window.SRW.setBusy(doneStatus, ' working…');
                const f = await window.SRW.runOp('import_finish', { root });
                doneStatus.textContent = f.error ? ` error: ${f.error}` : f.done ? ' done -- the folder is in the recycle bin, the old library list is saved' : ` not done: ${(f.problems || []).join('; ')}`;
                if (f.done) { forgetAnalysis(root); resultSlot.replaceChildren(); loadSources(); }
              }),
          }),
          doneStatus,
        ]) : el('p', { className: 'srw-hint', textContent: 'Not possible yet -- fix the points above first.' }),
      ]));
    }

    async function analyse(root) {
      // It takes minutes (measured: 4:44 for about 100 files): a spinner and the running time show that it is working (v0.266.5).
      const text = el('span');
      const clock = el('strong');
      const chosen = chosenFolders[root] ? chosenFolders[root]() : [];
      if (!chosen) { status.textContent = ' tick at least one folder, or choose “All folders”'; return; }
      const folders = chosen.length ? chosen : null;
      status.textContent = '';
      window.SRW.setBusy(text, `Analysing ${folders ? `${folders.length} folder(s) of ` : ''}${root} (fingerprint lookups at StashDB and ThePornDB, about 5 minutes for 100 files)`);
      const busy = el('p', { className: 'srw-hint' }, [text, ' ', clock]);
      const started = Date.now();
      const tick = () => {
        const sec = Math.floor((Date.now() - started) / 1000);
        clock.textContent = `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
      };
      tick();
      resultSlot.replaceChildren(busy);
      const timer = window.setInterval(tick, 1000);
      analysing = true;
      let r;
      try { await window.SRW.loadMetadataProviderUrls(); r = await window.SRW.runOp('import_analyse', { root, folders }); } finally { analysing = false; window.clearInterval(timer); busy.remove(); }
      if (r.error) { resultSlot.replaceChildren(el('p', { textContent: `Error: ${r.error}` })); return; }
      const at = r.saved_at || Date.now(); // the sidecar has kept this result already
      showOthers = false;
      try { window.localStorage.setItem(SHOWN_KEY, root); } catch (e) { /* ignore */ }
      renderAnalysis(root, r, at);
      loadSources(); // the buttons: "Show last analysis" for the folder that is not on screen now
    }

    // The analysis of each source folder is kept in the sidecar's database (v0.270.5; before: one slot in this browser that every other folder
    // overwrote) and shown again when the page is opened; "Analyse" makes a new one. Which folder was shown last is remembered in the browser.
    const LAST_KEY = 'srw:import-last-analysis'; // the old browser slot, taken over once
    const SHOWN_KEY = 'srw:import-shown-root';
    let saveTimer = null;
    function rememberAnalysis(root, r, at) {
      try { window.localStorage.setItem(SHOWN_KEY, root); window.localStorage.removeItem(LAST_KEY); } catch (e) { /* ignore */ }
      window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(() => { window.SRW.runOp('import_saved_put', { root, r, at }); }, 600); // after a burst of clicks, once
    }
    function forgetAnalysis(root) {
      window.SRW.runOp('import_saved_forget', { root });
    }
    // shows the kept analysis of one source (a stale one is marked, nothing is analysed)
    async function showSaved(root, signature) {
      window.SRW.setBusy(status, ' loading the kept analysis…');
      let res;
      try { res = await window.SRW.runOp('import_saved', { root }); } catch (e) { res = { error: e.message }; }
      status.textContent = res.error ? ` the kept analysis could not be read: ${res.error}` : '';
      const kept = res && res.saved;
      if (!res.error && (!kept || !kept.r)) status.textContent = ' nothing kept for this folder';
      if (!kept || !kept.r || resultSlot.childNodes.length) return false;
      await window.SRW.loadMetadataProviderUrls();
      renderAnalysis(root, kept.r, kept.at, res.removed ? `${res.removed} row(s) that are done (imported, moved, deleted or sent to Review) left the kept list.` : null);
      if (signature && kept.r.signature !== signature) markStale();
      try { window.localStorage.setItem(SHOWN_KEY, root); } catch (e) { /* ignore */ }
      return true;
    }
    async function restoreAnalysis(sources) {
      try {
        if (resultSlot.childNodes.length) return;
        const withSaved = sources.filter((x) => x.exists && x.saved_at);
        const last = window.localStorage.getItem(SHOWN_KEY);
        const pick = withSaved.find((x) => x.root === last) || withSaved.sort((m, n) => n.saved_at - m.saved_at)[0];
        if (pick) { await showSaved(pick.root, pick.signature); return; }
        // taken over once: the analysis the old versions kept in this browser
        const old = JSON.parse(window.localStorage.getItem(LAST_KEY) || 'null');
        const src = old && old.r && sources.find((x) => x.root === old.root && x.exists);
        if (!src || resultSlot.childNodes.length) return;
        await window.SRW.loadMetadataProviderUrls();
        renderAnalysis(old.root, old.r, old.at);
        if (src.signature && old.r.signature !== src.signature) markStale();
        rememberAnalysis(old.root, old.r, old.at);
      } catch (e) { /* ignore */ }
    }

    let shown = null; // {root, signature, r, at, stale, hint} of the analysis on screen
    let analysing = false;
    let showOthers = false;
    const analysedAt = (at) => `Analysed ${new Date(at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}`;
    function markStale() {
      if (!shown) return;
      shown.stale = true;
      shown.hint.textContent = `${analysedAt(shown.at)}. The folder has changed since then, so this list can be out of date: "Analyse" on the folder makes a new one (an import checks each file again in any case).`;
    }

    // After an import only the imported rows leave the list; nothing is analysed again (v0.266.8).
    async function afterImport(root, res, doneNote) {
      // a file that left the folder otherwise (an old list) goes too (v0.268.0)
      const gone = (res.failed || []).filter((i) => i.reason === 'not in this folder any more');
      const ids = new Set([...(res.done || []), ...gone].map((i) => String(i.scene_id)));
      if (!ids.size || !shown || shown.root !== root) return;
      const { r, at, stale } = shown;
      r.items = r.items.filter((i) => !ids.has(String(i.scene_id)));
      // what was just sent to Review moves to the "In Review" tab; what left from there is gone
      const sent = (res.done || []).filter((i) => i.in_review && i.kind !== 'waiting')
        .map((i) => ({ ...i, kind: 'waiting', how: 'tagged “Review: Identify Scene”', new_path: null }));
      r.waiting = (r.waiting || []).filter((i) => !ids.has(String(i.scene_id))).concat(sent);
      r.counts = r.items.reduce((c, i) => ({ ...c, [i.kind]: (c[i.kind] || 0) + 1 }), {});
      if (!stale) { // the folder as it is now is what this shorter list describes
        const src = ((await window.SRW.runOp('import_sources')).sources || []).find((x) => x.root === root);
        if (src) r.signature = src.signature;
      }
      rememberAnalysis(root, r, at);
      const failed = res.failed || [];
      renderAnalysis(root, r, at, doneNote || `${(res.done || []).length} file(s) done, ${ids.size} row(s) removed${failed.length ? `, ${failed.length} not done: ${failed[0].reason}` : ''} (details in History).`);
      if (stale) markStale();
      loadSources(); // the counts of the folder
    }

    // "Wrong match" (v0.267.0): the row moves to Unknown (name suggestions, hand tools) without a new analysis; Undo puts it back.
    function redraw() {
      const { root, r, at, stale } = shown;
      r.counts = r.items.reduce((c, i) => ({ ...c, [i.kind]: (c[i.kind] || 0) + 1 }), {});
      rememberAnalysis(root, r, at);
      renderAnalysis(root, r, at);
      if (stale) markStale();
    }

    async function wrongMatch(x, rowStatus) {
      const { provider, provider_id: providerId } = x;
      window.SRW.setBusy(rowStatus, ' saving…');
      const res = await window.SRW.runOp('import_reject', { scene_id: x.scene_id, provider, provider_id: providerId });
      if (res.error) { rowStatus.textContent = ` error: ${res.error}`; return; }
      const before = { ...x };
      Object.assign(x, {
        kind: 'unknown', how: `you said this is not that ${window.SRW.providerLabel(provider)} scene`, provider: null, provider_id: null,
        stashdb_id: null, new_path: null, similar: false, matched: false, can_trust: false,
        rejected: [...(x.rejected || []), { provider, provider_id: providerId }], before,
      });
      redraw();
      window.SRW.dismissedNotice('Wrong match', `"${before.title}" is now under Unknown.`, async () => {
        const back = await window.SRW.runOp('import_reject', { scene_id: x.scene_id, provider, provider_id: providerId, undo: true });
        if (back.error) return back;
        restoreRow(x);
        return back;
      }, () => {});
    }

    function restoreRow(x) {
      const before = x.before;
      delete x.before;
      delete x.rejected;
      Object.assign(x, before);
      redraw();
    }

    function undoRejectButton(x, rowStatus) {
      return window.SRW.iconButton('button', 'faRotateLeft', 'Undo "Wrong match"', {
        className: 'srw-btn srw-btn-sm',
        onClick: async () => {
          const res = await window.SRW.runOp('import_reject', { scene_id: x.scene_id, undo: true });
          if (res.error) rowStatus.textContent = ` error: ${res.error}`;
          else if (x.before) restoreRow(x);
          else rowStatus.textContent = ' undone -- "Analyse" on the folder shows the match again';
        },
      });
    }

    function renderAnalysis(root, r, at, note) {
      const hint = el('p', { className: 'srw-hint', textContent: `${analysedAt(at)} (kept; "Analyse" on the folder makes a new one).` });
      shown = { root, signature: r.signature, r, at, stale: false, hint };
      sourcesSlot.querySelectorAll('[data-srw-last]').forEach((b) => { b.hidden = b.getAttribute('data-srw-last') === root; });
      // Only what the last "Analyse" looked at; the kept rows of the other folders on request (v0.314.0).
      const folderOfRow = (x) => { const rel = x.path.slice(root.length + 1); return rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : ''; };
      const scope = r.scope ? new Set(r.scope) : null;
      const every = [...r.items, ...(r.waiting || [])];
      const others = scope ? every.filter((x) => !scope.has(folderOfRow(x))).length : 0;
      const rows = scope && !showOthers ? every.filter((x) => scope.has(folderOfRow(x))) : every;
      const of = (kind) => rows.filter((x) => x.kind === kind);
      const c = rows.reduce((n, x) => ({ ...n, [x.kind]: (n[x.kind] || 0) + 1 }), {});
      const scopeText = !scope ? '' : ` — analysed: ${r.scope.length > 4 ? `${r.scope.length} folders` : r.scope.map((f) => f || 'files directly in the source').join(', ')}`;
      const tab = (kind, short, pane) => ({ key: kind, label: `${short} (${c[kind] || 0})`, pane });
      const panes = [
        tab('ready', 'Ready', group('Ready to import', of('ready'), 'ready', root,
          'The scene already has a provider id and the fingerprints match. Import = apply the provider\'s metadata (title, date, studio, performers; VR tag for VR files), move to the naming scheme, keep .funscript/.srt/.vtt, junk to the recycle bin.')),
        tab('movie', 'Movies', group('Movie scenes (grouped)', of('movie'), 'movie', root,
          'The scene is in one Stash group that has a ThePornDB movie link or a page you chose with "Complete this group" (or you marked the scene Organized). It goes to Movies/<Title> (<Year>)/<Title> (<Year>) [- part N] <Quality> -- the layout of the film import; title and year come from the group. Nothing is looked up at the providers and the scene keeps the metadata you gave it. A scene in a group without a link stays under Unknown until you mark it Organized in Stash.')),
        tab('identify', 'Identified', group('Identified by fingerprint', of('identify'), 'identify', root,
          'No id yet, but the provider knows this exact file.')),
        tab('review', 'Needs a look', group('Needs a look', of('review'), 'review', root,
          'Not touched: ambiguous, target name taken, several files in the scene, or a near match of a file older than the release.')),
        tab('unknown', 'Unknown', group('Unknown — name suggestions', of('unknown'), 'unknown', root,
          'No fingerprint match. "Search by name" asks the providers with words from the file name; nothing is imported unless you pick a match. Old films with CD parts belong to the movie handling, not here.')),
        tab('waiting', 'In Review', group('Waiting in Review: Identify', of('waiting'), 'waiting', root,
          'These carry the tag “Review: Identify Scene” and are not analysed. Identify them in Library > Review: Identify, park them, or take them back here.')),
      ];
      // (replaceChildren / append turn a null into the text "null": the lists are filtered)
      resultSlot.replaceChildren(...[
        el('h4', { textContent: `${root}${scopeText}` }),
        el('div', { textContent: `${c.ready || 0} ready · ${c.movie || 0} movies · ${c.identify || 0} identified by fingerprint · ${c.review || 0} to review · ${c.unknown || 0} unknown · ${c.waiting || 0} in Review` }),
        hint,
        others ? el('label', { className: 'srw-bulk-page-select' }, [
          el('input', { type: 'checkbox', checked: showOthers || undefined, onChange: (e) => { showOthers = e.target.checked; renderAnalysis(root, r, at, note); } }),
          ` Also show the ${others} row(s) of other folders, kept from earlier analyses`]) : null,
        note ? el('p', { className: 'srw-hint', textContent: note }) : null,
        window.SRW.buildPaneTabs(panes, 'srw:import-tab', ['ready', 'movie', 'identify', 'review', 'unknown', 'waiting'].find((k) => c[k])),
        ...panes.map((x) => x.pane),
      ].filter(Boolean));
    }

    // The provider's name is the link to the scene's page there, to look at the match before importing it (v0.266.7)
    function providerPageLink(provider, id, text) {
      return el('a', { href: window.SRW.sceneUrl(provider, id), target: '_blank', rel: 'noopener noreferrer', textContent: text || window.SRW.providerLabel(provider) });
    }

    // "fingerprint (ThePornDB)": the name in brackets is the link; a reason that names no provider gets it added
    function howText(x) {
      const how = x.how || '';
      if (!x.provider || !x.provider_id) return el('span', { className: 'srw-release-date', textContent: how });
      const m = how.match(/\((StashDB|ThePornDB)\)/);
      const before = m ? how.slice(0, m.index) : (how ? `${how} ` : '');
      const after = m ? how.slice(m.index + m[0].length) : '';
      return el('span', { className: 'srw-release-date' }, [`${before}(`, providerPageLink(x.provider, x.provider_id), `)${after}`]);
    }

    // Search by name for a file no fingerprint knows: the candidates in the shared dialog. "Use this" only picks; "Import picked" imports.
    async function nameSearch(x, rowStatus) {
      const { modal, body, show } = openMatchDialog('Found by name: is it one of these?', x.title, 'Searching the providers by name…');
      let r;
      try { r = await window.SRW.runOp('import_suggest', { root: shown.root, scene_ids: [x.scene_id] }); } catch (e) { r = { error: e.message }; }
      if (r.error) { body.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${r.error}` })); return; }
      const found = (r.suggestions || {})[String(x.scene_id)] || { candidates: [] };
      await window.SRW.loadMetadataProviderUrls();
      const right = show({ sceneId: x.scene_id, path: x.path, seconds: (found.minutes || 0) * 60, facts: found.minutes ? `${found.minutes} min` : null });
      const head = el('div', { className: 'srw-hint' });
      const count = () => { head.textContent = right.querySelectorAll('.srw-movie-hit').length
        ? `Searched “${found.query}”. Play the video and check the performers; at most one is right.` : `Nothing found for “${found.query || 'this file name'}”.`; };
      const open = found.candidates.map((c) => ({ scene_id: x.scene_id, provider: c.provider, provider_id: c.provider_id }));
      const none = open.length > 1 ? el('div', { className: 'srw-wf-options' }, [rejectAll(open,
        (args) => window.SRW.runOp('import_reject', args),
        () => { delete picks[x.scene_id]; rowStatus.textContent = ''; modal.close(); },
        (args) => window.SRW.runOp('import_reject', { ...args, undo: true }))]) : null;
      right.append(head, ...(none ? [none] : []), ...found.candidates.map((c) => {
        let node = null;
        const take = window.SRW.iconButton('button', 'faCheck', 'Use this', { className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Use this: picks this match; "Import picked" above the list imports it',
          onClick: () => {
            picks[x.scene_id] = { provider: c.provider, provider_id: c.provider_id, title: c.title || c.provider_id };
            rowStatus.textContent = ` picked: ${picks[x.scene_id].title} -- press "Import picked" above`;
            modal.close();
          } });
        const no = window.SRW.iconButton('button', 'faXmark', 'Not this one', { className: 'srw-btn srw-btn-sm', title: 'Not this one: the match is wrong and is not offered for this file again',
          onClick: async () => {
            no.disabled = true;
            const res = await window.SRW.runOp('import_reject', { scene_id: x.scene_id, provider: c.provider, provider_id: c.provider_id });
            if (res.error) { no.disabled = false; window.SRW.notify('Import folder', res.error, 'error'); return; }
            if ((picks[x.scene_id] || {}).provider_id === c.provider_id) { delete picks[x.scene_id]; rowStatus.textContent = ''; }
            const at = open.findIndex((a) => a.provider === c.provider && a.provider_id === c.provider_id);
            if (at >= 0) open.splice(at, 1);
            if (open.length < 2 && none) none.remove();
            node.remove();
            count();
          } });
        node = matchCard({ provider: c.provider, url: window.SRW.sceneUrl(c.provider, c.provider_id), image: c.image_url, title: c.title || c.provider_id,
          studio: c.studio, date: c.date, minutes: c.minutes, cast: c.performers,
          verdicts: matchVerdicts(c, { minutes: found.minutes, title: x.title, file: x.path }), actions: [take, no] });
        return node;
      }));
      count();
    }

    // "Park in _UNMATCHED" and "Send to Review: Identify" of one file, for its row and for the selection; null = done, else what went wrong.
    async function reviewOne(x) {
      const res = await window.SRW.runOp('compare_review_add', { scene_id: x.scene_id });
      if (res.error) return res.error;
      x.in_review = true;
      return null;
    }
    async function parkOne(x) {
      const res = await window.SRW.runOp('compare_park', { scene_id: x.scene_id });
      return res.error || null;
    }
    const isParkedRow = (x) => /\/_UNMATCHED\//.test(x.path);
    // the rows that offer the two: a single file no group holds, not identified yet and not in Review already
    const canReview = (x) => (x.kind === 'unknown' || x.kind === 'review') && Boolean(x.file_id) && !x.group_id && !x.in_review;

    // The hand tools for a file no fingerprint knows (v0.226.3) are the ones of the other Library pages, not a second set:
    // a MOVIE gets its Group like on Movies & groups ("Make a movie…": create it from a title, or scrape it from a page, e.g. a shop
    // page; movies_create_group), a single SCENE goes to Review: Identify (the tag of Unidentified scenes' "Send to Review: Identify").
    function manualTools(x, rowStatus, root) {
      const { confirmInline } = window.SRW;
      const guess = (x.title || '').replace(/\.[a-z0-9]{2,4}$/i, '').replace(/[._-]+/g, ' ')
        .replace(/\b(\d{3,4}p|[248]k|hevc|x26[45]|web ?dl|xxx)\b/gi, ' ').replace(/\s+/g, ' ').trim();
      const panel = el('div', { className: 'srw-manual-search-panel' });
      const doneSlot = el('span');
      // only this scene is analysed again and its row replaced (v0.270.9); the list is not made anew
      const reanalyseThis = () => reanalyseRow(root, x.scene_id, rowStatus);
      const doCreate = async (body) => {
        window.SRW.setBusy(rowStatus, ' working…');
        let r;
        try { r = await window.SRW.runOp('movies_create_group', { scene_ids: [x.scene_id], ...body }); } catch (e) { r = { error: e.message }; }
        if (r.error) { rowStatus.textContent = ` error: ${r.error}`; return; }
        rowStatus.textContent = '';
        panel.replaceChildren();
        makeBtn.remove(); identBtn.remove(); if (tpdbBtn) tpdbBtn.remove(); if (entryBtn) entryBtn.remove(); if (useGroupBtn) useGroupBtn.remove();
        doneSlot.replaceChildren(
          el('a', { className: 'srw-btn srw-btn-primary', href: `/groups/${r.group_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `Open group "${r.title}"` }),
          el('span', { className: 'srw-key-status', textContent: ' The scene is in the group; only this file is checked again…' }));
        await reanalyseThis();
      };
      const titleInput = el('input', { type: 'text', value: guess, className: 'srw-input' });
      const makeBtn = window.SRW.iconButton('button', 'faFilm', 'Make a movie…', {
        className: 'srw-btn srw-btn-sm',
        title: 'Make a movie: a film, not a single scene: create its Group (from a title or scraped from a page), like on Movies & groups',
        onClick: () => {
          if (panel.childNodes.length) { panel.replaceChildren(); return; }
          panel.replaceChildren(
            el('div', { className: 'srw-toolbar' }, [titleInput,
              window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Create group', {
                className: 'srw-btn srw-btn-sm',
                onClick: (e) => confirmInline(e.currentTarget, `Create the group "${titleInput.value}" with this scene?`, () => doCreate({ title: titleInput.value, group_id: null })),
              })]),
            buildGroupScrape(titleInput.value, doCreate));
        },
      });
      // The ThePornDB entry of this file is a whole FILM (v0.270.4): search the movie there and make the Group from it (name, date, length,
      // studio, cover, ThePornDB link); the file becomes a scene of that film. Only offered where the row has a provider entry.
      const tpdbPanel = el('div', { className: 'srw-manual-search-panel' });
      const tpdbInput = el('input', { type: 'search', className: 'srw-search-input', value: x.title || guess });
      const tpdbResults = el('div');
      const tpdbStatus = el('span', { className: 'srw-key-status' });
      async function tpdbSearch() {
        const q = tpdbInput.value.trim();
        if (!q) return;
        window.SRW.setBusy(tpdbStatus, 'searching…');
        tpdbResults.replaceChildren();
        const res = await window.SRW.runOp('movies_tpdb_search', { q, minutes: x.minutes });
        tpdbStatus.textContent = res.error ? ` error: ${res.error}` : '';
        if (res.error) return;
        if (!(res.results || []).length) { tpdbResults.appendChild(el('p', { className: 'srw-hint', textContent: 'ThePornDB found no movie. Try fewer words.' })); return; }
        tpdbResults.appendChild(movieHits(res.results, (c) => [movieCover(c),
          el('span', { className: 'srw-release-title', textContent: c.title || '?' }),
          el('span', { className: 'srw-review-candidate-meta', textContent: [c.year || '?', c.site, c.minutes ? `${c.minutes} min` : 'no length', x.minutes ? `file ${x.minutes} min` : null].filter(Boolean).join(' · ') }),
          c.url ? providerPageLink(c.url) : null,
          window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Create group from this movie', {
            className: 'srw-btn srw-btn-sm srw-btn-primary',
            title: 'Create group from this movie: makes the Group from the ThePornDB movie and puts this file in it as a scene; the scene itself stays as it is',
            onClick: (e) => confirmInline(e.currentTarget, `Create the group "${c.title}" (${c.year || '?'}) from ThePornDB and put this file in it as a scene of the film?`,
              () => { tpdbPanel.replaceChildren(); return doCreate({ tpdb_id: c.id }); }),
          }),
        ].filter(Boolean)));
      }
      tpdbInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') tpdbSearch(); });
      // The file's own ThePornDB entry (a scene there, standing for the whole film) is the film: no search needed (v0.270.6).
      const shortFile = /much shorter than the provider entry/.test(x.how || ''); // only these rows may be a scene of a film
      // The scene is in a Group already (v0.270.10): that Group IS the film -- a second one must not be made. One Group: it gets the entry as
      // its link and the import takes the file as its scene; several: they have to be sorted out in Stash first.
      const filmGroups = x.film_groups || [];
      const useGroupBtn = shortFile && x.provider === 'theporndb' && filmGroups.length === 1 ? window.SRW.iconButton('button', ['faLayerGroup', 'faArrowRight'], `Use the group "${filmGroups[0].name}" as the film`, {
        className: 'srw-btn srw-btn-sm srw-btn-primary',
        title: `Use the group "${filmGroups[0].name}" as the film: adds the ThePornDB entry to the group as its link and fills the fields the group lacks (nothing that is set changes); then only this file is checked again`,
        onClick: (e) => confirmInline(e.currentTarget, `The file is already a scene of the group "${filmGroups[0].name}" (${filmGroups[0].scenes || '?'} scene(s)). Link that group to the ThePornDB entry of this file, so the import takes the file as a scene of that film?`, async () => {
          window.SRW.setBusy(rowStatus, ' linking…');
          const r = await window.SRW.runOp('movies_link_tpdb', { group_id: filmGroups[0].id, tpdb_scene_id: x.provider_id });
          if (r.error) { rowStatus.textContent = ` error: ${r.error}`; return; }
          window.SRW.setBusy(rowStatus, `linked${(r.filled || []).length ? ` (filled: ${r.filled.join(', ')})` : ''}…`);
          await reanalyseThis();
        }),
      }) : null;
      const manyGroups = filmGroups.length > 1 ? el('span', { className: 'srw-history-category',
        textContent: `in ${filmGroups.length} groups (${filmGroups.map((g) => `"${g.name}" ${g.id}`).join(', ')}) -- a film scene belongs to one group; remove it from the wrong one in Stash`,
        title: 'The import takes a scene as a film scene only when it is in exactly one group' }) : null;
      const entryBtn = shortFile && !filmGroups.length && x.provider === 'theporndb' && x.provider_id ? window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Make a movie from this entry', {
        className: 'srw-btn srw-btn-sm srw-btn-primary',
        title: 'Make a movie from this entry: the ThePornDB entry of this file is the whole film: the Group is created from it (name, date, length, studio, cover, link) and this file becomes a scene of it',
        onClick: (e) => confirmInline(e.currentTarget, `Create the group "${x.title}" from the ThePornDB entry of this file and put the file in it as a scene of the film?`,
          () => { tpdbPanel.replaceChildren(); return doCreate({ tpdb_scene_id: x.provider_id }); }),
      }) : null;
      const tpdbBtn = shortFile && !filmGroups.length && x.provider_id ? window.SRW.iconButton('button', ['faFilm', 'faMagnifyingGlass'], 'Find the film among the ThePornDB movies…', {
        className: 'srw-btn srw-btn-sm',
        title: 'Find the film among the ThePornDB movies: the provider entry is the whole film and this file is one scene of it: search the movie at ThePornDB and create its Group',
        onClick: () => {
          if (tpdbPanel.childNodes.length) { tpdbPanel.replaceChildren(); return; }
          tpdbPanel.replaceChildren(el('span', {}, [tpdbInput, window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search', { className: 'srw-btn srw-btn-sm', onClick: tpdbSearch }), tpdbStatus]), tpdbResults);
          tpdbSearch();
        },
      }) : null;
      // already sent (the scene carries the tag): a badge instead of a button that would be clicked again (v0.228.5)
      const inReviewBadge = () => el('span', { className: 'srw-history-category', textContent: 'in Review: Identify', title: 'The scene carries the tag; identify it there (Library > Review: Identify)' });
      const identBtn = x.in_review ? inReviewBadge() : window.SRW.iconButton('button', ['faTag', 'faPlus'], 'Send to Review: Identify', {
        className: 'srw-btn srw-btn-sm',
        title: 'A single scene: adds the tag “Review: Identify Scene” (nothing else changes); the tools to identify it are in Library > Review: Identify',
        onClick: async () => {
          const error = await reviewOne(x);
          if (error) { rowStatus.textContent = ` error: ${error}`; return; }
          afterImport(root, { done: [x] }, `"${x.title}" is sent to Library > Review: Identify and left this list (it is not analysed here again).`);
        },
      });
      // Park the file like "Unidentified scenes" does (the tag it needs is added and taken off by the move): the row leaves the list (v0.270.8)
      const parkBtn = x.in_review || isParkedRow(x) ? null : window.SRW.iconButton('button', 'faBoxArchive', 'Park in _UNMATCHED', {
        className: 'srw-btn srw-btn-sm',
        title: 'Moves the file to scenes/_UNMATCHED/<its folders> until it can be identified; the Stash scene and its data stay (a backup is made). The row leaves this list.',
        onClick: (e) => confirmInline(e.currentTarget, `Move the file of "${x.title}" to scenes/_UNMATCHED? The scene and its data stay; a backup is made.`, async () => {
          window.SRW.setBusy(rowStatus, ' parking…');
          const error = await parkOne(x);
          if (error) { rowStatus.textContent = ` error: ${error}`; window.SRW.notify('Park in _UNMATCHED', error, 'error'); return; }
          afterImport(root, { done: [x] }, `"${x.title}" is parked in scenes/_UNMATCHED and left this list.`);
        }),
      });
      // A preview or sample is not worth keeping: say so, and offer to delete it (recycle bin; the Stash scene goes, its data is backed up)
      const deleteTools = x.preview_hint && !(x.film_groups || []).length ? [
        el('span', { className: 'srw-history-category', textContent: x.preview_hint }),
        el('button', {
          className: 'srw-btn srw-btn-sm srw-btn-danger srw-btn-dismiss', textContent: 'Delete',
          title: 'Delete this file: it goes to the recycle bin and its Stash scene is removed (a backup of the scene is saved first)',
          onClick: (e) => confirmInline(e.currentTarget, `Delete "${x.path.split('/').pop()}"? The file goes to the recycle bin, the Stash scene "${x.title}" is removed (a backup of the scene data is saved).`, async () => {
            window.SRW.setBusy(rowStatus, ' deleting…');
            const res = await window.SRW.runOp('import_discard', { root, scene_id: x.scene_id });
            const failed = (res.failed || [])[0];
            if (res.error || failed) { rowStatus.textContent = ` error: ${res.error || failed.reason}`; return; }
            afterImport(root, res, `"${x.title}": the file is in the recycle bin and the scene is removed (details in History).`);
          }),
        }),
      ] : [];
      order(useGroupBtn, 10); order(entryBtn, 10); order(makeBtn, 40); order(tpdbBtn, 42); order(identBtn, 50); order(parkBtn, 55);
      return [window.SRW.buildStashLink('scene', x.scene_id, 'Play in Stash'), ...deleteTools, useGroupBtn, manyGroups, entryBtn, tpdbBtn, makeBtn, identBtn, parkBtn, doneSlot, panel, tpdbPanel];
    }

    // A file whose Group exists but is not confirmed as its movie yet: "Complete this group" (v0.337.0; before only a ThePornDB search, v0.227.0).
    function groupTools(x, rowStatus, root) {
      const btn = window.SRW.iconButton('button', ['faLayerGroup', 'faMagnifyingGlass'], 'Complete this group', {
        className: 'srw-btn srw-btn-sm',
        title: 'Complete this group: fill it from its own page, ThePornDB, AdultDVDEmpire or any page address; that also confirms the movie for the import',
        onClick: () => {
          const modal = window.SRW.openModal('Complete this group', buildCompleteGroup({ groupId: x.group_id, name: x.title, minutes: x.minutes, onDone: (r) => {
            modal.close();
            return afterGroupLink(root, x, rowStatus, (r.filled || []).length ? `filled: ${r.filled.join(', ')}` : 'linked');
          } }), { size: 'modal-lg', subtitle: (x.groups || [])[0] || x.title });
        },
      });
      return [window.SRW.buildStashLink('scene', x.scene_id, 'Play in Stash'),
        window.SRW.buildStashLink('group', x.group_id, 'Open group'), order(btn, 40)];
    }

    // The provider has this id but cannot confirm the FILE by fingerprint (no fingerprints stored there, or they differ): after looking at it
    // yourself you can import it anyway (v0.228.0); it is placed like a verified one and History records that you confirmed it.
    function trustButton(x, rowStatus, root) {
      const provider = window.SRW.providerLabel(x.provider);
      const meta = [x.provider_studio, x.provider_date].filter(Boolean).join(', ');
      const writes = x.provider_title ? `${provider} says: "${x.provider_title}"${meta ? ` (${meta})` : ''}. ` : '';
      return window.SRW.iconButton('button', ['faFileImport', 'faTriangleExclamation'], 'Import anyway', {
        className: 'srw-btn srw-btn-sm',
        title: `Import anyway: I checked it. The check says: ${x.how}. Only if you have looked at the file and it is this scene.`,
        onClick: (e) => window.SRW.confirmInline(e.currentTarget,
          `${x.how}. The scene is "${x.title}". ${writes}Import applies the ${provider} title, date, studio and performers of the id this scene carries now -- they REPLACE what the scene has (a copy of the current data is saved first) -- and moves the file. Only if that id is the right one.`
          + (/older than/.test(x.how) ? ' A file older than the release can be another release of the scene or another scene.' : ''),
          async () => {
            window.SRW.setBusy(rowStatus, ' working…');
            const r = await window.SRW.runOp('import_apply', { root, scene_ids: [x.scene_id], trust: [x.scene_id] });
            const failed = (r.failed || [])[0];
            const moved = (r.done || []).length;
            rowStatus.textContent = r.error ? ` error: ${r.error}` : failed ? ` failed: ${failed.reason}` : moved ? ' done' : ' not moved (the plan changed: analyse again)';
            if (!r.error && !failed && moved) afterImport(root, r);
          }),
      });
    }

    // A file of a scene the library has already (v0.268.0): look at both, then keep the library's file or put this one in its place.
    function heldTools(x, rowStatus, root) {
      const questions = {
        keep: `Keep the library's file? ${short(x.path)} goes to the recycle bin.`,
        replace: `Replace the library's file with ${short(x.path)}? The old file goes to the recycle bin.`,
      };
      const resolve = async (action) => {
        window.SRW.setBusy(rowStatus, 'working…');
        const r = await window.SRW.runOp('import_resolve', { root, scene_id: x.scene_id, action });
        rowStatus.textContent = r.error ? ` error: ${r.error}` : ' done';
        if (!r.error) afterImport(root, r);
      };
      const run = (icon, label, action, extra) => window.SRW.iconButton('button', icon, label, {
        className: 'srw-btn srw-btn-sm', title: `${label}: ${extra}`,
        onClick: (e) => window.SRW.confirmInline(e.currentTarget, questions[action], () => resolve(action)),
      });
      // both files side by side, with the same two choices under them (v0.270.0)
      const compare = () => {
        if (!sideBySide) sideBySide = buildCompareSection('viewer');
        sideBySide.showTwo(x.scene_id, x.held_id, {
          names: { a: 'This file', b: 'Library' },
          actions: (close) => {
            const choice = (label, action, title) => el('button', {
              className: 'srw-btn srw-btn-primary', textContent: label, title,
              onClick: (e) => window.SRW.confirmInline(e.currentTarget, questions[action], async () => { close(); await resolve(action); }),
            });
            return {
              a: choice('Keep this file', 'replace', 'It takes the library file\'s place in the library scene; the old file goes to the recycle bin'),
              b: choice('Keep the library file', 'keep', 'The library scene stays as it is; this file goes to the recycle bin'),
            };
          },
        });
      };
      return [
        order(window.SRW.iconButton('button', 'faCodeCompare', 'Compare both files', { className: 'srw-btn srw-btn-sm', title: 'Compare: this file and the library scene side by side', onClick: compare }), 30),
        order(run('faTrash', 'Keep the library file', 'keep', 'this file goes to the recycle bin, the library scene stays as it is'), 35),
        order(run('faRightLeft', 'Replace the library file', 'replace', 'the library scene keeps its id, data and history and gets this file; the old one goes to the recycle bin'), 36),
      ];
    }

    // Only this file is analysed again and its row replaced (v0.270.9); the rest of the list and the kept analysis stay as they are.
    async function reanalyseRow(root, sceneId, rowStatus) { // one scene id, or a list of them
      const again = await window.SRW.runOp('import_reanalyse', { root, scene_ids: [].concat(sceneId) });
      if (again.error) { rowStatus.textContent = ` error: ${again.error}`; return false; }
      if (!shown || shown.root !== root) return false;
      const gone = new Set((again.scene_ids || []).map(String));
      shown.r.items = shown.r.items.filter((i) => !gone.has(String(i.scene_id))).concat(again.items || []);
      redraw();
      return true;
    }

    // A Group was linked to its movie: only the files of that Group are looked at again. (Until 0.336.1 the whole source was analysed: minutes for
    // one row, and with no folder ticked nothing ran at all while the row kept its spinner.)
    async function afterGroupLink(root, x, rowStatus, text) {
      window.SRW.setBusy(rowStatus, `${text} -- checking this file again…`);
      const ids = shown.r.items.filter((i) => String(i.group_id) === String(x.group_id)).map((i) => i.scene_id);
      let ok = false;
      try { ok = await reanalyseRow(root, ids, rowStatus); } catch (e) { rowStatus.textContent = ` ${text}, but the new check failed: ${e.message}`; }
      if (ok) window.SRW.notify('Import folder', `"${x.title}": ${text}. The file was checked again; it can be in another tab now.`, 'success');
    }

    // The releases of one film (v0.270.13): this file next to the other files of its Group -- resolution, codec, bit rate, size, length --
    // with a plain verdict, the side-by-side dialog and (for this file) the delete button. Nothing changes until you press a button.
    function groupCompareTools(x, rowStatus, root) {
      const groupId = x.group_id || ((x.film_groups || [])[0] || {}).id;
      if (!groupId || (x.film_groups || []).length > 1) return [];
      const panel = el('div', { className: 'srw-manual-search-panel' });
      const res = (f) => (f.width && f.height ? `${f.width}×${f.height}` : '?');
      const mbit = (f) => (f.bit_rate ? `${(f.bit_rate / 1e6).toFixed(2)} Mbit/s` : '?');
      const verdict = (mine, other) => {
        const px = (f) => f.width * f.height;
        const said = [];
        if (px(other) !== px(mine)) said.push(`${px(other) > px(mine) ? 'the library file' : 'this file'} has the higher resolution (${res(px(other) > px(mine) ? other : mine)} against ${res(px(other) > px(mine) ? mine : other)})`);
        if (other.modern !== mine.modern) said.push(`${other.modern ? 'the library file' : 'this file'} has a codec every browser plays (${other.modern ? other.codec : mine.codec}); ${other.modern ? 'this file' : 'the library file'} has ${other.modern ? mine.codec : other.codec}, which a browser cannot play directly`);
        if (Math.abs(other.bit_rate - mine.bit_rate) > 0.15 * Math.max(other.bit_rate, mine.bit_rate, 1)) said.push(`${other.bit_rate > mine.bit_rate ? 'the library file' : 'this file'} has the higher bit rate`);
        if (Math.abs(other.minutes - mine.minutes) >= 1) said.push(`the lengths differ by ${Math.abs(other.minutes - mine.minutes).toFixed(1)} min (${mine.minutes} against ${other.minutes} -- another cut, another frame rate, or extras)`);
        return said.length ? `${said.join('; ')}.` : 'The two files are alike in resolution, codec, bit rate and length.';
      };
      const show = async () => {
        if (panel.childNodes.length) { panel.replaceChildren(); return; }
        panel.replaceChildren(busyNote('span', 'Reading the files of the group…'));
        const r = await window.SRW.runOp('import_group_files', { group_id: groupId, scene_id: x.scene_id });
        if (r.error) { panel.replaceChildren(el('span', { className: 'srw-hint', textContent: `error: ${r.error}` })); return; }
        const mine = r.files.find((f) => f.this);
        const others = r.files.filter((f) => !f.this);
        if (!mine || !others.length) { panel.replaceChildren(el('span', { className: 'srw-hint', textContent: `The group "${r.group.name}" holds no other file to compare with.` })); return; }
        const line = (label, f) => el('li', {}, [el('strong', { textContent: `${label}: ` }),
          `${res(f)} · ${f.codec || '?'} · ${mbit(f)} · ${Math.round(f.size / 1e6)} MB · ${f.minutes} min${f.fps ? ` · ${Math.round(f.fps * 100) / 100} fps` : ''} — ${short(f.path)}`]);
        panel.replaceChildren(
          el('p', { className: 'srw-hint', textContent: `Group "${r.group.name}"${r.group.date ? ` (${r.group.date})` : ''}${r.group.minutes ? `, ${r.group.minutes} min at the provider` : ''}` }),
          el('ul', {}, [line('This file', mine), ...others.map((f) => line('In the library', f))]),
          ...others.map((f) => el('p', { className: 'srw-hint', textContent: verdict(mine, f) })),
          ...others.map((f) => window.SRW.iconButton('button', 'faCodeCompare', 'Compare side by side', {
            className: 'srw-btn srw-btn-sm',
            onClick: () => {
              if (!sideBySide) sideBySide = buildCompareSection('viewer');
              sideBySide.showTwo(x.scene_id, f.scene_id, {
                names: { a: 'This file', b: 'In the library' },
                actions: (close) => ({
                  a: el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Delete this file',
                    title: 'The file goes to the recycle bin and its Stash scene is removed (a backup of the scene is saved first)',
                    onClick: (e) => window.SRW.confirmInline(e.currentTarget, `Delete "${x.path.split('/').pop()}"? The file goes to the recycle bin, the Stash scene is removed (a backup of the scene data is saved).`, async () => {
                      close(); window.SRW.setBusy(rowStatus, ' deleting…');
                      const d = await window.SRW.runOp('import_discard', { root, scene_id: x.scene_id });
                      const failed = (d.failed || [])[0];
                      if (d.error || failed) { rowStatus.textContent = ` error: ${d.error || failed.reason}`; return; }
                      afterImport(root, d, `"${x.title}": the file is in the recycle bin and the scene is removed (details in History).`);
                    }) }),
                  b: el('span', { className: 'srw-hint', textContent: 'The library file stays as it is.' }),
                }),
              });
            },
          })),
          el('button', {
            className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Delete this file',
            title: 'The file goes to the recycle bin and its Stash scene is removed (a backup of the scene is saved first); the library file stays',
            onClick: (e) => window.SRW.confirmInline(e.currentTarget, `Delete "${x.path.split('/').pop()}"? The file goes to the recycle bin, the Stash scene is removed (a backup of the scene data is saved). The library file stays.`, async () => {
              window.SRW.setBusy(rowStatus, ' deleting…');
              const d = await window.SRW.runOp('import_discard', { root, scene_id: x.scene_id });
              const failed = (d.failed || [])[0];
              if (d.error || failed) { rowStatus.textContent = ` error: ${d.error || failed.reason}`; return; }
              afterImport(root, d, `"${x.title}": the file is in the recycle bin and the scene is removed (details in History).`);
            }),
          }));
      };
      return [order(window.SRW.iconButton('button', 'faCodeCompare', 'Compare with the other files of this film', {
        className: 'srw-btn srw-btn-sm', title: 'This file next to the other file(s) of its group: resolution, codec, bit rate, size, length', onClick: show }), 30), panel];
    }

    // "Check this file again" (v0.270.12): after something changed outside this page (a Group, a link, a tag), one file is looked at anew
    // without making the whole list again.
    function recheckButton(x, rowStatus, root) {
      return window.SRW.iconButton('button', 'faRotateRight', 'Check this file again', {
        className: 'srw-btn srw-btn-sm',
        title: 'Analyses only this file again (its Group, links and tags as they are now) and replaces its row; the rest of the list stays',
        onClick: async (e) => {
          e.currentTarget.disabled = true;
          window.SRW.setBusy(rowStatus, 'checking…');
          const ok = await reanalyseRow(root, x.scene_id, rowStatus);
          if (!ok && e.currentTarget.isConnected) e.currentTarget.disabled = false;
        },
      });
    }

    // A file that waits in Review (tab "In Review"): park it, or take the tag off so that it is analysed here again.
    async function backOne(x) {
      const res = await window.SRW.runOp('compare_review_done', { scene_id: x.scene_id });
      return res.error || null;
    }
    async function parkWaiting(x) {
      const res = await window.SRW.runOp('compare_review_unmatched', { scene_id: x.scene_id });
      return res.error || null;
    }
    async function backToImport(root, rows) {
      const ids = new Set(rows.map((x) => String(x.scene_id)));
      shown.r.waiting = (shown.r.waiting || []).filter((x) => !ids.has(String(x.scene_id)));
      await reanalyseRow(root, [...ids], status);
    }
    function waitingRow(x, root, checkbox) {
      const rowStatus = el('span', { className: 'srw-key-status' });
      const act = async (text, step, done) => {
        window.SRW.setBusy(rowStatus, ` ${text}…`);
        const error = await step(x);
        if (error) { rowStatus.textContent = ` error: ${error}`; window.SRW.notify('Import folder', error, 'error'); return; }
        await done();
      };
      const li = el('li', { className: 'srw-release-item' }, [
        checkbox,
        el('a', { className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.title }),
        el('span', { className: 'srw-import-where', title: x.path, textContent: short(x.path) }),
        el('span', { className: 'srw-release-date', textContent: x.how }),
        window.SRW.buildStashLink('scene', x.scene_id, 'Play in Stash'),
        isParkedRow(x) ? null : window.SRW.iconButton('button', 'faBoxArchive', 'Park in _UNMATCHED', {
          className: 'srw-btn srw-btn-sm', title: 'Moves the file to scenes/_UNMATCHED and takes the review tag off; the scene and its data stay (a backup is made)',
          onClick: (e) => confirmInline(e.currentTarget, `Move the file of "${x.title}" to scenes/_UNMATCHED? The scene and its data stay; a backup is made.`,
            () => act('parking', parkWaiting, () => afterImport(root, { done: [x] }, `"${x.title}" is parked in scenes/_UNMATCHED and left this list.`))),
        }),
        window.SRW.iconButton('button', 'faRotateLeft', 'Back to import', {
          className: 'srw-btn srw-btn-sm', title: 'Back to import: takes the tag “Review: Identify Scene” off (a backup is made) and analyses the file here again',
          onClick: (e) => confirmInline(e.currentTarget, `Take "${x.title}" out of Review: Identify and analyse it here again?`, () => act('taking back', backOne, () => backToImport(root, [x]))),
        }),
        rowStatus,
      ].filter(Boolean));
      window.SRW.arrangeReleaseRow(li, null);
      return li;
    }

    function itemRow(x, kind, root, checkbox = null) {
      if (kind === 'waiting') return waitingRow(x, root, checkbox);
      const rowStatus = el('span', { className: 'srw-key-status' });
      // the folder only when the title is the file name already
      const file = x.path.split('/').pop();
      const named = x.title === file || x.title === file.replace(/\.[a-z0-9]{2,4}$/i, '');
      const where = el('span', { className: 'srw-import-where', title: x.path, textContent: named ? short(x.path.slice(0, -file.length - 1)) : short(x.path) });
      const parts = [
        checkbox,
        el('a', { className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.title }),
        x.vr ? el('span', { className: 'srw-history-category srw-film-class', textContent: 'VR' }) : null,
        where,
        howText(x),
        x.new_path ? el('span', { className: 'srw-import-target', textContent: `→ ${short(x.new_path)}` }) : null,
        x.file_id ? order(recheckButton(x, rowStatus, root), 80) : null,
        x.file_id ? rowStatus : null,
        ...(x.file_id && (x.kind === 'unknown' || x.kind === 'review' || x.kind === 'movie') ? groupCompareTools(x, rowStatus, root) : []),
      ];
      if (x.kind === 'ready' || x.kind === 'identify' || x.kind === 'movie') {
        parts.push(order(window.SRW.iconButton('button', 'faFileImport', 'Import', {
          className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Import: move this file into the library',
          onClick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true; window.SRW.setBusy(rowStatus, ' working…');
            const r = await window.SRW.runOp('import_apply', { root, scene_ids: [x.scene_id] });
            const failed = (r.failed || [])[0];
            rowStatus.textContent = r.error ? ` error: ${r.error}` : failed ? ` failed: ${failed.reason}` : ' done';
            if (!r.error && (!failed || failed.reason === 'not in this folder any more')) afterImport(root, r); else btn.disabled = false;
          },
        }), 10), rowStatus);
      }
      if (x.held_id && x.kind === 'review') parts.push(...heldTools(x, rowStatus, root));
      if (x.provider_id && (x.kind === 'identify' || (x.kind === 'review' && x.matched))) {
        parts.push(order(window.SRW.iconButton('button', 'faBan', 'Wrong match', {
          className: 'srw-btn srw-btn-sm', title: 'Wrong match: this is not the file\'s scene, never offer it for this file again (nothing in Stash changes)',
          onClick: () => wrongMatch(x, rowStatus),
        }), 20), x.kind === 'identify' ? null : rowStatus);
      }
      if (x.rejected && x.kind === 'unknown') parts.push(order(undoRejectButton(x, rowStatus), 20));
      if (x.kind === 'unknown' || x.kind === 'review') {
        if (x.file_id) {
          parts.push(order(window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search by name', {
            className: 'srw-btn srw-btn-sm', title: 'Search by name: asks the providers with words from the file and folder name; you compare and pick, nothing is changed',
            onClick: () => nameSearch(x, rowStatus),
          }), 10), rowStatus);
          if (picks[x.scene_id]) rowStatus.textContent = ` picked: ${picks[x.scene_id].title} -- press "Import picked" above`;
        }
        if (x.can_trust) parts.push(order(trustButton(x, rowStatus, root), 12));
        if (x.file_id) parts.push(...(x.group_id ? (x.kind === 'unknown' ? groupTools(x, rowStatus, root) : []) : manualTools(x, rowStatus, root)));
      }
      // The shared row layout (v0.272.1): text on the left, the buttons in one column on the right in a fixed order; what they open
      // (search panels, suggestions) spans the row below.
      const below = parts.filter((p) => p && p.classList.contains('srw-manual-search-panel'));
      const li = el('li', { className: 'srw-release-item' }, parts.filter((p) => p && !below.includes(p)));
      window.SRW.arrangeReleaseRow(li, null);
      const actions = li.querySelector('.srw-rr-actions');
      const place = (n) => Number(n.dataset.srwOrder || (n.classList.contains('srw-play-link') ? 0 : n.classList.contains('srw-btn-danger') ? 90 : 50));
      [...actions.children].sort((m, n) => place(m) - place(n)).forEach((n) => actions.appendChild(n));
      below.forEach((p) => li.appendChild(p));
      return li;
    }

    // Why a row stands where it does, from the analysis' sentence; the Result filter of each tab offers the ones that occur there.
    const REASONS = [[/share this fingerprint/, 'several matches'], [/already held by local scene/, 'already in your library'], [/target name/, 'target name taken'],
      [/match the same provider scene/, 'copies or parts'], [/scene has \d+ files/, 'several files in the scene'], [/much shorter|min, the provider entry/, 'much shorter than the entry'],
      [/older than/, 'file older than the release'], [/no title\/date\/studio/, 'provider data incomplete'], [/no scene number/, 'no scene number'],
      [/no ThePornDB movie link/, 'film not confirmed'], [/you said/, 'match refused by you'], [/no exact fingerprint/, 'no fingerprint match'],
      [/Review: Identify/, 'waiting in Review'], [/already at the target/, 'only needs a scan'], [/already in place/, 'already in place'], [/similar picture/, 'similar picture']];
    const reasonOf = (x) => (REASONS.find(([re]) => re.test(x.how || '')) || [null, x.kind === 'review' ? 'not confirmed' : 'to be moved'])[1];

    function group(label, items, kind, root, hint) {
      const g = el('div', { className: 'srw-import-pane' });
      if (hint) g.appendChild(el('p', { className: 'srw-hint', textContent: hint }));
      const bulkStatus = el('span', { className: 'srw-key-status' });
      let matching = items; // what the filters leave
      let importAll = null;
      const bulkOf = () => matching.filter((x) => !x.similar); // similar-picture matches are imported one by one, after a look
      if ((kind === 'ready' || kind === 'identify' || kind === 'movie') && items.some((x) => !x.similar)) {
        importAll = el('button', {
          className: 'srw-btn srw-btn-primary',
          onClick: (e) => { const bulk = bulkOf(); confirmInline(e.currentTarget, `Import ${bulk.length} file(s)? Each is moved to the library; Stash keeps the scene.`, async () => {
            window.SRW.setBusy(bulkStatus, ' working -- this can take a while (Stash rescans the folders)…');
            const r = await window.SRW.runOp('import_apply', { root, scene_ids: bulk.map((x) => x.scene_id) });
            bulkStatus.textContent = r.error ? ` error: ${r.error}`
              : ` done ${(r.done || []).length}, failed ${(r.failed || []).length}${(r.leftovers || []).length ? `, ${r.leftovers.length} folder(s) with leftovers` : ''} (details in History)`;
            afterImport(root, r);
          }); },
        });
        g.appendChild(el('div', { className: 'srw-toolbar' }, [importAll, bulkStatus]));
      }
      if (kind === 'unknown' && items.length) {
        g.appendChild(el('div', { className: 'srw-toolbar' }, [
          window.SRW.iconButton('button', 'faFileImport', 'Import picked', {
            className: 'srw-btn',
            onClick: async (e) => {
              const ids = Object.keys(picks);
              if (!ids.length) { bulkStatus.textContent = ' nothing picked yet'; return; }
              e.target.disabled = true; window.SRW.setBusy(bulkStatus, ` importing ${ids.length} picked file(s)…`);
              const r = await window.SRW.runOp('import_apply', { root, scene_ids: ids, picks });
              e.target.disabled = false;
              bulkStatus.textContent = r.error ? ` error: ${r.error}`
                : ` done ${(r.done || []).length}, failed ${(r.failed || []).length} (details in History)`;
              ids.forEach((i) => delete picks[i]);
              afterImport(root, r);
            },
          }),
          bulkStatus,
        ]));
      }
      if (!bulkStatus.parentNode) g.appendChild(el('div', { className: 'srw-toolbar' }, [bulkStatus])); // a tab without buttons of its own
      let reason = '';
      let view = null;
      // Tick rows to do a step for several files at once, as on the other pages.
      let pageRows = [];
      const ticked = new Map();
      const selection = {
        has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
        items: () => [...ticked.values()], get size() { return ticked.size; },
      };
      // one file after the other; the done rows leave the list together
      async function each(rows, busy, step) {
        const done = [];
        const failed = [];
        for (let i = 0; i < rows.length; i += 1) {
          window.SRW.setBusy(bulkStatus, ` ${busy} ${i + 1} / ${rows.length}…`);
          let error;
          try { error = await step(rows[i]); } catch (e) { error = e.message; }
          if (error) failed.push(error); else done.push(rows[i]);
          if (error && /job queue is busy/.test(error)) break; // the others would be refused the same way
        }
        const text = `${done.length} of ${rows.length} done${failed.length ? `, ${failed.length} failed: ${failed[0]}` : ''}.`;
        bulkStatus.textContent = ` ${text}`;
        if (failed.length) window.SRW.notify('Import folder', text, 'error');
        if (done.length) afterImport(root, { done }, text);
      }
      const ask = (btn, question, run) => confirmInline(btn, question, run);
      const actions = [
        ...(kind === 'ready' || kind === 'identify' || kind === 'movie' ? [{
          label: (n) => `Import ${n}`, icon: 'faFileImport', primary: true, title: 'Move the ticked files into the library', accepts: (x) => !x.similar,
          run: (rows, btn) => ask(btn, `Import ${rows.length} file(s)? Each is moved to the library; Stash keeps the scene.`, async () => {
            window.SRW.setBusy(bulkStatus, ' working -- this can take a while (Stash rescans the folders)…');
            const r = await window.SRW.runOp('import_apply', { root, scene_ids: rows.map((x) => x.scene_id) });
            bulkStatus.textContent = r.error ? ` error: ${r.error}` : ` done ${(r.done || []).length}, failed ${(r.failed || []).length} (details in History)`;
            afterImport(root, r);
          }),
        }] : []),
        ...(kind === 'unknown' || kind === 'review' ? [
          { label: (n) => `Send to Review: Identify ${n}`, icon: ['faTag', 'faPlus'], title: 'Adds the review tag; they leave this list', accepts: canReview,
            run: (rows, btn) => ask(btn, `Send ${rows.length} scene(s) to Review: Identify?`, () => each(rows, 'sending', reviewOne)) },
          { label: (n) => `Park in _UNMATCHED ${n}`, icon: 'faBoxArchive', title: 'Moves the files to scenes/_UNMATCHED; scene and data stay', accepts: (x) => canReview(x) && !isParkedRow(x),
            run: (rows, btn) => ask(btn, `Move the file(s) of ${rows.length} scene(s) to scenes/_UNMATCHED? Scenes and data stay; backups are made.`, () => each(rows, 'parking', parkOne)) },
        ] : []),
        ...(kind === 'waiting' ? [
          { label: (n) => `Park in _UNMATCHED ${n}`, icon: 'faBoxArchive', title: 'Moves the files to scenes/_UNMATCHED and takes the review tag off', accepts: (x) => !isParkedRow(x),
            run: (rows, btn) => ask(btn, `Move the file(s) of ${rows.length} scene(s) to scenes/_UNMATCHED? Scenes and data stay; backups are made.`, () => each(rows, 'parking', parkWaiting)) },
          { label: (n) => `Back to import ${n}`, icon: 'faRotateLeft', title: 'Takes the review tag off and analyses the files here again',
            run: (rows, btn) => ask(btn, `Take ${rows.length} scene(s) out of Review: Identify and analyse them here again?`, async () => {
              const back = [];
              let failed = null;
              for (let i = 0; i < rows.length; i += 1) {
                window.SRW.setBusy(bulkStatus, ` taking back ${i + 1} / ${rows.length}…`);
                const error = await backOne(rows[i]);
                if (error) failed = error; else back.push(rows[i]);
              }
              bulkStatus.textContent = failed ? ` error: ${failed}` : '';
              if (failed) window.SRW.notify('Import folder', failed, 'error');
              if (back.length) await backToImport(root, back);
            }) },
        ] : []),
        { label: (n) => `Check again ${n}`, icon: 'faRotateRight', title: 'Analyses only the ticked files again', accepts: (x) => Boolean(x.file_id) && kind !== 'waiting',
          run: async (rows) => {
            window.SRW.setBusy(bulkStatus, ` checking ${rows.length} file(s)…`);
            await reanalyseRow(root, rows.map((x) => x.scene_id), bulkStatus);
          } },
      ];
      const bulk = window.SRW.buildBulkDismissBar({
        noDismiss: true, selection, keyOf: (x) => String(x.scene_id), pick: (x) => x, noun: 'files',
        getPage: () => pageRows, getTotal: () => matching.length, loadAll: async () => matching,
        onDone: () => {}, redraw: () => view.reload(), extraActions: actions,
      });
      const reasons = [...new Set(items.map(reasonOf))].sort();
      const fields = {
        text: (x) => `${x.title || ''} ${x.path || ''} ${x.studio || x.provider_studio || x.scene_studio || ''} ${x.scene_performers || ''}`,
        date: (x) => x.provider_date || x.scene_date, description: (x) => x.scene_details, tags: (x) => x.scene_tags,
        provider: (x) => x.provider,
      };
      const extraFilters = {
        label: 'Result',
        nodes: (apply) => {
          const select = el('select', { title: 'Why the file stands here', onChange: (e) => { reason = e.target.value; apply(); } },
            [['', `all (${items.length})`], ...reasons.map((r) => [r, `${r} (${items.filter((x) => reasonOf(x) === r).length})`])].map(([v, t]) => el('option', { value: v, textContent: t })));
          select.value = reason;
          return [select];
        },
        describe: (add) => { if (reason) add(reason, () => { reason = ''; }); },
        clear: () => { reason = ''; },
      };
      view = window.SRW.buildFilteredPagedList({
        filters: ['search', 'description', 'dates', 'providers'], extraFilters, perPage: 50, emptyText: 'None.', bulkBar: bulk.node,
        onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
        fetchPage: async (f, page, perPage) => {
          matching = window.SRW.filterLocally(items.filter((x) => !reason || reasonOf(x) === reason), view.state, fields);
          if (importAll) {
            const n = bulkOf().length;
            importAll.textContent = `Import all ${n}`;
            importAll.disabled = !n;
          }
          return { total: matching.length, items: matching.slice((page - 1) * perPage, page * perPage) };
        },
        renderItems: (page) => { pageRows = page; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, page.map((x) => itemRow(x, kind, root, bulk.checkbox(x)))); },
      });
      g.appendChild(view.node);
      view.reset();
      return g;
    }

    const section = el('div', { className: 'srw-settings-section' }, [
      el('h3', { textContent: 'Import folder' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Brings the files of the temporary source folders (the list below; "Add folder" picks one, also a folder Stash does not know yet) into the library: '
          + 'identify by fingerprint at StashDB/ThePornDB, apply the provider\'s metadata (VR files get the "Virtual Reality" tag), '
          + 'move to the naming scheme. Only .funscript/.srt/.vtt move along; jpg/nfo/txt/url/rar go to the recycle bin (7 days); '
          + 'empty folders are removed, the source folder itself stays. Files no fingerprint knows stay put until you pick a match.',
      }),
      el('div', { className: 'srw-toolbar' }, [
        window.SRW.iconButton('button', 'faRotate', 'Reload', { className: 'srw-btn', title: 'Reload: ask again, the list shown is a kept one', onClick: loadSources }),
        window.SRW.iconButton('button', 'faFolderPlus', 'Add folder', { className: 'srw-btn', onClick: openAddFolder }),
        status,
      ]),
      sourcesSlot,
      resultSlot,
    ]);
    loadSources(); // the list loads itself; the last analysis comes back with it
    return section;
  }

  // ==================== Movies & groups (2026-09-29, api/library_movies.py) ====================
  // A Stash list that loads itself when it is opened and again when it is older than a minute (v0.169.0); "Refresh" loads it at once.
  // loadFn() returns the status text on success or false after it has shown an error itself; the load time is added to the text.
  // A line that says what is being read, with the spinner every busy text has (v0.290.1).
  function busyNote(tag, text) {
    const node = window.SRW.el(tag, { className: 'srw-hint' });
    window.SRW.setBusy(node, text);
    return node;
  }

  function autoLoader(statusEl, loadFn) {
    let at = 0; let busy = false;
    return async function run(force = false) {
      if (busy || (!force && at && Date.now() - at < 60000)) return;
      busy = true;
      window.SRW.setBusy(statusEl, ' loading…');
      try {
        const text = await loadFn();
        if (text !== false) {
          at = Date.now();
          statusEl.textContent = `${text} (loaded ${new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })})`;
        }
      } catch (e) {
        statusEl.textContent = ` error: ${e.message}`;
      } finally { busy = false; }
    };
  }

  // Unidentified scenes (v0.170.0): scenes without any provider id outside the film folders. "Check fingerprints" is a DRY RUN (StashDB, exact
  // fingerprints, 40 scenes per request, nothing is written); only the clear matches can then be assigned. Everything else goes to Review >
  // Identify Scene, which has the name search, ThePornDB, playing and the other tools.
  // Two lists, as tabs (v0.290.0): files nobody knows, and scenes another provider identified that lack the StashDB id (nothing to do there
  // until a check finds them at StashDB).
  function buildUnidentifiedPage() {
    const { el } = window.SRW;
    const panes = [['none', 'No ID', {}], ['partial', 'StashDB ID missing', { partial: true }]].map(([key, label, opts]) => {
      const countEl = el('span');
      return { key, label: () => `${label}${countEl.textContent}`, watch: countEl, pane: buildUnidentifiedArea({ ...opts, countEl }) };
    });
    return el('div', {}, [window.SRW.buildPaneTabs(panes, 'srw:unidentified-tab'), ...panes.map((x) => x.pane)]);
  }

  function buildUnidentifiedArea(opts = {}) {
    const { el, confirmInline, notify } = window.SRW;
    const partial = Boolean(opts.partial); // the tab of the scenes that have another provider's id, but no StashDB id
    let items = [];
    let inReview = 0;
    const results = {}; // scene id -> check result
    let resultFilter = '';
    const status = el('span', { className: 'srw-key-status' });
    const summary = el('div', { className: 'srw-hint' });
    // The "show:" choice: one result class, "any match" (every checked file StashDB knows something about: not "no match"), or "not checked yet".
    let showAccepted = false; // "Good as it is" scenes are hidden until Filters > Show accepted
    const hidden = (x) => Boolean(x.accepted) && !showAccepted;
    // Parked files (_UNMATCHED) are looked at separately: they wait until somebody can identify them (v0.299.0).
    const isParked = (x) => /\/_UNMATCHED(\/|$)/.test(x.folder);
    let place = 'open';
    const inPlace = (x) => place === 'all' || isParked(x) === (place === 'parked');
    let withoutTitle = false;
    const passesResult = (x) => {
      if (hidden(x) || !inPlace(x) || (withoutTitle && x.title)) return false;
      if (!resultFilter) return true;
      const r = results[x.id];
      if (resultFilter === 'unchecked') return !r;
      if (resultFilter === 'matched') return Boolean(r) && r.state !== 'none';
      return Boolean(r) && r.state === resultFilter;
    };
    const STATE_LABEL = { unique: 'clear match', ambiguous: 'several matches', name: 'name match', held: 'already in your library', shared: 'two files, one match', none: 'no match' };
    // "Result" sits behind "Filters" like every filter that narrows one list; each choice says how many it would show.
    const RESULTS = [['', 'all'], ['matched', 'any match (not “no match”)'], ['unchecked', 'not checked yet'], ['unique', 'clear match'],
      ['ambiguous', 'several matches'], ['held', 'already in your library'], ['shared', 'two files, one match'], ['none', 'no match']];
    let filterSel = null;
    const countResults = () => {
      if (!filterSel) return;
      const chosen = resultFilter;
      RESULTS.forEach(([value, text], i) => {
        resultFilter = value;
        filterSel.options[i].textContent = `${text} (${items.filter(passesResult).length})`;
      });
      resultFilter = chosen;
    };
    const extraFilters = {
      label: 'Result',
      nodes: (changed) => {
        filterSel = el('select', { title: 'What the fingerprint check found', onChange: (e) => { resultFilter = e.target.value; changed(); } },
          RESULTS.map(([v, t]) => el('option', { value: v, textContent: t })));
        filterSel.value = resultFilter;
        countResults();
        return [filterSel];
      },
      also: (changed) => [
        el('label', { className: 'srw-bulk-page-select', title: 'Only the scenes that have no title either (Stash lists them as “Scene <number>”)' }, [
          el('input', { type: 'checkbox', checked: withoutTitle, onChange: (e) => { withoutTitle = e.target.checked; changed(); } }), ' Without title']),
        ...(partial ? [el('label', { title: 'Also list the scenes you accepted without a StashDB id' }, [
          el('input', { type: 'checkbox', checked: showAccepted, onChange: (e) => { showAccepted = e.target.checked; changed(); updateSummary(); } }),
          ' Show accepted'])] : [])],
      describe: (add) => {
        if (withoutTitle) add('Without title', () => { withoutTitle = false; });
        if (resultFilter) add(RESULTS.find(([v]) => v === resultFilter)[1], () => { resultFilter = ''; });
        if (showAccepted) add('Accepted shown', () => { showAccepted = false; updateSummary(); });
      },
      clear: () => { resultFilter = ''; showAccepted = false; withoutTitle = false; updateSummary(); },
    };
    // Every action works on one row or on the ticked ones (v0.299.0); the toolbar only reloads.
    let view = null;
    let bulk = null;
    let pageRows = [];
    const ticked = new Map();
    const selection = {
      has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
      items: () => [...ticked.values()], get size() { return ticked.size; },
    };
    const redraw = () => { view.reload(); updateSummary(); };
    const remove = (id) => { items = items.filter((i) => i.id !== id); ticked.delete(id); };
    const nameOf = (x) => x.title || x.file;

    async function accept(rows, accepted) {
      window.SRW.setBusy(status, `saving ${rows.length} scene(s)…`);
      try {
        const res = await window.SRW.runOp('compare_unidentified_accept', { scene_ids: rows.map((x) => x.id), accepted });
        if (res.error) { status.textContent = ` error: ${res.error}`; return; }
        const done = new Set(res.ids || []);
        rows.forEach((x) => { if (done.has(x.id)) { x.accepted = accepted; ticked.delete(x.id); } });
        status.textContent = accepted ? ` ${done.size} accepted` : ` ${done.size} put back`;
        redraw();
      } catch (e) { status.textContent = ` error: ${e.message}`; }
    }
    async function check(rows) {
      try {
        for (let i = 0; i < rows.length; i += 120) {
          window.SRW.setBusy(status, ` checking ${Math.min(i + 120, rows.length)} / ${rows.length}…`);
          const r = await window.SRW.runOp('compare_unidentified_check', { scene_ids: rows.slice(i, i + 120).map((x) => x.id) });
          if (r.error) throw new Error(r.error);
          Object.assign(results, r.results || {});
          redraw();
        }
        status.textContent = ' check done';
      } catch (e) { status.textContent = ` error: ${e.message}`; }
    }
    async function assign(rows) {
      let done = 0; const failed = [];
      for (let i = 0; i < rows.length; i += 20) {
        window.SRW.setBusy(status, ` assigning ${Math.min(i + 20, rows.length)} / ${rows.length}…`);
        const res = (await window.SRW.runOp('compare_unidentified_apply', { scene_ids: rows.slice(i, i + 20).map((x) => x.id) })).results || {};
        Object.entries(res).forEach(([sid, one]) => { if (one.ok) { done += 1; delete results[sid]; remove(sid); } else failed.push(one.error); });
      }
      status.textContent = ` ${done} assigned${failed.length ? `, ${failed.length} failed: ${failed[0]}` : ''}`;
      redraw();
    }
    // Review tag on; the scene leaves this list. Returns the error, or nothing.
    async function toReview(x) {
      const res = await window.SRW.runOp('compare_review_add', { scene_id: x.id });
      if (res.error) return res.error;
      remove(x.id);
      return null;
    }
    // Like Review's "Move to _UNMATCHED" (v0.228.3): the tag it needs is added and taken off by the move itself. The row moves to "Parked".
    async function park(x) {
      const res = await window.SRW.runOp('compare_park', { scene_id: x.id });
      if (res.error) return res.error;
      x.folder = (res.path || `${x.folder}/_UNMATCHED/x`).replace(/\/[^/]*$/, '');
      ticked.delete(x.id);
      return null;
    }
    async function each(rows, what, step) {
      const failed = [];
      for (let i = 0; i < rows.length; i += 1) {
        window.SRW.setBusy(status, ` ${what} ${i + 1} / ${rows.length}…`);
        const error = await step(rows[i]);
        if (error) failed.push(`#${rows[i].id}: ${error}`);
      }
      status.textContent = ` ${rows.length - failed.length} done${failed.length ? `, ${failed.length} failed: ${failed[0]}` : ''}`;
      redraw();
    }
    const ask = (btn, question, run) => window.SRW.confirmInline(btn, question, run);
    // The id another provider gave the scene is not this file: id off (backup first), on to Review: Identify.
    async function wrong(x) {
      const res = await window.SRW.runOp('compare_unidentified_wrong', { scene_id: x.id });
      if (res.error) return res.error;
      delete results[x.id];
      remove(x.id);
      inReview += 1;
      return null;
    }
    const WRONG_TEXT = 'The provider id is removed (the old state is saved to the backup file) and the scene goes to Review: Identify. Title, date and performers stay: correct them there.';
    // By name at StashDB: for files the fingerprint does not know (another version of the scene).
    const searchable = (x) => ['none', 'name'].includes((results[x.id] || {}).state || 'none');
    async function search(rows) {
      let searched = 0; let hits = 0;
      try {
        for (let i = 0; i < rows.length; i += 10) {
          window.SRW.setBusy(status, ` searching ${Math.min(i + 10, rows.length)} / ${rows.length}…`);
          const r = await window.SRW.runOp('compare_unidentified_search', { scene_ids: rows.slice(i, i + 10).map((x) => x.id) });
          if (r.error) throw new Error(r.error);
          Object.assign(results, r.results || {});
          searched += r.searched || 0;
          hits += Object.values(r.results || {}).filter((e) => e.state === 'name').length;
          redraw();
        }
        status.textContent = ` name search: ${searched} searched, ${hits} with a name match`;
        return hits;
      } catch (e) { status.textContent = ` error: ${e.message}`; return null; }
    }
    const actions = [
      { label: (n) => `Check fingerprint ${n}`, icon: 'faFingerprint', primary: true, title: 'Asks which scene each file is; nothing is changed',
        run: (rows) => check(rows) },
      { label: (n) => `Search by name ${n}`, icon: 'faMagnifyingGlass', title: 'Asks StashDB by title, performer and folder name, for files without a fingerprint match',
        accepts: searchable, run: (rows) => search(rows) },
      { label: (n) => `Assign clear match ${n}`, icon: 'faCircleCheck', title: 'Puts the matched scene on the files that matched exactly one',
        accepts: (x) => (results[x.id] || {}).state === 'unique',
        run: (rows, btn) => ask(btn, `Assign the matched scene to ${rows.length} file(s)? Files without any id get title, date, studio, performers and tags; files with another provider’s id only get the StashDB id. Each old state is saved to the backup file first.`, () => assign(rows)) },
      ...(partial ? [{
        label: (n) => `Wrong data ${n}`, icon: 'faEraser', title: 'The title / id these scenes carry is not what the file shows',
        run: (rows, btn) => ask(btn, `${rows.length} scene(s): ${WRONG_TEXT}`, () => each(rows, 'removing', wrong)),
      }] : []),
      ...(partial ? [true, false].map((accepted) => ({
        label: (n) => (accepted ? `Good as it is ${n}` : `Put back ${n}`), icon: accepted ? 'faCircleCheck' : 'faRotateLeft',
        title: accepted ? 'These scenes do not need a StashDB id: take them off this list' : 'Back on this list',
        accepts: (x) => Boolean(x.accepted) !== accepted,
        run: (rows, btn) => ask(btn, accepted ? `Accept ${rows.length} scene(s) without a StashDB id?` : `Put ${rows.length} scene(s) back?`, () => accept(rows, accepted)),
      })) : [
        { label: (n) => `Send to Review: Identify ${n}`, icon: ['faTag', 'faPlus'], title: 'Adds the review tag; they leave this list',
          run: (rows, btn) => ask(btn, `Send ${rows.length} scene(s) to Review: Identify?`, () => each(rows, 'sending', toReview)) },
        { label: (n) => `Park in _UNMATCHED ${n}`, icon: 'faBoxArchive', title: 'Moves the files to _UNMATCHED; scene and data stay',
          accepts: (x) => !isParked(x),
          run: (rows, btn) => ask(btn, `Move the file(s) of ${rows.length} scene(s) to scenes/_UNMATCHED? Scenes and data stay; backups are made.`, () => each(rows, 'parking', park)) },
      ]),
    ];
    const listed = () => {
      const q = ((view && view.state.search) || '').toLowerCase();
      return items.filter((x) => passesResult(x) && (!q || `${x.file} ${x.folder} ${x.title}`.toLowerCase().includes(q)));
    };
    bulk = window.SRW.buildBulkDismissBar({
      noDismiss: true, selection, keyOf: (x) => x.id, pick: (x) => x, noun: 'scenes',
      getPage: () => pageRows, getTotal: () => listed().length, loadAll: async () => listed(),
      onDone: () => {}, redraw: () => view.reload(), extraActions: actions,
    });

    // Several matches: the file and every match side by side, then take one, or say which ones are wrong.
    async function compareMatches(x) {
      const HEADINGS = { name: 'Found by name: is it this one?', held: 'Already in your library: is it really this one?' };
      const dialog = openMatchDialog(HEADINGS[(results[x.id] || {}).state] || 'Several matches: which one is it?', nameOf(x));
      const { modal } = dialog;
      let right = null;
      const link = (url, child) => (url ? el('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, [child]) : child);
      const show = async () => {
        right.replaceChildren(busyNote('p', 'Asking the providers…'));
        const r = await window.SRW.runOp('compare_unidentified_matches', { scene_id: x.id });
        if (r.error) { right.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${r.error}` })); return; }
        const cards = (r.matches || []).map((m) => {
          const take = window.SRW.iconButton('button', 'faCheck', 'That’s it', { className: 'srw-btn srw-btn-sm srw-btn-primary', disabled: Boolean(m.held_by_scene) || undefined,
            title: m.held_by_scene ? `Held by scene #${m.held_by_scene}` : 'Give your scene this id: title, date, studio, performers and tags are filled in' });
          take.addEventListener('click', (e) => ask(e.currentTarget, `Put “${m.title || m.provider_id}” on this file? Title, date, studio, performers and tags are filled in; the old state is saved to the backup file.`, async () => {
            take.disabled = true;
            const res = await window.SRW.runOp('compare_unidentified_choose', { scene_id: x.id, provider: m.provider, provider_id: m.provider_id });
            if (res.error) { take.disabled = false; window.SRW.notify('Unidentified scenes', res.error, 'error'); return; }
            delete results[x.id]; remove(x.id); modal.close(); redraw();
            window.SRW.notify('Unidentified scenes', `Scene #${x.id} is now “${res.title || m.title}”.`, 'success');
          }));
          const no = window.SRW.iconButton('button', 'faXmark', 'Not this one', { className: 'srw-btn srw-btn-sm', title: 'Not this one: the match is wrong and is not offered for this file again' });
          no.addEventListener('click', async () => {
            no.disabled = true;
            const args = { scene_id: x.id, provider: m.provider, provider_id: m.provider_id };
            const res = await window.SRW.runOp('compare_unidentified_reject', args);
            if (res.error) { no.disabled = false; window.SRW.notify('Unidentified scenes', res.error, 'error'); return; }
            if (res.result) results[x.id] = res.result;
            redraw(); show();
            window.SRW.dismissedNotice('Not this one', `“${m.title || m.provider_id}” is not offered for scene #${x.id} again.`,
              () => window.SRW.runOp('compare_unidentified_reject', { ...args, undo: true }), () => load());
          });
          return matchCard({ provider: m.provider, url: m.url, image: m.image_url, title: m.title || m.provider_id,
            studio: m.studio, date: m.date, minutes: m.minutes, cast: m.performers,
            verdicts: matchVerdicts({ minutes: m.minutes, date: m.date, title: m.title }, { minutes: x.minutes, date: r.date, title: x.title, file: x.file }),
            notes: [m.held_by_scene ? el('div', { className: 'srw-held-note' }, [`Another scene of yours has this id: `,
              el('a', { href: `/scenes/${m.held_by_scene}`, target: '_blank', rel: 'noopener noreferrer', textContent: `#${m.held_by_scene} open in Stash` }),
              '. Play both: if your file is a different video, “Not this one”.']) : null],
            actions: [take, no] });
        });
        right.replaceChildren(
          el('div', { className: 'srw-hint', textContent: cards.length ? `${cards.length} match(es). Play the video and check the performers; at most one is right.` : 'No match left.' }),
          ...(partial && r.state === 'name' ? [el('div', { className: 'srw-hint', textContent: 'The search went by the title and names the scene already carries. If those are wrong, the matches are too: go by what the video shows.' })] : []),
          ...((r.matches || []).length > 1 ? [el('div', { className: 'srw-wf-options' }, [rejectAll((r.matches || []).map((m) => ({ scene_id: x.id, provider: m.provider, provider_id: m.provider_id })),
            async (args) => { const res = await window.SRW.runOp('compare_unidentified_reject', args); if (res.result) results[x.id] = res.result; return res; },
            () => { redraw(); show(); },
            (args) => window.SRW.runOp('compare_unidentified_reject', { ...args, undo: true }), () => load())])] : []),
          ...cards);
      };
      right = dialog.show({ sceneId: x.id, path: `${x.folder}/${x.file}`, seconds: (x.minutes || 0) * 60 });
      // what concerns your file, not one of the matches
      right.srwFile.appendChild(el('div', { className: 'srw-wf-options' }, [partial
        ? window.SRW.compareOption(window.SRW.iconButton('button', 'faEraser', 'Wrong data', { className: 'srw-btn',
          onClick: (e) => confirmInline(e.currentTarget, WRONG_TEXT, async () => {
            const error = await wrong(x); if (error) { window.SRW.notify('Unidentified scenes', error, 'error'); return; } modal.close(); redraw(); }) }),
        'The title / id your scene carries is not what this video shows: remove the id and send the scene to Review: Identify.')
        : window.SRW.compareOption(window.SRW.iconButton('button', ['faTag', 'faPlus'], 'Send to Review: Identify', { className: 'srw-btn',
          onClick: async () => { const error = await toReview(x); if (error) { window.SRW.notify('Unidentified scenes', error, 'error'); return; } modal.close(); redraw(); } }),
        'None of them fits this file, or you want to compare it with a scene you have: the name search and the other tools are there.')]));
      show();
    }

    const emptyText = partial ? 'No scene lacks only the StashDB id.' : 'No unidentified scenes.';
    view = window.SRW.buildFilteredPagedList({
      filters: ['search'], extraFilters, perPage: 50, emptyText, bulkBar: bulk.node,
      onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
      fetchPage: window.SRW.localPageFetcher(
        () => items.filter(passesResult),
        { text: (x) => `${x.file} ${x.folder} ${x.title}` }),
      reuseRows: true, rowSig: (x) => JSON.stringify([results[x.id] || null, Boolean(x.accepted), ticked.has(x.id), x.folder]),
      renderItems: (page) => { pageRows = page; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, page.map((x) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        const r = results[x.id];
        const sdbLink = (m) => el('a', { href: window.SRW.sceneUrl(m.provider || 'stashdb', m.id), target: '_blank', rel: 'noopener noreferrer', textContent: m.title || m.id });
        const busy = async (text, step) => {
          window.SRW.setBusy(rowStatus, ` ${text}…`);
          const error = await step(x);
          if (error) { rowStatus.textContent = ` error: ${error}`; return; }
          rowStatus.textContent = '';
          redraw();
        };
        const checkOne = window.SRW.iconButton('button', 'faFingerprint', 'Check fingerprint', {
          title: r ? 'Ask again which scene this file is (nothing is changed)' : 'Ask which scene this file is (nothing is changed)',
          onClick: async () => { window.SRW.setBusy(rowStatus, ' checking…'); await check([x]); rowStatus.textContent = ''; } });
        // The row layout of the Wishlist / Stuck lists (v0.238.7): the text on the left, the buttons in one column on the right, never wrapped.
        return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
          bulk.checkbox(x),
          el('span', { className: 'srw-release-title', textContent: nameOf(x) }),
          el('span', { className: 'srw-release-date', textContent: [x.studio_folder, x.minutes ? `${x.minutes} min` : null, x.height ? `${x.height}p` : null, x.mb ? `${x.mb} MB` : null, x.has ? `has ${x.has.join(', ')}, no StashDB id` : null].filter(Boolean).join(' · ') }),
          r ? el('div', { className: 'srw-unid-result' }, [el('span', { className: `srw-unid-state srw-unid-${r.state}`, textContent: STATE_LABEL[r.state] || r.state }),
            ...r.matches.map((m) => el('span', {}, [' ', sdbLink(m)])),
            r.held_by ? el('span', { className: 'srw-hint', textContent: ` scene ${r.held_by} has it` }) : null]) : null,
          el('div', { className: 'srw-hint srw-unid-path', textContent: x.folder }),
          x.accepted ? el('span', { className: 'srw-unid-state srw-unid-held', textContent: 'accepted' }) : null,
          window.SRW.buildStashLink('scene', x.id, 'Play in Stash'),
          searchable(x) ? window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search by name', {
            title: 'Asks StashDB by title, performer and folder name; a hit is only offered to compare',
            // without a hit the row stays as it is (and is not drawn again): end its busy circle here
            onClick: async () => { window.SRW.setBusy(rowStatus, ' searching…'); const hits = await search([x]); rowStatus.textContent = hits === 0 ? ' no name match' : ''; } }) : null,
          r && ['ambiguous', 'name', 'held'].includes(r.state) ? window.SRW.iconButton('button', 'faCodeCompare', 'Compare and decide', { className: 'srw-btn srw-btn-sm srw-btn-primary',
            title: 'Play the file next to the matches and take the right one', onClick: () => compareMatches(x) }) : null,
          r && r.state === 'unique' ? window.SRW.iconButton('button', 'faCheck', 'Assign', { className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Assign: give the file this scene',
            onClick: (e) => confirmInline(e.currentTarget, x.has ? `Add the StashDB id of “${r.matches[0].title}” to this scene? Nothing else changes; the old state is saved to the backup file.` : `Put the ${window.SRW.providerLabel(r.matches[0].provider || 'stashdb')} scene “${r.matches[0].title}” on this file? Title, date, studio, performers and tags are filled in; the old state is saved to the backup file.`, () => assign([x])) }) : null,
          checkOne,
          !partial ? null : window.SRW.iconButton('button', 'faEraser', 'Wrong data', {
            title: 'The title / id this scene carries is not what the file shows: remove the id and send it to Review: Identify',
            onClick: (e) => confirmInline(e.currentTarget, `"${nameOf(x)}": ${WRONG_TEXT}`, () => busy('removing', wrong)) }),
          !partial ? null : window.SRW.iconButton('button', x.accepted ? 'faRotateLeft' : 'faCircleCheck', x.accepted ? 'Put back' : 'Good as it is', {
            title: x.accepted ? 'Back on this list (removes the tag “Accepted: no StashDB ID”)'
              : 'This scene does not need a StashDB id: take it off this list (adds the tag “Accepted: no StashDB ID”, nothing else changes)',
            onClick: () => accept([x], !x.accepted) }),
          x.has ? null : window.SRW.iconButton('button', ['faTag', 'faPlus'], 'Send to Review: Identify', {
            title: 'Adds the tag “Review: Identify Scene” (nothing else changes); the tools to identify it are there',
            onClick: () => busy('sending', toReview) }),
          x.has || isParked(x) ? null : window.SRW.iconButton('button', 'faBoxArchive', 'Park in _UNMATCHED', {
            className: 'srw-btn srw-btn-sm',
            title: 'Moves the file to scenes/_UNMATCHED/<its folders> until it can be identified; the Stash scene and its data stay (a backup is made)',
            onClick: (e) => confirmInline(e.currentTarget, `Move the file of "${nameOf(x)}" to scenes/_UNMATCHED? The scene and its data stay; a backup is made.`, () => busy('parking', park)),
          }),
          rowStatus,
        ]), {});
      })); },
    });

    const PLACES = [['open', 'Not parked'], ['parked', 'Parked'], ['all', 'All']];
    const placeBtns = PLACES.map(([value, label]) => {
      const b = el('button', { className: 'srw-btn srw-btn-sm', textContent: label });
      b.addEventListener('click', () => { place = value; ticked.clear(); view.reset(); updateSummary(); });
      return { value, label, b };
    });
    const shownItems = () => items.filter((i) => !hidden(i) && inPlace(i));
    const count = (state) => shownItems().filter((i) => (results[i.id] || {}).state === state).length;
    function updateSummary() {
      const open = items.filter((i) => !i.accepted);
      const acceptedCount = items.length - open.length;
      const visible = items.filter((i) => !hidden(i));
      const parked = visible.filter(isParked).length;
      const numbers = { open: visible.length - parked, parked, all: visible.length };
      placeBtns.forEach((p) => { p.b.textContent = `${p.label} (${numbers[p.value]})`; p.b.classList.toggle('srw-btn-primary', p.value === place); });
      const checked = shownItems().filter((i) => results[i.id]).length;
      const when = shownItems().map((i) => (results[i.id] || {}).checked_at).filter(Boolean).sort();
      summary.textContent = (partial ? `${open.length} scene(s) identified elsewhere, without a StashDB id${acceptedCount ? ` (${acceptedCount} accepted: Filters > Show accepted)` : ''}`
        : `${items.length} scene(s) without a provider id`)
        + (inReview && !partial ? ` (${inReview} more are already in Review: Identify)` : '')
        + (checked ? ` — shown here: ${checked} checked${when.length ? ` (last ${when[when.length - 1]} UTC, oldest ${when[0].slice(0, 10)})` : ''}: ${count('unique')} clear, ${count('ambiguous')} several matches, ${count('name')} name match, ${count('held')} already in your library, ${count('shared')} two files / one match, ${count('none')} no match` : '');
      window.dispatchEvent(new Event('srw:counts-changed'));
      if (opts.countEl) opts.countEl.textContent = ` (${open.length})`;
      countResults();
    }
    // The list is kept by the sidecar (v0.241.6): opening the page reads it at once; "Reload" asks Stash again. Identified / sent scenes leave it on their own.
    let forceFresh = false;
    async function load() {
      const fresh = forceFresh;
      forceFresh = false;
      const r = await window.SRW.runOp('compare_unidentified', { refresh: fresh });
      if (r.error) { status.textContent = ` error: ${r.error}`; return false; }
      items = (r.scenes || []).filter((x) => (partial ? Boolean(x.has) : !x.has));
      inReview = r.in_review || 0;
      ticked.clear();
      Object.keys(results).forEach((k) => delete results[k]);
      Object.assign(results, r.checks || {}); // the stored results of the last checks (they survive a reload)
      view.reset(); updateSummary();
      return ` ${items.length} scene(s)${r.listed_at ? `, listed ${new Date(`${r.listed_at.replace(' ', 'T')}Z`).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}` : ''}`;
    }
    const loader = autoLoader(status, load);
    const pane = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: partial
        ? 'Scenes another provider has identified, but without a StashDB id. “Check fingerprint” asks StashDB which scene each file is; only a clear match gets “Assign”. “Search by name” looks by title, performer, studio and date for what the fingerprint does not know; you compare and decide. Both add only the StashDB id and change nothing else.'
        : 'Files in your scene folders that Stash has no StashDB / ThePornDB id for (the film folders and the import folder are left out). '
          + '“Check fingerprint” asks StashDB (and ThePornDB, for what StashDB does not know) which scene each file is, by exact fingerprint, and changes nothing (the results are kept). '
          + '“Search by name” asks StashDB by title and folder name for files the fingerprint does not know. One match can be assigned, several or name matches can be compared; the rest go to Review: Identify (name search, ThePornDB, playing). Tick rows to do any of this for several at once.' }),
      el('div', { className: 'srw-toolbar' }, [el('span', { className: 'srw-view-toggle' }, placeBtns.map((p) => p.b)),
        window.SRW.iconButton('button', 'faRotate', 'Reload', { title: 'Reload: read the list from Stash again (it is kept until then; scenes you identify or send to Review leave it at once)', onClick: () => { forceFresh = true; loader(true); } }), status]),
      summary,
      view.node,
    ]);
    updateSummary();
    loader();
    return pane;
  }

  // Not organized (v0.248.0, v0.299.0): scenes that HAVE a StashDB / ThePornDB id but are not marked Organized. What has no id at all is on
  // Unidentified scenes only.
  function buildNotOrganizedArea() {
    const { el } = window.SRW;
    const pane = buildUnorganizedPane();
    setTimeout(() => pane.srwLoad(), 0);
    return pane; // the breadcrumb above names the page
  }

  function buildUnorganizedPane() {
    const { el } = window.SRW;
    let items = [];
    let loaded = false;
    // Several scenes at once, as on the other pages: a checkbox per row, "select this page", "select all N matching", a bulk bar. The Organized flag may
    // move the file (the hook), so every marking shows the planned renames / moves first.
    let pageRows = [];
    const ticked = new Map();
    const selection = {
      has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
      items: () => [...ticked.values()], get size() { return ticked.size; },
    };
    const status = el('span', { className: 'srw-key-status' });
    // What a scene needs before it is organized (a description is nice to have): without a PHASH, a studio or outside _UNMATCHED the Organized
    // hook leaves the file where it is, so such a scene is not "ready" either.
    const REASONS = [['title', 'missing title'], ['performer', 'missing performer'], ['studio', 'missing studio'], ['phash', 'missing PHASH'], ['group', 'missing group'],
      ['parked', 'parked in _UNMATCHED']];
    // A movie scene (it has a group or lies in a movie folder) without a group must not be marked: the hook would move it among the single scenes.
    const noGroup = (x) => !!x.movie && !(x.groups || []).length;
    const missingOf = (x) => [x.title ? null : 'title', (x.performers || []).length ? null : 'performer', x.studio ? null : 'studio',
      x.phash === false ? 'phash' : null, noGroup(x) ? 'group' : null, /\/_UNMATCHED(\/|$)/.test(x.folder) ? 'parked' : null].filter(Boolean);
    const reasonText = (x) => {
      const m = missingOf(x);
      const names = m.filter((k) => k !== 'parked').map((k) => (k === 'phash' ? 'PHASH' : k));
      return [names.length ? `missing: ${names.join(', ')}` : null, m.includes('parked') ? 'parked in _UNMATCHED' : null].filter(Boolean).join(' · ');
    };
    let reason = ''; // Filters > Result: '' all | 'ready' | one of REASONS
    const hasReason = (x, value) => !value || (value === 'ready' ? !missingOf(x).length : missingOf(x).includes(value));
    let readiness = ''; // '' all | 'ready' | 'missing'
    // Scenes | Movies at the head of the page, looking and remembered like on the other pages. Settings > Content with one area only: no choice.
    let kind = 'scenes';
    let kindSwitch = null;
    const ofKind = () => items.filter((x) => !!x.movie === (kind === 'movies'));
    const inReadiness = (x) => hasReason(x, reason) && (!readiness || (missingOf(x).length === 0) === (readiness === 'ready'));
    const readyBtns = [['', 'All'], ['ready', 'Ready'], ['missing', 'Missing something']].map(([value, label]) => {
      const b = el('button', { className: 'srw-btn srw-btn-sm', textContent: label });
      b.addEventListener('click', () => { readiness = value; ticked.clear(); view.reset(); updateCount(); });
      return { value, label, b };
    });
    // The normal filter bar (search incl. description and tags, date range, providers); "matching" is exactly what these filters leave.
    const fields = {
      text: (x) => `${x.title} ${x.file} ${x.folder} ${x.studio} ${(x.performers || []).join(' ')}`, date: (x) => x.date, description: (x) => x.details, tags: (x) => (x.tags || []).join(' '),
      // a scene with ids of two providers passes when either of them is ticked
      provider: (x) => (x.providers.find((p) => window.SRW.providerOn(view.state.providers, p.key)) || x.providers[0] || {}).key,
    };
    const matching = () => (view ? window.SRW.filterLocally(ofKind().filter(inReadiness), view.state, fields) : []); // the bar asks before the list exists
    const changed = () => { updateCount(); window.dispatchEvent(new Event('srw:counts-changed')); };
    const drop = (ids) => { const set = new Set(ids); items = items.filter((x) => !set.has(x.id)); ids.forEach((id) => ticked.delete(id)); view.reload(); changed(); };
    let view = null;
    const bulk = window.SRW.buildBulkDismissBar({
      noDismiss: true, selection, keyOf: (x) => x.id, pick: (x) => x, noun: 'scenes',
      getPage: () => pageRows, getTotal: () => matching().length, loadAll: async () => matching(),
      onDone: () => {}, redraw: () => view.reload(),
      extraActions: [{ label: (n) => `Mark organized ${n}`, icon: 'faSquareCheck', primary: true,
        title: 'Shows first what happens to the files (rename / move), at most 200 at a time', run: (rows) => preview(rows, null, null) }],
    });
    const RESULTS = [['', 'all'], ['ready', 'ready'], ...REASONS];
    let reasonSel = null;
    const countReasons = () => {
      if (reasonSel) RESULTS.forEach(([value, text], i) => { reasonSel.options[i].textContent = `${text} (${ofKind().filter((x) => hasReason(x, value)).length})`;
        reasonSel.options[i].hidden = value === 'group' && kind !== 'movies'; });
    };
    const extraFilters = {
      label: 'Result',
      nodes: (apply) => {
        reasonSel = el('select', { title: 'Ready, or what keeps a scene from being organized', onChange: (e) => { reason = e.target.value; ticked.clear(); apply(); } },
          RESULTS.map(([v, t]) => el('option', { value: v, textContent: t })));
        reasonSel.value = reason;
        countReasons();
        return [reasonSel];
      },
      describe: (add) => { if (reason) add(RESULTS.find(([v]) => v === reason)[1], () => { reason = ''; }); },
      clear: () => { reason = ''; },
    };
    view = window.SRW.buildFilteredPagedList({
      filters: ['search', 'description', 'dates', 'providers'], extraFilters, perPage: 50, emptyText: 'No scene here.', bulkBar: bulk.node,
      onTotal: (n) => { if (!n) pageRows = []; bulk.update(); },
      fetchPage: async (f, page, perPage) => {
        const all = matching();
        return { total: all.length, items: all.slice((page - 1) * perPage, page * perPage) };
      },
      reuseRows: true, rowSig: (x) => (ticked.has(x.id) ? '1' : '0'),
      renderItems: (page) => { pageRows = page; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list' }, page.map((x) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        const missing = missingOf(x);
        return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
          bulk.checkbox(x),
          el('span', { className: 'srw-release-title', textContent: x.title || x.file }),
          el('span', { className: 'srw-release-date', textContent: [(x.groups || []).length ? `Group: ${x.groups.join(', ')}` : null, x.studio, x.date, (x.performers || []).join(', '), x.minutes ? `${x.minutes} min` : null, x.height ? `${x.height}p` : null, x.mb ? `${x.mb} MB` : null].filter(Boolean).join(' · ') }),
          el('div', { className: 'srw-hint', textContent: x.folder }),
          el('div', { className: 'srw-ready-line' }, [
            ...x.providers.map((p) => window.SRW.providerBadge(p.key, window.SRW.sceneUrl(p.key, p.id))),
            el('span', { className: `srw-verdict srw-verdict-${missing.length ? 'bad' : 'good'}`, textContent: missing.length ? reasonText(x) : 'ready' }),
            x.details ? null : el('span', { className: 'srw-hint', textContent: 'no description' })]),
          window.SRW.buildStashLink('scene', x.id, 'Play in Stash'),
          (() => {
            const mark = window.SRW.iconButton('button', 'faSquareCheck', 'Mark organized', { className: 'srw-btn srw-btn-sm srw-btn-primary',
              title: noGroup(x) ? 'This file lies in a movie folder but has no group: put it into its group first, or use "Single scene" under Movies & groups when it is no movie'
                : 'Mark organized: shows first what happens to the file (rename / move); nothing changes until you confirm there',
              onClick: (e) => preview([x], e.currentTarget, rowStatus) });
            if (noGroup(x)) mark.disabled = true;
            return mark;
          })(),
          rowStatus,
        ]), {});
      })); },
    });
    // What the Organized hook would do with one file (organized_plan): Now / After, or why nothing moves.
    function planLines(res) {
      if (res.new) {
        const out = [el('div', { textContent: `Now:  ${res.old}` }), el('br'), el('div', { textContent: `After: ${res.new}` })];
        if (res.hook !== 'on') out.push(el('div', { textContent: `The Organized hook is “${res.hook}”: the file is NOT moved now.` }));
        if (res.blocked) out.push(el('div', { textContent: `Held back: ${res.blocked}` }));
        return out;
      }
      return [el('div', { textContent: `${res.old} — stays where it is: ${res.note || 'nothing to do'}` })];
    }
    // The preview of one scene (under its row) or of several (the box under the toolbar), then ONE confirmation. `anchor` = the button to hide while
    // the box is open (single scene); rowStatus = where an error is told.
    async function preview(picked, anchor, rowStatus) {
      const say = (t) => { (rowStatus || status).textContent = t; };
      const single = !!anchor; // from a row's button: the preview opens under that row; from the bulk bar (also with one scene) in the box above
      const list = picked.filter((x) => !noGroup(x));
      const locked = picked.length - list.length;
      const lockedText = locked ? `; ${locked} left out: in a movie folder without a group` : '';
      if (!list.length) { say(` nothing to mark${lockedText}`); return; }
      if (list.length > 200) { say(` ${list.length} selected -- 200 or fewer at a time (each one may be moved by the Organized hook)`); return; }
      const plans = {};
      for (let i = 0; i < list.length; i += 50) {
        say(` checking ${Math.min(i + 50, list.length)} / ${list.length}…`);
        Object.assign(plans, (await window.SRW.runOp('compare_unorganized_preview', { scene_ids: list.slice(i, i + 50).map((x) => x.id) })).results || {});
      }
      say('');
      const gone = list.filter((x) => plans[x.id] && plans[x.id].already_organized).map((x) => x.id);
      if (gone.length) drop(gone);
      const left = list.filter((x) => !gone.includes(x.id));
      if (!left.length) { say(` ${gone.length} ${gone.length === 1 ? 'was' : 'were'} organized already and left the list`); return; }
      const errors = left.filter((x) => plans[x.id] && plans[x.id].error);
      if (single && errors.length) { say(` error: ${plans[left[0].id].error}`); return; }
      const hook = (Object.values(plans).find((p) => p && p.hook) || {}).hook || 'off';
      const moves = left.filter((x) => plans[x.id] && plans[x.id].new);
      const box = single
        ? el('div', { className: 'srw-review-candidate srw-plan-box srw-hint', style: 'flex-direction: column; align-items: flex-start; white-space: pre-wrap;' })
        : bulkBox;
      const close = () => { if (single) { box.remove(); anchor.hidden = false; } else bulkBox.innerHTML = ''; };
      const confirmBtn = el('button', { className: 'srw-btn srw-btn-sm srw-btn-primary', textContent: single ? (moves.length ? 'Mark organized and move' : 'Mark organized') : `Mark ${left.length} organized` });
      confirmBtn.addEventListener('click', async () => {
        confirmBtn.disabled = true;
        const done = []; let failed = 0;
        for (let i = 0; i < left.length; i += 20) {
          say(` ${Math.min(i + 20, left.length)} / ${left.length}…`);
          const res = (await window.SRW.runOp('compare_unorganized_set', { scene_ids: left.slice(i, i + 20).map((x) => x.id) })).results || {};
          Object.entries(res).forEach(([sid, one]) => { if (one.ok) done.push(sid); else { failed += 1; if (single) say(` error: ${one.error}`); } });
        }
        close();
        drop(done);
        if (!single) status.textContent = ` ${done.length} marked${failed ? `, ${failed} failed (see History)` : ''}`;
        else if (!failed) say('');
      });
      const buttons = el('div', {}, [confirmBtn, el('button', { className: 'srw-btn srw-btn-sm', textContent: 'Cancel', onClick: close })]);
      if (single) {
        box.append(...planLines(plans[left[0].id]), buttons);
        const row = anchor.closest('li');
        if (!row) { say(' error: could not place the preview'); return; }
        row.appendChild(box);
        anchor.hidden = true; // only once the preview is in place
        return;
      }
      bulkBox.innerHTML = '';
      const body = el('div', { className: 'srw-preview-scroll', style: 'max-height: 320px; overflow: auto;' }, left.map((x) => {
        const p = plans[x.id] || {};
        return el('div', {}, p.new ? [el('div', { textContent: `Now:  ${p.old}` }), el('div', { textContent: `After: ${p.new}` }), p.blocked ? el('div', { textContent: `Held back: ${p.blocked}` }) : null, el('br')]
          : [el('div', { textContent: `${p.old || x.file} — stays: ${p.note || p.error || 'nothing to do'}` })]);
      }));
      bulkBox.append(el('div', { textContent: `${moves.length} file(s) would be renamed / moved, ${left.length - moves.length} stay${hook !== 'on' ? ` (the Organized hook is “${hook}”: nothing is moved now)` : ''}${gone.length ? `; ${gone.length} were organized already and left the list` : ''}${lockedText}:` }), body, buttons);
    }
    const bulkBox = el('div', { className: 'srw-hint' });
    function updateCount() {
      const own = ofKind();
      const n = { '': own.length, ready: own.filter((x) => !missingOf(x).length).length };
      if (kindSwitch && loaded) kindSwitch.setCounts({ scenes: items.filter((x) => !x.movie).length, movies: items.filter((x) => x.movie).length });
      n.missing = n[''] - n.ready;
      countReasons();
      readyBtns.forEach((r) => { r.b.textContent = loaded ? `${r.label} (${n[r.value]})` : r.label; r.b.classList.toggle('srw-btn-primary', r.value === readiness); });
    }
    // Kept by the sidecar: opening the tab reads the list at once, "Reload" asks Stash again.
    async function load(fresh = false) {
      window.SRW.setBusy(status, ' loading…');
      const r = await window.SRW.runOp('compare_unorganized', { refresh: fresh });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      items = r.scenes || [];
      ticked.clear();
      loaded = true;
      status.textContent = r.listed_at ? ` listed ${new Date(`${r.listed_at.replace(' ', 'T')}Z`).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}` : '';
      view.reset(); updateCount();
    }
    const pane = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: 'Scenes that have a StashDB / ThePornDB (or other stash-box) id but are not marked Organized. “Ready” = title, at least one performer, a studio, a PHASH and not parked; a movie also needs its group (Filters > Result shows what is missing). “Mark organized” sets the flag; with the Organized hook switched on (Settings) Stash then moves / renames the file, exactly as for a click in Stash -- the preview before shows how.' }),
      el('div', { className: 'srw-toolbar' }, [el('span', { className: 'srw-view-toggle' }, readyBtns.map((r) => r.b)),
        window.SRW.iconButton('button', 'faRotate', 'Reload', { title: 'Reload: ask Stash again (the list is kept, at most a day)', onClick: () => load(true) }), status]),
      bulkBox,
      view.node,
    ]);
    updateCount();
    const addKindSwitch = async () => {
      const scope = await window.SRW.getContentScope();
      kind = scope === 'both' ? window.SRW_Shell.kind() : scope;
      const page = document.querySelector('#srw-plugin-root .srw-maintenance-area');
      if (!page) return;
      kindSwitch = window.SRW_Shell.kindToggle(kind, (k) => {
        if (k === kind) return;
        window.SRW_Shell.setKind(k);
        kind = k;
        kindSwitch.setActive(k);
        ticked.clear(); bulkBox.innerHTML = '';
        view.reset(); updateCount();
      });
      kindSwitch.row.classList.add('srw-lib-kinds');
      page.prepend(kindSwitch.row); // gone with the page when another tool is opened
    };
    pane.srwLoad = async () => { if (loaded) return; await addKindSwitch(); load(); };
    return pane;
  }

  function buildPerformersArea() {
    const { el, confirmInline } = window.SRW;
    let performers = [];
    let hideWatchlist = false;
    let onlyUnscraped = false; // v0.337.1
    const isShown = (p) => !(hideWatchlist && p.on_watchlist) && !(onlyUnscraped && p.scraped !== false);
    const dropHidden = () => performers.filter((p) => !isShown(p)).forEach((p) => selected.delete(p.id)); // what is not shown is not deleted with the rest
    const wk = window.SRW.watchKind(watchSource); // the watchlist (eye) or Stash's favorites (heart), as Settings says
    // Several cards at once (v0.243.20, tester's hint): a checkbox per card, "select this page", "select all N matching" (the search and the hide switch
    // count), a bulk bar like the one of Upgrade wanted. Removing from the watchlist and deleting go one performer after the other.
    const selected = new Set();
    let pageRows = [];
    let perfView = null;
    const shownPerformers = () => {
      const q = ((perfView && perfView.state.search) || '').trim().toLowerCase();
      return performers.filter((p) => isShown(p) && (!q || p.name.toLowerCase().includes(q)));
    };
    const wkWord = watchSource === 'tag' ? 'watchlist' : 'favorites';
    const perfStatus = el('span', { className: 'srw-key-status' });
    // The shared selection bar (v0.330.0). Deleting cannot be taken back, so nothing here is remembered for "Undo".
    const bulk = window.SRW.buildBulkDismissBar({
      noDismiss: true, noun: 'performers', keyOf: (p) => p.id, pick: (p) => p,
      selection: { has: (k) => selected.has(k), add: (k) => selected.add(k), delete: (k) => selected.delete(k), clear: () => selected.clear(),
        items: () => performers.filter((p) => selected.has(p.id)), get size() { return selected.size; } },
      getPage: () => pageRows, getTotal: () => shownPerformers().length, loadAll: async () => shownPerformers(),
      onDone: () => {}, redraw: () => perfView.reload(),
      extraActions: [
        { label: (n) => `${wk.removeLabel} (${n})`, title: `${wk.removeLabel}: they stay in Stash`, accepts: (p) => p.on_watchlist, skippedWhy: 'not on it:',
          run: (list, btn) => confirmInline(btn, `${wk.removeLabel} for ${list.length} performer(s)? They stay in Stash.`, async () => {
            const r = await runForSelected(list, 'movies_performer_unwatch', (p) => { p.on_watchlist = false; selected.delete(p.id); });
            window.SRW.notify('Performers', `${r.ok} taken off the ${wkWord}${r.errors.length ? `, ${r.errors.length} failed (${r.errors[0]})` : ''}.`, r.errors.length ? 'info' : 'success');
            perfView.reload(); updateSummary();
          }) },
        { label: (n) => `Delete (${n})`, danger: true, title: 'Delete the selected performers from Stash (only possible while a performer has no scene)',
          run: (list, btn) => confirmInline(btn, `Delete ${list.length} performer(s) from Stash${list.some((p) => p.on_watchlist) ? ' (and so from the watchlist)' : ''}? This cannot be undone.`, async () => {
            const gone = new Set();
            const r = await runForSelected(list, 'movies_performer_delete', (p) => { gone.add(p.id); selected.delete(p.id); });
            performers = performers.filter((x) => !gone.has(x.id));
            window.SRW.notify('Performers', `${r.ok} deleted${r.errors.length ? `, ${r.errors.length} failed (${r.errors[0]})` : ''}.`, r.errors.length ? 'info' : 'success');
            perfView.reload(); updateSummary();
          }, { danger: true }) },
      ],
    });
    // One card per performer (v0.238.3, like the Search page's): the picture, the name linking to Stash, a heart badge + accent frame for the ones on the
    // watchlist (a watchlist performer may well have no scene yet), and the actions: take it off the watchlist, or delete it from Stash.
    function buildCard(p) {
      const note = el('span', { className: 'srw-key-status' });
      const card = el('div', { className: `srw-search-card srw-perf-card${p.on_watchlist ? ' srw-perf-card-watched' : ''}${selected.has(p.id) ? ' srw-perf-card-selected' : ''}` });
      const pick = bulk.checkbox(p);
      pick.classList.add('srw-card-check');
      pick.addEventListener('change', () => card.classList.toggle('srw-perf-card-selected', pick.checked));
      card.appendChild(pick);
      const img = p.image_path
        ? el('img', { className: 'srw-search-card-image', src: window.SRW.stashUrl(p.image_path), loading: 'lazy', alt: p.name })
        : el('div', { className: 'srw-search-card-image srw-search-card-noimage' });
      card.appendChild(el('a', { href: `/performers/${p.id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open the performer in Stash (new tab)' }, [img]));
      card.appendChild(el('div', { className: 'srw-search-card-title' }, [
        p.on_watchlist ? el('span', { className: 'srw-perf-watch-badge', title: wk.on }, [window.SRW.icon(wk.badge) || '●']) : null,
        el('a', { href: `/performers/${p.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: p.name + (p.disambiguation ? ` (${p.disambiguation})` : '') }),
      ]));
      if (p.on_watchlist) card.appendChild(el('span', { className: 'srw-history-category', textContent: wk.on }));
      const actions = [];
      if (p.on_watchlist) {
        actions.push(window.SRW.iconButton('button', wk.remove, wk.removeLabel, {
          title: `${wk.removeLabel}: the performer stays in Stash`,
          onClick: async (e) => {
            const b = e.currentTarget;
            b.disabled = true;
            window.SRW.setBusy(note, 'removing…');
            try {
              const res = await window.SRW.runOp('movies_performer_unwatch', { performer_id: p.id });
              if (res.error) { note.textContent = ` error: ${res.error}`; b.disabled = false; return; }
              p.on_watchlist = false;
              perfView.reload(); updateSummary(); bulk.update();
            } catch (err) { note.textContent = ` error: ${err.message}`; b.disabled = false; }
          },
        }));
      }
      actions.push(window.SRW.iconButton('button', 'faTrash', 'Delete performer', {
        className: 'srw-btn srw-btn-danger', title: 'Delete the performer from Stash (only possible while it has no scene)',
        onClick: (e) => confirmInline(e.currentTarget,
          `Delete "${p.name}" from Stash${p.on_watchlist ? ' (and so from the watchlist)' : ''}? This cannot be undone.`,
          async () => {
            window.SRW.setBusy(note, 'deleting…');
            const res = await window.SRW.runOp('movies_performer_delete', { performer_id: p.id });
            if (res.error) { note.textContent = ` error: ${res.error}`; return; }
            performers = performers.filter((x) => x.id !== p.id);
            selected.delete(p.id);
            perfView.reload(); updateSummary();
          }, { danger: true }),
      }));
      card.appendChild(el('div', { className: 'srw-search-card-actions' }, [...actions, note]));
      return card;
    }
    perfView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 48, showFilterBarFrom: -1, emptyText: 'No performers without scenes.', bulkBar: bulk.node,
      extraFilters: {
        label: 'Performers',
        nodes: (changed) => [el('label', { className: 'srw-provider-filter-item', title: 'Nearly nothing is known about the person: at most one of birthdate, country, ethnicity, hair, eyes, height, measurements and details is set' }, [
          el('input', { type: 'checkbox', checked: onlyUnscraped, onChange: (e) => { onlyUnscraped = e.target.checked; dropHidden(); changed(); } }), ' only the ones not scraped yet']),
        el('label', { className: 'srw-provider-filter-item', title: 'They are meant to have no scene yet' }, [
          el('input', { type: 'checkbox', checked: hideWatchlist, onChange: (e) => {
            hideWatchlist = e.target.checked;
            dropHidden();
            changed();
          } }), ` without the ones on the ${wkWord}`])],
        describe: (add) => { if (onlyUnscraped) add('Not scraped yet', () => { onlyUnscraped = false; }); if (hideWatchlist) add(`Without the ${wkWord}`, () => { hideWatchlist = false; }); },
        clear: () => { hideWatchlist = false; onlyUnscraped = false; },
      },
      onTotal: (n) => { if (!n) { pageRows = []; bulk.update(); } },
      fetchPage: window.SRW.localPageFetcher(() => performers.filter(isShown), { text: (x) => x.name }),
      reuseRows: true, rowSig: (x) => (selected.has(x.id) ? '1' : '0'),
      renderItems: (page) => { pageRows = page; setTimeout(() => bulk.update(), 0); return el('div', { className: 'srw-search-grid' }, page.map(buildCard)); },
    });
    const summary = el('p', { className: 'srw-hint' });
    // One request per performer, one after the other; a failing one stays selected and is counted.
    async function runForSelected(list, op, done) {
      let ok = 0; const errors = [];
      for (let i = 0; i < list.length; i += 1) {
        window.SRW.setBusy(perfStatus, `${i + 1} / ${list.length}…`);
        try {
          const res = await window.SRW.runOp(op, { performer_id: list[i].id });
          if (res.error) errors.push(`${list[i].name}: ${res.error}`); else { ok += 1; done(list[i]); }
        } catch (err) { errors.push(`${list[i].name}: ${err.message}`); }
      }
      perfStatus.textContent = '';
      return { ok, errors };
    }
    function updateSummary() {
      summary.textContent = `${performers.length} performer(s) without scenes, ${performers.filter((p) => p.scraped === false).length} of them not scraped yet, ${performers.filter((p) => p.on_watchlist).length} on the ${wkWord} (marked with ${watchSource === 'tag' ? 'an eye' : 'a heart'}).`;
    }
    async function loadPerformers() {
      const r = await window.SRW.runOp('movies_performers_empty');
      if (r.error) { perfStatus.textContent = ` error: ${r.error}`; return false; }
      performers = r.performers || [];
      [...selected].forEach((id) => { if (!performers.some((p) => p.id === id)) selected.delete(id); });
      perfView.reset();
      updateSummary();
      return '';
    }
    const loader = autoLoader(perfStatus, loadPerformers);
    const perfPane = el('div', {}, [
      el('div', { className: 'srw-toolbar' }, [
        window.SRW.iconButton('button', 'faRotate', 'Reload', { className: 'srw-btn', title: 'Reload: ask again, the list shown is a kept one', onClick: () => loader(true) }),
        perfStatus,
      ]),
      summary,
      perfView.node,
    ]);
    loader(); // loads itself when the page opens
    return perfPane;
  }

  // ==================== Compare groups (v0.213.0, api/group_compare.py) ====================
  // Film folders without a group next to the EMPTY groups they may be (the same film under a slightly different name). Only suggestions:
  // "Add to that group" puts the video(s) in that group, "Not this" hides the pair; nothing happens without a click.
  // Compare groups is a tab of Movies & groups (v0.242.0; it was its own page, and its list of empty groups was the tab "Groups without files").
  // The tab loads when it is shown; `root.srwCount` = the open suggestions + namesakes for the tab label.
  function buildCompareGroupsArea({ onGrouped = () => {} } = {}) {
    const { el, confirmInline } = window.SRW;
    let pairs = [];
    let unmatched = [];
    let ignored = 0;
    const status = el('span', { className: 'srw-key-status' });
    const summary = el('p', { className: 'srw-hint' });
    // "Dismiss N on this page" / "Dismiss all N matching" (v0.250.1) = "Not this" for every suggested group of those video folders; one Undo takes it back.
    let pairView = null;
    let shownPairs = [];
    const pairFields = { text: (p) => `${p.title} ${p.candidates.map((c) => c.group.name).join(' ')}` };
    const pairsBar = localBulkBar({
      getRows: () => pairs, getView: () => pairView, fields: pairFields, shown: () => shownPairs, noun: 'folders',
      keyOf: (x) => String(x.key || x.folder_key), pick: (p) => ({ key: p.key, groups: p.candidates.map((c) => c.group.id) }),
      dismissChunk: async (chunk) => {
        const list = chunk.flatMap((x) => x.groups.map((g) => ({ folder_key: x.key, group_id: g })));
        const res = await window.SRW.runOp('movies_compare_groups_bulk_ignore', { pairs: list });
        return res.error ? res : { previous: res.previous || list };
      },
      undo: (rows) => window.SRW.runOp('movies_compare_groups_bulk_ignore', { pairs: rows, undo: true }),
      onRemoved: (items) => {
        const gone = new Set(items.map((x) => x.key));
        pairs = pairs.filter((x) => !gone.has(x.key));
        root.srwCount = pairs.length;
        pairView.reload(); // local data: no request
      },
      reread: () => load(),
    });
    pairView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 25, emptyText: 'No video matches an empty group by name.',
      fetchPage: window.SRW.localPageFetcher(() => pairs, pairFields),
      renderItems: (page) => { shownPairs = page; const ul = el('ul', { className: 'srw-release-list' }, page.map(buildPairRow)); pairsBar.update(); return ul; },
    });
    // Empty groups that have a namesake WITH files (v0.241.9): usually a duplicate group made by a scrape or an import.
    let namesakes = [];
    const namesakeStatus = el('span', { className: 'srw-key-status' });
    const namesakeView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 25, emptyText: 'No empty group has a namesake with files.',
      fetchPage: window.SRW.localPageFetcher(() => namesakes, { text: (n) => `${n.group.name} ${n.namesakes.map((x) => x.name).join(' ')}` }),
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((n) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        const delBtn = el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Delete empty group',
          title: 'Deletes the empty group in Stash (the groups with files stay; scenes without a file stay as scenes)',
          onClick: (e) => confirmInline(e.currentTarget, `Delete the empty group "${n.group.name}"? The namesake with files stays.`, async () => {
            window.SRW.setBusy(rowStatus, ' deleting…');
            const r = await window.SRW.runOp('movies_group_delete', { group_id: n.group.id });
            if (r.error) { rowStatus.textContent = ` error: ${r.error}`; return; }
            namesakes = namesakes.filter((x) => x.group.id !== n.group.id);
            namesakeView.reload();
            namesakeStatus.textContent = ` "${r.name}" deleted`;
          }, { danger: true }) });
        // "Dismiss": it is another film with a similar name -- the pair stays hidden (the same table as "Not this"), with Undo.
        const dismissBtn = el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss',
          title: 'Not the same film: hide this empty group with these namesakes',
          onClick: async () => {
            const ids = n.namesakes.map((x) => x.id);
            const r = await window.SRW.runOp('movies_group_namesakes_dismiss', { group_id: n.group.id, namesake_ids: ids });
            if (r.error) { rowStatus.textContent = ` error: ${r.error}`; return; }
            namesakes = namesakes.filter((x) => x.group.id !== n.group.id);
            namesakeView.reload();
            window.SRW.dismissedNotice(`Dismissed: ${n.group.name}`, 'Not the same film as its namesake(s).',
              () => window.SRW.runOp('movies_group_namesakes_dismiss', { group_id: n.group.id, namesake_ids: ids, undo: true }), () => load());
          } });
        return filmRow({ group: [n.group, ...n.namesakes].find((x) => x.cover) || null, title: n.group.name, href: `/groups/${n.group.id}`,
          facts: `${n.group.date || 'no date'} · ${n.group.scenes ? `${n.group.scenes} scene(s) without a file` : 'no scene'}`,
          more: [el('div', { className: 'srw-hint' }, ['namesake with files: ', ...n.namesakes.flatMap((x, i) => [i ? ', ' : '',
            el('a', { href: `/groups/${x.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `${x.name}${x.date ? ` (${x.date.slice(0, 4)})` : ''}` }),
            ` — ${x.with_files} file scene(s)${x.exact ? '' : `, similar ${Math.round(x.score * 100)} %`}`])]), rowStatus],
          buttons: [delBtn, dismissBtn] });
      })),
    });
    const groupView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 50, emptyText: 'Every empty group has a suggestion.',
      fetchPage: window.SRW.localPageFetcher(() => unmatched, { text: (g) => g.name }),
      reuseRows: true,
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((g) => filmRow({ group: g, title: g.name, href: `/groups/${g.id}`, facts: [g.date || 'no date', g.reason].join(' · '),
        open: () => window.SRW_GroupPanel.openGroupWindow(g, { onChange: () => load() }), label: 'Group tools' }))),
    });

    const pairGroup = (c) => ({ ...c.group, note: [`${Math.round(c.score * 100)} % alike`, c.note, c.year_note].filter(Boolean).join(' · ') });
    const dropPair = (p) => { pairs = pairs.filter((x) => x.key !== p.key); root.srwCount = pairs.length; pairView.reload(); };
    const ignorePair = (p, ids, undo = false) => window.SRW.runOp('movies_compare_groups_bulk_ignore', { pairs: ids.map((id) => ({ folder_key: p.key, group_id: id })), undo });
    function buildPairRow(p) {
      const best = (p.candidates.find((c) => c.group.cover) || p.candidates[0]).group;
      let made = false;
      const open = () => openFilmWindow({ ...p, existing_group: best }, {
        groups: p.candidates.map((c) => ({ ...pairGroup(c), onNot: async () => {
          const r = await ignorePair(p, [c.group.id]);
          if (r.error) { window.SRW.notify('Not this', r.error, 'error'); return false; }
          p.candidates = p.candidates.filter((x) => x !== c);
          if (p.candidates.length) pairView.reload(); else dropPair(p);
          window.SRW.dismissedNotice(`Not this: ${c.group.name}`, `Not suggested again for "${p.title}".`, () => ignorePair(p, [c.group.id], true), () => load(), { bar: pairsBar, items: [p] });
          return true;
        } })),
        onDone: (r, ids) => { made = true; dropPair(p); onGrouped(p.key, ids); },
        onClose: () => { if (made) load(); }, // the groups and folders changed
      });
      return filmRow({
        box: pairsBar.checkbox(p), group: best, sceneId: (p.videos[0] || {}).scene_id, title: p.title,
        facts: `${p.year || 'no year'} · ${p.videos.length} video${p.videos.length === 1 ? '' : 's'} · ${Math.round(p.minutes || 0)} min`,
        more: p.candidates.map((c) => el('div', { className: 'srw-hint' }, ['may be the empty group ', el('a', { href: `/groups/${c.group.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: c.group.name }),
          ` (${pairGroup(c).note}${c.group.date ? ` · ${c.group.date}` : ''})`])),
        open,
        buttons: [el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', title: 'None of these groups: do not suggest them for this entry again',
          onClick: async () => {
            const ids = p.candidates.map((c) => c.group.id);
            const r = await ignorePair(p, ids);
            if (r.error) { window.SRW.notify('Dismiss', r.error, 'error'); return; }
            dropPair(p);
            window.SRW.dismissedNotice(`Dismissed: ${p.title}`, 'These groups are not suggested for it again.', () => ignorePair(p, ids, true), () => load(), { bar: pairsBar, items: [p] });
          } })],
      });
    }

    async function load(fresh = false) {
      window.SRW.setBusy(status, ' loading…');
      const r = await window.SRW.runOp('movies_compare_groups', { refresh: fresh === true });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      pairs = r.pairs || []; unmatched = r.unmatched_groups || []; ignored = r.ignored || 0;
      root.srwCount = pairs.length; // set before the summary changes: the tab label watches the summary
      status.textContent = keptText(r.kept_at).replace(/^, /, ' ');
      summary.textContent = `${pairs.length} video folder(s) with a possible group, ${unmatched.length} empty group(s) without a suggestion`
        + (ignored ? `, ${ignored} suggestion(s) hidden by "Not this"` : '') + '.';
      pairView.reset(); groupView.reset();
      const nr = await window.SRW.runOp('movies_group_namesakes', { refresh: fresh === true });
      if (nr.error) { namesakeStatus.textContent = ` error: ${nr.error}`; return; }
      namesakes = nr.namesakes || [];
      namesakeStatus.textContent = (namesakes.length ? ` ${namesakes.length} empty group(s) with a namesake${keptText(nr.kept_at)}` : '')
        + (nr.hidden ? `${namesakes.length ? ', ' : ' '}${nr.hidden} dismissed` : '');
      namesakeView.reset();
    }
    const root = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: 'Every group without a file is listed here: next to the video it may belong to, as a duplicate of a group with files, or without any suggestion. A film folder without a group next to the empty groups it may belong to (the same film under a slightly different name). '
        + 'The numbers in the names must be the same, the year is only a hint. Nothing changes until you click.' }),
      el('div', { className: 'srw-toolbar' }, [window.SRW.iconButton('button', 'faRotate', 'Reload', { title: 'Reload: read the movie folders and the groups from Stash again (they are kept until then)', onClick: () => load(true) }), status]),
      summary,
      el('h4', { textContent: 'Possible matches' }), pairsBar.node, pairView.node,
      el('h4', { textContent: 'Empty groups with a namesake that has files' }),
      el('p', { className: 'srw-hint' }, ['A group without files whose name is the same film as a group WITH files (accents, "Vol.", ", The" and brackets do not count; the numbers must agree): usually a duplicate. ', namesakeStatus]),
      namesakeView.node,
      el('h4', { textContent: 'Empty groups without a suggestion' }),
      el('p', { className: 'srw-hint', textContent: 'No video of the movie folders has a similar name: these groups probably still wait for their file.' }),
      groupView.node,
    ]);
    root.srwLoad = load;
    root.srwSummary = summary;
    return root;
  }

  // "Scrape…" for a movie without a group (v0.212.0), built like the Edit Group page of Stash: the page is read by whichever installed Stash group
  // scraper handles its address. Stash's group scrapers read a page only, so the way TO a page is either a title search at a source of the
  // sidecar's (the select; AdultDVDEmpire today) or a pasted page address. "Preview" opens the page in a new tab; only "Create group"
  // creates anything. `onCreate({scrape_url})` is the row's create call.
  // The number behind the icon ("how many it is about"), as on the buttons of the selection bar.
  function setButtonCount(btn, n, words) {
    let node = btn.querySelector('.srw-btn-number');
    if (!node) { node = window.SRW.el('span', { className: 'srw-btn-number' }); btn.appendChild(node); }
    node.textContent = ` ${n}`;
    btn.title = words; btn.setAttribute('aria-label', words);
  }

  const providerPageLink = (url) => window.SRW.iconButton('a', 'faArrowUpRightFromSquare', 'Provider page', { className: 'srw-btn srw-btn-sm', href: url, target: '_blank',
    rel: 'noopener noreferrer', title: 'Provider page: the page of this film at its source (new tab)' });

  let groupSourcesCache = null;
  // `action` (v0.337.0) = the button of a result when it is not "Create group": {icon, label, title, ask(title)}.
  function buildGroupScrape(initial, onCreate, action = null) {
    const { el, confirmInline } = window.SRW;
    const PAGE = '__page';
    const select = el('select', { className: 'srw-filter-preset-select' });
    const input = el('input', { type: 'search', className: 'srw-search-input', value: initial || '' });
    const goBtn = window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search', { className: 'srw-btn srw-btn-sm' });
    const status = el('span', { className: 'srw-key-status' });
    const sitesNote = el('div', { className: 'srw-hint' });
    const results = el('div');
    let sources = [];
    // One result = cover, title, "Provider page" (the page itself in a new tab: that is where it reads well) and "Create group" (Stash's scraper reads
    // the page and the group is created with that data).
    const resultRow = (url, title, image, type) => el('div', { className: 'srw-manual-search-result' }, [
      image ? el('img', { className: 'srw-film-thumb srw-film-thumb-sm', src: window.SRW.imageSrc(image), alt: '', loading: 'lazy' }) : null,
      el('span', { className: 'srw-release-title', textContent: title || url }),
      type ? el('span', { className: 'srw-review-candidate-meta', textContent: type }) : null,
      providerPageLink(url),
      action ? window.SRW.iconButton('button', action.icon, action.label, { className: 'srw-btn srw-btn-sm srw-btn-primary', title: action.title,
        onClick: (e) => confirmInline(e.currentTarget, action.ask(title), () => onCreate({ scrape_url: url })) }) : window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Create group', {
        className: 'srw-btn srw-btn-sm srw-btn-primary',
        title: "Create group: Stash's group scraper reads this page; the group is created with that data and the scene(s) go in it",
        onClick: (e) => confirmInline(e.currentTarget, title ? `Create the group "${title}" from this page?` : 'Create the group from this page? Name and data come from the scraper.',
          () => onCreate({ scrape_url: url })),
      }),
    ]);
    async function run(fresh = false) {
      const q = input.value.trim();
      if (!q) return;
      results.replaceChildren();
      if (select.value === PAGE) { results.appendChild(resultRow(q, null, null, 'page address')); return; }
      window.SRW.setBusy(status, 'searching…');
      const kept = fresh ? null : window.SRW.recallResult(`groupsearch:${select.value}:${q}`);
      const res = kept ? kept.value : await window.SRW.runOp('movies_group_search', { source: select.value, q });
      if (res.error) { status.textContent = ` error: ${res.error}`; return; }
      if (!kept) window.SRW.keepResult(`groupsearch:${select.value}:${q}`, res);
      status.textContent = kept ? `kept from ${new Date(kept.at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}` : '';
      const rows = res.results || [];
      if (!rows.length) { results.appendChild(el('p', { className: 'srw-hint', textContent: 'Nothing found.' })); return; }
      rows.forEach((hit) => results.appendChild(resultRow(hit.url, hit.title, hit.image, hit.type || 'video on demand')));
    }
    function modeChanged() {
      const page = select.value === PAGE;
      input.placeholder = page ? 'Page address (https://…) of a site one of the scrapers below supports' : 'Title';
      if (page && input.value === (initial || '')) input.value = '';
      results.replaceChildren();
    }
    select.addEventListener('change', modeChanged);
    goBtn.addEventListener('click', () => run(true));
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(true); });
    (async () => {
      groupSourcesCache = groupSourcesCache || await window.SRW.runOp('movies_group_sources');
      const info = groupSourcesCache;
      if (info.error) { status.textContent = ` error: ${info.error}`; return; }
      sources = info.sources || [];
      sources.forEach((src) => select.appendChild(el('option', { value: src.key, textContent: src.label })));
      select.appendChild(el('option', { value: PAGE, textContent: 'Page address' }));
      const names = (info.scrapers || []).map((sc) => sc.name).join(', ');
      sitesNote.textContent = `Page addresses work for the group scrapers installed in Stash: ${names || 'none'}.`;
      modeChanged();
      if (sources.length) run(); // the title is the row's own: search it right away
    })();
    return el('div', {}, [el('span', {}, [select, input, goBtn, status]), sitesNote, results]);
  }

  // The front cover of a ThePornDB movie hit, a link to its page (v0.313.1).
  function movieCover(c) {
    const { el } = window.SRW;
    const img = c.image ? el('img', { className: 'srw-film-thumb', src: window.SRW.imageSrc(c.image), alt: '', loading: 'lazy' })
      : el('span', { className: 'srw-film-thumb srw-film-thumb-empty', textContent: '🎬' });
    return c.url ? el('a', { href: c.url, target: '_blank', rel: 'noopener noreferrer', title: 'Open the movie at ThePornDB (new tab)' }, [img]) : img;
  }

  // The ThePornDB movie hits of one search, paged (v0.313.2): `row(hit)` gives the parts of one row.
  function movieHits(hits, row) {
    const { el } = window.SRW;
    return window.SRW.buildPagedList(hits, (c) => el('li', { className: 'srw-manual-search-result' }, row(c)), { pageSize: 10 });
  }

  // A title search at ThePornDB with covers and the length compared (v0.334.0). `action(hit)` = the button of a hit. Searches at once: it was asked for.
  function buildMovieSearch({ initial, minutes, action }) {
    const { el } = window.SRW;
    const input = el('input', { type: 'search', className: 'srw-search-input', value: initial || '' });
    const status = el('span', { className: 'srw-key-status' });
    const results = el('div');
    async function search(fresh = false) {
      const q = input.value.trim();
      if (!q) return;
      window.SRW.setBusy(status, 'searching…');
      results.replaceChildren();
      const key = `tpdbmovie:${q}:${Math.round(minutes || 0)}`;
      const kept = fresh ? null : window.SRW.recallResult(key);
      let res;
      try { res = kept ? kept.value : await window.SRW.runOp('movies_tpdb_search', { q, minutes }); } catch (e) { res = { error: e.message }; }
      if (res.error) { status.textContent = ` error: ${res.error}`; return; }
      if (!kept) window.SRW.keepResult(key, res);
      status.textContent = kept ? `kept from ${new Date(kept.at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}` : '';
      if (!(res.results || []).length) { results.appendChild(el('p', { className: 'srw-hint', textContent: 'ThePornDB found no movie. Try fewer words.' })); return; }
      results.appendChild(movieHits(res.results, (c) => [movieCover(c),
        el('span', { className: 'srw-release-title', textContent: c.title || '?' }),
        el('span', { className: 'srw-review-candidate-meta', textContent: [c.year || '?', c.site, c.minutes ? `${c.minutes} min` : 'no length', minutes ? `files ${Math.round(minutes)} min` : null,
          c.length_ok ? '✓ length matches' : null].filter(Boolean).join(' · ') }),
        c.url ? providerPageLink(c.url) : null, action(c)].filter(Boolean)));
    }
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') search(true); });
    search();
    return el('div', {}, [el('span', {}, [input, window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search', { className: 'srw-btn srw-btn-sm', onClick: () => search(true) }), status]), results]);
  }

  // "Complete this group" (v0.337.0), for Import folder and the group window: what the group lacks comes from a page of its own links, from ThePornDB, or
  // from a page found at a shop / pasted. Only empty fields are filled; the choice confirms the movie for the import. `onDone(result)` after a success.
  function buildCompleteGroup({ groupId, name, minutes, onDone }) {
    const { el, confirmInline, notify } = window.SRW;
    const status = el('div', { className: 'srw-key-status' });
    const own = el('div');
    const run = async (op, args) => {
      window.SRW.setBusy(status, op === 'movies_complete_group' ? 'reading the page…' : 'linking…');
      let r;
      try { r = await window.SRW.runOp(op, { group_id: groupId, ...args }); } catch (e) { r = { error: e.message }; }
      status.textContent = r.error ? `Error: ${r.error}` : '';
      if (r.error) return;
      notify('Complete this group', `"${r.name}": ${(r.filled || []).length ? `filled: ${r.filled.join(', ')}` : 'nothing was empty'}.${r.page_title && r.page_title !== r.name ? ` The page calls it "${r.page_title}".` : ''}`, 'success');
      await onDone(r);
    };
    const fill = { icon: 'faLink', label: 'Fill from this page', title: 'Fill from this page: adds it to the links of the group and fills what is empty; what is set stays',
      ask: (title) => `Fill the empty fields of "${name}" from ${title ? `"${title}"` : 'this page'}? What is set stays.` };
    const fromPage = ({ scrape_url: url }) => run('movies_complete_group', { url });
    (async () => {
      const r = await window.SRW.runOp('movies_group_pages', { group_id: groupId });
      if (r.error) { own.replaceChildren(el('p', { className: 'srw-hint', textContent: `Error: ${r.error}` })); return; }
      own.replaceChildren(...[
        el('p', { className: 'srw-hint', textContent: r.missing.length ? `Empty in this group: ${r.missing.join(', ')}.` : 'Date, duration, director, synopsis, studio and cover are set.' }),
        ...r.pages.map((p) => el('div', { className: 'srw-manual-search-result' }, [
          el('span', { className: 'srw-release-title', textContent: p.url.replace(/^https?:\/\/(www\.)?/, '') }),
          el('span', { className: 'srw-review-candidate-meta', textContent: `link of this group, read by ${p.scraper}` }), providerPageLink(p.url),
          window.SRW.iconButton('button', fill.icon, fill.label, { className: 'srw-btn srw-btn-sm srw-btn-primary', title: fill.title,
            onClick: (e) => confirmInline(e.currentTarget, fill.ask(null), () => fromPage({ scrape_url: p.url })) }),
        ])),
      ]);
    })();
    const pane = (make) => { const node = el('div'); return { pane: node, onShow: () => { if (!node.childNodes.length) node.appendChild(make()); } }; };
    const panes = [
      { key: 'theporndb', label: 'ThePornDB', ...pane(() => buildMovieSearch({ initial: name, minutes, action: (c) => window.SRW.iconButton('button', 'faLink', 'Link this movie', {
        className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Link this movie: its page is added to the links of the group, its data fills what is empty; what is set stays',
        onClick: (e) => confirmInline(e.currentTarget, `Link "${name}" to the ThePornDB movie "${c.title}" (${c.year || '?'}) and fill what is empty? What is set stays.`,
          () => run('movies_link_tpdb', { tpdb_id: c.id })) }) })) },
      { key: 'pages', label: 'AdultDVDEmpire / page address', ...pane(() => buildGroupScrape(name, fromPage, fill)) },
    ];
    return el('div', {}, [own, status, window.SRW.buildPaneTabs(panes, 'srw:complete-group-tab'), ...panes.map((p) => p.pane)]);
  }

  // "This is the whole film" -- a file that is a whole film but carries the id of ONE of its scenes: the scene is reset and the film's Group made (or
  // kept, when the scene is in it already). One part for Duration: movie scenes and the Fingerprint check (v0.313.0).
  function buildWholeFilm({ sceneId, path, seconds, groupName = null, onDone }) {
    const { el, confirmInline } = window.SRW;
    const parent = (path || '').split('/').slice(-2)[0] || '';
    const stem = ((path || '').split('/').pop() || '').replace(/\.[a-z0-9]{2,4}$/i, '');
    const guess = (/\(\d{4}\)\s*$/.test(parent) ? parent : stem).replace(/\s*\(\d{4}\)\s*$/, '').replace(/\s+(WEBDL|WEBRip|HDTV|DVD|Bluray)-\d+p.*$/i, '').trim();
    const input = el('input', { type: 'search', className: 'srw-search-input', value: guess });
    const results = el('div');
    const status = el('div', { className: 'srw-key-status' });
    const searchStatus = el('span', { className: 'srw-key-status' });
    const root = el('div');
    const run = async (body) => {
      window.SRW.setBusy(status, ' working…');
      const r = await window.SRW.runOp('compare_whole_film', { scene_id: sceneId, ...body });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      root.replaceChildren(el('a', { className: 'srw-btn srw-btn-primary', href: `/groups/${r.group_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `Open group "${r.title}"` }),
        el('div', { className: 'srw-hint', textContent: `${r.scenes} scene(s) in the group, the scene is reset (a backup is kept).` }));
      window.SRW.notify('This is the whole film', `The scene is reset and in the group "${r.title}".`, 'success');
      onDone(r);
    };
    const resetText = 'The scene is reset: provider id, title, date, studio, performers, tags and the review tag go (markers, rating and play history stay; a backup is kept).';
    const verb = groupName ? 'complete the group' : 'make the group';
    async function search() {
      const q = input.value.trim();
      if (!q) return;
      window.SRW.setBusy(searchStatus, 'searching…');
      results.replaceChildren();
      const res = await window.SRW.runOp('movies_tpdb_search', { q, minutes: Math.round((seconds || 0) / 6) / 10 });
      searchStatus.textContent = res.error ? ` error: ${res.error}` : '';
      if (res.error) return;
      if (!(res.results || []).length) { results.appendChild(el('p', { className: 'srw-hint', textContent: 'ThePornDB found no movie. Try fewer words, or use the name below.' })); return; }
      results.appendChild(movieHits(res.results, (c) => [movieCover(c),
        el('span', { className: 'srw-release-title', textContent: c.title || '?' }),
        el('span', { className: 'srw-review-candidate-meta', textContent: [c.year || '?', c.site, c.minutes ? `${c.minutes} min` : 'no length', `file ${Math.round((seconds || 0) / 60)} min`, c.length_ok ? '✓ length matches' : null].filter(Boolean).join(' · ') }),
        c.url ? providerPageLink(c.url) : null,
        el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: `Reset the scene + ${verb} from this movie`,
          onClick: (e) => confirmInline(e.currentTarget, `${groupName ? `Complete the group "${groupName}" with` : 'Make the group from'} "${c.title}" (${c.year || '?'}) of ThePornDB? ${resetText}`, () => run({ tpdb_id: c.id })) }),
      ].filter(Boolean)));
    }
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') search(); });
    const nameInput = el('input', { type: 'text', className: 'srw-input', value: guess });
    root.append(...[
      el('p', { className: 'srw-hint', textContent: `The file is the whole film, not the scene whose id it carries. ${groupName ? `It is in the group "${groupName}" already: reset the scene, or pick the film at ThePornDB to complete the group too.` : 'Pick the film at ThePornDB (StashDB has no movies), or use a name.'}` }),
      groupName ? el('div', { className: 'srw-toolbar' }, [el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: `Reset the scene (it stays in "${groupName}")`,
        onClick: (e) => confirmInline(e.currentTarget, `Reset the scene? ${resetText}`, () => run({ name: groupName })) })]) : null,
      el('span', {}, [input, window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search', { className: 'srw-btn srw-btn-sm', onClick: search }), searchStatus]), results,
      groupName ? null : el('div', { className: 'srw-toolbar' }, [nameInput, el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Reset the scene + make the group from this name',
        onClick: (e) => confirmInline(e.currentTarget, `Make the group "${nameInput.value}" (name only) and put this file in it? ${resetText}`, () => run({ name: nameInput.value })) })]),
      status].filter(Boolean));
    search();
    return root;
  }

  // What can be done with the videos of a movie folder that have no group -- on Movies & groups and in the Fingerprint check's "Add to group" (v0.312.0,
  // one part for both): tick the videos, add them to a fitting group, create one (from the title) or scrape it from a page.
  // `openTab: false` (a window that goes on with the tools of the new group): no new tab. A group may carry `note` and `onNot` ("Not this").
  function buildGroupTools({ videos, groups, titleInput, onDone, openTab = true }) {
    const { el, confirmInline } = window.SRW;
    const picks = videos.map((v) => ({ v, box: el('input', { type: 'checkbox', checked: true, title: 'Take this video into the group' }) }));
    const sceneIds = () => [...new Set(picks.filter((p) => p.box.checked).map((p) => p.v.scene_id))];
    const status = el('span', { className: 'srw-key-status' });
    const scrapePanel = el('div', { className: 'srw-manual-search-panel' });
    const actions = el('div', { className: 'srw-toolbar' });
    const suggestions = el('div');
    const doCreate = async (body) => {
      const ids = sceneIds();
      if (!ids.length) { status.textContent = ' tick at least one video'; return; }
      // The tab is opened NOW, inside the click (a tab opened after the wait is taken for a pop-up and blocked), and sent to the group when it exists.
      let tab = null;
      if (openTab) try { tab = window.open('', '_blank'); } catch (e) { /* the "Open group" link appears anyway */ }
      window.SRW.setBusy(status, ' working…');
      let r;
      try { r = await window.SRW.runOp('movies_create_group', { scene_ids: ids, ...body }); } catch (e) { r = { error: e.message }; }
      if (r.error) { status.textContent = ` error: ${r.error}`; if (tab) tab.close(); return; }
      status.textContent = ` ${r.scenes} scene(s) in the group`;
      suggestions.replaceChildren(); scrapePanel.replaceChildren(); // removed, not hidden: confirmInline shows its trigger button again afterwards
      actions.replaceChildren(el('a', { className: 'srw-btn srw-btn-primary', href: `/groups/${r.group_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `Open group "${r.title}"` }));
      picks.forEach((p) => { p.box.disabled = true; if (!openTab) p.row.remove(); }); // the window goes on with the parts of the group
      if (tab) { try { tab.location.href = `/groups/${r.group_id}`; } catch (e) { /* the link is the fallback */ } }
      onDone(r, ids);
    };
    let panelKind = null; // one panel at a time; the same button closes it
    const showPanel = (kind, build) => {
      const close = panelKind === kind && scrapePanel.childNodes.length;
      panelKind = kind;
      scrapePanel.replaceChildren(...(close ? [] : [build()]));
    };
    const ask = (button, text, body) => confirmInline(button, text(sceneIds().length), () => doCreate(body()));
    suggestions.replaceChildren(...groups.map((g) => {
      const add = window.SRW.iconButton('button', ['faLayerGroup', 'faPlus'], 'Add to that group', { className: 'srw-btn srw-btn-sm srw-btn-primary',
        onClick: (e) => ask(e.currentTarget, (n) => `Add ${n} scene(s) to the existing group "${g.name}"?`, () => ({ group_id: g.id })) });
      const row = el('div', { className: 'srw-manual-search-result' }, [
        window.SRW_GroupPanel.filmPicture({ group: g }),
        el('span', { className: 'srw-release-title', textContent: g.name }),
        el('span', { className: 'srw-review-candidate-meta', textContent: ['existing group', g.date || 'no date', `${g.scenes} scene(s)`, g.note].filter(Boolean).join(' · ') }),
        window.SRW.buildStashLink('group', g.id), add,
        g.onNot ? window.SRW.iconButton('button', 'faXmark', 'Not this', { className: 'srw-btn srw-btn-sm', title: 'Not this: it is another film, do not suggest this group for these videos again',
          onClick: async () => { if (await g.onNot()) row.remove(); } }) : null].filter(Boolean));
      return row;
    }));
    // A group of the same name can be ANOTHER film (a remake, a reused title): then a new group is created instead of joining it (v0.212.3).
    actions.append(
      window.SRW.iconButton('button', ['faFilm', 'faPlus'], groups.length ? 'Create new group' : 'Create group', { className: 'srw-btn srw-btn-sm',
        title: groups.length ? 'Create new group: the suggested groups are other films, create a separate group for these videos' : '',
        onClick: (e) => ask(e.currentTarget, (n) => `Create the group "${titleInput.value}" with ${n} scene(s)?`, () => ({ title: titleInput.value, group_id: null })) }),
      window.SRW.iconButton('button', ['faFilm', 'faMagnifyingGlass'], 'Find on ThePornDB', { className: 'srw-btn srw-btn-sm',
        title: 'Find on ThePornDB: search the movie there and create the group with its data and covers',
        onClick: () => showPanel('tpdb', () => buildMovieSearch({ initial: titleInput.value, minutes: picks.filter((p) => p.box.checked).reduce((sum, p) => sum + (p.v.minutes || 0), 0),
          action: (c) => window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Create group', { className: 'srw-btn srw-btn-sm srw-btn-primary',
            title: 'Create group: with the data and covers of this movie; the ticked videos go in it',
            onClick: (e) => ask(e.currentTarget, (n) => `Create the group "${c.title}" (${c.year || '?'}) from ThePornDB with ${n} scene(s)?`, () => ({ tpdb_id: c.id })) }) })) }),
      window.SRW.iconButton('button', 'faWandMagicSparkles', 'Scrape…', { className: 'srw-btn srw-btn-sm',
        title: 'Scrape: find the film at a source (title search or a page address), look at what Stash scrapes from it, and create the group with that data',
        onClick: () => showPanel('scrape', () => buildGroupScrape(titleInput.value, doCreate)) }));
    return el('div', { className: 'srw-group-tools' }, [
      ...picks.map((p) => { p.row = window.SRW_GroupPanel.partRow({ id: p.v.scene_id, title: p.v.title, file: p.v.file, minutes: p.v.minutes }, p.box); return p.row; }),
      suggestions, actions, status, scrapePanel,
    ]);
  }

  // The window of a movie without a group (v0.334.0): its videos and the tools; once the group is made, the tools of the group follow in the same window.
  function openFilmWindow(x, { groups, onDone, onClose = null }) {
    const { el } = window.SRW;
    const titleInput = el('input', { type: 'text', value: x.title, className: 'srw-input', title: 'The name of a new group' });
    const after = el('div');
    window.SRW.openModal(x.title, el('div', {}, [
      el('div', { className: 'srw-film-head' }, [window.SRW_GroupPanel.filmPicture({ group: x.existing_group, sceneId: (x.videos[0] || {}).scene_id }),
        el('div', { className: 'srw-row-info' }, [titleInput,
          el('div', { className: 'srw-hint', textContent: [x.year || 'no year', `${x.videos.length} video(s)`, `${x.minutes} min`, ...(x.flags || [])].join(' · ') }),
          el('div', { className: 'srw-hint srw-maintenance-file-path', textContent: `${x.root}/${x.folder}` })])]),
      buildGroupTools({ videos: x.videos, groups, titleInput, openTab: false, onDone: (r, ids) => {
        onDone(r, ids);
        titleInput.value = r.title || titleInput.value;
        titleInput.disabled = true; // the group has its name now
        after.replaceChildren(window.SRW_GroupPanel.buildGroupWorkshop(r.group_id));
      } }),
      after,
    ]), { size: 'modal-xl', onClose });
  }

  // One movie in a list: tick box, picture, title, facts, one button for its window. `more` = further lines, `buttons` = further buttons.
  function filmRow({ box = null, group = null, sceneId = null, title, href = null, pills = [], facts = '', more = [], buttons = [], open = null, label = 'Film tools' }) {
    const { el } = window.SRW;
    return el('li', { className: 'srw-release-item srw-film-row' }, [box, window.SRW_GroupPanel.filmPicture({ group, sceneId, onClick: open }),
      el('div', { className: 'srw-row-info' }, [
        el('div', {}, [href ? el('a', { className: 'srw-release-title', href, target: '_blank', rel: 'noopener noreferrer', textContent: title }) : el('span', { className: 'srw-release-title', textContent: title }),
          ...pills.map((t) => el('span', { className: 'srw-film-class', textContent: t }))]),
        el('div', { className: 'srw-hint', textContent: facts }), ...more]),
      el('div', { className: 'srw-row-actions' }, [open ? window.SRW_GroupPanel.toolsButton(label, open) : null, ...buttons].filter(Boolean)),
    ].filter(Boolean));
  }

  // "listed 18:32" from a kept list's 'YYYY-MM-DD HH:MM:SS' UTC time (v0.241.7)
  const keptText = (at) => (at ? `, listed ${new Date(`${String(at).replace(' ', 'T')}Z`).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}` : '');

  function buildMoviesSection() {
    const { el, confirmInline } = window.SRW;
    const section = el('div', { className: 'srw-settings-section' }, [
      el('h3', { textContent: 'Movies & groups' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Only the movie folders (/data/Movies, /data/movies) are looked at -- normal scenes have no group by design. '
          + 'A film is a Group in Stash: one video = one scene + a group of the same title; a film in parts = one group with one scene per part.',
      }),
    ]);
    // The five parts are tabs (v0.154.0), like the sections of Activity, History and the entity panel; the count of a list shows in its tab once loaded.
    const whisparrPane = el('div');
    const withWhisparr = window.SRW.whisparrOn();
    if (withWhisparr && window.SRW_Films && window.SRW_Films.buildWhisparrSyncTools) whisparrPane.appendChild(window.SRW_Films.buildWhisparrSyncTools());
    if (withWhisparr && window.SRW_Films && window.SRW_Films.buildWhisparrFileTools) whisparrPane.appendChild(window.SRW_Films.buildWhisparrFileTools());
    if (withWhisparr && window.SRW_Films && window.SRW_Films.buildWhisparrHistoryTools) whisparrPane.appendChild(window.SRW_Films.buildWhisparrHistoryTools());
    const seedPane = el('div');
    if (window.SRW_Films && window.SRW_Films.buildSeedTools) seedPane.appendChild(window.SRW_Films.buildSeedTools());

    // -- videos without a group
    let folders = [];
    let notFilms = []; // dismissed: no film
    let noGroupLoaded = false;
    const noGroupStatus = el('span', { className: 'srw-key-status' });
    const noGroupCounts = el('span', { hidden: true }); // text changes -> the tab labels follow
    const noGroupFields = { text: (x) => `${x.title} ${x.folder}` };
    let shownFolders = [];
    let noGroupView = null;
    let notFilmView = null;
    const redrawNoGroup = () => { noGroupCounts.textContent = `${folders.length}/${notFilms.length}`; noGroupView.reload(); notFilmView.reload(); };
    // Videos went into a group: what is left of the folder stays listed.
    const grouped = (key, ids) => {
      const gone = new Set(ids.map(String));
      folders = folders.map((x) => (x.key === key ? { ...x, videos: x.videos.filter((v) => !gone.has(String(v.scene_id))) } : x)).filter((x) => x.videos.length);
      redrawNoGroup();
    };
    const moveFolders = (keys, toDismissed) => {
      const hit = new Set(keys);
      const from = toDismissed ? folders : notFilms;
      const moved = from.filter((x) => hit.has(x.key));
      folders = toDismissed ? folders.filter((x) => !hit.has(x.key)) : [...folders, ...moved];
      notFilms = toDismissed ? [...moved, ...notFilms] : notFilms.filter((x) => !hit.has(x.key));
      if (!toDismissed) folders.sort((x, y) => `${x.root}/${x.folder}`.localeCompare(`${y.root}/${y.folder}`, undefined, { sensitivity: 'base' }));
      redrawNoGroup();
    };
    const setNotFilm = (keys, undo = false) => window.SRW.runOp('movies_no_group_dismiss', { keys, undo });
    // "Single scene" (v0.336.0): one video of a movie folder that is no movie; it goes to its studio's folder like any scene. First where to, then one confirmation.
    const isSingle = (x) => x.videos.length === 1;
    const canSingle = (x) => isSingle(x) && Boolean(x.videos[0].has_id);
    async function singleScene(rows) {
      const status = el('p', { className: 'srw-hint' });
      const body = el('div', {}, [status]);
      const modal = window.SRW.openModal(rows.length === 1 ? `Single scene: ${rows[0].title}` : `Single scene: ${rows.length} files`, body, { size: 'modal-xl' });
      const idOf = (x) => String(x.videos[0].scene_id);
      const plans = {};
      let blocked = null;
      try {
        for (let i = 0; i < rows.length; i += 50) {
          window.SRW.setBusy(status, `Checking the fingerprints ${Math.min(i + 50, rows.length)} / ${rows.length}…`);
          const r = await window.SRW.runOp('movies_single_scene_preview', { scene_ids: rows.slice(i, i + 50).map(idOf) });
          if (r.error) { status.textContent = `Error: ${r.error}`; return; }
          Object.assign(plans, r.results);
          blocked = blocked || r.blocked;
        }
      } catch (e) { status.textContent = `Error: ${e.message}`; return; }
      const plan = (x) => plans[idOf(x)] || { note: 'no answer' };
      const ready = rows.filter((x) => plan(x).new);
      status.textContent = [ready.length ? `${ready.length} file(s) are verified by fingerprint: renamed, moved to the folder of their studio and marked Organized. No group is made.` : 'Nothing can be moved.',
        ready.length < rows.length ? `${rows.length - ready.length} stay where they are.` : null, blocked ? `Held back: ${blocked}` : null].filter(Boolean).join(' ');
      const line = (x) => el('div', { className: 'srw-part-card' }, [
        window.SRW_GroupPanel.partRow({ id: x.videos[0].scene_id, title: x.videos[0].title || x.title, file: x.videos[0].file, minutes: x.videos[0].minutes }),
        ...(plan(x).new ? [el('div', { className: 'srw-maintenance-file-path', textContent: `Now: ${plan(x).old}` }), el('div', { className: 'srw-maintenance-file-path', textContent: `After: ${plan(x).new}` })]
          : [el('div', { textContent: `Stays: ${plan(x).note}` })])]);
      const go = el('button', { className: 'srw-btn srw-btn-primary', textContent: `Move ${ready.length} and mark organized`, onClick: async () => {
        go.disabled = true;
        const done = []; const failed = {};
        for (let i = 0; i < ready.length; i += 20) {
          window.SRW.setBusy(status, `Moving ${Math.min(i + 20, ready.length)} / ${ready.length}…`);
          let r;
          try { r = await window.SRW.runOp('movies_single_scene', { scene_ids: ready.slice(i, i + 20).map(idOf) }); } catch (e) { r = { error: e.message }; }
          if (r.error) { failed.all = r.error; break; }
          done.push(...r.done); Object.assign(failed, r.failed);
        }
        const moved = ready.filter((x) => done.includes(idOf(x)));
        noGroupBulk.forget(moved);
        moved.forEach((x) => grouped(x.key, [idOf(x)]));
        const why = Object.entries(failed).map(([id, text]) => `${(ready.find((x) => idOf(x) === id) || { title: '' }).title} ${text}`.trim());
        if (done.length) window.SRW.notify('Single scene', `${done.length} file(s) moved to their studio and marked Organized.`, 'success');
        if (why.length) { status.textContent = why.join(' · '); return; }
        modal.close();
      } });
      body.append(...rows.map(line), el('div', { className: 'srw-toolbar' }, [ready.length && !blocked ? go : null,
        el('button', { className: 'srw-btn', textContent: ready.length && !blocked ? 'Cancel' : 'Close', onClick: () => modal.close() })].filter(Boolean)));
    }
    const noGroupBulk = localBulkBar({
      extraActions: [{ label: (n) => `Single scene ${n}`, icon: ['faVideo', 'faFolderOpen'], accepts: canSingle, skippedWhy: 'several videos or no provider id:',
        title: 'Single scene: these are no movies; shows first where the files would go', run: (items) => singleScene(items) }],
      getRows: () => folders, getView: () => noGroupView, fields: noGroupFields, shown: () => shownFolders, noun: 'entries',
      keyOf: (x) => String(x.key), pick: (x) => x,
      dismissChunk: (chunk) => setNotFilm(chunk.map((x) => x.key)), undo: (rows) => setNotFilm(rows.map((x) => x.key), true),
      onRemoved: (items) => moveFolders(items.map((x) => x.key), true), reread: () => loadNoGroup(),
    });
    const folderFacts = (x) => `${x.year || 'no year'} · ${x.videos.length} video${x.videos.length === 1 ? '' : 's'} · ${Math.round(x.videos.reduce((sum, v) => sum + (v.minutes || 0), 0))} min`;
    const folderPath = (x) => el('div', { className: 'srw-hint srw-maintenance-file-path', textContent: `${x.root}/${x.folder}` });
    noGroupView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 25, emptyText: 'Nothing to group.', bulkBar: noGroupBulk.node,
      fetchPage: window.SRW.localPageFetcher(() => folders, noGroupFields),
      reuseRows: true, rowKey: (x) => x.key, rowSig: (x) => (noGroupBulk.isSelected(x) ? '1' : '0'),
      onTotal: (n) => { if (!n) { shownFolders = []; noGroupBulk.update(); } },
      renderItems: (page) => { shownFolders = page; noGroupBulk.update(); return el('ul', { className: 'srw-release-list' }, page.map((x) => filmRow({
        box: noGroupBulk.checkbox(x), group: x.existing_group, sceneId: (x.videos[0] || {}).scene_id, title: x.title, pills: x.flags, facts: folderFacts(x),
        more: [folderPath(x), (x.groups || []).length ? el('div', { className: 'srw-hint', textContent: `May belong to: ${x.groups.map((g) => g.name).join(' · ')}` }) : null].filter(Boolean),
        open: () => openFilmWindow(x, { groups: x.groups || [], onDone: (r, ids) => grouped(x.key, ids) }),
        buttons: [isSingle(x) ? window.SRW.iconButton('button', ['faVideo', 'faFolderOpen'], 'Single scene', { className: 'srw-btn', ...(canSingle(x) ? {} : { disabled: true }),
          title: canSingle(x) ? 'Single scene: this is no movie and needs no group; shows first where the file would go (the folder of its studio)'
            : 'Single scene: this video has no provider id yet, identify it first (Library > Unidentified scenes)', onClick: () => singleScene([x]) }) : null,
        el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', title: 'No film: do not list this entry again (Undo, or Restore under "Dismissed")',
          onClick: async () => {
            const r = await setNotFilm([x.key]);
            if (r.error) { window.SRW.notify('Dismiss', r.error, 'error'); return; }
            moveFolders([x.key], true);
            window.SRW.dismissedNotice(`Dismissed: ${x.title}`, 'Find it again under “Dismissed”.', async () => { const u = await setNotFilm([x.key], true); return u; },
              () => loadNoGroup(), { bar: noGroupBulk, items: [x] });
          } })],
      }))); },
    });
    notFilmView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 25, emptyText: 'Nothing dismissed.', fetchPage: window.SRW.localPageFetcher(() => notFilms, noGroupFields),
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((x) => filmRow({ sceneId: (x.videos[0] || {}).scene_id, title: x.title, pills: x.flags, facts: folderFacts(x), more: [folderPath(x)],
        buttons: [x.videos[0] ? window.SRW.buildStashLink('scene', x.videos[0].scene_id) : null,
          window.SRW.iconButton('button', 'faRotateLeft', 'Restore', { className: 'srw-btn srw-btn-sm srw-btn-primary', title: 'Restore: list it under "Open" again',
            onClick: async () => { const r = await setNotFilm([x.key], true); if (r.error) { window.SRW.notify('Restore', r.error, 'error'); return; } moveFolders([x.key], false); } })].filter(Boolean) }))),
    });
    // The lists of this page are kept by the sidecar (v0.241.7): opening reads them at once, a group that is created takes them out of date, "Reload" asks Stash again.
    let forceNoGroup = false;
    async function loadNoGroup() {
      const fresh = forceNoGroup;
      forceNoGroup = false;
      const r = await window.SRW.runOp('movies_no_group', { refresh: fresh });
      if (r.error) { noGroupStatus.textContent = ` error: ${r.error}`; return false; }
      const keyed = (list) => (list || []).map((x) => ({ key: `${x.root}/${x.folder}`, ...x })); // an older sidecar sends no key
      folders = keyed(r.folders);
      notFilms = keyed(r.dismissed);
      noGroupLoaded = true;
      redrawNoGroup();
      return keptText(r.kept_at).replace(/^, /, ' '); // the numbers are in the tabs
    }
    const noGroupLoader = autoLoader(noGroupStatus, loadNoGroup);
    const noGroupOpen = el('div', {}, [noGroupView.node]);
    const noGroupGone = el('div', {}, [notFilmView.node]);
    const noGroupPane = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: 'Videos in the movie folders that are not in a group yet. "Film tools" shows the videos of an entry and makes its group: from ThePornDB, from a page, from the title, or an existing one. "Single scene" = it is one scene and no movie: the file goes to the folder of its studio. Dismiss = do not list it, the file stays.' }),
      el('div', { className: 'srw-toolbar' }, [window.SRW.iconButton('button', 'faRotate', 'Reload', { title: 'Reload: read the movie folders from Stash again (the list is kept until then)', onClick: () => { forceNoGroup = true; noGroupLoader(true); } }), noGroupStatus]),
      window.SRW.buildPaneTabs([
        { key: 'open', label: () => `Open (${folders.length})`, pane: noGroupOpen, watch: noGroupCounts },
        { key: 'dismissed', label: () => `Dismissed (${notFilms.length})`, pane: noGroupGone, watch: noGroupCounts },
      ], 'srw:movies-no-group'),
      noGroupOpen, noGroupGone, noGroupCounts,
    ]);

    // -- compare groups: every group without a file (matched with a video, a namesake, or without a suggestion)
    const comparePane = buildCompareGroupsArea({ onGrouped: (key, ids) => { if (noGroupLoaded) grouped(key, ids); } });

    // -- already in the library (stage D, v0.160.0): wanted movies whose file Whisparr / Stash already have
    let libItems = [];
    let libLoaded = false;
    const libStatus = el('span', { className: 'srw-key-status' });
    const libSummary = el('span', { className: 'srw-hint' });
    const applyClearBtn = window.SRW.iconButton('button', 'faCheckDouble', 'Use the existing file for the clear ones', { className: 'srw-btn srw-btn-primary' });
    applyClearBtn.hidden = true;
    const libView = window.SRW.buildFilteredPagedList({
      filters: ['search'], perPage: 25, emptyText: 'Nothing to show.',
      fetchPage: window.SRW.localPageFetcher(() => libItems, { text: (x) => `${x.title} ${x.year || ''}` }),
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((v) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        const group = v.groups && v.groups[0];
        const what = v.action === 'link_group' ? `is already in the group "${group.name}" (${group.id}) -- the movie is linked to it` : 'is in Stash without a group -- it is put into the movie\'s group';
        const act = async (force) => {
          window.SRW.setBusy(rowStatus, ' working…');
          const r = await window.SRW.runOp('films_library_apply', { film_ids: [v.film_id], force });
          const one = (r.applied || [])[0] || {};
          rowStatus.textContent = r.error ? ` error: ${r.error}` : (one.error ? ` error: ${one.error}` : ` ${one.status}`);
          if (!r.error && !one.error) { libItems = libItems.filter((x) => x.film_id !== v.film_id); keepLibrary(); libView.reload(); }
        };
        return el('li', { className: 'srw-release-item' }, [
          el('span', { className: 'srw-release-title', textContent: `${v.title}${v.year ? ` (${v.year})` : ''}` }),
          el('span', { className: 'srw-history-category', textContent: v.verdict === 'clear' ? 'clear' : 'to decide' }),
          el('span', { className: 'srw-release-date', textContent: `${v.resolution} · ${v.minutes} min · ${v.size_mb} MB` }),
          el('div', { className: 'srw-hint', textContent: `${v.verdict === 'clear' ? 'Length fits' : `ThePornDB says ${v.expected_min ? Math.round(v.expected_min) : '?'} min, the file has ${Math.round(v.minutes)} min`}; the file ${what}.${window.SRW.whisparrOn() ? ` Whisparr entry ${v.whisparr_entry}.` : ''}` }),
          window.SRW.buildStashLink('scene', v.scene_id),
          group ? window.SRW.buildStashLink('group', group.id, 'Open group') : null,
          window.SRW.iconButton('button', 'srwFileCheck', 'Use the existing file', { className: 'srw-btn srw-btn-sm',
            onClick: (e) => confirmInline(e.currentTarget, v.verdict === 'clear' ? `Use the existing file for "${v.title}"? Nothing is downloaded, moved or deleted.`
              : `The length does not fit. Use the existing file for "${v.title}" anyway? Nothing is downloaded, moved or deleted.`, () => act(v.verdict !== 'clear')) }),
          window.SRW.iconButton('button', 'faHeart', 'Keep on the wishlist', { className: 'srw-btn srw-btn-sm', title: 'Keep on the wishlist: the file is not good enough (e.g. 480p), the movie stays on the wishlist and leaves this list',
            onClick: async () => { await window.SRW.runOp('films_library_keep', { id: v.film_id }); libItems = libItems.filter((x) => x.film_id !== v.film_id); keepLibrary(); libView.reload(); } }),
          rowStatus,
        ]);
      })),
    });
    // The result of "Check" is kept in the browser (v0.240.12; it reads Whisparr's whole movie list): shown again after a reload, and
    // lowered by what is decided in the list.
    const LIB_KEY = 'films-library';
    const keepLibrary = (other) => window.SRW.keepResult(LIB_KEY, { clear: libItems.filter((x) => x.verdict === 'clear'), manual: libItems.filter((x) => x.verdict !== 'clear'),
      other: other != null ? other : ((window.SRW.recallResult(LIB_KEY) || { value: {} }).value.other || 0) });
    async function loadLibrary(restored) {
      window.SRW.setBusy(libStatus, window.SRW.whisparrOn() ? ' checking (reads Whisparr\'s movie list once, can take half a minute)…' : ' checking…');
      const r = restored || await window.SRW.runOp('films_library_check');
      if (r.error) { libStatus.textContent = ` error: ${r.error}`; return; }
      if (!restored) window.SRW.keepResult(LIB_KEY, r);
      libItems = [...(r.clear || []), ...(r.manual || [])];
      libLoaded = true;
      const clear = (r.clear || []).length;
      libStatus.textContent = '';
      libSummary.textContent = libItems.length
        ? `${clear} clear, ${(r.manual || []).length} to decide, ${r.other || 0} wanted movie(s) without a file known in Stash.`
        : `Nothing to decide: no wanted movie has a file in the library (${r.other || 0} wanted movie(s) without a file known in Stash).`;
      applyClearBtn.hidden = !clear;
      setButtonCount(applyClearBtn, clear, `Use the existing file for the ${clear} clear one(s)`);
      libView.reset();
    }
    applyClearBtn.addEventListener('click', (e) => confirmInline(e.currentTarget, 'Use the existing file for all clear movies? Nothing is downloaded, moved or deleted; the movies become imported.', async () => {
      window.SRW.setBusy(libStatus, ' working…');
      const r = await window.SRW.runOp('films_library_apply', { film_ids: null, force: false });
      libStatus.textContent = r.error ? ` error: ${r.error}` : ` ${(r.applied || []).filter((x) => x.status === 'imported').length} of ${(r.applied || []).length} imported`;
      if (!r.error) await loadLibrary();
    }));
    const libraryPane = el('div', {}, [
      el('p', { className: 'srw-hint', textContent: 'Wanted movies whose file is ALREADY in the library (imported earlier, often under another ThePornDB id) -- they would be downloaded again. “Clear” = the length fits '
        + 'and the scene is in at most one group; “to decide” = the length does not fit (ThePornDB sometimes lists one disc only) or the file is in several groups. Using the existing file downloads, moves and deletes nothing.' }),
      el('div', { className: 'srw-toolbar' }, [window.SRW.iconButton('button', 'faClipboardCheck', 'Check', { className: 'srw-btn', onClick: () => loadLibrary() }), applyClearBtn, libStatus]),
      libSummary,
      libView.node,
    ]);
    libSummary.textContent = 'Click Check to look for wanted movies whose file is already in the library.';
    const lastLibrary = window.SRW.recallResult(LIB_KEY, 30 * 86400000);
    if (lastLibrary && lastLibrary.value) {
      loadLibrary(lastLibrary.value).then(() => { libStatus.textContent = `kept from ${new Date(lastLibrary.at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })} — "Check" asks again`; });
    }

    const namingPane = el('div', {}, [window.SRW.buildSafetyPanel({ compact: true }), buildOrganizeMoviesSection()]);
    const panes = [
      ...(withWhisparr ? [{ key: 'whisparr', label: 'Whisparr', pane: whisparrPane }] : []),
      { key: 'library', label: () => `Already in the library${libLoaded ? ` (${libItems.length})` : ''}`, pane: libraryPane, watch: libSummary },
      { key: 'seed', label: 'Look-up on ThePornDB', pane: seedPane },
      { key: 'no-group', label: () => `Videos without a group${noGroupLoaded ? ` (${folders.length})` : ''}`, pane: noGroupPane, watch: noGroupCounts, onShow: () => noGroupLoader() },
      { key: 'compare', label: () => `Compare groups${comparePane.srwCount != null ? ` (${comparePane.srwCount})` : ''}`, pane: comparePane, watch: comparePane.srwSummary, onShow: () => comparePane.srwLoad() },
      { key: 'naming', label: 'Naming check', pane: namingPane },
    ];
    section.appendChild(window.SRW.buildPaneTabs(panes, 'srw:maintenance-movies-tab'));
    panes.forEach((p) => section.appendChild(p.pane));
    return section;
  }

  // Library > Incomplete metadata (v0.338.0): scenes with a provider id that lack what the provider has. Fill only: nothing anybody chose is replaced.
  function buildIncompleteMetadataSection() {
    const { el, confirmInline } = window.SRW;
    let items = [];
    const status = el('span', { className: 'srw-key-status' });
    const listSlot = el('div');
    const view = window.SRW.buildFilteredPagedList({
      filters: ['search'],
      perPage: 50,
      emptyText: 'No incomplete scenes found (press "Find scenes").',
      fetchPage: window.SRW.localPageFetcher(() => items, { text: (x) => `${x.title} ${x.studio || ''} ${x.path}` }),
      reuseRows: true, rowKey: (x) => `scene:${x.id}`,
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((x) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        return el('li', { className: 'srw-release-item' }, [
          el('a', { className: 'srw-release-title', href: `/scenes/${x.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.title || `Scene ${x.id}` }),
          el('span', { className: 'srw-release-date', textContent: `${x.studio || 'no studio'}${x.date ? ` · ${x.date}` : ''}` }),
          el('div', { className: 'srw-review-box' }, [el('span', { className: 'srw-history-message', textContent: x.reasons.join(', ') })]),
          window.SRW.iconButton('button', 'faWandMagicSparkles', 'Fill from provider', {
            className: 'srw-btn srw-btn-sm',
            onClick: async (e) => {
              e.currentTarget.disabled = true;
              window.SRW.setBusy(rowStatus, ' scraping…');
              const r = await window.SRW.runOp('incomplete_metadata_repair', { scene_ids: [x.id] });
              const one = (r.results || [])[0] || {};
              rowStatus.textContent = r.error ? ` error: ${r.error}` : one.error ? ` failed: ${one.error}` : one.ok ? ' done' : ` still missing: ${(one.remaining || []).join(', ')}`;
              if (!r.error && one.ok) load(); else e.currentTarget.disabled = false;
            },
          }),
          rowStatus,
        ]);
      })),
    });
    async function load() {
      window.SRW.setBusy(status, ' looking through the scenes with a provider id…');
      const r = await window.SRW.runOp('incomplete_metadata_list');
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      items = r.items || [];
      status.textContent = ` ${items.length} scene(s)`;
      view.reset();
    }
    const fillAllBtn = window.SRW.iconButton('button', ['faWandMagicSparkles', 'faList'], 'Fill all', {
      className: 'srw-btn srw-btn-primary',
      onClick: (e) => confirmInline(e.currentTarget, `Fill ${items.length} scene(s) from the provider? Only what is missing is set.`, async () => {
        let done = 0; let failed = 0;
        const ids = items.map((x) => x.id);
        for (let i = 0; i < ids.length; i += 20) {
          window.SRW.setBusy(status, ` scraping ${Math.min(i + 20, ids.length)} / ${ids.length}…`);
          const r = await window.SRW.runOp('incomplete_metadata_repair', { scene_ids: ids.slice(i, i + 20) });
          if (r.error) { status.textContent = ` error: ${r.error}`; return; }
          (r.results || []).forEach((x) => { if (x.ok) done += 1; else failed += 1; });
        }
        status.textContent = ` filled ${done}, not complete ${failed}`;
        load();
      }),
    });
    const section = el('div', { className: 'srw-settings-section' }, [
      el('h3', { textContent: 'Scenes with incomplete metadata' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Scenes that carry a StashDB / ThePornDB id but whose title is still the one Stash made of the file name, or that have no studio or no date. '
          + '"Fill from provider" scrapes the scene again and sets only what is missing (title while it is the file name, date, description, studio, performers, tags, cover); '
          + 'nothing you entered yourself is replaced. Finding scenes changes nothing.',
      }),
      el('div', { className: 'srw-toolbar' }, [
        window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Find scenes', { className: 'srw-btn', onClick: () => load() }), fillAllBtn, status,
      ]),
      listSlot,
    ]);
    listSlot.appendChild(view.node);
    return section;
  }

  // Old files of finished upgrades that were not recycled (v0.339.1, upgrades.leftover_old_files()): listed, recycled only on your click.
  function buildLeftoverFilesSection() {
    const { el, confirmInline } = window.SRW;
    let items = [];
    const status = el('span', { className: 'srw-key-status' });
    const listSlot = el('div');
    const fmt = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : `${(n / 1e6).toFixed(1)} MB`);
    const view = window.SRW.buildFilteredPagedList({
      filters: ['search'],
      perPage: 50,
      emptyText: 'No left-over old files (press "Find files").',
      fetchPage: window.SRW.localPageFetcher(() => items, { text: (x) => `${x.scene_title} ${x.path}` }),
      reuseRows: true, rowKey: (x) => `file:${x.path}`,
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((x) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        return el('li', { className: 'srw-release-item' }, [
          el('a', { className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: x.scene_title || `Scene ${x.scene_id}` }),
          el('span', { className: 'srw-release-date', textContent: fmt(x.size) }),
          el('div', { className: 'srw-review-box' }, [el('span', { className: 'srw-history-message', textContent: x.path })]),
          window.SRW.iconButton('button', 'faTrash', 'Recycle', {
            className: 'srw-btn srw-btn-sm',
            onClick: (e) => confirmInline(e.currentTarget, 'Move this file to the recycle bin?', async () => {
              const r = await window.SRW.runOp('upgrade_leftovers_recycle', { paths: [x.path] });
              rowStatus.textContent = r.error ? ` error: ${r.error}` : (r.failed || []).length ? ` failed: ${r.failed[0].error}` : ' in the recycle bin';
              if (!r.error && !(r.failed || []).length) load();
            }),
          }),
          rowStatus,
        ]);
      })),
    });
    async function load() {
      window.SRW.setBusy(status, ' looking at the folders of finished upgrades…');
      const r = await window.SRW.runOp('upgrade_leftovers_list', {}, { fresh: true });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      items = r.items || [];
      status.textContent = ` ${items.length} file(s)`;
      view.reset();
    }
    const allBtn = window.SRW.iconButton('button', ['faTrash', 'faList'], 'Recycle all', {
      className: 'srw-btn srw-btn-primary',
      onClick: (e) => confirmInline(e.currentTarget, `Move ${items.length} file(s) to the recycle bin?`, async () => {
        const r = await window.SRW.runOp('upgrade_leftovers_recycle', { paths: items.map((x) => x.path) });
        status.textContent = r.error ? ` error: ${r.error}` : ` ${(r.recycled || []).length} in the recycle bin, ${(r.failed || []).length} failed`;
        load();
      }),
    });
    const section = el('div', { className: 'srw-settings-section' }, [
      el('h3', { textContent: 'Left-over old files of upgrades' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'An upgrade retires the old file of the scene. When a renamer plugin had renamed that file at the same moment, older versions of this plugin could not find it and left it on disk, '
          + 'no longer part of the scene. This lists such files: same folder, the old name with a counter (".2"), the size of the replaced file, and no entry in Stash. '
          + 'Finding them changes nothing; a file goes to the recycle bin (restorable) only when you press Recycle.',
      }),
      el('div', { className: 'srw-toolbar' }, [window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Find files', { className: 'srw-btn', onClick: () => load() }), allBtn, status]),
      listSlot,
    ]);
    listSlot.appendChild(view.node);
    return section;
  }

  function buildUnknownQualitySection() {
    const { el, confirmInline } = window.SRW;
    let items = [];
    const status = el('span', { className: 'srw-key-status' });
    const base = (p) => p.split('/').pop();
    const listSlot = el('div');
    const view = window.SRW.buildFilteredPagedList({
      filters: ['search', 'vr'],
      perPage: 50,
      emptyText: 'No file names with "Unknown" as quality.',
      fetchPage: window.SRW.localPageFetcher(() => items, {
        text: (x) => `${x.title} ${x.path}`, vr: (x) => x.is_vr,
      }),
      reuseRows: true, rowKey: (x) => `scene:${x.scene_id}`,
      renderItems: (page) => el('ul', { className: 'srw-release-list' }, page.map((x) => {
        const rowStatus = el('span', { className: 'srw-key-status' });
        return el('li', { className: 'srw-release-item' }, [
          el('a', {
            className: 'srw-release-title', href: `/scenes/${x.scene_id}`, target: '_blank',
            rel: 'noopener noreferrer', textContent: x.title || `Scene ${x.scene_id}`,
          }),
          el('span', { className: 'srw-release-date', textContent: `${x.width}x${x.height}${x.is_vr ? ' · VR' : ''}` }),
          el('div', { className: 'srw-review-box' }, [
            el('span', { className: 'srw-history-message', textContent: `${base(x.path)}  →  ${base(x.new_path)}` }),
          ]),
          window.SRW.iconButton('button', 'faPen', 'Rename', {
            className: 'srw-btn srw-btn-sm',
            onClick: async (e) => {
              e.target.disabled = true;
              window.SRW.setBusy(rowStatus, ' renaming…');
              const r = await window.SRW.runOp('unknown_quality_apply', { paths: [x.path] });
              rowStatus.textContent = r.error ? ` error: ${r.error}`
                : (r.renamed || []).length ? ' done' : ` failed: ${((r.failed || r.skipped || [])[0] || {}).reason || '?'}`;
              if (!r.error && (r.renamed || []).length) load();
              else e.target.disabled = false;
            },
          }),
          rowStatus,
        ]);
      })),
    });
    async function load() {
      window.SRW.setBusy(status, ' loading…');
      const r = await window.SRW.runOp('unknown_quality_list');
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      items = r.items || [];
      status.textContent = ` ${items.length} file(s)`;
      view.reset();
    }
    const renameAllBtn = window.SRW.iconButton('button', ['faPen', 'faList'], 'Rename all', {
      className: 'srw-btn srw-btn-primary',
      onClick: (e) => confirmInline(e.currentTarget, `Rename all ${items.length} file(s)? Stash keeps each scene.`,
        async () => {
          window.SRW.setBusy(status, ` renaming ${items.length} file(s) and rescanning -- can take a few minutes…`);
          const r = await window.SRW.runOp('unknown_quality_apply', { paths: items.map((x) => x.path) });
          status.textContent = r.error ? ` error: ${r.error}` : ` renamed ${(r.renamed || []).length}, `
            + `failed ${(r.failed || []).length}, skipped ${(r.skipped || []).length} (details in History)`;
          load();
        }),
    });
    const section = el('div', { className: 'srw-settings-section' }, [
      el('h3', { textContent: 'File names with "Unknown" quality' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Replaces only the quality part of the name: the source from the original release name when '
          + 'this sidecar grabbed it, otherwise WEBDL (your library\'s convention for untagged site releases); the '
          + 'resolution from the file itself (VR: width class like 8K). Stash keeps each scene (rating, history) -- '
          + 'the folders are rescanned afterwards. Every rename is logged in History.',
      }),
      el('div', { className: 'srw-toolbar' }, [
        window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Find files', { className: 'srw-btn', onClick: () => load() }), renameAllBtn, status,
      ]),
      listSlot,
    ]);
    listSlot.appendChild(view.node);
    return section;
  }

  // ==================== Convert (v0.245.0, api/convert.py) ====================
  // Library files no browser plays directly (old video codec, or good H.264 in an old container) -> H.264 + AAC in an MP4, made by an encode worker
  // or by the sidecar itself (setting `convert_target`, v0.305.0). The Stash scene stays; the new file joins it and the old file goes to the recycle bin.
  function buildConvertSection() {
    const { el, confirmInline, notify } = window.SRW;
    const status = el('span', { className: 'srw-key-status' });
    const workerLine = el('p', { className: 'srw-hint' });
    const list = el('div');
    const MODE_TEXT = { reencode: ['Re-encode', 'The video is encoded again (old codec); the picture size stays'],
                        remux: ['Repack', 'The video is already H.264 and is copied as it is; only the container (and maybe the sound) changes -- takes seconds, loses nothing'] };
    const STATES = [['open', 'To convert'], ['failed', 'Failed'], ['done', 'Converted'], ['dismissed', 'Dismissed']];
    const ACTIVE = ['queued', 'running', 'verifying', 'replacing'];
    const fmtGb = (b) => (b ? (b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${Math.round(b / 1e6)} MB`) : '?');
    const fmtMin = (sec) => (sec ? `${Math.round(sec / 60)} min` : '?');
    // Why a failed file failed (the sidecar's error_kind), for the filter of the "Failed" list.
    const KINDS = [['length', 'Length differs'], ['sound', 'Sound incomplete'], ['broken', 'ffmpeg error / damaged'], ['invisible', 'Not visible to the worker'], ['other', 'Other']];
    const kindSelect = el('select', { title: 'Why the conversion failed', hidden: true }, [el('option', { value: '', textContent: 'All errors' }),
      ...KINDS.map(([k, t]) => el('option', { value: k, textContent: t }))]);
    let firstLoad = true;
    let rows = [];
    let onSidecar = false; // setting `convert_target`: this sidecar converts, else an encode worker
    let history = { done: [], dismissed: [] };
    let counts = { done: 0, dismissed: 0 };
    let view = null;

    const stateSelect = el('select', { title: 'Which files to show' }, STATES.map(([k, t]) => el('option', { value: k, textContent: t })));
    const modeSelect = el('select', { title: 'Re-encode: old video codec. Repack: good H.264 in an old container.' }, [
      el('option', { value: '', textContent: 'All kinds' }), el('option', { value: 'reencode', textContent: 'Re-encode' }), el('option', { value: 'remux', textContent: 'Repack' })]);
    const SORTS = [['title', 'Title', (c) => (c.scene_title || '').toLowerCase(), true], ['size', 'File size', (c) => c.size || 0, false],
      ['length', 'Length', (c) => c.duration || 0, false], ['format', 'Format', (c) => `${c.container}/${c.video_codec}`, true]];
    const sortSelect = el('select', { title: 'Sort the list' }, SORTS.map(([k, t]) => el('option', { value: k, textContent: `Sort: ${t}` })));
    const sortDir = window.SRW.iconButton('button', 'faArrowUp', 'Reverse the order', { className: 'srw-btn',
      onClick: () => { reversed = !reversed; sortDir.replaceChildren(window.SRW.icon(reversed ? 'faArrowDown' : 'faArrowUp')); selected.clear(); view.setFilter({}); } });
    let reversed = false;
    // Running and waiting files are on the tab "Jobs" (v0.326.0); queueing one leaves the page where it is and only says so.
    const queuedNote = (n) => `${n} file(s) queued -- progress on the tab “Jobs”`;
    // the filter bar is built again on a change of its choices: chips and counts
    async function showState() {
      if (stateSelect.value === 'done' || stateSelect.value === 'dismissed') await loadHistory(stateSelect.value);
      selected.clear();
      kindSelect.hidden = stateSelect.value !== 'failed';
      if (view) view.setFilter({});
    }
    const stateOf = (c) => (c.status === 'failed' ? 'failed' : ACTIVE.includes(c.status) ? 'active' : c.status === 'done' ? 'done' : c.status === 'dismissed' ? 'dismissed' : 'open');
    const pool = () => {
      const st = stateSelect.value;
      const base = st === 'done' ? history.done : st === 'dismissed' ? history.dismissed : rows;
      return base.filter((c) => stateOf(c) === st && (!modeSelect.value || c.mode === modeSelect.value)
        && (st !== 'failed' || !kindSelect.value || c.error_kind === kindSelect.value));
    };
    const sorted = () => {
      const def = SORTS.find((x) => x[0] === sortSelect.value);
      const asc = def[3] !== reversed;
      return pool().sort((a, b) => { const x = def[2](a); const y = def[2](b); const d = typeof x === 'string' ? x.localeCompare(y) : x - y; return asc ? d : -d; });
    };

    // ---- selection (the shared bar; the ids are kept, the rows are looked up fresh: a status changes while a file is converted) ----
    const selected = new Set();
    let pageRows = [];
    let bulkSig = null;
    const selection = {
      has: (k) => selected.has(k), add: (k) => selected.add(k), delete: (k) => selected.delete(k), clear: () => selected.clear(),
      items: () => pool().filter((c) => selected.has(c.id)), get size() { return selected.size; },
    };
    // built again only when something it shows changed: the list is read every few seconds and an open selection menu would close each time
    function syncBulk() {
      const sig = JSON.stringify([stateSelect.value, pageRows.map((c) => [c.id, c.status]), [...selected], pool().length]);
      if (sig !== bulkSig) { bulkSig = sig; bulk.update(); }
    }
    async function bulkOp(op, ids, done) {
      const r = await window.SRW.runOp(op, { ids });
      if (r.error) { notify('Convert', r.error, 'error'); return null; }
      selected.clear();
      await load();
      if (done) notify('Convert', done(r), 'success');
      return r;
    }
    const estimate = (cs) => {
      const re = cs.filter((c) => c.mode === 'reencode');
      const minutes = Math.round(re.reduce((a, c) => a + (c.duration || 0), 0) / 60 / 4); // rough: an old low-resolution file encodes at about 4x
      const time = onSidecar ? '' : ` (roughly ${minutes < 90 ? `${minutes} min` : `${(minutes / 60).toFixed(1)} h`} of encoding at 4x)`; // how fast a sidecar is, nobody knows
      return `${cs.length} file(s), ${re.length} to re-encode${time}, ${cs.length - re.length} to repack`;
    };
    // "Check length": for every file that failed on its length, one after the other, the sidecar counts what the source really holds. Where that
    // is what the converted file had, it is queued again with that length; the others stay failed, with the finding on the row.
    const LENGTH_QUESTION = 'Where the source really holds as much video as the converted file had, it is converted again and accepted with that length (the old file then goes to the recycle bin). The others stay failed.';
    const GAPS_QUESTION = 'Parts of the sound cannot be read in the original. In the converted file they are silent, and the old file goes to the recycle bin.';
    const acceptGaps = (targets, btn, what) => confirmInline(btn, `Convert ${what} anyway? ${GAPS_QUESTION}`,
      () => bulkOp('convert_accept_sound', targets.map((c) => c.id), (r) => queuedNote(r.queued)));
    async function checkLengths(targets) {
      let queued = 0; let kept = 0; const errors = [];
      for (let i = 0; i < targets.length; i += 1) {
        window.SRW.setBusy(status, `measuring ${i + 1} of ${targets.length}…`);
        try {
          const r = await window.SRW.runOp('convert_check_length', { id: targets[i].id });
          if (r.error) errors.push(r.error); else if (r.queued) queued += 1; else kept += 1;
        } catch (err) { errors.push(err.message); }
      }
      status.textContent = '';
      selected.clear();
      await load();
      notify('Convert', `${queued} file(s) queued again, ${kept} not accepted${errors.length ? `, ${errors.length} could not be checked (${errors[0]})` : ''}.`,
        errors.length ? 'error' : 'success');
    }
    const REPAIR_TITLE = 'Repair: convert the damaged file again; if the normal way fails, the sound and then also the picture are encoded anew';
    // The actions of the selection bar: each one for the selected files it fits.
    const queueRun = (chosen, btn) => confirmInline(btn,
      `Convert ${estimate(chosen)}? The scene stays, the converted file joins it and the old file goes to the recycle bin.${onSidecar ? ' This sidecar converts them; a long list keeps it busy for a long time.' : ' Needs an encode worker.'}`,
      () => bulkOp('convert_queue', chosen.map((c) => c.id), (r) => queuedNote(r.queued)));
    const bulk = window.SRW.buildBulkDismissBar({
      selection, keyOf: (c) => c.id, pick: (c) => c, noun: 'file(s)',
      getPage: () => pageRows, getTotal: () => sorted().length, loadAll: async () => sorted(),
      redraw: () => view.reload(), onDone: () => load(),
      dismissAccepts: (c) => c.status === 'wanted' || c.status === 'failed',
      dismissChunk: async (chunk) => { const r = await window.SRW.runOp('convert_dismiss', { ids: chunk.map((c) => c.id) }); return r.error ? r : { previous: chunk }; },
      undo: (done) => window.SRW.runOp('convert_dismiss', { ids: done.map((c) => c.id), restore: true }),
      extraActions: [
        { label: (n) => `Convert ${n}`, icon: 'faRightLeft', primary: true, title: 'Convert: queue the selected files; they are converted one after the other',
          accepts: (c) => c.status === 'wanted', run: queueRun },
        { label: (n) => `Repair ${n}`, icon: 'faWrench', primary: true, title: REPAIR_TITLE, accepts: (c) => c.status === 'failed' && c.error_kind === 'broken', run: queueRun },
        { label: (n) => `Retry ${n}`, icon: 'faRotateRight', primary: true, title: 'Retry: queue the failed files again', accepts: (c) => c.status === 'failed' && c.error_kind !== 'broken', run: queueRun },
        { label: (n) => `Check length & convert ${n}`, icon: 'faRuler', title: 'Check length & convert: for the files that failed on their length, measure the source',
          accepts: (c) => c.status === 'failed' && c.error_kind === 'length',
          run: (chosen, btn) => confirmInline(btn, `Measure ${chosen.length} source file(s)? ${LENGTH_QUESTION}`, () => checkLengths(chosen)) },
        { label: (n) => `Convert ${n} with gaps`, icon: 'faVolumeXmark', title: 'Convert with gaps: for files whose sound cannot be read in full; those parts become silent',
          accepts: (c) => c.status === 'failed' && c.error_kind === 'sound', run: (chosen, btn) => acceptGaps(chosen, btn, `${chosen.length} file(s)`) },
        { label: (n) => `Cancel ${n}`, icon: 'faStop', title: 'Cancel: take the files out of the queue (a running conversion is stopped)',
          accepts: (c) => ACTIVE.includes(c.status), run: (chosen) => bulkOp('convert_cancel', chosen.map((c) => c.id), (r) => `${r.cancelled} file(s) taken out of the queue`) },
        { label: (n) => `Restore ${n}`, icon: 'faRotateLeft', title: 'Restore: offer the dismissed files again', accepts: (c) => c.status === 'dismissed',
          run: async (chosen) => { const r = await window.SRW.runOp('convert_dismiss', { ids: chosen.map((c) => c.id), restore: true }); if (r.error) { notify('Convert', r.error, 'error'); return; } selected.clear(); load(); } },
      ],
    });

    // ---- the data ----
    const refreshBtn = window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Find candidates', { className: 'srw-btn',
      title: 'Find candidates: reads every file from Stash and lists those that no browser plays directly (nothing is changed). Files already in Upgrade wanted are left out.',
      onClick: async () => {
        refreshBtn.disabled = true; window.SRW.setBusy(status, 'reading Stash…');
        const r = await window.SRW.runOp('convert_refresh');
        refreshBtn.disabled = false; status.textContent = '';
        if (r.error) { notify('Convert', r.error, 'error'); return; }
        if (r.skipped) { notify('Convert', r.reason, 'info'); return; }
        notify('Convert', `${r.wanted} file(s) to convert (${r.reencode} to re-encode, ${r.remux} to repack); ${r.added} new, ${r.removed} gone${r.moved ? `, ${r.moved} found at a new place` : ""}.`, 'success');
        load();
      } });
    async function loadHistory(kind) {
      const r = await window.SRW.runOp('convert_history', { status: kind });
      if (!r.error) history[kind] = r.rows || [];
    }
    async function load() {
      const r = await window.SRW.runOp('convert_list');
      if (r.error) { section.hidden = false; status.textContent = ` error: ${r.error}`; return; }
      if (r.target === 'off') { // the video encoder is switched off: only that is said
        section.replaceChildren(el('p', { className: 'srw-hint' }, ['Convert is switched off because the video encoder is off. ',
          el('a', { href: '/plugins/stash-release-manager/settings#search_quality:encoder_enabled', textContent: 'Encoder settings' })]));
        section.hidden = false;
        return;
      }
      section.hidden = false;
      rows = r.rows || [];
      rows.forEach(stampPhase);
      onSidecar = r.target === 'nas';
      counts = { done: r.done, dismissed: r.dismissed };
      if (stateSelect.value === 'done' || stateSelect.value === 'dismissed') await loadHistory(stateSelect.value);
      const w = r.worker || {};
      const unset = !onSidecar && !r.media_path_set;
      workerLine.textContent = onSidecar ? 'This sidecar converts, one file at a time.'
        : (w.online ? `Encode worker online${w.name ? `: ${w.name}` : ''}.` : `No encode worker is asking right now${w.name ? ` (last: ${w.name}, ${w.seconds_ago == null ? '' : `${Math.round(w.seconds_ago / 60)} min ago`})` : ''} -- queued files wait for one.`)
          + (unset ? ' The folder of the library on the worker machine is not set yet ("Library on the worker"); without it the worker needs --map /media=<folder>.' : '');
      workerLine.append(' ', el('a', { href: '/plugins/stash-release-manager/settings#search_quality:convert_target', textContent: 'Encoder settings' }));
      workerLine.className = onSidecar || (w.online && !unset) ? 'srw-hint' : 'srw-review-warning';
      [...stateSelect.options].forEach((o) => {
        const n = o.value === 'done' ? counts.done : o.value === 'dismissed' ? counts.dismissed : rows.filter((c) => stateOf(c) === o.value).length;
        o.textContent = `${STATES.find((x) => x[0] === o.value)[1]} (${n})`;
      });
      [...kindSelect.options].forEach((o) => {
        const failedRows = rows.filter((c) => c.status === 'failed');
        o.textContent = o.value ? `${KINDS.find((x) => x[0] === o.value)[1]} (${failedRows.filter((c) => c.error_kind === o.value).length})` : `All errors (${failedRows.length})`;
      });
      // Nothing waits to be converted but something failed: the page opens on the failed files instead of an empty list.
      if (firstLoad && stateSelect.value === 'open' && !rows.some((c) => stateOf(c) === 'open') && rows.some((c) => c.status === 'failed')) stateSelect.value = 'failed';
      firstLoad = false;
      for (const id of [...selected]) if (!rows.concat(history.done, history.dismissed).some((c) => c.id === id)) selected.delete(id);
      kindSelect.hidden = stateSelect.value !== 'failed';
      if (!view) {
        view = window.SRW.buildFilteredPagedList({
          filters: ['search'], perPage: 30, showFilterBarFrom: 0, bulkBar: bulk.node,
          extraFilters: {
            label: 'Status / kind / sort',
            nodes: () => [stateSelect, kindSelect, modeSelect, sortSelect, sortDir],
            describe: (add) => {
              if (stateSelect.value !== 'open') add(STATES.find((x) => x[0] === stateSelect.value)[1], () => { stateSelect.value = 'open'; showState(); });
              if (stateSelect.value === 'failed' && kindSelect.value) add(KINDS.find((x) => x[0] === kindSelect.value)[1], () => { kindSelect.value = ''; selected.clear(); });
              if (modeSelect.value) add(MODE_TEXT[modeSelect.value][0], () => { modeSelect.value = ''; selected.clear(); });
            },
            clear: () => { modeSelect.value = ''; kindSelect.value = ''; selected.clear(); if (stateSelect.value !== 'open') { stateSelect.value = 'open'; showState(); } },
          },
          onTotal: (n) => { if (!n) pageRows = []; syncBulk(); },
          emptyText: 'Nothing here (click "Find candidates" to read the library).',
          fetchPage: window.SRW.localPageFetcher(() => sorted(), { text: (c) => `${c.scene_title} ${c.file_path}` }),
          reuseRows: true, rowSig: (c) => `${c.status}${selected.has(c.id) ? '1' : '0'}`,
          renderItems: (items) => { pageRows = stateSelect.value === 'done' ? [] : items; setTimeout(syncBulk, 0);
            return el('ul', { className: 'srw-release-list srw-upgrade-list' }, items.map((c) => buildRow(c, bulk))); },
        });
        list.appendChild(view.node);
        stateSelect.addEventListener('change', () => showState());
        [modeSelect, kindSelect, sortSelect].forEach((s) => s.addEventListener('change', () => { selected.clear(); view.setFilter({}); }));
      }
      view.reload();
      syncBulk();
      showJobs();
      goLive();
    }

    // Live (v0.328.0), the way Queue > Downloading is: the sidecar pushes every step and percentage, the bars move in place; a changed status reads the
    // list again. Without the live connection the list is asked every few seconds while something is queued or running.
    let live = false;
    let changeTimer = null;
    function goLive() {
      if (live || !section.isConnected) return;
      live = true;
      window.SRW.attachLive(section, {
        pollMs: 5000,
        poll: () => { if (rows.some((c) => ACTIVE.includes(c.status))) load(); },
        onResync: () => load(),
        onEvent: (msg) => {
          if (msg.type !== 'convert') return;
          if (msg.changed) { clearTimeout(changeTimer); changeTimer = setTimeout(() => { if (section.isConnected) load(); }, 500); return; }
          const c = rows.find((x) => x.id === msg.id);
          if (!c) return;
          if (msg.worker) Object.assign(c, { worker: msg.worker, percentage: msg.percentage, speed_x: msg.speed_x, seconds_left: msg.seconds_left });
          c.phase = msg.phase || c.phase;
          stampPhase(c);
          updateBar(c);
        },
      });
      // a check reports nothing while it runs: its "running 3 min" is counted here
      const tick = setInterval(() => { if (!section.isConnected) { clearInterval(tick); return; } rows.filter((c) => c.phase).forEach(updateBar); }, 15000);
    }
    const stampPhase = (c) => { if (c.phase) c.phase.since = Date.now() / 1000 - (c.phase.step_seconds || 0); };

    // What a job is doing, for the bar of its row (the one Queue > Downloading uses): { phase (its colour), pct, text, warn }.
    const bars = new Map(); // row id -> the bar's elements
    const WORKER_STEP = { encode: null, audio: 'Repairing: encoding the sound anew', video: 'Repairing: encoding sound and picture anew',
      source: 'Reading how much of the sound is there', check: 'Checking the result' };
    function jobProgress(c) {
      if (c.status === 'queued') return null;
      const p = c.phase || {};
      const ran = p.since && Date.now() / 1000 - p.since >= 90 ? `, running ${window.SRW.formatWaited(p.since)}` : '';
      if (c.status !== 'running') {
        const what = p.step ? p.step.charAt(0).toUpperCase() + p.step.slice(1) : c.status === 'verifying' ? 'Checking the converted file' : 'Putting the converted file into the scene';
        const pct = p.percent != null && p.percent < 100 ? p.percent : null;
        return { phase: 'verifying', pct: pct == null ? 100 : pct, text: `${what}${pct == null ? '' : ` — ${pct}%`}${ran}` };
      }
      const who = c.worker === 'sidecar' ? 'this sidecar' : c.worker || 'worker';
      if (p.step === 'source' || p.step === 'check') return { phase: 'verifying', pct: 100, text: `${WORKER_STEP[p.step]} (${who})${ran}` };
      const pct = Math.round(c.percentage || 0);
      return { phase: 'encoding', pct, text: `${WORKER_STEP[p.step] || (c.mode === 'remux' ? 'Repacking' : 'Re-encoding')} (${who}) — ${pct}%${c.speed_x ? `, ${Math.round(c.speed_x)}x` : ''}`
        + `${c.seconds_left != null ? `, ${window.SRW.formatSeconds(Math.round(c.seconds_left))} left` : ''}` };
    }
    function updateBar(c) {
      const b = bars.get(c.id);
      if (b) window.SRW.applyProgress(b, jobProgress(c));
    }
    function buildBar(c) {
      const fill = el('div', { className: 'srw-download-progress-fill' });
      const text = el('span', { className: 'srw-download-progress-text' });
      const wrap = el('span', { className: 'srw-download-progress' }, [el('div', { className: 'srw-download-progress-track' }, [fill]), text]);
      bars.set(c.id, { fill, text, wrap });
      updateBar(c);
      return el('div', { className: 'srw-rr-progress' }, [wrap]);
    }

    // ---- the tab "Jobs": what runs, what is being checked, and the queue in its order ----
    const JOB_RANK = { running: 0, verifying: 1, replacing: 1, queued: 2 };
    const jobs = () => rows.filter((c) => ACTIVE.includes(c.status)).sort((a, b) => JOB_RANK[a.status] - JOB_RANK[b.status]
      || String(a.queued_at || '').localeCompare(String(b.queued_at || '')) || a.id - b.id);
    const jobSelected = new Set();
    let jobPage = [];
    let jobSig = null;
    let jobView = null;
    const jobList = el('div');
    const jobCount = el('span', { textContent: '0' });
    const jobBulk = window.SRW.buildBulkDismissBar({
      selection: { has: (k) => jobSelected.has(k), add: (k) => jobSelected.add(k), delete: (k) => jobSelected.delete(k), clear: () => jobSelected.clear(),
        items: () => jobs().filter((c) => jobSelected.has(c.id)), get size() { return jobSelected.size; } },
      keyOf: (c) => c.id, pick: (c) => c, noun: 'file(s)', noDismiss: true,
      getPage: () => jobPage, getTotal: () => jobs().length, loadAll: async () => jobs(), redraw: () => jobView.reload(), onDone: () => load(),
      extraActions: [{ label: (n) => `Cancel ${n}`, icon: 'faStop', title: 'Cancel: take the files out of the queue (a running conversion is stopped)',
        accepts: (c) => c.status === 'queued' || c.status === 'running',
        run: async (chosen) => { const r = await window.SRW.runOp('convert_cancel', { ids: chosen.map((c) => c.id) }); if (r.error) { notify('Convert', r.error, 'error'); return; } jobSelected.clear(); await load(); notify('Convert', `${r.cancelled} file(s) taken out of the queue`, 'success'); } }],
    });
    function syncJobBulk() {
      const sig = JSON.stringify([jobPage.map((c) => [c.id, c.status]), [...jobSelected], jobs().length]);
      if (sig !== jobSig) { jobSig = sig; jobBulk.update(); }
    }
    function showJobs() {
      const all = jobs();
      jobCount.textContent = String(all.length);
      for (const id of [...jobSelected]) if (!all.some((c) => c.id === id)) jobSelected.delete(id);
      if (!jobView) {
        jobView = window.SRW.buildFilteredPagedList({
          filters: ['search'], perPage: 30, bulkBar: jobBulk.node, emptyText: 'Nothing is queued or running.',
          onTotal: (n) => { if (!n) jobPage = []; syncJobBulk(); },
          fetchPage: window.SRW.localPageFetcher(() => jobs(), { text: (c) => `${c.scene_title} ${c.file_path}` }),
          reuseRows: true, rowSig: (c) => JSON.stringify([c.status === 'replacing' ? 'verifying' : c.status, jobSelected.has(c.id)]), // the numbers move in the bar, the row stays
          renderItems: (items) => { jobPage = items; setTimeout(syncJobBulk, 0);
            return el('ul', { className: 'srw-release-list srw-upgrade-list' }, items.map((c) => buildRow(c, jobBulk))); },
        });
        jobList.appendChild(jobView.node);
      }
      jobView.reload();
      syncJobBulk();
      for (const id of [...bars.keys()]) if (!all.some((c) => c.id === id)) bars.delete(id);
      all.forEach(updateBar);
    }

    function buildRow(c, bar) {
      const [modeLabel, modeTitle] = MODE_TEXT[c.mode] || [c.mode, ''];
      const cb = ['done', 'verifying', 'replacing'].includes(c.status) ? null : bar.checkbox(c);
      const facts = [`${c.container}/${c.video_codec}/${c.audio_codec || 'no sound'}`, c.width && c.height ? `${c.width}x${c.height}` : null, fmtGb(c.size), fmtMin(c.duration),
        c.bit_rate ? `${(c.bit_rate / 1e6).toFixed(1)} Mbit/s` : null].filter(Boolean);
      const note = {
        wanted: '', failed: c.error || 'failed', queued: onSidecar ? 'waiting for the encoder' : 'waiting for an encode worker', verifying: '', replacing: '', running: '', // the bar says it
        done: `converted: ${fmtGb(c.size)} -> ${fmtGb(c.size_after)}; the old file is in the recycle bin`, dismissed: 'dismissed -- the file is kept as it is',
      }[c.status] ?? c.status;
      const actions = [];
      if (c.status === 'wanted' || c.status === 'failed') {
        if (c.status === 'failed' && c.error_kind === 'length') {
          actions.push(window.SRW.iconButton('button', 'faRuler', 'Check length', { className: 'srw-btn', title: 'Check length: measure how much video the source really holds',
            onClick: (e) => confirmInline(e.currentTarget, `Measure "${c.scene_title || c.file_path.split('/').pop()}"? ${LENGTH_QUESTION}`, () => checkLengths([c])) }));
        }
        if (c.status === 'failed' && c.error_kind === 'sound') {
          actions.push(window.SRW.iconButton('button', 'faVolumeXmark', 'Convert with gaps', { className: 'srw-btn', title: 'Convert with gaps: take the file although parts of its sound cannot be read; those parts become silent',
            onClick: (e) => acceptGaps([c], e.currentTarget, `"${c.scene_title || c.file_path.split('/').pop()}"`) }));
        }
        const damaged = c.status === 'failed' && c.error_kind === 'broken';
        const word = damaged ? 'Repair' : c.status === 'failed' ? 'Retry' : 'Convert';
        actions.push(window.SRW.iconButton('button', damaged ? 'faWrench' : c.status === 'failed' ? 'faRotateRight' : 'faRightLeft', word, { className: 'srw-btn srw-btn-primary', title: damaged ? REPAIR_TITLE : `${word}: queue this file for conversion`,
          onClick: (e) => confirmInline(e.currentTarget, `Convert "${c.scene_title || c.file_path.split('/').pop()}" (${modeLabel.toLowerCase()})? The scene stays and the old file goes to the recycle bin.`,
            async () => { const r = await window.SRW.runOp('convert_queue', { ids: [c.id] }); if (r.error) { notify('Convert', r.error, 'error'); return; } await load(); notify('Convert', queuedNote(r.queued), 'success'); }) }));
        actions.push(el('button', { type: 'button', className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss', title: 'Keep the file as it is',
          onClick: async () => { const r = await window.SRW.runOp('convert_dismiss', { ids: [c.id] }); if (r.error) { notify('Convert', r.error, 'error'); return; } await load();
            window.SRW.dismissedNotice(`Dismissed: ${c.scene_title || 'file'}`, 'The file is kept as it is.', () => window.SRW.runOp('convert_dismiss', { ids: [c.id], restore: true }), () => load(), { bar: bulk, items: [c] }); } }));
      } else if (c.status === 'queued' || c.status === 'running') {
        actions.push(window.SRW.iconButton('button', 'faStop', 'Cancel', { className: 'srw-btn', title: c.status === 'running' ? 'Cancel: stop this conversion' : 'Cancel: take it out of the queue',
          onClick: async () => { await window.SRW.runOp('convert_cancel', { ids: [c.id] }); load(); } }));
      } else if (c.status === 'dismissed') {
        actions.push(window.SRW.iconButton('button', 'faRotateLeft', 'Restore', { className: 'srw-btn', title: 'Restore: offer this file again', onClick: async () => { await window.SRW.runOp('convert_dismiss', { ids: [c.id], restore: true }); load(); } }));
      }
      // The same row as the other Library lists (v0.325.4): tick box in a column of its own, thumbnail, text, buttons on the right.
      const sceneHref = `/scenes/${c.scene_id}`;
      return el('li', { className: 'srw-release-item srw-upgrade-row' }, [
        cb || el('input', { type: 'checkbox', className: 'srw-row-select', disabled: true, tabIndex: -1, style: 'visibility: hidden' }), // converted or being finished: nothing to tick; the column keeps its width
        el('a', { className: 'srw-vr-thumb-link', href: sceneHref, target: '_blank', rel: 'noopener noreferrer' },
          [el('img', { className: 'srw-vr-thumb', src: `/scene/${c.scene_id}/screenshot`, loading: 'lazy', alt: '' })]),
        el('div', { className: 'srw-upgrade-info' }, [
          el('div', { className: 'srw-result-head' }, [
            el('span', { className: 'srw-chip', textContent: modeLabel, title: modeTitle }),
            el('a', { className: 'srw-release-title', href: sceneHref, target: '_blank', rel: 'noopener noreferrer', title: 'Open the scene in Stash (new tab)', textContent: c.scene_title || c.file_path.split('/').pop() }),
          ]),
          el('div', { className: 'srw-result-facts' }, [el('span', { className: 'srw-chips' }, [...facts.map((t) => el('span', { className: 'srw-chip', textContent: t })),
            c.status === 'done' && c.repaired ? el('span', { className: 'srw-chip', textContent: c.repaired === 'video' ? 'sound + picture repaired' : 'sound repaired',
              title: 'The original was damaged: it was encoded anew until the result passed the check. A click or a glitch may remain at the damaged places.' }) : null,
            c.status === 'done' && c.accept_gaps ? el('span', { className: 'srw-chip', textContent: 'sound has gaps', title: 'Parts of the sound could not be read in the original; they are silent.' }) : null].filter(Boolean))]),
          note ? el('div', { className: c.status === 'failed' ? 'srw-review-warning' : 'srw-hint', textContent: note }) : null,
          ['running', 'verifying', 'replacing'].includes(c.status) ? buildBar(c) : null,
          el('div', { className: 'srw-maintenance-file-path', textContent: c.file_path }),
        ].filter(Boolean)),
        el('div', { className: 'srw-upgrade-actions' }, [window.SRW.buildStashLink('scene', c.scene_id, 'Play in Stash'), ...actions]),
      ]);
    }

    const about = el('p', {
        className: 'srw-hint', hidden: true,
        textContent: 'Files that no browser plays directly: an old video codec (MPEG-4 in AVI, WMV, FLV, MPEG-1 ...) is encoded again as H.264 + AAC in an MP4 of the same size; good H.264 in an old container (FLV ...) is only repacked. '
          + 'The work is done by this sidecar or by an encode worker on another machine, as set in the encoder settings. The Stash scene stays: the converted file joins it, and the old file goes to the recycle bin. HEVC and VR files and files that only have AC3 sound are not part of this page.',
      });
    const aboutBtn = window.SRW.iconButton('button', 'faCircleInfo', 'About this page', { className: 'srw-btn', title: 'What this page does', onClick: () => { about.hidden = !about.hidden; } });
    const panes = [{ key: 'files', label: 'Files', pane: el('div', {}, [list]) },
      { key: 'jobs', label: () => `Jobs (${jobCount.textContent})`, watch: jobCount, pane: el('div', {}, [jobList]) }];
    const section = el('div', { className: 'srw-panel srw-convert' }, [
      el('div', { className: 'srw-toolbar' }, [refreshBtn, aboutBtn, status]),
      about,
      workerLine,
      window.SRW.buildPaneTabs(panes, 'srw:convert-tab'),
      ...panes.map((x) => x.pane),
    ]);
    section.hidden = true; // until it is known whether the encoder is on
    load();
    return section;
  }

  function buildUpgradeSection() {
    const { el, confirmInline, notify } = window.SRW;
    let candidates = [];
    let view = null;
    const status = el('span', { className: 'srw-key-status' });
    const list = el('div');
    // ---- filters: why (reason), where it stands (state), without id ----
    // Filter by the reason, with the resolution of the current file split out for "below cutoff" (by frame size, so a cropped 1920×800
    // file counts as 1080p). Scenes without a StashDB / ThePornDB id cannot be searched yet and are hidden unless asked for.
    const resBucket = (c) => {
      const w = c.cur_width || 0; const h = c.cur_height || 0;
      const eff = Math.max(Math.min(w, h), Math.round(Math.max(w, h) * 9 / 16));
      return eff < 470 ? 'lt480' : eff < 700 ? '480' : eff < 1000 ? '720' : eff < 1400 ? '1080' : eff < 2000 ? '1440' : '2160';
    };
    const BUCKETS = [['lt480', 'under 480p'], ['480', '480p'], ['720', '720p'], ['1080', '1080p'], ['1440', '2K (1440p)'], ['2160', '4K']];
    const REASON_OPTIONS = [
      ['', 'All reasons'],
      ['vr_2d', '2D file → real VR'],
      ['vr_mono', 'mono VR → stereo VR'],
      ['vr_low_quality', 'VR below 4K → higher resolution'],
      ['below_cutoff', 'Quality below cutoff (all resolutions)'],
      ...BUCKETS.map(([k, t]) => [`below_cutoff:${k}`, `Quality below cutoff: ${t}`]),
      ['readd', 're-added by you'],
      ['duration', 'wrong length'],
    ];
    // State: open = still to do (not searched, searched, possible match); the others are what happened to a candidate.
    const STATE_OPTIONS = [
      ['open', 'Open'], ['check', 'To check'], ['downloading', 'Downloading'], ['wishlist', 'On the wishlist'], ['dismissed', 'Dismissed'], ['done', 'Done (replaced)'], ['all', 'All'],
    ];
    const stateOf = (c) => (c.status === 'wanted' || c.status === 'review' ? 'open' : c.status === 'grabbed' ? 'downloading' : c.status); // 'check' = found by the library check, waiting for a look
    const reasonSelect = el('select', { title: 'Why the file is on the list' }, REASON_OPTIONS.map(([v, t]) => el('option', { value: v, textContent: t })));
    const stateSelect = el('select', { title: 'Where the candidate stands' }, STATE_OPTIONS.map(([v, t]) => el('option', { value: v, textContent: t })));
    const unidentifiedKey = 'srw:upgrade-include-unidentified';
    let includeUnidentified = false;
    try { includeUnidentified = window.localStorage.getItem(unidentifiedKey) === '1'; } catch (e) { /* storage blocked */ }
    const setUnidentified = (on) => {
      includeUnidentified = on;
      try { window.localStorage.setItem(unidentifiedKey, on ? '1' : '0'); } catch (err) { /* storage blocked */ }
    };
    const hiddenLine = el('span', { className: 'srw-hint' });
    // "Open" is everything still undecided -- the "To check" ones (found by a check, waiting for a look) are part of it (v0.241.1); "To check" narrows it.
    const matchesState = (c, want) => want === 'all' || stateOf(c) === want || (want === 'open' && stateOf(c) === 'check');
    const matchesReason = (c, want) => {
      if (!want) return true;
      if (want.startsWith('below_cutoff:')) return c.reason === 'below_cutoff' && resBucket(c) === want.slice(13);
      return c.reason === want;
    };
    const passesId = (c) => includeUnidentified || Boolean(c.provider_scene_id);
    // "Wrong length" (v0.241.0, moved here from the Duration mismatch page): shorter / longer than the provider says, with the threshold below.
    let durDirection = '';
    const passesDirection = (c) => !(reasonSelect.value === 'duration' && durDirection)
      || (c.reason === 'duration' && c.cur_duration && c.provider_duration && (durDirection === 'shorter' ? c.cur_duration < c.provider_duration : c.cur_duration > c.provider_duration));
    const visible = (c) => passesId(c) && passesDirection(c) && matchesState(c, stateSelect.value) && matchesReason(c, reasonSelect.value);
    // The counts behind each choice (the other choices and the id filter applied) and how many rows the id filter hides.
    function refreshCounts() {
      Array.from(reasonSelect.options).forEach((o, i) => {
        const n = candidates.filter((c) => passesId(c) && matchesState(c, stateSelect.value) && matchesReason(c, o.value)).length;
        o.textContent = `${REASON_OPTIONS[i][1]} (${n})`;
      });
      Array.from(stateSelect.options).forEach((o, i) => {
        const n = candidates.filter((c) => passesId(c) && matchesReason(c, reasonSelect.value) && matchesState(c, o.value)).length;
        o.textContent = `${STATE_OPTIONS[i][1]} (${n})`;
      });
      const hidden = candidates.filter((c) => stateOf(c) === 'open' && !passesId(c)).length;
      hiddenLine.textContent = !includeUnidentified && hidden ? `${hidden} scene(s) without a StashDB / ThePornDB id hidden.` : '';
    }
    // ---- sort ----
    const SORTS = [
      ['title', 'Title', (c) => (c.scene_title || '').toLowerCase(), true],
      ['size', 'File size', (c) => c.cur_size || 0, false],
      ['resolution', 'Resolution', (c) => (c.cur_height || 0), true],
      ['bitrate', 'Bitrate', (c) => c.cur_mbps || 0, true],
      ['searched', 'Last searched', (c) => c.last_search_at || '', true],
      ['date', 'Scene date', (c) => c.scene_date || '', false],
      ['reason', 'Reason', (c) => c.reason || '', true],
    ];
    let sortKey = 'title';
    let sortReversed = false;
    const sortSelect = el('select', { title: 'Sort the list' }, SORTS.map(([k, t]) => el('option', { value: k, textContent: `Sort: ${t}` })));
    const sortDir = el('button', { type: 'button', className: 'srw-btn', title: 'Reverse the order', textContent: '↑',
      onClick: () => { sortReversed = !sortReversed; sortDir.textContent = sortReversed ? '↓' : '↑'; view.reset(); } });
    sortSelect.addEventListener('change', () => { sortKey = sortSelect.value; view.reset(); });
    const sorted = () => {
      const def = SORTS.find((s) => s[0] === sortKey);
      const asc = def[3] !== sortReversed; // each sort starts in its natural direction (largest first for sizes, A-Z for titles)
      return candidates.filter(visible).sort((a, b) => {
        const x = def[2](a); const y = def[2](b);
        const d = typeof x === 'string' ? x.localeCompare(y) : x - y;
        return asc ? d : -d;
      });
    };
    // ---- selection and bulk actions (the shared selection bar since v0.330.0) ----
    const selected = new Set();
    let pageRows = [];
    const profileSelect = el('select', { title: 'Quality profile for the selected candidates (non-VR files; VR upgrades follow the VR rules)' });
    const BULK_SEARCH_MAX = 10;
    async function runBulk(action, cands, extra = {}) {
      const r = await window.SRW.runOp('upgrades_bulk', { ids: cands.map((c) => c.id), action, ...extra });
      if (r.error) { notify('Upgrade wanted', r.error, 'error'); return null; }
      return r;
    }
    const isOpen = (c) => c.status === 'wanted' || c.status === 'review' || c.status === 'check';
    const searchable = (c) => isOpen(c) && Boolean(c.provider_scene_id);
    const applyProfileBtn = window.SRW.iconButton('button', 'faCheck', 'Set', { className: 'srw-btn', title: 'Set: use this quality profile for the selected candidates', onClick: async () => {
      const r = await runBulk('profile', candidates.filter((c) => selected.has(c.id)), { profile_id: Number(profileSelect.value) || null });
      if (!r) return;
      notify('Upgrade wanted', `Quality profile set on ${r.changed} candidate(s).`, 'success'); load();
    } });
    const profileBox = el('span', { className: 'srw-bulk-profile' }, [el('span', { textContent: 'Quality profile' }), profileSelect, applyProfileBtn]);
    const bulk = window.SRW.buildBulkDismissBar({
      selection: { has: (k) => selected.has(k), add: (k) => selected.add(k), delete: (k) => selected.delete(k), clear: () => selected.clear(),
        items: () => candidates.filter((c) => selected.has(c.id)), get size() { return selected.size; } },
      keyOf: (c) => c.id, pick: (c) => c, noun: 'candidates',
      getPage: () => pageRows, getTotal: () => sorted().length, loadAll: async () => sorted(),
      redraw: () => view.reload(), onDone: () => load(),
      dismissAccepts: (c) => isOpen(c) || c.status === 'grabbed',
      dismissChunk: async (chunk) => {
        const r = await window.SRW.runOp('upgrades_bulk', { ids: chunk.map((c) => c.id), action: 'dismiss' });
        return r.error ? r : { previous: Object.entries(r.previous || {}).map(([id, status]) => ({ id: Number(id), status })) };
      },
      undo: (rows) => window.SRW.runOp('upgrades_bulk', { ids: rows.map((x) => x.id), action: 'restore', statuses: Object.fromEntries(rows.map((x) => [x.id, x.status])) }),
      extraNodes: () => [profileBox],
      extraActions: [
        { label: (n) => `Search now ${n}`, icon: 'faMagnifyingGlass', primary: true, title: `Search now: look for an upgrade, one candidate after the other (at most ${BULK_SEARCH_MAX} at a time, each asks the indexers)`, accepts: searchable,
          run: (rows, btn) => {
            if (rows.length > BULK_SEARCH_MAX) { notify('Upgrade search', `At most ${BULK_SEARCH_MAX} searches at a time (each asks the indexers); ${rows.length} are selected.`, 'info'); return; }
            confirmInline(btn, `Search upgrades for ${rows.length} candidate(s) now? Each is a request to your indexers; a better file is downloaded and replaces the current one after the verified import.`, async () => {
              window.SRW.setBusy(status, `searching ${rows.length}…`);
              const r = await runBulk('search', rows);
              status.textContent = '';
              if (!r) return;
              notify('Upgrade search', `${r.grabbed} of ${r.results.length} grabbed; ${r.results.filter((x) => x.error).length} failed.`, r.grabbed ? 'success' : 'info');
              selected.clear(); load();
            });
          } },
        { label: (n) => `To wishlist ${n}`, icon: 'faHeart', title: 'To wishlist: the normal wishlist search takes only a release that is better than the current file (never a worse one, no last-resort fallback); the old file is replaced after a verified import', accepts: searchable,
          run: (rows, btn) => confirmInline(btn, `Put ${rows.length} candidate(s) on the wishlist? Its search replaces a file only with a better release.`, async () => {
            const r = await runBulk('wishlist', rows);
            if (!r) return;
            const failed = Object.keys(r.errors || {}).length;
            const ids = Object.keys(r.previous).map(Number);
            selected.clear(); await load();
            if (!ids.length) { notify('To wishlist', `${failed} could not be moved (${Object.values(r.errors)[0]}).`, 'error'); return; }
            window.SRW.dismissedNotice(`On the wishlist: ${r.changed} candidate(s)`, failed ? `${failed} could not be moved (${Object.values(r.errors)[0]}).` : 'See Queue > Wanted > Only upgrades.',
              () => window.SRW.runOp('upgrades_bulk', { ids, action: 'unwishlist', previous: r.previous }), () => load(), { bar: bulk, items: rows.filter((c) => ids.includes(c.id)) });
          }) },
        { label: (n) => `Queue for search ${n}`, icon: ['faMagnifyingGlass', 'faClock'], title: 'Queue for search: release the candidates that wait “To check” for the automatic upgrade search', accepts: (c) => c.status === 'check',
          run: async (rows) => {
            const r = await runBulk('approve', rows);
            if (!r) return;
            notify('Upgrade wanted', `${r.changed} candidate(s) queued for the upgrade search.`, 'success'); selected.clear(); load();
          } },
        { label: (n) => `Restore ${n}`, icon: 'faRotateLeft', title: 'Restore: put the dismissed candidates back on the list', accepts: (c) => c.status === 'dismissed',
          run: async (rows) => {
            const r = await runBulk('restore', rows);
            if (!r) return;
            notify('Upgrade wanted', `${r.restored} candidate(s) restored.`, 'success'); selected.clear(); load();
          } },
      ],
    });
    // ---- the rest of the toolbar ----
    const autoLine = el('span', { className: 'srw-hint' });
    const refreshBtn = window.SRW.iconButton('button', 'faMagnifyingGlassChart', 'Find candidates', {
      className: 'srw-btn srw-btn-primary',
      title: 'Find candidates: rebuild the list from the VR check results and the library files',
      onClick: async () => {
        refreshBtn.disabled = true;
        window.SRW.setBusy(status, ' collecting…');
        const r = await window.SRW.runOp('upgrades_refresh');
        refreshBtn.disabled = false;
        status.textContent = r.error ? ` error: ${r.error}`
          : ` found: ${r.vr_2d} 2D-in-VR, ${r.vr_mono} VR mono, ${r.vr_low_quality} low-quality VR, ${r.below_cutoff} below cutoff`;
        load();
      },
    });
    // One-time check of the whole library (v0.237.2): wrong lengths, 2D / mono / small VR files, files below the profile's cutoff.
    const checkLine = el('span', { className: 'srw-hint' });
    let polling = false;
    async function pollLibraryCheck() {
      if (polling) return;
      polling = true;
      try {
        for (;;) {
          const r = await window.SRW.runOp('upgrades_library_check_status');
          const j = (r && r.job) || {};
          if (r.error) { checkLine.textContent = `error: ${r.error}`; break; }
          if (j.running) {
            window.SRW.setBusy(checkLine, `${j.phase || 'working'}${j.total ? ` ${j.done || 0} / ${j.total}` : ''}`);
            await new Promise((res) => setTimeout(res, 3000));
            continue;
          }
          const lastRun = j.phase === 'done' ? j : (r.last || null); // this session's run, or the one kept from before
          const describe = (x) => {
            const c = x.counts || {};
            return `Library checked ${x.finished_at || ''} UTC: ${x.added_duration || 0} wrong-length file(s) added${x.skipped_duration ? ` (${x.skipped_duration} skipped: gone from Stash)` : ''}; found ${c.vr_2d || 0} 2D-in-VR, ${c.vr_mono || 0} VR mono, ${c.vr_low_quality || 0} low-bitrate VR, ${c.below_cutoff || 0} below the cutoff${x.cutoff ? ` (${x.cutoff}p)` : ' (no cutoff set in the quality profile)'}. The result stays in the list below; run it again only when you want a fresh look.`;
          };
          if (j.phase === 'failed') checkLine.textContent = `The library check failed: ${j.error}`;
          else if (lastRun && lastRun.finished_at) { checkLine.textContent = describe(lastRun); if (j.phase === 'done') await load(); }
          else checkLine.textContent = '';
          break;
        }
      } finally { polling = false; }
    }
    // ---- wrong length: the threshold, shorter / longer, and the duration check itself ----
    const durStatus = el('span', { className: 'srw-key-status' });
    const durThreshold = el('input', { type: 'number', min: '1', max: '90', value: '5', className: 'srw-input-narrow', title: 'Deviation in percent from which a file counts as "wrong length"' });
    const durDirSelect = el('select', { title: 'Only files shorter / longer than the provider says' },
      [['', 'shorter or longer'], ['shorter', 'file shorter'], ['longer', 'file longer']].map(([v, t]) => el('option', { value: v, textContent: t })));
    let durPolling = false;
    let durSeenFinish; // the run that was already over when the page opened is not loaded again
    async function pollDuration() {
      if (durPolling) return;
      durPolling = true;
      durRunBtn.disabled = true;
      try {
        for (;;) {
          const st = await window.SRW.runOp('upgrades_duration_status');
          if (st.error) { durStatus.textContent = ` error: ${st.error}`; break; }
          if (st.threshold != null && document.activeElement !== durThreshold) durThreshold.value = String(st.threshold);
          const j = st.job || {};
          const sync = st.sync || {};
          if (sync.running) {
            if (durSeenFinish === undefined) durSeenFinish = null;
            window.SRW.setBusy(durStatus, j.running ? `asking the providers: ${j.phase || ''} ${j.done || 0} / ${j.total || 0}…`
              : `${sync.phase || 'working'}${sync.total ? ` (${sync.done || 0} / ${sync.total})` : ''}…`);
            await new Promise((resolve) => setTimeout(resolve, 3000));
            continue;
          }
          if (sync.error) durStatus.textContent = ` error: ${sync.error}`;
          else if (sync.result) {
            durStatus.textContent = ` ${sync.result.added} added, ${sync.result.removed} dropped${sync.result.skipped ? `, ${sync.result.skipped} skipped` : ''}`
              + `${st.last_checked ? ` — last answer of a provider ${st.last_checked} UTC` : ''}`;
            if (durSeenFinish !== undefined && durSeenFinish !== sync.finished_at) await load();
          } else durStatus.textContent = st.last_checked ? ` last answer of a provider ${st.last_checked} UTC, ${st.checked} scenes compared` : ' not run yet';
          durSeenFinish = sync.finished_at || null;
          break;
        }
      } finally { durPolling = false; durRunBtn.disabled = false; }
    }
    const durRunBtn = window.SRW.iconButton('button', 'faStopwatch', 'Run duration check', {
      title: 'Run duration check: ask the providers (StashDB / ThePornDB) for the length of every scene without a recent answer and compare it with the file; the first run takes long, later runs only ask about new scenes',
      onClick: (e) => confirmInline(e.currentTarget, 'Run the duration check? The providers are asked for the length of every scene without a recent answer (the first run can take an hour or more); then the "wrong length" list is updated.', async () => {
        const r = await window.SRW.runOp('upgrades_duration_sync', { run_check: true, threshold: Number(durThreshold.value) || 5 });
        if (r.error) { notify('Duration check', r.error, 'error'); return; }
        pollDuration();
      }),
    });
    durThreshold.addEventListener('change', async () => {
      durThreshold.value = String(Math.max(1, Math.min(90, Number(durThreshold.value) || 5)));
      const r = await window.SRW.runOp('upgrades_duration_sync', { threshold: Number(durThreshold.value) });
      if (r.error) { notify('Wrong length', r.error, 'error'); return; }
      pollDuration();
    });
    // The check itself is in the toolbar always; the threshold and shorter / longer only mean something for the reason "wrong length".
    const durBox = el('div', { className: 'srw-toolbar', hidden: true }, [
      el('label', {}, ['wrong length: deviation over ', durThreshold, ' %']),
    ]);
    // The reason decides what belongs to "wrong length": the threshold above, shorter / longer in the filter bar.
    const showDuration = () => { durBox.hidden = durDirSelect.hidden = reasonSelect.value !== 'duration'; refreshCounts(); };
    // The choices of the filter bar (v0.330.0; before, a second row of drop-downs above it)
    let noIdBox = null;
    const upgradeFilters = {
      label: 'Reason / status / sort',
      nodes: () => [reasonSelect, durDirSelect, stateSelect, sortSelect, sortDir],
      also: (changed) => {
        noIdBox = el('input', { type: 'checkbox', checked: includeUnidentified, onChange: () => { setUnidentified(noIdBox.checked); refreshCounts(); changed(); } });
        return [el('label', { className: 'srw-provider-filter-item', title: 'Without an id the scene cannot be searched yet; identify it first (Library > Unidentified scenes)' },
          [noIdBox, ' Scenes without StashDB / ThePornDB id'])];
      },
      describe: (add) => {
        const word = (list, v) => list.find((x) => x[0] === v)[1];
        if (reasonSelect.value) add(word(REASON_OPTIONS, reasonSelect.value), () => { reasonSelect.value = ''; showDuration(); });
        if (reasonSelect.value === 'duration' && durDirection) add(`file ${durDirection}`, () => { durDirection = durDirSelect.value = ''; refreshCounts(); });
        if (stateSelect.value !== 'open') add(word(STATE_OPTIONS, stateSelect.value), () => { stateSelect.value = 'open'; refreshCounts(); });
        if (includeUnidentified) add('Without an id too', () => { setUnidentified(false); refreshCounts(); });
      },
      clear: () => { reasonSelect.value = ''; durDirection = durDirSelect.value = ''; stateSelect.value = 'open'; setUnidentified(false); showDuration(); },
    };
    showDuration();
    reasonSelect.addEventListener('change', () => { showDuration(); if (view) view.setFilter({}); });
    stateSelect.addEventListener('change', () => { refreshCounts(); if (view) view.setFilter({}); });
    durDirSelect.addEventListener('change', () => { durDirection = durDirSelect.value; refreshCounts(); if (view) view.setFilter({}); });
    const libraryCheckBtn = window.SRW.iconButton('button', ['faMagnifyingGlassChart', 'faList'], 'Check the whole library…', {
      className: 'srw-btn',
      title: 'Check the whole library: look at every scene of your library once: wrong length, 2D / mono / low-bitrate VR files, files below the quality profile cutoff',
      onClick: (e) => confirmInline(e.currentTarget,
        'Check the whole library once? It asks the providers for the length of every scene (the first run can take an hour or more), looks for 2D / mono / low-bitrate VR files and for files below the cutoff of the quality profile. It only fills this list; nothing is downloaded. The result stays; a second run within 30 days reuses the providers\' lengths and is quick.',
        async () => {
          const r = await window.SRW.runOp('upgrades_library_check_start', {});
          if (r.error) { notify('Library check', r.error, 'error'); return; }
          if (r.skipped) notify('Library check', r.reason, 'info');
          pollLibraryCheck();
        }),
    });
    const section = el('details', { className: 'srw-settings-section srw-panel srw-upgrades' }, [
      el('summary', { textContent: 'Upgrade wanted' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Library files that should be replaced by a better version: 2D files of VR scenes → real VR, '
          + 'monoscopic VR → stereoscopic, VR below 4K / low bitrate → higher resolution (never above 6K / 15 GB), '
          + 'non-VR below the profile cutoff, and files with a wrong length (cut or partial rips: choose the reason "wrong length" for the threshold, shorter / longer and the duration check). Only candidates that are actually better are grabbed; after the '
          + 'verified import the old file goes to the recycle bin.',
      }),
      el('div', { className: 'srw-toolbar srw-upgrade-toolbar' }, [
        refreshBtn, libraryCheckBtn, durRunBtn, status,
      ]),
      durBox,
      el('p', { className: 'srw-hint' }, [durStatus]),
      el('p', { className: 'srw-hint' }, [checkLine]),
      el('p', { className: 'srw-hint' }, [hiddenLine]),
      el('p', { className: 'srw-hint' }, [autoLine, ' ', el('a', { href: '/plugins/stash-release-manager/settings#jobs', textContent: 'Change in Settings > Schedules' })]),
      list,
    ]);

    pollDuration(); // shows the threshold and the last check; a run that is still going is picked up again
    let dryRunButton = false;
    let profiles = [];
    let activeProfileId = '';
    const profileName = (id) => (profiles.find((p) => p.id === id) || {}).name;
    async function load(fresh = true) {
      const r = await window.SRW.runOp('upgrades_list', {}, { fresh });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      candidates = r.candidates || [];
      dryRunButton = Boolean(r.dry_run_button);
      profiles = r.profiles || [];
      activeProfileId = r.active_profile_id || '';
      const keep = profileSelect.value;
      profileSelect.replaceChildren(el('option', { value: '0', textContent: `Settings profile${profileName(Number(activeProfileId)) ? ` (${profileName(Number(activeProfileId))})` : ''}` }),
        ...profiles.map((p) => el('option', { value: String(p.id), textContent: p.name })));
      profileSelect.value = keep || '0';
      for (const id of [...selected]) if (!candidates.some((c) => c.id === id)) selected.delete(id);
      refreshCounts();
      autoLine.textContent = r.enabled
        ? `Automatic search: on, a few candidates (${r.per_run || '20'} per run) at most every ${r.interval_hours || '12'} h.`
        : 'Automatic search: off.';
      if (!view) {
        view = window.SRW.buildFilteredPagedList({
          filters: ['search'],
          perPage: 30,
          showFilterBarFrom: -1, // always there: its filters decide what is listed at all
          bulkBar: bulk.node,
          extraFilters: upgradeFilters,
          onTotal: (n) => { if (!n) { pageRows = []; bulk.update(); } },
          emptyText: 'No upgrade candidates here (try another state, or click "Find candidates").',
          fetchPage: window.SRW.localPageFetcher(() => sorted(), { text: (c) => `${c.scene_title} ${c.file_path} ${c.studio_name || ''}` }),
          // what else decides how a row looks: ticked or not, the dry-run button, the profile names
          reuseRows: true, rowSig: (c) => `${selected.has(c.id) ? 1 : 0}|${dryRunButton ? 1 : 0}|${profiles.map((x) => `${x.id}${x.name}`).join(',')}`,
          renderItems: (items) => { pageRows = items; setTimeout(() => bulk.update(), 0); return el('ul', { className: 'srw-release-list srw-upgrade-list' }, items.map(buildRow)); },
        });
        list.appendChild(view.node);
      }
      view.reload();
    }

    // One row changed (search, wishlist, dismiss, restore, a grab): ask for that candidate only and redraw the list from memory, instead of
    // fetching all of them again (the whole list is ~2 MB).
    async function refreshOne(id) {
      const r = await window.SRW.runOp('upgrades_get', { id });
      if (!r || r.error || !r.candidate) { if (!(r && r.not_found)) await load(); else { candidates = candidates.filter((c) => c.id !== id); selected.delete(id); refreshCounts(); if (view) view.reload(); } return; }
      const at = candidates.findIndex((c) => c.id === id);
      if (at >= 0) candidates[at] = r.candidate; else candidates.push(r.candidate);
      refreshCounts();
      if (view) view.reload();
    }

    function fmtGb(bytes) { return bytes ? `${(bytes / 1e9).toFixed(1)} GB` : '?'; }
    const fmtMin = (s) => (s ? `${Math.round(s / 60)} min` : null);

    function showDryRun(c, r) {
      const counts = {};
      (r.candidates || []).forEach((x) => { counts[x.verdict] = (counts[x.verdict] || 0) + 1; });
      const body = el('div', { className: 'srw-manual-search-panel' }, [
        el('p', { className: r.would_grab ? 'srw-review-warning' : 'srw-hint', textContent: r.would_grab
          ? `Would grab: ${r.would_grab.title} (${fmtGb(r.would_grab.size)}, ${r.would_grab.indexer})`
          : `Nothing better found (${r.result}).` }),
        el('p', { className: 'srw-hint', textContent: Object.entries(counts).map(([k, n]) => `${n}× ${k}`).join(', ') }),
        el('div', { className: 'srw-result-list' }, (r.candidates || []).slice(0, 60).map((x) => el('div', { className: 'srw-manual-search-result srw-result-row' }, [
          el('div', { className: 'srw-result-main' }, [
            el('div', { className: 'srw-result-head' }, [el('span', { className: 'srw-verdict', textContent: x.verdict }), el('span', { textContent: x.title })]),
            el('div', { className: 'srw-result-facts' }, [el('span', { className: 'srw-chips' }, [x.indexer, fmtGb(x.size)].filter(Boolean).map((t) => el('span', { className: 'srw-chip', textContent: t })))]),
          ]),
        ]))),
      ]);
      window.SRW.openModal('Dry run (nothing is downloaded)', body, { subtitle: window.SRW.sceneSubtitle({ title: c.scene_title, studio_name: c.studio_name, scene_date: c.scene_date }) });
    }

    function buildRow(c) {
      const [badge, why] = UPGRADE_REASON[c.reason] || [c.reason, ''];
      const durDir = c.reason === 'duration' && c.cur_duration && c.provider_duration ? (c.cur_duration < c.provider_duration ? 'shorter' : 'longer') : null;
      const sceneHref = `/scenes/${c.scene_id}`;
      const result = el('div', { className: 'srw-hint srw-upgrade-note' });
      // Already in the pipeline (v0.339.1): a download for this scene runs (the search said so, or the upgrade was grabbed) or it is on the wishlist. The row looks
      // like a running download and offers nothing to search or grab again.
      // `in_pipeline` / `scene_gone` come from the server and are true NOW (not what the last search wrote down). A scene that Stash does not have any more (its file
      // went with it) offers only Remove: there is nothing to search an upgrade for.
      const gone = !!c.scene_gone;
      const queued = !gone && c.in_pipeline === true && (c.status === 'wanted' || c.status === 'review' || c.status === 'check');
      const pipeline = gone ? '' : queued ? 'download running' : c.status === 'grabbed' ? 'downloading' : c.status === 'wishlist' ? 'on the wishlist' : '';
      const statusText = gone ? 'the scene is not in Stash any more (its file is gone too): nothing to upgrade -- remove this entry' : {
        wanted: queued ? 'already in the pipeline: a download for this scene is running' : c.last_search_at ? `last searched ${c.last_search_at.slice(0, 16)}: ${c.last_search_result || '—'}` : 'not searched yet',
        grabbed: 'upgrade downloading / importing',
        review: 'possible better file found -- see Queue > Review',
        done: 'replaced (old file in the recycle bin)',
        check: 'found by the library check -- file and provider disagree on the length; look at it, then queue it for the upgrade search or dismiss it',
        dismissed: 'dismissed -- the current file is kept',
        wishlist: 'on the wishlist -- the wishlist search takes care of it',
      }[c.status] || c.status;
      const actions = [];
      const cb = bulk.checkbox(c);
      if (c.status === 'wanted' || c.status === 'review' || c.status === 'check') {
        const grabBtn = window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search now', {
          title: 'Search now: look for an upgrade and download it; after the verified import the current file goes to the recycle bin',
          onClick: (e) => confirmInline(e.currentTarget,
            `Search an upgrade for "${c.scene_title}" and download it? After the verified import the current file goes to the recycle bin.`, async () => {
              window.SRW.setBusy(result, 'searching…');
              const r = await window.SRW.runOp('upgrades_search', { id: c.id, dry_run: false });
              result.textContent = '';
              if (r.error) { notify('Upgrade', r.error, 'error'); return; }
              notify('Upgrade', r.grab ? `Grabbed: ${r.grab.title}` : `Nothing better found (${r.result}).`, r.grab ? 'success' : 'info');
              refreshOne(c.id);
            }),
        });
        const wishBtn = window.SRW.iconButton('button', 'faHeart', 'To wishlist', {
          title: 'To wishlist: the normal wishlist search takes over -- only a release that is better than the current file is taken, never a worse one; the old file is replaced after a verified import',
          onClick: (e) => confirmInline(e.currentTarget, `Put "${c.scene_title}" on the wishlist? Its search replaces the file only with a better release.`, async () => {
            const r = await window.SRW.runOp('upgrades_bulk', { ids: [c.id], action: 'wishlist' });
            if (r.error) { notify('To wishlist', r.error, 'error'); return; }
            if (r.errors && r.errors[String(c.id)]) { notify('To wishlist', r.errors[String(c.id)], 'error'); return; }
            await refreshOne(c.id);
            window.SRW.dismissedNotice(`On the wishlist: ${c.scene_title || 'upgrade'}`, 'See Queue > Wanted > Only upgrades.',
              () => window.SRW.runOp('upgrades_bulk', { ids: [c.id], action: 'unwishlist', previous: r.previous }), () => refreshOne(c.id), { bar: bulk, items: [c] });
          }),
        });
        // An entry you added yourself ("re-added by you") was never a suggestion: it is removed, not dismissed. Same action behind both.
        const dropWord = c.reason === 'readd' ? 'Remove' : 'Dismiss';
        const dismissBtn = el('button', {
          className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: dropWord,
          title: c.reason === 'readd' ? 'Take it off the list, the current file stays' : 'Keep the current file, don\'t search an upgrade',
          onClick: async () => {
            const res = await window.SRW.runOp('upgrades_dismiss', { id: c.id });
            if (res && res.error) { notify(dropWord, `${dropWord} failed: ${res.error}`, 'error'); return; }
            await refreshOne(c.id);
            window.SRW.dismissedNotice(`${c.reason === 'readd' ? 'Removed' : 'Dismissed'}: ${c.scene_title || 'upgrade'}`, 'The current file is kept, no upgrade search.',
              () => window.SRW.runOp('upgrades_bulk', { ids: [c.id], action: 'restore', statuses: { [c.id]: res.previous || 'wanted' } }), () => refreshOne(c.id), { bar: bulk, items: [c] });
          },
        });
        // Own query: type a search, pick a result, Grab -- in a modal. The grab is recorded as an upgrade of THIS file.
        const searchSlot = el('span', { className: 'srw-search-actions' });
        window.SRW.getSearchCapabilities().then((caps) => {
          const sources = (caps && caps.manual_sources) || [];
          if (!sources.length) return;
          const asRelease = { provider: c.provider, scene_stashdb_id: c.provider_scene_id, title: c.scene_title, studio_name: c.studio_name, scene_date: c.scene_date,
            // the file the library has now: the window says "upgrading existing 480p scene" and, when its length is off, both lengths (v0.297.7)
            upgrade: { scene_id: c.scene_id, width: c.cur_width, height: c.cur_height, duration: c.cur_duration, provider_duration: c.provider_duration, is_vr: !!c.is_vr } };
          searchSlot.appendChild(window.SRW.buildManualSearch(asRelease, sources, caps.backend, () => refreshOne(c.id), {
            grab: (candidate) => window.SRW.runOp('upgrades_manual_grab', { id: c.id, candidate }),
          }));
        });
        if (queued || gone) {
          actions.push(dismissBtn);
        } else if (c.provider_scene_id) {
          if (dryRunButton) {
            actions.push(window.SRW.iconButton('button', ['faMagnifyingGlass', 'faCircleInfo'], 'Dry run', {
              className: 'srw-btn', title: 'Dry run: search and show what would be grabbed -- nothing is downloaded',
              onClick: async (e) => {
                const b = e.currentTarget; b.disabled = true; window.SRW.setBusy(result, 'searching…');
                const r = await window.SRW.runOp('upgrades_search', { id: c.id, dry_run: true });
                b.disabled = false; result.textContent = '';
                if (r.error) { notify('Dry run', r.error, 'error'); return; }
                showDryRun(c, r);
              },
            }));
          }
          if (c.status === 'check') {
            actions.push(window.SRW.iconButton('button', ['faMagnifyingGlass', 'faClock'], 'Queue for search', {
              title: 'Queue for search: the length looks right to you -- the automatic upgrade search may take this candidate',
              onClick: async () => {
                const r = await window.SRW.runOp('upgrades_bulk', { ids: [c.id], action: 'approve' });
                if (r.error) { notify('Queue for search', r.error, 'error'); return; }
                refreshOne(c.id);
              },
            }));
          }
          actions.push(grabBtn, searchSlot, wishBtn, dismissBtn);
        } else {
          actions.push(
            el('span', { className: 'srw-hint', textContent: 'No StashDB / ThePornDB id yet -- identify the scene first.' }),
            // The scene goes straight to Review: Identify Scene (v0.241.5; the link to Unidentified scenes only opened that page, and a scene that is
            // parked in _UNMATCHED or already tagged is not listed there).
            window.SRW.iconButton('button', ['faTag', 'faPlus'], 'Send to Review: Identify', {
              title: 'Send to Review: Identify: adds the tag "Review: Identify Scene" (nothing else changes); the tools to find out what the scene is are there (Library > Review: Identify)',
              onClick: async (e) => {
                const b = e.currentTarget;
                b.disabled = true;
                const r = await window.SRW.runOp('compare_review_add', { scene_id: c.scene_id });
                b.disabled = false;
                result.textContent = r.error ? ` error: ${r.error}` : (r.already ? ' is in Review: Identify already' : ' sent to Review: Identify');
              },
            }),
            dismissBtn);
        }
      } else if (c.status === 'dismissed') {
        actions.push(window.SRW.iconButton('button', 'faRotateLeft', 'Restore', { className: 'srw-btn', title: 'Restore: back on the list',
          onClick: async () => {
            const r = await window.SRW.runOp('upgrades_bulk', { ids: [c.id], action: 'restore' });
            if (r.error) { notify('Restore', r.error, 'error'); return; }
            refreshOne(c.id);
          } }));
      } else if (c.status === 'wishlist') {
        actions.push(el('a', { className: 'srw-btn', href: '/plugins/stash-release-manager', textContent: 'On Wishlist', title: 'Queue > Wanted (filter: Only upgrades)' }));
      }
      const chips = [`${c.cur_width}×${c.cur_height}`, fmtGb(c.cur_size), c.cur_mbps ? `${Math.round(c.cur_mbps)} Mbit/s` : null,
        c.reason === 'duration' && c.cur_duration && c.provider_duration
          ? `file ${fmtMin(c.cur_duration)} · provider ${fmtMin(c.provider_duration)} (${c.cur_duration < c.provider_duration ? 'shorter' : 'longer'} by ${Math.round(Math.abs(c.cur_duration - c.provider_duration) / c.provider_duration * 100)} %)` : fmtMin(c.cur_duration),
        c.quality_profile_id && profileName(c.quality_profile_id) ? `profile: ${profileName(c.quality_profile_id)}` : null,
        c.studio_name || null, c.scene_date || null].filter(Boolean);
      return el('li', { className: `srw-release-item srw-upgrade-row${pipeline ? ' srw-state-downloading' : ''}` }, [
        cb,
        el('a', { className: 'srw-vr-thumb-link', href: sceneHref, target: '_blank', rel: 'noopener noreferrer' },
          [gone ? el('span', { className: 'srw-vr-thumb srw-thumb-gone', textContent: 'not in Stash', title: 'Stash has no scene with this id any more' })
            : el('img', { className: 'srw-vr-thumb', src: `/scene/${c.scene_id}/screenshot`, loading: 'lazy', alt: '' })]),
        el('div', { className: 'srw-upgrade-info' }, [
          el('div', { className: 'srw-result-head' }, [
            // A wrong-length file shows its direction in the pill (v0.241.2: "file shorter" / "file longer", the colours of the old Duration page).
            el('span', { className: `srw-upgrade-reason srw-upgrade-reason-${durDir ? (durDir === 'shorter' ? 'dur_short' : 'dur_long') : c.reason}`,
              textContent: durDir ? `file ${durDir}` : badge,
              title: durDir ? (durDir === 'shorter' ? 'The file is shorter than the provider\'s length: a cut or partial rip, a sample, or a wrong length at the provider'
                : 'The file is longer than the provider\'s length (a wrong length at the provider, or a film in one file)') : why }),
            pipeline ? el('span', { className: 'srw-state-pill', textContent: pipeline, title: 'Already in the pipeline: nothing more to search or grab for this scene' }) : null,
            el('a', { className: 'srw-release-title', href: sceneHref, target: '_blank', rel: 'noopener noreferrer', textContent: c.scene_title || `Scene ${c.scene_id}` }),
          ]),
          el('div', { className: 'srw-result-facts' }, [el('span', { className: 'srw-chips' }, chips.map((t) => el('span', { className: 'srw-chip', textContent: t })))]),
          el('div', { className: 'srw-hint', textContent: statusText }),
          el('div', { className: 'srw-maintenance-file-path', textContent: c.file_path }),
          result,
        ]),
        el('div', { className: 'srw-upgrade-actions' }, actions),
      ]);
    }

    load(false); // the kept list is fine when the page is opened; every later full reload asks again
    pollLibraryCheck(); // shows a check that is running already (or the result of the last one)
    return window.SRW.rememberOpen(section, 'maintenance:upgrade-wanted', false);
  }


  // ==================== Compare scenes (2026-09-30, api/scene_compare.py) ====================
  //
  // Two Stash scenes side by side, both playable, to decide visually which one carries the right provider id
  // (or which file to keep). Pairs come from the Organize name-conflict list, scripts or "Add pair" below.
  // The only write is "Remove this ID" (backed up to compare_removed_ids.jsonl + History).
  function buildCompareSection(part = 'both') {
    const { el, confirmInline } = window.SRW;
    const status = el('span', { className: 'srw-key-status' });
    const list = el('div');
    const viewer = el('div', { className: 'srw-cmp-viewer' });
    // The list shows what is still open (open and "later"); the finished pairs sit behind a link (v0.308.0).
    let showDone = false;
    // Open / Finished: two buttons, like Scenes / Movies (v0.321.2; before, a link)
    const sides = [false, true].map((done) => el('button', { type: 'button', className: `srw-kind${done ? '' : ' active'}`,
      onClick: () => { showDone = done; applyFilter(); if (view) view.reset(); } }));
    const sideSwitch = el('div', { className: 'srw-kind-switch' }, sides);
    const aIn = el('input', { type: 'text', placeholder: 'Scene A id', style: 'width: 6rem' });
    const bIn = el('input', { type: 'text', placeholder: 'Scene B id', style: 'width: 6rem' });
    const labelIn = el('input', { type: 'text', placeholder: 'Label (optional)', style: 'width: 12rem' });
    const addBtn = window.SRW.iconButton('button', 'faPlus', 'Add pair', {
      className: 'srw-btn',
      onClick: async () => {
        if (!aIn.value.trim() || !bIn.value.trim()) { window.SRW.notify('Compare scenes', 'Enter both scene ids.', 'warning'); return; }
        const r = await window.SRW.runOp('compare_add', { a: aIn.value.trim(), b: bIn.value.trim(), label: labelIn.value.trim() });
        if (r.error) { window.SRW.notify('Compare scenes', r.error, 'error'); return; }
        window.SRW.notify('Compare scenes', r.added ? 'Pair added.' : 'That pair already exists.', r.added ? 'success' : 'info');
        aIn.value = ''; bIn.value = ''; labelIn.value = '';
        load();
      },
    });
    const refreshBtn = window.SRW.iconButton('button', 'faRotate', 'Reload', { className: 'srw-btn', title: 'Reload: ask again, the list shown is a kept one', onClick: () => load() });
    const closeBtn = window.SRW.iconButton('button', 'faCheckDouble', 'Close resolved pairs', {
      className: 'srw-btn',
      title: 'Close resolved pairs: open pairs where one scene is gone, or both scenes have different provider ids and neither is marked for review',
      onClick: async () => {
        const dry = await window.SRW.runOp('compare_close_resolved', { dry_run: true });
        if (dry.error) { window.SRW.notify('Compare scenes', dry.error, 'error'); return; }
        if (!(dry.pairs || []).length) { window.SRW.notify('Compare scenes', 'No resolved open pairs.', 'info'); return; }
        window.SRW.confirmInline(closeBtn, `Close ${dry.pairs.length} resolved pair(s)? ${dry.pairs.slice(0, 4).map((x) => x.label.slice(0, 40)).join(' | ')}${dry.pairs.length > 4 ? ' …' : ''}`, async () => {
          const r = await window.SRW.runOp('compare_close_resolved', { dry_run: false });
          if (r.error) { window.SRW.notify('Compare scenes', r.error, 'error'); return; }
          window.SRW.notify('Compare scenes', `${r.closed} pair(s) closed.`, 'success');
          load();
        });
      },
    });
    const aliasPanel = buildAliasPanel();
    const nothing = el('p', { hidden: true }, [el('strong', { textContent: 'Nothing to compare: no pair is open.' })]);
    const section = el('details', { className: 'srw-settings-section srw-panel srw-compare' }, [
      el('summary', { textContent: 'Compare scenes' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'For two scenes you suspect are the same video. Play them side by side, see what each provider id really points to, then remove a wrong id or mark the pair done. '
          + 'Pairs are not found by themselves: use “Compare with…” on a scene’s page in Stash, or enter two scene ids here. Nothing is removed without a confirmation.',
      }),
      el('div', { className: 'srw-toolbar' }, [aIn, bIn, labelIn, addBtn]),
      nothing,
      sideSwitch,
      el('div', { className: 'srw-toolbar' }, [refreshBtn, closeBtn, status]),
      list,
      aliasPanel,
    ]);

    let pairs = [];
    let view = null;
    let openId = null;

    let allPairs = [];
    const applyFilter = () => {
      const open = allPairs.filter((p) => p.status !== 'done');
      const done = allPairs.length - open.length;
      pairs = showDone ? allPairs.filter((p) => p.status === 'done') : open;
      sides.forEach((b, i) => { b.textContent = i ? `Finished (${done})` : `Open (${open.length})`; b.classList.toggle('active', Boolean(i) === showDone); });
      closeBtn.hidden = showDone || !open.length;
      nothing.hidden = showDone || open.length > 0;
      list.hidden = !pairs.length;
      status.textContent = pairs.length ? ` ${pairs.length} pair(s)` : '';
      if (view) view.reload();
    };

    async function load() {
      window.SRW.setBusy(status, ' loading…');
      const r = await window.SRW.runOp('compare_pairs', { status: '' });
      if (r.error) { status.textContent = ` error: ${r.error}`; return; }
      allPairs = r.pairs || [];
      if (!view) {
        view = window.SRW.buildFilteredPagedList({
          filters: ['search'], perPage: 20, showFilterBarFrom: 10,
          emptyText: 'No pair here.',
          fetchPage: window.SRW.localPageFetcher(() => pairs, {
            text: (p) => `${p.label || ''} ${p.a ? p.a.title : ''} ${p.b ? p.b.title : ''} ${p.a ? p.a.studio : ''} ${p.scene_a} ${p.scene_b}`,
          }),
          reuseRows: true,
          renderItems: (items) => el('ul', { className: 'srw-release-list' }, items.map(buildPairRow)),
        });
        list.appendChild(view.node);
      }
      applyFilter();
    }

    function sceneSummary(tag, s, id) {
      if (!s) return `${tag}: #${id} (not in Stash)`;
      const res = s.height ? `${s.height}p` : '?';
      return `${tag}: #${s.id} ${s.title || '(no title)'} — ${res}, ${s.minutes} min, ${s.mb} MB`;
    }

    function buildPairRow(p) {
      const badge = { pending: 'open', skipped: 'later', done: 'done' }[p.status] || p.status;
      return el('li', { className: 'srw-release-item' }, [
        el('span', { className: `srw-upgrade-reason srw-upgrade-reason-${p.status === 'done' ? 'done' : 'vr_2d'}`, textContent: badge }),
        el('div', {}, [
          el('div', { className: 'srw-release-title', textContent: p.label || (p.a && p.a.title) || `Pair ${p.id}` }),
          el('div', { className: 'srw-hint', textContent: sceneSummary('A', p.a, p.scene_a) }),
          el('div', { className: 'srw-hint', textContent: sceneSummary('B', p.b, p.scene_b) }),
          p.note ? el('div', { className: 'srw-hint', textContent: `note: ${p.note}` }) : null,
        ]),
        window.SRW.iconButton('button', 'faCodeCompare', 'Compare and decide', { className: 'srw-btn srw-btn-sm srw-btn-primary', onClick: () => openPair(p.id) }),
      ]);
    }

    // After a change: pairs reload both scenes, the review view (p.refresh) reloads its single scene.
    const reopen = (p) => (p.refresh ? p.refresh() : openPair(p.id));
    const fmtDur = (s) => { if (!s) return '?'; const m = Math.floor(s / 60); return `${m}:${String(Math.round(s % 60)).padStart(2, '0')} min`; };
    const fmtMb = (b) => (b ? (b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${Math.round(b / 1e6)} MB`) : '?');

    // Side by side opens in a dialog over the list (v0.270.0), like the review; closing it stops the players.
    let pairModal = null;
    const resetPair = () => {
      viewer.querySelectorAll('video').forEach((v) => { try { v.pause(); v.removeAttribute('src'); v.load(); } catch (e) { /* gone already */ } });
      viewer.replaceChildren(); openId = null;
    };
    function closePair() {
      const m = pairModal; pairModal = null;
      resetPair();
      if (m) m.close();
    }
    function showPairModal(title) {
      if (!pairModal) pairModal = window.SRW.openModal(title, viewer, { size: 'modal-xl srw-modal-wide', onClose: () => { pairModal = null; resetPair(); } });
    }
    // Two scenes that are no stored pair (Import folder): the same view, nothing to write in it; `actions(close)` = {a, b}, one button per column.
    async function showTwo(a, b, { names, actions }) {
      openId = `${a}:${b}`;
      viewer.replaceChildren(busyNote('p', 'Loading both scenes and the provider entries…'));
      showPairModal('Compare scenes');
      const p = await window.SRW.runOp('compare_scenes', { a, b });
      if (openId !== `${a}:${b}`) return;
      if (p.error) { viewer.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${p.error}` })); return; }
      renderPair({ ...p, readonly: true, names, actions: actions(closePair) });
    }

    async function openPair(id) {
      openId = id;
      viewer.replaceChildren(busyNote('p', 'Loading both scenes and the provider entries…'));
      showPairModal('Compare scenes');
      const p = await window.SRW.runOp('compare_pair', { id });
      if (openId !== id) return;
      if (p.error) { viewer.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${p.error}` })); return; }
      renderPair(p);
    }

    function renderPair(p) {
      const videos = [];
      const cols = ['a', 'b'].map((side) => buildColumn(p, side, p[side], videos)[0]);
      const dist = p.phash_distance;
      const distText = dist == null ? '' : dist <= 8
        ? ` Both files look like the SAME video (phash distance ${dist}).`
        : ` The files are DIFFERENT videos (phash distance ${dist}).`;
      const sharedText = p.shared_ids && p.shared_ids.length
        ? `Both scenes carry the same provider id (${p.shared_ids.map((x) => x.slice(0, 8)).join(', ')}).` : 'The scenes carry different provider ids.';
      const setStatus = async (s) => {
        const r = await window.SRW.runOp('compare_status', { id: p.id, status: s });
        if (r.error) { window.SRW.notify('Compare scenes', r.error, 'error'); return; }
        window.SRW.notify('Compare scenes', s === 'done' ? 'Marked done.' : s === 'skipped' ? 'Put on "later".' : 'Reopened.', 'success');
        closePair(); load();
      };
      const action = (icon, label, title, status, cls = 'srw-btn') => window.SRW.compareOption(
        window.SRW.iconButton('button', icon, label, { className: cls, title, onClick: () => setStatus(status) }));
      // a choice that keeps one of the two files stands under that file's column
      const options = p.readonly ? [window.SRW.compareOption(p.actions.a), window.SRW.compareOption(p.actions.b)] : [
        action('faCheck', 'Done', 'This pair is finished; it leaves the open list', 'done', 'srw-btn srw-btn-primary'),
        action('faClock', 'Later', 'I come back to it', 'skipped'),
        action('faRotateLeft', 'Reopen', 'Back to the open list', 'pending'),
      ];
      viewer.replaceChildren(window.SRW.compareView({
        top: [p.readonly ? null : el('h4', { textContent: p.label || `Pair ${p.id}` }), el('p', { className: 'srw-hint', textContent: `${sharedText}${distText}` })].filter(Boolean),
        columns: cols, options,
      }));
    }

    // Returns [the file's column, the tool column or null] (the review has its ids and identify tools beside the player).
    function buildColumn(p, side, s, videos) {
      const tag = side === 'review' ? 'Scene' : ((p.names && p.names[side]) || side.toUpperCase());
      if (!s || s.missing) return [window.SRW.compareColumn({ heading: `${tag}: scene not found` }), null];
      const f = (s.files && s.files[0]) || {};
      const rows = [
        ['Title', s.title || '(none)'], ['Date', s.date || '—'], ['Studio', s.studio || '—'],
        ['Performers', (s.performers || []).join(', ') || '—'],
        ['Length', fmtDur(f.duration)], ['Resolution', f.width ? `${f.width}×${f.height}` : '?'],
        ['Bitrate', f.bit_rate ? `${(f.bit_rate / 1e6).toFixed(1)} Mbit/s` : '?'], ['Size', fmtMb(f.size)],
        ['Codec', f.codec ? `${f.codec}${f.fps ? `, ${Math.round(f.fps)} fps` : ''}` : '?'],
        ['File', (s.files || []).map((x) => x.path).join('\n') || '—'],
        ['Markers', (s.markers || []).length ? s.markers.map((m) => `${Math.round(m.seconds)}s ${m.tag || ''}`).join(', ') : '0'],
        ['Rating / plays', `${s.rating100 == null ? '—' : s.rating100} / ${s.plays || 0} plays, O ${s.o || 0}`],
        ['Tags', `${(s.tags || []).length}${(s.tags || []).length ? `: ${s.tags.slice(0, 8).join(', ')}${s.tags.length > 8 ? '…' : ''}` : ''}`],
        ['Group', (s.groups || []).join(', ') || '—'],
      ];
      const table = el('table', { className: 'srw-cmp-table' }, rows.map(([k, v]) =>
        el('tr', {}, [el('th', { textContent: k }), el('td', { className: k === 'File' ? 'srw-maintenance-file-path' : '', textContent: v })])));
      const ids = (s.stash_ids || []).length ? s.stash_ids.map((i) => {
        const ps = i.provider_scene;
        const info = !ps ? 'not found at the provider' : ps.error ? `lookup failed: ${ps.error}`
          : `“${ps.title || '?'}” · ${ps.date || '?'} · ${ps.studio || '?'} · ${(ps.performers || []).join(', ') || '—'}`;
        const rm = el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: `Remove this ID from ${tag}` });
        rm.addEventListener('click', (e) => confirmInline(e.currentTarget,
          `Remove ${i.provider || 'this'} id ${i.stash_id.slice(0, 8)}… from scene #${s.id}? The scene stays as it is; the id is saved to a backup file.`,
          async () => {
            const r = await window.SRW.runOp('compare_remove_id', { id: p.id, scene_id: s.id, stash_id: i.stash_id });
            if (r.error) { window.SRW.notify('Compare scenes', r.error, 'error'); return; }
            window.SRW.notify('Compare scenes', `ID removed from scene #${s.id}.`, 'success');
            reopen(p);
          }, { danger: true }));
        return el('div', { className: 'srw-cmp-id' }, [
          el('div', {}, [
            el('strong', { textContent: `${i.provider || i.endpoint} ` }),
            i.url ? el('a', { href: i.url, target: '_blank', rel: 'noopener noreferrer', textContent: `${i.stash_id.slice(0, 8)}…` }) : i.stash_id.slice(0, 8),
          ]),
          el('div', { className: 'srw-hint', textContent: info }),
          p.readonly ? null : rm,
        ].filter(Boolean));
      }) : [el('div', { className: 'srw-hint', textContent: 'No provider id on this scene.' })];
      const heading = [`${tag}: `, el('a', { href: `/scenes/${s.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `#${s.id} open in Stash` })];
      const tools = el('div', { className: 'srw-cmp-ids' }, ids);
      const identify = p.readonly || (side !== 'review' && (s.stash_ids || []).length) ? null : buildIdentifyPanel(p, s, tag, (s.stash_ids || []).length > 0);
      const review = side === 'review';
      const column = window.SRW.compareColumn({ heading, name: tag, sceneId: s.id, path: f.path, seconds: f.duration || 0,
        extras: [buildFaceHint(s), buildFramesStrip(s), table, ...(review ? [] : [tools, identify])] });
      videos.push(column.srwPlayer);
      return [column, review ? el('div', { className: 'srw-cmp-split-right' }, [tools, identify].filter(Boolean)) : null];
    }

    // Alias provider ids: a StashDB scene whose video is owned as ANOTHER local scene (the producer sold one video under two
    // titles and the two local scenes were merged) counts as "in the library" -- so it is not listed as missing in
    // "Missing from Catalog", not wishlisted/re-downloaded, and counts for the completeness ratio (api/scene_alias.py).
    function buildAliasPanel() {
      const { el, confirmInline } = window.SRW;
      const listEl = el('div');
      const aIn = el('input', { type: 'text', placeholder: 'StashDB scene id (uuid)', style: 'width: 22rem' });
      const lIn = el('input', { type: 'text', placeholder: 'Local scene id', style: 'width: 7rem' });
      const nIn = el('input', { type: 'text', placeholder: 'Note (optional)', style: 'width: 14rem' });
      const addBtn = window.SRW.iconButton('button', 'faPlus', 'Add alias', { className: 'srw-btn', onClick: async () => {
        const r = await window.SRW.runOp('compare_alias_add', { alias_scene_id: aIn.value.trim(), local_scene_id: lIn.value.trim(), note: nIn.value.trim() });
        if (r.error) { window.SRW.notify('Alias ids', r.error, 'error'); return; }
        window.SRW.notify('Alias ids', 'Alias recorded: that StashDB scene now counts as in the library.', 'success');
        aIn.value = ''; lIn.value = ''; nIn.value = ''; load();
      } });
      async function load() {
        const r = await window.SRW.runOp('compare_aliases');
        if (r.error) { listEl.textContent = `error: ${r.error}`; return; }
        if (!(r.aliases || []).length) { listEl.replaceChildren(el('div', { className: 'srw-hint', textContent: 'No aliases yet.' })); return; }
        listEl.replaceChildren(...r.aliases.map((a) => {
          const rm = el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Remove' });
          rm.addEventListener('click', (e) => confirmInline(e.currentTarget, 'Remove this alias? That StashDB scene is listed as missing again.', async () => {
            await window.SRW.runOp('compare_alias_remove', { row_id: a.id }); load();
          }, { danger: true }));
          const isDup = a.kind === 'duplicate_entry';
          const resolvable = isDup && a.status !== 'open';
          const statusText = { open: 'watching for a StashDB merge', merged: 'StashDB merged it', gone: 'removed on StashDB' }[a.status] || a.status;
          const resolveBtn = resolvable ? window.SRW.iconButton('button', 'faCheck', 'Resolve', { className: 'srw-btn srw-btn-primary',
            title: 'Resolve: use the StashDB data again and take this entry off the list',
            onClick: async (e) => {
              const btn = e.currentTarget;
              const prev = await window.SRW.runOp('compare_alias_resolve_preview', { row_id: a.id });
              if (prev.error) { window.SRW.notify('Duplicate entry', prev.error, 'error'); return; }
              confirmInline(btn, prev.text, async () => {
                const done = await window.SRW.runOp('compare_alias_resolve', { row_id: a.id });
                if (done.error) { window.SRW.notify('Duplicate entry', done.error, 'error'); return; }
                window.SRW.dismissedNotice('StashDB duplicate entry resolved', `Backup: ${done.backup}`,
                  () => window.SRW.runOp('compare_alias_resolve_undo', { applied: done.applied, row: done.row }), () => load());
                load();
              });
            } }) : null;
          return el('div', { className: 'srw-cmp-id' }, [
            el('div', {}, [
              isDup ? el('span', { className: `srw-film-class ${a.status === 'open' ? 'srw-film-class-unsure' : 'srw-film-class-sure'}`, textContent: 'StashDB duplicate',
                title: 'StashDB lists this scene twice under the same title. It is watched; when StashDB merges the entries you can resolve it here.' }) : null,
              isDup ? el('span', { className: 'srw-hint', textContent: ` ${statusText} ` }) : null,
              el('a', { href: `https://stashdb.org/scenes/${a.alias_scene_id}`, target: '_blank', rel: 'noopener noreferrer',
                textContent: a.title || a.alias_scene_id }), ` ${a.scene_date || ''} → local scene `,
              el('a', { href: `/scenes/${a.local_scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `#${a.local_scene_id} ${a.local_title || ''}` })].filter(Boolean)),
            el('div', { className: 'srw-hint', textContent: a.note || '' }), resolveBtn, rm].filter(Boolean));
        }));
      }
      const det = el('details', { className: 'srw-panel' }, [
        el('summary', { textContent: 'Alias ids (same video under a second title) and StashDB duplicates' }),
        el('p', { className: 'srw-hint', textContent: 'A provider scene listed here counts as owned although no local scene carries its id.' }),
        el('div', { className: 'srw-toolbar' }, [aIn, lIn, nIn, addBtn]), listEl]);
      det.addEventListener('toggle', () => { if (det.open) load(); });
      return det;
    }

    // Real frames cut from the file (5 positions) -- the Stash screenshot/cover is the provider's image and says nothing about the file.
    function buildFramesStrip(s) { return buildSceneFrames(s.id); }

    // For a scene without a provider id: find out what it really is (exact fingerprints, then a name search), put
    // the provider's id + metadata on it, or clear what a wrong match left behind and mark it for review.
    function buildIdentifyPanel(p, s, tag, hasIds = false) {
      const out = el('div', { className: 'srw-cmp-identify-out' });
      const stem = ((s.files && s.files[0] && s.files[0].path) || '').split('/').pop()
        .replace(/\.[a-z0-9]{2,4}$/i, '').replace(/\s*[-\[(]?\s*(WEBDL|WEBRip|HDTV|BluRay)[^\])]*[\])]?/i, '')
        .replace(/\s*-?\s*\d{4}-\d{2}-\d{2}/, '').replace(/[._]+/g, ' ').trim();
      const q = el('input', { type: 'text', value: stem, style: 'width: 18rem', title: 'Search text (pre-filled from the file name)' });

      // What speaks for or against a hit, in words (v0.293.0): the length, and whether its title is in the file name.
      const plain = (t) => ` ${(t || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()} `;
      const verdicts = (c) => {
        const mine = ((s.files && s.files[0] && s.files[0].duration) || 0) / 60;
        const rows = [];
        if (!c.minutes) rows.push(['unknown', 'Length not given there']);
        else if (mine && Math.abs(c.minutes / mine - 1) <= 0.1) rows.push(['good', `Length fits (${Math.round(c.minutes)} min)`]);
        else if (mine) rows.push(['bad', `Length differs: ${Math.round(c.minutes)} min there, your file ${Math.round(mine)} min`]);
        const name = plain(((s.files && s.files[0] && s.files[0].path) || '').split('/').pop());
        if (plain(c.title).trim().length >= 4 && name.includes(plain(c.title))) rows.push(['good', 'Title fits the file name']);
        return el('div', { className: 'srw-verdicts' }, rows.map(([tone, text]) => el('span', { className: `srw-verdict srw-verdict-${tone}`, textContent: text })));
      };
      // one sentence on what to do with the hits (Review only)
      const advice = (n) => (p.id !== 0 ? null : el('div', { className: 'srw-advice' }, [
        el('strong', { textContent: n > 1 ? `${n} matches, at most one is right. Play the video and check the performers.` : '1 match. Play the video and check the performers before you take it.' }),
        el('div', { className: 'srw-hint', textContent: n > 1
          ? 'If one fits, choose only “That’s it” on it. If none fits, mark them all “Not this one” and take “Later” or “Dismiss” below.'
          : 'If it fits, choose “That’s it”. If not, choose “Not this one” and take “Later” or “Dismiss” below.' })]));

      const renderCandidates = (items, fingerprint) => {
        if (!items.length) { out.replaceChildren(el('div', { className: 'srw-hint', textContent: fingerprint ? 'No (other) fingerprint match at any provider you set up.' : 'No results.' })); return; }
        out.replaceChildren(...[fingerprint ? advice(items.length) : null].filter(Boolean), el('div', { className: 'srw-hint', textContent: fingerprint ? (items.some((c) => c.provider === 'theporndb')
          ? 'Fingerprint match at ThePornDB (its hash lookup is similarity-based, NOT guaranteed exact -- compare by playing before using it):'
          : `Exact fingerprint match at ${window.SRW.providerLabel(items[0].provider || 'stashdb')}:`) : 'Name search results (not verified -- compare by playing):' }),
          ...items.map((c) => {
            // A scene that already carries a (wrong) id: the match replaces it and the file is renamed / moved right away (v0.260.10).
            const review = p.id === 0;
            const taken = c.held_by_scene ? `Held by scene #${c.held_by_scene}` : hasIds && (s.stash_ids || []).some((i) => i.stash_id === c.provider_id) ? `Already ${tag}'s id` : '';
            const useName = hasIds ? `Use this for ${tag}, rename and move the file` : p.id === 0 ? 'That’s it' : `Use this for ${tag}`;
            const useBtn = window.SRW.iconButton('button', 'faCheck', useName, { className: 'srw-btn srw-btn-sm srw-btn-primary', disabled: taken ? true : undefined, title: taken || useName });
            useBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
              `Put ${c.provider} scene “${c.title || '?'}” (${c.date || '?'}) on scene #${s.id}? Title, date, studio, performers and tags are replaced${hasIds ? ', its current provider id is replaced by this one' : ''}; the old state is saved to the backup file.${hasIds ? ' The file is renamed and moved to the folder of the new scene (only when its fingerprints match it).' : ''}`,
              async () => {
                const r = await window.SRW.runOp('compare_adopt', { id: p.id, scene_id: s.id, provider: c.provider, provider_id: c.provider_id, organize: hasIds });
                if (r.error) { window.SRW.notify('Compare scenes', r.error, 'error'); return; }
                const org = r.organized || null;
                const orgNote = !hasIds ? ' The next Organize run renames the file.'
                  : org && (org.done || []).length ? ' The file was renamed / moved.'
                    : org && ((org.failed || []).length || (org.not_organized || []).length) ? ` The file was NOT renamed: ${((org.failed || [])[0] || {}).reason || ((org.not_organized || [])[0] || {}).reason || 'see the Organize library page'}.`
                      : ' The file already has the right name.';
                window.SRW.notify('Compare scenes', `Scene #${s.id} is now “${r.scene.title}”.${orgNote}${r.review_closed ? ' It left the Review list.' : ''}`, org && (org.failed || []).length ? 'warning' : 'success');
                reopen(p);
              }));
            return el('div', { className: 'srw-cmp-id' }, [
              el('div', {}, [el('strong', { textContent: `${c.provider} ` }),
                c.url ? el('a', { href: c.url, target: '_blank', rel: 'noopener noreferrer', textContent: c.title || c.provider_id }) : (c.title || c.provider_id)]),
              el('div', { className: 'srw-hint', textContent: `${c.date || '?'} · ${c.studio || '?'} · ${(c.performers || []).join(', ') || '—'}` }),
              verdicts(c),
              // In Review a scene you have already is not a dead end (v0.292.0): compare the two and decide, or say the match is wrong.
              review && c.held_by_scene ? el('div', { className: 'srw-held-note', textContent: `You already have this scene: #${c.held_by_scene}.` }) : null,
              el('div', { className: 'srw-toolbar' }, [
                review && c.held_by_scene ? window.SRW.iconButton('button', 'faCodeCompare', 'Compare and decide', { className: 'srw-btn srw-btn-sm srw-btn-primary',
                  title: 'Play both files side by side and choose what to do', onClick: () => renderHeld(s, c, p) }) : useBtn,
                review && fingerprint ? window.SRW.iconButton('button', 'faXmark', 'Not this one', { className: 'srw-btn srw-btn-sm',
                  title: 'The fingerprint at the provider is wrong: this match is not offered for the file again', onClick: () => rejectMatch(s, c, p) }) : null,
              ].filter(Boolean)),
            ].filter(Boolean));
          }));
      };

      const idBtn = window.SRW.iconButton('button', 'faFingerprint', 'Identify by fingerprint', { className: 'srw-btn srw-btn-sm',
        title: 'Looks the file\'s hashes up at StashDB (then ThePornDB) -- exact matches only',
        onClick: async () => {
          idBtn.disabled = true; window.SRW.setBusy(out, 'looking up…');
          const r = await window.SRW.runOp('compare_identify', { id: p.id, scene_id: s.id });
          idBtn.disabled = false;
          if (r.error) { out.textContent = `error: ${r.error}`; return; }
          window.SRW.keepResult(`lookup:${s.id}`, { kind: 'id', r });
          renderCandidates(r.matches || [], true);
        } });
      const renderSearch = (r) => {
        const errs = (r.results || []).filter((x) => x.error);
        renderCandidates((r.results || []).filter((x) => !x.error), false);
        errs.forEach((x) => out.appendChild(el('div', { className: 'srw-hint', textContent: `${x.provider}: ${x.error}` })));
      };
      const searchBtn = window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search by name', { className: 'srw-btn srw-btn-sm',
        onClick: async () => {
          searchBtn.disabled = true; window.SRW.setBusy(out, 'searching…');
          const r = await window.SRW.runOp('compare_search', { id: p.id, scene_id: s.id, query: q.value });
          searchBtn.disabled = false;
          if (r.error) { out.textContent = `error: ${r.error}`; return; }
          window.SRW.keepResult(`lookup:${s.id}`, { kind: 'search', r, query: q.value });
          renderSearch(r);
        } });
      const resetBtn = el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Reset metadata' });
      resetBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
        `Clear title, date, studio, performers, URLs and tags of scene #${s.id} and mark it “Review: Identify Scene”? Markers, rating and play history stay; the old state is saved to the backup file.`,
        async () => {
          const r = await window.SRW.runOp('compare_reset_metadata', { id: p.id, scene_id: s.id });
          if (r.error) { window.SRW.notify('Compare scenes', r.error, 'error'); return; }
          window.SRW.notify('Compare scenes', `Scene #${s.id} reset and marked for review.`, 'success');
          reopen(p);
        }, { danger: true }));
      // Stash's own scrapers (AdultEmpire, IAFD, data18 ...): one request through Stash, results shown, nothing applied unasked.
      const scraperSel = el('select', { title: 'Scraper installed in Stash' });
      window.SRW.runOp('compare_scrapers').then((r) => (r.scrapers || []).forEach((sc) => scraperSel.appendChild(
        el('option', { value: sc.id, textContent: `${sc.name}${sc.name_search ? ' (title)' : ''}${sc.url ? ' (URL)' : ''}` }))));
      const sq = el('input', { type: 'text', value: stem, style: 'width: 18rem', placeholder: 'title, or a page URL (IAFD, data18, AdultEmpire ...)' });
      // IAFD and data18 read a page URL only; the text field says so for the selected scraper.
      const nameSearch = {};
      window.SRW.runOp('compare_scrapers').then((r) => (r.scrapers || []).forEach((sc) => { nameSearch[sc.id] = sc.name_search; }));
      scraperSel.addEventListener('change', () => {
        sq.placeholder = nameSearch[scraperSel.value] === false ? 'page URL of the scene (this scraper has no title search)' : 'title, or a page URL';
      });
      const renderScrape = (r) => {
        if (!(r.results || []).length) { out.textContent = 'The scraper found nothing.'; return; }
        out.replaceChildren(el('div', { className: 'srw-hint', textContent: 'Scraper results (no provider id -- "Apply" only fills title/date/details/URL):' }),
          ...r.results.map((x) => {
            const ap = el('button', { className: 'srw-btn srw-btn-sm', textContent: `Apply to ${tag}` });
            ap.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
              `Put title “${x.title || '?'}”, date, details and URL on scene #${s.id}? Studio and performers stay as they are; the old state is saved.`,
              async () => {
                const r2 = await window.SRW.runOp('compare_apply_scrape', { id: p.id, scene_id: s.id, title: x.title, date: x.date, details: x.details, url: (x.urls || [])[0] });
                if (r2.error) { window.SRW.notify('Compare scenes', r2.error, 'error'); return; }
                window.SRW.notify('Compare scenes', `Scene #${s.id} updated.`, 'success'); reopen(p);
              }));
            return el('div', { className: 'srw-cmp-id' }, [
              el('div', {}, [el('strong', { textContent: x.title || '(no title)' }), ` ${x.date || ''} · ${x.studio || '?'} · ${(x.performers || []).join(', ') || '—'}`]),
              el('div', { className: 'srw-hint', textContent: (x.details || '').slice(0, 220) }),
              (x.urls || [])[0] ? el('a', { href: x.urls[0], target: '_blank', rel: 'noopener noreferrer', textContent: x.urls[0] }) : null, ap]);
          }));
      };
      const sBtn = window.SRW.iconButton('button', 'faWandMagicSparkles', 'Search via Stash scraper', { className: 'srw-btn srw-btn-sm', onClick: async () => {
        sBtn.disabled = true; window.SRW.setBusy(out, 'asking the scraper…');
        const r = await window.SRW.runOp('compare_scrape', { scraper_id: scraperSel.value, query: sq.value });
        sBtn.disabled = false;
        if (r.error) { out.textContent = `error: ${r.error}`; return; }
        window.SRW.keepResult(`lookup:${s.id}`, { kind: 'scrape', r, query: sq.value });
        renderScrape(r);
      } });
      // The last lookup for this scene is shown again when the dialog is reopened or the page reloaded.
      const last = window.SRW.recallResult(`lookup:${s.id}`);
      if (last && last.value) {
        const v = last.value;
        if (v.kind === 'id') renderCandidates(v.r.matches || [], true);
        else if (v.kind === 'search') { q.value = v.query || q.value; renderSearch(v.r); }
        else if (v.kind === 'scrape') { sq.value = v.query || sq.value; renderScrape(v.r); }
        out.prepend(window.SRW.keptNote(last.at));
      }
      if (hasIds) {
        return el('div', { className: 'srw-cmp-identify' }, [
          el('div', { className: 'srw-hint', textContent: `Is the provider id of ${tag} the right one? The fingerprints of the file say what it is; a match can replace the id and rename / move the file in one step.` }),
          el('div', { className: 'srw-toolbar' }, [idBtn]),
          out,
        ]);
      }
      const step = (title, text, nodes) => el('div', { className: 'srw-identify-step' }, [
        el('h6', { textContent: title }), el('div', { className: 'srw-hint', textContent: text }), el('div', { className: 'srw-toolbar' }, nodes)]);
      return el('div', { className: 'srw-cmp-identify' }, [
        el('div', { className: 'srw-hint', textContent: `${tag} has no provider id -- what is it? The results appear below the three ways.` }),
        step('1. Fingerprint (exact)', 'Looks the file itself up. The most reliable way; a provider can still have a wrong fingerprint.', [idBtn]),
        step('2. Name search', 'Text search at the providers. Hits are not verified -- compare by playing.', [q, searchBtn]),
        step('3. Scraper (texts only, no id)', 'Fills title, date, details and URL from a Stash scraper. The scene stays without a provider id.', [scraperSel, sq, sBtn]),
        out,
        step('Leftovers of a wrong match', 'Clears title, date, studio, performers, URLs and tags.', [resetBtn]),
      ]);
    }

    // ===== Review: Identify Scene (2026-10-02): single scenes carrying that Stash tag, same tools as the pairs =====
    const reviewStatus = el('span', { className: 'srw-key-status' });
    const reviewList = el('div');
    const reviewViewer = el('div', { className: 'srw-cmp-viewer' });
    let reviewScenes = [];
    let allReview = [];
    let reviewView = null;
    let reviewOpenId = null;
    // Open = not looked at / still to do; Later = looked at, cannot be resolved now (stays tagged in Stash).
    // No source yet (v0.294.0) = no provider has the facts (yet); still asked every month.
    // Dismissed (v0.266.0) = no provider will ever know it: out of every other view; the re-check still asks for it.
    const REVIEW_FILTERS = [['open', 'Open'], ['later', 'Later'], ['nosource', 'No source yet'], ['ids', 'Has id'], ['', 'All'], ['dismissed', 'Dismissed']];
    let reviewFilter = 'open';
    const reviewFilterBtns = REVIEW_FILTERS.map(([value, label]) => {
      const b = el('button', { className: 'srw-btn srw-btn-sm', textContent: label });
      b.addEventListener('click', () => { reviewFilter = value; applyReviewFilter(); });
      return { value, label, b };
    });
    // Single scenes, and films in the movie folders (their review adds the ThePornDB movie tools): a Scenes | Movies switch at the head of the page
    // (right of the Library menu), looking and remembered like the one on Discover and Queue (v0.295.0). Settings > Content with one area only: no choice.
    const tabOf = (kind) => (kind === 'movies' ? 'movie' : 'scene');
    let reviewTab = tabOf(contentScope === 'both' ? window.SRW_Shell.kind() : contentScope);
    let kindSwitch = null;
    const addKindSwitch = () => {
      const page = document.querySelector('#srw-plugin-root .srw-maintenance-area');
      if (!page) return;
      kindSwitch = window.SRW_Shell.kindToggle(`${reviewTab}s`, (k) => {
        if (tabOf(k) === reviewTab) return;
        window.SRW_Shell.setKind(k);
        reviewTab = tabOf(k);
        kindSwitch.setActive(k);
        closeReview();
        applyReviewFilter();
      });
      kindSwitch.row.classList.add('srw-lib-kinds');
      page.prepend(kindSwitch.row); // gone with the page when another tool is opened
    };
    const applyReviewFilter = () => {
      const inTab = allReview.filter((x) => (x.kind || 'scene') === reviewTab);
      const active = inTab.filter((x) => x.status !== 'dismissed');
      reviewScenes = reviewFilter === 'dismissed' ? inTab.filter((x) => x.status === 'dismissed')
        : active.filter((x) => (reviewFilter === 'ids' ? x.provider_ids > 0 : (!reviewFilter || x.status === reviewFilter)));
      reviewScenes.sort((a, b) => (b.hit ? 1 : 0) - (a.hit ? 1 : 0)); // what the re-check found comes first
      const n = (st) => inTab.filter((x) => x.status === st).length;
      const counts = { open: n('open'), later: n('later'), nosource: n('nosource'), ids: active.filter((x) => x.provider_ids > 0).length, '': active.length, dismissed: n('dismissed') };
      reviewFilterBtns.forEach((f) => {
        f.b.textContent = `${f.label} (${counts[f.value]})`;
        f.b.classList.toggle('srw-btn-primary', f.value === reviewFilter);
      });
      const openOf = (tab) => allReview.filter((x) => (x.kind || 'scene') === tab && x.status === 'open').length;
      if (kindSwitch) kindSwitch.setCounts({ scenes: openOf('scene'), movies: openOf('movie') });
      reviewStatus.textContent = ` ${reviewScenes.length} shown`;
      const identified = active.filter((x) => x.provider_ids > 0).length;
      closeIdentifiedBtn.hidden = !identified || reviewTab !== 'scene'; // not for films: an id alone does not finish a film (it needs its Group)
      setButtonCount(closeIdentifiedBtn, identified, `Close the ${identified} identified one(s): takes the review tag off every scene of this list that has a provider id now`);
      if (reviewView) reviewView.reload();
    };

    // Scenes that were identified some other way (they carry a provider id now) can leave the list in one go: the same "Review done" as in the viewer,
    // one scene after the other (each is backed up first).
    const closeIdentifiedBtn = window.SRW.iconButton('button', 'faCheckDouble', 'Close the identified ones', { className: 'srw-btn', hidden: true,
      title: 'Takes the review tag off every scene of this list that has a provider id now' });
    closeIdentifiedBtn.addEventListener('click', () => {
      const todo = allReview.filter((x) => (x.kind || 'scene') === reviewTab && x.provider_ids > 0 && x.status !== 'dismissed');
      window.SRW.confirmInline(closeIdentifiedBtn, `Take the tag “Review: Identify Scene” off ${todo.length} scene(s) that have a provider id? Everything else stays; each state is saved to the backup file first.`, async () => {
        let done = 0;
        for (const x of todo) {
          window.SRW.setBusy(reviewStatus, ` closing ${done + 1} / ${todo.length}…`);
          const r = await window.SRW.runOp('compare_review_done', { scene_id: x.id });
          if (r.error) { window.SRW.notify('Review', `#${x.id}: ${r.error}`, 'error'); break; }
          done += 1;
        }
        closeReview();
        await loadReview();
        window.SRW.notify('Review', `${done} scene(s) removed from the review list.`, 'success');
      });
    });
    // Selection bar (Dismiss n), the same as on the other lists; one Undo puts the scenes back where they were.
    let reviewShown = [];
    let reviewTotal = 0;
    // Date filter (v0.294.0): the scene's date in Stash, else the one read from the file or folder name (a year alone counts when it overlaps the range).
    let includeUndated = false;
    const inRange = (x, from, until) => {
      const d = x.date || x.name_date;
      if (!d) return includeUndated;
      const first = d.length === 4 ? `${d}-01-01` : d;
      const last = d.length === 4 ? `${d}-12-31` : d;
      return (!from || last >= from) && (!until || first <= until);
    };
    const reviewPages = window.SRW.localPageFetcher(() => reviewScenes, {
      text: (x) => `${x.title || ''} ${x.film_title || ''} ${x.studio || ''} ${x.path || ''} ${x.id} ${(x.performers || []).join(' ')}`,
    });
    const reviewFetch = async (f, page, perPage) => {
      if (!f.dateFrom && !f.dateUntil) return reviewPages(f, page, perPage);
      const all = (await reviewPages({ ...f, dateFrom: '', dateUntil: '' }, 1, 100000)).items.filter((x) => inRange(x, f.dateFrom, f.dateUntil));
      return { total: all.length, items: all.slice((page - 1) * perPage, page * perPage) };
    };
    const undatedFilter = {
      also: (changed) => {
        const box = el('input', { type: 'checkbox', checked: includeUndated });
        box.addEventListener('change', () => { includeUndated = box.checked; changed(); });
        return [el('label', { className: 'srw-bulk-page-select', title: 'With a date range set: also show scenes without any date' }, [box, ' Include undated'])];
      },
      describe: (add) => { if (includeUndated) add('Undated included', () => { includeUndated = false; }); },
      clear: () => { includeUndated = false; },
    };
    // Takes back a status change: only the scenes that still have the status it gave them (a later decision stays).
    const undoReview = (previous, given) => async () => {
      const now = await window.SRW.runOp('compare_review_list', {}, { fresh: true });
      if (now.error) return now;
      const statusNow = new Map((now.scenes || []).map((x) => [String(x.id), x.status]));
      const rows = previous.filter((p) => statusNow.get(String(p.scene_id)) === given);
      if (!rows.length) return { restored: 0 };
      const r = await window.SRW.runOp('compare_review_bulk_status', { rows });
      return r.error ? r : { restored: (r.previous || []).length };
    };
    // One status for the whole selection; the notice takes it back.
    const STATUS_WORDS = { open: 'Open', later: 'Later', nosource: 'No source yet', dismissed: 'Dismissed' };
    const bulkStatus = (status, label, question, danger = false) => ({
      label: (n) => `${label} (${n})`,
      title: status === 'nosource' ? 'No provider has the facts yet: out of Open and Later, still asked every month' : '',
      accepts: (it) => it.status !== status,
      run: (items, btn) => window.SRW.confirmInline(btn, question(items.length), async () => {
        window.SRW.setBusy(reviewStatus, ' working…');
        const r = await window.SRW.runOp('compare_review_bulk_status', { rows: items.map((x) => ({ scene_id: x.id, status })) });
        if (r.error) { reviewStatus.textContent = ''; window.SRW.notify('Review', r.error, 'error'); return; }
        const previous = r.previous || [];
        window.SRW.dismissedNotice(`${STATUS_WORDS[status]}: ${previous.length} scene(s)`, 'They stay tagged in Stash.',
          undoReview(previous, status), () => loadReview(), { bar: reviewBar, items });
        reviewBar.forget(items);
        loadReview();
      }, { danger }),
    });
    const reviewBar = window.SRW.buildBulkDismissBar({
      noDismiss: true, noun: 'scenes',
      getPage: () => reviewShown, getTotal: () => reviewTotal,
      loadAll: async () => (await reviewFetch(reviewView.state, 1, 100000)).items,
      keyOf: (x) => String(x.id), pick: (x) => ({ id: x.id, status: x.status }),
      onDone: async () => { await loadReview(); },
      redraw: () => reviewView.reload(),
      extraActions: [
        bulkStatus('later', 'Later', (n) => `Put ${n} scene(s) on “Later”?`),
        bulkStatus('nosource', 'No source yet', (n) => `Put ${n} scene(s) on “No source yet”?`),
        bulkStatus('open', 'Back to Open', (n) => `Put ${n} scene(s) back to “Open”?`),
        bulkStatus('dismissed', 'Dismiss', (n) => `Dismiss the ${n} selected scenes?`, true),
      ],
    });
    async function setReviewStatus(id, status) {
      const r = await window.SRW.runOp('compare_review_status', { scene_id: id, status });
      if (r.error) window.SRW.notify('Review', r.error, 'error');
      return !r.error;
    }
    async function loadReview() {
      window.SRW.setBusy(reviewStatus, ' loading…');
      const r = await window.SRW.runOp('compare_review_list');
      if (r.error) { reviewStatus.textContent = ` error: ${r.error}`; return; }
      allReview = r.scenes || [];
      if (!reviewView) {
        reviewView = window.SRW.buildFilteredPagedList({
          filters: ['search', 'dates'], perPage: 20, showFilterBarFrom: 10, extraFilters: undatedFilter,
          onTotal: (n) => { reviewTotal = n; },
          emptyText: 'No scene here. “Later” holds the cases you want to come back to, “No source yet” those no provider knows; the tag is “Review: Identify Scene”.',
          fetchPage: reviewFetch,
          renderItems: (items) => {
            reviewShown = items;
            const ul = el('ul', { className: 'srw-release-list' }, items.map(buildReviewRow));
            reviewBar.update();
            return ul;
          },
        });
        reviewList.append(reviewBar.node, reviewView.node);
      }
      applyReviewFilter();
      window.dispatchEvent(new Event('srw:counts-changed'));
    }

    // File name next to the scene it was given (v0.171.2): for the files that carry a provider id, so a wrong match shows up at a glance.
    const reviewWords = (text) => new Set((text || '').toLowerCase().replace(/\.[a-z0-9]{2,4}$/, '').replace(/\b(webdl|webrip|dvd|bluray|hdtv|\d{3,4}p)\b|\(\d{4}\)|[^a-z0-9 ]+/g, ' ')
      .split(/\s+/).filter((w) => w.length >= 3 && !/^\d+$/.test(w) && !['the', 'and', 'scene', 'part', 'episode', 'with', 'for'].includes(w)));
    function reviewCompare(x) {
      if (!(x.provider_ids > 0)) return null;
      const file = (x.path || '').split('/').pop();
      const a = reviewWords(file);
      const b = reviewWords(x.title);
      const same = [...a].some((w) => b.has(w));
      const meta = [x.title ? x.title : 'no title (id only)', x.date, x.studio].filter(Boolean).join(' — ');
      return el('div', { className: 'srw-review-compare' }, [
        el('span', { className: `srw-upgrade-reason ${same ? 'srw-upgrade-reason-ok' : 'srw-upgrade-reason-vr_low_quality'}`, textContent: !x.title ? 'no metadata' : (same ? 'names share words' : 'names differ') }),
        el('div', { className: 'srw-hint', textContent: `File:  ${file}` }),
        el('div', { className: 'srw-hint', textContent: `Scene: ${meta}` }),
      ]);
    }

    // What the re-check found, with the provider page of each candidate and its length next to the file's.
    function reviewHit(x) {
      return el('div', { className: 'srw-hint' }, x.hit.map((m) => el('div', {}, [
        `${m.kind === 'exact' ? 'Same fingerprint' : 'Similar picture'} at ${m.provider_name}: `,
        m.url ? el('a', { href: m.url, target: '_blank', rel: 'noopener noreferrer', textContent: m.title || m.id }) : (m.title || m.id),
        m.seconds ? ` (${Math.round(m.seconds / 60)} min)` : '',
      ])));
    }

    // The row layout of the Wishlist / Stuck lists (v0.240.1): thumbnail, text on the left, the buttons in one column on the right.
    function buildReviewRow(x) {
      const thumb = el('a', { className: 'srw-release-thumb-link', href: `/scenes/${x.id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open the scene in Stash (new tab)' },
        [el('img', { className: 'srw-release-thumb', src: `/scene/${x.id}/screenshot`, alt: '', loading: 'lazy' })]);
      const dismissed = x.status === 'dismissed';
      const exact = (x.hit || []).some((m) => m.kind === 'exact');
      const action = dismissed
        ? window.SRW.iconButton('button', 'faRotateLeft', 'Restore', { className: 'srw-btn srw-btn-sm', onClick: async () => { if (await setReviewStatus(x.id, 'restore')) loadReview(); } })
        : el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss',
          title: 'No provider will ever know it: leaves every list but “Dismissed”; the scene and its file stay as they are',
          onClick: async () => {
            const before = x.status;
            if (!await setReviewStatus(x.id, 'dismissed')) return;
            window.SRW.dismissedNotice(`Dismissed: ${x.title || `scene #${x.id}`}`, 'It is under “Dismissed”; nothing on the scene changed.',
              undoReview([{ scene_id: x.id, status: before }], 'dismissed'), () => loadReview(), { bar: reviewBar, items: [x] });
            loadReview();
          } });
      return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, [
        reviewBar.checkbox(x),
        thumb,
        el('span', { className: 'srw-release-title', textContent: x.title || x.film_title || (x.path || '').split('/').pop() || `Scene ${x.id}` }),
        x.hit ? el('span', { className: `srw-upgrade-reason ${exact ? 'srw-upgrade-reason-ok' : 'srw-upgrade-reason-vr_low_quality'}`,
          textContent: x.kind === 'movie' ? 'scene match' : (exact ? 'new match' : 'possible match, needs review (re-encode?)') }) : null,
        el('span', { className: 'srw-upgrade-reason srw-upgrade-reason-vr_2d', textContent: x.status !== 'open' ? STATUS_WORDS[x.status].toLowerCase() : (x.provider_ids ? 'has id' : 'no id') }),
        !x.date && x.name_date ? el('span', { className: 'srw-hint', textContent: `${x.name_date.length === 4 ? 'year' : 'date'} from file name: ${x.name_date}` }) : null,
        el('span', { className: 'srw-release-date', textContent: `#${x.id} — ${x.height ? `${x.height}p` : '?'}, ${x.minutes == null ? '?' : x.minutes} min, ${x.mb == null ? '?' : x.mb} MB, `
          + `${x.markers} marker(s)${(x.performers || []).length ? `, ${x.performers.join(', ')}` : ''}` }),
        reviewCompare(x),
        x.hit ? reviewHit(x) : null,
        el('div', { className: 'srw-hint srw-maintenance-file-path', textContent: x.path || '' }),
        window.SRW.iconButton('button', 'faCodeCompare', 'Review', { className: 'srw-btn srw-btn-sm srw-btn-primary', onClick: () => openReview(x.id) }),
        action,
      ].filter(Boolean)), {});
    }

    // The review opens in a modal (v0.240.1) over the list instead of below it; closing it (x, Escape, a click beside it, or any finished action) stops the players.
    let reviewModal = null;
    const resetReview = () => {
      reviewViewer.querySelectorAll('video').forEach((v) => { try { v.pause(); v.removeAttribute('src'); v.load(); } catch (e) { /* gone already */ } });
      reviewViewer.replaceChildren(); reviewOpenId = null;
    };
    function closeReview() {
      const m = reviewModal; reviewModal = null;
      resetReview();
      if (m) m.close();
    }
    async function openReview(id) {
      reviewOpenId = id;
      reviewViewer.replaceChildren(busyNote('p', 'Loading the scene and its provider entries…'));
      if (!reviewModal) {
        const x = allReview.find((i) => i.id === id) || {};
        reviewModal = window.SRW.openModal('Review: Identify', reviewViewer, {
          size: 'modal-xl srw-modal-wide',
          subtitle: window.SRW.sceneSubtitle({ title: x.title || x.film_title || (x.path || '').split('/').pop() || `Scene ${id}`, cast: (x.performers || []).map((name) => ({ name })),
            studio_name: x.studio, scene_date: x.date }),
          onClose: () => { reviewModal = null; resetReview(); },
        });
      }
      const s = await window.SRW.runOp('compare_review_scene', { scene_id: id });
      if (reviewOpenId !== id) return;
      if (s.error) { reviewViewer.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${s.error}` })); return; }
      renderReview(s);
    }

    // Film review (2026-10-04): the folder of this scene (all its ungrouped parts), what the earlier ThePornDB runs found, a ThePornDB movie
    // search, and "create Group" -- GROUP data only (studio only when a local one exists), every part of the folder goes in.
    function buildMoviePanel(s, groupLine) {
      const box = el('div', { className: 'srw-panel', style: 'padding: .6rem; margin-top: .6rem' }, [
        el('h5', { textContent: 'Movie / Group' }), busyNote('div', 'Reading the film folder…')]);
      window.SRW.runOp('compare_movie_info', { scene_id: s.id }).then((info) => {
        const groups = info.groups || [];
        groupLine.replaceChildren(...(info.error ? [] : [el('strong', { textContent: 'Group: ' }),
          groups.length ? groups.map((g) => `“${g.name}” (studio: ${g.studio || 'none'})`).join(', ') : 'none yet']));
        if (info.error) { box.replaceChildren(el('h5', { textContent: 'Movie / Group' }), el('div', { className: 'srw-hint', textContent: info.error })); return; }
        if (info.grouped) {
          // Already in a Group: only its studio is left to decide (e.g. a studio that was linked by a similar name).
          const studioIn = el('input', { type: 'text', placeholder: 'studio name (an existing one is used, otherwise it is created)', style: 'width: 24rem' });
          const finish = (r, text) => {
            if (r.error) { window.SRW.notify('Movies', r.error, 'error'); return; }
            window.SRW.notify('Movies', text, 'success'); closeReview(); loadReview();
          };
          const setBtn = window.SRW.iconButton('button', 'faCheck', 'Set studio', { className: 'srw-btn srw-btn-sm srw-btn-primary' });
          setBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
            `Set the studio of the Group(s) to “${studioIn.value}”? A studio of that exact name is used, otherwise it is created.`,
            async () => finish(await window.SRW.runOp('compare_group_studio', { scene_id: s.id, name: studioIn.value }), `Studio set to ${studioIn.value}.`)));
          const clearBtn = el('button', { className: 'srw-btn srw-btn-sm srw-btn-danger', textContent: 'Remove the studio from the Group' });
          clearBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget, 'Remove the studio from the Group(s) of this film?',
            async () => finish(await window.SRW.runOp('compare_group_studio', { scene_id: s.id, clear: true }), 'Studio removed from the Group.')));
          box.replaceChildren(el('h5', { textContent: 'Movie / Group' }),
            el('div', { className: 'srw-hint', textContent: `This film is already in ${info.grouped.map((g) => `“${g.name}” (studio: ${g.studio || 'none'})`).join(', ')}.` }),
            el('div', { className: 'srw-toolbar' }, [studioIn, setBtn, clearBtn]));
          return;
        }
        const done = (r) => {
          window.SRW.notify('Movies', `Group “${r.name}” created with ${r.scenes} scene(s)${(r.notes || []).length ? ` (${r.notes.join('; ')})` : ''}.`, 'success');
          closeReview(); loadReview();
        };
        const candidateRow = (c) => {
          const btn = window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Create group from this movie', { className: 'srw-btn srw-btn-sm srw-btn-primary' });
          btn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
            `Create the Group “${c.title}” (${c.year || '?'}) from ThePornDB and put ${info.scene_ids.length} scene(s) of this folder in it? Group data only; the studio is set only when a local one exists.`,
            async () => {
              btn.disabled = true;
              const r = await window.SRW.runOp('compare_movie_create', { scene_id: s.id, tpdb_id: c.id });
              btn.disabled = false;
              if (r.error) { window.SRW.notify('Movies', r.error, 'error'); return; }
              done(r);
            }));
          const fit = c.length_ok === undefined ? (c.minutes && info.minutes && Math.abs(c.minutes / info.minutes - 1) <= 0.10) : c.length_ok;
          // cover and title open the movie's page (to look before deciding)
          const open = (child) => (c.url ? el('a', { href: c.url, target: '_blank', rel: 'noopener noreferrer', title: 'Open this movie (new tab)' }, [child]) : child);
          return el('div', { className: 'srw-cmp-id srw-movie-hit' }, [
            open(c.image_url ? el('img', { className: 'srw-film-thumb', src: window.SRW.imageSrc(c.image_url), loading: 'lazy', alt: '' })
              : el('span', { className: 'srw-film-thumb srw-film-thumb-empty', textContent: '🎬' })),
            el('div', {}, [el('div', {}, [open(el('strong', { textContent: c.title || '?' })),
              el('span', { className: 'srw-hint', textContent: ` ${c.year || '?'} · ${c.minutes ? `${c.minutes} min` : 'no length'} (folder ${info.minutes} min)${fit ? ' ✓ length matches' : ''} · ${c.site || '?'}${c.from ? ` · ${c.from}` : ''} ` })]),
              btn])]);
        };
        const stored = el('div', {}, (info.stored || []).length
          ? [el('div', { className: 'srw-hint', textContent: 'Found by the earlier ThePornDB runs (no new request):' }), ...info.stored.map(candidateRow)]
          : []);
        const sameGroups = el('div', {}, (info.same_title_groups || []).length ? [
          el('div', { className: 'srw-hint', textContent: 'A Group with this title already exists -- put the film into it:' }),
          ...info.same_title_groups.map((g) => {
            const btn = window.SRW.iconButton('button', ['faLayerGroup', 'faPlus'], 'Add to this group', { className: 'srw-btn srw-btn-sm srw-btn-primary' });
            btn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
              `Put ${info.scene_ids.length} scene(s) of this folder into the existing Group “${g.name}”?`,
              async () => {
                btn.disabled = true;
                const r = await window.SRW.runOp('compare_group_add', { scene_id: s.id, group_id: g.id });
                btn.disabled = false;
                if (r.error) { window.SRW.notify('Movies', r.error, 'error'); return; }
                window.SRW.notify('Movies', `Added to the Group “${r.name}”.`, 'success');
                closeReview(); loadReview();
              }));
            return el('div', { className: 'srw-cmp-id' }, [
              el('div', {}, [el('a', { href: `/groups/${g.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: g.name }),
                el('span', { className: 'srw-hint', textContent: ` ${g.year || '?'} · ${g.minutes ? `${g.minutes} min` : 'no length'} · ${g.scenes} scene(s)${g.studio ? ` · ${g.studio}` : ''}` })]), btn]);
          })] : []);
        const results = el('div');
        const q = el('input', { type: 'text', value: info.title, style: 'width: 20rem', title: 'ThePornDB movie search text (pre-filled from the folder name)' });
        const searchMovies = async () => {
          searchBtn.disabled = true; window.SRW.setBusy(results, 'asking ThePornDB…');
          const r = await window.SRW.runOp('compare_movie_search', { scene_id: s.id, q: q.value });
          searchBtn.disabled = false;
          if (r.error) { results.textContent = `error: ${r.error}`; return; }
          window.SRW.keepResult(`moviehits:${s.id}`, { r, q: q.value });
          showMovieResults(r);
        };
        const searchBtn = window.SRW.iconButton('button', ['faMagnifyingGlass', 'faFilm'], 'Search ThePornDB movies', { className: 'srw-btn srw-btn-sm', onClick: searchMovies });
        const showMovieResults = (r) => {
          if (!(r.results || []).length) { results.textContent = `ThePornDB has no movie for “${r.query}”.`; return; }
          results.replaceChildren(el('div', { className: 'srw-hint', textContent: `Results for “${r.query}”:` }), ...r.results.map(candidateRow));
        };
        // folder and file may call the film differently: both can be searched with one click
        const names = info.names || {};
        const nameChoice = names.folder && names.file && names.folder !== names.file ? el('div', { className: 'srw-toolbar' }, [
          el('span', { className: 'srw-hint', textContent: 'Search for:' }),
          ...[['From the folder', names.folder], ['From the file', names.file]].map(([label, value]) => el('button', {
            className: 'srw-btn srw-btn-sm', textContent: `${label}: ${value}`, title: value, onClick: () => { q.value = value; searchMovies(); } })),
        ]) : null;
        const lastMovies = window.SRW.recallResult(`moviehits:${s.id}`);
        if (lastMovies && lastMovies.value) { q.value = lastMovies.value.q || q.value; showMovieResults(lastMovies.value.r); results.prepend(window.SRW.keptNote(lastMovies.at)); }
        const nameInput = el('input', { type: 'text', value: info.title, style: 'width: 20rem', title: 'Name of the Group' });
        const manualBtn = window.SRW.iconButton('button', ['faFilm', 'faPlus'], 'Create group from the folder name', { className: 'srw-btn srw-btn-sm' });
        manualBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
          `Create the Group “${nameInput.value}” without provider data and put ${info.scene_ids.length} scene(s) of this folder in it?`,
          async () => {
            manualBtn.disabled = true;
            const r = await window.SRW.runOp('compare_movie_create_manual', { scene_id: s.id, name: nameInput.value });
            manualBtn.disabled = false;
            if (r.error) { window.SRW.notify('Movies', r.error, 'error'); return; }
            done(r);
          }));
        box.replaceChildren(
          el('h5', { textContent: `Movie / Group — ${info.title}${info.year ? ` (${info.year})` : ''}` }),
          el('div', { className: 'srw-hint srw-maintenance-file-path', textContent: `${info.folder}\n${info.videos.length} video(s), ${info.minutes} min: ${info.videos.map((v) => `${v.file} (${v.minutes})`).join(', ')}` }),
          sameGroups,
          stored,
          el('div', { className: 'srw-toolbar' }, [q, searchBtn]), ...(nameChoice ? [nameChoice] : []), results,
          el('div', { className: 'srw-toolbar' }, [nameInput, manualBtn]));
        // nothing to show yet: search right away (one request; the answer is kept in this browser)
        if (!(info.stored || []).length && !(lastMovies && lastMovies.value)) searchMovies();
      });
      return box;
    }

    const stopReviewPlayers = () => reviewViewer.querySelectorAll('video').forEach((v) => { try { v.pause(); v.removeAttribute('src'); v.load(); } catch (e) { /* gone */ } });

    // A film whose file got a fingerprint hit: the providers' answer is a single SCENE, which the list's pill alone does not say.
    function filmSceneHit(s, entry) {
      if (!(entry.hit || []).length) return null;
      return el('div', { className: 'srw-held-note' }, entry.hit.map((m) => {
        const no = window.SRW.iconButton('button', 'faXmark', 'Not this one', { className: 'srw-btn srw-btn-sm', title: 'Not this one: do not report this scene for this file again',
          onClick: async () => {
            no.disabled = true;
            entry.hit = entry.hit.filter((x) => x !== m); // the dialog is drawn again before the list is back
            await rejectMatch(s, { provider: m.provider, provider_id: m.id, title: m.title }, null, () => loadReview());
            loadReview();
          } });
        return el('div', {}, [
          el('strong', { textContent: 'Scene match: ' }), `${m.provider_name} has the single scene `,
          m.url ? el('a', { href: m.url, target: '_blank', rel: 'noopener noreferrer', textContent: `“${m.title || m.id}”` }) : `“${m.title || m.id}”`,
          ` with ${m.kind === 'exact' ? 'the same fingerprint as' : 'a similar picture to'} this file`
            + `${entry.minutes >= 45 ? `, but the file runs ${entry.minutes} min and is probably the whole film.` : '.'} `, no]);
      }));
    }

    // "Not this one": remembered in the sidecar (nothing changes in Stash); the match is dropped from the kept lookup too.
    async function rejectMatch(s, c, p, onUndo = null) {
      const args = { scene_id: s.id, provider: c.provider, provider_id: c.provider_id };
      const r = await window.SRW.runOp('import_reject', args);
      if (r.error) { window.SRW.notify('Review', r.error, 'error'); return; }
      const last = window.SRW.recallResult(`lookup:${s.id}`);
      if (last && last.value && last.value.kind === 'id') {
        const matches = (last.value.r.matches || []).filter((x) => x.provider !== c.provider || x.provider_id !== c.provider_id);
        window.SRW.keepResult(`lookup:${s.id}`, { kind: 'id', r: { ...last.value.r, matches } });
      }
      window.SRW.dismissedNotice('Not this one', `“${c.title || c.provider_id}” is not offered for scene #${s.id} again.`,
        () => window.SRW.runOp('import_reject', { ...args, undo: true }), () => { if (onUndo) onUndo(); });
      stopReviewPlayers();
      openReview(s.id);
    }

    // The provider scene is one you have (v0.292.0, built like the "Import failed" dialog): both files side by side, then the decision.
    async function renderHeld(s, c, p) {
      const id = s.id;
      stopReviewPlayers();
      reviewViewer.replaceChildren(busyNote('p', 'Loading both videos…'));
      const r = await window.SRW.runOp('compare_scenes', { a: id, b: c.held_by_scene });
      if (reviewOpenId !== id) return;
      const back = () => { stopReviewPlayers(); openReview(id); };
      if (r.error || !r.a || r.a.missing || !r.b || r.b.missing) {
        reviewViewer.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${r.error || 'one of the scenes is gone'}` }), window.SRW.iconButton('button', 'faArrowLeft', 'Back', { className: 'srw-btn', onClick: back }));
        return;
      }
      const column = (heading, name, sc) => {
        const f = (sc.files || [])[0] || {};
        return window.SRW.compareColumn({ heading, name, sceneId: sc.id, path: f.path, seconds: f.duration || 0, facts: [
          ['Scene', el('a', { href: `/scenes/${sc.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: `#${sc.id} ${sc.title || ''}` })],
          ['File', el('span', { title: f.path || '', textContent: (f.path || '').split('/').pop() || '?' })],
          ['Video', document.createTextNode(`${f.width ? `${f.width}×${f.height}` : '?'} · ${fmtDur(f.duration)} · ${fmtMb(f.size)}${f.codec ? ` · ${f.codec}` : ''}`)]] });
      };
      const cols = [column('This file (in Review)', 'This file', r.a), column('In your library', 'Library', r.b)];
      const status = el('div', { className: 'srw-key-status srw-wf-status' });
      const decide = (e, action, question, done, opts) => window.SRW.confirmInline(e.currentTarget, question, async () => {
        window.SRW.setBusy(status, 'working…');
        const res = await window.SRW.runOp('compare_review_held', { scene_id: id, provider: c.provider, provider_id: c.provider_id, action });
        if (res.error) { status.textContent = ` error: ${res.error}`; window.SRW.notify('Review', res.error, 'error'); return; }
        window.SRW.notify('Review', done, 'success');
        closeReview(); loadReview();
      }, opts);
      const option = (icon, label, text, onClick, cls = 'srw-btn') => window.SRW.compareOption(window.SRW.iconButton('button', icon, label, { className: cls, onClick }), text);
      const a = (r.a.files || [])[0] || {};
      const b = (r.b.files || [])[0] || {};
      const shorter = a.duration && b.duration && a.duration < b.duration * 0.95 ? ` WARNING: this file is shorter (${fmtDur(a.duration)} against ${fmtDur(b.duration)}).` : '';
      reviewViewer.replaceChildren(window.SRW.compareView({
        top: [el('p', {}, [el('strong', { textContent: `${c.provider} scene: ` }),
          c.url ? el('a', { href: c.url, target: '_blank', rel: 'noopener noreferrer', textContent: c.title || c.provider_id }) : (c.title || c.provider_id),
          ` · ${c.date || '?'} · ${c.studio || '?'}${c.minutes ? ` · ${c.minutes} min at the provider` : ''}`])],
        columns: cols,
        options: [
          option('faXmark', 'Not this one', 'The fingerprint at the provider is wrong. Nothing changes; the match is not offered again.', () => rejectMatch(s, c, p), 'srw-btn srw-btn-primary'),
          option('faBoxArchive', `Keep #${r.b.id}`, 'Same scene: this file goes to the recycle bin and its Stash entry is removed.',
            (e) => decide(e, 'keep', `Move this file to the recycle bin and remove scene #${id}? Scene #${r.b.id} stays as it is.`, `Scene #${r.b.id} kept, the other file is in the recycle bin.`, { danger: true })),
          option('faArrowRight', 'Use this file instead', `Same scene: this file takes the place of the file in #${r.b.id}; the old file goes to the recycle bin.`,
            (e) => decide(e, 'replace', `Replace the file of scene #${r.b.id} with this one? The old file goes to the recycle bin.${shorter}`, `The file of scene #${r.b.id} was replaced.`, { danger: true })),
          option('faLayerGroup', 'Keep both', `Same scene: this file becomes a second file of #${r.b.id}. It stays where it is; nothing is deleted.`,
            (e) => decide(e, 'both', `Add this file to scene #${r.b.id} as a second file?`, `The file is now a second file of scene #${r.b.id}.`)),
        ],
        status,
        footer: [window.SRW.iconButton('button', 'faArrowLeft', 'Back', { className: 'srw-btn', onClick: back })],
      }));
    }

    function renderReview(s) {
      const videos = [];
      // p.id 0 = "no pair": the backend then checks the review tag instead of pair membership.
      // After an action the list is read again: a scene that was identified has lost its tag and is gone (v0.171.0); otherwise it stays open.
      const [col, aside] = buildColumn({ id: 0, refresh: async () => { await loadReview(); if (allReview.some((x) => x.id === s.id)) openReview(s.id); else { closeReview(); } } }, 'review', s, videos);
      const setMark = async (status) => {
        const r = await window.SRW.runOp('compare_review_status', { scene_id: s.id, status });
        if (r.error) { window.SRW.notify('Review', r.error, 'error'); return; }
        window.SRW.notify('Review', status === 'open' ? `Scene #${s.id} is open again.` : `Scene #${s.id} put on “${STATUS_WORDS[status]}” (still tagged in Stash).`, 'success');
        closeReview(); loadReview();
      };
      const laterBtn = window.SRW.iconButton('button', 'faClock', 'Later (unresolved)', {
        title: 'Later: I come back to it -- stays tagged in Stash, leaves the Open list', onClick: () => setMark('later') });
      const noSourceBtn = window.SRW.iconButton('button', ['faMagnifyingGlass', 'faBan'], 'No source yet', { title: 'No source yet: looked at, no provider has the facts yet -- still asked every month', onClick: () => setMark('nosource') });
      const reopenBtn = window.SRW.iconButton('button', 'faRotateLeft', 'Reopen', { title: 'Reopen: back to the Open list', onClick: () => setMark('open') });
      const parkBtn = window.SRW.iconButton('button', 'faBoxArchive', 'Move to _UNMATCHED', {
        title: 'Parks the file in scenes/_UNMATCHED (old sub folders kept) and takes the review tag off, so it leaves this list' });
      parkBtn.hidden = (s.files || []).some((f) => (f.path || '').includes('/_UNMATCHED/')); // already parked (in any _UNMATCHED folder)
      parkBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
        `Move the file of scene #${s.id} to scenes/_UNMATCHED/? The scene stays in Stash (path changes, a scan follows) and ${dismissed ? 'it stays dismissed' : 'the review tag is removed'}.`,
        async () => {
          parkBtn.disabled = true;
          const r = await window.SRW.runOp('compare_review_unmatched', { scene_id: s.id });
          parkBtn.disabled = false;
          if (r.error) { window.SRW.notify('Review', r.error, 'error'); return; }
          window.SRW.notify('Review', `Moved to ${r.path}`, 'success');
          closeReview(); loadReview();
        }));
      const entry = allReview.find((x) => x.id === s.id) || {};
      const dismissed = entry.status === 'dismissed';
      const dismissBtn = el('button', { className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss',
        title: 'No provider will ever know it: leaves every list but “Dismissed”',
        onClick: async () => { if (await setReviewStatus(s.id, 'dismissed')) { closeReview(); loadReview(); } } });
      const restoreBtn = window.SRW.iconButton('button', 'faRotateLeft', 'Restore', { title: 'Restore: take it off “Dismissed” again', onClick: async () => { if (await setReviewStatus(s.id, 'restore')) { closeReview(); loadReview(); } } });
      const doneBtn = window.SRW.iconButton('button', 'faCheck', 'Review done', { className: 'srw-btn srw-btn-primary', title: 'Take the review tag off; everything else on the scene stays' });
      doneBtn.addEventListener('click', (e) => window.SRW.confirmInline(e.currentTarget,
        `Take the tag “Review: Identify Scene” off scene #${s.id}? Everything else on the scene stays; the state is saved to the backup file.`
          + (entry.provider_ids ? '' : ' It has no provider id, so it will be listed under Unidentified scenes again (use Dismiss if no provider knows it).'),
        async () => {
          const r = await window.SRW.runOp('compare_review_done', { scene_id: s.id });
          if (r.error) { window.SRW.notify('Review', r.error, 'error'); return; }
          window.SRW.notify('Review', `Scene #${s.id} removed from the review list.`, 'success');
          closeReview(); loadReview();
        }));
      // A film: its Group state and a scene match on top, the Movie / Group tools at the head of the right column.
      let groupLine = null;
      if (entry.kind === 'movie') {
        groupLine = el('div', { className: 'srw-group-line' });
        const panel = buildMoviePanel(s, groupLine);
        if (aside) aside.prepend(panel); else col.appendChild(panel);
      }
      // done and Dismiss stand next to each other, first
      const decisions = [doneBtn, dismissed ? restoreBtn : dismissBtn, ...(dismissed ? [] : [entry.status && entry.status !== 'open' ? reopenBtn : null,
        entry.status === 'later' ? null : laterBtn, entry.status === 'nosource' ? null : noSourceBtn]), parkBtn.hidden ? null : parkBtn];
      reviewViewer.replaceChildren(window.SRW.compareView({
        top: [groupLine, entry.kind === 'movie' ? filmSceneHit(s, entry) : null].filter(Boolean),
        columns: [col, aside].filter(Boolean),
        options: decisions.filter(Boolean).map((b) => window.SRW.compareOption(b)),
      }));
    }

    // Re-check at the providers (v0.266.0): monthly on its own; the button asks now.
    const recheckStatus = el('p', { className: 'srw-hint' });
    let recheckTimer = null;
    const recheckText = (r) => (r.error ? `error: ${r.error}` : `${r.checked} checked, ${r.exact} new match(es), ${r.similar} possible (re-encode?)`
      + (r.errors ? `, ${r.errors} failed lookup(s)` : ''));
    async function recheckPoll(reloadWhenDone) {
      clearTimeout(recheckTimer);
      const r = await window.SRW.runOp('compare_review_recheck_state');
      if (r.error || !recheckStatus.isConnected) return;
      if (r.running) {
        window.SRW.setRunning(recheckStatus, `Asking the providers… ${r.done} / ${r.total}`, r.done);
        recheckTimer = setTimeout(() => recheckPoll(true), 4000);
        return;
      }
      const last = reloadWhenDone ? r.result : r.last;
      recheckStatus.textContent = last ? `Last re-check${last.at ? ` ${new Date(`${last.at.replace(' ', 'T')}Z`).toLocaleDateString()}` : ''}: ${recheckText(last)}` : 'Not re-checked yet.';
      if (reloadWhenDone) loadReview();
    }
    const recheckBtn = window.SRW.iconButton('button', 'faFingerprint', 'Re-check at the providers', {
      className: 'srw-btn', title: 'Ask the providers again about the “Later”, “No source yet” and “Dismissed” scenes without an id; hits come back to Open, nothing is assigned',
      onClick: async () => {
        const r = await window.SRW.runOp('compare_review_recheck', {});
        if (r.error) { window.SRW.notify('Re-check', r.error, 'error'); return; }
        window.SRW.setBusy(recheckStatus, 'Asking the providers…');
        recheckTimer = setTimeout(() => recheckPoll(true), 2000);
      } });

    const reviewSection = el('details', { className: 'srw-settings-section srw-panel srw-compare' }, [
      el('summary', { textContent: 'Review: Identify' }),
      el('p', {
        className: 'srw-hint',
        textContent: 'Scenes and films marked with the Stash tag “Review: Identify Scene” (wrong matches that were reset, cases no provider knows). “Movies” (switch at the top) holds the films of the movie folders: ThePornDB movie search and “create group” come with the player. '
          + 'Play the file, look at real frames, identify by fingerprint or name, search through a Stash scraper, or put a provider id on it. '
          + '“Review done” takes the tag off; “Dismiss” is for what no provider will ever know. “No source yet” is for what no provider has so far. Once a month the providers are asked again about “Later”, “No source yet” and “Dismissed”. Every change is saved to compare_removed_ids.jsonl and History first.',
      }),
      el('div', { className: 'srw-toolbar' }, [el('span', { className: 'srw-view-toggle' }, reviewFilterBtns.map((f) => f.b)), window.SRW.iconButton('button', 'faRotate', 'Reload', { className: 'srw-btn', title: 'Reload: ask again, the list shown is a kept one', onClick: () => loadReview() }), recheckBtn, closeIdentifiedBtn, reviewStatus]),
      recheckStatus,
      reviewList,
    ]);
    if (part === 'viewer') return { showTwo, openPair }; // the dialog alone (Import folder, the scene page)
    // Only the part that is shown is loaded (each area is its own page now).
    if (part === 'review') {
      reviewSection.open = true;
      addKindSwitch();
      loadReview();
      setTimeout(() => recheckPoll(false), 0); // once the section is on the page
      return reviewSection;
    }
    load();
    return section;
  }

  window.SRW_Maintenance = { render, buildMovieSearch, buildCompleteGroup, openCompare: (pairId) => buildCompareSection('viewer').openPair(pairId), get areas() { refreshAreas(); return AREAS.filter((a) => areaShown(a, contentScope)).map((a) => ({ key: a.key, label: a.label, hint: a.hint, group: (AREA_GROUPS.find((g) => g.key === a.group) || {}).label })); } };
})();
