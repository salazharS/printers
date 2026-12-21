(() => {
  const form=document.getElementById('printerAddForm');
  const message=document.getElementById('printerAddMessage');
  const submit=form.querySelector('[type="submit"]');
  let formReady=false;
  form.setAttribute('aria-busy','true');
  const api=async(path,payload)=>{
    let response;
    try{response=await (window.PrintersShell?.fetch||fetch)(path,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{cache:'no-store'})}
    catch{throw Error('Não foi possível conectar ao serviço Printers.')}
    const result=await response.json();if(!response.ok)throw Error(result.error||'Falha ao processar solicitação.');return result;
  };
  const fail=error=>{message.textContent=error.message;message.classList.add('error')};
  const toggle=document.getElementById('poolCreateToggle'),poolField=document.getElementById('poolCreateField');
  toggle.addEventListener('click',()=>{const visible=poolField.hidden;poolField.hidden=!visible;toggle.setAttribute('aria-expanded',String(visible));toggle.innerHTML=`<i class="fas fa-${visible?'minus':'plus'}" aria-hidden="true"></i>`;if(!visible)form.elements.newPrinterPoolName.value='';else form.elements.newPrinterPoolName.focus()});
  const init=async()=>{
    try{
      const [catalog,profiles]=await Promise.all([api('/api/catalog'),api('/api/printer-profiles')]);
      if(!Array.isArray(catalog.printerPools)||!Array.isArray(profiles.manufacturers))throw Error('O catálogo de impressoras ou os perfis de fabricante estão indisponíveis.');
      const poolSelect=form.elements.printerPoolId,manufacturerSelect=form.elements.manufacturer;
      poolSelect.replaceChildren(new Option('Sem pool compartilhado',''),...(catalog.printerPools||[]).map(pool=>new Option(`${pool.name} · ${(pool.printerSerials||[]).length} impressora(s)`,pool.id)));
      manufacturerSelect.replaceChildren(...(profiles.manufacturers||[]).map(profile=>new Option(profile.name,profile.id)));
      if(!profiles.manufacturers.length)throw Error('Cadastre primeiro um perfil em Configurações → Perfis de seletores.');
      formReady=true;submit.disabled=false;message.textContent='';message.classList.remove('error');form.setAttribute('aria-busy','false');
    }catch(error){fail(error);form.setAttribute('aria-busy','false')}
  };
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(!formReady)return;message.textContent='Cadastrando impressora…';message.classList.remove('error');submit.disabled=true;form.setAttribute('aria-busy','true');
    const data=Object.fromEntries(new FormData(form));data.maintenanceAuthRequired=form.elements.maintenanceAuthRequired.checked;
    try{const result=await api('/api/printers',data);message.textContent=`Impressora ${result.printer.name} cadastrada.`;setTimeout(()=>location.assign('printer_dashboard.html'),700)}catch(error){fail(error);submit.disabled=false;form.setAttribute('aria-busy','false')}
  });
  init();
})();
