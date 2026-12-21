(() => {
  // Reserve the authenticated shell before the first paint so a refresh never
  // starts in the legacy header layout and then jumps when the session loads.
  const shellRoot = document.documentElement;
  shellRoot.classList.add('printers-shell-pending');
  try {
    if (localStorage.getItem('printers-sidebar-expanded') === 'true') {
      shellRoot.classList.add('printers-shell-expanded');
    }
  } catch {}

  const nativeFetch = window.fetch.bind(window);
  window.fetch = (...args) => nativeFetch(...args).then(response => {
    const requestUrl = typeof args[0] === 'string' ? args[0] : args[0]?.url || '';
    if (response.status === 401 && requestUrl.includes('/api/') && !requestUrl.includes('/api/auth/')) {
      const next = encodeURIComponent(location.pathname + location.search);
      location.replace(`/login.html?next=${next}`);
    }
    return response;
  });

  const labels = {admin: 'Administrador', technician: 'Técnico', viewer: 'Visualização'};
  const routeNames = new Set([
    'home.html', 'printer_dashboard.html', 'printer_add.html', 'consumable_add.html',
    'consumables_dashboard.html', 'consumables_report.html', 'toner_dashboard.html',
    'trocas_dashboard.html', 'exchange_add.html', 'eco_dashboard.html', 'settings.html', 'settings_servico.html',
    'settings_https.html', 'settings_ldap.html', 'settings_grupos.html', 'settings_tema.html',
  ]);
  let userRole = '';
  let pageController = new AbortController();
  let navigationSequence = 0;
  const loadedExternalScripts = new Set([...document.scripts].filter(script => script.src).map(script => script.src));
  const addUnscopedEventListener = EventTarget.prototype.addEventListener;

  const installPageListenerScope = () => {
    const original = EventTarget.prototype.addEventListener;
    EventTarget.prototype.addEventListener = function(type, listener, options) {
      const controller = window.__printersPageController;
      if (controller && (this === window || this === document) && !options?.signal) {
        const scoped = typeof options === 'boolean'
          ? {capture: options, signal: controller.signal}
          : {...(options || {}), signal: controller.signal};
        return original.call(this, type, listener, scoped);
      }
      return original.call(this, type, listener, options);
    };
  };
  installPageListenerScope();
  window.__printersPageController = pageController;

  const modalStates = new Map();
  let lastFocusOutsideModal = null;
  const focusableSelector = 'a[href],button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  const dialogRoot = dialog => dialog.closest('.modal,.eco-modal,.columns-modal') || dialog;
  const isDialogOpen = dialog => {
    const root = dialogRoot(dialog);
    if (!dialog.isConnected || root.hidden || root.getAttribute('aria-hidden') === 'true') return false;
    const style = getComputedStyle(root);
    return style.display !== 'none' && style.visibility !== 'hidden';
  };
  const visibleDialogs = () => [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')].filter(isDialogOpen);
  const tabbableIn = dialog => [...dialog.querySelectorAll(focusableSelector)].filter(node => {
    const style = getComputedStyle(node);
    return style.display !== 'none' && style.visibility !== 'hidden' && node.getClientRects().length > 0;
  });
  const focusDialog = dialog => {
    const target = dialog.querySelector('[autofocus]') || tabbableIn(dialog)[0] || dialog;
    if (target === dialog && !dialog.hasAttribute('tabindex')) dialog.tabIndex = -1;
    target.focus({preventScroll: true});
  };
  const syncDialogs = () => {
    const openDialogs = visibleDialogs();
    const topDialog = openDialogs.at(-1);
    openDialogs.forEach(dialog => {
      if (modalStates.has(dialog)) return;
      const active = document.activeElement;
      const opener = active && active !== document.body && !dialog.contains(active) ? active : lastFocusOutsideModal;
      modalStates.set(dialog, {opener: opener?.isConnected ? opener : null});
      if (!dialog.contains(active)) focusDialog(dialog);
    });
    for (const [dialog, state] of modalStates) {
      if (openDialogs.includes(dialog)) continue;
      modalStates.delete(dialog);
      if (state.opener?.isConnected && (dialog.contains(document.activeElement) || document.activeElement === document.body)) {
        if (!topDialog || topDialog.contains(state.opener)) state.opener.focus({preventScroll: true});
        else focusDialog(topDialog);
      }
    }
    if (topDialog && !topDialog.contains(document.activeElement)) focusDialog(topDialog);
  };
  addUnscopedEventListener.call(document, 'pointerdown', event => {
    if (visibleDialogs().length) return;
    const trigger = event.target.closest?.(focusableSelector);
    if (trigger) lastFocusOutsideModal = trigger;
  }, true);
  addUnscopedEventListener.call(document, 'focusin', event => {
    const openDialogs = visibleDialogs();
    const topDialog = openDialogs.at(-1);
    if (topDialog && !topDialog.contains(event.target)) {
      focusDialog(topDialog);
      return;
    }
    if (!topDialog) lastFocusOutsideModal = event.target;
  }, true);
  addUnscopedEventListener.call(document, 'keydown', event => {
    const dialog = visibleDialogs().at(-1);
    if (!dialog) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      const close = dialog.querySelector('button.close,button.eco-close,button[aria-label*="Fechar"], [data-close-home-summary], [data-close-report-detail]');
      if (close) close.click();
      else {
        const root = dialogRoot(dialog);
        root.setAttribute('aria-hidden', 'true');
        if ('hidden' in root) root.hidden = true;
        else root.style.display = 'none';
        syncDialogs();
      }
      return;
    }
    if (event.key !== 'Tab') return;
    const focusable = tabbableIn(dialog);
    if (!focusable.length) {
      event.preventDefault();
      focusDialog(dialog);
      return;
    }
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
      event.preventDefault(); last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
      event.preventDefault(); first.focus();
    }
  }, true);
  new MutationObserver(syncDialogs).observe(document.documentElement, {
    subtree: true, childList: true, attributes: true,
    attributeFilter: ['aria-hidden', 'aria-modal', 'class', 'hidden', 'style'],
  });

  const updateActiveLink = () => {
    const current = location.pathname.split('/').pop() || 'home.html';
    document.querySelectorAll('.sidebar-link').forEach(link => {
      const href = new URL(link.href, location.href).pathname.split('/').pop();
      const active = href === current || (href === 'settings.html' && current.startsWith('settings_'));
      if (active) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
  };

  const openSidebar = async (header, response) => {
    if (!response.ok) throw new Error('Não foi possível carregar a navegação.');
    const template = document.createElement('template');
    template.innerHTML = await response.text();
    const sidebar = template.content.querySelector('.app-sidebar');
    if (!sidebar) throw new Error('O arquivo compartilhado da navegação está inválido.');
    const settingsLink = sidebar.querySelector('[data-admin-only]');
    if (settingsLink && userRole !== 'admin') settingsLink.remove();

    let expanded = false;
    try { expanded = localStorage.getItem('printers-sidebar-expanded') === 'true'; } catch {}
    document.body.classList.toggle('sidebar-expanded', expanded);
    document.body.insertBefore(sidebar, header);
    document.body.classList.add('has-sidebar');
    shellRoot.classList.remove('printers-shell-pending', 'printers-shell-expanded');

    const toggle = sidebar.querySelector('.sidebar-toggle');
    const label = toggle.querySelector('.sidebar-label');
    const updateToggle = () => {
      const isExpanded = document.body.classList.contains('sidebar-expanded');
      toggle.setAttribute('aria-expanded', String(isExpanded));
      toggle.title = isExpanded ? 'Recolher navegação' : 'Expandir navegação';
      toggle.setAttribute('aria-label', toggle.title);
      label.textContent = isExpanded ? 'Recolher menu' : 'Expandir menu';
    };
    toggle.addEventListener('click', () => {
      document.body.classList.toggle('sidebar-expanded');
      try { localStorage.setItem('printers-sidebar-expanded', String(document.body.classList.contains('sidebar-expanded'))); } catch {}
      updateToggle();
    });
    updateToggle();
    updateActiveLink();
  };

  const syncPageHead = async (nextDocument, pageUrl) => {
    document.title = nextDocument.title || 'Printers';
    document.querySelectorAll('[data-printers-page-style]').forEach(node => node.remove());
    const pageAssets = [
      ...nextDocument.head.querySelectorAll('link[rel="stylesheet"]'),
      ...nextDocument.head.querySelectorAll('style'),
    ];
    for (const asset of pageAssets) {
      if (asset.matches('link') && /(?:^|\/)app_theme\.css(?:\?|$)|font-awesome\/.*all\.min\.css/.test(asset.getAttribute('href') || '')) continue;
      const clone = asset.cloneNode(true);
      clone.dataset.printersPageStyle = 'true';
      if (clone.matches('link')) clone.href = new URL(clone.getAttribute('href'), pageUrl).href;
      document.head.append(clone);
      if (clone.matches('link')) await new Promise(resolve => {
        clone.addEventListener('load', resolve, {once: true});
        clone.addEventListener('error', resolve, {once: true});
        setTimeout(resolve, 2500);
      });
    }
    const themeStylesheet = document.querySelector('link[data-printers-theme]');
    if (themeStylesheet) document.head.append(themeStylesheet);
  };

  const executePageScripts = async (nextDocument, pageUrl, controller) => {
    window.__printersPageController = controller;
    for (const source of nextDocument.scripts) {
      if (source.src && source.src.endsWith('/auth_ui.js')) continue;
      if (source.type && !['text/javascript', 'application/javascript', ''].includes(source.type)) continue;
      if (source.src) {
        const scriptUrl = new URL(source.getAttribute('src'), pageUrl);
        if (scriptUrl.origin !== location.origin) {
          if (loadedExternalScripts.has(scriptUrl.href)) continue;
          const script = document.createElement('script');
          script.src = scriptUrl.href;
          script.async = false;
          await new Promise(resolve => {
            let settled = false;
            const finish = loaded => {
              if (settled) return;
              settled = true;
              clearTimeout(timeout);
              if (loaded) loadedExternalScripts.add(scriptUrl.href);
              resolve();
            };
            const timeout = setTimeout(() => finish(false), 4000);
            script.addEventListener('load', () => {
              loadedExternalScripts.add(scriptUrl.href);
              finish(true);
            }, {once: true});
            script.addEventListener('error', () => finish(false), {once: true});
            document.head.append(script);
          });
        } else {
          const response = await nativeFetch(scriptUrl.href, {cache: 'no-cache'});
          if (!response.ok) throw new Error(`Não foi possível carregar ${scriptUrl.pathname}.`);
          new Function(await response.text()).call(window);
        }
      } else if (source.textContent.trim()) {
        new Function(source.textContent).call(window);
      }
    }
    window.__printersPageController = null;
  };

  const navigate = async (destination, {push = true} = {}) => {
    const pageUrl = new URL(destination, location.href);
    const pageName = pageUrl.pathname.split('/').pop();
    // O painel da frota inicia várias leituras de snapshots; carregue-o no ciclo normal do documento.
    if (pageName === 'printer_dashboard.html') {
      location.assign(pageUrl.href);
      return;
    }
    if (pageUrl.origin !== location.origin || !routeNames.has(pageName)) {
      location.assign(pageUrl.href);
      return;
    }
    const sequence = ++navigationSequence;
    try {
      const response = await nativeFetch(pageUrl.href, {headers: {'X-Requested-With': 'Printers-Navigation'}});
      if (sequence !== navigationSequence) return;
      if (response.status === 401) {
        location.assign(`/login.html?next=${encodeURIComponent(pageUrl.pathname + pageUrl.search)}`);
        return;
      }
      if (!response.ok) {
        location.assign(pageUrl.href);
        return;
      }
      const nextDocument = new DOMParser().parseFromString(await response.text(), 'text/html');
      if (sequence !== navigationSequence) return;
      const nextMain = nextDocument.querySelector('main.main-content');
      const currentMain = document.querySelector('main.main-content');
      if (!nextMain || !currentMain) {
        location.assign(pageUrl.href);
        return;
      }
      await syncPageHead(nextDocument, pageUrl);
      if (sequence !== navigationSequence) return;
      // Page-owned dialogs are sometimes mounted directly on body. Dispose of
      // those portals before leaving so they cannot stack over the next page.
      document.querySelectorAll('body > .modal, body > .eco-modal, body > .columns-modal').forEach(overlay => overlay.remove());
      document.body.classList.remove('eco-modal-open');
      currentMain.replaceWith(nextMain);
      const nextFooter = nextDocument.querySelector('footer');
      const currentFooter = document.querySelector('footer');
      if (nextFooter && currentFooter) currentFooter.replaceWith(nextFooter);
      const pageBody = nextDocument.body;
      document.body.className = `${pageBody.className} has-sidebar${document.body.classList.contains('sidebar-expanded') ? ' sidebar-expanded' : ''}`;
      document.body.dataset.userRole = userRole;
      document.body.dataset.settingsPage = pageBody.dataset.settingsPage || '';
      if (!pageBody.dataset.settingsPage) delete document.body.dataset.settingsPage;
      if (push) history.pushState({}, '', pageUrl.href);
      pageController.abort();
      pageController = new AbortController();
      await executePageScripts(nextDocument, pageUrl, pageController);
      updateActiveLink();
      window.scrollTo({top: 0, behavior: 'auto'});
      const heading = document.querySelector('main.main-content h1');
      if (heading) { heading.tabIndex = -1; heading.focus({preventScroll: true}); }
    } catch (error) {
      console.error('Falha ao navegar no Printers:', error);
      location.assign(pageUrl.href);
    }
  };

  const handleInternalLink = event => {
    const link = event.target.closest('a[href]');
    if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target || link.hasAttribute('download')) return;
    const target = new URL(link.href, location.href);
    if (target.origin !== location.origin || !routeNames.has(target.pathname.split('/').pop())) return;
    if (target.pathname === location.pathname && target.search === location.search && target.hash) return;
    event.preventDefault();
    navigate(target.href);
  };
  window.__printersPageController = null;
  document.addEventListener('click', handleInternalLink);
  window.addEventListener('popstate', () => navigate(location.href, {push: false}));
  window.__printersPageController = pageController;

  const identityAndSidebar = async () => {
    const header = document.querySelector('.header');
    if (!header) return;
    window.__printersPageController = null;
    const [response, sidebarResponse] = await Promise.all([
      nativeFetch('/api/auth/me', {cache: 'no-store'}),
      nativeFetch('/sidebar.html', {cache: 'no-cache'}),
    ]);
    if (response.status === 401) {
      const next = encodeURIComponent(location.pathname + location.search);
      location.replace(`/login.html?next=${next}`);
      return;
    }
    if (!response.ok) return;
    const result = await response.json();
    if (!result?.user) return;
    const user = result.user;
    userRole = user.role;
    document.body.dataset.userRole = userRole;

    header.replaceChildren();
    const headerInner = document.createElement('div');
    headerInner.className = 'header-content';
    const brand = document.createElement('a');
    brand.className = 'auth-brand';
    brand.href = 'home.html';
    brand.setAttribute('aria-label', 'Printers, início');
    brand.innerHTML = '<i class="fas fa-print" aria-hidden="true"></i><span>Printers</span>';
    const actions = document.createElement('div');
    actions.className = 'header-actions';
    const account = document.createElement('div');
    account.className = 'auth-session-actions';
    const identity = document.createElement('span');
    identity.className = 'auth-session-identity';
    identity.textContent = `${user.displayName || user.username} · ${labels[user.role] || 'Usuário'}`;
    identity.title = `${user.username} · ${labels[user.role] || 'Usuário'}`;
    const logout = document.createElement('button');
    logout.type = 'button';
    logout.className = 'auth-logout';
    logout.innerHTML = '<i class="fas fa-arrow-right-from-bracket" aria-hidden="true"></i><span>Sair</span>';
    logout.addEventListener('click', async () => {
      logout.disabled = true;
      try { await nativeFetch('/api/auth/logout', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}); }
      finally { location.replace('/login.html'); }
    });
    account.append(identity, logout);
    actions.append(account);
    headerInner.append(brand, actions);
    header.append(headerInner);

    await openSidebar(header, sidebarResponse);
  };

  const start = () => identityAndSidebar().catch(error => {
    console.error('Falha ao inicializar a navegação:', error);
    shellRoot.classList.remove('printers-shell-pending', 'printers-shell-expanded');
  });
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      window.__printersPageController = null;
      start();
    }, {once: true});
  } else {
    window.__printersPageController = null;
    start();
  }
})();
