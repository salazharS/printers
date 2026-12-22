# Registro de alterações

## Printers 4.5.0-dev (não lançado; gate em `docs/gate-4.5.md`)
- Stale recuperado do histórico: impressora em erro/offline cujo retrato já tinha sido apagado por falha antiga volta a exibir os últimos consumíveis conhecidos (reconstruídos das observações do histórico, acinzentados com data), em vez de "Sem dados de consumíveis" para sempre. Backend deriva `displayConsumables` uma vez; linha, expansão, modal e home renderizam o mesmo. Diagnóstico da sonda (ping respondeu × porta web recusou × sem resposta) visível no tooltip do badge, na expansão, no modal e no toast.
- ECO: coloração do céu bem mais lenta (240s por sentido, página ECO e mini-floresta da home); demais animações de entrada inalteradas.
- OFFLINE x ERRO: falha de conexão/timeout sonda TCP/ping; sem resposta na rede é `offline` (badge cinza-azulado próprio, fora do crítico), respondeu mas a coleta falhou continua `error`. Em erro/offline os últimos consumíveis conhecidos são exibidos como desatualizados (stale, acinzentados no claro/escuro, com data da última coleta válida) em vez de sumirem; histórico não recebe leitura stale. A sonda registra diagnóstico do erro TCP (tipo/errno/winerror) quando cai para ping/offline.
- Consolidação do roadmap 4.5 (Fases 0–7) sobre a 4.4, sem features novas de painel: contenção de segurança (traversal, bind loopback por padrão, ACL coerente, assets por allowlist, rate limit/auditoria), suíte hermética com caracterização e perfil sintético de formato diferente.
- Fonte canônica preparada: SQLite WAL versionado (`data/printers.sqlite3`), tipos de domínio, migração dos JSONs legados com dry-run, backup datado, quarentena, conferência por contagem/hash e exportação JSON de compatibilidade. **O cutover do caminho quente NÃO aconteceu**: coleta, histórico, estoque, análise e API continuam nos JSONs legados; o banco recebe espelhos de estado derivado e leituras pontuais (política/credencial) quando já existe. Passo restante e gate critério a critério em `docs/gate-4.5.md`.
- Domínio sem adivinhação: catálogo de consumíveis, política, estado operacional, seeds e credencial com escopo como dado; perfil só como dado, com seções opcionais e criação sem clone.
- Coleta como pipeline: etapas com pendência registrada e retomada, concorrência/deadline como dado, "online" exige dado extraído, HTTPS de impressora sem rebaixamento silencioso, validação completa de perfil e idempotência de compra/troca manual.
- API/frontend sem regra duplicada: módulos separados (shim em `printers_app.py`), `/api/home` e `/api/printer-status` calculados no backend, taxonomia de erros, shell com ciclo de vida, sem CDN/rede externa e CSP enforce.
- Build/instalador: build reprodutível com lock de hashes e suíte antes de compilar, versão/commit em `/api/health`, manifesto único de assets, hash SHA256 do executável e rollback que restaura exe/código/binPath/conta (serviço parado pelo operador continua parado).
- Fase 7: ensaio sintético completo de migração/coleta/API/volta em `tests/test_fase7_ensaio.py`; JSON de leitura corrompido fica em quarentena sem derrubar índice/catálogo/coleta. Pendentes para promover: ensaio com cópia dos dados atuais, cutover SQLite, ensaio em VM Windows limpa e validação visual — ver `docs/gate-4.5.md`. A 4.4 continua sendo a versão em produção.

## Printers 4.4
- Instalador Windows genérico para instalação, atualização e migração para ProgramData, com ACL própria e conta virtual de serviço de baixo privilégio.
- Corrigido o registro de erro em coletas públicas que não exigem autenticação.
- Escapados dados dinâmicos renderizados no painel para mitigar XSS armazenado.
- Segredo LDAP protegido com DPAPI em escopo de máquina.
- Endereço do proxy configurável via `PRINTERS_PROXY_HOST`.
- Testes automatizados: `python -m unittest discover -s tests`.
