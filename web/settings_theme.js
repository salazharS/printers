(() => {
  const presets = {
    printers: {brand:'#0053a5',sidebar:'#003972',accent:'#2786c8',background:'#f8f9fa',surface:'#ffffff',text:'#24364b',muted:'#667788',border:'#dfe7ef',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},
    oceano: {brand:'#075985',sidebar:'#082f49',accent:'#0891b2',background:'#f0f9ff',surface:'#ffffff',text:'#163247',muted:'#567184',border:'#cfe4ef',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},
    grafite: {brand:'#374151',sidebar:'#111827',accent:'#64748b',background:'#f3f4f6',surface:'#ffffff',text:'#1f2937',muted:'#6b7280',border:'#d1d5db',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},
    floresta: {brand:'#166534',sidebar:'#14532d',accent:'#16a34a',background:'#f0fdf4',surface:'#ffffff',text:'#1f3b2d',muted:'#5f7669',border:'#d1e7d7',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},

    roxo: {brand:'#6b21a8', sidebar:'#3b0764', accent:'#7e22ce', background:'#faf5ff', surface:'#ffffff', text:'#2e1065', muted:'#6b5b7d', border:'#e9d5ff', success:'#16845b', warning:'#f39c12', danger:'#c43d3d'},
    amarelo: {brand:'#8a6d00', sidebar:'#594700', accent:'#8a6d00', background:'#fffdf2', surface:'#ffffff', text:'#3d3518', muted:'#746c48', border:'#eadfae', success:'#16845b', warning:'#f39c12', danger:'#c43d3d'},
    laranja: {brand:'#b93800', sidebar:'#6f2200', accent:'#b93800', background:'#fff7ed', surface:'#ffffff', text:'#431407', muted:'#8c5a3c', border:'#fed7aa', success:'#16845b', warning:'#f39c12', danger:'#c43d3d'},
  };
  const $ = id => document.getElementById(id);
  const presetInput = $('themePreset');
  const colorInputs = [...document.querySelectorAll('[data-color]')];
  const feedback = $('themeFeedback');
  const form = $('themeForm');
  const preview = $('themePreview');

  function currentColors() {
    return Object.fromEntries(colorInputs.map(input => [input.dataset.color, input.value.toLowerCase()]));
  }
  function paintPreview(colors = currentColors()) {
    for (const [key, value] of Object.entries(colors)) preview.style.setProperty(`--preview-${key}`, value);
  }
  function applyThemeColors(colors) {
    for (const [key, value] of Object.entries(colors || {})) {
      document.documentElement.style.setProperty(`--theme-${key}`, value);
    }
  }
  function refreshThemeStylesheet() {
    let stylesheet = document.querySelector('link[data-printers-theme]');
    if (!stylesheet) {
      stylesheet = document.createElement('link');
      stylesheet.rel = 'stylesheet';
      stylesheet.dataset.printersTheme = 'true';
      document.head.append(stylesheet);
    }
    const url = new URL('/api/theme.css', location.origin);
    url.searchParams.set('atualizado', String(Date.now()));
    stylesheet.href = url.href;
  }
  function applyPalette(name) {
    const palette = presets[name];
    if (!palette) return;
    for (const input of colorInputs) input.value = palette[input.dataset.color];
    paintPreview(palette);
  }
  function setFeedback(message, kind = '') {
    feedback.textContent = message;
    feedback.className = `theme-status${kind ? ` is-${kind}` : ''}`;
  }
  presetInput.addEventListener('change', () => {
    if (presetInput.value === 'custom') return;
    applyPalette(presetInput.value);
    setFeedback('Modelo selecionado. Salve para aplicar a todos os usuários.');
  });
  colorInputs.forEach(input => input.addEventListener('input', () => {
    presetInput.value = 'custom';
    paintPreview();
    setFeedback('Cor alterada. Salve para aplicar a todos os usuários.');
  }));

  async function loadTheme() {
    try {
      const response = await fetch('/api/settings/theme', {cache: 'no-store'});
      if (!response.ok) throw new Error(response.status === 403 ? 'A identidade visual está disponível somente para Administradores.' : 'Não foi possível carregar as cores.');
      const data = await response.json();
      presetInput.value = data.preset;
      for (const input of colorInputs) {
        const color = data.colors?.[input.dataset.color];
        if (color) input.value = color;
      }
      paintPreview(data.colors);
      applyThemeColors(data.colors);
      presetInput.disabled = false;
      colorInputs.forEach(input => { input.disabled = false; });
      $('saveTheme').disabled = false;
    } catch (error) {
      presetInput.disabled = true;
      colorInputs.forEach(input => { input.disabled = true; });
      setFeedback(error.message, 'error');
    }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    $('saveTheme').disabled = true;
    setFeedback('Salvando identidade visual…');
    try {
      const response = await fetch('/api/settings/theme', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({preset: presetInput.value, colors: currentColors()}),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Não foi possível salvar as cores.');
      presetInput.value = result.theme.preset;
      for (const input of colorInputs) input.value = result.theme.colors[input.dataset.color];
      paintPreview(result.theme.colors);
      applyThemeColors(result.theme.colors);
      refreshThemeStylesheet();
      setFeedback('Identidade visual salva e aplicada imediatamente nesta página.', 'success');
    } catch (error) {
      setFeedback(error.message, 'error');
    } finally {
      $('saveTheme').disabled = false;
    }
  });
  loadTheme();
})();
