# Emissão, rotas da API da tela, eventos e verificação

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Requisitos

1. Primeira abertura → **onboarding**: upload do certificado digital + configuração dos campos padrão da nota,
   pré-preenchidos a partir de XMLs de NFS-e já emitidas pelo prestador.
2. Tela principal: **tabela de notas a emitir** (Nome do cliente, CNPJ/CPF, Valor, Descrição).
   - Edição em massa selecionando várias células, como no Excel (seleção em faixa,
     copiar/colar do Excel, alça de preenchimento, digitar e aplicar a todas selecionadas).
   - Importar e exportar a tabela.
   - A tabela **persiste** entre emissões (não precisa reimportar).
3. Data de competência = data da emissão, salvo quando a linha ou a nota avulsa informa outra (desde 2026-12-10, ver
   "Colunas opcionais"); `dhEmi` = data/hora da emissão.
4. Certificado salvo no servidor.
5. Aba de **emissões**: consultar, baixar XML e PDF, individual e em massa.
6. Frontend limpo; quando algo der errado, o usuário deve saber **exatamente** o quê
   (código e mensagem da Sefin, campo, linha da tabela, sugestão de correção).
7. **Logger detalhado** para diagnóstico (inclusive por Claude): payloads, respostas,
   tempos, IDs de correlação.

Premissas de produto:
- Hospedagem: **servidor na rede local**, acesso pelo navegador.
- Login: **sim** desde 2026-10-10 (antes era "não"): exigido pela hospedagem paga (uma instância por cliente na
  internet); ver "Autenticação".
- Endereço do tomador: **cadastro automático** de clientes (XMLs importados + BrasilAPI).
- Alternância homologação/produção obrigatória; testes manuais em homologação antes de produção.

## API e emissão (F3)

Estados da emissão: `pendente → processando → autorizada | rejeitada | erro`; `pendente → nao_enviada`
(lote cancelado/interrompido); `autorizada → cancelada | substituida` (eventos, ver "Eventos" abaixo).
Lote: `em_andamento | concluido | interrompido | cancelado`.

- `rejeitada` (Sefin recusou ou validação local) **não** interrompe o lote; `erro` de certificado (403/TLS),
  Sefin indisponível, resposta ambígua ou inválida **interrompe** (restantes ficam `nao_enviada`).
- nDPS separado por ambiente (`proximo_ndps_homologacao` / `proximo_ndps_producao`), reservado só após
  a DPS ser montada/assinada/validada; XML assinado gravado em `data/dps/` **antes** do envio.
- Ao reiniciar, lotes `em_andamento` são retomados; emissão `processando` consulta `/dps/{id}` antes de reenviar.
- **Nota recuperada só se for desta DPS** (2026-10-27): o Id da DPS é só CNPJ + município + série + número, então outro
  sistema com o mesmo CNPJ e série gera o mesmo Id para outra nota (E0014). `conferir_mesma_dps` compara `dhEmi`, tomador
  e valor da NFS-e achada em `/dps/{id}` com os da DPS enviada; se diferem, `NumeracaoEmUso`: a emissão fica `rejeitada`
  (E0014 com número/data/tomador da nota existente e a dica de trocar a série ou a próxima DPS) e o lote é interrompido.
  Até a 0.6.1 a nota alheia era adotada como emitida (visto numa instalação antiga em 27/10/2026).
- **Consulta `/dps` sem o literal "DPS" na Produção Restrita** (2026-11-28): desde 28/11/2026 ela responde 400 E2400
  ("o ID da DPS deve conter 42 números") ao Id completo e aceita só os 42 dígitos; a produção aceita o Id completo.
  `SefinClient.consultar_dps` repete sem o "DPS" quando recebe o E2400 (antes, a nota emitida com a resposta perdida ficava
  `rejeitada`). Sefin simulada: `dps_sem_prefixo`.
- **Certificado recusado no TLS 1.3** (2026-11-30): a recusa do certificado do cliente chega na primeira leitura
  (`ReadError` com `..._ALERT_HANDSHAKE_FAILURE`/`BAD_CERTIFICATE`/`UNKNOWN_CA`/`CERTIFICATE_*`), não na conexão.
  `_alerta_de_certificado` em `nfse/client.py` trata como `AUTENTICACAO` (o pedido não foi processado, então a emissão
  não fica em dúvida) com a mensagem de quem recusou (Sefin ou ADN, e o ambiente). Antes virava "a conexão caiu". Visto
  com um e-CNPJ da AC CONSULTI RFB: o ADN da Produção Restrita recusa (conferência da prefeitura e sincronização
  falham na homologação), a Sefin da Produção Restrita e o ADN de produção aceitam.
- **E0715 por revogação não conferida** (2026-12-11): a Sefin às vezes recusa a DPS com E0715 ("Certificado Digital da
  assinatura inválido") porque não conseguiu consultar a revogação do certificado (`OfflineRevocation`/
  `RevocationStatusUnknown` no complemento; visto em produção com um A1 da AC SAFEWEB por procuração, e a mesma DPS passou
  minutos depois). `SefinError.revogacao_nao_conferida`: `enviar_dps` reenvia a mesma DPS depois de 10 s e 20 s; a dica
  do E0715 explica os dois casos.
- **E2214 no ADN = LCR inacessível, não certificado recusado** (2027-01-02): desde 01/01/2027 a distribuição do ADN
  (`/contribuintes/DFe` e `/contribuintes/NFSe/{chave}/Eventos`, produção e Produção Restrita) responde 400 `REJEICAO`
  E2214 com a descrição "Certificado de Transmissão - Erro Cadeia de Certificação", mesmo com a cadeia ICP-Brasil completa
  no TLS, as LCRs de todas as ACs no ar e dentro da validade e o certificado fora delas; a Sefin e a `/parametrizacao` do
  mesmo ADN aceitam o mesmo certificado. Na tabela "Mensagens de erro" do Swagger do ADN Contribuinte, E2214 é "erro de
  acesso à LCR" (E2212 é o da cadeia): o ADN não consegue baixar a lista de revogação. Visto com A1 da AC SAFEWEB RFB v5;
  não se sabe se outras ACs são afetadas. `_lote_adn` trata como `INDISPONIVEL` (passageiro) com resumo que diz que o
  certificado não foi recusado; dicas de E2210 a E2214 em `errors.py`. Sefin simulada: `adn_sem_lcr`.
- `POST /api/emissoes/{id}/verificar`: resolve emissões com erro de comunicação consultando a Sefin.
- Validação prévia (`POST /api/tabela/validar`): erros bloqueiam; avisos (sem endereço, CNPJ não ATIVO,
  mesma nota já autorizada no mês para o mesmo cliente e valor) só alertam.
- Arquivos: `data/xml|pdf/<homologacao|producao>/AAAA/MM/AAAAMMDD_NFSe-NNNN_<PRESTADOR>-para-<TOMADOR>_R<valor>.*`.
  O PDF **não é gravado** na emissão (desde a 0.7.1): é gerado do XML a cada download, com a marca d'água da situação;
  o das notas antigas continua em `data/pdf` e é usado até a nota ser cancelada/substituída (aí é apagado).
- Recusa na homologação (`tipo` rejeicao, tpAmb 2): `as_dict()`/`Emissao.erro()` acrescentam `aviso` (`com_aviso_homologacao`
  em `nfse/errors.py`), que `MensagensSefin` mostra abaixo das mensagens. `Emissao.erro()` também troca a dica gravada pela
  atual nos códigos de `_DICAS_CODIGO` (`com_dicas_atuais`); erro do XSD local ganha dica pelo campo (`dica_xsd`).
- Erros HTTP sempre como `{"mensagem": str, "detalhes": [...]}`; 500 inclui `request_id` (mesmo do log).
  `SefinError` que chega à API vira 400 (rejeição/validação local) ou 502 (certificado, Sefin/ADN fora do ar) com
  `sefin` = `{tipo, resumo, mensagens[{codigo, descricao, complemento, dica}]}`; a tela mostra código e "Como resolver".
- **Filtros avançados e pesquisa em várias empresas** (2026-12-03; plano
  https://claude.ai/artifact/9ZpJuoMaLrQQEZqVNDUwA3): na aba Emissões, o botão "Filtros avançados" (escondido por padrão,
  com contador e um resumo removível abaixo da barra) abre o painel `components/FiltrosAvancados.tsx`: filtros por campo
  (CNPJ/CPF ou raiz do tomador, nome, número da NFS-e de/até, chave, valor mín/máx, descrição, tributação, nº da DPS) e,
  com mais de uma empresa acessível, o seletor de empresas (marcado só com a aberta; nada é lembrado). Os filtros ficam no
  endereço (`#/emissoes?empresas=1,3&valor_min=...`). Servidor: `FiltroNotas` (lista fechada, `Depends`) em
  `routes_emissoes.py`, usado pela lista, planilha e ZIP; `empresas=` passa por `empresas.pesquisadas` (403 se o usuário
  não acessa alguma), única porta que liga `todas_empresas=True` com `empresa_id IN (...)`. Nota de outra empresa:
  consulta/XML/PDF com `X-Empresa` da nota (`api.naEmpresa`, `baixar(..., empresa)`); cancelar, excluir e copiar só
  abrindo a empresa dela. ZIP com uma pasta por empresa (`<CNPJ> - <nome>/`), planilha com "Empresa" e "CNPJ da
  empresa" no fim. Índices `ix_emissao_empresa_*` criados na subida (`db._criar_indices`). A API `/api/v1` não muda.
- **Importar notas já emitidas** (2026-12-04; `services/notas_adn.py`, `components/ImportarNotasAdn.tsx`):
  botão "Importar notas" no topo da aba Emissões (administrador da empresa) lê a distribuição do **ADN de produção**
  (só leitura, mesmo `cnpjConsulta` e cuidados da busca das tributações: 1 s entre páginas, 2 min entre leituras, uma
  leitura do ADN por vez com a sincronização e a busca das tributações, nunca com lote em andamento) e grava cada NFS-e
  emitida pela empresa como emissão `autorizada` com `origem = "adn"` (XML em `data/xml`, `criado_em` = `dhEmi`; a lista
  passou a ordenar por `criado_em`). Não duplica: pula a chave já gravada e a DPS de emissão do sistema ainda em aberto
  (pendente/processando/erro). Eventos distribuídos passam pelo `registrar_evento` (cancelada/substituída), sem webhook
  para notas importadas. "Cadastrar os clientes automaticamente" (ligada por padrão): cliente novo com a nota mais
  recente, existente só nos campos vazios. Cursor próprio `notas-<CNPJ>` (a próxima continua de onde parou) e adianta
  o da sincronização quando não deixa buraco. **Desligado na hospedagem** (`EMISSOR_IMPORTAR_NOTAS`, como
  `EMISSOR_PROCURACAO`): o painel só liga quando for decidido (cada nota grava o XML no volume de 1 GB).
- Datas no SQLite: hora local sem fuso (`NaiveDatetime`; o SQLModel atual exige a anotação).
- Tabela: `PUT /api/tabela` recebe o estado completo (a grade salva após cada edição, com debounce).
- Importação de clientes por XML (`POST /api/clientes/importar-xmls`, XMLs soltos ou `.zip`): cliente novo recebe
  os dados da nota mais recente; cliente existente só tem os campos **vazios** completados; notas cujo tomador é o
  próprio prestador são ignoradas.
- **Relatório NF/RPA da Shopee** (2026-11-15, `services/tabela.py`): afiliado PJ emite uma NFS-e por marca da Comissão
  Extra desde 01/08/2026, a partir do relatório mensal da Central do Afiliado. A Shopee **não publica o leiaute**: o
  reconhecimento é por trecho (CNPJ + coluna com "comissão", sem coluna "Valor" exata), o cabeçalho é procurado nas 15
  primeiras linhas, linhas sem CNPJ (total) são puladas, linhas do mesmo CNPJ somadas e a descrição vazia vira
  `DESCRICAO_SHOPEE` (com `{competencia_anterior}`). **Conferir com um relatório real** e ajustar os trechos. E-mail e
  endereço em colunas separadas (de qualquer planilha) vão ao cadastro: cliente novo com `origem = "planilha"`,
  existente só nos campos vazios; `pendente_receita` faz a consulta automática da Receita completar quem ficou sem
  endereço (o nome da planilha prevalece).
- **Relatório de comissões da Shopee** (`AffiliateCommissionReport_*.csv`, conferido com um arquivo real em 15/11/2026,
  `_comissoes_shopee`): CSV com vírgula, BOM, uma linha por **item** de pedido, valores com ponto decimal e 5 casas,
  **sem CNPJ, e-mail nem endereço** da loja (só "Nome da loja" e "ID da loja"). Reconhecido pelas colunas "ID do
  pedido", "Nome da loja" e "Comissão do Item da Marca(R$)"; soma essa coluna por loja (a "Comissão do vendedor(R$)" é
  do pedido e se repete nos itens), arredonda só no fim, ignora itens com "Status do item do afiliado" diferente de
  Concluído e lojas sem comissão. O CNPJ é procurado pelo nome (sem acento/caixa) nas linhas da tabela, nas notas já
  emitidas e no cadastro (`_documentos_pelo_nome`); sem achar, a linha fica sem CNPJ para o usuário preencher.
  Suposição a conferir: a nota de cada loja é a parte da comissão paga por ela ("Comissão do Item da Marca").

| Rotas | |
|---|---|
| `GET /api/status` | prontidão, ambiente, certificado, avisos |
| `POST /api/certificado` | upload PFX + senha (multipart) |
| `GET /api/onboarding/padroes`, `POST /api/onboarding/xmls`, `POST /api/onboarding/concluir` | onboarding |
| `GET/PUT /api/config`, `GET /api/config/opcoes`, `POST /api/config/testar-conexao` | configurações |
| `GET/PUT /api/tabela`, `POST /api/tabela/importar?modo=`, `GET /api/tabela/exportar?formato=&colunas=`, `POST /api/tabela/validar` | tabela |
| `GET /api/clientes?q=&pagina=&por_pagina=` (sem `pagina`, a lista inteira; com ela, `{itens, total, pagina, por_pagina}`, 50 por página na tela), `GET/PUT/DELETE /api/clientes/{doc}`, `POST /api/clientes/{doc}/consultar`, `POST /api/clientes/consultar-pendentes`, `POST /api/clientes/importar-xmls` | clientes |
| `GET /api/municipios?q=` | busca IBGE |
| `GET /api/cep/{cep}` | rua, bairro e município pelo CEP (BrasilAPI, ViaCEP de reserva) |
| `GET /api/servicos?q=`, `GET /api/servicos/{codigo}`, `POST /api/config/conferir-servico` | lista nacional de serviços e consulta do serviço na prefeitura |
| `POST /api/config/regras-prefeitura` `{tributacao, c_mun_emissor?, reg_esp_trib?, forcar?}` | o que a prefeitura cadastrou para o serviço (avisos) |
| `GET/POST /api/tributacoes`, `PUT/DELETE /api/tributacoes/{id}`, `PUT /api/tributacoes/padrao` `{nome}` (escrita só admin) | tributações predefinidas e nome da padrão |
| `POST /api/tributacoes/aliquota-iss` `{tributacao_id \| null, p_aliq_iss}` (qualquer usuário, auditado) | alíquota do ISS retido pelo aviso da emissão |
| `GET/POST /api/abas`, `PUT/DELETE /api/abas/{id}`; `aba_id` em `GET/PUT /api/tabela`, importar e exportar | abas da tabela |
| `POST /api/avulsa/validar`, `POST /api/avulsa`, `GET /api/avulsa/historico?documento=`, `GET /api/emissoes/{id}/copia` | nota avulsa (histórico e cópia de nota emitida) |
| `POST /api/avulsa/previa` (corpo da nota avulsa + `aliquota_iss?`), `POST /api/tributacoes/previa` `{dados, valor, aliquota_iss?}` | prévia da nota em PDF (DANFSe marcado PRÉVIA), sem enviar à Sefin; ver `tributacao.md` |
| `POST /api/lotes`, `GET /api/lotes`, `GET /api/lotes/{id}`, `POST /api/lotes/{id}/cancelar` | emissão em lote |
| `GET /api/emissoes/relatorio?formato=xlsx\|csv` (mesmos filtros da lista), `POST /api/emissoes/relatorio` `{ids, formato}` | planilha das notas filtradas ou das marcadas |
| `GET /api/emissoes?status&ambiente&de&ate&q&lote_id&pagina` (+ filtros avançados e `empresas=1,3`, ver "Filtros avançados"), `GET /api/emissoes/{id}`, `.../xml`, `.../pdf`, `POST /api/emissoes/zip` (ids), `GET /api/emissoes/zip?conteudo=` (todas as do filtro, até 20.000), `POST /api/emissoes/{id}/verificar`, `POST /api/emissoes/excluir` (ids; só notas não emitidas) | emissões |
| `POST /api/emissoes/{id}/cancelar` `{c_motivo, x_motivo}`, `POST /api/emissoes/{id}/situacao`, `GET /api/emissoes/{id}/eventos/{evento_id}/xml` | cancelamento e eventos |
| `GET /api/sincronizacao`, `POST /api/sincronizacao?forcar=` | situação das notas pelo ADN (segundo plano) |
| `GET/POST /api/importacao-adn` `{modo: completa\|novas, cnpj?}`, `POST /api/importacao-adn/parar`, `POST /api/importacao-adn/aplicar` `{grupos, padrao, clientes, linhas}` (admin da empresa) | tributações e clientes das notas já emitidas, lidas no ADN de produção |
| `GET/POST /api/notas-adn` `{cadastrar_clientes}`, `POST /api/notas-adn/parar` (admin da empresa; `permitida` no GET) | notas já emitidas, trazidas do ADN de produção para a aba Emissões |
| `POST /api/logs/cliente`, `GET /api/diagnostico` | logs do frontend e ZIP de diagnóstico |
| `GET /api/assinatura`, `POST /api/assinatura/confirmar\|recusar` (hospedagem: aceite no fim do teste) | assinatura |
| `GET /api/atualizacoes`, `PUT /api/atualizacoes/automatica`, `POST /api/atualizacoes/aplicar` (admin, só `iniciar.bat`) | versão e atualizações |
| `GET /api/integracoes`, `POST /api/integracoes/tokens`, `DELETE /api/integracoes/tokens/{id}` (revoga; `?excluir=true` tira da lista), `POST /api/integracoes/webhooks`, `PUT/DELETE /api/integracoes/webhooks/{id}`, `POST .../webhooks/{id}/testar`, `GET .../webhooks/{id}/entregas`, `POST /api/integracoes/entregas/{id}/reenviar` (admin da empresa) | tokens da API e webhooks |
| `GET /api/integracoes` também lista `conectores`; `POST /api/integracoes/conectores`, `PUT/DELETE .../conectores/{id}`, `POST .../conectores/{id}/token`, `GET .../conectores/{id}/eventos`, `POST /api/integracoes/eventos-entrada/{id}/reprocessar` (admin da empresa); `POST /api/v1/entrada/asaas/{caminho}` (token do conector), `POST /api/v1/entrada/stripe/{caminho}` (`Stripe-Signature`) | conectores do Asaas e da Stripe |
| `/api/v1/*` (token, ver "API de integração e webhooks"), `/api/v1/docs` e `/api/v1/openapi.json` (abertos) | API de integração |
| `GET /api/saude` (sem login), `GET /api/auth/sessao`, `POST /api/auth/entrar\|sair\|esqueci\|primeiro-acesso\|convite\|convite/ver` | acesso |
| `PUT /api/auth/preferencias` (aviso do 2FA dispensado, ordem das colunas) | preferências do usuário |
| `GET /api/auth/conta`, `POST /api/auth/senha`, `POST /api/auth/2fa/iniciar\|ativar\|desativar` | conta do usuário |
| `GET/POST /api/usuarios`, `PUT/DELETE /api/usuarios/{id}` (excluir só desativado), `POST /api/usuarios/{id}/redefinir`, `GET /api/auditoria` | administrador |
| `GET/POST /api/empresas`, `PUT /api/empresas/{id}`, `POST /api/empresas/{id}/usar-certificado\|desativar\|reativar\|conferir-procuracao`, `GET/POST /api/certificados`, `DELETE /api/certificados/{id}`, `GET/PUT /api/instancia/clientes`, `PUT /api/usuarios/{id}/empresas` | várias empresas (ver a seção) |

## Eventos: cancelamento e situação pelo ADN (F6, 2026-10-09)

Pesquisa (OpenAPI oficiais da Sefin e do ADN Contribuinte e regras do Anexo II, via open-nfse; XSD 1.01 local):
- **Cancelamento = evento 101101**, enviado pelo emitente para `POST {sefin}/nfse/{chave}/eventos` com
  `{"pedidoRegistroEventoXmlGZipB64": base64(gzip(pedRegEvento assinado))}` → 201 `{eventoXmlGZipB64, ...}`
  (o `<evento>` processado, assinado pela Sefin). Rejeição: 400 com `erro` **em lista** (o Swagger diz objeto).
- `pedRegEvento versao="1.01"`: `infPedReg Id="PRE"+chave(50)+tipo(6)` (59 caracteres, **sem** `nPedRegEvento` — o
  formato antigo de 62 caracteres é rejeitado com E1235), `tpAmb`, `verAplic`, `dhEvento` (com fuso, não posterior ao
  recebimento — E1843), `CNPJAutor` (= CNPJ do certificado — E0812), `chNFSe`, `e101101{xDesc "Cancelamento de
  NFS-e", cMotivo 1|2|9, xMotivo 15–255}`. Assinatura igual à da DPS (referência ao `Id` do `infPedReg`).
- Sem número de pedido: a Sefin deduplica por (chave, tipo). Em timeout/5xx ou E0840/E1805/E0802, consulta-se
  `GET {sefin}/nfse/{chave}/eventos/101101/1` antes de reenviar o **mesmo** pedido (como na emissão).
- Cancelamento e substituição são **terminais** (nenhum evento depois). 105102 (substituição) é gerado pelo sistema
  nacional ao receber uma DPS com `subst` — o contribuinte não o envia. Prazo/valor para cancelar são parametrizados
  pelo município (E0822/E0823/E0824/E0827) → dicas em `errors.py` apontam a análise fiscal no portal.
- A NFS-e não muda: `cStat` continua 100. O DANFSe indica a situação só pela marca d'água (NT 008, 2.5.1/2.5.2).
- **ADN Contribuinte** (`{adn}/contribuintes`, mesmo mTLS): `GET /DFe/{NSU}?lote=true` (até 50 documentos após o NSU:
  NFS-e e eventos em que o CNPJ aparece) e `GET /NFSe/{chave}/Eventos`. Respostas em PascalCase
  (`StatusProcessamento`, `LoteDFe[{NSU, ChaveAcesso, TipoDocumento, TipoEvento, ArquivoXml}]`); 404 **com corpo**
  = nada encontrado, 400 com corpo = rejeição; sem `StatusProcessamento` → resposta não veio do serviço.
  **`cnpjConsulta` obrigatório desde 03/11/2026** (0.11.1): sem ele o ADN responde 400 `REJEICAO` com `Erros` vazio e
  `TipoConsulta: InscricaoCertificado` (visto numa instalação própria); com o CNPJ do prestador a consulta é `CnpjBase`
  e funciona. Outra raiz sem procuração → E2245.
  Sem limite de consulta documentado (na NF-e, consultar de novo em < 1 h após chegar ao fim gera "consumo indevido").

Implementação (`nfse/eventos.py`, `services/eventos.py`, tabelas `evento_nfse` e `sincronizacao_adn`):
- Cancelar: no ambiente em que a nota foi emitida, só `autorizada`; evento gravado ao lado do XML da nota
  (`..._evento-101101-001.xml`), status `cancelada`, PDF refeito com CANCELADA. E0840 → consulta os eventos no ADN e,
  se a nota já estava cancelada/substituída, atualiza e avisa.
- Efeito dos eventos: 101101/105104/305101 → `cancelada`; 105102 → `substituida`; os demais (manifestação do
  tomador, bloqueio...) só entram no histórico. Evento de chave que não é do sistema é ignorado.
- Sincronização (`Sincronizador`): cursor NSU por `ambiente:CNPJ`; pausa de 1 s entre páginas; para quando vem
  menos de 50 documentos ou nada novo. Disparada ao abrir a aba Emissões, **no máximo 1×/hora** (forçada pelo botão
  "Atualizar agora": intervalo mínimo de 2 min); thread em segundo plano. O log da troca guarda a resposta sem os XMLs
  embutidos (vão para `data/xml`). "Atualizar situação" na nota usa `GET /NFSe/{chave}/Eventos`.
- ZIP de XMLs inclui os eventos; notas canceladas/substituídas continuam baixáveis e saem do total autorizado.
- Frontend: `components/CancelarNotas.tsx` (uma ou várias notas, uma por vez; para na primeira falha que não seja
  rejeição; produção exige digitar CANCELAR). Diálogos e gaveta são `<dialog>` modais: o aberto por último fica por
  cima (o de cancelamento abre a partir da gaveta). Horários da sincronização vão com fuso (`-03:00`): "há X min" no navegador.

## Verificação (F5, 2026-09-23)

Feito no Firefox (instância isolada) com certificado ICP-Brasil **falso** e XMLs reais de exemplo (fora do git):
- Onboarding completo: padrões e clientes importados dos XMLs, tabela montada.
- Grade: edição em massa (faixa → digitar → Enter), colar do Excel pelo clipboard real (TSV com aspas e
  quebra de linha, criando linhas), exclusão de linhas, CNPJ inválido em vermelho, consulta automática BrasilAPI.
- Validação prévia bloqueando linha com CNPJ inválido.
- **Sefin real (produção restrita)** com certificado falso: HTTP 403 (página IIS) → lote interrompido na 1ª nota,
  demais `nao_enviada`, mensagem clara com dica; "Testar conexão" mostra o mesmo diagnóstico.
- **Sefin simulada** (script de teste fora do repo que monta a NFS-e a partir da DPS enviada): notas autorizadas +
  1 rejeitada (E0312) no mesmo lote; aba Emissões, XML/PDF individuais, ZIP em massa e DANFSe conferidos.
- Layout conferido em 1440 px e 390 px.

Roteiro de teste em homologação (para quem instala):
1. `iniciar.bat` (ou `docker compose up -d`) no servidor; abrir `http://<servidor>:8000`.
2. Onboarding com o certificado real e XMLs de notas já emitidas; manter **Homologação**, série 1, próxima DPS 1.
3. Configurações → "Testar conexão" (deve dizer que a conexão e o certificado foram aceitos).
4. Emitir 1 ou 2 linhas; conferir PDF/XML na aba Emissões.
5. Se algo falhar: Configurações → "Baixar arquivo de diagnóstico" (tem as trocas com a Sefin, sem segredos).

Pendências conhecidas:
- Cancelamento e sincronização pelo ADN não testados contra a Sefin/ADN reais (ver `historico-leiaute-sefin.md`).
- Substituição de NFS-e (DPS com `infDPS/subst`) e solicitação de análise fiscal (101103) — não implementadas;
  feitas no portal, aparecem aqui pela sincronização.
- Grupo IBS/CBS enviado só no caso simples (ver "Tributações, abas e nota avulsa"); validar em Produção Restrita
  e conferir o `cClassTrib` certo para optantes do Simples com a contabilidade.
- Leiaute da NT 009 e versão 1.02: ver `historico-leiaute-sefin.md` (a Sefin troca de pacote sem aviso).
- Frontend sem testes automatizados além do job `acesso` (formulários de login no Chromium); backend com pytest.
