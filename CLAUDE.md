# Emissor em Planilha — Emissão de NFS-e Nacional em massa

Sistema web para emitir NFS-e do **Padrão Nacional** (Sefin Nacional) em lote a partir de uma planilha, usando o
certificado digital A1 do prestador guardado no servidor. Público-alvo: quem emite muitas notas de serviço
recorrentes (escritórios de contabilidade, consultorias, prestadores com carteira fixa de clientes).

> Este arquivo é a fonte da verdade das decisões de arquitetura. Toda decisão nova ou
> alterada deve ser registrada aqui (seção "Registro de decisões").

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
  (`pacote_de_partida_producao`) troca o pacote de partida da produção só para testes (instância `teste`). Teste:
  `test_producao_manda_a_102_pelo_endpoint_v2`.
- **E0120 na homologação (2026-12-08, pedido do Iuri):** o CNC da Produção Restrita muitas vezes não tem a inscrição
  municipal da empresa e recusa a DPS com `prest/IM` (E0120). Só na homologação, o worker (`_sem_im` em
  `services/emissao.py`) monta a mesma DPS (mesmo Id, número e `dhEmi`) sem o `IM` e reenvia, sem mexer nas
  configurações (a produção pode exigir a inscrição). Na produção o E0120 continua aparecendo com a dica. Teste:
  `test_homologacao_reenvia_sem_a_inscricao_municipal_no_e0120` (`sim.cnc_sem_im`).
- Se a Sefin rejeitar a assinatura da DPS, trocar `C14N` em `backend/src/emissor/nfse/signer.py` para C14N 1.0
  inclusiva e registrar aqui.
- Ambientes: o sistema alterna entre **Produção Restrita (homologação)** e **Produção** nas configurações.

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

## Pesquisa de bibliotecas (2026-09-23)

| Biblioteca | O que faz | Veredito |
|---|---|---|
| **PyNFe** (TadaSoftware, LGPL) | NF-e/NFC-e; NFS-e só ABRASF (Ginfes/Betha) via SOAP | **Não suporta NFS-e Nacional.** Descartada. |
| **nfelib** (Akretion, MIT, 2.5.2 mar/2026) | Bindings xsdata para ler/gerar XML | NFS-e só **v1.00** (sem v1.01), sem cliente HTTP, sem DANFSe. Descartada como dependência. |
| **pynfse-nacional** (roberto-mello, 0.9.5 jul/2026) | Cliente completo (DPS, assinatura signxml, mTLS, consulta, cancelamento, PDF) | O mais maduro, porém **AGPL-3.0** e o PDF local **não segue a NT 008** (ainda "DANFSe v1.0"). Usado apenas como **referência** de comportamento (não copiar código — licença). |
| **brans-nfe** (MIT, 0.2.0 alpha jun/2026) | Cliente sobre nfelib | DPS 1.00 + RSA-SHA1, 1 contribuidor. Imaturo. |
| **nfse_sefin** (claudio-mas) | Diagnóstico | Ainda não emite. O `DESIGN.md` dele tem boas anotações de contrato da API. |
| **open-nfse** (fm-s, TypeScript, MIT) | Cliente com eventos e distribuição por NSU | Traz os **OpenAPI oficiais** (Sefin, ADN Contribuinte) e as regras do Anexo II de eventos extraídas em `specs/ruleset/`. Usado como **referência** na F6 (pesquisa de 2026-10-09). |

**Conclusão:** não existe lib Python madura + licença permissiva + DPS 1.01 + DANFSe NT 008.
Implementamos um **módulo fiscal próprio e enxuto** sobre bibliotecas de base confiáveis:

- `lxml` — montar XML da DPS e validar contra os **XSD oficiais v1.01** (gov.br/nfse).
- `signxml` — XMLDSig enveloped (puro Python, funciona no Windows sem xmlsec).
- `cryptography` — ler o PFX (A1), extrair CNPJ/validade, criptografar em repouso.
- `httpx` — cliente HTTP com **mTLS** (certificado do cliente).
- `reportlab` — DANFSe conforme **NT 008/2026 v1.02** (posições em cm da própria NT; QR Code vetorial).

### Fatos técnicos confirmados

- **DANFSe oficial por API foi suspenso em 03/08/2026** (NT 008 v1.02, item 1). O sistema
  **deve gerar o DANFSe localmente**. Especificação salva em `docs/NT-008-2026-DANFSe-v1.02.pdf`.
  Pontos-chave da NT 008:
  - A4 retrato, página única, margens 0,15–0,20 cm, linhas 0,5 pt, borda 1 pt.
  - Cabeçalho: logo NFS-e (esquerda), "DANFSe v2.0" + "Documento Auxiliar da NFS-e"
    (centro, Arial 9 negrito), município/ambiente gerador/tipo de ambiente (direita).
  - Homologação (`tpAmb=2`): "NFS-e SEM VALIDADE JURÍDICA" em vermelho no cabeçalho.
  - QR Code ≥ 1,52 cm em X 17,48 / Y 1,67 cm → `https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=<chave>`.
  - Fontes: Arial (rótulos) e Microsoft Sans Serif (conteúdo); blocos 7 pt, rótulos 6 pt.
  - Sombreamento cinza 5% no cabeçalho, títulos de bloco, "Emitente da NFS-e" e "Valor Líquido + IBS/CBS".
  - Blocos vazios: frases padrão ("TOMADOR/ADQUIRENTE DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e" etc.).
  - Campos sem informação → traço "-". Texto longo → reticências.
  - Informações complementares obrigatórias: "Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012 ...".
  - Canceladas: marca d'água diagonal "CANCELADA" (Arial ≥ 50 pt, cinza K35).
- **Endpoints Sefin Nacional** (REST + mTLS, certificado ICP-Brasil A1):
  - Produção: `https://sefin.nfse.gov.br/SefinNacional` · ADN `https://adn.nfse.gov.br`
  - Produção restrita: `https://sefin.producaorestrita.nfse.gov.br/SefinNacional` · ADN `https://adn.producaorestrita.nfse.gov.br`
  - `POST /nfse` body `{"dpsXmlGZipB64": base64(gzip(xml_assinado))}` → `chaveAcesso`, `nfseXmlGZipB64`, `alertas`, `idDps`...
  - `GET /nfse/{chave}`, `GET|HEAD /dps/{idDps}`, `POST /nfse/{chave}/eventos` (cancelamento e101101).
  - Erros vêm em formatos variados (`erro`, `erros`, lista, `codigo`/`mensagem`) → normalizar.
- **Série da DPS por canal** (rejeição E0010 se fora da faixa):
  00001–49999 aplicativo próprio/API · 50000–69999 emissor móvel · **70000–79999 Emissor Web** ·
  80000–89999 transcrição manual.
  → Este sistema usa série da faixa de **API** (padrão `1`), com numeração `nDPS` própria.
- **Assinatura da DPS:** RSA-SHA256, digest SHA-256, enveloped, referência ao `Id` de `infDPS`,
  sem prefixo de namespace (`E1228` rejeita prefixos), UTF-8 (`E1229`). Canonicalização:
  exc-c14n (mesma usada pela Sefin nos XMLs de retorno e pela lib mais madura).
  Se a homologação rejeitar, testar C14N 1.0 inclusiva (configurável no código).
- **Id da DPS:** `"DPS" + cMun(7) + tpInsc(1: 1=CPF, 2=CNPJ) + inscrição(14, zeros à esq.) + série(5) + nDPS(15)`.
  Ex.: `DPS 4205407 2 11444777000161 00001 000000000000042` (sem os espaços).
- **Reforma tributária (IBS/CBS):** para optantes do Simples Nacional o grupo IBSCBS passa a ser
  obrigatório em **jan/2027**, e a ausência não rejeita até 31/12/2026 (Ato Conjunto RFB/CGIBS 4/2026; orientação
  CGNFS-e de 07/08/2026: destaque escalonado 01/10/2026, 01/12/2026 e 01/01/2027).
  → Desde 2026-10-11 o grupo é **opcional por tributação** (`ConfigFiscal.ibscbs`, desligado por padrão; o onboarding
  liga se a nota mais recente o tiver). Ver "Tributações, abas e nota avulsa".

### Achados da F1 (2026-09-23)

- **XSD oficial v1.01 (pacote 20260209) tem defeito em `TSSerieDPS`**: padrão `^0{0,4}\d{1,5}$`; em regex XSD
  `^`/`$` são literais, então **nenhuma** série valida (nem as notas reais do Emissor Web). Corrigido pela Sefin no
  pacote `esquemas-nfse-rtc-v1-01-20260727` (ver abaixo).
- **XSD local = pacote `esquemas-nfse-rtc-v1-01-20260727`** (página "Produção Restrita" do gov.br; o CNPJ alfanumérico
  entrou em produção em 10/08/2026, página "Atualizações e Implantações"), conferido no gov.br em 2026-10-11:
  `TSCNPJ` `[0-9A-Z]{14}`, Ids e chaves alfanuméricos, `TSSerieDPS` `[0-9]{1,4}|[0-8][0-9]{4}`, descrições não podem
  ser só espaços. Único patch local: `TSChaveNFSe` (o oficial põe as letras nas posições 7-20; o CNPJ fica em 10-23),
  ver `LEIAME.txt`. A estrutura do grupo `IBSCBS` não mudou em relação ao pacote 20260209.
- O grupo `IBSCBS` já existe (opcional) no XSD 1.01 → a F6 não exige troca de leiaute.
- CNPJ alfanumérico (tomador e prestador) liberado na emissão e no cancelamento desde 2026-10-11 (antes era bloqueado
  porque o XSD 20260209 só aceitava `[0-9]{14}`).
- `TSString` (logradouro, bairro, número...) só aceita Latin-1 sem espaço nas pontas e sem quebra de linha →
  `limpar_texto()` normaliza aspas/travessões tipográficos e remove emoji. `xDescServ` aceita quebras de linha.
- **signxml**: com namespace padrão (sem prefixo `ds:`), o elemento `<Signature>` fica sem namespace na árvore
  em memória; `assinar()` reserializa para corrigir. Verificado que o signxml valida as assinaturas da Sefin
  em NFS-e reais (interoperabilidade de C14N/RSA-SHA256 confirmada).
- Assinatura da DPS: exc-c14n **sem** comentários (a Sefin assina a NFS-e com `#WithComments`; ambos válidos).

### Módulo fiscal (`backend/src/emissor/nfse/`)

| Arquivo | Responsabilidade |
|---|---|
| `constants.py` | `Ambiente` (tpAmb + URLs Sefin/ADN), namespaces, faixa de série |
| `models.py` | `ConfigFiscal`, `Tomador`, `Endereco`, `DpsInput`; `limpar_texto`, `formatar_decimal` |
| `documentos.py` | validação CPF/CNPJ (inclusive alfanumérico) e máscara |
| `certificate.py` | PFX → chave/cert, info (titular, CNPJ via OID 2.16.76.1.3.3), `ssl_context()` p/ mTLS |
| `dps_builder.py` | `build_dps`, `id_dps` (ordem do XSD, igual às notas do Emissor Web) |
| `signer.py` | `assinar` / `verificar` (signxml) |
| `xsd.py` | `validar_dps` / `validar_nfse` / `validar_pedido_evento` / `validar_evento` (leiaute pelo `tpAmb` do documento) |
| `client.py` | `SefinClient`: `emitir`, `consultar_dps`, `consultar_nfse`, `registrar_evento`, `consultar_evento`; ADN: `distribuicao_dfe`, `eventos_nfse`, `aliquota_municipal` (parametrização); log de cada troca em `data/logs/sefin/` |
| `eventos.py` | pedido de cancelamento (`preparar_cancelamento`, `enviar_cancelamento` com a mesma lógica anti-duplicidade da emissão), `EventoDoc` (leitura de `<evento>`), tipos de evento e efeito na situação |
| `errors.py` | `SefinError` (`tipo`: validacao_local/rejeicao/autenticacao/indisponivel/ambiguo), mensagens + dicas |
| `emissao.py` | `preparar_dps` + `enviar_dps`: retentativa com a **mesma** DPS, verificação `/dps/{id}` antes de reenviar |
| `xml_reader.py` | `NFSeDoc`, `extrair_padroes` (nota mais recente), `extrair_tomador` |
| `codes.py` | descrições dos códigos (tpEmit, opSimpNac, tribISSQN...), tabela IBGE de municípios e lista nacional de serviços (`servico`, `buscar_servicos`, classificações do IBS/CBS) |
| `diagnostico.py` | CLI de teste de certificado/mTLS |
| `../security.py` | Fernet para PFX/senha em repouso |

### DANFSe (`backend/src/emissor/nfse/danfse/`) — decisões da F2

- `render.py` desenha com ReportLab Canvas usando as coordenadas (cm) da tabela 2.4.5 da NT e a
  disposição do Anexo I (quando os dois divergem, vale o Anexo I — ex.: "Regime de Apuração pelo SN"
  na coluna 2). `gerar_danfse(xml, cancelada=, substituida=)` → bytes do PDF.
- Fontes: Arial/Microsoft Sans Serif **do sistema operacional** (não redistribuídas); fallback
  Liberation Sans/Arimo e, por último, Helvetica, com aviso no log (`fonts.py`, `EMISSOR_FONT_DIR`).
- Logo oficial NFS-e em `assets/` (baixada de gov.br), decodificada e comprimida uma vez por processo (`_logo`) e
  copiada em cada DANFSe. QR Code vetorial (`qrencoder` do ReportLab, um caminho só); decodificação conferida com
  OpenCV. Com isso e as imagens sem ASCII85, um DANFSe sai em ~1/4 do tempo de antes (0,09 → 0,02 s aqui).
- Prestador: dados cadastrais vêm de `infNFSe/emit` (a DPS só tem CNPJ/contato).
- Destinatário: sem grupo IBSCBS → "DESTINATÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e"; com
  `indDest=0` → "O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE" (não se afirma nada fora do XML).
- Linhas "**" suprimidas quando vazias; linha PIS/COFINS só para competência ≤ 2026 (nota 6).
  O espaço liberado vai para "Descrição do Serviço". Canhoto (opcional) não é impresso.
- Totais aproximados: com `pTotTribSN` imprime "Federais: -; Estaduais: -; Municipais: -; Simples Nacional: X,XX%".
- Marca d'água (CANCELADA/SUBSTITUÍDA) desenhada antes do conteúdo para não cobrir o texto.
- Tabela IBGE de municípios em `backend/src/emissor/data/municipios_ibge.csv` (API IBGE, 5.571 municípios),
  usada no DANFSe e na busca de municípios do cadastro (`codes.py`). **Versionada** — o `.gitignore` ignora só
  `/data/` da raiz.

### API e emissão (F3)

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
- **Filtros avançados e pesquisa em várias empresas** (2026-12-03, pedido do Iuri; plano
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
- **Importar notas já emitidas** (2026-12-04, pedido do Iuri; `services/notas_adn.py`, `components/ImportarNotasAdn.tsx`):
  botão "Importar notas" no topo da aba Emissões (administrador da empresa) lê a distribuição do **ADN de produção**
  (só leitura, mesmo `cnpjConsulta` e cuidados da busca das tributações: 1 s entre páginas, 2 min entre leituras, uma
  leitura do ADN por vez com a sincronização e a busca das tributações, nunca com lote em andamento) e grava cada NFS-e
  emitida pela empresa como emissão `autorizada` com `origem = "adn"` (XML em `data/xml`, `criado_em` = `dhEmi`; a lista
  passou a ordenar por `criado_em`). Não duplica: pula a chave já gravada e a DPS de emissão do sistema ainda em aberto
  (pendente/processando/erro). Eventos distribuídos passam pelo `registrar_evento` (cancelada/substituída), sem webhook
  para notas importadas. "Cadastrar os clientes automaticamente" (ligada por padrão): cliente novo com a nota mais
  recente, existente só nos campos vazios. Cursor próprio `notas-<CNPJ>` (a próxima continua de onde parou) e adianta
  o da sincronização quando não deixa buraco. **Desligado na hospedagem** (`EMISSOR_IMPORTAR_NOTAS`, como
  `EMISSOR_PROCURACAO`): o painel só liga quando o Iuri pedir (cada nota grava o XML no volume de 1 GB).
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

### Frontend (F4)

- **Stack:** Vite 6 + React 18 (a Glide Data Grid 6 exige React ≤ 18) + TypeScript + TanStack Query. Node 20.11+
  (Vite 7 exigiria 20.19+). Fontes self-hosted via `@fontsource-variable` (funciona sem internet).
- **Identidade visual:** logo própria em `frontend/public/logo.svg` (três folhas em lote em tons do azul, grade de
  planilha vazada e canto dobrado; desde 2026-11-22, variações em `/mnt/project-files/assets-design/higgsfield/logo/A-lote/`), cores azul `#0098D7`, preto `#020202`, fundo `#F9FDFE`; Archivo (largura expandida nos títulos) +
  Martian Mono para CNPJ, valores, números e chaves. Assinaturas: faixa de ambiente no topo (hachurada =
  homologação, preta = produção) e "fita" de progresso do lote (um segmento por nota). Produção exige digitar
  EMITIR para confirmar; botão de emitir fica preto em produção.
- **Arquivos:** `src/api.ts` (cliente + tipos + `ApiError` com `requestId`), `src/format.ts` (CNPJ/CPF, moeda,
  TSV), `src/ui.tsx` (toasts, diálogo, gaveta, `ErroCaixa`, `MensagensSefin`), `src/pages/*`
  (Onboarding, Emitir, EmissaoFluxo, Emissoes, Clientes, Configuracoes), `src/components/*`
  (FiscalForm, EditorNomeCliente, ImportarClientesXml).
- **Grade (Glide Data Grid) — armadilhas encontradas nos testes:**
  - Exige `<div id="portal">` no `index.html`, senão o editor de célula não abre.
  - Com `onCellsEdited` presente, a grade **não chama** `onCellEdited`; a edição em massa (digitar com faixa
    selecionada aplica a todas as células) está em `onCellsEdited` (edição única dentro de faixa > 1 célula).
  - A colagem nativa usa `navigator.clipboard.read()`, que só existe em HTTPS/localhost → **quebraria na rede
    local via HTTP**. Colagem própria: `keybindings={{paste:false}}` + listener de `paste` lendo `e.clipboardData`
    (`parseTSV` trata aspas/quebras do Excel). Colar além da última linha cria linhas.
    Bloco menor que a faixa selecionada é repetido nela quando a altura/largura da faixa é múltipla da do bloco
    (`repetirNaFaixa` em `format.ts`; uma linha copiada em 12 linhas selecionadas preenche as 12, como no Excel).
  - Canvas: fontes precisam carregar antes do desenho (`document.fonts.ready` → remonta a grade).
- **Enter vai para a direita** (2026-12-02, pedido do Iuri): depois de digitar numa célula, Enter leva à célula da direita
  (na última coluna, à primeira da linha de baixo), como o Tab. A grade move para baixo sozinha; `aoTerminarEdicao`
  (`onFinishedEditing`) troca a seleção no mesmo ciclo. Com faixa selecionada (preencher várias) fica o padrão.
- **Gerenciadores de senhas** (2026-12-11, issue #134: o Enpass não preenchia o login): todo campo das telas de acesso tem
  `id` e `name` além do `autocomplete` (`username`, `current-password`, `new-password`, `one-time-code`); trocar a senha
  e ligar/desligar o 2FA levam o e-mail num campo `username` escondido no mesmo `<form>`; no passo do código do 2FA o
  e-mail e a senha ficam `readOnly` (não `disabled`). Senhas que não são de login (certificado, chaves do Asaas/Stripe)
  usam `SEM_GERENCIADOR_DE_SENHAS` (`ui.tsx`). O job `acesso` do CI roda `frontend/scripts/formularios-de-acesso.mjs`:
  sobe o sistema vazio e confere cada tela no Chromium **completo** (`channel: "chromium"`; o headless-shell não gera os
  avisos de formulário do Chrome, `Audits.issueAdded`). Campo novo numa tela de acesso → `id`/`name` e uma linha no script.
- **Barra da tabela** (2026-12-12, pedido do Iuri; plano https://claude.ai/artifact/WxgbxUNohxX9U1fG3QZoEV, proposta A):
  `components/BarraFerramentas.tsx` (`role="toolbar"` com `focusgroup` e reserva de setas em script, grupos com fio,
  botão desativado com `aria-disabled`, menus em popover) e ícones da Lucide copiados em `components/Icones.tsx` (ISC,
  sem pacote; ícone novo = copiar o SVG de lucide-static para lá). Excluir é só ícone até haver linha marcada; Exportar
  é um menu (Excel, CSV, modelo em branco); em ≤ 900 px importar/exportar/colunas/variáveis vão para o menu ⋮.
  A demonstração da página inicial do site (repositório da hospedagem) ainda mostra a barra antiga.
- **Desfazer/refazer** (2026-11-02): Ctrl+Z / Ctrl+Y (ou Ctrl+Shift+Z) com o foco na grade, e botões na barra.
  Cada `alterar(fn, rotulo)` guarda a tabela inteira de antes (até 100 passos, por aba; trocar de aba limpa); desfazer
  envia esse estado no `PUT /api/tabela` como qualquer edição. Nome vindo da Receita (`rotulo` null) não entra no
  histórico. Linha excluída que volta: o servidor recria com o **mesmo id** se ninguém o usa e religa
  `ultima_emissao_id` só se a emissão tem `linha_id` igual. Importar planilha também pode ser desfeito.
- **Contas e largura das colunas** (2026-12-01, pedido do Iuri): célula de valor (e as de valor do imóvel) aceita
  `=300+23+52` como no Excel: `avaliarConta` em `format.ts` (analisador próprio, nunca `eval`; + - * / e parênteses,
  vírgula decimal, "1.000" = mil, `x`/`×` multiplicam) e guarda o resultado em `valor`; desde 2026-12-03 a conta
  digitada fica em `linha_tabela.valor_conta` e volta ao editar a célula (pedido do Iuri; só na coluna Valor); conta inválida fica como texto em
  vermelho. `parseValor` entende o "=", então a nota avulsa também aceita. As colunas passaram a ter largura ajustável
  (`onColumnResize`), com a alça ↔ desenhada na borda direita de cada título (`desenharTitulo`, acende com o mouse);
  larguras por usuário em `preferencias.larguras_colunas_tabela` (70–900 px; "Voltar as colunas ao original" limpa).
- Tabela salva sozinha (debounce 500 ms, fila sequencial de PUTs); CNPJs novos são consultados automaticamente
  (uma vez por sessão) e preenchem o nome só se estiver vazio — **o nome da tabela prevalece** sobre o da Receita.
- `index.html` servido com `Cache-Control: no-cache` (atualizações chegam aos navegadores; `/assets` tem hash).
  Aba aberta antes de uma atualização pede o arquivo antigo da tela de emissão (carregada à parte), que sumiu
  ("Failed to fetch dynamically imported module", Antares 26/11/2026): `versaoNova.tsx` recarrega a página uma vez
  (no máximo 1 por minuto, `sessionStorage`), também no `vite:preloadError`; se não der, `LimiteFalhaDeModulo` mostra
  um aviso com "Recarregar a página" em vez da página em branco.
- **Guias do Chrome (Modern Web Guidance, 2026-11-15):** em tela nova ou alterada, ler os guias do tema em
  `github.com/GoogleChrome/modern-web-guidance-src` (`guides/`; clonar numa pasta temporária, nada vai para o repo).
  Aplicado: `Dialogo`/`Gaveta` são `<dialog>` nativos com `showModal()` (camada superior, página inerte, Esc e voltar
  fecham, `closedby="any"` + reserva para clique fora; fechar pelo navegador chama `fechar`, e o diálogo reabre se o
  componente continuar montado; foco inicial = `[data-autofocus]` ou o primeiro campo do corpo, porque o `autoFocus`
  do React acontece com o diálogo ainda fechado); avisos (toasts) num `popover="manual"` aberto só enquanto há aviso (com
  qualquer popover aberto o Enpass some dos campos de login, issue #134) e que volta para o topo a cada diálogo aberto
  (`EVENTO_CAMADA`) e anunciados por `ariaNotify`; menus do topo (atualizações e crachá da empresa)
  com `popover="auto"` + `popovertarget` (`usePopover`), presos ao botão por anchor positioning ou pelas variáveis
  `--ancora-*` onde ele não existe; erro de campo só com `:user-invalid`, e `aria-invalid` acompanhando
  (`instalarValidacaoAcessivel`; campos com aria-invalid próprio levam `data-aria-invalid-proprio`); `ehEnter` ignora o
  Enter de composição de IME; fontes em `rem` + `<meta name="text-scale">`; `color-scheme`, `accent-color`,
  `font-size-adjust: from-font`, `text-wrap`; tela de emissão (grade) carregada à parte, depois do login.
- **Cabeçalho em janela estreita** (2026-11-24, `useCabecalhoCompacto` em `App.tsx`): sem largura fixa, o script mede se
  o topo cabe e encolhe em etapas (`data-compacto`): sem prestador/certificado → seções só com ícone (nome numa dica ao
  passar o mouse/foco; leitor de tela lê o nome escondido) → sem o nome do sistema e "Assinatura" vira ícone → iniciais
  do usuário. Mede de novo no `resize` da janela (não `ResizeObserver`: mudar a etapa muda a altura e daria "loop"
  no log), em mudanças do conteúdo e quando as fontes carregam. No celular (≤ 900 px) vale para a linha das seções.
- **Modo escuro** (2026-11-16, `src/tema.ts`): segue o sistema; Minha conta → Aparência fixa Automático/Claro/Escuro
  **neste navegador** (`localStorage` `esquema-de-cor`, sem ir ao servidor). A escolha fica em
  `<meta name="color-scheme">` (script inline no `index.html` antes de desenhar) e o `styles.css` copia para a
  propriedade (`:root:has(> head > meta[content=dark])`). Cada cor é um token `light-dark(claro, escuro)` no topo do
  `styles.css` (cor nova → token, nunca hex solto nas regras; `light-dark()` só aceita cor, então sombras usam tokens de
  cor). O escuro não é o claro invertido: superfícies azul-ardósia, azul da marca nos preenchimentos e `--azul-texto`
  claro para texto, e `--contraste` (faixa/botão/selo de produção) vira quase branco para continuar o mais forte da
  tela. A grade (canvas) tem `TEMA_CLARO`/`TEMA_ESCURO` em `Emitir.tsx` escolhidos por `useEscuro()`. A logo da tela é
  o componente `Logo` (`ui.tsx`), com o canto dobrado em `--logo-canto`; o favicon continua o arquivo. A página
  "ligando o sistema" do `sw.js` segue a mesma escolha. O DANFSe não muda.
- **Aviso "ligando o sistema"** (`public/sw.js`, 2026-10-13): service worker registrado só no build de produção em
  HTTPS/localhost. Se a abertura da página não responde em 1,2 s (ou volta 5xx/sem conexão), mostra uma página própria
  que consulta `/api/saude` e recarrega sozinha. Não guarda nada do app (a página sempre vem do servidor); 60 s depois
  de `/api/saude` responder, as aberturas vão direto ao servidor. Na rede local por HTTP não faz nada. `sw.js` sai com
  `no-cache`. Para a máquina da hospedagem acordar, que com autostop `suspend` leva < 1 s (≈ 6 s ligando do zero).
- Erros: servidor devolve `{mensagem, detalhes}`; tela mostra mensagem, lista de detalhes/linhas e "Código para
  suporte" (= `request_id` do log). Erros de JS/promises vão para `/api/logs/cliente`.
- Página HTML de erro da Sefin (IIS 403 com certificado não aceito) é convertida em texto (`texto_de_html`)
  com dica de correção. Fixture real em `backend/tests/fixtures/sefin_403_iis.html`.

### Verificação (F5, 2026-09-23)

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
- Cancelamento e sincronização pelo ADN não testados contra a Sefin/ADN reais (ver Status).
- Substituição de NFS-e (DPS com `infDPS/subst`) e solicitação de análise fiscal (101103) — não implementadas;
  feitas no portal, aparecem aqui pela sincronização.
- Grupo IBS/CBS enviado só no caso simples (ver "Tributações, abas e nota avulsa"); validar em Produção Restrita
  e conferir o `cClassTrib` certo para optantes do Simples com a contabilidade.
- NT 009: implantada na Produção Restrita em 20/10/2026 (pacote `esquemas_prod_restrita_20261020`); em Produção ainda
  sem data. O que o pacote mudou e o sistema já trata na homologação: `finNFSe` obrigatório em `infDPS` (sai do grupo
  IBSCBS), `CST`/`cClassTrib` em `IBSCBS/valores/trib`, `xDescServ` no fim de `cServ`, `vDedRed`/`gReeRepRes` →
  `vAjusteBC` (e `vCalcDR`/`vCalcReeRepRes` → `vCalcAjusteBCISSQN`/`vCalcAjusteBCIBSCBS` na NFS-e). `indDest`/`dest`
  continuaram no grupo IBSCBS, e `regApIBSCBSSN`, `cAtvSN` e `opSimpNac=4` ainda não estão no XSD. Produção em
  01/12/2026 (troca automática, ver Status); conferir antes o pacote de produção contra `v1_01_nt009`.
- Consulta do serviço na prefeitura (`/parametrizacao/.../aliquota`): formato conferido no ADN real em 15/11/2026
  (serviço `17.19.01.000`); ver "Regras da prefeitura".
- Frontend sem testes automatizados (verificado manualmente no navegador); backend com testes pytest.

### Eventos: cancelamento e situação pelo ADN (F6, 2026-10-09)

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

### Tributações, abas e nota avulsa (F6, 2026-10-11)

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

### Alíquotas e retenções (F6, 2026-10-12)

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
  planilha). **Somar ou digitar** (2026-11-17, pedido do Iuri): como no Emissor Nacional, o campo pode levar outro valor quando o tomador retém só parte (isenção, decisão judicial); a pergunta "Somar PIS, COFINS e CSLL retidos nas Contribuições Sociais - Retidas?" (`somar_contrib_sociais`, padrão sim; tributações gravadas antes somam, `aplicar_tributacao`) aparece com PIS ou COFINS retidos, e com "Não" o `vRetCSLL` = valor x `p_ret_contrib_sociais` (`contrib_sociais_digitadas`). Na planilha não há coluna para isso: uma tributação própria resolve. Onboarding: `vRetCSLL` menor que PIS + COFINS retidos vira "Não" com o % da nota (`_contrib_digitadas`), salvo notas deste sistema até a 0.17.0 (`verAplic`), que levavam só a CSLL. Exceção: `tpRetPisCofins` 1, que a NT 008 soma `vRetCSLL + vPis + vCofins` (não conferido na Sefin real). IRRF/CSLL/CP só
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

### Colunas opcionais: competência e informações adicionais (2026-12-10)

Pedido do Iuri (plano https://claude.ai/artifact/M1gKgiAdc2LAmT4X7a7hpp; um cliente precisava, inclusive na importação).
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

### Tomador no exterior pela planilha (2026-12-18)

Pedido do Iuri (um cliente emite para tomadores do exterior). `nfse/exterior.py`: `CAMPOS` (país, NIF, motivo
sem NIF, valor na moeda estrangeira, endereço no exterior, código postal), guardados como texto em
`linha_tabela.exterior_json`. `da_linha` monta o `tomador_exterior` da nota avulsa (nome = coluna "Nome do cliente";
país pelo código ISO2 ou pelo nome; motivo 1/2 ou "dispensado"/"não exigência") e o `v_serv_moeda`; a validação e o
lote usam isso como na nota avulsa (CNPJ/CPF vazio; com os dois, erro; o NIF vai em `emissao.tomador_documento`). A
moeda e o resto do `comExt` continuam na tributação da aba: sem eles, erro pedindo uma tributação de exportação. A grade
mostra as colunas "ext:<chave>" depois das opcionais quando a tributação da aba é de exportação (`trib_issqn 3` ou
`c_pais_prestacao`), tem o comércio exterior (`comex_tp_moeda`) ou alguma linha as usa; importação/exportação reconhecem os títulos (`SINONIMOS`). Nenhum campo novo
na DPS (os mesmos da nota avulsa, em todos os pacotes). **Tomador no exterior com ISS** (2026-12-18: serviço prestado e com resultado no Brasil, tributado, para empresa sem CNPJ): a tributação normal (`trib_issqn 1`) ganha a pergunta "O tomador fica no exterior?" (`tomadorNoExterior` em `FiscalForm.tsx` = moeda preenchida), que mostra "Comércio exterior"; a DPS sai tributável, com `comExt` e o país de cada linha, sem `cPaisResult`. Uma tributação serve para todos os países (uma por moeda). `coerencia` exige o comércio exterior completo quando a moeda está preenchida. Teste: `test_tomador_no_exterior_com_iss`. Ainda não: tomador estrangeiro no cadastro de clientes, `nDI`/`nRE`.

### Variáveis na descrição e planilha das notas (2026-10-23)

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
  canceladas/substituídas em cinza. Até 20.000 notas. Um resumo por competência foi feito e retirado a pedido do Iuri.
  Desde 2026-11-25 também valor total da operação do imóvel, copropriedade, desconto incondicionado, ajustes da base do
  IBS/CBS (`vCalcAjusteBCLocImoveis`, ou `vCalcAjusteBCIBSCBS`/`vCalcReeRepRes`), base (`IBSCBS/valores/vBC`), IBS
  (`vIBSTot`), CBS (`vCBS`) e cClassTrib.

### Código do serviço e tela de tributação (2026-10-27)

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
  **Com `cTribMun` a consulta usa o desdobramento** (`06.04.01.604`; também histórico e regimes especiais): Barretos
  cadastrou o 06.04.01 só como `.604` e o `.000` dava 404, um falso aviso de E0312 (ADN real, 25/11/2026).
  Desdobramento que o ADN diz não ter **não** cai no `.000`: vira aviso de E0314 (Belém, 10/12/2026: `.007` 404, `.000`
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
  (`DadosTributacao`), só a tela. A tabela e o resto da nota avulsa ficaram como estavam (escolha do Iuri).

### Locação de imóveis (99.03, NT 009, 2026-11-25)

Pedido do Iuri (cliente com ~60 notas de aluguel por mês em lote, Lucro Presumido); obrigatória a partir de 01/01/2027 (Ato Conjunto RFB/CGIBS nº 7/2026, que adiou 01/12/2026). Base:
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
  produção, até 30/11/2026, a nota é recusada com a mensagem de que vale a partir de 01/12.
- **Planilha:** `linha_tabela.locacao_json` (dicionário com as chaves de `locacao.CAMPOS`, texto como digitado). Na aba
  cuja tributação é 99.03 a grade mostra as colunas do imóvel depois das de sempre (não entram na ordem das colunas do
  usuário) e a exportação as inclui; a importação reconhece os títulos e sinônimos (`SINONIMOS`). O lote copia a locação
  da linha para `emissao.nota_json`. Ordem das colunas (2026-11-25, pedido do Iuri): CEP, endereço, número, bairro,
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
- Fora: mais de uma unidade imobiliária por nota, `bensMoveis`, cIndOp 0202xx–0204xx (cessão de direitos, obras).

### Tributações pelas notas do Ambiente Nacional (2026-12-02)

Pedido do Iuri: no onboarding (passo "Notas anteriores", ao lado dos XMLs e da digitação) e em Configurações →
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

### Regras da prefeitura (2026-11-15)

Pedido do Iuri: avisar como as mensagens informativas do Emissor Nacional ("a prefeitura cadastrou que esse serviço
pode ser retido para esse tomador, vale conferir na legislação municipal"). Base: Swagger oficial da parametrização do
ADN (cópia em `/mnt/project-files/ferramentas/checagem-sefin/swagger/`) e respostas reais lidas pela instância `teste`
em 15/11/2026 (Curitiba, Uberlândia, Ponta Grossa, Londrina; só GET).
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

### Opções fiscais que faltavam (2026-11-12, branch `claude/project-thread-mcnzpm`)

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
  quebra de linha). Na tabela ainda não (pedido do Iuri: pensar primeiro como ficaria na planilha).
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
  como emitente (`tpEmit` 2/3), imóvel fora da locação, `bensMoveis` e `cCredPres`.
- **Campos obrigatórios na tela** (pedido do Iuri): classe `campo--obrigatorio` (asterisco vermelho no rótulo; no CEP,
  `campo-cep--obrigatorio`) nos campos sem os quais a Sefin recusa a nota, só quando valem (ex.: tipo de imunidade só com
  imunidade, endereço do tomador só com ISS retido, E0237); `LegendaObrigatorio` explica o asterisco. Na nota avulsa,
  `faltando` lista ao lado de "Conferir e emitir" o que ainda falta (é o mesmo teste que libera o botão).

### Várias empresas e procuração (2026-11-09, branch `claude/project-thread-dvqygz`)

Plano: https://claude.ai/artifact/3YFs7Jy7NUZcdQZRGfRYr8. Pronto para a instalação própria; **desligado na hospedagem**
até o Iuri pedir (`empresas.limite()`: `EMISSOR_LIMITE_EMPRESAS`, senão 1 com `FLY_APP_NAME`, senão sem limite).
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
- **Procurador desde a configuração inicial** (2026-11-27, pedido do Iuri): no passo do certificado, "De quem é este
  certificado?" (`components/Procuracao.tsx`): da própria empresa ou de um procurador, com o CNPJ da empresa digitado ali
  (e-CPF já vem marcado como procurador). `POST /api/onboarding/concluir` e `PUT /api/config` aceitam `acesso`
  (`_validar_acesso`: procuração com o certificado da própria empresa ou "certificado da empresa" com outro CNPJ/e-CPF
  são recusados). Configurações → Certificado digital mostra a forma de acesso, "Sou procurador desta empresa" quando o
  certificado é de outro CNPJ e "Conferir procuração". Guardar um e-CPF marca a empresa como procuração. Liberado por
  `empresas.procuracao_permitida()`: `EMISSOR_PROCURACAO` (1/0); sem ela, liberado na instalação própria e **desligado
  na hospedagem** até o Iuri pedir (o painel define `EMISSOR_PROCURACAO=1`). Funciona com uma empresa só (não depende de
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
  Configurações → Empresas (2026-11-18, pedido do Iuri): uma linha por empresa (nome, CNPJ, certificado, ambiente;
  a aberta primeiro, depois em ordem alfabética), "Abrir" à vista e o resto num menu "⋯" (`MenuEmpresa`), filtros
  rápidos (produção, homologação, procuração, certificado próprio ou vencendo, configuração pendente) e 20 por vez
  ("Mostrar mais").
- **Preço na hospedagem (quando habilitar):** até 3 CNPJs no mesmo preço; cada um a mais R$ 14,90/mês. O app só lê
  `EMISSOR_LIMITE_EMPRESAS`; a cobrança fica no painel (repositório da hospedagem).

### API de integração e webhooks (2026-11-15, branch `claude/api-v1-webhooks`)

Plano: https://claude.ai/artifact/XUXxFhdRMq8K9LGgRzVejU. Camada fina e versionada (`api/routes_api_v1.py`, prefixo
`/api/v1`) sobre os serviços da tela; documentação aberta em `/api/v1/docs` (`/api/v1/openapi.json`, sem dados).
- **Tokens** (`emissor/tokens_api.py`, tabela `token_api`): `emp_<prefixo>_<segredo>`, banco só com o SHA-256; um
  token = uma empresa + um ambiente + escopos (`notas:ler`, `notas:emitir`, `notas:cancelar`, `clientes:ler`,
  `clientes:escrever`, `webhooks`). Só o administrador da empresa cria e revoga (Configurações → Integrações,
  `components/Integracoes.tsx`, rotas `/api/integracoes/*`). No middleware, `/api/v1/*` aceita **só**
  `Authorization: Bearer` (o cookie da tela é ignorado, então sem CSRF) e o token **só** abre `/api/v1`; `X-Empresa`
  é ignorado. `Acesso` ganhou `token_id`, `escopos` e `ambiente_token`; o e-mail na auditoria é `token:<nome>`.
  Limites em memória: 60 req/min por token (429 com `Retry-After`) e 1.000 notas/dia (`EMISSOR_API_LIMITE_MINUTO`,
  `EMISSOR_API_LIMITE_NOTAS_DIA`). Suspensão da hospedagem vale igual (`exigir_login`).
- **Documentação** (`api/docs_v1.py`, 2026-11-26, pedido do Iuri): texto de abertura (primeiros passos com curl,
  permissões, situações, erros, assinatura do webhook em Python), descrição de cada campo (inclusive `AvulsaEntrada`),
  pedidos de exemplo escolhíveis e respostas de exemplo por código (modelos só de documentação em `responses=`) e a
  seção `webhooks` do OpenAPI (um item por evento). Só dados fictícios. O FastAPI tira as chaves `None` dos exemplos:
  `ajustar` as põe de volta e troca o 422 padrão (`detail`) pelo nosso (`mensagem`). O teste ponta a ponta confere que
  as chaves dos exemplos são as das respostas reais: mudou uma resposta, mude o exemplo.
- **Ambiente:** emitir e cancelar com token de outro ambiente que o da empresa → 409; consultas só veem notas do
  ambiente do token.
- **Notas:** `POST /notas` (mesmos campos da nota avulsa + `referencia_externa`, ou o cabeçalho `Idempotency-Key`) →
  202 com a nota `pendente`; `POST /lotes` (até 500, todas conferidas antes; uma com erro recusa o lote com o
  `indice`), `GET /lotes/{id}`, `GET /notas` (status, de, ate, tomador, referencia_externa, lote_id),
  `GET /notas/{id}` (+ `/xml`, `/pdf`), `POST /notas/{id}/cancelamento`, `POST /notas/validar`, `GET /empresa`,
  `GET /tributacoes`, `GET|PUT /clientes/{doc}`, `GET|POST|DELETE /webhooks`. Formato das notas: `webhooks.nota_publica`.
  `criar_avulsas` (em `services/emissao.py`, a nota avulsa da tela também passa por ela) grava `emissao.origem`
  (`api:<token>`) e `emissao.referencia_externa`.
- **Referência externa:** com nota que conta no mesmo ambiente (tudo menos `rejeitada`/`nao_enviada`),
  `ReferenciaEmUso`: `POST /notas` devolve a nota existente com `repetida: true` (200); no lote, 409 com a lista.
  Conferida sob um lock do processo (um processo só), sem índice único (a referência volta a valer após recusa).
- **Webhooks** (`services/webhooks.py`, tabelas `webhook` e `entrega_webhook`): por empresa e ambiente, eventos
  `nota.autorizada|rejeitada|erro|cancelada|substituida` e `lote.concluido`, disparados depois que a situação é
  gravada (`finalizar_autorizada`, `_falha`, `_finalizar_lote`, `registrar_evento`). A entrega é gravada na hora e uma
  thread (`Entregador`, iniciada com o worker) envia: `X-Emissor-Evento`, `X-Emissor-Entrega` (id para deduplicar) e
  `X-Emissor-Assinatura: t=<unix>,v1=HMAC-SHA256(segredo, "<t>.<corpo>")`; segredo `whsec_...` cifrado com a chave
  Fernet. Fora de 2xx: novas tentativas em 1 min, 5 min, 30 min, 2 h, 6 h e 24 h, depois `falhou` (reenviar pela
  tela). Sem seguir redirecionamento.
  **Origem da nota** (2026-12-16, issue #142): `nota_publica` traz `origem_tipo` (`tabela`, `avulsa`, `api`, `asaas`,
  `stripe`, `adn`) e `aba` `{id, nome}` (`emissao.aba_id`/`aba_nome`, copiados em `criar_lote`; nulos nas notas antigas),
  para quem integra filtrar por aba (ex.: e-mail só das mensalidades). `origem` continua como era. Na hospedagem só `https` e nunca IP não público (conferido no cadastro e a cada
  envio; DNS rebinding entre a conferência e a conexão não é tratado); na instalação própria `http` e rede local
  valem. Entregas antigas (30 dias) são apagadas. "Testar" envia um evento `teste` na hora.
- **Conector de entrada do Asaas** (`services/conectores.py`, `api/routes_entrada.py`, tabelas `conector_entrada` e
  `evento_entrada`; base: documentação oficial do Asaas lida em 15/11/2026). O admin cola a chave da API do Asaas
  (cifrada; `$aact_prod_`/`$aact_hmlg_` dizem produção/sandbox, conferida com `GET /v3/customers?limit=1`) e escolhe o
  ambiente da NFS-e, a tributação, a descrição (`{cobranca}` = descrição da cobrança, mais as variáveis da tabela) e o
  gatilho: `recebido` (`PAYMENT_RECEIVED`) ou `confirmado` (`PAYMENT_CONFIRMED` ou `RECEIVED`; Pix e dinheiro só têm
  RECEIVED, cartão de crédito fica disponível ~32 dias depois). Recebe o endereço `POST /api/v1/entrada/asaas/<caminho>`
  (fora do token da API) e um token mostrado uma vez, que o Asaas manda em `asaas-access-token` (o Asaas não assina o
  corpo; banco só com o SHA-256). A rota grava o aviso (id `<conector>:<evt_...>`, repetido = ignorado) e responde 200
  na hora (o Asaas entrega mais de uma vez e pausa a fila após 15 falhas); a thread `Processador` (com o worker) lê o
  cliente em `GET /v3/customers/{id}`, completa o cadastro (só campos vazios; município por `cityName`+`state`) e chama
  `criar_avulsas` com `referencia_externa` = id da cobrança (`pay_...`) e `origem = asaas:<id>`, então confirmado e
  recebido da mesma cobrança fazem uma nota só (`repetida`). Asaas fora do ar: novas tentativas em 1 min a 2 h. Sem
  nota: outros eventos, estornos (não cancela sozinho), cobrança excluída. Erro (refazível pela tela): cliente sem
  CPF/CNPJ ou estrangeiro, empresa em outro ambiente, nota com erro, assinatura suspensa. Chave do sandbox só com NFS-e
  em homologação. Avisos guardados por 90 dias. Na rede local o Asaas não alcança o sistema (a tela avisa).
- **Conector de entrada da Stripe** (mesmo módulo e tabelas, `tipo = "stripe"`; `ConectorEntrada.segredo_enc` e
  `webhook_origem_id`). O admin cola uma chave secreta ou restrita (`sk_/rk_` + `live_`/`test_` dizem o modo; restrita
  pede leitura de Customers, Invoices e Checkout Sessions e escrita de Webhook Endpoints), conferida com
  `GET /v1/customers?limit=1`. Com `EMISSOR_URL_PUBLICA` em https (a hospedagem define) o emissor cria o endpoint
  (`POST /v1/webhook_endpoints`, eventos `invoice.paid`, `checkout.session.completed` e
  `checkout.session.async_payment_succeeded`) e guarda o segredo; sem ela o conector fica com `segredo_pendente` e a
  tela mostra a URL para o admin criar o endpoint e colar o `whsec_`. Remover o conector apaga o endpoint criado pelo
  emissor. A entrada confere `Stripe-Signature` (HMAC-SHA256 de `"<t>.<corpo>"`, 5 min de tolerância). Nota por fatura
  paga (`in_...`) ou por Checkout pago sem fatura (`cs_...`, `mode=payment`); Checkout de assinatura ou com fatura fica
  com a fatura, fatura de valor zero e boleto ainda não compensado são ignorados, moeda que não seja BRL é erro, evento
  de outro modo (`livemode`) que a chave é ignorado. CPF/CNPJ: Tax ID `br_cpf`/`br_cnpj` da fatura, do Checkout ou do
  cliente (`GET /v1/customers/{id}?expand[]=tax_ids`), senão metadata `cpf_cnpj`/`cpf`/`cnpj`/`documento`. A Stripe
  não tem bairro nem número: "Rua X, 100" vira logradouro + número e CNPJ sem endereço completo é completado pela
  Receita (`consultar_cnpj`, sem trocar o que veio). Chave de teste só com NFS-e em homologação.
- **Nota avulsa sem linha** (correção de 2026-11-15): a validação via `Emissao.linha_id == ln.id` com `ln.id = None`
  virava `IS NULL` e qualquer avulsa na fila recusava a próxima ("Esta linha já está em uma emissão em andamento");
  agora só confere linhas reais.
- **Catálogo na tela** (`components/CatalogoIntegracoes.tsx`): cartões com o logo de cada empresa (Asaas, Stripe,
  Shopee, seu sistema, n8n, Zapier, Make e Mercado Pago "em breve") e a situação (conectado, disponível, pela API, em breve).
  Logos do Simple Icons 13.21.0 (CC0) em `components/marcas.ts`; o Asaas não está lá e aparece pelo nome.
- **Ainda não:** Mercado Pago, servidor MCP, evento `certificado.vencendo`, tokens com validade/IPs
  permitidos.

### Versão e atualizações (2026-10-31)

Ícone de seta no topo (`components/Atualizacoes.tsx`, ao lado do lugar reservado para a ajuda) que abre a linha do
tempo das versões: as novas em cima, "Sua versão" marcada, as antigas apagadas. Fica azul com um ponto quando há versão
nova. Mockups escolhidos pelo Iuri: ícone A + linha do tempo A.
- **Texto das versões:** `backend/src/emissor/data/novidades.md`, uma seção `## X.Y.Z (DD/MM/AAAA)` por versão, escrita
  para quem usa (sem PR nem nome de código). **Versão nova → seção nova** (`test_novidades_tem_a_versao_atual` e o
  workflow "Publicar versão" recusam sem ela). O workflow põe a seção como `## Novidades` no início da release; as
  instalações antigas leem dali as versões que ainda não têm (`atualizacoes._itens_da_release`).
- **Tipo de instalação** (`atualizacoes.instalacao()`): `hospedagem` (`FLY_APP_NAME`: nunca consulta o GitHub nem
  acende, o painel atualiza), `iniciar` (`EMISSOR_INSTALACAO=iniciar`, definido pelo `iniciar.bat`), `docker`
  (`EMISSOR_INSTALACAO=docker` no `Dockerfile`; a tela mostra `git pull` + `docker compose up -d`) e `manual`.
- Versões novas: `GET api.github.com/repos/<repo>/releases` (sem token: 60/h por IP), cache de 6 h (15 min se falhar);
  sem acesso, só o histórico local e um aviso.
- **Atualizar pela tela (só `iniciar`, só admin, sem lote em andamento):** `POST /api/atualizacoes/aplicar` grava
  `data/atualizar-agora` e o servidor sai com o código 75; o `iniciar.bat` recomeça e roda `emissor-atualizar` antes de
  abrir. Ele baixa `github.com/<repo>/archive/refs/tags/vX.Y.Z.zip` (confere a versão no `pyproject.toml` e caminhos),
  copia o banco (sqlite backup, últimas 3) e o código (últimas 2) para `data/backups`, grava só os arquivos que mudaram,
  apaga os que saíram só nas pastas do sistema (`ESPELHADAS`), nunca mexe em `data`, `temp`, `.venv`, `node_modules` e
  `dist`, e volta o código anterior se a gravação falhar. Cópia com `.git` → `git pull --ff-only` (sem terminal: `GIT_TERMINAL_PROMPT=0`, stdin fechado) e confere a versão do `pyproject.toml` depois; se o pull não a trouxe (cópia em outro ramo), falha com o ramo e `git checkout main` em vez de sair com 3 (até a 0.12.2 o `iniciar.bat` recomeçava e "atualizava" de novo, sem fim). Resultado em
  `data/atualizacao-resultado.json` (a falha aparece na janela). Sai com 3 quando atualizou: o `iniciar.bat` recomeça
  pelo arquivo novo. **O teste do código de saída e o recomeço ficam na mesma linha do comando** no `iniciar.bat`
  (o cmd lê o .bat aos pedaços; o arquivo pode ter mudado). Conferido com o ZIP real da tag v0.9.0 (CRLF preservado).
- **Atualização automática ao iniciar:** caixa na mesma janela (`PUT /api/atualizacoes/automatica`,
  `data/atualizacao.json`); o `emissor-atualizar` confere a última release a cada abertura.
- **Abertura sem janela** (2026-12-09, pedido do Iuri): numa instalação aberta por tarefa agendada ("executar estando
  o usuário conectado ou não"), a janela do `iniciar.bat` fica oculta. Depois de "Atualizar agora" para a 0.26.0, o
  `npm run build` falhou (motivo perdido) e o `.bat` ficou parado no `pause`, com o sistema fora do ar. Agora a página
  é gerada em `frontend/dist-nova` e só toma o lugar da `dist` quando fica pronta (`dist-anterior` durante a troca);
  página ou dependências que falham são tentadas de novo (30 s, 30 s e depois a cada 5 min, sem `pause`); a partir da
  segunda tentativa, com as dependências em ordem e a página anterior inteira, o sistema abre com ela (a página volta a
  ser gerada na abertura seguinte). A saída do `npm ci`, do build e do `uv sync` e uma linha por passo vão para
  `data/logs/iniciar.log` (o `emissor-atualizar` também grava lá, `_avisar`), que entra no arquivo de diagnóstico e
  recomeça ao passar de 1 MB. Cada recomeço faz `popd` antes: o `pushd` de caminho UNC cria uma letra de unidade, e sem
  o `popd` cada recomeço prendia uma letra nova (Z:, Y:, X:...).

### Padrões que o onboarding extrai dos XMLs

`extrair_padroes` usa a nota mais recente (por `dhProc`); fone/e-mail vêm da nota mais recente que os tenha. Sem
XMLs, o CNPJ vem do certificado; o envio de um certificado de outro CNPJ gera aviso (`POST /api/certificado`).

| Campo | Exemplo | Observação |
|---|---|---|
| `prest/CNPJ` | | deve ser o mesmo do certificado |
| `prest/fone`, `prest/email` | | opcionais |
| `regTrib/opSimpNac`, `regApTribSN`, `regEspTrib` | 3 / 2 / 0 | ME/EPP optante do Simples |
| `cLocEmi`, `locPrest/cLocPrestacao` | código IBGE | município do prestador |
| `tpEmit` | 1 | Prestador |
| `cServ/cTribNac`, `cServ/cNBS` | 171901 / 113022100 | ex.: contabilidade |
| `tribMun/tribISSQN`, `tpRetISSQN` | 1 / 1 | operação tributável, ISS não retido |
| `piscofins/CST` | 00 | editável (notas antigas do Emissor Web usavam 99 + `tpRetPisCofins=0`) |
| `totTrib/pTotTribSN` | 11.08 | % aproximado do Simples (Lei 12.741) |
| Alíquota ISS | | definida pelo município (não vai na DPS) |
| Tomador | CNPJ/CPF, xNome, endereço nacional | vem do cadastro de clientes |

## Arquitetura

```
emissor-em-planilha/
├─ CLAUDE.md, README.md
├─ iniciar.bat               # Windows: instala/atualiza o que faltar e executa
├─ Dockerfile, docker-compose.yaml   # alternativa: Docker (dados em ./data)
├─ .github/workflows/imagem.yml      # publica a imagem em ghcr.io (usada pela hospedagem); PR → :pr-N e :dev
├─ .github/workflows/versao.yml      # "Publicar versão" (manual): release vX.Y.Z + imagem :X.Y.Z
├─ docs/                     # NT 008; guia.md (manual completo); img/ e video/ (dados fictícios)
├─ backend/                  # projeto uv (Python 3.12)
│  ├─ pyproject.toml
│  ├─ src/emissor/
│  │  ├─ __init__.py         # main(): uvicorn
│  │  ├─ config.py           # caminhos (data/), variáveis de ambiente, verAplic
│  │  ├─ db.py               # SQLite via SQLModel
│  │  ├─ logging_setup.py    # logs JSON rotativos + correlation id
│  │  ├─ security.py         # Fernet (PFX/senha em repouso)
│  │  ├─ data/               # municipios_ibge.csv (versionado)
│  │  ├─ nfse/               # núcleo fiscal (ver tabela acima) + xsd/ + danfse/
│  │  ├─ services/           # emissao (fila em lote), clientes (+BrasilAPI), tabela (import/export),
│  │  │                      # certificado, arquivos (nomes/pastas de XML e PDF), tributacao (abas)
│  │  └─ api/                # app.py + routes_config, routes_tabela, routes_emissoes, routes_tributacao
│  └─ tests/                 # pytest; certificado falso gerado em runtime; fixtures fictícias
├─ frontend/                 # Vite + React + TypeScript
└─ data/                     # (gitignored) emissor.db, cert criptografado, xml/, pdf/, logs/
```

### Backend
- **FastAPI + Uvicorn**, processo único servindo API e frontend estático (build do Vite).
  Bind em `0.0.0.0:8000` para acesso na rede local.
- **SQLite** (arquivo em `data/`) via SQLModel. Tabelas: `config` (padrões fiscais, ambiente,
  série, próximo nDPS), `certificado`, `clientes`, `linhas_tabela`, `lotes`, `emissoes`.
- **uv** gerencia Python (3.12 fixado em `.python-version`) e dependências (`uv.lock` versionado).
- **Fila de emissão:** um worker em thread de background processa as notas **sequencialmente**
  (evita rate-limit e mantém a numeração previsível). Progresso para o frontend por
  **polling** de `GET /api/lotes/{id}` (~1 s) — mais simples e robusto que SSE numa rede local.
- **Idempotência / numeração:** o `nDPS` é reservado em transação **antes** do envio e nunca
  reaproveitado. Em timeout/erro de rede/5xx, antes de reenviar consulta `GET /dps/{idDps}`;
  se a NFS-e já existe, recupera pela chave. Isso impede nota em duplicidade.
- **Datas:** `dhEmi` = agora em America/Sao_Paulo (com offset, ex. `-03:00`) menos uma pequena
  margem para relógio (evita "data de emissão posterior ao processamento"); `dCompet` = data de `dhEmi`.
- **`verAplic`** = `EmPlanilha_<versão>` (o XSD limita a 20 caracteres).
- **Armazenamento:** só o XML da NFS-e autorizada fica em `data/xml/...`; o DANFSe é gerado no download (ver "API e
  emissão"). O ZIP em massa sai em partes (`StreamingResponse`), nota a nota, para não esperar minutos sem resposta.
- **Clientes (tomadores):** cadastro próprio (CNPJ/CPF, razão social, endereço, IM, e-mail).
  Fontes: XMLs importados (onboarding ou tela Clientes) → BrasilAPI (`/api/cnpj/v1/{cnpj}`) para CNPJ novo →
  edição manual. Linha da tabela sem cadastro completo é sinalizada antes da emissão.
  - BrasilAPI: gratuita, sem chave, open source, **sem SLA** e sem limite de uso documentado. Os dados
    vêm do Minha Receita (dados abertos da Receita Federal, atualizados mensalmente).
    Fallback: `https://publica.cnpj.ws/cnpj/{cnpj}` (CNPJá público, 3 req/min).
  - Consulta só **uma vez por CNPJ novo**, com resultado salvo no cadastro, timeout curto e sem retentativas agressivas.
    **A emissão nunca depende da API externa**: se ela falhar, o usuário completa o endereço à mão.
  - **CEP** (2026-11-07): primeiro campo do endereço no cadastro e na nota avulsa (`components/CampoCep.tsx`). Ao
    completar 8 dígitos digitados, `GET /api/cep/{cep}` (BrasilAPI `/api/cep/v2`, ViaCEP de reserva; município pelo
    nome + UF na tabela IBGE, `codes.codigo_municipio`) troca rua, bairro e município pelo que vier e leva o cursor ao
    número. CEP que chega pelo cadastro ou pela Receita não dispara a busca. Cache em memória por CEP. Serve ao CPF,
    que não tem consulta na Receita.
  - Guardar só os campos usados na nota (razão social, endereço, e-mail, telefone); descartar
    o quadro societário (QSA) que vem na resposta.
- **CNPJ alfanumérico** (IN RFB 2.229/2024, emitido desde jul/2026): validação, máscara e
  armazenamento do CNPJ aceitam letras, não só dígitos.

### Logging (diagnóstico)
- Logs estruturados **JSON Lines** em `data/logs/emissor.jsonl` (rotação diária, 30 dias) +
  console legível.
- Todo request HTTP recebe `request_id`; toda emissão recebe `lote_id`/`emissao_id`.
- Para cada chamada à Sefin: URL, ambiente, método, status, tempo, corpo de resposta completo,
  XML da DPS (assinado) e resposta decodificada gravados também em `data/logs/sefin/<emissao_id>/`.
- **Nunca** logar senha do certificado, chave privada ou PFX.
- Erros do frontend são enviados para `/api/logs/cliente` e entram no mesmo log.
- Botão "Baixar arquivo de diagnóstico" (Configurações) gera ZIP com logs + config (sem segredos).

### Frontend
- **Vite + React + TypeScript**, TanStack Query para dados do servidor.
- Grade tipo Excel: **Glide Data Grid** (MIT, canvas, seleção em faixa, copiar/colar,
  alça de preenchimento, milhares de linhas).
- Telas: Onboarding (wizard) → Tabela de emissão → Emissões → Clientes → Configurações.
- **Ambiente sempre visível** (selo "HOMOLOGAÇÃO"/"PRODUÇÃO") e confirmação antes de emitir
  mostrando quantidade, total em R$ e ambiente.
- **Erros explícitos:** cada linha rejeitada mostra código Sefin, mensagem original, campo e
  uma explicação/sugestão em português; nenhum erro "genérico" sem detalhe.

### Segurança
- Certificado PFX e senha **criptografados em repouso** (Fernet); chave em `data/secret.key`
  (fora do git). PFX nunca é devolvido pela API; só metadados (titular, CNPJ, validade).
- **Login obrigatório** (ver "Autenticação"); `EMISSOR_IPS_PERMITIDOS` continua como camada extra na rede local.
- Chave Fernet em `EMISSOR_SECRET_KEY` quando definida (hospedagem: segredo do Fly, um backup do volume sozinho não
  abre o certificado); senão `data/secret.key`.

### Autenticação (2026-10-10)

Requisito da hospedagem paga, sem serviço pago (nada de SMS nem e-mail): tudo em `emissor/auth.py`.
- Usuários (`usuario`): e-mail = login, papel `admin` (certificado, onboarding, configurações, diagnóstico, usuários,
  auditoria) ou `operador` (tabela, clientes, emitir, cancelar, baixar). Senha Argon2id (`argon2-cffi`), mínimo 10.
- Sessão: token aleatório no cookie `emissor_sessao` (`HttpOnly`, `SameSite=Lax`, `Secure` em HTTPS ou com
  `X-Forwarded-Proto: https`); o banco guarda só o SHA-256. 12 h de inatividade / 7 dias no máximo. Trocar a senha,
  ativar 2FA, desativar ou redefinir o usuário derruba as outras sessões.
- O middleware de `app.py` resolve a sessão em `/api` e `/docs` (`request.state.acesso`, `usuario` no log) e recusa
  escrita com `Origin` diferente do `Host` (CSRF entre subdomínios do mesmo site). Os routers de config/tabela/emissões
  entram com `Depends(exigir_login)`; rotas de administrador usam `AdminAtual` (`api/deps.py`).
- Bloqueio: 10 erros seguidos → usuário bloqueado 15 min; 30 erros por IP em 15 min → 429 (em memória). No Fly o IP
  vem de `Fly-Client-IP` (só quando `FLY_APP_NAME` existe).
- 2FA: TOTP próprio (RFC 6238, sem dependência), segredo criptografado com a chave Fernet, passo usado gravado (sem
  reuso), 10 códigos de recuperação (SHA-256). QR Code em SVG pelo ReportLab. Opcional, com aviso em todas as telas.
- Primeiro acesso: só enquanto não há usuário. Na hospedagem (`primeiro_acesso_por_email` em `/api/auth/sessao`), a
  tela sem o código avisa que o link foi enviado ao e-mail da assinatura (2026-11-10). Token de `EMISSOR_CONVITE_INICIAL` (hospedagem) ou gerado em
  `data/primeiro-acesso.txt` e mostrado no log da subida; acesso de 127.0.0.1 sem cabeçalho de proxy dispensa o token
  (nunca com `EMISSOR_CONVITE_INICIAL` ou no Fly). Link da hospedagem: `https://<sub>/#/primeiro-acesso?token=<t>`.
- Convites e redefinição: link `/#/convite?token=` de uso único (7 dias) gerado pelo admin, copiado e enviado por ele.
- **Esqueci minha senha** (2026-10-18, `correio.py`): `POST /api/auth/esqueci` manda um link `finalidade=recuperacao` de
  1 h. A senha atual continua valendo até o uso (pedir a recuperação de outro não o tranca fora) e o 2FA continua
  sendo pedido; trocar a senha invalida os links pendentes. Resposta igual para e-mail com ou sem acesso, envio numa
  thread; limites: 5 pedidos por IP em 15 min, 1 e-mail por usuário a cada 2 min e 5 por dia. Envio pelo painel da
  hospedagem (`EMISSOR_EMAIL_URL` + `EMISSOR_EMAIL_TOKEN`; o painel monta o e-mail e manda pelo Resend, só com link do
  subdomínio do token) ou por SMTP (`EMISSOR_SMTP_*`). Exige `EMISSOR_URL_PUBLICA`: o link nunca usa o `Host` da
  requisição. Sem configuração, a tela diz para pedir ao administrador (`recuperacao_email` em `/api/auth/sessao`).
  Recuperação sem nenhum admin: `emissor-admin redefinir <email> [--remover-2fa]` / `convidar` / `usuarios`.
- Auditoria (`auditoria`): login/falha/bloqueio, senha, 2FA, usuários, certificado, configurações (com ambiente),
  lote criado/interrompido, nota cancelada/cancelamento recusado. Não há coluna nova em tabelas antigas (o
  `create_all` não altera tabelas existentes).
- Suspensão (hospedagem): `EMISSOR_SUSPENSO=1` → GET e `POST /api/emissoes/zip` continuam; o resto responde 403
  `{suspenso: true}`; `EMISSOR_URL_ASSINATURA` vira link na faixa. Lotes `em_andamento` ainda são retomados na subida
  (anti-duplicidade). `GET /api/saude` (público) diz `{ok, versao, suspenso, administrador_criado}`; healthcheck do
  Docker usa ele.
- Frontend: `App.tsx` `Raiz` (sessão → convite / primeiro acesso / login / app), `pages/Acesso.tsx`,
  `pages/Conta.tsx`, `pages/Usuarios.tsx`; 401 com `login: true` dispara `emissor:sessao-expirada`. Operador não vê
  Configurações nem Usuários. `copiar()` em `ui.tsx` funciona em HTTP (sem `navigator.clipboard`).
- Aviso no app quando o certificado estiver a ≤ 30 dias do vencimento.
- **Aceite no fim do teste** (2026-10-28, `assinatura.py`, `components/Assinatura.tsx`): na hospedagem
  (`EMISSOR_ASSINATURA_API` + `EMISSOR_EMAIL_TOKEN`), o painel marca a assinatura nova para acabar no fim do teste e o
  app pergunta. `GET /api/assinatura` (qualquer usuário; cache de 2 min; painel fora do ar = `disponivel: false`) dá a
  situação; nos últimos 3 dias uma faixa sob a do ambiente pede a confirmação e, nas últimas 24 h, o diálogo abre
  sozinho para o administrador (uma vez por dia). `POST /api/assinatura/confirmar` (admin, com o "estou de acordo")
  mantém a assinatura (a primeira cobrança fica para o fim do teste, `cobranca_em`; até a 0.8.0 cobrava na hora);
  `POST /api/assinatura/recusar` só registra. Sem aceite, o painel suspende a instância e a faixa troca
  o aviso de suspensão por "Continuar e assinar", que funciona com a instância suspensa (`PERMITIDAS_SUSPENSO`) e
  espera o `/api/saude` voltar sem suspensão para recarregar. Desde a 0.9.0 vale para **qualquer** suspensão
  (`situacao` `suspensa`, com `motivo` `pagamento`/`encerrada`): "Pagar e reativar" / "Continuar e assinar"; com o
  cartão recusado o painel devolve `pagar_url` (fatura ou Checkout do Stripe) e a tela espera o pagamento na outra aba. Tudo na auditoria (`assinatura_*`).
- **Suporte pelo WhatsApp** (2026-11-16, `components/Suporte.tsx`): com `EMISSOR_WHATSAPP_SUPORTE` (número com DDD; o
  55 é acrescentado; `auth.whatsapp_suporte`, devolvido em `/api/auth/sessao`), ícone no topo (ao lado das
  atualizações) e link nas telas de entrada e na configuração inicial, abrindo `wa.me` com uma mensagem que diz o
  endereço da instância, a empresa e o usuário. Sem a variável (instalação própria) nada aparece. O painel da
  hospedagem define a variável.
- **Avisos e conversa com o suporte** (2026-11-26, `suporte.py`, `components/AvisosConversa.tsx`, pedido do Iuri): com
  `EMISSOR_SUPORTE_URL` (https) e `EMISSOR_EMAIL_TOKEN`, definidos pelo painel da hospedagem (`suporte` em
  `/api/auth/sessao`), o topo ganha um sino de avisos (popover como o das atualizações; aviso urgente não lido vira
  faixa abaixo da do ambiente) e um ícone de conversa (gaveta, número de respostas não lidas). Os dados ficam **no
  painel**, não aqui: `GET /api/suporte/passe` (com login) devolve um passe de 30 min (`base64url(JSON {u,n,e,p,x})` +
  HMAC-SHA256 com o token) e o navegador chama o painel direto (CORS só do endereço da instância), então mensagem do
  suporte não acorda a máquina. Busca a cada 2 min com a aba à vista e a cada 8 s com a conversa aberta. Uma conversa
  por usuário; o administrador da instalação vê e responde as de todos. Mensagens do Claude levam o selo "assistente
  IA". Texto puro, só links https clicáveis. Sem a variável (instalação própria) nada aparece.
- Hospedagem: com `EMISSOR_URL_ASSINATURA`, o administrador vê o link "Assinatura" no topo e a seção "Assinatura" em
  Minha conta (portal do Stripe: cartão, faturas, cancelamento); sem a variável (instalação própria) nada aparece.

## Plano de implementação (fases)

- **F0 — Planejamento** ✅ pesquisa, decisões, repositório.
- **F1 — Núcleo fiscal** ✅: certificado, builder DPS 1.01, validação XSD, assinatura, cliente
  Sefin (homologação/produção), normalização de erros, idempotência, logging. Testes unitários
  (DPS gerada ≙ estrutura das notas do Emissor Web; assinatura verificável; XSD válido).
- **F2 — DANFSe NT 008** ✅: gerador reportlab; testes renderizando NFS-e de exemplo.
- **F3 — API** ✅: onboarding, config, tabela persistente, clientes/BrasilAPI, import/export,
  fila de emissão, emissões, downloads individuais e ZIP.
- **F4 — Frontend** ✅: design system, onboarding, grade Excel, progresso de emissão, emissões,
  clientes, configurações, tratamento de erros.
- **F5 — Verificação** (em andamento): testes ponta a ponta no navegador; testes manuais em
  homologação; ajustes; liberação de produção.
- **F6 — Futuro (em andamento):** ✅ cancelamento de NFS-e e situação pelo ADN (2026-10-09); ✅ grupo IBS/CBS,
  tributações, abas e nota avulsa (2026-10-11); ✅ variáveis na descrição e planilha das notas (2026-10-23); importar notas emitidas fora do sistema (a distribuição por NSU já é lida —
  hoje só os eventos de notas do sistema são aplicados).

## Convenções

- Git: commits ao fim de cada unidade coerente (fase ou sub-parte testada), mensagens em
  português no imperativo.
- **Nenhum dado real no repositório:** `temp/` (XMLs reais para testes locais) e `data/` nunca vão para o git;
  fixtures e testes usam só dados fictícios (prestador `11.444.777/0001-61`, tomador `11.222.333/0001-81`,
  CPF `529.982.247-25`, município 4205407).
- Código e identificadores em inglês quando genéricos; termos fiscais mantêm o nome do leiaute
  (`nDPS`, `cTribNac`, `tpRetISSQN`...). Textos da interface em português.
- **Execução: só `iniciar.bat` ou `docker compose up -d`** (decisão de produto: um ponto de entrada por plataforma).
  - `iniciar.bat` (Windows): exige `uv` e Node; faz `npm ci` + `npm run build` (em `dist-nova`, trocada pela `dist`
    quando pronta) quando `frontend/dist` não existe ou
    algum arquivo de `frontend/src`, `public`, `index.html`, `vite.config.ts` ou `package-lock.json` é mais novo que
    `dist/index.html` (git pull/ZIP novo); depois `uv sync --locked --no-dev` e `uv run emissor`. Falhas são tentadas
    de novo e ficam em `data/logs/iniciar.log` (ver "Abertura sem janela"). Arquivo com CRLF.
  - Docker: build em 2 estágios (node:22-alpine → python:3.12-slim + `fonts-liberation` + `tzdata`, uv só montado no
    build); `EMISSOR_DATA_DIR=/data`, `TZ=America/Sao_Paulo`; o compose monta `./data`, usa `pull_policy: build`
    (todo `up` reconstrói com cache) e tem linhas comentadas para usar `C:/Windows/Fonts` no DANFSe. No Docker Desktop
    o IP de origem é o do Docker, então `EMISSOR_IPS_PERMITIDOS` não serve para filtrar máquinas da rede.
  - O backend serve `frontend/dist`.
- **Desenvolvimento do frontend:** `cd frontend && npm run dev` (Vite em :5173 com proxy de `/api` para :8000;
  `EMISSOR_API=http://127.0.0.1:8765 npm run dev` aponta para outra instância);
  `npx tsc --noEmit -p tsconfig.json` para checar tipos; `npm run build` gera `frontend/dist`.
- Rodar: `cd backend && uv run emissor` → http://<servidor>:8000 (API em `/api`, docs em `/docs`).
  Variáveis: `EMISSOR_HOST`, `EMISSOR_PORT`, `EMISSOR_DATA_DIR`, `EMISSOR_IPS_PERMITIDOS` (CIDRs separados
  por vírgula; vazio = todos), `EMISSOR_FONT_DIR`.
- Testes: `cd backend && uv run pytest -q` · Lint/format: `uv run ruff check src tests && uv run ruff format src tests`.
- **Testes ponta a ponta** (`tests/test_ponta_a_ponta.py` + `tests/sefin_simulada.py`): Sefin/ADN simulados que conferem a
  DPS como a real (XSD oficial, assinatura com o certificado da conexão, Id, série, tpAmb, datas, E0959/E0322) e montam
  a NFS-e a partir dela (assinada por um certificado "da Sefin" e validada no XSD). Todo `SefinClient` sem transporte
  vai para a simulação; `test_todas_as_rotas` chama cada rota da API e falha se surgir rota sem teste ou erro 500.
  Rota nova → acrescentar a chamada nesse teste.
- **CI** (`.github/workflows/testes.yml`): ruff + pytest do backend e `npm run build` do frontend a cada PR e push na main.
- Testes usam certificado ICP-Brasil **falso** gerado em runtime (`tests/conftest.py`) e a fixture
  fictícia `tests/fixtures/nfse_exemplo.xml` (dados trocados a partir de uma nota real; a assinatura da Sefin
  ficou só como estrutura e não confere); testes com `temp/*.xml` reais são pulados se a pasta não existir.
- Diagnóstico de certificado + mTLS (somente leitura, não emite):
  `cd backend && uv run python -m emissor.nfse.diagnostico --pfx caminho.pfx [--producao]`
  (HTTP 404 na DPS fictícia = conexão e certificado aceitos).

## Registro de decisões

| Data | Decisão | Motivo |
|---|---|---|
| 2026-09-23 | Módulo fiscal próprio (lxml/signxml/httpx/cryptography) em vez de PyNFe/nfelib/pynfse-nacional | Nenhuma lib cobre DPS 1.01 + NT 008 com licença permissiva e maturidade |
| 2026-09-23 | DANFSe gerado localmente (reportlab) conforme NT 008 v1.02 | API oficial de DANFSe suspensa em 03/08/2026 |
| 2026-09-23 | Série da DPS na faixa de API (padrão 1) | Série 70000 é exclusiva do Emissor Web (E0010) |
| 2026-09-23 | FastAPI + SQLite + worker sequencial | Servidor único na rede local, simples de operar |
| 2026-09-23 | Sem login | Decisão de produto; risco documentado em Segurança |
| 2026-09-23 | Cadastro de clientes com BrasilAPI | Tabela só tem nome/CNPJ; as notas incluem endereço |
| 2026-09-23 | BrasilAPI + fallback CNPJá, só no cadastro, nunca bloqueando a emissão | Gratuita e sem SLA: tratar como conveniência |
| 2026-09-23 | Emitir sem grupo IBS/CBS por enquanto | Simples Nacional obrigado só a partir de 01/2027 |
| 2026-09-23 | XSD local corrigido (TSSerieDPS) | Defeito no XSD oficial rejeita qualquer série |
| 2026-09-23 | Retentativa reenviando a mesma DPS (mesmo Id) após checar `/dps/{id}` | Evita nota duplicada em timeout/5xx |
| 2026-09-23 | Polling em vez de SSE para progresso do lote | Simplicidade/robustez na rede local |
| 2026-09-23 | Rejeição não interrompe lote; falha de certificado/Sefin interrompe | Evita dezenas de erros repetidos e envios inúteis |
| 2026-09-23 | Colagem própria na grade (clipboardData) | API de clipboard indisponível em HTTP na rede local |
| 2026-09-23 | Glide Data Grid para a tabela | Seleção em faixa e colar do Excel sem licença comercial |
| 2026-10-07 | Projeto publicado como **Emissor em Planilha**: nome e logo novos, histórico git novo, fixtures com dados fictícios | Abrir o código sem dados do escritório de origem nem de clientes |
| 2026-10-07 | `verAplic` = `EmPlanilha_<versão>` | "EmissorEmPlanilha_0.1.0" passaria do limite de 20 caracteres do XSD |
| 2026-10-08 | Rodar só por `iniciar.bat` (instala, atualiza e gera a página sozinho) ou `docker-compose.yaml`; `atualizar.bat` removido | Um único ponto de entrada por plataforma; atualizar = baixar o código e iniciar de novo |
| 2026-10-08 | Imagens e vídeos do README em `docs/img` e `docs/video`, gravados com dados fictícios, certificado falso e Sefin/BrasilAPI simuladas (Chrome headless + screencast CDP + ffmpeg, scripts fora do repo) | Mostrar o fluxo real sem dados de clientes; GIF para o README (vídeo `<video>` só funciona com anexos do GitHub) e MP4 para download |
| 2026-10-08 | Publicação no GitHub pela conta `iurijw`; autor dos commits `Iuri JW <iuriwissmann@gmail.com>` | Pedido do mantenedor |
| 2026-10-09 | Cancelamento pelo evento 101101 com retentativa do **mesmo** pedido e consulta do evento antes de reenviar | Mesma garantia anti-duplicidade da emissão; a Sefin deduplica por (chave, tipo) |
| 2026-10-09 | Situação das notas pela distribuição do ADN por NSU, ao abrir a aba Emissões e no máximo 1×/hora | Pega cancelamentos feitos no portal/prefeitura com poucas consultas; sem limite documentado, segue a prática da NF-e |
| 2026-10-09 | Eventos que não cancelam (manifestação, bloqueio) só ficam no histórico da nota | Não mudam a validade da nota |
| 2026-10-10 | Login próprio (Argon2id, sessão em cookie, TOTP, papéis admin/operador, auditoria), sem serviço externo | Hospedagem paga expõe cada instância na internet; custo zero; a versão instalada localmente também fica protegida |
| 2026-10-10 | Login separado em cada instância (subdomínio), sem login central | Isolamento por cliente; o app continua independente da hospedagem |
| 2026-10-10 | Sem e-mail: convites e redefinição por link copiado pelo admin; recuperação total por `emissor-admin` | Envio de e-mail custaria um serviço; não é essencial |
| 2026-10-18 | "Esqueci minha senha" por e-mail: na hospedagem pelo painel (Resend, plano grátis), na instalação própria por SMTP opcional | Pedido do Iuri; o Resend grátis cobre o volume (100/dia) e o app continua sem depender de serviço pago |
| 2026-10-10 | Operador pode emitir e cancelar; só admin mexe em certificado, configurações e usuários | Cancelar é do dia a dia de quem emite; fica registrado na auditoria |
| 2026-10-10 | Suspensão da hospedagem por `EMISSOR_SUSPENSO` (consulta e download continuam) | O cliente precisa conseguir baixar os XMLs fiscais mesmo inadimplente |
| 2026-10-10 | Imagem Docker publicada em `ghcr.io/iurijw/emissor-em-planilha` por GitHub Actions (`latest` e `sha-<commit>` a cada push na main; `X.Y.Z` nas tags `v*`) | A hospedagem cria uma máquina Fly por cliente a partir dela; quem roda sozinho continua com `iniciar.bat`/`docker compose` |
| 2026-10-10 | README curto com a hospedagem em emissoremplanilha.com em destaque; manual completo em `docs/guia.md` | O README vira a vitrine da hospedagem paga; quem roda sozinho continua com todas as instruções no guia |
| 2026-10-10 | Versões publicadas pelo workflow manual "Publicar versão" (release `vX.Y.Z` da main + imagem `:X.Y.Z`); a versão tem de ser a de `backend/pyproject.toml` | A hospedagem atualiza os clientes só por release; o workflow pode ser disparado pelo Claude, que não consegue criar tags pelo git |
| 2026-10-11 | IBS/CBS opcional por tributação, só com destinatário = tomador; CST derivado do cClassTrib | Cobre o caso comum (serviço a cliente no Brasil) sem pedir campos que a maioria não usa; evita E0959 |
| 2026-10-11 | Tributações predefinidas completas (cópia dos padrões), aplicadas por aba ou na nota avulsa; cópia na emissão | Comportamento previsível: a tributação é exatamente o que se vê; notas na fila não mudam se ela for editada |
| 2026-10-11 | Abas com clientes exclusivos: erro dentro da aba, só aviso fora dela | Segrega sem travar quem precisa emitir o mesmo cliente com outra tributação |
| 2026-10-11 | Nota avulsa = lote de 1 sem linha da tabela | Reaproveita fila, numeração, anti-duplicidade e validação |
| 2026-10-11 | XSD local trocado pelo pacote `esquemas-nfse-rtc-v1-01-20260727` e CNPJ alfanumérico liberado | Conferido no gov.br: é o leiaute em produção desde 10/08/2026; corrige `TSSerieDPS` |
| 2026-10-11 | Testes ponta a ponta com Sefin/ADN simulados e workflow "Testes" no GitHub Actions a cada PR | Conferir todas as rotas e emissões sem certificado real; Actions é grátis em repositório público |
| 2026-10-11 | Auditoria de segurança (skill cloudflare/security-audit-skill): link de redefinição pede o 2FA se ele continua ativo; primeiro acesso sem código só com Host local; limites de memória/tempo nas importações, no ZIP em massa, no log do navegador e no Argon2 (4 verificações ao mesmo tempo); nDPS pelo ambiente do lote e troca de ambiente/numeração bloqueada com lote em andamento; "Verificar na Sefin" não sobrescreve nota que mudou durante a consulta; exportação sem fórmulas | Achados confirmados com reprodução local; relatório na thread "Checagem de segurança" |
| 2026-10-11 | Vídeos em HD com zoom (`docs/video/*-hd.mp4`, 1920x1080, em 1,5x, legendas e cursor desenhados na montagem) gravados com dados fictícios e Sefin/BrasilAPI simuladas; scripts em `/mnt/project-files/ferramentas/videos/` (fora do repo). O site da hospedagem exibe esses arquivos | Mostrar o sistema em detalhe no guia do site; os scripts permitem regravar quando a tela mudar |
| 2026-10-12 | Tributação padrão listada junto das outras em Configurações → Tributações; dados da empresa em seção própria; retenções federais atrás de um "o tomador retém" | Pedido do Iuri: duas seções de tributação eram confusas; a padrão continua guardada nas configurações (sem migração) |
| 2026-10-12 | Alíquotas e retenções em % na tributação; pAliq do ISS só onde a Sefin exige; aviso "manter ou alterar" a cada emissão com ISS retido, que o operador pode responder | Pedido do Iuri: a alíquota efetiva do Simples muda todo mês; tributos federais informados mesmo sem retenção |
| 2026-10-13 | Página "ligando o sistema" por service worker, sem guardar o app em cache | Pedido do Iuri: na hospedagem a máquina dorme sem uso e o primeiro acesso ficava em branco; o service worker é o único jeito grátis de mostrar algo antes de o servidor responder |
| 2026-10-22 | Dois leiautes ao mesmo tempo: NT 009 (`xsd/v1_01_nt009`) na homologação e o anterior (`xsd/v1_01`) na produção, escolhidos por `LEIAUTE_POR_AMBIENTE` | A Produção Restrita passou à NT 009 em 20/10/2026 (finNFSe obrigatório em infDPS: a DPS antiga é recusada no XSD) e a Produção ainda não tem data |
| 2026-10-22 | Produção troca sozinha para a NT 009 em 01/12/2026 00:00 (pelo `dhEmi` da DPS; `leiaute()` substitui `LEIAUTE_POR_AMBIENTE`), publicada antes da data | Data do comunicado do CGNFS-e de 20/10/2026; não depender de uma versão publicada na noite da troca |
| 2026-10-23 | Variáveis na descrição trocadas na montagem da DPS; variável desconhecida bloqueia a linha | Pedido do Iuri (estudo de funções): evita editar a tabela todo mês; um "{mes_atua}" impresso na nota seria pior que um erro |
| 2026-10-23 | Planilha das notas filtradas (uma linha por nota) lida do XML autorizado, sem aba de resumo | Pedido do Iuri: o valor que vale é o que a Sefin calculou; o resumo por competência não era necessário |
| 2026-10-27 | Tela de tributação na ordem e com os nomes do Emissor Nacional; serviço buscado na lista nacional (Anexos B e VIII); `cTribMun` só com 3 dígitos | Pedido do Iuri: quem emite já conhece o portal; códigos digitados errado geravam E0312 e recusa no XSD |
| 2026-10-27 | Consulta do serviço na prefeitura (parametrização do ADN) só como aviso, nunca bloqueando | Antecipa a E0312, mas a rota não tem documentação oficial: uma resposta mal interpretada não pode impedir a emissão |
| 2026-10-27 | NFS-e achada pelo Id da DPS só é adotada se `dhEmi`, tomador e valor baterem com a DPS enviada; senão a nota fica rejeitada e o lote para | Outro sistema emitindo com o mesmo CNPJ e série fez a 0.1.0 registrar notas de outros clientes como emitidas (as notas pedidas nunca saíram) |
| 2026-10-28 | Cobrança no fim do teste só com o aceite do administrador no app; sem aceite, suspensão como num cancelamento e "Continuar e assinar" a qualquer momento | Pedido do Iuri: ninguém deve ser cobrado sem saber; o painel marca a assinatura no Stripe para acabar no fim do teste |
| 2026-10-28 | DANFSe gerado só no download (individual e ZIP em partes); PDFs já gravados mantidos; imagens do PDF sem ASCII85; "Selecionar todas as N do filtro" na aba Emissões baixa o ZIP por `GET` com os filtros (download do navegador, direto para o disco) | Pedido do Iuri: o PDF (~148 KB) era ~3/4 do espaço por nota no volume de 1 GB da hospedagem; o XML basta para refazê-lo |
| 2026-10-29 | Confirmar durante o teste não cobra na hora: a primeira cobrança fica para o fim do teste; suspensa, a instância fica 20 dias só para consulta (eram 15) | Pedido do Iuri: cobrar dias antes do fim do teste não está certo; mais prazo para quem não pagou |
| 2026-10-29 | Suspensa, a instância fica 35 dias só para consulta antes de desligar (eram 20); no último dia do teste sem confirmação o painel manda um e-mail pedindo para confirmar | Pedido do Iuri: o emissor costuma ser aberto uma vez por mês; quem não abre o app no fim do teste não veria o aviso |
| 2026-10-29 | "Continuar e assinar" para toda instância suspensa (mensalidade em aberto paga com o cartão salvo, assinatura nova com o mesmo cartão; recusado = link do Stripe `pagar_url`, só https de stripe.com); desligada, o painel mostra no endereço uma página para religar por 90 dias | Pedido do Iuri: o cliente precisa conseguir voltar em qualquer caso |
| 2026-10-31 | Ícone de atualizações com a linha do tempo das versões; na instalação pelo `iniciar.bat`, "Atualizar agora" e atualização automática ao iniciar (código da tag, backup do banco e do código, `data` intocada); Docker só mostra o comando; hospedagem sem aviso | Pedido do Iuri; o contêiner precisaria do Docker do computador para se atualizar, risco desnecessário |
| 2026-11-03 | Distribuição do ADN sempre com `cnpjConsulta` = CNPJ do prestador | O ADN passou a recusar a consulta sem ele (REJEICAO sem código) em produção e na Produção Restrita |
| 2026-11-03 | Licença **AGPL-3.0-only** (`LICENSE`, `pyproject.toml`, `package.json`), sem arquivo de marca; `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md` (falhas por e-mail, não em relato público) e modelo de PR | Escolha do Iuri: uso livre e sem garantia; quem hospedar uma versão modificada precisa abrir o código dela |
| 2026-11-05 | Recusa da Sefin na homologação leva um `aviso` (cadastro da Produção Restrita incompleto; erros de cadastro como E0120/E0084 podem não acontecer em produção), também nas emissões já gravadas (`Emissao.erro()`); dicas para E0120 e E0084 | Pedido do Iuri: um cliente ficou parado na homologação com E0120/E0084 e outro só emitiu depois de passar a produção |
| 2026-11-06 | Dicas para E0116, E1235 e para os erros do leiaute conferido no sistema (pelo campo); dica de inscrição municipal antes da de município; notas já recusadas mostram a dica atual; endereço com caractere nulo responde 404 | Pedido do Iuri: explicar melhor os erros vistos nos clientes (E0116 em produção, E0120 com dica de município errada); robôs geravam centenas de erros 500 no log |
| 2026-11-09 | Várias empresas (CNPJs) na mesma instalação, cada uma com o A1 dela ou por procuração (certificado do procurador); isolamento por filtro automático do ORM; clientes por empresa com opção de compartilhar; desligado na hospedagem até o Iuri pedir (lá: 3 CNPJs no preço, R$ 14,90 por CNPJ a mais) | Pedido do Iuri: escritórios emitem por vários clientes; a procuração eletrônica para a NFS-e por API passou a valer em 01/11/2026 |
| 2026-11-12 | Tipo de imunidade, exigibilidade suspensa, benefício municipal e grupos de diferimento/tributação regular do IBS/CBS na tributação; descontos, pedido e informações complementares só na nota avulsa; exportação, tomador no exterior, obra, evento, dedução da base, intermediário, destinatário e NFS-e referenciada só na nota avulsa; compra governamental na tributação (o tomador estrangeiro não vai para o cadastro) | Pedido do Iuri: opções do leiaute que a tela não oferecia ou mandava incompletas (imunidade sem o tipo) |
| 2026-11-15 | Importar o relatório NF/RPA da Shopee na tabela (uma linha por marca) e, depois, uma API `/api/v1` com tokens por empresa (só o administrador cria), incluída na hospedagem; primeiro conector de entrada: Asaas | Plano da thread "Planejar API de integração do emissor": para NFS-e, o que pesa é cobrança (Asaas, Stripe) e o afiliado PJ da Shopee, não venda de produto |
| 2026-11-15 | API `/api/v1` só por token (cookie ignorado), token preso a uma empresa e um ambiente; referência externa contra duplicidade; webhooks assinados (HMAC) com retentativa até 24 h; na hospedagem, webhook só https e fora da rede interna | Pedido do Iuri; integrar sem abrir brecha na tela (CSRF, X-Empresa) nem mandar teste para produção; o webhook não pode virar ponte para dentro da máquina |
| 2026-11-15 | Conector do Asaas: aviso gravado e respondido na hora, nota feita em segundo plano com a cobrança como referência externa; estorno não cancela sozinho; sandbox só em homologação | Pedido do Iuri (primeiro conector); o Asaas repete avisos e pausa a fila se demorarem; cancelar nota é decisão da pessoa |
| 2026-11-15 | Conector da Stripe: webhook criado pelo emissor quando há endereço público, corpo assinado conferido, nota por fatura paga ou Checkout pago sem fatura | Pedido do Iuri; a fatura cobre assinaturas e o Checkout com fatura, então um pagamento nunca vira duas notas |
| 2026-11-15 | Frontend segue os guias do Chrome (Modern Web Guidance): diálogos nativos, popovers, `:user-invalid`, fontes em rem | Pedido do Iuri: usar o que o navegador já faz (foco, Esc, camada superior, acessibilidade) em vez de código próprio |
| 2026-11-16 | PIS/COFINS retidos somados à CSLL em `vRetCSLL` (Contribuições Sociais - Retidas); o campo da tela é só o % da CSLL | Pedido do Iuri: a Sefin só tira do líquido o que vai no `vRetCSLL` e uma nota real saiu com o líquido maior que a prévia |
| 2026-11-17 | Contribuições Sociais - Retidas: soma automática por padrão, com a opção de digitar o percentual retido de fato na tributação | Pedido do Iuri: o Emissor Nacional deixa o campo livre porque o tomador pode reter só parte |
| 2026-11-16 | `.env.example` comentado (o compose lê `.env` se existir) e `EMISSOR_PUBLICO=1`, que liga as proteções de servidor público (webhook só https fora da rede interna, primeiro acesso sempre com código) sem o limite de empresas da hospedagem; IP real atrás de proxy pelo `FORWARDED_ALLOW_IPS` do uvicorn | Pedido do Iuri: quem hospedar o app por conta própria precisa saber o que configurar; antes essas proteções só valiam com `FLY_APP_NAME` |
| 2026-11-16 | Modo escuro seguindo o sistema, com escolha Automático/Claro/Escuro por navegador em Minha conta; produção em claro sobre escuro | Pedido do Iuri; guias do Chrome (escolha numa tela de ajustes, não um botão fixo no topo); o aviso de produção precisa continuar o mais forte também no escuro |
| 2026-11-17 | "Arredondar os centavos sempre para cima" por imposto (`arredondar_cima`: IRRF, CSLL, CP, contribuições digitadas e a parte retida de PIS/COFINS somada no `vRetCSLL`), desligado por padrão; `vPis`/`vCofins` continuam meio para cima | Pedido do Iuri; a Sefin exige `vPis`/`vCofins` = base x alíquota (E0694/E0696), os retidos só precisam ficar abaixo do valor |
| 2026-11-17 | Preferências por usuário no servidor (`usuario.preferencias_json`): aviso do 2FA dispensado e ordem das colunas da tabela (arrastar); tributação da aba trocada pela barra da tabela; cópia de nota emitida e histórico discreto (ícone) na nota avulsa, sem copiar obra/evento; excluir da lista de emissões as notas não emitidas (recusada, não enviada ou erro sem Id da DPS; a com erro depois do envio pede "Verificar na Sefin" antes), mantendo o XML da DPS e os logs; nome da tributação padrão em `configuracao.tributacao_padrao_nome` (vazio = "Tributação padrão"; sem repetir o nome de outra) e "Copiar" em cada tributação (abre uma nova com os mesmos campos) | Pedido do Iuri (melhorias da emissão) |
| 2026-11-25 | Locação de imóveis (99.03) pelo grupo `imovel` da NT 009, na planilha (colunas do imóvel na aba com tributação de locação) e na nota avulsa; valor da nota = parte do locador, parcelas fora da base digitadas pelo valor total; uma unidade por nota; planilha das notas com base, IBS e CBS | Pedido do Iuri: notas de aluguel obrigatórias em 01/01/2027 (eram 01/12/2026) e um cliente que emite ~60 por mês em lote |
| 2026-12-02 | Tributações e clientes lidos das notas no ADN de produção (onboarding e Configurações), com cursor próprio, 2 min entre leituras, 24 h para reler tudo e nunca junto da sincronização; nada das notas é gravado | Pedido do Iuri: configurar sem juntar XMLs; o ADN não documenta limite, então o sistema se limita sozinho |
| 2026-12-04 | "Importar notas" na aba Emissões: notas já emitidas lidas no ADN de produção e gravadas como autorizadas (origem `adn`), cadastrando os clientes por padrão; desligado na hospedagem | Pedido do Iuri: ver no sistema o histórico emitido pelo portal ou por outro programa; na hospedagem o volume é pequeno |
| 2026-12-03 | Filtros avançados das notas atrás de um botão e pesquisa nas notas de várias empresas (seletor marcado só com a aberta); sem etiquetas; cancelar notas de outra empresa só abrindo a empresa dela | Pedido do Iuri (referência de "pesquisa avançada" de outro site); escritórios com procuração procuram notas de vários clientes |
| 2026-11-27 | Escolher "sou procurador da empresa" já na configuração inicial e em Configurações → Certificado digital, com uma empresa só; desligado na hospedagem por `EMISSOR_PROCURACAO` | Pedido do Iuri: numa instalação própria não dava para começar como procurador; na hospedagem liga quando ele pedir |
| 2026-11-22 | Logo nova: três folhas em lote (#B3E0F3, #66C1E7, #0098D7) com a grade vazada atravessando as três e o canto dobrado preto (claro no escuro); `logo.svg`, `Logo` em `ui.tsx`, `sw.js`, `favicon.png` e `docs/img/logo.png` | Pedido do Iuri: a anterior parecia básica; conceito gerado no Higgsfield e redesenhado à mão |
| 2026-11-26 | Terceiro leiaute (`v1_01_nt009_20261124`) só para a homologação desde 25/11; produção segue no pacote de 20/10 a partir de 01/12 | A Produção Restrita trocou o pacote em 25/11 (indDest obrigatório em infDPS) e a DPS antiga passou a ser recusada; não há pacote de produção publicado para saber qual vale em 01/12 |
| 2026-11-26 | Homologação de volta ao pacote de 20/10 | A Produção Restrita recusou indDest em infDPS (E1235) numa instância de cliente: o pacote de 24/11 ainda não vale lá |
| 2026-11-28 | Consulta `/dps` repetida só com os 42 dígitos quando a Sefin responde E2400 | A Produção Restrita passou a recusar o Id com "DPS" na consulta (checagem diária, só leitura); sem isso uma nota emitida com a resposta perdida ficaria como recusada |
| 2026-11-27 | Homologação no pacote de 24/11 e, num E1235 sobre o indDest, a mesma DPS reenviada no outro pacote da NT 009 (homologação e produção) | Horas depois a Produção Restrita passou a exigir o indDest: a Sefin troca de pacote sem aviso, e acertar a versão a cada troca deixa os clientes parados |
| 2026-12-08 | Leiaute 1.02 da NT 009 só como mais um pacote a tentar depois de um E1235 (DPS e cancelamento); padrão de cada ambiente intocado; chave com letras nas posições 46-49 aceita | A produção ainda aceitava a 1.01 em 08/12 e o XSD/endpoints da 1.02 não foram publicados; a Produção Restrita recusaria a 1.01 (relatos e o PR #125 de Ícaro Gaspar) |
| 2026-12-08 | E0120 na homologação: a mesma DPS reenviada sem a inscrição municipal, sem mudar as configurações | Pedido do Iuri: o cadastro da Produção Restrita é incompleto e a pessoa não devia ter de apagar a inscrição (que a produção pode exigir) |
| 2026-12-09 | `iniciar.bat` sem `pause` na preparação: tenta de novo sozinho, abre com a página anterior se a nova não sair e registra tudo em `data/logs/iniciar.log`; `popd` antes de cada recomeço | Numa instalação aberta por tarefa agendada (sem janela), o build falhou depois de "Atualizar agora" e o sistema ficou fora do ar sem ninguém ver o erro |
| 2026-12-10 | Competência e informações adicionais como colunas opcionais da tabela (escondidas por padrão, ligadas pelo usuário ou pela importação) e competência na nota avulsa; competência futura bloqueia, outro mês só avisa; variáveis seguem a competência | Pedido do Iuri: um cliente precisa emitir com outra competência e informações complementares por nota, vindas da planilha |
| 2026-12-18 | Tomador no exterior e valor na moeda estrangeira como colunas da tabela (aba de exportação), sem cadastro de clientes estrangeiros | Pedido do Iuri: um cliente emite para o exterior em quantidade; antes só pela nota avulsa |
| 2026-10-22 | Cada PR (do próprio repositório) publica a imagem `:pr-N` e move a `:dev`, que cada release também move; a instância `teste` da hospedagem segue a `:dev` (canal dev do painel) | Pedido do Iuri: conferir mudanças de tela na instância de testes antes de publicar a release para os clientes |
