(() => {
  const form=document.getElementById('consumableAddForm');
  const message=document.getElementById('consumableAddMessage');
  const submit=form.querySelector('[type="submit"]');
  const availability=document.getElementById('consumableAvailability');
  form.setAttribute('aria-busy','true');
  const api=async(path,payload)=>{
    let response;
    try{response=await (window.PrintersShell?.fetch||fetch)(path,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{cache:'no-store'})}
    catch{throw Error('Não foi possível conectar ao serviço Printers.')}
    const result=await response.json();if(!response.ok)throw Error(result.error||'Falha ao processar solicitação.');return result;
  };
  const fail=error=>{message.textContent=error.message;message.classList.add('error')};
  let catalog=null,formReady=false;
  const refreshScopes=()=>{
    const printer=catalog.printers.find(item=>item.serial===form.elements.printerSerial.value);
    const key=form.elements.consumableKey.value;
    const supports=item=>(item.consumables||[]).some(consumable=>consumable.key===key);
    const pools=(catalog.printerPools||[]).map(pool=>({...pool,members:catalog.printers.filter(item=>(pool.printerSerials||[]).includes(item.serial)&&supports(item))})).filter(pool=>pool.members.length);
    const select=form.elements.stockScope;
    select.replaceChildren(...pools.map(pool=>new Option(`Pool compartilhado · ${pool.name} (${pool.members.length} impressora(s))`,`pool:${pool.id}`)),...catalog.printers.filter(supports).map(item=>new Option(`Impressora específica · ${item.name}`,`printer:${item.serial}`)));
    const defaultScope=printer?.printerPoolId&&pools.some(pool=>pool.id===printer.printerPoolId)?`pool:${printer.printerPoolId}`:printer&&supports(printer)?`printer:${printer.serial}`:'';
    if(defaultScope)select.value=defaultScope;
    select.disabled=!select.options.length;
  };
  const updateConsumables=()=>{
    const printer=catalog.printers.find(item=>item.serial===form.elements.printerSerial.value);
    const select=form.elements.consumableKey;
    select.replaceChildren(...(printer?.consumables||[]).map(item=>new Option(`${item.name} · ${item.key}`,item.key)));
    select.disabled=!printer?.consumables?.length;
    availability.hidden=Boolean(printer?.consumables?.length);
    availability.textContent=printer?'Esta impressora não possui consumíveis monitorados no catálogo. Escolha outra impressora para cadastrar uma compra.':'Selecione uma impressora para consultar os consumíveis monitorados.';
    submit.disabled=!formReady||select.disabled;
    refreshScopes();
  };
  const init=async()=>{
    try{
      catalog=await api('/api/catalog');
      if(!Array.isArray(catalog.printers)||!Array.isArray(catalog.printerPools))throw Error('O catálogo de impressoras e estoque está indisponível.');
      if(!catalog.printers.length)throw Error('Nenhuma impressora cadastrada foi encontrada.');
      form.elements.printerSerial.replaceChildren(...catalog.printers.map(printer=>new Option(`${printer.name} · ${printer.model||''}`,printer.serial)));
      form.elements.printerSerial.addEventListener('change',updateConsumables);
      form.elements.consumableKey.addEventListener('change',refreshScopes);
      updateConsumables();
      formReady=true;submit.disabled=form.elements.consumableKey.disabled;message.textContent='';message.classList.remove('error');form.setAttribute('aria-busy','false');
    }catch(error){fail(error);form.setAttribute('aria-busy','false')}
  };
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(!formReady)return;message.textContent='Registrando compra…';message.classList.remove('error');submit.disabled=true;form.setAttribute('aria-busy','true');
    const payload=Object.fromEntries(new FormData(form));
    try{const result=await api('/api/consumables',payload);message.textContent=`${result.added} unidade(s) de ${result.consumable} cadastrada(s) em ${result.targetPrinterPoolName||result.targetPrinterSerial||'estoque compartilhado'}.`;setTimeout(()=>location.assign('toner_dashboard.html'),850)}catch(error){fail(error);submit.disabled=false;form.setAttribute('aria-busy','false')}
  });
  init();
})();
