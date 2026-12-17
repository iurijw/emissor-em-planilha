"""Validação local contra os XSD oficiais v1.01 (ver ``xsd/*/LEIAME.txt``).

A NT 009 (``xsd/v1_01_nt009``) vale na Produção Restrita desde 20/10/2026 (desde 25/11/2026 no pacote
``xsd/v1_01_nt009_20261124``) e na Produção a partir de 01/12/2026; antes disso vale o leiaute anterior
(``xsd/v1_01``). O leiaute de cada documento sai do seu ``tpAmb`` e da sua data (``leiaute()``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path

from lxml import etree

from emissor.nfse import constants
from emissor.nfse.constants import (
    LEIAUTE_ANTERIOR,
    LEIAUTE_NT009,
    LEIAUTE_NT009_20261124,
    LEIAUTE_V102,
    NS_NFSE,
    Ambiente,
    eh_nt009,
    leiaute,
)

XSD_BASE = Path(__file__).parent / "xsd"
XSD_DIR = XSD_BASE / "v1_01"


@dataclass(frozen=True)
class XsdErro:
    linha: int
    campo: str | None
    mensagem: str

    def __str__(self) -> str:
        return f"{self.campo}: {self.mensagem}" if self.campo else self.mensagem


@cache
def _schema(leiaute: str, nome: str) -> etree.XMLSchema:
    # O pacote oficial da 1.02 (esquemas-xsd-v1.02-20261208) nomeia os arquivos com a versão: DPS_v1.02.xsd etc.
    if leiaute == LEIAUTE_V102:
        nome = nome.replace("_v1.01.", "_v1.02.")
    return etree.XMLSchema(etree.parse(str(XSD_BASE / leiaute / nome)))


def leiaute_do_documento(root: etree._Element) -> str:
    """Pasta do XSD pelo primeiro ``tpAmb`` do documento (sem ``tpAmb``: produção) e pela sua data (``dhEmi`` da DPS
    ou ``dhEvento`` do pedido de evento; sem data: agora). Na NT 009, o pacote sai do próprio documento (indDest em
    infDPS = pacote de 24/11), porque o pacote em uso muda quando a Sefin troca (``usar_pacote``)."""
    try:
        ambiente = Ambiente(root.findtext(f".//{{{NS_NFSE}}}tpAmb"))
    except ValueError:
        ambiente = Ambiente.PRODUCAO
    quando = None
    for campo in ("dhEmi", "dhEvento"):
        texto = root.findtext(f".//{{{NS_NFSE}}}{campo}")
        if texto:
            try:
                quando = datetime.fromisoformat(texto)
            except ValueError:
                continue
            if quando.tzinfo is None:
                quando = None
                continue
            break
    pasta = leiaute(ambiente, quando)
    # Leiaute 1.02 (NT 009, 08/12/2026): sai do atributo versao do documento, da DPS ou do pedido de evento.
    versoes = [root.get("versao")] + [
        el.get("versao") for tag in ("DPS", "pedRegEvento") for el in root.iterfind(f".//{{{NS_NFSE}}}{tag}")
    ]
    if "1.02" in versoes:
        return LEIAUTE_V102
    inf = root if etree.QName(root).localname == "infDPS" else root.find(f".//{{{NS_NFSE}}}infDPS")
    if inf is None:
        return pasta
    inicio = constants.INICIO_NT009_PRODUCAO
    desde_nt009 = ambiente is Ambiente.HOMOLOGACAO or (quando or datetime.now(inicio.tzinfo)) >= inicio
    if not (eh_nt009(pasta) or desde_nt009):
        return pasta
    # O pacote sai do próprio documento: finNFSe em infDPS só existe na NT 009 (a produção pode ter ficado no leiaute
    # anterior depois de 01/12, ``pacotes_alternativos``) e indDest em infDPS só no pacote de 24/11.
    if ambiente is Ambiente.PRODUCAO and inf.find(f"{{{NS_NFSE}}}finNFSe") is None:
        return LEIAUTE_ANTERIOR
    return LEIAUTE_NT009_20261124 if inf.find(f"{{{NS_NFSE}}}indDest") is not None else LEIAUTE_NT009


def _validar(nome: str, doc: etree._Element | bytes, leiaute: str | None) -> list[XsdErro]:
    root = etree.fromstring(doc) if isinstance(doc, bytes) else doc
    schema = _schema(leiaute or leiaute_do_documento(root), nome)
    if schema.validate(root):
        return []
    erros = []
    for e in schema.error_log:
        campo = None
        msg = e.message
        if msg.startswith("Element '"):
            campo = msg.split("'")[1].split("}")[-1]
            msg = msg.split("': ", 1)[-1]
        erros.append(XsdErro(linha=e.line, campo=campo, mensagem=msg))
    return erros


def validar_dps(doc: etree._Element | bytes, leiaute: str | None = None) -> list[XsdErro]:
    return _validar("DPS_v1.01.xsd", doc, leiaute)


def validar_nfse(doc: etree._Element | bytes, leiaute: str | None = None) -> list[XsdErro]:
    return _validar("NFSe_v1.01.xsd", doc, leiaute)


def validar_pedido_evento(doc: etree._Element | bytes, leiaute: str | None = None) -> list[XsdErro]:
    return _validar("pedRegEvento_v1.01.xsd", doc, leiaute)


def validar_evento(doc: etree._Element | bytes, leiaute: str | None = None) -> list[XsdErro]:
    return _validar("evento_v1.01.xsd", doc, leiaute)
