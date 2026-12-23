(() => {
  const form=document.getElementById('exchangeForm');
  const message=document.getElementById('exchangeFormMessage');
  const errorBox=document.getElementById('exchangeFormError');
  const submit=form.querySelector('[type="submit"]');
  const dateField=form.elements.replacementDate,unknownDate=form.elements.dateUnknown;
  form.setAttribute('aria-busy','true');
  const params=new URLSearchParams(location.search),eventId=params.get('eventId'),preselectedSerial=params.get('serial');
  let catalog=null,editingEvent=null,formReady=false;
  const api=async(path,payload)=>{
    let response;
    try{response=await (window.PrintersShell?.fetch||fetch)(path,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{cache:'no-store'})}
    catch{throw Error('Não foi possível conectar ao serviço Printers.')}
    const result=await response.json();if(!response.ok)throw Error(result.error||'Falha ao processar solicitação.');return result;
  };
  const fail=error=>{errorBox.textContent=error.message;errorBox.hidden=false;message.textContent='';submit.disabled=true;form.setAttribute('aria-busy','false')};
  const populateConsumables=selectedKey=>{
    const printer=catalog.printers.find(item=>item.serial===form.elements.serial.value);
    const options=(printer?.consumables||[]).map(item=>new Option(`${item.name} · ${item.key}`,item.key));
    if(selectedKey&&!options.some(option=>option.value===selectedKey))options.push(new Option(selectedKey,selectedKey));
    form.elements.consumableKey.replaceChildren(...options);
    form.elements.consumableKey.disabled=!options.length;
    if(selectedKey)form.elements.consumableKey.value=selectedKey;
  };
  const updateSubmitAvailability=()=>{submit.disabled=!formReady||!form.elements.serial.value||!form.elements.consumableKey.value};
  const setUnknownDate=checked=>{unknownDate.checked=checked;dateField.disabled=checked;dateField.required=!checked;if(checked)dateField.value=''};
  const init=async()=>{
    try{
      const [catalogResult,history]=await Promise.all([api('/api/catalog'),api('/api/replacements')]);
      if(!Array.isArray(catalogResult.printers)||!Array.isArray(history.events))throw Error('O catálogo de impressoras ou o histórico de trocas está indisponível.');
      catalog=catalogResult;
      form.elements.serial.replaceChildren(...catalog.printers.map(printer=>new Option(`${printer.name||printer.serial} · ${printer.model||''}`,printer.serial)));
      if(!catalog.printers.length)throw Error('Nenhuma impressora cadastrada foi encontrada.');
      if(eventId){
        editingEvent=(history.events||[]).find(event=>event.eventId===eventId);
        if(!editingEvent||!(editingEvent.manualEntry||editingEvent.type==='replacement_registered'))throw Error('A troca manual não foi encontrada para edição.');
        document.getElementById('exchangeFormTitle').textContent='Editar troca manual';
        document.getElementById('exchangeBreadcrumb').textContent='Editar troca';
        document.getElementById('exchangeSubmitLabel').textContent='Salvar alterações';
        if(!catalog.printers.some(printer=>printer.serial===editingEvent.serial)){
          form.elements.serial.add(new Option(`${editingEvent.printerName||editingEvent.serial} · fora das impressoras ativas`,editingEvent.serial));
        }
        form.elements.serial.value=editingEvent.serial||'';
      }else{
        const now=new Date(),localDate=new Date(now.getTime()-now.getTimezoneOffset()*60000);
        dateField.value=localDate.toISOString().slice(0,10);
        // Vindo da página da impressora: já abre com ela pré-selecionada.
        if(preselectedSerial&&catalog.printers.some(printer=>printer.serial===preselectedSerial)){
          form.elements.serial.value=preselectedSerial;
        }
      }
      form.elements.serial.addEventListener('change',()=>{populateConsumables(editingEvent?.consumableKey);updateSubmitAvailability()});
      populateConsumables(editingEvent?.consumableKey);
      if(editingEvent){
        form.elements.consumableKey.value=editingEvent.consumableKey||'';
        const date=editingEvent.detectedAt&&editingEvent.dateStatus!=='unknown'?String(editingEvent.detectedAt).slice(0,10):'';
        dateField.value=date;setUnknownDate(!date);
      }
      formReady=true;message.textContent='';errorBox.hidden=true;updateSubmitAvailability();form.setAttribute('aria-busy','false');
    }catch(error){fail(error);form.querySelectorAll('input,select,button[type="submit"]').forEach(field=>field.disabled=true)}
  };
  unknownDate.addEventListener('change',()=>setUnknownDate(unknownDate.checked));
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(!formReady||submit.disabled)return;message.textContent='Registrando troca…';message.classList.remove('error');submit.disabled=true;form.setAttribute('aria-busy','true');
    const payload={serial:form.elements.serial.value,consumableKey:form.elements.consumableKey.value,replacementDate:unknownDate.checked?'':dateField.value};
    try{
      const result=editingEvent?await api('/api/replacements/manual/update',{...payload,eventId:editingEvent.eventId}):await api('/api/replacements/manual',payload);
      message.textContent=editingEvent?'Alterações salvas.':result.stockUnitsConsumed?'Troca registrada; uma unidade disponível foi baixada do estoque.':unknownDate.checked?'Troca registrada sem data; o estoque não foi alterado.':'Troca registrada.';
      setTimeout(()=>location.assign('trocas_dashboard.html'),850);
    }catch(error){message.textContent=error.message;message.classList.add('error');submit.disabled=false;form.setAttribute('aria-busy','false')}
    finally{if(formReady&&!message.classList.contains('error'))updateSubmitAvailability()}
  });
  init();
})();
