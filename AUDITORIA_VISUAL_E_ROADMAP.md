# Auditoria visual e roadmap de consistência do Printers

**Data:** 18/12/2026  
**Escopo:** 19 páginas HTML de `web/` e `web/auth_ui.js`.  
**Método:** inspeção estática dos HTML, estilos e scripts diretamente relacionados, comparados com `web/app_theme.css`, `AGENTS.md` e `DIARIO.md`. Nenhum código de interface foi alterado nesta auditoria.

## Resumo

O projeto já contém um padrão visual detalhado em `AGENTS.md` e decisões históricas em `DIARIO.md`; não encontrei um arquivo separado chamado roadmap nem uma conversa do projeto com esse conteúdo. Este documento consolida os requisitos existentes e os transforma em plano de auditoria/correção.

Os riscos mais importantes são de estado e confiança operacional: algumas páginas convertem falhas ou dados ainda não carregados em zero ou lista vazia. Também há diálogos sem gestão de foco, gráficos que não oferecem alternativa acessível completa, diferenças locais de tipografia/altura e o crédito “Made by Felps” frequentemente renderizado com contraste muito baixo. Foram identificados problemas concretos de navegação e mensagens de permissão.

A inspeção foi estática. Não havia aba do Printers aberta no navegador integrado. Por isso, aparência final do shell autenticado, alinhamentos, cores percebidas, contraste efetivo e breakpoints foram separados como validações pendentes. Um item marcado “confirmado no código” significa que a regra ou conteúdo foi encontrado no arquivo; não confirma por si só o efeito visual em execução.

## Padrão de consistência a preservar

As páginas devem compartilhar a identidade azul do Printers, o shell autenticado, navegação acessível e estados explícitos. Títulos, fontes, pesos, alturas de controles, raios, sombras, paddings e espaçamentos devem vir do tema compartilhado sempre que o componente for equivalente. Diferenças de contexto — por exemplo, a identidade ambiental do ECO ou formatos distintos de gráfico — devem ser deliberadas, limitadas e documentadas, e não surgir de estilos locais incompatíveis.

Para gráficos, adotar uma base comum de cartão e apresentação: mesmo tratamento de fundo e borda, padding, hierarquia de título, tipografia, cores estáveis por impressora, estados de carregamento/vazio/erro, legenda e interação. Eixos, unidades, tipo de visualização e detalhes do hover podem variar conforme a métrica, mas devem manter escala legível, proporções corretas, alinhamento e comportamento responsivo comuns. O relatório de consumíveis já compartilha cabeçalhos, cartões e estruturas entre os gráficos primário/comparativo; a auditoria não concluiu que todos os gráficos estejam visualmente inconsistentes. O risco comprovado é a redução do canvas em larguras pequenas, além de pontos de acessibilidade.

A ordem de correção deve priorizar interpretação correta dos dados e operação acessível. Depois, padronizar componentes compartilhados; por fim, conferir cada rota renderizada em desktop, largura intermediária e celular, com estados de sucesso, vazio e falha.

## Problemas transversais confirmados

| Prioridade | Padrão encontrado | Páginas afetadas ou exemplos | Direção de correção |
|---|---|---|---|
| Alta | Falha, carregamento ou fonte ausente pode aparecer como zero/lista vazia, em vez de indisponível. | Início, Impressoras e Consumíveis/Estoque; carregamento pouco explícito em Relatórios e formulários. | Separar visualmente carregando, erro/indisponível, vazio real e filtro sem resultado. Não inferir zero em falha. |
| Alta | Diálogos e controles têm lacunas de teclado/semântica; valores de gráficos dependem de canvas/ponteiro. | Início, Impressoras, Relatórios, Consumíveis, Trocas, ECO e formulários. | Aplicar padrão compartilhado de foco/ARIA e alternativa textual/tabular para dados de gráfico. |
| Média | “Made by Felps” aparece em muitas páginas com `opacity: .2`/cinza/tamanho pequeno; falta na página de login. | Painéis, cadastros, configurações e login. | Criar classe de rodapé compartilhada, legível no fundo real; incluir o crédito no login. |
| Média | Cabeçalho, rota ativa e erros do shell dependem da injeção de `auth_ui.js`; há exceções detectadas no próprio código. | Shell, Relatório CSV, configurações e cadastros. | Corrigir allowlist/mapeamento de rotas e erro de sessão; verificar DOM final autenticado antes de editar marcação estática. |
| Baixa/Média | Regras locais divergem do tema em escalas de texto e altura de campos/botões; algumas diferenças de grade, paleta e largura são apenas hipóteses até renderização. | Início, Consumíveis, Trocas, ECO, CSV, LDAP, HTTPS, setup e seletores. | Preferir tokens/componentes existentes; só conservar exceções com justificativa e conferência renderizada. |

## Achados por página

### Página inicial — `web/home.html`

- **Média, confirmado:** falha ao carregar o resumo chama `render(null)`; os indicadores e listas podem ser desenhados como vazios/zero junto de uma mensagem de erro. Isso pode parecer ausência confirmada de alertas ou críticos.
- **Média, confirmado:** trocas sem data conhecida são ordenadas usando `date` ausente como zero, em vez de usar `registeredAt` para ordenação.
- **Média, confirmado:** o percentual dentro do anel de toner está em elemento `aria-hidden`; impressora e previsão são anunciadas, mas o nível percentual não.
- **Média, confirmado:** o diálogo não implementa contenção de foco para `Tab`/`Shift+Tab`.
- **Baixa, confirmado no CSS:** cartões locais usam `padding: 1.2rem 1.3rem` e raio de 15px, prevalecendo sobre medidas/tokens compartilhados. Conferir se a diferença é intencional.
- **Validação visual pendente:** legibilidade do SVG/anéis com muitos itens, nomes longos e larguras 320–520px; contraste e alinhamento real dos cartões.

### Painel de impressoras — `web/printer_dashboard.html`

- **Média, confirmado:** o carregamento é escondido antes do fetch; falhas vão apenas ao console e os indicadores começam em zero. Falha, carga, frota vazia e filtros sem resultado não ficam distintos.
- **Média, confirmado:** a classe de cor do selo pode vir do status recalculado e o texto do `printer.status` original, criando selo vermelho com rótulo de conexão/alerta.
- **Baixa, confirmado:** breadcrumb diz “Relatórios”, mas o título e a navegação ativa são “Impressoras”.
- **Média, confirmado:** indicadores clicáveis são `div` sem semântica/foco de botão; checkboxes não têm nomes acessíveis explícitos; modal de status não declara papel/nome modal nem nome acessível no fechamento.
- **Baixa, confirmado:** crédito do rodapé com cinza, opacidade 0,2 e fonte 12px.
- **Validação visual pendente:** shell autenticado e recuos; dialogs em viewport baixo; rodapé e responsividade. O canvas de status está oculto dentro de detalhes e não constitui um gráfico visível do painel padrão.

### Relatórios de consumíveis — `web/consumables_dashboard.html`

- **Média, confirmado:** canvas de gráficos usa largura lógica mínima de 600px com fonte fixa de 12px e é reduzido para caber em celular; rótulos/eixos podem ficar pequenos.
- **Média, confirmado:** não há indicador explícito de carregamento durante a obtenção do índice e das partições.
- **Média, confirmado:** canvas não tem alternativa textual/tabular para consultar valores sem ponteiro/visualização.
- **Baixa, confirmado:** modal de filtros não contém/restaura foco, embora modal de detalhes tenha restauração melhor.
- **Baixa, confirmado:** botões de período mudam apenas classe visual, sem atualizar `aria-pressed`.
- **Baixa, confirmado:** crédito do rodapé apagado por cor/opacidade/tamanho.
- **Validação visual pendente:** coluna/linha/anel mensal/radar e comparativo em celular; alinhamento do plot com legendas de comprimentos diferentes; renderização do carregamento; foco e rodapé.

### Consumíveis e estoque — `web/toner_dashboard.html`

- **Média, confirmado:** `readJson` absorve falha e retorna arrays vazios; totais tornam-se zero e tabelas mostram vazio, podendo ocultar indisponibilidade de catálogo, pools ou análises.
- **Média, confirmado:** modais não implementam contenção nem retorno explícito de foco ao acionador.
- **Baixa, confirmado:** título “Compras cadastradas e usos atribuídos” usa 1,08rem, menor que o padrão compartilhado de 1,2rem.
- **Validação visual pendente:** tabela/toolbar, shell e estados por fonte; diálogos em diferentes larguras e contraste do crédito.

### Histórico de trocas — `web/trocas_dashboard.html`

- **Média, confirmado:** modal de filtros foca campo ao abrir, mas não contém/restaura foco ao fechar.
- **Baixa, confirmado:** título e cabeçalho de coluna ficam abaixo das escalas tipográficas compartilhadas.
- **Baixa, confirmado:** rodapé tem opacidade 0,2 e fonte pequena.
- **Baixa, confirmado:** tabela não tem `caption`/nome acessível próprio e cabeçalhos não declaram `scope`.
- **Média, pendente de execução:** verificar se o shell autenticado injetado substitui adequadamente o cabeçalho local, sem duplicação.
- **Validação visual pendente:** shell final, filtros, tipografia, tabela e modal por teclado em viewport estreito.

### Painel ECO — `web/eco_dashboard.html`

- **Média, confirmado:** botões de período atualizam classe `active`, mas não comunicam seleção por `aria-pressed` ou equivalente.
- **Baixa, confirmado:** `.eco-scope-pill` não tem regra de estilo local ou compartilhada encontrada.
- **Baixa, confirmado:** texto contém repetição “pela pela empresa”.
- **Baixa, confirmado:** rodapé com baixo contraste por opacidade 0,2.
- **Baixa, provável:** botões de período têm 36px enquanto outros controles têm 42–46px; botão primário verde diverge do azul comum. Pode ser uma exceção intencional da seção ECO.
- **Baixa, provável:** paleta verde dominante pode contrastar com identidade azul comum; requer decisão visual contextual.
- **Baixa, confirmado:** região `aria-live` do destaque rotativo pode atualizar a cada 5 segundos; `prefers-reduced-motion` remove transição, mas não pausa rotação.
- **Validação visual pendente:** paleta, controles, integração do shell, breakpoints, foco e rotação/leitor de tela. Não há gráfico nesta página.

### Cadastro de impressora — `web/printer_add.html`

- **Média, confirmado:** seletor de pool não está associado a rótulo acessível.
- **Média, confirmado:** fabricante inicia vazio; opções carregam assincronamente sem estado visível e o botão pode continuar ativo.
- **Baixa, confirmado:** rodapé com opacidade 0,2 e fonte pequena.
- **Baixa, provável:** cartão tem largura máxima de 920px sem centralização horizontal explícita; conferir em monitor largo.
- **Validação visual pendente:** posição do cartão, shell, breakpoints e mensagens de carregamento.

### Cadastro de consumível — `web/consumable_add.html`

- **Baixa, confirmado:** formulário inicia selects vazios sem estado explícito de carregamento; quando a impressora não monitora consumíveis, falta explicação ligada ao seletor.
- **Baixa, confirmado:** rodapé com contraste muito baixo.
- **Baixa, pendente de execução:** marcação `aria-current` local aponta para o painel, não para a rota de cadastro; verificar como o injetor do shell a transforma.
- **Validação visual pendente:** shell autenticado, largura, foco, rodapé e catálogo lento/falho/vazio.

### Cadastro de troca — `web/exchange_add.html`

- **Média, confirmado:** catálogo e histórico são carregados sem indicação visível de espera ou bloqueio do envio; selects começam vazios.
- **Média, pendente de execução:** cabeçalho local pode divergir do shell autenticado caso não seja substituído como esperado.
- **Pontos positivos:** rótulos, mensagem de erro, status acessível, sem data conhecida e Voltar estão presentes.
- **Validação visual pendente:** DOM final autenticado, controles e botões em tela estreita.

### Geração de relatório CSV — `web/consumables_report.html`

- **Média, confirmado:** se o fetch falha, status mostra erro, mas os dois seletores permanecem em “Carregando…” e download segue desabilitado.
- **Média, confirmado:** rota `consumables_report.html` não corresponde ao link “Relatórios” na lógica de `aria-current` do shell; o cabeçalho estático é substituído, então a rota pode ficar sem item ativo.
- **Baixa, confirmado:** controles locais usam fonte 0,9rem e altura mínima 44px, abaixo do corpo/medida padrão de controles do tema.
- **Baixa, confirmado:** rodapé com baixa opacidade.
- **Validação visual pendente:** falhas do índice/partições, breakpoints 701–760px, teclado, shell e estado vazio.

### Índice de configurações — `web/settings.html`

- **Baixa, confirmado:** mensagem de pesquisa vazia não é anunciada como região de status.
- **Baixa, confirmado:** crédito do rodapé com opacidade 0,2.
- **Pontos positivos:** cartões, foco e título seguem padrões do tema; grade responsiva.
- **Validação visual pendente:** cartões e shell entre 320px e desktop.

### Configurações do serviço — `web/settings_servico.html`

- **Baixa, confirmado:** mensagem de HTTP 403 informa que Técnicos e Administradores podem acessar configurações; a regra do projeto restringe Configurações a Administradores.
- **Baixa, confirmado:** rodapé com contraste insuficiente.
- **Baixa, pendente de execução:** `aria-current` estático aponta ao índice; verificar DOM final injetado.
- **Validação visual pendente:** shell e formulário em largura intermediária/estreita.

### Configurações HTTPS — `web/settings_https.html`

- **Baixa, confirmado:** rodapé com opacidade 0,2.
- **Baixa, provável:** textarea PEM ocupa apenas uma coluna da grade em tela larga; avaliar se a largura é suficiente.
- **Pontos positivos:** labels, feedback e estados de erro/carregamento estão estruturados.
- **Validação visual pendente:** largura de PEM, shell e foco.

### Configurações LDAP — `web/settings_ldap.html`

- **Baixa, confirmado:** mensagem 403 incorreta sobre acesso por Técnicos.
- **Baixa, confirmado:** campos LDAP têm alturas de 42px, campos de teste 44px e tema geral 46px.
- **Validação visual pendente:** alinhamento renderizado entre linhas e breakpoints.

### Grupos e perfis — `web/settings_grupos.html`

- **Média, confirmado:** texto de ajuda e resposta 403 informam que Técnicos podem acessar Configurações, contra a regra de Administrador apenas.
- **Baixa, confirmado:** rodapé com opacidade 0,2.
- **Validação visual pendente:** shell, formulário de duas colunas e foco das textareas.

### Perfis de seletores — `web/settings_selectors.html`

- **Baixa, confirmado:** rodapé apagado.
- **Baixa, confirmado:** o botão Salvar fica desabilitado no carregamento, mas não há estilo visual explícito para `.btn:disabled` no tema.
- **Baixa, provável:** grade mantém duas colunas até 760px; com sidebar expandida em janelas de 761–900px, a largura útil pode ficar apertada.
- **Validação visual pendente:** sidebar expandida, cards/campos e botão desabilitado.

### Login e primeiro acesso — `web/login.html` e `web/setup.html`

- **Baixa, confirmado:** `login.html` não inclui “Made by Felps” embora possua estilo `.auth-footer`; `setup.html` inclui.
- **Baixa, confirmado:** `setup.html` usa cor e dimensões/raio de cartão diferentes do login e do token azul compartilhado.
- **Validação visual pendente:** comparar as duas páginas em larguras desktop, intermediária e estreita.

### Navegação autenticada — `web/auth_ui.js` e `web/sidebar.html`

- **Média, confirmado:** resposta não-OK de `/api/auth/me` que não seja 401 retorna sem limpar `printers-shell-pending` ou mostrar estado de recuperação; pode deixar shell incompleto.
- **Baixa, confirmado:** `settings_selectors.html` está fora da lista de rotas SPA e pode recarregar o documento, em vez de seguir navegação interna.
- `sidebar.html` não teve achados específicos reportados; a auditoria registrou rótulos acessíveis e estrutura compartilhada. A apresentação final depende de conferir o shell renderizado.
- **Validação visual pendente:** sidebar recolhida/expandida, rolagem em viewport baixo, rota atual e erro 5xx.

## Estado da execução e continuidade

Atualizado em 18/12/2026 após a publicação da Fase 2.

### Fase 2 concluída

A Fase 2 foi portada e publicada na branch [`printers44-fase2-acessibilidade`](https://github.com/salazharS/printers/tree/printers44-fase2-acessibilidade). O commit de código é `7cf5725ab19d6536b1c9e272cb2df6c96c183d2c`, baseado na `main` `cbd88138ac1f094da6d7e99220c7f12b195bf7b7`. A `main` não foi alterada.

Foram aplicados os itens da Fase 2: gestão de foco nos diálogos, semântica e nomes acessíveis para controles, alternativas consultáveis para dados dos gráficos, estados de seleção dos períodos e mensagens acessíveis de carregamento/processamento. O diff publicado altera 14 arquivos. `web/consumable_add.html` e `web/exchange_add.html` já continham na `main` os estados de formulário previstos e não precisaram de alterações adicionais.

`node --check` passou nos seis scripts JavaScript alterados. `git show --check` passou com a configuração de whitespace compatível com CRLF do checkout Windows. Não houve validação visual em navegador nem execução de suíte completa ou build; nenhuma coleta foi executada e o serviço não foi alterado. A revisão visual e os testes renderizados continuam no escopo da Fase 4.

### Próximos passos para outro agente

1. Leia `AGENTS.md` e este roadmap antes de editar. Consulte a branch remota `printers44-fase2-acessibilidade` e use o HEAD atual dela como base se a Fase 2 ainda não tiver sido incorporada à `main`; se já tiver sido incorporada, use a `main` atualizada. Crie uma branch separada para a Fase 3.
2. Faça somente os seis itens da Fase 3 abaixo. Confirme no código a intenção de navegação interna para `settings_selectors.html` antes de incluí-la na SPA.
3. Não inicie a Fase 4 até concluir a Fase 3. Preserve alterações locais que não pertençam à fase autorizada e publique apenas os arquivos da fase em questão.
4. Não execute coleta real nem pare/reinstale o serviço. Use servidor HTTP para testes; não use `file://`.

A cópia local de trabalho foi devolvida a `master` no commit `2006a3b45fb6736967c5e894e5fd1df3f6070719`. Ela mantém alterações preexistentes em `DIARIO.md`, `tools/install_service.ps1`, `tools/update_service.ps1`, `web/auth_ui.js`, `web/home.html`, `web/printer_dashboard.html` e `web/toner_dashboard.html`, além de `.manus/` e deste roadmap. Essas alterações não pertencem ao commit da Fase 2; preserve-as ao trocar de branch.

## Roadmap de correção

### Fase 1 — Integridade dos estados e das falhas

1. Corrigir Início, Impressoras e Consumíveis/Estoque para que falha de fonte não se transforme em zero ou ausência confirmada.
2. Adicionar estados de carregamento e bloquear ações dependentes da inicialização nos formulários de impressora, consumível e troca.
3. Em Relatórios CSV, trocar “Carregando…” por indisponibilidade nos filtros afetados após falha e manter download desabilitado.
4. Ordenar trocas sem data conhecida por `registeredAt`, sem alterar o rótulo “Sem data conhecida”.
5. Fazer rótulo e cor dos selos no painel de impressoras derivarem do mesmo estado visual; corrigir breadcrumb para Impressoras.

**Aceite:** carregando, erro, vazio real e sem resultados de filtro são distinguíveis; ausência/falha não vira zero; as trocas mantêm data desconhecida; texto e cor do status concordam.

### Fase 2 — Acessibilidade de teclado e dados visuais (concluída)

1. Implementar ciclo de foco comum para modais: foco inicial, contenção em Tab/Shift+Tab, Escape e retorno ao acionador.
2. Corrigir semântica/nome/foco de indicadores, checkboxes, modal de status e seletor de pool apontados neste relatório.
3. Expor o percentual do anel da home em texto acessível e criar alternativa textual/tabular aos gráficos de canvas; oferecer navegação sem ponteiro aos valores essenciais.
4. Sincronizar `aria-pressed` nos períodos de ECO e Relatórios; anunciar mudanças relevantes sem repetir atualizações automáticas a cada poucos segundos.
5. Garantir estado de status acessível para a busca vazia de configurações e estados dinâmicos dos formulários.

**Aceite:** todos os diálogos podem ser operados sem mouse sem perder o foco; controles comunicam nome/função/estado; dados essenciais dos gráficos são consultáveis por tecnologia assistiva.

### Fase 3 — Shell, conteúdo e tokens compartilhados (pendente; não iniciada)

1. Tratar erro não-401 de `/api/auth/me` e incluir a rota `settings_selectors.html` na navegação SPA, se confirmada a intenção de navegação interna.
2. Mapear a página de relatório CSV ao item “Relatórios” para `aria-current`; conferir também as rotas de cadastro e configurações no shell final.
3. Corrigir as mensagens de permissão de Configurações para Administrador apenas.
4. Corrigir o texto duplicado no ECO; criar classe única de rodapé legível para todas as páginas e completar o login.
5. Alinhar fontes, alturas de controles, padding e raio dos componentes equivalentes com tokens existentes. Não remover variações temáticas deliberadas sem decisão; revisar ECO e setup após comparação visual.
6. Criar uma base comum para cartões de gráfico — título, padding, área de plot, tipografia, legenda, vazio/erro, foco e hover. Adaptar canvas à largura CSS disponível, reduzindo densidade de rótulos conforme o viewport.

**Aceite:** shell autenticado marca a página/seção correta sem duplicação; mensagens de permissão refletem autorização do servidor; componentes equivalentes usam as mesmas escalas ou exceções documentadas; gráficos preservam estrutura comum mesmo com formatos distintos.

### Fase 4 — Verificação renderizada e regressões (pendente)

1. Abrir todas as rotas com sessão autorizada e validar cabeçalho, sidebar, identidade, Sair, `aria-current` e recuos com sidebar expandida/recolhida.
2. Conferir desktop, larguras intermediárias e 320–600px; testar viewport baixo e rolagem de diálogos.
3. Simular carregamento lento, erro HTTP/JSON e dados realmente vazios em cada painel e formulário.
4. Comparar gráficos da home e dos relatórios em cartões equivalentes; validar área de plotagem, eixo/unidades, cores estáveis, legenda, escala real, hover e comportamento sem ponteiro.
5. Testar teclado/leitor de tela, redução de movimento, foco, rodapé e contraste.
6. Reexecutar testes pertinentes, validar JavaScript/CSS e servir a cópia por HTTP em modo web-only; nunca usar `file://` nem executar coleta real como validação.

**Aceite:** pendências visuais são confirmadas ou descartadas com evidência renderizada; nenhum conteúdo é cortado ou desalinhado nos viewports testados; estados e navegação não regridem.

## Inventário de cobertura

| Arquivo/página | Achados reportados | Ponto principal |
|---|---:|---|
| `web/home.html` | 5 | Falha apresentada como zero; ordem sem data e acessibilidade do anel/modal. |
| `web/printer_dashboard.html` | 6 | Carregamento/falha, status incoerente, breadcrumb e controles/modais. |
| `web/consumables_dashboard.html` | 6 | Canvas pequeno em celular, sem alternativa, carregamento/foco/seleção. |
| `web/toner_dashboard.html` | 3 | Falhas viram zero/vazio; modais e escala de título. |
| `web/trocas_dashboard.html` | 5 | Foco do modal, tipografia, rodapé e semântica da tabela. |
| `web/eco_dashboard.html` | 7 | Seleção não anunciada, rodapé, texto, rotação; paleta/altura a conferir. |
| `web/printer_add.html` | 4 | Pool sem nome acessível e carregamento de fabricantes. |
| `web/consumable_add.html` | 3 | Estado inicial sem opções e rodapé; `aria-current` requer execução. |
| `web/exchange_add.html` | 2 | Catálogo/histórico sem estado de carregamento; shell a validar. |
| `web/consumables_report.html` | 4 | Filtros ficam em carregamento após falha e rota sem `aria-current`. |
| `web/settings.html` | 2 | Mensagem vazia dinâmica e contraste do crédito. |
| `web/settings_servico.html` | 3 | Mensagem 403 imprecisa, rodapé e rota ativa pendente. |
| `web/settings_https.html` | 2 | Rodapé e largura de PEM provável. |
| `web/settings_ldap.html` | 2 | Mensagem 403 e alturas de campos diferentes. |
| `web/settings_grupos.html` | 2 | Permissões contraditórias e rodapé. |
| `web/settings_selectors.html` | 3 | Rodapé, botão desabilitado e breakpoint provável. |
| `web/login.html` | 1 | Falta rodapé exigido. |
| `web/setup.html` | 1 | Diferença de identidade/cartão em relação ao login. |
| `web/sidebar.html` | 0 | Nenhum achado específico; requer conferência do shell renderizado. |
| `web/auth_ui.js` | 2 | Erro de sessão deixa shell pendente; rota fora da SPA. |

A contagem é a dos achados atribuídos pelos auditores; hipóteses e verificações listadas sem classificação de achado não foram somadas. A página de setup/login aparece em uma mesma auditoria, mas os pontos foram separados por arquivo neste inventário.

## Limites desta auditoria

Não foi possível abrir uma página no navegador integrado nem conferir um estado autenticado renderizado. Os achados descritos como confirmados no código precisam de teste de apresentação quando o efeito depender de CSS, shell ou dados reais. Os itens marcados como prováveis ou pendentes não devem ser tratados como defeitos até a conferência.

Não foi iniciada coleta, não foram lidos inventário ou configurações operacionais, e nenhuma página/código de produção foi editado durante a auditoria. Este documento é o relatório e o roadmap recuperado.
