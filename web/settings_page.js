(() => {
  const page = document.body.dataset.settingsPage;
  const $ = id => document.getElementById(id);
  const fieldMap = {
    service: {service: ['webHost', 'webPort', 'collectionIntervalMinutes']},
    https: {service: ['tlsEnabled', 'tlsServerName', 'tlsCertificatePath', 'tlsPrivateKeyPath']},
    ldap: {access: ['ldapEnabled', 'isActiveDirectory', 'ldapsUrl', 'caCertificatePath', 'userDomain', 'ldapBindUsername', 'authenticationQuery', 'userFilter', 'displayNameAttribute', 'emailAttribute', 'baseDn', 'defaultRole']},
    groups: {access: ['viewerMembers', 'technicianMembers', 'adminMembers']},
    notifications: {notifications: []},
    backup: {backup: []},
  }[page];
  if (!fieldMap) return;
  const memberFields = new Set(['viewerMembers', 'technicianMembers', 'adminMembers']);
  const toggles = new Set(['tlsEnabled', 'ldapEnabled', 'isActiveDirectory']);
  const actionIds = ['saveSettings', 'generateCsr', 'installCertificate', 'testLdap', 'testLdapConnection', 'testChatseguro', 'runBackup', 'runCollection'];
  function setStatus(message, kind = '') {
    const dot = $('settingsStatusDot');
    $('settingsStatusText').textContent = message;
    dot.className = `settings-status-dot${kind ? ` is-${kind}` : ''}`;
  }
  function setFeedback(message, kind = '') {
    $('settingsFeedback').textContent = message;
    $('settingsFeedback').className = `settings-feedback${kind ? ` is-${kind}` : ''}`;
  }
  function setEditable(enabled) {
    for (const scope of Object.keys(fieldMap)) {
      for (const id of fieldMap[scope]) $(id).disabled = !enabled;
    }
    for (const id of ['ldapBindPassword', 'clearLdapBindPassword', 'ldapConnectionTestPassword', 'ldapTestUsername', 'ldapTestPassword', 'ldapSampleUsername', 'chatseguroEnabled', 'companyLabel', 'baseUrl', 'senderJid', 'recipients', 'eventCritico', 'eventError', 'eventOffline', 'eventRecovery', 'offlineAfterCollections', 'chatseguroPassword', 'clearChatseguroPassword', 'messageTemplate', 'restoreTemplate', 'backupEnabled', 'backupIntervalHours', 'backupDestination', 'backupRetention', 'scheduleEnabled', 'scheduleCollectOnStart', 'scheduleStartTime', 'scheduleEndTime', 'scheduleHolidayDate', 'addScheduleHoliday', 'scheduleBrazilHolidays']) {
      if ($(id)) $(id).disabled = !enabled;
    }
    for (const id of actionIds) if ($(id)) $(id).disabled = !enabled;
    document.querySelectorAll('#scheduleWeekdays input, #scheduleHolidayList button').forEach(el => { el.disabled = !enabled; });
  }
  function readValue(id) {
    const element = $(id);
    if (toggles.has(id)) return element.checked;
    if (memberFields.has(id)) return element.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    if (element.type === 'number') return Number(element.value);
    return element.value.trim();
  }
  function makePayload() {
    const payload = {service: {}, access: {}};
    for (const [scope, ids] of Object.entries(fieldMap)) {
      for (const id of ids) payload[scope][id] = readValue(id);
    }
    if (page === 'ldap') {
      payload.access.ldapBindPassword = $('ldapBindPassword').value;
      payload.access.clearLdapBindPassword = $('clearLdapBindPassword').checked;
    }
    if (page === 'service') {
      payload.service.collectionSchedule = {
        enabled: $('scheduleEnabled').checked,
        weekdays: [...document.querySelectorAll('#scheduleWeekdays input:checked')].map(el => Number(el.value)),
        startTime: $('scheduleStartTime').value,
        endTime: $('scheduleEndTime').value,
        holidays: [...scheduleHolidays],
        useBrazilHolidays: $('scheduleBrazilHolidays').checked,
        collectOnWindowStart: $('scheduleCollectOnStart').checked,
      };
    }
    if (page === 'backup') {
      payload.backup = {
        enabled: $('backupEnabled').checked,
        intervalHours: Number($('backupIntervalHours').value),
        destination: $('backupDestination').value.trim(),
        retention: Number($('backupRetention').value),
      };
    }
    if (page === 'notifications') {
      payload.notifications = {chatseguro: {
        enabled: $('chatseguroEnabled').checked,
        companyLabel: $('companyLabel').value.trim(),
        baseUrl: $('baseUrl').value.trim(),
        senderJid: $('senderJid').value.trim(),
        recipients: $('recipients').value.split(/\r?\n/).map(value => value.trim()).filter(Boolean),
        events: {critico: $('eventCritico').checked, error: $('eventError').checked,
                 offline: $('eventOffline').checked, recovery: $('eventRecovery').checked},
        offlineAfterCollections: Number($('offlineAfterCollections').value),
        messageTemplate: $('messageTemplate').value,
        password: $('chatseguroPassword').value,
        clearPassword: $('clearChatseguroPassword').checked,
      }};
    }
    return payload;
  }
  let scheduleHolidays = [];
  function renderScheduleHolidays() {
    if (page !== 'service') return;
    const list = $('scheduleHolidayList');
    list.innerHTML = scheduleHolidays.map(date => {
      const [year, month, day] = date.split('-');
      return `<li class="holiday-item"><span>${day}/${month}/${year}</span><button aria-label="Remover feriado ${day}/${month}/${year}" class="holiday-remove" data-holiday="${date}" type="button"><i aria-hidden="true" class="fas fa-xmark"></i></button></li>`;
    }).join('');
    $('scheduleHolidayEmpty').hidden = scheduleHolidays.length > 0;
    list.querySelectorAll('button[data-holiday]').forEach(button => {
      button.addEventListener('click', () => {
        scheduleHolidays = scheduleHolidays.filter(date => date !== button.dataset.holiday);
        renderScheduleHolidays();
      });
    });
  }
  if (page === 'service') {
    $('addScheduleHoliday').addEventListener('click', () => {
      const date = $('scheduleHolidayDate').value;
      if (!date) { setFeedback('Escolha uma data para adicionar o feriado.', 'error'); return; }
      if (scheduleHolidays.includes(date)) { setFeedback('Esse feriado já está na lista.', 'error'); return; }
      scheduleHolidays = [...scheduleHolidays, date].sort();
      $('scheduleHolidayDate').value = '';
      setFeedback('');
      renderScheduleHolidays();
    });
    const names = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];
    $('scheduleWeekdays').innerHTML = names.map((name, day) =>
      `<label class="settings-inline" style="min-height:34px"><input type="checkbox" value="${day}" style="width:18px;height:18px"/> ${name}</label>`).join('');
  }
  async function loadSettings() {
    setStatus('Carregando'); setFeedback(''); setEditable(false);
    try {
      const response = await (window.PrintersShell?.fetch||fetch)('/api/settings', {cache: 'no-store'});
      if (!response.ok) throw new Error(response.status === 403 ? 'Configurações disponíveis para Técnicos e Administradores.' : 'Não foi possível carregar as configurações.');
      const data = await response.json();
      for (const [scope, ids] of Object.entries(fieldMap)) {
        for (const id of ids) {
          const element = $(id), value = data[scope]?.[id];
          if (toggles.has(id)) element.checked = Boolean(value);
          else if (memberFields.has(id)) element.value = (value || []).join('\n');
          else if (value !== undefined) element.value = value;
        }
      }
      if (page === 'ldap') {
        $('ldapBindPassword').value = '';
        $('clearLdapBindPassword').checked = false;
        $('ldapBindPasswordStatus').textContent = data.access.ldapBindPasswordConfigured
          ? 'Há uma senha de bind protegida salva. Deixe vazio para mantê-la ou informe outra para substituir.'
          : 'Nenhuma senha de bind está salva. Ao salvar, ela fica protegida pelo Windows DPAPI.';
      }
      if (page === 'notifications') {
        const chatseguro = data.notifications?.chatseguro || {};
        $('chatseguroEnabled').checked = Boolean(chatseguro.enabled);
        $('companyLabel').value = chatseguro.companyLabel || '';
        $('baseUrl').value = chatseguro.baseUrl || '';
        $('senderJid').value = chatseguro.senderJid || '';
        $('recipients').value = (chatseguro.recipients || []).join('\n');
        $('eventCritico').checked = chatseguro.events?.critico !== false;
        $('eventError').checked = Boolean(chatseguro.events?.error);
        $('eventOffline').checked = Boolean(chatseguro.events?.offline);
        $('eventRecovery').checked = chatseguro.events?.recovery !== false;
        $('offlineAfterCollections').value = chatseguro.offlineAfterCollections || 2;
        $('messageTemplate').value = chatseguro.messageTemplate || '';
        $('chatseguroPassword').value = '';
        $('clearChatseguroPassword').checked = false;
        $('chatseguroPasswordStatus').textContent = chatseguro.passwordConfigured
          ? 'Há uma senha protegida salva. Deixe vazio para mantê-la ou informe outra para substituir.'
          : 'Nenhuma senha está salva. Ao salvar, ela fica protegida pelo Windows DPAPI.';
      }
      if (page === 'backup') {
        const backup = data.backup || {};
        $('backupEnabled').checked = backup.enabled !== false;
        $('backupIntervalHours').value = backup.intervalHours || 24;
        $('backupDestination').value = backup.destination || '';
        $('backupRetention').value = backup.retention || 7;
        $('backupDestinationStatus').textContent = backup.effectiveDestination
          ? `Destino efetivo: ${backup.effectiveDestination}` : '';
        const state = backup.state || {};
        $('backupLastStatus').textContent = state.lastError
          ? `Último backup falhou: ${state.lastError}`
          : state.lastSuccessAt
            ? `Último backup: ${new Date(state.lastSuccessAt).toLocaleString('pt-BR')} · ${state.lastFile || ''} · ${Math.max(1, Math.round((state.lastSizeBytes || 0) / 1024))} KB`
            : 'Nenhum backup registrado ainda.';
      }
      if (page === 'service') {
        const agenda = data.service.collectionSchedule || {};
        $('scheduleEnabled').checked = Boolean(agenda.enabled);
        $('scheduleCollectOnStart').checked = agenda.collectOnWindowStart !== false;
        $('scheduleStartTime').value = agenda.startTime || '00:00';
        $('scheduleEndTime').value = agenda.endTime || '23:59';
        scheduleHolidays = [...new Set(agenda.holidays || [])].sort(); renderScheduleHolidays();
        $('scheduleBrazilHolidays').checked = Boolean(agenda.useBrazilHolidays);
        const days = new Set(agenda.weekdays || [0,1,2,3,4,5,6]);
        document.querySelectorAll('#scheduleWeekdays input').forEach(el => { el.checked = days.has(Number(el.value)); });
        const status = data.service.collectionScheduleStatus || {};
        $('scheduleStatus').textContent = !status.enabled
          ? 'Estado atual: agenda desligada — coleta automática ativa pelo intervalo.'
          : status.activeNow
            ? 'Estado atual: dentro da janela — coleta automática ativa.'
            : `Estado atual: fora da janela — coleta automática pausada${status.nextWindowStart ? `, próxima janela em ${new Date(status.nextWindowStart).toLocaleString('pt-BR')}` : ''}.`;
      }
      if (page === 'groups') $('adminMembers').disabled = !data.access.adminMembersEditable;
      setEditable(true);
      if (page === 'backup') {
        const backup = data.backup || {};
        $('backupEnabled').checked = backup.enabled !== false;
        $('backupIntervalHours').value = backup.intervalHours || 24;
        $('backupDestination').value = backup.destination || '';
        $('backupRetention').value = backup.retention || 7;
        $('backupDestinationStatus').textContent = backup.effectiveDestination
          ? `Destino efetivo: ${backup.effectiveDestination}` : '';
        const state = backup.state || {};
        $('backupLastStatus').textContent = state.lastError
          ? `Último backup falhou: ${state.lastError}`
          : state.lastSuccessAt
            ? `Último backup: ${new Date(state.lastSuccessAt).toLocaleString('pt-BR')} · ${state.lastFile || ''} · ${Math.max(1, Math.round((state.lastSizeBytes || 0) / 1024))} KB`
            : 'Nenhum backup registrado ainda.';
      }
      if (page === 'groups') $('adminMembers').disabled = !data.access.adminMembersEditable;
      setStatus('Configurações carregadas', 'ok');
    } catch (error) {
      setEditable(false); setStatus('Acesso indisponível', 'warn'); setFeedback(error.message, 'error');
    }
  }
  function validateLdap(requireConnection = false) {
    const rawUrl = $('ldapsUrl').value.trim(), ca = $('caCertificatePath').value.trim();
    let query = $('authenticationQuery').value.trim();
    if (query && !query.endsWith('=')) { query += '='; $('authenticationQuery').value = query; }
    const filter = $('userFilter').value.trim();
    if (requireConnection && !rawUrl) return 'Informe o servidor LDAP antes de testar.';
    if (requireConnection && !$('baseDn').value.trim()) return 'Informe o DN base antes de testar.';
    if (rawUrl) {
      let parsed; try { parsed = new URL(rawUrl); } catch { return 'Informe ldap://servidor:389 ou ldaps://servidor:636.'; }
      if (!['ldap:', 'ldaps:'].includes(parsed.protocol) || !parsed.hostname || parsed.username || parsed.password || !['', '/'].includes(parsed.pathname) || parsed.search || parsed.hash) return 'Use ldap://servidor:389 ou ldaps://servidor:636, sem usuário ou senha no endereço.';
    }
    if (/^(ldap|ldaps|https?):\/\//i.test(ca)) return 'Certificado da CA espera um caminho para arquivo PEM.';
    if (query && !/^[A-Za-z][A-Za-z0-9-]*=$/.test(query)) return 'Consulta de autenticação inválida. Use um atributo seguido de =.';
    if (filter && /^[&|!]/.test(filter) && !filter.endsWith(')')) return 'Confira a expressão do filtro LDAP.';
    if ($('ldapEnabled').checked && !rawUrl) return 'Informe o servidor LDAP para ativar o login LDAP.';
    return '';
  }
  $('settingsForm').addEventListener('submit', async event => {
    event.preventDefault();
    if (page === 'ldap') { const error = validateLdap(); if (error) { setFeedback(error, 'error'); return; } }
    setFeedback('Salvando...');
    try {
      const response = await (window.PrintersShell?.fetch||fetch)('/api/settings', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(makePayload())});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Não foi possível salvar as configurações.');
      await loadSettings();
      setFeedback(result.restartRequired ? 'Configurações salvas. Algumas alterações exigem reiniciar o serviço.' : 'Configurações salvas.', 'success');
    } catch (error) { setFeedback(error.message, 'error'); }
  });
  if (page === 'https') {
    let requestId = '';
    $('generateCsr').addEventListener('click', async () => {
      $('tlsFeedback').textContent = 'Gerando solicitação...';
      try {
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/tls/csr', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({serverName: $('tlsServerName').value.trim(), organization: $('certificateOrganization').value.trim()})});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'Não foi possível gerar a CSR.');
        requestId = result.requestId; $('csrOutput').value = result.csr; $('installCertificate').disabled = false;
        $('tlsFeedback').textContent = `CSR pronta para ${result.serverName}.`;
      } catch (error) { $('tlsFeedback').textContent = error.message; }
    });
    $('installCertificate').addEventListener('click', async () => {
      $('tlsFeedback').textContent = 'Validando e instalando certificado...';
      try {
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/tls/install', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({requestId, certificate: $('signedCertificate').value})});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'Não foi possível instalar o certificado.');
        $('tlsServerName').value = result.serverName; $('tlsCertificatePath').value = result.certificatePath; $('tlsPrivateKeyPath').value = result.privateKeyPath;
        $('tlsEnabled').checked = false; $('tlsFeedback').textContent = `Certificado instalado até ${new Date(result.expiresAt).toLocaleDateString('pt-BR')}. Salve para aplicar.`;
      } catch (error) { $('tlsFeedback').textContent = error.message; }
    });
  }
  if (page === 'ldap') {
    $('testLdapConnection').addEventListener('click', async () => {
      const error = validateLdap(true); if (error) { $('ldapConnectionFeedback').textContent = error; return; }
      $('ldapConnectionFeedback').textContent = 'Testando conexão e busca...';
      try {
        const payload = makePayload();
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/ldap/connection-test', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({access: payload.access, ldapBindPassword: $('ldapConnectionTestPassword').value || payload.access.ldapBindPassword, sampleUsername: $('ldapSampleUsername').value.trim()})});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'O teste de conexão falhou.');
        $('ldapConnectionTestPassword').value = '';
        const transport = result.encrypted ? 'LDAPS' : 'LDAP sem TLS';
        $('ldapConnectionFeedback').textContent = result.sampleFound === null ? `Conexão ${transport} e bind válidos.` : result.sampleFound === 1 ? `Conexão ${transport}, bind e busca válidos.` : result.sampleFound === 0 ? 'Conexão e bind válidos, mas nenhum usuário correspondeu.' : `A busca retornou ${result.sampleFound} contas; ajuste o filtro.`;
      } catch (error) { $('ldapConnectionFeedback').textContent = error.message; }
    });
    $('testLdap').addEventListener('click', async () => {
      const error = validateLdap(true); if (error) { $('ldapFeedback').textContent = error; return; }
      $('ldapFeedback').textContent = 'Validando login e perfil...';
      try {
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/ldap/test', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({...makePayload(), username: $('ldapTestUsername').value.trim(), password: $('ldapTestPassword').value})});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'O teste de login falhou.');
        $('ldapTestPassword').value = '';
        const roles = {admin: 'Administrador', technician: 'Técnico', viewer: 'Visualização'};
        $('ldapFeedback').textContent = `Login válido. Conta: ${result.user.displayName} · perfil ${roles[result.user.role] || result.user.role}.`;
      } catch (error) { $('ldapFeedback').textContent = error.message; }
    });
    for (const id of ['authenticationQuery', 'userFilter']) $(id).addEventListener('blur', () => validateLdap(false));
  }
  if (page === 'notifications') {
    $('restoreTemplate').addEventListener('click', () => {
      $('messageTemplate').value = '\u{1F5A8}\uFE0F Printers \u00B7 {empresa}\n{eventos}\nColeta de {data} {hora}';
    });
    $('testChatseguro').addEventListener('click', async () => {
      const chatseguro = makePayload().notifications.chatseguro;
      if (!chatseguro.senderJid || !chatseguro.recipients.length) {
        $('chatseguroFeedback').textContent = 'Informe remetente e ao menos um destinatário antes de testar.';
        return;
      }
      $('chatseguroFeedback').textContent = 'Enviando mensagem de teste...';
      try {
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/chatseguro/test', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({chatseguro})});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'O teste de envio falhou.');
        $('chatseguroFeedback').textContent = `Teste enviado para ${result.sent.map(item => item.to).join(', ')}. Confira no ChatSeguro.`;
      } catch (error) { $('chatseguroFeedback').textContent = error.message; }
    });
  }
  if (page === 'service') {
    $('runCollection').addEventListener('click', async () => {
      const button = $('runCollection');
      button.disabled = true;
      $('collectionFeedback').textContent = 'Disparando coleta...';
      try {
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/collection/run', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'Não foi possível disparar a coleta.');
        $('collectionFeedback').textContent = result.started
          ? 'Coleta iniciada. Os dados são atualizados ao concluir; acompanhe pelo painel.'
          : 'Já existe uma coleta em andamento; nenhuma outra foi iniciada.';
      } catch (error) { $('collectionFeedback').textContent = error.message; }
      finally { button.disabled = false; }
    });
  }
  if (page === 'backup') {
    $('runBackup').addEventListener('click', async () => {
      $('backupFeedback').textContent = 'Gerando backup do banco...';
      try {
        const response = await (window.PrintersShell?.fetch||fetch)('/api/settings/backup/run', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
        const result = await response.json(); if (!response.ok) throw new Error(result.error || 'O backup falhou.');
        $('backupFeedback').textContent = `Backup concluído: ${result.state.lastFile} (${Math.max(1, Math.round((result.state.lastSizeBytes || 0) / 1024))} KB).`;
        await loadSettings();
      } catch (error) { $('backupFeedback').textContent = error.message; }
    });
  }
  loadSettings();
})();
