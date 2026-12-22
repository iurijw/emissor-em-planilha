# Servidor, segurança, autenticação e atualizações

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Backend

- **FastAPI + Uvicorn**, processo único servindo API e frontend estático (build do Vite).
  Bind em `0.0.0.0:8000` para acesso na rede local.
- **SQLite** (arquivo em `data/`) via SQLModel. Modelos (`table=True`): `Configuracao` (uma por empresa:
  padrões fiscais, ambiente, série, próximo nDPS), `CertificadoDB`, `Cliente`, `Tributacao`, `Aba`, `LinhaTabela`, `Lote`,
  `Emissao`, `EventoNFSe`, `SincronizacaoADN`, usuários/sessões/convites/auditoria, `UsuarioEmpresa`, `Instancia`,
  `TokenApi`, `Webhook`/`EntregaWebhook`, `ConectorEntrada`/`EventoEntrada` e `Migracao`.
- **uv** gerencia Python (3.12 fixado em `.python-version`) e dependências (`uv.lock` versionado).
- **Fila de emissão:** um worker em thread de background processa as notas **sequencialmente**
  (evita rate-limit e mantém a numeração previsível). Progresso para o frontend por
  **polling** de `GET /api/lotes/{id}` (~1 s) — mais simples e robusto que SSE numa rede local.
- **Idempotência / numeração:** o `nDPS` é reservado em transação **antes** do envio e nunca
  reaproveitado. Em timeout/erro de rede/5xx, antes de reenviar consulta `GET /dps/{idDps}`;
  se a NFS-e já existe, recupera pela chave. Isso impede nota em duplicidade.
- **Datas:** `dhEmi` = agora em America/Sao_Paulo (com offset, ex. `-03:00`) menos uma pequena
  margem para relógio (evita "data de emissão posterior ao processamento"); `dCompet` = data de `dhEmi`, salvo competência informada
  (ver `planilha.md`).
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

## Logging (diagnóstico)

- Logs estruturados **JSON Lines** em `data/logs/emissor.jsonl` (rotação diária, 30 dias) +
  console legível.
- Todo request HTTP recebe `request_id`; toda emissão recebe `lote_id`/`emissao_id`.
- Para cada chamada à Sefin: URL, ambiente, método, status, tempo, corpo de resposta completo,
  XML da DPS (assinado) e resposta decodificada gravados também em `data/logs/sefin/<emissao_id>/`.
- **Nunca** logar senha do certificado, chave privada ou PFX.
- Erros do frontend são enviados para `/api/logs/cliente` e entram no mesmo log.
- Botão "Baixar arquivo de diagnóstico" (Configurações) gera ZIP com logs + config (sem segredos).

## Segurança

- Certificado PFX e senha **criptografados em repouso** (Fernet); chave em `data/secret.key`
  (fora do git). PFX nunca é devolvido pela API; só metadados (titular, CNPJ, validade).
- **Login obrigatório** (ver "Autenticação"); `EMISSOR_IPS_PERMITIDOS` continua como camada extra na rede local.
- Chave Fernet em `EMISSOR_SECRET_KEY` quando definida (hospedagem: segredo do Fly, um backup do volume sozinho não
  abre o certificado); senão `data/secret.key`.

## Autenticação (2026-10-10)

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
- **Avisos e conversa com o suporte** (2026-11-26, `suporte.py`, `components/AvisosConversa.tsx`): com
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

## Versão e atualizações (2026-10-31)

Ícone de seta no topo (`components/Atualizacoes.tsx`, ao lado do lugar reservado para a ajuda) que abre a linha do
tempo das versões: as novas em cima, "Sua versão" marcada, as antigas apagadas. Fica azul com um ponto quando há versão
nova. Mockups escolhidos: ícone A + linha do tempo A.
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
- **Abertura sem janela** (2026-12-09): numa instalação aberta por tarefa agendada ("executar estando
  o usuário conectado ou não"), a janela do `iniciar.bat` fica oculta. Depois de "Atualizar agora" para a 0.26.0, o
  `npm run build` falhou (motivo perdido) e o `.bat` ficou parado no `pause`, com o sistema fora do ar. Agora a página
  é gerada em `frontend/dist-nova` e só toma o lugar da `dist` quando fica pronta (`dist-anterior` durante a troca);
  página ou dependências que falham são tentadas de novo (30 s, 30 s e depois a cada 5 min, sem `pause`); a partir da
  segunda tentativa, com as dependências em ordem e a página anterior inteira, o sistema abre com ela (a página volta a
  ser gerada na abertura seguinte). A saída do `npm ci`, do build e do `uv sync` e uma linha por passo vão para
  `data/logs/iniciar.log` (o `emissor-atualizar` também grava lá, `_avisar`), que entra no arquivo de diagnóstico e
  recomeça ao passar de 1 MB. Cada recomeço faz `popd` antes: o `pushd` de caminho UNC cria uma letra de unidade, e sem
  o `popd` cada recomeço prendia uma letra nova (Z:, Y:, X:...).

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
