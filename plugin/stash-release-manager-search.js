/**
 * StashReleaseManager - Search page
 * Reachable at /plugins/stash-release-manager/search.
 *
 * Added 2026-09-19 (see PROGRESS.md/roadmap memory) to replace the
 * previous workflow of searching StashDB.org's own website and handing
 * results to Stash/Whisparr via the separate Stasharr browser
 * extension -- this searches directly against whichever metadata
 * provider is configured on the Settings page (StashDB and/or
 * ThePornDB), unlike Whisparr's own search which is locked to
 * whichever single stash-box endpoint Whisparr itself talks to.
 *
 * Two actions once something's found:
 * - Performer/Studio: "Favorite" -- creates the local Stash entity if
 *   it doesn't exist yet (or just flips its favorite flag), then the
 *   existing Favorite-driven watchlist sync picks it up automatically
 *   before the next scan. Labelled "Watch" when the watchlist follows
 *   the watchlist tag instead (2026-09-26, api/watchlist_source.py) --
 *   then it sets that tag, not Favorite.
 * - Scene: "Add to Wishlist" (renamed from "Send to Whisparr"
 *   2026-09-19, Milestone 3 -- the actual indexer search now runs in
 *   this sidecar, not Whisparr) -- StashDB only for now (Whisparr can
 *   only look up StashDB scene ids, same constraint as the Releases
 *   page's own hand-off button).
 */
(function () {
  'use strict';

  const TYPES = [
    { key: 'performers', label: 'Performers' },
    { key: 'studios', label: 'Studios' },
    { key: 'scenes', label: 'Scenes' },
    { key: 'movies', label: 'Movies' }, // ThePornDB only (it has movies; the stash-boxes do not)
  ];
  // What a provider can search: movies only on ThePornDB; the tag search of scenes only on the stash-boxes (ThePornDB's tag filter does not work).
  const hasMovies = (provider) => provider === 'theporndb';
  const hasTagSearch = (provider) => provider !== 'theporndb';
  const PAGE_SIZE = 40; // like the lists of the Queue (a search returns at most 100: a bigger page would never need a pager)

  // The watchlist state of the cards is asked four at a time (every card asks Stash), not all at once.
  const entityStateQueue = [];
  let entityStateRunning = 0;
  function queueEntityState(job) {
    entityStateQueue.push(job);
    pumpEntityState();
  }
  function pumpEntityState() {
    while (entityStateRunning < 4 && entityStateQueue.length) {
      entityStateRunning += 1;
      entityStateQueue.shift()().finally(() => { entityStateRunning -= 1; pumpEntityState(); });
    }
  }

  async function render(container) {
    const { el } = window.SRW;
    container.innerHTML = '';
    container.appendChild(window.SRW.buildPageHeader('search'));
    // Every enabled metadata provider (StashDB, ThePornDB and the stash-boxes added in Settings > Connections), from the provider registry.
    await window.SRW.loadProviders();
    const PROVIDERS = window.SRW.providerKeys().filter((k) => window.SRW.providerInfo(k).enabled !== false)
      .map((k) => ({ key: k, label: window.SRW.providerLabel(k) }));

    // Per-render UI state, not persisted.
    let provider = 'stashdb';
    let type = 'performers'; // 'tags' = the scene search by tag
    let shownMode = null; // 'provider|type' the results on the page belong to
    let searchSeq = 0; // an answer that arrives after the choice changed is dropped
    let shell = null; // the filter bar, built again when the choice or the results change
    let shown = null; // {results, kind, list} of the results on the page
    let status = ''; // result filter
    let order = ''; // '' = as the provider sent them

    // The kinds are tabs, like Scenes | Movies on the other pages of Discover.
    const typeButtons = TYPES.map((t) => el('button', {
      type: 'button', className: 'srw-kind', textContent: t.label,
      onClick: () => { type = t.key === 'scenes' && type === 'tags' ? 'tags' : t.key; updateToggles(); },
    }));

    const tagSelection = { provider: 'stashdb' }; // tag ids belong to one provider: switching it empties the selection
    function updateToggles() {
      typeButtons.forEach((btn, i) => {
        btn.hidden = TYPES[i].key === 'movies' && !hasMovies(provider);
        btn.classList.toggle('active', TYPES[i].key === type || (TYPES[i].key === 'scenes' && type === 'tags'));
      });
      tagSceneArea.hidden = type !== 'tags';
      if (tagSelection.provider !== provider) { tagSelection.provider = provider; selectedTags = []; }
      const name = window.SRW.providerLabel(provider);
      termInput.placeholder = type === 'tags' ? `Search ${name} tags…` : type === 'movies' ? `Search movies on ${name}…` : `Search ${type} on ${name}…`;
      const mode = `${provider}|${type}`;
      const changed = mode !== shownMode;
      if (changed && shownMode !== null) {
        searchSeq += 1; tagLoadSeq += 1; shown = null; status = ''; order = '';
        resultsArea.innerHTML = ''; tagSceneArea.innerHTML = '';
        activePreset = '';
      }
      shownMode = mode;
      fillPresets();
      drawBar();
      if (changed && type === 'tags' && included().length) loadTagScenes();
    }
    const termInput = el('input', {
      type: 'search', className: 'srw-search-input', oninput: () => { if (shell) shell.refresh(); fillPresets(); },
    });
    // Saved searches (v0.289.0): kind, source, search word or tags, status and order under one name; picking one runs it.
    let presets = []; // [{name, provider, type, term, tags: [{id, name, exclude}], status, order}] -- without `type`: a tag preset from before
    let activePreset = ''; // name of the one last run or saved
    let pending = null; // {status, order} a preset wants for the results that are being loaded
    let presetForm = null;
    const presetSelect = el('select', { className: 'srw-filter-preset-select', title: 'Saved searches' });
    const presetControl = el('span', { className: 'srw-filter-presets' }, [presetSelect]);
    const searchBox = el('span', { className: 'srw-find-search' }, [
      termInput,
      window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search', { className: 'srw-btn srw-btn-primary', onClick: () => runSearch() }),
      presetControl,
    ]);
    const barSlot = el('div');
    const resultsArea = el('div', { className: 'srw-search-results' });

    // 'favorites' | 'tag' -- decides the entity button's label; loaded
    // once per page visit, the backend decides the actual action anyway.
    let watchMode = 'favorites';
    let catalogOnWatch = 'off'; // Settings: off / ask / auto -- load the catalog of a newly watched StashDB entity
    const settingsReady = window.SRW.runOp('settings_get_all')
      .then((settings) => {
        try { const parsed = JSON.parse((settings && settings.search_tag_presets) || '[]'); presets = Array.isArray(parsed) ? parsed : []; } catch (e) { presets = []; }
        fillPresets();
        if (settings && settings.watchlist_source) watchMode = settings.watchlist_source; if (settings && settings.catalog_on_watch) catalogOnWatch = settings.catalog_on_watch;
      })
      .catch(() => {});

    async function runSearch(wanted = null) {
      pending = wanted;
      const term = termInput.value.trim();
      if (!term) { resultsArea.innerHTML = ''; return; }
      resultsArea.innerHTML = '';
      const searching = el('p', { className: 'srw-hint' });
      window.SRW.setBusy(searching, 'Searching…');
      resultsArea.appendChild(searching);
      const seq = ++searchSeq;
      const asked = { provider, type };
      try {
        if (type === 'tags') { await runTagSearch(term, seq); return; }
        const response = type === 'movies' ? await window.SRW.runOp('films_search_tpdb', { q: term, limit: 40 })
          : await window.SRW.runOp(`search_${type}`, { provider, term });
        if (seq !== searchSeq) return;
        if (response && response.error) {
          resultsArea.innerHTML = '';
          resultsArea.appendChild(el('p', { className: 'srw-hint', textContent: `Error: ${response.error}` }));
          return;
        }
        // {"total", "results"} -- not a plain array (2026-09-19, see
        // stashdb_client.py's search_performers() docstring for why:
        // a broad term's own result ordering isn't relevance-ranked,
        // so the actually-wanted match can rank well past this
        // request's own cutoff without `total` there'd be no way to
        // tell "here are all the matches" from "here are the first N
        // of many more").
        renderResults(Array.isArray(response.results) ? response.results : [], response.total, asked.type);
        window.SRW.keepResult('lastsearch', { ...asked, term, response });
      } catch (e) {
        if (seq !== searchSeq) return;
        resultsArea.innerHTML = '';
        resultsArea.appendChild(el('p', { className: 'srw-hint', textContent: `Error: ${e.message}` }));
      }
    }
    // "By tag" (v0.207.0, several tags at once + presets v0.210.0): the term finds tags (buttons); a click selects or deselects one. The
    // scenes below carry ALL selected tags (newest first) and are reloaded on every change. A selection stays while searching further tags.
    let selectedTags = []; // [{id, name, exclude}] of the current provider (exclude: scenes WITH this tag are left out; v0.211.0)
    const included = () => selectedTags.filter((t) => !t.exclude);
    const tagState = (id) => { const t = selectedTags.find((x) => x.id === id); return t ? (t.exclude ? 'exclude' : 'include') : ''; };
    function styleTagPick(b) {
      const st = tagState(b.dataset.tagId);
      b.classList.toggle('srw-btn-primary', st === 'include');
      b.classList.toggle('srw-btn-danger', st === 'exclude');
      b.textContent = (st === 'exclude' ? '− ' : '') + b.dataset.tagName;
    }
    const restyleTagPicks = () => document.querySelectorAll('.srw-search-tag-pick').forEach(styleTagPick);
    const tagSceneArea = el('div', { className: 'srw-search-tag-scenes' });

    const usable = () => presets.filter((p) => PROVIDERS.some((x) => x.key === p.provider));
    const canSave = () => (type === 'tags' ? included().length > 0 : Boolean(termInput.value.trim()));
    function fillPresets() {
      if (presetForm) return;
      presetSelect.innerHTML = '';
      presetSelect.appendChild(el('option', { value: '', textContent: activePreset ? `Preset: ${activePreset}` : 'Presets' }));
      const list = usable();
      if (list.length) {
        presetSelect.appendChild(el('optgroup', { label: 'Search with' }, list.map((p, i) => el('option', {
          value: `run:${i}`, textContent: p.provider === provider ? p.name : `${p.name} (${window.SRW.providerLabel(p.provider)})`,
        }))));
      }
      const save = el('option', { value: 'save', textContent: 'Save current search…' });
      save.disabled = !canSave();
      const manage = [save];
      if (presets.some((p) => p.name === activePreset && p.provider === provider)) manage.push(el('option', { value: 'delete', textContent: `Delete “${activePreset}”…` }));
      presetSelect.appendChild(el('optgroup', { label: 'Manage' }, manage));
      presetSelect.value = ''; // picking the same preset again runs it again
    }
    async function persistPresets(next, name) {
      const result = await window.SRW.runOp('settings_set', { key: 'search_tag_presets', value: JSON.stringify(next) });
      if (result && result.error) { window.SRW.notify('Presets', `Saving presets failed: ${result.error}`, 'error'); return false; }
      presets = next;
      activePreset = name;
      return true;
    }
    function applyPreset(p) {
      searchSeq += 1; tagLoadSeq += 1; shown = null; status = ''; order = '';
      resultsArea.innerHTML = ''; tagSceneArea.innerHTML = '';
      provider = p.provider;
      type = p.type || 'tags';
      tagSelection.provider = provider;
      selectedTags = (p.tags || []).map((t) => ({ id: t.id, name: t.name, exclude: !!t.exclude }));
      termInput.value = p.term || '';
      shownMode = `${provider}|${type}`; // the loading below is ours: updateToggles() must not start a second one
      activePreset = p.name;
      updateToggles();
      const wanted = { status: p.status || '', order: p.order || '' };
      if (type === 'tags') loadTagScenes(wanted);
      else runSearch(wanted);
    }
    function openPresetForm() {
      const nameInput = el('input', { type: 'text', placeholder: 'Preset name', value: activePreset, className: 'srw-filter-preset-name' });
      const close = () => { presetForm.remove(); presetForm = null; presetSelect.style.display = ''; fillPresets(); };
      const doSave = async () => {
        const name = nameInput.value.trim();
        if (!name || !canSave()) return;
        const dated = type === 'scenes' || type === 'tags' || type === 'movies';
        const saved = {
          name, provider, type, status, order: order || (dated ? 'date_desc' : ''), // saved searches are mostly about what is new
          term: type === 'tags' ? '' : termInput.value.trim(),
          tags: type === 'tags' ? selectedTags.map((t) => ({ id: t.id, name: t.name, exclude: !!t.exclude })) : [],
        };
        const next = presets.filter((p) => !(p.provider === provider && p.name === name));
        next.push(saved);
        next.sort((a, b) => a.name.localeCompare(b.name));
        if (!await persistPresets(next, name)) return;
        order = saved.order;
        close();
        drawBar(); applyResultFilters();
      };
      nameInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') doSave(); if (e.key === 'Escape') close(); });
      presetForm = el('span', { className: 'srw-inline-confirm' }, [
        nameInput,
        el('button', { type: 'button', className: 'srw-btn srw-btn-primary', textContent: 'Save', onClick: doSave }),
        el('button', { type: 'button', className: 'srw-btn', textContent: 'Cancel', onClick: close }),
      ]);
      presetSelect.style.display = 'none';
      presetControl.appendChild(presetForm);
      nameInput.focus();
    }
    presetSelect.addEventListener('change', () => {
      const chosen = presetSelect.value;
      presetSelect.value = '';
      if (chosen === 'save') openPresetForm();
      else if (chosen === 'delete') {
        const name = activePreset;
        const of = provider;
        window.SRW.confirmInline(presetSelect, `Delete preset "${name}"?`, async () => {
          presetSelect.style.display = '';
          await persistPresets(presets.filter((p) => !(p.provider === of && p.name === name)), '');
          fillPresets();
        }, { danger: true });
      } else if (chosen.startsWith('run:')) applyPreset(usable()[Number(chosen.slice(4))]);
    });
    function renderSelectedTags() {
      fillPresets();
      if (shell) shell.refresh();
    }
    let tagLoadSeq = 0;
    async function loadTagScenes(wanted = null) {
      pending = wanted;
      const seq = ++tagLoadSeq; // a slow answer of an earlier selection must not overwrite a newer one
      tagSceneArea.innerHTML = '';
      shown = null; status = ''; order = '';
      drawBar();
      if (!included().length) {
        if (selectedTags.length) tagSceneArea.appendChild(el('p', { className: 'srw-hint', textContent: 'Select at least one tag a scene must have — excluded tags alone cannot be searched.' }));
        return;
      }
      const without = selectedTags.filter((t) => t.exclude);
      tagSceneArea.appendChild(el('p', { className: 'srw-hint', textContent: `Loading scenes tagged ${included().map((t) => `"${t.name}"`).join(' + ')}${without.length ? ` without ${without.map((t) => `"${t.name}"`).join(', ')}` : ''}…` }));
      try {
        const r = await window.SRW.runOp('search_scenes_by_tag', { provider, tag_ids: included().map((t) => t.id), exclude_ids: selectedTags.filter((t) => t.exclude).map((t) => t.id) });
        if (seq !== tagLoadSeq) return;
        if (r && r.error) { tagSceneArea.innerHTML = ''; tagSceneArea.appendChild(el('p', { className: 'srw-hint', textContent: `Error: ${r.error}` })); return; }
        renderResults(Array.isArray(r.results) ? r.results : [], r.total, 'tags'); // drawn into tagSceneArea
      } catch (e) {
        if (seq !== tagLoadSeq) return;
        tagSceneArea.innerHTML = ''; tagSceneArea.appendChild(el('p', { className: 'srw-hint', textContent: `Error: ${e.message}` }));
      }
    }
    function tagSelectionChanged() {
      renderSelectedTags();
      restyleTagPicks();
      loadTagScenes();
    }
    async function runTagSearch(term, seq) {
      const response = await window.SRW.runOp('search_tags', { provider, term });
      if (seq !== searchSeq) return;
      resultsArea.innerHTML = '';
      if (response && response.error) {
        resultsArea.appendChild(el('p', { className: 'srw-hint', textContent: `Error: ${response.error}` }));
        return;
      }
      const tags = Array.isArray(response.results) ? response.results : [];
      if (!tags.length) { resultsArea.appendChild(el('p', { className: 'srw-hint', textContent: 'No tags found.' })); return; }
      const tagButtons = tags.map((t) => el('button', {
        className: 'srw-btn srw-btn-sm srw-search-tag-pick',
        textContent: t.name, title: t.description || '', 'data-tag-id': t.id, 'data-tag-name': t.name,
        onClick: () => {
          // off -> must have -> must not have -> off
          const st = tagState(t.id);
          if (!st) selectedTags = [...selectedTags, { id: t.id, name: t.name, exclude: false }];
          else if (st === 'include') selectedTags.find((x) => x.id === t.id).exclude = true;
          else selectedTags = selectedTags.filter((x) => x.id !== t.id);
          tagSelectionChanged();
        },
      }));
      resultsArea.appendChild(el('p', { className: 'srw-hint', textContent: `${tags.length}${response.total > tags.length ? ` of ${response.total}` : ''} tag(s) — click once = must have the tag, twice = must not have it, three times = off.` }));
      tagButtons.forEach(styleTagPick);
      resultsArea.appendChild(el('div', { className: 'srw-filter-bar' }, tagButtons));
    }
    termInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') runSearch(); });

    // ---- the one filter bar of the page, as on the other lists: search field, "Filters", the active choices as chips, eraser ----
    const STATUS_OPTIONS = {
      scenes: [['', 'All statuses'], ['new', 'Not on a list'], ['sent_to_whisparr', 'On wishlist'], ['in_library', 'In library'], ['import_failed', 'Import failed'], ['dismissed', 'Dismissed']],
      movies: [['', 'All statuses'], ['new', 'Not on a list'], ['sent_to_whisparr', 'On film wishlist']],
    };
    const statusOf = (x, kind) => {
      if (kind === 'movies') return x.on_list ? 'sent_to_whisparr' : 'new';
      return x.release_status === 'imported' ? 'in_library' : (x.release_status || 'new');
    };
    const studioOf = (x) => (x.studio || {}).name || x.studio_name || '';
    const dateOf = (x) => String(x.date || x.year || '');
    const byText = (get) => (a, b) => get(a).localeCompare(get(b), undefined, { sensitivity: 'base' });
    const SORTS = {
      date_desc: ['Newest first', (a, b) => dateOf(b).localeCompare(dateOf(a))],
      date_asc: ['Oldest first', (a, b) => dateOf(a).localeCompare(dateOf(b))],
      title: ['By title', byText((x) => x.title || x.name || '')],
      studio: ['By studio', byText(studioOf)],
      name: ['By name', byText((x) => x.name || '')],
    };
    const applyResultFilters = () => { if (shell) shell.refresh(); if (shown && shown.list) shown.list.reset(); };
    const barKey = {}; // keeps "Filters open" while the bar is built again
    function drawBar() {
      const sceneMode = type === 'scenes' || type === 'tags';
      const statuses = shown ? STATUS_OPTIONS[shown.kind] : null;
      const sorts = shown && (shown.kind === 'scenes' || shown.kind === 'movies') ? ['date_desc', 'date_asc', 'title', 'studio'] : ['name'];
      const clusters = [
        { label: 'Source', nodes: [window.SRW.buildSelect(PROVIDERS, () => provider, (v) => {
          provider = v;
          if (!hasMovies(provider) && type === 'movies') type = 'scenes';
          if (!hasTagSearch(provider) && type === 'tags') type = 'scenes';
          updateToggles();
        }, 'The stash-box that is searched')] },
        { label: 'Search by', nodes: sceneMode && hasTagSearch(provider) ? [window.SRW.buildSelect(
          [{ key: 'scenes', label: 'Title' }, { key: 'tags', label: 'Tag' }], () => type, (v) => { type = v; updateToggles(); }, 'Scenes by their title or by their tags')] : [] },
        { label: 'Results', nodes: shown ? [
          statuses ? window.SRW.buildSelect(statuses.map(([key, label]) => ({ key, label })), () => status, (v) => { status = v; applyResultFilters(); }, 'What this program or Stash already has') : null,
          window.SRW.buildSelect([{ key: '', label: 'Order as found' }, ...sorts.map((key) => ({ key, label: SORTS[key][0] }))], () => order, (v) => { order = v; applyResultFilters(); }, 'Order of the results'),
        ] : [] },
      ];
      const describe = () => {
        const chips = [];
        if (type === 'tags') {
          selectedTags.forEach((t) => chips.push({
            label: `${t.exclude ? '− ' : ''}${t.name}`,
            title: t.exclude ? 'Scenes with this tag are left out — click to require it instead' : 'Scenes must have this tag — click to leave out scenes with it instead',
            toggle: () => { t.exclude = !t.exclude; tagSelectionChanged(); },
            clear: () => { selectedTags = selectedTags.filter((x) => x.id !== t.id); tagSelectionChanged(); },
          }));
        }
        if (status && statuses) chips.push({ label: statuses.find((o) => o[0] === status)[1], clear: () => { status = ''; drawBar(); applyResultFilters(); } });
        return chips;
      };
      shell = window.SRW.buildFilterShell({
        key: barKey, storeKey: 'filters:find', search: searchBox, clusters, describe,
        hasText: () => Boolean(termInput.value.trim()),
        onClear: () => {
          searchSeq += 1; tagLoadSeq += 1; shown = null; status = ''; order = ''; selectedTags = []; termInput.value = '';
          resultsArea.innerHTML = ''; tagSceneArea.innerHTML = '';
          window.SRW.forgetResult('lastsearch');
          activePreset = ''; fillPresets();
          drawBar();
        },
      });
      barSlot.replaceChildren(shell.node);
    }

    // "Add" / "Add + search" of the ticked scenes, one after the other (every call goes through Stash).
    const addActions = (selection, after) => [false, true].map((search) => ({
      label: (n) => (search ? `Add + search ${n}` : `Add ${n}`),
      icon: search ? ['faPlus', 'faMagnifyingGlass'] : 'faPlus',
      primary: search,
      title: search ? 'Put the selected scenes on the wishlist and search the indexers right now'
        : 'Put the selected scenes on the wishlist without searching now -- the scheduled search finds them later',
      accepts: (x) => !x.release_status,
      run: (items, btn) => window.SRW.confirmInline(btn,
        `Add ${items.length} scene(s) to your wishlist${search ? ' and search for them now' : '? The scheduled search finds them later'}${search ? '?' : '.'} They are sent one at a time, which can take a while.`,
        async () => {
          btn.style.display = '';
          btn.disabled = true;
          const failures = [];
          let added = 0;
          for (let i = 0; i < items.length; i++) {
            const scene = items[i];
            btn.textContent = `Sending... (${i + 1}/${items.length})`;
            try {
              const r = await window.SRW.runOp('search_handoff_scene', { provider, scene, ...(search ? {} : { search: false }) });
              if (r.error) { failures.push(`${scene.title || scene.id}: ${r.error}`); continue; }
              if (r.stash_scene_id) scene.stash_scene_id = r.stash_scene_id;
              scene.release_status = r.already_in_library ? 'in_library' : 'sent_to_whisparr';
              selection.delete(scene.id);
              added += 1;
            } catch (err) { failures.push(`${scene.title || scene.id}: ${err.message}`); }
          }
          if (added) window.SRW.notify(`Added ${added} scene(s) to the wishlist`, '', 'success');
          if (failures.length) window.SRW.notify(`${failures.length} of ${items.length} scene(s) failed`, failures.join('\n'), 'error');
          after();
        }),
    }));

    function renderResults(results, total, kind) {
      const out = kind === 'tags' ? tagSceneArea : resultsArea; // tag mode: below the found tags
      out.innerHTML = '';
      const look = kind === 'tags' ? 'scenes' : kind;
      status = (pending && pending.status) || ''; order = (pending && pending.order) || '';
      pending = null;
      shown = results.length ? { results, kind: look, list: null } : null;
      drawBar();
      if (!results.length) {
        out.appendChild(el('p', { className: 'srw-hint', textContent: 'No results.' }));
        return;
      }
      // `total` is null when the provider itself doesn't report one (StashDB's studio search has no count).
      if (total != null && total > results.length) {
        out.appendChild(el('p', {
          className: 'srw-callout',
          textContent: kind === 'tags'
            ? `Showing the newest ${results.length} of ${total} scenes with ${included().length > 1 ? 'these tags' : 'this tag'}.`
            : `Showing ${results.length} of ${total} matches — try a more specific search term to find one further down the list (this provider doesn’t rank results by relevance to your search).`,
        }));
      }
      const matching = () => {
        let items = status ? results.filter((x) => statusOf(x, look) === status) : results;
        if (order) items = [...items].sort(SORTS[order][1]);
        return items;
      };
      let pageRows = [];
      let list = null;
      let bulk = null;
      if (look === 'scenes') {
        const ticked = new Map();
        const selection = {
          has: (k) => ticked.has(k), add: (k, item) => ticked.set(k, item), delete: (k) => ticked.delete(k), clear: () => ticked.clear(),
          items: () => [...ticked.values()], get size() { return ticked.size; },
        };
        const addable = (rows) => rows.filter((x) => !x.release_status);
        bulk = window.SRW.buildBulkDismissBar({
          noDismiss: true, selection, keyOf: (x) => x.id, pick: (x) => x,
          getPage: () => addable(pageRows), getTotal: () => addable(matching()).length, loadAll: async () => addable(matching()),
          onDone: () => {}, redraw: () => list.reload(),
          extraActions: addActions(selection, () => { bulk.update(); list.reload(); }),
        });
        bulk.selection = selection;
      }
      const card = (r) => {
        if (look === 'movies') return buildMovieCard(r);
        if (look !== 'scenes') return buildEntityCard(r, look === 'performers' ? 'performer' : 'studio');
        const node = buildSceneCard(r, () => { bulk.selection.delete(r.id); bulk.update(); });
        if (!r.release_status) node.prepend(bulk.checkbox(r));
        return node;
      };
      list = window.SRW.buildFilteredPagedList({
        perPage: PAGE_SIZE,
        bulkBar: bulk && bulk.node,
        emptyText: 'Nothing matches the current filter.',
        fetchPage: async (f, page, perPage) => {
          const items = matching();
          pageRows = items.slice((page - 1) * perPage, page * perPage);
          return { total: items.length, items: pageRows };
        },
        onTotal: (n) => { if (!n) pageRows = []; if (bulk) bulk.update(); },
        renderItems: (items) => el('div', { className: 'srw-search-grid' }, items.map(card)),
      });
      shown.list = list;
      out.appendChild(list.node);
      list.reset();
    }

    // Same box for every card (v0.205.2): a missing or broken image becomes a grey placeholder of the same size, so the text and the
    // buttons of cards in one row start at the same height. The buttons sit in a footer pushed to the bottom of the card.
    // `item` = {kind, id} of a performer, studio or scene: its picture comes from Stash (when it is in Stash) or from the sidecar's cache of the
    // stash-box picture (v0.256.0); `url` is the stash-box address the result carried, used only when the sidecar has nothing.
    function cardImage(url, landscape = false, contain = false, item = null) {
      const cls = `srw-search-card-image${landscape ? ' srw-search-card-image-scene' : ''}${contain ? ' srw-search-card-image-contain' : ''}`;
      const box = () => el('div', { className: `${cls} srw-search-card-noimage` });
      if (!url && !item) return box();
      const img = el('img', { className: cls, alt: '', loading: 'lazy' });
      img.addEventListener('error', () => img.replaceWith(box()));
      if (item) window.SRW.coverImage(img, { kind: item.kind, provider, id: item.id, fallback: url || '', onNone: () => img.replaceWith(box()) });
      else img.src = window.SRW.imageSrc(url);
      return img;
    }
    // The image and the title open the item's page on the provider's own website in a new tab (`source_url` comes with the result).
    const linked = (node, url) => (url
      ? el('a', { href: url, target: '_blank', rel: 'noopener noreferrer', className: 'srw-search-card-link', title: 'Open on the provider’s website' }, [node])
      : node);
    const cardFooter = (...nodes) => el('div', { className: 'srw-search-card-actions' }, nodes);

    // A ThePornDB movie: "Add to film wishlist" puts it on the Films wishlist (the same call as the Films page's "Add film").
    function buildMovieCard(m) {
      const card = el('div', { className: 'srw-search-card' });
      const slug = (m.record || {}).slug;
      const link = slug ? `https://theporndb.net/movies/${slug}` : null;
      card.appendChild(linked(cardImage(m.image_url), link));
      card.appendChild(linked(el('div', { className: 'srw-search-card-title', textContent: m.title || '(untitled)' }), link));
      const meta = [m.year, m.studio_name, m.duration_min ? `${Math.round(m.duration_min)} min` : null].filter(Boolean).join(' · ');
      if (meta) card.appendChild(el('p', { className: 'srw-hint', textContent: meta }));
      const cast = (m.performers || []).slice(0, 8).join(', ');
      if (cast) card.appendChild(el('p', { className: 'srw-hint', textContent: cast + ((m.performers || []).length > 8 ? ', …' : '') }));
      const status = el('span', { className: 'srw-key-status' });
      const footer = cardFooter();
      const onList = () => { m.on_list = true; footer.replaceChildren(el('span', { className: 'srw-unverified-badge', textContent: 'on film wishlist' })); };
      if (m.on_list) { onList(); card.appendChild(footer); return card; }
      const btn = el('button', { className: 'srw-btn srw-btn-primary', textContent: 'Add to film wishlist', title: 'Put the movie on the Films wishlist' });
      btn.addEventListener('click', () => window.SRW.confirmInline(btn, `Add "${m.title}" to the film wishlist?`, async () => {
        status.textContent = ' adding...';
        try {
          const r = await window.SRW.runOp('films_add', { movie: m.record });
          if (r.error) { status.textContent = ` error: ${r.error}`; return; }
          status.textContent = '';
          window.SRW.notify(r.created ? `Film wishlist: ${m.title}` : `Already on the film wishlist: ${m.title}`, '', 'success');
          onList();
        } catch (err) { status.textContent = ` error: ${err.message}`; }
      }));
      footer.replaceChildren(btn, status);
      card.appendChild(footer);
      return card;
    }

    function buildEntityCard(entity, entityType) {
      const card = el('div', { className: 'srw-search-card' });
      card.appendChild(linked(cardImage(entity.image_url, false, entityType === 'studio', { kind: entityType, id: entity.id }), entity.source_url)); // a studio logo is shown whole, not cropped
      const icon = window.SRW.entityIcon(entityType);
      card.appendChild(linked(el('div', { className: 'srw-search-card-title' }, [icon, ' ' + entity.name]), entity.source_url));
      if (entity.is_favorite) {
        const providerLabel = window.SRW.providerLabel(provider);
        card.appendChild(el('p', {
          className: 'srw-hint', textContent: `★ already favorited on ${providerLabel}`,
        }));
      }
      const status = el('span', { className: 'srw-key-status' });
      const tagMode = watchMode === 'tag';
      // The same endpoints as the buttons of the browser userscript on stash-box pages (v0.240.20): the card knows whether the entry is on the watchlist,
      // offers "Add to watchlist" or "Remove from watchlist", and a removal only clears the watchlist mark (nothing is deleted in Stash).
      // Only the kind chosen in Settings > Watchlist source is offered: the watchlist (eye) or Stash's favorites (heart).
      const wk = window.SRW.watchKind(watchMode);
      const addBtn = window.SRW.iconButton('button', wk.add, wk.addLabel, {
        className: 'srw-btn srw-btn-primary', disabled: true,
        title: tagMode ? 'Add to watchlist: sets the watchlist tag in Stash, creating the entry in Stash if needed'
          : 'Add to favorites: stars it in Stash, creating the entry in Stash if needed',
      });
      const onList = el('span', { className: 'srw-history-category', textContent: wk.on, hidden: true });
      const removeBtn = window.SRW.iconButton('button', wk.remove, wk.removeLabel, {
        title: `${wk.removeLabel}: clears ${tagMode ? 'the watchlist tag' : 'the favorite star'} in Stash; nothing is deleted`, hidden: true,
      });
      const paintWatch = (watched) => { entity.watched = watched; addBtn.hidden = watched; onList.hidden = !watched; removeBtn.hidden = !watched; };
      const ask = { provider, entity_type: entityType, stashdb_id: entity.id, name: entity.name };
      if (entity.watched !== undefined) { paintWatch(entity.watched); addBtn.disabled = false; } else queueEntityState(async () => {
        try {
          const st = await window.SRW.runOp('search_entity_state', ask);
          if (st && !st.error) { paintWatch(Boolean(st.watched)); addBtn.disabled = false; return; }
        } catch (err) { /* the add button still works without the state */ }
        addBtn.disabled = false;
      });
      addBtn.addEventListener('click', async () => {
        addBtn.disabled = true;
        status.textContent = ' saving...';
        try {
          const result = await window.SRW.runOp('search_entity_watch', { ...ask, watched: true });
          if (result.error) { status.textContent = ` error: ${result.error}`; addBtn.disabled = false; return; }
          status.textContent = result.created ? ` created in Stash, ${tagMode ? 'on the watchlist' : 'now a favorite'}` : (tagMode ? ' added to the watchlist' : ' now a favorite');
          paintWatch(true);
          addBtn.disabled = false;
          if (provider !== 'theporndb' && catalogOnWatch !== 'off') offerCatalogLoad(card, entity, entityType);
        } catch (err) {
          status.textContent = ` error: ${err.message}`;
          addBtn.disabled = false;
        }
      });
      removeBtn.addEventListener('click', async () => {
        removeBtn.disabled = true;
        status.textContent = ' removing...';
        try {
          const result = await window.SRW.runOp('search_entity_watch', { ...ask, watched: false });
          if (result.error) { status.textContent = ` error: ${result.error}`; return; }
          status.textContent = tagMode ? ' taken off the watchlist' : ' no longer a favorite';
          paintWatch(false);
        } catch (err) {
          status.textContent = ` error: ${err.message}`;
        } finally { removeBtn.disabled = false; }
      });
      card.appendChild(cardFooter(addBtn, onList, removeBtn, status));
      return card;
    }

    // Setting "Load the catalog for new watchlist entries": 'ask' = a button with a confirmation, 'auto' = starts at once.
    function offerCatalogLoad(card, entity, entityType) {
      const { el } = window.SRW;
      const status = el('span', { className: 'srw-key-status' });
      const start = async () => {
        status.textContent = ' starting...';
        try {
          const r = await window.SRW.runOp('backlog_load_catalog', {
            provider: provider, entity_type: entityType, entity_stashdb_id: entity.id, name: entity.name,
          });
          status.textContent = r.error ? ` error: ${r.error}`
            : (r.started ? ` loading ${r.years.length} year(s) in the background -- see Missing from Catalog` : ' nothing to load (all years loaded or outside the date window)');
        } catch (err) { status.textContent = ` error: ${err.message}`; }
      };
      if (catalogOnWatch === 'auto') { start(); card.appendChild(status); return; }
      const loadBtn = el('button', { className: 'srw-btn', textContent: 'Load releases' });
      loadBtn.addEventListener('click', () => window.SRW.confirmInline(loadBtn, `Load the releases of "${entity.name}" now?`, start));
      card.appendChild(loadBtn);
      card.appendChild(status);
    }

    // A scene card knows what this program has done with the scene (v0.206.0): `scene.release_status` comes with the search result
    // (sent_to_whisparr / imported / import_failed / dismissed, or nothing). The card takes the calendar's colour for that state and offers
    // what fits it: Add / Add + search, or Search now / Dismiss for a scene on the wishlist, or Restore for a dismissed one.
    const STATE_LABEL = { sent_to_whisparr: 'On Wishlist', in_library: 'In library', imported: 'Imported', import_failed: 'Import failed', dismissed: 'Dismissed' };

    function buildSceneCard(scene, onAdded = null) {
      const card = el('div', { className: 'srw-search-card' });
      const imageLink = linked(cardImage(scene.image_url, true, false, { kind: 'scene', id: scene.id }), scene.source_url); // scenes are landscape (3/2), people and studios portrait (2/3)
      card.appendChild(imageLink);
      const badge = el('span', { className: 'srw-search-card-badge' });
      const titleLink = linked(el('div', { className: 'srw-search-card-title', textContent: scene.title || '(untitled)' }), scene.source_url);
      card.appendChild(titleLink);
      const meta = [(scene.studio || {}).name, scene.date].filter(Boolean).join(' · ');
      if (meta) card.appendChild(el('p', { className: 'srw-hint', textContent: meta }));
      const performerNames = (scene.performers || []).map((p) => p.name).join(', ');
      if (performerNames) card.appendChild(el('p', { className: 'srw-hint', textContent: performerNames }));

      const status = el('span', { className: 'srw-key-status' });
      const footer = cardFooter();
      const title = scene.title || scene.id;
      let state = scene.release_status || null;

      const sceneOp = (mode, extra = {}) => window.SRW.runOp(mode, { provider, scene_stashdb_id: scene.id, ...extra });
      // Add (search = false) / Add + search / Search now: all go through the one hand-off.
      const handoff = async (search) => {
        window.SRW.setBusy(status, search ? 'adding and searching...' : 'adding...');
        try {
          const result = await window.SRW.runOp('search_handoff_scene', { provider, scene, ...(search ? {} : { search: false }) });
          if (result.error) {
            status.textContent = ` error: ${result.error}`;
            window.SRW.notify(`Adding failed: ${title}`, result.error, 'error');
            return;
          }
          window.SRW.notifyHandoff(title, result);
          status.textContent = '';
          if (result.stash_scene_id) scene.stash_scene_id = result.stash_scene_id;
          setState(result.already_in_library ? 'in_library' : 'sent_to_whisparr');
        } catch (err) {
          status.textContent = ` error: ${err.message}`;
        }
      };
      const button = (text, cls, titleText, onClick) => el('button', { className: cls.startsWith('btn ') ? cls : `srw-btn ${cls}`.trim(), textContent: text, title: titleText, ...(onClick ? { onClick } : {}) });
      const confirmed = (text, cls, titleText, question, run) => {
        const b = button(text, cls, titleText);
        b.addEventListener('click', () => window.SRW.confirmInline(b, question, run));
        return b;
      };

      function setState(next) {
        const changed = next !== state;
        state = next;
        scene.release_status = next;
        const tick = card.querySelector('.srw-row-select');
        if (changed && next && tick) { tick.remove(); if (onAdded) onAdded(); }
        Object.keys(STATE_LABEL).forEach((k) => card.classList.toggle(`srw-search-card-state-${k}`, k === state));
        // A scene Stash has: image and title open it in your Stash (otherwise the provider's page).
        [imageLink, titleLink].forEach((a) => {
          if (!a || a.tagName !== 'A') return;
          const own = state === 'in_library' && scene.stash_scene_id;
          a.href = own ? `/scenes/${scene.stash_scene_id}` : (scene.source_url || a.href);
          a.title = own ? 'Open the scene in your Stash' : 'Open on the provider’s website';
        });
        badge.textContent = state ? STATE_LABEL[state] : '';
        badge.hidden = !state;
        const buttons = [];
        if (!state) {
          buttons.push(
            confirmed('Add', '', 'Put it on the wishlist without searching now -- the scheduled search finds it later',
              `Add "${title}" to your wishlist? It is searched by the schedule, not right now.`, () => handoff(false)),
            confirmed('Add + search', 'srw-btn-primary', 'Put it on the wishlist and search the indexers right now',
              `Add "${title}" to your wishlist and search for it?`, () => handoff(true)));
        } else if (state === 'sent_to_whisparr') {
          buttons.push(
            button('Search now', 'srw-btn-whisparr', 'Ask the indexers for it right now', () => handoff(true)),
            button('Dismiss', 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', 'Take it off the wishlist (Restore brings it back)', async () => {
              status.textContent = ' dismissing...';
              const r = await sceneOp('releases_dismiss');
              if (r.error) { status.textContent = ` error: ${r.error}`; return; }
              status.textContent = '';
              setState('dismissed');
            }));
        } else if (state === 'in_library' && scene.stash_scene_id) {
          // Fetch it again although a file exists (a sample, a cut or a wrong file): v0.209.0. The old file is replaced after a verified download.
          const readd = async (search) => {
            window.SRW.setBusy(status, search ? 're-adding and searching...' : 're-adding...');
            try {
              const r = await window.SRW.runOp('search_readd_scene', { provider, scene, ...(search ? {} : { search: false }) });
              if (r.error) { status.textContent = ` error: ${r.error}`; return; }
              window.SRW.notifyReadd(title, r);
              status.textContent = r.grabbed ? ' grabbed' : ' on the upgrade list';
            } catch (err) { status.textContent = ` error: ${err.message}`; }
          };
          const readdText = `Fetch “${title}” again although Stash has a file? A verified download replaces that file; the old one goes to the recycle bin.`;
          buttons.push(
            confirmed('Re-add', '', 'Put it on the upgrade list although a file exists -- the scheduled search finds a new one',
              `${readdText} It is searched by the schedule, not right now.`, () => readd(false)),
            confirmed('Re-add + search', '', 'The same, and search the indexers right now', readdText, () => readd(true)));
        } else if (state === 'dismissed') {
          buttons.push(button('Restore', '', 'Back to the releases list; Add puts it on the wishlist again', async () => {
            status.textContent = ' restoring...';
            const r = await sceneOp('releases_undismiss');
            if (r.error) { status.textContent = ` error: ${r.error}`; return; }
            status.textContent = '';
            setState(null);
          }));
        }
        footer.replaceChildren(...buttons, status);
      }
      card.insertBefore(badge, card.children[1]);
      setState(state);
      card.appendChild(footer);
      return card;
    }

    container.appendChild(el('div', { className: 'srw-kind-switch' }, typeButtons));
    container.appendChild(barSlot);
    container.appendChild(resultsArea);
    container.appendChild(tagSceneArea);
    updateToggles(); // marks the tab and builds the bar

    // The last search (not a tag search) is shown again after a reload or when the page is opened again (v0.240.12); a new search replaces it.
    await settingsReady; // the cards of a restored search need the watchlist source
    const lastSearch = window.SRW.recallResult('lastsearch', 24 * 3600000);
    if (lastSearch && lastSearch.value && PROVIDERS.some((p) => p.key === lastSearch.value.provider) && lastSearch.value.type !== 'tags') {
      const v = lastSearch.value;
      provider = v.provider; type = v.type; termInput.value = v.term || '';
      updateToggles();
      renderResults(Array.isArray(v.response.results) ? v.response.results : [], v.response.total, type);
      resultsArea.prepend(window.SRW.keptNote(lastSearch.at));
    }
    // "Find ..." from Home / the jump-to palette (UI v2): /discover/find?q=<name> searches for that name at once.
    const asked = new URLSearchParams(window.location.search).get('q');
    if (asked && asked.trim()) {
      termInput.value = asked.trim();
      if (!['performers', 'studios'].includes(type)) { type = 'performers'; updateToggles(); }
      termInput.dispatchEvent(new Event('input'));
      runSearch();
    }
  }

  window.SRW_Search = { render };
})();
