# API de integração, webhooks e conectores

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## API de integração e webhooks (2026-11-15)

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
- **Documentação** (`api/docs_v1.py`, 2026-11-26): texto de abertura (primeiros passos com curl,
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
