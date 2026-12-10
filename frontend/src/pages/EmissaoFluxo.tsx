import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { type AliquotaIss, api, baixar, type DadosTributacao, type Emissao, type Lote, type Status, type Validacao } from "../api";
import { useNomePadrao } from "../components/Abas";
import { nomeEmpresa } from "../components/Empresas";
import { ListaRegrasPrefeitura } from "../components/FiscalForm";
import { formatarDocumento, moeda, nomeTomador } from "../format";
import { Dialogo, ErroCaixa, IconeAviso, IconeErro, IconeInfo, MensagensSefin, partirTexto, Spinner, StatusChip, useToast } from "../ui";

type Fase = "validando" | "conferir" | "enviando" | "acompanhando";

/** Corpo de ``POST /api/avulsa`` (nota fora da tabela). */
export interface CorpoAvulsa {
  nome: string;
  documento: string;
  valor: string;
  descricao: string;
  tributacao_id?: number | null;
  tributacao?: DadosTributacao | null;
  /** Só desta nota: informações complementares e descontos (R$ no formato do valor). */
  x_inf_comp?: string | null;
  d_compet?: string | null;
  x_ped?: string | null;
  itens_pedido?: string[];
  v_desc_incond?: string | null;
  v_desc_cond?: string | null;
  /** Tomador no exterior (sem CNPJ/CPF) e dados de comércio exterior desta nota. */
  tomador_exterior?: Record<string, string> | null;
  /** Nota sem tomador (nome e documento vazios). */
  sem_tomador?: boolean;
  v_serv_moeda?: string | null;
  n_di?: string | null;
  n_re?: string | null;
  ajuste_bc_p?: string | null;
  ajuste_bc_v?: string | null;
  obra?: Record<string, string> | null;
  locacao?: Record<string, string> | null;
  evento?: Record<string, string> | null;
  intermediario?: Record<string, string> | null;
  destinatario?: Record<string, string> | null;
  ref_nfse?: string[];
}

export function EmissaoFluxo(props: {
  linhaIds: number[];
  loteExistente?: string;
  nomes: Map<number, string>;
  /** Nota avulsa: valida e emite este corpo em vez das linhas da tabela. */
  avulsa?: CorpoAvulsa;
  /** Nome da tributação com que as notas saem (aba aberta). */
  tributacao?: string;
  aoCriarLote?: (id: string) => void;
  fechar: () => void;
}) {
  const toast = useToast();
  const nomePadrao = useNomePadrao();
  const [fase, setFase] = useState<Fase>(props.loteExistente ? "acompanhando" : "validando");
  const [val, setVal] = useState<Validacao | null>(null);
  const [erro, setErro] = useState<unknown>(null);
  const [cienteAvisos, setCienteAvisos] = useState(false);
  const [confirmaProd, setConfirmaProd] = useState("");
  const [loteId, setLoteId] = useState<string | undefined>(props.loteExistente);
  const [lote, setLote] = useState<Lote | null>(null);
  const [parando, setParando] = useState(false);
  // Alíquota do ISS retido: a cada emissão, manter a última ou informar outra (que fica salva na tributação).
  const [respostasIss, setRespostasIss] = useState<Record<string, RespostaIss>>({});
  const qc = useQueryClient();

  useEffect(() => {
    if (fase !== "validando") return;
    api
      .post<Validacao>(
        props.avulsa ? "/api/avulsa/validar" : "/api/tabela/validar",
        props.avulsa ?? { linha_ids: props.linhaIds },
      )
      .then((v) => {
        setVal(v);
        setFase("conferir");
      })
      .catch((e) => {
        setErro(e);
        setFase("conferir");
      });
  }, [fase, props.linhaIds, props.avulsa]);

  // Acompanhamento por polling (~1 s) até o lote terminar.
  const ativo = useRef(true);
  useEffect(() => {
    ativo.current = true;
    if (!loteId) return;
    let t: number;
    const passo = async () => {
      try {
        const l = await api.get<Lote>(`/api/lotes/${loteId}`);
        if (!ativo.current) return;
        setLote(l);
        if (l.status === "em_andamento") t = window.setTimeout(passo, 1000);
      } catch (e) {
        if (!ativo.current) return;
        setErro(e);
        t = window.setTimeout(passo, 3000);
      }
    };
    passo();
    return () => {
      ativo.current = false;
      window.clearTimeout(t);
    };
  }, [loteId]);

  async function emitir() {
    setErro(null);
    setFase("enviando");
    try {
      let avulsa = props.avulsa;
      for (const a of val?.aliquotas_iss ?? []) {
        const r = respostasIss[chaveIss(a)];
        if (r?.escolha !== "alterar") continue;
        if (a.origem === "nota" && avulsa?.tributacao) {
          avulsa = { ...avulsa, tributacao: { ...avulsa.tributacao, p_aliq_iss: r.valor.replace(",", ".") } };
        } else {
          await api.post("/api/tributacoes/aliquota-iss", { tributacao_id: a.tributacao_id, p_aliq_iss: r.valor });
        }
      }
      if (val?.aliquotas_iss.some((a) => respostasIss[chaveIss(a)]?.escolha === "alterar")) {
        qc.invalidateQueries({ queryKey: ["tributacoes"] });
        qc.invalidateQueries({ queryKey: ["config"] });
      }
      const l = avulsa
        ? await api.post<Lote>("/api/avulsa", avulsa)
        : await api.post<Lote>("/api/lotes", { linha_ids: props.linhaIds });
      setLote(l);
      setLoteId(l.id);
      setFase("acompanhando");
      props.aoCriarLote?.(l.id);
    } catch (e) {
      setErro(e);
      setFase("conferir");
    }
  }

  async function parar() {
    if (!loteId) return;
    setParando(true);
    try {
      await api.post(`/api/lotes/${loteId}/cancelar`);
      toast("A nota que está sendo enviada termina; as demais não serão enviadas.");
    } catch (e) {
      setErro(e);
      setParando(false);
    }
  }

  // ---------- conferência ----------
  if (fase === "validando" || fase === "conferir" || fase === "enviando") {
    const prod = val?.ambiente === "1";
    const status = qc.getQueryData<Status>(["status"]);
    const empresa = status?.varias_empresas ? nomeEmpresa(status) : null;
    const comErro = val?.linhas.filter((l) => l.erros.length) ?? [];
    const comAviso = val?.linhas.filter((l) => !l.erros.length && l.avisos.length) ?? [];
    const avisosGerais = val?.avisos ?? [];
    const bloqueado = !val || val.problemas.length > 0 || comErro.length > 0;
    const precisaCiencia = (comAviso.length > 0 || avisosGerais.length > 0) && !cienteAvisos;
    const precisaConfirmacaoProd = prod && confirmaProd.trim().toUpperCase() !== "EMITIR";
    const aliquotas = val?.aliquotas_iss ?? [];
    const issPendente = aliquotas.some((a) => !respostaIssValida(a, respostasIss[chaveIss(a)]));
    return (
      <Dialogo
        titulo="Conferir antes de emitir"
        fechar={fase === "enviando" ? undefined : props.fechar}
        largo
        rodape={
          <>
            <button className="btn" onClick={props.fechar} disabled={fase === "enviando"}>
              Voltar à tabela
            </button>
            <button
              className={`btn btn--grande ${prod ? "btn--escuro" : "btn--primario"}`}
              disabled={bloqueado || precisaCiencia || precisaConfirmacaoProd || issPendente || fase !== "conferir"}
              onClick={emitir}
            >
              {fase === "enviando" && <Spinner />} Emitir {val?.quantidade ?? ""} nota(s) em {prod ? "Produção" : "Homologação"}
            </button>
          </>
        }
      >
        {fase === "validando" && (
          <p className="carregando">
            <Spinner /> Conferindo as linhas…
          </p>
        )}
        {val && (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div className={`faixa-amb ${prod ? "faixa-amb--prod" : "faixa-amb--homolog"}`} style={{ borderRadius: 6, height: 34 }}>
              <span>{val.ambiente_descricao}</span>
              {empresa && <span className="faixa-amb__empresa">{empresa}</span>}
              <span className="faixa-amb__dica">
                {prod ? "as notas terão validade jurídica" : "notas de teste, sem validade jurídica"}
              </span>
            </div>
            <div style={{ display: "flex", gap: 40, alignItems: "baseline", flexWrap: "wrap" }}>
              <div>
                <div className="contador-grande">{val.quantidade}</div>
                <div style={{ color: "var(--grafite)" }}>nota(s)</div>
              </div>
              <div>
                <div className="contador-grande">{moeda(val.total)}</div>
                <div style={{ color: "var(--grafite)" }}>valor total</div>
              </div>
              {(props.tributacao || val.tributacao_nome !== undefined) && (
                <div>
                  <div className="tributacao-conferir">{props.tributacao ?? val.tributacao_nome ?? nomePadrao}</div>
                  <div style={{ color: "var(--grafite)" }}>tributação</div>
                </div>
              )}
            </div>
            {val.problemas.length > 0 && (
              <div className="erro-caixa">
                <div>
                  <strong>A emissão está bloqueada</strong>
                  <ul>{val.problemas.map((p) => <li key={p}>{p}</li>)}</ul>
                </div>
              </div>
            )}
            {comErro.length > 0 && (
              <GrupoAvisos tipo="erro" titulo={`Corrija ${comErro.length === 1 ? "1 linha" : `${comErro.length} linhas`} antes de emitir`}
                itens={agrupar(comErro.map((l) => [l.erros, props.nomes.get(l.linha_id) || `Linha ${l.linha_id}`]))} />
            )}
            {!bloqueado &&
              aliquotas.map((a) => (
                <PerguntaAliquotaIss
                  key={chaveIss(a)}
                  item={a}
                  resposta={respostasIss[chaveIss(a)]}
                  onChange={(r) => setRespostasIss((atual) => ({ ...atual, [chaveIss(a)]: r }))}
                />
              ))}
            {(comAviso.length > 0 || avisosGerais.length > 0) && (
              <GrupoAvisos
                tipo="aviso"
                itens={[
                  ...agrupar(avisosGerais.map((a) => [[a], "Todas as linhas"])),
                  ...agrupar(comAviso.map((l) => [l.avisos, props.nomes.get(l.linha_id) || `Linha ${l.linha_id}`])),
                ]}
              >
                {!bloqueado && (
                  <label className="avisos-grupo__ciente">
                    <input type="checkbox" checked={cienteAvisos} onChange={(e) => setCienteAvisos(e.target.checked)} />
                    Emitir mesmo assim
                  </label>
                )}
              </GrupoAvisos>
            )}
            {!bloqueado && (val.regras_prefeitura?.length ?? 0) > 0 && (
              <details className="avisos-grupo avisos-grupo--info">
                <summary className="avisos-grupo__titulo">
                  <IconeInfo />
                  {val.regras_prefeitura!.length === 1 ? "1 aviso da prefeitura para conferir" : `${val.regras_prefeitura!.length} avisos da prefeitura para conferir`}
                  <span className="avisos-grupo__sutil">não impedem a emissão</span>
                </summary>
                <ListaRegrasPrefeitura regras={val.regras_prefeitura!} comOrigem />
              </details>
            )}
            {prod && !bloqueado && (
              <label className="campo" style={{ maxWidth: 380 }}>
                <span>{empresa ? `Para confirmar a emissão em produção por ${empresa}, digite EMITIR` : "Para confirmar a emissão em produção, digite EMITIR"}</span>
                <input value={confirmaProd} onChange={(e) => setConfirmaProd(e.target.value)} autoFocus />
              </label>
            )}
          </div>
        )}
        <div style={{ marginTop: 12 }}>
          <ErroCaixa erro={erro} titulo="A emissão não foi iniciada" />
        </div>
      </Dialogo>
    );
  }

  // ---------- acompanhamento ----------
  const emissoes = lote?.emissoes ?? [];
  const c = lote?.contagem ?? {};
  const feitas = emissoes.filter((e) => !["pendente", "processando"].includes(e.status)).length;
  const atual = emissoes.find((e) => e.status === "processando");
  const terminou = lote && lote.status !== "em_andamento";
  const autorizadas = emissoes.filter((e) => e.status === "autorizada");
  const problemas = emissoes.filter((e) => ["rejeitada", "erro"].includes(e.status));

  return (
    <Dialogo
      titulo={terminou ? tituloFinal(lote!) : "Emitindo notas"}
      fechar={props.fechar}
      largo
      rodape={
        terminou ? (
          <>
            {autorizadas.length > 0 && (
              <button
                className="btn"
                onClick={() =>
                  baixar("/api/emissoes/zip", { ids: autorizadas.map((e) => e.id), conteudo: "ambos" }).catch((e) => toast(e.message, "erro"))
                }
              >
                Baixar XML e PDF ({autorizadas.length})
              </button>
            )}
            <a className="btn" href={`#/emissoes?lote=${lote!.id}`} onClick={props.fechar}>
              Ver na aba Emissões
            </a>
            <button className="btn btn--primario" onClick={props.fechar}>
              Fechar
            </button>
          </>
        ) : (
          <>
            <span style={{ color: "var(--grafite)", fontSize: "0.8125rem", marginRight: "auto" }}>
              Pode fechar esta janela: a emissão continua no servidor.
            </span>
            <button className="btn btn--perigo" onClick={parar} disabled={parando}>
              {parando ? "Parando…" : "Parar após a nota atual"}
            </button>
          </>
        )
      }
    >
      {!lote ? (
        <p className="carregando">
          <Spinner /> Iniciando…
        </p>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 14 }}>
            <span className="contador-grande">
              {feitas}
              <small>/{lote.total}</small>
            </span>
            <span style={{ color: "var(--grafite)" }}>
              {atual ? (
                <>
                  Enviando <b style={{ color: "var(--tinta)" }}>{nomeTomador(atual)}</b>…
                </>
              ) : terminou ? (
                "Lote encerrado."
              ) : (
                "Aguardando…"
              )}
            </span>
          </div>
          <div className="fita" aria-hidden="true">
            {emissoes.map((e) => (
              <div key={e.id} className={`fita__seg fita__seg--${e.status}`} title={`${nomeTomador(e)}: ${e.status}`} />
            ))}
          </div>
          <div className="fita-legenda">
            <span><b>{c.autorizada ?? 0}</b>autorizadas</span>
            <span><b>{(c.rejeitada ?? 0) + (c.erro ?? 0)}</b>com problema</span>
            {c.nao_enviada ? <span><b>{c.nao_enviada}</b>não enviadas</span> : null}
            <span><b>{(c.pendente ?? 0) + (c.processando ?? 0)}</b>na fila</span>
          </div>
          {lote.motivo_interrupcao && (
            <div className={lote.status === "cancelado" ? "aviso" : "erro-caixa"}>
              <div>
                <strong>{lote.status === "cancelado" ? "Emissão parada" : "Emissão interrompida"}</strong>
                {lote.motivo_interrupcao}
                {lote.status === "interrompido" && (
                  <div style={{ marginTop: 6 }}>
                    As notas não enviadas continuam na tabela; corrija o problema e emita de novo só elas.
                  </div>
                )}
              </div>
            </div>
          )}
          {problemas.length > 0 && (
            <section className="avisos-grupo avisos-grupo--erro">
              <h3 className="avisos-grupo__titulo">
                <IconeErro /> {problemas.length === 1 ? "1 nota com problema" : `${problemas.length} notas com problema`}
              </h3>
              <ul className="avisos-grupo__lista avisos-grupo__lista--notas">
                {problemas.map((e) => (
                  <ProblemaEmissao key={e.id} e={e} />
                ))}
              </ul>
              {problemas.some((e) => e.erro?.aviso) && (
                <p className="avisos-grupo__sutil avisos-grupo__recuo">Recusas da homologação podem não acontecer em produção.</p>
              )}
            </section>
          )}
          <ListaResumo emissoes={emissoes} />
          <ErroCaixa erro={erro} titulo="Falha ao consultar o andamento (tentando de novo)" />
        </div>
      )}
    </Dialogo>
  );
}

function tituloFinal(l: Lote): string {
  const ok = l.contagem?.autorizada ?? 0;
  if (l.status === "concluido" && ok === l.total) return `${ok} nota(s) autorizada(s)`;
  if (l.status === "concluido") return "Emissão concluída com pendências";
  if (l.status === "cancelado") return "Emissão parada";
  return "Emissão interrompida";
}

function ProblemaEmissao({ e }: { e: Emissao }) {
  return (
    <li>
      <div className="avisos-nota__cabeca">
        <b>{nomeTomador(e)}</b>
        <span className="num avisos-grupo__sutil">{formatarDocumento(e.tomador_documento)}</span>
        <span className="num avisos-nota__valor">{moeda(e.valor)}</span>
      </div>
      {e.erro && <MensagensSefin erro={e.erro} semHomolog />}
    </li>
  );
}

type ItemAviso = { titulo: string; detalhe?: string; nomes: string[] };

/** Junta a mesma mensagem de várias linhas: aparece uma vez, com os clientes embaixo. */
function agrupar(linhas: [string[], string][]): ItemAviso[] {
  const grupos = new Map<string, ItemAviso>();
  for (const [msgs, nome] of linhas)
    for (const m of msgs) {
      const g = grupos.get(m) ?? { ...partirTexto(m), nomes: [] };
      g.nomes.push(nome);
      grupos.set(m, g);
    }
  return [...grupos.values()];
}

function GrupoAvisos(props: { tipo: "erro" | "aviso"; titulo?: string; itens: ItemAviso[]; children?: React.ReactNode }) {
  const titulo = props.titulo ?? (props.itens.length === 1 ? "1 aviso" : `${props.itens.length} avisos`);
  return (
    <section className={`avisos-grupo avisos-grupo--${props.tipo}`} role={props.tipo === "erro" ? "alert" : undefined}>
      <h3 className="avisos-grupo__titulo">
        {props.tipo === "erro" ? <IconeErro /> : <IconeAviso />} {titulo}
      </h3>
      <ul className="avisos-grupo__lista">
        {props.itens.map((g) => (
          <li key={g.titulo + (g.detalhe ?? "")}>
            <span className="avisos-item__titulo">{g.titulo}</span>
            <span className="avisos-item__nomes">{nomesCurtos(g.nomes)}</span>
            {g.detalhe && <span className="avisos-item__detalhe">{g.detalhe}</span>}
          </li>
        ))}
      </ul>
      {props.children}
    </section>
  );
}

/** Até 6 nomes; o resto vira "e mais N". */
function nomesCurtos(nomes: string[]): string {
  return nomes.length <= 6 ? nomes.join(", ") : `${nomes.slice(0, 6).join(", ")} e mais ${nomes.length - 6}`;
}

function ListaResumo({ emissoes }: { emissoes: Emissao[] }) {
  if (!emissoes.length) return null;
  return (
    <details>
      <summary style={{ cursor: "pointer", color: "var(--grafite)" }}>Todas as notas deste lote</summary>
      <div className="tabela-caixa" style={{ marginTop: 8, maxHeight: 280 }}>
        <table className="tabela">
          <thead>
            <tr>
              <th>Tomador</th>
              <th className="dir">Valor</th>
              <th>Situação</th>
              <th>NFS-e</th>
            </tr>
          </thead>
          <tbody>
            {emissoes.map((e) => (
              <tr key={e.id}>
                <td>{nomeTomador(e)}</td>
                <td className="dir num">{moeda(e.valor)}</td>
                <td><StatusChip status={e.status} /></td>
                <td className="num">{e.numero_nfse ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}


// ---------- alíquota do ISS retido ----------

interface RespostaIss {
  escolha: "manter" | "alterar";
  valor: string;
}

const chaveIss = (a: AliquotaIss) => `${a.origem}:${a.tributacao_id ?? ""}`;
const pct = (v: string) => `${v.replace(".", ",")}%`;

function respostaIssValida(a: AliquotaIss, r: RespostaIss | undefined): boolean {
  if (!r) return false;
  if (r.escolha === "manter") return !!a.p_aliq_iss;
  const n = Number(r.valor.replace(",", "."));
  return r.valor.trim() !== "" && n >= 1.8 && n <= 5;
}

function mesAno(iso: string | null): string | null {
  if (!iso) return null;
  const [ano, mes] = iso.split("-");
  return `${mes}/${ano}`;
}

/** Pergunta, a cada emissão com ISS retido no Simples, se a alíquota da última vez continua valendo. */
function PerguntaAliquotaIss(props: { item: AliquotaIss; resposta?: RespostaIss; onChange: (r: RespostaIss) => void }) {
  const { item: a, resposta: r } = props;
  const quando = mesAno(a.atualizada_em);
  const hoje = new Date();
  const mesAtual = `${String(hoje.getMonth() + 1).padStart(2, "0")}/${hoje.getFullYear()}`;
  const antiga = !!quando && quando !== mesAtual;
  const valor = r?.valor ?? "";
  const n = Number(valor.replace(",", "."));
  const foraDaFaixa = r?.escolha === "alterar" && valor.trim() !== "" && !(n >= 1.8 && n <= 5);
  const onde =
    a.origem === "padrao"
      ? "Será salva na tributação padrão."
      : a.origem === "nota"
        ? "Vale só para esta nota."
        : `Será salva na tributação “${a.nome}” e usada nas próximas emissões.`;
  return (
    <div className={antiga || !a.p_aliq_iss ? "aviso" : "info-caixa"} style={{ flexDirection: "column", gap: 10 }}>
      <div>
        <strong>Alíquota do ISS retido{a.origem === "tributacao" ? ` · ${a.nome}` : ""}</strong>
        <span>
          {a.p_aliq_iss
            ? <>A última foi <b className="num">{pct(a.p_aliq_iss)}</b>{quando ? <> (atualizada em <span className="num">{quando}</span>{antiga ? ", em outro mês" : ""})</> : null}. Ela continua valendo para estas notas?</>
            : "Esta tributação ainda não tem alíquota. Informe a alíquota efetiva do Simples Nacional deste mês."}
        </span>
      </div>
      <div className="escolha-tributacao" role="radiogroup" aria-label="Alíquota do ISS retido">
        {a.p_aliq_iss && (
          <button
            type="button"
            role="radio"
            aria-checked={r?.escolha === "manter"}
            className="escolha-tributacao__op"
            onClick={() => props.onChange({ escolha: "manter", valor })}
          >
            <strong>Manter {pct(a.p_aliq_iss)}</strong>
            <span>{a.linhas} nota(s) com esta alíquota</span>
          </button>
        )}
        <button
          type="button"
          role="radio"
          aria-checked={r?.escolha === "alterar"}
          className="escolha-tributacao__op"
          onClick={() => props.onChange({ escolha: "alterar", valor })}
        >
          <strong>{a.p_aliq_iss ? "Alterar a alíquota" : "Informar a alíquota"}</strong>
          <span>{onde}</span>
        </button>
      </div>
      {r?.escolha === "alterar" && (
        <label className={`campo${foraDaFaixa ? " campo--erro" : ""}`} style={{ maxWidth: 220 }}>
          <span>Nova alíquota (%)</span>
          <input
            className="num"
            inputMode="decimal"
            autoFocus
            value={valor}
            placeholder="2,50"
            onChange={(e) => props.onChange({ escolha: "alterar", valor: e.target.value })}
          />
          <small className={foraDaFaixa ? "campo__erro" : undefined}>Entre 1,80% e 5,00% (regra da Sefin).</small>
        </label>
      )}
    </div>
  );
}
