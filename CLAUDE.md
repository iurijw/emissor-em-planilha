# Emissor em Planilha — Emissão de NFS-e Nacional em massa

Sistema web para emitir NFS-e do **Padrão Nacional** (Sefin Nacional) em lote a partir de uma planilha, com o
certificado digital A1 do prestador guardado no servidor. Público: quem emite muitas notas de serviço recorrentes.
Roda na rede local (`iniciar.bat` ou Docker) ou hospedado (uma máquina por cliente, painel no repositório da hospedagem).

Este arquivo tem só o essencial. O detalhe de cada assunto está em `docs/desenvolvimento/` (tabela no fim): **leia o
arquivo do assunto antes de mexer nele**. Decisão nova ou alterada → uma linha em `docs/desenvolvimento/decisoes.md` e o
detalhe no arquivo do assunto; se ela muda uma regra ou armadilha listada aqui, atualize aqui também.

## Regras de trabalho

- **Nenhum dado real no repositório** (código, docs, testes, commits, PRs, novidades): nada de nomes ou dados de
  clientes, de instâncias ou de pessoas. `temp/` (XMLs reais) e `data/` nunca vão para o git. Fixtures só fictícias:
  prestador `11.444.777/0001-61`, tomador `11.222.333/0001-81`, CPF `529.982.247-25`, município 4205407.
- **Antes de qualquer mudança fiscal ou de leiaute** (XSD, códigos, regras de validação, rotas da Sefin): conferir na
  documentação do gov.br que **cada ambiente** (Produção Restrita e Produção) já aceita a mudança e desde quando. A Sefin
  troca de pacote sem aviso; ver `historico-leiaute-sefin.md`.
- Commits em português, no imperativo, ao fim de cada unidade testada; autor igual ao dos commits anteriores.
- PRs não mexem na versão (`pyproject.toml`, `uv.lock`) nem em `backend/src/emissor/data/novidades.md`: isso é feito
  só no PR que publica a versão. Versão nova → seção `## X.Y.Z (DD/MM/AAAA)` em `novidades.md`, curta e para quem usa
  (`test_novidades_tem_a_versao_atual` e o workflow "Publicar versão" recusam sem ela).
- Código e identificadores em inglês quando genéricos; termos fiscais com o nome do leiaute (`nDPS`, `cTribNac`...).
  Textos da interface em português.
- Telas novas ou alteradas seguem os guias do Chrome (Modern Web Guidance) e os tokens de cor do `styles.css`; ver
  `frontend.md`.

## Comandos

- Testes: `cd backend && uv run pytest -q` · Lint/format: `uv run ruff check src tests && uv run ruff format src tests`.
- Tipos do frontend: `cd frontend && npx tsc --noEmit -p tsconfig.json`; build: `npm run build` (gera `frontend/dist`,
  servido pelo backend); dev: `npm run dev` (Vite em :5173, proxy de `/api` para :8000).
- Rodar: `cd backend && uv run emissor` → `http://<servidor>:8000`. Para o usuário, **só `iniciar.bat` ou
  `docker compose up -d`** (um ponto de entrada por plataforma).
- Testes ponta a ponta (`tests/test_ponta_a_ponta.py` + `tests/sefin_simulada.py`): Sefin/ADN simulados que conferem a
  DPS como a real. **Rota nova → uma chamada em `test_todas_as_rotas`** (falha com rota sem teste ou erro 500).
  Erro novo da Sefin → também na simulação.
- CI (`.github/workflows/testes.yml`): ruff + pytest, build do frontend e o job `acesso` (formulários de login no
  Chromium completo, `frontend/scripts/formularios-de-acesso.mjs`: campo novo numa tela de acesso → `id`/`name` e uma
  linha no script).
- Diagnóstico de certificado e mTLS, só leitura: `uv run python -m emissor.nfse.diagnostico --pfx x.pfx [--producao]`.

## Arquitetura

- **Backend:** FastAPI + Uvicorn num processo (API em `/api`, tela estática), SQLite via SQLModel, `uv` (Python 3.12).
  Worker em thread que emite **uma nota por vez**; progresso por polling de `GET /api/lotes/{id}`.
- **Núcleo fiscal próprio** em `backend/src/emissor/nfse/` (lxml, signxml, httpx com mTLS, cryptography, reportlab):
  nenhuma biblioteca pronta cobre a DPS 1.01 + DANFSe da NT 008 com licença permissiva.
- **Frontend:** Vite 6 + React 18 + TypeScript + TanStack Query; grade Glide Data Grid (canvas).
- **Login obrigatório** (Argon2id, sessão em cookie, TOTP, papéis admin/operador por empresa, auditoria); `/api/v1` só
  por token. Certificado e senha cifrados com Fernet.
- **Hospedagem:** imagem `ghcr.io/iurijw/emissor-em-planilha` (PR → `:pr-N` e `:dev`; release → `:X.Y.Z`). Recursos
  ligados por variável (`EMISSOR_LIMITE_EMPRESAS`, `EMISSOR_PROCURACAO`, `EMISSOR_IMPORTAR_NOTAS`, `EMISSOR_SUSPENSO`...)
  ficam desligados na hospedagem até o painel ligar. Código de cobrança e do painel não entra neste repositório.

```
backend/src/emissor/
├─ nfse/        constants (ambientes, leiautes e pacotes), dps_builder, signer, xsd, client (Sefin/ADN),
│               emissao (envio anti-duplicidade), eventos, errors (mensagens + dicas), codes, xml_reader, danfse/, xsd/
├─ services/    emissao (fila), tabela, clientes, tributacao, parametros e regras_prefeitura, eventos, webhooks,
│               conectores, bens (cadastro para locação), importacao_adn, notas_adn, relatorio, variaveis, competencia
├─ api/         app.py (middleware de sessão, CSRF, empresa) + routes_*; routes_api_v1 (API de integração)
├─ auth.py, empresas.py (isolamento por empresa), db.py (migrações), atualizacoes.py, data/ (tabelas versionadas)
frontend/src/   api.ts, ui.tsx, styles.css, pages/, components/
data/           (gitignored) emissor.db, certificados cifrados, xml/, logs/
```

## Armadilhas que continuam valendo

Emissão e Sefin:
- **Nunca duplicar nota:** o `nDPS` é reservado antes do envio e nunca reaproveitado; em timeout/5xx consulta-se
  `GET /dps/{id}` e reenvia-se a **mesma** DPS (mesmo Id, número e `dhEmi`). A NFS-e achada só é adotada se `dhEmi`,
  tomador e valor baterem (`conferir_mesma_dps`); senão E0014 e o lote para.
- **Leiaute:** a produção parte da 1.01 (`xsd/v1_01`); num **E1235** a mesma DPS é remontada e reenviada nos outros
  pacotes (NT 009 de 20/10, de 24/11 e a 1.02, que na produção vai por `https://sefin.nfse.gov.br/v2`) e o aceito vale
  até reiniciar (`pacotes_alternativos`/`usar_pacote`). Validação de DPS/NFS-e guardadas tira o leiaute do documento.
  Exceção: na produção a locação (99.03, 99.04.01) vai sempre na 1.02 pelo `/v2` (`leiaute_proprio`) e não mexe no pacote.
- Série da DPS na faixa de API (1–49999; 70000+ é do Emissor Web, E0010). Id = `DPS`+cMun(7)+tpInsc(1)+inscrição(14)+
  série(5)+nDPS(15).
- Assinatura: RSA-SHA256, exc-c14n sem comentários, enveloped no `Id` de `infDPS`, sem prefixo de namespace (E1228).
  Se a Sefin recusar a assinatura, trocar `C14N` em `nfse/signer.py` para C14N 1.0 inclusiva e registrar.
- Respostas especiais: E2400 na consulta `/dps` → repetir só com os 42 dígitos; E0120 só na homologação → reenviar sem
  `IM`; E0715 por revogação não conferida → reenviar após 10 s e 20 s; recusa do certificado no TLS 1.3 chega na
  primeira leitura (`_alerta_de_certificado`); E2214 na distribuição do ADN = o ADN não acessou a LCR (passageiro, não
  é o certificado). Erros da Sefin vêm em formatos variados: normalizar em `errors.py`.
- Recusa por esquema (`rejeitada`) não interrompe o lote; erro de certificado, Sefin fora do ar ou resposta ambígua
  interrompe (restantes `nao_enviada`).
- ADN: `cnpjConsulta` = CNPJ da empresa sempre; sem limite documentado, então 1 s entre páginas, 2 min entre leituras e
  uma leitura do ADN por vez (sincronização, importação de tributações e de notas).
- Cancelamento (evento 101101): `CNPJAutor` = CNPJ da empresa, também por procuração (E0813); sai na versão da nota.
- Tributos: `vRetCSLL` = CSLL + PIS + COFINS retidos (a Sefin só tira do líquido o que vai ali); `pAliq` do ISS só
  quando a Sefin exige (E0621); CST do IBS/CBS = 3 primeiros dígitos do `cClassTrib` (E0959).
- `TSString` só aceita Latin-1 sem quebra de linha (`limpar_texto`); `xDescServ` aceita quebras.
- DANFSe gerado no download a partir do XML (NT 008 v1.02), nunca gravado na emissão.

Código:
- **Isolamento por empresa:** o ORM filtra toda consulta por `empresa_id` (`empresas.py`); ver todas só com
  `.execution_options(todas_empresas=True)`. Sem empresa no contexto com mais de uma empresa → erro, nunca a 1.
- Coluna nova em tabela existente → `db._acrescentar_colunas` (`ALTER TABLE ADD COLUMN`, aceitando nulo); o
  `create_all` não altera tabelas.
- Datas no SQLite em hora local sem fuso (`NaiveDatetime`); `dhEmi` em America/Sao_Paulo com offset.
- Listas de códigos de `codes.py` são comparadas com o XSD (`test_listas_de_codigos_iguais_ao_xsd`).
- `data/servicos_nacionais.json`: regerar com `backend/scripts/servicos_nacionais.py` quando os Anexos B ou VIII mudarem.
- Grade: colagem própria (`clipboardData`, a API de clipboard não existe em HTTP); com `onCellsEdited` a grade não
  chama `onCellEdited`; exige `<div id="portal">`.
- Nunca logar senha, chave privada ou PFX. Erros HTTP sempre `{mensagem, detalhes}`; 500 leva `request_id`.

## Onde está cada assunto (`docs/desenvolvimento/`)

| Arquivo | Assunto |
|---|---|
| `nucleo-fiscal.md` | bibliotecas avaliadas, fatos do leiaute, Id/série/assinatura, módulo `nfse/`, DANFSe, padrões do onboarding |
| `emissao-e-eventos.md` | estados da emissão, anti-duplicidade, tabela de rotas da API da tela, Shopee, cancelamento e ADN, verificação e pendências |
| `tributacao.md` | tributações e abas, nota avulsa, IBS/CBS, alíquotas e retenções, código do serviço, regras da prefeitura, opções fiscais, leitura das tributações no ADN |
| `planilha.md` | variáveis da descrição, planilha das notas, colunas opcionais (competência, informações adicionais), tomador no exterior |
| `locacao-de-imoveis.md` | locação de imóveis (99.03, grupo `imovel`) |
| `locacao-de-bens-moveis.md` | locação de bens móveis (99.04.01, grupo `bensMoveis`), tabela NCM |
| `cadastro-de-bens.md` | página Bens (imóveis e equipamentos), coluna do bem na planilha, estrangeiro na aba de locação |
| `empresas-e-procuracao.md` | várias empresas, isolamento, certificados, procuração |
| `api-e-integracoes.md` | API `/api/v1`, tokens, webhooks, conectores do Asaas e da Stripe |
| `frontend.md` | identidade visual, grade, guias do Chrome, modo escuro, cabeçalho, service worker |
| `servidor-e-seguranca.md` | backend, logging, segurança, autenticação, atualizações, `iniciar.bat` e Docker |
| `historico-leiaute-sefin.md` | histórico do status e de cada troca de pacote da Sefin (NT 009, 1.02) |
| `decisoes.md` | registro de decisões que ainda valem |
