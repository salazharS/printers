# Guia do projeto Printers para agentes

Este arquivo descreve a arquitetura e as regras estáveis da cópia Printers. Leia-o antes de alterar coletores, serviço, armazenamento, estoque, previsões ou páginas. Confirme no código desta pasta qualquer comportamento marcado como compatibilidade ou limitação. A 4.4 é independente da 4.3: não transporte inventário, credenciais, histórico ou outros dados operacionais entre versões sem autorização.

O projeto e sua operação usam português brasileiro. Preserve textos de interface, mensagens de terminal e documentação em pt-BR, mantendo em inglês identificadores de código, estados de esquema e mensagens nativas dos equipamentos quando necessário.

## 1. Objetivo e arquitetura

Printers4.4 monitora uma frota por consultas HTTP feitas por Python. O coletor persiste retratos, leituras de consumíveis e eventos de troca em JSON. Um serviço Windows chamado printers hospeda as páginas locais, fornece uma API para cadastros e executa a coleta no início e em intervalos configurados. Páginas HTML/CSS/JavaScript apresentam dados persistidos; regras de negócio ficam no backend Python e nos JSONs calculados.

Não há banco relacional nem framework JavaScript. O serviço usa a biblioteca HTTP da linguagem Python e exige sessão autenticada para páginas, dados e APIs. config/service_config.json.webHost determina a interface de escuta. Temporariamente, o login remoto também é aceito por HTTP para facilitar a implantação; tráfego HTTP não criptografa senha ou sessão. Preserve a validação de origem e dos nomes de host autorizados. Proteja certificado, chave privada e config/local_users.json por ACLs do Windows; não exponha valores de credenciais em documentação, logs ou respostas.

Fluxo principal:

    config/printer_data.json + config/printer_credentials.txt
        -> printers44/printers_app.py / worker periódico
        -> printers44/printer_collector.py
        -> HTTP das impressoras
        -> toner, monitor, manutenção, contador e status
        -> latest.json por impressora
        -> printers44/history_storage.py: leituras e eventos de troca
        -> printers44/inventory_storage.py: pools de compras e baixas
        -> printers44/toner_analyzer.py: análise por impressora
        -> printers44/home_summary.py: resumo derivado
        -> páginas HTML servidas pelo mesmo serviço

A conectividade apresentada deriva da resposta da coleta HTTP. Não há página, endpoint ou processo separado de Availability/ping nesta versão. Não reintroduza um fluxo separado sem decisão explícita de arquitetura.

## 2. Regras de integridade

- Erro de rede, login, resposta HTTP ou leitura nunca significa nível de consumível igual a zero. Falha não é consumo.
- Mantenha separados o erro de coleta (errorMessage/status), o estado operacional do monitor (monitorStatus) e os percentuais coletados.
- O histórico aceita somente amostras online ou alerta, sem errorMessage e com níveis numéricos entre 0 e 100.
- Não use o contador total da impressora como se fosse específico de cada suprimento. Só calcule páginas de ciclo quando houver contador da troca anterior do mesmo consumível e contador da troca atual.
- Ausência de contador-base resulta em ciclo desconhecido. Não substitua silenciosamente a base ausente pela primeira observação conhecida.
- Preserve serial, consumableKey, identidade do evento, deduplicação, lock, migrações, arquivos de origem e gravações atômicas. Inicialização normal não é motivo para limpar ou reorganizar histórico.
- Estoque compatível é associado por chave do consumível, modelo compatível, data da compra e evento. Toner, tambor, fusor e demais suprimentos não são intercambiáveis.
- printers44/toner_analyzer.py é fonte dos estados de compra e das fórmulas. HTML pode formatar e filtrar os resultados, mas não deve reproduzir essas regras.
- Todas as páginas protegidas, rotas de dados, cadastros e configurações exigem sessão; as únicas respostas sem sessão são login/configuração inicial e GET /api/theme.css, que contém somente cores validadas. As permissões são conferidas no servidor. Não reintroduza rotas de escrita sem autorização.
- Sessões LDAP revalidam o perfil pelas listas atuais do Printers em cada requisição protegida. Remoção de uma lista invalida a sessão na próxima navegação/chamada; não consultar o AD novamente para essa regra, pois os perfis são listas locais do Printers.
- A autenticação do diretório aceita `ldap://` sem criptografia e `ldaps://` com validação de certificado. Recomende LDAPS; LDAP simples expõe senhas e consultas na rede. Quando configurada, uma conta de serviço faz bind para pesquisar a pessoa no Base DN/filtro; a senha digitada pela pessoa é validada em um segundo bind usando o DN encontrado. A senha da conta de serviço é protegida no servidor pelo DPAPI do Windows e nunca é devolvida à página ou gravada em JSON; a senha pessoal nunca é persistida. A pesquisa de login usa `authenticationQuery` (atributo seguido de `=`). Preserve o modo de busca anônima quando `ldapBindUsername` estiver vazio. Base DN e domínio são configurações editáveis, sem valores de domínio codificados no fluxo. Os grupos Visualização, Técnico e Administrador são gerenciados pelo Printers com logins AD (`viewerMembers`, `technicianMembers`, `adminMembers`), não são grupos `memberOf` do AD; Administrador só recebe atribuição explícita.
- Não copie valores de config/config.json, IPs, seriais, nomes operacionais ou registros de data/ para documentação pública, exemplos ou logs.
- Não execute coleta real durante leitura, documentação ou teste de software. A coleta acessa equipamentos e altera retratos, leituras, eventos e análises.
- Mantenha os arquivos de 4.4 nesta pasta. Não use a cópia 4.3 como destino ou fonte de dados.

## 3. Arquivos de configuração e caminhos

A raiz operacional contém printers44.exe, config/, data/, web/ e o pacote printers44/. Em execução congelada, printers44.printers_app.app_root() e printers44.history_storage.project_path() apontam para a pasta do executável; em desenvolvimento apontam para a pasta do módulo. Configurações mutáveis ficam em config/ e dados persistentes em data/. O pacote de páginas em web/ é servido da pasta web/ empacotada no diretório temporário PyInstaller quando congelado.

- config/printer_data.json: inventário ativo usado pela coleta e pelos cadastros.
- config/config.json: nomes opcionais das variáveis de ambiente das credenciais HTTP; não contém senhas.
- config/printer_credentials.txt: credenciais HTTP protegidas pelo DPAPI de máquina, em formato texto cifrado; ACL limitada a SYSTEM e Administradores.
- config/printer_selectors.json: perfis de fabricantes e todos os seletores/padrões da coleta; tela de configuração salva neste arquivo.
- config/service_config.json: intervalo, interface, porta, nome do certificado e ativação/caminhos de HTTPS.
- config/access_config.json: LDAPS, Base DN, mapeamento de atributos e grupos/perfis; não armazena senha.
- config/theme_config.json: paleta global de interface, sem credenciais; gravada somente por Administrador.
- config/local_users.json: hashes de contas locais; criado no primeiro acesso e nunca contém senha em texto claro.
- config/config.example.json, config/service_config.example.json e config/access_config.example.json: modelos sem dados operacionais.
- data/history/: retratos atuais, índice, leituras, eventos e análises por impressora.
- data/inventory/: pools de compra compartilhados ou exclusivos por modelo e índice derivado.
- data/inventory/printer_pools.json: grupos nomeados da frota e seus seriais associados.
- data/home_summary.json: resumo gerado para a página inicial.
- data/logs/printers-service.txt: log rotativo do serviço.
- data/logs/coleta-erros.txt: detalhes técnicos das falhas de coleta, fora da interface.

config/config.json, config/printer_credentials.txt, config/service_config.json, config/access_config.json, config/theme_config.json, config/local_users.json, config/printer_data.json, data/, collected_data.json e artefatos em .build/ são locais/gerados e estão no .gitignore. Não os versionar. Não grave credenciais no executável nem nos arquivos de exemplo.

Estrutura mantida na raiz do projeto:

    printers44.exe                 # artefato de execução do serviço
    printers44/                     # código Python da aplicação
    web/                            # páginas HTML/CSS empacotadas
    tools/                          # build, scripts do serviço e dependências de build
    config/                         # inventário, configurações locais e exemplos
    data/                           # histórico, estoque, análises e logs
    tests/                          # suíte automatizada

As páginas ficam em web/ no código-fonte. O servidor publica os nomes das páginas na raiz HTTP e os arquivos de data/ pelas rotas estáticas existentes.

## 4. Serviço, API e páginas

printers44/printers_app.py reúne servidor HTTP, rotas JSON, worker periódico, logging e integração com o Service Control Manager. A porta padrão é 8964; o intervalo padrão da coleta é 60 minutos, com mínimo de 5. O worker executa uma coleta imediatamente ao iniciar e depois espera o intervalo. Ao encerrar o serviço, sinalize o worker e feche o servidor. Não instale, pare ou altere o serviço Windows em validação automatizada.

Rotas implementadas:

| Método e caminho | Função |
|---|---|
| GET /api/health | Confirma que o servidor responde e informa a porta ativa. |
| GET /api/auth/status e POST /api/auth/login | Informa o estado de configuração e autentica conta local ou AD; login remoto por HTTP está liberado temporariamente. |
| POST /api/auth/setup | Cria o primeiro administrador local somente a partir do próprio servidor, com senha de pelo menos 14 caracteres. |
| GET /api/auth/me e POST /api/auth/logout | Consulta a sessão atual e encerra a sessão. |
| GET /api/settings e POST /api/settings | Consulta e grava configurações de serviço, HTTPS, diretório e grupos locais; requer Administrador e POST exige mesma origem. |
| GET /api/settings/theme e POST /api/settings/theme | Consulta e grava presets ou paleta personalizada em config/theme_config.json; requer Administrador e POST exige mesma origem. |
| GET /api/theme.css | Serve publicamente uma folha somente visual para estilizar também login/configuração inicial; não inclui dados operacionais nem credenciais. |
| POST /api/settings/ldap/test | Testa LDAP/LDAPS, credenciais e perfil resultante das listas internas, sem salvar a senha nem persistir as configurações em edição. |
| POST /api/settings/ldap/connection-test | Testa LDAP/LDAPS e bind da conta de serviço, com pesquisa opcional, sem validar perfil. |
| POST /api/settings/tls/csr e /api/settings/tls/install | Gera CSR com chave privada local protegida e valida/instala a cadeia assinada para o nome solicitado. |
| GET /api/catalog | Retorna a frota ativa, grupos nomeados da frota, consumíveis monitorados e unidades disponíveis com seu destino de estoque. |
| GET /api/stock | Retorna as unidades disponíveis. |
| GET /api/replacements | Retorna o histórico de trocas por impressora. |
| GET / e páginas HTML/CSS | Serve web/home.html na raiz e os recursos estáticos empacotados ou presentes na raiz do projeto. |
| GET /data/... | Serve JSON local sob data/, incluindo manifesto, retratos, leituras, eventos, pools e análises usados pelas páginas. |
| POST /api/printers | Valida e cadastra impressora por register_printer.register_printer; associa a um pool existente, cria um pool nomeado ou deixa sem pool. |
| POST /api/printers/update | Atualiza dados da impressora e sua associação a um pool, preservando serial e identidade do histórico. |
| POST /api/printers/remove | Remove impressora do inventário ativo e do índice corrente; também limpa uma entrada órfã presente somente no índice. Preserva os arquivos históricos e atualiza o resumo da home. |
| POST /api/consumables | Valida suprimento monitorado e registra compra em pool nomeado da frota ou para uma impressora específica; tenta regenerar a análise. |
| POST /api/stock/movement | Baixa unidade disponível por consumo compatível ou descarte; regenera a análise. |
| POST /api/stock/update | Atualiza marca, modelo/SKU, valor, data de compra e destino de estoque de uma unidade disponível, mantendo sua identidade e validando compatibilidade com o pool ou impressora escolhidos. |
| POST /api/replacements/manual | Registra troca de consumível com data conhecida ou explicitamente desconhecida; ausência de contador mantém o ciclo sem base. |
| POST /api/replacements/manual/update e /api/replacements/manual/delete | Altera ou remove somente eventos manuais pelo eventId, reconcilia baixas de estoque vinculadas e atualiza as análises. |

O handler aceita corpos JSON de até 1 MB (16 KB para login/setup). Erros de validação retornam HTTP 400; falhas não tratadas são registradas e retornam HTTP 500. Não permita que JavaScript altere arquivos locais diretamente: alterações devem passar pelas rotas e funções de domínio.

A autenticação usa sessão aleatória em memória, cookie HttpOnly/SameSite=Strict, expiração após 2 horas sem atividade e limite absoluto de 24 horas. Em HTTPS usa o prefixo `__Host-` e a flag Secure; sessões são invalidadas ao reiniciar o serviço. POSTs exigem origem idêntica. Visualização só lê; Técnico pode operar dados; somente Administrador vê e acessa Configurações. Todos os limites são aplicados no servidor, não apenas na interface.

A conta local inicial é criada no assistente de primeiro acesso, acessível apenas pelo próprio servidor; não existe senha padrão. Sua senha é armazenada com PBKDF2-HMAC-SHA256, salt aleatório e 600.000 iterações. A autenticação de diretório aceita LDAP simples ou LDAPS; prefira LDAPS, pois LDAP simples não criptografa credenciais. A conta de serviço LDAP, quando usada, pesquisa a conta; a senha individual é validada por bind separado no DN da pessoa. A senha de serviço é protegida pelo DPAPI do Windows sob a identidade do serviço, e a senha pessoal nunca é persistida. Configure consulta, filtro, atributos e DN base pela tela. Os grupos internos do Printers associam logins AD aos perfis Visualização, Técnico e Administrador. Se qualquer lista tiver membros, somente contas listadas podem entrar; o perfil padrão só vale quando as três listas estão vazias. Administrador exige associação explícita. Somente Administradores veem ou abrem Configurações. Contas locais existentes são administradoras.

Sem HTTPS, login local e remoto por HTTP são aceitos temporariamente. Tráfego HTTP não criptografa senha ou sessão. A tela pode gerar uma CSR, manter a chave privada no servidor com ACL restrita, e validar SAN, prazo e correspondência da chave ao instalar a cadeia assinada. A CA e sua raiz de confiança continuam sendo administradas pela organização; os computadores clientes precisam confiar nela. Após instalação, habilitar HTTPS e reiniciar aplica o certificado. Restrinja por ACL NTFS `config/local_users.json` e a chave privada ao serviço e aos administradores. Não exponha chave privada, credenciais nem valores sensíveis em respostas ou logs.

Páginas de entrada:

- web/login.html e web/setup.html: login local/LDAPS e criação única do administrador local; o serviço injeta a folha pública somente visual de tema; não disponibilize a configuração inicial fora do próprio servidor.
- web/auth_ui.js e web/sidebar.html: compartilham o shell autenticado entre páginas, fazem navegação interna sem recarregar o documento, alternam e memorizam a barra lateral, mostram identidade/perfil e encerram sessão. Apenas Administrador recebe o link Configurações. O script é injetado no head pelo serviço: reserve ali a geometria inicial em `html.printers-shell-pending`, carregue a sessão e insira o fragmento antes do cabeçalho recebido como argumento; só então ative `body.has-sidebar` e remova o estado pendente. Assim refresh não anima nem desloca o conteúdo enquanto autenticação e fragmento carregam. Na navegação SPA, limite esperas de scripts externos, remova modais portados diretamente para `body`, reaplique os scripts da página e aborte listeners globais anteriores. Modais ficam acima do cabeçalho e da barra lateral.
- web/settings.html: índice de configurações em cards que navegam para settings_servico.html, settings_https.html, settings_ldap.html, settings_grupos.html, settings_selectors.html e settings_tema.html; cada tela mantém fluxo próprio. Não reintroduza expansão de card ou botão de recarga. Todas as páginas settings_* e APIs de configuração, incluindo gravação de perfis de fabricante e tema, exigem Administrador. O endereço antigo settings_dashboard.html redireciona para o índice.
- web/settings_tema.html e web/settings_theme.js: presets Printers, Oceano, Grafite, Floresta, Roxo, Amarelo e Laranja, edição das oito cores da identidade e prévia; sucesso (#16845b), atenção (#f39c12) e erro (#c43d3d) são fixos no padrão Printers e também impostos pela validação do servidor. Validação/persistência no servidor em config/theme_config.json. Ao salvar, aplique as variáveis CSS à página atual sem recarga e atualize a folha compartilhada; novas navegações e as telas públicas de login/configuração inicial recebem o tema salvo pela folha somente visual. O antigo preset viva é carregado como Personalizado para preservar as cores de identidade salvas, mas não volta a ser opção. O CSS não altera regras operacionais nem as cores estáveis de séries de impressoras nos relatórios.
- O cabeçalho usa por padrão `#0053a5` e contém logo Printers à esquerda e usuário/perfil com Sair à direita; a lateral usa por padrão `#003972` e fornece Início e as demais páginas. A paleta pode ser personalizada por Administrador; seu CSS deve ser carregado após os estilos específicos da página. Preserve ícones centralizados no modo recolhido, rótulos acessíveis, aria-current e enforcement no servidor. Em telas estreitas a lateral pode se sobrepor ao conteúdo, enquanto cabeçalho, conteúdo e rodapé mantêm o recuo compacto; em telas intermediárias, limite a largura da identidade para manter Sair dentro do cabeçalho. A navegação lateral deve rolar em viewports baixos sem deslocar o restante do shell.
  - web/home.html: painel operacional responsivo com quatro indicadores clicáveis, resumo de conectividade da última coleta, gráfico de colunas da produção diária confirmada usando toda a largura do cartão, menores níveis de toner em anéis individuais, espessos e ampliados, sobre fundo claro e sem moldura própria, com aro colorido que regride de 100% ao nível atual e alterna em sequência. Identifique cada anel pelo nome da impressora e mostre a previsão de troca persistida quando disponível, sem recalcular datas no navegador. “Impacto ambiental” ocupa cinco colunas ao lado de “Atenção à frota”, que ocupa sete. Nos quatro indicadores, “Em alerta” precede “Atenção crítica”. A home exibe até cinco trocas recentes em ordem decrescente, incluindo registros automáticos e manuais; para trocas manuais sem data conhecida, use registeredAt para ordenar e informe que a data da troca é desconhecida. Os dados vêm de data/home_summary.json e /api/catalog, sem iniciar coleta; páginas hoje continuam exigindo duas leituras válidas por impressora. Preserve a identidade azul do Printers, a navegação comum, acessibilidade dos detalhes e estados explícitos de indisponibilidade.
- web/printer_dashboard.html: retratos operacionais, status, níveis, detalhes e filtros da frota.
- web/consumables_dashboard.html: gráficos de consumo, durabilidade e gasto, comparação lado a lado com configuração independente, geração de CSV conforme os filtros selecionados e tabela de leituras recentes com busca, filtros em modal com condições por coluna, paginação e editor de colunas. Seletores de impressora/suprimento fecham ao clicar fora. Trocas alimentam os gráficos e CSV; eventos sem data aparecem na categoria “Sem data conhecida” quando o escopo inclui todo o histórico. Nos filtros dos gráficos, `Todo o período` é a primeira opção e agrega os dados do histórico em uma categoria; para páginas, mostra a soma dos contadores atuais completos por impressora, independente do início da coleta e dos suprimentos, respeitando as impressoras selecionadas. `Por Mês` divide o histórico em séries mensais; no formato `Anel`, mostra um anel separado por mês. Ao passar o ponteiro sobre uma fatia, ponto de linha ou coluna, destaque suavemente o elemento e mostre sua série, mês (quando aplicável) e valor numa etiqueta próxima; no anel, afaste levemente a fatia selecionada. Ao passar sobre uma coluna, destaque também seu valor e a legenda correspondente; passar sobre o nome da impressora na legenda aplica o mesmo destaque e, no agrupamento por impressora e suprimento, realça todas as séries daquela impressora. Reduza temporariamente a intensidade das demais séries em colunas, linhas, radar e anéis, mantendo o mesmo vínculo entre gráfico e legenda. A animação breve de geração deve desenhar os dados dentro do canvas, sem mover ou desvanecer o gráfico inteiro: colunas crescem da base, linhas são traçadas pelo percurso, polígonos se expandem a partir da escala, e as fatias dos anéis preenchem em sequência seus arcos sobre uma pista cinza. Desative a animação para quem prefere movimento reduzido. Se a aba suspender os quadros da animação, redesenhe o gráfico completo após um breve limite ou quando a página voltar ao primeiro plano, para evitar canvas vazio. O formato `Radar` sobrepõe polígonos das séries usando meses como eixos em `Por Mês`; em `Todo o período`, usa as séries selecionadas como eixos quando o agrupamento não for `Total`. Em `Páginas impressas`, quando o período selecionado tem menos de três meses (inclusive `Hoje`), use as impressoras com leituras válidas como eixos e mostre as páginas do período por impressora, incluindo leituras com zero páginas; não trate leituras ausentes como zero. Exija pelo menos três eixos e apresente orientação clara quando o escopo não permitir um radar legível. Ao ativar `Comparar` com Radar nos dois formatos, mostre um único radar sobreposto e mantenha os filtros independentes abaixo; ao comparar seleções de impressoras diferentes, alinhe os eixos pela união das impressoras; preserve a interseção de pares de impressora e suprimento quando esse agrupamento for usado nos dois gráficos. Normalize ambos os lados pela mesma escala quando a métrica for igual, ou cada métrica pelo próprio máximo quando forem diferentes, e exiba valores reais no hover. Alinhe páginas com custos por impressora, somando os suprimentos selecionados no custo, pois o contador de páginas não pode ser atribuído a um consumível. Quando ambas as métricas forem específicas de consumível e usarem agrupamento por impressora e suprimento, alinhe por serial e consumableKey e considere somente pares presentes nos dois recortes. Eventos de troca com data desconhecida continuam entrando no total de todo o período e aparecem em sua própria categoria quando aplicável. A série `Total de páginas` também pode ser selecionada e mantém o contador completo por impressora nos outros escopos; a mesma opção está disponível no comparativo. Cores dos relatórios primário e comparativo são associadas à identidade estável da impressora, independentemente da ordem local das séries; mantenha a paleta base inspirada na identidade do painel e estenda-a deterministicamente a pelo menos 1.000 cores únicas para a impressora conservar sua cor entre relatórios. Todas as séries de uma impressora devem compartilhar a mesma cor nos gráficos, inclusive no agrupamento por impressora e suprimento. No comparativo, alinhe dinamicamente cabeçalhos e legendas para manter a mesma área de plotagem; calcule alturas das colunas usando o maior valor real das séries e mantenha os rótulos do eixo coerentes com essa escala. Os rótulos de gasto usam valores compactos arredondados acima das colunas quando couberem. Oculte as descrições sob os títulos dos gráficos. Com comparativo aberto, distribua os filtros principal e comparativo em cartões de duas colunas iguais, com o mesmo padding, cabeçalho, período e grade de campos (dado, formato, série, impressora, suprimentos e ordenação); mantenha Comparar no cabeçalho principal, com animação suave de entrada do comparativo. Em telas estreitas, empilhe os cartões e os campos. Os filtros incluem ordenação por valor crescente/decrescente independente em cada gráfico: em colunas mensais, ordene as impressoras dentro de cada mês e mantenha as cores ligadas à impressora; em total consolidado ou total de páginas, ordene pelo total da série no período. Filtros principais e comparativos aplicam-se automaticamente ao selecionar período, impressoras, suprimentos ou opções do gráfico; só o período personalizado espera as duas datas. Não exiba botões redundantes de aplicar/limpar nesses filtros e mantenha o botão Comparar alinhado como o sexto controle do grid. Rótulos dos valores das colunas devem aparecer quando couberem sem colisão, inclusive em séries únicas com muitos períodos; os rótulos dos meses devem evitar sobreposição. O histórico tabular está em web/trocas_dashboard.html.
- web/toner_dashboard.html: estoque global, análises e filas de compra/troca; as tabelas de unidades em estoque e compras cadastradas têm busca, filtros em modal com condições por coluna, paginação e editor de colunas.
- web/trocas_dashboard.html e web/exchanges_dashboard.js: histórico de trocas e cadastro manual com ou sem data conhecida; a tabela tem busca, filtros em modal com condições por coluna, paginação e editor de colunas. A coluna Ações permite editar/excluir apenas registros manuais; filtro dedicado retorna somente trocas manuais sem data. No histórico e no cadastro, o rótulo da data ausente é “Sem data conhecida”.
- web/eco_dashboard.html: painel principal fixo no total de todo o período, independente dos filtros; os quatro indicadores inferiores e o detalhamento por equipamento seguem período/impressora selecionados. Filtros ficam abaixo da tabela, que integra os quatro indicadores. A tabela mostra equivalência estimada em árvores por impressora com ícones inteiros e, se necessário, uma meia árvore final; isso não é contagem real de árvores abatidas. A página usa o histórico persistido e não inicia coleta.
- web/panel_management.js: modais de cadastro/edição/remoção de impressoras no painel da frota e de compra/edição/descarte de unidades no painel de consumíveis.
- web/app_theme.css: tema e componentes visuais compartilhados, com sobreposição dinâmica servida em `/api/theme.css`; web/table_columns.js: editor compartilhado para reordenar e mostrar/ocultar colunas nas tabelas dos painéis, persistindo preferências por tabela no navegador; web/table_conditions.js: condições adicionais compartilhadas para filtros das tabelas.

Os modais das páginas usam os componentes compartilhados de tema e não exibem trilhos de rolagem. Quando o conteúdo ultrapassa a altura disponível, mantenha-o acessível por rolagem de mouse, toque e teclado; não corte conteúdo nem remova o limite de altura do diálogo.

A navegação comum inclui Início, Impressoras, Relatórios, Consumíveis, Trocas, ECO e Configurações. Cadastros de impressoras, estoque e trocas abrem páginas HTML próprias, preservando cabeçalho, navegação acessível (aria-current), breadcrumb, identidade compartilhada, textos pt-BR e adaptação a telas estreitas. As páginas printer_add.html, consumable_add.html, exchange_add.html e consumables_report.html oferecem um botão Voltar logo abaixo do título, no padrão visual das páginas de configuração, com destino ao painel de origem. Filtros das tabelas de relatórios são locais às respectivas tabelas; a página de geração de CSV usa o período/métrica/filtros aplicados ao gráfico como escopo inicial e permite refiná-los. O CSV deve incluir somente os registros que correspondem ao escopo e ao tipo de dado selecionado. Quando movimento for descarte, o campo de impressora consumidora deve ficar oculto, desabilitado, sem seleção anterior e não obrigatório.

Todas as páginas HTML em `web/` exibem o rodapé “Made by Felps” dentro do `body`. Indicadores e fórmulas apresentados no painel de consumíveis também devem ser documentados em README.md.

### Carregamento no navegador

As páginas carregam JSON persistido por fetch; use servidor HTTP, nunca file://. web/toner_dashboard.html obtém a frota por /api/catalog; não volte a buscar config/printer_data.json, que não é publicado como catálogo estático. A lista de estoque vem dos pools e o estado de compra vem de consumables_analysis.json. web/printer_dashboard.html usa data/history/index.json para localizar snapshots. Relatórios percorrem as partições listadas pelo índice. web/home.html usa data/home_summary.json.

O navegador não consulta impressoras, não grava arquivos e não deve estimar estados ausentes com fórmulas próprias. Em falha ou ausência de dados, mantenha estado indisponível/insuficiente explícito; não mostre zero como substituto.

## 5. Coleta HTTP e autenticação de manutenção

printers44/printer_collector.py é o fluxo completo. O serviço o chama em cada ciclo; printers44/consumables_collector.py é um comando auxiliar que reutiliza collect_printer_data(), não um segundo worker agendado.

1. Lê config/printer_data.json, config/config.json, config/printer_credentials.txt e config/printer_selectors.json.
2. printer_connection.printer_base_url() usa baseUrl ou http://<ip>, converte bases antigas https:// para http:// e rejeita esquemas ou hosts inválidos.
3. Cria uma sessão Requests por impressora para preservar cookies. get_with_retry() faz até duas tentativas com pausa de dois segundos somente para exceções de requisição/conexão; respostas HTTP de erro falham via raise_for_status().
4. Resolve manufacturer para o id de um perfil em printer_selectors.json. Fabricante sem perfil gera erro explícito; não há fallback por modelo nem regra alternativa Brother/HP.
5. Só tente autenticar uma impressora quando `maintenanceAuthRequired` estiver marcado. Desmarcado, não envie credenciais nem à página inicial nem à página de manutenção. Se a resposta contiver formulário de login, ainda tente extrair dados públicos; registre erro somente se não houver dados utilizáveis. Detalhes técnicos vão para `data/logs/coleta-erros.txt`; no snapshot/interface, mantenha mensagens genéricas sem expor exceções. Os logs do serviço e do proxy também ficam como `.txt` em `data/logs/`. Quando necessário, credenciais vêm de config/printer_credentials.txt (DPAPI de máquina), com variáveis de ambiente como opção; no modo interativo há prompt. O serviço Windows pode não ter terminal interativo: configure autenticação antes de instalá-lo. Nunca imprima senha. O instalador restringe o arquivo a SYSTEM e Administradores.
6. Aplica os seletores do perfil à home, monitor e manutenção. maintenancePath específico do cadastro prevalece; vazio usa o caminho do perfil ou links configurados. Padrões do perfil classificam seções e campos para todos os consumidores e painéis.
7. Falha ao ler manutenção fica em maintenanceError e não descarta necessariamente toner/status obtido da home. Falha na coleta principal mantém erro explícito.
8. Normaliza status e snapshot, registra histórico válido, atualiza análise e resumo, e grava snapshot individual por impressora.

Há uma pausa de 0,1 s entre impressoras. A coleta é sequencial. Não execute o fluxo como forma de validar conectividade ou documentação.

### Perfis de seletores por fabricante

`config/printer_selectors.json` é a fonte única para extração dos equipamentos. Cada perfil tem `id`, `name` e as seções `home`, `login` e `maintenance`. CSS, atributos, expressões regulares e rotas são editáveis em `web/settings_selectors.html`; fabricantes só aparecem no cadastro depois de um perfil válido ser salvo. O servidor valida CSS e expressões regulares, ids/nomes únicos e impede apagar um perfil associado à frota.

O perfil Brother inicial registra os seletores observados para toner (`.tonerremain`, atributo/estilo de altura, escala 0–57 e `img` para nome), monitor (`#moni_data`/`.moni`, fallback `monitor.html`), login (senha, form, inputs, selects e options), manutenção (`/general/information.html?kind=item`, `#pageContents`, `dl`, `h3`, `dt`, `dd`) e erros (`table.list.errorHistory`, `tr`, `th, td`). Inclui padrões de percentual, vida restante, consumíveis e contadores. `SELECTOR_FIELDS` em `printer_profiles.py` lista todos os seletores CSS que a tela apresenta e exige.

`register_printer.py` e `/api/printers` exigem fabricante correspondente a um perfil. As impressoras já cadastradas nesta cópia receberam o id Brother porque os modelos presentes são Brother. A coleta usa exclusivamente o perfil associado; não detecta fabricante por nome de modelo, não lê IDs HP fixos e não mantém os antigos caminhos de extração. Dado ausente permanece ausente, nunca nível zero.
## 6. Status operacional e nível baixo

ping_checker.monitor_status_is_alert() trata em espera, imprimindo, pronta e Sleep como estados normais após normalizar espaços e caixa. Texto diferente, não vazio, indica alerta do monitor.

O coletor inicia como error e só passa a online após resposta HTTP principal utilizável. Texto anormal do monitor ou percentual de 10% ou menos em seção classificada pelo perfil como consumíveis marca alerta; toner também entra na avaliação. Itens sem percentual utilizável não participam. Erros de manutenção permanecem separados do status da home quando a coleta principal teve sucesso.

O painel visual pode recalcular o estado exibido a partir do snapshot persistido para compatibilidade com dados antigos. Preserve o mesmo significado e não misture conectividade independente: nesta versão não há ping independente. Status operacional e estado de compra de printers44/toner_analyzer.py são conceitos diferentes; o limite operacional é 10%, enquanto consumíveis não toner podem recomendar compra a 20%.

## 7. Armazenamento, índice e migrações

Estrutura principal:

    data/
      home_summary.json
      logs/printers-service.txt
      history/
        .write.lock
        index.json
        archive/
          collected_data_legacy_<timestamp>.json
          consumable_history_v1.json
        printers/<serial-sanitizado>/
          printer.json
          latest.json
          readings/<consumable-key-sanitizada>.json
          replacements.json
          consumables_analysis.json
          consumable_purchases.json   # origem de migração/compatibilidade
          toner_purchases.json        # origem legada preservada
          toner_analysis.json         # legado para compatibilidade
      inventory/
        index.json                    # manifesto derivado
        consumables/<key>/<pool>.json

data/history/index.json contém schemaVersion, updatedAt e uma entrada por impressora indexada. Cada entrada tem metadados, snapshotFile, replacementsFile e a lista de suprimentos observados (key, name, file). latest.json é um objeto por impressora. Leituras particionadas mantêm metadados de impressora/consumível e observations. replacements.json guarda events.

printers44/history_storage.py controla caminhos relativos à raiz, serial sanitizado, lock comum, migração, deduplicação, índice e gravação. O lock usa msvcrt no Windows e fcntl em outros sistemas. JSONs são escritos em temporário no mesmo diretório, sincronizados e substituídos com os.replace(). Preserve o lock também ao gravar estoque: printers44/inventory_storage.py usa data/history/.write.lock.

ensure_history_structure() cria diretórios/metadados sem substituir leituras existentes. Colisão de serial com diretório cujo printer.json identifica outro equipamento é erro, não autorização para mesclar. A migração do histórico agregado antigo agrupa observações/eventos por impressora e chave, grava e confere as partições, então move a origem para data/history/archive/; mantém duplicatas legadas de propósito. O snapshot agregado collected_data.json é fallback antigo de leitura e é arquivado após snapshots individuais gravados. Não volte a gravar dados agregados na raiz.

A remoção pela API tira impressora da frota corrente e da entrada atual do índice, preservando diretórios históricos. Toda reconstrução do índice deve usar os seriais da frota corrente como filtro; nunca inclua diretórios históricos de impressoras removidas como membros ativos. Se o inventário local não estiver disponível em utilitários de histórico/testes, a reconstrução sem filtro mantém a compatibilidade desses usos. Ao alterar reconstrução do índice ou migração, confira que impressora removida não volte aos painéis por varredura indiscriminada de arquivos antigos.

## 8. Leituras, detecção de trocas e ciclos

consumables_collector.extract_consumables() normaliza nomes por remoção de acentos, minúsculas e separação de pontuação. Junta toner e itens das seções Remaining Life/Vida útil; quando a manutenção repete toner já encontrado na home, evita duplicata. A origem fica como toner ou maintenance.

record_collection() persiste somente amostras bem-sucedidas e níveis de 0 a 100. Identificador de execução evita repetição da mesma coleta. Com intervalo mínimo de 3600 segundos, leitura de nível igual à anterior dentro de uma hora é ignorada; mudança de nível não é bloqueada. Mesmo que observação repetida seja ignorada, eventos existentes são reconciliados com estoque.

Uma transição pode gerar replacement_detected quando:

1. A leitura anterior é até 90% e a nova é 100% ou mais; ou
2. Para toner, a nova leitura é ao menos 90% depois de subir 20 pontos ou mais; ou
3. Para toner, a nova leitura é ao menos 90% e existe leitura crítica de até 10% no intervalo do par, cobrindo coletas críticas repetidas antes da reposição.

A lógica revisita pares já armazenados e pode recuperar transição que detector anterior deixou passar. eventId deriva de execução, serial e chave. Evento já registrado no período ou troca manual replacement_registered no mesmo dia impede duplicação.

Cada evento leva nível anterior/atual, pageCounter da troca atual, consumableKey, serial, estado/fonte do ciclo, referência ao evento anterior e suspeita de reset. Fórmula:

    páginas do ciclo = contador na troca atual - contador na troca anterior
    (do mesmo consumível e da mesma impressora)

- Ambos os contadores conhecidos e diferença não negativa: pagesCycleStatus complete, fonte page_counter_delta.
- Contador atual menor que o anterior: counter_reset, sem páginas calculadas.
- Falta contador da troca atual ou anterior: unknown, fonte no_counter_baseline, sem páginas calculadas.
- Registro manual legado pode usar legacy_recorded_cycle somente para ciclo explicitamente registrado; páginas isoladas não são contador absoluto nem baseline.

O analisador usa ciclos complete positivos. Não apresente ciclo desconhecido como zero ou duração parcial.

## 9. Pools, compra, consumo e descarte

printers44/printer_pools.py guarda grupos da frota em data/inventory/printer_pools.json. Cada registro de impressora em config/printer_data.json tem printerPoolId e printerPoolName; os mesmos campos aparecem na metadata e no snapshot para que a associação fique visível nos painéis. Ao editar uma impressora, mudar o pool a remove do grupo anterior e a inclui no escolhido. Um pool sem membros não é apagado automaticamente, porque pode ter compras e histórico associados.

printers44/inventory_storage.py guarda compras em data/inventory/consumables/<key>/<pool>.json. Não grave compras novas em pasta de impressora. Cada pool de estoque identifica chave monitorada, marca/SKU, destino (grupo nomeado ou serial exclusivo), modelos que monitoram a chave e unidades. data/inventory/index.json é manifesto reconstruível, não fonte primária. A impressora de referência do formulário serve para escolher um suprimento monitorado; ela não determina o destino da compra.

Cadastro web e CLI apresentam os pools com membros ativos e oferecem impressora específica. O destino é persistido como stockScopeType=printer_pool com targetPrinterPoolId/targetPrinterPoolName, ou stockScopeType=printer_specific com targetPrinterSerial. Compras compartilhadas ficam limitadas ao grupo selecionado, não a todos os equipamentos de modelos compatíveis. Compra exclusiva fica limitada ao serial escolhido. Impressoras sem pool continuam podendo receber unidades específicas.

Cada unidade mantém ID, amountPaid, purchaseDate, stockStatus e metadados da referência. Preço de unidade usada continua na média; estoque disponível conta somente stockStatus available. Unidade consumida registra usedAt, consumidor real e stockMovementSource. Baixa automática de troca também grava replacementEventId; descarte registra discardedAt/motivo e não recebe impressora consumidora.

A edição de unidade disponível pode transferi-la para outro pool nomeado compatível ou para uma impressora específica que monitore a mesma chave. A transferência preserva o ID e a data/preço da compra, atualiza destino e compatibilidade, remove a unidade do arquivo anterior, atualiza o índice e recalcula as análises. Unidades já consumidas ou descartadas não entram nessa edição. Trocas manuais não inventam contador de páginas; o ciclo permanece desconhecido sem uma referência confiável. Troca manual sem data usa detectedAt vazio e dateStatus unknown e não baixa estoque; não transforme o horário de registro do formulário em data da troca.

Migração de consumable_purchases.json e toner_purchases.json é idempotente e usa chave estável; registros modernos têm precedência sobre linhas legadas duplicadas. A migração pontual de estoque para pools nomeados cria cópia ZIP de reversão em data/history/archive/, reorganiza todas as unidades pela impressora de referência/consumidora e retira os JSONs de compra legados dos diretórios ativos. A cópia ZIP preserva auditoria e restauração. Não infira grupo pelo modelo quando houver associação explícita no inventário.

Baixa automática exige evento com ID e chave, serial correspondente e destino de estoque que permita a impressora (pool nomeado atual ou serial exclusivo; pools legados usam o modelo compatível). Seleciona FIFO pela data da compra, com desempate estável. Unidade comprada depois da troca não pode ser consumida retroativamente. replacementEventId torna a reconciliação idempotente globalmente. Uma mesma unidade não pode atender a dois eventos.

Baixa manual relê pool e unidade sob lock e só altera unidade ainda disponível. Consumo exige que o serial pertença ao pool nomeado ou corresponda ao destino exclusivo; descarte não atribui consumidor. Preserve preço, identificação do produto e histórico da unidade. Não altere o destino do estoque como efeito colateral de uma baixa.

## 10. Análise, previsões e compra recomendada

printers44/toner_analyzer.py produz consumables_analysis.json por impressora e chama printers44/home_summary.py. HTML apresenta resultados persistidos. Coleta, cadastro de compra e movimentação de estoque tentam atualizar a análise; falha de atualização deve ser comunicada e não apagar snapshot/histórico já gravado. A execução manual python -m printers44.toner_analyzer está disponível para recomputar.

A análise usa:

- Ciclos: eventos completos e positivos do mesmo consumível; média aritmética.
- Contador diário: janela de 14 dias em relação à última medição; primeira leitura de cada dia e última leitura do dia mais recente.
- Ritmo: diferença de contador entre os dias inicial/final dividida pelos dias úteis entre eles. Fins de semana não contam; feriados não são modelados. Regressão ou ausência de dias úteis deixa o ritmo indisponível.
- Nível: última observação persistida.
- Preço médio: média simples de preços positivos de unidades não descartadas nos pools compatíveis com modelo e chave. Unidades usadas continuam representando compras; unidades descartadas ficam no histórico de auditoria, mas não entram no preço médio nem nas listas atuais do painel.
- Estoque: unidades available em pools compatíveis. Pool compartilhado pode contribuir para mais de uma impressora, mas cada unidade continua única.

Previsões exigem, para o mesmo consumível, pelo menos duas medições de ciclo, duas medições diárias de contador, duas leituras de nível, ciclo médio positivo, ritmo positivo e nível atual. Caso contrário, dataStatus é insufficient; status de compra ainda pode ser calculado quando nível/estoque bastam.

    averagePagesPerCycle = média dos ciclos completos positivos
    costPerPage = averagePrice / averagePagesPerCycle
    remainingPages = averagePagesPerCycle * max(0, currentLevel) / 100
    estimatedWorkdaysRemaining = ceil(remainingPages / averagePagesPerWorkday)
    estimatedReplacementDate = somar dias úteis à última data diária

costPerPage é null sem compra/preço válido; isso não impede previsão de vida se houver dados operacionais suficientes. São estimativas lineares, sem feriados ou garantia de consumo futuro.

Estados persistidos em procurementStatus:

| Tipo e condição | Estado |
|---|---|
| Qualquer consumível, estoque zero e nível ≤10% | critical_no_stock |
| Toner, estoque zero e nível >10% | purchase_recommended |
| Toner, estoque disponível e troca em menos de 20 dias úteis | purchase_recommended |
| Toner, estoque disponível e troca em 20 dias úteis ou mais | ok |
| Toner com estoque, sem prazo calculável para o limite | insufficient |
| Outros consumíveis, nível ≤20% | purchase_recommended |
| Outros consumíveis, nível >20% | ok |

Limites de 10% e 20% são inclusivos. Para toner com estoque, exatamente 20 dias úteis é ok; recomendação começa abaixo de 20. Nível crítico sem estoque tem precedência. Reconhecimento de toner considera palavra toner na chave/nome e nomes/chaves de cores usuais; nova nomenclatura exige atualizar is_toner() e testes.

recommendedPurchaseDate representa data-base da análise quando compra é recomendada ou crítica, não a previsão de troca. estimatedReplacementDate permanece a data prevista de troca. Não recalcule classificação ou datas em JavaScript nem use valores ausentes como fallback.

## 11. Resumo da home

printers44/home_summary.py deriva resumo de JSON local; não consulta equipamentos nem modifica leituras, estoque ou eventos. Escreve data/home_summary.json por temporário e substituição atômica. A home apresenta resumo, não executa fórmulas de negócio. `criticalItems` agrega impressoras em estado crítico segundo a tela da frota e consumíveis com `procurementStatus=critical_no_stock` em análise atualizada; `alertPrinters` lista impressoras cujo status operacional é alerta. A home não reclassifica estoque no JavaScript. Indicadores e listas devem refletir os campos persistidos, manter a diferença entre dado incompleto e zero e nunca apresentar o resumo como coleta em tempo real.

“Páginas medidas hoje” exige pelo menos dois instantes distintos no dia local para uma impressora, sem valores conflitantes no mesmo instante e sem queda do contador. É o delta entre primeira e última medição observada naquele dia, não o total integral impresso no dia. Se alguma impressora ativa não tem delta válido, o total da frota fica indisponível; pagesTodayKnownSubtotal é subtotal conhecido e não deve ser chamado de total. Resumo de menores níveis só usa análise cuja calculatedAt não seja anterior a latest.json.lastUpdate. Registros recentes combinam leituras e trocas e eliminam duplicatas de leitura repetidas entre partições. `recentReplacements` mantém separadamente as cinco trocas mais recentes de todo o histórico ativo, por `detectedAt`; eventos manuais sem data de troca usam `registeredAt` somente para a ordenação e mantêm `dateStatus=unknown` na apresentação.

Não apresente snapshot ausente, análise antiga ou total parcial como zero confirmado.

## 12. Cadastro e fluxos de operação

printers44/register_printer.py valida IP/host, serial duplicado e URL, grava inventário e provisiona estrutura/snapshot sem coletar o equipamento. web/panel_management.js chama esse fluxo por POST nos modais do painel.

printers44/register_toner.py é CLI para compras/baixas; o painel também usa printers44/printers_app.py e printers44/inventory_storage.py. Cadastro de compra precisa de leitura local do consumível e valida marca, SKU, preço, quantidade e destino. A API só oferece grupos/seriais que tenham ao menos uma impressora monitorando a chave; estoque compartilhado é filtrado pelo grupo, inclusive na análise e nas baixas.

printers44/initialize_history.py cria estrutura e aplica migrações idempotentes; não é limpeza de dados. printers44/consumables_collector.py mantém um main() focado compatível, mas o worker do serviço agenda somente printers44/printer_collector.py. Não inicie coletor auxiliar em paralelo com o serviço.

## 13. Testes e validação

A suíte está em tests/. O README recomenda:

    python -m unittest discover -s tests -v

Cobertura atual inclui armazenamento/migração/eventos, resumo da home, pools e FIFO, rotas HTTP/cadastros e política do analisador. Testes da API usam make_http_server() com raiz temporária e porta efêmera, sem falar com impressoras reais.

Depois de alterar módulos Python, compile os módulos afetados e execute a suíte pertinente quando a tarefa pedir validação. Para alterações de API, confira health, páginas, cadastro, rejeição de dados inválidos e persistência em raiz temporária. Para alteração do pacote, o build é PyInstaller one-file; confira printers44.exe --help em ambiente de build. Nunca instale/pare o serviço Windows nem inicie coleta real para validar software.

Para mudança de página, sirva a cópia por HTTP e confira desktop, tela estreita e estados carregando/vazio/erro. Inspeção estática não substitui renderização quando apresentação foi alterada. Relate separadamente testes executados, inspeções estáticas e validações bloqueadas.

## 14. Build e ciclo do serviço

tools/build_printers44.ps1 instala dependências de build e gera printers44.exe one-file em .build/deployment por padrão, incluindo páginas/CSS e imports dinâmicos do pywin32. tools/compilar_printers44.bat compila em staging antes de parar serviços, troca o executável após a compilação e tenta restaurar os serviços existentes se houver falha. printers44_main.py encaminha para printers_app.main(). Inventário, configurações, data/ e logs ficam externos e graváveis ao lado do executável.

- python -m printers44.printers_app --console é desenvolvimento e inicia painel e worker de coleta; ocupa a porta configurada.
- printers44.exe --web-only inicia somente servidor para validação, sem coleta.
- Instalação e remoção usam tools/install_service.ps1/tools/remove_service.ps1 como administrador.
- Evite modo console e serviço ativos ao mesmo tempo: há conflito de porta e risco de coleta duplicada.
- Mudanças em páginas precisam entrar no bundle no build seguinte.
- tools/printers44.spec gerado nesta cópia contém caminhos absolutos; prefira o script de build para recriar o pacote na localização atual.
- Não inclua credenciais ou dados da frota no executável.

## 15. Mapa dos arquivos

### Aplicação e coleta

- printers44/printers_app.py: API HTTP, servidor estático, catálogo, validação de cadastros/movimentações, logging, worker e serviço Windows.
- printers44_main.py: entrada do executável empacotado.
- printers44/printer_collector.py: sessão/retry HTTP, login, resolução do perfil por fabricante, manutenção, status, snapshot e disparo de histórico/análise/resumo.
- printers44/printer_profiles.py: schema, validação, metadados dos campos e extração declarativa de seletores.
- printers44/printer_connection.py: normalização da URL HTTP do equipamento.
- printers44/printer_info_collector.py: contador de páginas e metadados.
- printers44/consumables_collector.py: normalização de suprimentos e fluxo CLI auxiliar.
- printers44/consumable_history.py: fachada compatível para history_storage.
- printers44/ping_checker.py: estado antigo e utilitários de ping ainda importados; main() informa que a 4.4 valida conectividade na coleta HTTP.

### Persistência, regras e cadastro

- printers44/history_storage.py: índice, snapshot, partições, lock, migração, deduplicação, trocas e reconciliação de estoque.
- printers44/inventory_storage.py: pools, migração de compras, compatibilidade, FIFO e baixa manual.
- printers44/toner_analyzer.py: estatísticas, previsão e política de compra persistida.
- printers44/home_summary.py: resumo derivado da home.
- printers44/register_printer.py: validação e cadastro do inventário.
- printers44/register_toner.py: CLI de compra/baixa com compatibilidade de interface antiga.
- printers44/initialize_history.py: provisionamento e migração idempotentes.
- printers44/portal_proxy.py: proxy auxiliar temporário; não é o serviço oficial nem substitui printers44/printers_app.py.

### Interface, configuração e build

- web/home.html, web/printer_dashboard.html, web/consumables_dashboard.html, web/toner_dashboard.html, web/trocas_dashboard.html e páginas *_add.html/consumables_report.html: painéis e formulários de operação; web/panel_management.js mantém diálogos de edição/remoção; web/settings_selectors.html/web/settings_selectors.js edita perfis.
- web/app_theme.css: estilos compartilhados.
- README.md: instalação e uso voltados a operadores.
- DIARIO.md: alterações datadas; mantenha decisões estáveis neste guia e histórico cronológico no diário.
- config/config.example.json, config/service_config.example.json: modelos sem configuração operacional.
- tools/requirements.txt: bibliotecas de coleta HTTP/HTML.
- tools/requirements-build.txt: dependências do executável/serviço.
- tools/build_printers44.ps1, tools/printers44.spec: empacotamento PyInstaller.
- tools/install_service.ps1, tools/remove_service.ps1: instalação/remoção do serviço com elevação administrativa.
- .gitignore: exclui configuração privada, frota, data/, logs e saídas geradas.
- tests/test_history_storage.py, tests/test_home_summary.py, tests/test_inventory_storage.py, tests/test_printers_app.py, tests/test_toner_analyzer.py: testes automatizados das camadas de dados, serviço, API e regras.

### Dados locais e artefatos

- config/printer_data.json, config/config.json, config/printer_credentials.txt, config/service_config.json, config/access_config.json: dados de execução; não compartilhar.
- data/history/index.json: manifesto das partições ativas no painel.
- data/history/printers/<serial>/latest.json: retrato atual.
- data/history/printers/<serial>/readings/*.json: medições por chave.
- data/history/printers/<serial>/replacements.json: eventos e referências de ciclo.
- data/history/printers/<serial>/consumables_analysis.json: métricas e estados calculados.
- data/inventory/consumables/<key>/*.json: pools primários de unidades.
- data/inventory/index.json: índice derivado dos pools.
- data/home_summary.json: resumo derivado.
- data/history/archive/: origens legadas arquivadas após migração verificada.
- .build/, *.exe, *.pyc, caches e diretórios tmp*: artefatos gerados; não são fonte do comportamento. Examine código e manifests de build antes de recorrer a binários.

## 16. Como iniciar uma mudança

Antes de editar:

1. Leia este guia, o README e a implementação relacionada.
2. Determine qual fonte de dados é afetada: inventário, snapshot, leitura, evento, pool, análise, resumo ou apresentação.
3. Confirme se formato de compatibilidade/migração precisa continuar sendo lido.
4. Preserve dados locais e use raiz temporária em testes; não regenere histórico operacional como validação.
5. Se mudar fórmula, atualize Python, texto explicativo e testes em conjunto. HTML não deve implementar uma segunda política.
6. Se mudar rota/API, mantenha validação e persistência no backend, verifique erros e evite expor configuração.
7. Se mudar interface, preserve acessibilidade, textos pt-BR, renderização segura de dados externos e estados vazios/erro; use textContent quando possível e escape valores inseridos em HTML.
8. Mantenha este guia para arquitetura/regras estáveis e registre alterações datadas em DIARIO.md.
9. Ao relatar, diferencie o que foi alterado, testes executados e o que foi apenas inspecionado.

Tabelas dos painéis reutilizam o padrão visual do painel de impressoras e carregam web/table_columns.js: o botão de colunas permite mostrar/ocultar e reordenar campos; escolhas ficam salvas por navegador e por tabela. A coluna de seleção em massa das impressoras permanece fixa. 


Filtros tabulares mantêm a pesquisa e os seletores específicos da página e aceitam condições cumulativas por coluna, com operadores textuais, numéricos e de data; a aplicação ocorre antes da paginação. O filtro avançado da frota de impressoras conserva seu seletor de métricas numéricas. 


O roteiro 	ools/build_printers44.ps1 deve incluir todos os recursos estáticos chamados por HTML em web/; confira a lista do arquivo e o conteúdo do executável com rchive_viewer ao incluir novos scripts. O serviço precisa ser parado para substituir printers44.exe, pois o Windows mantém o executável em uso. 



\n\nAtualiza\u00e7\u00e3o do servi\u00e7o: ap\u00f3s o SCM informar Stopped, aguarde o encerramento do PID antes de substituir printers44.exe.\n

## Instalação, raiz e conta do serviço (2026-12-17)

- `tools/install_service.ps1` é o instalador portátil: parâmetros `-Root` (padrão `C:\ProgramData\Printers`), `-Source`, `-ServiceName`, `-ServiceAccount` (padrão `NT SERVICE\<serviço>`), `-MigrateFrom` e `-SkipHealth`. Não grave usuário, empresa, IP ou caminho de máquina em código, scripts, exemplos ou documentação; `printers44/portal_proxy.py` lê a interface da variável `PRINTERS_PROXY_HOST` (padrão 127.0.0.1).
- A raiz da instalação contém `printers44.exe`, `config/`, `data/`, `web/`, `printers44/` e `tools/`. A raiz recebe ACL própria (herança desativada; SYSTEM e Administradores totais, conta do serviço Modificar); `config/local_users.json`, `config/ldap-bind.dpapi` e `config/printer_credentials.txt` ficam restritos a SYSTEM, Administradores e a conta do serviço.
- O serviço roda como conta virtual `NT SERVICE\<nome do serviço>` (sidtype unrestricted), sem senha. O segredo LDAP é cifrado com DPAPI de escopo de máquina; após mudar de conta ou de máquina, `printers44.exe --migrate-secrets` (executado como SYSTEM pelo instalador) re-cifra o arquivo. Credenciais DPAPI e chave TLS não são portáveis entre máquinas.
- Não há serviço ou pasta separados para o proxy auxiliar `portal_proxy.py`; ele permanece como utilitário manual.
