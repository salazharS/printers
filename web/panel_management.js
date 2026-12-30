(() => {
  const $ = selector => document.querySelector(selector);
  const api = async (path, body) => {
    let response;
    try {
      response = await PrintersShell.fetch(path, body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {cache:'no-store'});
    } catch {
      throw Error(location.protocol === 'file:'
        ? 'Abra o painel pelo serviço Printers (porta 8964). O arquivo HTML aberto diretamente não consegue acessar a API.'
        : 'Não foi possível conectar ao serviço Printers. Verifique se o serviço printers está iniciado e tente novamente.');
    }
    const result = await response.json();
    if (!response.ok) throw Error(result.error || 'Falha ao processar solicitação');
    return result;
  };
  const button=(id,icon,label)=>`<button class="btn btn-primary" type="button" id="${id}"><i class="fas ${icon}" aria-hidden="true"></i> ${label}</button>`;
  const createModal=(id,title,body)=>{const m=document.createElement('div');m.id=id;m.className='modal';m.setAttribute('aria-hidden','true');m.innerHTML=`<section class="modal-content" role="dialog" aria-modal="true" aria-labelledby="${id}Title"><header class="modal-header"><h2 class="modal-title" id="${id}Title">${title}</h2><button class="close" type="button" aria-label="Fechar">&times;</button></header><div class="modal-body">${body}</div></section>`;document.body.append(m);m.addEventListener('submit',event=>{const form=event.target.closest('form');if(!form)return;form.setAttribute('aria-busy','true');const status=form.querySelector('[role=status]');if(status)status.textContent='Salvando…'});const close=()=>{m.style.display='none';m.setAttribute('aria-hidden','true')};m.querySelector('.close').onclick=close;m.onclick=e=>{if(e.target===m)close()};return {m,open:()=>{m.style.display='block';m.setAttribute('aria-hidden','false');m.querySelector('input,select,button')?.focus()},close};};
  const alertMsg=(form,message)=>{form.setAttribute('aria-busy','false');form.querySelector('[role=status]').textContent=message};
  const showManagementError=(message)=>{let notice=document.getElementById('managementError');if(!notice){notice=document.createElement('div');notice.id='managementError';notice.className='management-error';notice.setAttribute('role','alert');notice.setAttribute('aria-live','polite');document.querySelector('.page-heading')?.after(notice)}notice.textContent=message};
  const esc=window.PrintersEscape.html;
  const printerDetailPage=document.body.classList.contains('printer-detail');
  if((document.body.classList.contains('printer-dashboard')||printerDetailPage) && !document.body.classList.contains('toner-dashboard')){
    if(!printerDetailPage){const row=document.createElement('div');row.className='button-row';row.innerHTML=button('openAddPrinter','fa-plus','Adicionar impressora');document.querySelector('.page-heading').append(row);}
    const remove=createModal('printerRemoveModal','Remover impressora',`
      <form class="manage-form">
        <p class="remove-printer-name"></p>
        <fieldset class="remove-mode">
          <legend>Como remover?</legend>
          <label class="check-field remove-option">
            <input type="radio" name="removeMode" value="soft" checked>
            <span><strong>Remover da frota</strong><br>
            Sai das telas e da coleta; o histórico é preservado e ela pode voltar ao ser recadastrada.</span>
          </label>
          <label class="check-field remove-option remove-option-danger">
            <input type="radio" name="removeMode" value="permanent">
            <span><strong>Excluir definitivamente</strong><br>
            Apaga a impressora e todos os dados dela (leituras, contador, trocas). Compras de estoque são mantidas, só perdem o vínculo. <strong>Irreversível, sem recuperação.</strong> Só Administrador. Faça um backup antes em Configurações → Backup.</span>
          </label>
        </fieldset>
        <label class="form-field remove-confirm-field" hidden>Digite o número de série para confirmar a exclusão definitiva
          <input name="confirmSerial" autocomplete="off" placeholder="Número de série">
        </label>
        <label class="check-field"><input type="checkbox" name="confirmRemove" required> Confirmo a remoção da impressora</label>
        <div class="form-actions"><button class="btn btn-primary" type="submit">Remover impressora</button></div>
        <p role="status" class="form-message"></p>
      </form>`);
    const openAddPrinter=$('#openAddPrinter');if(openAddPrinter)openAddPrinter.onclick=()=>location.assign('printer_add.html');
    const removeForm=remove.m.querySelector('form');
    const syncRemoveMode=()=>{
      const permanent=removeForm.elements.removeMode.value==='permanent';
      removeForm.querySelector('.remove-confirm-field').hidden=!permanent;
      removeForm.elements.confirmSerial.required=permanent;
      const submit=removeForm.querySelector('button[type=submit]');
      submit.textContent=permanent?'Excluir definitivamente':'Remover impressora';
      submit.classList.toggle('btn-danger',permanent);
    };
    removeForm.addEventListener('change',event=>{
      if(event.target.name==='removeMode')syncRemoveMode();
    });
    (document.getElementById('printersTableBody')||document.getElementById('printerActions')).addEventListener('click',e=>{
      const removeButton=e.target.closest('.printer-remove');if(!removeButton)return;
      const serial=removeButton.dataset.serial,row=removeButton.closest('tr'),
        name=removeButton.dataset.name||row?.querySelector('.printer-name')?.textContent?.trim()
          ||document.getElementById('printerName')?.textContent?.trim()||serial;
      remove.m.querySelector('.remove-printer-name').textContent=`Remover ${name} (${serial})?`;
      removeForm.dataset.serial=serial;
      removeForm.elements.removeMode.value='soft';
      removeForm.elements.confirmSerial.value='';
      removeForm.elements.confirmRemove.checked=false;
      syncRemoveMode();
      remove.open();
    });
    removeForm.onsubmit=async e=>{
      e.preventDefault();
      const f=e.currentTarget;
      try{
        if(f.elements.removeMode.value==='permanent'){
          const r=await api('/api/printers/delete-permanent',
            {serial:f.dataset.serial,confirmSerial:f.elements.confirmSerial.value});
          alertMsg(f,`${r.name} excluída definitivamente, com todos os dados.`);
        }else{
          const r=await api('/api/printers/remove',{serial:f.dataset.serial});
          alertMsg(f,`${r.name} removida; histórico preservado.`);
        }
        setTimeout(()=>{if(printerDetailPage)location.assign('printer_dashboard.html');else location.reload()},700);
      }catch(x){alertMsg(f,x.message)}
    };
  }
  if(document.body.classList.contains('toner-dashboard')){
    const row=document.createElement('div');row.className='button-row';row.innerHTML=button('openAddConsumable','fa-plus','Adicionar consumível');document.querySelector('.page-heading').append(row);
    $('#openAddConsumable').onclick=()=>location.assign('consumable_add.html');

    const editUnit=createModal('stockUnitEditModal','Editar unidade do estoque',`<form class="manage-form"><div class="form-grid"><label class="form-field">Marca<input name="brand" required></label><label class="form-field">Modelo/SKU<input name="model" required></label><label class="form-field">Preço unitário (R$)<input name="amountPaid" inputmode="decimal" required></label><label class="form-field">Data da compra<input name="purchaseDate" type="date" required></label><label class="form-field span-2">Destino do estoque<select name="stockScope" required></select></label></div><div class="form-actions"><button class="btn btn-primary" type="submit">Salvar alterações</button></div><p role="status" class="form-message"></p></form>`);
    const removeUnit=createModal('stockUnitRemoveModal','Excluir unidade do estoque',`<form class="manage-form"><p class="remove-stock-unit"></p><p class="form-hint">A unidade será marcada como descartada e deixará de aparecer no estoque disponível. O registro da compra será mantido no histórico.</p><label class="check-field"><input type="checkbox" required> Confirmo a exclusão desta unidade</label><div class="form-actions"><button class="btn btn-primary" type="submit">Excluir unidade</button></div><p role="status" class="form-message"></p></form>`);
    let selectedUnit=null;
    const populateStockScopes=async(form,unit)=>{const catalog=await api('/api/catalog'),select=form.elements.stockScope,key=unit.consumableKey,supports=printer=>(printer.consumables||[]).some(item=>item.key===key),pools=(catalog.printerPools||[]).map(pool=>({...pool,members:catalog.printers.filter(printer=>(pool.printerSerials||[]).includes(printer.serial)&&supports(printer))})).filter(pool=>pool.members.length);const options=[new Option('Manter destino atual','keep'),...pools.map(pool=>new Option(`Pool compartilhado · ${pool.name}`,`pool:${pool.id}`)),...catalog.printers.filter(supports).map(printer=>new Option(`Impressora específica · ${printer.name}`,`printer:${printer.serial}`))];select.replaceChildren(...options);const current=unit.stockScopeType==='printer_pool'&&unit.targetPrinterPoolId?`pool:${unit.targetPrinterPoolId}`:unit.stockScopeType==='printer_specific'&&unit.targetPrinterSerial?`printer:${unit.targetPrinterSerial}`:'keep';select.value=[...select.options].some(option=>option.value===current)?current:'keep'};
    document.getElementById('allConsumablesRows')?.addEventListener('click',async event=>{
      const editButton=event.target.closest('.stock-edit'),removeButton=event.target.closest('.stock-remove');if(!editButton&&!removeButton)return;
      const row=(editButton||removeButton).closest('tr');
      try{const stock=await api('/api/stock');selectedUnit=(stock.stock||[]).find(item=>item.id===row.dataset.unitId&&String(item.poolRef||'')===String(row.dataset.poolRef||''))}catch(error){showManagementError(error.message);return}
      if(!selectedUnit){showManagementError('Não foi possível localizar a unidade. Atualize o painel e tente novamente.');return}
      document.getElementById('managementError')?.remove();
      if(editButton){const form=editUnit.m.querySelector('form');form.elements.brand.value=selectedUnit.brand||'';form.elements.model.value=selectedUnit.model||'';form.elements.amountPaid.value=String(selectedUnit.amountPaid??'').replace('.',',');form.elements.purchaseDate.value=selectedUnit.purchaseDate||'';try{await populateStockScopes(form,selectedUnit)}catch(error){showManagementError(error.message);return}form.querySelector('[role=status]').textContent='';editUnit.open()}
      else{const form=removeUnit.m.querySelector('form');form.dataset.unitId=selectedUnit.id;form.dataset.poolRef=selectedUnit.poolRef||'';form.querySelector('.remove-stock-unit').textContent=`Excluir ${selectedUnit.consumableName||selectedUnit.consumableKey} · ${selectedUnit.brand||''} ${selectedUnit.model||''}?`;form.querySelector('input[type=checkbox]').checked=false;form.querySelector('[role=status]').textContent='';removeUnit.open()}
    });
    editUnit.m.querySelector('form').onsubmit=async event=>{event.preventDefault();const form=event.currentTarget;try{const values=Object.fromEntries(new FormData(form));values.amountPaid=values.amountPaid.includes(',')?values.amountPaid.replace(/\./g,'').replace(',','.'):values.amountPaid;await api('/api/stock/update',{unitId:selectedUnit.id,poolRef:selectedUnit.poolRef,...values});alertMsg(form,'Dados da unidade atualizados.');setTimeout(()=>location.reload(),500)}catch(error){alertMsg(form,error.message)}};
    removeUnit.m.querySelector('form').onsubmit=async event=>{event.preventDefault();const form=event.currentTarget;try{await api('/api/stock/movement',{unitId:form.dataset.unitId,poolRef:form.dataset.poolRef,action:'discard'});alertMsg(form,'Unidade excluída do estoque disponível; histórico preservado.');setTimeout(()=>location.reload(),500)}catch(error){alertMsg(form,error.message)}};
  }
})();

