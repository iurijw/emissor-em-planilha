// CSS da grade junto com ela: só baixado quando a tela de emissão abre.
import "@glideapps/glide-data-grid/dist/index.css";
import {
  CompactSelection,
  DataEditor,
  GridCellKind,
  type DataEditorRef,
  type DrawHeaderCallback,
  type EditableGridCell,
  type GridCell,
  type GridColumn,
  type GridSelection,
  type Item,
  type ProvideEditorCallbackResult,
  type ProvideEditorComponent,
  type TextCell,
  type Theme,
} from "@glideapps/glide-data-grid";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, baixar, type Aba, type Bem, type Cliente, type ColunaOpcional, type ColunaTabela, type GrupoLocacao, type Linha, type Status, type TipoBem } from "../api";
import { documentoValido, formatarDocumento, lerCompetencia, moeda, parseTSV, parseValor, repetirNaFaixa, soDocumento, STATUS_ROTULO } from "../format";
import { AbasPlanilha, EditorAba, useNomePadrao, useTributacoes } from "../components/Abas";
import { EditarBem } from "../components/Bens";
import { EditorBem, nomesDeBens } from "../components/EditorBem";
import { EditorNomeCliente, normalizarBusca } from "../components/EditorNomeCliente";
import { useBens } from "../components/EscolherBem";
import { NotaAvulsa } from "../components/NotaAvulsa";
import { VariaveisDialogo } from "../components/Variaveis";
import { BarraFerramentas, BotaoBarra, GrupoBarra, MenuBarra, type ItemMenu } from "../components/BarraFerramentas";
import { TributacaoDaAba } from "../components/TributacaoDaAba";
import { usePreferencias } from "../preferencias";
import { AmbChip, Dialogo, ErroCaixa, Gaveta, MensagensSefin, Spinner, StatusChip, useToast } from "../ui";
import { useEscuro } from "../tema";
import { EmissaoFluxo } from "./EmissaoFluxo";
import { ZonaArquivo } from "./Onboarding";

interface LinhaLocal extends Linha {
  chave: string; // identidade estável no cliente, inclusive antes de ter id no servidor
}

let seqChave = 0;
const novaChave = () => `l${++seqChave}`;
const vazia = (): LinhaLocal => ({ chave: novaChave(), nome: "", documento: "", valor: "", descricao: "" });

// A grade é desenhada em canvas: as cores não vêm do CSS, então há uma paleta para cada tema (as mesmas de styles.css).
const CORES_CLARO = {
  azulTexto: "#0079AD", grafite: "#56656F", grafiteClaro: "#8795A0", erro: "#C62F24", erroFundo: "#FDECEA", aviso: "#8A5A00",
};
const CORES_ESCURO = {
  azulTexto: "#5CC6F0", grafite: "#A0AFB8", grafiteClaro: "#74848E", erro: "#FF8A7E", erroFundo: "#34140F", aviso: "#F0BB55",
};
type Cores = typeof CORES_CLARO;
const TEMA_BASE: Partial<Theme> = {
  accentColor: "#0098D7",
  accentFg: "#FFFFFF",
  fontFamily: "'Archivo Variable', 'Segoe UI', sans-serif",
  baseFontStyle: "13px",
  headerFontStyle: "600 12px",
  editorFontSize: "13px",
  cellHorizontalPadding: 10,
  lineHeight: 1.4,
};
const TEMA_CLARO: Partial<Theme> = {
  ...TEMA_BASE,
  accentLight: "rgba(0, 152, 215, 0.13)",
  textDark: "#0B1014",
  textMedium: "#56656F",
  textLight: "#8795A0",
  textHeader: "#56656F",
  bgHeader: "#F4F8FA",
  bgHeaderHasFocus: "#E7F5FC",
  bgHeaderHovered: "#EDF4F7",
  borderColor: "#E1EBF0",
  horizontalBorderColor: "#E8F0F4",
  bgCell: "#FFFFFF",
  bgBubble: "#EEF3F6",
};
const TEMA_ESCURO: Partial<Theme> = {
  ...TEMA_BASE,
  accentLight: "rgba(0, 152, 215, 0.24)",
  textDark: "#E3EBEF",
  textMedium: "#A0AFB8",
  textLight: "#74848E",
  textHeader: "#A0AFB8",
  textBubble: "#E3EBEF",
  bgIconHeader: "#A0AFB8",
  fgIconHeader: "#0A1115",
  bgHeader: "#0D151A",
  bgHeaderHasFocus: "#0D2633",
  bgHeaderHovered: "#18232A",
  borderColor: "#233139",
  horizontalBorderColor: "#1B262D",
  bgCell: "#111A20",
  bgCellMedium: "#0D151A",
  bgBubble: "#1C2830",
  bgBubbleSelected: "#26343C",
  bgSearchResult: "#2D230C",
  drilldownBorder: "rgba(0, 0, 0, 0)",
  linkColor: "#5CC6F0",
};
const MONO = "'Martian Mono Variable', Consolas, monospace";

// Colunas de um grupo, depois das de sempre: as do imóvel ("loc:<chave>", só na aba com tributação de locação, 99.03)
// e as do tomador no exterior ("ext:<chave>", na aba de exportação ou quando alguma linha as usa).
type LocId = `loc:${string}` | `ext:${string}`;
// Colunas opcionais (escondidas por padrão; o botão "Colunas" liga): entram antes de "Última emissão" até o usuário
// arrastá-las para outro lugar.
type OptId = ColunaOpcional;
type ColId = ColunaTabela | LocId | OptId;
type Coluna = GridColumn & { id: ColId };
const ehLoc = (id: ColId): id is LocId => id.startsWith("loc:") || id.startsWith("ext:");
const grupoDe = (id: LocId): "locacao" | "exterior" => (id.startsWith("ext:") ? "exterior" : "locacao");
// Ordem de fábrica; cada usuário pode arrastar os títulos para outra (fica nas preferências dele).
const COLUNAS_PADRAO: Coluna[] = [
  { id: "nome", title: "Nome do cliente", width: 300 },
  { id: "documento", title: "CNPJ / CPF", width: 190 },
  { id: "valor", title: "Valor", width: 140 },
  { id: "descricao", title: "Descrição do serviço", width: 360, grow: 1 },
  { id: "situacao", title: "Última emissão", width: 230 },
];
const COLUNAS_OPCIONAIS: (Coluna & { id: OptId; explicacao: string })[] = [
  {
    id: "info_adicional",
    title: "Informações adicionais",
    width: 260,
    explicacao: "Sai na nota em \u201cInformações complementares\u201d (até 2.000 caracteres). Aceita as variáveis da descrição.",
  },
  {
    id: "competencia",
    title: "Competência",
    width: 130,
    explicacao:
      "Data em que o serviço foi prestado: 15/11/2026, 11/2026 (dia 1) ou só o dia (15 = dia 15 deste mês). " +
      "Sem data, a competência é o dia da emissão. Não pode ser depois do dia da emissão.",
  },
];
const ehOpt = (id: ColId): id is OptId => id === "info_adicional" || id === "competencia";
const EDITAVEIS: ColId[] = ["nome", "documento", "valor", "descricao", "info_adicional", "competencia"];
const editavel = (id: ColId) => ehLoc(id) || EDITAVEIS.includes(id);
const POR_ID = new Map<ColId, Coluna>(COLUNAS_PADRAO.map((c) => [c.id, c]));
type OrdemId = ColunaTabela | OptId;

// Mesmas chaves e títulos das colunas da planilha (emissor/nfse/locacao.py, CAMPOS).
// O nome do bem no cadastro (página Bens) vem primeiro. "loc_identificacao" é o bem digitado na própria linha e
// "loc_outras" são as parcelas menos usadas: cada grupo aparece quando alguma linha o usa ou pelo botão "Colunas".
const COLUNAS_LOCACAO: {
  chave: string;
  title: string;
  width: number;
  numero?: boolean;
  obrigatorio?: boolean;
  grupo?: GrupoLocacao;
  exemplo: [string, string];
}[] = [
  // Ordem de importância (a mesma da planilha exportada): o imóvel, as parcelas mais comuns e o resto.
  { chave: "nome_bem", title: "Imóvel", width: 180, obrigatorio: true, exemplo: ["Apartamento 301", "Sala 2"] },
  { chave: "cep", grupo: "loc_identificacao", title: "CEP do imóvel", width: 120, obrigatorio: true, exemplo: ["88010-400", "88015-200"] },
  { chave: "logradouro", grupo: "loc_identificacao", title: "Endereço do imóvel", width: 240, obrigatorio: true, exemplo: ["Rua das Flores", "Avenida Rio Branco"] },
  { chave: "numero", grupo: "loc_identificacao", title: "Nº do imóvel", width: 100, exemplo: ["120", "45"] },
  { chave: "bairro", grupo: "loc_identificacao", title: "Bairro do imóvel", width: 160, exemplo: ["Centro", "Centro"] },
  { chave: "complemento", grupo: "loc_identificacao", title: "Complemento do imóvel", width: 160, exemplo: ["Ap 301", "Sala 2"] },
  { chave: "iptu", title: "IPTU", width: 110, numero: true, exemplo: ["180,00", ""] },
  { chave: "condominio", title: "Condomínio", width: 120, numero: true, exemplo: ["520,00", "350,00"] },
  { chave: "venc", title: "Vencimento", width: 120, exemplo: ["10", "5"] },
  { chave: "p_copropriedade", grupo: "loc_outras", title: "% copropriedade", width: 130, numero: true, exemplo: ["", "50"] },
  { chave: "v_tot_oper", grupo: "loc_outras", title: "Valor total do aluguel", width: 170, numero: true, exemplo: ["", "2.400,00"] },
  { chave: "insc_imob_fisc", grupo: "loc_identificacao", title: "Inscrição imobiliária", width: 170, exemplo: ["", ""] },
  { chave: "c_cib", grupo: "loc_identificacao", title: "CIB", width: 110, exemplo: ["", ""] },
  { chave: "emolumentos", grupo: "loc_outras", title: "Emolumentos", width: 120, numero: true, exemplo: ["", ""] },
  { chave: "redutor_social", grupo: "loc_outras", title: "Redutor social", width: 130, numero: true, exemplo: ["", ""] },
  { chave: "outras", grupo: "loc_outras", title: "Outras parcelas", width: 130, numero: true, exemplo: ["", ""] },
  { chave: "outras_descricao", grupo: "loc_outras", title: "Descrição das outras parcelas", width: 220, exemplo: ["", ""] },
];
// Tomador no exterior: mesmas chaves e títulos da planilha (emissor/nfse/exterior.py, CAMPOS). O nome continua na
// coluna "Nome do cliente" e o CNPJ/CPF fica vazio.
// `exigido`: a nota de quem mora fora não sai sem ele (_erros_tomador_exterior em services/emissao.py); o NIF pode dar
// lugar ao motivo e o valor na moeda, com a moeda em Real, é o da própria nota.
const COLUNAS_DO_EXTERIOR: { chave: string; title: string; width: number; numero?: boolean; exigido?: boolean; exemplo: [string, string] }[] = [
  { chave: "c_pais", title: "País do tomador", width: 150, exigido: true, exemplo: ["Estados Unidos", "PT"] },
  { chave: "nif", title: "NIF do tomador", width: 150, exigido: true, exemplo: ["98-7654321", "509876543"] },
  { chave: "c_nao_nif", title: "Motivo sem NIF", width: 140, exemplo: ["", ""] },
  { chave: "v_serv_moeda", title: "Valor na moeda estrangeira", width: 190, numero: true, exigido: true, exemplo: ["90,00", "420,00"] },
  { chave: "logradouro", title: "Endereço no exterior", width: 220, exigido: true, exemplo: ["5th Avenue", "Rua Augusta"] },
  { chave: "numero", title: "Número no exterior", width: 140, exemplo: ["100", "25"] },
  { chave: "complemento", title: "Complemento no exterior", width: 170, exemplo: ["Suite 12", ""] },
  { chave: "bairro", title: "Bairro no exterior", width: 160, exigido: true, exemplo: ["Manhattan", "Baixa"] },
  { chave: "cidade", title: "Cidade no exterior", width: 160, exigido: true, exemplo: ["New York", "Lisboa"] },
  { chave: "estado", title: "Estado/província", width: 140, exigido: true, exemplo: ["NY", "Lisboa"] },
  { chave: "c_end_post", title: "Código postal", width: 130, exigido: true, exemplo: ["10001", "1100-048"] },
];
const COLUNAS_EXTERIOR: Coluna[] = COLUNAS_DO_EXTERIOR.map((c) => ({ id: `ext:${c.chave}` as LocId, title: c.title, width: c.width }));
const MOEDA_REAL = "790";
const EXIGIDAS_EXTERIOR = new Set<ColId>(COLUNAS_DO_EXTERIOR.filter((c) => c.exigido).map((c) => `ext:${c.chave}` as LocId));
const temTomadorExterior = (ln: Linha) => !!ln.exterior && Object.entries(ln.exterior).some(([k, v]) => k !== "v_serv_moeda" && !!v);
/** Texto da célula vazia que a linha de tomador no exterior precisa preencher; null se não falta nada nela. */
function faltaNoExterior(ln: Linha, id: ColId, moedaNaLinha: boolean): string | null {
  if (!temTomadorExterior(ln)) return null;
  if (id === "nome") return ln.nome ? null : "obrigatório";
  if (!EXIGIDAS_EXTERIOR.has(id) || ln.exterior?.[id.slice(4)]) return null;
  if (id === "ext:nif") return ln.exterior?.c_nao_nif ? null : "NIF ou motivo";
  if (id === "ext:v_serv_moeda" && !moedaNaLinha) return null;
  return "obrigatório";
}
// Locação de bens móveis (99.04.01): mesmas chaves e títulos de emissor/nfse/bens_moveis.py (CAMPOS). Vários bens na
// mesma nota vão separados por ";", na mesma ordem nas três colunas.
const COLUNAS_BENS: typeof COLUNAS_LOCACAO = [
  { chave: "nome_bem", title: "Equipamento", width: 220, obrigatorio: true, exemplo: ["Escavadeira", "Rolo compactador; Guindaste"] },
  { chave: "ncm", grupo: "loc_identificacao", title: "NCM do bem", width: 150, obrigatorio: true, exemplo: ["8429.52.19", "8429.40.00; 8426.41.10"] },
  { chave: "bem", grupo: "loc_identificacao", title: "Descrição do bem", width: 240, exemplo: ["Escavadeira hidráulica", "Rolo compactador; Guindaste"] },
  { chave: "quantidade", title: "Quantidade", width: 110, exemplo: ["1", "2; 1"] },
];
type TipoLocacao = "imovel" | "moveis" | null;
const camposLocacao = (tipo: TipoLocacao) => (tipo === "moveis" ? COLUNAS_BENS : tipo ? COLUNAS_LOCACAO : []);
const paraColunas = (cs: typeof COLUNAS_LOCACAO): Coluna[] =>
  cs.map((c) => ({ id: `loc:${c.chave}` as LocId, title: c.title, width: c.width }));
const NOME_BEM = "nome_bem";
const COL_BEM: LocId = `loc:${NOME_BEM}`;
const usaGrupo = (ls: Linha[], tipo: TipoLocacao, grupo: GrupoLocacao) => {
  const chaves = camposLocacao(tipo).filter((c) => c.grupo === grupo).map((c) => c.chave);
  return ls.some((l) => chaves.some((k) => !!l.locacao?.[k]));
};
/** O que pedem os dois asteriscos das colunas do tomador no exterior. */
const LegendaExterior = () => (
  <span className="legenda-obrigatorio">
    <b aria-hidden="true">**</b> Obrigatório só para tomador no exterior, com o CNPJ/CPF vazio (sem NIF, preencha o motivo: 1 dispensado,
    2 não exigido).
  </span>
);
/** O que pede o asterisco nas colunas da locação, conforme as que estão na tela. */
function legendaLocacao(tipo: Exclude<TipoLocacao, null>, campos: typeof COLUNAS_LOCACAO): string {
  const nome = campos.some((c) => c.chave === NOME_BEM);
  const digitado = campos.some((c) => c.grupo === "loc_identificacao");
  const opcoes = [
    ...(nome ? ["o nome do cadastro em Bens"] : []),
    ...(digitado ? [tipo === "moveis" ? "o NCM" : "CEP e endereço, ou só o CIB"] : []),
  ];
  const varios = tipo === "moveis" ? "; vários na mesma nota separados por ponto e vírgula" : "";
  return ` (${tipo === "moveis" ? "do equipamento" : "do imóvel"}: ${opcoes.join(", ou ")}${varios})`;
}
/** Nome do bem escolhido na linha: o que foi digitado sobre ele (endereço, CIB, NCM) sai, porque vem do cadastro. */
function comBemDoCadastro(ln: LinhaLocal, tipo: TipoLocacao): LinhaLocal {
  const locacao = { ...(ln.locacao ?? {}) };
  for (const c of camposLocacao(tipo)) if (c.grupo === "loc_identificacao") delete locacao[c.chave];
  delete locacao.c_mun;
  return { ...ln, locacao };
}
// Sem estes a nota não sai (no bem locado, um dos jeitos de identificar). O título leva um asterisco vermelho.
const OBRIGATORIAS = new Set<ColId>([
  "documento",
  "valor",
  "descricao",
  ...[...COLUNAS_LOCACAO, ...COLUNAS_BENS].filter((c) => c.obrigatorio).map((c) => `loc:${c.chave}` as LocId),
]);
const NUMERICAS_LOC = new Set([...COLUNAS_LOCACAO, ...COLUNAS_DO_EXTERIOR].filter((c) => c.numero).map((c) => c.chave));
const SUBITEM_LOCACAO = "9903";
const SERVICO_BENS_MOVEIS = "990401";

const textoLoc = (ln: Linha, id: LocId) => ln[grupoDe(id)]?.[id.slice(4)] ?? "";
const mesmoGrupo = (x: Record<string, string>, y: Record<string, string>) => {
  const chaves = new Set([...Object.keys(x), ...Object.keys(y)]);
  return [...chaves].every((k) => (x[k] ?? "") === (y[k] ?? ""));
};
const mesmaLocacao = (a: Linha, b: Linha) =>
  mesmoGrupo(a.locacao ?? {}, b.locacao ?? {}) && mesmoGrupo(a.exterior ?? {}, b.exterior ?? {});

/** Colunas na ordem salva pelo usuário (lista incompleta ou com coluna desconhecida = ordem de fábrica). */
// Ordem completa das colunas de sempre e das opcionais (mesmo escondidas, para guardar o lugar delas). Lista salva
// incompleta ou de outra versão vale a de fábrica; opcional que o usuário nunca arrastou entra antes de "Última
// emissão" quando ela é a última (a ordem de fábrica), senão no fim.
function ordemCompleta(salva: OrdemId[] | undefined): OrdemId[] {
  const base = COLUNAS_PADRAO.map((c) => c.id as ColunaTabela);
  const valida =
    !!salva &&
    new Set(salva).size === salva.length &&
    salva.every((id) => POR_ID.has(id) || ehOpt(id)) &&
    base.every((id) => salva.includes(id));
  const ordem: OrdemId[] = valida ? [...salva] : base;
  const faltam = COLUNAS_OPCIONAIS.map((c) => c.id).filter((id) => !ordem.includes(id));
  const fim = ordem.at(-1) === "situacao" ? ordem.length - 1 : ordem.length;
  ordem.splice(fim, 0, ...faltam);
  return ordem;
}

function aplicarValor(ln: LinhaLocal, col: ColId, texto: string): LinhaLocal {
  if (col === "documento") return { ...ln, documento: soDocumento(texto) };
  if (col === "valor") {
    const v = parseValor(texto);
    const t = texto.trim();
    // A conta ("=300+23+52") fica guardada para aparecer de novo ao editar a célula, como no Excel.
    return { ...ln, valor: v === null ? t : v, valor_conta: v && t.startsWith("=") ? t : null };
  }
  if (col === "nome") return { ...ln, nome: texto.trim() };
  if (col === "descricao") return { ...ln, descricao: texto.trim() };
  if (ehOpt(col)) return { ...ln, [col]: texto.trim() };
  if (ehLoc(col)) {
    const chave = col.slice(4);
    const grupo = grupoDe(col);
    const dados = { ...(ln[grupo] ?? {}) };
    let t = texto.trim();
    // Conta nas colunas de valor ("=180+45"): fica o resultado, escrito como no Brasil.
    if (t.startsWith("=") && NUMERICAS_LOC.has(chave)) {
      const r = parseValor(t);
      if (r) t = Number(r).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    if (t) dados[chave] = t;
    else delete dados[chave];
    return { ...ln, [grupo]: Object.keys(dados).length ? dados : null };
  }
  return ln;
}

// ---- ordenação (clique no título da coluna) ----
// Reordena as próprias linhas, como o "Classificar" do Excel: a ordem é salva no servidor
// e vale também para exportação. Células vazias ficam sempre no fim.
type Ordem = { col: ColId; dir: 1 | -1 };
const comparadorTexto = new Intl.Collator("pt-BR", { sensitivity: "base", numeric: true });

function chaveOrdem(ln: LinhaLocal, col: ColId, cli: Cliente | undefined): string | number | null {
  if (col === "valor") {
    if (ln.valor === "") return null;
    const n = Number(ln.valor);
    return Number.isFinite(n) ? n : ln.valor;
  }
  if (col === "situacao") {
    const e = ln.ultima_emissao;
    if (e?.status === "autorizada") return `0 ${e.dh_emissao ?? ""}`; // autorizadas juntas, por data
    return situacaoTexto(ln, cli).texto || null;
  }
  if (ehLoc(col)) {
    const t = textoLoc(ln, col);
    if (t === "") return null;
    const n = NUMERICAS_LOC.has(col.slice(4)) ? parseValor(t) : null;
    return n !== null ? Number(n) : t;
  }
  if (col === "competencia") {
    const d = lerCompetencia(ln.competencia);
    return d ? d.getTime() : ln.competencia || null;
  }
  const t = col === "nome" ? ln.nome : col === "documento" ? ln.documento : col === "info_adicional" ? ln.info_adicional ?? "" : ln.descricao;
  return t === "" ? null : t;
}

function ordenar(ls: LinhaLocal[], { col, dir }: Ordem, clientes: Map<string, Cliente>): LinhaLocal[] {
  const chaves = new Map(ls.map((l) => [l.chave, chaveOrdem(l, col, clientes.get(l.documento))]));
  return [...ls].sort((a, b) => {
    const ka = chaves.get(a.chave) ?? null;
    const kb = chaves.get(b.chave) ?? null;
    if (ka === null || kb === null) return ka === kb ? 0 : ka === null ? 1 : -1;
    if (typeof ka === "number" && typeof kb === "number") return (ka - kb) * dir;
    if (typeof ka === "number") return -1; // número antes de texto inválido na coluna Valor
    if (typeof kb === "number") return 1;
    return comparadorTexto.compare(ka, kb) * dir;
  });
}

// ---- desfazer / refazer (Ctrl+Z / Ctrl+Y) ----
// Cada passo guarda a tabela inteira de antes (as linhas são imutáveis, então é só uma referência).
// Desfazer manda esse estado ao servidor como uma edição qualquer; a linha excluída volta com o
// mesmo id e a última emissão (o servidor confere que a emissão é dela).
type Passo = { linhas: LinhaLocal[]; ordem: Ordem | null; rotulo: string };
const LIMITE_PASSOS = 100;
const CAMPOS: (keyof Linha)[] = ["id", "nome", "documento", "valor", "valor_conta", "descricao"];
const mesmaLinha = (a: LinhaLocal | undefined, b: LinhaLocal | undefined) =>
  !!a &&
  !!b &&
  CAMPOS.every((k) => (a[k] ?? null) === (b[k] ?? null)) &&
  (a.info_adicional || "") === (b.info_adicional || "") &&
  (a.competencia || "") === (b.competencia || "") &&
  mesmaLocacao(a, b);
const mesmoConteudo = (a: LinhaLocal[], b: LinhaLocal[]) => a.length === b.length && a.every((l, i) => mesmaLinha(l, b[i]));
const plural = (n: number, um: string, varios: string) => (n === 1 ? um : `${n} ${varios}`);

function situacaoTexto(ln: LinhaLocal, cli: Cliente | undefined, cor: Cores = CORES_CLARO): { texto: string; tema?: Partial<Theme> } {
  const e = ln.ultima_emissao;
  if (e) {
    const amb = e.ambiente === "2" ? " (homolog.)" : "";
    if (e.status === "autorizada")
      return { texto: `✓ Nº ${e.numero_nfse} · ${new Date(e.dh_emissao || "").toLocaleDateString("pt-BR")}${amb}`, tema: { textDark: cor.azulTexto } };
    if (e.status === "cancelada" || e.status === "substituida")
      return { texto: `Nº ${e.numero_nfse} ${STATUS_ROTULO[e.status].toLowerCase()}${amb} — ver detalhe`, tema: { textDark: cor.grafite } };
    const cod = e.erro?.mensagens?.[0]?.codigo;
    return {
      texto: `${STATUS_ROTULO[e.status]}${cod ? ` · ${cod}` : ""}${amb} — ver detalhe`,
      tema: ["rejeitada", "erro"].includes(e.status) ? { textDark: cor.erro } : undefined,
    };
  }
  if (ln.documento && !documentoValido(ln.documento)) return { texto: "CNPJ/CPF inválido", tema: { textDark: cor.erro } };
  if (ln.documento.length === 14 && !cli) return { texto: "Sem cadastro", tema: { textDark: cor.grafiteClaro } };
  if (cli && !cli.endereco_completo) return { texto: "Cadastro sem endereço", tema: { textDark: cor.aviso } };
  return { texto: "" };
}

export function Emitir({ status, admin }: { status: Status; admin: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const grade = useRef<DataEditorRef>(null);
  const [linhas, setLinhas] = useState<LinhaLocal[]>([]);
  const [carregado, setCarregado] = useState(false);
  const [erroCarga, setErroCarga] = useState<unknown>(null);
  const [selecao, setSelecao] = useState<GridSelection>({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
  const [salvando, setSalvando] = useState<"ok" | "salvando" | "erro">("ok");
  const [erroSalvar, setErroSalvar] = useState<unknown>(null);
  const [fontes, setFontes] = useState(0);
  const [detalhe, setDetalhe] = useState<LinhaLocal | null>(null);
  const [importar, setImportar] = useState(false);
  const [colunasAberto, setColunasAberto] = useState(false);
  const [variaveisAberto, setVariaveisAberto] = useState(false);
  const [emitindo, setEmitindo] = useState<{ ids: number[]; loteId?: string } | null>(null);
  const [consultando, setConsultando] = useState<string | null>(null);
  const [ordem, setOrdem] = useState<Ordem | null>(null);
  const [abaId, setAbaId] = useState<number | null>(null);
  const [editarAba, setEditarAba] = useState<Aba | "nova" | null>(null);
  const [avulsa, setAvulsa] = useState(false);
  const [preferencias, salvarPreferencias] = usePreferencias();
  const nomePadrao = useNomePadrao();
  // Callbacks da grade (criados uma vez) leem a ordem atual por aqui.
  const colunasRef = useRef<Coluna[]>(COLUNAS_PADRAO);
  const linhasRef = useRef(linhas);
  linhasRef.current = linhas;
  const ordemRef = useRef(ordem);
  ordemRef.current = ordem;
  const definirLinhas = (ls: LinhaLocal[]) => {
    linhasRef.current = ls;
    setLinhas(ls);
  };
  const pilhaDesfazer = useRef<Passo[]>([]);
  const pilhaRefazer = useRef<Passo[]>([]);
  const [, setPassos] = useState(0); // só para redesenhar os botões quando as pilhas mudam
  const [avisoPasso, setAvisoPasso] = useState<string | null>(null);
  const limparPassos = () => {
    pilhaDesfazer.current = [];
    pilhaRefazer.current = [];
    setPassos((n) => n + 1);
  };

  const abasQ = useQuery({ queryKey: ["abas"], queryFn: () => api.get<Aba[]>("/api/abas") });
  const abas = abasQ.data ?? [];
  const aba = abas.find((a) => a.id === abaId) ?? null;
  const abaRef = useRef<number | null>(null);

  // Aba com tributação de locação de imóvel (99.03) ou de bens móveis (99.04.01): a grade ganha as colunas dela.
  const tributacoesQ = useTributacoes();
  const servicoDaAba = aba?.tributacao_id
    ? tributacoesQ.data?.itens.find((t) => t.id === aba.tributacao_id)?.dados.c_trib_nac
    : tributacoesQ.data?.padrao?.c_trib_nac;
  const abaDeLocacao: TipoLocacao =
    servicoDaAba === SERVICO_BENS_MOVEIS || (!servicoDaAba?.startsWith(SUBITEM_LOCACAO) && linhas.some((l) => l.locacao?.ncm || l.locacao?.quantidade))
      ? "moveis"
      : servicoDaAba?.startsWith(SUBITEM_LOCACAO) || (!!aba && linhas.some((l) => l.locacao))
        ? "imovel"
        : null;
  // Aba de exportação, de serviço prestado no exterior ou de tomador no exterior: a grade ganha as colunas do exterior.
  const tributacaoDaAba = aba?.tributacao_id
    ? tributacoesQ.data?.itens.find((t) => t.id === aba.tributacao_id)?.dados
    : tributacoesQ.data?.padrao;
  const abaDeExterior =
    tributacaoDaAba?.trib_issqn === "3" ||
    tributacaoDaAba?.c_pais_prestacao != null ||
    tributacaoDaAba?.comex_tp_moeda != null ||
    (!!aba && linhas.some((l) => l.exterior));
  // Moeda em Real (790): o valor na moeda é o da própria nota, então a coluna só aparece se alguma linha a preencheu.
  const moedaNaLinha = tributacaoDaAba?.comex_tp_moeda !== MOEDA_REAL;
  const semValorNaMoeda = !moedaNaLinha && !linhas.some((l) => l.exterior?.v_serv_moeda);
  const camposExterior = useMemo(
    () => (abaDeExterior ? COLUNAS_DO_EXTERIOR.filter((c) => !semValorNaMoeda || c.chave !== "v_serv_moeda") : []),
    [abaDeExterior, semValorNaMoeda],
  );
  const bensQ = useBens();
  const tipoBem: TipoBem = abaDeLocacao === "moveis" ? "equipamento" : "imovel";
  const bens = useMemo(() => (bensQ.data ?? []).filter((b) => b.tipo === tipoBem), [bensQ.data, tipoBem]);
  const nomesBens = useMemo(() => (bensQ.data ? new Set(bens.map((b) => normalizarBusca(b.nome))) : null), [bensQ.data, bens]);
  const ORDEM = useMemo(() => ordemCompleta(preferencias.colunas_tabela), [preferencias.colunas_tabela]);
  const ordemColunasRef = useRef(ORDEM);
  ordemColunasRef.current = ORDEM;
  // As colunas do imóvel entram antes de "Última emissão" quando ela é a última (a ordem de fábrica); senão, no fim.
  // Larguras: as que o usuário arrastou (nas preferências) e, enquanto arrasta, a da tela antes de salvar.
  const [arrastando, setArrastando] = useState<Record<string, number>>({});
  const larguras = useMemo(
    () => ({ ...(preferencias.larguras_colunas_tabela ?? {}), ...arrastando }),
    [preferencias.larguras_colunas_tabela, arrastando],
  );
  // Coluna opcional: marcada no botão "Colunas", ou (sem escolha feita) quando alguma linha da aba a usa.
  const escolhaOpcionais = preferencias.colunas_opcionais_tabela;
  const opcionaisVisiveis = useMemo(
    () =>
      COLUNAS_OPCIONAIS.filter((c) => {
        const marcada = escolhaOpcionais?.[c.id];
        return marcada ?? linhas.some((l) => !!l[c.id]);
      }).map((c) => c.id),
    [escolhaOpcionais, linhas],
  );
  // Quem já digita o bem na linha e não tem cadastro continua com as mesmas colunas de antes, na mesma ordem.
  const { gruposVisiveis, camposLoc } = useMemo(() => {
    const semCadastro = !bens.length && usaGrupo(linhas, abaDeLocacao, "loc_identificacao");
    const grupos: Record<GrupoLocacao, boolean> = {
      loc_identificacao: escolhaOpcionais?.loc_identificacao ?? usaGrupo(linhas, abaDeLocacao, "loc_identificacao"),
      loc_outras: escolhaOpcionais?.loc_outras ?? (semCadastro || usaGrupo(linhas, abaDeLocacao, "loc_outras")),
    };
    const comNome = !semCadastro || !grupos.loc_identificacao || linhas.some((l) => l.locacao?.[NOME_BEM]);
    return {
      gruposVisiveis: grupos,
      camposLoc: camposLocacao(abaDeLocacao).filter((c) => (c.chave === NOME_BEM ? comNome : !c.grupo || grupos[c.grupo])),
    };
  }, [bens, linhas, abaDeLocacao, escolhaOpcionais]);
  const COLUNAS = useMemo(() => {
    const opc = new Map<ColId, Coluna>(COLUNAS_OPCIONAIS.map(({ explicacao: _e, ...c }) => [c.id, c]));
    const base = ORDEM.filter((id) => !ehOpt(id) || opcionaisVisiveis.includes(id)).map((id) => POR_ID.get(id) ?? opc.get(id)!);
    const fim = base.at(-1)?.id === "situacao" ? base.length - 1 : base.length;
    const todas = [
      ...base.slice(0, fim),
      ...paraColunas(camposLoc.filter((c) => c.chave === NOME_BEM)),
      ...COLUNAS_EXTERIOR.filter((c) => camposExterior.some((x) => c.id === `ext:${x.chave}`)),
      ...paraColunas(camposLoc.filter((c) => c.chave !== NOME_BEM)),
      ...base.slice(fim),
    ];
    // Coluna com largura escolhida não estica mais para ocupar o resto da tela (senão encolher não faria nada).
    return todas.map((c) => (larguras[c.id] ? { ...c, width: larguras[c.id], grow: undefined } : c));
  }, [ORDEM, camposLoc, camposExterior, larguras, opcionaisVisiveis]);
  colunasRef.current = COLUNAS;

  const clientesQ = useQuery({ queryKey: ["clientes"], queryFn: () => api.get<Cliente[]>("/api/clientes") });
  const clientes = useMemo(() => new Map((clientesQ.data ?? []).map((c) => [c.documento, c])), [clientesQ.data]);
  // Referências sempre atualizadas para callbacks/editores da grade (que não são recriados a cada render).
  const clientesRef = useRef(clientes);
  clientesRef.current = clientes;
  const listaClientesRef = useRef<Cliente[]>([]);
  listaClientesRef.current = clientesQ.data ?? [];

  // ---- carga e salvamento ----
  const versao = useRef(0);
  const fila = useRef<Promise<void>>(Promise.resolve());
  const timer = useRef<number>();
  const pendente = useRef<(() => void) | null>(null);
  const consultados = useRef(new Set<string>());

  const deServidor = (ls: Linha[]): LinhaLocal[] => ls.map((l) => ({ ...l, chave: novaChave() }));

  // Carrega uma aba (null = primeira). Edições ainda no debounce são salvas antes, na aba em que foram feitas.
  const carregar = useCallback(async (id: number | null = abaRef.current) => {
    if (pendente.current) {
      window.clearTimeout(timer.current);
      pendente.current();
    }
    versao.current++; // respostas de salvamentos de outra aba não sobrescrevem esta
    await fila.current;
    try {
      const r = await api.get<{ aba_id: number; linhas: Linha[] }>(`/api/tabela${id ? `?aba_id=${id}` : ""}`);
      if (r.aba_id !== abaRef.current) limparPassos(); // o histórico é de uma aba só
      abaRef.current = r.aba_id;
      setAbaId(r.aba_id);
      definirLinhas(deServidor(r.linhas));
      setSalvando("ok");
      setCarregado(true);
      setErroCarga(null);
    } catch (e) {
      setErroCarga(e);
    }
  }, []);
  useEffect(() => {
    carregar();
    document.fonts?.ready.then(() => setFontes((f) => f + 1));
  }, [carregar]);

  function trocarAba(id: number) {
    if (id === abaRef.current) return;
    setSelecao({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
    setOrdem(null);
    setCarregado(false);
    carregar(id).then(() => qc.invalidateQueries({ queryKey: ["abas"] }));
  }

  const salvar = useCallback(
    (estado: LinhaLocal[]) => {
      const minha = ++versao.current;
      const destino = abaRef.current;
      setSalvando("salvando");
      window.clearTimeout(timer.current);
      const enviar = () => {
        pendente.current = null;
        fila.current = fila.current.then(async () => {
          try {
            const r = await api.put<{ linhas: Linha[] }>(`/api/tabela${destino ? `?aba_id=${destino}` : ""}`, {
              linhas: estado.map(({ id, nome, documento, valor, valor_conta, descricao, locacao, exterior, info_adicional, competencia, ultima_emissao }) => ({
                id,
                nome,
                documento,
                valor,
                valor_conta: valor_conta ?? null,
                descricao,
                locacao: locacao ?? null,
                exterior: exterior ?? null,
                info_adicional: info_adicional ?? "",
                competencia: competencia ?? "",
                ultima_emissao_id: ultima_emissao?.id ?? null,
              })),
            });
            setErroSalvar(null);
            if (minha === versao.current) {
              definirLinhas(deServidor(r.linhas));
              setSalvando("ok");
            }
          } catch (e) {
            setErroSalvar(e);
            setSalvando("erro");
          }
        });
      };
      pendente.current = enviar;
      timer.current = window.setTimeout(enviar, 500);
    },
    [],
  );

  // rotulo = nome do passo no "Desfazer"; null = mudança automática (nome vindo da Receita), fora do histórico.
  const alterar = useCallback(
    (fn: (atual: LinhaLocal[]) => LinhaLocal[], rotulo: string | null, ordemNova?: Ordem | null) => {
      const atual = linhasRef.current;
      const novo = fn(atual);
      const mudouOrdem = ordemNova !== undefined && ordemNova !== ordemRef.current;
      if (mesmoConteudo(atual, novo) && !mudouOrdem) return; // ex.: Enter sem mudar o texto
      if (rotulo) {
        pilhaDesfazer.current = [...pilhaDesfazer.current.slice(-(LIMITE_PASSOS - 1)), { linhas: atual, ordem: ordemRef.current, rotulo }];
        pilhaRefazer.current = [];
        setPassos((n) => n + 1);
      }
      if (ordemNova !== undefined) {
        ordemRef.current = ordemNova;
        setOrdem(ordemNova);
      }
      definirLinhas(novo);
      salvar(novo);
    },
    [salvar],
  );

  // Volta (ou refaz) um passo e seleciona as células que mudaram, como no Excel.
  const andarPasso = useCallback(
    (direcao: "desfazer" | "refazer") => {
      const de = direcao === "desfazer" ? pilhaDesfazer : pilhaRefazer;
      const para = direcao === "desfazer" ? pilhaRefazer : pilhaDesfazer;
      const passo = de.current.at(-1);
      if (!passo) return;
      const atual = linhasRef.current;
      de.current = de.current.slice(0, -1);
      para.current = [...para.current, { linhas: atual, ordem: ordemRef.current, rotulo: passo.rotulo }];
      setPassos((n) => n + 1);
      ordemRef.current = passo.ordem;
      setOrdem(passo.ordem);
      definirLinhas(passo.linhas);
      salvar(passo.linhas);
      setAvisoPasso(`${direcao === "desfazer" ? "Desfeito" : "Refeito"}: ${passo.rotulo}`);

      const novo = passo.linhas;
      const vaziaSel = { columns: CompactSelection.empty(), rows: CompactSelection.empty() };
      let x0 = Infinity, x1 = -1, y0 = Infinity, y1 = -1;
      if (atual.length === novo.length) {
        novo.forEach((l, y) =>
          colunasRef.current.forEach(({ id }, x) => {
            if (!editavel(id)) return;
            const a = atual[y];
            const valorDe = (ln: LinhaLocal) => (ehLoc(id) ? textoLoc(ln, id) : ln[id as Exclude<ColunaTabela | OptId, "situacao">] ?? "");
            if (a && valorDe(l) === valorDe(a)) return;
            x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
          }),
        );
      } else {
        // Linhas entraram ou saíram: marca a primeira posição diferente.
        const y = novo.findIndex((l, i) => !mesmaLinha(l, atual[i]));
        const alvoY = y < 0 ? Math.max(novo.length - 1, 0) : y;
        if (novo.length) [x0, x1, y0, y1] = [0, 0, alvoY, alvoY];
      }
      if (y1 < 0) setSelecao(vaziaSel);
      else {
        setSelecao({
          ...vaziaSel,
          current: { cell: [x0, y0], range: { x: x0, y: y0, width: x1 - x0 + 1, height: y1 - y0 + 1 }, rangeStack: [] },
        });
        grade.current?.scrollTo(x0, y0);
      }
    },
    [salvar],
  );
  const podeDesfazer = pilhaDesfazer.current.length > 0;
  const podeRefazer = pilhaRefazer.current.length > 0;
  const proximoDesfazer = pilhaDesfazer.current.at(-1)?.rotulo;
  const proximoRefazer = pilhaRefazer.current.at(-1)?.rotulo;

  useEffect(() => {
    if (!avisoPasso) return;
    const t = window.setTimeout(() => setAvisoPasso(null), 2500);
    return () => window.clearTimeout(t);
  }, [avisoPasso]);

  // ---- consulta automática de CNPJs sem cadastro ----
  useEffect(() => {
    if (!carregado || !clientesQ.data || salvando !== "ok") return;
    const faltando = [
      ...new Set(
        linhas
          .map((l) => l.documento)
          .filter((d) => d.length === 14 && documentoValido(d) && pendenteReceita(clientes.get(d)) && !consultados.current.has(d)),
      ),
    ];
    if (!faltando.length) return;
    faltando.forEach((d) => consultados.current.add(d));
    setConsultando(`Buscando dados de ${faltando.length} CNPJ(s) na Receita…`);
    api
      .post<{ resultados: { documento: string; ok: boolean; nome?: string; erro?: string }[] }>("/api/clientes/consultar-pendentes", {
        documentos: faltando,
      })
      .then((r) => {
        const nomes = new Map(r.resultados.filter((x) => x.ok).map((x) => [x.documento, x.nome!]));
        const falhas = r.resultados.filter((x) => !x.ok);
        if (nomes.size)
          alterar((ls) => ls.map((l) => (!l.nome && nomes.has(l.documento) ? { ...l, nome: nomes.get(l.documento)! } : l)), null);
        if (falhas.length)
          toast(`${falhas.length} CNPJ(s) sem dados na Receita: ${falhas[0].erro} Complete o cadastro em Clientes.`, "erro");
        qc.invalidateQueries({ queryKey: ["clientes"] });
      })
      .catch((e) => {
        // Outra consulta em andamento no servidor: tenta de novo na próxima alteração da tabela.
        if (e instanceof ApiError && e.status === 429) faltando.forEach((d) => consultados.current.delete(d));
        else toast(`Consulta de CNPJ falhou: ${e.message}`, "erro");
      })
      .finally(() => setConsultando(null));
  }, [linhas, carregado, clientes, clientesQ.data, salvando, alterar, qc, toast]);

  // ---- conteúdo da grade ----
  const escuro = useEscuro();
  const cores = escuro ? CORES_ESCURO : CORES_CLARO;
  const erroCelula = useMemo<Partial<Theme>>(() => ({ bgCell: cores.erroFundo, textDark: cores.erro }), [cores]);
  const getCellContent = useCallback(
    ([col, row]: Item): GridCell => {
      const ln = linhas[row];
      const id = COLUNAS[col].id;
      if (!ln) return { kind: GridCellKind.Text, data: "", displayData: "", allowOverlay: false };
      // Linha de quem mora fora: as células que ainda faltam aparecem marcadas (some assim que preencher).
      const falta = faltaNoExterior(ln, id, moedaNaLinha);
      if (falta) return { kind: GridCellKind.Text, data: "", displayData: falta, copyData: "", allowOverlay: true, themeOverride: erroCelula };
      if (id === "situacao") {
        const s = situacaoTexto(ln, clientes.get(ln.documento), cores);
        return { kind: GridCellKind.Text, data: s.texto, displayData: s.texto, allowOverlay: false, readonly: true, themeOverride: s.tema, cursor: ln.ultima_emissao ? "pointer" : undefined };
      }
      if (id === "documento") {
        const invalido = ln.documento !== "" && !documentoValido(ln.documento);
        // Tomador no exterior: sem CNPJ/CPF ("no exterior" apagado, como um exemplo); com os dois, a linha dá erro.
        const noExterior = ln.documento === "" && temTomadorExterior(ln);
        return {
          kind: GridCellKind.Text,
          data: ln.documento,
          displayData: noExterior ? "no exterior" : formatarDocumento(ln.documento),
          copyData: formatarDocumento(ln.documento),
          allowOverlay: true,
          themeOverride: {
            fontFamily: MONO,
            baseFontStyle: "12px",
            ...(noExterior ? { textDark: cores.grafiteClaro } : {}),
            ...(invalido ? erroCelula : {}),
          },
        };
      }
      if (id === "valor") {
        const numero = ln.valor !== "" && parseValor(ln.valor) !== null && Number(ln.valor) > 0;
        return {
          kind: GridCellKind.Text,
          data: ln.valor_conta || (ln.valor ? ln.valor.replace(".", ",") : ""),
          displayData: numero ? moeda(ln.valor) : ln.valor,
          copyData: ln.valor ? ln.valor.replace(".", ",") : "",
          allowOverlay: true,
          contentAlign: "right",
          themeOverride: { fontFamily: MONO, baseFontStyle: "12px", ...(ln.valor !== "" && !numero ? erroCelula : {}) },
        };
      }
      if (ehLoc(id)) {
        const t = textoLoc(ln, id);
        const numero = NUMERICAS_LOC.has(id.slice(4));
        const invalido =
          (numero && t !== "" && parseValor(t.replace("%", "")) === null) ||
          // Nome que não está no cadastro de bens (a conferência recusa).
          (id === COL_BEM && !!nomesBens && nomesDeBens(t).some((n) => !nomesBens.has(normalizarBusca(n))));
        return {
          kind: GridCellKind.Text,
          data: t,
          displayData: t,
          allowOverlay: true,
          contentAlign: numero ? "right" : undefined,
          themeOverride: numero || invalido ? { ...(numero ? { fontFamily: MONO, baseFontStyle: "12px" } : {}), ...(invalido ? erroCelula : {}) } : undefined,
        };
      }
      if (id === "competencia") {
        const t = ln.competencia ?? "";
        const d = lerCompetencia(t);
        const hoje = new Date();
        const invalida = t !== "" && (d === undefined || (d !== null && d > hoje));
        const mostrar = d ? d.toLocaleDateString("pt-BR") : t;
        // Vazia: "hoje" apagado, como um exemplo, para lembrar que a nota sai com o dia da emissão.
        return {
          kind: GridCellKind.Text,
          data: t,
          displayData: t === "" ? "hoje" : mostrar,
          copyData: t,
          allowOverlay: true,
          themeOverride: {
            fontFamily: MONO,
            baseFontStyle: "12px",
            ...(t === "" ? { textDark: cores.grafiteClaro } : {}),
            ...(invalida ? erroCelula : {}),
          },
        };
      }
      const texto = id === "nome" ? ln.nome : id === "info_adicional" ? ln.info_adicional ?? "" : ln.descricao;
      return { kind: GridCellKind.Text, data: texto, displayData: texto, allowOverlay: true };
    },
    [linhas, clientes, cores, erroCelula, COLUNAS, nomesBens, moedaNaLinha],
  );

  // Seleção atual sempre fresca para os callbacks da grade.
  const selecaoRef = useRef(selecao);
  selecaoRef.current = selecao;

  // Cadastro de bens fresco para os callbacks e o editor da grade.
  const bensRef = useRef({ lista: bens, nomes: nomesBens, tipo: abaDeLocacao });
  bensRef.current = { lista: bens, nomes: nomesBens, tipo: abaDeLocacao };
  const [novoBem, setNovoBem] = useState<{ nome: string; aoSalvar: (b: Bem) => void } | null>(null);

  const aplicarEdicoes = useCallback(
    (novos: readonly { location: Item; value: EditableGridCell }[], rotulo: string) => {
      alterar((atual) => {
        const r = [...atual];
        for (const { location: [c, row], value } of novos) {
          const id = colunasRef.current[c]?.id;
          if (!id || !editavel(id)) continue;
          while (r.length <= row) r.push(vazia());
          r[row] = aplicarValor(r[row], id, value.kind === GridCellKind.Text ? value.data : "");
          // CNPJ já cadastrado em linha sem nome: completa o nome pelo cadastro.
          if (id === "documento" && !r[row].nome) {
            const cli = clientesRef.current.get(r[row].documento);
            if (cli) r[row] = { ...r[row], nome: cli.nome };
          }
          if (id === COL_BEM) {
            const { nomes, tipo } = bensRef.current;
            const digitados = nomesDeBens(r[row].locacao?.[NOME_BEM]);
            if (digitados.length && digitados.every((n) => nomes?.has(normalizarBusca(n)))) r[row] = comBemDoCadastro(r[row], tipo);
          }
        }
        return r;
      }, rotulo);
    },
    [alterar],
  );

  // Autocompletar da coluna Nome: escolher um cliente preenche nome e CNPJ da linha.
  const escolherCliente = useCallback(
    (row: number, c: Cliente) => {
      alterar((atual) => {
        const r = [...atual];
        while (r.length <= row) r.push(vazia());
        r[row] = { ...r[row], nome: c.nome, documento: c.documento };
        return r;
      }, "Escolher cliente");
      // Próximo dado a digitar é o valor: leva o cursor para lá (depois que o editor fechar).
      const colValor = colunasRef.current.findIndex((col) => col.id === "valor");
      window.setTimeout(() => {
        setSelecao({
          columns: CompactSelection.empty(),
          rows: CompactSelection.empty(),
          current: { cell: [colValor, row], range: { x: colValor, y: row, width: 1, height: 1 }, rangeStack: [] },
        });
        grade.current?.focus();
      }, 0);
    },
    [alterar],
  );

  // Bem cadastrado sem sair da planilha: entra na célula de onde o cadastro foi aberto.
  const usarBem = useCallback(
    (row: number, texto: string) => {
      alterar((atual) => {
        const r = [...atual];
        while (r.length <= row) r.push(vazia());
        r[row] = comBemDoCadastro(aplicarValor(r[row], COL_BEM, texto), bensRef.current.tipo);
        return r;
      }, "Escolher bem");
      window.setTimeout(() => grade.current?.focus(), 0);
    },
    [alterar],
  );

  const provideEditor = useCallback(
    (cell: GridCell) => {
      const alvo = selecaoRef.current.current?.cell;
      const coluna = alvo && colunasRef.current[alvo[0]]?.id;
      if (!alvo || cell.kind !== GridCellKind.Text || (coluna !== "nome" && coluna !== COL_BEM)) return undefined;
      const row = alvo[1];
      if (coluna === COL_BEM) {
        const { lista, tipo } = bensRef.current;
        return {
          disablePadding: true,
          editor: (p: Parameters<ProvideEditorComponent<TextCell>>[0]) => (
            <EditorBem
              {...p}
              bens={lista}
              varios={tipo === "moveis"}
              onCadastrar={(nome, completar) => setNovoBem({ nome, aoSalvar: (b) => usarBem(row, completar(b.nome)) })}
            />
          ),
        } as ProvideEditorCallbackResult<GridCell>;
      }
      return {
        disablePadding: true,
        editor: (p: Parameters<ProvideEditorComponent<TextCell>>[0]) => (
          <EditorNomeCliente {...p} clientes={listaClientesRef.current} onEscolher={(c) => escolherCliente(row, c)} />
        ),
      } as ProvideEditorCallbackResult<GridCell>;
    },
    [escolherCliente, usarBem],
  );

  // A grade chama isto para edição de célula, preenchimento (alça) e Delete. Uma edição
  // única dentro de uma faixa com várias células = usuário digitou com a faixa
  // selecionada: o valor vale para todas as células da faixa (como Ctrl+Enter no Excel).
  const onCellsEdited = useCallback(
    (novos: readonly { location: Item; value: EditableGridCell }[]) => {
      const faixa = selecaoRef.current.current?.range;
      if (novos.length === 1 && faixa && faixa.width * faixa.height > 1) {
        const [[col, row], value] = [novos[0].location, novos[0].value];
        const dentro = col >= faixa.x && col < faixa.x + faixa.width && row >= faixa.y && row < faixa.y + faixa.height;
        if (dentro) {
          const alvos: { location: Item; value: EditableGridCell }[] = [];
          for (let y = faixa.y; y < faixa.y + faixa.height; y++)
            for (let x = faixa.x; x < faixa.x + faixa.width; x++) alvos.push({ location: [x, y], value });
          aplicarEdicoes(alvos, `Preencher ${alvos.length} células`);
          return true;
        }
      }
      aplicarEdicoes(novos, novos.length === 1 ? "Editar célula" : `Alterar ${novos.length} células`);
      return true;
    },
    [aplicarEdicoes],
  );

  // Enter depois de digitar numa célula vai para a da direita (pedido do Iuri), como Tab; na
  // última coluna, para a primeira da linha de baixo. A grade já moveu a seleção para baixo:
  // esta troca vem depois, no mesmo ciclo, e prevalece. Com faixa selecionada fica o padrão.
  const aoTerminarEdicao = useCallback((_valor: GridCell | undefined, [mx, my]: Item) => {
    if (mx !== 0 || my !== 1) return;
    const atual = selecaoRef.current.current;
    if (!atual || atual.range.width * atual.range.height > 1) return;
    const [c, r] = atual.cell;
    const [nc, nr] = c < colunasRef.current.length - 1 ? [c + 1, r] : [0, r + 1];
    setSelecao({
      current: { cell: [nc, nr], range: { x: nc, y: nr, width: 1, height: 1 }, rangeStack: [] },
      columns: CompactSelection.empty(),
      rows: CompactSelection.empty(),
    });
    grade.current?.scrollTo(nc, nr);
  }, []);

  // Colar do Excel: cria linhas novas se o bloco colado passar do fim da tabela.
  const colar = useCallback(
    (alvo: Item, valores: readonly (readonly string[])[]) => {
      const [x0, y0] = alvo;
      const edits: { location: Item; value: EditableGridCell }[] = [];
      valores.forEach((linha, dy) =>
        linha.forEach((v, dx) => {
          if (x0 + dx < colunasRef.current.length)
            edits.push({ location: [x0 + dx, y0 + dy], value: { kind: GridCellKind.Text, data: v, displayData: v, allowOverlay: true } });
        }),
      );
      aplicarEdicoes(edits, edits.length === 1 ? "Colar" : `Colar ${edits.length} células`);
    },
    [aplicarEdicoes],
  );

  // A colagem nativa da grade usa navigator.clipboard, que o navegador só libera em HTTPS
  // ou localhost — na rede local (http://servidor:8000) ela não funcionaria. Tratamos o
  // evento "paste" direto, lendo e.clipboardData (funciona em qualquer contexto, sem pedir
  // permissão). Se o editor de célula estiver aberto, o foco está no #portal e a colagem
  // segue normal dentro do campo.
  const caixaGrade = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const aoColar = (e: ClipboardEvent) => {
      const ativo = document.activeElement;
      if (!caixaGrade.current || !ativo || !caixaGrade.current.contains(ativo)) return;
      const faixa = selecaoRef.current.current?.range;
      const texto = e.clipboardData?.getData("text/plain");
      if (!faixa || !texto) return;
      e.preventDefault();
      const valores = parseTSV(texto);
      colar([faixa.x, faixa.y], repetirNaFaixa(valores, faixa.width, faixa.height));
    };
    window.addEventListener("paste", aoColar, true);
    return () => window.removeEventListener("paste", aoColar, true);
  }, [colar]);

  // Ctrl+Z desfaz; Ctrl+Y ou Ctrl+Shift+Z refaz. Só com o foco na grade (ou em nada): num campo
  // de texto, inclusive o editor de célula aberto, vale o desfazer do próprio campo.
  useEffect(() => {
    const aoTeclar = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const tecla = e.key.toLowerCase();
      const direcao = tecla === "z" ? (e.shiftKey ? "refazer" : "desfazer") : tecla === "y" && !e.shiftKey ? "refazer" : null;
      if (!direcao) return;
      const ativo = document.activeElement;
      const naGrade = !!ativo && !!caixaGrade.current?.contains(ativo) && !ativo.closest("input, textarea, [contenteditable]");
      const semFoco = !ativo || ativo === document.body;
      if (!naGrade && !(semFoco && !document.querySelector("dialog[open]"))) return;
      e.preventDefault();
      andarPasso(direcao);
    };
    window.addEventListener("keydown", aoTeclar);
    return () => window.removeEventListener("keydown", aoTeclar);
  }, [andarPasso]);

  const onDelete = useCallback(
    (sel: GridSelection) => {
      if (sel.rows.length > 0) {
        const remover = new Set(sel.rows.toArray());
        alterar((atual) => atual.filter((_, i) => !remover.has(i)), `Excluir ${plural(remover.size, "linha", "linhas")}`);
        setSelecao({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
        return false;
      }
      return true; // limpa as células selecionadas (vem por onCellsEdited)
    },
    [alterar],
  );

  // 1º clique: crescente (A→Z, 0→9); 2º clique na mesma coluna: decrescente.
  const onHeaderClicked = useCallback(
    (c: number) => {
      const col = colunasRef.current[c]?.id;
      if (!col) return;
      const nova: Ordem = { col, dir: ordem?.col === col && ordem.dir === 1 ? -1 : 1 };
      alterar((atual) => ordenar(atual, nova, clientesRef.current), `Ordenar por ${colunasRef.current[c].title}`, nova);
      // Seleção por índice apontaria para outras linhas depois de reordenar.
      setSelecao({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
    },
    [ordem, alterar],
  );

  // A seta no título indica a última ordenação aplicada (linhas novas/editadas não se reordenam sozinhas).
  const colunas = useMemo(
    () => COLUNAS.map((c) => (ordem?.col === c.id ? { ...c, title: `${c.title} ${ordem.dir === 1 ? "▲" : "▼"}` } : c)),
    [ordem, COLUNAS],
  );

  // Arrastar o título de uma coluna muda a ordem (só a da tela: a planilha exportada e a importação continuam
  // Nome, CNPJ/CPF, Valor, Descrição). A ordem fica nas preferências do usuário, em qualquer navegador.
  const onColumnMoved = useCallback(
    (de: number, para: number) => {
      if (de === para) return;
      // As colunas do imóvel ficam juntas, na ordem da planilha: só as de sempre e as opcionais mudam de lugar
      // (arrastar uma do imóvel não muda nada). A ordem salva é a delas; a opcional escondida fica onde estava.
      const todas = colunasRef.current.map((c) => c.id);
      if (ehLoc(todas[de])) return;
      const [movida] = todas.splice(de, 1);
      todas.splice(para, 0, movida);
      const visiveis = todas.filter((id): id is OrdemId => !ehLoc(id));
      let i = 0;
      const ids = ordemColunasRef.current.map((id) => (visiveis.includes(id) ? visiveis[i++] : id));
      setSelecao({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
      salvarPreferencias({ colunas_tabela: ids }).catch((e) =>
        toast(`A nova ordem das colunas não foi salva: ${e instanceof Error ? e.message : e}`, "erro"),
      );
    },
    [salvarPreferencias, toast],
  );
  // Arrastar a borda do título muda a largura da coluna; a nova largura fica nas preferências do usuário.
  const onColumnResize = useCallback((coluna: GridColumn, largura: number) => {
    const id = (coluna as Coluna).id;
    setArrastando((a) => ({ ...a, [id]: Math.round(largura) }));
  }, []);
  const onColumnResizeEnd = useCallback(
    (coluna: GridColumn, largura: number) => {
      const id = (coluna as Coluna).id;
      const novas = { ...(preferencias.larguras_colunas_tabela ?? {}), [id]: Math.round(largura) };
      salvarPreferencias({ larguras_colunas_tabela: novas })
        .catch((e) => toast(`A largura da coluna não foi salva: ${e instanceof Error ? e.message : e}`, "erro"))
        .finally(() => setArrastando({}));
    },
    [preferencias.larguras_colunas_tabela, salvarPreferencias, toast],
  );

  // No título: asterisco vermelho nas colunas obrigatórias (dois nas que só o tomador no exterior exige) e a alça ↔ na borda direita, que mostra que dá para
  // arrastar a largura (a grade desenha em canvas, sem CSS). A alça acende com o mouse sobre o título.
  const desenharTitulo = useCallback<DrawHeaderCallback>(
    ({ ctx, column, theme, rect, hoverAmount }, desenharConteudo) => {
      desenharConteudo();
      const id = (column as Coluna).id;
      if (!id) return; // coluna das caixas de marcar
      ctx.save();
      const marca = OBRIGATORIAS.has(id) ? "*" : EXIGIDAS_EXTERIOR.has(id) && (id !== "ext:v_serv_moeda" || moedaNaLinha) ? "**" : "";
      if (marca) {
        ctx.font = `${theme.headerFontStyle} ${theme.fontFamily}`;
        const x = rect.x + theme.cellHorizontalPadding + ctx.measureText(column.title).width + 3;
        ctx.fillStyle = cores.erro;
        ctx.textBaseline = "middle";
        ctx.fillText(marca, x, rect.y + rect.height / 2);
      }
      const dir = rect.x + rect.width - 3;
      const meio = rect.y + rect.height / 2;
      ctx.globalAlpha = 0.45 + 0.55 * hoverAmount;
      ctx.strokeStyle = hoverAmount > 0.5 ? theme.accentColor : theme.textLight;
      ctx.lineWidth = 1.25;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      // ‹—› de 10 px encostado na borda: a ponta direita fica na área em que o mouse vira "col-resize".
      ctx.moveTo(dir - 10, meio);
      ctx.lineTo(dir, meio);
      ctx.moveTo(dir - 7, meio - 3);
      ctx.lineTo(dir - 10, meio);
      ctx.lineTo(dir - 7, meio + 3);
      ctx.moveTo(dir - 3, meio - 3);
      ctx.lineTo(dir, meio);
      ctx.lineTo(dir - 3, meio + 3);
      ctx.stroke();
      ctx.restore();
    },
    [cores, moedaNaLinha],
  );
  const ordemDeFabrica =
    ordemCompleta(undefined).every((id, i) => ORDEM[i] === id) && !Object.keys(preferencias.larguras_colunas_tabela ?? {}).length;

  // ---- seleção e totais ----
  const linhasMarcadas = selecao.rows.toArray().filter((i) => i < linhas.length);
  const alvo = linhasMarcadas.length ? linhasMarcadas.map((i) => linhas[i]) : linhas;
  const exportar = (formato: "xlsx" | "csv") =>
    baixar(`/api/tabela/exportar?formato=${formato}&aba_id=${abaId ?? ""}&colunas=${opcionaisVisiveis.join(",")}`).catch((e) => toast(e.message, "erro"));
  const modelo: ColunasModelo = { locacao: abaDeLocacao, camposLoc, camposExterior, opcionais: opcionaisVisiveis };
  const itensExportar: ItemMenu[] = [
    { icone: "excel", rotulo: "Exportar Excel", detalhe: "arquivo .xlsx", acao: () => exportar("xlsx") },
    { icone: "texto", rotulo: "Exportar CSV", detalhe: "texto separado por ponto e vírgula", acao: () => exportar("csv") },
    { icone: "modelo", rotulo: "Baixar modelo em branco", detalhe: "as colunas desta aba, para preencher", acao: () => baixarModelo(modelo) },
  ];
  // Coluna escondida com valor preenchido continua indo para a nota: o botão Colunas avisa com um ponto.
  const escondidasComValor =
    COLUNAS_OPCIONAIS.some((c) => !opcionaisVisiveis.includes(c.id) && linhas.some((l) => !!l[c.id])) ||
    GRUPOS_LOCACAO.some((g) => !gruposVisiveis[g] && usaGrupo(linhas, abaDeLocacao, g));
  const acrescentarClientesDaAba = () => {
    if (!aba) return;
    const presentes = new Set(linhas.map((l) => l.documento));
    const novas = aba.clientes.filter((c) => !presentes.has(c.documento));
    if (!novas.length) return toast("Todos os clientes da aba já estão na tabela.");
    alterar((a) => [...a, ...novas.map((c) => ({ ...vazia(), nome: c.nome, documento: c.documento }))], "Clientes da aba");
  };
  const somar = (ls: LinhaLocal[]) => ls.reduce((a, l) => a + (Number(l.valor) > 0 ? Number(l.valor) : 0), 0);
  const total = somar(linhas);
  const totalAlvo = somar(alvo);
  const prod = status.ambiente === "1";

  function iniciarEmissao() {
    const ids = alvo.map((l) => l.id).filter((x): x is number => typeof x === "number");
    if (salvando !== "ok" || ids.length !== alvo.length) {
      toast("Aguarde a tabela terminar de salvar e tente de novo.", "erro");
      return;
    }
    if (!ids.length) {
      toast("A tabela está vazia. Adicione ou importe linhas.", "erro");
      return;
    }
    setEmitindo({ ids });
  }

  if (erroCarga) return <div className="pagina"><ErroCaixa erro={erroCarga} titulo="Não foi possível carregar a tabela" /></div>;

  return (
    <div className="pagina pagina--cheia">
      <div className="cabecalho-pagina" style={{ marginBottom: 4 }}>
        <div>
          <h1 className="titulo">Notas a emitir</h1>
          <p className="subtitulo">
            A tabela fica salva entre as emissões. A competência de cada nota é a data do envio.
          </p>
        </div>
        <div className="cabecalho-pagina__acoes">
          <button
            className="btn"
            disabled={!status.pronto_para_emitir}
            onClick={() => setAvulsa(true)}
            title={!status.pronto_para_emitir ? status.problemas.join(" ") : "Emitir uma nota só, fora da tabela"}
          >
            Nota avulsa
          </button>
          {status.lote_em_andamento && !emitindo && (
            <button className="btn" onClick={() => setEmitindo({ ids: [], loteId: status.lote_em_andamento! })}>
              <Spinner /> Emissão em andamento, ver progresso
            </button>
          )}
          <button
            className={`btn btn--grande ${prod ? "btn--escuro" : "btn--primario"}`}
            disabled={!carregado || !linhas.length || !status.pronto_para_emitir || !!emitindo}
            onClick={iniciarEmissao}
            title={!status.pronto_para_emitir ? status.problemas.join(" ") : undefined}
          >
            {linhasMarcadas.length ? `Emitir ${linhasMarcadas.length} selecionada(s)` : `Emitir todas (${linhas.length})`}
            <span className="num">· {moeda(totalAlvo)}</span>
          </button>
        </div>
      </div>

      <div className="barra">
        {aba && (
          <>
            <TributacaoDaAba aba={aba} admin={admin} />
            <span className="barra__sep" />
          </>
        )}
        <BarraFerramentas rotulo="Ações da tabela">
          <GrupoBarra rotulo="Histórico de alterações">
            <BotaoBarra
              icone="desfazer"
              rotulo={proximoDesfazer ? `Desfazer: ${proximoDesfazer}` : "Desfazer"}
              dica={proximoDesfazer ? `Desfazer: ${proximoDesfazer} (Ctrl+Z)` : "Nada para desfazer"}
              desativado={!podeDesfazer}
              onClick={() => andarPasso("desfazer")}
            />
            <BotaoBarra
              icone="refazer"
              rotulo={proximoRefazer ? `Refazer: ${proximoRefazer}` : "Refazer"}
              dica={proximoRefazer ? `Refazer: ${proximoRefazer} (Ctrl+Y)` : "Nada para refazer"}
              desativado={!podeRefazer}
              onClick={() => andarPasso("refazer")}
            />
          </GrupoBarra>
          <GrupoBarra rotulo="Linhas">
            <BotaoBarra icone="mais" texto="Nova linha" onClick={() => alterar((a) => [...a, vazia()], "Nova linha")} />
            {linhasMarcadas.length ? (
              <BotaoBarra
                icone="lixeira"
                perigo
                texto="Excluir"
                rotulo={`Excluir ${linhasMarcadas.length} linha(s)`}
                dica={`Excluir ${linhasMarcadas.length} linha(s) marcada(s) (Delete)`}
                onClick={() => onDelete(selecao)}
              >
                <span className="num barra-ferr__contador" aria-hidden="true">
                  {linhasMarcadas.length}
                </span>
              </BotaoBarra>
            ) : (
              <BotaoBarra icone="lixeira" rotulo="Excluir linhas" dica="Marque linhas pelo número à esquerda para excluir" desativado onClick={() => {}} />
            )}
            {aba && aba.clientes.length > 0 && (
              <BotaoBarra
                icone="pessoas"
                texto="Clientes da aba"
                dica="Acrescenta uma linha para cada cliente da aba que ainda não está na tabela"
                onClick={acrescentarClientesDaAba}
              />
            )}
          </GrupoBarra>
          <GrupoBarra rotulo="Planilha" className="barra-ferr__secundario">
            <BotaoBarra icone="importar" texto="Importar" dica="Importar planilha (Excel ou CSV)" onClick={() => setImportar(true)} />
            <MenuBarra id="menu-exportar" icone="exportar" texto="Exportar" rotulo="Exportar a tabela" itens={itensExportar} />
          </GrupoBarra>
          <GrupoBarra rotulo="Exibição" className="barra-ferr__secundario">
            <BotaoBarra
              icone="colunas"
              texto="Colunas"
              dica={escondidasComValor ? "Há colunas escondidas com valores que vão para as notas" : "Mostrar ou esconder colunas"}
              onClick={() => setColunasAberto(true)}
            >
              {escondidasComValor && <span className="barra-ferr__ponto" aria-label="há coluna escondida com valor" />}
            </BotaoBarra>
            <BotaoBarra icone="chaves" texto="Variáveis" dica="Variáveis na descrição ({mes}, {ano}...)" onClick={() => setVariaveisAberto(true)} />
          </GrupoBarra>
          <MenuBarra
            id="menu-mais"
            icone="menu"
            rotulo="Mais ações"
            className="barra-ferr__mais"
            direita
            itens={[
              { icone: "importar", rotulo: "Importar planilha", acao: () => setImportar(true) },
              ...itensExportar,
              "separador",
              { icone: "colunas", rotulo: "Colunas", detalhe: escondidasComValor ? "há coluna escondida com valor" : undefined, acao: () => setColunasAberto(true) },
              { icone: "chaves", rotulo: "Variáveis na descrição", acao: () => setVariaveisAberto(true) },
            ]}
          />
        </BarraFerramentas>
        <div className="barra__resumo">
          {avisoPasso && <span className="barra__passo">{avisoPasso}</span>}
          {consultando && (
            <span>
              <Spinner /> {consultando}
            </span>
          )}
          <span aria-live="polite">
            {salvando === "salvando" ? "Salvando…" : salvando === "erro" ? <span style={{ color: "var(--erro)" }}>Não salvo</span> : "Salvo"}
          </span>
          <span>
            <b className="num">{linhas.length}</b> linhas · <b className="num">{moeda(total)}</b>
          </span>
          <AmbChip ambiente={status.ambiente} />
        </div>
      </div>
      {erroSalvar != null && (
        <div style={{ marginBottom: 10 }}>
          <ErroCaixa erro={erroSalvar} titulo="A última alteração da tabela não foi salva" />
        </div>
      )}

      <div className="grade-caixa" ref={caixaGrade}>
        {!carregado ? (
          <p className="carregando">Carregando tabela…</p>
        ) : (
          <DataEditor
            key={fontes}
            ref={grade}
            theme={escuro ? TEMA_ESCURO : TEMA_CLARO}
            columns={colunas}
            onHeaderClicked={onHeaderClicked}
            onColumnMoved={onColumnMoved}
            onColumnResize={onColumnResize}
            onColumnResizeEnd={onColumnResizeEnd}
            minColumnWidth={70}
            maxColumnWidth={900}
            drawHeader={desenharTitulo}
            rows={linhas.length}
            getCellContent={getCellContent}
            onCellsEdited={onCellsEdited}
            onFinishedEditing={aoTerminarEdicao}
            keybindings={{ paste: false }}
            provideEditor={provideEditor}
            onDelete={onDelete}
            gridSelection={selecao}
            onGridSelectionChange={setSelecao}
            rowMarkers="checkbox-visible"
            rangeSelect="multi-rect"
            columnSelect="none"
            fillHandle
            getCellsForSelection
            smoothScrollY
            rowHeight={36}
            headerHeight={36}
            width="100%"
            height="100%"
            trailingRowOptions={{ hint: "Nova linha…", sticky: true, tint: true }}
            onRowAppended={() => alterar((a) => [...a, vazia()], "Nova linha")}
            onCellClicked={([c, r]) => {
              if (colunasRef.current[c]?.id === "situacao" && linhas[r]?.ultima_emissao) setDetalhe(linhas[r]);
            }}
          />
        )}
      </div>
      <AbasPlanilha
        abas={abas}
        atual={abaId}
        trocar={trocarAba}
        criar={() => setEditarAba("nova")}
        editar={(a) => setEditarAba(a)}
      />
      <p className="dica-grade">
        <span className="legenda-obrigatorio">
          <b aria-hidden="true">*</b> Obrigatório{abaDeLocacao ? legendaLocacao(abaDeLocacao, camposLoc) : ""}.
        </span>{" "}
        {abaDeExterior && (
          <>
            <LegendaExterior />{" "}
          </>
        )}
        Selecione várias células arrastando ou com <kbd>Shift</kbd>, digite e tecle <kbd>Enter</kbd> para aplicar o valor a todas.
        Cole direto do Excel com <kbd>Ctrl</kbd>+<kbd>V</kbd>, desfaça com <kbd>Ctrl</kbd>+<kbd>Z</kbd> (refaça com
        <kbd>Ctrl</kbd>+<kbd>Y</kbd>), arraste o canto da seleção para repetir valores e use
        <kbd>Delete</kbd> para limpar. Marque linhas à esquerda para emitir só elas. Clique no título de uma coluna para
        ordenar (clique de novo para inverter), arraste o título para mudar a coluna de lugar e arraste a borda do título
        (o <span aria-hidden="true">↔</span>) para mudar a largura.
        {!ordemDeFabrica && (
          <>
            {" "}
            <button
              type="button"
              className="btn-texto"
              onClick={() =>
                salvarPreferencias({ colunas_tabela: COLUNAS_PADRAO.map((c) => c.id as ColunaTabela), larguras_colunas_tabela: null }).catch(
                  () => undefined,
                )
              }
            >
              Voltar as colunas ao original
            </button>
          </>
        )}
      </p>

      {colunasAberto && (
        <DialogoColunas
          visiveis={opcionaisVisiveis}
          linhas={linhas}
          locacao={abaDeLocacao}
          grupos={gruposVisiveis}
          fechar={() => setColunasAberto(false)}
          mudar={(id, mostrar) =>
            salvarPreferencias({ colunas_opcionais_tabela: { ...(escolhaOpcionais ?? {}), [id]: mostrar } }).catch((e) =>
              toast(`A escolha das colunas não foi salva: ${e instanceof Error ? e.message : e}`, "erro"),
            )
          }
        />
      )}
      {variaveisAberto && <VariaveisDialogo fechar={() => setVariaveisAberto(false)} />}
      {importar && (
        <Importar
          abaId={abaId}
          colunas={modelo}
          fechar={() => setImportar(false)}
          concluido={(ls) => {
            // Planilha com as colunas opcionais preenchidas: elas aparecem (e ficam marcadas).
            const usadas = COLUNAS_OPCIONAIS.filter((c) => ls.some((l) => !!l[c.id]) && !opcionaisVisiveis.includes(c.id));
            if (usadas.length)
              salvarPreferencias({
                colunas_opcionais_tabela: { ...(escolhaOpcionais ?? {}), ...Object.fromEntries(usadas.map((c) => [c.id, true])) },
              }).catch(() => undefined);
            // Já está salva no servidor; entra no histórico para poder voltar à tabela de antes.
            versao.current++;
            pilhaDesfazer.current = [...pilhaDesfazer.current.slice(-(LIMITE_PASSOS - 1)), { linhas: linhasRef.current, ordem: ordemRef.current, rotulo: "Importar planilha" }];
            pilhaRefazer.current = [];
            setPassos((n) => n + 1);
            definirLinhas(deServidor(ls));
            ordemRef.current = null;
            setOrdem(null);
            setImportar(false);
            qc.invalidateQueries({ queryKey: ["abas"] });
          }}
        />
      )}
      {editarAba && (
        <EditorAba
          aba={editarAba === "nova" ? null : editarAba}
          ultima={abas.length <= 1}
          admin={admin}
          fechar={() => setEditarAba(null)}
          salvo={(a, excluida) => {
            setEditarAba(null);
            qc.invalidateQueries({ queryKey: ["abas"] });
            if (excluida) {
              setCarregado(false);
              carregar(abas.find((x) => x.id !== excluida)?.id ?? null);
            } else if (a && a.id !== abaRef.current) trocarAba(a.id);
          }}
        />
      )}
      {novoBem && (
        <EditarBem inicial={{ tipo: tipoBem, nome: novoBem.nome }} tipoFixo fechar={() => setNovoBem(null)} salvo={novoBem.aoSalvar} />
      )}
      {avulsa && <NotaAvulsa fechar={() => setAvulsa(false)} admin={admin} />}
      {detalhe?.ultima_emissao && (
        <Gaveta titulo={`${detalhe.nome || formatarDocumento(detalhe.documento)}`} fechar={() => setDetalhe(null)}
          rodape={<a className="btn" href={`#/emissoes`}>Abrir emissões</a>}>
          <DetalheUltima linha={detalhe} />
        </Gaveta>
      )}
      {emitindo && (
        <EmissaoFluxo
          linhaIds={emitindo.ids}
          tributacao={aba ? aba.tributacao_nome ?? nomePadrao : undefined}
          loteExistente={emitindo.loteId}
          nomes={new Map(linhas.filter((l) => l.id).map((l) => [l.id!, l.nome || formatarDocumento(l.documento)]))}
          fechar={() => {
            setEmitindo(null);
            carregar();
            qc.invalidateQueries();
          }}
        />
      )}
    </div>
  );
}

// Seta curva de "desfazer"; espelhada para "refazer".
function DetalheUltima({ linha }: { linha: LinhaLocal }) {
  const e = linha.ultima_emissao!;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", gap: 8 }}>
        <StatusChip status={e.status} />
        <AmbChip ambiente={e.ambiente} />
      </div>
      {e.erro && (
        <div className={e.status === "nao_enviada" ? "aviso" : "erro-caixa"}>
          <MensagensSefin erro={e.erro} />
        </div>
      )}
      <dl className="dl">
        <dt>Valor</dt>
        <dd className="num">{moeda(e.valor)}</dd>
        <dt>Descrição</dt>
        <dd>{e.descricao}</dd>
        {e.numero_nfse && (
          <>
            <dt>NFS-e nº</dt>
            <dd className="num">{e.numero_nfse}</dd>
          </>
        )}
        {e.n_dps && (
          <>
            <dt>DPS</dt>
            <dd className="num">
              série {e.serie} nº {e.n_dps}
            </dd>
          </>
        )}
      </dl>
    </div>
  );
}

/** CNPJ sem cadastro, ou cadastrado só por uma planilha importada e ainda sem endereço: vale buscar na Receita. */
function pendenteReceita(c: Cliente | undefined): boolean {
  return !c || (c.origem === "planilha" && !c.endereco_completo);
}

const EXEMPLO_IMPORTAR: [string, string, string, string][] = [
  ["Padaria Pão Dourado Ltda", "11.222.333/0001-81", "1.250,00", "Assessoria contábil de {mes}/{ano}"],
  ["Maria da Silva", "529.982.247-25", "380,00", "Consultoria tributária"],
];
const EXEMPLO_BENS: [string, string, string, string][] = [
  ["Construtora Horizonte Ltda", "11.222.333/0001-81", "8.500,00", "Locação de equipamento em {mes_anterior}/{ano_mes_anterior}"],
  ["Maria da Silva", "529.982.247-25", "3.200,00", "Locação de equipamentos - contrato 2026/015"],
];
const EXEMPLO_ALUGUEL: [string, string, string, string][] = [
  ["Padaria Pão Dourado Ltda", "11.222.333/0001-81", "2.500,00", "Aluguel de {mes_anterior}/{ano_mes_anterior} - Rua das Flores, 120"],
  ["Maria da Silva", "529.982.247-25", "1.200,00", "Aluguel de {mes_anterior}/{ano_mes_anterior} - Av. Rio Branco, 45 (50%)"],
];
const EXEMPLO_EXTERIOR: [string, string, string, string][] = [
  ["EXAMPLE CONSULTING LLC", "", "500,00", "Consultoria em {mes}/{ano}"],
  ["Exemplo Serviços Lda", "", "2.300,00", "Desenvolvimento de sistema - {mes}/{ano}"],
];
// Títulos iguais aos da exportação (o mesmo arquivo exportado volta pela importação).
const TITULOS_BASE: { titulo: string; obrigatorio?: boolean | "exterior"; num?: boolean }[] = [
  { titulo: "Nome do cliente" },
  { titulo: "CNPJ/CPF", obrigatorio: true, num: true },
  { titulo: "Valor", obrigatorio: true, num: true },
  { titulo: "Descrição", obrigatorio: true },
];

const EXEMPLO_HOSPEDE: [string, string, string, string] = ["John Sample", "", "1.500,00", "Hospedagem de 03 a 07/{mes}"];

/** Colunas da aba na tela: o modelo e a prévia da importação usam as mesmas. */
type ColunasModelo = {
  locacao: TipoLocacao;
  camposLoc: typeof COLUNAS_LOCACAO;
  camposExterior: typeof COLUNAS_DO_EXTERIOR;
  opcionais: OptId[];
};

/** Colunas e linhas de exemplo do modelo: as de sempre e, na aba de aluguel, as do imóvel. */
function modeloImportar({ locacao, camposLoc, camposExterior, opcionais }: ColunasModelo) {
  const exterior = camposExterior.length > 0;
  const bem = camposLoc.filter((c) => c.chave === NOME_BEM);
  const resto = camposLoc.filter((c) => c.chave !== NOME_BEM);
  // Com as duas formas de dizer o bem na tela, a 1ª linha do exemplo usa o nome do cadastro e a 2ª, os dados digitados.
  const duas = bem.length > 0 && resto.some((c) => c.grupo === "loc_identificacao");
  const exemploLoc = (c: (typeof camposLoc)[number], i: number) =>
    duas && ((c.chave === NOME_BEM && i === 1) || (c.grupo === "loc_identificacao" && i === 0)) ? "" : c.exemplo[i];
  const campoLoc = (c: (typeof camposLoc)[number]) => ({ titulo: c.title, obrigatorio: c.obrigatorio, num: c.numero });
  const titulos = [
    ...TITULOS_BASE,
    ...COLUNAS_OPCIONAIS.filter((c) => opcionais.includes(c.id)).map((c) => ({ titulo: c.title, obrigatorio: false, num: false })),
    ...bem.map(campoLoc),
    ...camposExterior.map((c) => ({ titulo: c.title, obrigatorio: !!c.exigido && ("exterior" as const), num: c.numero })),
    ...resto.map(campoLoc),
  ];
  const base =
    locacao === "moveis" ? EXEMPLO_BENS : locacao ? EXEMPLO_ALUGUEL : exterior ? EXEMPLO_EXTERIOR : EXEMPLO_IMPORTAR;
  const linhas = base.map((l, i) => [
    // Locação com tomador no exterior: um brasileiro e um estrangeiro na mesma aba.
    ...(locacao && exterior && i === 1 ? EXEMPLO_HOSPEDE : l),
    ...COLUNAS_OPCIONAIS.filter((c) => opcionais.includes(c.id)).map((c) =>
      c.id === "competencia" ? ["", "30/11/2026"][i] ?? "" : ["", "Contrato 2026/015"][i] ?? "",
    ),
    ...bem.map((c) => exemploLoc(c, i)),
    ...camposExterior.map((c) => (locacao ? (i === 1 ? c.exemplo[0] : "") : c.exemplo[i])),
    ...resto.map((c) => exemploLoc(c, i)),
  ]);
  return { titulos, linhas };
}

const letraColuna = (i: number): string => (i < 26 ? String.fromCharCode(65 + i) : letraColuna(Math.floor(i / 26) - 1) + letraColuna(i % 26));

/** Modelo em CSV (separado por ";", com BOM para o Excel abrir os acentos), com as mesmas colunas da prévia. */
function baixarModelo(colunas: ColunasModelo) {
  const { locacao } = colunas;
  const { titulos, linhas } = modeloImportar(colunas);
  const tabela = [titulos.map((t) => t.titulo), ...linhas];
  const csv = "\ufeff" + tabela.map((l) => l.map((c) => (/[;"\n]/.test(c) ? `"${c.replace(/"/g, '""')}"` : c)).join(";")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  a.download =
    locacao === "moveis"
      ? "modelo-notas-locacao-de-bens.csv"
      : locacao
        ? "modelo-notas-aluguel.csv"
        : colunas.camposExterior.length
          ? "modelo-notas-exterior.csv"
          : "modelo-notas.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function Importar({
  abaId,
  colunas,
  fechar,
  concluido,
}: {
  abaId: number | null;
  colunas: ColunasModelo;
  fechar: () => void;
  concluido: (l: Linha[]) => void;
}) {
  const { locacao, camposLoc } = colunas;
  const exterior = colunas.camposExterior.length > 0;
  const modelo = modeloImportar(colunas);
  const [modo, setModo] = useState<"substituir" | "acrescentar">("substituir");
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);
  const toast = useToast();
  async function enviar(files: File[]) {
    if (!files[0]) return;
    setErro(null);
    setOcupado(true);
    try {
      const fd = new FormData();
      fd.append("arquivo", files[0]);
      const r = await api.post<{ linhas: Linha[]; importadas: number; avisos: string[]; informacoes?: string[] }>(
        `/api/tabela/importar?modo=${modo}${abaId ? `&aba_id=${abaId}` : ""}`,
        fd,
      );
      toast(`${r.importadas} linha(s) importada(s).${r.avisos.length ? ` ${r.avisos.length} aviso(s).` : ""}`);
      (r.informacoes ?? []).forEach((a) => toast(a));
      r.avisos.slice(0, 3).forEach((a) => toast(a, "erro"));
      concluido(r.linhas);
    } catch (e) {
      setErro(e);
    } finally {
      setOcupado(false);
    }
  }
  return (
    <Dialogo titulo="Importar planilha" fechar={fechar}>
      <p className="importar__intro">
        Excel (.xlsx) ou CSV com uma nota por linha, assim
        {locacao === "moveis"
          ? " (esta aba é de locação de bens móveis: entram também as colunas dos bens)"
          : locacao
            ? " (esta aba é de aluguel: entram também as colunas do imóvel)"
            : ""}
        {exterior && !locacao ? " (esta aba é de exportação: entram também as colunas do tomador no exterior, com o CNPJ/CPF vazio)" : ""}:
      </p>
      <div className="importar__exemplo" role="region" aria-label="Exemplo de planilha" tabIndex={0}>
        <table>
          <thead>
            <tr>
              {modelo.titulos.map((t, i) => (
                <th key={t.titulo} className="importar__col">
                  {letraColuna(i)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr className="importar__titulos">
              {modelo.titulos.map((t) => (
                <td key={t.titulo}>
                  {t.titulo}
                  {t.obrigatorio && (
                    <b className="importar__obrigatorio" aria-label={t.obrigatorio === "exterior" ? "obrigatório para tomador no exterior" : "obrigatório"}>
                      {" "}
                      {t.obrigatorio === "exterior" ? "**" : "*"}
                    </b>
                  )}
                </td>
              ))}
            </tr>
            {modelo.linhas.map((l, n) => (
              <tr key={n}>
                {l.map((c, i) => (
                  <td key={i} className={modelo.titulos[i].num ? (i === 1 ? "num" : "num importar__valor") : undefined}>
                    {c}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="importar__dica">
        <span className="legenda-obrigatorio">
          <b aria-hidden="true">*</b> Obrigatório{locacao ? legendaLocacao(locacao, camposLoc) : ""}.
        </span>{" "}
        {exterior && (
          <>
            <LegendaExterior />{" "}
          </>
        )}
        A linha de títulos é opcional (sem ela, vale a ordem acima{locacao ? ", só para as 4 primeiras colunas" : ""}). O nome pode ficar vazio: o
        sistema busca pelo CNPJ.{" "}
        <button type="button" className="btn-texto" onClick={() => baixarModelo(colunas)}>
          Baixar modelo
        </button>
      </p>
      <div className="importar__modo" role="radiogroup" aria-label="O que fazer com as linhas atuais">
        <button type="button" role="radio" aria-checked={modo === "substituir"} onClick={() => setModo("substituir")}>
          Substituir a tabela
        </button>
        <button type="button" role="radio" aria-checked={modo === "acrescentar"} onClick={() => setModo("acrescentar")}>
          Acrescentar no fim
        </button>
      </div>
      <ZonaArquivo aceitar=".xlsx,.xlsm,.csv,.txt" titulo={ocupado ? "Importando…" : "Escolha ou arraste a planilha"} dica={modo === "substituir" ? "As linhas atuais desta aba serão trocadas pela planilha" : "As linhas da planilha entram depois das atuais"} onArquivos={enviar} />
      <div style={{ marginTop: 12 }}>
        <ErroCaixa erro={erro} titulo="Não foi possível importar" />
      </div>
      <details className="importar__shopee">
        <summary>Afiliado da Shopee?</summary>
        <p>
          Envie o <b>relatório de comissões</b> ou o <b>NF/RPA</b> da Central do Afiliado do jeito que veio: sai uma linha por loja com a comissão paga
          por ela. O relatório de comissões não traz o CNPJ: preencha na primeira vez, e nos meses seguintes a loja é reconhecida pelo nome.
        </p>
      </details>
    </Dialogo>
  );
}

const GRUPOS_LOCACAO: GrupoLocacao[] = ["loc_identificacao", "loc_outras"];
/** Título e explicação dos grupos de colunas da locação; sem texto, o grupo não existe naquela aba. */
const TEXTOS_GRUPO: Record<Exclude<TipoLocacao, null>, Partial<Record<GrupoLocacao, [string, string]>>> = {
  imovel: {
    loc_identificacao: ["Endereço do imóvel na linha", "CEP, endereço, inscrição imobiliária e CIB, para o imóvel que não está no cadastro de Bens."],
    loc_outras: ["Outras parcelas do aluguel", "Copropriedade, valor total, emolumentos, redutor social e outras parcelas."],
  },
  moveis: {
    loc_identificacao: ["NCM e descrição na linha", "Para o equipamento que não está no cadastro de Bens."],
  },
};

/** Botão "Colunas": liga e desliga as colunas opcionais (informações adicionais, competência e grupos da locação). */
function DialogoColunas({
  visiveis,
  linhas,
  locacao,
  grupos,
  mudar,
  fechar,
}: {
  visiveis: OptId[];
  linhas: Linha[];
  locacao: TipoLocacao;
  grupos: Record<GrupoLocacao, boolean>;
  mudar: (id: OptId | GrupoLocacao, mostrar: boolean) => void;
  fechar: () => void;
}) {
  const itens: { id: OptId | GrupoLocacao; title: string; explicacao: string; visivel: boolean; preenchidas: number }[] = [
    ...COLUNAS_OPCIONAIS.map((c) => ({
      id: c.id,
      title: c.title,
      explicacao: c.explicacao,
      visivel: visiveis.includes(c.id),
      preenchidas: linhas.filter((l) => !!l[c.id]).length,
    })),
    ...GRUPOS_LOCACAO.flatMap((g) => {
      const textos = locacao && TEXTOS_GRUPO[locacao][g];
      if (!textos) return [];
      return [{ id: g, title: textos[0], explicacao: textos[1], visivel: grupos[g], preenchidas: linhas.filter((l) => usaGrupo([l], locacao, g)).length }];
    }),
  ];
  return (
    <Dialogo titulo="Colunas da tabela" fechar={fechar}>
      <p style={{ marginTop: 0 }}>Nome, CNPJ/CPF, Valor e Descrição aparecem sempre. Estas são opcionais:</p>
      {itens.map((c) => (
          <label key={c.id} className="campo-check" style={{ display: "flex", gap: 10, alignItems: "flex-start", marginBottom: 14 }}>
            <input type="checkbox" checked={c.visivel} onChange={(e) => mudar(c.id, e.target.checked)} />
            <span>
              <b>{c.title}</b>
              {c.preenchidas > 0 && (
                <span className="num" style={{ marginLeft: 8, color: "var(--grafite)" }}>
                  {c.preenchidas} linha(s) preenchida(s)
                </span>
              )}
              <br />
              <small>{c.explicacao}</small>
            </span>
          </label>
      ))}
      <p style={{ marginBottom: 0 }}>
        <small>Coluna escondida com algo preenchido continua indo para a nota.</small>
      </p>
    </Dialogo>
  );
}
