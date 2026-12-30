(function () {
  /* Editor compartilhado de colunas: ordem + visibilidade por tabela,
     persistidas no navegador. Arrastar o cabeçalho reordena direto na
     tabela; o modal faz o mesmo com lista arrastável e checkboxes.
     Os dois compartilham o mesmo estado (cfg). */
  const tables = [...document.querySelectorAll('table')]
    .filter(t => t.tHead?.rows?.length && t.tBodies.length);
  if (!tables.length) return;
  const slug = s => String(s || '').normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const configs = new Map();

  function headersFor(table) {
    const header = [...table.tHead.rows[0].cells];
    if (!table.dataset.columnsId) {
      table.dataset.columnsId = table.id
        || table.className.split(/\s+/)[0]
        || `table-${tables.indexOf(table) + 1}`;
    }
    if (!table.dataset.canonicalColumns) {
      const slugs = header.map(th => slug(th.innerText));
      header.forEach((th, i) => {
        const base = slugs[i] || 'coluna';
        th.dataset.columnKey = th.dataset.columnKey
          || (slugs.filter(x => x === base).length > 1 ? `${base}-${i + 1}` : base);
        if (th.querySelector('input[type=checkbox]')) th.dataset.columnFixed = 'true';
      });
      table.dataset.canonicalColumns = JSON.stringify(header.map(th => th.dataset.columnKey));
    }
    return header;
  }

  function cellsFor(table, row) {
    if (row.cells.length === 1 && Number(row.cells[0].colSpan) > 1) return;
    const canonical = JSON.parse(table.dataset.canonicalColumns || '[]');
    [...row.cells].forEach((cell, i) => {
      if (!cell.dataset.columnKey && canonical[i]) cell.dataset.columnKey = canonical[i];
    });
  }

  function getConfig(table) {
    const key = `printers.table-columns.v1.${table.dataset.columnsId}`;
    if (configs.has(table)) return configs.get(table);
    const headers = headersFor(table);
    const canonical = headers.map(h => h.dataset.columnKey);
    const fixed = headers.filter(h => h.dataset.columnFixed === 'true')
      .map(h => h.dataset.columnKey);
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(key) || '{}'); } catch {}
    /* Migração: chaves antigas levavam sufixo de índice (nome-2); quando
       uma coluna some, os índices mudam e a preferência salva escondia
       TODAS as colunas. Casa pelo slug sem o sufixo. */
    const migrate = k => canonical.includes(k)
      ? k : canonical.find(c => c === String(k).replace(/-\d+$/, ''));
    const savedOrder = (Array.isArray(saved.order) ? saved.order : [])
      .map(migrate).filter(Boolean);
    /* Coluna nova (fora da preferência salva) entra visível e na
       posição canônica, não escondida no fim da tabela. */
    const order = [...fixed, ...savedOrder.filter(k => !fixed.includes(k))];
    canonical.forEach((colKey, index) => {
      if (fixed.includes(colKey) || order.includes(colKey)) return;
      let at = order.length;
      for (let i = index - 1; i >= 0; i--) {
        const pos = order.indexOf(canonical[i]);
        if (pos >= 0) { at = pos + 1; break; }
      }
      order.splice(at, 0, colKey);
    });
    let visible = new Set(Array.isArray(saved.visible)
      ? saved.visible.map(migrate).filter(Boolean) : canonical);
    canonical.forEach(colKey => { if (!savedOrder.includes(colKey)) visible.add(colKey); });
    if (!visible.size) visible = new Set(canonical); /* nunca tabela invisível */
    fixed.forEach(k => visible.add(k));
    const cfg = { key, canonical, fixed, order: [...new Set(order)], visible };
    configs.set(table, cfg);
    return cfg;
  }

  function persist(cfg) {
    localStorage.setItem(cfg.key, JSON.stringify({
      order: cfg.order, visible: [...cfg.visible],
    }));
  }

  function apply(table) {
    const cfg = getConfig(table);
    const headers = headersFor(table);
    const map = new Map(headers.map(h => [h.dataset.columnKey, h]));
    table.tHead.rows[0].append(...cfg.order.map(k => map.get(k)).filter(Boolean));
    for (const row of [...table.tBodies].flatMap(body => [...body.rows])) {
      cellsFor(table, row);
      if (row.cells.length === 1 && Number(row.cells[0].colSpan) > 1) continue;
      const cellMap = new Map([...row.cells].map(cell => [cell.dataset.columnKey, cell]));
      cfg.order.map(k => cellMap.get(k)).filter(Boolean)
        .forEach(cell => row.append(cell));
    }
    for (const cell of table.querySelectorAll('th[data-column-key],td[data-column-key]')) {
      cell.hidden = !cfg.visible.has(cell.dataset.columnKey);
    }
  }

  function moveColumn(table, key, targetKey, after) {
    const cfg = getConfig(table);
    if (key === targetKey || cfg.fixed.includes(key)) return false;
    const from = cfg.order.indexOf(key);
    if (from < 0 || !cfg.order.includes(targetKey)) return false;
    cfg.order.splice(from, 1);
    let at = cfg.order.indexOf(targetKey) + (after ? 1 : 0);
    at = Math.max(cfg.fixed.length, at);
    cfg.order.splice(at, 0, key);
    persist(cfg);
    apply(table);
    return true;
  }

  /* Arrastar o cabeçalho para reordenar a coluna na própria tabela. */
  function enableHeaderDrag(table) {
    const cfg = getConfig(table);
    let draggedKey = null;
    const clearMarks = () => headersFor(table).forEach(th =>
      th.classList.remove('column-drop-before', 'column-drop-after', 'column-dragging'));
    headersFor(table).forEach(th => {
      const key = th.dataset.columnKey;
      if (cfg.fixed.includes(key)) return;
      th.draggable = true;
      th.classList.add('column-draggable');
      th.title = th.title || 'Arraste para reordenar a coluna';
      th.setAttribute('aria-label',
        `${th.innerText.trim()}. Arraste para reordenar, ou Alt mais setas.`);
      th.tabIndex = 0;
      th.addEventListener('dragstart', event => {
        draggedKey = key;
        th.classList.add('column-dragging');
        event.dataTransfer.effectAllowed = 'move';
        try { event.dataTransfer.setData('text/plain', key); } catch {}
      });
      th.addEventListener('dragend', () => { draggedKey = null; clearMarks(); });
      th.addEventListener('dragover', event => {
        if (!draggedKey || draggedKey === key) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'move';
        const box = th.getBoundingClientRect();
        const after = event.clientX > box.left + box.width / 2;
        th.classList.toggle('column-drop-after', after);
        th.classList.toggle('column-drop-before', !after);
      });
      th.addEventListener('dragleave', () =>
        th.classList.remove('column-drop-before', 'column-drop-after'));
      th.addEventListener('drop', event => {
        event.preventDefault();
        const box = th.getBoundingClientRect();
        const after = event.clientX > box.left + box.width / 2;
        if (draggedKey) moveColumn(table, draggedKey, key, after);
        draggedKey = null;
        clearMarks();
      });
      th.addEventListener('keydown', event => {
        if (!event.altKey || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        event.preventDefault();
        const visibleOrder = cfg.order.filter(k => cfg.visible.has(k));
        const index = visibleOrder.indexOf(key);
        const target = visibleOrder[index + (event.key === 'ArrowRight' ? 1 : -1)];
        if (target) {
          moveColumn(table, key, target, event.key === 'ArrowRight');
          th.focus();
        }
      });
    });
  }

  function makeEditor(table, button) {
    const cfg = getConfig(table);
    const headingScope = table.closest(
      '.table-section,.exchange-card,.report-table-card,'
      + '.toner-all-consumables-section,.toner-bottom-card');
    const title = headingScope
      ?.querySelector('h1,h2,h3,.table-title')?.textContent?.trim() || 'Tabela';
    const modal = document.createElement('div');
    modal.className = 'columns-modal';
    modal.hidden = true;
    modal.innerHTML = `<section class="columns-dialog" role="dialog" aria-modal="true" aria-label="Editar colunas de ${title}"><header><h2>Colunas da tabela</h2><button type="button" class="columns-close" aria-label="Fechar"><i class="fas fa-xmark" aria-hidden="true"></i></button></header><p class="columns-help">Arraste os itens para mudar a ordem e marque as colunas que deseja exibir. Na tabela, arrastar o cabeçalho também reordena.</p><ol class="columns-list"></ol><footer><button type="button" class="columns-reset">Restaurar padrão</button><span></span><button type="button" class="columns-apply">Aplicar</button></footer></section>`;
    document.body.append(modal);
    const list = modal.querySelector('.columns-list');
    let dragged = null;

    function populate() {
      list.replaceChildren();
      const byKey = new Map(headersFor(table).map(h => [h.dataset.columnKey, h]));
      cfg.order.forEach((key, index) => {
        const th = byKey.get(key);
        if (!th) return;
        const fixed = cfg.fixed.includes(key);
        const item = document.createElement('li');
        item.draggable = !fixed;
        item.dataset.key = key;
        if (!cfg.visible.has(key)) item.classList.add('column-hidden-item');
        const grip = document.createElement('span');
        grip.className = 'columns-grip';
        grip.setAttribute('aria-hidden', 'true');
        grip.title = 'Arraste para reordenar';
        const label = document.createElement('label');
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.checked = cfg.visible.has(key);
        check.disabled = fixed;
        check.addEventListener('change', () => {
          if (check.checked) cfg.visible.add(key); else cfg.visible.delete(key);
          item.classList.toggle('column-hidden-item', !check.checked);
        });
        const text = document.createElement('span');
        text.textContent = th.innerText.trim() || 'Selecionar';
        label.append(check, text);
        const controls = document.createElement('span');
        controls.className = 'columns-order-controls';
        [['fa-chevron-up', 'Subir', !fixed && index > cfg.fixed.length],
         ['fa-chevron-down', 'Descer', !fixed && index < cfg.order.length - 1],
        ].forEach(([glyph, name, enabled]) => {
          const move = document.createElement('button');
          move.type = 'button';
          const gi = document.createElement('i');
          gi.className = 'fas ' + glyph;
          gi.setAttribute('aria-hidden', 'true');
          move.append(gi);
          move.title = `${name} coluna`;
          move.setAttribute('aria-label', `${name} ${text.textContent}`);
          move.disabled = !enabled;
          move.addEventListener('click', () => {
            const target = index + (name === 'Subir' ? -1 : 1);
            [cfg.order[index], cfg.order[target]] = [cfg.order[target], cfg.order[index]];
            populate();
          });
          controls.append(move);
        });
        item.append(grip, label, controls);
        item.addEventListener('dragstart', event => {
          dragged = item;
          item.classList.add('dragging');
          event.dataTransfer.effectAllowed = 'move';
          try { event.dataTransfer.setData('text/plain', key); } catch {}
        });
        item.addEventListener('dragend', () => {
          item.classList.remove('dragging');
          list.querySelectorAll('.column-drop-before,.column-drop-after')
            .forEach(el => el.classList.remove('column-drop-before', 'column-drop-after'));
          dragged = null;
          cfg.order = [...list.children].map(x => x.dataset.key);
          populate();
        });
        item.addEventListener('dragover', event => {
          event.preventDefault();
          if (!dragged || dragged === item || fixed) return;
          const box = item.getBoundingClientRect();
          const after = event.clientY > box.top + box.height / 2;
          item.classList.toggle('column-drop-after', after);
          item.classList.toggle('column-drop-before', !after);
          list.insertBefore(dragged, after ? item.nextSibling : item);
        });
        item.addEventListener('dragleave', () =>
          item.classList.remove('column-drop-before', 'column-drop-after'));
        list.append(item);
      });
    }

    function close() { modal.hidden = true; button.focus(); }
    button.addEventListener('click', () => {
      populate();
      modal.hidden = false;
      modal.querySelector('.columns-close').focus();
    });
    modal.querySelector('.columns-close').addEventListener('click', close);
    modal.addEventListener('click', event => { if (event.target === modal) close(); });
    modal.querySelector('.columns-apply').addEventListener('click', () => {
      cfg.order = [...list.children].map(x => x.dataset.key);
      persist(cfg);
      apply(table);
      close();
    });
    modal.querySelector('.columns-reset').addEventListener('click', () => {
      cfg.order = [...cfg.canonical];
      cfg.visible = new Set(cfg.canonical);
      persist(cfg);
      populate();
      apply(table);
    });
    modal.addEventListener('keydown', event => {
      if (event.key === 'Escape') close();
    });
  }

  tables.forEach((table, index) => {
    headersFor(table);
    let scope = table.parentElement;
    while (scope && !scope.querySelector('.table-actions')) scope = scope.parentElement;
    const actions = scope?.querySelector('.table-actions');
    if (actions) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn-icon columns-trigger';
      button.title = 'Editar colunas';
      button.setAttribute('aria-label', 'Editar colunas da tabela');
      button.setAttribute('aria-haspopup', 'dialog');
      button.innerHTML = '<i class="fas fa-table-columns" aria-hidden="true"></i>';
      const filter = actions.querySelector('.filter-trigger');
      if (filter) filter.insertAdjacentElement('afterend', button);
      else actions.append(button);
      makeEditor(table, button);
    }
    apply(table);
    enableHeaderDrag(table);
    const observer = new MutationObserver(() => apply(table));
    table.dataset.columnsObserver = String(index);
    if (table.tBodies[0]) observer.observe(table.tBodies[0], { childList: true });
  });
})();
