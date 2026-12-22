(() => {
  const $ = id => document.getElementById(id);
  const sections = [
    {key:'home',icon:'fa-home',badge:'obrigatória',title:'Página inicial e suprimentos',help:'Seletores para níveis, nomes e estado do monitor.',fields:[
      ['home.tonerItems','Blocos de suprimentos','CSS aplicado a cada item de nível.'],['home.levelCandidates','Elementos do nível','CSS dos descendentes que podem guardar o nível bruto.'],['home.tonerImage','Imagem do suprimento','CSS da imagem dentro do bloco.'],['home.tonerName','Nome do suprimento','CSS do elemento com nome ou atributos alt/title.'],['home.tonerMonitorContainer','Área de estado','CSS do contêiner de estado operacional.'],['home.tonerMonitorStatus','Mensagem de estado','CSS do texto de status dentro ou fora do contêiner.'],['home.normalMonitorStatusPattern','Estados normais do monitor','Expressão regular que identifica status sem alerta.'],['home.levelAttribute','Atributo do nível','Atributo HTML com o valor numérico, por exemplo height.'],['home.levelStylePattern','Padrão do nível no estilo','Expressão regular; o primeiro grupo captura o número.'],['home.levelMaximum','Valor máximo','Valor bruto que representa 100%, por exemplo 57 pixels.','number'],['home.nameAttributes','Atributos do nome','Lista separada por vírgula, por exemplo alt, title.','list'],['home.fallbackName','Nome reserva','Usado quando a página não informa o nome do item.'],['home.monitorFallbackPath','Página alternativa do monitor','Caminho relativo opcional, por exemplo monitor.html.']]},
    {key:'login',icon:'fa-lock',badge:'opcional',title:'Login do equipamento',help:'Seletores e atributos do formulário enviados para autenticar na impressora.',fields:[
      ['login.passwordInput','Campo de senha','CSS para detectar autenticação e localizar o campo.'],['login.form','Formulário','CSS do formulário a ser enviado.'],['login.inputFields','Campos input','CSS dos campos input que devem ser enviados.'],['login.selectFields','Campos select','CSS das listas que devem ser enviadas.'],['login.selectOptions','Opções das listas','CSS das opções enviadas.'],['login.selectedOption','Opção selecionada','CSS para encontrar a opção marcada; vazio usa a primeira.'],['login.formActionAttribute','Atributo de destino','Atributo do formulário com a rota de envio.'],['login.formMethodAttribute','Atributo do método','Atributo do formulário com get ou post.']]},
    {key:'maintenance',icon:'fa-gear',badge:'opcional',title:'Manutenção, contadores e vida útil',help:'Estrutura dos grupos, rótulos, valores e histórico de erros. Esses dados alimentam consumíveis e contadores.',fields:[
      ['maintenance.path','Caminho de manutenção','Rota relativa fixa; vazio permite localizar por link.'],['maintenance.navigationLinks','Links de navegação','CSS dos links usados para encontrar manutenção.'],['maintenance.navigationKeywords','Palavras do link','Palavras separadas por vírgula usadas no texto e href.','list'],['maintenance.content','Raiz dos dados','CSS da área que contém manutenção e histórico.'],['maintenance.sectionGroups','Grupos de dados','CSS dos grupos que agrupam rótulos e valores.'],['maintenance.sectionTitle','Título da seção','Seletor CSS do título associado ao grupo.'],['maintenance.itemLabels','Rótulos dos campos','CSS de cada rótulo do dado.'],['maintenance.itemValues','Valores dos campos','CSS do valor associado ao rótulo.'],['maintenance.errorTable','Tabela de erros','CSS da tabela de eventos/erros.'],['maintenance.errorRows','Linhas da tabela','CSS das linhas do histórico.'],['maintenance.errorCells','Células da tabela','CSS das células e cabeçalhos.'],['maintenance.errorHeaderCells','Células de cabeçalho','CSS usado para reconhecer cabeçalhos.'],['maintenance.percentagePattern','Padrão percentual','Expressão regular; primeiro grupo captura o número.'],['maintenance.lifeRemainingPattern','Rótulo de vida restante','Expressão regular que identifica esse campo especial.'],['maintenance.consumablesSectionPattern','Título das seções de suprimentos','Expressão regular de vida útil dos consumíveis.'],['maintenance.counterSectionPattern','Título da seção do contador','Expressão regular para a seção que contém o contador total.'],['maintenance.counterLabelPattern','Rótulo do contador','Expressão regular do rótulo do contador de páginas.'],['maintenance.sectionFallbackTitle','Título reserva','Usado quando o grupo não tem título.'],['maintenance.emptyMaintenanceMessage','Mensagem sem dados','Texto mostrado quando a página não corresponde aos seletores.']]}
  ];
  let profiles = [], blankProfile = null, currentId = '', fields = [];
  const keyGet = (object,path) => path.split('.').reduce((value,key)=>value?.[key],object) ?? '';
  const keySet = (object,path,value) => {const parts=path.split('.');let target=object;for(const part of parts.slice(0,-1))target=target[part]??=( {} );target[parts.at(-1)]=value};
  const message = (text,kind='') => { $('profileFeedback').textContent=text; $('profileFeedback').className=`selector-status${kind?` ${kind}`:''}`; };
  const status = (text,kind='') => {$('profileStatusText').textContent=text;$('profileStatusDot').className=`settings-status-dot${kind?` is-${kind}`:''}`;};
  function makeInput(field){
    const [path,label,help,type='text']=field,wrap=document.createElement('label');wrap.className='selector-field';wrap.append(document.createTextNode(label));
    const input=type==='list'?document.createElement('textarea'):document.createElement('input');
    if(type==='number')input.type='number';input.dataset.path=path;wrap.append(input);
    const small=document.createElement('small');small.textContent=help;wrap.append(small);return wrap;
  }
  function drawFields(){
    const host=$('selectorSections');host.replaceChildren();
    for(const section of sections){const card=document.createElement('section');card.className='selector-card';const title=document.createElement('h2');const icon=document.createElement('i');icon.className=`fas ${section.icon}`;icon.setAttribute('aria-hidden','true');const badge=document.createElement('span');badge.className='selector-badge';badge.textContent=section.badge;title.append(icon,document.createTextNode(section.title),badge);const help=document.createElement('p');help.className='selector-help';help.textContent=section.help;const grid=document.createElement('div');grid.className='selector-fields';for(const field of section.fields)grid.append(makeInput(field));card.append(title,help,grid);host.append(card)}
    fields=[...host.querySelectorAll('[data-path]')];
  }
  function setForm(profile){
    currentId=profile?.id||'';$('profileId').value=profile?.id||'';$('profileName').value=profile?.name||'';$('profileFamily').value=profile?.family||'';$('profileModelPattern').value=profile?.modelPattern||'';$('profileConsumablesSource').value=profile?.consumablesSource==='maintenance'?'maintenance':'home';
    for(const field of fields){const value=keyGet(profile?.selectors||{},field.dataset.path);field.value=Array.isArray(value)?value.join(', '):String(value??'')}
    $('removeProfile').disabled=!profile||profiles.length<=1||!profiles.some(item=>item.id===profile.id);
  }
  function currentProfile(){
    const profile={id:$('profileId').value.trim().toLowerCase(),name:$('profileName').value.trim(),family:$('profileFamily').value.trim(),modelPattern:$('profileModelPattern').value.trim(),consumablesSource:$('profileConsumablesSource').value,selectors:{home:{},login:{},maintenance:{}}};
    for(const field of fields){const value=field.value.trim();keySet(profile.selectors,field.dataset.path,field.tagName==='TEXTAREA'?value.split(',').map(item=>item.trim()).filter(Boolean):field.type==='number'?Number(value):value)}
    // Seção opcional vazia declara ausência (sem seletor dummy).
    for(const section of ['login','maintenance']){const values=Object.values(profile.selectors[section]);if(values.every(value=>value===''||value===0||(Array.isArray(value)&&!value.length)))profile.selectors[section]={enabled:false}}
    return profile;
  }
  function choose(id){const profile=profiles.find(item=>item.id===id);$('profileSelect').value=id||'';setForm(profile);message('')}
  function renderProfiles(preferred=''){
    const select=$('profileSelect');select.replaceChildren(...profiles.map(profile=>new Option(`${profile.name} · ${profile.id}`,profile.id)));
    if(!profiles.length){select.add(new Option('Nenhum perfil salvo',''));setForm(null);status('Nenhum perfil configurado','warn');return}
    const id=profiles.some(item=>item.id===preferred)?preferred:profiles[0].id;choose(id);status(`${profiles.length} perfil(is) disponível(is)`,'ok');
  }
  async function load(){
    status('Carregando perfis');$('saveProfile').disabled=true;
    try{const response=await (window.PrintersShell?.fetch||fetch)('/api/printer-profiles',{cache:'no-store'});const data=await response.json();if(!response.ok)throw Error(data.error||'Não foi possível carregar perfis.');profiles=data.manufacturers;blankProfile=data.blankProfile||null;renderProfiles();$('saveProfile').disabled=false}
    catch(error){status('Falha ao carregar','warn');message(error.message,'error')}
  }
  $('profileSelect').addEventListener('change',event=>choose(event.target.value));
  $('newProfile').addEventListener('click',()=>{
    // Perfil em branco válido (seed), sem depender de clone de outro perfil.
    const blank=blankProfile?JSON.parse(JSON.stringify(blankProfile)):{id:'novo-perfil',name:'Novo perfil',family:'',modelPattern:'',selectors:{home:{tonerItems:'.supply',levelCandidates:'*',tonerImage:'img',tonerName:'.supply-name',tonerMonitorContainer:'#status',tonerMonitorStatus:'.status-text',normalMonitorStatusPattern:'^(ready|printing|idle)$',levelAttribute:'data-level',levelStylePattern:'width\\s*:\\s*(\\d+)\\s*%',levelMaximum:100,nameAttributes:['data-name','alt','title'],fallbackName:'Suprimento'},login:{enabled:false},maintenance:{enabled:false}}};
    setForm(blank);currentId='';$('profileSelect').value='';$('profileId').focus();message('Edite os campos para este fabricante/família e salve. Login/manutenção vazios declaram ausência. O perfil ficará disponível no cadastro após salvar.');
  });
  $('removeProfile').addEventListener('click',async()=>{
    if(!currentId)return;const removed=profiles.find(item=>item.id===currentId)?.name||currentId;if(!confirm(`Remover o perfil ${removed}? O servidor impedirá a remoção se houver impressoras usando-o.`))return;
    try{const next=profiles.filter(item=>item.id!==currentId),response=await (window.PrintersShell?.fetch||fetch)('/api/settings/printer-profiles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({schemaVersion:1,manufacturers:next})}),result=await response.json();if(!response.ok)throw Error(result.error||'Não foi possível remover o perfil.');profiles=result.manufacturers;renderProfiles();message(`Perfil ${removed} removido.`,'success')}
    catch(error){message(error.message,'error')}
  });
  $('profileForm').addEventListener('submit',async event=>{
    event.preventDefault();try{
      const profile=currentProfile(),previous=profiles.find(item=>item.id===currentId);if(previous?.connection)profile.connection=previous.connection;if(previous?.consumables)profile.consumables=previous.consumables;const next=profiles.filter(item=>item.id!==currentId);
      if(next.some(item=>item.id===profile.id||item.name.toLocaleLowerCase('pt-BR')===profile.name.toLocaleLowerCase('pt-BR')))throw Error('Esse identificador ou nome já está em uso.');
      next.push(profile);const response=await (window.PrintersShell?.fetch||fetch)('/api/settings/printer-profiles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({schemaVersion:1,manufacturers:next})});const result=await response.json();if(!response.ok)throw Error(result.error||'Não foi possível salvar os perfis.');profiles=result.manufacturers;renderProfiles(profile.id);message('Perfis salvos. O perfil já está disponível no cadastro de impressoras.','success');
    }catch(error){message(error.message,'error')}
  });

  async function downloadCsv(url,fallbackName){
    try{const response=await (window.PrintersShell?.fetch||fetch)(url,{cache:'no-store'});if(!response.ok){const data=await response.json().catch(()=>({}));throw Error(data.error||'Não foi possível exportar o CSV.')}
      const blob=await response.blob(),link=document.createElement('a');link.href=URL.createObjectURL(blob);link.download=fallbackName;link.click();URL.revokeObjectURL(link.href);message('CSV exportado.','success')}
    catch(error){message(error.message,'error')}
  }
  $('downloadTemplate').addEventListener('click',()=>downloadCsv('/api/settings/printer-profiles/template.csv','printers-perfil-template.csv'));
  $('exportProfile').addEventListener('click',()=>{if(!currentId){message('Salve o perfil antes de exportar.','error');return}downloadCsv(`/api/settings/printer-profiles/export.csv?id=${encodeURIComponent(currentId)}`,`printers-perfil-${currentId}.csv`)});
  $('importProfile').addEventListener('click',()=>$('importFile').click());
  $('importFile').addEventListener('change',async event=>{
    const file=event.target.files[0];event.target.value='';if(!file)return;
    try{const csv=await file.text();
      const send=async overwrite=>{const response=await (window.PrintersShell?.fetch||fetch)('/api/settings/printer-profiles/import-csv',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({csv,overwrite})});return {response,result:await response.json()}};
      let {response,result}=await send(false);
      if(!response.ok&&/já existente/.test(result.error||'')){
        if(!confirm(`${result.error}\n\nSobrescrever o(s) perfil(is) existente(s)?`))return;
        ({response,result}=await send(true));
      }
      if(!response.ok)throw Error(result.error||'Não foi possível importar o CSV.');
      profiles=result.manufacturers;renderProfiles(result.imported?.[0]||'');
      message(`CSV importado: ${(result.imported||[]).join(', ')}${result.overwritten?.length?` (sobrescreveu ${result.overwritten.join(', ')})`:''}.`,'success');
    }catch(error){message(error.message,'error')}
  });
  drawFields();load();
})();
