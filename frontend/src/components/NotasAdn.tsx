// Notas já emitidas lidas no Ambiente Nacional (ADN): andamento da leitura e tributações encontradas.
// Usado na configuração inicial (passo "Notas anteriores") e em Configurações → Tributações.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, type ErroEmissao } from "../api";
import { Dialogo, ErroCaixa, MensagensSefin, Spinner } from "../ui";

export type EstadoAdn = {
  em_andamento: boolean;
  completa: boolean;
  parada: boolean;
  documentos: number;
  emitidas: number;
  recebidas: number;
  canceladas: number;
  ultima_data: string | null;
  iniciada_em: string | null;
  erro: ErroEmissao | null;
};

export type GrupoAdn = {
  chave: string;
  nome: string;
  resumo: string;
  notas: number;
  recentes: number;
  clientes: number;
  ultima: string;
  em_uso: boolean;
  ja_cadastrada: string | null;
  revisar: string[];
};

export type ResultadoAdn = {
  notas: number;
  de: string;
  ate: string;
  grupos: GrupoAdn[];
  padrao: string;
  clientes: number;
  clientes_novos: number;
  linhas: number;
};

export type LeituraAdn = { estado: EstadoAdn; resultado: ResultadoAdn | null; ultima_leitura: string | null };

export type EscolhaAdn = { marcados: Record<string, boolean>; nomes: Record<string, string>; padrao: string };

const CHAVE = ["importacao-adn"];

/** Estado da leitura; consulta de segundo em segundo enquanto ela anda. */
export function useLeituraAdn(ativo = true) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: CHAVE,
    queryFn: () => api.get<LeituraAdn>("/api/importacao-adn"),
    enabled: ativo,
    refetchInterval: (query) => (query.state.data?.estado.em_andamento ? 1000 : false),
  });
  const iniciar = async (modo: "completa" | "novas", cnpj?: string) => {
    const r = await api.post<LeituraAdn>("/api/importacao-adn", { modo, cnpj: cnpj || undefined });
    qc.setQueryData(CHAVE, r);
  };
  const parar = async () => {
    qc.setQueryData(CHAVE, await api.post<LeituraAdn>("/api/importacao-adn/parar"));
  };
  return { leitura: q.data, carregando: q.isLoading, iniciar, parar };
}

export function escolhaInicial(r: ResultadoAdn): EscolhaAdn {
  return {
    marcados: Object.fromEntries(r.grupos.map((g) => [g.chave, g.em_uso && !g.ja_cadastrada])),
    nomes: Object.fromEntries(r.grupos.map((g) => [g.chave, g.nome])),
    padrao: r.padrao,
  };
}

/** Tributações que serão criadas (na configuração inicial, a padrão vai para as configurações). */
export function aCriar(r: ResultadoAdn, e: EscolhaAdn, inicial: boolean) {
  return r.grupos.filter((g) => e.marcados[g.chave] && !g.ja_cadastrada && !(inicial && g.chave === e.padrao));
}

const num = (n: number) => n.toLocaleString("pt-BR");
const data = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "-");

function mesAno(iso: string | null) {
  if (!iso) return null;
  const [a, m] = iso.split("-").map(Number);
  return new Date(a, m - 1, 1).toLocaleDateString("pt-BR", { month: "long", year: "numeric" });
}

export function AndamentoAdn({ estado, parar }: { estado: EstadoAdn; parar?: () => void }) {
  const mes = mesAno(estado.ultima_data);
  return (
    <div className="folha" aria-live="polite">
      <h3 className="secao-titulo">Buscando no Ambiente Nacional…</h3>
      <p className="adn-lendo">
        <Spinner /> {mes ? <>Lendo as notas de <b>{mes}</b></> : "Conectando com o certificado…"}
      </p>
      <div className="adn-progresso" />
      <div className="adn-numeros">
        <div>
          <b className="num">{num(estado.documentos)}</b>
          <span>documentos lidos</span>
        </div>
        <div>
          <b className="num">{num(estado.emitidas)}</b>
          <span>notas emitidas pela empresa</span>
        </div>
        <div>
          <b className="num">{num(estado.recebidas)}</b>
          <span>notas recebidas (ignoradas)</span>
        </div>
      </div>
      <p className="adn-nota" style={{ marginTop: 12 }}>
        Lemos 50 documentos por vez, com uma pausa entre eles, para não sobrecarregar o Ambiente Nacional nem atrapalhar o
        sistema do seu contador. Se fechar a tela, a leitura continua.
      </p>
      {parar && (
        <button className="btn" style={{ marginTop: 12 }} onClick={parar}>
          Parar e usar o que já foi lido
        </button>
      )}
    </div>
  );
}

export function ErroAdn({ estado }: { estado: EstadoAdn }) {
  if (!estado.erro) return null;
  return (
    <div className="erro-caixa" role="alert">
      <div>
        <MensagensSefin erro={estado.erro} />
        {estado.emitidas > 0 && (
          <p style={{ margin: "8px 0 0" }}>
            Paramos para não insistir. Lemos até <b className="num">{data(estado.ultima_data)}</b>: dá para usar o que já foi
            lido e buscar o resto depois em Configurações → Tributações.
          </p>
        )}
      </div>
    </div>
  );
}

export function ResumoAdn({ estado, resultado }: { estado: EstadoAdn; resultado: ResultadoAdn }) {
  return (
    <div className="folha">
      <p style={{ margin: 0 }}>
        <b className="num">{num(resultado.notas)}</b> notas emitidas pela empresa, de <span className="num">{data(resultado.de)}</span> a{" "}
        <span className="num">{data(resultado.ate)}</span> · <b className="num">{resultado.grupos.length}</b> tributação(ões) ·{" "}
        <b className="num">{num(resultado.clientes)}</b> cliente(s)
      </p>
      {(estado.recebidas > 0 || estado.canceladas > 0) && (
        <p className="adn-ignoradas">
          Ignoradas: <b className="num">{num(estado.recebidas)}</b> notas que a empresa recebeu de fornecedores e{" "}
          <b className="num">{num(estado.canceladas)}</b> notas canceladas.
        </p>
      )}
      {!estado.completa && (
        <p className="adn-ignoradas">
          A leitura parou antes do fim{estado.ultima_data ? <>, em <b className="num">{data(estado.ultima_data)}</b></> : null}: as
          notas mais novas podem não estar aqui.
        </p>
      )}
    </div>
  );
}

export function PropostaAdn(props: {
  resultado: ResultadoAdn;
  escolha: EscolhaAdn;
  onEscolha: (e: EscolhaAdn) => void;
  /** Configuração inicial: a padrão vira a tributação padrão das configurações. */
  inicial: boolean;
}) {
  const { resultado, escolha, onEscolha, inicial } = props;
  const marcar = (chave: string, v: boolean) => onEscolha({ ...escolha, marcados: { ...escolha.marcados, [chave]: v } });
  return (
    <ul className="trib-prop">
      {resultado.grupos.map((g) => {
        const ePadrao = inicial && g.chave === escolha.padrao;
        const marcado = ePadrao || (!g.ja_cadastrada && escolha.marcados[g.chave]);
        return (
          <li key={g.chave} data-desligado={!marcado || undefined}>
            <input
              type="checkbox"
              aria-label={`Criar a tributação ${escolha.nomes[g.chave]}`}
              checked={Boolean(marcado)}
              disabled={ePadrao || Boolean(g.ja_cadastrada)}
              onChange={(e) => marcar(g.chave, e.target.checked)}
            />
            <div className="nome">
              {g.ja_cadastrada ? (
                <b>{g.ja_cadastrada}</b>
              ) : (
                <input
                  aria-label="Nome da tributação"
                  value={escolha.nomes[g.chave] ?? ""}
                  maxLength={60}
                  onChange={(e) => onEscolha({ ...escolha, nomes: { ...escolha.nomes, [g.chave]: e.target.value } })}
                />
              )}
              {ePadrao && <span className="selo-padrao">padrão</span>}
              {g.ja_cadastrada && <span className="selo-ja">já cadastrada</span>}
              {g.revisar.length > 0 && !g.ja_cadastrada && <span className="selo-rev">revisar</span>}
            </div>
            <div className="uso">
              <b className="num">{num(g.notas)}</b> nota(s) · última em <span className="num">{data(g.ultima)}</span>
            </div>
            <div className="resumo">
              {g.ja_cadastrada ? "Igual a uma que você já tem: não será criada de novo." : g.resumo}
              {!g.em_uso && !g.ja_cadastrada && " · usada só há mais de 12 meses, por isso veio desmarcada"}
              {g.revisar.length > 0 && !g.ja_cadastrada && (
                <span className="resumo__revisar">
                  {" · "}
                  {g.revisar.join(" ")} Confira em Configurações → Tributações depois de criar.
                </span>
              )}
            </div>
            <div className="uso">
              <b className="num">{num(g.clientes)}</b> cliente(s)
              {inicial && !ePadrao && !g.ja_cadastrada && (
                <>
                  {" · "}
                  <button
                    type="button"
                    className="link"
                    onClick={() => onEscolha({ ...escolha, padrao: g.chave, marcados: { ...escolha.marcados, [g.chave]: true } })}
                  >
                    usar como padrão
                  </button>
                </>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** Escolha inicial guardada enquanto o resultado é o mesmo. */
export function useEscolhaAdn(resultado: ResultadoAdn | null | undefined) {
  const [escolha, setEscolha] = useState<EscolhaAdn | null>(null);
  const assinatura = resultado ? `${resultado.notas}:${resultado.grupos.map((g) => g.chave).join(",")}` : "";
  useEffect(() => {
    setEscolha(resultado ? escolhaInicial(resultado) : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assinatura]);
  return [escolha, setEscolha] as const;
}

export function grupoParaEnvio(r: ResultadoAdn, e: EscolhaAdn, inicial: boolean) {
  return aCriar(r, e, inicial).map((g) => ({ chave: g.chave, nome: e.nomes[g.chave] }));
}

function quando(iso: string | null) {
  if (!iso) return null;
  const d = new Date(iso);
  return `${d.toLocaleDateString("pt-BR")} ${d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`;
}

/** Configurações → Tributações: busca as notas emitidas desde a última leitura e cria as tributações que faltam. */
export function BuscarTributacoesAdn(props: { aoCriar: (n: number) => void }) {
  const qc = useQueryClient();
  const [aberto, setAberto] = useState(false);
  const { leitura, iniciar, parar } = useLeituraAdn();
  const resultado = leitura?.resultado ?? null;
  const [escolha, setEscolha] = useEscolhaAdn(resultado);
  const [clientes, setClientes] = useState(false);
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);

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

  const abrir = () => {
    setAberto(true);
    // Lê só o que chegou desde a última leitura; se não pode agora (lida há pouco), mostra o resultado que já há.
    void executar(async () => {
      try {
        await iniciar("novas");
      } catch (e) {
        if (!resultado) throw e;
      }
    });
  };

  const criar = () =>
    executar(async () => {
      if (!resultado || !escolha) return;
      const r = await api.post<{ tributacoes_criadas: number }>("/api/importacao-adn/aplicar", {
        grupos: grupoParaEnvio(resultado, escolha, false),
        clientes,
        linhas: false,
      });
      await qc.invalidateQueries({ queryKey: ["tributacoes"] });
      if (clientes) await qc.invalidateQueries({ queryKey: ["clientes"] });
      await qc.invalidateQueries({ queryKey: CHAVE });
      setAberto(false);
      props.aoCriar(r.tributacoes_criadas);
    });

  const estado = leitura?.estado;
  const n = resultado && escolha ? aCriar(resultado, escolha, false).length : 0;
  const ultima = quando(leitura?.ultima_leitura ?? null);
  return (
    <>
      <button className="btn" onClick={abrir}>
        Buscar nas notas já emitidas
      </button>
      <p className="adn-nota" style={{ marginTop: 10 }}>
        Lê no Ambiente Nacional (produção) as notas emitidas pela empresa{ultima ? <> desde a última busca (<span className="num">{ultima}</span>)</> : null}{" "}
        e propõe as tributações que ainda não existem. Só leitura: nada é emitido nem alterado.
      </p>
      {aberto && (
        <Dialogo
          titulo="Tributações das notas já emitidas"
          largo
          fechar={() => setAberto(false)}
          rodape={
            <>
              <button className="btn" onClick={() => setAberto(false)}>
                {resultado ? "Cancelar" : "Fechar"}
              </button>
              {resultado && !estado?.em_andamento && (
                <button className="btn btn--primario" disabled={ocupado || !n} onClick={criar}>
                  {ocupado && <Spinner />} {n ? `Criar ${n} tributação(ões)` : "Nada novo para criar"}
                </button>
              )}
            </>
          }
        >
          {estado?.em_andamento && <AndamentoAdn estado={estado} parar={() => void executar(parar)} />}
          {estado && !estado.em_andamento && <ErroAdn estado={estado} />}
          <ErroCaixa erro={erro} />
          {estado && !estado.em_andamento && !estado.erro && !resultado && !ocupado && !erro && (
            <p style={{ margin: 0 }}>
              Nenhuma nota nova emitida pela empresa{ultima ? ` desde ${ultima}` : ""}
              {estado.recebidas ? ` (${num(estado.recebidas)} recebidas de fornecedores, ignoradas)` : ""}.
            </p>
          )}
          {estado && resultado && escolha && !estado.em_andamento && (
            <>
              <p style={{ margin: 0 }}>
                <b className="num">{num(resultado.notas)}</b> nota(s) de <span className="num">{data(resultado.de)}</span> a{" "}
                <span className="num">{data(resultado.ate)}</span> · <b className="num">{resultado.grupos.length}</b> tributação(ões) encontrada(s),{" "}
                <b className="num">{resultado.grupos.filter((g) => g.ja_cadastrada).length}</b> já cadastrada(s)
              </p>
              <p className="adn-ignoradas">
                {estado.recebidas ? <>Ignoradas: <b className="num">{num(estado.recebidas)}</b> notas recebidas de fornecedores. </> : null}A tabela e as
                abas não mudam.
              </p>
              <PropostaAdn resultado={resultado} escolha={escolha} onEscolha={setEscolha} inicial={false} />
              {resultado.clientes_novos > 0 && (
                <label className="adn-check">
                  <input type="checkbox" checked={clientes} onChange={(e) => setClientes(e.target.checked)} />
                  <span>
                    Cadastrar também os <b className="num">{resultado.clientes_novos}</b> clientes novos encontrados nessas notas (os já cadastrados só
                    têm os campos vazios completados).
                  </span>
                </label>
              )}
            </>
          )}
        </Dialogo>
      )}
    </>
  );
}

