/* Escape compartilhado (Fase 5): uma implementação para todas as
   páginas. Use PrintersEscape.html(valor) ao interpolar dado em
   innerHTML; prefira textContent quando não houver marcação. */
(() => {
  const entities = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
  const html = value => String(value ?? '').replace(/[&<>"']/g, char => entities[char]);
  window.PrintersEscape = Object.freeze({html, attr: html});
})();
