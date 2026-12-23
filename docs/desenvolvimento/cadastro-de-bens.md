# Cadastro de bens para locação (2026-12-23)

Página **Bens** (`#/bens`): os imóveis (99.03) e os equipamentos (bens móveis, 99.04.01) que a empresa aluga, cadastrados
uma vez. Na planilha vai só o nome do bem. **Não muda leiaute nem regra da Sefin**: o XML é o mesmo de quando o endereço ou o
NCM é digitado na linha (`locacao-de-imoveis.md`, `locacao-de-bens-moveis.md`).

## Dados e regras (`services/bens.py`, `api/routes_bens.py`)

- Tabela `bem` (por empresa, como `linha_tabela`): `tipo` (`imovel` ou `equipamento`), `nome` e `dados_json` com as mesmas
  chaves de `locacao` (imóvel: endereço, `c_mun`, `insc_imob_fisc`, `c_cib`, `p_copropriedade`; equipamento: `ncm`, `bem`).
- O nome é único na empresa, também entre os tipos, sem diferença de acento e caixa. Não aceita ";": ele separa os
  equipamentos de uma mesma nota.
- A linha guarda `locacao["nome_bem"]`. `Cadastro.completar` troca o nome pelos dados na conferência (`validar_linhas`) e na
  criação do lote (`criar_lote`), que os copia para a nota: mudar o cadastro depois não muda nota na fila nem emitida, e
  `nome_bem` não vai para a nota.
- Nome fora do cadastro, bem do outro tipo, dois imóveis numa linha, ou nome junto com endereço/NCM digitado: erro na linha.
- Trocar o nome troca nas linhas da planilha. Excluir não mexe nelas: a conferência acusa até outro bem ser escolhido.
- `p_copropriedade` do cadastro é só o padrão: o que estiver na linha vale mais.
- Importação do cadastro (`POST /api/bens/importar`, títulos em `COLUNAS`): atualiza pelo nome, cria o que falta e deixa de
  fora, com aviso, a linha com erro.
- A API `/api/v1` não usa o cadastro: recebe os dados do bem, como antes.

## Planilha (`Emitir.tsx`, `EditorBem.tsx`)

- Primeira coluna da locação: "Imóvel" ou "Equipamento", com sugestões e "Cadastrar" sem sair da tela. Nome fora do
  cadastro fica em vermelho. Escolher um bem do cadastro limpa o endereço/NCM digitado na linha.
- As colunas do bem digitado na linha (`loc_identificacao`) e as parcelas menos usadas (`loc_outras`) aparecem quando alguma
  linha as usa ou pelo botão "Colunas" (preferência `colunas_opcionais_tabela`). **Quem já digita o endereço e não tem bem
  cadastrado vê as mesmas colunas de antes, na mesma ordem**, para a colagem do Excel não sair do lugar.
- Importação das notas: "Imóvel" ou "Equipamento" é o nome do bem, exceto ao lado do CEP sem coluna de endereço, ou do NCM
  sem coluna de descrição (planilhas de antes do cadastro), em que continua sendo o endereço ou a descrição.
- "Bens" só aparece no menu quando a empresa tem tributação de locação (`alugaBens`); o endereço `#/bens` abre sempre.
- Nota avulsa: "Preencher com um bem cadastrado" copia os dados para os campos (`EscolherBem.tsx`).

## Tomador no exterior na mesma aba

- Com "O tomador fica no exterior?" marcado na tributação de locação, brasileiros e estrangeiros saem da mesma aba: o
  `comExt` só vai na nota de quem mora fora. A pergunta, na locação, já preenche consumo no Brasil (`mdPrestacao` 2) e Real.
- Moeda 790 (`codes.MOEDA_REAL`): `valor_na_moeda` põe no `comExt` o valor da nota. A coluna "Valor na moeda estrangeira"
  some da tabela, a menos que alguma linha a tenha preenchido. Conferido no Anexo I v1.02 de 10/12/2026, igual na Produção
  Restrita e na Produção: só há regra para o código da moeda (E0335), nenhuma para o valor.
