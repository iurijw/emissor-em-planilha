import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, baixar, COM_ARQUIVOS, comEmpresa, type CopiaNota, type Emissao, type EstadoSincronizacao, type ListaEmissoes } from "../api";
import { useNomePadrao } from "../components/Abas";
import { NotaAvulsa } from "../components/NotaAvulsa";
import { CancelarNotas } from "../components/CancelarNotas";
import { ImportarNotasAdn } from "../components/ImportarNotasAdn";
import {
  avancadosDoEndereco,
  contarAvancados,
  gravarNoEndereco,
  PainelAvancados,
  paramsAvancados,
  ResumoAvancados,
  useEmpresasDaPesquisa,
  type Avancados,
} from "../components/FiltrosAvancados";
import { dataHora, formatarDocumento, haQuanto, moeda, nomeTomador } from "../format";
import { AmbChip, Dialogo, ErroCaixa, Gaveta, MensagensSefin, Spinner, StatusChip, useToast } from "../ui";

const temArquivos = (e: Emissao) => COM_ARQUIVOS.includes(e.status);

function hoje(offsetDias = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDias);
  return d.toISOString().slice(0, 10);
}
function inicioMes() {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10);
}
function loteDoHash(): string {
  return new URLSearchParams(location.hash.split("?")[1] || "").get("lote") || "";
}

/** Pode virar ponto de partida de uma nota avulsa: já saiu da fila (autorizada, recusada, cancelada...). */
const copiavel = (e: Emissao) => !["pendente", "processando"].includes(e.status);

export function Emissoes({ admin = false, podeEmitir = true }: { admin?: boolean; podeEmitir?: boolean }) {
  const toast = useToast();
  const [copia, setCopia] = useState<CopiaNota | null>(null);
  const [copiando, setCopiando] = useState<number | null>(null);
  async function copiar(e: Emissao) {
    setCopiando(e.id);
    try {
      const c = await api.get<CopiaNota>(`/api/emissoes/${e.id}/copia`);
      setAberta(null);
      setCopia(c);
    } catch (x) {
      toast(x instanceof Error ? x.message : "Não foi possível copiar a nota.", "erro");
    } finally {
      setCopiando(null);
    }
  }
  const [filtro, setFiltro] = useState({ de: inicioMes(), ate: hoje(), status: "", ambiente: "", q: "", lote: loteDoHash() });
  const [pagina, setPagina] = useState(1);
  const [marcadas, setMarcadas] = useState<Map<number, Emissao>>(new Map());
  const [aberta, setAberta] = useState<number | null>(null);
  const [baixando, setBaixando] = useState<string | null>(null);
  const [cancelando, setCancelando] = useState<Emissao[] | null>(null);
  const [excluindo, setExcluindo] = useState<Emissao[] | null>(null);
  // Todas as notas do filtro, não só as da página (o ZIP sai pelos filtros, sem a lista de ids).
  const [todoFiltro, setTodoFiltro] = useState(false);
  const qc = useQueryClient();
  // Filtros avançados: escondidos atrás do botão; o que está valendo aparece no resumo abaixo da barra.
  const { lista: empresasLista, atual } = useEmpresasDaPesquisa();
  const [avancados, setAvancados] = useState<Avancados>(avancadosDoEndereco);
  const [painelAberto, setPainelAberto] = useState(false);
  const qtdAvancados = contarAvancados(avancados, atual);

  useEffect(() => {
    setPagina(1);
    setTodoFiltro(false);
  }, [filtro, avancados]);
  useEffect(() => gravarNoEndereco(avancados, atual), [avancados, atual]);
  const params = useMemo(() => {
    const p = new URLSearchParams({ pagina: String(pagina), por_pagina: "50" });
    if (filtro.lote) p.set("lote_id", filtro.lote);
    else {
      if (filtro.de) p.set("de", filtro.de);
      if (filtro.ate) p.set("ate", filtro.ate);
    }
    if (filtro.status) p.set("status", filtro.status);
    if (filtro.ambiente) p.set("ambiente", filtro.ambiente);
    if (filtro.q.trim()) p.set("q", filtro.q.trim());
    for (const [k, v] of paramsAvancados(avancados, atual)) p.set(k, v);
    return p.toString();
  }, [filtro, pagina, avancados, atual]);

  const lista = useQuery({
    queryKey: ["emissoes", params],
    queryFn: () => api.get<ListaEmissoes>(`/api/emissoes?${params}`),
    refetchInterval: (q) => (q.state.data?.itens.some((e) => ["pendente", "processando"].includes(e.status)) ? 2000 : false),
  });
  const itens = lista.data?.itens ?? [];
  // Pesquisa em várias empresas: a lista mistura notas de mais de uma (coluna Empresa).
  const variasEmpresas = (lista.data?.empresas.length ?? 0) > 0;
  const nomeEmpresa = (id: number | null) => empresasLista.find((x) => x.id === id);
  const daAberta = (e: Emissao) => !e.empresa_id || !atual || e.empresa_id === atual;
  const outraEmpresa = (e: Emissao) => (daAberta(e) ? undefined : e.empresa_id);
  /** Empresas das notas marcadas que não são a aberta (vão junto no ZIP e na planilha das marcadas). */
  const empresasMarcadas = () => {
    const ids = new Set([...marcadas.values()].map((e) => e.empresa_id).filter((x): x is number => !!x));
    return ids.size > 1 || (ids.size === 1 && !ids.has(atual ?? -1)) ? [...ids] : undefined;
  };
  // Marcáveis: as que têm arquivos (baixar, cancelar) e as não emitidas (excluir da lista).
  const selecionaveis = itens.filter((e) => temArquivos(e) || e.pode_excluir);
  const todasMarcadas = selecionaveis.length > 0 && selecionaveis.every((e) => marcadas.has(e.id));
  // Cancelar e excluir: só notas da empresa aberta (as de outra empresa, abrindo a empresa delas).
  const cancelaveis = todoFiltro ? [] : [...marcadas.values()].filter((e) => e.pode_cancelar && daAberta(e));
  const excluiveis = todoFiltro ? [] : [...marcadas.values()].filter((e) => e.pode_excluir && daAberta(e));
  const deOutras = !todoFiltro && [...marcadas.values()].some((e) => !daAberta(e));
  const comArquivos = todoFiltro || [...marcadas.values()].some(temArquivos);
  const total = lista.data?.total ?? 0;
  const haMaisPaginas = total > itens.length;

  function alternar(e: Emissao) {
    setMarcadas((m) => {
      const n = new Map(m);
      n.has(e.id) ? n.delete(e.id) : n.set(e.id, e);
      return n;
    });
  }

  async function baixarNotas() {
    const p = new URLSearchParams(params);
    p.delete("pagina");
    p.delete("por_pagina");
    setBaixando("notas");
    try {
      await baixar(`/api/emissoes/relatorio?${p}`);
    } catch (e) {
      toast((e as Error).message, "erro");
    } finally {
      setBaixando(null);
    }
  }

  function limparSelecao() {
    setMarcadas(new Map());
    setTodoFiltro(false);
  }

  async function excelSelecionadas() {
    if (todoFiltro) return baixarNotas(); // "todas do filtro" marcadas: é a planilha do filtro
    setBaixando("selecionadas");
    try {
      await baixar("/api/emissoes/relatorio", { ids: [...marcadas.keys()], empresas: empresasMarcadas() });
    } catch (e) {
      toast((e as Error).message, "erro");
    } finally {
      setBaixando(null);
    }
  }

  async function baixarZip(conteudo: "xml" | "pdf" | "ambos") {
    if (todoFiltro) {
      // Download do próprio navegador: vai direto para o disco e mostra o progresso, mesmo com milhares de PDFs.
      const p = new URLSearchParams(params);
      p.delete("pagina");
      p.delete("por_pagina");
      p.set("conteudo", conteudo);
      const a = document.createElement("a");
      a.href = comEmpresa(`/api/emissoes/zip?${p}`);
      a.download = "";
      document.body.appendChild(a);
      a.click();
      a.remove();
      toast(`Download das ${total} notas iniciado. Com muitas notas ele leva alguns minutos; acompanhe pelos downloads do navegador.`, "ok");
      return;
    }
    setBaixando(conteudo);
    try {
      await baixar("/api/emissoes/zip", { ids: [...marcadas.keys()], conteudo, empresas: empresasMarcadas() });
    } catch (e) {
      toast((e as Error).message, "erro");
    } finally {
      setBaixando(null);
    }
  }

  return (
    <div className="pagina">
      <div className="cabecalho-pagina">
        <div>
          <h1 className="titulo">Emissões</h1>
          <p className="subtitulo">Todas as notas enviadas, com o XML e o PDF (DANFSe) de cada uma.</p>
        </div>
        {lista.data && (
          <div className="cabecalho-pagina__acoes" style={{ color: "var(--grafite)" }}>
            <span>
              <b className="num" style={{ color: "var(--tinta)" }}>{lista.data.total}</b> emissões ·{" "}
              <b className="num" style={{ color: "var(--tinta)" }}>{moeda(lista.data.valor_autorizado)}</b> autorizados
            </span>
            <button
              className="btn btn--pequeno"
              disabled={!!baixando}
              title="Uma linha por nota de todo o filtro (todas as páginas), com ISS, retenções e valor líquido"
              onClick={baixarNotas}
            >
              {baixando === "notas" && <Spinner />} Excel de todo o filtro
            </button>
            {admin && (
              <ImportarNotasAdn
                mostrarPeriodo={(de, ate) => {
                  setFiltro((f) => ({ ...f, de, ate: ate > hoje() ? ate : hoje(), status: "", lote: "" }));
                  setPagina(1);
                }}
              />
            )}
          </div>
        )}
      </div>

      <SituacaoAmbienteNacional />

      <div className="filtros">
        {filtro.lote ? (
          <div className="info-caixa" style={{ alignItems: "center" }}>
            Mostrando o lote <span className="num">{filtro.lote}</span>
            <button className="btn btn--pequeno" onClick={() => setFiltro({ ...filtro, lote: "" })}>
              Ver todas
            </button>
          </div>
        ) : (
          <>
            <label className="campo">
              <span>De</span>
              <input type="date" value={filtro.de} onChange={(e) => setFiltro({ ...filtro, de: e.target.value })} />
            </label>
            <label className="campo">
              <span>Até</span>
              <input type="date" value={filtro.ate} onChange={(e) => setFiltro({ ...filtro, ate: e.target.value })} />
            </label>
          </>
        )}
        <label className="campo">
          <span>Situação</span>
          <select value={filtro.status} onChange={(e) => setFiltro({ ...filtro, status: e.target.value })}>
            <option value="">Todas</option>
            <option value="autorizada">Autorizadas</option>
            <option value="cancelada,substituida">Canceladas / substituídas</option>
            <option value="rejeitada,erro">Com problema</option>
            <option value="nao_enviada">Não enviadas</option>
            <option value="pendente,processando">Em andamento</option>
          </select>
        </label>
        <label className="campo">
          <span>Ambiente</span>
          <select value={filtro.ambiente} onChange={(e) => setFiltro({ ...filtro, ambiente: e.target.value })}>
            <option value="">Todos</option>
            <option value="1">Produção</option>
            <option value="2">Homologação</option>
          </select>
        </label>
        <label className="campo" style={{ flex: 1, minWidth: 220 }}>
          <span>Buscar</span>
          <input
            placeholder="Cliente, CNPJ, nº da nota ou descrição"
            value={filtro.q}
            onChange={(e) => setFiltro({ ...filtro, q: e.target.value })}
          />
        </label>
        <button
          type="button"
          className={`btn filtros__avancados ${qtdAvancados ? "filtros__avancados--em-uso" : ""}`}
          aria-expanded={painelAberto}
          aria-controls="painel-filtros-avancados"
          onClick={() => setPainelAberto((a) => !a)}
        >
          Filtros avançados
          {qtdAvancados > 0 && <span className="contador num" aria-label={`${qtdAvancados} em uso`}>{qtdAvancados}</span>}
          <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden style={{ transform: painelAberto ? "rotate(180deg)" : undefined }}>
            <path d="M1.5 3.5 5 7l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
          </svg>
        </button>
      </div>
      <div id="painel-filtros-avancados" hidden={!painelAberto}>
        {painelAberto && <PainelAvancados av={avancados} mudar={setAvancados} empresasLista={empresasLista} atual={atual} />}
      </div>
      <ResumoAvancados av={avancados} mudar={setAvancados} empresasLista={empresasLista} atual={atual} />

      <div className="barra" style={{ paddingTop: 0 }}>
        <span style={{ color: "var(--grafite)" }}>
          {todoFiltro ? (
            <>Todas as <b className="num" style={{ color: "var(--tinta)" }}>{total}</b> do filtro selecionadas</>
          ) : marcadas.size ? (
            <><b className="num" style={{ color: "var(--tinta)" }}>{marcadas.size}</b> selecionada(s)</>
          ) : (
            "Selecione notas para baixar, cancelar ou excluir em lote"
          )}
        </span>
        {todasMarcadas && haMaisPaginas && !todoFiltro && (
          <button className="btn btn--pequeno btn--fantasma" onClick={() => setTodoFiltro(true)}>
            Selecionar todas as <span className="num">{total}</span> do filtro
          </button>
        )}
        <button className="btn btn--pequeno" disabled={!comArquivos || !!baixando} onClick={() => baixarZip("ambos")}>
          {baixando === "ambos" && <Spinner />} Baixar XML + PDF
        </button>
        <button className="btn btn--pequeno" disabled={!comArquivos || !!baixando} onClick={() => baixarZip("xml")}>
          {baixando === "xml" && <Spinner />} Só XML
        </button>
        <button className="btn btn--pequeno" disabled={!comArquivos || !!baixando} onClick={() => baixarZip("pdf")}>
          {baixando === "pdf" && <Spinner />} Só PDF
        </button>
        <button
          className="btn btn--pequeno"
          disabled={!comArquivos || !!baixando}
          title="Planilha só das notas selecionadas, com ISS, retenções e valor líquido"
          onClick={excelSelecionadas}
        >
          {baixando === "selecionadas" && <Spinner />} Excel das selecionadas
        </button>
        <span className="barra__sep" />
        <button
          className="btn btn--pequeno btn--perigo"
          disabled={!cancelaveis.length}
          title={
            todoFiltro
              ? "Para cancelar, marque as notas uma a uma"
              : deOutras
                ? "Notas de outra empresa: para cancelar, abra a empresa delas no topo"
              : marcadas.size && !cancelaveis.length
                ? "Nenhuma das selecionadas está autorizada"
                : undefined
          }
          onClick={() => setCancelando(cancelaveis)}
        >
          Cancelar{cancelaveis.length ? ` (${cancelaveis.length})` : ""}…
        </button>
        <button
          className="btn btn--pequeno"
          disabled={!excluiveis.length}
          title={
            todoFiltro
              ? "Para excluir, marque as notas uma a uma"
              : marcadas.size && !excluiveis.length
                ? "Só notas não emitidas (recusadas, não enviadas ou com erro antes do envio) saem da lista"
                : "Tira da lista as notas que não foram emitidas"
          }
          onClick={() => setExcluindo(excluiveis)}
        >
          Excluir{excluiveis.length ? ` (${excluiveis.length})` : ""}…
        </button>
        {(marcadas.size > 0 || todoFiltro) && (
          <button className="btn btn--pequeno btn--fantasma" onClick={limparSelecao}>
            Limpar seleção
          </button>
        )}
      </div>

      <ErroCaixa erro={lista.error} titulo="Não foi possível carregar as emissões" />
      <div className="tabela-caixa">
        <table className="tabela">
          <thead>
            <tr>
              <th style={{ width: 36 }}>
                <input
                  type="checkbox"
                  aria-label="Selecionar as notas desta página"
                  checked={todasMarcadas}
                  onChange={() => {
                    if (todasMarcadas) setTodoFiltro(false);
                    setMarcadas((m) => {
                      const n = new Map(m);
                      selecionaveis.forEach((e) => (todasMarcadas ? n.delete(e.id) : n.set(e.id, e)));
                      return n;
                    });
                  }}
                />
              </th>
              <th>NFS-e</th>
              {variasEmpresas && <th>Empresa</th>}
              <th>Emissão</th>
              <th>Tomador</th>
              <th className="dir">Valor</th>
              <th>Situação</th>
              <th>Ambiente</th>
              <th>Arquivos</th>
            </tr>
          </thead>
          <tbody>
            {lista.isLoading && (
              <tr><td colSpan={variasEmpresas ? 9 : 8} className="carregando">Carregando…</td></tr>
            )}
            {!lista.isLoading && itens.length === 0 && (
              <tr>
                <td colSpan={variasEmpresas ? 9 : 8}>
                  <div className="vazio">
                    <strong>Nenhuma emissão neste filtro</strong>
                    Ajuste o período ou emita notas na aba <a href="#/emitir">Emitir notas</a>.
                  </div>
                </td>
              </tr>
            )}
            {itens.map((e) => (
              <tr key={e.id} className={marcadas.has(e.id) ? "selecionada" : undefined}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Selecionar nota de ${nomeTomador(e)}`}
                    disabled={!temArquivos(e) && !e.pode_excluir}
                    checked={marcadas.has(e.id)}
                    onChange={() => {
                      setTodoFiltro(false);
                      alternar(e);
                    }}
                  />
                </td>
                <td className={`num clicavel ${temArquivos(e) && e.status !== "autorizada" ? "riscado" : ""}`} onClick={() => setAberta(e.id)}>{e.numero_nfse ?? "—"}</td>
                {variasEmpresas && (
                  <td className="clicavel" onClick={() => setAberta(e.id)}>
                    <div className="celula-empresa">
                      <span>{nomeEmpresa(e.empresa_id)?.nome ?? `Empresa ${e.empresa_id}`}</span>
                      <span className="num">{formatarDocumento(nomeEmpresa(e.empresa_id)?.cnpj ?? "")}</span>
                    </div>
                  </td>
                )}
                <td className="clicavel" onClick={() => setAberta(e.id)}>{dataHora(e.dh_emissao || e.atualizado_em)}</td>
                <td className="clicavel" onClick={() => setAberta(e.id)}>
                  <div style={{ fontWeight: 550 }}>{nomeTomador(e)}</div>
                  <div className="num" style={{ color: "var(--grafite)" }}>{formatarDocumento(e.tomador_documento)}</div>
                </td>
                <td className={`dir num ${temArquivos(e) && e.status !== "autorizada" ? "riscado" : ""}`}>{moeda(e.valor)}</td>
                <td>
                  <button className="btn btn--fantasma btn--pequeno" style={{ padding: 0 }} onClick={() => setAberta(e.id)}>
                    <StatusChip status={e.status} />
                  </button>
                  {e.erro?.mensagens?.[0]?.codigo && <span className="num" style={{ marginLeft: 6, color: "var(--erro)" }}>{e.erro.mensagens[0].codigo}</span>}
                </td>
                <td><AmbChip ambiente={e.ambiente} /></td>
                <td>
                  <div style={{ display: "flex", gap: 4 }}>
                    {temArquivos(e) && (
                      <>
                        <button className="btn btn--pequeno" onClick={() => baixar(`/api/emissoes/${e.id}/xml`, undefined, outraEmpresa(e)).catch((x) => toast(x.message, "erro"))}>XML</button>
                        <button className="btn btn--pequeno" onClick={() => baixar(`/api/emissoes/${e.id}/pdf`, undefined, outraEmpresa(e)).catch((x) => toast(x.message, "erro"))}>PDF</button>
                      </>
                    )}
                    {podeEmitir && copiavel(e) && daAberta(e) && (
                      <button
                        className="btn btn--pequeno btn--icone btn--fantasma"
                        aria-label={`Copiar a nota de ${nomeTomador(e)} para uma nota avulsa`}
                        title="Copiar para uma nota avulsa"
                        disabled={copiando === e.id}
                        onClick={() => copiar(e)}
                      >
                        {copiando === e.id ? <Spinner /> : <IconeCopiar />}
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {lista.data && lista.data.total > lista.data.por_pagina && (
        <div className="paginacao">
          <button className="btn btn--pequeno" disabled={pagina <= 1} onClick={() => setPagina((p) => p - 1)}>Anterior</button>
          <span>Página {pagina} de {Math.ceil(lista.data.total / lista.data.por_pagina)}</span>
          <button className="btn btn--pequeno" disabled={pagina * lista.data.por_pagina >= lista.data.total} onClick={() => setPagina((p) => p + 1)}>Próxima</button>
        </div>
      )}
      {aberta !== null && (
        <DetalheEmissao
          id={aberta}
          empresa={(() => {
            const it = itens.find((i) => i.id === aberta);
            return it ? outraEmpresa(it) : undefined;
          })()}
          nomeEmpresa={(() => {
            const it = itens.find((i) => i.id === aberta);
            return it && outraEmpresa(it) ? nomeEmpresa(it.empresa_id)?.nome : undefined;
          })()}
          fechar={() => setAberta(null)}
          cancelar={(e) => setCancelando([e])}
          excluir={(e) => setExcluindo([e])}
          copiar={podeEmitir ? copiar : undefined}
          copiando={copiando === aberta}
        />
      )}
      {copia && <NotaAvulsa key={copia.emissao_id} copia={copia} admin={admin} fechar={() => setCopia(null)} />}
      {excluindo && (
        <ExcluirNotas
          emissoes={excluindo}
          fechar={() => setExcluindo(null)}
          concluido={(ids) => {
            setMarcadas((m) => {
              const n = new Map(m);
              ids.forEach((i) => n.delete(i));
              return n;
            });
            if (aberta !== null && ids.includes(aberta)) setAberta(null);
            qc.invalidateQueries();
          }}
        />
      )}
      {cancelando && (
        <CancelarNotas
          emissoes={cancelando}
          fechar={() => setCancelando(null)}
          concluido={() => {
            setMarcadas(new Map());
            qc.invalidateQueries();
          }}
        />
      )}
    </div>
  );
}

/** Confere no Ambiente Nacional (ADN) a situação das notas: cancelamentos feitos no portal etc. */
function SituacaoAmbienteNacional() {
  const qc = useQueryClient();
  const toast = useToast();
  const estado = useQuery({
    queryKey: ["sincronizacao"],
    queryFn: () => api.get<EstadoSincronizacao>("/api/sincronizacao"),
    refetchInterval: (q) => (q.state.data?.em_andamento ? 2000 : false),
  });
  const pedida = useRef(false);
  const ultimaConclusao = useRef<string | null | undefined>(undefined);

  async function solicitar(forcar: boolean) {
    try {
      const r = await api.post<EstadoSincronizacao>(`/api/sincronizacao${forcar ? "?forcar=true" : ""}`);
      if (forcar && r.motivo === "recente") toast("A situação foi conferida há menos de 2 minutos. Tente daqui a pouco.");
    } catch {
      // A falha aparece no estado (erro); a lista de emissões continua utilizável.
    }
    // Refaz a consulta (descartando uma resposta antiga em voo) para acompanhar a rodada.
    await qc.invalidateQueries({ queryKey: ["sincronizacao"] });
  }

  // Ao abrir a aba: confere sozinho (o servidor só repete no máximo 1x por hora).
  useEffect(() => {
    if (pedida.current) return;
    pedida.current = true;
    solicitar(false);
  }, []);

  // Uma rodada terminou: recarrega a lista para mostrar as situações novas.
  const concluida = estado.data?.em_andamento ? undefined : estado.data?.concluida_em;
  useEffect(() => {
    if (concluida === undefined) return;
    if (ultimaConclusao.current !== undefined && ultimaConclusao.current !== concluida) {
      qc.invalidateQueries({ queryKey: ["emissoes"] });
      qc.invalidateQueries({ queryKey: ["emissao"] });
    }
    ultimaConclusao.current = concluida;
  }, [concluida, qc]);

  const d = estado.data;
  if (!d) return null;
  return (
    <div className="situacao-adn" role="status">
      {d.em_andamento ? (
        <><Spinner /> Conferindo a situação das notas no Ambiente Nacional…</>
      ) : d.erro ? (
        <span style={{ color: "var(--erro)" }} title={d.erro}>
          Não foi possível conferir a situação no Ambiente Nacional: {d.erro.length > 140 ? `${d.erro.slice(0, 140)}…` : d.erro}
        </span>
      ) : d.concluida_em ? (
        <span>
          Situação das notas conferida no Ambiente Nacional {haQuanto(d.concluida_em)}
          {d.notas_atualizadas > 0 && <b> · {d.notas_atualizadas} nota(s) mudaram de situação</b>}
        </span>
      ) : (
        <span>A situação das notas (ex.: cancelamentos feitos no portal) ainda não foi conferida no Ambiente Nacional.</span>
      )}
      {!d.em_andamento && (
        <button className="btn btn--pequeno btn--fantasma" onClick={() => solicitar(true)}>Atualizar agora</button>
      )}
    </div>
  );
}

function DetalheEmissao({
  id,
  empresa,
  nomeEmpresa,
  fechar,
  cancelar,
  excluir,
  copiar,
  copiando,
}: {
  id: number;
  /** Nota de outra empresa (pesquisa em várias): as chamadas vão com a empresa dela, só para consultar. */
  empresa?: number | null;
  nomeEmpresa?: string;
  fechar: () => void;
  cancelar: (e: Emissao) => void;
  excluir: (e: Emissao) => void;
  copiar?: (e: Emissao) => void;
  copiando?: boolean;
}) {
  const toast = useToast();
  const qc = useQueryClient();
  const a = api.naEmpresa(empresa);
  const q = useQuery({ queryKey: ["emissao", id, empresa ?? null], queryFn: () => a.get<Emissao>(`/api/emissoes/${id}`) });
  // Nota de outra empresa: consultar e baixar sim; cancelar, excluir e copiar abrindo a empresa dela.
  const daAberta = !empresa;
  const [verificando, setVerificando] = useState(false);
  const [consultando, setConsultando] = useState(false);
  const [erro, setErro] = useState<unknown>(null);
  const e = q.data;
  const nomePadrao = useNomePadrao();
  const cancelamento = e?.eventos?.find((ev) => ["101101", "105104", "305101", "105102"].includes(ev.tipo));

  async function atualizarSituacao() {
    setConsultando(true);
    setErro(null);
    try {
      const r = await a.post<Emissao>(`/api/emissoes/${id}/situacao`);
      toast(
        r.status !== e?.status
          ? `Situação atualizada: nota ${r.status === "cancelada" ? "cancelada" : r.status === "substituida" ? "substituída" : r.status}.`
          : r.eventos_novos
            ? `${r.eventos_novos} evento(s) novo(s) registrado(s).`
            : "Nenhuma mudança: a situação no Ambiente Nacional é a mesma.",
      );
      qc.invalidateQueries();
    } catch (x) {
      setErro(x);
    } finally {
      setConsultando(false);
    }
  }

  async function verificar() {
    setVerificando(true);
    setErro(null);
    try {
      const r = await a.post<Emissao>(`/api/emissoes/${id}/verificar`);
      toast(r.status === "autorizada" ? `NFS-e nº ${r.numero_nfse} encontrada e registrada.` : "A Sefin confirmou que esta nota não foi gerada.");
      qc.invalidateQueries();
    } catch (x) {
      setErro(x);
    } finally {
      setVerificando(false);
    }
  }

  return (
    <Gaveta
      titulo={e ? (e.numero_nfse ? `NFS-e nº ${e.numero_nfse}` : nomeTomador(e)) : "Emissão"}
      fechar={fechar}
      rodape={
        e && (
          <>
            {e.status === "erro" && e.id_dps && (
              <button className="btn" onClick={verificar} disabled={verificando}>
                {verificando && <Spinner />} Verificar na Sefin
              </button>
            )}
            {e.pode_cancelar && daAberta && (
              <button className="btn btn--perigo" style={{ marginRight: "auto" }} onClick={() => cancelar(e)}>Cancelar NFS-e…</button>
            )}
            {e.pode_excluir && daAberta && (
              <button className="btn" style={{ marginRight: "auto" }} onClick={() => excluir(e)} title="Esta nota não existe na Sefin: tira da lista">
                Excluir da lista…
              </button>
            )}
            {copiar && copiavel(e) && daAberta && (
              <button
                className="btn"
                style={e.pode_cancelar || e.pode_excluir ? undefined : { marginRight: "auto" }}
                onClick={() => copiar(e)}
                disabled={copiando}
                title="Abre uma nota avulsa com o tomador, o valor, a descrição e a tributação desta nota"
              >
                {copiando ? <Spinner /> : <IconeCopiar />} {e.status === "rejeitada" || e.status === "erro" ? "Corrigir numa nota avulsa" : "Copiar para nota avulsa"}
              </button>
            )}
            {temArquivos(e) && (
              <>
                <button className="btn" onClick={atualizarSituacao} disabled={consultando} title="Consulta os eventos desta nota no Ambiente Nacional">
                  {consultando && <Spinner />} Atualizar situação
                </button>
                <a className="btn" href={comEmpresa(`/api/emissoes/${e.id}/pdf?inline=true`, empresa)} target="_blank" rel="noreferrer">Abrir PDF</a>
                <button className="btn" onClick={() => baixar(`/api/emissoes/${e.id}/xml`, undefined, empresa).catch((x) => toast(x.message, "erro"))}>Baixar XML</button>
              </>
            )}
          </>
        )
      }
    >
      {q.isLoading && <p className="carregando">Carregando…</p>}
      <ErroCaixa erro={q.error} />
      {e && (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <StatusChip status={e.status} />
            <AmbChip ambiente={e.ambiente} />
            {e.recuperada && <span className="chip">Recuperada após falha de comunicação</span>}
            {e.importada && <span className="chip" title="Emitida fora deste sistema ou antes dele e trazida do Ambiente Nacional">Importada do Ambiente Nacional</span>}
          </div>
          {!daAberta && (
            <div className="info-caixa">
              Nota da empresa {nomeEmpresa ?? "escolhida na pesquisa"}. Para cancelar, excluir ou copiar, abra essa empresa no topo da tela.
            </div>
          )}
          {cancelamento && e.status !== "autorizada" && (
            <div className="aviso">
              <div>
                <strong>
                  {e.status === "substituida" ? "NFS-e substituída" : "NFS-e cancelada"}
                  {cancelamento.dh_evento ? ` em ${dataHora(cancelamento.dh_evento)}` : ""}
                </strong>
                {cancelamento.motivo && <div>{cancelamento.motivo}</div>}
                <div style={{ marginTop: 4, fontSize: "0.7812rem" }}>
                  {cancelamento.origem === "sistema" ? "Cancelada por este sistema." : "Registrado fora deste sistema (portal nacional ou prefeitura)."}
                  {" "}O PDF sai com a marca d'água {e.status === "substituida" ? "SUBSTITUÍDA" : "CANCELADA"}.
                </div>
              </div>
            </div>
          )}
          {e.erro && (
            <div className={e.status === "nao_enviada" ? "aviso" : "erro-caixa"}>
              <MensagensSefin erro={e.erro} />
            </div>
          )}
          {e.status === "erro" && e.id_dps && (
            <div className="info-caixa">
              Se a comunicação caiu durante o envio, a nota pode ter sido gerada mesmo assim. Use “Verificar na Sefin” antes de emitir
              de novo para este cliente.
            </div>
          )}
          {e.alertas.length > 0 && (
            <div className="aviso">
              <MensagensSefin erro={{ tipo: "alerta", resumo: "Alertas da Sefin", mensagens: e.alertas }} />
            </div>
          )}
          <ErroCaixa erro={erro} titulo="Não foi possível consultar a Sefin / Ambiente Nacional" />
          <dl className="dl">
            <dt>Tomador</dt>
            <dd>{nomeTomador(e)}<br /><span className="num">{formatarDocumento(e.tomador_documento)}</span></dd>
            <dt>Valor</dt>
            <dd className="num">{moeda(e.valor)}</dd>
            <dt>Descrição</dt>
            <dd style={{ whiteSpace: "pre-wrap" }}>{e.descricao}</dd>
            {!e.importada && (
              <>
                <dt>Tributação</dt>
                <dd>{e.tributacao_nome ?? nomePadrao}{e.linha_id === null && e.lote_id ? " (nota avulsa)" : ""}</dd>
              </>
            )}
            <dt>Emissão</dt>
            <dd>{dataHora(e.dh_emissao)}</dd>
            {e.chave_acesso && (<><dt>Chave de acesso</dt><dd className="num" style={{ fontSize: "0.6875rem" }}>{e.chave_acesso}</dd></>)}
            {e.n_dps && (<><dt>DPS</dt><dd className="num">série {e.serie} · nº {e.n_dps}</dd></>)}
            {e.id_dps && (<><dt>Id da DPS</dt><dd className="num" style={{ fontSize: "0.6875rem" }}>{e.id_dps}</dd></>)}
            {!e.importada && (<><dt>Tentativas</dt><dd className="num">{e.tentativas}</dd></>)}
            {e.lote_id && (<><dt>Lote</dt><dd className="num">{e.lote_id}</dd></>)}
          </dl>
          {!!e.eventos?.length && (
            <div>
              <h3 className="secao-titulo">Eventos</h3>
              <ul className="eventos">
                {e.eventos.map((ev) => (
                  <li key={ev.id}>
                    <div>
                      <strong>{ev.descricao}</strong>
                      <span className="num">{ev.dh_evento ? dataHora(ev.dh_evento) : ""}</span>
                    </div>
                    {ev.motivo && <div>{ev.motivo}</div>}
                    <div className="eventos__meta">
                      {ev.origem === "sistema" ? "Feito por este sistema" : "Vindo do Ambiente Nacional"}
                      {ev.autor && <> · autor <span className="num">{formatarDocumento(ev.autor)}</span></>}
                      {ev.tem_xml && (
                        <> · <button className="link" onClick={() => baixar(`/api/emissoes/${e.id}/eventos/${ev.id}/xml`, undefined, empresa).catch((x) => toast(x.message, "erro"))}>XML do evento</button></>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {e.chave_acesso && (
            <a href={`https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=${e.chave_acesso}`} target="_blank" rel="noreferrer">
              Consultar no portal nacional da NFS-e
            </a>
          )}
        </div>
      )}
    </Gaveta>
  );
}

/** Duas folhas sobrepostas: copiar a nota. */
function IconeCopiar() {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <rect x="5.25" y="5.25" width="8" height="9" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M10.75 3.25v-.5a1.5 1.5 0 0 0-1.5-1.5h-5a1.5 1.5 0 0 0-1.5 1.5v7a1.5 1.5 0 0 0 1.5 1.5h.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

/** Tira da lista notas que não existem na Sefin. A numeração da DPS já usada não volta (a próxima continua igual). */
function ExcluirNotas({ emissoes, fechar, concluido }: { emissoes: Emissao[]; fechar: () => void; concluido: (ids: number[]) => void }) {
  const toast = useToast();
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<unknown>(null);
  const uma = emissoes.length === 1;
  async function confirmar() {
    setEnviando(true);
    setErro(null);
    try {
      const ids = emissoes.map((e) => e.id);
      const r = await api.post<{ excluidas: number; ignoradas: number }>("/api/emissoes/excluir", { ids });
      toast(
        r.excluidas === 1 ? "1 nota excluída da lista." : `${r.excluidas} notas excluídas da lista.`,
        "ok",
      );
      concluido(ids);
      fechar();
    } catch (x) {
      setErro(x);
    } finally {
      setEnviando(false);
    }
  }
  return (
    <Dialogo
      titulo={uma ? "Excluir esta nota da lista?" : `Excluir ${emissoes.length} notas da lista?`}
      fechar={fechar}
      rodape={
        <>
          <button className="btn btn--fantasma" onClick={fechar} disabled={enviando}>Voltar</button>
          <button className="btn btn--perigo" onClick={confirmar} disabled={enviando} data-autofocus>
            {enviando && <Spinner />} Excluir
          </button>
        </>
      }
    >
      <p style={{ margin: 0 }}>
        {uma ? "Esta nota não foi emitida" : "Estas notas não foram emitidas"} (recusadas pela Sefin, não enviadas ou com erro
        antes do envio), então não existem no Sistema Nacional. Excluir só tira da lista; a linha da tabela continua lá.
      </p>
      {!uma && (
        <ul className="excluir-notas__lista">
          {emissoes.slice(0, 8).map((e) => (
            <li key={e.id}>
              {nomeTomador(e)} <span className="num">{moeda(e.valor)}</span>
            </li>
          ))}
          {emissoes.length > 8 && <li>e mais {emissoes.length - 8}</li>}
        </ul>
      )}
      <ErroCaixa erro={erro} titulo="Não foi possível excluir" />
    </Dialogo>
  );
}
