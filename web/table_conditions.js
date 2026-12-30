(function(){
  const tables={
    'toner-all-table':{modal:'stockFiltersModal',apply:'applyStockFilters',clear:'clearStockFilters'},
    'toner-purchase-table':{modal:'purchaseFiltersModal',apply:'applyPurchaseFilters',clear:'clearPurchaseFilters'},
    'exchange-table':{modal:'exchangeFiltersModal',apply:'applyExchangeFilters',clear:'clearExchangeFilters'},
    'data-table':{modal:'observationFiltersModal',apply:'applyObservationFilters',clear:'clearObservationFilters'}
  };
  const applied=new Map();
  const normalize=value=>String(value??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase('pt-BR').trim();
  function dateComparable(value){
    const text=String(value??'').trim();
    const dmy=text.match(/^(\d{2})\/(\d{2})\/(\d{4})/);
    if(dmy)return `${dmy[3]}-${dmy[2]}-${dmy[1]}${text.length>10?`T${text.slice(11).trim()}`:''}`;
    return /^\d{4}-\d{2}-\d{2}/.test(text)?text:'';
  }
  function numericValue(value){
    const text=String(value??'').replace(/\.(?=\d{3}(?:\D|$))/g,'').replace(',','.');
    const number=text.match(/-?\d+(?:\.\d+)?/)?.[0];return number===undefined?NaN:Number(number);
  }
  function matches(tableId,record){
    return (applied.get(tableId)||[]).every(condition=>{
      const actual=record[condition.column],expected=condition.value;
      if(actual===undefined||actual===null)return condition.operator==='neq';
      const a=normalize(actual),b=normalize(expected);
      if(condition.operator==='contains')return a.includes(b);
      if(condition.operator==='eq')return a===b;
      if(condition.operator==='neq')return a!==b;
      if(condition.operator==='starts')return a.startsWith(b);
      const leftDate=dateComparable(actual),rightDate=dateComparable(expected);
      if(leftDate&&rightDate)return condition.operator==='gt'?leftDate>rightDate:condition.operator==='gte'?leftDate>=rightDate:condition.operator==='lt'?leftDate<rightDate:leftDate<=rightDate;
      const left=numericValue(actual),right=numericValue(expected);
      if(!Number.isFinite(left)||!Number.isFinite(right))return false;
      return condition.operator==='gt'?left>right:condition.operator==='gte'?left>=right:condition.operator==='lt'?left<right:left<=right;
    });
  }
  function readConditions(list){
    return [...list.querySelectorAll('.table-condition-row')].map(row=>({column:row.querySelector('select[data-column]')?.value||'',operator:row.querySelector('select[data-operator]')?.value||'',value:row.querySelector('input')?.value.trim()||''})).filter(item=>item.column&&item.operator&&item.value!=='');
  }
  function appendCondition(list,headers){
    const row=document.createElement('div');row.className='table-condition-row';
    const column=document.createElement('select');column.dataset.column='';column.setAttribute('aria-label','Coluna da condição');column.add(new Option('Escolha uma coluna',''));headers.forEach(label=>column.add(new Option(label,label)));
    const operator=document.createElement('select');operator.dataset.operator='';operator.setAttribute('aria-label','Operador da condição');[['contains','Contém'],['eq','Igual a'],['neq','Diferente de'],['starts','Começa com'],['gt','Maior que'],['gte','Maior ou igual'],['lt','Menor que'],['lte','Menor ou igual']].forEach(([value,label])=>operator.add(new Option(label,value)));
    const value=document.createElement('input');value.type='text';value.placeholder='Valor';value.setAttribute('aria-label','Valor da condição');
    const remove=document.createElement('button');remove.type='button';remove.className='btn-icon remove-table-condition';remove.title='Remover condição';remove.setAttribute('aria-label','Remover condição');remove.innerHTML='<i class="fas fa-times" aria-hidden="true"></i>';remove.addEventListener('click',()=>row.remove());
    row.append(column,operator,value,remove);list.append(row);column.focus();
  }
  Object.entries(tables).forEach(([tableId,config])=>{
    const table=document.querySelector(`table.${tableId}`),modal=document.getElementById(config.modal);
    if(!table||!modal)return;
    const section=modal.querySelector('.filters-section'),grid=section?.querySelector('.filters-grid'),actions=section?.querySelector('.filters-actions');
    if(!section||!grid||!actions)return;
    const labels=[...table.tHead.rows[0].cells].map(cell=>cell.textContent.trim()).filter(label=>label&&label!=='Ações');
    const builder=document.createElement('div');builder.className='table-conditions-builder';
    const rows=document.createElement('div');rows.className='table-condition-list';
    const add=document.createElement('button');add.type='button';add.className='btn btn-outline add-table-condition';add.innerHTML='<i class="fas fa-plus" aria-hidden="true"></i> Adicionar condição';
    add.addEventListener('click',()=>appendCondition(rows,labels));builder.append(rows,add);grid.insertAdjacentElement('afterend',builder);
    document.getElementById(config.apply)?.addEventListener('click',()=>{applied.set(tableId,readConditions(rows))},true);
    document.getElementById(config.clear)?.addEventListener('click',()=>{rows.replaceChildren();applied.delete(tableId)},true);
  });
  window.PrintersTableConditions={matches,list:tableId=>[...(applied.get(tableId)||[])]};
})();
