# Locação de imóveis (99.03)

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Locação de imóveis (99.03, NT 009, 2026-11-25)

Pedido (cliente com ~60 notas de aluguel por mês em lote, Lucro Presumido); obrigatória a partir de 01/01/2027 (Ato Conjunto RFB/CGIBS nº 7/2026, que adiou 01/12/2026). Base:
XSD `v1_01_nt009`, Anexo I da Produção Restrita (2026-10-20, aba RN DPS_NFS-e) e Anexo VIII v1.02 (99.03.01 a 05, NBS
1.1002.10.00 residencial e 1.1002.20.00 não residencial, cIndOp 020101, cClassTrib 200027 com redução de 70%).
- **DPS** (`nfse/locacao.py` + `dps_builder._imovel`): `IBSCBS/imovel` depois de `dest`: `cMun` (do imóvel: o da
  locação, senão o local da prestação, senão o do prestador; o mesmo vai em `cLocPrestacao`), `gLocacao` {`pCopropriedade`,
  `vTotOper`, `vDescIncondTot`/`vDescCondTot` (desconto da nota ÷ copropriedade), `dVencOrig`} e **uma** `gUnidImob`
  (`inscImobFisc`, `cCIB` **ou** `end` com CEP/logradouro, número vazio = "S/N", e `gAjusteBCLocImoveis` por parcela:
  01 IPTU, 02 emolumentos, 03 condomínio, 04 redutor social, 99 outras com descrição).
- **Valores:** o valor da nota (`vServ`) é a parte do locador. Sem "Valor total do aluguel", `vTotOper` = valor ÷
  copropriedade (meio para o par); com ele, confere `vServ = vTotOper x p` com R$ 0,01 de tolerância (E0433). As
  parcelas são do aluguel inteiro: a Sefin tira `Σ parcelas x p` da base (`vCalcAjusteBCLocImoveis`). Vencimento: só o
  dia (no mês da emissão), DD/MM/AAAA ou ISO.
- **Regras locais** (`_coerencia_locacao`, `erro_locacao`, `_erros_locacao`): 99.xx exige `tribISSQN 4` (E0532, sem
  ISSQN; a consulta da prefeitura pula esses serviços); 99.03 exige IBS/CBS e cIndOp 02xxxx (E0902/E0937); cIndOp de
  imóvel só com locação (E0932); unidade com CIB de 8 caracteres ou CEP + logradouro (E0938/E0933); copropriedade
  0,01–100 (E0940); redutor social só com NBS residencial (E0944); parcela ≤ total (E0966/E1547). **Só na NT 009**: na
  produção a locação vai sempre na 1.02 pelo `/v2` (`constants.leiaute_proprio`, desde 08/12/2026), sem depender do
  pacote em uso pelas outras notas nem mudá-lo; num E1235 nela não há outro pacote a tentar. Ver
  `historico-leiaute-sefin.md`.
- **Planilha:** `linha_tabela.locacao_json` (dicionário com as chaves de `locacao.CAMPOS`, texto como digitado). Na aba
  cuja tributação é 99.03 a grade mostra as colunas do imóvel depois das de sempre (não entram na ordem das colunas do
  usuário) e a exportação as inclui; a importação reconhece os títulos e sinônimos (`SINONIMOS`). O lote copia a locação
  da linha para `emissao.nota_json`. Ordem das colunas (2026-11-25): CEP, endereço, número, bairro,
  complemento, IPTU, condomínio, vencimento, copropriedade, valor total, inscrição, CIB, emolumentos, redutor social,
  outras (`CAMPOS` e `COLUNAS_LOCACAO` em `Emitir.tsx`, sempre antes de "Última emissão"). Colunas obrigatórias
  (CNPJ/CPF, Valor, Descrição, CEP e endereço do imóvel) com asterisco vermelho no título (`drawHeader`); a importação
  ignora o asterisco nos títulos. O modelo da importação ("Baixar modelo") e a prévia do diálogo têm as mesmas colunas
  da exportação da aba (com as do imóvel na aba de aluguel).
- **Nota avulsa:** `DadosNota.locacao` (`components/LocacaoImovel.tsx`, seção "Imóvel e locação"); copiar uma nota de
  aluguel traz o imóvel junto. Na tela de tributação, escolher um 99.03 liga IBS/CBS, põe `tribISSQN 4` e cIndOp 020101.
- **Onboarding** (`locacao.de_nfse`): a tributação vem das notas de aluguel como as outras (99.03, tribISSQN 4, cIndOp
  020101, cClassTrib) e cada linha sugerida leva o imóvel da nota (uma linha por cliente e imóvel; vencimento vira só o
  dia; valor total só com copropriedade < 100%). XMLs de exemplo (fictícios) em `/mnt/project-files/exemplos/locacao/`.
- DANFSe: a inscrição imobiliária cai para a de `gUnidImob`. `sefin_simulada.py` recusa E0532/E0937/E0433/E0902 e
  calcula a base do IBS/CBS com os ajustes do imóvel.
- Fora: mais de uma unidade imobiliária por nota, cIndOp 0202xx–0204xx (cessão de direitos, obras).
