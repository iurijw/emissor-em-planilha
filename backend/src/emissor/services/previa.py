"""Prévia da nota antes de emitir: o DANFSe da DPS que a emissão montaria agora, sem enviar nada à Sefin.

Usa o mesmo caminho da emissão (``entrada_dps`` + ``build_dps``) com o próximo número da DPS, sem reservá-lo. A DPS
não é assinada nem guardada. Nota avulsa: a conferência da tela (``validar_avulsa``) roda antes; tributação: uma nota
de exemplo, com um tomador fictício.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from sqlmodel import Session, select

from emissor.db import Configuracao, Emissao, obter_certificado, obter_cliente, obter_config
from emissor.nfse.dps_builder import DpsBuildError, build_dps
from emissor.nfse.emissao import agora_emissao
from emissor.nfse.models import DadosNota, aplicar_tributacao, exige_comext
from emissor.nfse.previa import N, aviso_previa, montar_nfse_previa
from emissor.nfse.xml_reader import NFSeDoc, NfseXmlError
from emissor.services import arquivos
from emissor.services import tributacao as trib_service
from emissor.services.emissao import (
    LoteError,
    NotaAvulsa,
    _valor,
    entrada_dps,
    linha_avulsa,
    validar_avulsa,
    valor_na_moeda,
)

log = logging.getLogger(__name__)

# Nota de exemplo da tributação: tomador fictício (CNPJ de exemplo, sem endereço) e a descrição abaixo.
TOMADOR_EXEMPLO = ("11222333000181", "TOMADOR DE EXEMPLO")
DESCRICAO_EXEMPLO = "Descrição do serviço (exemplo). Na nota de verdade vai a descrição da linha da tabela."


def _emitente(s: Session) -> object | None:
    """Grupo ``emit`` da NFS-e autorizada mais recente da empresa: nome e endereço como a Sefin põe na nota."""
    q = (
        select(Emissao)
        .where(Emissao.xml_path.is_not(None), Emissao.status.in_(("autorizada", "cancelada", "substituida")))  # type: ignore[union-attr]
        .order_by(Emissao.id.desc())  # type: ignore[union-attr]
        .limit(5)
    )
    for e in s.exec(q):
        p = arquivos.absoluto(e.xml_path)
        if not p or not p.is_file():
            continue
        try:
            emit = NFSeDoc.from_bytes(p.read_bytes()).el("emit")
        except (NfseXmlError, OSError):
            continue
        if emit is not None:
            return emit
    return None


def _nome_prestador(s: Session, cfg: Configuracao) -> str | None:
    cert = obter_certificado(s)
    if cert is not None and cfg.acesso != "procuracao" and cert.titular:
        return cert.titular
    return cfg.nome


def _pdf(s: Session, cfg: Configuracao, inp, aliquota_iss: str | None) -> bytes:
    from emissor.nfse.danfse.render import gerar_previa

    try:
        dps = build_dps(inp)
    except DpsBuildError as exc:
        raise LoteError("Não foi possível montar a nota.", [str(exc)]) from exc
    if dps.tag != f"{N}DPS":  # pragma: no cover - o build_dps sempre devolve a DPS
        raise LoteError("Não foi possível montar a nota.")
    xml, pendencias = montar_nfse_previa(
        dps, emitente=_emitente(s), nome_prestador=_nome_prestador(s, cfg), aliquota_iss=aliquota_iss
    )
    return gerar_previa(xml, aviso_previa(pendencias))


def previa_avulsa(s: Session, n: NotaAvulsa, aliquota_iss: str | None = None) -> bytes:
    """PDF da nota avulsa como ela sairia agora (mesma conferência da emissão; com erro, ``LoteError``)."""
    cfg = obter_config(s)
    fiscal = cfg.config_fiscal()
    if fiscal is None:
        raise LoteError("Conclua a configuração inicial antes de ver a prévia da nota.")
    v = validar_avulsa(s, n, cfg.amb)
    if v.erros:
        raise LoteError("A nota tem erros. Corrija antes de ver a prévia.", v.erros)
    ln = linha_avulsa(n)
    nota = DadosNota.de_dict(n.nota.para_dict())  # cópia: a emissão de verdade parte dos dados como vieram
    cfg_n = aplicar_tributacao(fiscal, n.tributacao)
    if exige_comext(cfg_n, nota.tomador() is not None):
        nota.v_serv_moeda = valor_na_moeda(cfg_n, nota.v_serv_moeda, _valor(n.valor))
    cli = obter_cliente(s, ln.documento) if ln.documento else None
    nome = (ln.nome or "").strip() or (cli.nome if cli else "")
    inp = entrada_dps(
        cfg.amb,
        cfg.serie,
        cfg.proximo_ndps(),
        agora_emissao(),
        fiscal,
        n.tributacao,
        nota,
        cli,
        ln.documento,
        nome,
        Decimal(ln.valor),
        ln.descricao.strip(),
    )
    return _pdf(s, cfg, inp, aliquota_iss)


def previa_tributacao(s: Session, dados: dict, valor: Decimal, aliquota_iss: str | None = None) -> bytes:
    """PDF de uma nota de exemplo com a tributação em edição (ainda não salva): tomador e descrição fictícios."""
    cfg = obter_config(s)
    fiscal = trib_service.config_base(s)
    trib = trib_service.validar_completa(dados, fiscal)
    if valor <= 0:
        raise LoteError("Informe um valor maior que zero para a nota de exemplo.")
    documento, nome = TOMADOR_EXEMPLO
    inp = entrada_dps(
        cfg.amb,
        cfg.serie,
        cfg.proximo_ndps(),
        agora_emissao(),
        fiscal,
        trib,
        DadosNota(),
        None,
        documento,
        nome,
        valor.quantize(Decimal("0.01")),
        DESCRICAO_EXEMPLO,
    )
    cfg_n = aplicar_tributacao(fiscal, trib)
    if exige_comext(cfg_n, False):
        inp.nota.v_serv_moeda = valor_na_moeda(cfg_n, None, valor) or valor
    return _pdf(s, cfg, inp, aliquota_iss)
