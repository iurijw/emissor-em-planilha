import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api, type TipoBem } from "../api";
import { EditarBem, enderecoDoBem, resumoBem, ROTULO_TIPO } from "../components/Bens";
import { formatarNcm } from "../components/BensMoveis";
import { useBens } from "../components/EscolherBem";
import { normalizarBusca } from "../components/EditorNomeCliente";
import { cep } from "../format";
import { Dialogo, ErroCaixa, useToast } from "../ui";
import { ZonaArquivo } from "./Onboarding";

/** Imóveis e equipamentos que a empresa aluga: a planilha usa o nome e a nota leva os dados daqui. */
export function Bens() {
  const lista = useBens();
  const [q, setQ] = useState("");
  const [tipo, setTipo] = useState<"" | TipoBem>("");
  const [editando, setEditando] = useState<Parameters<typeof EditarBem>[0]["inicial"] | null>(null);
  const [importando, setImportando] = useState(false);
  const bens = lista.data ?? [];
  const itens = useMemo(() => {
    const palavras = normalizarBusca(q).split(" ");
    const digitos = q.replace(/\D/g, "");
    const achados = bens.filter((b) => {
      if (tipo && b.tipo !== tipo) return false;
      const tudo = normalizarBusca([b.nome, resumoBem(b), b.dados.bairro, b.dados.insc_imob_fisc, b.dados.c_cib].join(" "));
      return palavras.every((p) => tudo.includes(p)) || (digitos.length >= 4 && `${b.dados.ncm ?? ""} ${b.dados.cep ?? ""}`.includes(digitos));
    });
    // "Chalé 2" antes de "Chalé 10".
    return achados.sort((a, b) => Number(a.tipo !== "imovel") - Number(b.tipo !== "imovel") || a.nome.localeCompare(b.nome, "pt-BR", { numeric: true }));
  }, [bens, q, tipo]);

  return (
    <div className="pagina">
      <div className="cabecalho-pagina">
        <div>
          <h1 className="titulo">Bens</h1>
          <p className="subtitulo">
            Imóveis e equipamentos que você aluga. Na planilha, basta o nome do bem: o endereço ou o NCM vai daqui para a nota.
          </p>
        </div>
        <div className="cabecalho-pagina__acoes">
          <button className="btn" onClick={() => setImportando(true)}>
            Importar planilha
          </button>
          <button className="btn btn--primario" onClick={() => setEditando({ tipo: tipo || "imovel" })}>
            Cadastrar bem
          </button>
        </div>
      </div>
      <div className="filtros">
        <label className="campo" style={{ flex: 1, maxWidth: 420 }}>
          <span>Buscar</span>
          <input type="search" placeholder="Nome, endereço ou NCM" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label className="campo" style={{ width: 180 }}>
          <span>Tipo</span>
          <select value={tipo} onChange={(e) => setTipo(e.target.value as "" | TipoBem)}>
            <option value="">Todos</option>
            <option value="imovel">Imóveis</option>
            <option value="equipamento">Equipamentos</option>
          </select>
        </label>
        {itens.length > 0 && (
          <span className="filtros__total">
            {itens.length.toLocaleString("pt-BR")} {itens.length === 1 ? "bem" : "bens"}
          </span>
        )}
      </div>
      <ErroCaixa erro={lista.error} titulo="Não foi possível carregar os bens" />
      <div className="tabela-caixa">
        <table className="tabela">
          <thead>
            <tr>
              <th>Nome na planilha</th>
              <th>Tipo</th>
              <th>O que vai na nota</th>
              <th>Identificação</th>
              <th>Na planilha</th>
            </tr>
          </thead>
          <tbody>
            {lista.isSuccess && itens.length === 0 && (
              <tr>
                <td colSpan={5}>
                  <div className="vazio">
                    <strong>{bens.length ? "Nenhum bem encontrado" : "Nenhum bem cadastrado"}</strong>
                    {bens.length
                      ? "Confira a busca e o tipo escolhido."
                      : "Cadastre o imóvel ou o equipamento uma vez e use só o nome dele nas próximas notas."}
                  </div>
                </td>
              </tr>
            )}
            {itens.map((b) => (
              <tr key={b.id} className="clicavel" onClick={() => setEditando(b)}>
                <td>
                  <button type="button" className="btn-texto" style={{ color: "inherit", fontWeight: 550, textAlign: "left" }} onClick={(e) => { e.stopPropagation(); setEditando(b); }}>
                    {b.nome}
                  </button>
                </td>
                <td>{ROTULO_TIPO[b.tipo]}</td>
                <td>
                  {b.tipo === "equipamento" ? (
                    b.dados.bem || b.descricao_ncm
                  ) : b.dados.c_cib ? (
                    <>
                      CIB <span className="num">{b.dados.c_cib}</span>
                      <div className="texto-sec">{[enderecoDoBem(b.dados), b.municipio].filter(Boolean).join(", ")}</div>
                    </>
                  ) : (
                    <>
                      {enderecoDoBem(b.dados)}
                      <div className="texto-sec">{[b.dados.bairro, b.municipio, cep(b.dados.cep)].filter(Boolean).join(", ")}</div>
                    </>
                  )}
                </td>
                <td>
                  {b.tipo === "equipamento" ? (
                    <>
                      NCM <span className="num">{formatarNcm(b.dados.ncm ?? "")}</span>
                    </>
                  ) : (
                    <>
                      {b.dados.insc_imob_fisc ? (
                        <>
                          Inscrição <span className="num">{b.dados.insc_imob_fisc}</span>
                        </>
                      ) : (
                        <span className="texto-sec">Sem inscrição imobiliária</span>
                      )}
                      {b.dados.p_copropriedade && <div className="texto-sec">Sua parte: {b.dados.p_copropriedade.replace(".", ",").replace("%", "")}%</div>}
                    </>
                  )}
                </td>
                <td className="texto-sec">{b.linhas ? `${b.linhas} ${b.linhas === 1 ? "linha" : "linhas"}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editando && <EditarBem inicial={editando} fechar={() => setEditando(null)} />}
      {importando && <ImportarBens fechar={() => setImportando(false)} />}
    </div>
  );
}

// Títulos iguais aos de emissor/services/bens.py (COLUNAS).
const MODELO: string[][] = [
  ["Nome na planilha", "Tipo", "CEP", "Endereço", "Número", "Complemento", "Bairro", "Município", "Sua parte (%)", "Inscrição imobiliária", "CIB", "NCM", "Descrição na nota"],
  ["Chalé 1", "Imóvel", "88010-400", "Rua das Flores", "120", "Chalé 1", "Centro", "Florianópolis / SC", "", "", "", "", ""],
  ["Betoneira 400 L", "Equipamento", "", "", "", "", "", "", "", "", "", "8474.31.00", "Betoneira elétrica, 400 litros"],
];

function baixarModeloBens() {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + MODELO.map((l) => l.join(";")).join("\r\n")], { type: "text/csv;charset=utf-8" }));
  a.download = "modelo-bens.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function ImportarBens({ fechar }: { fechar: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);
  const [avisos, setAvisos] = useState<string[]>([]);
  async function enviar(files: File[]) {
    if (!files[0] || ocupado) return;
    setErro(null);
    setAvisos([]);
    setOcupado(true);
    try {
      const fd = new FormData();
      fd.append("arquivo", files[0]);
      const r = await api.post<{ criados: number; alterados: number; avisos: string[] }>("/api/bens/importar", fd);
      qc.invalidateQueries({ queryKey: ["bens"] });
      toast(`${r.criados} ${r.criados === 1 ? "bem cadastrado" : "bens cadastrados"} e ${r.alterados} ${r.alterados === 1 ? "atualizado" : "atualizados"}.`);
      if (r.avisos.length) setAvisos(r.avisos);
      else fechar();
    } catch (e) {
      setErro(e);
    } finally {
      setOcupado(false);
    }
  }
  return (
    <Dialogo titulo="Importar bens" fechar={fechar}>
      <p className="importar__intro">
        Excel (.xlsx) ou CSV com um bem por linha e os títulos na primeira linha. Para imóvel, o nome, o CEP e o endereço; para
        equipamento, o nome e o NCM. Um nome que já existe é atualizado.{" "}
        <button type="button" className="btn-texto" onClick={baixarModeloBens}>
          Baixar modelo
        </button>
      </p>
      <ZonaArquivo
        aceitar=".xlsx,.xlsm,.csv,.txt"
        titulo={ocupado ? "Importando…" : "Escolha ou arraste a planilha"}
        dica="Os bens que não estão na planilha continuam no cadastro"
        onArquivos={enviar}
      />
      <div style={{ marginTop: 12 }}>
        <ErroCaixa erro={erro} titulo="Não foi possível importar" />
        {avisos.length > 0 && (
          <div className="aviso" role="alert">
            <div>
              <strong>{avisos.length === 1 ? "Uma linha ficou" : `${avisos.length} linhas ficaram`} de fora</strong>
              <ul className="importar-avisos">
                {avisos.slice(0, 20).map((a) => (
                  <li key={a}>{a}</li>
                ))}
                {avisos.length > 20 && <li>E mais {avisos.length - 20}.</li>}
              </ul>
            </div>
          </div>
        )}
      </div>
    </Dialogo>
  );
}
