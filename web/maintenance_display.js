(() => {
  /* Apresentação compartilhada de manutenção (tabela e página da
     impressora): tradução de rótulos do equipamento, percentual, cor
     do consumível, texto de status e abertura da página do equipamento.
     Regra/derivação mora no backend; aqui é só exibição. */
  function translateMaintenanceText(value) {
      let text = String(value ?? '').replace(/\u00a0/g, ' ').trim();
      const exact = {
          'Node Information': 'Informações do equipamento', 'Remaining Life': 'Vida útil dos consumíveis',
          'Total Pages Printed': 'Total de páginas impressas', 'Total Pages Scanned': 'Total de páginas digitalizadas',
          'Replace Count': 'Contagem de substituições', 'Error History': 'Histórico de erros',
          'Model Name': 'Modelo', 'Serial no.': 'Número de série', 'Main Firmware Version': 'Firmware principal',
          'Sub1 Firmware Version': 'Firmware secundário', 'Memory Size': 'Memória', 'Page Counter': 'Contador de páginas',
          'Average Coverage****': 'Cobertura média', 'Drum Unit': 'Unidade de tambor/Cilindro', 'Fuser Unit': 'Unidade do fusor',
          'Laser Unit': 'Unidade laser', 'Transfer Belt Unit': 'Correia de transferência',
          'Transfer Unit': 'Unidade de transferência', 'Belt Unit': 'Correia de transferência', 'Paper Feeding Kit MP': 'Kit de alimentação de papel MF',
          'Paper Feeding Kit MF': 'Kit de alimentação de papel MF', 'Paper Feeding Kit 1': 'Kit de alimentação de papel 1',
          'Toner': 'Toner', 'Total Paper Jams': 'Total de encravamentos de papel', 'Jam Tray 1': 'Encravamento na gaveta 1',
          'Jam Inside': 'Encravamento interno', 'Jam Rear': 'Encravamento traseiro', 'Jam 2-sided': 'Encravamento frente e verso',
          'Total Paper Jams (ADF)***': 'Total de encravamentos no ADF', 'Total Paper Jams (ADF 1-sided)***': 'Total de encravamentos no ADF (um lado)',
          'Total Paper Jams (ADF 2-sided)***': 'Total de encravamentos no ADF (frente e verso)', 'Scan Page Count': 'Total de páginas digitalizadas',
          'ADF': 'Alimentador automático (ADF)', 'ADF***': 'Alimentador automático (ADF)', 'Flatbed': 'Scanner de mesa', 'Total': 'Total', 'Copy': 'Cópias',
          'Print': 'Impressões', 'Others': 'Outros', '2-sided Print': 'Impressão frente e verso',
          'Page(s)': 'página(s)', 'Page': 'Página', '(% of Life Remaining)': 'Vida útil restante',
          'A4/Letter': 'A4/Carta', 'Legal/Folio': 'Ofício/Fólio', 'B5/Executive': 'B5/Executivo',
          'Plain/Thin/Recycled': 'Comum/Fino/Reciclado', 'Thick/Thicker/Bond': 'Espesso/Mais espesso/Sulfite',
          'Envelopes/Env. Thick/Env. Thin': 'Envelopes (espessos ou finos)', 'Label': 'Etiqueta',
          'Black': 'Preto', 'Date': 'Data', 'Error': 'Erro',
      'Code': 'Código', 'Description': 'Descrição', 'Time': 'Hora', 'Cyan': 'Ciano', 'Magenta': 'Magenta', 'Yellow': 'Amarelo', 'Hagaki': 'Cartão Hagaki',
          'Colored Paper': 'Papel colorido', 'Letterhead': 'Papel timbrado', 'Jam MP Tray': 'Encravamento na bandeja multifuncional',
          'ADF(1-sided)': 'ADF (um lado)', 'ADF(2-sided)': 'ADF (frente e verso)',
          'Total Paper Jams (ADF 1-sided)': 'Total de encravamentos no ADF (um lado)',
          'Total Paper Jams (ADF 2-sided)': 'Total de encravamentos no ADF (frente e verso)'
      };
      const clean = text.replace(/[＊*]+$/g, '').trim();
      if (exact[clean]) return exact[clean];
      let translated = clean;
      const patterns = [
          [/^Paper Feeding Kit MP$/i, 'Kit de alimentação de papel MF'],
          [/^Paper Feeding Kit 1$/i, 'Kit de alimentação de papel 1'],
          [/^Drum Unit$/i, 'Unidade de tambor/Cilindro'], [/^Fuser Unit$/i, 'Unidade do fusor'], [/^Laser Unit$/i, 'Unidade laser'],
          [/^Page Counter$/i, 'Contador de páginas'], [/^Average Coverage/i, 'Cobertura média'],
          [/^Jam Tray (\d+)$/i, 'Encravamento na gaveta $1'],
          [/^Jam Inside$/i, 'Encravamento interno'], [/^Jam Rear$/i, 'Encravamento traseiro'], [/^Jam 2-sided$/i, 'Encravamento frente e verso'],
          [/^Page\s*:\s*/i, 'Página: '], [/\bPage\(s\)/gi, 'página(s)'], [/\bMB\b/g, 'MB'],
          [/^Paper Feeding Kit (MP|MF)$/i, 'Kit de alimentação de papel MF'], [/^Paper Feeding Kit (\d+)$/i, 'Kit de alimentação de papel $1'],
          [/^Toner\s+Black$/i, 'Toner preto'], [/^Toner\s+Cyan$/i, 'Toner ciano'], [/^Toner\s+Magenta$/i, 'Toner magenta'], [/^Toner\s+Yellow$/i, 'Toner amarelo'],
          [/^Total Paper Jams \(ADF 1-sided\)/i, 'Total de encravamentos no ADF (um lado)'],
          [/^Total Paper Jams \(ADF 2-sided\)/i, 'Total de encravamentos no ADF (frente e verso)'],
          [/^Total Paper Jams \(ADF\)/i, 'Total de encravamentos no ADF'],
          [/^Total Paper Jams/i, 'Total de encravamentos de papel']
      ];
      patterns.forEach(([pattern, replacement]) => { translated = translated.replace(pattern, replacement); });
      return translated;
  }

  function getItemPercentage(item) {
    const direct = Number(item?.percentage);
    if (Number.isFinite(direct) && item?.percentage !== null && item?.percentage !== '') return Math.max(0, Math.min(100, direct));
    const match = String(item?.value ?? '').match(/(-?\d+(?:[.,]\d+)?)\s*%/);
    return match ? Math.max(0, Math.min(100, Number(match[1].replace(',', '.')))) : null;
  }

  function consumableColor(item) {
    const type = String(item?.type || '').toLowerCase();
    const color = String(item?.color || '').toLowerCase();
    if (type === 'toner') {
      if (color === 'cyan' || color === 'ciano') return '#1597c9';
      if (color === 'magenta') return '#c93a8a';
      if (color === 'yellow' || color === 'amarelo') return '#d9a400';
      return 'var(--toner-meter,#202124)';
    }
    if (type === 'drum') return '#2878b5';
    if (type === 'fusor') return '#e67e22';
    const value = String(item?.name || item?.label || item || '').toLowerCase();
    if (/toner|cartucho/.test(value)) return 'var(--toner-meter,#202124)';
    if (/drum|tambor|cilindro/.test(value)) return '#2878b5';
    if (/fuser|fusor/.test(value)) return '#e67e22';
    if (/laser|l[aá]ser/.test(value)) return '#8e44ad';
    if (/paper feeding.*(mp|mf)|alimenta.*(mp|mf)/.test(value)) return '#008f87';
    if (/paper feeding|alimenta/.test(value)) return '#4c9f70';
    if (type === 'kit') return '#4c9f70';
    return '#58738b';
  }

  function consumableName(item, tonerCount) {
    // Nome de exibição do consumível: toner da home vem só pela cor
    // ("Black"); na lista de vida útil ele é "Toner" (preto ganha o
    // sobrenome só quando há outros toners, ex. colorida).
    const name = translateMaintenanceText(item?.name || item?.label || 'Consumível');
    if (String(item?.type || '').toLowerCase() !== 'toner') return name;
    const color = String(item?.color || '').toLowerCase();
    const colorName = {black: 'preto', preto: 'preto', cyan: 'ciano', ciano: 'ciano',
      magenta: 'magenta', yellow: 'amarelo', amarelo: 'amarelo'}[color];
    if (/^toner\b/i.test(name)) {
      return colorName && colorName !== 'preto' && !name.toLowerCase().includes(colorName)
        ? `Toner ${colorName}` : name;
    }
    if (colorName === 'preto') return tonerCount > 1 ? 'Toner preto' : 'Toner';
    return colorName ? `Toner ${colorName}` : name;
  }

  function statusText(status) {
    switch (status) {
      case 'online': return 'Saudável';
      case 'alerta': return 'Alerta';
      case 'critico': return 'Crítico';
      case 'error': return 'Erro';
      case 'offline': return 'Offline';
      default: return status;
    }
  }

  function openPrinterPage(ip, baseUrl, onError) {
    // Valida antes de abrir: só http/https com host; nada de
    // esquema arbitrário vindo do cadastro (javascript:, data:).
    let target = null;
    try {
      if (baseUrl) {
        target = new URL(baseUrl);
      } else if (ip && /^[A-Za-z0-9.-]+$/.test(String(ip).trim())) {
        target = new URL(`//${String(ip).trim()}`, location.href);
        target.protocol = 'http:';
      }
    } catch { target = null; }
    if (!target || !['http:', 'https:'].includes(target.protocol) || !target.hostname) {
      if (onError) onError('O endereço cadastrado da impressora não é uma URL http/https válida.');
      return false;
    }
    window.open(target.href, '_blank', 'noopener');
    return true;
  }

  function normalizeRemainingLifeItems(items, getPercentage) {
    const percentageOf = getPercentage || getItemPercentage;
    const normalized = [];
    (items || []).forEach(item => {
      const label = String(item?.label || '').trim().toLocaleLowerCase('pt-BR');
      const isLifeOnlyRow = /^(life remaining|vida útil restante|vida util restante)$/.test(label);
      if (isLifeOnlyRow && normalized.length) {
        const percentage = percentageOf(item);
        if (percentage !== null) {
          normalized[normalized.length - 1].percentage = percentage;
          normalized[normalized.length - 1].lifeRemainingText = item.value || `${percentage}%`;
          return;
        }
      }
      normalized.push({...item});
    });
    return normalized;
  }

  const api = {normalizeRemainingLifeItems, translateMaintenanceText,
    getItemPercentage, consumableColor, consumableName, statusText,
    openPrinterPage};
  if (typeof window !== 'undefined') window.PrintersMaintenanceDisplay = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
