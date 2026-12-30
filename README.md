# Printers

Painel local para monitoramento de impressoras de diferentes fabricantes, histórico de consumíveis e estoque compartilhado. Cada fabricante precisa de um perfil de seletores para o HTML do equipamento. Esta versão roda como um serviço Windows e hospeda o painel e os cadastros na porta `8964`; o endereço depende de `webHost` nas configurações gravadas no banco SQLite (loopback por padrão).

## Estado: 5.3.1 — SQLite como fonte única, tabela arrastável, exclusão definitiva e agenda de coleta

Na tabela de Impressoras, arrastar o cabeçalho reordena as colunas (preferência do navegador, junto da visibilidade no modal de colunas) e arrastar a alça da linha define a ordem da frota salva no banco (`printer.display_order`, schema 4), válida para todo o painel; impressora nova entra no fim e, com busca/filtro/paginação, a reordenação é relativa às posições visíveis. Remover impressora oferece remover da frota (histórico preservado) ou excluir definitivamente (Administrador, digitando o serial; apaga os dados dela e preserva compras de estoque sem vínculo). O ECO considera só impressoras ativas.

A v5 abandona os JSONs de runtime. Coleta, histórico, contador, trocas, estoque/compras, configurações, perfis, impressoras, política, estado derivado, notificações (configuração e estado), usuários locais (somente hashes), pipeline e idempotência vivem em `data/printers.sqlite3` (SQLite WAL, schema versionado). Não há dual-write nem fallback JSON: as páginas leem APIs do backend; a tabela de leituras é paginada/filtrada no servidor e gráficos usam agregados calculados no backend.

Na primeira subida sobre uma instalação antiga, a v5 faz backup datado dos JSONs, migra em transação com conferência de contagens e arquiva os originais fora do caminho quente. Registro ilegível vai para quarentena e a subida falha fechada, sem operar em JSON e sem apagar o legado. Para rollback manual, pare o serviço, restaure o código/executável anterior e restaure os JSONs do backup datado em `data/archive/`; não apague o banco antes de confirmar a volta. Segredos continuam fora do banco em DPAPI; certificados/chave privada/CSR PEM, logs de texto, seeds empacotados e CSVs de intercâmbio/relatório também são arquivos por natureza. `GET /api/health` expõe versão, `storageBackend`, versão do schema e contagens resumidas.

Gravação enxuta: observação de consumível só entra quando o nível muda ou no heartbeat de 1×/dia por consumível. O contador entra quando muda, no primeiro registro ou na virada do dia, preservando o delta mensal telescópico. O histórico migrado não é compactado nesta etapa.

## Serviço único

O serviço `printers` executa a coleta completa e hospeda o servidor web. Na inicialização ele coleta uma vez; depois repete no intervalo definido por `collectionIntervalMinutes` nas configurações do banco (padrão de 60 minutos; mínimo de 5). O estado e o horário da última coleta continuam no detalhe da impressora. Não há serviço nem página separados para Availability: o resultado de conexão vem da solicitação HTTP feita pela própria coleta. O instalador migra identidades anteriores (`printerss` e `printers-collector`) somente quando apontam para este executável.

Em **Configurações → Serviço e coleta** dá para personalizar quando a coleta automática roda: ativar a agenda, escolher dias da semana, janela de início/fim (inclusive atravessando a meia-noite), datas próprias sem coleta (feriados locais da empresa, cadastrados pelo campo de data na própria tela), pausar também em feriados nacionais brasileiros calculados no próprio serviço, sem rede (inclui Carnaval e Corpus Christi, pontos facultativos federais; feriados estaduais/municipais entram na lista própria) e decidir se coleta ao entrar na janela ou só depois do intervalo. O padrão é agenda desligada — coleta pelo intervalo o tempo todo, como antes; nenhum dia ou horário é regra do sistema. Fora da janela, a coleta automática fica pausada (a tela mostra o estado e a próxima janela, e o `/api/health` expõe `collectionSchedule`); o botão **Coletar agora** funciona em qualquer horário e o backup periódico do banco não é afetado pela agenda. Mudar a agenda não exige reiniciar o serviço. Na primeira coleta após uma pausa, mudanças de estado ocorridas no período notificam uma única vez pelo ChatSeguro, sem repetir o que já tinha sido notificado.

O serviço inicia automaticamente com o Windows depois de instalado. A interface (`webHost`) pode ser configurada para loopback ou para um endereço da rede local; a porta padrão é `8964`.

## Backup do banco

Em **Configurações → Backup** (administrador) dá para programar cópias do banco: ativar/desativar, intervalo em horas, pasta de destino, quantos backups manter e o botão **Fazer backup agora**, com o último resultado (quando, arquivo, tamanho ou erro) na própria tela. O padrão é ligado, a cada 24 horas, em `data/backups`, mantendo os 7 mais recentes; aponte a pasta para outra unidade ou rede para proteger contra perda do disco, garantindo permissão de escrita para a conta do serviço. A cópia usa a API online do SQLite e não para a coleta. Segredos protegidos pelo DPAPI e certificados/chaves não fazem parte do backup: numa máquina nova, restaure o arquivo `printers-backup-*.sqlite3` como `data/printers.sqlite3` com o serviço parado e recadastre segredos/certificados. Atualizações pelo instalador fazem backup do banco antes de trocar arquivos e só declaram sucesso se as contagens depois forem pelo menos as de antes.

## Instalação e execução

Requisitos para compilar: Windows amd64, Python 3.12.x 64-bit. Na pasta do projeto:

```powershell
./tools/build_printers44.ps1
```

O build é reproduzível: cria venv isolada em `.build/venv`, instala somente `tools/requirements-lock.txt` com `--require-hashes` (versões exatas + SHA256 de cada wheel), roda a suíte de testes antes de compilar (falha aborta), carimba versão/commit/data em `printers44/version.py` só durante o PyInstaller e gera `.build/deployment/printers44.exe` acompanhado de `printers44.exe.sha256` e `build-info.json`, sem substituir o executável que possa estar em uso. Log completo em `.build/logs/`. Assinatura de código ainda não existe (pendente); confira o pacote pelo SHA256 publicado ao lado do exe. A versão/commit em execução aparecem em `GET /api/health`.

Para a atualização normal, abra PowerShell como administrador e execute `tools/compilar_printers44.bat` (`tools/update_service.ps1`): compila em staging sem tocar no serviço, confere o SHA256, faz backup datado do exe e do código em `.build/recovery/update-<carimbo>`, para o serviço somente para trocar o executável e, se algo falhar, restaura exe/código/binPath/conta anteriores. Serviço parado pelo operador continua parado após a atualização, com sucesso ou falha. `config/` e `data/` nunca são tocados pela atualização.

### Instalador portátil

`tools/install_service.ps1` é genérico: não contém usuário, empresa, IP nem caminho de uma instalação específica. Tudo vem dos parâmetros ou das configurações da instalação no banco. Por padrão instala em `C:\ProgramData\Printers`, com ACL própria (SYSTEM e Administradores totais; conta do serviço apenas Modificar) e o serviço rodando como conta virtual de baixo privilégio `NT SERVICE\<nome do serviço>` (sem senha). Execute em PowerShell elevado, na pasta que contém `printers44.exe` (exe, `web/`, `printers44/` e `tools/`):

```powershell
./tools/install_service.ps1                                   # instala ou atualiza em C:\ProgramData\Printers
./tools/install_service.ps1 -Root 'D:\Printers'               # outra raiz
./tools/install_service.ps1 -MigrateFrom 'C:\caminho\antigo'  # copia config/ e data/ de uma instalação anterior
./tools/install_service.ps1 -MigrateFrom 'C:\caminho\antigo' -ForceMigrate  # mescla sobre destino existente (com backup)
./tools/install_service.ps1 -SkipHealth                       # não valida /api/health ao final
```

O instalador faz backup datado do exe e do código em `<Root>/.backup/update-<carimbo>` (sem acesso da conta do serviço), espelha somente `web/`, `printers44/` e `tools/` (arquivo removido da origem não fica como resíduo; `config/` e `data/` nunca entram no espelho), para o serviço e aguarda o processo sair antes de trocar o executável. `-MigrateFrom` não sobrescreve destino não-vazio sem `-ForceMigrate` e, mesmo com ele, copia o destino anterior para `.backup/pre-migrate-<carimbo>` antes de mesclar. O segredo LDAP é re-cifrado no escopo de máquina executando o próprio exe como SYSTEM via tarefa agendada temporária fora da pasta da instalação, com limpeza garantida. Falha restaura exe/código/binPath/conta anteriores com o serviço parado; serviço que estava parado continua parado. Para levar a instalação para outra máquina, copie `data/printers.sqlite3` com o serviço parado; credenciais DPAPI e chave TLS não são portáveis e precisam ser cadastradas de novo.

Abra `http://<webHost>:<webPort>/` enquanto HTTPS estiver desativado; ao habilitá-lo em Configurações, use `https://<webHost>:<webPort>/`. Para parar e remover o serviço:

```powershell
./tools/remove_service.ps1
```

Para desenvolvimento sem instalar o serviço, execute `python -m printers44.printers_app --console`. O painel e a coleta iniciam juntos. `printers44.exe --web-only` inicia apenas o servidor para validar o pacote, sem consultar impressoras. Não execute `--console` enquanto o serviço já estiver ativo, pois ambos disputariam a porta e poderiam coletar simultaneamente.

## Estrutura de pastas

- `printers44/`: módulos Python do serviço, coleta, histórico, estoque e análise.
- `printers44/authentication.py`: contas locais, autenticação LDAPS, sessões e perfis.
- `printers44/tls_management.py`: CSR e instalação validada de certificados PEM de servidor.
- `web/settings.html`: índice de cards para as páginas `settings_servico.html`, `settings_https.html`, `settings_ldap.html`, `settings_grupos.html`, `settings_selectors.html`, `settings_notificacoes.html` e `settings_tema.html`. A tela de seletores administra perfis por fabricante; LDAP mantém testes separados de bind/pesquisa e login/perfil.
- `web/`: páginas HTML e estilos empacotados no executável.
- `tools/`: build, instalação/remoção do serviço, especificação PyInstaller e dependências de build.
- `config/`: segredos DPAPI, certificados e modelos `.example.json`; inventário e configurações vivem no banco.
- `data/`: banco SQLite, arquivo legado datado e logs persistentes.
- `tests/`: testes automatizados (inclui o ensaio sintético da Fase 7, `tests/test_fase7_ensaio.py`).
- `printers44/seeds/`: seeds como dado (perfil inicial/em branco, catálogo do perfil inicial, política padrão).

O executável `printers44.exe` permanece na raiz como ponto de entrada do serviço. Inventário e configurações vivem no banco; segredos DPAPI e certificados ficam em `config/`.

## Cadastros pelo painel

Os painéis permitem cadastrar/editar impressoras, associá-las a pools nomeados e registrar ou baixar unidades de estoque. Ao cadastrar uma compra, selecione um pool compartilhado ou uma impressora específica; a referência só determina quais consumíveis estão monitorados. Estoque, análises e baixas respeitam o pool/serial escolhido. A remoção de impressora preserva o histórico. Após coleta, compra ou baixa manual, `toner_analyzer.py` regenera as análises.

O navegador não grava arquivos diretamente: as alterações passam pelo serviço e usam gravações atômicas. No primeiro acesso pelo próprio servidor, abra a página e crie o administrador local com uma senha de pelo menos 14 caracteres; não há senha padrão. Depois, em Configurações, informe LDAP/LDAPS e o Base DN editável. Grupos Visualização, Técnico e Administrador são locais do Printers e recebem logins do AD; não precisam existir no Active Directory. Somente Administradores veem e acessam Configurações. Alterações de interface, porta e HTTPS exigem reiniciar o serviço.

Contas locais autenticam somente no servidor; contas de diretório aceitam LDAP simples (`ldap://...:389`) ou LDAPS (`ldaps://...:636`). LDAP simples não criptografa credenciais; prefira LDAPS com validação do nome e certificado do controlador, usando a confiança do sistema ou uma CA PEM configurada. Opcionalmente, uma conta de serviço pesquisa a pessoa por Base DN, filtro LDAP e consulta de autenticação; a senha pessoal é validada depois por bind no DN encontrado. A senha de serviço é protegida pelo DPAPI do Windows sob a conta do serviço e nunca aparece na resposta da API; a senha pessoal não é armazenada. As listas locais de membros associam UPN ou sAMAccountName a Visualização, Técnico ou Administrador; não consultam grupos `memberOf`. Se qualquer lista tiver usuários, somente contas listadas podem entrar; o perfil padrão só é usado quando as três listas estão vazias. Administrador exige associação explícita e somente Administradores alteram essa lista. A configuração separa teste de bind/pesquisa e teste de login/perfil.

Sessões ficam em memória, expiram após 2 horas sem atividade ou 24 horas e usam cookie HttpOnly/SameSite; com HTTPS, o cookie usa `__Host-` e Secure. O perfil de sessões LDAP é revalidado pelas listas atuais em cada requisição protegida; remover uma conta de todas as listas invalida a sessão na próxima navegação/chamada. Alterações exigem origem idêntica e o perfil Visualização não pode gravar. Temporariamente, login por outro computador também funciona via HTTP para facilitar a implantação; esse tráfego não criptografa senha ou sessão. Para habilitar HTTPS, em Configurações gere uma CSR, envie-a à CA da organização e cole a cadeia assinada; o serviço mantém a chave privada e valida correspondência, SAN, finalidade de servidor TLS e prazo. A raiz da CA ainda precisa estar confiável nos clientes. Restrinja por ACL NTFS a chave privada e o banco; usuários locais guardam apenas hashes PBKDF2 e salts, nunca senhas em texto. Não existe sincronização em massa nem provisionamento de contas do diretório nesta versão; a autenticação e o mapeamento de perfil ocorrem no login.

## Identidade visual

Em **Configurações → Identidade visual**, um Administrador pode selecionar Printers (azul institucional), Oceano, Grafite, Floresta, Roxo, Amarelo ou Laranja e personalizar as oito cores da identidade: cabeçalho, navegação lateral, destaque, fundo, cartões, texto, texto secundário e bordas. As cores de estado não são editáveis e permanecem fixas no padrão Printers: sucesso `#16845b`, alerta `#f39c12` (âmbar) e erro/problemas `#c43d3d` (vermelho). Ao editar qualquer campo de identidade, o modelo passa para Personalizado. A prévia ajuda a conferir a paleta antes de salvar.

O tema é gravado no banco e não contém credenciais. A paleta é aplicada aos painéis autenticados e às telas públicas de login e configuração inicial; para isso, o serviço disponibiliza uma folha CSS pública que contém somente cores validadas, sem dados operacionais. Ao salvar, a página atual atualiza suas variáveis visuais imediatamente, sem recarregar; outras sessões recebem a paleta ao abrir ou navegar para uma página. A leitura/gravação da configuração continua protegida por sessão, validação de origem e permissão de Administrador. Estados operacionais e regras de alerta não são alterados.

## Página inicial

A página inicial apresenta um resumo operacional da frota, contagem respondendo na última coleta, páginas medidas hoje, ocorrências críticas, alertas, menores níveis e atividade recente. O painel usa a identidade azul do Printers e adapta os cartões a telas menores. Os quatro indicadores abrem detalhes; o catálogo fornece nome, modelo e IP. O gráfico “Folhas impressas” classifica a variação entre a leitura mais recente do dia e a leitura válida imediatamente anterior; o intervalo de cada impressora aparece no detalhe e pode incluir páginas impressas antes de hoje se a leitura-base for antiga. O indicador separado “Páginas medidas hoje” continua exigindo duas leituras distintas no mesmo dia para confirmar produção diária. `home_summary.py` deriva os dados persistidos sem iniciar coleta; faltas de baseline, conflitos ou regressões permanecem indisponíveis, não estimados.

## Página da impressora

Na tabela de Impressoras, o nome e o chevron abrem a página dedicada `printer.html?serial=...` (a expansão inline foi removida), minimalista, na mesma largura e cabeçalho das outras páginas e nos mesmos componentes padronizados do painel: nome com status ao lado (Saudável/Alerta/Com Problemas/Offline), subtítulo Fabricante + modelo embaixo do nome (sem duplicar fabricante já prefixado no modelo) e botão Voltar abaixo do subtítulo à esquerda, no mesmo tamanho padrão das páginas de formulário, com o IP no Resumo; Consumíveis com a vida útil completa (a antiga seção Manutenção, sem duplicar) e Folhas impressas em barras dos últimos 7 meses com coleta, animadas e ocupando a altura do card à esquerda, Resumo enxuto (contador e mês com a unidade Páginas junto do valor, sem descrições secundárias; localização, pool, patrimônio, série, última coleta válida e previsão de troca do toner) e Últimas trocas à direita; abaixo, os Dados brutos organizados da página de manutenção (Contadores de páginas, Informações do equipamento, páginas digitalizadas, substituições, encravamentos de papel e no ADF e Histórico de dados, só título e tabela). Sem KPIs, sem ECO, sem banner de offline: em erro/offline o status ao lado do nome basta e os últimos valores conhecidos aparecem acinzentados. Registrar troca leva à página já existente `exchange_add.html?serial=...` com a impressora pré-selecionada; editar (na tabela e no detalhe) abre `printer_add.html?serial=...` em modo edição, com o formulário pré-preenchido e o serial fixo, e volta para a página de origem ao salvar/cancelar; remover continua confirmação em modal e volta para a lista e o Voltar preserva filtros, página e posição da lista. Tudo vem derivado do backend em `GET /api/printer?serial=...` (serial ausente é 400, inexistente é 404, sem dado de outra impressora; título de exibição das seções brutas é derivado dos itens, pois o equipamento repete o mesmo heading para substituições e encravamentos); a página só renderiza. O papel Visualização só lê: sem Registrar troca/editar/remover na tela e escrita rejeitada com 403 no servidor.

## Indicadores de consumíveis

O painel apresenta os resultados persistidos pelo analisador. As estimativas são calculadas separadamente por impressora e consumível:

- **Custo por página:** preço médio registrado dividido pela média de páginas por ciclo.
- **Vida útil restante:** páginas restantes estimadas = média de páginas por ciclo × nível atual em porcentagem ÷ 100; os dias restantes dividem esse resultado pela média de páginas por dia útil.
- **Ritmo de impressão:** variação recente dos contadores dividida pelo número de dias úteis do período.
- **Compra de toner:** sem unidade compatível em estoque, a compra é necessária; com estoque, a recomendação aparece quando a troca prevista está a menos de 20 dias úteis. Com exatamente 20 dias úteis, o item ainda fica em dia.
- **Outros consumíveis:** a recomendação de compra começa em 20% ou menos, mesmo que exista unidade em estoque.
- **Alerta crítico:** toner e demais consumíveis ficam críticos em 10% ou menos quando não há unidade compatível em estoque.

Em `web/consumables_dashboard.html`, o período **Consolidado** soma os dados de todo o escopo em uma única categoria, sem dividir os gráficos por mês; inclui eventos com e sem data. Isso permite comparar o gasto estimado acumulado por impressora em colunas. A série **Total de páginas** mostra o contador atual completo por impressora, acumulado ao longo do uso do equipamento. Ela independe do início da coleta e ignora os filtros de período e suprimentos, respeitando a seleção de impressoras. As demais séries de páginas continuam mostrando a variação mensal entre leituras observadas. As opções também estão disponíveis no gráfico comparativo.

Uma data estimada de troca exige pelo menos duas medições de ciclo com contador e nível suficientes. Fins de semana são descontados no prazo; feriados não. Os estados e estimativas são gerados por `printers44/toner_analyzer.py`, após coleta ou alteração do estoque.

### Página ECO

Na página `web/eco_dashboard.html`, o texto do banner (páginas impressas e o balão branco rotativo) fica fixo no total geral — leitura mais recente de todas as impressoras, ignorando os filtros — enquanto a floresta, os cards de indicadores, a tabela por impressora e os modais comparativos acompanham o período e a impressora selecionados. Contadores de página não são atribuídos a um suprimento, portanto não há filtro de consumíveis nessa página. Em “Todo o período”, usa-se a leitura mais recente de cada impressora; em períodos delimitados, soma-se a variação entre leituras observadas no intervalo. Impressoras sem contador disponível ficam sem estimativa, em vez de serem tratadas como zero. A página usa os dados persistidos e não inicia coleta.

Os equivalentes ambientais são aproximações por folha A4 simples: água associada à produção do papel de 7,5 L, emissão de 4,64 g CO₂e e custo de papel de R$ 0,06. O equivalente em árvores estima massa de papel usando 80 g/m², formato A4 e a referência de 17 árvores por tonelada curta de papel economizado. Isso não mede água consumida pela organização nem árvores efetivamente abatidas; frente e verso, cobertura, energia, toner, mão de obra e preço real não são conhecidos. A tela informa as premissas e fontes junto aos indicadores.

Fontes citadas na página ECO (a página em si não busca rede externa):
estudo de ciclo de vida do papel (https://www.sciencedirect.com/science/article/abs/pii/S0959652611004409),
Universidade de Twente (https://research.utwente.nl/en/publications/the-green-and-blue-water-footprint-of-paper-products-methodologic/)
e EPA (https://19january2017snapshot.epa.gov/sites/production/files/2015-09/documents/tesol.pdf).

## Dados e portabilidade

O executável contém o código Python e as páginas HTML/CSS. Arquivos mutáveis ficam em `config/` e `data/`. Preserve essas duas pastas ao fazer backup ou atualizar o executável; `data/printers.sqlite3` contém retratos, leituras, trocas, estoque, análises e configurações. Os diagnósticos ficam em arquivos `.txt` dentro de `data/logs/`, incluindo o log rotativo do serviço e os detalhes de erro da coleta; a interface mostra apenas mensagens genéricas.

Configuração de execução:

- Perfis de fabricantes no banco; o perfil Brother inicial registra seletores da página inicial, monitor, login, manutenção, erros, contadores e classificação.
- Configuração legada sanitizada no banco: nomes opcionais das variáveis de ambiente para autenticação HTTP; senhas nunca em texto claro.
- `config/printer_credentials.txt`: credenciais cifradas pelo DPAPI da máquina. Configure ou troque com `python -m printers44.printer_credentials` em um terminal elevado e execute `tools/install_service.ps1` como administrador para restringir a ACL do arquivo. Essa proteção é vinculada à máquina; configure de novo ao migrar para outro computador.
- Inventário de impressoras no banco. URLs `https://` são preservadas na consulta (sem rebaixamento silencioso para HTTP); validação de certificado é configurável por impressora/perfil/política.
- Configurações do serviço no banco: intervalo periódico, interface (`webHost`), porta (`webPort`) e parâmetros TLS. Se TLS estiver ativo, o serviço exige certificado e chave em arquivos PEM, com leitura restrita ao serviço e aos administradores.
- Configuração de acesso no banco: endereço LDAP/LDAPS, Base DN, mapeamento e listas locais de membros dos perfis; não contém senhas.
- Configuração de notificações ChatSeguro no banco (remetente, destinatários e eventos de transição de estado); a senha do remetente fica cifrada em `config/chatseguro.dpapi` (DPAPI de máquina, recadastrar ao migrar), nunca no banco. A conta remetente precisa da opção API liberada no admin do ChatSeguro.
- Usuários locais no banco: hashes e salts das contas locais; o arquivo do banco deve ter ACL NTFS restrita.

Para cadastrar fabricante, abra **Configurações → Perfis de seletores**, crie um perfil baseado no perfil inicial e atualize os seletores CSS e padrões para as páginas do equipamento. Depois de salvo, o fabricante aparece no cadastro. A coleta usa somente o perfil associado; perfil ausente ou inválido gera erro explícito, sem aplicar regras de outro fabricante.

Não distribua credenciais nem inventário de rede fora do ambiente autorizado.

## Migração v5 e rollback

`printers44/migrate_json.py` é o importador único dos JSONs legados para o SQLite canônico (`data/printers.sqlite3`, WAL, schema versionado). O bootstrap do serviço chama a migração automaticamente; o CLI continua útil para ensaio:

```powershell
python -m printers44.migrate_json --root <raiz> --dry-run
python -m printers44.migrate_json --root <raiz>
python -m printers44.migrate_json --root <raiz> --export-to <destino>
```

Segunda execução é no-op marcado; `--force` repete de forma idempotente. Arquivo/registro corrompido vai para quarentena e a subida v5 falha fechada com os JSONs originais preservados. Segredo nunca é lido nem gravado em texto claro no banco. Depois da migração, os JSONs são arquivados em `data/archive/` e o runtime não os lê nem escreve. Rollback é manual: serviço parado, código anterior restaurado e JSONs do backup datado restaurados sobre `config/`/`data/`.

## Coleta e integridade

`printers44/printer_collector.py` é o fluxo completo: status do monitor, toner, manutenção, contadores, retratos e histórico. `printers44/consumables_collector.py` permanece como comando auxiliar e reutiliza o mesmo coletor. As consultas acessam as impressoras por HTTP; o login reconhecido usa a mesma sessão para manter cookies durante a leitura das páginas protegidas. A falha de conexão/login não é convertida em nível zero.

As regras de histórico, detecção de trocas, cálculo de ciclo e estoque compatível estão descritas em `AGENTS.md`. O painel apresenta os dados do banco via API; o analisador Python calcula os estados e indicadores de compra descritos acima.

## Testes

Execute a suíte sem consultar impressoras reais:

```powershell
python -m unittest discover -s tests -v
```

Os testes iniciam o servidor em porta temporária e usam pastas temporárias (nada de `config/`/`data/` reais, nenhuma coleta real). `tests/test_fase7_ensaio.py` ensaia o ciclo completo sintético: dry-run, migração com conferência por contagem/hash/saldos, exportação, coleta simulada com sessão fake pelo pipeline, API, restauração de backup e rollback de arquivos.





## Perfis de seletores: input manual dos IDs (universalidade)

O Printers é universal: instalar em outra empresa não exige mudar código, só apontar os IDs/seletores das páginas HTML dos equipamentos. Isso é o **perfil de seletores** gravado no banco, administrado em **Configurações → Perfis de seletores**. A coleta usa exclusivamente o perfil associado à impressora no cadastro (campo Fabricante); perfil ausente ou inválido gera erro explícito de perfil, sem aplicar regra de outro fabricante e sem fingir online.

### O que um perfil declara

- **Identidade**: `id` interno único (letras sem acento, números, hífen ou sublinhado; salvo na impressora), nome exibido único, família/modelo cobertos (opcional, com regex de modelo).
- **Conexão**: esquema de autenticação (`form`, `basic` ou `digest`), verificação TLS (`tlsVerify` true/false ou caminho de CA). HTTPS autoassinado segue em HTTPS sem verificar cadeia quando não há CA declarada, marcando `tlsUnverified` — nunca rebaixa para HTTP.
- **Home**: seletores dos blocos de suprimento, nome, nível (atributo/style com máximo), contêiner e texto do monitor de status e regex de estados normais.
- **Login** (opcional): formulário, campos de usuário/senha, botão e opção selecionada. Login só-GET é último recurso declarado.
- **Manutenção** (opcional): caminho ou localização por link, conteúdo, grupos, rótulos/valores, tabela de erros (`errorTableEnabled`), contadores e vida útil restante.
- **`consumablesSource`**: fonte dos níveis de consumíveis, `home` (padrão, compatível com perfis antigos) ou `maintenance`. Equipamentos Brother exibem os % na página de manutenção, então o perfil Brother usa `maintenance`: os níveis vêm da página de manutenção já buscada, sem requisição extra. Se a manutenção exigir login e a autenticação falhar, os níveis somem da coleta — o cadastro precisa marcar corretamente se a manutenção exige login. Quando a manutenção não traz nenhum percentual (ex.: tanque de tinta), o nível lido na home é mantido em vez de apagado; equipamento que não expõe nível em lugar nenhum fica sem consumível monitorado, sem percentual inventado. O contador de páginas de cada coleta bem-sucedida é gravado em observação própria na tabela de contador do banco, fora das observações de consumível, para a produção mensal existir também nessas impressoras.
- **Catálogo**: tipos/cores de consumíveis declarados como dado; identidade canônica é tipo+cor (toner sem cor é o preto), para home e manutenção não duplicarem o mesmo suprimento.

### Alternativas com ponto e vírgula

Qualquer campo de seletor CSS aceita dois ou mais seletores separados por `;`, tentados em ordem até um casar — útil quando o firmware muda o HTML entre páginas/modelos. `;` dentro de atributo entre aspas ou entre colchetes/parênteses não separa. Alternativa vazia (`;;` ou `;` nas pontas) e parte inválida são rejeitadas ao salvar. Todos falhando = ausência de dado, nunca zero inventado.

### CSV para agents (import/export)

A tela de perfis exporta e importa CSV pensado para agents preencherem, não para humanos:

- **Exportar template CSV**: modelo genérico/exemplo (`exemplo-fabricante`), com bloco de comentários `#` instruindo o formato. Template não é perfil real.
- **Exportar perfil atual**: o perfil selecionado no mesmo formato.
- **Importar CSV**: uma linha por campo — `profile_id,section,field,value,required,type,description,example` — preencher só `value` (e `profile_id`, igual em todas as linhas). Vários perfis no mesmo arquivo repetindo linhas com outro `profile_id`. Booleanos como `true/false`, listas separadas por `|`, regex Python case-insensitive (padrões de nível exigem grupo 1 numérico), seção opcional ausente via `enabled=false`.
- A importação valida tudo no servidor antes de salvar, com erro citando linha e campo. Perfil existente **não** é sobrescrito sem confirmação explícita (overwrite). Atenção: a importação usa o que está no arquivo — nome exibido e `id` do CSV mandam, não o formulário da tela. Para criar perfil novo a partir de outro, troque `profile_id`, `profile.id` e `profile.name` no CSV.
- **Backup automático**: todo salvamento de perfis — import com overwrite ou salvar pela tela — gera antes cópia da versão anterior no banco (`profileBackups`), retenção das últimas 20; falha de backup aborta o salvamento. Sobrescrever nunca é irreversível.

## Tema, status e permissões (resumo)

- Referência de design/UX: Snipe-IT, ícones Font Awesome solid, sidebar escura; sem emoji nem ícone outline desenhado.
- Status: `offline` é quando a interface web não conecta (timeout/recusa/sem conectar), mesmo respondendo ping — desligada, dormindo ou web morta; badge cinza-azulado `#e2e8f0/#475569` no claro, sólido `#475569` no escuro. `error` é só quando o HTTP responde mas a coleta falha (status HTTP, TLS, login, perfil, seletor, parse). A sonda TCP/ping fica como diagnóstico só no log de coleta (`data/logs/coleta-erros.txt`): na tela não há justificativa técnica — o modal de status (offline/com problemas) mostra apenas "Dados desatualizados desde DD/MM/AAAA, HH:MM" (sem data conhecida, só "Dados desatualizados"). Em erro/offline, os últimos consumíveis conhecidos aparecem acinzentados.
- Cores de status imutáveis: sucesso `#16845b`, atenção `#f39c12`, erro `#c43d3d`. No escuro, sólido nessas cores; no claro, pares originais exatos `#d5f4e6/#27ae60`, `#fff3cd/#f39c12`, `#f8d7da/#e74c3c`. Ícones de KPI e status não mudam com o accent; sem clareamento automático da cor escolhida; contraste baixo nunca bloqueia salvar tema, só avisa.
- Identidade visual com escopo pessoal × global; modo claro/escuro/sistema só com ícones sol/lua/PC ao lado da Paleta; prévia acompanha o modo efetivo.
- Papéis: Visualização (somente leitura — sem botão Registrar troca, Configurações só com Identidade visual, escrita rejeitada com 403 no servidor), Técnico e Administrador.
- ECO "Impacto Ambiental": floresta no claro, floresta à noite no escuro; a floresta é o gráfico — quantidade suave pela frota (base 20 árvores até 10 impressoras, +1 por impressora acima de 10, teto 40 com 30), cada toco vale 10 equivalentes do período filtrado, cenário degrada até deserto com todas cortadas. O texto do banner (páginas e balão branco) fica fixo no total geral de todas as impressoras; floresta, cards, tabela e modais seguem o filtro. Os pinheiros escuros têm tom próprio mais profundo que o solo, para não sumirem contra ele no claro nem no escuro.
