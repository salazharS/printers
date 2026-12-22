(() => {
  const presets = {
    printers: {brand:'#0053a5',sidebar:'#003972',accent:'#1767a8',background:'#f8f9fa',surface:'#ffffff',text:'#24364b',muted:'#5b6b7c',border:'#dfe7ef',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},
    oceano: {brand:'#075985',sidebar:'#082f49',accent:'#0e7490',background:'#f0f9ff',surface:'#ffffff',text:'#163247',muted:'#567184',border:'#cfe4ef',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},
    grafite: {brand:'#374151',sidebar:'#111827',accent:'#5b6b7c',background:'#f3f4f6',surface:'#ffffff',text:'#1f2937',muted:'#5b6b7c',border:'#d1d5db',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},
    floresta: {brand:'#166534',sidebar:'#14532d',accent:'#15803d',background:'#f0fdf4',surface:'#ffffff',text:'#1f3b2d',muted:'#5f7669',border:'#d1e7d7',success:'#16845b',warning:'#f39c12',danger:'#c43d3d'},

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
  const scopeInputs = [...document.querySelectorAll('input[name="themeScope"]')];
  const scopeState = $('themeScopeState');
  const clearButton = $('clearPersonalTheme');
  const contrastWarning = $('themeContrastWarning');
  let role = 'viewer';
  let globalTheme = null;
  let personalTheme = null;
  const selectedScope = () => scopeInputs.find(input => input.checked)?.value || 'personal';
  const modeInputs = [...document.querySelectorAll('input[name="themeMode"]')];
  const selectedMode = () => modeInputs.find(input => input.checked)?.value || 'system';
  const setMode = mode => modeInputs.forEach(input => { input.checked = input.value === (mode || 'system'); });

  // Pares críticos só para aviso informativo: contraste baixo não bloqueia salvar.
  const contrastPairs = [
    ['text', 'background', 'Texto principal × fundo da página'],
    ['text', 'surface', 'Texto principal × cartões e painéis'],
    ['muted', 'background', 'Texto secundário × fundo da página'],
    ['muted', 'surface', 'Texto secundário × cartões e painéis'],
    ['accent', 'background', 'Destaque e ações × fundo da página'],
    ['accent', 'surface', 'Destaque e ações × cartões e painéis'],
    ['#ffffff', 'brand', 'Texto do cabeçalho × cabeçalho principal'],
    ['#ffffff', 'sidebar', 'Texto do menu × navegação lateral'],
    ['#ffffff', 'accent', 'Texto do botão principal × destaque e ações'],
  ];
  function luminance(hex) {
    const channels = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map(c => c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  }
  function darkPalette(colors) {
    const palette = {...colors, background: '#0f1720', surface: '#16222e', text: '#e6eef6',
      muted: '#a8bdd1', border: '#2b3d4f'};
    // Sem ajuste de tom: a cor vale como foi escolhida.
    return palette;
  }
  function contrastErrors(colors) {
    // Sistema valida claro e escuro, igual ao servidor.
    const mode = selectedMode();
    const variants = [];
    if (mode === 'light' || mode === 'system') variants.push([colors, '']);
    if (mode === 'dark' || mode === 'system') variants.push([darkPalette(colors), ' (modo escuro)']);
    const errors = [];
    for (const [palette, suffix] of variants) {
      for (const [fgKey, bgKey, label] of contrastPairs) {
        let fg = fgKey.startsWith('#') ? fgKey : palette[fgKey];
        const bg = bgKey.startsWith('#') ? bgKey : palette[bgKey];
        if (suffix && fgKey === '#ffffff' && bgKey === 'accent') fg = '#0f1720';
        if (!fg || !bg) continue;
        const [lighter, darker] = [luminance(fg), luminance(bg)].sort((a, b) => b - a);
        const ratio = (lighter + 0.05) / (darker + 0.05);
        if (ratio < 4.5) errors.push(`${label}${suffix}: contraste ${ratio.toFixed(2).replace('.', ',')}:1, abaixo do mínimo de 4,5:1.`);
      }
    }
    return errors;
  }
  function refreshContrast() {
    const errors = contrastErrors(currentColors());
    contrastWarning.hidden = errors.length === 0;
    contrastWarning.textContent = errors.length
      ? 'Talvez você não consiga ler os textos dependendo da cor do fundo.'
      : '';
    $('saveTheme').disabled = false;
    return errors;
  }
  function describeScope() {
    const editing = selectedScope() === 'global' ? 'para todos (tema global)' : 'só para você (tema pessoal)';
    scopeState.textContent = `Editando: ${editing}. ` + (personalTheme
      ? 'Você tem um tema pessoal salvo, que tem precedência sobre o global para o seu usuário.'
      : 'Você não tem tema pessoal; vale o tema global.');
    clearButton.hidden = !personalTheme;
  }
  function showTheme(theme) {
    presetInput.value = theme.preset;
    setMode(theme.mode);
    for (const input of colorInputs) {
      const color = theme.colors?.[input.dataset.color];
      if (color) input.value = color;
    }
    paintPreview(theme.colors);
    refreshContrast();
  }

  function currentColors() {
    return Object.fromEntries(colorInputs.map(input => [input.dataset.color, input.value.toLowerCase()]));
  }
  function effectiveDark() {
    const mode = selectedMode();
    return mode === 'dark' || (mode === 'system'
      && window.matchMedia('(prefers-color-scheme: dark)').matches);
  }
  function paintPreview(colors = currentColors()) {
    // A prévia reflete o modo EFETIVO em edição (claro/escuro/sistema),
    // não as cores claras cruas: em Escuro o painel de exemplo escurece.
    const dark = effectiveDark();
    const palette = dark ? darkPalette(colors) : colors;
    for (const [key, value] of Object.entries(palette)) preview.style.setProperty(`--preview-${key}`, value);
    preview.style.setProperty('--preview-button-text', dark ? '#0f1720' : '#ffffff');
    preview.dataset.mode = dark ? 'dark' : 'light';
  }
  function applyThemeColors(theme) {
    // Aplica a paleta EFETIVA (claro/escuro conforme o modo), nunca as cores
    // claras cruas: em modo escuro a página não pode clarear ao abrir.
    const colors = theme?.colors || theme || {};
    const mode = theme?.mode || 'system';
    const dark = mode === 'dark' || (mode === 'system'
      && window.matchMedia('(prefers-color-scheme: dark)').matches);
    const palette = dark ? darkPalette(colors) : colors;
    for (const [key, value] of Object.entries(palette)) {
      document.documentElement.style.setProperty(`--theme-${key}`, value);
    }
    appliedTheme = theme?.colors ? theme : {mode, colors};
  }
  let appliedTheme = null;
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => {
    if (appliedTheme?.mode === 'system') applyThemeColors(appliedTheme);
    if (selectedMode() === 'system') paintPreview();
  });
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
    refreshContrast(); setFeedback(selectedScope() === 'global' ? 'Modelo selecionado. Salve para aplicar para todos.' : 'Modelo selecionado. Salve para aplicar só para você.');
  });
  colorInputs.forEach(input => input.addEventListener('input', () => {
    presetInput.value = 'custom';
    paintPreview();
    refreshContrast();
    setFeedback(selectedScope() === 'global' ? 'Cor alterada. Salve para aplicar para todos.' : 'Cor alterada. Salve para aplicar só para você.');
  }));

  async function loadTheme() {
    try {
      const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/theme', {cache: 'no-store'});
      if (!response.ok) throw new Error('Não foi possível carregar as cores.');
      const data = await response.json();
      role = data.role || 'viewer';
      globalTheme = data.global;
      personalTheme = data.personal;
      const globalInput = $('scopeGlobal');
      if (role !== 'admin') {
        globalInput.disabled = true;
        $('scopeGlobalOption').classList.add('is-disabled');
        $('scopeGlobalOption').title = 'Somente Administradores podem alterar para todos.';
      }
      // Admin começa no global; demais perfis, no pessoal. Quem já tem tema
      // pessoal começa editando o próprio.
      const initialScope = personalTheme || role !== 'admin' ? 'personal' : 'global';
      scopeInputs.forEach(input => { input.checked = input.value === initialScope; });
      showTheme(initialScope === 'personal' ? (personalTheme || globalTheme) : globalTheme);
      applyThemeColors({mode: (personalTheme || globalTheme)?.mode, colors: data.colors});
      presetInput.disabled = false;
      colorInputs.forEach(input => { input.disabled = false; });
      describeScope();
      refreshContrast();
    } catch (error) {
      presetInput.disabled = true;
      colorInputs.forEach(input => { input.disabled = true; });
      setFeedback(error.message, 'error');
    }
  }
  modeInputs.forEach(input => input.addEventListener('change', () => {
    paintPreview();
    refreshContrast();
    setFeedback({light: 'Modo Claro selecionado. Salve para aplicar.',
      dark: 'Modo Escuro selecionado. Salve para aplicar.',
      system: 'Modo Sistema selecionado: segue o aparelho. Salve para aplicar.'}[selectedMode()]);
  }));
  scopeInputs.forEach(input => input.addEventListener('change', () => {
    showTheme(selectedScope() === 'personal' ? (personalTheme || globalTheme) : globalTheme);
    describeScope();
    setFeedback(selectedScope() === 'global'
      ? 'Editando o tema global (para todos).'
      : 'Editando o seu tema pessoal (só para você).');
  }));
  clearButton.addEventListener('click', async () => {
    clearButton.disabled = true;
    try {
      const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/theme', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({scope: 'personal', clear: true}),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Não foi possível limpar o tema pessoal.');
      personalTheme = null;
      globalTheme = result.global;
      scopeInputs.forEach(input => { input.checked = input.value === (role === 'admin' ? 'global' : 'personal'); });
      showTheme(globalTheme);
      applyThemeColors(result.global);
      refreshThemeStylesheet();
      describeScope();
      setFeedback('Tema pessoal limpo. Voltou a valer o padrão global para você.', 'success');
    } catch (error) {
      setFeedback(error.message, 'error');
    } finally {
      clearButton.disabled = false;
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    $('saveTheme').disabled = true;
    setFeedback('Salvando identidade visual…');
    try {
      const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/theme', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({scope: selectedScope(), mode: selectedMode(), preset: presetInput.value, colors: currentColors()}),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Não foi possível salvar as cores.');
      globalTheme = result.global;
      personalTheme = result.personal;
      showTheme(result.theme);
      // O que vale para mim: meu tema pessoal, se existir; senão, o global.
      applyThemeColors(personalTheme || globalTheme);
      refreshThemeStylesheet();
      describeScope();
      setFeedback(result.scope === 'global'
        ? 'Tema global salvo para todos.' + (personalTheme ? ' Seu tema pessoal continua valendo para você.' : '')
        : 'Tema pessoal salvo só para você.', 'success');
    } catch (error) {
      setFeedback(error.message, 'error');
    } finally {
      $('saveTheme').disabled = false;
    }
  });
  loadTheme();
})();
