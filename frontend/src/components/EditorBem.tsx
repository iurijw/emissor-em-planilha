import { GridCellKind, type ProvideEditorComponent, type TextCell } from "@glideapps/glide-data-grid";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Bem } from "../api";
import { ehEnter } from "../ui";
import { resumoBem } from "./Bens";
import { normalizarBusca } from "./EditorNomeCliente";

const LIMITE = 8;

/** Nomes digitados na célula do bem (vários equipamentos na mesma nota vão separados por ";"). */
export const nomesDeBens = (t: string | null | undefined) => (t ?? "").split(";").map((x) => x.trim()).filter(Boolean);

/** Bens que combinam com o texto: o começo do nome primeiro, depois as palavras no nome ou no endereço/NCM. */
function buscarBens(bens: Bem[], texto: string): Bem[] {
  const t = normalizarBusca(texto);
  const achados: { b: Bem; peso: number }[] = [];
  for (const b of bens) {
    const nome = normalizarBusca(b.nome);
    const tudo = `${nome} ${normalizarBusca(resumoBem(b))}`;
    const peso = nome === t ? 0 : nome.startsWith(t) ? 1 : t.split(" ").every((p) => tudo.includes(p)) ? 2 : -1;
    if (peso >= 0) achados.push({ b, peso });
  }
  achados.sort((x, y) => x.peso - y.peso || x.b.nome.localeCompare(y.b.nome, "pt-BR", { numeric: true }));
  return achados.slice(0, LIMITE).map((x) => x.b);
}

type Props = Parameters<ProvideEditorComponent<TextCell>>[0] & {
  bens: Bem[];
  /** Vários bens na mesma nota (equipamentos), separados por ";". */
  varios: boolean;
  /** Abre o cadastro com o nome digitado; ``completar`` monta o texto da célula com o nome salvo. */
  onCadastrar: (nome: string, completar: (nome: string) => string) => void;
};

/** Editor da coluna do bem: sugere os cadastrados e abre o cadastro quando o nome não existe. */
export function EditorBem(p: Props) {
  const celula = p.value;
  const inicial = p.initialValue ?? celula.data;
  const [texto, setTexto] = useState(inicial);
  // Opção escolhida com a seta ou o mouse; null = a primeira sugestão do que foi digitado.
  const [escolhida, setEscolhida] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const corte = p.varios ? texto.lastIndexOf(";") + 1 : 0;
  const trecho = texto.slice(corte).trim();
  // Célula aberta sem digitar: mostra todos, para trocar o bem sem apagar o nome antes.
  const [digitou, setDigitou] = useState(p.initialValue !== undefined);
  const sugestoes = useMemo(() => buscarBens(p.bens, digitou ? trecho : ""), [p.bens, trecho, digitou]);
  const exato = p.bens.some((b) => normalizarBusca(b.nome) === normalizarBusca(trecho));
  const cadastrar = sugestoes.length; // índice da última opção, "Cadastrar"
  // Quando nada combina, o Enter guarda o texto (a célula fica em vermelho): o cadastro só abre se a opção for escolhida.
  const ativo = escolhida ?? (digitou && trecho && sugestoes.length ? 0 : -1);

  const celulaCom = (t: string): TextCell => ({ ...celula, kind: GridCellKind.Text, data: t, displayData: t });
  const completar = (nome: string) => (corte ? `${texto.slice(0, corte).trimEnd()} ${nome}` : nome);

  useEffect(() => {
    if (p.initialValue !== undefined) p.onChange(celulaCom(p.initialValue));
    const el = input.current;
    if (el) {
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    }
  }, []);

  function escolher(i: number) {
    // O bem escolhido vai para a célula (ou para a faixa selecionada) e o cursor segue para a coluna da direita.
    if (i < cadastrar) return p.onFinishedEditing(celulaCom(completar(sugestoes[i].nome)), [1, 0]);
    p.onFinishedEditing(undefined, [0, 0]);
    p.onCadastrar(digitou && !exato ? trecho : "", completar);
  }

  function aoTeclar(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      e.stopPropagation();
      setEscolhida(Math.max(-1, Math.min(cadastrar, ativo + (e.key === "ArrowDown" ? 1 : -1))));
    } else if ((ehEnter(e) || e.key === "Tab") && !e.shiftKey && ativo >= 0) {
      e.preventDefault();
      e.stopPropagation();
      escolher(ativo);
    }
  }

  return (
    <div className="editor-nome">
      <input
        ref={input}
        className="editor-nome__input"
        value={texto}
        role="combobox"
        aria-label="Bem"
        aria-autocomplete="list"
        aria-expanded
        aria-controls="lista-bens"
        aria-activedescendant={ativo >= 0 ? `bem-${ativo}` : undefined}
        onChange={(e) => {
          setTexto(e.target.value);
          setDigitou(true);
          setEscolhida(null);
          p.onChange(celulaCom(e.target.value));
        }}
        onKeyDown={aoTeclar}
      />
      <ul className="editor-nome__lista" role="listbox" id="lista-bens">
        {sugestoes.map((b, i) => (
          <li
            key={b.id}
            id={`bem-${i}`}
            role="option"
            aria-selected={i === ativo}
            className={i === ativo ? "ativo" : undefined}
            onMouseEnter={() => setEscolhida(i)}
            onMouseDown={(e) => {
              e.preventDefault();
              escolher(i);
            }}
          >
            <span className="editor-nome__nome">{b.nome}</span>
            <span className="editor-nome__mun">{resumoBem(b)}</span>
          </li>
        ))}
        <li
          id={`bem-${cadastrar}`}
          role="option"
          aria-selected={ativo === cadastrar}
          className={ativo === cadastrar ? "ativo" : undefined}
          onMouseEnter={() => setEscolhida(cadastrar)}
          onMouseDown={(e) => {
            e.preventDefault();
            escolher(cadastrar);
          }}
        >
          <span className="editor-nome__criar">{digitou && trecho && !exato ? `Cadastrar “${trecho}”` : p.bens.length ? "Cadastrar outro" : "Cadastrar o primeiro"}</span>
        </li>
        <li className="editor-nome__dica" aria-hidden="true">
          ↑↓ escolher · Enter confirma{p.varios ? " · ponto e vírgula separa vários na mesma nota" : ""} · Esc cancela
        </li>
      </ul>
    </div>
  );
}
