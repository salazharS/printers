(() => {
  const $ = selector => document.querySelector(selector);
  const form = $('#reportForm');
  const status = $('#reportStatus');
  form.setAttribute('aria-busy','true');
  const query = new URLSearchParams(location.search);
  const printerSet = new Set(query.getAll('printer'));
  const supplySet = new Set(query.getAll('supply'));
  const allPrintersSpecified = query.has('printer'), allSuppliesSpecified = query.has('supply');
  const dateKey = value => {
    if (!value) return '';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value).slice(0, 10) : `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
  };
  const todayKey = () => dateKey(new Date());
  const periodRange = (period, from, to) => {
    const today = new Date(), end = todayKey();
    if (period === 'today') return {from:end,to:end};
    if (period === 'month') return {from:`${today.getFullYear()}-${String(today.getMonth()+1).padStart(2,'0')}-01`,to:end};
    if (period === 'sixMonths' || period === 'year') {
      const start = new Date(today);
      if (period === 'sixMonths') start.setMonth(start.getMonth()-6); else start.setFullYear(start.getFullYear()-1);
      return {from:dateKey(start),to:end};
    }
    return period === 'custom' ? {from,to} : {from:'',to:''};
  };
  const localJson = async path => {
    const response = await (window.PrintersShell?.fetch||fetch)(path, {cache:'no-store'});
    if (!response.ok) throw Error(`Não foi possível ler ${path} (HTTP ${response.status}).`);
    return response.json();
  };
  const checkOptions = (container, items, selected, allSpecified) => {
    container.replaceChildren();
    if (!items.length) { const empty=document.createElement('span'); empty.textContent='Nenhuma opção encontrada'; container.append(empty); return; }
    items.forEach(item => {
      const label=document.createElement('label'), input=document.createElement('input'), text=document.createElement('span');
      input.type='checkbox'; input.value=item.value; input.checked=!allSpecified||selected.has(item.value);
      text.textContent=item.label; label.append(input,text); container.append(label);
    });
  };
  const selected = id => [...document.querySelectorAll(`#${id} input:checked`)].map(input=>input.value);
  let dataReady=false;
  const periodSelect=form.elements.period;
  const updatePeriodFields=()=>document.querySelectorAll('.custom-date-field').forEach(field=>field.hidden=periodSelect.value!=='custom');
  periodSelect.addEventListener('change',updatePeriodFields);
  form.elements.metric.value=query.get('metric')||'both';
  periodSelect.value=['all','today','month','sixMonths','year','custom'].includes(query.get('period'))?query.get('period'):'all';
  form.elements.from.value=query.get('from')||''; form.elements.to.value=query.get('to')||''; updatePeriodFields();
  const load = async () => {
    try {
      const report=await localJson('api/consumables-report');
      const printers=(report.printers||[]).map(item=>({value:String(item.serial||''),label:item.name||item.serial})).filter(item=>item.value);
      const supplies=(report.supplies||[]).map(item=>({value:String(item.key||''),label:item.name||item.key})).filter(item=>item.value);
      checkOptions($('#printerOptions'),printers,printerSet,allPrintersSpecified);
      checkOptions($('#supplyOptions'),supplies,supplySet,allSuppliesSpecified);
      dataReady=true;
      $('#downloadReport').disabled=false;
      status.classList.remove('error');
      status.textContent=`Histórico carregado: ${printers.length} impressora(s), ${Number(report.eventCount||0)} troca(s) e ${Number(report.observationCount||0)} observação(ões).`;
      form.setAttribute('aria-busy','false');
    } catch(error) {
      dataReady=false;
      [$('#printerOptions'),$('#supplyOptions')].forEach(container=>{container.replaceChildren();const unavailable=document.createElement('span');unavailable.textContent='Dados indisponíveis.';container.append(unavailable)});
      $('#downloadReport').disabled=true;
      status.textContent='Não foi possível carregar o histórico. As opções e o CSV estão indisponíveis; tente novamente mais tarde.';
      status.classList.add('error');
      form.setAttribute('aria-busy','false');
    }
  };
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(!dataReady){status.textContent='O histórico não está carregado; não é possível gerar o CSV.';status.classList.add('error');return}
    const metric=form.elements.metric.value, period=periodSelect.value, range=periodRange(period,form.elements.from.value,form.elements.to.value);
    const params=new URLSearchParams({metric,from:range.from||'',to:range.to||'',printers:selected('printerOptions').join(','),supplies:selected('supplyOptions').join(',')});
    form.setAttribute('aria-busy','true');
    status.textContent='Gerando o arquivo CSV…';
    try{
      const response=await (window.PrintersShell?.fetch||fetch)(`api/consumables-export.csv?${params.toString()}`,{cache:'no-store'});
      if(!response.ok)throw new Error(`CSV HTTP ${response.status}`);
      const content=await response.text();
      const suffix=period==='custom'?'personalizado':period;
      const link=document.createElement('a'), url=URL.createObjectURL(new Blob(['\ufeff',content],{type:'text/csv;charset=utf-8'}));
      link.href=url; link.download=`relatorio_consumiveis_${metric}_${suffix}.csv`; document.body.append(link); link.click(); link.remove(); setTimeout(()=>URL.revokeObjectURL(url),1000);
      const rows=Math.max(0,content.trim().split(/\r?\n/).length-1);
      status.textContent=`CSV gerado com ${rows} registro(s).`;
    }catch(error){
      status.textContent='Não foi possível gerar o CSV. Tente novamente mais tarde.';
      status.classList.add('error');
    }
    form.setAttribute('aria-busy','false');
  });
  load();
})();
