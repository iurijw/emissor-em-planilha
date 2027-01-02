"""Cliente REST da Sefin Nacional e do ADN (mTLS com certificado A1).

- Sefin Nacional: emissão (``/nfse``), consulta por DPS/chave e registro/consulta de eventos.
- ADN (Ambiente de Dados Nacional, ``/contribuintes``): distribuição de documentos por NSU e
  eventos de uma NFS-e — é por ele que chegam cancelamentos feitos fora do sistema (portal).
- ADN ``/parametrizacao``: o que o município cadastrou no Sistema Nacional (alíquota de cada serviço).

Toda chamada é registrada:
- no log JSON (``emissor.nfse.client``) com método, URL, status, tempo e corpo de resposta;
- em arquivos ``data/logs/sefin/<emissao_id|avulso>/<hora>_<op>_{req,resp}.*`` com o XML
  enviado e a resposta completa (XML da NFS-e já decodificado).
"""

from __future__ import annotations

import base64
import gzip
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx
from lxml import etree

from emissor import config
from emissor.logging_setup import get_context
from emissor.nfse.certificate import Certificado
from emissor.nfse.codes import formatar_c_trib_nac
from emissor.nfse.constants import Ambiente
from emissor.nfse.errors import MensagemSefin, SefinError, TipoErro, extrair_alertas, extrair_mensagens

log = logging.getLogger(__name__)


def gzip_b64(data: bytes) -> str:
    return base64.b64encode(gzip.compress(data)).decode("ascii")


def versao_do_xml(xml: bytes | None) -> str | None:
    """Atributo ``versao`` do elemento raiz (DPS ou pedido de evento); None se o XML não puder ser lido."""
    if not xml:
        return None
    try:
        return etree.fromstring(xml).get("versao")
    except etree.XMLSyntaxError:
        return None


def ungzip_b64(data: str) -> bytes:
    return gzip.decompress(base64.b64decode(data))


@dataclass
class RespostaEmissao:
    chave_acesso: str
    nfse_xml: bytes
    id_dps: str | None
    alertas: list[MensagemSefin] = field(default_factory=list)
    data_processamento: str | None = None
    bruto: dict[str, Any] = field(default_factory=dict)


@dataclass
class RespostaEvento:
    evento_xml: bytes
    data_processamento: str | None = None


@dataclass
class DocumentoDistribuido:
    """Item de ``LoteDFe`` do ADN (NFS-e, evento...)."""

    nsu: int | None
    chave_acesso: str | None
    tipo_documento: str  # NFSE | EVENTO | DPS | PEDIDO_REGISTRO_EVENTO | CNC | NENHUM
    tipo_evento: str | None  # CANCELAMENTO, CANCELAMENTO_POR_SUBSTITUICAO...
    xml: bytes | None
    data_geracao: str | None = None


@dataclass
class LoteDistribuicao:
    status: str  # DOCUMENTOS_LOCALIZADOS | NENHUM_DOCUMENTO_LOCALIZADO | REJEICAO
    documentos: list[DocumentoDistribuido] = field(default_factory=list)
    alertas: list[MensagemSefin] = field(default_factory=list)


@dataclass
class AliquotaMunicipal:
    """Parametrização do município para um serviço. ``encontrado`` None = sem resposta conclusiva."""

    encontrado: bool | None
    aliquota: str | None = None
    mensagem: str | None = None


# Consulta de apoio (não emite nada): quem chama segue sem ela se demorar.
_TIMEOUT_CONSULTA = httpx.Timeout(8.0, connect=4.0)


class SefinClient:
    def __init__(
        self,
        ambiente: Ambiente,
        certificado: Certificado,
        *,
        timeout_conexao: float = 15.0,
        timeout_leitura: float = 90.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.ambiente = ambiente
        self.certificado = certificado
        kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(timeout_leitura, connect=timeout_conexao),
            "headers": {"Accept": "application/json", "User-Agent": config.VER_APLIC},
        }
        if transport is not None:
            kwargs["transport"] = transport
        else:
            kwargs["verify"] = certificado.ssl_context()
        self._http = httpx.Client(**kwargs)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> SefinClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _sefin(self, versao: str | None = None) -> str:
        """Endpoint da Sefin para a ``versao`` do leiaute (na produção a 1.02 vai por ``/v2``)."""
        return self.ambiente.sefin_url_da_versao(versao)

    # --- operações ------------------------------------------------------------
    def emitir(self, dps_assinada: bytes) -> RespostaEmissao:
        """``POST /nfse`` — envia a DPS assinada e recebe a NFS-e gerada (no endpoint da versão da DPS)."""
        url = f"{self._sefin(versao_do_xml(dps_assinada))}/nfse"
        corpo = {"dpsXmlGZipB64": gzip_b64(dps_assinada)}
        self._arquivo("emitir", "req", "xml", dps_assinada)
        resp = self._request("POST", url, "emitir", json=corpo, ambigua_em_timeout=True)
        dados = self._json(resp, "emitir")
        if resp.status_code not in (200, 201) or not _get(dados, "chaveAcesso"):
            raise self._erro_http(resp, dados, "A Sefin recusou a DPS")
        return self._resposta_nfse(dados, "emitir")

    def consultar_dps(self, id_dps: str, versao: str | None = None) -> str | None:
        """``GET /dps/{id}`` — retorna a chave de acesso se a DPS já gerou NFS-e.

        Desde 28/11/2026 a Produção Restrita recusa o Id com o literal "DPS" (400 E2400: "o ID da DPS deve conter 42
        números") e aceita só os 42 dígitos; a produção aceita o Id completo. Com o E2400, repete sem o "DPS".
        ``versao`` = a da DPS enviada (a 1.02 é consultada no endpoint dela, ``/v2`` na produção, que também dá E2400).
        """
        base = self._sefin(versao)
        url = f"{base}/dps/{id_dps}"
        resp = self._request("GET", url, "consultar_dps")
        if resp.status_code == 400 and id_dps.startswith("DPS") and "E2400" in resp.text:
            url = f"{base}/dps/{id_dps[3:]}"
            resp = self._request("GET", url, "consultar_dps")
        if resp.status_code == 404:
            return None
        dados = self._json(resp, "consultar_dps")
        if resp.status_code != 200:
            raise self._erro_http(resp, dados, "Falha ao consultar a DPS")
        return _get(dados, "chaveAcesso")

    def consultar_nfse(self, chave: str, versao: str | None = None) -> RespostaEmissao:
        """``GET /nfse/{chave}`` — baixa o XML da NFS-e."""
        url = f"{self._sefin(versao)}/nfse/{chave}"
        resp = self._request("GET", url, "consultar_nfse")
        dados = self._json(resp, "consultar_nfse")
        if resp.status_code != 200:
            raise self._erro_http(resp, dados, "Falha ao consultar a NFS-e")
        return self._resposta_nfse(dados, "consultar_nfse")

    def registrar_evento(self, chave: str, pedido_assinado: bytes, *, operacao: str = "o evento") -> RespostaEvento:
        """``POST /nfse/{chave}/eventos`` — registra o pedido de evento (ex.: cancelamento)."""
        url = f"{self._sefin(versao_do_xml(pedido_assinado))}/nfse/{chave}/eventos"
        corpo = {"pedidoRegistroEventoXmlGZipB64": gzip_b64(pedido_assinado)}
        self._arquivo("evento", "req", "xml", pedido_assinado)
        resp = self._request("POST", url, "evento", json=corpo, ambigua_em_timeout=True)
        dados = self._json(resp, "evento")
        b64 = _get(dados, "eventoXmlGZipB64")
        if resp.status_code not in (200, 201) or not b64:
            raise self._erro_http(resp, dados, f"A Sefin recusou {operacao}")
        xml = ungzip_b64(b64)
        self._arquivo("evento", "evento", "xml", xml)
        return RespostaEvento(xml, _get(dados, "dataHoraProcessamento"))

    def consultar_evento(self, chave: str, tipo: str, n_seq: int = 1, versao: str | None = None) -> bytes | None:
        """``GET /nfse/{chave}/eventos/{tipo}/{nSeq}`` — XML do evento, ou None se não existe."""
        url = f"{self._sefin(versao)}/nfse/{chave}/eventos/{tipo}/{n_seq}"
        resp = self._request("GET", url, "consultar_evento")
        if resp.status_code == 404:
            self._json(resp, "consultar_evento")
            return None
        dados = self._json(resp, "consultar_evento")
        b64 = _get(dados, "eventoXmlGZipB64")
        if resp.status_code != 200 or not b64:
            raise self._erro_http(resp, dados, "Falha ao consultar o evento da NFS-e")
        return ungzip_b64(b64)

    def distribuicao_dfe(self, nsu: int, *, cnpj_consulta: str | None = None) -> LoteDistribuicao:
        """ADN ``GET /contribuintes/DFe/{NSU}?lote=true`` — até 50 documentos a partir do NSU."""
        params: dict[str, str] = {"lote": "true"}
        if cnpj_consulta:
            params["cnpjConsulta"] = cnpj_consulta
        url = f"{self.ambiente.adn_url}/contribuintes/DFe/{nsu}"
        return self._lote_adn(self._request("GET", url, "adn_dfe", params=params), "adn_dfe")

    def eventos_nfse(self, chave: str) -> LoteDistribuicao:
        """ADN ``GET /contribuintes/NFSe/{chave}/Eventos`` — todos os eventos da NFS-e."""
        url = f"{self.ambiente.adn_url}/contribuintes/NFSe/{chave}/Eventos"
        return self._lote_adn(self._request("GET", url, "adn_eventos"), "adn_eventos")

    def aliquota_municipal(
        self, c_mun: str, c_trib_nac: str, competencia: date, c_trib_mun: str | None = None
    ) -> AliquotaMunicipal:
        """ADN ``GET /parametrizacao/{município}/{serviço}/{competência}/aliquota``: o município administra o serviço?

        O município cadastra no Sistema Nacional cada serviço que administra, com a alíquota; sem esse cadastro a
        Sefin recusa a DPS (E0312). A rota não tem documentação oficial publicada: tenta o formato das bibliotecas de
        referência (código de 6 dígitos, data ``AAAA-MM-DD``) e, sem achar, o alternativo (``17.19.01.000``,
        ``MM-DD-AAAA``). "Não encontrado" só quando um deles responde que não há cadastro.

        Com o código municipal (``cTribMun``, 3 dígitos) a primeira consulta é a do desdobramento (``06.04.01.604``): o
        município que cadastra o serviço só com o desdobramento responde 404 para ``06.04.01.000`` (Barretos, conferido
        no ADN real em 25/11/2026). Desdobramento que a prefeitura diz não ter é "não encontrado", sem tentar o
        ``.000`` (a Sefin recusa com E0314).
        """
        desdobramento = (
            ((f"{formatar_c_trib_nac(c_trib_nac)}.{c_trib_mun}", competencia.isoformat()),)
            if c_trib_mun and c_trib_mun.isdigit() and len(c_trib_mun) == 3 and c_trib_mun != "000"
            else ()
        )
        tentativas = (
            *desdobramento,
            # O formato que o ADN real aceita (conferido em 15/11/2026: com 6 dígitos ele responde 400, "o código do
            # serviço deve ser composto por nove dígitos"); o das bibliotecas de referência fica de reserva.
            (f"{formatar_c_trib_nac(c_trib_nac)}.000", competencia.isoformat()),
            (c_trib_nac, competencia.isoformat()),
        )
        respostas = []
        for servico, comp in tentativas:
            url = f"{self.ambiente.adn_url}/parametrizacao/{c_mun}/{servico}/{comp}/aliquota"
            resp = self._request("GET", url, "parametrizacao", timeout=_TIMEOUT_CONSULTA)
            dados = self._json(resp, "parametrizacao")
            if resp.status_code in (401, 403, 429, 495, 496) or resp.status_code >= 500:
                raise self._erro_http(resp, dados, "O Ambiente Nacional recusou a consulta")
            r = _aliquota_municipal(resp.status_code, dados, competencia)
            if r.encontrado:
                return r
            if r.encontrado is False and desdobramento and servico == desdobramento[0][0]:
                # O código municipal não existe na prefeitura: a Sefin recusa com E0314 mesmo que o serviço exista
                # sem desdobramento (.000). Belém, ADN real em 10/12/2026: .007 → 404, .000 → 200, nota com E0314.
                return r
            respostas.append(r)
        return next((r for r in respostas if r.encontrado is False), respostas[0])

    def parametrizacao(self, caminho: str) -> tuple[int, Any]:
        """ADN ``GET /parametrizacao/{caminho}`` (só leitura): (status, JSON). O que o município cadastrou no Sistema
        Nacional: retenções, regimes especiais, histórico de alíquotas, benefícios (Swagger oficial do ADN).

        404 com corpo = nada cadastrado; 400 com corpo = consulta mal formada. Certificado recusado, excesso de
        consultas e falha do ADN viram ``SefinError``, como em ``aliquota_municipal``.
        """
        url = f"{self.ambiente.adn_url}/parametrizacao/{caminho.lstrip('/')}"
        resp = self._request("GET", url, "parametrizacao", timeout=_TIMEOUT_CONSULTA)
        dados = self._json(resp, "parametrizacao")
        if resp.status_code in (401, 403, 429, 495, 496) or resp.status_code >= 500:
            raise self._erro_http(resp, dados, "O Ambiente Nacional recusou a consulta")
        return resp.status_code, dados

    # --- infraestrutura -----------------------------------------------------------
    def _request(
        self, metodo: str, url: str, op: str, *, ambigua_em_timeout: bool = False, **kw: Any
    ) -> httpx.Response:
        inicio = time.perf_counter()
        try:
            resp = self._http.request(metodo, url, **kw)
        except httpx.ConnectTimeout as exc:
            self._log_falha(op, metodo, url, inicio, exc)
            raise SefinError(TipoErro.INDISPONIVEL, "Tempo esgotado ao conectar na Sefin Nacional") from exc
        except httpx.ConnectError as exc:
            self._log_falha(op, metodo, url, inicio, exc)
            texto = str(exc)
            if _alerta_de_certificado(exc):
                raise self._recusa_tls(url, exc) from exc
            if "certificate" in texto.lower() or "handshake" in texto.lower() or "ssl" in texto.lower():
                raise SefinError(
                    TipoErro.AUTENTICACAO,
                    "Falha no aperto de mão TLS com a Sefin (certificado recusado ou cadeia inválida)",
                    [MensagemSefin(None, texto)],
                ) from exc
            raise SefinError(
                TipoErro.INDISPONIVEL,
                "Não foi possível conectar na Sefin Nacional (sem internet ou serviço fora do ar)",
                [MensagemSefin(None, texto)],
            ) from exc
        except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.RemoteProtocolError, httpx.ReadError) as exc:
            self._log_falha(op, metodo, url, inicio, exc)
            if isinstance(exc, httpx.ReadError) and _alerta_de_certificado(exc):
                raise self._recusa_tls(url, exc) from exc
            tipo = TipoErro.AMBIGUO if ambigua_em_timeout else TipoErro.INDISPONIVEL
            raise SefinError(
                tipo,
                "A conexão com a Sefin caiu antes da resposta"
                + (" — a nota pode ter sido gerada; será verificado antes de reenviar" if ambigua_em_timeout else ""),
                [MensagemSefin(None, f"{type(exc).__name__}: {exc}")],
            ) from exc
        ms = round((time.perf_counter() - inicio) * 1000)
        log.info(
            "sefin %s %s -> %s (%d ms)",
            op,
            url,
            resp.status_code,
            ms,
            extra={
                "sefin_op": op,
                "metodo": metodo,
                "url": url,
                "status": resp.status_code,
                "ms": ms,
                "ambiente": self.ambiente.name,
                "resposta": resp.text[:20000],
            },
        )
        return resp

    def _recusa_tls(self, url: str, exc: Exception) -> SefinError:
        """O servidor recusou o certificado do cliente no aperto de mão TLS (``AUTENTICACAO``: o pedido não foi
        processado, então nem a emissão fica em dúvida)."""
        adn = httpx.URL(url).host.startswith("adn.")
        quem = "O Ambiente Nacional (ADN)" if adn else "A Sefin Nacional"
        onde = " da Produção Restrita" if self.ambiente is Ambiente.HOMOLOGACAO else ""
        dica = (
            "Confira em Configurações → Certificado digital se o certificado está dentro da validade e é o A1 da "
            "empresa (ou do procurador)."
        )
        if adn and self.ambiente is Ambiente.HOMOLOGACAO:
            dica += (
                " Se as notas de homologação estão saindo e só as consultas falham (conferência com a prefeitura, "
                "situação das notas), é o ambiente de testes do governo que não reconhece a autoridade certificadora "
                "deste certificado: a emissão não é afetada e, em produção, as consultas funcionam."
            )
        return SefinError(
            TipoErro.AUTENTICACAO,
            f"{quem}{onde} recusou o certificado digital na conexão",
            [MensagemSefin(None, f"{type(exc).__name__}: {exc}", dica=dica)],
        )

    def _log_falha(self, op: str, metodo: str, url: str, inicio: float, exc: Exception) -> None:
        ms = round((time.perf_counter() - inicio) * 1000)
        log.warning(
            "sefin %s %s falhou: %s: %s",
            op,
            url,
            type(exc).__name__,
            exc,
            extra={"sefin_op": op, "metodo": metodo, "url": url, "ms": ms, "ambiente": self.ambiente.name},
        )

    def _json(self, resp: httpx.Response, op: str, *, registrar: bool = True) -> Any:
        if registrar:
            self._arquivo(op, "resp", "json", resp.content)
        if not resp.content:
            return None
        try:
            return resp.json()
        except (json.JSONDecodeError, ValueError):
            return resp.text

    def _erro_http(self, resp: httpx.Response, dados: Any, resumo: str) -> SefinError:
        st = resp.status_code
        mensagens = extrair_mensagens(dados)
        if st in (401, 403, 495, 496):
            tipo = TipoErro.AUTENTICACAO
            resumo = f"Acesso negado pela Sefin (HTTP {st}): certificado não autorizado para esta operação/CNPJ"
        elif st == 429:
            tipo = TipoErro.INDISPONIVEL
            resumo = "Muitas requisições em pouco tempo (HTTP 429); aguarde e tente novamente"
        elif st >= 500:
            # 5xx no POST pode ter processado; quem chama decide consultando /dps.
            tipo = TipoErro.AMBIGUO if resp.request.method == "POST" else TipoErro.INDISPONIVEL
            resumo = f"Erro interno na Sefin Nacional (HTTP {st})"
        elif 400 <= st < 500:
            tipo = TipoErro.REJEICAO
            resumo = f"{resumo} (HTTP {st})"
        else:
            tipo = TipoErro.RESPOSTA_INVALIDA
            resumo = f"Resposta inesperada da Sefin (HTTP {st})"
        return SefinError(
            tipo, resumo, mensagens, http_status=st, corpo=resp.text[:20000], ambiente=self.ambiente.value
        )

    def _resposta_nfse(self, dados: Any, op: str) -> RespostaEmissao:
        b64 = _get(dados, "nfseXmlGZipB64")
        if not b64:
            raise SefinError(
                TipoErro.RESPOSTA_INVALIDA, "Resposta da Sefin sem o XML da NFS-e", corpo=str(dados)[:20000]
            )
        xml = ungzip_b64(b64)
        self._arquivo(op, "nfse", "xml", xml)
        return RespostaEmissao(
            chave_acesso=_get(dados, "chaveAcesso"),
            nfse_xml=xml,
            id_dps=_get(dados, "idDps"),
            alertas=extrair_alertas(dados),
            data_processamento=_get(dados, "dataHoraProcessamento"),
            bruto={k: v for k, v in dados.items() if k.lower() != "nfsexmlgzipb64"},
        )

    def _lote_adn(self, resp: httpx.Response, op: str) -> LoteDistribuicao:
        """Resposta ``LoteDistribuicaoNSUResponse`` do ADN.

        O ADN responde 404 (nada encontrado) e 400 (rejeição) **com** o corpo normal; o que
        vale é ``StatusProcessamento``. Sem esse campo, a resposta não veio do serviço.
        """
        dados = self._json(resp, op, registrar=False)
        self._arquivo(op, "resp", "json", _sem_arquivos(dados, resp.content))
        status = _get(dados, "StatusProcessamento")
        if not isinstance(status, str):
            if resp.status_code < 400:
                raise SefinError(
                    TipoErro.RESPOSTA_INVALIDA,
                    f"Resposta inesperada do Ambiente Nacional (HTTP {resp.status_code})",
                    corpo=resp.text[:20000],
                )
            raise self._erro_http(resp, dados, "O Ambiente Nacional (ADN) recusou a consulta")
        if status.upper() == "REJEICAO":
            mensagens = extrair_mensagens(_get(dados, "Erros") or [])
            if not mensagens:
                tipo = _get(dados, "TipoConsulta")
                mensagens = [
                    MensagemSefin(
                        codigo=None,
                        descricao=f"O ADN recusou sem dizer o motivo (HTTP {resp.status_code}"
                        + (f", tipo de consulta {tipo})." if tipo else ")."),
                        dica="Confira se o certificado é do CNPJ do prestador nas configurações. Se for, o ADN pode "
                        "ter mudado: baixe o arquivo de diagnóstico e envie ao suporte.",
                    )
                ]
            tipo, resumo = TipoErro.REJEICAO, "O Ambiente Nacional (ADN) recusou a consulta"
            if any(m.codigo == "E2214" for m in mensagens):
                # Falha do ADN, não do certificado (ver SefinError.lcr_inacessivel_no_adn): passageira, como um 503.
                tipo = TipoErro.INDISPONIVEL
                resumo = (
                    "O Ambiente Nacional (ADN) não conseguiu consultar a lista de revogação da certificadora; "
                    "o certificado não foi recusado e a emissão continua funcionando. Tente de novo mais tarde"
                )
            raise SefinError(tipo, resumo, mensagens, http_status=resp.status_code, corpo=resp.text[:20000])
        docs = []
        for item in _get(dados, "LoteDFe") or []:
            nsu = _get(item, "NSU")
            docs.append(
                DocumentoDistribuido(
                    nsu=int(nsu) if nsu is not None else None,
                    chave_acesso=_get(item, "ChaveAcesso"),
                    tipo_documento=str(_get(item, "TipoDocumento") or "").upper(),
                    tipo_evento=(str(_get(item, "TipoEvento")).upper() if _get(item, "TipoEvento") else None),
                    xml=_decodificar_xml(_get(item, "ArquivoXml")),
                    data_geracao=_get(item, "DataHoraGeracao"),
                )
            )
        return LoteDistribuicao(status.upper(), docs, extrair_mensagens(_get(dados, "Alertas") or []))

    def _arquivo(self, op: str, parte: str, ext: str, conteudo: bytes) -> None:
        try:
            ctx = get_context()
            pasta = Path(config.SEFIN_LOG_DIR) / str(ctx.get("emissao_id") or f"avulso-{datetime.now():%Y%m%d}")
            pasta.mkdir(parents=True, exist_ok=True)
            nome = f"{datetime.now():%H%M%S_%f}_{self.ambiente.name.lower()}_{op}_{parte}.{ext}"
            (pasta / nome).write_bytes(conteudo)
        except OSError:
            log.exception("não foi possível gravar arquivo de log da Sefin")


# Alertas TLS com que o servidor recusa o certificado do cliente. No TLS 1.3 a recusa chega só na primeira leitura
# (``ReadError``, depois de o pedido ter saído), e não na conexão; mas é um alerta do aperto de mão: o servidor não
# aceitou a conexão e não processou o pedido. Visto em 30/11/2026: o ADN da Produção Restrita recusou um e-CNPJ da
# AC CONSULTI RFB com SSLV3_ALERT_HANDSHAKE_FAILURE, enquanto a Sefin da Produção Restrita e o ADN de produção o
# aceitavam; a tela dizia que "a conexão caiu".
_ALERTAS_CERTIFICADO = (
    "ALERT_HANDSHAKE_FAILURE",
    "ALERT_BAD_CERTIFICATE",
    "ALERT_UNKNOWN_CA",
    "ALERT_CERTIFICATE_",  # UNKNOWN, EXPIRED, REVOKED, UNSUPPORTED, REQUIRED (TLSV13_...)
    "ALERT_ACCESS_DENIED",
)


def _alerta_de_certificado(exc: Exception) -> bool:
    texto = str(exc).upper()
    return any(a in texto for a in _ALERTAS_CERTIFICADO)


def _decodificar_xml(valor: Any) -> bytes | None:
    """``ArquivoXml`` do ADN: gzip+base64 (documentado); tolera base64 puro ou XML em texto."""
    if not valor or not isinstance(valor, str):
        return None
    if valor.lstrip().startswith("<"):
        return valor.encode("utf-8")
    try:
        bruto = base64.b64decode(valor)
    except ValueError:
        return None
    if bruto[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(bruto)
        except OSError:
            return None
    return bruto if bruto.lstrip().startswith(b"<") else None


def _sem_arquivos(dados: Any, original: bytes) -> bytes:
    """Cópia da resposta do ADN para o log sem os XMLs embutidos (que vão para data/xml)."""
    if not isinstance(dados, dict):
        return original
    copia = dict(dados)
    for k, v in copia.items():
        if k.lower() == "lotedfe" and isinstance(v, list):
            copia[k] = [
                {
                    kk: (f"<{len(vv)} caracteres omitidos>" if kk.lower() == "arquivoxml" and vv else vv)
                    for kk, vv in item.items()
                }
                if isinstance(item, dict)
                else item
                for item in v
            ]
    return json.dumps(copia, ensure_ascii=False, indent=1).encode("utf-8")


def _aliquota_municipal(status: int, dados: Any, competencia: date) -> AliquotaMunicipal:
    """Lê ``{mensagem, aliquotas: {serviço: [{Incidencia, Aliq, DtIni, DtFim}]}}`` (404 com corpo = sem cadastro)."""
    inesperada = f"Resposta inesperada do Ambiente Nacional (HTTP {status})."
    if not isinstance(dados, dict):
        return AliquotaMunicipal(None, mensagem=inesperada)
    mensagem = str(_get(dados, "mensagem") or "").strip() or None
    aliquotas = _get(dados, "aliquotas")
    vigencias = [
        a
        for lista in (aliquotas.values() if isinstance(aliquotas, dict) else [])
        if isinstance(lista, list)
        for a in lista
        if isinstance(a, dict)
    ]
    if vigencias:
        return AliquotaMunicipal(True, _aliquota_vigente(vigencias, competencia), mensagem)
    if status in (200, 404) and (isinstance(aliquotas, dict) or mensagem):
        return AliquotaMunicipal(False, mensagem=mensagem)
    return AliquotaMunicipal(None, mensagem=mensagem or inesperada)


def _aliquota_vigente(vigencias: list[dict], competencia: date) -> str | None:
    def dia(v: Any) -> date | None:
        try:
            return date.fromisoformat(str(v)[:10]) if v else None
        except ValueError:
            return None

    def vale(a: dict) -> bool:
        ini, fim = dia(_get(a, "DtIni")), dia(_get(a, "DtFim"))
        return (ini is None or ini <= competencia) and (fim is None or competencia <= fim)

    escolhida = next((a for a in vigencias if vale(a)), vigencias[0])
    try:
        return f"{Decimal(str(_get(escolhida, 'Aliq')).replace(',', '.')):.2f}"
    except (InvalidOperation, ValueError):
        return None


def _get(dados: Any, chave: str) -> Any:
    if not isinstance(dados, dict):
        return None
    for k, v in dados.items():
        if k.lower() == chave.lower():
            return v
    return None
