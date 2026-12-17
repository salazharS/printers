(() => {
  function normalizeRemainingLifeItems(items, getPercentage) {
    const normalized = [];
    (items || []).forEach(item => {
      const label = String(item?.label || '').trim().toLocaleLowerCase('pt-BR');
      const isLifeOnlyRow = /^(life remaining|vida útil restante|vida util restante)$/.test(label);
      if (isLifeOnlyRow && normalized.length) {
        const percentage = getPercentage(item);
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

  const api = {normalizeRemainingLifeItems};
  if (typeof window !== 'undefined') window.PrintersMaintenanceDisplay = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
