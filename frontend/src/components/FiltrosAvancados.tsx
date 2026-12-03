import { useEffect, useId, useMemo, useState } from "react";
import type { Empresa } from "../api";
import { formatarDocumento, moeda, parseValor } from "../format";
import { filtrarEmpresas, useEmpresas } from "./Empresas";
import { useTributacoes } from "./Abas";

// Filtros avançados da aba Emissões: escondidos atrás de um botão (pedido do Iuri). Cada filtro é um campo da nota
// que o usuário acrescenta; com mais de uma empresa, o seletor de empresas pesquisa as notas de várias de uma vez
// (vem marcado só com a empresa aberta). Os valores vão como parâmetros nomeados para /api/emissoes, a planilha e o
// ZIP (lista fechada no servidor: FiltroNotas em routes_emissoes.py).

export type CampoAvancado = "tomador" | "tomador_nome" | "numero" | "chave" | "valor" | "descricao" | "tributacao" | "dps";

export interface Avancados {
  /** Empresas pesquisadas; vazio = só a aberta. */
  empresas: number[];
  /** Campos acrescentados, na ordem em que entraram. */
  ativos: CampoAvancado[];
  /** Valores digitados, pelas chaves de CHAVES (texto como digitado). */
  valores: Record<string, string>;
}

export const SEM_AVANCADOS: Avancados = { empresas: [], ativos: [], valores: {} };

/** Tributação das configurações (o servidor reconhece este valor; as notas não guardam o nome dela). */
const TRIBUTACAO_PADRAO = "__padrao__";

interface DefCampo {
  rotulo: string;
  grupo: "Tomador" | "Nota" | "Valores e tributação";
  /** Chaves do valor: uma (é/contém) ou duas (de/até, mínimo/máximo). */
  chaves: string[];
}

const CAMPOS: Record<CampoAvancado, DefCampo> = {
  tomador: { rotulo: "CNPJ/CPF do tomador", grupo: "Tomador", chaves: ["tomador"] },
  tomador_nome: { rotulo: "Nome do tomador", grupo: "Tomador", chaves: ["tomador_nome"] },
  numero: { rotulo: "Número da NFS-e", grupo: "Nota", chaves: ["numero_de", "numero_ate"] },
  chave: { rotulo: "Chave de acesso", grupo: "Nota", chaves: ["chave"] },
  descricao: { rotulo: "Descrição", grupo: "Nota", chaves: ["descricao"] },
  dps: { rotulo: "Número da DPS", grupo: "Nota", chaves: ["dps_de", "dps_ate"] },
  valor: { rotulo: "Valor do serviço", grupo: "Valores e tributação", chaves: ["valor_min", "valor_max"] },
  tributacao: { rotulo: "Tributação", grupo: "Valores e tributação", chaves: ["tributacao"] },
};
const ORDEM = Object.keys(CAMPOS) as CampoAvancado[];
const GRUPOS = ["Tomador", "Nota", "Valores e tributação"] as const;

const digitos = (v: string) => (v || "").replace(/\D/g, "");
/** Valor digitado no filtro: "1.000" é mil (como se escreve no Brasil); o resto como na tabela. */
const valorFiltro = (v: string) => {
  const s = (v || "").replace(/R\$|\s/g, "");
  return parseValor(/^\d{1,3}(\.\d{3})+$/.test(s) ? s.replace(/\./g, "") : s);
};

/** Parâmetros da consulta (só os preenchidos e válidos). */
export function paramsAvancados(av: Avancados, atual: number | null | undefined): [string, string][] {
  const p: [string, string][] = [];
  const outras = av.empresas.filter((id) => id !== atual);
  if (outras.length && av.empresas.length) p.push(["empresas", [...new Set(av.empresas)].sort((a, b) => a - b).join(",")]);
  for (const campo of av.ativos) {
    const v = av.valores;
    switch (campo) {
      case "tomador": {
        const doc = (v.tomador || "").replace(/[^0-9A-Za-z]/g, "");
        if (doc) p.push(["tomador", doc]);
        break;
      }
      case "chave": {
        const c = (v.chave || "").replace(/[^0-9A-Za-z]/g, "");
        if (c) p.push(["chave", c]);
        break;
      }
      case "tomador_nome":
      case "descricao":
        if ((v[campo] || "").trim()) p.push([campo, v[campo].trim()]);
        break;
      case "tributacao":
        if (v.tributacao) p.push(["tributacao", v.tributacao]);
        break;
      case "numero":
      case "dps":
        for (const k of CAMPOS[campo].chaves) if (digitos(v[k])) p.push([k, digitos(v[k])]);
        break;
      case "valor":
        for (const k of CAMPOS.valor.chaves) {
          const n = valorFiltro(v[k] || "");
          if (n) p.push([k, n]);
        }
        break;
    }
  }
  return p;
}

/** Resumo de um filtro em uso, para a linha abaixo da barra ("Valor ≥ R$ 1.000,00"). */
function resumo(campo: CampoAvancado, v: Record<string, string>, nomePadrao: string): string | null {
  const faixa = (de: string, ate: string, fmt: (x: string) => string) =>
    de && ate ? `${fmt(de)} a ${fmt(ate)}` : de ? `≥ ${fmt(de)}` : ate ? `≤ ${fmt(ate)}` : null;
  const rot = CAMPOS[campo].rotulo;
  switch (campo) {
    case "tomador": {
      const d = (v.tomador || "").replace(/[^0-9A-Za-z]/g, "");
      if (!d) return null;
      return d.length === 11 || d.length === 14 ? `Tomador ${formatarDocumento(d)}` : `Tomador começa com ${d}`;
    }
    case "chave":
      return (v.chave || "").trim() ? `Chave …${v.chave.replace(/[^0-9A-Za-z]/g, "").slice(-8)}` : null;
    case "tomador_nome":
    case "descricao":
      return (v[campo] || "").trim() ? `${rot} contém “${v[campo].trim()}”` : null;
    case "tributacao":
      return v.tributacao ? `Tributação ${v.tributacao === TRIBUTACAO_PADRAO ? nomePadrao : v.tributacao}` : null;
    case "numero":
    case "dps": {
      const f = faixa(digitos(v[CAMPOS[campo].chaves[0]]), digitos(v[CAMPOS[campo].chaves[1]]), (x) => x);
      if (!f) return null;
      const so = digitos(v[CAMPOS[campo].chaves[0]]) && !digitos(v[CAMPOS[campo].chaves[1]]) && campo === "numero";
      return so ? `NFS-e nº ${digitos(v.numero_de)}` : `${rot} ${f}`;
    }
    case "valor": {
      const de = valorFiltro(v.valor_min || "") || "";
      const ate = valorFiltro(v.valor_max || "") || "";
      const f = faixa(de, ate, moeda);
      return f ? `Valor ${f}` : null;
    }
  }
}

// --- link da pesquisa -----------------------------------------------------------------------------------
// Os filtros avançados ficam no endereço (#/emissoes?empresas=1,3&valor_min=1000...): recarregar a página ou
// mandar o link abre a mesma pesquisa. A empresa aberta continua sendo a da aba.

export function avancadosDoEndereco(): Avancados {
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  const valores: Record<string, string> = {};
  const ativos: CampoAvancado[] = [];
  for (const campo of ORDEM) {
    const tem = CAMPOS[campo].chaves.filter((k) => q.get(k));
    if (!tem.length) continue;
    ativos.push(campo);
    for (const k of tem) valores[k] = k.startsWith("valor_") ? moeda(q.get(k)!).replace(/R\$\s?/, "") : q.get(k)!;
  }
  const empresas = (q.get("empresas") || "")
    .split(",")
    .map((x) => Number(x))
    .filter((n) => Number.isInteger(n) && n > 0);
  return { empresas, ativos, valores };
}

export function gravarNoEndereco(av: Avancados, atual: number | null | undefined) {
  const [rota, busca = ""] = location.hash.split("?");
  if (!rota.startsWith("#/emissoes")) return;
  const q = new URLSearchParams(busca);
  for (const c of ORDEM) for (const k of CAMPOS[c].chaves) q.delete(k);
  q.delete("empresas");
  for (const [k, v] of paramsAvancados(av, atual)) q.set(k, v);
  const novo = `${rota}${q.toString() ? `?${q}` : ""}`;
  if (novo !== location.hash) history.replaceState(history.state, "", novo);
}

// --- tela -------------------------------------------------------------------------------------------------

/** Quantos filtros avançados estão valendo (o seletor de empresas conta como um). */
export function contarAvancados(av: Avancados, atual: number | null | undefined): number {
  const p = paramsAvancados(av, atual);
  const campos = new Set(p.map(([k]) => ORDEM.find((c) => CAMPOS[c].chaves.includes(k)) ?? k));
  return campos.size;
}

/** Linha curta abaixo da barra: o que está valendo, com × para tirar cada filtro (aparece aberto ou fechado). */
export function ResumoAvancados({
  av,
  mudar,
  empresasLista,
  atual,
}: {
  av: Avancados;
  mudar: (av: Avancados) => void;
  empresasLista: Empresa[];
  atual: number | null | undefined;
}) {
  const nomePadrao = useTributacoes().data?.padrao_nome || "Tributação padrão";
  const itens: { chave: string; texto: string; tirar: () => void }[] = [];
  const outras = av.empresas.filter((id) => id !== atual);
  if (outras.length) {
    const n = new Set(av.empresas).size;
    const nomes = empresasLista.filter((e) => av.empresas.includes(e.id)).map((e) => e.nome);
    itens.push({
      chave: "empresas",
      texto: n === empresasLista.length && n > 1 ? `Todas as ${n} empresas` : nomes.length <= 2 ? nomes.join(" e ") : `${n} empresas`,
      tirar: () => mudar({ ...av, empresas: [] }),
    });
  }
  for (const campo of av.ativos) {
    const t = resumo(campo, av.valores, nomePadrao);
    if (!t) continue;
    itens.push({ chave: campo, texto: t, tirar: () => mudar(tirarCampo(av, campo)) });
  }
  if (!itens.length) return null;
  return (
    <div className="filtros-resumo" aria-label="Filtros avançados em uso">
      {itens.map((i) => (
        <span key={i.chave} className="filtros-resumo__item">
          {i.texto}
          <button type="button" aria-label={`Tirar o filtro: ${i.texto}`} title="Tirar este filtro" onClick={i.tirar}>
            ×
          </button>
        </span>
      ))}
      {itens.length > 1 && (
        <button type="button" className="link" onClick={() => mudar(SEM_AVANCADOS)}>
          Limpar filtros avançados
        </button>
      )}
    </div>
  );
}

function tirarCampo(av: Avancados, campo: CampoAvancado): Avancados {
  const valores = { ...av.valores };
  for (const k of CAMPOS[campo].chaves) delete valores[k];
  return { ...av, ativos: av.ativos.filter((c) => c !== campo), valores };
}

/** Painel aberto pelo botão "Filtros avançados": seletor de empresas (quando há mais de uma) e filtros por campo. */
export function PainelAvancados({
  av,
  mudar,
  empresasLista,
  atual,
}: {
  av: Avancados;
  mudar: (av: Avancados) => void;
  empresasLista: Empresa[];
  atual: number | null | undefined;
}) {
  const id = useId();
  const varias = empresasLista.length > 1;
  // Edição local dos textos: a consulta só muda depois de uma pausa na digitação.
  const [valores, setValores] = useState(av.valores);
  useEffect(() => setValores(av.valores), [av.valores]);
  useEffect(() => {
    if (valores === av.valores) return;
    const t = setTimeout(() => mudar({ ...av, valores }), 350);
    return () => clearTimeout(t);
  }, [valores]); // eslint-disable-line react-hooks/exhaustive-deps

  const disponiveis = ORDEM.filter((c) => !av.ativos.includes(c));
  const val = (k: string) => valores[k] ?? "";
  const setVal = (k: string, v: string) => setValores((x) => ({ ...x, [k]: v }));

  return (
    <section className="filtros-avancados" aria-label="Filtros avançados">
      {varias && <SeletorEmpresas av={av} mudar={mudar} empresasLista={empresasLista} atual={atual} />}
      <div className="filtros-avancados__campos">
        <h3 className="filtros-avancados__titulo">Filtrar por campo</h3>
        {av.ativos.length === 0 && (
          <p className="filtros-avancados__vazio">Escolha um campo para filtrar as notas: tomador, número, chave, valor, descrição, tributação ou DPS.</p>
        )}
        {av.ativos.map((campo) => (
          <div key={campo} className="filtro-campo">
            <span className="filtro-campo__rotulo" id={`${id}-${campo}`}>{CAMPOS[campo].rotulo}</span>
            <div className="filtro-campo__controles">
              <ControlesCampo campo={campo} val={val} setVal={setVal} rotulo={`${id}-${campo}`} />
            </div>
            <button
              type="button"
              className="btn btn--pequeno btn--fantasma btn--icone"
              aria-label={`Tirar o filtro ${CAMPOS[campo].rotulo}`}
              title="Tirar este filtro"
              onClick={() => mudar(tirarCampo({ ...av, valores }, campo))}
            >
              ×
            </button>
          </div>
        ))}
        {disponiveis.length > 0 && (
          <label className="filtro-adicionar">
            <span className="sr-only">Adicionar filtro</span>
            <select
              value=""
              onChange={(e) => {
                const c = e.target.value as CampoAvancado;
                if (!c) return;
                mudar({ ...av, valores, ativos: [...av.ativos, c] });
                // Foco no campo novo (o select volta a "+ Adicionar filtro").
                requestAnimationFrame(() =>
                  document.querySelector<HTMLElement>(`[aria-labelledby="${id}-${c}"] input, [aria-labelledby="${id}-${c}"] select, input[aria-labelledby="${id}-${c}"], select[aria-labelledby="${id}-${c}"]`)?.focus(),
                );
              }}
            >
              <option value="">+ Adicionar filtro</option>
              {GRUPOS.map((g) => {
                const doGrupo = disponiveis.filter((c) => CAMPOS[c].grupo === g);
                return doGrupo.length ? (
                  <optgroup key={g} label={g}>
                    {doGrupo.map((c) => (
                      <option key={c} value={c}>
                        {CAMPOS[c].rotulo}
                      </option>
                    ))}
                  </optgroup>
                ) : null;
              })}
            </select>
          </label>
        )}
      </div>
    </section>
  );
}

function ControlesCampo({
  campo,
  val,
  setVal,
  rotulo,
}: {
  campo: CampoAvancado;
  val: (k: string) => string;
  setVal: (k: string, v: string) => void;
  rotulo: string;
}) {
  const tribs = useTributacoes();
  const nomePadrao = tribs.data?.padrao_nome || "Tributação padrão";
  const texto = (k: string, placeholder: string, extra: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <input className="input" aria-labelledby={rotulo} value={val(k)} placeholder={placeholder} onChange={(e) => setVal(k, e.target.value)} {...extra} />
  );
  const faixa = (de: string, ate: string, ph: [string, string], extra: React.InputHTMLAttributes<HTMLInputElement>) => (
    <span className="filtro-campo__faixa" role="group" aria-labelledby={rotulo}>
      <input className="input num" aria-label="de" value={val(de)} placeholder={ph[0]} onChange={(e) => setVal(de, e.target.value)} {...extra} />
      <span aria-hidden>até</span>
      <input className="input num" aria-label="até" value={val(ate)} placeholder={ph[1]} onChange={(e) => setVal(ate, e.target.value)} {...extra} />
    </span>
  );
  switch (campo) {
    case "tomador":
      return texto("tomador", "CNPJ, CPF ou o começo (raiz do CNPJ pega as filiais)", { className: "input num", spellCheck: false });
    case "tomador_nome":
      return texto("tomador_nome", "Parte do nome");
    case "descricao":
      return texto("descricao", "Parte da descrição");
    case "chave":
      return texto("chave", "50 caracteres da chave de acesso", { className: "input num", spellCheck: false });
    case "numero":
      return faixa("numero_de", "numero_ate", ["nº", "nº (opcional)"], { inputMode: "numeric" });
    case "dps":
      return faixa("dps_de", "dps_ate", ["nº", "nº"], { inputMode: "numeric" });
    case "valor":
      return faixa("valor_min", "valor_max", ["mínimo", "máximo"], { inputMode: "decimal" });
    case "tributacao":
      return (
        <select className="input" aria-labelledby={rotulo} value={val("tributacao")} onChange={(e) => setVal("tributacao", e.target.value)}>
          <option value="">Escolha…</option>
          <option value={TRIBUTACAO_PADRAO}>{nomePadrao}</option>
          {(tribs.data?.itens ?? []).map((t) => (
            <option key={t.id} value={t.nome}>
              {t.nome}
            </option>
          ))}
        </select>
      );
  }
}

/** Empresas pesquisadas: abre marcado só com a aberta; "Marcar todas" junta as notas de todas numa lista só. */
function SeletorEmpresas({
  av,
  mudar,
  empresasLista,
  atual,
}: {
  av: Avancados;
  mudar: (av: Avancados) => void;
  empresasLista: Empresa[];
  atual: number | null | undefined;
}) {
  const [busca, setBusca] = useState("");
  const marcadas = useMemo(() => new Set(av.empresas.length ? av.empresas : atual ? [atual] : []), [av.empresas, atual]);
  const ordenadas = useMemo(
    () =>
      [...empresasLista].sort((a, b) => (a.id === atual ? -1 : b.id === atual ? 1 : a.nome.localeCompare(b.nome, "pt-BR"))),
    [empresasLista, atual],
  );
  const visiveis = empresasLista.length >= 5 ? filtrarEmpresas(ordenadas, busca) : ordenadas;
  const definir = (ids: Set<number>) => {
    const lista = [...ids];
    // Só a aberta = sem o parâmetro (a consulta de sempre).
    mudar({ ...av, empresas: lista.length === 1 && lista[0] === atual ? [] : lista });
  };
  const alternar = (id: number) => {
    const n = new Set(marcadas);
    if (n.has(id)) {
      if (n.size === 1) return; // ao menos uma empresa
      n.delete(id);
    } else n.add(id);
    definir(n);
  };
  return (
    <div className="filtros-avancados__empresas">
      <h3 className="filtros-avancados__titulo">
        Pesquisar nas empresas <span className="num">{marcadas.size} de {empresasLista.length}</span>
      </h3>
      {empresasLista.length >= 5 && (
        <input className="input" type="search" placeholder="Buscar empresa ou CNPJ" aria-label="Buscar empresa" value={busca} onChange={(e) => setBusca(e.target.value)} />
      )}
      <ul className="seletor-empresas">
        {visiveis.map((e) => (
          <li key={e.id}>
            <label>
              <input type="checkbox" checked={marcadas.has(e.id)} disabled={marcadas.size === 1 && marcadas.has(e.id)} onChange={() => alternar(e.id)} />
              <span className="seletor-empresas__nome">{e.nome}</span>
              <span className="seletor-empresas__doc num">{e.cnpj ? formatarDocumento(e.cnpj) : ""}</span>
              {e.id === atual ? (
                <span className="seletor-empresas__tag seletor-empresas__tag--atual">aberta</span>
              ) : e.acesso === "procuracao" ? (
                <span className="seletor-empresas__tag">procuração</span>
              ) : null}
            </label>
          </li>
        ))}
        {visiveis.length === 0 && <li className="seletor-empresas__vazio">Nenhuma empresa com “{busca}”.</li>}
      </ul>
      <div className="seletor-empresas__acoes">
        <button type="button" className="link" onClick={() => definir(new Set(empresasLista.map((e) => e.id)))}>
          Marcar todas ({empresasLista.length})
        </button>
        <button type="button" className="link" onClick={() => mudar({ ...av, empresas: [] })}>
          Só a aberta
        </button>
      </div>
    </div>
  );
}

/** Empresas que o usuário acessa (as ativas) e a aberta nesta aba. */
export function useEmpresasDaPesquisa() {
  const q = useEmpresas();
  return { lista: q.data?.empresas ?? [], atual: q.data?.atual ?? null };
}
