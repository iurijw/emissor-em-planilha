# Tributações, IBS/CBS, retenções e regras da prefeitura

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Tributações, abas e nota avulsa (F6, 2026-10-11)

**IBS/CBS** — base: XSD 1.01 local (`TCRTCInfoIBSCBS`) e o Anexo I (RN DPS_NFS-e v1.01 2026-02-09) e Anexo C
(IndOp v1.01 2026-01-22), conferidos no gov.br em 2026-10-11 (regras E0322, E0901, E0903/E0904, E0910, E0928/E0932,
E0958, E0959 e E0964 batem com a implementação). A DPS leva `finNFSe=0`, `indFinal` (opcional;
a NT 005 previa retirar e a NT 009 o reinseriu), `cIndOp`, `indDest=0` e `valores/trib/gIBSCBS/{CST, cClassTrib}`, depois de
`valores`. Valores/alíquotas não vão na DPS: a Sefin calcula e devolve em `infNFSe/IBSCBS` (o DANFSe já os imprime).
- CST = 3 primeiros dígitos do `cClassTrib` (E0959), então só o `cClassTrib` é pedido. Sugestão: `000001`.
  O Anexo VIII (correlação item LC 116 × NBS × cIndOp × cClassTrib v1.01, página "RTC") sugere outro código para
  alguns serviços: ex. contabilidade 17.19 / NBS 1.1302.21.00 → cIndOp `100301` e cClassTrib `200052` (profissões
  intelectuais, redução de 30%). A escolha é da contabilidade de cada cliente; o padrão continua `000001`.
- `cIndOp`: só os 13 códigos de `codes.C_IND_OP` (destinatário = tomador, tomador no Brasil, sem grupos de imóvel,
  evento ou transporte). Padrão `100301` (demais serviços, onerosa: domicílio do adquirente).
- Bloqueios locais com mensagem: sem `cNBS` (E0322). `cTribNac` 25.05/15.09/17.12/10.05 exige `tpOper` (E0903) e os
  demais não podem tê-lo (E0904): campo `ibscbs_tp_oper` da tributação (desde 2026-11-12), só 1, 4 e 5 (`codes.TP_OPER`;
  2 e 3 exigem `gRefNFSe`, não enviado). A tela troca um `cIndOp` fora de `C_IND_OP` (ex.: 020301 de imóveis) pelo do
  NBS ou 100301, porque o `<select>` mostrava a 1ª opção com o valor antigo salvo. Fora do escopo: `imovel` fora da locação (ver "Locação de imóveis"), `gReeRepRes`, `cCredPres` e a NT 009 (`gTribSN`, ainda sem cronograma); `dest`,
  `gRefNFSe`, `tpEnteGov`, `gTribRegular` e `gDif` entraram em 2026-11-12 (ver "Opções fiscais que faltavam").

**Tributação** = os `CAMPOS_TRIBUTACAO` de `ConfigFiscal` (local da prestação, cTribNac/cTribMun/cNBS, ISSQN,
PIS/COFINS, pTotTribSN, IBS/CBS). Prestador, regime e tpEmit vêm sempre das configurações. Tabela `tributacao`
(JSON completo, partindo dos padrões); só admin cria/altera/exclui; não exclui se alguma aba usa.
- `aba`: nome, ordem, `tributacao_id` (null = padrões das configurações), `clientes_json`. `garantir_abas` cria a aba
  "Notas" e adota linhas sem aba (bancos antigos). `PUT /api/tabela?aba_id=` substitui só as linhas daquela aba.
  Qualquer usuário logado cria/edita/exclui abas (auditado); a última aba não pode ser excluída.
- **Clientes exclusivos** (segregação): linha de outro cliente na aba → erro; o cliente numa aba que não é a dele →
  só aviso.
- `criar_lote`/`criar_avulsa` copiam a tributação para `emissao.tributacao_nome/tributacao_json`; o worker aplica com
  `aplicar_tributacao` (mudar a tributação depois não afeta notas na fila). Sem cópia = padrões do momento do envio.
- **Nota avulsa**: lote de 1 com `linha_id` nulo, mesma fila, numeração e validação da tabela (linha transitória).
  Tomador (2026-10-23): CNPJ válido sem cadastro é buscado na Receita na hora (`/api/clientes/consultar-pendentes`, o
  mesmo da tabela), que cadastra o cliente com endereço e preenche o nome vazio; CNPJ do cadastro com nome vazio mostra
  o nome do cadastro; só o nome → ao sair do campo, um cadastro com o mesmo nome (sem acento/caixa) dá o CNPJ, senão a
  tela pede o CNPJ/CPF (sem ele não emite). CPF sem cadastro sai sem endereço.
  **Endereço do tomador** (2026-11-05, `components/EnderecoTomador.tsx`): seção retrátil abaixo do tomador com o
  endereço do cadastro (ou o que a Receita trouxe), editável; etiqueta "Sem endereço" / "Endereço incompleto" /
  "Sem endereço · opcional para CPF". Endereço alterado é gravado no cadastro (`PUT /api/clientes/{doc}`) ao clicar em
  "Conferir e emitir", porque a nota lê o endereço do cadastro; completo = mesma regra de `Cliente.endereco_completo`.
  O campo CNPJ/CPF aceita também o nome (`pareceNome`: letra com espaço, acento ou sem número; CNPJ alfanumérico sempre
  tem número) e sugere clientes pelo nome ou por trecho do número; nome digitado ali sem escolher passa para o campo do
  nome. Tomador sem cadastro com nome (CPF, ou CNPJ que a Receita não achou) é cadastrado ao conferir a nota.
  **Sem tomador** (2026-11-30, issue #105): `infDPS/toma` é opcional nos três XSD (v1_01, v1_01_nt009 e 20261124) e o
  Anexo I de produção (2026-02-09) e o da Produção Restrita (2026-11-24) só o exigem com ISS retido pelo tomador
  (E0204), serviço com ISS no domicílio do tomador (E0234, `codes.SUBITENS_DOMICILIO_TOMADOR`) ou cIndOp no domicílio do
  tomador (E0234 em produção, E0243 na Restrita com IBS/CBS: `codes.C_IND_OP_EXIGE_TOMADOR`); `erros_sem_tomador`
  recusa esses casos. Nota avulsa: "Onde está o tomador? Brasil / Exterior / Não informado" (como no Emissor Nacional),
  `sem_tomador` em `AvulsaEntrada`/`DadosNota` (também na API). Tabela: linha sem CNPJ/CPF **e** sem nome sai sem
  tomador com aviso que pede ciência; só o nome continua erro. Emissão guarda documento e nome vazios (a tela mostra
  "Sem tomador", `nomeTomador` em `format.ts`); o worker manda a DPS sem `toma`.
  Tributação: padrão, predefinida (`tributacao_id`) ou só desta nota (`tributacao`, validada como completa). Operador
  pode usar as três (auditado em `nota_avulsa`).
- **Migração mínima** (`db._acrescentar_colunas`): colunas novas de tabelas existentes entram com `ALTER TABLE ADD
  COLUMN` (sempre aceitando nulo). Antes disso não havia como acrescentar colunas.
- Frontend: abas no rodapé da grade (`components/Abas.tsx`, selo da tributação em Martian Mono), editor de aba,
  `components/NotaAvulsa.tsx` (gaveta + `EmissaoFluxo` com `avulsa`), `CamposTributacao` em `FiscalForm.tsx`,
  Configurações → Tributações. Ao trocar de aba, a edição pendente (debounce) é salva na aba em que foi feita.

## Alíquotas e retenções (F6, 2026-10-12)

Base: Anexo I v1.01 (2026-02-09), abas LEIAUTE e RN DPS_NFS-e, conferido no gov.br em 2026-10-11 (os campos não
mudam no Anexo VI v1.04.01 da NT 009). Estudo: `/mnt/project-files/estudos/aliquotas-e-retencoes.md`.
- Campos novos de tributação (`CAMPOS_PERCENTUAIS`, texto "2.50"): `p_aliq_iss` (+ `p_aliq_iss_atualizada_em`),
  `p_aliq_pis`, `p_aliq_cofins`, `p_ret_irrf`, `p_ret_csll`, `p_ret_cp`, `p_tot_trib_fed/est/mun`.
  `nfse/tributos.py` converte em R$ por nota (arredondamento meio para cima); base do PIS/COFINS = valor do serviço.
- **`pAliq` do ISS só vai quando a Sefin exige** (`iss_exige_aliquota`): ME/EPP (`opSimpNac 3`) com ISS pelo Simples
  (`regApTribSN 1`) e ISS retido — E0621, faixa 1,80–5,00%. Nos demais casos a alíquota é a do município e informá-la
  rejeita (E0617/E0625/E0635); município de incidência fora do Sistema Nacional não é tratado.
- PIS/COFINS podem ir só informados (sem retenção); só os retidos (`tpRetPisCofins`) saem do líquido.
  **`vRetCSLL` = "Contribuições Sociais - Retidas" = CSLL + PIS + COFINS retidos** (2026-11-16): a Sefin calcula
  `vTotalRet`/`vLiq` só com IRRF + CP + `vRetCSLL` (+ ISS retido) e ignora o `vPis`/`vCofins` do `piscofins` (nota real
  com `tpRetPisCofins` 3 saiu com o líquido errado na 0.17.0). A tributação guarda só o % da CSLL (a tela avisa e mostra
  a soma) e `tributos.calcular` soma o PIS/COFINS retidos; `csll_sem_pis_cofins` separa de volta (onboarding,
  planilha). **Somar ou digitar** (2026-11-17): como no Emissor Nacional, o campo pode levar outro valor quando o tomador retém só parte (isenção, decisão judicial); a pergunta "Somar PIS, COFINS e CSLL retidos nas Contribuições Sociais - Retidas?" (`somar_contrib_sociais`, padrão sim; tributações gravadas antes somam, `aplicar_tributacao`) aparece com PIS ou COFINS retidos, e com "Não" o `vRetCSLL` = valor x `p_ret_contrib_sociais` (`contrib_sociais_digitadas`). Na planilha não há coluna para isso: uma tributação própria resolve. Onboarding: `vRetCSLL` menor que PIS + COFINS retidos vira "Não" com o % da nota (`_contrib_digitadas`), salvo notas deste sistema até a 0.17.0 (`verAplic`), que levavam só a CSLL. Exceção: `tpRetPisCofins` 1, que a NT 008 soma `vRetCSLL + vPis + vCofins` (não conferido na Sefin real). IRRF/CSLL/CP só
  existem como valor retido (sempre descontados). CSLL obrigatória/proibida conforme `RETENCOES_PIS_COFINS` (E0720/E0724;
  "1" exige CSLL pela regra literal da E0724).
- Totais aproximados: não optante → `pTotTrib` (fed/est/mun, E0713); ME/EPP → `pTotTribSN` obrigatório (E0712); MEI →
  `indTotTrib 0`.
- Bloqueios locais: retido pelo intermediário (o sistema não envia o grupo), MEI/regime especial com retenção
  (E0583/E0588), retenção fora de operação tributável (E0580), ISS retido sem endereço do tomador (E0237, erro na
  validação), retenções acima do valor (E0428).
- **Aviso na emissão:** `/tabela/validar` e `/avulsa/validar` devolvem `aliquotas_iss` (uma por tributação que exige a
  alíquota). O diálogo pergunta **toda vez** "manter ou alterar" (destaque quando a última mudança foi em outro mês);
  alterar chama `POST /api/tributacoes/aliquota-iss` (o operador pode; é o único campo de tributação que ele altera) ou,
  na tributação "só desta nota", muda só o corpo da avulsa. Sem alíquota, `criar_lote`/`criar_avulsa` recusam.
- Onboarding: alíquotas e retenções da nota mais recente viram percentuais (`_padroes_aliquotas`).
- CST do PIS/COFINS: os 34 códigos do XSD 1.01 (`TSTipoCST`, 00 a 99, com as descrições do XSD) em
  `codes.CST_PIS_COFINS`. Até 2026-10-12 faltavam 53–56, 60–67, 70–75, 98 e 99 (lista digitada à mão na F1).
  `test_listas_de_codigos_iguais_ao_xsd` compara cada lista de `codes.py` com o tipo enumerado do XSD (lista nova →
  acrescentar lá; `C_IND_OP` é um recorte proposital do Anexo C).

## Código do serviço e tela de tributação (2026-10-27)

Motivo: notas recusadas com **E0312** (o município de incidência não administra o `cTribNac`) e código municipal
digitado com o nacional junto (`080101003`), que o XSD recusa (`cTribMun` = 3 dígitos).
- **Lista nacional de serviços** (`data/servicos_nacionais.json`, 338 códigos): gerada por
  `backend/scripts/servicos_nacionais.py` a partir do Anexo B (lista de serviços e NBS), do Anexo VIII (NBS, `cIndOp` e
  `cClassTrib` sugeridos por serviço) e da tabela de cClassTrib do Portal da Conformidade Fácil (`--classtrib`, JSON).
  Versões e data da consulta ficam em `fontes`. **Regerar quando o Anexo B ou o VIII mudarem** (o mesmo monitor da
  ferramenta de códigos da hospedagem avisa). `codes.buscar_servicos`: por código (prefixo, com ou sem pontos), por
  NBS (9 dígitos) ou por palavras (sem acento/caixa, todas presentes; descrição do serviço antes da do NBS).
- **`cTribMun`**: `normalizar` tira pontos/espaços; 9 dígitos que começam com o `cTribNac` viram os 3 últimos;
  `coerencia` recusa outro tamanho (mensagem própria para o caso nacional + municipal). A tela faz a mesma troca.
- **Consulta à prefeitura** (`services/parametros.py`, `SefinClient.aliquota_municipal`): `GET {adn}/parametrizacao/
  {cMun}/{cTribNac}/{AAAA-MM-DD}/aliquota` com o mTLS do certificado (só leitura); sem achar, tenta o formato
  alternativo (`17.19.01.000`, `MM-DD-AAAA`). Encontrado = alguma alíquota vigente na competência; "não encontrado" só
  com 404/200 que diga que não há cadastro (`mensagem`/`aliquotas` vazio); 401/403/429/5xx viram `SefinError`; o resto
  é "não conferido". **Formato tirado das bibliotecas de referência, sem documentação oficial nem teste no ADN real.**
  **Com `cTribMun` a consulta usa o desdobramento** (`06.04.01.604`; também histórico e regimes especiais): um município cadastrou o 06.04.01 só como `.604` e o `.000` dava 404, um falso aviso de E0312 (ADN real, 25/11/2026).
  Desdobramento que o ADN diz não ter **não** cai no `.000`: vira aviso de E0314 (outro município, 10/12/2026: `.007` 404, `.000`
  200 na Produção Restrita e a Sefin recusou a nota com E0314; até a 0.27.0 o `.000` passava como "encontrado").
  Município de incidência = o do prestador quando o local da prestação é o mesmo (ou vazio); serviços com ISS no
  domicílio do tomador (subitens 4.22, 4.23, 5.09, 10.04, 15.01, 15.09) e local em outro município não são conferidos.
  Cache em memória por (ambiente, município, serviço, mês): 6 h para respostas, 5 min para falhas. **Nunca bloqueia**:
  a tela de tributação mostra o resultado (e a alíquota da prefeitura); `/tabela/validar` e `/avulsa/validar`
  devolvem `avisos` só para "não encontrado" (no máximo 10 s de consultas por validação), que exigem ciência no
  diálogo de emissão. Os testes desligam a consulta (`parametros.ATIVA` no conftest); os de ponta a ponta ligam, com a
  rota simulada em `sefin_simulada.py` (`servicos_nao_administrados` também faz a Sefin simulada recusar com E0312).
- **Tela de tributação** (`CamposTributacao` em `FiscalForm.tsx`, usada em Configurações → Tributações, no
  onboarding e na nota avulsa "Só para esta nota"): mesma ordem e nomes do Emissor Nacional (telas Serviço e Valores):
  IBS/CBS sim/não; local, "Código de Tributação Nacional" (busca), "Código de Tributação Municipal" (com o código
  completo `17.19.01.000`), município de incidência, imunidade/exportação/não incidência sim/não, NBS (lista do Anexo
  VIII para o serviço ou outro código; ao trocar o serviço, um NBS que não é dele é trocado pelo único do serviço
  novo ou fica para escolher), indicador da operação; retenção do ISSQN sim/não e alíquota (a da prefeitura, só
  mostrada, ou a do Simples quando a Sefin exige); PIS/COFINS, tipo de retenção, IRRF, CSLL e CP sempre à vista
  (substitui o "o tomador retém" de 2026-10-12); IBS/CBS com CST e cClassTrib em listas (sugestões do Anexo VIII
  primeiro); valor aproximado dos tributos; "Prévia dos valores da NFS-e" numa nota de exemplo. Nada mudou nos dados
  (`DadosTributacao`), só a tela. A tabela e o resto da nota avulsa ficaram como estavam (escolha do mantenedor).

## Regras da prefeitura (2026-11-15)

Avisar como as mensagens informativas do Emissor Nacional ("a prefeitura cadastrou que esse serviço
pode ser retido para esse tomador, vale conferir na legislação municipal"). Base: Swagger oficial da parametrização do
ADN (cópia em `/mnt/project-files/ferramentas/checagem-sefin/swagger/`) e respostas reais lidas por uma instância de testes
em 15/11/2026 (quatro municípios; só GET).
- Rotas (`SefinClient.parametrizacao(caminho)`, mesmo mTLS): `{mun}/{AAAA-MM-DD}/retencoes`,
  `{mun}/{serviço}/{AAAA-MM-DD}/regimes_especiais`, `{mun}/{serviço}/historicoaliquotas`,
  `{mun}/{nBM}/{AAAA-MM-DD}/beneficio`. **Serviço sempre `17.19.01.000`**: com 6 dígitos o ADN responde 400 "deve ser
  composto por nove dígitos" (a consulta da alíquota passou a tentar esse formato primeiro). 404 com corpo = nada
  cadastrado.
- Leitura (`services/regras_prefeitura.py`): `tiposRetencao` usa os valores do `tpRetISSQN` (2 tomador, 3
  intermediário); `artigoSexto.habilitado` = o município aplica a LC 116, art. 6º, § 2º, II (`SUBITENS_ARTIGO_SEXTO`).
  Nos regimes especiais a chave de cada regime é um número que **muda a cada consulta** (hash) e `situacao` não tem
  descrição oficial: só se usa "há regime para o serviço" × "não há". No benefício, `tipoBeneficio` não bate com o
  `tpBM` da NFS-e (alíquota diferenciada veio com 3): a descrição sai de `aliquotaDiferenciada`/`reducaoPercentualBC`.
- Avisos: retenção cadastrada e tributação sem retenção (com a descrição da prefeitura); retido sem cadastro ou por
  quem a prefeitura não prevê; regime especial cadastrado e empresa sem regime (ou o contrário); alíquota que mudou no
  mês ou no anterior; serviço sem incidência; benefício não encontrado, de outro município, fora da vigência, sem o
  serviço, sem o CNPJ ou com outro percentual de redução. "info" = bate com o cadastro (só na tela de tributação).
- Tela de tributação: bloco no fim de "Tributação municipal" e "vale desde" na alíquota. Emissão (`/tabela/validar` e
  `/avulsa/validar`): `regras_prefeitura` (só os avisos, com a tributação de origem), **sem pedir ciência**, dentro do
  mesmo orçamento de 10 s da conferência do serviço. Cache de 6 h por consulta (5 min para falha), como `parametros`.
- `sefin_simulada.py` responde as quatro rotas no formato real (`retencoes`, `regimes_especiais`,
  `historico_aliquotas`, `beneficios`).

## Opções fiscais que faltavam (2026-11-12)

Levantamento comparando os XSD (v1_01 e v1_01_nt009) e o Anexo I da Produção Restrita (2026-10-20) com o que a DPS
enviava. Primeira parte (as regras estão em `services/tributacao.py`, `_coerencia_issqn` e `_coerencia_grupos_ibscbs`):
- **Imunidade** (`tp_imunidade`, 1–5; o 0 é recusado, E0593): obrigatória com `tribISSQN 2` (E0592). Até aqui a tela
  oferecia a imunidade sem o tipo. Imunidade/exportação/não incidência exigem `regEspTrib 0` (E0172).
- **Exigibilidade suspensa** (`tp_susp` + `n_processo`, 30 dígitos) e **benefício municipal** (`n_bm`, 14 dígitos, com
  `p_red_bcbm` ou `v_red_bcbm`) na tributação, só em operação tributável (E0585/E0533); BM proibido para MEI (E0534),
  regime especial (E0535) e ME/EPP com ISS pelo Simples, salvo 07.02/07.05 (E0536).
- **cClassTrib**: a lista (`servicos_nacionais.json`) traz `trib_regular` e `diferimento` por classificação e não traz
  mais os CST 800/811 (só valem para NFS-e de crédito/débito, `finNFSe` 1/2, que o XSD ainda não aceita). 515001 pede
  `gDif` (`ibscbs_p_dif_uf/mun/cbs`, E0972) e 550016/550022 pedem `gTribRegular` (`ibscbs_c_class_trib_reg`, E0965).
  No v1_01 os grupos ficam em `trib/gIBSCBS` junto do CST; na NT 009 em `trib/gIBSCBS` depois do CST/cClassTrib.
- **Dados só da nota avulsa** (`DadosNota`, `emissao.nota_json`): desconto incondicionado/condicionado
  (`vDescCondIncond`; o incondicionado reduz a base do ISSQN e dos percentuais, E1295; o condicionado só o líquido,
  E1508), número e itens do pedido e informações complementares (`serv/infoCompl`; `xInfComp` é `TSString`: sem
  quebra de linha). Na tabela ainda não (pensar primeiro como ficaria na planilha).
- **Exterior** (segunda parte; base: Anexo I e a planilha de cenários de exportação do gov.br): tomador no exterior só
  na nota avulsa (`DadosNota.tomador_exterior`: NIF ou `cNaoNIF`, nome, `endExt` com país ISO de `data/paises_iso2.csv`;
  **não** entra no cadastro de clientes, e `emissao.tomador_documento` guarda o NIF). Serviço prestado no exterior
  (`c_pais_prestacao` no lugar de `c_loc_prestacao`) e exportação (`tribISSQN 3` + `c_pais_result` quando a prestação
  é no Brasil, E0590) são da tributação. Qualquer um dos três exige `comExt` (E0330): `comex_*` na tributação (moedas
  do PTAX em `data/moedas_bacen.json`) e `vServMoeda`/`nDI`/`nRE` na nota (`exige_comext`). Como o valor na moeda é
  por nota, ele vem da coluna "Valor na moeda estrangeira" na tabela (ver "Tomador no exterior pela planilha"). O DANFSe já lia `NIF`/`endExt`.
- **Construção civil e eventos** (terceira parte, só na nota avulsa): `DadosNota.obra` (`serv/obra`: `inscImobFisc` e
  `cObra`, `cCIB` ou o endereço com CEP/`endExt`) obrigatória nos subitens de `codes.SERVICOS_OBRA` (E0370) e proibida
  nos outros salvo 99.01.01 (E0372); `DadosNota.evento` (`serv/atvEvento`: nome, datas e `idAtvEvt` ou endereço) no
  item 12 (E0390/E0392). Uma aba com esses serviços dá erro ("emita pela nota avulsa"). **Dedução/redução da base do
  ISSQN** (`ajuste_bc_p` ou `ajuste_bc_v`, sem documentos): `vDedRed{pDR|vDR}` no v1_01 e `vAjusteBC{pAjusteBCISSQN|
  vAjusteBCISSQN}` na NT 009, depois de `vDescCondIncond`; o percentual vale sobre o valor menos o desconto
  incondicionado e sai antes do BM. Recusada localmente para MEI (E0436), regime especial (E0445), operação não
  tributável e ME/EPP com ISS pelo Simples fora de `codes.SERVICOS_AJUSTE_BC_SN` (E0451/E0452); o resto (parametrização
  do município, alíquota efetiva mínima de 2%, E0444/E0447) fica com a Sefin.
- **Intermediário, destinatário e compras governamentais** (quarta parte): `DadosNota.intermediario` (`infDPS/interm`,
  mesma estrutura do tomador; CNPJ exige endereço, E1388) libera o ISS **retido pelo intermediário** (`tp_ret_issqn 3`,
  antes bloqueado); `DadosNota.destinatario` vai em `IBSCBS/dest` com `indDest 1` (só com IBS/CBS); `ibscbs_tp_ente_gov`
  (1–4) é da tributação e passa a exigir `tpOper` (E0903, `codes.exige_tp_oper(c_trib_nac, tp_ente_gov)`); `tpOper` 2/3
  agora são aceitos e pedem `DadosNota.ref_nfse` (`gRefNFSe`, E0905). Intermediário e NFS-e referenciada são de cada
  nota: aba com `tp_ret_issqn 3` ou `tpOper` 2/3 dá erro ("emita pela nota avulsa"). Ainda fora: tomador/intermediário
  como emitente (`tpEmit` 2/3), imóvel fora da locação e `cCredPres` (`bensMoveis` desde 2026-12-15, ver `locacao-de-bens-moveis.md`).
- **Campos obrigatórios na tela**: classe `campo--obrigatorio` (asterisco vermelho no rótulo; no CEP,
  `campo-cep--obrigatorio`) nos campos sem os quais a Sefin recusa a nota, só quando valem (ex.: tipo de imunidade só com
  imunidade, endereço do tomador só com ISS retido, E0237); `LegendaObrigatorio` explica o asterisco. Na nota avulsa,
  `faltando` lista ao lado de "Conferir e emitir" o que ainda falta (é o mesmo teste que libera o botão).

## Tributações pelas notas do Ambiente Nacional (2026-12-02)

No onboarding (passo "Notas anteriores", ao lado dos XMLs e da digitação) e em Configurações →
Tributações ("Buscar nas notas já emitidas"), ler as notas da empresa na distribuição do ADN e propor as tributações.
- `services/importacao_adn.py` (`Leitor`, um por empresa, thread em segundo plano; a tela consulta a cada 1 s): sempre
  o **ADN de produção** (a Produção Restrita não tem o histórico real), `GET /DFe/{NSU}?lote=true&cnpjConsulta=` só
  leitura, 1 s entre páginas, no máximo 200 páginas (10.000 documentos) por leitura, para no 404 E2220 ou numa recusa
  (E2245 sem procuração: guarda o que leu). Cursor próprio (`sincronizacao_adn` id `importacao-<CNPJ>`): cada leitor
  do ADN tem o seu NSU, então o sistema do contador lendo ao mesmo tempo não interfere. Limites próprios (o ADN não
  documenta, e na NF-e consulta repetida gera "consumo indevido"): 2 min entre leituras, leitura completa repetida só
  depois de 24 h, nunca junto da sincronização da situação (que espera a importação). "Só as novas" parte do cursor.
- Notas recebidas de fornecedores (prestador ≠ empresa) e canceladas/substituídas (eventos do lote) ficam fora. Nada
  das notas é gravado (nem XML); só o resultado em memória até aplicar.
- Agrupamento por `impressao`: os `CAMPOS_TRIBUTACAO` sem os percentuais que mudam (alíquota do ISS, % do Simples,
  retenções só pela presença); a tributação do grupo é a da nota mais recente. Padrão = a mais usada nos últimos 3
  meses; grupos só com notas de mais de 12 meses vêm desmarcados; os iguais a uma tributação cadastrada vêm "já
  cadastrada"; os que `coerencia` recusa vêm "revisar".
- `aplicar`: cria as tributações marcadas (nome editável; recusa nome repetido com rollback), cadastra os clientes
  (`de_tomador`, origem `adn`) e, no onboarding, devolve `fiscal` e `linhas_sugeridas` (última nota de cada cliente
  nos últimos 3 meses, com `tributacao_id` fora da padrão). `concluir_onboarding` cria uma aba por tributação das linhas.
  Na primeira leitura sem notas de produção no sistema, o cursor da sincronização (`1:<CNPJ>`) começa onde a leitura
  terminou (não relê as mesmas notas). Testes: `test_importacao_adn.py` (ADN simulado por `MockTransport`).

## Prévia da nota antes de emitir (2026-12-28)

- Nota avulsa ("Ver prévia", ao lado de "Conferir e emitir") e tributação ("Ver a nota de exemplo", na prévia dos
  valores do diálogo da tributação) mostram o DANFSe da nota como ela sairia, num diálogo com o PDF
  (`components/PreviaNota.tsx`; sem leitor de PDF no navegador, `navigator.pdfViewerEnabled`, vira um link).
- O servidor (`services/previa.py`) monta a DPS pelo mesmo caminho da emissão (`entrada_dps` + `build_dps`), com o
  próximo nDPS **sem reservar**; não assina, não guarda e não fala com a Sefin. A nota avulsa passa antes pela mesma
  conferência (`validar_avulsa`); a tributação vai numa nota de exemplo (tomador fictício, sem endereço).
- `nfse/previa.py` embrulha a DPS como a NFS-e da Sefin: `emit` copiado da NFS-e autorizada mais recente da empresa (sem
  nenhuma, CNPJ + titular do certificado + município), base/ISSQN com o `pAliq` da DPS ou a alíquota que a tela já tem
  (`aliquota_iss`, a da prefeitura na prévia de valores), retenções e líquido como em `tributos.py`. Sem alíquota, o
  ISSQN e os valores do IBS/CBS ficam em branco e o aviso das informações complementares diz que a Sefin calcula.
- DANFSe da prévia (`gerar_previa`): marca d'água PRÉVIA, "PRÉVIA SEM VALOR FISCAL" no cabeçalho, sem chave e sem QR
  Code (a chave só existe depois da emissão).
