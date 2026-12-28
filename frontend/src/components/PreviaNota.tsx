import { useEffect, useState } from "react";
import { api } from "../api";
import { Dialogo, ErroCaixa, Spinner } from "../ui";

/**
 * Prévia da nota: o DANFSe da DPS que seria enviada agora, gerado pelo servidor sem falar com a Sefin (``POST
 * /api/avulsa/previa`` ou ``/api/tributacoes/previa``). O PDF abre num quadro; onde o navegador não mostra PDF
 * (celular), o link abre ou baixa o arquivo.
 */
export function PreviaNota(props: { url: string; corpo: unknown; titulo?: string; explicacao: string; fechar: () => void }) {
  const [pdf, setPdf] = useState<string | null>(null);
  const [erro, setErro] = useState<unknown>(null);

  useEffect(() => {
    let vivo = true;
    let endereco: string | null = null;
    api
      .post<Blob>(props.url, props.corpo)
      .then((b) => {
        if (!vivo) return;
        endereco = URL.createObjectURL(new Blob([b], { type: "application/pdf" }));
        setPdf(endereco);
      })
      .catch((e) => vivo && setErro(e));
    return () => {
      vivo = false;
      if (endereco) URL.revokeObjectURL(endereco);
    };
  }, [props.url, props.corpo]);

  return (
    <Dialogo
      titulo={props.titulo ?? "Prévia da nota"}
      fechar={props.fechar}
      largo
      className="dialogo--previa"
      rodape={
        <>
          {pdf && (
            <a className="btn" href={pdf} download="previa-da-nfse.pdf">
              Baixar o PDF
            </a>
          )}
          <button className="btn btn--primario" onClick={props.fechar} data-autofocus>
            Voltar
          </button>
        </>
      }
    >
      <p className="previa-pdf__faixa">
        <strong>Prévia sem valor fiscal</strong>
        <span>{props.explicacao}</span>
      </p>
      {erro != null ? (
        <ErroCaixa erro={erro} titulo="Não foi possível montar a prévia" />
      ) : pdf && navigator.pdfViewerEnabled !== false ? (
        <iframe className="previa-pdf__quadro" src={`${pdf}#view=FitH&navpanes=0`} title="Prévia do DANFSe da nota" />
      ) : pdf ? (
        // Navegador sem leitor de PDF embutido (celular): abre no leitor do aparelho.
        <p className="previa-pdf__sem-leitor">
          <a className="btn btn--primario" href={pdf} target="_blank" rel="noreferrer">
            Abrir a prévia em PDF
          </a>
        </p>
      ) : (
        <p className="carregando">
          <Spinner /> Montando a nota…
        </p>
      )}
    </Dialogo>
  );
}
