# Frontend

> Parte da documentação de desenvolvimento (índice no `CLAUDE.md` da raiz). Datas = quando o assunto entrou ou mudou.

## Frontend (F4)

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
- **Enter vai para a direita** (2026-12-02): depois de digitar numa célula, Enter leva à célula da direita
  (na última coluna, à primeira da linha de baixo), como o Tab. A grade move para baixo sozinha; `aoTerminarEdicao`
  (`onFinishedEditing`) troca a seleção no mesmo ciclo. Com faixa selecionada (preencher várias) fica o padrão.
- **Gerenciadores de senhas** (2026-12-11, issue #134: o Enpass não preenchia o login): todo campo das telas de acesso tem
  `id` e `name` além do `autocomplete` (`username`, `current-password`, `new-password`, `one-time-code`); trocar a senha
  e ligar/desligar o 2FA levam o e-mail num campo `username` escondido no mesmo `<form>`; no passo do código do 2FA o
  e-mail e a senha ficam `readOnly` (não `disabled`). Senhas que não são de login (certificado, chaves do Asaas/Stripe)
  usam `SEM_GERENCIADOR_DE_SENHAS` (`ui.tsx`). O job `acesso` do CI roda `frontend/scripts/formularios-de-acesso.mjs`:
  sobe o sistema vazio e confere cada tela no Chromium **completo** (`channel: "chromium"`; o headless-shell não gera os
  avisos de formulário do Chrome, `Audits.issueAdded`). Campo novo numa tela de acesso → `id`/`name` e uma linha no script.
- **Barra da tabela** (2026-12-12; plano https://claude.ai/artifact/WxgbxUNohxX9U1fG3QZoEV, proposta A):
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
- **Contas e largura das colunas** (2026-12-01): célula de valor (e as de valor do imóvel) aceita
  `=300+23+52` como no Excel: `avaliarConta` em `format.ts` (analisador próprio, nunca `eval`; + - * / e parênteses,
  vírgula decimal, "1.000" = mil, `x`/`×` multiplicam) e guarda o resultado em `valor`; desde 2026-12-03 a conta
  digitada fica em `linha_tabela.valor_conta` e volta ao editar a célula (só na coluna Valor); conta inválida fica como texto em
  vermelho. `parseValor` entende o "=", então a nota avulsa também aceita. As colunas passaram a ter largura ajustável
  (`onColumnResize`), com a alça ↔ desenhada na borda direita de cada título (`desenharTitulo`, acende com o mouse);
  larguras por usuário em `preferencias.larguras_colunas_tabela` (70–900 px; "Voltar as colunas ao original" limpa).
- Tabela salva sozinha (debounce 500 ms, fila sequencial de PUTs); CNPJs novos são consultados automaticamente
  (uma vez por sessão) e preenchem o nome só se estiver vazio — **o nome da tabela prevalece** sobre o da Receita.
- `index.html` servido com `Cache-Control: no-cache` (atualizações chegam aos navegadores; `/assets` tem hash).
  Aba aberta antes de uma atualização pede o arquivo antigo da tela de emissão (carregada à parte), que sumiu
  ("Failed to fetch dynamically imported module", 26/11/2026): `versaoNova.tsx` recarrega a página uma vez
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

## Frontend

- **Vite + React + TypeScript**, TanStack Query para dados do servidor.
- Grade tipo Excel: **Glide Data Grid** (MIT, canvas, seleção em faixa, copiar/colar,
  alça de preenchimento, milhares de linhas).
- Telas: Onboarding (wizard) → Tabela de emissão → Emissões → Clientes → Configurações.
- **Ambiente sempre visível** (selo "HOMOLOGAÇÃO"/"PRODUÇÃO") e confirmação antes de emitir
  mostrando quantidade, total em R$ e ambiente.
- **Erros explícitos:** cada linha rejeitada mostra código Sefin, mensagem original, campo e
  uma explicação/sugestão em português; nenhum erro "genérico" sem detalhe.
