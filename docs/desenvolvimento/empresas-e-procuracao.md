# Várias empresas e procuração

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Várias empresas e procuração (2026-11-09)

Plano: https://claude.ai/artifact/3YFs7Jy7NUZcdQZRGfRYr8. Pronto para a instalação própria; **desligado na hospedagem**
até ser decidido (`empresas.limite()`: `EMISSOR_LIMITE_EMPRESAS`, senão 1 com `FLY_APP_NAME`, senão sem limite).
- **Empresa = linha de `configuracao`** (a 1 é a de antes): `cnpj`, `nome`, `ativa`, `acesso` (`certificado` |
  `procuracao`), `certificado_id`. Numeração, série, ambiente e padrões fiscais continuam ali, então já são por empresa.
- **Isolamento** (`emissor/empresas.py`): `Aba`, `Emissao`, `EventoNFSe`, `LinhaTabela`, `Lote`, `Tributacao` e
  `Cliente` têm `empresa_id`; o `do_orm_execute` põe `with_loader_criteria` em toda consulta (inclusive `count` com
  `select_from`, pelas tabelas do FROM) e o `before_flush` carimba registros novos. Ver todas: `.execution_options(
  todas_empresas=True)`. Sem empresa no contexto com mais de uma empresa → `SemEmpresa` (400), nunca dados da 1.
- **Empresa da requisição:** cabeçalho `X-Empresa` (ou `?empresa=` em links de download), conferido no middleware
  contra `usuario_empresa` (papel `admin` | `operador` por empresa); o administrador da instalação acessa todas. O
  navegador guarda a empresa por aba (`sessionStorage`) e a última em `localStorage`. Worker e sincronização usam
  `empresas.usar(id)`; o lote leva o `empresa_id`. Rotas de administrador da empresa: `AdminEmpresa`; de empresas,
  certificados guardados, usuários e compartilhamento: `AdminAtual` (administrador da instalação).
- **Certificados** (`services/certificado.py`): vários registros `certificado`, cifrados com a mesma chave Fernet; um
  certificado de procurador serve a várias empresas. Trocar o certificado de uma empresa que divide o do procurador
  cria um registro próprio. Certificados enviados que não viraram empresa em 60 min são apagados.
- **Procuração:** a DPS leva o CNPJ da empresa em `prest`; assinatura e mTLS com o certificado do procurador (e-CNPJ
  ou e-CPF); no cancelamento `CNPJAutor` = CNPJ da empresa (com o do procurador a Sefin recusa com E0813, visto em produção em 16/11/2026; o certificado só assina); a distribuição do ADN usa `cnpjConsulta` =
  CNPJ da empresa (sem procuração → E2245, que o "Conferir procuração" mostra). Emissão por procuração conferida em produção (16/11/2026, numa
  instalação própria); o cancelamento com o `CNPJAutor` da empresa ainda falta conferir (procuração por API desde 01/11/2026).
- **Clientes:** por empresa (PK `documento` + `empresa_id`); opção da instalação `instancia.compartilhar_clientes`
  junta tudo na empresa 0 (cliente repetido: vale o da empresa escolhida, campos vazios completados pelos outros) e,
  ao desligar, copia o cadastro para cada empresa.
- **Migração** (`db._migrar_empresas`, uma vez, marcada em `migracao`): cópia do banco em
  `data/backups/emissor-antes-varias-empresas-*.db`, `empresa_id = 1` em tudo, `cliente` recriada com a PK nova, índice
  único de `tributacao.nome` removido, operadores ganham acesso à empresa 1. Testada a partir de um banco antigo
  (`test_migracao_do_banco_de_uma_empresa`).
- **Procurador desde a configuração inicial** (2026-11-27): no passo do certificado, "De quem é este
  certificado?" (`components/Procuracao.tsx`): da própria empresa ou de um procurador, com o CNPJ da empresa digitado ali
  (e-CPF já vem marcado como procurador). `POST /api/onboarding/concluir` e `PUT /api/config` aceitam `acesso`
  (`_validar_acesso`: procuração com o certificado da própria empresa ou "certificado da empresa" com outro CNPJ/e-CPF
  são recusados). Configurações → Certificado digital mostra a forma de acesso, "Sou procurador desta empresa" quando o
  certificado é de outro CNPJ e "Conferir procuração". Guardar um e-CPF marca a empresa como procuração. Liberado por
  `empresas.procuracao_permitida()`: `EMISSOR_PROCURACAO` (1/0); sem ela, liberado na instalação própria e **desligado
  na hospedagem** até ser decidido (o painel define `EMISSOR_PROCURACAO=1`). Funciona com uma empresa só (não depende de
  "várias empresas").
- XML das empresas além da 1 em `data/xml/<ambiente>/<CNPJ>/AAAA/MM` (filiais com o mesmo nome e número de nota
  sobrescreveriam).
- Tela: crachá da empresa no topo (`components/Empresas.tsx`, borda hachurada = homologação, preta = produção; some com
  uma empresa só), nome da empresa na faixa do ambiente e na confirmação da emissão, Configurações → Empresas
  (adicionar por A1 ou por procuração, editar, trocar certificado, conferir procuração, desativar/reativar,
  compartilhar clientes) e empresas de cada usuário em Usuários.
- **Busca nas listas de empresas** (2026-11-12): com 5 ou mais empresas, o crachá do topo, Configurações → Empresas e os
  certificados do procurador (adicionar empresa) ganham um campo de busca (`filtrarEmpresas` em `Empresas.tsx`): todas as
  palavras, sem acento/caixa, no nome, titular do certificado, "procuração"/"produção"/"homologação"; palavra com número
  procura no CNPJ/CPF sem pontuação. No crachá, setas e Enter escolhem; no celular a lista ocupa a largura da tela.
  Configurações → Empresas (2026-11-18): uma linha por empresa (nome, CNPJ, certificado, ambiente;
  a aberta primeiro, depois em ordem alfabética), "Abrir" à vista e o resto num menu "⋯" (`MenuEmpresa`), filtros
  rápidos (produção, homologação, procuração, certificado próprio ou vencendo, configuração pendente) e 20 por vez
  ("Mostrar mais").
- **Preço na hospedagem (quando habilitar):** até 3 CNPJs no mesmo preço; cada um a mais R$ 14,90/mês. O app só lê
  `EMISSOR_LIMITE_EMPRESAS`; a cobrança fica no painel (repositório da hospedagem).
