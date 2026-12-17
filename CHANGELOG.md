# Registro de alterações

## Printers 4.4
- Instalador Windows genérico para instalação, atualização e migração para ProgramData, com ACL própria e conta virtual de serviço de baixo privilégio.
- Corrigido o registro de erro em coletas públicas que não exigem autenticação.
- Escapados dados dinâmicos renderizados no painel para mitigar XSS armazenado.
- Segredo LDAP protegido com DPAPI em escopo de máquina.
- Endereço do proxy configurável via `PRINTERS_PROXY_HOST`.
- Testes automatizados: `python -m unittest discover -s tests`.
