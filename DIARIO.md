## Código, interface e configuração separados em pastas (2026-11-24)

Os módulos Python foram agrupados em `printers44/`, as páginas e o tema em `web/`, scripts e dependências de build em `tools/`, e inventário/configuração local em `config/`. Imports, caminhos de runtime, testes, documentação, build PyInstaller e scripts do serviço foram alinhados à nova estrutura. O executável continua na raiz para manter o serviço Windows e os arquivos mutáveis permanecem externos ao bundle. O arquivo `.spec` agora deriva a raiz da própria localização e inclui assets dentro de `web/`.

# Diário de alterações do Printers 4.4

## Redesenho do painel da home (2026-12-21; branch `printers44-home-dashboard`)

A área abaixo dos quatro indicadores passou a uma grade de 12 colunas: “Folhas impressas” (8 colunas) ao lado de “Saúde da frota” (4); “Toners por impressora” em largura total; “Impacto ambiental” (5) ao lado de “Atenção à frota” (7); “Atividade recente” e “Últimas trocas” (6 + 6) em linha do tempo. O cabeçalho mostra hora da última coleta, conectividade e suprimentos monitorados, e cada indicador ganhou uma linha de apoio com o contexto persistido (impressoras conectadas, cobertura do dia, nomes em alerta ou críticos) e uma faixa de cor por tom.

Os toners deixaram a rotação de um anel por vez e aparecem todos simultaneamente, do menor para o maior, em anéis SVG com `stroke-dashoffset` animado por JavaScript; o ECO deixou a rotação e mostra os quatro indicadores ao mesmo tempo. `printers44/home_summary.py` passou a derivar `fleetStatus` (operating, alert, critical, noResponse, `monitorStatuses` e `lastCollectionAt`) a partir dos snapshots, com novo teste em `tests/test_home_summary.py`; o navegador não recalcula classificações nem datas. Os estilos usam as variáveis `--theme-*`, com âmbar fixo para alerta e vermelho para crítico.

Validação: suíte completa (75 testes) OK; prévia local somente leitura por servidor Node temporário, sem coleta, renderizada no Edge headless em 1600, 900 e 420 px. Observado que, em telas estreitas, o shell da barra lateral recua o conteúdo e estoura à direita também em páginas não alteradas; o comportamento é anterior e fica para o redesenho global.

Revisão pela orientação do usuário: removidas as pílulas de última coleta/conectividade/suprimentos do topo e o painel “Saúde da frota” do primeiro desenho, que repetia os indicadores; removidos os textos explicativos e as linhas de apoio dos cards, deixando títulos curtos e subtítulos de uma linha. Layout final: Folhas impressas (8) + Pendências (4), Toners (12), Impacto ambiental (5) + Últimas trocas (7). A palavra “frota” foi substituída nos textos da home e também nos textos visíveis de exchange_add, printer_dashboard, exchange_add.js e panel_management.js.

O painel “Pendências” agora combina um anel SVG compacto para críticas e alertas com suas listas detalhadas. As fatias e contagens vêm exclusivamente de `criticalItems` e `alertPrinters` persistidos; quando a análise de estoque está incompleta, as críticas e o total recebem `+`, sem converter ausência em zero. O anel tem rótulo acessível, estados explícitos de carregamento/indisponibilidade e respeita movimento reduzido.

O total de “Páginas hoje” e o gráfico “Folhas impressas” da home agora usam o mesmo cálculo do período Hoje em Relatórios: somam deltas válidos consecutivos com leitura final no dia, inclusive a primeira leitura de hoje contra o baseline anterior. KPI e gráfico compartilham os mesmos dados gerados no backend; se faltar intervalo válido em alguma impressora ou houver conflito no dia/baseline, o total completo permanece indisponível. Os cards e o cabeçalho da home também foram alinhados às classes compartilhadas dos demais painéis.

## Correção do build e atualização do serviço — Printers 4.4 (2026-12-18)

`tools/update_service.ps1` agora passa `.build/deployment` explicitamente como origem ao instalador e verifica o código de saída antes de exibir sucesso. `tools/install_service.ps1` ignora a cópia de arquivos quando a origem já é a raiz da instalação, evitando copiar `printers44.exe` para si mesmo e recursar sobre as próprias pastas. A compilação continua sendo feita em staging; nenhuma configuração ou dado operacional é substituído pelo build.

## Carregamento inicial resiliente da frota — Printers 4.4 (2026-12-18)

O painel da frota repete uma vez, após uma pausa curta, as leituras do índice e dos snapshots quando uma resposta ou leitura JSON falha. Falhas persistentes continuam apresentando indisponibilidade explícita; não há carregamento parcial, estimativa de dados nem coleta iniciada pela interface.

## Navegação estável do painel de impressoras — Printers 4.4 (2026-12-18)

O destino “Impressoras” agora usa navegação completa, em vez de substituir o conteúdo pela SPA. Assim, o painel inicia suas leituras no ciclo normal de carregamento do documento, mantendo a navegação SPA nas demais páginas.

## Fase 1 — Estados de carregamento, trocas sem data e status (Printers 4.4; commit `347bd33`; 2026-12-18)

As páginas da home, frota, consumíveis, formulários e CSV agora distinguem carregamento, erro e ausência de dados de resultados vazios/zero. A frota rejeita retratos inválidos, a interface mantém rótulos coerentes com os estados operacionais, e trocas sem data conhecida são ordenadas pelo horário de registro sem apresentá-lo como data da troca.

## Ranking de folhas pela leitura anterior (2026-12-18)

O gráfico “Folhas impressas” agora compara o contador da leitura válida mais recente de hoje com a leitura válida imediatamente anterior da mesma impressora, permitindo exibir ranking mesmo quando houve apenas uma coleta hoje. Datas/horas do intervalo são mostradas no detalhe e no título acessível de cada coluna; a janela pode incluir um ou mais dias anteriores. Baseline ausente, valores conflitantes ou regressão mantêm o valor indisponível. O indicador “Páginas medidas hoje” preserva a confirmação estrita por duas leituras do mesmo dia.

## Botões de retorno nos formulários (2026-12-17)

As páginas de cadastro de impressora, compra de consumível, registro de troca e geração de relatório agora exibem, abaixo do título, um botão “Voltar” com ícone e estilo alinhados às páginas de configuração. Cada botão retorna ao painel que abriu o formulário.

## Robustez do carregamento dos anéis (2026-12-17)

Anéis que começavam com raio zero podiam permanecer em branco se o navegador suspendesse os quadros de animação. Foi acrescentado um redesenho final de segurança após um breve limite e ao retornar à aba, preservando a animação progressiva quando o navegador está ativo.

## Animação e destaque dos gráficos de relatórios (2026-12-17)

Os dados dos gráficos de colunas, linhas, radar e anel agora são desenhados progressivamente no próprio canvas, sem animar o gráfico inteiro: colunas sobem da base, linhas são traçadas pelo percurso, polígonos expandem a partir da escala, e as fatias dos anéis preenchem em sequência os arcos sobre uma pista cinza. O movimento respeita a preferência do sistema por animações reduzidas. Em páginas impressas com períodos menores que três meses, inclusive Hoje, o radar usa as impressoras com leituras válidas como eixos, inclusive quando o total medido é zero. Na comparação, pode alinhar seleções diferentes pela união das impressoras; para a mesma métrica, ambos os lados compartilham a escala. O hover numa coluna, ponto ou fatia realça o dado correspondente e sua legenda enquanto reduz a intensidade das demais séries; passar sobre o nome na legenda aplica o mesmo destaque. No agrupamento por impressora e suprimento, o nome da impressora realça todas as séries vinculadas a ela.

## Transição dos indicadores ambientais (2026-12-17)

Os indicadores rotativos do card ECO agora fazem uma saída breve com desfoque leve e deslocamento, seguida pela entrada do próximo indicador; o ícone usa uma rotação curta sincronizada. O movimento é desativado quando o sistema solicita redução de animações.

## Impacto ambiental e histórico de trocas na home (2026-12-17)

O título “Impacto do papel” passou a “Impacto ambiental” e seu cartão usa cinco colunas para ficar ao lado de “Atenção à frota”, com sete. O anel de toner voltou ao fundo claro, sem moldura própria, preservando o aro colorido ampliado e espesso. “Últimas trocas” agora usa uma lista própria de até cinco eventos mais recentes, automáticos ou manuais, em ordem decrescente; trocas manuais com data desconhecida usam o horário de registro para ordenar e deixam essa condição explícita.

## Anéis de toner ampliados e previsão de troca (2026-12-17)

Os anéis ficaram maiores e mais espessos, com arco em gradiente inspirado na referência enviada. A leitura mostra somente o nome da impressora e o percentual; quando a análise persistida tem `estimatedReplacementDate`, a data prevista aparece abaixo do nome. `home_summary.py` repassa a data sem recalcular a previsão na interface.

## Organização e gráficos da página inicial (2026-12-17)

O gráfico de produção diária agora ocupa a largura disponível no cartão, com área de plotagem ampliada. A seção “Todos os toners” apresenta um anel por vez: o arco parte de 100%, reduz até o percentual atual e então anima a entrada do próximo toner. Os cards de indicadores foram reordenados para deixar “Em alerta” como penúltimo e “Atenção crítica” como último. A grade também distribui em duas colunas o impacto do papel, a atenção à frota, a atividade e as trocas recentes.

## Gráfico de colunas para a produção diária (2026-12-16)

Substituída a barra horizontal repetida da home por colunas comparativas com escala numérica, linhas de referência, valores e cores da paleta dos relatórios. O gráfico mantém as cinco maiores produções confirmadas e o detalhe continua exibindo a frota toda. Removidos os círculos decorativos do banner e os textos auxiliares sob os quatro indicadores.

## Nova apresentação da página inicial (2026-12-16)

A home ganhou um painel operacional com destaque para o estado da frota na última coleta, quatro indicadores, produção diária resumida nas cinco maiores impressoras, menores níveis, atenção agrupada e atividade recente. A identidade azul do Printers foi mantida e o layout se adapta a telas estreitas; os dados permanecem derivados do resumo persistido, sem iniciar coleta ou estimar páginas ausentes.

## Rodapés de paginação padronizados (2026-12-16)

Os rodapés das tabelas agora mantêm a informação e os controles juntos à direita, com os botões em linha e separação superior uniforme, incluindo impressoras, relatórios, estoque, compras e trocas.

## Títulos dos gráficos de acordo com o período (2026-12-16)

Os títulos de páginas, gastos e trocas agora dizem “por mês” somente quando o filtro está em “Por Mês”. Períodos como Hoje, Este mês e Personalizado usam “no período”, acompanhando o intervalo exibido e evitando o desencontro entre filtro e título.

## Preservar consumíveis individuais na frota (2026-12-14)

A tabela de impressoras escondia dados extras de manutenção nos modelos Brother com fusor, unidade laser e kits de alimentação: a normalização tratava cada campo `life_remaining` como percentual da peça anterior, sobrescrevendo os itens já identificados pelo coletor. A apresentação agora mantém cada consumível independente e ainda reconhece snapshots antigos com uma linha isolada “Life Remaining”. A regra foi extraída para `web/maintenance_display.js` e coberta por testes Node.

## Formulários operacionais em páginas próprias (2026-12-14)

As ações Gerar Relatório, Registrar troca, Adicionar consumível e Adicionar impressora agora abrem páginas HTML dedicadas no padrão visual compartilhado. A página de CSV recebe o escopo atual do painel e permite refinar período, métrica, impressoras e suprimentos antes do download. As páginas e scripts foram adicionados à navegação interna autenticada e à lista de assets do build.

## Nenhuma autenticação quando a opção está desmarcada (2026-12-14)

Por orientação operacional, `maintenanceAuthRequired` agora controla qualquer tentativa de autenticação da impressora: desmarcado, o coletor não envia credenciais nem à página inicial nem à manutenção. Se a página ainda contiver dados públicos, eles são extraídos sem login; a coleta fica como erro somente quando não há dados utilizáveis. Detalhes técnicos vão para `data/logs/coleta-erros.txt`; snapshots e painel mantêm mensagens genéricas. Logs de serviço e proxy usam extensão `.txt` em `data/logs/`.

## Autenticação respeita o cadastro da impressora (2026-12-14)

Uma interpretação anterior deixava o login da página inicial independente da opção. Ela foi corrigida após esclarecimento de que impressoras com a caixa desmarcada não devem ser autenticadas.

## Login condicional na página de manutenção (2026-12-11)

A coleta envia credenciais à página de manutenção somente quando a caixa está marcada. Em 2026-12-14, a regra foi ampliada para bloquear também o login da página inicial quando desmarcada.

## Compatibilidade com opções LDAP booleanas antigas (2026-12-11)

A validação convertia opções booleanas LDAP em texto ao normalizar os demais campos, e configurações legadas também podem conter `"True"`/`"False"`. As opções são preservadas como booleanos e os valores legados são normalizados ao carregar, evitando que bloqueiem salvamentos nas telas de grupos e serviço.

## Modal dos cards de impressoras na navegação interna (2026-12-11)

O modal aberto pelos cards de status foi movido para dentro de `main.main-content`. A navegação interna substitui apenas esse elemento; antes, o modal ficava fora dele e não era incluído ao entrar na página sem recarga, fazendo os cards falharem ao tentar abrir um modal ausente.

## Redução do flash de navegação (2026-12-11)

Durante a inicialização, o cabeçalho autenticado não fica mais invisível: o shell reserva a coluna, mostra o cabeçalho e mantém uma faixa lateral provisória enquanto valida a sessão. A sessão e o fragmento da barra lateral são carregados em paralelo, reduzindo o intervalo até a navegação completa aparecer.

## Ajustes do shell e da navegação lateral (2026-12-11)

A navegação lateral mantém os ícones agrupados no topo em linhas fixas de 48px, sem distribuir os itens pela altura inteira; a lista ainda rola em telas baixas. O reset visual de Impressoras abrange as áreas próprias da página, incluindo modais, mas exclui a barra lateral compartilhada para preservar seu padding. Os rótulos e valores dos cards da home agora usam a tipografia e o espaçamento dos cards de Impressoras. Consumíveis usa ícone de gota e ECO usa ícone de folha. Em larguras intermediárias, o nome da sessão e os controles do cabeçalho ocupam menos espaço para não avançarem sobre o conteúdo. A geometria da coluna principal continua vinculada à largura da navegação em desktop e permanece no recuo compacto quando a barra se sobrepõe em telas estreitas.

## Login alinhado ao painel e sessões mais longas (2026-12-11)

A tela de login agora remove o espaço superior herdado do tema, usa o cabeçalho, cores, fundo e cartões do painel e abre com Active Directory selecionado. Se o AD não estiver configurado, a tela seleciona automaticamente a conta local. A expiração por inatividade passou de 30 minutos para 2 horas, e o limite absoluto passou de 12 para 24 horas; a política foi atualizada no guia.

## Períodos e gráficos de anel nos Relatórios (2026-12-10)

Os filtros dos dois gráficos agora começam em “Todo o período”, seguido por “Por Mês”. O período completo de páginas usa os contadores atuais acumulados por impressora, corrigindo o total central do anel; “Por Mês” desenha um anel para cada mês. O formato “Pizza” foi renomeado para “Anel”, inclusive na configuração do comparativo. Corrigido o espaço do modo Personalizado para acomodar datas sem sobrepor os campos seguintes. Fatias, pontos de linha e colunas agora ganham destaque sutil ao passar o ponteiro e exibem série, mês e valor próximo ao elemento.


## Grade da home e rolagem dos modais (2026-12-10)

A home tinha herdado uma grade antiga de cinco colunas, deixando o quarto indicador ocupando só quatro quintos da largura disponível. Agora os quatro cards usam quatro colunas iguais no desktop e o layout responsivo mantém duas/uma coluna em telas menores. O tema compartilhado oculta as barras de rolagem visíveis em todos os modais das páginas, sem impedir o acesso ao conteúdo longo por mouse, toque ou teclado. O spec do PyInstaller foi alinhado ao build e inclui os dois scripts compartilhados das tabelas.

## Largura e cabeçalhos iguais entre páginas (2026-12-10)

Removida a largura reduzida que limitava a home a 1440px; agora ela usa os mesmos 1760px de `.main-content` nas demais telas. Os subtítulos de Críticos e Alertas passam a ocupar uma linha própria abaixo do título, com o contador alinhado à direita, preservando a hierarquia dos cabeçalhos das outras páginas.


## Padronização final dos cards e modais da home (2026-12-09)

Removido o modo de editar widgets e suas preferências locais. O cabeçalho da home, os cards de indicadores e os títulos/subtítulos dos painéis seguem as medidas e a tipografia de `printer_dashboard.html`. Os quatro detalhes usam o padrão `eco-modal`/`report-detail-row`: impressoras vêm do catálogo e exibem apenas nome, modelo e IP; páginas medidas hoje são classificadas em ordem decrescente com o valor em destaque; críticos e alertas usam cartões numerados com ícone, detalhe e nível/estado alinhados. A suíte, a estrutura HTML e o JavaScript foram verificados; a página é responsiva e respeita movimento reduzido.

## Ajuste de interação e cartões da home (2026-12-09)

Os quatro cartões de indicador da home agora usam as dimensões, elevação e animação de foco/hover do painel de impressoras; cada um abre um modal azul de detalhes com fechamento por botão, clique no fundo ou Escape. A edição lineariza temporariamente os widgets numa lista, mostra o espaço de destino durante o arraste, mantém setas explícitas para mover e anima as mudanças de posição.

## Home executiva reformulada (2026-12-09)

A home foi simplificada com cartões de indicadores independentes para impressoras, páginas medidas hoje, críticos e alertas. Críticos reúnem falhas/indisponibilidade e consumíveis zerados na frota, além de itens `critical_no_stock` da análise atualizada; alertas vêm do estado operacional e avisos do monitor. Permanecem produção diária, menores níveis e registros recentes; foram removidos conectividade, compras recomendadas, críticos sem reserva, qualidade dos dados, acessos rápidos, timestamp e recarga manual.

A edição acontece no próprio painel: arrastar para reordenar, remover cartões e adicionar novamente pela biblioteca, com preferências por navegador e layout responsivo. O resumo de `home_summary.py` continua sendo somente uma apresentação de dados persistidos, sem iniciar coletas.


## Ordenação mensal das colunas (2026-12-09)

Nos gráficos de colunas com divisão mensal, as opções “Menor para maior” e “Maior para menor” agora ordenam as impressoras separadamente dentro de cada mês. As cores e a legenda permanecem vinculadas a cada impressora. Totais consolidados e a série de total de páginas continuam ordenando pelas somas das séries no período; gráficos de linha preservam a ordem das séries para manter a leitura consistente.

## Comparativo e filtros responsivos (2026-12-09)

Removidas da visualização as descrições abaixo dos títulos dos gráficos para liberar espaço útil. Ao abrir a comparação, filtros principal e comparativo agora dividem o espaço em duas colunas iguais; em telas estreitas, voltam a empilhar. A ativação anima a expansão do gráfico principal e a entrada do segundo painel e de seus filtros pela direita, respeitando a preferência do sistema por movimento reduzido.

Refinada a simetria dos cartões: ambos têm o mesmo cabeçalho, padding, altura para os períodos e grade de seis campos em três linhas; o botão Comparar fica no cabeçalho principal, enquanto os filtros mantêm a mesma ordem nos dois lados. Períodos personalizados ajustam a altura compartilhada para manter os campos seguintes alinhados.

As grades dos dois cartões agora reservam alturas iguais para cada linha de campos, evitando desalinhamento quando rótulos ou controles variam. O ajuste da altura dos períodos é refeito ao redimensionar a janela; em telas estreitas, os campos voltam a uma coluna sem altura fixa.

## Cores, alinhamento e ordenação dos comparativos (2026-12-09)

As cores das séries de impressora agora permanecem iguais mesmo quando um gráfico agrupa impressora e suprimento. Os painéis comparativos alinham dinamicamente cabeçalho e legenda conforme o conteúdo de cada gráfico. Rótulos de gasto exibem valores compactos arredondados acima das colunas. Incluída ordenação por valor crescente ou decrescente, configurável separadamente nos gráficos principal e comparativo.

## Rótulos de colunas e filtros automáticos (2026-12-09)

Séries únicas agora mostram valores arredondados mesmo em gráficos com muitos períodos, usando rótulos compactos para caber; séries cheias mantêm proteção contra colisões. Os rótulos dos meses seguem intervalos mais largos e não forçam um último rótulo sobreposto. Todos os filtros de período, impressoras e suprimentos aplicam automaticamente nos dois gráficos; o período personalizado aplica quando as duas datas estão preenchidas. Removidos os quatro botões limpar/aplicar do painel e o botão Comparar agora ocupa uma célula rotulada e alinhada no grid. Validação: suíte (40 testes), sintaxe JavaScript e conferência no navegador com o histórico local; filtros automáticos e alinhamento do comparativo foram observados. A leitura dos valores no gráfico de série única motivou o rótulo arredondado compacto.

## Escala real das colunas (2026-12-09)

Corrigido o cálculo do eixo dos gráficos de colunas: a escala agora deriva diretamente do maior valor real da série exibida, e as barras usam essa mesma referência. Antes, todas as colunas podiam ocupar praticamente toda a área do gráfico apesar de os valores serem diferentes. Conferido visualmente no navegador com o histórico local: as páginas mensais agora têm alturas proporcionais (por exemplo, 49 e 740 páginas aparecem claramente em proporções distintas). Nenhuma coleta foi executada.

## Paleta dos gráficos (2026-12-09)

Atualizada somente a paleta dos gráficos do painel de relatórios, inspirada nas cores enviadas e equilibrada com o azul da interface. As séries usam azul, verde, laranja, roxo, teal, coral, grafite e mostarda; a associação estável por impressora mantém as mesmas cores nos gráficos principal e comparativo. As demais cores da página e do tema não foram alteradas.

## Paleta de mil cores (2026-12-09)

Mantidas as oito cores base dos gráficos e adicionadas cores HSL determinísticas até completar 1.000 cores RGB únicas. A posição da impressora no catálogo completo define a cor, preservando-a entre os relatórios e filtros. A expansão está restrita aos gráficos.

## Ajuste da paleta de referência (2026-12-09)

Refinadas as cores iniciais para seguir o exemplo do gráfico enviado: azul, teal, laranja, vermelho, azul acinzentado, malva e roxo, com verde complementar. As cores adicionais mantêm saturação e luminosidade moderadas, preservando as 1.000 cores RGB determinísticas e distintas.

A ordem das oito cores base agora acompanha a ordenação alfabética do catálogo de impressoras para reproduzir melhor a referência: laranja, roxo, azul acinzentado, vermelho, teal, azul, malva e verde. Assim RH fica azul, PCP teal, Financeiro vermelho, Faturamento azul acinzentado e Vendas malva.

## Alinhamento dos comparativos e ações dos filtros (2026-12-08)

Os painéis de gráfico reservam alturas iguais para título e legenda; assim, a área de plotagem e a linha de base ficam alinhadas mesmo quando uma legenda quebra em mais linhas. Os eixos agora escolhem passos arredondados regulares. Os botões Limpar/Aplicar foram aproximados dos controles correspondentes, e há uma ação para limpar o comparativo; as duas limpezas restauram período completo, datas vazias e todos os equipamentos/suprimentos. Validação: suíte completa (40 testes) e sintaxe do JavaScript. Confirmei no navegador a posição das ações e que a limpeza do comparativo restaura “Todo o período” e os escopos completos; a prévia estática não carregou o histórico porque o caminho de dados não é servido nessa rota, então não conferi as barras com dados reais.

## Paleta harmonizada dos relatórios (2026-12-08)

A paleta saturada anterior foi substituída por uma combinação categórica mais equilibrada, com tons moderados e pesos visuais próximos. O mapeamento fixo de cor por impressora continua igual entre os gráficos. Validação: suíte completa e sintaxe do JavaScript embutido.

## Paleta mais viva nos gráficos (2026-12-08)

Substituída a paleta apagada dos relatórios por cores mais saturadas, com azul, vermelho e amarelo/laranja em destaque e outras cores vivas para distinguir as impressoras. O vínculo estável entre impressora e cor permanece compartilhado pelos gráficos comparativos. Validação: sintaxe do JavaScript embutido e suíte completa.

## Cores consistentes nos gráficos comparativos (2026-12-08)

As séries de colunas, linhas, pizza e legendas agora derivam a cor da identidade estável da impressora no catálogo, em vez da posição local da série. Assim, a mesma impressora mantém a cor entre os gráficos principal e comparativo, mesmo quando filtros ou valores alteram a ordem. Em `Por impressora e suprimento`, o suprimento também participa do mapeamento; séries sem identidade conhecida usam a posição como fallback. Validação: suíte completa e sintaxe do JavaScript embutido; não foi feita nova renderização visual no navegador.

## Consolidação de séries e total de páginas nos relatórios (2026-12-08)

Adicionado o período `Consolidado` aos filtros principal e comparativo, para somar o escopo selecionado em uma categoria única sem separação mensal, incluindo eventos com e sem data; isso permite comparar o gasto total por impressora em colunas. Também foi adicionada a série `Total de páginas` aos dois gráficos: ela usa o contador atual completo de cada impressora, sem limitar o resultado ao início da coleta nem aos filtros de período/suprimentos; o filtro de impressoras continua valendo. Os modos mensais continuam baseados nas variações ou eventos observados em cada mês.

## Rodapé global e filtros de compras do estoque (2026-12-07)

O rodapé “Made by Felps” foi padronizado nas cinco páginas HTML e movido para dentro do `body` da página de impressoras. A tabela “Compras cadastradas e usos atribuídos” recebeu busca, filtros por período, destino, consumível e status, além de seletor de linhas por página. Foram removidos textos operacionais e a explicação visual dos indicadores; as fórmulas e regras correspondentes foram documentadas no README.md.

## Busca, filtros e paginação das tabelas (2026-12-07)

As tabelas de estoque, histórico em Trocas e leituras recentes receberam busca, filtros avançados em modal e seletor de linhas por página. A tabela de estoque usa o título “Consumíveis”. Em Trocas, registros automáticos, manuais e sem data conhecida usam cores alinhadas aos cartões de resumo, e o texto exibido para datas ausentes foi simplificado para “Sem data conhecida”. O histórico tabular de trocas foi removido de Relatórios; gráficos e geração de CSV continuam usando os eventos. A interface de leituras foi revisada para usar os estilos compartilhados de modal e controles.

## Painel Trocas e registros manuais (2026-12-07)

A navegação recebeu a área Trocas para consultar o histórico e registrar uma reposição manual por impressora e consumível. A data pode ser conhecida ou marcada como anterior ao controle, sem data; trocas manuais não inventam contador, e registros sem data não alteram estoque sem uma data que permita verificar a compra. O novo endpoint atualiza as análises, e a página foi incluída nos assets do serviço. O botão de atualização manual foi removido de todas as páginas; os painéis continuam carregando dados na abertura.

## Alteração do destino do estoque pela edição (2026-12-07)

O modal de edição de unidade disponível permite mudar o destino para um pool nomeado compatível ou impressora específica compatível. A transferência mantém o ID e os dados da compra, move o registro entre arquivos, atualiza o índice e recalcula as análises; destinos incompatíveis são rejeitados. O modal carrega as opções pelo catálogo e a edição mostra o destino atual.

## Pools nomeados da frota e destino de estoque (2026-12-07)

Impressoras agora recebem um pool nomeado no cadastro e podem mudar ou sair do grupo pela edição. `data/inventory/printer_pools.json` registra as associações, também refletidas no inventário, índice e snapshots. O cadastro de compra oferece grupos com impressoras compatíveis e destinos individuais; processamento de análise, baixa automática e manual respeitam exatamente o grupo ou serial selecionado. A tabela de estoque mostra o pool/destino. Os formulários não usam mais a associação antiga por modelo, e o painel não lê JSON de compra legado. A migração pontual reagrupa os pools de estoque, guarda todos os JSONs tocados em ZIP de reversão e remove cópias legadas dos diretórios operacionais. A suíte automatizada e uma migração em raiz temporária verificaram o isolamento de escopo e o total de unidades antes de alterar os JSONs operacionais.

## Estilo dos modais e cadastro de consumíveis (2026-12-07)

Os formulários modais de impressoras e consumíveis passaram a usar grade responsiva, campos com foco destacado e espaçamento alinhado ao tema Printers. A ação de remover consumível saiu do painel. O cadastro agora reutiliza o catálogo já carregado para determinar os modelos compatíveis, evitando chamadas repetidas; quando a API não responde, a página exibe orientação sem alerta bloqueante para iniciar o serviço e acessar o painel por HTTP.

## Filtros compactos e ações por impressora (2026-12-07)

Os filtros avançados do painel de impressoras agora abrem em modal pelo ícone de filtro. A tabela ganhou busca rápida por nome e paginação com seletor estilizado, sem exibir a contagem junto ao título. Cada impressora tem ações de editar e remover; a edição atualiza os dados do inventário, retrato corrente e índice histórico pela API, mantendo o serial fixo para preservar a identidade dos registros. A remoção segue retirando apenas da frota ativa e preserva os arquivos históricos.

## Painel de consumíveis usa API para carregar a frota (2026-11-17)

`toner_dashboard.html` consultava `printer_data.json`, que o servidor não publica como arquivo estático; o fallback vazio deixava compras e trocas previstas em zero, mesmo com análises persistidas. A página agora obtém a lista pela API `/api/catalog`, preservando os JSONs de análise por impressora como fonte dos indicadores. O teste da página confirma que ela usa a API e não tenta buscar o arquivo raiz.

## Organização dos cadastros e baixa por descarte (2026-11-17)

`management_dashboard.html` segue o padrão visual das outras páginas: breadcrumb, cabeçalho compartilhado, duas colunas por área, cartões brancos e espaçamento/bordas do tema. Impressoras agrupa cadastro e remoção; Consumíveis agrupa compra e baixa. Ao escolher `Descarte`, o seletor de impressora consumidora fica oculto e desabilitado, e a seleção anterior é limpa para impedir atribuição acidental.

## Busca global removida e gestão manual do cadastro/estoque (2026-11-17)

Removida a busca geral do cabeçalho e da tabela de impressoras; filtros específicos de eventos e observações continuam locais às suas tabelas. `management_dashboard.html` agora oferece remoção da frota ativa com preservação do histórico e baixa manual de unidade por consumo compatível ou descarte. O backend atualiza o índice/resumo após remoção e executa `toner_analyzer.analyze_root()` após compra e baixa, mantendo `consumables_analysis.json` sincronizado com o estoque. A baixa identifica a unidade pelo ID e pelo caminho do pool, para não movimentar unidade homônima de outro pool. `make_http_server()` passou a aceitar interface/porta explícitas e os testes usam porta efêmera para nunca falar com o serviço ou impressoras reais; `/api/health` informa a porta efetivamente aberta. Cobertura da API valida cadastro, compra, consumo, descarte, atualização da análise, remoção e preservação histórica.

## Printers4.4: serviço único, painel local e cadastros web (2026-11-17)

Esta pasta é a cópia operacional independente 4.4. O executável `printers44.exe` hospeda o painel e os cadastros locais em `127.0.0.1:8964` e instala um único serviço Windows `printers-collector`; esse serviço inicia o webserver e executa a coleta completa em intervalo configurável. A página Availability, seu link e o coletor independente foram removidos desta versão; o resumo de conectividade usa o snapshot da coleta, mantendo o horário `lastUpdate` já mostrado no detalhe expandido. `management_dashboard.html` oferece cadastro de impressora e compra de consumíveis por API local, delegando validação e persistência às funções existentes. Páginas/CSS entram no bundle; inventário, credenciais, configuração e `data/` ficam externos e graváveis ao lado do EXE. Testes em diretório temporário cobrem rotas, formulários e gravação; nenhuma coleta real é disparada pelos testes.

## Coletores padronizados para HTTP com login de manutenção preservado (2026-11-17)

`printer_connection.py` centraliza a normalização de endereços para HTTP; bases `https://` antigas são convertidas antes das consultas. O coletor remove a configuração TLS e mantém o login de manutenção por formulário, cookies de sessão e `maintenanceAuthRequired`. `availability_checker.py` usa a mesma URL normalizada, e `register_printer.py` sugere HTTP e mantém a opção de autenticação da manutenção. `consumables_collector.py` herda o fluxo pelo coletor principal. O inventário local usa HTTP e preserva os indicadores de login já configurados. Após a remoção indevida do fluxo de login na primeira alteração, ele foi restaurado. Uma nova coleta real recuperou manutenção em seis impressoras (8–10 seções por equipamento); `FATURAMENTO` permaneceu sem resposta por HTTP e sem ping. O intervalo mínimo de uma hora evitou duplicar observações de suprimentos, e snapshots/análises foram atualizados. `README.md` e `AGENTS.md` documentam HTTP com manutenção autenticada.

## Agrupamento de relatórios por total de suprimentos (2026-11-10)

No seletor `Séries` de `consumables_dashboard.html`, a opção agrupada por impressora agora é nomeada `Total suprimentos por impressora`. Ela soma os valores dos suprimentos selecionados por impressora e mês, para gastos estimados e trocas, permitindo ver cada impressora uma única vez (por exemplo, RH) em vez de separar Toner e Drum Unit. A opção `Por impressora e suprimento` continua disponível para detalhar cada item, e `Total geral` soma toda a frota. Páginas totais continuam usando o contador único da impressora.

Este arquivo reúne as alterações recentes que estavam misturadas ao manual em AGENTS.md. As entradas foram mantidas em ordem cronológica e sem a numeração duplicada do guia original.

## Atualização automática dos alertas após coleta e estoque (2026-10-30)

`printer_collector.py` e `consumables_collector.py` agora executam `toner_analyzer.py` depois de persistirem a coleta/histórico. `register_toner.py` também recalcula a análise depois de cadastrar ou baixar unidades. Assim, níveis recém-observados e estoque compatível atualizado chegam a `consumables_analysis.json` antes de o painel ser aberto/atualizado, sem depender de uma execução manual separada. O analisador continua sendo a única fonte das regras de status; a página estática apenas apresenta `critical_no_stock` e não duplica a fórmula em JavaScript. Se a análise automática falhar, a ferramenta reporta isso e a execução manual de `python toner_analyzer.py` continua disponível.

## Lista de unidades disponíveis em estoque (2026-10-30)

Na seção principal de `toner_dashboard.html`, a tabela agora lista as unidades de compra realmente disponíveis (`stockStatus: available`) carregadas dos pools de inventário, uma linha por unidade. Ela mostra consumível/chave, marca e modelo comercial, modelos compatíveis, se a unidade pertence a pool compartilhado ou é exclusiva, data de compra e valor unitário. Os filtros passaram a filtrar modelos compatíveis e tipo de consumível; a busca também considera o produto e a compatibilidade. O total corresponde às unidades disponíveis cadastradas, não às combinações de impressora e consumível monitoradas. Previsões, alertas e análises continuam usando os dados monitorados separadamente.

## Atualização de interface e navegação (2026-10-19)

A página inicial e os menus globais das páginas foram alinhados visualmente à identidade azul de Printers4.3. As cinco páginas HTML de entrada (`home.html`, `printer_dashboard.html`, `availability_dashboard.html`, `consumables_dashboard.html` e `toner_dashboard.html`) compartilham a mesma sequência de navegação: Início, Impressoras, Disponibilidade, Relatórios e Consumíveis. A página corrente recebe `aria-current="page"`; a marca Printers4 retorna à home. Cabeçalho, espaçamentos, busca e botão Atualizar são estilizados no final de `app_theme.css` para prevalecer sobre os estilos legados do painel de impressoras. Em telas estreitas, os links do menu permanecem numa faixa horizontal rolável.

`home.html` funciona como visão geral executiva: resume quantidade de impressoras com retrato, conectividade da última verificação independente e estados de compra/alerta presentes na análise persistida por consumível. Os totais são lidos de `data/history/index.json`, snapshots, `data/availability/latest.json` e `consumables_analysis.json`; a página não coleta dispositivos nem recalcula a política de compra. Se um arquivo ainda não existe ou não pode ser lido, o indicador correspondente permanece indisponível (`—`). Os quatro cartões de área levam aos respectivos painéis. A busca da home filtra esses cartões; a busca da disponibilidade filtra a tabela já carregada.

Ao alterar a navegação, preserve todos os cinco destinos, o destaque acessível da página corrente e a estrutura `.header`/`.header-content`/`.header-actions`/`.header-nav` definida em `app_theme.css`. Para qualquer nova página HTML de entrada, reutilize esse cabeçalho e o tema em vez de criar cores ou espaçamentos próprios. Relatórios exportados são documentos gerados e não fazem parte da navegação entre páginas.

## Resumo operacional da home (2026-10-19)

`home_summary.py` cria `data/home_summary.json` a partir do manifesto, partições de leituras/trocas, retratos atuais, disponibilidade e análises por impressora. A escrita usa arquivo temporário e substituição atômica. `printer_collector.py` atualiza o resumo depois de salvar a coleta; `availability_checker.py` atualiza depois de persistir conectividade; `toner_analyzer.py` atualiza depois de regenerar as análises. O resumo não consulta a rede e não altera leituras, estoque ou eventos de troca. A home apenas apresenta o JSON gerado e os dados persistidos que ele resume.

A métrica “Páginas medidas hoje” é uma diferença do contador absoluto entre pelo menos duas medições distintas no mesmo dia local para cada impressora. Ela representa apenas o intervalo entre a primeira e a última coleta daquele dia, não inclui páginas anteriores à primeira coleta e não deve ser descrita como total integral do dia. Leituras duplicadas do mesmo instante são consolidadas. Se faltar uma segunda medição, houver valores conflitantes no mesmo instante, ou o contador diminuir (reinício suspeito), a impressora fica sem valor. A soma da frota fica indisponível enquanto ao menos uma impressora não tiver uma diferença válida; a home explica a cobertura e pode exibir o subtotal conhecido sem o chamar de total.

“Menores níveis” escolhe o consumível com menor `currentLevel` em cada impressora a partir de `consumables_analysis.json` e ordena as três impressoras mais baixas. A análise só é aceita quando `calculatedAt` não for anterior a `latest.json.lastUpdate`; assim, a home não destaca níveis obsoletos como atuais. “Últimos 5 registros” combina observações de nível com eventos de troca, elimina cópias da mesma observação repetidas entre partições e ordena por data.

Para atualizar as métricas após uma coleta manual, execute também `python toner_analyzer.py` para renovar os níveis e previsões. Coleta, verificação de disponibilidade e análise regeneram `data/home_summary.json`. É um artefato local derivado, ignorado pelo Git e não fonte de histórico. A suíte `tests/test_home_summary.py` cobre a exigência de duas medições no mesmo dia, a diferença correta e a rejeição de contador reiniciado.

## Reconciliação automática do estoque com trocas (2026-10-20)

`record_collection()` agora executa a reconciliação do estoque depois de percorrer as leituras da amostra válida, independente de a leitura ter sido gravada ou ignorada pelo intervalo mínimo. Para cada evento persistido `replacement_detected` ou `replacement_registered`, procura uma unidade em qualquer pool compartilhado que tenha a mesma `consumableKey`, inclua o modelo consumidor na compatibilidade e tenha compra datada não posterior à troca. Seleciona a mais antiga (FIFO), marca `stockStatus: used`, registra `usedAt`, `usedByPrinter*` e `replacementEventId`; o campo `stockMovementSource` identifica a baixa automática. A associação torna novas coletas idempotentes.

Essa passagem também recupera baixas pendentes de trocas confirmadas anteriores à migração, sem inventar evento ou usar compra posterior. A reconciliação pode operar durante migração/análise e coleta local, sem consultar impressoras. A suíte cobre evento persistido fora do filtro de observações e idempotência. Não execute coleta real para validar a regra; testes usam JSON temporário.

## Classificação dos consumíveis no painel operacional (2026-10-20)

O painel `printer_dashboard.html` mostra, na coluna “Consumíveis”, cada leitura percentual encontrada na seção de vida útil da manutenção e, se ela não trouxer toner, complementa a lista com `latest.json.toners`. Exibe nome traduzido, percentual e barra colorida por tipo (por exemplo: cilindro azul, toner escuro, fusor laranja, laser roxo e kits de alimentação em tons verdes). Ao expandir a impressora, os percentuais também aparecem em cartões de “Vida útil dos consumíveis”; valores absolutos sem percentual, como páginas de uso, aparecem como texto auxiliar e não são classificados por nível.

Critérios usados pelo selo do equipamento, pelos quatro cartões do topo, pelo gráfico, pelo filtro de status e pelo modal clicável:

- **Com Problemas / erro:** a coleta persistida está em `error` ou qualquer consumível percentual está esgotado (0% ou menos).
- **Alerta:** não há condição de erro e o status do equipamento é `alerta`, o texto não vazio do monitor não é um dos estados normais conhecidos, ou qualquer consumível está entre 1% e 10%, inclusive.
- **Saudável / online:** não há erro nem condição de alerta; consumíveis acima de 10% entram aqui.
- **Sem leitura percentual:** o item continua visível quando houver outro dado disponível, mas não altera a categoria do equipamento. Falha de coleta não é convertida em 0%.

O cartão “Saudáveis” conta somente a categoria online final; “Alerta” conta somente alerta; “Com Problemas” conta somente erro. Assim, não há contagem dupla: um consumível em 0% prevalece sobre alertas e aparece em “Com Problemas”; entre 1% e 10%, aparece em “Alerta”. As notificações e o modal de status também listam cilindro e demais consumíveis, não apenas toner. O coletor calcula e persiste alerta quando qualquer nível percentual da seção de vida útil fica em até 10%. A página reavalia os níveis no snapshot carregado para que dados já existentes, como um `status: online` antigo com Drum Unit abaixo do limite, sejam exibidos corretamente sem editar o histórico ou depender de uma nova coleta. Essa categoria é operacional; a regra de aquisição do `toner_analyzer.py` é independente e pode recomendar compra de não-toner em até 20%.

## Previsões de troca no horizonte de 90 dias (2026-10-20)

No `toner_dashboard.html`, o card de trocas previstas e o modal correspondente mostram apenas previsões calculáveis entre a data local de hoje (inclusive) e hoje + 90 dias corridos (inclusive). A lista não filtra por nome/tipo: inclui toner, Drum Unit e qualquer outra chave quando a análise Python tem `dataStatus=ok` e `estimatedReplacementDate` válida. O modal informa quando nenhum item se encaixa e esclarece que consumíveis sem amostras operacionais suficientes não têm data estimada. O filtro altera somente os itens desse resumo; as datas completas permanecem na tabela expandida por impressora/consumível. `toner_analyzer.py` continua exigindo duas medições de ciclo, contador diário e nível para uma previsão; não estime datas para suprir essa ausência.

Para validar visualmente, confira que o número no card corresponde às linhas do modal, que datas passadas ou após 90 dias são omitidas e que uma previsão de qualquer tipo de consumível dentro da janela aparece. Use a data local do navegador, não UTC. Uma alteração do horizonte deve atualizar em conjunto o texto do card, o título do modal, a lista derivada e este guia/README.

## Correção do callback da previsão de 90 dias (2026-10-20)

`isReplacementWithinNext90Days(item, now = new Date())` aceita uma data opcional para tornar a regra testável. Não passe a função diretamente como callback de `Array.filter`: o navegador fornece automaticamente `(item, index, array)` e o índice numérico substituiria `now`, causando `now.getFullYear is not a function`. A chamada correta é `data.analysis.filter(item => isReplacementWithinNext90Days(item))`; preserve a chamada em arrow function se a regra for movida para outro filtro. Esse erro ocorria durante `load()` antes da atualização dos cartões e da tabela, deixando toda a página com zeros e a mensagem genérica de falha. O `catch` de `load()` também registra o erro no console para permitir diagnóstico sem expor detalhes técnicos na interface.

Ao alterar callbacks desse predicado, valide o caminho real da página no navegador com os dados locais: a tabela deve carregar as impressoras, o cartão e o modal de 90 dias devem refletir o mesmo conjunto e não pode surgir erro no console. Além da suíte do projeto, valide no JavaScript que o callback passado ao filtro é um arrow wrapper (e que a regra continua aceitando uma data explícita nos testes unitários de data, se houver).

## Arquitetura de pool compartilhado de consumíveis (2026-10-20)

Esta é a regra operacional vigente para toner, Drum Unit, fusor e todo consumível monitorado. Ela substitui descrições anteriores deste guia que atribuíam cada compra exclusivamente a uma impressora. Leituras, contadores, eventos, ciclos, previsão de fim e análises continuam por impressora + `consumableKey`; somente compras/unidades disponíveis são compartilhadas em pools compatíveis.

### Pastas e esquema dos arquivos

- `data/inventory/consumables/<key-normalizada>/` é uma subpasta por chave estável do suprimento observado. O nome é sanitizado para portabilidade; o JSON conserva `consumableKey` original e nome legível.
- Cada arquivo `<marca>_<SKU>_<hash>.json` descreve um pool do produto. O hash impede colisão de nomes longos e diferencia marca/SKU. A mesma chave, marca e SKU convergem para o mesmo pool, ainda que o cadastro comece por referências a modelos diferentes.
- Esquema de pool: `schemaVersion`, `poolId`, `consumableKey`, `consumableName`, `brand`, `model` (marca/SKU do consumível), `referencePrinterModel`, `compatiblePrinterModels`, `purchases[]` e `updatedAt`. Pools de compra exclusiva também têm `allocationType: model_specific` e `targetPrinterModel`; pools compartilhados existentes são interpretados como `allocationType: shared` quando o campo não existe.
- Cada unidade em `purchases[]` guarda `id`, chave/nome, marca/SKU, `amountPaid`, `purchaseDate`, `stockStatus` (`available`, `used` ou `discarded`) e metadados da impressora de referência. Unidade disponível não tem impressora dona nem fica reservada à referência.
- `data/inventory/index.json` é manifesto derivado dos pools: lista chave/nome, marca/SKU, compatibilidade, quantidade de unidades e caminho relativo de cada JSON. A página estática usa esse manifesto para localizar os pools.
- Ao consumir, a unidade permanece no JSON e recebe `stockStatus: used`, `usedAt`, `usedByPrinterSerial`, `usedByPrinterName`, `usedByPrinterModel` e `stockMovementSource`. Troca confirmada também grava `replacementEventId`; dados de compra/preço não são apagados.
- `data/history/printers/<serial>/consumables_analysis.json` continua por impressora, com métricas da combinação daquela impressora/chave. Estoque e custo consideram somente pools da chave compatíveis com `printer.model`.

### Referência do cadastro versus compatibilidade

O cadastro ainda inicia pela seleção de uma impressora e de uma chave que ela monitora. Essa seleção é **referência**: identifica o modelo de impressora e o tipo de consumível. Não atribui a unidade exclusivamente a ela. Depois de produto, preço e quantidade, o operador escolhe modelos compatíveis entre os modelos registrados que monitoram a mesma chave. Enter conserva só o modelo de referência; `*` inclui todos os candidatos. Não inferir compatibilidade por semelhança de nomes, família comercial ou dimensões; compatibilidade deve ser explícita. O modelo/SKU comercial do consumível é um dado diferente de modelo de impressora.

### Consumo, seleção FIFO e atribuição de custo

`history_storage.record_collection()` chama migração/reconciliação durante persistência, sob o bloqueio do histórico, e então reconcilia todos os eventos confirmados, inclusive quando a observação atual foi filtrada pelo intervalo mínimo. `inventory_storage.consume_for_replacement()` exige tipo de evento suportado, `eventId`, chave exata, serial do evento compatível com a impressora atual e modelo consumidor listado em `compatiblePrinterModels`. A unidade precisa estar disponível e ter `purchaseDate` não posterior ao evento. FIFO ordena pela data de compra crescente; `poolId` e posição resolvem empates. Cada evento consome no máximo uma unidade. `replacementEventId` impede nova baixa global quando analisador/coletor reprocessa o histórico.

Baixa automática e baixa manual como consumo atribuem a unidade ao equipamento que realmente a usou. `usedByPrinter*` identifica o consumidor; `referencePrinter*` serve à auditoria do cadastro. Uma impressora sem compatibilidade não enxerga estoque mesmo que SKU comercial tenha nome parecido. Outra chave nunca é candidata. Manualmente, a CLI exige selecionar uma única impressora compatível para cada unidade consumida. Descarte manual é movimento distinto, sem impressora consumidora, e não pode ser gravado como `used`.

### Migração e preservação

`migrate_legacy_purchases(root, locked=False)` lê `consumable_purchases.json` e `toner_purchases.json` antigos por impressora, combina metadados de `printer.json`/`printer_data.json`, agrega produtos iguais nos pools e reconstrói o índice. Quando ID moderno e legado coincidem para o mesmo serial, conta uma vez e prioriza o moderno. A chave de migração é estável; nova execução não duplica. Arquivos fontes são preservados sem alteração. Registros antigos `used` continuam usados e recebem atribuição à impressora original (`stockMovementSource: legacy_printer_assignment`); linhas antigas sem chave recebem a chave de toner observada, com fallback legado `black`/`preto`. Eventos históricos só consomem unidade migrada quando chave, serial, modelo compatível e data/FIFO correspondem.

Os fluxos que chamam a migração idempotente são `initialize_history.py`, `register_toner.py`, `toner_analyzer.py` e a primeira gravação histórica válida de uma coleta. A migração por si não consulta dispositivos. Uma execução de migração também reconcilia eventos confirmados existentes: isso pode marcar como usada uma unidade elegível em estoque, atribuindo-a ao consumidor histórico; não inventa evento e não usa compra posterior. Faça cópia de segurança habitual de `data/` antes de operações administrativas de estoque. Não delete/reorganize fontes antigas.

### Efeito na análise e na interface

`toner_analyzer.calculate_printer()` consulta pools por modelo+chave e mantém individualizados nível, contador, média de ciclo, ritmo, data estimada e status de compra. O custo médio inclui preços de unidades usadas de pools compatíveis; estoque conta apenas unidades disponíveis. Um pool pode contribuir ao estoque/preço de diversas impressoras compatíveis, mas cada unidade pode ser consumida somente uma vez.

`toner_dashboard.html` carrega `data/inventory/index.json` e cada pool listado; mostra unidade global uma só vez na tabela de compras, os modelos compatíveis e a impressora consumidora nas baixadas. Os cartões de previsões continuam derivados das análises Python; o card/modal de próximas compras inclui recomendações e alertas críticos sem estoque, priorizando estes últimos. Trocas previstas no card/modal incluem qualquer tipo e exibem somente datas dos próximos 90 dias.

Na página, a visão `Todos os consumíveis monitorados` apresenta uma linha por registro da análise, sem colapsar itens repetidos em impressoras diferentes. Exibe nível, estoque compatível (compartilhado ou exclusivo), datas previstas de troca/compra e estado persistido. Os filtros locais são por serial/impressora, chave do consumível e status. A busca global (`tonerSearch`) filtra essa lista. O contador reflete itens visíveis/total. Quando análise está insuficiente, nível ou datas aparecem vazios (`—`), sem estimativas substitutas. As opções dos filtros são refeitas após atualização dos JSONs e preservam a seleção se ela ainda existir.

Após compra, migração ou baixa, `python toner_analyzer.py` atualiza `consumables_analysis.json` por impressora e `data/home_summary.json`. O navegador apenas apresenta JSON persistido, não recalcula fórmulas nem baixa estoque. Testes: `python -m unittest discover -s tests`; `tests/test_inventory_storage.py` cobre migração idempotente, precedência moderna sobre duplicata legada, visibilidade por compatibilidade e atribuição real da impressora consumidora. A página com `fetch` deve ser validada via servidor local em `http://127.0.0.1:8080/toner_dashboard.html`, não com `file://`. Não execute coleta real para testar a mudança; validação lógica usa JSON temporário.

## Correção operacional do pool Drum Unit DR3602 (2026-10-20)

O pool `data/inventory/consumables/drum_unit/brother_dr3602_3c57e2cc3a.json` contém uma unidade DR3602 disponível para `Brother DCP-L5512DN`; seu campo `compatiblePrinterModels` deve listar somente esse modelo. Não disponibilizar essa unidade para `Brother DCP-B7535DW`. Os campos `referencePrinterModel`, `referencePrinterSerial` e `referencePrinterName` da compra original (cadastro associado a RH/B7535DW) são metadados históricos e não definem a elegibilidade do pool. Após correção manual de compatibilidade, reconstruir somente `data/inventory/index.json` por `inventory_storage.rebuild_inventory_index()`. Não executar migração ou reconciliação histórica nesta correção: a unidade foi confirmada como ainda disponível e não deve ser baixada por troca histórica de impressora incompatível.

## Cadastro de compra exclusiva por modelo (2026-10-20)

`register_toner.py` apresenta três operações: cadastrar compra em pool compartilhado, cadastrar compra específica para um modelo de impressora e atribuir baixa manual. As duas modalidades de compra usam o mesmo fluxo genérico para qualquer `consumableKey`; o cadastro continua começando por uma impressora e um item monitorado para identificar o consumível, mas essa impressora é apenas referência. No modo exclusivo, o operador escolhe explicitamente um único modelo dentre os que monitoram a chave e informa marca/SKU, preço e quantidade.

`inventory_storage.add_purchase_units(..., allocation_type="model_specific")` exige exatamente um modelo compatível e registra o pool separado com `allocationType: "model_specific"`, `targetPrinterModel` e `compatiblePrinterModels` contendo somente o modelo escolhido. O modelo-alvo também participa da identidade/caminho do arquivo; por isso, SKU idêntico no pool compartilhado e no exclusivo não mistura unidades, e o mesmo SKU exclusivo em modelos diferentes fica em pools distintos. Chamadas antigas sem `allocation_type` continuam no modo compartilhado (`shared`) sem alteração de comportamento. Migração de compras antigas mantém o padrão compartilhado e não converte registros legados em exclusivos.

O motor de análise e as baixas usam `compatiblePrinterModels`: o saldo exclusivo entra no estoque, custo e previsões apenas para impressoras do modelo-alvo; outros modelos não o enxergam. A compatibilidade existente é por modelo, não por serial: todas as impressoras cadastradas com o mesmo modelo-alvo podem consumir do saldo exclusivo desse modelo. Cada unidade continua consumível uma única vez, com FIFO e atribuição à impressora real que confirmou/recebeu a baixa. A baixa manual só oferece impressoras compatíveis. Não descrever esse modo como reserva para uma única impressora física.

`data/inventory/index.json` expõe `allocationType` e `targetPrinterModel`. `toner_dashboard.html` inclui ambos na leitura dos pools e distingue estoque exclusivo do pool compartilhado na tabela global e no resumo de estoque. O cartão total de estoque continua contando cada unidade uma única vez. Validar com `python -m unittest discover -s tests`, incluindo separação entre pools compartilhado/exclusivo para o mesmo SKU, visibilidade restrita ao modelo-alvo e rejeição de mais de um modelo no modo exclusivo; validar a página no servidor HTTP local sem executar coleta real.

## Remoção da tabela resumida por impressora (2026-10-20)

`toner_dashboard.html` mantém somente `Todos os consumíveis monitorados` como tabela de análise por impressora + chave do consumível. A seção antiga `Consumíveis por impressora` foi removida por duplicar informações, assim como sua tabela agrupada, ações de expandir/recolher, painel de detalhes por impressora e estilos exclusivos. A tabela global conserva todos os consumíveis monitorados, incluindo linhas de impressoras diferentes para a mesma chave, e mantém filtros, busca, nível, saldo compatível, datas previstas, status, os quatro cartões de resumo, a tabela de compras/baixas e a explicação das previsões.

Não recriar um resumo agrupado por impressora sem solicitação explícita: detalhes por impressora já estão nas linhas individuais da tabela global, e o estoque de compras é apresentado uma vez por unidade na seção de compras. Após remover seções, remover junto seus IDs, renderizadores, eventos e mensagens de erro; conferir que a página não deixa placeholders referenciando a tabela removida e abre via servidor HTTP local. Rodar a suíte definida no projeto sem efetuar coleta real.

## Baixa manual por descarte sem consumo (2026-10-20)

Na opção `3. Baixa manual de estoque (consumo ou descarte)` de `register_toner.py`, cada unidade selecionada oferece as impressoras compatíveis e a opção explícita `0. Descarte · nenhuma impressora consumidora`. `0` é reservado para o descarte; não usar `*`, pois `_choose_many()` interpreta asterisco como seleção de todos. Uma impressora válida continua sendo uma escolha individual, e selecionar descarte nunca deve atribuir o item à primeira/última impressora por engano. Se não houver impressora compatível cadastrada, a baixa ainda pode ser concluída somente como descarte.

`inventory_storage.discard_manual_units()` executa sob o bloqueio de estoque/histórico, localiza cada unidade pelo pool e ID, altera apenas unidades ainda `available`, e reconstrói o manifesto se houve mudança. Registra `stockStatus: discarded`, `discardedAt`, `discardReason` e `stockMovementSource: manual_discard`; conserva preço, compra, marca, SKU e referência; remove qualquer campo de atribuição a impressora/troca para garantir que descarte não pareça consumo. A operação é idempotente para unidade já usada/descartada. O status descartado não conta no estoque nem é candidato à baixa automática/manual, mas a compra permanece no histórico e no custo médio, pois seu preço foi efetivamente incorrido.

`toner_dashboard.html` lista a compra descartada como `Descartado sem consumo` e exibe a data do descarte; não a apresenta como disponível nem como consumida por impressora. Validar persistência, ausência de atribuição a impressora, redução do estoque do manifesto, repetição idempotente e o caminho da opção `0` na CLI por testes temporários. Não usar impressora real/coleta para essa validação.

## Alertas críticos na fila de próximas compras (2026-10-20)

O card `Próximas compras` e seu modal devem incluir tanto `procurementStatus: purchase_recommended` quanto `procurementStatus: critical_no_stock`. Um crítico sem estoque não pode aparecer somente no cartão `Alertas sem reserva`: também deve entrar na fila de compras, pois requer aquisição imediata. A lista usa a análise persistida por impressora + chave, não recalcula regras no JavaScript e não duplica registros: cada linha crítica entra uma vez na união com as recomendações normais.

Ordenar primeiro todos os registros `critical_no_stock` e depois as recomendações normais, com data prevista como critério secundário. Identificar a linha crítica no modal como `PRIORIDADE · alerta crítico sem estoque`, mantendo nome do consumível, impressora, nível e saldo compatível. A data deve usar `recommendedPurchaseDate` e, se ausente, `estimatedReplacementDate`; se ambas faltarem, mostrar `—` sem remover a prioridade. O número do card de compras é o tamanho dessa fila combinada; o card de alertas continua contando separadamente os críticos.

Validar no painel o caso real da PCP/Drum Unit sem unidade compatível: aparece no topo da fila de próximas compras, com etiqueta de prioridade; a contagem de compras aumenta sem alterar a contagem do card de alertas. Validar também a página pelo servidor HTTP e rodar `python -m unittest discover -s tests`. Não editar dados nem executar coleta para simular o caso.

## Toasts para alertas sem reserva na aba de consumíveis (2026-10-20)

`toner_dashboard.html` reutiliza a identidade visual de toast de `printer_dashboard.html` por meio das classes `.toast-container`, `.toast`, `.toast-content`, `.toast-icon`, `.toast-message`, `.toast-title`, `.toast-text` e `.toast-close` já definidas em `app_theme.css`; manter `body.printer-dashboard` na página para ativar os estilos compartilhados. Quando os JSONs carregarem, cada item da análise com `procurementStatus: critical_no_stock` (sem unidade compatível no estoque) gera notificação no canto superior direito, usando título `Alerta sem reserva` e identificando impressora, consumível, nível e falta de unidade compatível. Esses alertas usam sempre o tipo visual `error` (vermelho), igual ao card `Alertas sem reserva`, independentemente do nível percentual atual.

Toasts duram 10 segundos, podem ser fechados manualmente e devem continuar com os mesmos estilos/animações do painel de impressoras. Uma chave por serial + consumível evita duplicar o mesmo toast ainda aberto se o usuário atualizar o painel. Montar mensagens por `textContent` (sem inserir dados locais no HTML) e emitir somente depois de a análise ter sido lida; erros de carregamento não devem gerar alerta de estoque sem reserva. Validar visualmente via HTTP local com item `critical_no_stock` presente e sem executar coleta real ou editar JSON operacional para fabricar alerta.

## Status Sleep tratado como normal (2026-11-17)

monitor_status_is_alert() reconhece Sleep como estado normal, junto a em espera, imprimindo e pronta. O selo visual do `printer_dashboard.html` também exclui `Sleep` da lista de estados que geram alerta, mantendo coleta e apresentação alinhadas. O comparador normaliza caixa e espaços; estados diferentes continuam gerando alerta.

## Compatibilidade B021 da HL-B2080DW (2026-12-04)

A análise da ALMOXERIFADO 2ºANDAR mostrava o toner Black como crítico sem reserva porque os pools Brother B021/TN-B021 e DRB021 só listavam DCP-B7535DW como compatível. A Brother lista TN-B021 e DR-B021 para HL-B2080DW. Os três pools passaram a incluir HL-B2080DW; o índice e as análises derivadas foram regenerados sem coleta. O estoque compatível do toner agora é 5 unidades. O cadastro de compra já expunha Drum Unit na lista de consumíveis monitorados desta impressora; o print fornecido também mostra a opção disponível.

## Seleção de consumível no cadastro de compra (2026-12-04)

Ao alterar o consumível monitorado, `updateOptions()` reconstruía o próprio seletor sem restaurar a seleção, fazendo a interface voltar para a primeira opção (Black) e impedindo escolher Drum Unit. A função agora preserva a chave selecionada se ela existir para a impressora atual; ao trocar de impressora, usa a primeira opção somente quando a chave anterior não estiver disponível.
## 2026-12-07 — Cadastros integrados aos painéis
- Removida a página Cadastros; impressoras podem ser adicionadas/removidas em modais no painel de impressoras e unidades de consumíveis podem ser registradas/descartadas no painel de consumíveis.
- O catálogo de estoque inclui Unidade laser, Kit de alimentação de papel MF, Kit de alimentação de papel 1 e Unidade do fusor mesmo antes da primeira leitura persistida.
## 2026-12-07 — Exportação de relatórios com escopo configurável
- Removidas as ações Exportar JSON e Exportar relatório visual; o botão Exportar CSV virou Gerar Relatório e abre um modal de configuração.
- O modal inicia com período, métrica, impressoras e suprimentos aplicados ao gráfico; permite selecionar tipo de dado e refinamentos para o CSV. Filtros e dados são aplicados ao gerar o arquivo; páginas impressas são agregadas por mês e impressora, sem atribuição artificial a suprimentos.

## 2026-12-07 — Ações por unidade no estoque
- A tabela de estoque ganhou coluna com ações para editar e excluir cada unidade disponível.
- A edição atualiza marca, modelo/SKU, preço e data, mantendo o identificador e a compatibilidade compartilhada do pool. Se marca/SKU mudar, a unidade é transferida para o pool correspondente.
- A exclusão registra descarte pela rota existente, removendo a unidade do saldo disponível e preservando a compra no histórico.

## 2026-12-07 — Nome do serviço Windows
- O nome interno e o nome de exibição do serviço passaram a ser `printers`.
- Os scripts de instalação reconhecem e migram `printerss` e `printers-collector` apenas quando apontam para o executável desta pasta. Esta alteração de código/documentação não instala nem inicia o serviço.

## 2026-12-07 — Remoção de impressora órfã do painel
- O botão de remoção abre a confirmação usando os dados da linha, sem depender de o catálogo ativo ainda conter a impressora.
- A API agora remove a referência tanto do inventário quanto do índice; para linhas órfãs, remove somente o índice e mantém os arquivos históricos intactos.

## 2026-12-07 — Tabelas configuráveis e padronizadas
- As cinco tabelas de dados de impressoras, estoque, compras, leituras e trocas seguem a densidade visual do painel de impressoras.
- Cada cabeçalho ganhou o botão de colunas ao lado do filtro. O editor permite mostrar/ocultar colunas e alterar a ordem por arraste ou pelos controles de subir/descer; preferências ficam no navegador por tabela.
- A coluna de seleção em massa no painel de impressoras é fixa. Reordenação e visibilidade são reaplicadas após atualização de linhas, filtros e paginação.
- Validação: suíte `python -m unittest discover -s tests -v` (38 testes), sintaxe de `web/table_columns.js` e verificação manual via servidor HTTP; foi testada a ocultação/restauração e a presença do editor nas páginas.

## 2026-12-07 — Condições adicionais nos filtros das tabelas
- Removidos do filtro de impressoras o lembrete sobre condições e a descrição dos campos disponíveis.
- Estoque, compras, trocas e leituras agora permitem adicionar uma ou mais condições por coluna, com operadores textuais e comparações numéricas/data. As condições aplicadas participam da filtragem antes da paginação e se combinam com os filtros existentes.
- Validação: suíte com 38 testes, sintaxe dos scripts JavaScript e navegador via HTTP; foram conferidos o botão/adicionador nos modais de estoque, trocas, leituras e o modal da frota sem os textos removidos.

## 2026-12-07 — Recursos de tabela no pacote do serviço
- Diagnóstico dos modais sem “Adicionar condição”: as páginas HTML chamavam `table_conditions.js`, mas o manifesto PyInstaller não empacotava esse arquivo nem `table_columns.js`; o serviço congelado devolvia 404 e as tabelas mantinham apenas os filtros básicos.
- Os dois scripts passaram a integrar os recursos estáticos do build. `build_printers44.ps1` aceita `-OutputDirectory` para gerar uma cópia de staging sem sobrescrever o executável atualmente usado pelo serviço.
- Build de staging concluído; `archive_viewer` confirmou ambos os scripts no EXE.
- A ativação no caminho de produção não pôde ser concluída: o serviço `printers` está rodando e o usuário atual não tem permissão para pará-lo. O executável anterior permanece intacto; é necessário parar/reiniciar o serviço com privilégio administrativo para substituir o arquivo.

## 2026-12-07 — Atualização do serviço e validação dos filtros
- Após o usuário substituir o executável e atualizar o serviço, confirmei o serviço printers em execução e a resposta da API de saúde.
- A interface de produção carregou 	able_conditions.js e 	able_columns.js com HTTP 200. No navegador, confirmei que Adicionar condição cria campos de coluna, operador e valor em filtros de estoque, compras, trocas e leituras; o filtro de impressoras também mantém a condição métrica e o botão para adicionar outra.
- O executável em produção contém os recursos estáticos esperados; não foi necessário recompilar nesta validação.

## 2026-12-07 — Ajuste dos filtros e do período em Relatórios
- No filtro de Leituras recentes, removida a borda separadora sob o construtor de condições para eliminar a linha solta; a linha de condição continua aparecendo ao clicar em Adicionar condição.
- Removidas a nota sobre a contagem de páginas por ciclo e a explicação de filtros abaixo do gráfico. O período aplicado foi movido para o local da explicação, sob o título dos filtros.
- Validação visual da página de origem servida localmente: linha de condição visível e controles alinhados; mensagens antigas ausentes. O servidor estático não disponibiliza os JSONs operacionais, então os dados do relatório não foram validados nesta prévia.

## 2026-12-07 — Padronização dos ícones nas tabelas
- Os botões de filtro e edição de colunas nas tabelas de Impressoras, Estoque, Compras e Trocas agora compartilham caixa de 42 × 42 px, alinhamento, borda e estado de hover.
- A tela de Relatórios permaneceu visualmente igual, servindo de referência para o tamanho final.
- Conferência visual via HTTP local nas quatro áreas, incluindo as duas tabelas de Consumíveis; a estrutura ficou uniforme. A prévia estática não disponibiliza os dados da aplicação.


## 2026-12-07 — Botões de cadastro azuis
- Os botões Adicionar impressora e Adicionar consumível agora usam tn-primary, igual ao botão Registrar troca.
- Conferência visual das duas páginas via HTTP local confirmou o fundo azul e o texto branco.

## 2026-12-07 — Visão ECO no relatório
- O botão ECO saiu do cabeçalho e ocupa o espaço informativo no filtro do gráfico; inativo fica neutro e ativo ganha destaque verde.
- Ao ativar, o gráfico é substituído por uma visão ambiental com folhas estimadas, água associada à produção do papel, CO₂e, equivalência em árvores, custo estimado e detalhamento por impressora.
- Premissas e cobertura dos contadores ficam explícitas. Sem leitura disponível, os indicadores mostram indisponível em vez de zero. Os fatores e limitações também foram documentados no README.
- Conferi a ativação no navegador com a página servida por HTTP local. A prévia estática não disponibiliza os dados JSON operacionais; por isso confirmei os estados vazios e não validei os valores reais do ambiente.

## 2026-12-07 — Página ECO independente
- A abordagem de substituir o gráfico de Relatórios foi revertida. Relatórios mantém seu gráfico e seus filtros, com a mensagem de escopo restaurada; o detalhe ECO agora é uma página própria depois de Trocas no menu.
- `eco_dashboard.html` carrega o histórico persistido, permite filtrar período e impressora e apresenta indicadores estimados e detalhamento por equipamento. A página entrou nas listas de arquivos do manifesto PyInstaller e do script de compilação.
- Navegação, guia, README e manifesto do PyInstaller foram atualizados. Conferência visual com histórico local confirmou os indicadores, a tabela por impressora e o filtro individual; Relatórios voltou a carregar com o gráfico e a mensagem de escopo originais. Nenhum executável foi compilado.

## 2026-12-07 — Ações nas trocas manuais e registros sem data no relatório
- A tabela de Trocas ganhou uma coluna Ações; editar e excluir são exibidos somente nos eventos manuais. As novas rotas verificam o eventId e recusam alterações em eventos automáticos.
- A edição mantém o eventId, valida impressora/consumível/data e reconcilia o estoque. Excluir libera a unidade associada à baixa confirmada, reconcilia os demais eventos e recalcula as análises.
- O filtro “Sem data conhecida” retorna somente eventos manuais sem data, mesmo com datas preenchidas nos outros filtros.
- O gráfico de Relatórios agora representa eventos sem data em uma categoria própria quando o período inclui todo o histórico. Métricas que exigem ciclo com contador continuam sem inventar valores para essas trocas.
- Validação: suíte completa (`python -m unittest discover -s tests -v`, 39 testes), sintaxe dos scripts JavaScript e compilação sintática dos módulos Python. O histórico operacional atual contém 19 trocas manuais sem data; o gráfico as descartava por não haver mês para agrupar.

## 2026-12-07 — Destaque animado na página ECO
- O painel ECO foi movido para antes dos filtros e dos indicadores. O cabeçalho do painel passou a “Pegada Ambiental” e a descrição convida a consultar o impacto ambiental da empresa.
- O total de páginas permanece fixo no painel. Um destaque com transição suave alterna entre equivalência em árvores, custo do papel, água associada e CO₂e estimado, sempre com os dados de todo o período.
- Removido do painel o selo combinado de período e impressoras; o período continua indicado junto aos controles de filtro.
- A equivalência de árvores mantém o aviso de que não representa árvores efetivamente abatidas.
- Validação visual via serviço local com o histórico operacional carregado; não foi iniciada coleta.

## 2026-12-07 — Organização dos indicadores ECO
- Removida a faixa explicativa sobre contadores e filtros.
- Integrados os quatro cards ambientais ao bloco da tabela e redesenhadas as linhas para destacar impressora, participação nas páginas e totais ambientais.
- Movidos os controles de período e impressora para abaixo da tabela. Eles afetam somente os quatro cards e a tabela.
- O painel principal, incluindo páginas e destaque animado, calcula uma vez os valores de todo o período e não é recalculado ao aplicar ou limpar filtros.
- Validação: sintaxe do JavaScript, ordem estrutural do HTML e verificação em navegador local com histórico persistido; sem iniciar coleta.

## 2026-12-07 — Árvores proporcionais na tabela ECO
- Substituídas as barras sob o contador de páginas por ícones de árvores equivalentes estimadas por impressora.
- Removidos os avatares com iniciais. Cada ícone representa uma unidade inteira e, se houver fração arredondada ao meio, aparece somente uma meia árvore final; a tabela esclarece que são equivalências estimadas, não árvores realmente abatidas.

## 2026-12-07 — Comparação de gráficos e seletores dos relatórios
- Os seletores personalizados de impressoras e suprimentos fecham quando o clique ocorre fora deles.
- Adicionado modo de comparação lado a lado com configuração independente de período, impressoras, suprimentos, métrica, formato e séries no segundo gráfico.
- Removida a frase de estado sem filtros e colocada no espaço um botão para ativar/fechar a comparação.

## 2026-12-07 — Impressoras removidas reapareciam após alterações
- Causa: a reconstrução do índice de histórico percorria todas as pastas de impressoras, incluindo diretórios preservados após exclusão, e os publicava novamente como parte da frota ativa.
- A reconstrução agora recebe os seriais ativos e limita o índice a eles; a reconciliação detecta também entradas extras em índices existentes. Diretórios e arquivos históricos dos removidos continuam preservados.
- Adicionado teste de regressão cobrindo remoção, registro de troca manual e edição de outra impressora, verificando que o equipamento removido não retorna ao índice.
- A tabela ECO mantém o nome e o serial sem avatar de iniciais; os ícones representam equivalências em árvores inteiras e, quando aplicável, somente uma meia árvore final.
- Validação: suíte completa, 40 testes aprovados; inspeção da página ECO por HTTP local com histórico disponível. Nenhuma coleta real foi iniciada.

## 2026-12-10 — Ajustes nos gráficos de Relatórios
- Os atalhos de período dos dois painéis de comparação ficam em uma única linha; quando não couberem, o grupo rola horizontalmente dentro do próprio painel.
- O gráfico de pizza agora usa um centro destacado para mostrar a soma representada. O rótulo distingue páginas no período do contador acumulado, além de gasto estimado e trocas.



## 2026-12-10 — Gráfico radar nos relatórios
- Incluída a opção Radar nos gráficos principal e comparativo de `consumables_dashboard.html`.
- Em `Por Mês`, os meses formam os eixos e cada série da impressora/suprimento aparece como um polígono sobreposto; em `Todo o período`, as séries selecionadas são comparadas nos eixos.
- Mantidos os filtros, paleta estável, legenda e interação de destaque/tooltip. Quando houver menos de três eixos, o painel explica quais filtros permitem visualizar o radar.
- Validação automatizada não executada nesta alteração.
## 2026-12-10 — Comparativo sobreposto em Radar
- Quando os dois formatos estão em Radar e a comparação é aberta, os dois painéis de gráfico passam a um radar único com as séries sobrepostas; os filtros independentes permanecem disponíveis abaixo.
- Cada métrica é normalizada separadamente entre 0 e 100% para permitir a comparação visual entre unidades diferentes; o hover informa os valores reais.
- Métrica de páginas alinha por impressora e agrega o custo por equipamento. Métricas com consumível alinham por impressora e chave do suprimento quando os dois lados usam esse agrupamento; somente eixos presentes nos dois recortes entram na sobreposição.
- Validação automatizada não executada nesta alteração.
## 2026-12-10 — Login local/LDAPS e perfis de acesso
- Páginas HTML e APIs de dados agora exigem uma sessão autenticada no servidor; POSTs validam origem e o backend bloqueia gravações para Visualização.
- Adicionados login local/LDAPS, configuração inicial local de um administrador sem senha padrão, hash PBKDF2-SHA256 (600.000 iterações), limite de tentativas, expiração idle de 30 minutos e absoluta de 12 horas, cookies HttpOnly/SameSite e Secure em HTTPS.
- LDAP faz bind com a senha do usuário via LDAPS e valida certificado; atribui Administrador/Técnico/Visualização por memberOf direto. Nenhuma senha AD é persistida.
- Login por outro computador é recusado enquanto HTTPS estiver desligado. Bootstrap do primeiro administrador requer cliente loopback e Host localhost/IP loopback, mitigando acesso remoto e DNS rebinding.
- Incluídas páginas de login/setup, identidade e botão de saída nos cabeçalhos, dependência ldap3 e arquivos no pacote do build. `config/local_users.json` contém apenas hash/salt e está ignorado pelo Git.
- Sintaxe Python conferida com py_compile; suíte completa aprovada (46 testes), incluindo login local, cookie de sessão, bloqueio de host HTTP rebind, proteção de leitura e autorização Visualização. Páginas/scripts de autenticação constam no pacote do build. Revisão visual e build do executável não foram executados; nenhum serviço foi parado nem arquivo de usuários criado.

## 2026-12-10 — Aba de Configurações e base HTTPS/AD
- Adicionada a aba Configurações à navegação comum e uma página agrupada por Serviço e coleta e Segurança e acesso, com pesquisa responsiva e identidade visual Printers.
- A página edita intervalo/interface/porta, parâmetros TLS e LDAPS/grupos. A gravação e leitura do endpoint de configurações estão restritas ao próprio computador via localhost; mudanças de porta/interface/TLS exigem reiniciar o serviço.
- Adicionado suporte opcional a HTTPS no serviço Python usando certificado e chave PEM com TLS mínimo 1.2. O padrão permanece HTTP até que um certificado confiável esteja configurado.
- A tela grava somente os parâmetros pretendidos do AD; autenticação, sessões e aplicação de papéis ainda não foram ativadas. HTTPS sozinho não protege as rotas atuais contra acesso não autorizado.
- Validação automatizada e visual não executada nesta etapa.

## 2026-12-10 — HTTPS por CSR, LDAPS configurável e perfis do diretório
- A tela de configurações mantém os cartões expostos ao abrir e agora permite ajustar formato de bind, sufixo, CA opcional, atributo/filtro de usuário e atributos de identidade, sem pressupor domínio ou nomes de grupos de uma empresa.
- Adicionado teste de login LDAP com os dados ainda não salvos: valida LDAPS, certificado confiável, credenciais, grupo permitido e perfil calculado; a senha é enviada somente para a chamada e descartada, sem escrita em configuração/log.
- Mapeamento de perfil continua pelo DN dos grupos. Há suporte opcional ao matching recursivo do Active Directory; diretórios sem a regra AD podem manter a opção desligada. A precedência continua Administrador > Técnico > Visualização.
- Adicionado fluxo de CSR com chave RSA 3072 gerada no servidor, ACL restrita no Windows, aceitação da cadeia PEM assinada somente se chave/SAN/prazo/EKU estiverem válidos, e configuração dos caminhos sem ativar HTTPS automaticamente. Depois de conferir a CA e a confiança dos clientes, o administrador ativa HTTPS e reinicia o serviço.
- Incluída `cryptography` nas dependências e coleta no empacotamento. Os exemplos incluem apenas valores vazios/genéricos; nenhuma configuração, credencial, certificado ou dado de produção foi alterado, e o executável/serviço não foram tocados.
- A implementação segue os fluxos separados do Snipe-IT para testar conexão, autenticar e mapear atributos; sincronização em massa/provisionamento de contas do diretório não foi implementado nem anunciado.
- Suíte automatizada: 46 testes passaram na primeira execução; uma repetição completa teve uma falha transitória de conexão em teste local, e os 10 testes do servidor passaram ao repetir. Sintaxe Python/JavaScript e campos da tela foram verificados. Um teste isolado gerou CSR e instalou uma cadeia de certificados assinada de teste, conferindo chave, SAN, validade, EKU e CA.
- AD/LDAPS de produção, confiança dos computadores clientes, revisão visual e build do executável não foram validados. Nenhum serviço nem arquivo operacional foi alterado.

## 2026-12-10 — Catálogo de configurações em cards
- Renomeada a página para `web/settings.html` e atualizados os links de navegação e a lista de assets do build.
- A entrada agora mostra quatro cards distribuídos em grade responsiva. Selecionar Serviço, HTTPS, Diretório ou Grupos abre apenas o formulário daquela categoria; as demais opções/formulários ficam ocultos. O botão de retorno preserva valores não salvos.
- `settings_dashboard.html` redireciona para o novo endereço para manter favoritos antigos funcionando.
- Validação: suíte completa aprovada (46 testes); sintaxe JavaScript e correspondência de IDs/ categorias conferidas. A prévia estática confirmou a grade de cards; o serviço não estava ativo, então a navegação interativa e a tela de detalhe não puderam ser verificadas no navegador. Build do executável não realizado.


## 2026-12-10 — Login remoto por HTTP temporário
- Liberado o login remoto sem exigir HTTPS para destravar a implantação; o status da autenticação e a tela de login não bloqueiam mais esse acesso.
- Mantidas a validação de origem e a lista de hosts autorizados (host de escuta, IPs locais e nome DNS TLS) para rejeitar hosts arbitrários/DNS rebinding.
- Documentado que HTTP não criptografa senhas nem cookies. HTTPS continua disponível para reativação posterior.
- Suíte completa: 47 testes passaram; py_compile aprovado. O serviço Windows e o executável não foram reiniciados/recompilados nesta alteração.

## 2026-12-10 — Reorganização da configuração LDAP
- Renomeado o cartão e o título da configuração para “LDAP”.
- Reorganizados os campos existentes em Configurações do servidor, Autenticação e busca e Mapeamento de atributos, seguindo a hierarquia visual de seções do Snipe-IT. O teste de conexão/login/grupo permanece abaixo desses blocos.
- Mantidos IDs, payloads e integração existentes; esta alteração reorganiza a interface sem alterar as regras de autenticação ou exigir dados específicos de uma empresa.
- Suíte completa: 47 testes passaram; os testes de rota da página verificam o novo título e as seções. Serviço e executável não foram tocados.

## 2026-12-10 — Validação e login UPN de LDAP
- A tela agora valida o servidor LDAPS, impede endereço de servidor no campo de CA, corrige `sAMAccountName=` e completa parênteses externos de filtros AD colados sem eles. Inclui ação para preencher o bind UPN e mensagens locais antes de salvar ou testar.
- O backend exige `{username}` em formatos de bind não vazios e rejeita URLs no caminho de CA. Um login UPN não duplica o sufixo do domínio e a busca AD considera `sAMAccountName` e `userPrincipalName`.
- As configurações operacionais existentes não foram alteradas. Suíte completa: 48 testes passaram; `py_compile` aprovado. O serviço e o executável não foram reiniciados/recompilados.

## 2026-12-10 — LDAP no fluxo Snipe-IT
- Reestruturada a seção LDAP em Conexão, Autenticação e escopo, Mapeamento e Sincronização/padrões.
- Separado o teste de bind/pesquisa da conta de serviço do teste de autenticação e perfil do usuário final.
- Adicionado bind de busca opcional com senha protegida pelo DPAPI do Windows sob a identidade do serviço; senha pessoal continua apenas em memória durante o login.
- Substituída a configuração de atributo antigo por `authenticationQuery` (`sAMAccountName=`), com filtro LDAP no formato mostrado pelo Snipe-IT.
- A sincronização em lote permanece explicitamente indisponível; o perfil padrão Visualização/Técnico só se aplica dentro do grupo autorizado e Administrador requer grupo explícito.
- Validação AD/LDAPS real e build/reinício do serviço não foram executados nesta alteração.

## 2026-12-10 — LDAP simples na porta 389
- O serviço agora aceita `ldap://host:389` sem TLS e mantém suporte a `ldaps://host:636` com validação de certificado.
- Tela de configuração e testes indicam explicitamente quando a conexão não usa criptografia; certificado PEM só é usado para LDAPS.
- Configuração de exemplo e documentação atualizadas. Testes verificam os transportes e validação da URL.
- LDAP simples deixa senhas e consultas sem criptografia e deve ser limitado a uma rede confiável; para uso protegido, preferir LDAPS.

## 2026-12-10 — LDAP sem grupos de autorização
- Quando nenhum grupo autorizado ou de perfil está configurado, usuários encontrados no DN base recebem o perfil padrão escolhido na tela; grupos mapeados continuam aplicando restrições e Administrador exige associação explícita.
- A tela explica a opção sem grupos e que o DN base/domínio é editável, sem valores de domínio fixos no código.
- Configuração operacional atualizada para usar o DN de domínio informado no campo de busca. Suíte completa: 51 testes passaram; `py_compile` passou. Executável compilado; reinício para ativá-lo foi negado pelo Windows por falta de permissão de controle do serviço.

## 2026-12-10 — Grupos internos e acesso Técnico às configurações
- Substituídos DNs de grupos AD por listas locais do Printers com membros identificados por UPN ou sAMAccountName; associação ao perfil é resolvida no login, sem consultar memberOf.
- A navegação oculta Configurações para Visualização; servidor libera as rotas de configuração a Técnico e Administrador. Técnico pode gerenciar listas Visualização/Técnicos, mas não pode alterar a lista Administradores; a proteção é aplicada também no backend.
- Atualizados interface, configuração de exemplo e documentação; Base DN segue editável. Removidos os blocos de aviso amarelo da página Configurações. Suíte completa: 52 testes passaram; `py_compile` passou; executável compilado. O serviço em execução permanece na versão anterior porque o Windows negou permissão para controlá-lo.


## 2026-12-10 — Configurações em páginas próprias e cabeçalho comum
- O índice preserva os cards e navega para settings_servico.html, settings_https.html, settings_ldap.html e settings_grupos.html; cada página contém somente sua categoria e salva sem botão Recarregar.
- Padronizados links Início e cabeçalho azul, ampliando a área da identidade e alinhando Sair; viewers não acessam as páginas settings_*.
- Suíte completa: 52 testes passaram; py_compile, node --check e build do executável passaram. Serviço em execução continua na versão anterior: a substituição exige controle administrativo do Windows.

## 2026-12-10 — Barra lateral e acesso administrativo às configurações
- O cabeçalho autenticado mostra somente usuário/perfil e Sair. Navegação passa para barra lateral azul escura, recolhível, com ícones no modo compacto e rótulos animados no modo expandido; preferência fica no navegador.
- Configurações é exibida somente para Administrador e páginas/API de configuração retornam 403 para Técnico e Visualização.
- Suíte completa: 52 testes passaram; `py_compile` e `node --check` passaram; executável compilado em `.build/sidebar-release/printers44.exe`. O serviço em execução continua na versão anterior: sua substituição e reinício exigem controle administrativo do Windows.

## 2026-12-10 — Refinamento visual da barra lateral
- Restaurada a marca Printers à esquerda do cabeçalho; cor do cabeçalho definida como `#054e93`.
- Ícones centralizados no modo recolhido e destaque da página ativa simplificado para um indicador lateral discreto.
- Suíte completa: 52 testes passaram; `py_compile` e `node --check` passaram; executável compilado em `.build/sidebar-refined/printers44.exe`. O serviço ativo permanece na versão anterior até a substituição e reinício com controle administrativo do Windows.

## 2026-12-10 — Navegação sem recarga e fragmento compartilhado
- A navegação entre páginas autenticadas atualiza o conteúdo central via fetch/history, preservando cabeçalho e lateral; scripts de cada página são reinicializados e listeners globais anteriores são descartados.
- A barra lateral agora vem de `web/sidebar.html`, referenciada pelo shell comum injetado pelo servidor; páginas não repetem o markup nem a inclusão do script.
- Tons atualizados: topo `#0053a5`, lateral `#003972`.
- Suíte completa: 52 testes passaram; `py_compile` e `node --check` passaram. Serviço atualizado pelo fluxo administrativo do projeto; health respondeu normalmente. O reinício encerrou as sessões em memória, exigindo novo login.

## 2026-12-10 — Correção de inserção da barra e estabilidade no refresh
- Corrigida a inicialização que tentava inserir a barra lateral usando uma referência de cabeçalho fora do escopo, adicionando o shell ao corpo antes de a barra existir.
- A classe `printers-shell-pending` agora reserva sincronamente a largura da barra, o cabeçalho e a área de conteúdo antes da primeira pintura; a barra ocupa o espaço já reservado quando sessão e fragmento terminam de carregar, sem salto ou animação no refresh.
- Incluídos testes de regressão para argumento do cabeçalho, estado pendente e CSS do shell. Suíte completa: 52 testes passaram; `py_compile`, `node --check` e build PyInstaller passaram. O executável novo foi gerado em `.build/shell-refresh-fix/printers44.exe`.
- O serviço Windows continua rodando o pacote anterior porque a solicitação de elevação para reiniciar/instalar foi cancelada; a compilação nova ainda precisa ser ativada no serviço.

## 2026-12-11 — Correção da navegação SPA, cards e modais
- A navegação limita a espera de scripts externos a quatro segundos para que uma CDN indisponível não bloqueie os scripts dos cards e da página.
- Ao trocar de tela, a navegação remove modais montados diretamente em `body` e libera o bloqueio de rolagem; os diálogos agora ficam acima do cabeçalho e da barra lateral.
- O script externo de exportação PDF não bloqueia a leitura inicial do painel da frota. Mantido o carregamento de dados da frota quando a página entra pela navegação SPA.
- Suíte completa: 52 testes passaram; `py_compile` e sintaxe de todos os scripts JavaScript embutidos e separados aprovados. Build PyInstaller gerado em `.build/ui-repair-20261211/printers44.exe`.
- A substituição do pacote e o reinício concluíram durante o fluxo de elevação antes de a resposta de recusa chegar ao chat. O serviço voltou a iniciar e executou a coleta automática prevista no início do serviço; o health check foi confirmado.

## 2026-12-11 — Ações operacionais por perfil
- As telas de Impressoras, Consumíveis e Trocas agora ocultam botões de criação, edição e remoção para o perfil Visualização; Técnicos e Administradores mantêm as ações operacionais.
- O perfil é aplicado ao shell compartilhado e reaplicado ao navegar entre páginas sem recarga. O backend já exigia perfil Técnico/Administrador em todas as requisições POST de alteração, com resposta 403 para Visualização.

## 2026-12-11 — Bloqueio de contas LDAP sem grupo
- Quando uma ou mais listas internas de perfil têm membros, a autenticação LDAP nega contas que não correspondam a Visualização, Técnico ou Administrador; o perfil padrão só se aplica se as três listas estiverem vazias.
- A senha da conta autenticada continua validada pelo bind do próprio usuário. A conta de serviço LDAP é usada apenas para pesquisar a pessoa e não recebe autorização implícita.
- Atualizados texto das configurações e documentação para refletir a regra de acesso restrito.

## 2026-12-11 — Revalidação do perfil LDAP por requisição
- O servidor reavalia a associação LDAP pelas listas atuais do Printers em cada requisição protegida, incluindo páginas, APIs de leitura e gravação.
- Se a conta deixar de corresponder a um grupo, ou se o login LDAP for desativado, a sessão é invalidada na próxima chamada. Mudanças de função para outra lista atualizam as permissões da sessão imediatamente.
- Identificadores auxiliares usados na revalidação ficam somente na sessão do servidor e não são devolvidos nos endpoints de login/teste.
- Suíte completa: 53 testes passaram. Build PyInstaller gerado em `.build/session-revalidation-20261211/printers44.exe`; serviço ativo não foi substituído nem reiniciado.


## 2026-12-11 — Perfis de seletores por fabricante
- Criada a fonte `config/printer_selectors.json`, inicialmente preenchida com todos os seletores Brother usados para suprimentos, monitor, login, manutenção, tabela de erros, percentuais e classificação de contadores.
- Criada a tela administrativa `settings_selectors.html` para criar, editar e remover perfis. API valida CSS/regex e impede excluir perfis associados à frota.
- Cadastros e edições exigem fabricante de perfil salvo; os sete registros locais existentes foram marcados explicitamente como Brother.
- Toda extração do coletor principal e do coletor auxiliar agora usa o perfil da impressora. Removidos os caminhos fixos Brother/HP e os IDs SupplyPLR/SupplyName; dashboards e normalizadores consomem `kind`/`dataType` do snapshot.
- Suíte completa: 58 testes aprovados após atualizar os dados de teste para o esquema de fabricante. `py_compile` e `node --check` aprovados. Build PyInstaller e inclusão de `settings_selectors.html`/`settings_selectors.js` conferidos em `.build/manufacturer-selectors-20261211/printers44.exe`; o executável ativo não foi substituído e nenhuma coleta real foi executada.

## 2026-12-11 · Espera pelo encerramento do serviço na atualização
- A compilação terminou, mas a cópia foi bloqueada porque o processo antigo ainda mantinha `printers44.exe` aberto logo após o SCM reportar `Stopped`.
- `tools/update_service.ps1` agora aguarda o encerramento do PID do serviço antes de testar e trocar o arquivo; se ainda houver bloqueio, lista processos que apontam para o executável no erro. O serviço antigo continua sendo restaurado após uma falha.
- A atualização em produção ainda depende de executar o `.bat` em sessão administrativa e confirmar que a troca terminou; nenhuma coleta real foi disparada nesta revisão.

## 2026-12-17 — Log de login desnecessário, XSS no painel e raiz em ProgramData
- A coleta sem login (checkbox "A manutenção exige login" desmarcado) não grava mais erro em `data/logs/coleta-erros.txt` quando os dados públicos foram lidos; o diagnóstico só é registrado se nenhum dado utilizável vier da página.
- `web/printer_dashboard.html`: nome, patrimônio, serial, IP, localização e percentual de consumível no modal de status, além do título/texto do toast, passam por `escapeHtml` antes do `innerHTML` (XSS armazenado).
- `printers44/secret_storage.py`: o segredo LDAP passou a ser cifrado com DPAPI de escopo de máquina (conta virtual de serviço não tem perfil de usuário) e a restrição de ACL do arquivo não derruba a gravação quando não há elevação.
- `tools/install_service.ps1` e novo `tools/migrate_to_programdata.ps1`: raiz padrão `C:\ProgramData\Printers` com ACL própria (SYSTEM/Administradores total; conta do serviço modifica), arquivos sensíveis restritos e serviço rodando como `NT SERVICE\printers` (sidtype unrestricted). Migração do segredo LDAP re-cifrado como SYSTEM.
- Validação: 65 de 66 testes (o teste de credenciais exige Administrador), build PyInstaller, health, login, páginas e teste de bind LDAP pós-migração OK. Não foi validado login AD real.
## 2026-12-17 — Instalador portatil (substitui migrate_to_programdata.ps1)
- Removido `tools/migrate_to_programdata.ps1`; `tools/install_service.ps1` passou a fazer instalacao limpa, atualizacao e migracao (`-MigrateFrom`) sem nenhum usuario, empresa, IP ou caminho fixo (raiz padrao C:\ProgramData\Printers, servico `printers`, conta `NT SERVICE\printers`; tudo sobrescrevivel por parametro).
- O segredo LDAP e re-cifrado no escopo de maquina executando `printers44.exe --migrate-secrets` como SYSTEM via tarefa agendada temporaria, com arquivo de resultado gravado so apos o exe terminar; saida esperada `ok`/`skip`.
- A copia do executavel tenta de novo por ate 30 s porque o SCM pode liberar o arquivo alguns instantes depois de `Stopped`. O rollback sempre reinicia o servico se ele estava rodando antes.
- `portal_proxy.py` le o IP de escuta de `PRINTERS_PROXY_HOST` (padrao 127.0.0.1) em vez de IP fixo. README sem referencia a organizacao especifica.
- Validacao final: 66/66 testes, instalador executado de ponta a ponta (health ok), login do painel, settings.html, teste de conexao LDAP (bound) e servico RUNNING como NT SERVICE\printers.

## Fase 2 — Acessibilidade de teclado e dados visuais (Printers 4.4; 2026-12-18)

Implementados contenção, foco inicial, Escape e retorno do foco em diálogos, incluindo o editor de colunas; controles de status e seleção receberam semântica e nomes acessíveis. Relatórios oferecem tabelas com os valores filtrados, inclusive valores reais do radar comparativo; períodos ECO/Relatórios sincronizam `aria-pressed`, indicadores rotativos deixaram de anunciar repetições automáticas e os formulários expõem carregamento/processamento.

Validação: `git diff --check` sem erros de whitespace. A suíte Python não iniciou por “Acesso negado”; o build foi bloqueado pela política local de execução do PowerShell; não foi possível iniciar o servidor HTTP local nem inspecionar visualmente por falta de navegador conectado. Nenhuma coleta foi executada e o serviço/executável ativo não foi alterado.

## 2026-12-21 — Identidade visual global
- Adicionada a tela administrativa **Configurações → Identidade visual**, com quatro modelos (Printers, Oceano, Grafite e Floresta), prévia e edição individual de onze cores.
- O tema é persistido atomicamente em `config/theme_config.json`; as cores são validadas no servidor e uma folha CSS dinâmica autenticada aplica a paleta aos elementos compartilhados em todas as páginas. Usuários autenticados recebem o tema, mas somente Administradores podem abrir a configuração ou salvar alterações.
- Atualizados o índice de configurações, navegação SPA, pacote PyInstaller, README e testes de autorização, validação, persistência e CSS. Estados/regras operacionais permanecem sem alteração.

## 2026-12-21 — Aplicação imediata e novos modelos de identidade visual
- O botão agora aplica as variáveis CSS à página aberta assim que a gravação é confirmada, sem exigir atualização; a folha compartilhada é renovada em segundo plano.
- Adicionados os modelos Roxo, Amarelo, Laranja e Paleta Viva com as cinco cores fornecidas; atualizados interface, backend, documentação e testes.
- A validação dos novos presets usa a API isolada em raiz temporária; nenhuma coleta real ou alteração do executável/serviço.

## 2026-12-21 — Ajustes finais de identidade visual
- Removida a Paleta Viva do seletor e do catálogo; configurações antigas desse modelo são carregadas como Personalizado sem perder as oito cores de identidade salvas.
- O tema alcança login/configuração inicial por uma folha CSS pública que contém somente cores validadas. Removido o status “Cores aplicadas” junto ao retorno e ajustado o espaçamento do botão.
- Os estados de sucesso, atenção e erro não são editáveis e ficam fixos em #16845b, #f39c12 e #c43d3d, inclusive na API; testes e documentação atualizados.

## 2026-12-21 — Cores semânticas de status
- Sucesso passa a #27ae60 (RGB 39, 174, 96); alerta, erro e problemas usam #e74c3c (RGB 231, 76, 60).
- Atualizados os presets, a validação do tema, os testes e a documentação corrente.

## 2026-12-21 — Fase 2 do roadmap 4.5: fonte canônica (sem cutover)

- Novos `printers44/domain_types.py` (dataclasses + validação), `printers44/canonical_store.py` (SQLite WAL, schema versionado, transações, entidades completas, credencial só como referência de cofre) e `printers44/migrate_json.py` (dry-run com relatório, backup datado, quarentena, conferência contagem/hash, exportação JSON legada).
- Integração mínima: `home_summary` espelha `derived_state` carimbado apenas se a base canônica já existir; caminho quente do serviço inalterado. Cutover total fica para o gate.
- Testes novos em `tests/test_canonical_store.py` e `tests/test_migrate_json.py` com fixture sintética completa do formato legado.

## 2026-12-21 — Fase 5 do roadmap 4.5: API e frontend sem regra duplicada

- God module quebrado em `app_config`/`app_auth`/`app_services`/`app_routes`/`worker`/`service_host`, com `printers_app` como shim de re-export; coletor recebe sink (fim de `redirect_stdout`/monkey-patch).
- Novos agregados `GET /api/home` (série mensal calculada no backend) e `GET /api/printer-status` (`displayStatus`/`tone`); catálogo enriquecido; taxonomia de erros `{error,errorKind,errorCode}`; estoque por `poolRef` opaco.
- Decisão MPA × shell: shell mantido com ciclo de vida (`PrintersShell.on/every/after/onCleanup`, limpeza ao navegar), sem monkey-patch de `fetch`/`addEventListener` e sem `new Function` (script element + blob).
- CDN vendorado/removido: `web/icons.css` local, html2pdf e código morto (`generateCharts`) fora, nenhuma referência `http(s)://` em `web/`; CSP enforce (com `unsafe-inline` documentado), `web/escape.js` compartilhado, `baseUrl` validada antes de abrir.
- Testes novos em `tests/test_fase5_api_frontend.py` (16). Sem validação visual (sem navegador): ícones, SPA/blob e CSP precisam de conferência antes do gate.

## 2026-12-21 — Fase 6 do roadmap 4.5: build, instalador e release confiáveis

- Build reprodutível: `tools/build_printers44.ps1` assert Python 3.12.x 64-bit, venv isolada em `.build/venv`, `tools/requirements-lock.txt` com versões exatas + SHA256 (22 pacotes win_amd64/cp312) instalado com `--require-hashes`, suíte completa antes do PyInstaller com log em `.build/logs/`, carimbo de versão/commit/data/Python em `printers44/version.py` restaurado no `finally` e exposto em `/api/health`. Saída com `printers44.exe.sha256` + `build-info.json`; assinatura de código pendente [D] (sem certificado).
- Manifesto único de assets (`printers44/asset_manifest.py`: `web/` + `printers44/seeds/` derivados das pastas); `tools/printers44.spec` consome o manifesto e o build compila do spec, sem flags paralelas; UPX desligado.
- Rollback que restaura em `update_service.ps1`/`install_service.ps1`: backup datado do exe + código com manifesto, restauração com serviço parado, binPath/conta via CIM `Win32_Service.PathName` (caminho com espaço), serviço parado pelo operador continua parado, espelho `/MIR` só de `web/`/`printers44/`/`tools/` (nunca `config/`/`data/`) e `-MigrateFrom` com backup prévio e `-ForceMigrate` para destino não-vazio.
- Tarefa SYSTEM de migração de segredo fora de pasta gravável pelo serviço (`%ProgramData%` com ACL restrita) e cleanup em `finally`; ACL do instalador cobre `data/printers.sqlite3`/`-wal`/`-shm`.
- Testes novos em `tests/test_fase6_build.py`. Sem validação em Windows/VM nesta fase: ensaio de update/rollback com falha forçada fica para antes do gate (Fase 7).

## 2026-12-21 — Fase 7 do roadmap 4.5: ensaio sintético e gate (sem promoção)

- Novo `tests/test_fase7_ensaio.py`: raiz legada sintética rica (2 perfis de formatos diferentes, 4 impressoras ativas + 1 órfã, 15 observações, 4 trocas, 4 pools/8 unidades de estoque, análises/home, duplicatas, nível/preço inválidos, JSON quebrado) → dry-run sem escrever → migração com backup datado e conferência por contagem/hash/saldos em centavos → exportação JSON relida com as mesmas contagens → ciclo de coleta simulado pelo pipeline real com sessão fake (5 leituras novas, fora do ar como erro de conexão) → API em raiz temporária (`/api/health`, `/api/catalog`, `/api/home`, `/api/printer-status`) → ensaio de volta (backup restaurado byte a byte, remigração com o mesmo hash) e rollback de arquivos com falha forçada, sem serviço/exe/rede/dados reais.
- Correção encontrada pelo ensaio: JSON quebrado em `readings/` derrubava `ensure_history_structure` e o catálogo; agora fica em quarentena no disco, fora de índice/catálogo/análise, sem derrubar a frota (`history_storage._rebuild_index`, `register_toner.monitored_consumables`).
- Gate em `docs/gate-4.5.md`, critério a critério: perfil novo só com dados atendido no sintético; os demais parciais. **O cutover SQLite do caminho quente NÃO aconteceu** (JSON segue quente, banco preparado com espelhos/leituras pontuais), o ensaio foi sintético (não com cópia dos dados atuais) e não houve VM Windows nem validação visual. Veredito: NÃO promover a 4.5 a main/release; segue `4.5.0-dev`, 4.4 em produção. Passo restante registrado no gate.
- README/CHANGELOG/AGENTS alinhados a esse estado; Fases 3 e 4, sem entrada própria neste diário, estão resumidas no CHANGELOG `4.5.0-dev` e nas seções próprias do AGENTS.md.
