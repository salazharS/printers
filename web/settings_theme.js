(() => {
  const presets = {
    printers: {brand:'#0053a5',sidebar:'#003972',accent:'#2786c8',background:'#f8f9fa',surface:'#ffffff',text:'#24364b',muted:'#667788',border:'#dfe7ef',success:'#16845b',warning:'#b7791f',danger:'#c43d3d'},
    oceano: {brand:'#075985',sidebar:'#082f49',accent:'#0891b2',background:'#f0f9ff',surface:'#ffffff',text:'#163247',muted:'#567184',border:'#cfe4ef',success:'#15803d',warning:'#b45309',danger:'#be123c'},
    grafite: {brand:'#374151',sidebar:'#111827',accent:'#64748b',background:'#f3f4f6',surface:'#ffffff',text:'#1f2937',muted:'#6b7280',border:'#d1d5db',success:'#15803d',warning:'#a16207',danger:'#b91c1c'},
    floresta: {brand:'#166534',sidebar:'#14532d',accent:'#16a34a',background:'#f0fdf4',surface:'#ffffff',text:'#1f3b2d',muted:'#5f7669',border:'#d1e7d7',success:'#15803d',warning:'#a16207',danger:'#b91c1c'},
  };
  const $ = id => document.getElementById(id);
  const presetInput = $('themePreset');
  const colorInputs = [...document.querySelectorAll('[data-color]')];
  const status = $('themeLoadStatus');
  const feedback = $('themeFeedback');
  const form = $('themeForm');
  const preview = $('themePreview');

  function currentColors() {
    return Object.fromEntries(colorInputs.map(input => [input.dataset.color, input.value.toLowerCase()]));
  }
  function paintPreview(colors = currentColors()) {
    for (const [key, value] of Object.entries(colors)) preview.style.setProperty(`--preview-${key}`, value);
  }
  function applyPalette(name) {
    const palette = presets[name];
    if (!palette) return;
    for (const input of colorInputs) input.value = palette[input.dataset.color];
    paintPreview(palette);
  }
  function setStatus(message, kind = '') {
    status.textContent = message;
    status.className = `settings-status${kind ? ` is-${kind}` : ''}`;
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
      presetInput.disabled = false;
      colorInputs.forEach(input => { input.disabled = false; });
      $('saveTheme').disabled = false;
      setStatus('Cores carregadas', 'ok');
    } catch (error) {
      presetInput.disabled = true;
      colorInputs.forEach(input => { input.disabled = true; });
      setStatus('Acesso indisponível', 'warn');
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
      const stylesheet = document.querySelector('link[data-printers-theme]');
      if (stylesheet) {
        const url = new URL('/api/theme.css', location.origin);
        url.searchParams.set('atualizado', String(Date.now()));
        await new Promise(resolve => {
          stylesheet.addEventListener('load', resolve, {once: true});
          stylesheet.addEventListener('error', resolve, {once: true});
          stylesheet.href = url.href;
          setTimeout(resolve, 2500);
        });
      }
      setFeedback('Identidade visual salva e aplicada a todos os usuários.', 'success');
      setStatus('Cores aplicadas', 'ok');
    } catch (error) {
      setFeedback(error.message, 'error');
    } finally {
      $('saveTheme').disabled = false;
    }
  });
  loadTheme();
})();
