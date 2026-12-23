import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api, type Bem, type ListaTributacoes, type TipoBem } from "../api";
import { Dialogo, ErroCaixa, Gaveta, Spinner, useToast } from "../ui";
import { CampoNcm, digitosNcm, ehBensMoveis, formatarNcm } from "./BensMoveis";
import { CampoCep, type EnderecoCep } from "./CampoCep";
import { CampoMunicipio } from "./FiscalForm";
import { ehLocacao } from "./LocacaoImovel";

/**
 * Cadastro de bens para locação: o que não muda de uma nota para outra (endereço do imóvel, NCM do equipamento) fica
 * aqui, e a planilha leva só o nome. Regras em emissor/services/bens.py.
 */
export const ROTULO_TIPO: Record<TipoBem, string> = { imovel: "Imóvel", equipamento: "Equipamento" };

/** A empresa tem tributação de locação de imóvel (99.03) ou de bens móveis (99.04.01)? */
export function alugaBens(t: ListaTributacoes | undefined): boolean {
  return [t?.padrao, ...(t?.itens ?? []).map((i) => i.dados)].some((d) => ehLocacao(d?.c_trib_nac) || ehBensMoveis(d?.c_trib_nac));
}

/** Endereço numa linha, como na lista: "Rua das Flores, 120, Ap 301". */
export const enderecoDoBem = (d: Record<string, string>) => [d.logradouro, d.logradouro ? d.numero || "S/N" : "", d.complemento].filter(Boolean).join(", ");

/** O que identifica o bem, para reconhecer na lista de sugestões. */
export function resumoBem(b: Bem): string {
  if (b.tipo === "equipamento") return [`NCM ${formatarNcm(b.dados.ncm ?? "")}`, b.dados.bem || b.descricao_ncm].filter(Boolean).join(" · ");
  return [enderecoDoBem(b.dados) || (b.dados.c_cib ? `CIB ${b.dados.c_cib}` : ""), b.municipio].filter(Boolean).join(" · ");
}

/** Cadastrar ou alterar um bem, na página Bens ou sem sair da planilha. */
export function EditarBem({
  inicial,
  fechar,
  salvo,
  tipoFixo,
}: {
  inicial: { id?: number; tipo: TipoBem; nome?: string; dados?: Record<string, string>; linhas?: number };
  fechar: () => void;
  salvo?: (b: Bem) => void;
  /** Aberto de uma aba de locação: o tipo é o dela. */
  tipoFixo?: boolean;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const id = useId();
  const novo = inicial.id == null;
  const [tipo, setTipo] = useState<TipoBem>(inicial.tipo);
  const [nome, setNome] = useState(inicial.nome ?? "");
  const [d, setD] = useState<Record<string, string>>(() => {
    const x = { ...(inicial.dados ?? {}) };
    if (x.ncm) x.ncm = formatarNcm(x.ncm);
    return x;
  });
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState<"" | "salvar" | "excluir">("");
  const [confirmar, setConfirmar] = useState(false);
  const set = (k: string, v: string | null) => setD((x) => ({ ...x, [k]: v ?? "" }));
  const comCib = !!d.c_cib?.trim();
  const falta =
    !nome.trim() ||
    (tipo === "imovel"
      ? !comCib && ((d.cep ?? "").replace(/\D/g, "").length !== 8 || !d.logradouro?.trim())
      : !/^\d{8}$/.test(digitosNcm(d.ncm ?? "")));

  async function salvar() {
    setErro(null);
    setOcupado("salvar");
    try {
      const corpo = { tipo, nome: nome.trim(), dados: { ...d, ncm: digitosNcm(d.ncm ?? "") } };
      const b = novo ? await api.post<Bem>("/api/bens", corpo) : await api.put<Bem>(`/api/bens/${inicial.id}`, corpo);
      // Antes de fechar: a planilha já encontra o nome novo no cadastro.
      qc.setQueryData<Bem[]>(["bens"], (l) => (l ? [...l.filter((x) => x.id !== b.id), b] : l));
      qc.invalidateQueries({ queryKey: ["bens"] });
      toast(novo ? "Bem cadastrado." : "Bem salvo.");
      salvo?.(b);
      fechar();
    } catch (e) {
      setErro(e);
    } finally {
      setOcupado("");
    }
  }

  async function excluir() {
    setErro(null);
    setOcupado("excluir");
    try {
      await api.del(`/api/bens/${inicial.id}`);
      qc.invalidateQueries({ queryKey: ["bens"] });
      toast("Bem excluído do cadastro.");
      fechar();
    } catch (e) {
      setErro(e);
      setConfirmar(false);
    } finally {
      setOcupado("");
    }
  }

  const campo = (k: string, rotulo: string, max: number, x: { largo?: boolean; num?: boolean; ajuda?: string; obrigatorio?: boolean; id?: string; dica?: string } = {}) => (
    <label className={`campo${x.largo ? " largo" : ""}${x.obrigatorio ? " campo--obrigatorio" : ""}`}>
      <span>{rotulo}</span>
      <input id={x.id} className={x.num ? "num" : undefined} maxLength={max} placeholder={x.dica} value={d[k] ?? ""} onChange={(e) => set(k, e.target.value)} />
      {x.ajuda && <small>{x.ajuda}</small>}
    </label>
  );
  const preencherPeloCep = (e: EnderecoCep) => {
    setD((x) => ({ ...x, logradouro: e.logradouro || x.logradouro || "", bairro: e.bairro || x.bairro || "", c_mun: e.c_mun || x.c_mun || "" }));
    if (e.logradouro) document.getElementById(`${id}-numero`)?.focus();
  };
  const linhas = inicial.linhas ?? 0;

  return (
    <>
      <Gaveta
        titulo={novo ? (tipoFixo ? `Novo ${ROTULO_TIPO[tipo].toLowerCase()}` : "Novo bem") : inicial.nome}
        fechar={fechar}
        rodape={
          <>
            {!novo && (
              <button type="button" className="btn btn--perigo excluir-bem" disabled={!!ocupado} onClick={() => setConfirmar(true)}>
                Excluir
              </button>
            )}
            <button type="button" className="btn" onClick={fechar}>
              Cancelar
            </button>
            <button type="submit" form={`${id}-form`} className="btn btn--primario" disabled={!!ocupado || falta}>
              {ocupado === "salvar" && <Spinner />} Salvar bem
            </button>
          </>
        }
      >
        <form
          id={`${id}-form`}
          noValidate
          style={{ display: "flex", flexDirection: "column", gap: 18 }}
          onSubmit={(e) => {
            e.preventDefault();
            if (!falta && !ocupado) salvar();
          }}
        >
          <div className="grade-form">
            {!tipoFixo && (
              <fieldset className="pergunta largo">
                <legend>Tipo</legend>
                <div className="pergunta__opcoes">
                  {(["imovel", "equipamento"] as const).map((t) => (
                    <label key={t}>
                      <input type="radio" name={`${id}-tipo`} checked={tipo === t} onChange={() => setTipo(t)} /> {ROTULO_TIPO[t]}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
            <label className="campo largo campo--obrigatorio">
              <span>Nome na planilha</span>
              <input autoFocus={novo} maxLength={80} value={nome} placeholder={tipo === "imovel" ? "Chalé 1" : "Betoneira 400 L"} onChange={(e) => setNome(e.target.value)} />
              <small>
                É o que você digita na coluna {ROTULO_TIPO[tipo]}. Não sai na nota.
                {!novo && linhas > 0 && nome.trim() !== inicial.nome && ` As ${linhas === 1 ? "linhas" : `${linhas} linhas`} que usam este bem mudam junto.`}
              </small>
            </label>
            {tipo === "imovel" ? (
              <>
                <CampoCep obrigatorio={!comCib} valor={d.cep || null} onChange={(v) => set("cep", v)} aoEncontrar={preencherPeloCep} />
                {campo("logradouro", "Endereço", 255, { largo: true, obrigatorio: !comCib })}
                {campo("numero", "Número", 60, { id: `${id}-numero`, ajuda: "Em branco, sai S/N." })}
                {campo("complemento", "Complemento", 156)}
                {campo("bairro", "Bairro", 60)}
                <div>
                  <CampoMunicipio
                    rotulo="Município"
                    codigo={d.c_mun || null}
                    onChange={(v) => set("c_mun", v)}
                    ajuda="Em branco, vale o local da prestação da tributação."
                  />
                </div>
                {campo("p_copropriedade", "Sua parte no imóvel (%)", 7, { num: true, dica: "100", ajuda: "Em branco, 100%." })}
                {campo("insc_imob_fisc", "Inscrição imobiliária", 30, { num: true, ajuda: "Opcional: a do IPTU." })}
                {campo("c_cib", "CIB", 9, { num: true, ajuda: "Opcional. Com ele, a nota leva o CIB no lugar do endereço." })}
              </>
            ) : (
              <>
                <div className="largo">
                  <CampoNcm
                    valor={d.ncm ?? ""}
                    onChange={(v) => set("ncm", v)}
                    aoEscolher={(o) => setD((x) => ({ ...x, ncm: formatarNcm(o.codigo), bem: x.bem || o.descricao.slice(0, 150) }))}
                  />
                </div>
                {campo("bem", "Descrição na nota", 150, { largo: true, ajuda: "Em branco, vale a descrição da tabela NCM." })}
              </>
            )}
          </div>
          <ErroCaixa erro={erro} titulo="Não foi possível concluir" />
        </form>
      </Gaveta>
      {confirmar && (
        <Dialogo
          titulo={`Excluir “${inicial.nome}”?`}
          fechar={() => setConfirmar(false)}
          rodape={
            <>
              <button type="button" className="btn" onClick={() => setConfirmar(false)}>
                Cancelar
              </button>
              <button type="button" className="btn btn--perigo" disabled={!!ocupado} onClick={excluir}>
                {ocupado === "excluir" && <Spinner />} Excluir bem
              </button>
            </>
          }
        >
          <p style={{ margin: 0 }}>
            {linhas > 0
              ? `${linhas === 1 ? "Uma linha da planilha usa" : `${linhas} linhas da planilha usam`} este bem. ${linhas === 1 ? "Ela vai" : "Elas vão"} acusar erro na conferência até você escolher outro. `
              : "Nenhuma linha da planilha usa este bem. "}
            As notas já emitidas não mudam.
          </p>
        </Dialogo>
      )}
    </>
  );
}
