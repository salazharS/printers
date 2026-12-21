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
  const csv = value => `"${String(value ?? '').replace(/"/g,'""')}"`;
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
  const download = (filename, content) => {
    const link=document.createElement('a'), url=URL.createObjectURL(new Blob(['\ufeff',content],{type:'text/csv;charset=utf-8'}));
    link.href=url; link.download=filename; document.body.append(link); link.click(); link.remove(); setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  let printers=[], observations=[], events=[], averagePrices=new Map();
  let dataReady=false;
  const periodSelect=form.elements.period;
  const updatePeriodFields=()=>document.querySelectorAll('.custom-date-field').forEach(field=>field.hidden=periodSelect.value!=='custom');
  periodSelect.addEventListener('change',updatePeriodFields);
  form.elements.metric.value=query.get('metric')||'both';
  periodSelect.value=['all','today','month','sixMonths','year','custom'].includes(query.get('period'))?query.get('period'):'all';
  form.elements.from.value=query.get('from')||''; form.elements.to.value=query.get('to')||''; updatePeriodFields();
  const load = async () => {
    try {
      const index=await localJson('data/history/index.json');
      printers=index.printers||[];
      const partitions=await Promise.all(printers.map(async printer=>{
        const base='data/history/';
        const readings=await Promise.all((printer.consumables||[]).map(item=>localJson(base+String(item.file).split('/').map(encodeURIComponent).join('/'))));
        const replacements=await localJson(base+String(printer.replacementsFile).split('/').map(encodeURIComponent).join('/'));
        const analysisPath=String(printer.replacementsFile).replace(/replacements\.json$/,'consumables_analysis.json');
        const analysis=await localJson(base+analysisPath.split('/').map(encodeURIComponent).join('/')).catch(()=>null);
        (analysis?.consumables||[]).forEach(item=>{const price=Number(item.averagePrice);if(Number.isFinite(price)&&price>0)averagePrices.set(`${analysis.serial}|${item.key}`,price)});
        return {readings,replacements};
      }));
      observations=partitions.flatMap(partition=>partition.readings.flatMap(reading=>reading.observations||[]));
      events=partitions.flatMap(partition=>partition.replacements.events||[]);
      const printerNames=new Map(printers.map(printer=>[String(printer.serial),printer.name||printer.serial]));
      [...observations,...events].forEach(item=>{if(item.serial&&!printerNames.has(String(item.serial)))printerNames.set(String(item.serial),item.printerName||item.serial)});
      const supplies=new Map();
      [...observations,...events].forEach(item=>{const key=String(item.key||item.consumableKey||'');if(key&&!supplies.has(key))supplies.set(key,item.name||item.consumableName||key)});
      checkOptions($('#printerOptions'),[...printerNames].map(([value,label])=>({value,label})),printerSet,allPrintersSpecified);
      checkOptions($('#supplyOptions'),[...supplies].map(([value,label])=>({value,label})),supplySet,allSuppliesSpecified);
      dataReady=true;
      $('#downloadReport').disabled=false;
      status.classList.remove('error');
      status.textContent=`Histórico carregado: ${printers.length} impressora(s), ${events.length} troca(s) e ${observations.length} observação(ões).`;
      form.setAttribute('aria-busy','false');
    } catch(error) {
      dataReady=false;
      printers=[];observations=[];events=[];averagePrices.clear();
      [$('#printerOptions'),$('#supplyOptions')].forEach(container=>{container.replaceChildren();const unavailable=document.createElement('span');unavailable.textContent='Dados indisponíveis.';container.append(unavailable)});
      $('#downloadReport').disabled=true;
      status.textContent='Não foi possível carregar o histórico. As opções e o CSV estão indisponíveis; tente novamente mais tarde.';
      status.classList.add('error');
      form.setAttribute('aria-busy','false');
    }
  };
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if(!dataReady){status.textContent='O histórico não está carregado; não é possível gerar o CSV.';status.classList.add('error');return}
    const metric=form.elements.metric.value, period=periodSelect.value, range=periodRange(period,form.elements.from.value,form.elements.to.value);
    const printerFilter=new Set(selected('printerOptions')), supplyFilter=new Set(selected('supplyOptions'));
    const inScope=record=>{
      const when=record.detectedAt||record.collectedAt;
      if(!when&&(range.from||range.to))return false;
      if(when&&range.from&&dateKey(when)<range.from)return false;
      if(when&&range.to&&dateKey(when)>range.to)return false;
      if(!printerFilter.has(String(record.serial||'')))return false;
      if(!supplyFilter.has(String(record.key||record.consumableKey||'')))return false;
      return true;
    };
    const headers=['tipo','data','equipamento','serial','consumivel','nivel_anterior','nivel_atual','contador_na_troca','contador_base','paginas_ciclo','status_ciclo','fonte_calculo','referencia','valor_relatorio','preco_medio_unitario','gasto_estimado'];
    const rows=[];
    const printerNames=new Map(printers.map(printer=>[String(printer.serial),printer.name||printer.serial]));
    const addRecord=(type,item,value='',price='')=>rows.push([type,item.detectedAt||item.collectedAt||'',printerNames.get(String(item.serial||''))||item.printerName||'',item.serial||'',item.name||item.consumableName||item.key||item.consumableKey||'',item.previousLevel??'',item.level??item.currentLevel??'',item.pageCounterAtReplacement??item.pageCounter??'',item.previousPageCounter??'',item.pagesSincePreviousReplacement??'',item.pagesCycleStatus||'',item.pagesCycleSource||'',item.reference||'',value,price,price&&value?Number(price)*Number(value):''].map(csv).join(';'));
    if(metric==='both'||metric==='events'||metric==='cyclePages'||metric==='cost')events.filter(inScope).forEach(item=>{
      const pages=Number(item.pagesSincePreviousReplacement), price=averagePrices.get(`${item.serial}|${item.consumableKey||item.key}`)||'';
      if(metric==='cyclePages'&&(item.pagesCycleStatus!=='complete'||!Number.isFinite(pages)))return;
      if(metric==='cost'&&!price)return;
      addRecord('troca',item,metric==='cyclePages'?pages:metric==='cost'?1:'',price);
    });
    if(metric==='both'||metric==='observations')observations.filter(inScope).forEach(item=>addRecord('observacao',item,item.level??item.currentLevel??''));
    if(metric==='pages'){
      const unique=new Map();observations.filter(item=>item.pageCounter!==undefined&&item.pageCounter!==null&&printerFilter.has(String(item.serial||''))).forEach(item=>{const key=`${item.serial}|${item.collectedAt}`;if(!unique.has(key))unique.set(key,item)});
      const groups=new Map();[...unique.values()].forEach(item=>{const key=String(item.serial);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(item)});
      groups.forEach((records,serial)=>{records.sort((a,b)=>String(a.collectedAt).localeCompare(String(b.collectedAt)));for(let i=1;i<records.length;i++){const prior=Number(records[i-1].pageCounter),current=Number(records[i].pageCounter),date=records[i].collectedAt,day=dateKey(date),delta=current-prior;if(delta>=0&&(!range.from||day>=range.from)&&(!range.to||day<=range.to)&&supplyFilter.size)rows.push(['paginas',date,printerNames.get(serial)||serial,serial,'', '', '',current,prior,delta,'complete','contador acumulado','',delta,'',''].map(csv).join(';'))}});
    }
    const content=[headers.join(';'),...rows].join('\r\n');
    const suffix=period==='custom'?'personalizado':period;
    form.setAttribute('aria-busy','true');
    status.textContent='Gerando o arquivo CSV…';
    download(`relatorio_consumiveis_${metric}_${suffix}.csv`,content);
    status.textContent=`CSV gerado com ${rows.length} registro(s).`;
    form.setAttribute('aria-busy','false');
  });
  load();
})();
