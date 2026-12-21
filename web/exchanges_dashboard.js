(() => {
  const $ = selector => document.querySelector(selector);
  const valueOf = id => document.getElementById(id)?.value ?? '';
  const api = async (path, payload) => {
    let response;
    try {
      response = await (window.PrintersShell?.fetch||fetch)(path, payload
        ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}
        : {cache:'no-store'});
    } catch {
      throw Error('Não foi possível conectar ao serviço Printers.');
    }
    const result = await response.json();
    if (!response.ok) throw Error(result.error || 'Falha ao processar solicitação.');
    return result;
  };
  let allEvents = [];
  let exchangePage = 1;
  let exchangePageSize = 20;
  const filtersModal = $('#exchangeFiltersModal');

  const setError = message => { const error=$('#exchangeError');error.textContent=message||'';error.hidden=!message; };
  const formatDate = event => {
    if (!event.detectedAt || event.dateStatus === 'unknown') return 'Sem data conhecida';
    const date = new Date(event.detectedAt);
    return Number.isNaN(date.getTime()) ? 'Data não informada' : date.toLocaleDateString('pt-BR');
  };
  const isManual = event => Boolean(event.manualEntry||event.type==='replacement_registered');
  const renderEvents = events => {
    allEvents = [...(events||[])].sort((a,b)=>String(b.detectedAt||'').localeCompare(String(a.detectedAt||'')));
    $('#exchangeCount').textContent=String(allEvents.length);
    $('#manualExchangeCount').textContent=String(allEvents.filter(isManual).length);
    $('#undatedExchangeCount').textContent=String(allEvents.filter(event=>!event.detectedAt||event.dateStatus==='unknown').length);
    const populate = (id, values, label) => {
      const select=$('#'+id);if(!select)return;
      const previous=select.value;
      select.replaceChildren(new Option(label,''));
      [...new Set(values.filter(Boolean))].sort((a,b)=>String(a).localeCompare(String(b),'pt-BR')).forEach(value=>select.add(new Option(value,value)));
      if([...select.options].some(option=>option.value===previous))select.value=previous;
    };
    populate('exchangePrinter',allEvents.map(event=>event.printerName||event.serial),'Todas as impressoras');
    populate('exchangeSupply',allEvents.map(event=>event.consumableName||event.consumableKey),'Todos os consumíveis');
    renderFilteredEvents();
  };
  const renderFilteredEvents = () => {
    const from=valueOf('exchangeFrom'),to=valueOf('exchangeTo'),printer=valueOf('exchangePrinter'),supply=valueOf('exchangeSupply'),origin=valueOf('exchangeOrigin'),unknownOnly=$('#exchangeUnknownOnly').checked;
    const query=valueOf('exchangeSearch').trim().toLocaleLowerCase('pt-BR');
    const rows=allEvents.filter(event=>{
      const date=event.detectedAt?String(event.detectedAt).slice(0,10):'';
      const undated=!date||event.dateStatus==='unknown';
      if(unknownOnly&&(!isManual(event)||!undated))return false;
      if(!unknownOnly&&from&&(!date||date<from))return false;
      if(!unknownOnly&&to&&(!date||date>to))return false;
      if(printer&&(event.printerName||event.serial)!==printer)return false;
      if(supply&&(event.consumableName||event.consumableKey)!==supply)return false;
      if(origin==='manual'&&!isManual(event)||origin==='automatic'&&isManual(event))return false;
      const conditions={"Data da troca":formatDate(event),"Impressora":event.printerName||event.serial||'—',"Consumível":event.consumableName||event.consumableKey||'—',"Registro":isManual(event)?'Manual':'Automática',"Ciclo":event.pagesCycleStatus==='complete'&&event.pagesSincePreviousReplacement!=null?`${new Intl.NumberFormat('pt-BR').format(event.pagesSincePreviousReplacement)} páginas`:'Sem base de contador'};
      if(window.PrintersTableConditions&&!window.PrintersTableConditions.matches('exchange-table',conditions))return false;
      return !query||[event.printerName,event.serial,event.consumableName,event.consumableKey].some(value=>String(value||'').toLocaleLowerCase('pt-BR').includes(query));
    });
    const pages=Math.max(1,Math.ceil(rows.length/exchangePageSize));exchangePage=Math.min(exchangePage,pages);
    const start=(exchangePage-1)*exchangePageSize;
    const body=$('#exchangeRows');body.replaceChildren();
    if(!rows.length){const row=document.createElement('tr'),cell=document.createElement('td');cell.colSpan=6;cell.className='exchange-empty';cell.textContent='Nenhuma troca encontrada com esses filtros.';row.append(cell);body.append(row);}
    rows.slice(start,start+exchangePageSize).forEach(event=>{
      const row=document.createElement('tr');
      const values=[formatDate(event),event.printerName||event.serial||'—',event.consumableName||event.consumableKey||'—'];
      values.forEach((value,index)=>{const cell=document.createElement('td');if(index===0&&(!event.detectedAt||event.dateStatus==='unknown')){const badge=document.createElement('span');badge.className='exchange-date-unknown';badge.textContent=value;cell.append(badge);}else cell.textContent=value;row.append(cell);});
      const origin=document.createElement('td'),badge=document.createElement('span');badge.className=`exchange-origin${isManual(event)?' manual':''}`;badge.textContent=isManual(event)?'Manual':'Automática';origin.append(badge);row.append(origin);
      const cycle=document.createElement('td');cycle.textContent=event.pagesCycleStatus==='complete'&&event.pagesSincePreviousReplacement!=null?`${new Intl.NumberFormat('pt-BR').format(event.pagesSincePreviousReplacement)} páginas`:'Sem base de contador';row.append(cycle);
      const actions=document.createElement('td');
      if(isManual(event)){
        const group=document.createElement('div');group.className='exchange-actions';
        const edit=document.createElement('button');edit.type='button';edit.className='btn-icon';edit.title='Editar troca manual';edit.setAttribute('aria-label','Editar troca manual');edit.innerHTML='<i class="fas fa-pen" aria-hidden="true"></i>';edit.addEventListener('click',()=>openEdit(event));
        const remove=document.createElement('button');remove.type='button';remove.className='btn-icon exchange-delete';remove.title='Excluir troca manual';remove.setAttribute('aria-label','Excluir troca manual');remove.innerHTML='<i class="fas fa-trash" aria-hidden="true"></i>';remove.addEventListener('click',()=>removeEvent(event));
        group.append(edit,remove);actions.append(group);
      } else actions.textContent='—';
      row.append(actions);body.append(row);
    });
    $('#exchangePageInfo').textContent=rows.length?`Mostrando ${start+1}–${Math.min(start+exchangePageSize,rows.length)} de ${rows.length}`:'0 resultados';
    $('#exchangePrev').disabled=exchangePage<=1;$('#exchangeNext').disabled=exchangePage>=pages;
  };
  const openEdit = event => {
    location.assign(`exchange_add.html?eventId=${encodeURIComponent(event.eventId)}`);
  };
  const removeEvent = async event => {
    if(!confirm(`Excluir a troca manual de ${event.consumableName||event.consumableKey} em ${event.printerName||event.serial}?`))return;
    try { await api('/api/replacements/manual/delete',{eventId:event.eventId});await load(); }
    catch(error){setError(error.message);}
  };
  const load = async () => {
    setError('');
    try {
      const historyResult=await api('/api/replacements');
      renderEvents(historyResult.events);
    } catch(error) {
      setError(error.message);
      $('#exchangePageInfo').textContent='Histórico indisponível';
      $('#exchangeRows').innerHTML='<tr><td colspan="6" class="exchange-empty">Não foi possível carregar as trocas.</td></tr>';
    }
  };

  const closeFilters=()=>{filtersModal.style.display='none';filtersModal.setAttribute('aria-hidden','true');};
  $('#openExchangeFilters').onclick=()=>{filtersModal.style.display='block';filtersModal.setAttribute('aria-hidden','false');$('#exchangeFrom').focus();};
  $('#closeExchangeFilters').onclick=closeFilters;
  filtersModal.addEventListener('click',event=>{if(event.target===filtersModal)closeFilters();});
  $('#applyExchangeFilters').onclick=()=>{exchangePage=1;renderFilteredEvents();closeFilters();};
  $('#clearExchangeFilters').onclick=()=>{['exchangeFrom','exchangeTo','exchangePrinter','exchangeSupply','exchangeOrigin','exchangeSearch'].forEach(id=>{const field=$('#'+id);if(field)field.value='';});$('#exchangeUnknownOnly').checked=false;exchangePage=1;renderFilteredEvents();closeFilters();};
  $('#exchangeSearch').addEventListener('input',()=>{exchangePage=1;renderFilteredEvents();});
  $('#exchangeRowsPerPage').addEventListener('change',event=>{exchangePageSize=Number(event.target.value)||20;exchangePage=1;renderFilteredEvents();});
  $('#exchangePrev').onclick=()=>{exchangePage=Math.max(1,exchangePage-1);renderFilteredEvents();};
  $('#exchangeNext').onclick=()=>{exchangePage++;renderFilteredEvents();};
  PrintersShell.on(document,'keydown',event=>{if(event.key==='Escape')closeFilters();});
  load();
})();

