# Gate da 4.5 — checklist dos 5 critérios

Avaliação da Fase 7 do roadmap (2026-12-21), sobre a branch
`roadmap/4.5-consolidacao` em estado `4.5.0-dev`. Cada critério do topo do
roadmap é assinado item a item com a evidência que existe — e com o que
falta. **Veredito geral: NÃO aprovado para promoção a main/release.** O que
não passou volta para a fase correspondente; nada aqui vira "conhecido e
aceito" sem registro.

## O que foi ensaiado nesta fase (evidência)

`tests/test_fase7_ensaio.py`, tudo sintético em diretório temporário, sem
rede, sem serviço, sem executável e sem dados reais:

- Raiz legada rica: 2 perfis (formato Brother + formato sintético
  diferente), 4 impressoras ativas + 1 órfã inativa, 15 observações
  válidas, 4 eventos de troca, 4 pools de estoque, 8 unidades
  (5 disponíveis, 2 usadas, 1 descartada), análises, retratos e home;
  bordas incluídas: observação/evento/unidade duplicados, nível 150,
  preço inválido, JSON quebrado, membro fantasma de pool, troca manual
  sem data.
- Dry-run sem escrever nada; migração real com backup datado antes;
  conferência por contagem (perfil 2, impressora 5, credencial 2,
  catálogo 5, observação 15, evento 4, pool 4, unidade 8, derivado 9,
  quarentena 3), `contentHash` do banco igual ao da exportação, saldos
  em centavos (disponível 134990; total 193390), última análise e home
  como `derived_state`, segredos ausentes do banco, segunda migração
  como no-op marcado.
- Exportação JSON relida pela própria ferramenta com as mesmas
  contagens (15/4/8) e quarentena zerada.
- Ciclo de coleta simulado pelo pipeline real
  (`printer_collector.main`, sessão fake por IP): etapas
  coletar/registrar/reconciliar/analisar/resumir `ok`, sem pendências,
  5 leituras novas, impressora fora do ar como `errorKind=connection`
  (nunca nível zero).
- API em raiz temporária: `/api/health` (versão `4.5.0-dev`),
  `/api/catalog` (4 impressoras, 2 pools nomeados, 5 unidades
  disponíveis), `/api/home` e `/api/printer-status` (4 retratos,
  1 erro, `displayStatus`/`tone` do backend).
- Ensaio de volta: backup legado restaurado byte a byte (hash por
  arquivo), dry-run da raiz restaurada com as mesmas contagens e o
  mesmo fingerprint de origem, remigração com o mesmo `contentHash`.
- Rollback de arquivos sem serviço/exe: backup datado → troca →
  falha forçada no meio → restauração idêntica ao original, sem
  resíduo do arquivo novo e com o arquivo removido de volta.
- Correção encontrada pelo ensaio: JSON quebrado em `readings/`
  derrubava `ensure_history_structure`/catálogo; agora fica em
  quarentena no disco, fora de índice/catálogo/análise, sem derrubar
  a frota (`history_storage._rebuild_index`,
  `register_toner.monitored_consumables`).

## Critério 1 — Nenhum fato existe em dois lugares nem é adivinhado por nome/texto

**NÃO atendido (parcial).**

- A favor: catálogo (`type`/`color` como dado), política como dado com
  precedência declarada, estado operacional único no backend,
  `shortName`, seeds como dado, credencial com escopo, perfil só como
  dado com seções opcionais, nenhuma regra de negócio em JS.
- Contra, e é o ponto central: **o cutover SQLite do caminho quente NÃO
  aconteceu.** Coleta, histórico, estoque, análise e API continuam
  lendo/escrevendo os JSONs legados; o SQLite está preparado
  (schema/migração/exportação) e recebe espelhos (`derived_state` da
  home/estado operacional quando o banco existe) e leituras pontuais
  (política e referências de credencial quando o banco existe). Ou
  seja: hoje o mesmo fato existe no JSON quente e, depois de migrar,
  também no banco — duas fontes, com o JSON mandando.
- Contra, menor: inferência por nome ainda existe como fallback
  legado/migração isolado em `consumable_catalog.py`/`domain_types.py`
  (dado antigo sem `type`) e a cor de exibição do toner ainda é
  escolhida pelo nome em `printer_collector.get_toner_color`.
- Passo restante: cutover do caminho quente para o SQLite (leitura e
  escrita), JSON virando só exportação/compatibilidade, e remoção do
  fallback por nome quando o catálogo migrado estiver completo.
  Volta para a Fase 2/3.

## Critério 2 — Toda operação composta é transacional ou retomável sem estado parcial

**NÃO atendido por completo (parcial).**

- A favor: migração em transação única com conferência e marca de
  conclusão; pipeline de coleta com etapas, pendência registrada e
  retomada por `run_id` determinístico; idempotência em compra/troca
  manual; gravações atômicas de JSON; quarentena sem derrubar o resto
  (inclusive a correção desta fase).
- Contra: sem cutover, as operações compostas do caminho quente
  (registrar coleta em vários arquivos, reconciliar estoque, analisar,
  resumir; compra/baixa/troca manual tocando pool + análise + home)
  continuam sendo vários arquivos JSON sem transação multi-arquivo —
  são retomáveis/idempotentes nos pontos cobertos, mas uma falha no
  meio pode deixar estado parcial visível até o próximo ciclo.
- Passo restante: o mesmo cutover do critério 1 (transação de verdade
  no banco) ou, se JSON for mantido, journal/manifesto de geração —
  a alternativa que o roadmap já considerava mais código pelo mesmo
  resultado. Volta para a Fase 2/4.

## Critério 3 — Coleta funciona para um perfil novo só com dados, sem tocar em código

**Atendido no ensaio sintético.**

- Evidência: o perfil `sintetico` (formato de página diferente:
  cards com `data-level`, outra tabela de erros/contadores) coleta no
  mesmo ciclo que o perfil Brother, só com seletores/padrões como
  dado; seções `login`/`maintenance` opcionais, credencial com escopo
  e `authScheme` form/basic/digest como dado, HTTPS sem rebaixamento
  silencioso, perfil inválido isolado sem derrubar a frota.
- Ressalva honesta: nenhum fabricante real novo foi coletado; SNMP/IPP/
  API de fabricante seguem fora do escopo da 4.5, como o roadmap
  definiu. Página que exija JavaScript ou login fora dos esquemas
  suportados continua fora.

## Critério 4 — Atualizar e voltar atrás são operações testadas, não esperança

**NÃO atendido por completo (parcial).**

- A favor: build reprodutível com lock/hash e suíte antes de compilar;
  rollback que restaura exe/código/binPath/conta nos scripts;
  `-MigrateFrom` com backup e sem sobrescrever em silêncio; nesta
  fase, rollback de arquivos e restauração de backup ensaiados em
  teste automatizado.
- Contra: **nenhum ensaio em Windows/VM limpa foi feito** — sintaxe e
  comportamento dos `.ps1`, build PyInstaller, instalação, update com
  falha forçada no meio, caminho com espaço, ACL e serviço parado pelo
  operador continuam validados só por contrato estrutural em teste,
  não por execução. Assinatura de código segue pendente [D].
- Passo restante: ensaio em VM Windows limpa (instalar → atualizar →
  falhar no meio → voltar; serviço sobe e coleta) antes de promover.
  Volta para a Fase 6.

## Critério 5 — Migração dos dados atuais ensaiada numa cópia e conferida por contagem/hash, com rollback ensaiado também

**NÃO atendido como escrito (parcial).**

- A favor: o ensaio completo foi feito e conferido por contagem/hash/
  saldos, com exportação, ciclo de coleta, painéis via API, ensaio de
  volta e rollback de arquivos — mas sobre **dados sintéticos**, não
  sobre uma cópia dos dados atuais. Por regra desta execução, nenhum
  `config/`/`data/` real foi aberto, então a migração da frota real
  (colisões de serial/slug reais, órfãos reais, volume real) continua
  sem ensaio.
- Contra adicional: validação visual do frontend (ícones por glifo,
  shell SPA, CSP no navegador) também não foi feita.
- Passo restante: repetir o ensaio sobre uma cópia autorizada dos
  dados atuais, conferir contagens/saldos/última análise contra a
  origem e só então decidir o cutover. Volta para a Fase 7.

## Conclusão e passo restante

A 4.5 está em `4.5.0-dev`: consolidação de domínio, pipeline, API,
build e migração pronta e testada; **não** está pronta para virar main
nem para substituir a 4.4 em produção. Para fechar o gate, nesta ordem:

1. Ensaio de migração sobre cópia autorizada dos dados atuais
   (critério 5) e conferência com o operador.
2. Cutover do caminho quente para o SQLite com JSON só como
   exportação, ou decisão explícita e registrada de manter JSON
   quente aceitando os critérios 1–2 como estão (critérios 1–2).
3. Ensaio em VM Windows limpa de instalar/atualizar/falhar/voltar e
   validação visual dos painéis (critério 4).
4. Só então: promover a 4.5 a main, arquivar a 4.4 com backup
   restaurável e trocar `4.5.0-dev` pela versão de release.
