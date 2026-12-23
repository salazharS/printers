(function(){
  const tables=[...document.querySelectorAll('table')].filter(t=>t.tHead?.rows?.length&&t.tBodies.length);
  if(!tables.length)return;
  const slug=s=>String(s||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
  const configs=new Map();
  function headersFor(table){
    const header=[...table.tHead.rows[0].cells];
    if(!table.dataset.columnsId)table.dataset.columnsId=table.id||table.className.split(/\s+/)[0]||`table-${tables.indexOf(table)+1}`;
    if(!table.dataset.canonicalColumns){
      const slugs=header.map(th=>slug(th.innerText));header.forEach((th,i)=>{const base=slugs[i]||'coluna';th.dataset.columnKey=th.dataset.columnKey||(slugs.filter(x=>x===base).length>1?`${base}-${i+1}`:base);if(th.querySelector('input[type=checkbox]'))th.dataset.columnFixed='true'});
      table.dataset.canonicalColumns=JSON.stringify(header.map(th=>th.dataset.columnKey));
    }
    return header;
  }
  function cellsFor(table,row){
    if(row.cells.length===1&&Number(row.cells[0].colSpan)>1)return;
    const canonical=JSON.parse(table.dataset.canonicalColumns||'[]');
    [...row.cells].forEach((cell,i)=>{if(!cell.dataset.columnKey&&canonical[i])cell.dataset.columnKey=canonical[i]});
  }
  function getConfig(table){
    const key=`printers.table-columns.v1.${table.dataset.columnsId}`;
    if(configs.has(table))return configs.get(table);
    const headers=headersFor(table),canonical=headers.map(h=>h.dataset.columnKey),fixed= headers.filter(h=>h.dataset.columnFixed==='true').map(h=>h.dataset.columnKey);
    let saved={};try{saved=JSON.parse(localStorage.getItem(key)||'{}')}catch{}
    /* Migração: chaves antigas levavam sufixo de índice (nome-2); quando uma
       coluna some (ex.: checkbox), os índices mudam e a preferência salva
       escondia TODAS as colunas. Casa pelo slug sem o sufixo. */
    const migrate=k=>canonical.includes(k)?k:canonical.find(c=>c===String(k).replace(/-\d+$/,''));
    const savedOrder=(Array.isArray(saved.order)?saved.order:[]).map(migrate).filter(Boolean);
    /* Coluna nova (fora da preferência salva) entra visível e na
       posição canônica, não escondida no fim da tabela. */
    const order=[...fixed,...savedOrder.filter(k=>!fixed.includes(k))];
    canonical.forEach((key,index)=>{
      if(fixed.includes(key)||order.includes(key))return;
      let at=order.length;
      for(let i=index-1;i>=0;i--){const pos=order.indexOf(canonical[i]);if(pos>=0){at=pos+1;break}}
      order.splice(at,0,key);
    });
    let visible=new Set(Array.isArray(saved.visible)?saved.visible.map(migrate).filter(Boolean):canonical);
    canonical.forEach(key=>{if(!savedOrder.includes(key))visible.add(key)});
    if(!visible.size)visible=new Set(canonical); /* nunca tabela invisível */
    fixed.forEach(k=>visible.add(k));
    const cfg={key,canonical,fixed,order:[...new Set(order)],visible};configs.set(table,cfg);return cfg;
  }
  function persist(cfg){localStorage.setItem(cfg.key,JSON.stringify({order:cfg.order,visible:[...cfg.visible]}))}
  function apply(table){
    const cfg=getConfig(table),headers=headersFor(table);const map=new Map(headers.map(h=>[h.dataset.columnKey,h]));
    table.tHead.rows[0].append(...cfg.order.map(k=>map.get(k)).filter(Boolean));
    for(const row of [...table.tBodies].flatMap(body=>[...body.rows])){
      cellsFor(table,row);if(row.cells.length===1&&Number(row.cells[0].colSpan)>1)continue;
      const cellMap=new Map([...row.cells].map(cell=>[cell.dataset.columnKey,cell]));
      cfg.order.map(k=>cellMap.get(k)).filter(Boolean).forEach(cell=>row.append(cell));
    }
    for(const cell of [...table.querySelectorAll('th[data-column-key],td[data-column-key]')])cell.hidden=!cfg.visible.has(cell.dataset.columnKey);
  }
  function makeEditor(table,button){
    const cfg=getConfig(table),headers=headersFor(table),headingScope=table.closest('.table-section,.exchange-card,.report-table-card,.toner-all-consumables-section,.toner-bottom-card'),title=headingScope?.querySelector('h1,h2,h3,.table-title')?.textContent?.trim()||'Tabela';
    let modal=document.createElement('div');modal.className='columns-modal';modal.hidden=true;modal.innerHTML=`<section class="columns-dialog" role="dialog" aria-modal="true" aria-label="Editar colunas de ${title}"><header><h2>Colunas da tabela</h2><button type="button" class="columns-close" aria-label="Fechar">×</button></header><p class="columns-help">Arraste para mudar a ordem e marque as colunas que deseja exibir.</p><ol class="columns-list"></ol><footer><button type="button" class="columns-reset">Restaurar padrão</button><span></span><button type="button" class="columns-apply">Aplicar</button></footer></section>`;document.body.append(modal);
    const list=modal.querySelector('.columns-list');let dragged=null;
    function populate(){list.replaceChildren();const byKey=new Map(headersFor(table).map(h=>[h.dataset.columnKey,h]));cfg.order.forEach((key,index)=>{const th=byKey.get(key);if(!th)return;const item=document.createElement('li');item.draggable=!cfg.fixed.includes(key);item.dataset.key=key;const grip=document.createElement('span');grip.className='columns-grip';grip.setAttribute('aria-hidden','true');const label=document.createElement('label');const check=document.createElement('input');check.type='checkbox';check.checked=cfg.visible.has(key);check.disabled=cfg.fixed.includes(key);check.addEventListener('change',()=>{if(check.checked)cfg.visible.add(key);else cfg.visible.delete(key)});const text=document.createElement('span');text.textContent=th.innerText.trim()||'Selecionar';label.append(check,text);const controls=document.createElement('span');controls.className='columns-order-controls';[['fa-chevron-up','Subir',!cfg.fixed.includes(key)&&index>cfg.fixed.length],['fa-chevron-down','Descer',!cfg.fixed.includes(key)&&index<cfg.order.length-1]].forEach(([glyph,name,enabled])=>{const move=document.createElement('button');move.type='button';const gi=document.createElement('i');gi.className='fas '+glyph;gi.setAttribute('aria-hidden','true');move.append(gi);move.title=`${name} coluna`;move.setAttribute('aria-label',`${name} ${text.textContent}`);move.disabled=!enabled;move.addEventListener('click',()=>{const target=index+(name==='Subir'?-1:1);[cfg.order[index],cfg.order[target]]=[cfg.order[target],cfg.order[index]];populate()});controls.append(move)});item.append(grip,label,controls);item.addEventListener('dragstart',()=>{dragged=item;item.classList.add('dragging')});item.addEventListener('dragend',()=>{item.classList.remove('dragging');dragged=null;cfg.order=[...list.children].map(x=>x.dataset.key)});item.addEventListener('dragover',e=>{e.preventDefault();if(!dragged||dragged===item||cfg.fixed.includes(item.dataset.key))return;const box=item.getBoundingClientRect();list.insertBefore(dragged,e.clientY<box.top+box.height/2?item:item.nextSibling)});list.append(item)})}
    function close(){modal.hidden=true;button.focus()}
    button.addEventListener('click',()=>{populate();modal.hidden=false;modal.querySelector('.columns-close').focus()});modal.querySelector('.columns-close').addEventListener('click',close);modal.addEventListener('click',e=>{if(e.target===modal)close()});modal.querySelector('.columns-apply').addEventListener('click',()=>{cfg.order=[...list.children].map(x=>x.dataset.key);persist(cfg);apply(table);close()});modal.querySelector('.columns-reset').addEventListener('click',()=>{cfg.order=[...cfg.canonical];cfg.visible=new Set(cfg.canonical);persist(cfg);populate();apply(table)});modal.addEventListener('keydown',e=>{if(e.key==='Escape')close()});
  }
  tables.forEach((table,index)=>{
    headersFor(table);let scope=table.parentElement;while(scope&&!scope.querySelector('.table-actions'))scope=scope.parentElement;const actions=scope?.querySelector('.table-actions');
    if(actions){const button=document.createElement('button');button.type='button';button.className='btn-icon columns-trigger';button.title='Editar colunas';button.setAttribute('aria-label','Editar colunas da tabela');button.setAttribute('aria-haspopup','dialog');button.innerHTML='<i class="fas fa-table-columns" aria-hidden="true"></i>';const filter=actions.querySelector('.filter-trigger');if(filter)filter.insertAdjacentElement('afterend',button);else actions.append(button);makeEditor(table,button)}
    apply(table);
    const observer=new MutationObserver(()=>apply(table));table.dataset.columnsObserver=String(index);table.tBodies[0]&&observer.observe(table.tBodies[0],{childList:true});
  });
})();


