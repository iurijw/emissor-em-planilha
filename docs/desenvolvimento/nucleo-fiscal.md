# Núcleo fiscal: bibliotecas, leiaute, assinatura e DANFSe

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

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

## Fatos técnicos confirmados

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

## Achados da F1 (2026-09-23)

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

## Módulo fiscal (`backend/src/emissor/nfse/`)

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

## DANFSe (`backend/src/emissor/nfse/danfse/`) — decisões da F2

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

## Padrões que o onboarding extrai dos XMLs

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
