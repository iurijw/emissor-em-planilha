# Histórico do status e das trocas de leiaute da Sefin

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Status

- **Fase atual:** F5 — verificação. O fluxo completo foi testado com Sefin simulada e com a Sefin real recusando um
  certificado falso; a validação em Produção Restrita com certificado real é feita por quem instala.
- **F6 (parcial, 2026-10-09):** cancelamento (evento 101101) e situação das notas pelo ADN implementados e testados
  com Sefin/ADN **simulados** (a Sefin/ADN não eram acessíveis do ambiente de desenvolvimento). Validar em
  Produção Restrita: cancelar uma nota pelo sistema e outra pelo portal e conferir a sincronização.
- **F6 (2026-10-11):** grupo IBS/CBS na DPS, tributações predefinidas, abas da tabela (com tributação própria e
  clientes exclusivos) e nota avulsa; ver "Tributações, abas e nota avulsa". Testado com Sefin simulada; validar o
  grupo IBS/CBS em Produção Restrita.
- **F6 (2026-10-12):** alíquotas e retenções na tributação (ISS retido, PIS/COFINS, IRRF/CSLL/INSS, totais
  aproximados do não optante) e aviso da alíquota do ISS retido na emissão; ver "Alíquotas e retenções". Testado com
  Sefin simulada; validar em Produção Restrita (principalmente E0621 e o `tpRetPisCofins` 4–9 com CSLL).
- **F6 (2026-10-12):** configurações reorganizadas: "Dados da empresa" (prestador e regime) separada de
  "Tributações" (a padrão + as outras numa lista só); retenções federais só aparecem quando marcadas; o onboarding
  tem os passos "Dados da empresa" e "Tributação padrão". Só tela: a tributação padrão continua em `config.fiscal`.
- **F6 (2026-10-27):** tela de tributação na ordem e com os nomes do Emissor Nacional (as retenções federais voltaram a
  ficar sempre à vista, como no portal), busca do serviço na lista nacional com NBS/cClassTrib do Anexo VIII, código
  municipal só com 3 dígitos e consulta do serviço na prefeitura (E0312); ver "Código do serviço e tela de tributação".
  A consulta à prefeitura **não foi conferida no ADN real** (o formato da rota não tem documentação oficial): validar
  com um certificado real antes de confiar nela.
- **F6 (2026-11-15):** avisos do que a prefeitura cadastrou no Sistema Nacional (retenções do ISSQN, regimes especiais,
  histórico de alíquotas, benefício municipal), lidos da parametrização do ADN com o certificado; ver "Regras da
  prefeitura". Formato das respostas conferido no ADN real (só leitura); só avisos, nunca bloqueiam.
- **F6 (2026-11-25):** locação de imóveis (subitem 99.03, grupo `IBSCBS/imovel` da NT 009) na planilha e na nota avulsa,
  e IBS/CBS na planilha das notas; ver "Locação de imóveis". Testado só com a Sefin simulada; **validar em Produção
  Restrita** com o certificado de um cliente que aluga imóveis (obrigatória a partir de 01/01/2027, Ato Conjunto RFB/CGIBS nº 7/2026; a Sefin aceita o leiaute da NT 009 em produção desde 01/12/2026).
- **Leiaute da NT 009 na Produção Restrita (2026-10-22):** desde 20/10/2026 a Produção Restrita usa o pacote
  `esquemas_prod_restrita_20261020` (NT 009). A DPS de homologação sai nesse leiaute (XSD em `nfse/xsd/v1_01_nt009/`)
  e a de produção continua no anterior (`nfse/xsd/v1_01/`) até 30/11/2026. A Produção passa **sozinha** à NT 009 em
  01/12/2026 00:00 (comunicado do CGNFS-e de 20/10/2026): `leiaute(ambiente, quando)` em `nfse/constants.py` decide pelo
  `dhEmi` da DPS (`INICIO_NT009_PRODUCAO`). Antes de 01/12, conferir o pacote de produção contra `v1_01_nt009`.
- **Pacote de 24/11/2026 na Produção Restrita (2026-11-26):** desde 25/11/2026 a Produção Restrita usa
  `esquemas-xsd-producao-restrita-20261124` (XSD em `nfse/xsd/v1_01_nt009_20261124/`): `indDest` (obrigatório em toda
  DPS) e `dest` passam de `IBSCBS` para `infDPS`, logo depois de `toma`; no `comExt`, `vServMoeda` vira `vFatura` e
  `nDI`/`nRE` viram `nDUIMP` (15)/`nDUE` (14). A DPS de homologação com `dhEmi` desde 25/11 sai nesse pacote
  (`INICIO_20261124_HOMOLOGACAO`); a produção continua indo para `v1_01_nt009` (20/10) em 01/12. **Se a Sefin publicar
  o pacote de produção igual ao de 24/11, trocar `LEIAUTE_NT009_PRODUCAO` em `nfse/constants.py`.**
- **Pacote de 24/11 recusado (2026-11-26):** a Produção Restrita recusou a DPS da 0.20.2 com E1235 ("infDPS has invalid
  child element indDest", esperado `interm, serv`) de manhã e, à tarde (15:45, e de novo em 27/11), passou a **exigir** o
  `indDest` (E1235 "invalid child element serv", esperado `indDest`), recusando a 0.20.3/0.21.x. **A Sefin troca de
  pacote sem aviso**: desde 2026-11-27 a homologação parte do pacote de 24/11 (`LEIAUTE_NT009_HOMOLOGACAO`) e o worker
  (`_outro_pacote` em `services/emissao.py`), num E1235 que fala do `indDest` (`recusa_do_pacote`), troca o pacote do
  ambiente (`trocar_pacote_nt009`, vale até reiniciar), monta a mesma DPS (mesmo Id, número e `dhEmi`) e reenvia uma
  vez. Vale também para a produção a partir de 01/12. A validação de NFS-e/DPS guardadas tira o pacote do próprio
  documento (`indDest` em `infDPS`). Testes: `test_sefin_troca_o_pacote_da_nt009` (`sim.pacote_nt009`) e as fixtures
  `pacote_20261020`/`pacote_20261124`.
- **Produção sem cronograma formal na virada (2026-11-30):** na véspera de 01/12 o gov.br ainda não listava a NT 009 na
  coluna Produção ("Atualizações e Implantações") e o comunicado de 29/10 só diz que os releases 1 a 3 "deverão estar em
  produção em 01/12/2026". O reenvio no outro pacote passou a valer para **qualquer E1235** e, na produção, também para o
  leiaute anterior (`pacotes_alternativos`/`usar_pacote` em `nfse/constants.py`): a mesma DPS é montada e reenviada em
  cada pacote até a Sefin não recusar por esquema, e o pacote aceito vale até reiniciar. A validação de DPS/NFS-e
  guardadas tira o leiaute do documento (`finNFSe` em `infDPS` = NT 009). Testes:
  `test_producao_segue_o_pacote_que_a_sefin_aceita` (`sim.pacote_producao`) e `test_recusa_de_esquema_em_todos_os_pacotes`.
- **Leiaute 1.02 da NT 009 como reserva (2026-12-08):** os releases 1 a 3 da NT 009 (`versao="1.02"`) entraram na
  Produção e na Produção Restrita em 08/12/2026; o gov.br fala em endpoints novos em convivência com a 1.01, sem publicar
  os endereços nem o XSD, e integradores relatam E1235 sobre o atributo `versao` nos endpoints atuais (a produção ainda
  aceitava a 1.01 em 08/12). `v1_02` (cópia do pacote de 24/11 com `TVerNFSe` = 1.02) entrou no fim de
  `LEIAUTES_NT009`/`LEIAUTES_PRODUCAO`: só é usado depois de um E1235 nos outros pacotes, e o atributo sai de
  `versao_do_leiaute`. O cancelamento sai na versão do pacote em uso e, num E1235, vai uma vez na outra versão. A chave
  da 1.02 (item 2.17: série + código aleatório de 4 caracteres alfanuméricos nas posições 46-49) é aceita em todos os
  pacotes. Testes:
  `test_sefin_que_exige_a_versao_102`, `test_cancelamento_vai_na_outra_versao_depois_de_e1235` (`sim.pacote_nt009 = "v1_02"`).
- **Pacote oficial e endpoint da 1.02 (2026-12-17):** `xsd/v1_02` passou a ser o pacote oficial
  `esquemas-xsd-v1.02-20261208` (o da Produção Restrita é idêntico; arquivos `*_v1.02.xsd`, `_schema` em `nfse/xsd.py`
  troca o nome; sem patch local: a chave alfanumérica e o `emitRepres` já vêm nele). Na **produção** a 1.02 vai por
  `https://sefin.nfse.gov.br/v2` (`SEFIN_URL_V102_PRODUCAO`, `Ambiente.sefin_url_da_versao`), em convivência com a 1.01 em
  `/SefinNacional` e sem data de fim; na Produção Restrita, pelo mesmo endpoint de sempre. O `SefinClient` escolhe pelo
  atributo `versao` da DPS/pedido (`versao_do_xml`) e as consultas da DPS/NFS-e/evento recebem a versão do documento
  enviado. Conferido com GET em 17/12/2026: `/v2` com as mesmas rotas (Swagger `servers: /v2/`; `/v2/dps` também dá E2400
  ao Id com "DPS") e a produção ainda aceitando a 1.01. O ADN continua nos endereços de sempre (o `/v2` do ADN só tem a
  página de documentação). A ordem dos pacotes não mudou: a 1.02 só depois de um E1235. O cancelamento sai na versão da
  própria nota (`_versao_da_nota`: o endpoint da 1.01 recusa a chave com letras, E2406). `EMISSOR_LEIAUTE_PRODUCAO`
  (`pacote_de_partida_producao`) troca o pacote de partida da produção só para testes (instância de testes). Teste:
  `test_producao_manda_a_102_pelo_endpoint_v2`.
- **Locação na produção sempre na 1.02 (2026-12-28):** o gov.br ("Releases 1, 2 e 3 da Nota Técnica 009 são
  disponibilizadas em Ambiente de Produção", 08/12/2026) diz que os endpoints novos (`/v2`) suportam **exclusivamente**
  a 1.02 e que os de sempre continuam só com a 1.01 (NT 004 + NT 007) na transição. Os fatos geradores novos (99.02 a
  99.05) só existem na 1.02, então, na produção, a locação de imóvel (99.03) e a de bens móveis (99.04.01) saem sempre
  na 1.02, pelo `/v2`, desde 08/12/2026 20h (`INICIO_V102_PRODUCAO`, `leiaute_proprio`, `leiaute(..., c_trib_nac)`):
  na conferência, na montagem, na validação e na prévia. Antes, o pacote era um só por ambiente e processo: uma nota
  comum aceita no `v1_01` deixava o ambiente nele, e a locação era barrada na conferência ("só existe no leiaute da NT
  009") até o servidor reiniciar. A locação não muda o pacote das outras notas e, num E1235, não tenta outros pacotes
  (nenhum outro endpoint a aceita). Consulta, reenvio e cancelamento já seguem a versão do documento guardado. Na
  Produção Restrita um endpoint atende as duas versões e todos os pacotes dela são da NT 009: a locação segue o pacote
  do ambiente. Teste: `test_locacao_na_producao_vai_na_102_depois_de_nota_comum_na_101` (`sim.pacote_producao` vale
  para o endpoint da 1.01; o `/v2` confere no XSD da 1.02).
- **E0120 na homologação (2026-12-08):** o CNC da Produção Restrita muitas vezes não tem a inscrição
  municipal da empresa e recusa a DPS com `prest/IM` (E0120). Só na homologação, o worker (`_sem_im` em
  `services/emissao.py`) monta a mesma DPS (mesmo Id, número e `dhEmi`) sem o `IM` e reenvia, sem mexer nas
  configurações (a produção pode exigir a inscrição). Na produção o E0120 continua aparecendo com a dica. Teste:
  `test_homologacao_reenvia_sem_a_inscricao_municipal_no_e0120` (`sim.cnc_sem_im`).
- Se a Sefin rejeitar a assinatura da DPS, trocar `C14N` em `backend/src/emissor/nfse/signer.py` para C14N 1.0
  inclusiva e registrar aqui.
- Ambientes: o sistema alterna entre **Produção Restrita (homologação)** e **Produção** nas configurações.
