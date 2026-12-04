// Aba Emissões → "Importar notas": traz do Ambiente Nacional (produção) as notas que a empresa já emitiu, por este
// sistema, pelo portal ou por outro programa, e as grava no histórico. Só na instalação própria (o servidor diz se
// está liberado) e só para o administrador da empresa.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, type ErroEmissao } from "../api";
import { Dialogo, ErroCaixa, MensagensSefin, Spinner } from "../ui";

type EstadoNotasAdn = {
  em_andamento: boolean;
  iniciada_em: string | null;
  concluida_em: string | null;
  parada: boolean;
  completa: boolean;
  cadastrar_clientes: boolean;
  documentos: number;
  importadas: number;
  ja_existentes: number;
  recebidas: number;
  canceladas: number;
  ilegiveis: number;
  clientes_novos: number;
  clientes_completados: number;
  ultima_data: string | null;
  de: string | null;
  ate: string | null;
  erro: ErroEmissao | null;
};

type NotasAdn = { permitida: boolean; estado: EstadoNotasAdn; ultima_leitura: string | null };

const CHAVE = ["notas-adn"];
const num = (n: number) => n.toLocaleString("pt-BR");
const data = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "-");

function quando(iso: string | null) {
  if (!iso) return null;
  const d = new Date(iso);
  return `${d.toLocaleDateString("pt-BR")} às ${d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`;
}

function mesAno(iso: string | null) {
  if (!iso) return null;
  const [a, m] = iso.split("-").map(Number);
  return new Date(a, m - 1, 1).toLocaleDateString("pt-BR", { month: "long", year: "numeric" });
}

/** Botão do topo da aba Emissões; some quando a instalação não libera a função. */
export function ImportarNotasAdn({ mostrarPeriodo }: { mostrarPeriodo: (de: string, ate: string) => void }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: CHAVE,
    queryFn: () => api.get<NotasAdn>("/api/notas-adn"),
    refetchInterval: (query) => (query.state.data?.estado.em_andamento ? 1000 : false),
  });
  const [aberto, setAberto] = useState(false);
  const [clientes, setClientes] = useState(true);
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);
  const [pedida, setPedida] = useState(false);

  // Terminou com a janela fechada: a lista e o cadastro mostram o que chegou.
  const concluida = q.data?.estado.em_andamento ? null : q.data?.estado.concluida_em;
  useEffect(() => {
    if (!pedida || !concluida) return;
    qc.invalidateQueries({ queryKey: ["emissoes"] });
    qc.invalidateQueries({ queryKey: ["clientes"] });
  }, [pedida, concluida, qc]);

  const d = q.data;
  if (!d?.permitida) return null;
  const est = d.estado;
  const terminou = pedida && !est.em_andamento && !!est.concluida_em;

  async function executar(fn: () => Promise<void>) {
    setErro(null);
    setOcupado(true);
    try {
      await fn();
    } catch (e) {
      setErro(e);
    } finally {
      setOcupado(false);
    }
  }

  const importar = () =>
    executar(async () => {
      qc.setQueryData(CHAVE, await api.post<NotasAdn>("/api/notas-adn", { cadastrar_clientes: clientes }));
      setPedida(true);
    });
  const parar = () => executar(async () => void qc.setQueryData(CHAVE, await api.post<NotasAdn>("/api/notas-adn/parar")));

  const fechar = () => {
    setAberto(false);
    setErro(null);
    if (terminou) setPedida(false);
  };

  const ultima = quando(d.ultima_leitura);
  const mes = mesAno(est.ultima_data);
  return (
    <>
      <button
        className="btn btn--pequeno"
        title="Traz do Ambiente Nacional as notas que a empresa já emitiu (pelo portal, por outro sistema ou por este)"
        onClick={() => setAberto(true)}
      >
        {est.em_andamento && <Spinner />} Importar notas
      </button>
      {aberto && (
        <Dialogo
          titulo="Importar notas já emitidas"
          fechar={fechar}
          rodape={
            est.em_andamento ? (
              <>
                <button className="btn" onClick={fechar}>Continuar em segundo plano</button>
                <button className="btn" disabled={ocupado} onClick={parar}>Parar</button>
              </>
            ) : terminou ? (
              <>
                <button className="btn" onClick={fechar}>Fechar</button>
                {est.importadas > 0 && est.de && est.ate && (
                  <button
                    className="btn btn--primario"
                    onClick={() => {
                      mostrarPeriodo(est.de!, est.ate!);
                      fechar();
                    }}
                  >
                    Ver as notas importadas
                  </button>
                )}
              </>
            ) : (
              <>
                <button className="btn" onClick={fechar}>Cancelar</button>
                <button className="btn btn--primario" disabled={ocupado} onClick={importar}>
                  {ocupado && <Spinner />} {ultima ? "Importar as notas novas" : "Importar"}
                </button>
              </>
            )
          }
        >
          {est.em_andamento ? (
            <div aria-live="polite">
              <p className="adn-lendo">
                <Spinner /> {mes ? <>Lendo as notas de <b>{mes}</b></> : "Conectando com o certificado…"}
              </p>
              <div className="adn-progresso" />
              <div className="adn-numeros">
                <div>
                  <b className="num">{num(est.documentos)}</b>
                  <span>documentos lidos</span>
                </div>
                <div>
                  <b className="num">{num(est.importadas)}</b>
                  <span>notas importadas</span>
                </div>
                <div>
                  <b className="num">{num(est.ja_existentes)}</b>
                  <span>já estavam aqui</span>
                </div>
              </div>
              <p className="adn-nota" style={{ marginTop: 12 }}>
                Lemos 50 documentos por vez, com uma pausa entre eles, para não sobrecarregar o Ambiente Nacional. Pode fechar
                esta janela: a importação continua e as notas aparecem na lista.
              </p>
            </div>
          ) : terminou ? (
            <ResultadoImportacao est={est} />
          ) : (
            <>
              <p className="adn-nota" style={{ marginTop: 0 }}>
                Busca no Ambiente Nacional (produção) as notas que a empresa emitiu, pelo portal, por outro sistema ou por este,
                e coloca na lista com o XML e o PDF. Notas que já estão aqui não se repetem, e notas recebidas de fornecedores
                ficam de fora. Só leitura: nada é emitido nem cancelado.
              </p>
              <p className="adn-nota" style={{ marginTop: 10 }}>
                {ultima ? (
                  <>Última importação em <span className="num">{ultima}</span>: desta vez vêm só as notas que chegaram depois.</>
                ) : (
                  <>A primeira importação lê tudo desde o começo e pode levar alguns minutos em empresas com muitas notas.</>
                )}
              </p>
              <label className="adn-check">
                <input type="checkbox" checked={clientes} onChange={(e) => setClientes(e.target.checked)} />
                <span>
                  Cadastrar os clientes automaticamente
                  <small className="adn-check__ajuda">Clientes novos entram com os dados da nota mais recente; os já cadastrados só têm os campos vazios completados.</small>
                </span>
              </label>
            </>
          )}
          <ErroCaixa erro={erro} />
        </Dialogo>
      )}
    </>
  );
}

function ResultadoImportacao({ est }: { est: EstadoNotasAdn }) {
  return (
    <div aria-live="polite">
      {est.erro && (
        <div className="erro-caixa" role="alert" style={{ marginBottom: 12 }}>
          <div>
            <MensagensSefin erro={est.erro} />
            {est.documentos > 0 && (
              <p style={{ margin: "8px 0 0" }}>
                Paramos para não insistir. O que foi lido até <b className="num">{data(est.ultima_data)}</b> já está na lista; a
                próxima importação continua dali.
              </p>
            )}
          </div>
        </div>
      )}
      <div className="adn-numeros">
        <div>
          <b className="num">{num(est.importadas)}</b>
          <span>notas importadas</span>
        </div>
        <div>
          <b className="num">{num(est.ja_existentes)}</b>
          <span>já estavam aqui</span>
        </div>
        <div>
          <b className="num">{num(est.clientes_novos)}</b>
          <span>{est.cadastrar_clientes ? "clientes cadastrados" : "clientes (não cadastrados)"}</span>
        </div>
      </div>
      {est.importadas > 0 && est.de && (
        <p className="adn-ignoradas">
          Notas de <span className="num">{data(est.de)}</span> a <span className="num">{data(est.ate)}</span>
          {est.canceladas > 0 && <>, <b className="num">{num(est.canceladas)}</b> delas canceladas ou substituídas</>}.
        </p>
      )}
      {!est.erro && est.importadas === 0 && est.ja_existentes === 0 && (
        <p className="adn-ignoradas">Nenhuma nota nova emitida pela empresa no Ambiente Nacional.</p>
      )}
      {(est.recebidas > 0 || est.ilegiveis > 0 || est.clientes_completados > 0) && (
        <p className="adn-ignoradas">
          {est.recebidas > 0 && <>Ignoradas: <b className="num">{num(est.recebidas)}</b> notas recebidas de fornecedores. </>}
          {est.ilegiveis > 0 && <><b className="num">{num(est.ilegiveis)}</b> nota(s) não puderam ser lidas. </>}
          {est.clientes_completados > 0 && <><b className="num">{num(est.clientes_completados)}</b> cliente(s) já cadastrados ganharam dados que faltavam.</>}
        </p>
      )}
      {!est.erro && !est.completa && (
        <p className="adn-ignoradas">
          {est.parada ? "Importação parada" : "A importação parou antes do fim"}
          {est.ultima_data ? <> em <b className="num">{data(est.ultima_data)}</b></> : null}: importe de novo para continuar de onde
          parou.
        </p>
      )}
    </div>
  );
}
