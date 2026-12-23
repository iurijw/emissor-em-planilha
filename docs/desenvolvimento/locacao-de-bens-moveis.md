# Locação de bens móveis (99.04.01, NT 009, 2026-12-15)

Pedido do mantenedor (plano https://claude.ai/artifact/CS9MYW7YCckBJTiqNHsUb8); obrigatória a partir de 01/01/2027 (Ato Conjunto
RFB/CGIBS nº 7/2026). Base: XSD `v1_01_nt009`, `v1_01_nt009_20261124` e o oficial `v1_02` (o `v1_01` não tem o grupo), Anexo VI
v1.04.02 (E0963, E0967, E0973, E0974, E0532), Anexo VIII v1.02 (20 NBS 1.1101.11.00 a 1.1102.90.00, cIndOp 010101/
010102/010103/010106, cClassTrib 000001) e "Cronograma das releases da NT 009" (release 1: Produção Restrita 20/10/2026,
Produção 08/12/2026). **Não conferido na Sefin real** (o certificado da instância de testes não emite).
- **DPS** (`nfse/bens_moveis.py` + `dps_builder._bens_moveis`): `IBSCBS/bensMoveis` depois de `imovel`, um por bem
  (até 1.000): `cNCMBemMovel` (8 dígitos), `xNCMBemMovel` (até 150; vazio = descrição da tabela NCM) e
  `qtdNCMBemMovel` (1 a 999, vazio = 1). Só na NT 009: no `v1_01` a montagem é recusada com mensagem, então na produção, depois de um E1235, o reenvio pula o `v1_01` e vai à 1.02 (`/v2`), como na locação de imóveis.
- **Tabela NCM** (`data/ncm.json`, 10.516 códigos de 8 dígitos): gerada por `backend/scripts/ncm.py` a partir do JSON
  da nomenclatura do Siscomex (descrição = posição › subposição › item); `GET /api/ncm?q=` busca por código ou palavras.
  NCM fora da tabela é recusado localmente (E0973). **Regerar quando a TEC/NCM mudar.**
- **Regras locais** (`_coerencia_locacao`, `erro_locacao`, `_erros_locacao`): 99.04.01 exige IBS/CBS, `tribISSQN 4` e
  cIndOp 0101xx (`codes.C_IND_OP_BEM_MOVEL`); cIndOp de bem móvel só com 99.04.01; 010103/010106 exigem tomador.
  `cAtvSN = 11` para o Simples (release 4, 24/12/2026) ainda não está em nenhum XSD: fica para quando sair.
- **Dados:** as mesmas chaves `locacao` da nota (`DadosNota.locacao`, `linha_tabela.locacao_json`, `emissao.nota_json`):
  `ncm`, `bem`, `quantidade`; vários bens vão separados por ";" na mesma ordem nas três (sem migração).
- **Planilha:** na aba cuja tributação é 99.04.01 a grade mostra "NCM do bem" (obrigatório), "Descrição do bem" e
  "Quantidade" (`COLUNAS_BENS` em `Emitir.tsx`); importação, exportação e modelo com as mesmas colunas. Planilha das notas:
  coluna "Bens móveis locados (NCM x quantidade)", no fim e só quando alguma nota da planilha tem bens (as outras colunas não mudam de lugar). **Nota avulsa:** `components/BensMoveis.tsx` (busca do NCM, vários
  bens). Na tela de tributação, escolher 99.04.01 liga IBS/CBS, põe `tribISSQN 4` e cIndOp 010101. Onboarding: as notas
  de locação de bens viram linhas com os bens (`locacao.de_nfse`).
- Fora: o "DANFSe Especial" dos fatos geradores novos (NT 008 v1.03, sem data): o DANFSe continua o padrão.
