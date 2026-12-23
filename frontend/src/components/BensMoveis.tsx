import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { api } from "../api";
import { ehEnter } from "../ui";
import { EscolherBem } from "./EscolherBem";

/**
 * Locação de bens móveis (subitem 99.04.01, grupo IBSCBS/bensMoveis da NT 009): cada bem tem o NCM, a descrição e a
 * quantidade. As chaves do corpo são as da planilha (emissor/nfse/bens_moveis.py, CAMPOS): vários bens vão separados
 * por ";" na mesma ordem nas três chaves.
 */
export interface BemMovel {
  ncm: string;
  bem: string;
  quantidade: string;
}

export const SERVICO_BENS_MOVEIS = "990401";
export const ehBensMoveis = (c: string | null | undefined) => c === SERVICO_BENS_MOVEIS;
const bemVazio: BemMovel = { ncm: "", bem: "", quantidade: "1" };
const MAX_BENS = 1000;

interface ItemNcm {
  codigo: string;
  descricao: string;
}

export const digitosNcm = (t: string) => t.replace(/[\s.]/g, "");
export const formatarNcm = (c: string) => (c.length === 8 ? `${c.slice(0, 4)}.${c.slice(4, 6)}.${c.slice(6)}` : c);
const partes = (t: string | undefined) => (t ?? "").split(";").map((p) => p.trim());

/** Bens de dados da cópia de uma nota ou da planilha (chaves ncm, bem e quantidade). */
export function bensDe(d: Record<string, string> | null | undefined): BemMovel[] {
  if (!d?.ncm) return [{ ...bemVazio }];
  const ncms = partes(d.ncm);
  const descs = partes(d.bem);
  const qtds = partes(d.quantidade);
  return ncms.map((ncm, i) => ({ ncm, bem: descs[i] ?? "", quantidade: qtds[i] || "1" }));
}

/** O que falta para a Sefin aceitar (E0963, E0974); o NCM inexistente (E0973) o servidor confere. */
export function faltaNosBens(bens: BemMovel[]): string[] {
  const falta: string[] = [];
  if (!bens.some((b) => b.ncm.trim())) return ["NCM do bem locado"];
  bens.forEach((b, i) => {
    const n = bens.length > 1 ? ` do ${i + 1}º bem` : " do bem";
    if (!/^\d{8}$/.test(digitosNcm(b.ncm))) falta.push(`NCM${n} (8 dígitos)`);
    const q = Number(b.quantidade.trim() || "1");
    if (!Number.isInteger(q) || q < 1 || q > 999) falta.push(`quantidade${n} (de 1 a 999)`);
  });
  return falta;
}

/** Corpo para o servidor: as três chaves, com os bens separados por ";". Descrição vazia = a da tabela NCM. */
export function corpoBens(bens: BemMovel[]): Record<string, string> {
  const usados = bens.filter((b) => b.ncm.trim());
  const corpo: Record<string, string> = { ncm: usados.map((b) => digitosNcm(b.ncm)).join("; ") };
  if (usados.some((b) => b.bem.trim())) corpo.bem = usados.map((b) => b.bem.trim().replace(/;/g, ",")).join("; ");
  corpo.quantidade = usados.map((b) => b.quantidade.trim() || "1").join("; ");
  return corpo;
}

export function CampoNcm({ valor, onChange, aoEscolher }: { valor: string; onChange: (v: string) => void; aoEscolher: (i: ItemNcm) => void }) {
  const id = useId();
  const [aberto, setAberto] = useState(false);
  const [destaque, setDestaque] = useState(0);
  const [termo, setTermo] = useState("");
  // Espera o usuário parar de digitar (a tabela tem 10 mil códigos e a busca é no servidor).
  useEffect(() => {
    const t = setTimeout(() => setTermo(valor.trim()), 200);
    return () => clearTimeout(t);
  }, [valor]);
  const busca = useQuery({
    queryKey: ["ncm", termo],
    queryFn: () => api.get<{ itens: ItemNcm[]; fonte: string }>(`/api/ncm?q=${encodeURIComponent(termo)}`),
    enabled: termo.length >= 2,
    staleTime: Infinity,
  });
  const opcoes = busca.data?.itens ?? [];
  const exato = /^\d{8}$/.test(digitosNcm(valor)) ? opcoes.find((o) => o.codigo === digitosNcm(valor)) : undefined;
  const mostrarLista = aberto && opcoes.length > 0 && !exato;
  const escolher = (o: ItemNcm) => {
    aoEscolher(o);
    setAberto(false);
  };
  const desconhecido = /^\d{8}$/.test(digitosNcm(valor)) && busca.isSuccess && termo === valor.trim() && !exato;
  return (
    <label className={`campo campo--obrigatorio${desconhecido ? " campo--erro" : ""}`} style={{ position: "relative" }}>
      <span>NCM</span>
      <input
        role="combobox"
        aria-expanded={mostrarLista}
        aria-autocomplete="list"
        aria-describedby={`${id}-ajuda`}
        className="num"
        value={valor}
        maxLength={150}
        placeholder="Código ou nome do bem"
        onFocus={() => setAberto(true)}
        onBlur={() => setAberto(false)}
        onChange={(e) => {
          onChange(e.target.value);
          setDestaque(0);
          setAberto(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && opcoes.length) {
            e.preventDefault();
            setDestaque((i) => (i + 1) % opcoes.length);
          } else if (e.key === "ArrowUp" && opcoes.length) {
            e.preventDefault();
            setDestaque((i) => (i - 1 + opcoes.length) % opcoes.length);
          } else if (ehEnter(e) && mostrarLista) {
            e.preventDefault();
            escolher(opcoes[Math.min(destaque, opcoes.length - 1)]);
          } else if (e.key === "Escape" && mostrarLista) {
            e.preventDefault(); // fecha só a lista, não o diálogo em volta
            setAberto(false);
          }
        }}
      />
      {mostrarLista && (
        <ul role="listbox" className="lista-sugestoes">
          {opcoes.map((o, i) => (
            <li key={o.codigo} role="option" aria-selected={i === destaque}>
              <button
                type="button"
                tabIndex={-1}
                className="btn btn--fantasma"
                style={{ width: "100%", justifyContent: "space-between", gap: 12, fontWeight: 400, textAlign: "left", background: i === destaque ? "var(--linha)" : undefined }}
                onMouseEnter={() => setDestaque(i)}
                onMouseDown={(e) => {
                  e.preventDefault(); // sem o blur do campo antes do clique
                  escolher(o);
                }}
              >
                <span>{o.descricao}</span>
                <span className="num" style={{ color: "var(--grafite)", flex: "none" }}>
                  {formatarNcm(o.codigo)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {desconhecido ? (
        <small id={`${id}-ajuda`} className="campo__erro">
          Este NCM não está na tabela da Receita (E0973).
        </small>
      ) : (
        <small id={`${id}-ajuda`}>{exato ? exato.descricao : "Digite o código (8 dígitos) ou o nome e escolha na lista."}</small>
      )}
    </label>
  );
}

export function BensMoveisNota({ valor, onChange }: { valor: BemMovel[]; onChange: (b: BemMovel[]) => void }) {
  const mudar = (i: number, b: Partial<BemMovel>) => onChange(valor.map((x, j) => (j === i ? { ...x, ...b } : x)));
  return (
    <section>
      <h3 className="secao-titulo">Bens locados</h3>
      <p style={{ color: "var(--grafite)", fontSize: "0.8125rem", margin: "0 0 12px" }}>
        A nota de locação de bens móveis leva o NCM e a quantidade de cada bem. Sem descrição, vale a da tabela NCM.
      </p>
      <EscolherBem
        tipo="equipamento"
        aoEscolher={(b) => {
          const item: BemMovel = { ncm: formatarNcm(b.dados.ncm ?? ""), bem: b.dados.bem ?? "", quantidade: "1" };
          const vago = valor.findIndex((x) => !x.ncm.trim());
          onChange(vago >= 0 ? valor.map((x, i) => (i === vago ? { ...item, quantidade: x.quantidade || "1" } : x)) : [...valor, item]);
        }}
      />
      {valor.map((b, i) => (
        <div className="grade-form" key={i} style={{ marginBottom: 12 }}>
          <CampoNcm
            valor={b.ncm}
            onChange={(ncm) => mudar(i, { ncm })}
            aoEscolher={(o) => mudar(i, { ncm: formatarNcm(o.codigo), bem: b.bem || o.descricao.slice(0, 150) })}
          />
          <label className="campo largo">
            <span>Descrição do bem</span>
            <input value={b.bem} maxLength={150} onChange={(e) => mudar(i, { bem: e.target.value })} />
          </label>
          <label className="campo">
            <span>Quantidade</span>
            <input
              className="num"
              inputMode="numeric"
              value={b.quantidade}
              maxLength={3}
              onChange={(e) => mudar(i, { quantidade: e.target.value.replace(/\D/g, "") })}
            />
          </label>
          {valor.length > 1 && (
            <div className="campo" style={{ alignSelf: "end" }}>
              <button type="button" className="btn-texto" onClick={() => onChange(valor.filter((_, j) => j !== i))}>
                Remover este bem
              </button>
            </div>
          )}
        </div>
      ))}
      {valor.length < MAX_BENS && (
        <button type="button" className="btn btn--fantasma" onClick={() => onChange([...valor, { ...bemVazio }])}>
          + Outro bem
        </button>
      )}
    </section>
  );
}
