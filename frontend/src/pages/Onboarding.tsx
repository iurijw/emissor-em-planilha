import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api, type AcessoEmpresa, type CertificadoInfo, type Cliente, type Fiscal, type Linha, type Status } from "../api";
import { CamposEmpresa, CamposTributacao } from "../components/FiscalForm";
import { formatarDocumento, moeda } from "../format";
import { ehEnter, ErroCaixa, Logo, SEM_GERENCIADOR_DE_SENHAS, Spinner } from "../ui";
import { nomeEmpresa, SairDaEmpresaNova } from "../components/Empresas";
import { LinkSuporte } from "../components/Suporte";
import { acessoCompleto, acessoSugerido, donoDoCertificado, EscolhaAcesso } from "../components/Procuracao";
import { aCriar, AndamentoAdn, ErroAdn, grupoParaEnvio, PropostaAdn, ResumoAdn, useEscolhaAdn, useLeituraAdn } from "../components/NotasAdn";

const PASSOS = ["Certificado digital", "Notas anteriores", "Dados da empresa", "Tributação padrão", "Ambiente e numeração", "Revisão"];

export function ZonaArquivo(props: {
  aceitar: string;
  multiplo?: boolean;
  titulo: string;
  dica: string;
  onArquivos: (f: File[]) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const [ativo, setAtivo] = useState(false);
  return (
    <div
      className={`soltar ${ativo ? "soltar--ativo" : ""}`}
      role="button"
      tabIndex={0}
      onClick={() => ref.current?.click()}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && ref.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setAtivo(true);
      }}
      onDragLeave={() => setAtivo(false)}
      onDrop={(e) => {
        e.preventDefault();
        setAtivo(false);
        props.onArquivos(Array.from(e.dataTransfer.files));
      }}
    >
      <strong>{props.titulo}</strong>
      <span style={{ color: "var(--grafite)" }}>{props.dica}</span>
      <input
        ref={ref}
        type="file"
        hidden
        accept={props.aceitar}
        multiple={props.multiplo}
        onChange={(e) => {
          props.onArquivos(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </div>
  );
}

export function CartaoCertificado({ info }: { info: CertificadoInfo }) {
  return (
    <dl className="cert-cartao">
      <dt>Titular</dt>
      <dd>{info.titular}</dd>
      <dt>{info.cnpj || !info.cpf ? "CNPJ" : "CPF"}</dt>
      <dd className="num">{info.cnpj ? formatarDocumento(info.cnpj) : info.cpf ? formatarDocumento(info.cpf) : "—"}</dd>
      <dt>Emitido por</dt>
      <dd>{info.emissor}</dd>
      <dt>Válido até</dt>
      <dd>
        {new Date(info.valido_ate).toLocaleDateString("pt-BR")}{" "}
        <span style={{ color: info.dias_para_vencer <= 30 ? "var(--erro)" : "var(--grafite)", fontWeight: 400 }}>
          ({info.dias_para_vencer} dias)
        </span>
      </dd>
    </dl>
  );
}

export function Onboarding({ status }: { status: Status }) {
  const qc = useQueryClient();
  const [passo, setPasso] = useState(0);
  const [cert, setCert] = useState<CertificadoInfo | null>(status.certificado?.erro ? null : status.certificado);
  // De quem é o certificado: da empresa ou de um procurador dela (aí o CNPJ da empresa é outro, digitado aqui).
  const [acesso, setAcesso] = useState<AcessoEmpresa>(
    status.empresa?.acesso === "procuracao" ? "procuracao" : cert ? acessoSugerido(cert, status.empresa?.cnpj) : "certificado",
  );
  const [cnpjEmpresa, setCnpjEmpresa] = useState(status.empresa?.acesso === "procuracao" ? (status.empresa.cnpj ?? "") : "");
  const procuracao = acesso === "procuracao";
  const permitida = status.procuracao_permitida;
  const [arquivoPfx, setArquivoPfx] = useState<File | null>(null);
  const [senha, setSenha] = useState("");
  const [fiscal, setFiscal] = useState<Fiscal | null>(null);
  const [importacao, setImportacao] = useState<{ notas: number; clientes: Cliente[]; linhas: Linha[]; erros: { arquivo: string; erro: string }[] } | null>(null);
  const [usarLinhas, setUsarLinhas] = useState(true);
  const [xmls, setXmls] = useState<File[]>([]);
  const [ambiente, setAmbiente] = useState<"1" | "2">("2");
  const [serie, setSerie] = useState("1");
  const [proximo, setProximo] = useState("1");
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);
  // Passo "Notas anteriores": de onde vêm os padrões (Ambiente Nacional, XMLs ou à mão).
  const [fonte, setFonte] = useState<"adn" | "xml" | "mao">("adn");
  const { leitura: leituraAdn, iniciar: iniciarAdn, parar: pararAdn } = useLeituraAdn(passo === 1 && fonte === "adn");
  const resultadoAdn = leituraAdn?.resultado ?? null;
  const [escolhaAdn, setEscolhaAdn] = useEscolhaAdn(resultadoAdn);
  const [clientesAdn, setClientesAdn] = useState(true);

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

  const enviarCertificado = () =>
    executar(async () => {
      if (!arquivoPfx) throw new Error("Escolha o arquivo do certificado (.pfx ou .p12).");
      const fd = new FormData();
      fd.append("arquivo", arquivoPfx);
      fd.append("senha", senha);
      const novo = await api.post<CertificadoInfo>("/api/certificado", fd);
      setCert(novo);
      setAcesso(acessoSugerido(novo, status.empresa?.cnpj));
      setSenha("");
    });

  // Acumula os arquivos escolhidos (em uma ou várias vezes) e reenvia o conjunto todo,
  // para os padrões virem da nota mais recente entre todas.
  const importarXmls = (novos: File[]) =>
    executar(async () => {
      const porNome = new Map([...xmls, ...novos].map((f) => [f.name, f]));
      const files = [...porNome.values()];
      setXmls(files);
      const fd = new FormData();
      files.forEach((f) => fd.append("arquivos", f));
      const r = await api.post<{ fiscal: Fiscal; clientes: Cliente[]; linhas_sugeridas: Linha[]; erros: { arquivo: string; erro: string }[]; notas_lidas: number }>(
        "/api/onboarding/xmls",
        fd,
      );
      setImportacao({ notas: r.notas_lidas, clientes: r.clientes, linhas: r.linhas_sugeridas, erros: r.erros });
      setFiscal({ ...r.fiscal, cnpj: r.fiscal.cnpj || (procuracao ? cnpjEmpresa : "") });
    });

  // Cria as tributações marcadas e cadastra os clientes; a padrão segue para os próximos passos.
  const aplicarAdn = () =>
    executar(async () => {
      if (!resultadoAdn || !escolhaAdn) return;
      const r = await api.post<{ fiscal: Fiscal; clientes: Cliente[]; linhas_sugeridas: Linha[]; notas_lidas: number; tributacoes_criadas: number }>(
        "/api/importacao-adn/aplicar",
        { grupos: grupoParaEnvio(resultadoAdn, escolhaAdn, true), padrao: escolhaAdn.padrao, clientes: clientesAdn, linhas: usarLinhas },
      );
      setImportacao({ notas: r.notas_lidas, clientes: r.clientes, linhas: r.linhas_sugeridas, erros: [] });
      setFiscal({ ...r.fiscal, cnpj: procuracao ? cnpjEmpresa : r.fiscal.cnpj });
      setPasso(2);
    });

  const irParaPadroes = () =>
    executar(async () => {
      if (!fiscal) {
        const r = await api.get<{ fiscal: Fiscal }>("/api/onboarding/padroes");
        setFiscal({ ...r.fiscal, cnpj: procuracao ? cnpjEmpresa : r.fiscal.cnpj || cert?.cnpj || "" });
      }
      setPasso(2);
    });

  const concluir = () =>
    executar(async () => {
      await api.post("/api/onboarding/concluir", {
        fiscal,
        acesso,
        ambiente,
        serie: Number(serie),
        [ambiente === "1" ? "proximo_ndps_producao" : "proximo_ndps_homologacao"]: Number(proximo),
        linhas: usarLinhas && importacao ? importacao.linhas : [],
      });
      await qc.invalidateQueries();
    });

  const validarPadroes = () =>
    executar(async () => {
      // Valida no servidor sem concluir: reaproveita PUT /api/config.
      await api.put("/api/config", { fiscal });
      setPasso(4);
    });

  return (
    <div className="onb">
      <aside className="onb__lado">
        <div className="marca">
          <Logo />
          <span>Emissor em Planilha</span>
        </div>
        <ol className="onb__passos">
          {PASSOS.map((p, i) => (
            <li key={p} data-estado={i === passo ? "atual" : i < passo ? "feito" : "futuro"}>
              <span className="n">{i < passo ? "✓" : i + 1}</span>
              {p}
            </li>
          ))}
        </ol>
        <LinkSuporte texto="Dúvidas? Fale com o suporte" status={status} />
        <p className="onb__rodape">
          NFS-e Padrão Nacional · os dados ficam salvos neste servidor. O certificado é guardado criptografado.
        </p>
      </aside>

      <section className="onb__conteudo">
        {status.varias_empresas && status.empresa && <SairDaEmpresaNova empresaId={status.empresa.id} nome={nomeEmpresa(status)} />}
        {passo === 0 && (
          <>
            <h1 className="titulo">{procuracao ? "Certificado do procurador" : "Certificado digital da empresa"}</h1>
            <p className="subtitulo">
              {cert && procuracao
                ? "As notas da empresa saem assinadas com o certificado de quem tem a procuração eletrônica dela. O CNPJ do certificado é diferente do da empresa, e isso está certo."
                : permitida
                  ? "O certificado A1 (arquivo .pfx ou .p12) assina cada nota e autentica o sistema na Sefin Nacional. Pode ser o da própria empresa ou o de um procurador dela, como o escritório de contabilidade. Ele fica guardado neste servidor; você não precisará enviá-lo de novo."
                  : "O certificado A1 (arquivo .pfx ou .p12) assina cada nota e autentica o sistema na Sefin Nacional. Ele fica guardado neste servidor; você não precisará enviá-lo de novo."}
            </p>
            <div style={{ marginTop: 24, display: "flex", flexDirection: "column", gap: 16 }}>
              {cert ? (
                <div className="folha">
                  <h3 className="secao-titulo">Certificado carregado</h3>
                  <CartaoCertificado info={cert} />
                  {cert.aviso && !procuracao && <div className="aviso" style={{ marginTop: 12 }}>{cert.aviso}</div>}
                  <button className="btn btn--pequeno" style={{ marginTop: 14 }} onClick={() => setCert(null)}>
                    Trocar certificado
                  </button>
                </div>
              ) : null}
              {cert ? (
                <EscolhaAcesso
                  cert={cert}
                  acesso={acesso}
                  onAcesso={setAcesso}
                  cnpjEmpresa={cnpjEmpresa}
                  onCnpjEmpresa={setCnpjEmpresa}
                  permitida={permitida}
                />
              ) : (
                <>
                  <ZonaArquivo
                    aceitar=".pfx,.p12"
                    titulo={arquivoPfx ? arquivoPfx.name : "Escolha ou arraste o arquivo do certificado"}
                    dica={arquivoPfx ? "Clique para trocar o arquivo" : "Arquivo .pfx ou .p12 (certificado A1)"}
                    onArquivos={(f) => setArquivoPfx(f[0] ?? null)}
                  />
                  <label className="campo" style={{ maxWidth: 360 }}>
                    <span>Senha do certificado</span>
                    <input
                      type="password"
                      id="onboarding-senha-certificado"
                      name="senha-certificado"
                      value={senha}
                      {...SEM_GERENCIADOR_DE_SENHAS}
                      onChange={(e) => setSenha(e.target.value)}
                      onKeyDown={(e) => ehEnter(e) && enviarCertificado()}
                    />
                  </label>
                </>
              )}
              <ErroCaixa erro={erro} />
            </div>
            <div className="onb__acoes">
              {!cert ? (
                <button className="btn btn--primario btn--grande" disabled={ocupado || !arquivoPfx || !senha} onClick={enviarCertificado}>
                  {ocupado && <Spinner />} Validar certificado
                </button>
              ) : (
                <button
                  className="btn btn--primario btn--grande"
                  disabled={!acessoCompleto(cert, acesso, cnpjEmpresa, permitida)}
                  onClick={() => {
                    // O CNPJ digitado vale para os dados da empresa (os XMLs da empresa trazem o mesmo).
                    if (fiscal && procuracao) setFiscal({ ...fiscal, cnpj: cnpjEmpresa });
                    setPasso(1);
                  }}
                >
                  Continuar
                </button>
              )}
            </div>
          </>
        )}

        {passo === 1 && (
          <>
            <h1 className="titulo">Notas já emitidas</h1>
            <p className="subtitulo">
              Das notas que {procuracao ? `a empresa ${formatarDocumento(cnpjEmpresa)}` : "a empresa"} já emitiu saem os dados da empresa, as
              tributações (código do serviço, ISS, retenções) e o cadastro dos clientes com endereço. Escolha de onde buscar.
            </p>
            <div style={{ marginTop: 24, display: "flex", flexDirection: "column", gap: 16 }}>
              {!(fonte === "adn" && (leituraAdn?.estado.em_andamento || resultadoAdn)) && (
                <fieldset className="acesso-escolha">
                  <legend>Como você quer começar?</legend>
                  <div className="adn-ops">
                    <label className="acesso-op">
                      <input type="radio" name="fonte" checked={fonte === "adn"} onChange={() => setFonte("adn")} />
                      <strong>Buscar no Ambiente Nacional</strong>
                      <span>O sistema lê, com o certificado, as notas que a empresa já emitiu na NFS-e Nacional. Só leitura: nada é emitido nem alterado.</span>
                      <em className="selo-padrao">recomendado</em>
                    </label>
                    <label className="acesso-op">
                      <input type="radio" name="fonte" checked={fonte === "xml"} onChange={() => setFonte("xml")} />
                      <strong>Enviar os XMLs</strong>
                      <span>Escolha ou arraste os arquivos XML de notas já emitidas, baixados do portal ou de outro sistema.</span>
                    </label>
                    <label className="acesso-op">
                      <input type="radio" name="fonte" checked={fonte === "mao"} onChange={() => setFonte("mao")} />
                      <strong>Preencher à mão</strong>
                      <span>Para quem ainda não emitiu nenhuma nota ou prefere digitar tudo.</span>
                    </label>
                  </div>
                </fieldset>
              )}
              {fonte === "adn" && !leituraAdn?.estado.em_andamento && !resultadoAdn && (
                <div className="folha">
                  <p className="adn-nota">
                    Vamos ler as notas da empresa <b className="num">{formatarDocumento(procuracao ? cnpjEmpresa : cert?.cnpj ?? "")}</b> no Ambiente
                    Nacional de <b>produção</b> (é onde estão as notas de verdade), mesmo que você vá começar em homologação. Leva de alguns
                    segundos a poucos minutos, conforme a quantidade de notas.
                  </p>
                  <p className="adn-nota" style={{ marginTop: 8 }}>
                    As notas que a empresa <b>recebeu</b> de fornecedores também aparecem lá; elas são ignoradas e não ficam guardadas.
                  </p>
                </div>
              )}
              {fonte === "adn" && leituraAdn?.estado.em_andamento && <AndamentoAdn estado={leituraAdn.estado} parar={() => executar(pararAdn)} />}
              {fonte === "adn" && leituraAdn && !leituraAdn.estado.em_andamento && <ErroAdn estado={leituraAdn.estado} />}
              {fonte === "adn" && leituraAdn && resultadoAdn && escolhaAdn && !leituraAdn.estado.em_andamento && (
                <>
                  <ResumoAdn estado={leituraAdn.estado} resultado={resultadoAdn} />
                  <div className="folha">
                    <h3 className="secao-titulo">Tributações encontradas</h3>
                    <p className="adn-nota">
                      Duas notas ficam na mesma tributação quando o serviço, o ISS, as retenções e o IBS/CBS são iguais. A alíquota e o percentual
                      aproximado dos tributos vêm da nota mais recente. A padrão é a mais usada nos últimos 3 meses.
                    </p>
                    <PropostaAdn resultado={resultadoAdn} escolha={escolhaAdn} onEscolha={setEscolhaAdn} inicial />
                  </div>
                  <div className="folha">
                    <h3 className="secao-titulo">Clientes e tabela</h3>
                    <label className="adn-check">
                      <input type="checkbox" checked={clientesAdn} onChange={(e) => setClientesAdn(e.target.checked)} />
                      <span>
                        Cadastrar os <b className="num">{resultadoAdn.clientes}</b> clientes com o endereço da nota mais recente de cada um.
                      </span>
                    </label>
                    {resultadoAdn.linhas > 0 && (
                      <label className="adn-check">
                        <input type="checkbox" checked={usarLinhas} onChange={(e) => setUsarLinhas(e.target.checked)} />
                        <span>
                          Montar a tabela de emissão com as <b className="num">{resultadoAdn.linhas}</b> linhas dos clientes que tiveram nota nos últimos 3
                          meses, usando o valor e a descrição da última nota de cada um (uma aba por tributação).
                        </span>
                      </label>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <button className="btn btn--pequeno" disabled={ocupado} onClick={() => executar(() => iniciarAdn("completa", procuracao ? cnpjEmpresa : undefined))}>
                      Buscar de novo
                    </button>
                    <button className="btn btn--pequeno btn--fantasma" onClick={() => setFonte("xml")}>
                      Enviar os XMLs em vez disso
                    </button>
                  </div>
                </>
              )}
              {fonte === "xml" && (
                <>
                  <ZonaArquivo aceitar=".xml" multiplo titulo="Escolha ou arraste os XMLs" dica="Pode selecionar vários de uma vez" onArquivos={importarXmls} />
                  {ocupado && (
                    <p className="carregando">
                      <Spinner /> Lendo as notas…
                    </p>
                  )}
                  {importacao && (
                    <div className="folha">
                      <p style={{ margin: 0 }}>
                        <b className="num">{importacao.notas}</b> nota(s) lida(s) · <b className="num">{importacao.clientes.length}</b>{" "}
                        cliente(s) cadastrado(s).
                      </p>
                      {importacao.erros.length > 0 && (
                        <div className="aviso" style={{ marginTop: 12 }}>
                          <div>
                            <strong>Arquivos ignorados</strong>
                            <ul>
                              {importacao.erros.map((e) => (
                                <li key={e.arquivo}>
                                  {e.arquivo}: {e.erro}
                                </li>
                              ))}
                            </ul>
                          </div>
                        </div>
                      )}
                      {importacao.linhas.length > 0 && (
                        <label style={{ display: "flex", gap: 8, alignItems: "flex-start", marginTop: 14 }}>
                          <input type="checkbox" checked={usarLinhas} onChange={(e) => setUsarLinhas(e.target.checked)} />
                          <span>
                            Montar a tabela de emissão com estes {importacao.linhas.length} clientes, usando o valor e a descrição
                            da última nota de cada um
                            {importacao.linhas.some((l) => l.locacao) ? " (e o imóvel de cada aluguel)" : ""}.
                          </span>
                        </label>
                      )}
                    </div>
                  )}
                </>
              )}
              <ErroCaixa erro={erro} />
            </div>
            <div className="onb__acoes">
              <button className="btn btn--grande" onClick={() => setPasso(0)}>
                Voltar
              </button>
              {fonte === "adn" && !resultadoAdn && (
                <button
                  className="btn btn--primario btn--grande"
                  disabled={ocupado || Boolean(leituraAdn?.estado.em_andamento)}
                  onClick={() => executar(() => iniciarAdn("completa", procuracao ? cnpjEmpresa : undefined))}
                >
                  {ocupado && <Spinner />} {leituraAdn?.estado.erro ? "Tentar de novo" : "Buscar minhas notas"}
                </button>
              )}
              {fonte === "adn" && resultadoAdn && escolhaAdn && !leituraAdn?.estado.em_andamento && (
                <button className="btn btn--primario btn--grande" disabled={ocupado} onClick={aplicarAdn}>
                  {ocupado && <Spinner />}{" "}
                  {(() => {
                    const n = aCriar(resultadoAdn, escolhaAdn, true).length;
                    return n ? `Criar ${n + 1} tributações e continuar` : "Usar esta tributação e continuar";
                  })()}
                </button>
              )}
              {fonte !== "adn" && (
                <button className="btn btn--primario btn--grande" disabled={ocupado} onClick={irParaPadroes}>
                  {importacao ? "Continuar" : fonte === "mao" ? "Continuar" : "Pular e preencher à mão"}
                </button>
              )}
            </div>
          </>
        )}

        {passo === 2 && fiscal && (
          <>
            <h1 className="titulo">Dados da empresa</h1>
            <p className="subtitulo">
              Vão em toda nota como prestador do serviço. {importacao ? (fonte === "adn" ? "Vieram das notas do Ambiente Nacional; confira." : "Vieram da nota mais recente enviada; confira.") : ""}
            </p>
            <div className="folha" style={{ marginTop: 24 }}>
              <CamposEmpresa valor={fiscal} onChange={setFiscal} />
            </div>
            <div className="onb__acoes">
              <button className="btn btn--grande" onClick={() => setPasso(1)}>
                Voltar
              </button>
              <button
                className="btn btn--primario btn--grande"
                disabled={!fiscal.cnpj || !fiscal.c_mun_emissor}
                onClick={() => {
                  // Quase sempre o serviço é prestado no município da empresa.
                  setFiscal({ ...fiscal, c_loc_prestacao: fiscal.c_loc_prestacao || fiscal.c_mun_emissor });
                  setPasso(3);
                }}
              >
                Continuar
              </button>
            </div>
          </>
        )}

        {passo === 3 && fiscal && (
          <>
            <h1 className="titulo">Tributação padrão</h1>
            <p className="subtitulo">
              Serviço e tributos das notas. {importacao ? (fonte === "adn" ? "Vieram das notas do Ambiente Nacional; confira." : "Vieram da nota mais recente enviada; confira.") : ""} Tomador, valor
              e descrição vêm de cada linha da tabela. Depois, em Configurações, dá para criar outras tributações para
              clientes com tributação diferente.
            </p>
            <div className="folha" style={{ marginTop: 24 }}>
              <div style={{ display: "flex", flexDirection: "column", gap: 26 }}>
                <CamposTributacao
                  valor={fiscal}
                  onChange={(t) => setFiscal({ ...fiscal, ...t })}
                  regime={fiscal}
                  municipioPrestador={fiscal.c_mun_emissor}
                />
              </div>
            </div>
            <div style={{ marginTop: 16 }}>
              <ErroCaixa erro={erro} />
            </div>
            <div className="onb__acoes">
              <button className="btn btn--grande" onClick={() => setPasso(2)}>
                Voltar
              </button>
              <button className="btn btn--primario btn--grande" disabled={ocupado} onClick={validarPadroes}>
                {ocupado && <Spinner />} Continuar
              </button>
            </div>
          </>
        )}

        {passo === 4 && (
          <>
            <h1 className="titulo">Ambiente e numeração</h1>
            <p className="subtitulo">
              Comece em homologação para testar sem validade jurídica. A troca para produção fica em Configurações.
            </p>
            <div className="amb-escolha" style={{ marginTop: 24 }}>
              <button type="button" className="amb-op" aria-pressed={ambiente === "2"} onClick={() => setAmbiente("2")}>
                <strong>Homologação</strong>
                <span>Produção restrita da Sefin. As notas não têm validade jurídica.</span>
              </button>
              <button type="button" className="amb-op amb-op--prod" aria-pressed={ambiente === "1"} onClick={() => setAmbiente("1")}>
                <strong>Produção</strong>
                <span>Notas reais, com validade jurídica.</span>
              </button>
            </div>
            <div className="grade-form" style={{ marginTop: 24, maxWidth: 520 }}>
              <label className="campo">
                <span>Série da DPS</span>
                <input className="num" value={serie} onChange={(e) => setSerie(e.target.value.replace(/\D/g, ""))} />
                <small>1 a 49999. A série 70000 das notas atuais é exclusiva do emissor do site.</small>
              </label>
              <label className="campo">
                <span>Próximo número de DPS</span>
                <input className="num" value={proximo} onChange={(e) => setProximo(e.target.value.replace(/\D/g, ""))} />
                <small>Comece em 1 se esta série nunca foi usada.</small>
              </label>
            </div>
            <ErroCaixa erro={erro} />
            <div className="onb__acoes">
              <button className="btn btn--grande" onClick={() => setPasso(3)}>
                Voltar
              </button>
              <button
                className="btn btn--primario btn--grande"
                disabled={!serie || Number(serie) < 1 || Number(serie) > 49999 || !proximo || Number(proximo) < 1}
                onClick={() => setPasso(5)}
              >
                Continuar
              </button>
            </div>
          </>
        )}

        {passo === 5 && fiscal && (
          <>
            <h1 className="titulo">Tudo pronto para emitir</h1>
            <p className="subtitulo">Revise e conclua. Tudo pode ser alterado depois em Configurações.</p>
            <div className="folha" style={{ marginTop: 24 }}>
              <dl className="dl">
                <dt>Certificado</dt>
                <dd>
                  {cert?.titular} <span className="num">{cert && donoDoCertificado(cert)}</span>
                </dd>
                <dt>Acesso</dt>
                <dd>{procuracao ? "Por procuração: a empresa emite com o certificado do procurador" : "Certificado da própria empresa"}</dd>
                <dt>Prestador</dt>
                <dd className="num">{formatarDocumento(fiscal.cnpj)}</dd>
                <dt>Tributação padrão</dt>
                <dd>
                  <span className="num">{fiscal.c_trib_nac}</span> · NBS <span className="num">{fiscal.c_nbs ?? "—"}</span>
                </dd>
                <dt>Ambiente</dt>
                <dd>{ambiente === "1" ? "Produção" : "Homologação"}</dd>
                <dt>Numeração</dt>
                <dd>
                  Série <span className="num">{serie}</span>, próxima DPS nº <span className="num">{proximo}</span>
                </dd>
                <dt>Tabela</dt>
                <dd>
                  {usarLinhas && importacao?.linhas.length
                    ? `${importacao.linhas.length} linhas · total ${moeda(importacao.linhas.reduce((a, l) => a + Number(l.valor || 0), 0))}`
                    : "Vazia"}
                </dd>
              </dl>
            </div>
            <div style={{ marginTop: 16 }}>
              <ErroCaixa erro={erro} titulo="Não foi possível concluir" />
            </div>
            <div className="onb__acoes">
              <button className="btn btn--grande" onClick={() => setPasso(4)}>
                Voltar
              </button>
              <button className="btn btn--primario btn--grande" disabled={ocupado} onClick={concluir}>
                {ocupado && <Spinner />} Concluir configuração
              </button>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
