(() => {
  const form=document.getElementById('printerAddForm');
  const message=document.getElementById('printerAddMessage');
  const submit=form.querySelector('[type="submit"]');
  const params=new URLSearchParams(location.search);
  const editSerial=params.get('serial');
  const editing=Boolean(editSerial);
  // Origem validada por allowlist interna: só "list" volta para a lista;
  // qualquer outro valor retorna à página da impressora. Sem open redirect.
  const returnUrl=editing&&params.get('from')!=='list'
    ?`printer.html?serial=${encodeURIComponent(editSerial)}`
    :'printer_dashboard.html';
  let formReady=false;
  form.setAttribute('aria-busy','true');
  if(editing){
    document.title='Editar impressora · Printers';
    document.getElementById('printerFormBreadcrumb').textContent='Editar impressora';
    document.getElementById('printerFormTitle').textContent='Editar impressora';
    document.getElementById('printerFormSubtitle').textContent='Atualize os dados do equipamento; o histórico é preservado.';
    document.getElementById('printerFormBack').href=returnUrl;
    document.getElementById('printerFormCancel').href=returnUrl;
    submit.innerHTML='<i class="fas fa-floppy-disk" aria-hidden="true"></i> Salvar alterações';
    const serialInput=form.elements.serial;
    serialInput.readOnly=true;
    serialInput.title='O serial identifica o histórico e não pode ser alterado.';
    document.getElementById('serialHint').hidden=false;
    message.textContent='Carregando dados da impressora…';
  }
  const api=async(path,payload)=>{
    let response;
    try{response=await (window.PrintersShell?.fetch||fetch)(path,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{cache:'no-store'})}
    catch{throw Error('Não foi possível conectar ao serviço Printers.')}
    const result=await response.json();if(!response.ok)throw Error(result.error||'Falha ao processar solicitação.');return result;
  };
  const fail=error=>{message.textContent=error.message;message.classList.add('error')};
  const toggle=document.getElementById('poolCreateToggle'),poolField=document.getElementById('poolCreateField');
  toggle.addEventListener('click',()=>{const visible=poolField.hidden;poolField.hidden=!visible;toggle.setAttribute('aria-expanded',String(visible));toggle.innerHTML=`<i class="fas fa-${visible?'minus':'plus'}" aria-hidden="true"></i>`;if(!visible)form.elements.newPrinterPoolName.value='';else form.elements.newPrinterPoolName.focus()});
  const selectValue=(select,value,missingLabel)=>{
    if(value&&![...select.options].some(option=>option.value===value))select.append(new Option(missingLabel,value));
    select.value=value||'';
  };
  const init=async()=>{
    try{
      const [catalog,profiles]=await Promise.all([api('/api/catalog'),api('/api/printer-profiles')]);
      if(!Array.isArray(catalog.printerPools)||!Array.isArray(profiles.manufacturers))throw Error('O catálogo de impressoras ou os perfis de fabricante estão indisponíveis.');
      const poolSelect=form.elements.printerPoolId,manufacturerSelect=form.elements.manufacturer;
      poolSelect.replaceChildren(new Option('Sem pool compartilhado',''),...(catalog.printerPools||[]).map(pool=>new Option(`${pool.name} · ${(pool.printerSerials||[]).length} impressora(s)`,pool.id)));
      manufacturerSelect.replaceChildren(...(profiles.manufacturers||[]).map(profile=>new Option(profile.name,profile.id)));
      if(!profiles.manufacturers.length)throw Error('Cadastre primeiro um perfil em Configurações → Perfis de seletores.');
      if(editing){
        const printer=(catalog.printers||[]).find(item=>String(item.serial).toLowerCase()===editSerial.toLowerCase());
        if(!printer)throw Error('Impressora não encontrada no inventário ativo. Verifique o endereço ou abra a edição pela lista.');
        for(const key of ['name','shortName','ip','serial','model','location','assetTag','macAddress','baseUrl','maintenancePath'])form.elements[key].value=printer[key]??'';
        selectValue(manufacturerSelect,printer.manufacturer||'',`${printer.manufacturer} (perfil não encontrado)`);
        selectValue(poolSelect,printer.printerPoolId||'',`${printer.printerPoolName||printer.printerPoolId} (pool não encontrado)`);
        form.elements.maintenanceAuthRequired.checked=Boolean(printer.maintenanceAuthRequired);
      }
      formReady=true;submit.disabled=false;message.textContent='';message.classList.remove('error');form.setAttribute('aria-busy','false');
    }catch(error){fail(error);form.setAttribute('aria-busy','false')}
  };
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(!formReady)return;message.textContent=editing?'Salvando alterações…':'Cadastrando impressora…';message.classList.remove('error');submit.disabled=true;form.setAttribute('aria-busy','true');
    const data=Object.fromEntries(new FormData(form));data.maintenanceAuthRequired=form.elements.maintenanceAuthRequired.checked;
    try{
      const result=await api(editing?'/api/printers/update':'/api/printers',data);
      message.textContent=editing?`Dados de ${result.printer.name} atualizados.`:`Impressora ${result.printer.name} cadastrada.`;
      setTimeout(()=>location.assign(returnUrl),700);
    }catch(error){fail(error);submit.disabled=false;form.setAttribute('aria-busy','false')}
  });
  init();
})();
