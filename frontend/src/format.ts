// Formatação e validação no padrão brasileiro (espelha backend/src/emissor/nfse/documentos.py).

export function soDocumento(v: string): string {
  return (v || "").replace(/[^0-9A-Za-z]/g, "").toUpperCase();
}

export function formatarDocumento(v: string | null | undefined): string {
  const s = soDocumento(v || "");
  if (s.length === 14) return `${s.slice(0, 2)}.${s.slice(2, 5)}.${s.slice(5, 8)}/${s.slice(8, 12)}-${s.slice(12)}`;
  if (s.length === 11) return `${s.slice(0, 3)}.${s.slice(3, 6)}.${s.slice(6, 9)}-${s.slice(9)}`;
  return v || "";
}

export function cnpjValido(v: string): boolean {
  const s = soDocumento(v);
  if (!/^[0-9A-Z]{12}[0-9]{2}$/.test(s) || new Set(s).size === 1) return false;
  const val = (c: string) => c.charCodeAt(0) - 48;
  const p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
  const p2 = [6, ...p1];
  for (const [pesos, pos] of [
    [p1, 12],
    [p2, 13],
  ] as const) {
    const soma = pesos.reduce((acc, p, i) => acc + val(s[i]) * p, 0);
    let dv = 11 - (soma % 11);
    if (dv >= 10) dv = 0;
    if (Number(s[pos]) !== dv) return false;
  }
  return true;
}

export function cpfValido(v: string): boolean {
  const s = (v || "").replace(/\D/g, "");
  if (s.length !== 11 || new Set(s).size === 1) return false;
  for (const pos of [9, 10]) {
    let soma = 0;
    for (let i = 0; i < pos; i++) soma += Number(s[i]) * (pos + 1 - i);
    if (Number(s[pos]) !== ((soma * 10) % 11) % 10) return false;
  }
  return true;
}

export function documentoValido(v: string): boolean {
  const s = soDocumento(v);
  return s.length === 11 ? cpfValido(s) : cnpjValido(s);
}

const moedaFmt = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

export function moeda(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "";
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? moedaFmt.format(n) : String(v);
}

/** "1.234,56" | "1234.56" | "R$ 450" → "1234.56"; "" se vazio; null se inválido. */
export function parseValor(v: string): string | null {
  let s = (v || "").replace(/R\$|\s| /g, "");
  if (!s) return "";
  // "=300+23+52" (como no Excel): guarda o resultado da conta.
  if (s.startsWith("=")) {
    const r = avaliarConta(s.slice(1));
    return r === null ? null : r.toFixed(2);
  }
  if (s.includes(",")) s = s.replace(/\./g, "").replace(",", ".");
  else if ((s.match(/\./g) || []).length > 1) s = s.replace(/\./g, "");
  const n = Number(s);
  return Number.isFinite(n) ? n.toFixed(2) : null;
}

/** Número de uma conta, escrito como no Brasil ("1.234,56") ou com ponto decimal ("300.5"). */
function numeroDaConta(texto: string): number | null {
  let s = texto;
  // Na conta, "1.000" é mil (o ponto separa milhares, como no Brasil); "300.5" continua decimal.
  if (s.includes(",") || /^\d{1,3}(\.\d{3})+$/.test(s)) s = s.replace(/\./g, "").replace(",", ".");
  if (!/^(\d+\.?\d*|\.\d+)$/.test(s)) return null;
  return Number(s);
}

/**
 * Conta simples digitada numa célula de valor, sem o "=": números, + - * / e parênteses ("300+23+52",
 * "(1.200,00 - 200) / 2", "3 x 150"). Analisador próprio (nunca `eval`); conta inválida ou divisão por zero = null.
 */
export function avaliarConta(expressao: string): number | null {
  const fichas = (expressao || "")
    .replace(/R\$|\s| /g, "")
    .replace(/[x×]/gi, "*")
    .replace(/÷/g, "/")
    .match(/[\d.,]+|[-+*/()]|./g);
  if (!fichas || fichas.length > 200) return null;
  let i = 0;
  const soma = (): number | null => {
    let a = produto();
    while (a !== null && (fichas[i] === "+" || fichas[i] === "-")) {
      const op = fichas[i++];
      const b = produto();
      a = b === null ? null : op === "+" ? a + b : a - b;
    }
    return a;
  };
  const produto = (): number | null => {
    let a = fator();
    while (a !== null && (fichas[i] === "*" || fichas[i] === "/")) {
      const op = fichas[i++];
      const b = fator();
      if (b === null || (op === "/" && b === 0)) return null;
      a = op === "*" ? a * b : a / b;
    }
    return a;
  };
  const fator = (): number | null => {
    const f = fichas[i++];
    if (f === undefined) return null;
    if (f === "-" || f === "+") {
      const v = fator();
      return v === null ? null : f === "-" ? -v : v;
    }
    if (f === "(") {
      const v = soma();
      return fichas[i++] === ")" ? v : null;
    }
    return numeroDaConta(f);
  };
  const r = soma();
  if (r === null || i !== fichas.length || !Number.isFinite(r)) return null;
  return Math.round(r * 100) / 100;
}

export function dataHora(v: string | null | undefined): string {
  if (!v) return "";
  const d = new Date(v);
  return Number.isNaN(d.getTime())
    ? v
    : d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function data(v: string | null | undefined): string {
  if (!v) return "";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleDateString("pt-BR");
}

export function cep(v: string | null | undefined): string {
  const s = (v || "").replace(/\D/g, "");
  return s.length === 8 ? `${s.slice(0, 5)}-${s.slice(5)}` : v || "";
}

export const STATUS_ROTULO: Record<string, string> = {
  pendente: "Na fila",
  processando: "Enviando",
  autorizada: "Autorizada",
  rejeitada: "Rejeitada",
  erro: "Erro",
  nao_enviada: "Não enviada",
  cancelada: "Cancelada",
  substituida: "Substituída",
};

/** "há 5 min", "há 2 h" ou data/hora para períodos maiores. */
export function haQuanto(iso: string | null | undefined): string {
  if (!iso) return "—";
  const min = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (min < 1) return "agora há pouco";
  if (min < 60) return `há ${min} min`;
  if (min < 24 * 60) return `há ${Math.floor(min / 60)} h`;
  return `em ${dataHora(iso)}`;
}

/** Texto copiado do Excel/Sheets (TSV; células com tab/quebra/aspas vêm entre aspas). */
export function parseTSV(texto: string): string[][] {
  const t = texto.replace(/\r\n?/g, "\n").replace(/\n$/, "");
  const linhas: string[][] = [];
  let linha: string[] = [];
  let cel = "";
  let aspas = false;
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (aspas) {
      if (c === '"' && t[i + 1] === '"') {
        cel += '"';
        i++;
      } else if (c === '"') aspas = false;
      else cel += c;
    } else if (c === '"' && cel === "") aspas = true;
    else if (c === "\t") {
      linha.push(cel);
      cel = "";
    } else if (c === "\n") {
      linha.push(cel);
      linhas.push(linha);
      linha = [];
      cel = "";
    } else cel += c;
  }
  linha.push(cel);
  linhas.push(linha);
  return linhas;
}

/**
 * Bloco colado sobre uma faixa selecionada maior que ele (como no Excel/Sheets): repete o bloco para cobrir a faixa
 * quando a altura (ou a largura) da faixa é múltipla da do bloco. Ex.: uma linha copiada e 12 linhas selecionadas →
 * a linha nas 12; uma célula numa faixa → a faixa inteira. Faixa que não é múltipla recebe o bloco uma vez nessa
 * direção.
 */
export function repetirNaFaixa(bloco: readonly (readonly string[])[], largura: number, altura: number): string[][] {
  const h = bloco.length;
  const w = Math.max(0, ...bloco.map((l) => l.length));
  if (!h || !w) return bloco.map((l) => [...l]);
  const linhas = altura > h && altura % h === 0 ? altura : h;
  const colunas = largura > w && largura % w === 0 ? largura : w;
  return Array.from({ length: linhas }, (_, y) =>
    Array.from({ length: colunas }, (_, x) => bloco[y % h][x % w] ?? ""),
  );
}


/** Nome do tomador para mostrar: nota sem tomador (sem nome e sem CNPJ/CPF) aparece como "Sem tomador". */
export function nomeTomador(e: { tomador_nome: string; tomador_documento: string }): string {
  return e.tomador_nome || (e.tomador_documento ? "" : "Sem tomador");
}

const MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

/**
 * Competência digitada na tabela (mesma regra de `services/competencia.py`): Date, null se vazia (= dia da emissão)
 * ou undefined se não dá para ler.
 */
export function lerCompetencia(texto: string | null | undefined, hoje = new Date()): Date | null | undefined {
  const t = (texto ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "")
    .replace(/[.-]/g, "/");
  if (!t) return null;
  const ano = (a: string) => (a.length <= 2 ? 2000 + Number(a) : Number(a));
  const data = (a: number, m: number, d: number) => {
    const r = new Date(a, m - 1, d);
    return r.getFullYear() === a && r.getMonth() === m - 1 && r.getDate() === d ? r : undefined;
  };
  let m: RegExpMatchArray | null;
  if ((m = t.match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})(t.*)?$/))) return data(+m[1], +m[2], +m[3]);
  if ((m = t.match(/^(\d{1,2})\/(\d{1,2})\/(\d{2}|\d{4})$/))) return data(ano(m[3]), +m[2], +m[1]);
  if ((m = t.match(/^(\d{1,2})\/(\d{4})$/))) return data(+m[2], +m[1], 1);
  if ((m = t.match(/^([a-z]{3})[a-z]*\/(\d{2}|\d{4})$/))) {
    const i = MESES_CURTOS.indexOf(m[1]);
    return i < 0 ? undefined : data(ano(m[2]), i + 1, 1);
  }
  if ((m = t.match(/^(\d{1,2})$/))) return data(hoje.getFullYear(), hoje.getMonth() + 1, +m[1]);
  return undefined;
}
