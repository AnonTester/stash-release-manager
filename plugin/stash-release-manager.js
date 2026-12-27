/**
 * StashReleaseManager - Bootstrap
 * Wires route detection to the entity-panel injection and the plugin's own
 * page (Releases / Settings), mirroring stash-sense2's bootstrap pattern.
 */
(function () {
  'use strict';

  // Same duplicate-mount race as the entity panel's injectPanel() (see
  // that file's comment) -- createPluginRoot() awaits before it creates
  // anything, so two near-simultaneous calls (init()'s own call racing a
  // MutationObserver-detected change) can both find no existing root and
  // both create one. Guarded the same way, with its own token counter.
  let mountToken = 0;

  async function pluginPageMount(route) {
    // UI v2: the shell (stash-release-manager-shell.js) maps the address to a destination and a view and mounts the page module for it:
    //   /plugins/stash-release-manager                Home
    //   .../discover  .../queue[/stage]  .../following[/view]  .../library[/tool]  .../settings  .../setup
    //   old addresses (/activity /history /search /watchlist /maintenance/...) still work and are rewritten to the new ones.
    const myToken = ++mountToken;
    let container = document.querySelector('#srw-plugin-root');
    if (!container) {
      container = await createPluginRoot();
      if (myToken !== mountToken) { container.remove(); return; } // superseded
    }
    window.SRW_Shell.observeLinks(container);
    await window.SRW_Shell.mount(container, route);
  }

  async function createPluginRoot() {
    // Stash's own content area for a route it doesn't have a React
    // handler for (like our custom /plugins/<id> page) is
    // div.main.container-fluid -- confirmed live 2026-09-11 by
    // inspecting the actual DOM (nav + div.main.container-fluid +
    // toast-container, all siblings under div#root). Appending to
    // plain <body> instead (an earlier fallback) mounts outside
    // div#root entirely, losing Stash's page padding/layout.
    //
    // Must be awaited, not a synchronous querySelector -- confirmed
    // live 2026-09-11: on a fresh page load this function runs from
    // DOMContentLoaded, before Stash's React app has necessarily
    // rendered div.main.container-fluid yet, so an immediate
    // querySelector silently falls through to the body fallback every
    // time even though the element appears moments later. waitForElement
    // polls instead, the same pattern already used successfully for the
    // entity-panel injection's .tab-content wait.
    const host =
      (await window.SRW.waitForElement('.main.container-fluid', { timeout: 4000 })) ||
      document.querySelector('main') ||
      document.body;
    const root = document.createElement('div');
    root.id = 'srw-plugin-root';
    host.appendChild(root);
    return root;
  }

  async function handleRoute(route) {
    if (route.type === 'plugin') {
      await pluginPageMount(route);
      return;
    }
    document.getElementById('srw-plugin-root')?.remove();
    window.SRW_EntityPanel.injectPanel(route);
    if (window.SRW_ScenePanel) window.SRW_ScenePanel.inject(route);
  }

  function init() {
    window.SRW.initNavigationWatcher();
    window.SRW.onNavigate(handleRoute);
    handleRoute(window.SRW.getRoute());
    console.log(`[${window.SRW.PLUGIN_NAME}] Initialized`);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
