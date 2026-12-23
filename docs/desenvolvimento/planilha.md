# Planilha: variáveis, colunas opcionais e tomador no exterior

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Variáveis na descrição e planilha das notas (2026-10-23)

- **Variáveis** (`services/variaveis.py`): `{mes}`, `{mes_numero}`, `{ano}`, `{competencia}`, `{mes_anterior}`,
  `{mes_anterior_numero}`, `{ano_mes_anterior}`, `{competencia_anterior}`, `{data}`; nome sem acento e sem diferença de
  caixa, mas a caixa escrita vale para o valor (`{Mes}` → Outubro, `{MES}` → OUTUBRO). Trocadas em `_preparar` pela data
  do `dhEmi`; a emissão grava o texto trocado em `emissao.descricao` e a linha da tabela continua com as variáveis.
  Variável desconhecida é **erro** na validação (texto entre chaves que não é variável também). A lista vai em
  `GET /api/config/opcoes` (`variaveis_descricao`, com o exemplo de hoje); a tela repete a troca para a prévia
  (`components/Variaveis.tsx`), então mudar a regra de caixa exige mudar os dois.
- **Planilha das notas** (`services/relatorio.py`, `GET /api/emissoes/relatorio?formato=xlsx|csv` com os filtros da
  lista, botão "Excel de todo o filtro" no topo; `POST /api/emissoes/relatorio` `{ids, formato}` só das marcadas, botão
  "Excel das selecionadas" na barra de baixo, desde 2026-11-25): uma linha por nota, valores lidos do XML autorizado (`vBC`, `pAliqAplic`,
  `vISSQN`, `vTotalRet`, `vLiq`, retenções federais; PIS/COFINS só quando retidos, por `RETENCOES_PIS_COFINS`);
  canceladas/substituídas em cinza. Até 20.000 notas. Um resumo por competência foi feito e retirado depois.
  Desde 2026-11-25 também valor total da operação do imóvel, copropriedade, desconto incondicionado, ajustes da base do
  IBS/CBS (`vCalcAjusteBCLocImoveis`, ou `vCalcAjusteBCIBSCBS`/`vCalcReeRepRes`), base (`IBSCBS/valores/vBC`), IBS
  (`vIBSTot`), CBS (`vCBS`) e cClassTrib.

## Colunas opcionais: competência e informações adicionais (2026-12-10)

Pedido (plano https://claude.ai/artifact/M1gKgiAdc2LAmT4X7a7hpp; um cliente precisava, inclusive na importação).
- `linha_tabela.competencia` (texto como digitado) e `linha_tabela.info_adicional`; o lote copia para
  `emissao.nota_json` (`dados_opcionais` em `services/emissao.py`: `d_compet` ISO e `x_inf_comp`, quebras de linha
  viram " - "). A DPS leva `dCompet` = a data informada (vazio = dia do `dhEmi`, como sempre) e `serv/infoCompl/xInfComp`.
  Os dois campos existem em todos os leiautes (v1_01, os dois pacotes da NT 009 e v1_02).
- `services/competencia.py`: aceita DD/MM/AAAA, DD/MM/AA, AAAA-MM-DD, MM/AAAA e "nov/2026" (dia 1) e só o dia (mês da
  emissão). Depois da emissão é **erro** (E0015 da Sefin); outro mês é só aviso. As variáveis da descrição e das
  informações adicionais seguem a competência (`{data}` continua o dia da emissão). `lerCompetencia` em `format.ts`
  repete a regra na tela. Nota avulsa: `d_compet` em `AvulsaEntrada`/`DadosNota` (campo "Competência", vazio = hoje).
- Tela: colunas escondidas por padrão, ligadas no botão "Colunas" da barra (`BotaoColunas` em `Emitir.tsx`), por
  usuário em `preferencias.colunas_opcionais_tabela`; sem preferência, aparecem se alguma linha da aba as usa. Ficam
  depois da Descrição até o usuário arrastá-las (desde 2026-12-12 entram em `colunas_tabela`, que guarda também o lugar da opcional escondida). Competência vazia mostra "hoje" em cinza; inválida ou futura, vermelho.
- Planilha: a importação reconhece "Competência", "Data de competência", "Informações adicionais/complementares",
  "Observações" (`_SINONIMOS`; data do Excel vira DD/MM/AAAA) e liga as colunas na tela; a exportação inclui as
  colunas usadas por alguma linha ou pedidas em `colunas=`.
- Fora por ora: o aviso de "mesma nota no mês" e a consulta à prefeitura continuam pelo mês da emissão.

## Tomador no exterior pela planilha (2026-12-18)

Pedido (um cliente emite para tomadores do exterior). `nfse/exterior.py`: `CAMPOS` (país, NIF, motivo
sem NIF, valor na moeda estrangeira, endereço no exterior, código postal), guardados como texto em
`linha_tabela.exterior_json`. `da_linha` monta o `tomador_exterior` da nota avulsa (nome = coluna "Nome do cliente";
país pelo código ISO2 ou pelo nome; motivo 1/2 ou "dispensado"/"não exigência") e o `v_serv_moeda`; a validação e o
lote usam isso como na nota avulsa (CNPJ/CPF vazio; com os dois, erro; o NIF vai em `emissao.tomador_documento`). A
moeda e o resto do `comExt` continuam na tributação da aba: sem eles, erro pedindo uma tributação de exportação. A grade
mostra as colunas "ext:<chave>" depois das opcionais quando a tributação da aba é de exportação (`trib_issqn 3` ou
`c_pais_prestacao`), tem o comércio exterior (`comex_tp_moeda`) ou alguma linha as usa; importação/exportação reconhecem os títulos (`SINONIMOS`). Nenhum campo novo
na DPS (os mesmos da nota avulsa, em todos os pacotes). **Tomador no exterior com ISS** (2026-12-18: serviço prestado e com resultado no Brasil, tributado, para empresa sem CNPJ): a tributação normal (`trib_issqn 1`) ganha a pergunta "O tomador fica no exterior?" (`tomadorNoExterior` em `FiscalForm.tsx` = moeda preenchida), que mostra "Comércio exterior"; a DPS sai tributável, com `comExt` e o país de cada linha, sem `cPaisResult`. Uma tributação serve para todos os países (uma por moeda). `coerencia` exige o comércio exterior completo quando a moeda está preenchida. Teste: `test_tomador_no_exterior_com_iss`. Ainda não: tomador estrangeiro no cadastro de clientes, `nDI`/`nRE`.

**O que falta na linha de quem mora fora** (2026-12-23): a linha conta como de tomador no exterior quando tem algum dado das colunas "ext:" (`tem_tomador`; o valor na moeda sozinho não conta). A partir daí a grade marca em vermelho, com "obrigatório", cada célula exigida ainda vazia (`faltaNoExterior` em `Emitir.tsx`; no NIF, "NIF ou motivo"; o valor na moeda só quando ela não é o Real), e os títulos dessas colunas levam dois asteriscos (`exigido` em `COLUNAS_DO_EXTERIOR`, a mesma lista de `_erros_tomador_exterior`). Linha só com o nome, sem CNPJ/CPF, continua com erro, e a mensagem lembra das colunas do exterior quando a tributação as tem.
