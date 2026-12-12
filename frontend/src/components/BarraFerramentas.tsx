// Barra de ferramentas (role="toolbar") e o menu das ações que não cabem nela, seguindo o guia "toolbar" do Chrome:
// uma só parada do Tab e setas entre os botões (focusgroup, com reserva em script onde o navegador não tem), botão
// desativado com aria-disabled para continuar alcançável e menus em popover (Esc e clique fora fecham sozinhos).
import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { usePopover } from "../ui";
import { Icone, type NomeIcone } from "./Icones";

const TEM_FOCUSGROUP = typeof HTMLElement !== "undefined" && "focusGroup" in HTMLElement.prototype;

/** Botões da barra que podem receber foco agora (os escondidos no celular ficam de fora). */
function botoes(barra: HTMLElement) {
  return [...barra.querySelectorAll<HTMLElement>("button")].filter((b) => !b.closest("[popover]") && b.offsetParent !== null);
}

export function BarraFerramentas({ rotulo, className = "", children }: { rotulo: string; className?: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const barra = ref.current;
    if (!barra || TEM_FOCUSGROUP) return;
    // Reserva do focusgroup: o último botão focado fica com tabindex 0, os outros com -1.
    const arrumar = (ativo?: HTMLElement) => {
      const lista = botoes(barra);
      const alvo = ativo && lista.includes(ativo) ? ativo : lista.find((b) => b.tabIndex === 0) ?? lista[0];
      for (const b of lista) b.tabIndex = b === alvo ? 0 : -1;
    };
    arrumar();
    const aoFocar = (e: FocusEvent) => arrumar(e.target as HTMLElement);
    barra.addEventListener("focusin", aoFocar);
    const obs = new MutationObserver(() => arrumar());
    obs.observe(barra, { childList: true, subtree: true });
    return () => {
      barra.removeEventListener("focusin", aoFocar);
      obs.disconnect();
    };
  }, []);

  const teclas = (e: KeyboardEvent<HTMLDivElement>) => {
    if (TEM_FOCUSGROUP || !ref.current || (e.target as HTMLElement).closest("[popover]")) return;
    const lista = botoes(ref.current);
    const i = lista.indexOf(document.activeElement as HTMLElement);
    if (i < 0) return;
    const proximo = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: lista.length - 1 }[e.key];
    if (proximo === undefined) return;
    e.preventDefault();
    lista[(proximo + lista.length) % lista.length].focus();
  };

  return (
    <div ref={ref} role="toolbar" aria-label={rotulo} className={`barra-ferr ${className}`} onKeyDown={teclas} {...{ focusgroup: "toolbar wrap" }}>
      {children}
    </div>
  );
}

export function GrupoBarra({ rotulo, className = "", children }: { rotulo: string; className?: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={rotulo} className={`barra-ferr__grupo ${className}`}>
      {children}
    </div>
  );
}

/** Botão da barra: ícone e, se houver, texto. Desativado continua focável e só explica por que não age. */
export function BotaoBarra({
  icone,
  texto,
  rotulo,
  dica,
  desativado = false,
  perigo = false,
  onClick,
  children,
}: {
  icone: NomeIcone;
  texto?: ReactNode;
  rotulo?: string;
  dica?: string;
  desativado?: boolean;
  perigo?: boolean;
  onClick: () => void;
  children?: ReactNode;
}) {
  return (
    <button
      type="button"
      className={`barra-ferr__botao${texto ? "" : " barra-ferr__botao--icone"}${perigo ? " barra-ferr__botao--perigo" : ""}`}
      aria-disabled={desativado || undefined}
      aria-label={rotulo}
      title={dica ?? rotulo}
      onClick={() => {
        if (!desativado) onClick();
      }}
    >
      <Icone nome={icone} />
      {texto}
      {children}
    </button>
  );
}

export type ItemMenu = { icone: NomeIcone; rotulo: string; detalhe?: string; acao: () => void } | "separador";

/** Botão que abre um menu de ações (popover ancorado nele). */
export function MenuBarra({
  id,
  icone,
  texto,
  rotulo,
  itens,
  className = "",
  direita = false,
}: {
  id: string;
  icone: NomeIcone;
  texto?: string;
  rotulo: string;
  itens: ItemMenu[];
  className?: string;
  direita?: boolean;
}) {
  const pop = usePopover();
  const menu = useRef<HTMLDivElement | null>(null);
  const ancora = `--${id}`;

  useEffect(() => {
    if (pop.aberto) menu.current?.querySelector<HTMLElement>("button")?.focus();
  }, [pop.aberto]);

  const teclas = (e: KeyboardEvent<HTMLDivElement>) => {
    const lista = [...(menu.current?.querySelectorAll<HTMLElement>("button") ?? [])];
    const i = lista.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Tab") return pop.fechar();
    const proximo = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: lista.length - 1 }[e.key];
    if (proximo === undefined || !lista.length) return;
    e.preventDefault();
    lista[(proximo + lista.length) % lista.length].focus();
  };

  return (
    <span className={`barra-ferr__ancora ${className}`}>
      <button
        type="button"
        className={`barra-ferr__botao${texto ? "" : " barra-ferr__botao--icone"}${pop.aberto ? " barra-ferr__botao--aberto" : ""}`}
        popovertarget={id}
        aria-haspopup="menu"
        aria-expanded={pop.aberto}
        aria-label={texto ? undefined : rotulo}
        title={rotulo}
        style={{ anchorName: ancora } as React.CSSProperties}
      >
        <Icone nome={icone} />
        {texto && (
          <>
            {texto}
            <Icone nome="seta" tamanho={14} />
          </>
        )}
      </button>
      <div
        id={id}
        popover="auto"
        role="menu"
        aria-label={rotulo}
        className={`barra-ferr__menu${direita ? " barra-ferr__menu--direita" : ""}`}
        style={{ positionAnchor: ancora } as React.CSSProperties}
        ref={(el) => {
          menu.current = el;
          pop.ref(el);
        }}
        onKeyDown={teclas}
      >
        {itens.map((item, i) =>
          item === "separador" ? (
            <hr key={i} />
          ) : (
            <button
              key={item.rotulo}
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={() => {
                pop.fechar();
                item.acao();
              }}
            >
              <Icone nome={item.icone} />
              <span>
                <b>{item.rotulo}</b>
                {item.detalhe && <small>{item.detalhe}</small>}
              </span>
            </button>
          ),
        )}
      </div>
    </span>
  );
}
