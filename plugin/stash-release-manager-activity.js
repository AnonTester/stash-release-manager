/**
 * StashReleaseManager - Activity
 *
 * Consolidates what the Releases page's "On Wishlist"/"Imported"
 * sections already show (2026-09-21, user request after noticing
 * 'import_failed' releases had NO visible home anywhere in this
 * plugin's UI -- only a transient alert() after manually clicking "Run
 * file import now" on the Settings page) into one dedicated view:
 * what's currently downloading (live progress), what got imported, and
 * what failed to import. Read-only/informational by design -- the
 * triage actions (Search now, Fix wrong download, Restore a dismiss,
 * the review-candidate box) stay on the Releases page, which already
 * has them; this page is a complementary status view, not a
 * replacement.
 *
 * What to actually DO about an 'import_failed' release (retry? surface
 * the failure reason, which isn't persisted anywhere today? a manual
 * fix flow?) is explicitly a follow-up decision, not answered here --
 * this page only makes the existing gap visible.
 */
(function () {
  'use strict';

  // Live push since v0.78.0 (2026-09-26, see core.js's attachLive()):
  // detach() of the current subscription.
  let liveDetach = null;
  // Scene ids of every release in "Downloading & importing" at the last render.
  let listedDownloadIds = new Set();
  // Renders can overlap (a push event arrives while one is still loading):
  // only the newest one gets to put its result on the page.
  let renderSeq = 0;

  // Asks for the download status once (set by the page that is showing); called when the browser tab becomes visible again.
  let refreshProgress = null;
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && refreshProgress && document.querySelector('.srw-activity-page')) refreshProgress();
  });

  // A Dismiss made on this page takes its row out at once (buildSection); the server's live push of the same change must not rebuild the page (filters,
  // page numbers and open panels would be lost, and the rebuild asks the sidecar about ten times, about 2 s each). So a push is checked QUIETLY: the page
  // is read again, but only built again when something OTHER than the rows removed here changed (v0.250.0).
  let lastActivityKeys = null; // what the shown page was built from: one entry per scene / movie row
  const locallyRemoved = new Set(); // 'provider:scene' of the rows taken out here since that build
  let selfChangeAt = 0;
  let quietTimer = null;
  const sceneKey = (r) => `${r.provider}:${r.scene_stashdb_id}`;
  function liveChanged(container) {
    clearTimeout(quietTimer);
    // right after an own change the check waits for the clicking to pause; otherwise it follows the push after a moment
    quietTimer = setTimeout(() => window.SRW.whenNoOpenPanel(container, () => render(container, true)), Date.now() - selfChangeAt < 20000 ? 8000 : 1500);
  }
  // The keys of everything the page shows. A movie's progress changes all the time and is not part of it.
  function activityKeys(responses, reviews, films) {
    const rows = responses.flatMap((r) => (r.rows || []).map((x) => `${x.provider}:${x.scene_stashdb_id}|${x.entity_stashdb_id}|${x.status}|${x.last_search_result || ''}|${x.last_search_at || ''}|${x.download_job_id || ''}|${x.import_error_code || ''}|${x.is_vr ? 1 : 0}`));
    return [...rows, ...reviewEntries(reviews, (films || []).filter(isFilmReview)).map(([k, sig]) => `review:${k}|${sig}`),
      ...(films || []).map((f) => `film:${f.id}|${f.status}|${f.import_error || ''}|${f.last_search_at || ''}|${f.review_candidate ? 1 : 0}`)];
  }
  // Needs review: one entry per decision, in the order the sidecar sends (by internal id, so it does not move from one refresh to the next).
  // [key, what the row shows]: only what is on screen counts, so a search that changes nothing visible does not redraw anything.
  const isFilmReview = (f) => (f.status === 'wanted' || f.upgrade) && f.review_candidate; // an owned movie: a better version
  const candidateSig = (c) => { c = c || {}; return [c.title, c.infoUrl, c.indexer, c.protocol, c.seeders, c.size, c.age, c.reencode]; };
  const reviewKeyOf = { wishlist: (r) => `w:${r.provider}:${r.scene_stashdb_id}`, film: (f) => `f:${f.id}`, upgrade: (u) => `u:${u.id}` };
  const reviewSigOf = {
    wishlist: (r) => JSON.stringify([r.title, r.studio_name, r.scene_date, r.image_url, candidateSig(r.review_candidate)]),
    film: (f) => JSON.stringify([f.title, f.year, f.upgrade, f.owned_height, f.parts_imported, f.image_url, candidateSig(f.review_candidate)]),
    upgrade: (u) => JSON.stringify([u.scene_title, u.reason, u.cur_width, u.cur_height, u.scene_id, candidateSig(u.review_candidate)]),
  };
  function reviewEntries(reviews, filmsReview) {
    if (reviews && reviews.error) return [['error', String(reviews.error)]];
    const part = (kind, list) => (list || []).map((x) => [reviewKeyOf[kind](x), reviewSigOf[kind](x), kind, x]);
    return [...part('wishlist', reviews && reviews.wishlist), ...part('film', filmsReview), ...part('upgrade', reviews && reviews.upgrades)];
  }
  const sameKeys = (a, b) => {
    // Rows taken out here are not counted: the shown page no longer has them, the server's answer may still (or no longer) carry them.
    const strip = (list) => list.filter((k) => !(locallyRemoved.size && [...locallyRemoved].some((rm) => k.startsWith(`${rm}|`)))).join('\n');
    return strip(a) === strip(b);
  };

  let shownKinds = { scenes: true, movies: true }; // what the page lists (the Scenes | Movies switch)

  let liveSections = null; // the tabs of the page that is shown, for the in-place update of a quiet check (render())
  let uploadEnabled = false; // Settings > fingerprint_upload_enabled, set by render(), read by buildSection()'s Import failed rows

  // ==================== Import failed: the row and its compare dialog (v0.285.0) ====================

  const wfClock = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s) % 60).padStart(2, '0')}` : '?');
  const wfSize = (b) => (b ? (b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${Math.round(b / 1e6)} MB`) : '?');

  // ONE short sentence for the row, from the lookup stored on the release (no request).
  function failedHeadline(r) {
    let check = null;
    try { check = r.mismatch_found ? JSON.parse(r.mismatch_found) : null; } catch (e) { check = null; }
    const found = check && check.id ? check : null;
    const ref = (f) => `“${f.title || f.id}”${f.studio || f.date ? ` (${[f.studio, f.date].filter(Boolean).join(', ')})` : ''}`;
    if (found && found.duplicate_of) return { text: 'A copy of a file you already have.', tone: 'warn' };
    if (found && found.source === 'name') return { text: `The release name looks like ${ref(found)}; the file does not confirm it.`, tone: 'warn' };
    if (found) return { text: `A different video: ${ref(found)}${found.list === 'wishlist' ? ' — on your wishlist' : found.list === 'upgrade' ? ' — on your upgrade list' : found.in_library ? ' — already in your library' : ''}.`, tone: 'bad' };
    if (check && check.checked) {
      return { text: 'The file is not the wanted scene; no other scene is known for it.' + (check.name_fits === true ? ' Probably an unregistered encode of it.' : ''), tone: 'info' };
    }
    return { text: 'The downloaded file is not the wanted scene.', tone: 'info' };
  }

  // The dialog: both videos on one row, the two stash-box scenes under them, the decisions at the bottom.
  function openFailedImportDialog(r, { uploadEnabled: canSubmit, onChanged }) {
    const { el, confirmInline, runOp, notify } = window.SRW;
    const dialog = window.SRW.compareDialog(`Import failed: ${r.title || ''}`, { waiting: 'Loading both videos…' });
    const { body } = dialog;
    const { close } = dialog;
    const stopPlayers = dialog.stop;
    const args = { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id };

    const cover = (provider, id, fallback) => {
      const img = el('img', { className: 'srw-wf-cover', alt: '', loading: 'lazy' });
      const a = el('a', { href: window.SRW.sceneUrl(provider, id), target: '_blank', rel: 'noopener noreferrer', title: 'Open at the provider' }, [img]);
      window.SRW.coverImage(img, { kind: 'scene', provider, id, fallback: fallback || '', link: a, onNone: () => a.replaceWith(el('div', { className: 'srw-hint', textContent: 'no cover' })) });
      return a;
    };
    const sceneLink = (card) => el('a', { href: `/scenes/${card.id}`, target: '_blank', rel: 'noopener noreferrer', textContent: card.title || `scene ${card.id}` });
    const fileFacts = (card) => {
      const f = card.file || {};
      const name = (f.path || '').split('/').pop();
      return [
        ['Scene', sceneLink(card)],
        ['File', el('span', { title: f.path || '', textContent: name || '?' })],
        ['Video', document.createTextNode(`${f.width ? `${f.width}×${f.height}` : '?'} · ${wfClock(f.duration)} min · ${wfSize(f.size)}${f.codec ? ` · ${f.codec}` : ''}`)],
      ];
    };
    const videoCol = (heading, card, hint, name) => (card
      ? window.SRW.compareColumn({ heading, name, sceneId: card.id, path: card.file && card.file.path, seconds: card.file && card.file.duration, facts: fileFacts(card) })
      : window.SRW.compareColumn({ heading, extras: [el('p', { className: 'srw-hint', textContent: hint })] }));
    const boxCol = (heading, provider, id, fallback, title, rows) => window.SRW.compareBox({ heading, title, facts: rows, cover: id ? cover(provider, id, fallback) : el('span') });

    function render(v) {
      const wantedCast = (r.cast_names || '').split('|').filter(Boolean).join(', ');
      const wantedRows = [['Studio', document.createTextNode(r.studio_name || '—')], ['Date', document.createTextNode(r.scene_date || '—')], wantedCast ? ['Cast', document.createTextNode(wantedCast)] : null];
      const found = v.found;
      const status = el('div', { className: 'srw-key-status srw-wf-status' });
      // the library's own file of the video that was downloaded by mistake: found by its id, or (how 'phash') because it looks the same
      const twin = v.found_local;
      const twinTitle = twin && (twin.how === 'id' && found ? found.title : twin.title);
      const twinCol = twin && videoCol(`${twin.how === 'phash' ? 'Looks the same, in your library' : 'In your library'}: “${twinTitle || `scene ${twin.id}`}”`, twin, '', v.local ? 'Library (same video)' : 'Library');
      const columns = [
        v.local ? videoCol(v.is_upgrade ? 'Your file (it would be replaced)' : 'In your library', v.local, '', 'Library')
          : twinCol || window.SRW.compareColumn({ heading: 'Not in your library', extras: [cover(r.provider, r.scene_stashdb_id, r.image_url),
            el('p', { className: 'srw-hint', textContent: `There is no file of “${r.title || ''}” yet.` })] }),
        videoCol('Downloaded file', v.downloaded, 'Stash no longer has a scene for this file.', 'Download'),
        ...(v.local && twinCol ? [twinCol] : []),
      ];
      const under = el('div', { className: 'srw-cmp-grid' }, [
        boxCol('The scene you wanted', r.provider, r.scene_stashdb_id, r.image_url, r.title || '', wantedRows),
        found ? boxCol(found.source === 'name' ? 'The release name points to' : 'The download matches', r.provider, found.id, '', found.title || found.id,
          [['Studio', document.createTextNode(found.studio || '—')], ['Date', document.createTextNode(found.date || '—')],
            (found.performers || []).length ? ['Cast', document.createTextNode(found.performers.join(', '))] : null,
            found.list ? ['On', document.createTextNode(found.list === 'wishlist' ? 'your wishlist' : 'your upgrade list')] : null])
          : el('div', { className: 'srw-cmp-col srw-wf-box' }, [el('h5', { textContent: 'The download matches' }),
            el('p', { className: 'srw-hint', textContent: v.checked ? 'No scene is known for this file at the provider or in your own records.' : 'Not looked up yet — use “Check which scene it is” below.' })]),
      ]);

      // ---- decisions ----
      const run = async (label, op, extra, done) => {
        window.SRW.setBusy(status, `${label}…`);
        try {
          const res = await runOp(op, { ...args, ...extra });
          if (res.error) { status.textContent = ` error: ${res.error}`; notify(label, res.error, 'error'); return; }
          if (done && done(res) === false) return;
          close();
          if (onChanged) onChanged('gone'); // the download left this tab (imported, discarded, taken for another scene ...)
        } catch (err) { status.textContent = ` error: ${err.message}`; }
      };
      const option = (icon, label, text, onClick, cls = 'srw-btn') => window.SRW.compareOption(window.SRW.iconButton('button', icon, label, { className: cls, onClick }), text);
      const shorter = /shorter than your file/.test(v.verdict.text) ? ` WARNING: ${v.verdict.text.split('. ').pop()}` : '';
      const renamerNote = (res) => ((res.left_to_renamer || (res.organized && res.organized.left_to_renamer) || []).length
        ? ` The file is named by ${(res.left_to_renamer || res.organized.left_to_renamer).join(', ')}.` : '');
      const options = [];
      options.push(option('srwFileCheck', v.is_upgrade ? 'File is correct: replace my file' : 'File is correct',
        v.is_upgrade ? `This video IS “${r.title}” (e.g. a re-cut). It replaces your file, which goes to the recycle bin; rating, markers and play history stay.`
          : `This video IS “${r.title}” (e.g. a re-cut nobody registered). The file stays and counts as imported with this scene's details.`,
        (e) => confirmInline(e.currentTarget, `Keep the file for “${r.title}” although it matches none of the provider's fingerprints?${v.is_upgrade ? ' Your old file goes to the recycle bin.' : ''}${shorter}`,
          () => run('File is correct', 'releases_confirm_file', {}, () => { notify('File is correct', `“${r.title}” is imported (marked as confirmed by you).`, 'success'); }), { danger: v.is_upgrade }),
        'srw-btn srw-btn-primary'));
      if (r.provider === 'stashdb' && canSubmit) {
        options.push(option('faCloudArrowUp', 'Correct + submit to StashDB', 'The same, and the file’s fingerprints are sent to StashDB — public, cannot be undone.',
          (e) => confirmInline(e.currentTarget, `Keep the file for “${r.title}” AND submit its fingerprints to StashDB? That is public and cannot be undone.${shorter}`,
            () => run('Correct + submit', 'releases_confirm_file', { submit: true }, (res) => {
              if (res.submit_error) notify('Submit to StashDB', `The file is confirmed, but the submission failed: ${res.submit_error}`, 'error');
              else notify('File is correct', `“${r.title}” is imported and its fingerprints were submitted to StashDB.`, 'success');
            }), { danger: true })));
      }
      if (v.can_use_for_found) {
        const inLib = !!found.in_library; // the library has that scene already, with a file of its own: the user says what the new file is
        const doneNote = (res) => {
          const org = res.organized || {};
          const bad = (org.failed || []).length;
          const why = (org.not_organized || [])[0];
          return (renamerNote(res).trim() || ((org.done || []).length ? 'It was renamed / moved.' : bad ? `It was NOT renamed: ${org.failed[0].reason}.` : why ? `It was NOT renamed: ${why.reason || 'see Library > Organize library'}.` : 'It already had the right name.'));
        };
        if (!inLib) {
          options.push(option('faArrowRight', `Use for “${found.title}”`, `The file becomes that scene (tagged, renamed and moved). “${r.title}” goes back on the wishlist and this download is blocklisted. Nothing is deleted.`,
            (e) => confirmInline(e.currentTarget, `Use the file for “${found.title}”, blocklist this download and put “${r.title}” back on the wishlist?${found.list ? '' : ` “${found.title}” is not on your wishlist; it only gets the file if it is not in your library yet.`}`,
              () => run('Use for that scene', 'releases_place_file', {}, (res) => {
                const bad = ((res.organized || {}).failed || []).length;
                notify('Use for that scene', `The file now belongs to “${res.title}” (imported, tagged; “${r.title}” is back on the wishlist). ${doneNote(res)}`, bad ? 'error' : 'success');
              })), 'srw-btn srw-btn-primary'));
        } else {
          // "${found.title}" is in the library already: nothing is done silently -- the file replaces the scene's own file, is kept next to it, or goes (Discard below)
          const files = v.found_local && v.found_local.files;
          const back = `“${r.title}” goes back on the wishlist and this download is blocklisted.`;
          if (!(files > 1)) {
            options.push(option('faRotateRight', `Replace my file of “${found.title}”`,
              `This file is the better one (an upgrade of “${found.title}”): it takes the place of your file, which goes to the recycle bin (restorable in Settings). The scene keeps its details, rating, markers and history. ${back}`,
              (e) => confirmInline(e.currentTarget, `Put this file in the place of your file of “${found.title}”? Your old file goes to the recycle bin. ${back}`,
                () => run('Replace my file', 'releases_place_file', { existing: 'replace' }, (res) => {
                  notify('Replace my file', `“${res.title}” now has the new file; the old one is in the recycle bin. “${r.title}” is back on the wishlist. ${doneNote(res)}`, 'success');
                }), { danger: true }), 'srw-btn srw-btn-primary'));
          }
          options.push(option('faFilm', `Keep both files of “${found.title}”`,
            `Adds this file to “${found.title}” as a further file; you then have two files in that scene and sort them out in Stash. Nothing is deleted. ${back}${files > 1 ? ' (The scene has several files already, so “replace” is not offered.)' : ''}`,
            (e) => confirmInline(e.currentTarget, `Add this file to “${found.title}” as a further file? It then has ${files > 1 ? 'even more' : 'two'} files. ${back}`,
              () => run('Keep both files', 'releases_place_file', { existing: 'keep_both' }, (res) => {
                notify('Keep both files', `The file was added to “${res.title}” as a further file; “${r.title}” is back on the wishlist. ${doneNote(res)}`, 'success');
              }))));
        }
      }
      // "Keep as a separate video" (before: "Other video, keep file", v0.315.4): "Use for X" above already keeps the file as the scene X when X is
      // confirmed by the file's fingerprints and can take it -- the two did the same thing then, so this one is only offered when it is not.
      // Otherwise it tries X anyway (a match from the release name only) and, when no scene fits, keeps the file as a video of its own.
      if (!v.can_use_for_found) {
        const KEEP = 'Keep as a separate video';
        const mayTry = found && !found.duplicate_of;
        options.push(option(['faFilm', 'faCheck'], KEEP,
          mayTry ? `Tries to keep the file as “${found.title}” (tagged, named for the library)${found.source === 'name' ? ' — only the release name points to it, the file’s fingerprints do not confirm it' : ''}. If that scene cannot take it, the file stays in the library as a video of its own (named from the data in Stash). Either way the download is taken out of the client and blocklisted and “${r.title}” is searched again. Nothing is deleted.`
            : `Keep the file in the library as a video of its own (named after the title, date and studio in Stash), blocklist the download and search “${r.title}” again. Nothing is deleted.`,
          (e) => confirmInline(e.currentTarget, `Keep the file, remove the download from the download client, blocklist it and search “${r.title}” again? Nothing is deleted from the library.`,
            () => run(KEEP, 'releases_keep_file', {}, (res) => {
              const what = res.placed ? `The file now belongs to “${res.title}” (tagged).` : `The file is kept${(res.left_to_renamer || []).length ? '' : ` as ${res.new_path}`}.`;
              notify(KEEP, `${what}${renamerNote(res)} “${r.title}” is searched again.${res.placed || res.blocklisted_title ? '' : ' The download’s name is unknown, so it could not be blocklisted.'}`,
                res.placed || res.blocklisted_title ? 'success' : 'error');
            }))));
      }
      options.push(option('faRotateRight', v.wanted_elsewhere ? 'Discard anyway' : 'Discard download and search again',
        `The file goes to the recycle bin (restorable in Settings), the download is blocklisted and ${v.is_upgrade ? 'the upgrade stays wanted' : `“${r.title}” goes back on the wishlist`}.`
          + (v.wanted_elsewhere ? ` Note: the file is a scene you want (“${found.title}”).` : '')
          + (twin ? ` Note: the file ${twin.how === 'phash' ? 'looks like' : 'is another copy of'} “${twinTitle}”, which you have in your library already: use this when your file is the better one.` : ''),
        (e) => confirmInline(e.currentTarget, `Move the file to the recycle bin, blocklist the download and ${v.is_upgrade ? 'keep the upgrade wanted' : `put “${r.title}” back on the wishlist`}?`,
          () => run('Discard download', 'releases_fix_wrong_download', { entity_type: r.entity_type, entity_stashdb_id: r.entity_stashdb_id, discard: v.wanted_elsewhere }, (res) => {
            if (res.wanted_elsewhere) { notify('Discard download', `Not discarded: the file is “${res.wanted_elsewhere.title || res.wanted_elsewhere.id}”, a scene you want. Use it for that scene, or discard anyway.`, 'error'); return false; }
            return true;
          }), { danger: true }), 'srw-btn srw-btn-danger'));
      options.push(option('faFingerprint', 'Re-check fingerprints', 'Ask the provider again for this scene’s fingerprints (somebody may have submitted them since): a match imports the file.',
        async (e) => {
          const button = e.currentTarget;
          button.disabled = true; window.SRW.setBusy(status, 'checking…');
          try {
            const res = await runOp('releases_recheck_fingerprints', args);
            if (res.error) { status.textContent = ` error: ${res.error}`; return; }
            status.textContent = ` ${res.message}`;
            if (res.result === 'verified') { notify('Re-check fingerprints', `“${r.title}”: ${res.message}`, 'success'); close(); if (onChanged) onChanged('gone'); }
          } catch (err) { status.textContent = ` error: ${err.message}`; } finally { button.disabled = false; }
        }));
      options.push(option('faMagnifyingGlass', v.checked ? 'Check again' : 'Check which scene it is',
        'Ask the provider which scene this file’s hashes belong to, look them up in your own records and compare the release name with the scenes you want.',
        async (e) => {
          const button = e.currentTarget;
          button.disabled = true; window.SRW.setBusy(status, 'checking…');
          try {
            const res = await runOp('releases_identify_file', args);
            if (res.error) { status.textContent = ` error: ${res.error}`; return; }
            if (onChanged) onChanged('changed'); // the row stays, what it says about the download changed
            stopPlayers(); await load();
          } catch (err) { status.textContent = ` error: ${err.message}`; } finally { button.disabled = false; }
        }));

      dialog.show(window.SRW.compareView({
        top: [el('div', { className: `srw-wf-verdict srw-wf-${v.verdict.tone}`, textContent: v.verdict.text }),
          el('div', { className: 'srw-hint', textContent: v.release_name ? `Downloaded release: ${v.release_name}` : '' })],
        columns, below: [under], question: 'What do you want to do?', options, status,
      }));
    }
    let asked = false;
    async function load() {
      try {
        let v = await runOp('releases_wrong_file', args);
        // Never looked up (an older row, or the provider did not answer at the import): asked now, without a click (v0.329.0). Once per dialog.
        if (!v.error && !v.checked && !asked) {
          asked = true;
          body.replaceChildren(el('p', { className: 'srw-hint', textContent: 'Checking which scene the file is…' }));
          const res = await runOp('releases_identify_file', args).catch((err) => ({ error: err.message }));
          if (res.error) notify('Check which scene it is', res.error, 'error');
          else { if (onChanged) onChanged('changed'); v = await runOp('releases_wrong_file', args); }
        }
        if (v.error) { body.replaceChildren(el('p', { className: 'srw-hint', textContent: v.error })); return; }
        render(v);
      } catch (err) { body.replaceChildren(el('p', { className: 'srw-hint', textContent: `error: ${err.message}` })); }
    }
    load();
  }

  async function render(container, quiet = false) {
    const { el } = window.SRW;
    const mySeq = ++renderSeq;
    // The old subscription is dropped only once the new one is attached (below): with no listener left in between, the live connection
    // closes and has to be opened again, and the status only arrives after that.
    const previousDetach = liveDetach;
    liveDetach = null;
    // The status of the downloads is asked for right away, in parallel with building the page, and put on the rows as soon as they exist.
    const progressRequest = window.SRW.runOp('releases_download_progress').catch(() => null);
    // The same for what the Stuck tab adds.
    const stuckExtras = Promise.all([
      window.SRW.runOp('indexer_search_stuck_preview').catch(() => null),
      window.SRW.runOp('films_stuck_preview').catch(() => null),
      window.SRW.runOp('torrents_health').catch(() => null),
    ]);
    // Built off-page and swapped in at the end -- a re-render keeps the
    // current content visible until the new one is ready (no flicker).
    const root = el('div');
    root.appendChild(window.SRW.buildPageHeader('activity'));
    const hint = window.SRW.buildLiveHint();
    hint.classList.add('srw-activity-page'); // marks "the Activity page is showing"
    root.appendChild(hint);
    const wrap = el('div');
    root.appendChild(wrap);
    if (!container.querySelector('.srw-activity-page')) {
      container.replaceChildren();
      container.appendChild(window.SRW.buildPageHeader('activity'));
      container.appendChild(el('div', { className: 'srw-activity-page', textContent: 'Loading...' }));
    }
    // Only if this is still the newest render AND the user hasn't moved
    // on to another page meanwhile (they share `container`).
    const show = () => {
      if (mySeq === renderSeq && container.querySelector('.srw-activity-page')) {
        const y = window.scrollY;
        container.replaceChildren(...root.childNodes);
        if (quiet) window.scrollTo(0, y); // a redraw in the background keeps your place
      }
    };
    // Must resolve before any row builds a scene link (sceneUrl() reads
    // this cache synchronously) -- see core.js's own comment.
    await window.SRW.loadMetadataProviderUrls();

    // All rows, no hidden cap (2026-09-26: was `limit: 500` per list) --
    // per_page 0 = unpaged; each section below pages + filters itself.
    uploadEnabled = false; // read from the settings just below, used by the Import failed rows (module-level: buildSection() reads it)
    // Settings > Content = movies only: no scene queries at all (same as the Releases page).
    const scenesOn = await window.SRW.pageAllows('scenes');
    const moviesOn = await window.SRW.pageAllows('movies');
    shownKinds = { scenes: scenesOn, movies: moviesOn };
    const fetchAll = (status) => (scenesOn ? window.SRW.runOp('releases_query', { statuses: [status], per_page: 0 }) : { rows: [] });
    // "Imported" moved to the History page (2026-09-28): Activity shows
    // only what's running or needs attention, like the *arrs.
    const [responses, reviews, appSettings, filmsData] = await Promise.all([
      Promise.all([fetchAll('sent_to_whisparr'), fetchAll('import_failed')]),
      scenesOn ? window.SRW.runOp('releases_reviews') : {},
      window.SRW.runOp('settings_get_all').catch(() => ({})),
      moviesOn ? window.SRW.runOp('films_activity').catch(() => ({ rows: [] })) : { rows: [] }, // Movies wishlist: downloading / importing / import failed (v0.126.0; not with Settings > Content = scenes)
    ]);
    const films = (filmsData && filmsData.rows) || [];
    // Movies sit in the same sections as scenes (v0.126.1): downloading / importing, source file missing (the download left no file to
    // import), import failed. Stuck and Needs review follow with the automatic movie search.
    const fileMissing = (f) => f.status === 'grabbed' && /^Downloaded file not found/.test(f.import_error || '');
    const filmsMissing = films.filter(fileMissing);
    const filmsDownloading = films.filter((f) => f.status === 'grabbed' && !fileMissing(f));
    const filmsFailed = films.filter((f) => f.status === 'import_failed');
    const filmsReview = films.filter(isFilmReview); // the automatic search found something to decide on
    const filmsStuck = films.filter((f) => f.status === 'wanted' && !f.review_candidate);   // searched, nothing usable
    // Settings > Schedule & Import: may the fingerprints of a confirmed file be submitted to StashDB?
    uploadEnabled = !!appSettings && appSettings.fingerprint_upload_enabled === 'true';
    const firstError = responses.find((r) => r.error);
    if (firstError) {
      wrap.textContent = `Error: ${firstError.error}`;
      show();
      return;
    }
    if (mySeq !== renderSeq) return;
    // A quiet check (a live push): nothing but the rows removed here changed -> the page stays exactly as it is (filters, pages, open panels).
    const keys = activityKeys(responses, reviews, films);
    const reviewSig = reviewEntries(reviews, filmsReview).map(([k, sig]) => `${k}|${sig}`).join('\n');
    if (quiet && lastActivityKeys && sameKeys(lastActivityKeys, keys)) {
      liveDetach = previousDetach; // the subscription goes on
      return;
    }
    lastActivityKeys = keys;
    locallyRemoved.clear();
    const [sent, failed] = responses.map((r) => r.rows);

    const sentGrouped = window.SRW.groupByScene(sent);
    await window.SRW.fillCast(sentGrouped); // the cast next to the studio on the Stuck / wishlist rows
    // Only releases with an actual download job -- the rest of
    // 'sent_to_whisparr' is either still searching (nothing to show yet)
    // or "stuck" below (see the Releases page's own "On Wishlist"
    // section for the broader queued/searching view).
    const downloading = sentGrouped.filter((r) => r.download_job_id);
    listedDownloadIds = new Set(downloading.map((r) => r.scene_stashdb_id));
    // One-file movies carry their progress under "film:<id>" in the same live map (api/routers/releases.py download_progress()).
    films.filter((f) => f.status === 'grabbed' && f.mode === 'file').forEach((f) => listedDownloadIds.add(f.key));
    // "Stuck" (2026-09-21, user report -- a real release, "All Natural
    // Beauty Melanie Marie Creampie", sat here with a real
    // `last_search_result` of 'no_quality_match' and was invisible on
    // both the Calendar -- see releases.js's own isStuck()/pill-color
    // fix -- and here, since neither "Downloading" nor "Import failed"
    // covered it): searched at least once, nothing usable found, so it
    // won't progress on its own without either a config change or a
    // new indexer result appearing.
    // A scene dated today or yesterday is not "stuck" yet (v0.246.16): indexers post a release hours, sometimes a day, after its date. Same rule as the
    // sidecar's "Search all stuck" (main.py too_new_to_be_stuck); it stays on the Releases page's wishlist and is searched as usual.
    const day = (offset) => new Date(Date.now() - offset * 86400000).toISOString().slice(0, 10);
    const tooNew = (r) => !!r.scene_date && String(r.scene_date).slice(0, 10) >= day(1);
    // A scene that waits for a yes / no (needs_review) has its own tab, and one whose downloaded file is missing too: neither is listed twice (UI v2).
    const searchedNoJob = sentGrouped.filter((r) => !r.download_job_id && r.last_search_result && r.last_search_result !== 'needs_review' && r.import_error_code !== 'source_missing');
    const stuck = searchedNoJob.filter((r) => !tooNew(r));
    const stuckTooNew = searchedNoJob.length - stuck.length;
    // "Source file missing" (2026-09-23, see file_importer.py's own
    // 'source_missing' failure path / project_roadmap_todo.md memory's
    // "Import-failed reason + conditional Retry" entry) -- deliberately
    // a SEPARATE section from "Stuck" above, not folded in: this is a
    // download that WAS grabbed (or is import-pending) but whose file
    // couldn't be found on disk when this sidecar tried to import it,
    // a different condition from "searched, nothing usable found".
    // Status stays 'sent_to_whisparr' on purpose (see
    // release_repo.set_import_error_for_scene()'s own docstring) so the
    // existing automatic per-cycle retry keeps running -- this section
    // only makes that previously-silent condition visible, it's not a
    // dead end needing a Retry button of its own.
    const sourceMissing = sentGrouped.filter((r) => !r.download_job_id && r.import_error_code === 'source_missing');

    // A quiet check whose only news is rows that came or went (a grab started, a retry, a dismiss): the tabs that are shown take them in without a
    // rebuild, so nothing else on the page (filters, pages, open panels, the other tabs) is touched. Anything else changed (a review decision, a new
    // stuck scene that needs its reason, a tab that was empty before) falls through to the full rebuild below.
    if (quiet && liveSections && liveSections.node.isConnected && container.contains(liveSections.node)) {
      const S = liveSections;
      // Needs review: only the rows that came, went or changed are touched (a list that was empty has no rows to update: full build)
      const reviewOk = S.reviews === reviewSig || !!(S.review && S.review._setReviews && S.review._setReviews(reviews, filmsReview));
      const stuckWas = new Set(S.stuck._rowKeys ? S.stuck._rowKeys() : []);
      const mr = (list) => movieRows(list, S.progressElements, container);
      // [tab, its rows, its movies]: a tab that was empty has no list to update (it was drawn as a bare note): fine while it stays empty
      const tabs = [[S.downloading, downloading, filmsDownloading], [S.stuck, stuck, filmsStuck], [S.failed, window.SRW.groupByScene(failed), filmsFailed],
        [S.failed && S.failed._missing, sourceMissing, filmsMissing]];
      const fits = reviewOk && !stuck.some((r) => !stuckWas.has(sceneKey(r)))
        && tabs.every(([g, rows, films]) => (g && g._setRows) || !(rows.length || films.length));
      if (fits) {
        tabs.forEach(([g, rows, films]) => { if (g && g._setRows) g._setRows(rows, mr(films)); });
        S.reviews = reviewSig;
        lastActivityKeys = keys;
        locallyRemoved.clear();
        liveDetach = previousDetach; // the subscription goes on
        progressRequest.then((data) => { if (data && !data.error && mySeq === renderSeq) applyProgressData(S.progressElements, container, data); });
        return;
      }
    }

    // Every open "possible match" decision in one place (2026-09-28, user
    // request) -- before: wishlist ones only inside the Releases page's
    // collapsed "On Wishlist" rows, upgrade ones nowhere at all.
    const progressElements = new Map();
    // Built side by side (each one asks the sidecar for its own bits), the downloads first in the list.
    const stuckSection = (async () => {
      const [scenesPreview, moviesPreview, torrents] = await stuckExtras;
      // Why each stuck scene is stuck (v0.264.0); without the answer (an older sidecar) the list is as before, without the Reason / Age filters.
      let stuckReasons = null;
      if (stuck.length) {
        const answer = await window.SRW.runOp('releases_stuck_reasons', { scenes: stuck.map((r) => ({ provider: r.provider, scene_stashdb_id: r.scene_stashdb_id })) }).catch(() => null);
        if (answer && !answer.error && answer.reasons) {
          stuck.forEach((r) => { r._why = answer.reasons[`${r.provider}:${r.scene_stashdb_id}`] || null; });
          stuckReasons = answer;
        }
      }
      const stuckGroup = await withTorrentProblems(withStuckToolbar(await buildSection('Stuck (searched, nothing usable found)', stuck, {
        emptyText: 'Nothing stuck right now.',
        showSearchStatus: true, showSearchActions: true, showImportError: true, sortBy: 'last_search_at', onChanged: () => render(container),
        movieRows: movieRows(filmsStuck, progressElements, container), stuckReasons: stuckReasons || (filmsStuck.length ? { groups: STUCK_MOVIE_GROUPS } : null),
      }), scenesPreview, moviesPreview), container, torrents, sentGrouped);
      if (stuckTooNew) {
        const note = window.SRW.el('p', { className: 'srw-hint', textContent: `${stuckTooNew} scene${stuckTooNew === 1 ? '' : 's'} dated today or yesterday ${stuckTooNew === 1 ? 'is' : 'are'} not listed here yet: indexers often post a release hours after its date. ${stuckTooNew === 1 ? 'It is' : 'They are'} searched as usual and are listed under Wanted.` });
        const summary = stuckGroup.querySelector(':scope > summary');
        if (summary) summary.after(note); else stuckGroup.prepend(note);
      }
      return stuckGroup;
    })();
    const sectionPromises = [
      ['review', 'Needs review', buildNeedsReview(reviews, container, filmsReview)],
      ['downloading', 'Downloading & importing', buildSection('Downloading & importing', downloading, {
        emptyText: 'Nothing downloading or importing right now.',
        showProgress: true, progressElements, movieRows: movieRows(filmsDownloading, progressElements, container),
      })],
      ['stuck', 'Stuck', stuckSection],
      // Import failed, and below it the downloads whose file cannot be found (one tab since v0.280.0)
      ['failed', 'Import failed', (async () => {
        const group = await buildSection('Import failed', window.SRW.groupByScene(failed), {
          emptyText: 'No failed imports.',
          showImportError: true, showFixWrongDownload: true, sortBy: 'discovered_at', onChanged: () => render(container),
          movieRows: movieRows(filmsFailed, progressElements, container),
        });
        if (sourceMissing.length || filmsMissing.length) {
          const missing = await buildSection('Source file missing (still retrying automatically)', sourceMissing, {
            emptyText: 'Nothing missing right now.',
            showImportError: true, showSearchActions: true, sortBy: 'discovered_at', onChanged: () => render(container),
            movieRows: movieRows(filmsMissing, progressElements, container),
          });
          missing.open = true;
          group._missing = missing; // the quiet check updates it in place (see above)
          group.appendChild(missing);
        }
        return group;
      })()],
    ];
    const sections = await Promise.all(sectionPromises.map(async ([key, short, group]) => [key, short, await group]));
    // The sections are tabs (v0.102.2), like on the Releases page: [Needs review (4)] [Downloading & importing (0)] ...
    // Their long headings stay on the sections themselves (hidden by CSS) and carry the live numbers into the tab labels.
    sections.forEach(([, , g]) => { g.open = true; g.classList.add('srw-panel-flat'); });
    const byKey = Object.fromEntries(sections.map(([key, , g]) => [key, g]));
    liveSections = { node: wrap, downloading: byKey.downloading, stuck: byKey.stuck, failed: byKey.failed, progressElements,
      reviews: reviewSig, review: byKey.review };
    wrap.classList.add('srw-activity-tabbed');
    wrap.appendChild(window.SRW.buildPaneTabs(
      sections.map(([key, short, g]) => ({ key, label: () => window.SRW.sectionTabLabel(g, short), pane: g, watch: g.querySelector('summary') })),
      'srw:activity-section',
    ));
    sections.forEach(([, , g]) => wrap.appendChild(g));

    if (mySeq !== renderSeq) return;
    show();

    // Pushed by the sidecar since v0.78.0 (was: polled every 5/10 s, user
    // report 2026-09-26: a download started while the page was open only
    // showed up after a reload): progress bars update in place, any
    // release change re-renders. Without a live connection the old
    // polling runs instead (5 s while something's running, else 10 s).
    liveDetach = window.SRW.attachLive(hint, {
      onProgress: (data) => applyProgressData(progressElements, container, data),
      // (a search panel the user has open stays until it is closed, see whenNoOpenPanel)
      onChange: () => liveChanged(container),
      onResync: () => liveChanged(container),
      poll: () => updateDownloadProgress(progressElements, container),
      pollMs: progressElements.size > 0 ? 5000 : 10000,
      hint,
    });
    if (previousDetach) previousDetach();
    // The status asked for at the start goes on the rows now; coming back to the tab asks again (a hidden tab gets no pushes).
    refreshProgress = () => updateDownloadProgress(progressElements, container);
    progressRequest.then((data) => {
      if (data && !data.error && mySeq === renderSeq) applyProgressData(progressElements, container, data);
    });
  }

  // "Search all stuck scenes / movies" (v0.201.0; split in two v0.224.0): ONE targeted indexer query for every stuck scene release, or the movie
  // search for every stuck movie, once, on request (the normal modes only ask a release daily in its first week, then weekly). The sidecar lists
  // what it would query first (dry run) and the click confirms it.
  function withStuckToolbar(group, scenes, movies) {
    const { el, confirmInline } = window.SRW;
    const nScenes = scenes && !scenes.error ? scenes.count || 0 : 0;
    const nMovies = movies && !movies.error ? movies.count || 0 : 0;
    if (!nScenes && !nMovies) return group;
    const status = el('span', { className: 'srw-key-status' });
    const progress = el('div', { className: 'srw-stuck-progress' });
    const buttons = [];
    if (nScenes) {
      const btn = window.SRW.iconButton('button', 'faMagnifyingGlass', `Search all stuck scenes (${nScenes})`, {
        type: 'button', className: 'srw-btn', 
        title: 'One targeted indexer query per stuck scene release, right now. Releases already found to be duplicates are left out.',
      });
      btn.addEventListener('click', () => confirmInline(btn, `Send ${nScenes} indexer queries now, one per stuck scene release?`, async () => {
        status.textContent = ' starting...';
        try {
          const r = await window.SRW.runOp('indexer_search_run_stuck');
          status.textContent = r.error ? ` error: ${r.error}`
            : (r.started ? '' : ' nothing to search');
          if (r.started) pollStuckProgress(progress, true);
        } catch (err) { status.textContent = ` error: ${err.message}`; }
      }));
      buttons.push(btn);
    }
    if (nMovies) {
      const btn = window.SRW.iconButton('button', 'faMagnifyingGlass', `Search all stuck movies (${nMovies})`, {
        type: 'button', className: 'srw-btn', 
        title: 'The movie search (title + year, title, studio + title) for every stuck movie, right now. A plausible release becomes a candidate in Needs review; nothing is downloaded.',
      });
      btn.addEventListener('click', () => confirmInline(btn, `Send up to ${movies.max_queries} indexer queries now (the movie search, ${nMovies} movies)?`, async () => {
        status.textContent = ' starting...';
        try {
          const r = await window.SRW.runOp('films_search_stuck');
          status.textContent = r.error ? ` error: ${r.error}`
            : (r.started ? '' : (r.reason || ' nothing to search'));
          if (r.started) pollStuckProgress(progress, true);
        } catch (err) { status.textContent = ` error: ${err.message}`; }
      }));
      buttons.push(btn);
    }
    const bar = el('div', { className: 'srw-toolbar' }, [...buttons, status]);
    const summary = group.querySelector(':scope > summary');
    if (summary) summary.after(bar); else group.prepend(bar);
    bar.after(progress);
    pollStuckProgress(progress); // a run started before this render (or before a reload) shows its bar again
    return group;
  }

  // Progress of "Search all stuck scenes / movies" (v0.265.4). The sidecar keeps the numbers, so the bar is back after a reload; it asks again
  // every 3 s while something runs and stops when the bar leaves the page.
  const STUCK_RUN_LABELS = { stuck_scenes: 'Searching the stuck scenes', stuck_movies: 'Searching the stuck movies' };
  const stuckPollTimers = new WeakMap();
  async function pollStuckProgress(wrap, justStarted) {
    const { el } = window.SRW;
    if (stuckPollTimers.has(wrap)) return; // already polling this bar
    let waitForStart = justStarted ? 8 : 0; // right after the click the run needs a moment before it reports; ask a few more times
    let seen = false;      // the bar is built BEFORE the page puts it into the document: not connected yet is no reason to stop (v0.265.10)
    let notYet = 40;       // ... for up to ~20 s
    const tick = async () => {
      if (wrap.isConnected) seen = true;
      else if (!seen && notYet-- > 0) { stuckPollTimers.set(wrap, setTimeout(tick, 500)); return; }
      else { stuckPollTimers.delete(wrap); return; } // the page was left or re-rendered
      let data = null;
      try { data = await window.SRW.runOp('indexer_search_progress'); } catch (e) { data = null; }
      wrap.innerHTML = '';
      let running = false;
      for (const [key, job] of Object.entries(data && !data.error ? data : {})) {
        const label = STUCK_RUN_LABELS[key] || key;
        if (job.running) {
          running = true;
          const pct = job.total ? Math.round((job.current / job.total) * 100) : 0;
          wrap.appendChild(el('div', { className: 'srw-progress-track' }, [el('div', { className: 'srw-progress-fill', style: `width: ${pct}%` })]));
          const line = el('div', { className: 'srw-hint' });
          window.SRW.setBusy(line, `${label}... ${job.current}/${job.total}${job.label ? ` (${job.label})` : ''}`);
          wrap.appendChild(line);
        } else {
          wrap.appendChild(el('div', { className: 'srw-hint', textContent: `${label}: finished (${job.total}) -- the result is in History; reload this page to see the new list` }));
        }
      }
      if (!running && waitForStart > 0) { // a finished run of earlier today may still be listed: keep asking until the new one reports
        waitForStart -= 1;
        if (!wrap.childElementCount) wrap.appendChild(el('div', { className: 'srw-hint', textContent: 'Starting the search...' }));
        stuckPollTimers.set(wrap, setTimeout(tick, 1500));
        return;
      }
      stuckPollTimers.set(wrap, running ? setTimeout(tick, 3000) : 0);
      if (!running) stuckPollTimers.delete(wrap);
    };
    stuckPollTimers.set(wrap, 0);
    await tick();
  }

  // Torrents that need a look (v0.231.0, torrent_health.py): stalled, stuck, in error or gone from the download client. They sit at the top of
  // the Stuck tab (and count in its label) and go back to "Downloading" by themselves when they move again.
  const HEALTH_LABELS = { stalled: 'Stalled', stuck: 'Stuck', error: 'Error', missing: 'Missing' };

  async function withTorrentProblems(group, container, data, wishlist = []) {
    const { el, confirmInline } = window.SRW;
    const rows = data && !data.error ? data.rows || [] : [];
    if (!rows.length) return group;
    const summary = group.querySelector(':scope > summary');
    if (summary) { // the tab label reads the number after the dash
      const m = summary.textContent.match(/^(.*—\s*)(\d+)\s*$/);
      if (m) summary.textContent = `${m[1]}${Number(m[2]) + rows.length}`;
    }
    const caps = await window.SRW.getSearchCapabilities().catch(() => null);
    const sources = caps && !caps.error ? caps.manual_sources || [] : [];
    const byScene = new Map((wishlist || []).map((w) => [`${w.provider}:${w.scene_stashdb_id}`, w]));
    const list = el('ul', { className: 'srw-torrent-problems' });
    const status = el('span', { className: 'srw-key-status' });
    const refresh = () => render(container);
    const act = (btn, mode, row, ask) => {
      const run = async () => {
        window.SRW.setBusy(status, 'working...');
        try {
          const r = await window.SRW.runOp(mode, { client_id: row.client_id, job_id: row.job_id });
          if (r && r.error) { status.textContent = ` error: ${r.error}`; return; }
          if (r && r.switched === false) { status.textContent = ` ${r.message || 'nothing found'}`; return; }
          if (mode === 'torrents_check_now') { status.textContent = r.started ? ' checking in the background -- reload this page in a minute' : ` ${r.reason || ''}`; return; }
          refresh();
        } catch (err) { status.textContent = ` error: ${err.message}`; }
      };
      btn.addEventListener('click', (e) => (ask ? confirmInline(e.currentTarget, ask, run) : run()));
      return btn;
    };
    rows.forEach((row) => {
      const swarm = [row.seeds != null ? `${row.seeds} seeds` : null, row.peers != null ? `${row.peers} peers` : null,
        row.availability != null && row.availability >= 0 ? `${+(Number(row.availability) * 100).toFixed(1)}% available` : null].filter(Boolean).join(', ');
      const scene = row.kind === 'scene';
      const buttons = [];
      if (scene) {
        buttons.push(act(window.SRW.iconButton('button', 'faShuffle', 'Find another', { className: 'srw-btn', title: 'Search for another release (torrent or newsgroup) now; the old torrent is removed once a replacement is running' }),
          'torrents_switch', row, `Look for another release for "${row.title}" (torrent or newsgroup) and, when one is found, remove this torrent with its data?`));
        if (sources.length) {
          const scn = { provider: row.provider, scene_stashdb_id: row.scene_id, title: row.title };
          buttons.push(el('span', { className: 'srw-search-actions' }, [window.SRW.buildManualSearch(scn, sources, caps.backend, refresh, {
            host: () => li,
            forceGrab: true,
            grab: (candidate, force) => window.SRW.runOp('releases_manual_search_grab', { provider: row.provider, scene_stashdb_id: row.scene_id, candidate, replace: true, force: Boolean(force) }),
          })]));
        }
      }
      if (row.state === 'missing' || row.state === 'error') {
        buttons.push(act(window.SRW.iconButton('button', 'faRotateRight', 'Re-add', { className: 'srw-btn', title: 'Put the same torrent into the download client again' }), 'torrents_readd', row));
      }
      if (row.state !== 'stalled') buttons.push(act(window.SRW.iconButton('button', 'faHourglass', 'Keep waiting', { className: 'srw-btn', title: 'No automatic switching for a day' }), 'torrents_keep', row));
      buttons.push(act(el('button', { type: 'button', className: 'srw-btn', textContent: 'Dismiss', title: 'Drop this entry: the torrent goes (if the client still has it), nothing is searched again' }),
        'torrents_dismiss', row, `Dismiss this entry? The torrent is removed from the download client (with its data) if it is still there, and ${scene ? 'the scene is not searched again' : 'the movie is dismissed'}.`));
      buttons.push(act(el('button', { type: 'button', className: 'srw-btn srw-btn-danger', textContent: 'Remove', title: 'Remove the torrent with its data, never use it again, and search again' }),
        'torrents_remove', row, `Remove this torrent with its downloaded data${scene ? '' : ' and put the movie back on the wishlist'}?`));
      // Same row as the wishlist rows (cover | names, title, date | buttons), plus the Stuck / Stalled badge as the first line of the text
      // and the download progress as its last.
      const known = scene ? byScene.get(`${row.provider}:${row.scene_id}`) : null;
      const r = known || { provider: row.provider, scene_stashdb_id: row.scene_id, title: row.title, entity_types: [] };
      const children = [
        scene ? window.SRW.buildReleaseThumb(r) : movieThumb(row),
        known ? window.SRW.buildEntityIcons(r.entity_types) : null,
        known ? window.SRW.buildLocalEntityLink(r) : null,
        known ? window.SRW.buildStudioContext(r) : (row.studio_name ? el('span', { className: 'srw-release-studio-context', textContent: row.studio_name }) : null),
        scene
          ? el('a', { className: 'srw-release-title', href: window.SRW.sceneUrl(row.provider, row.scene_id), target: '_blank', rel: 'noopener noreferrer', textContent: row.title || '(untitled)' })
          : el('span', { className: 'srw-release-title', textContent: row.title || '(untitled)' }),
        el('span', { className: `srw-film-class srw-kind-pill ${scene ? 'srw-film-class-likely' : 'srw-film-class-sure'}`, textContent: scene ? 'Scene' : 'Movie' }),
        ...buttons,
      ].filter(Boolean);
      const li = window.SRW.arrangeReleaseRow(el('li', { className: `srw-release-item srw-torrent-problem srw-torrent-${row.state}` }, children),
        scene ? r : { scene_date: (row.release_date || '').slice(0, 10) });
      const info = li.querySelector('.srw-rr-info');
      info.prepend(el('div', { className: 'srw-rr-badge' }, [el('span', { className: 'srw-review-warning', textContent: HEALTH_LABELS[row.state] || row.state })]));
      const pct = Math.max(0, Math.min(100, Number(row.percent) || 0));
      info.appendChild(el('div', { className: 'srw-rr-progress' }, [
        el('span', { className: 'srw-download-progress' }, [
          el('div', { className: 'srw-download-progress-track' }, [el('div', { className: 'srw-download-progress-fill', style: `width: ${pct}%` })]),
          el('span', { className: 'srw-download-progress-text', textContent: `${row.percent}%${swarm ? ` — ${swarm}` : ''} — ${row.detail || row.raw_state || ''}`,
            title: 'Available: how much of the file the connected peers hold together (qBittorrent\'s distributed copies as a percent). 100% = one complete copy; below 100% = part of the file is not in the swarm, so it cannot finish; above 100% = more than one copy.' }),
        ]),
      ]));
      list.appendChild(li);
    });
    const bar = el('div', { className: 'srw-toolbar' }, [
      el('strong', { textContent: `Torrents needing a look (${rows.length})` }),
      act(window.SRW.iconButton('button', 'faClipboardCheck', 'Check now', { className: 'srw-btn', title: 'Run the torrent check right now (normally every 30 minutes)' }), 'torrents_check_now', {}),
      status,
    ]);
    const anchor = group.querySelector(':scope > .srw-toolbar') || summary;
    const block = el('div', { className: 'srw-torrent-block' }, [bar, list]);
    if (anchor) anchor.after(block); else group.prepend(block);
    return group;
  }

  const AGE_BUCKETS = [['week', 'Released in the last 7 days'], ['month', 'Released 8-30 days ago'], ['older', 'Released more than 30 days ago']];
  function ageBucket(date) {
    const t = Date.parse(String(date || '').slice(0, 10));
    if (Number.isNaN(t)) return '';
    const days = (Date.now() - t) / 86400000;
    return days <= 7 ? 'week' : days <= 30 ? 'month' : 'older';
  }
  // A stuck movie: the movie search's own result, in the scene groups' words.
  const STUCK_MOVIE_GROUPS = [{ key: 'problem', label: 'Search or setup problem' }, { key: 'blocklisted', label: 'Everything found is blocklisted' },
    { key: 'nothing', label: 'Nothing found' }, { key: 'other', label: 'Other' }];
  function movieReason(f) {
    return { no_match: 'nothing', rejected: 'blocklisted', error: 'problem' }[(f || {}).last_search_result] || 'other';
  }

  async function buildSection(label, releases, {
    emptyText, showProgress, progressElements, showSearchStatus, sortBy, collapsed,
    showImportError, showFixWrongDownload, onChanged, showThumb = true, rememberKey, showSearchActions, movieRows = [], openScene = false, stuckReasons = null,
  } = {}) {
    const {
      el, sceneUrl, buildEntityIcons, buildLocalEntityLink, buildReleaseThumb, buildStudioContext, confirmInline,
    } = window.SRW;
    // Movies of the Movies wishlist are items of the SAME list as the scenes (v0.128.4): one filter bar, one pager, one sort order.
    // `movieRows` = the finished <li> of movieRows() below, each carrying its movie in `li._film`.
    const sortedOf = (rows, lis) => {
      const movieItems = lis.map((li) => {
        const f = li._film || {};
        return { _filmLi: li, title: f.title, studio_name: f.studio_name || '', scene_date: (f.release_date || '').slice(0, 10),
                 _when: f.imported_at || f.last_search_at || f.grabbed_at || '' };
      });
      return (sortBy
        ? [...rows, ...movieItems].sort((a, b) => ((b[sortBy] || b._when || '')).localeCompare((a[sortBy] || a._when || '')))
        : [...rows, ...movieItems]);
    };
    let sorted = sortedOf(releases, movieRows);
    const summaryEl = el('summary', { textContent: `${label} — ${sorted.length}` });
    const group = el('details', { className: 'srw-date-group' }, [summaryEl]);
    // Open/closed remembered per browser (2026-09-25), `collapsed` is
    // only the default until the user toggles it -- see core.js's
    // rememberOpen().
    window.SRW.rememberOpen(group, rememberKey || `activity:${label}`, !collapsed);
    if (sorted.length === 0) {
      group.appendChild(el('p', { className: 'srw-hint', textContent: emptyText || 'Nothing here.' }));
      return group;
    }
    // Paged at 40 per page (2026-09-25, user request -- "Imported" only
    // ever grows); with the shared filter bar since 2026-09-26. Rows are
    // only built for the visible page.
    function renderRow(r) {
      if (r._filmLi) return r._filmLi; // a movie
      const li = [
        dismissible(r) && showSearchActions ? bar.checkbox(r) : null, // the tick box of the bulk Dismiss bar
        showThumb ? buildReleaseThumb(r) : null,
        buildEntityIcons(r.entity_types),
        buildLocalEntityLink(r),
        buildStudioContext(r),
        el('a', {
          className: 'srw-release-title', href: sceneUrl(r.provider, r.scene_stashdb_id),
          target: '_blank', rel: 'noopener noreferrer', textContent: r.title || '(untitled)',
        }),
        el('span', { className: 'srw-film-class srw-kind-pill srw-film-class-likely', textContent: 'Scene' }), // like the Movie pill
      ].filter(Boolean);
      if (openScene) { // the scene in Stash: the link is set once the page's local scene ids are known (resolveOpenScenes)
        li.push(window.SRW.iconButton('a', 'faPlay', 'Open scene', { className: 'srw-btn srw-open-scene', target: '_blank', rel: 'noopener noreferrer', hidden: true,
          'data-provider': r.provider, 'data-scene': r.scene_stashdb_id, title: 'Open this scene in Stash (new tab)' }));
      }
      // The scene's release date comes first in the row (arrangeReleaseRow); this timestamp says what happened when.
      const when = r.imported_at || r.handoff_at || r.discovered_at;
      const whenLabel = r.imported_at ? 'imported' : (r.handoff_at ? 'added' : 'found');
      li.push(el('span', { className: 'srw-release-date', title: 'When this happened',
        textContent: when ? `${whenLabel} ${when.slice(0, 16).replace('T', ' ')}` : '' }));
      if (showSearchStatus) {
        li.push(el('span', {
          className: 'srw-search-status',
          title: r.last_search_at ? `Last checked: ${r.last_search_at.slice(0, 16).replace('T', ' ')}` : '',
          textContent: r._why ? r._why.detail : window.SRW.searchStatusLabel(r.download_job_id, r.last_search_result, r.own_search_from),
        }));
      }
      // "A scene with the same title, date and studio is in the library": the Stash scene it is about, as a link, with its ids and file hashes and what
      // the provider has for the wanted scene, to judge whether it is the same scene (v0.315.8; the sidecar finds it, owned_check.describe()).
      const library = showSearchStatus && r._why && r._why.library;
      if (library) {
        li.push(el('div', { className: 'srw-library-match' }, [
          document.createTextNode('In your library: '),
          el('a', { href: `/scenes/${library.scene_id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open this scene in your Stash',
            textContent: library.title || `scene ${library.scene_id}` }),
          document.createTextNode(` — ${library.text}`),
        ]));
      }
      // A result the size limit refused (v0.264.2): "Accept anyway" downloads the smallest of them (the sizes and the limit are in the reason text; the
      // others can be picked in Last search). The grab does not look at the limit again; it is the same call as Grab in Last search.
      const refused = showSearchStatus && r._why && r._why.too_large && r._why.too_large[0];
      if (refused) {
        const sizeLabel = (b) => (b >= 999.5e6 ? `${(b / 1e9).toFixed(2)} GB` : `${Math.round(b / 1e6)} MB`);
        const askStatus = el('span', { className: 'srw-key-status' });
        li.push(el('button', {
          type: 'button', className: 'srw-btn', textContent: `Accept anyway (${sizeLabel(refused.size)})`,
          title: `Download the smallest result the size limit refused: ${refused.title}`,
          onClick: (e) => confirmInline(e.currentTarget,
            `Download "${window.SRW.cleanReleaseTitle ? window.SRW.cleanReleaseTitle(refused.title) : refused.title}" (${sizeLabel(refused.size)}${refused.limit ? `, the limit is ${sizeLabel(refused.limit)}` : ''}) although it is larger than the limit?`
              + (refused.resolution === 2160 ? ' A 2160p file is scaled down to 1080p when it is imported.' : ''),
            async () => {
              window.SRW.setBusy(askStatus, 'searching the indexers again and grabbing...');
              try {
                const result = await window.SRW.runOp('releases_last_search_grab', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id, candidate: refused });
                if (result.error) { askStatus.textContent = ` error: ${result.error}`; window.SRW.notify('Accept anyway', result.error, 'error'); return; }
                if (!result.grab) { askStatus.textContent = ` not grabbed: ${String(result.result || 'refused').replace(/_/g, ' ')}`; return; }
                window.SRW.notify('Accept anyway', `"${r.title}" is downloading: ${refused.title}`, 'success');
                rowGone(r); // it is a download now: the row leaves this tab, nothing else on the page is redrawn
              } catch (err) { askStatus.textContent = ` error: ${err.message}`; }
            }),
        }));
        li.push(askStatus);
      }
      // The same search actions as on the Releases page's On Wishlist rows (v0.106.9): Last search (what was searched and why
      // nothing was taken), Search via Whisparr, and Search… (own query + Grab).
      if (showSearchActions) li.push(window.SRW.buildSearchActions(r, () => rowGone(r))); // called when a grab started: the row leaves this tab
      // A Dismiss takes its row out of this list at once (no page rebuild): the answer of the sidecar is not read again (see liveChanged()); its Undo asks for a redraw.
      if (showSearchActions && r.status === 'sent_to_whisparr' && !r.download_job_id) {
        li.push(window.SRW.buildWishlistDismiss(r, (release, change) => {
          if (release && change && change.remove) { removeRows([release]); return null; }
          return onChanged ? onChanged() : null;
        }));
      }
      if (showProgress && r.download_job_id) {
        const fill = el('div', { className: 'srw-download-progress-fill' });
        const text = el('span', { className: 'srw-download-progress-text' });
        const wrap = el('span', { className: 'srw-download-progress' }, [
          el('div', { className: 'srw-download-progress-track' }, [fill]),
          text,
        ]);
        li.push(wrap);
        // A download waiting for the encode worker can be sent to the sidecar instead (shown by applyProgress() only in that phase).
        const localBtn = window.SRW.iconButton('button', 'faServer', 'Encode on the sidecar now', {
          className: 'srw-btn',  style: 'display:none',
          title: 'Do not wait for the encode worker: let the sidecar re-encode this download itself',
          onClick: async (e) => {
            e.currentTarget.disabled = true;
            try { await window.SRW.runOp('encode_run_local', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id }); }
            catch (err) { window.SRW.notify('Encode on the sidecar', err.message, 'error'); }
          },
        });
        li.push(localBtn);
        progressElements.set(r.scene_stashdb_id, { fill, text, wrap, localBtn });
      }
      // Persisted failure reason (2026-09-23) -- see
      // release_repo.set_import_error_for_scene(). Shown as plain text,
      // same spot searchStatusLabel occupies above, since the two never
      // appear in the same section.
      // Imported without fingerprint verification (2026-09-25): the
      // provider had no fingerprints for this scene yet; re-checked
      // automatically, see file_importer.recheck_unverified_imports().
      if (r.import_error_code === 'unverified') {
        li.push(el('span', {
          className: 'srw-unverified-badge', textContent: 'unverified',
          title: r.import_error_detail || 'Imported without fingerprint verification -- re-checked automatically',
        }));
      }
      if (showImportError && r.import_error_detail && r.import_error_code !== 'fingerprint_mismatch') {
        li.push(el('span', { className: 'srw-search-status', textContent: r.import_error_detail }));
        // When that download was grabbed (2026-09-26): a second wrong
        // download otherwise reads exactly like the first one.
        if (r.grabbed_at) {
          const at = new Date(`${r.grabbed_at.replace(' ', 'T')}Z`);
          li.push(el('span', {
            className: 'srw-release-date', title: r.grabbed_title || '',
            textContent: `downloaded ${Number.isNaN(at.getTime()) ? r.grabbed_at : at.toLocaleString()}`,
          }));
        }
      } else if (showFixWrongDownload && r.status === 'import_failed' && !r.import_error_code) {
        // No stored reason (2026-09-26): failures from before v0.51
        // recorded why -- say so instead of showing nothing.
        li.push(el('span', {
          className: 'srw-search-status',
          textContent: 'Failed before failure reasons were recorded -- search again or dismiss',
        }));
      }
      // Look at the downloaded video before deciding (v0.106.4): the scene Stash created from the imported file, as a real link
      // (new tab; never blocked like a popup). The scene is looked up when the row is drawn; no file in Stash -> no link.
      if (r.status === 'import_failed' && r.pending_import_path && r.import_error_code !== 'fingerprint_mismatch') {
        const openLink = window.SRW.iconButton('a', 'faPlay', 'Open file in Stash', {
          target: '_blank', rel: 'noopener noreferrer', hidden: true,
          title: 'Open the downloaded file (the scene Stash created from it) in a new tab to play it',
        });
        window.SRW.runOp('releases_imported_file', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id }).then((found) => {
          if (found && found.scene_id) { openLink.href = `/scenes/${found.scene_id}`; openLink.hidden = false; }
        }).catch(() => {});
        li.push(openLink);
      }
      // Generic actions for failures without an automatic fix (2026-09-26):
      // back on the wishlist for a new search, or dismiss.
      if (showFixWrongDownload && r.status === 'import_failed' && r.import_error_code !== 'fingerprint_mismatch') {
        const actStatus = el('span', { className: 'srw-key-status' });
        if (r.import_error_code === 'encode_failed') { // the download is still in place: encode it again instead of fetching a new one
          li.push(window.SRW.iconButton('button', ['faRotateRight', 'faFilm'], 'Retry the encode', {
            className: 'srw-btn srw-btn-primary',
            title: 'The downloaded file is still there: queue the re-encode again (it goes to the encode worker or the sidecar, as set in Settings > Search & Quality > Video encoder)',
            onClick: async () => {
              const result = await window.SRW.runOp('releases_retry_encode', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id });
              if (result.error) { actStatus.textContent = ` error: ${result.error}`; return; }
              window.SRW.notify('Retry the encode', `"${r.title}" is queued again.`, 'success');
              rowGone(r);
            },
          }));
        }
        if (r.import_error_code !== 'scene_gone') {
          li.push(window.SRW.iconButton('button', 'faRotateRight', 'Search again', {
            className: 'srw-btn srw-btn-primary',
            title: 'Back on the wishlist -- the next search run looks for it again',
            onClick: async () => {
              const result = await window.SRW.runOp('releases_retry_failed', {
                provider: r.provider, scene_stashdb_id: r.scene_stashdb_id,
              });
              if (result.error) { actStatus.textContent = ` error: ${result.error}`; return; }
              window.SRW.notify('Search again', `"${r.title}" is back on the wishlist.`, 'success');
              rowGone(r);
            },
          }));
        }
        li.push(el('button', {
          className: 'btn btn-outline-danger srw-btn-fit srw-btn-dismiss', textContent: 'Dismiss',
          onClick: async (e) => {
            const undoBar = window.SRW.barOf(e.currentTarget);
            const result = await window.SRW.runOp('releases_dismiss', {
              provider: r.provider, scene_stashdb_id: r.scene_stashdb_id,
            });
            if (result && result.error) { actStatus.textContent = ` error: ${result.error}`; return; }
            window.SRW.releaseDismissedNotice(r, result, () => { if (onChanged) onChanged(); }, undoBar); // Undo: the page is read again
            rowGone(r);
          },
        }));
        li.push(actStatus);
      }
      // A downloaded file that is not the wanted scene (fingerprint_mismatch): ONE sentence and ONE button (v0.285.0). Everything that can be done
      // about it, with both videos to look at, is in the dialog (openFailedImportDialog).
      if (showFixWrongDownload && r.import_error_code === 'fingerprint_mismatch') {
        const head = failedHeadline(r);
        li.push(el('span', { className: `srw-wf-headline srw-wf-${head.tone}`, textContent: head.text }));
        li.push(window.SRW.iconButton('button', 'faCodeCompare', 'Compare and decide', {
          className: 'srw-btn srw-btn-primary',
          title: 'Play the library file and the download side by side, see which scene the download is, and choose what to do with it',
          onClick: () => openFailedImportDialog(r, { uploadEnabled, onChanged: (what) => (what === 'gone' ? rowGone(r) : (onChanged ? onChanged() : null)) }),
        }));
      }
      return window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item', 'data-scene-id': r.scene_stashdb_id }, li), r);
    }
    // Rows taken out here: the list, the count in the heading (and so the tab) follow without any request.
    let view = null;
    function removeRows(list) {
      const gone = new Set(list.map(sceneKey));
      list.forEach((r) => locallyRemoved.add(sceneKey(r)));
      selfChangeAt = Date.now();
      sorted = sorted.filter((x) => x._filmLi || !gone.has(sceneKey(x)));
      summaryEl.textContent = `${label} — ${sorted.length}`;
      view.reload(); // the list is in the browser: no request
      bar.update();
    }
    // One row left this tab (a grab started, a retry, a dismiss ...): only that row is taken out and the next entry comes in at the end of the page.
    // The other tabs catch up with the quiet check that follows the sidecar's push (8 s after an own change, see liveChanged()).
    const rowGone = (r) => { if (view) removeRows([r]); else if (onChanged) onChanged(); };
    const dismissible = (r) => !r._filmLi && r.status === 'sent_to_whisparr' && !r.download_job_id;
    let shownItems = [];
    let shownFiltered = false;
    const fields = {
      text: (r) => `${r.title || ''} ${r.studio_name || ''}`,
      description: (r) => r.details,
      tags: (r) => (r.tags || '').split('|').join(' '),
      type: (r) => (r.entity_types && r.entity_types.length === 1 ? r.entity_types[0] : r.entity_type),
      vr: (r) => r.is_vr,
      upgrade: (r) => Boolean(r.upgrade_of),
      provider: (r) => r.provider,
      date: (r) => r.scene_date || r.scene_created,
      kind: (r) => (r._filmLi ? 'movies' : 'scenes'),
      reason: (r) => (r._filmLi ? movieReason(r._filmLi._film) : (r._why || {}).group),
      age: (r) => ageBucket(r.scene_date || r.scene_created),
    };
    // Queue > Stuck (v0.264.0): the drop-downs "Reason" (from the sidecar's reading of each last search) and "Age" (how long ago the scene was released).
    const choice = (accessor, labels) => {
      const counts = new Map();
      sorted.forEach((r) => { const k = accessor(r); if (k) counts.set(k, (counts.get(k) || 0) + 1); });
      return labels.filter(([k]) => counts.has(k)).map(([k, label]) => ({ key: k, label, count: counts.get(k) }));
    };
    const reasonOptions = stuckReasons ? choice(fields.reason, stuckReasons.groups.map((g) => [g.key, g.label])) : [];
    const ageOptions = stuckReasons ? choice(fields.age, AGE_BUCKETS) : [];
    // "Dismiss N on this page" / "Dismiss all N matching" where the rows have a Dismiss (Stuck, Source file missing): the same pair as the Releases page.
    const bar = window.SRW.buildBulkDismissBar({
      getPage: () => shownItems.filter(dismissible), getTotal: () => (view ? window.SRW.filterLocally(sorted, view.state, fields).filter(dismissible).length : 0),
      filterActive: () => shownFiltered,
      loadAll: async () => (view ? window.SRW.filterLocally(sorted, view.state, fields).filter(dismissible) : []),
      onDone: async (scenes, all) => {
        if (all && !scenes.length) { if (onChanged) await onChanged(); return; } // an Undo: the page is read again
        removeRows(scenes);
      },
      noun: 'scenes', undoKey: `queue:${label}`,
      redraw: () => view.reload(), // the list is in the browser: no request
    });
    const hasDismiss = Boolean(showSearchActions);
    // Filter bar + paging (2026-09-26, user principle), same component as
    // everywhere else; the bar shows once a section has >10 entries.
    view = window.SRW.buildFilteredPagedList({
      filters: ['search', ...(window.SRW.viewKind ? [] : ['kind']), ...(stuckReasons ? ['age'] : []), // the reason is chosen with the buttons above the list
         'description', 'type', 'vr', 'dates', 'providers', 'upgrades'],
      reasonOptions, ageOptions,
      perPage: 40,
      showFilterBarFrom: 10,
      fetchPage: window.SRW.localPageFetcher(() => sorted, fields),
      // Rows that stay the same stay the same elements. Not for the Downloading tab: its rows register their progress bars while they are built.
      reuseRows: !showProgress && !openScene,
      rowKey: (r) => (r._filmLi ? `film:${(r._filmLi._film || {}).id}` : sceneKey(r)),
      rowSig: (r) => (r._filmLi ? JSON.stringify(r._filmLi._film || null) : `${dismissible(r) && bar.isSelected(r) ? 1 : 0}${uploadEnabled ? 1 : 0}`),
      onTotal: (total, active) => { shownFiltered = active; if (drawReasonButtons) drawReasonButtons(); },
      renderItems: (items) => {
        shownItems = items;
        const ul = el('ul', { className: 'srw-release-list' }, items.map(renderRow));
        if (openScene) resolveOpenScenes(ul);
        bar.update();
        return ul;
      },
    });
    // The reasons as buttons right above the list (v0.264.0): the filter bar's own drop-down hides behind the funnel button. The counts follow the rows.
    let drawReasonButtons = null;
    if (reasonOptions.length) {
      const buttons = el('div', { className: 'srw-toolbar srw-reason-buttons' });
      drawReasonButtons = () => {
        const options = choice(fields.reason, stuckReasons.groups.map((g) => [g.key, g.label]));
        const all = [{ key: '', label: 'All', count: sorted.length }, ...options];
        buttons.replaceChildren(...all.map((o) => el('button', {
          type: 'button', className: `srw-btn${view.state.reason === o.key ? ' srw-btn-primary' : ''}`, textContent: `${o.label} (${o.count})`,
          title: o.key ? 'Show only the scenes stuck for this reason' : 'Show every stuck scene',
          onClick: () => view.setFilter({ reason: o.key }),
        })));
      };
      group.appendChild(buttons);
    }
    if (hasDismiss && sorted.some(dismissible)) group.appendChild(bar.node);
    group.appendChild(view.node);
    await view.reset(); // rows (and their progress bars) exist before the poll below starts
    // The quiet check of the page (render(), a live push) brings new rows in without building the page again: this tab keeps its filter, its page,
    // its open panels; only the rows that differ are touched (reuseRows). The reason of a stuck scene is kept for the rows that were there.
    group._rowKeys = () => releases.map(sceneKey);
    group._setRows = (newRows, newMovieLis) => {
      const had = new Map(releases.map((x) => [sceneKey(x), x]));
      newRows.forEach((x) => { const o = had.get(sceneKey(x)); if (o && o._why && !x._why) x._why = o._why; });
      releases = newRows;
      sorted = sortedOf(newRows, newMovieLis);
      summaryEl.textContent = `${label} — ${sorted.length}`;
      view.reload(); // the list is in the browser: no request
      bar.update();
    };
    return group;
  }

  // One request for the page: which of its scenes are in the library -> "Open scene" gets its link (scenes not in Stash keep it hidden).
  function resolveOpenScenes(ul) { return window.SRW.resolveSceneLinks(ul); }

  // Movie rows for the Activity sections (v0.126.0/.1): the Movies wishlist entries that are downloading / importing / missing a file /
  // failed, in the same rows-with-a-bar look as the scenes. Each row can open the list of its files as Stash scenes (thumbnail + link) to
  // check them. The full movie tools stay on the Releases page > Movies.
  function movieRows(films, progressElements, container, { thumb = true } = {}) {
    const { el, notify, confirmInline } = window.SRW;
    return films.map((f) => {
      const slot = el('div', { className: 'srw-rr-slot' }); // the opened scene list: under the whole row (the row is a grid)
      const children = [
        thumb ? movieThumb(f) : null,
        el('span', { className: 'srw-release-title', textContent: `${f.title}${f.year ? ` (${f.year})` : ''}` }),
        el('span', { className: 'srw-film-class srw-kind-pill srw-film-class-sure', textContent: 'Movie' }),
      ].filter(Boolean);
      if (f.status === 'grabbed' && f.mode === 'file' && !/^Downloaded file not found/.test(f.import_error || '')) {
        const fill = el('div', { className: 'srw-download-progress-fill' });
        const text = el('span', { className: 'srw-download-progress-text' });
        const wrap = el('span', { className: 'srw-download-progress' }, [el('div', { className: 'srw-download-progress-track' }, [fill]), text]);
        children.push(wrap);
        progressElements.set(f.key, { fill, text, wrap });
      } else if (f.status === 'grabbed' && f.mode === 'scenes') {
        children.push(el('span', { className: 'srw-hint', textContent: `Put together from StashDB scenes: ${f.scenes_imported || 0} of ${f.scenes_total || 0} imported` }));
      }
      let searchNow = null; // joined with Manual below, like the buttons of a scene row (v0.243.4)
      if (f.status === 'wanted') { // searched by the automatic movie search without a usable result
        const why = { no_match: 'nothing usable found', rejected: 'the last candidate was rejected', error: 'the search failed' }[f.last_search_result] || 'searched';
        children.push(el('span', { className: 'srw-search-status', textContent: `${why}${f.last_search_at ? ` (${f.last_search_at.slice(0, 16)} UTC)` : ''}` }));
        searchNow = window.SRW.iconButton('button', 'faMagnifyingGlass', 'Search now', { title: 'Search now: ask the indexers for this movie again (1-3 requests)',
          onClick: async (e) => {
            e.currentTarget.disabled = true;
            window.SRW.busyIcon(e.currentTarget);
            const res = await window.SRW.runOp('films_search', { id: f.id });
            if (res.error) { notify('Movie search', res.error, 'error'); } else {
              notify('Movie search', res.result === 'needs_review' ? `Candidate found: ${res.candidate.title}` : (res.result === 'no_match' ? 'Nothing usable found.' : `Search failed: ${res.error || ''}`), res.result === 'needs_review' ? 'success' : 'info');
            }
            render(container);
          } });
      }
      // Own query + Grab (v0.211.1), the same panel as on the Movies page and for scenes; prefill "Title Year".
      let li = null;
      if (['wanted', 'import_failed'].includes(f.status)) {
        const searchSlot = el('span', { className: 'srw-search-actions' });
        window.SRW.getSearchCapabilities().then((caps) => {
          const sources = (caps && caps.manual_sources) || [];
          if (!sources.length) return;
          const asRelease = { provider: 'theporndb', scene_stashdb_id: f.tpdb_id || `film-${f.id}`, title: `${f.title}${f.year ? ` ${f.year}` : ''}` };
          searchSlot.appendChild(window.SRW.buildManualSearch(asRelease, sources, caps.backend, () => render(container), {
            host: () => li,
            grab: (candidate) => window.SRW.runOp('films_grab', { id: f.id, candidate }),
          }));
        });
        children.push(searchNow ? el('span', { className: 'srw-btn-group' }, [searchNow, searchSlot]) : searchSlot);
        searchNow = null;
      }
      if (searchNow) children.push(searchNow);
      if (f.status === 'imported' && f.imported_at) children.push(el('span', { className: 'srw-release-date', textContent: `imported ${f.imported_at.slice(0, 16)}` }));
      if (f.import_error) children.push(el('span', { className: 'srw-hint', textContent: f.import_error }));
      if ((f.scenes || []).length) {
        let open = false;
        const scenesBtn = window.SRW.iconButton('button', 'faList', `Scenes (${f.scenes.length})`, { className: 'srw-btn',
          title: `Scenes (${f.scenes.length}): open the files of this movie as Stash scenes to check that they belong together`,
          onClick: () => {
            open = !open;
            slot.replaceChildren(...(open ? [buildFilmScenes(f)] : []));
          } });
        scenesBtn.append(document.createTextNode(` ${f.scenes.length}`)); // the count stays visible
        children.push(scenesBtn);
      }
      if (f.stash_group_id) {
        children.push(window.SRW.iconButton('a', 'faLayerGroup', 'Open group', { href: `/groups/${f.stash_group_id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open group: the movie\'s group in Stash (new tab)' }));
      }
      if (f.status === 'wanted') children.push(...window.SRW.buildFilmDismissButtons(f, () => render(container))); // Stuck: get rid of a movie / group nobody wants
      if (f.status === 'import_failed') {
        children.push(window.SRW.iconButton('button', ['faLayerGroup', 'faExclamation'], 'Group anyway', { className: 'srw-btn',
          title: 'Group anyway: build the Group from the files as they are, although the length does not fit',
          onClick: (e) => confirmInline(e.currentTarget, `Build the Group for "${f.title}" regardless of the length?`, async () => {
            const res = await window.SRW.runOp('films_finalize', { id: f.id, force: true });
            if (res.error) { notify('Movie', res.error, 'error'); return; }
            notify('Movie', `"${f.title}": ${res.status || 'done'}`, 'success');
            render(container);
          }) }));
      }
      if (f.status === 'import_failed' && f.has_files) { // the wrong movie (e.g. another part of a series): remove it again
        const discard = (dismiss) => async () => {
          const res = await window.SRW.runOp('films_discard', { id: f.id, dismiss });
          if (res.error) { notify('Movie', res.error, 'error'); return; }
          notify('Movie', `"${f.title}": ${res.files.length} file(s) moved to the recycle bin${res.scenes.length ? `, ${res.scenes.length} Stash scene(s) removed` : ''}; `
            + (dismiss ? 'dismissed.' : 'the release is blocklisted for this movie and it is searched again.'), 'success');
          render(container);
        };
        children.push(el('button', { className: 'btn btn-outline-danger srw-btn-fit', textContent: 'Delete + search',
          title: 'The downloaded file(s) go to the recycle bin, their Stash scene(s) are removed, this release is never proposed again for this movie, and it is searched again',
          onClick: (e) => confirmInline(e.currentTarget, `Delete the downloaded file(s) of "${f.title}" (recycle bin) and search again?`, discard(false), { danger: true }) }));
        children.push(el('button', { className: 'btn btn-danger srw-btn-fit', textContent: 'Delete + dismiss',
          title: 'The downloaded file(s) go to the recycle bin, their Stash scene(s) are removed, and the movie is dismissed from the wishlist',
          onClick: (e) => confirmInline(e.currentTarget, `Delete the downloaded file(s) of "${f.title}" (recycle bin) and dismiss the movie?`, discard(true), { danger: true }) }));
      }
      // Same row layout as the scenes (cover | title + pill + meta | buttons); the opened scene list goes below the row.
      li = window.SRW.arrangeReleaseRow(el('li', { className: 'srw-release-item' }, children), { scene_date: (f.release_date || '').slice(0, 10) });
      li.appendChild(slot);
      li._film = f;
      return li;
    });
  }

  // The movie's cover (ThePornDB poster), same look as the scene thumbnails; links to the Group when it exists. A blocked/missing image leaves nothing behind.
  function movieThumb(f) {
    if (!f.image_url) return null;
    const { el } = window.SRW;
    const img = el('img', { className: 'srw-release-thumb srw-movie-cover', src: window.SRW.imageSrc(f.image_url), alt: '', loading: 'lazy' });
    // The cover opens the movie's Group in Stash; a movie without a Group (nothing was grouped yet) has nothing to open and says so (v0.243.16).
    const wrap = f.stash_group_id
      ? el('a', { className: 'srw-release-thumb-link', href: `/groups/${f.stash_group_id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open the group in Stash (new tab)' }, [img])
      : el('span', { className: 'srw-release-thumb-link', title: 'No group in Stash yet' }, [img]);
    img.addEventListener('error', () => wrap.remove());
    return wrap;
  }

  // The files of one movie as Stash scenes: thumbnail + link (new tab), length, and the Group each is in.
  function buildFilmScenes(f) {
    const { el } = window.SRW;
    const total = f.scenes.reduce((n, sc) => n + (sc.minutes || 0), 0);
    return el('div', { className: 'srw-manual-search-panel' }, [
      el('p', { className: 'srw-hint', textContent: `${f.scenes.length} file(s), ${Math.round(total)} min in total. Open a scene (new tab) to check that it belongs to this movie.` }),
      ...f.scenes.map((sc) => el('div', { className: 'srw-manual-search-result srw-group-scene' }, [
        sc.scene_id
          ? el('a', { className: 'srw-vr-thumb-link', href: `/scenes/${sc.scene_id}`, target: '_blank', rel: 'noopener noreferrer', title: 'Open the scene in Stash (new tab)' },
            [el('img', { className: 'srw-vr-thumb', src: `/scene/${sc.scene_id}/screenshot`, loading: 'lazy', alt: '' })])
          : el('span', { className: 'srw-hint', textContent: 'no scene yet' }),
        el('div', {}, [
          sc.scene_id ? el('a', { className: 'srw-release-title', href: `/scenes/${sc.scene_id}`, target: '_blank', rel: 'noopener noreferrer', textContent: sc.title || sc.file })
            : el('span', { className: 'srw-release-title', textContent: sc.file }),
          el('div', { className: 'srw-hint', textContent: `${sc.file}${sc.minutes ? ` — ${sc.minutes} min` : ''}${(sc.groups || []).length ? ` — in group ${sc.groups.map((g) => g.name).join(', ')}` : ' — no group'}` }),
        ]),
      ])),
    ]);
  }

  // Same polling shape as the Releases page's own updateDownloadProgress()
  // (stash-release-manager-releases.js) -- not centralized since it's
  // the only piece of logic the two pages would share, and each page's
  // own `progressElements` map/timer variable already needs to live in
  // its own closure regardless.
  async function updateDownloadProgress(progressElements, container) {
    let data;
    try {
      data = await window.SRW.runOp('releases_download_progress');
    } catch (e) {
      return;
    }
    if (!data || data.error) return;
    applyProgressData(progressElements, container, data);
  }

  // Shared by the pushed 'progress' events and the fallback poll.
  function applyProgressData(progressElements, container, data) {
    if (!container.querySelector('.srw-activity-page')) return; // page left
    // Keeps the header's running-count indicator right even when the live stream is unavailable (this page polls then).
    window.SRW.setActivityCount(Object.values(data || {}).filter(Boolean).length);
    // Download AND import phases since 2026-09-26, see core.js's applyProgress().
    progressElements.forEach((elements, sceneId) => {
      window.SRW.applyProgress(elements, data[sceneId]);
    });
    // Re-render when the set of active downloads/imports changed: a new
    // one appeared that isn't shown yet, or a shown one finished (it then
    // moves to "Imported" / "Import failed"). Open sections stay open
    // (rememberOpen).
    // Compared against ALL listed downloads, not just the rendered page of
    // them (the section is paged) -- otherwise page 2 would re-render forever.
    // A download of the kind this page does not list is not "new": it would reload the page for ever (v0.279.0).
    const active = new Set(Object.keys(data).filter((k) => data[k] && (k.startsWith('film:') ? shownKinds.movies : shownKinds.scenes)));
    const shown = listedDownloadIds;
    const appeared = [...active].some((k) => !shown.has(k));
    const finished = [...shown].some((k) => !active.has(k));
    if (appeared || finished) render(container);
  }

  const UPGRADE_REASON_LABEL = {
    vr_2d: 'VR scene, 2D file', vr_mono: 'VR file is mono', vr_low_quality: 'weak VR quality',
    below_cutoff: 'below the quality cutoff',
  };

  function buildNeedsReview(reviews, container, filmsReview = []) {
    const { el, sceneUrl, releaseTitleNode, confirmInline } = window.SRW;
    const wishlist = (reviews && reviews.wishlist) || [];
    const upgrades = (reviews && reviews.upgrades) || [];
    const total = wishlist.length + upgrades.length + filmsReview.length;
    const group = el('details', { className: 'srw-date-group' }, [
      el('summary', { textContent: `Needs review — ${total}` }),
    ]);
    window.SRW.rememberOpen(group, 'activity:Needs review', true);
    if (reviews && reviews.error) {
      group.appendChild(el('p', { textContent: `Error: ${reviews.error}` }));
      return group;
    }
    if (!total) {
      group.appendChild(el('p', { className: 'srw-hint', textContent: 'No open decisions.' }));
      return group;
    }
    group.appendChild(el('p', {
      className: 'srw-hint',
      textContent: 'The search found a release that looks right but didn\'t clear the bar for an automatic grab. '
        + 'Accept downloads it, Reject blocklists it for this scene.',
    }));

    // `sceneDate` (wishlist rows): a candidate release that is much OLDER than the scene's own release date cannot be this scene.
    function candidateLine(c, sceneDate) {
      const facts = [c.indexer, c.protocol === 'torrent' ? `Torrent${c.seeders != null ? `, ${c.seeders} seeders` : ''}` : null,
        c.size ? window.SRW.sizeText(c.size) : null,
        c.age != null ? window.SRW.ageWords(c.age) : null].filter(Boolean).join(' · ');
      const warning = window.SRW.ageWarning(c.age, sceneDate);
      return el('div', { className: 'srw-review-box' }, [
        releaseTitleNode(c.title, c.infoUrl),
        facts ? el('span', { className: 'srw-release-date', textContent: facts }) : null,
        warning,
        c.reencode ? el('span', {
          className: 'srw-review-warning',
          title: 'Last-resort 2160p release: after the download it is scaled down to 1080p and re-encoded to H.265 before the import (Settings > Last resort for older scenes).',
          textContent: 'will be re-encoded to 1080p on accept',
        }) : null,
      ]);
    }

    // Cover of a scene row (v0.131.2): the release's own image (wishlist) or the Stash screenshot (upgrade); a missing image leaves nothing behind.
    function reviewThumb(src, href) {
      if (!src) return null;
      const img = el('img', { className: 'srw-release-thumb', src, alt: '', loading: 'lazy' });
      const wrap = href
        ? el('a', { className: 'srw-release-thumb-link', href, target: '_blank', rel: 'noopener noreferrer' }, [img])
        : el('span', { className: 'srw-release-thumb-link' }, [img]);
      img.addEventListener('error', () => wrap.remove());
      return wrap;
    }

    // One row: what the scene is + the candidate on the left, the decision on the right.
    function reviewRow(head, candidate, buttons, thumb = null) {
      return el('li', { className: `srw-release-item srw-review-row${thumb ? ' srw-review-row-thumb' : ''}` }, [
        thumb,
        el('div', { className: 'srw-review-info' }, [el('div', { className: 'srw-review-head' }, head), candidate]),
        el('div', { className: 'srw-review-actions' }, buttons),
      ]);
    }

    function decisionButtons(onAccept, onReject, title, onAcceptScene = null, onUndoReject = null) {
      const status = el('span', { className: 'srw-key-status' });
      const buttons = [];
      // While an answer is on its way NO decision button is left to click (v0.297.6): Accept / Reject / Accept as one scene are hidden and disabled and
      // the status text stands in their place, so a second click can never send the opposite decision. They come back only when the action fails.
      const lock = (busy) => buttons.forEach((b) => { b.disabled = busy; b.classList.toggle('srw-decision-busy', busy); });
      const run = async (fn, label, undo = null) => {
        lock(true);
        status.textContent = ` ${label}...`;
        try {
          const result = await fn();
          if (result && result.error) { status.textContent = ` error: ${result.error}`; lock(false); return; }
          if (undo) window.SRW.dismissedNotice(`Rejected: ${title}`, 'Blocklisted for this scene.', undo, () => render(container));
          render(container);
        } catch (err) {
          status.textContent = ` error: ${err.message}`;
          lock(false);
        }
      };
      buttons.push(el('button', {
        className: 'srw-btn srw-btn-primary', textContent: 'Accept',
        onClick: (e) => confirmInline(e.currentTarget, `Download "${title}"?`, () => run(onAccept, 'grabbing')),
      }));
      if (onAcceptScene) {
        buttons.push(el('button', {
          className: 'srw-btn', textContent: 'Accept as one scene',
          title: 'The file is only one scene (part) of this movie: it joins the movie\'s Group and the movie stays on the wishlist for the other parts',
          onClick: (e) => confirmInline(e.currentTarget, `Download "${title}" as ONE SCENE of the movie? The movie stays wanted.`, () => run(onAcceptScene, 'grabbing')),
        }));
      }
      buttons.push(el('button', {
        className: 'srw-btn', textContent: 'Reject',
        onClick: (e) => confirmInline(e.currentTarget, `Blocklist "${title}" for this scene?`,
          () => run(onReject, 'rejecting', onUndoReject), { danger: true }),
      }));
      return [...buttons, status];
    }

    const wishlistRow = (r) => {
      const c = r.review_candidate || {};
      return reviewRow([
        el('span', { className: 'srw-history-category', textContent: 'Wishlist' }),
        el('a', {
          className: 'srw-release-title', href: sceneUrl(r.provider, r.scene_stashdb_id),
          target: '_blank', rel: 'noopener noreferrer', textContent: r.title || '(untitled)',
        }),
        el('span', { className: 'srw-release-date', textContent: [r.studio_name, r.scene_date].filter(Boolean).join(' · ') }),
      ], candidateLine(c, r.scene_date), decisionButtons(
        () => window.SRW.runOp('releases_review_candidate_accept', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id }),
        () => window.SRW.runOp('releases_review_candidate_reject', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id }),
        c.title, null,
        () => window.SRW.runOp('releases_review_candidate_restore', { provider: r.provider, scene_stashdb_id: r.scene_stashdb_id }),
      ), window.SRW.buildReleaseThumb(r));
    };
    const filmRow = (f) => { // movies: the automatic movie search found a plausible release (Reject = never this release for this movie)
      const c = f.review_candidate || {};
      return reviewRow([
        el('span', { className: 'srw-history-category', textContent: f.upgrade ? 'Upgrade · Movie' : 'Movie' }),
        el('span', { className: 'srw-release-title', textContent: `${f.title}${f.year ? ` (${f.year})` : ''}` }),
        f.upgrade ? el('span', { className: 'srw-release-date', textContent: `now ${f.owned_height || '?'}p -- accepting replaces the file (the old one goes to the recycle bin)` }) : null,
        f.parts_imported ? el('span', { className: 'srw-release-date', textContent: `${f.parts_imported} part(s) already in the group` }) : null,
      ], candidateLine(c), decisionButtons(
        () => window.SRW.runOp('films_review_accept', { id: f.id }),
        () => window.SRW.runOp('films_review_reject', { id: f.id }),
        c.title,
        () => window.SRW.runOp('films_review_accept', { id: f.id, as_scene: true }),
      ), movieThumb(f));
    };
    const upgradeRow = (u) => {
      const c = u.review_candidate || {};
      const now = u.cur_width ? `now ${u.cur_width}x${u.cur_height}` : '';
      return reviewRow([
        el('span', {
          className: 'srw-history-category',
          textContent: `Upgrade · ${UPGRADE_REASON_LABEL[u.reason] || u.reason}`,
        }),
        el('a', {
          className: 'srw-release-title', href: `/scenes/${u.scene_id}`,
          target: '_blank', rel: 'noopener noreferrer', textContent: u.scene_title || '(untitled)',
        }),
        now ? el('span', { className: 'srw-release-date', textContent: now }) : null,
      ], candidateLine(c), decisionButtons(
        () => window.SRW.runOp('upgrades_review_accept', { id: u.id }),
        () => window.SRW.runOp('upgrades_review_reject', { id: u.id }),
        c.title,
      ), reviewThumb(u.scene_id ? `/scene/${u.scene_id}/screenshot` : null, u.scene_id ? `/scenes/${u.scene_id}` : null));
    };

    // The list: one <li> per decision, in the order the sidecar sends. A quiet refresh (_setReviews) takes in only what came, went or changed.
    const ul = el('ul', { className: 'srw-release-list' });
    const builders = { wishlist: wishlistRow, film: filmRow, upgrade: upgradeRow };
    const rowFor = ([key, sig, kind, item]) => { const li = builders[kind](item); li._key = key; li._sig = sig; return li; };
    reviewEntries(reviews, filmsReview).forEach((entry) => ul.appendChild(rowFor(entry)));
    const summaryEl = group.querySelector(':scope > summary');
    group._setReviews = (newReviews, newFilmsReview) => {
      const want = reviewEntries(newReviews, newFilmsReview);
      if ((newReviews && newReviews.error) || !want.length) return false; // an error or an empty list is drawn by the full build
      const have = new Map([...ul.children].map((li) => [li._key, li]));
      const keep = new Set(want.map((e) => e[0]));
      have.forEach((li, key) => { if (!keep.has(key)) li.remove(); });
      let prev = null;
      want.forEach((entry) => {
        let li = have.get(entry[0]);
        if (!li || li._sig !== entry[1]) { // new, or what it shows changed: this row is built again, the others stay
          const fresh = rowFor(entry);
          if (li) li.replaceWith(fresh);
          li = fresh;
        }
        const at = prev ? prev.nextSibling : ul.firstChild;
        if (li !== at) ul.insertBefore(li, at); // only a row that is out of place moves
        prev = li;
      });
      const label = `Needs review — ${want.length}`;
      if (summaryEl.textContent !== label) summaryEl.textContent = label;
      return true;
    };
    group.appendChild(ul);
    return group;
  }

  // buildSection is shared with the History page's "Imported" list.
  window.SRW_Activity = { render, buildSection, movieRows };
})();
