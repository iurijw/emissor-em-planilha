"""Emissão em lote: validação prévia, fila em background e registro de cada NFS-e.

Fluxo de uma emissão (status):
    pendente → processando → autorizada | rejeitada | erro
    pendente → nao_enviada (lote cancelado/interrompido antes de chegar nela)

Garantias:
- Um único worker processa as notas **em sequência** (numeração previsível, sem
  concorrência no contador de nDPS).
- O nDPS só é reservado depois que a DPS foi montada, assinada e validada; o XML
  assinado é gravado **antes** do envio. Se o servidor cair no meio, a emissão fica
  ``processando`` e, ao reiniciar, é retomada consultando ``/dps/{id}`` antes de reenviar.
- Falha de certificado ou Sefin fora do ar interrompe o lote (as demais notas ficam
  ``nao_enviada``) em vez de gerar dezenas de erros iguais.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from lxml import etree
from sqlmodel import Session, select

from emissor import empresas
from emissor.db import Emissao, LinhaTabela, Lote, agora, obter_cliente, obter_config, para_local, sessao
from emissor.logging_setup import bind_context
from emissor.nfse import bens_moveis, codes, dps_builder
from emissor.nfse import exterior as ext_tomador
from emissor.nfse import locacao as loc_imovel
from emissor.nfse.certificate import Certificado
from emissor.nfse.client import SefinClient
from emissor.nfse.constants import (
    Ambiente,
    eh_nt009,
    leiaute,
    leiaute_proprio,
    pacotes_alternativos,
    usar_pacote,
)
from emissor.nfse.documentos import documento_valido, formatar_documento
from emissor.nfse.dps_builder import DpsBuildError
from emissor.nfse.emissao import (
    NumeracaoEmUso,
    ResultadoEmissao,
    agora_emissao,
    buscar_nfse_da_dps,
    enviar_dps,
    preparar_dps,
    recusa_do_pacote,
)
from emissor.nfse.errors import MensagemSefin, SefinError, TipoErro
from emissor.nfse.models import (
    ConfigFiscal,
    DadosNota,
    DpsInput,
    aplicar_tributacao,
    exige_comext,
    iss_exige_aliquota,
    normalizar_documento,
    tributacao_de,
)
from emissor.nfse.tributos import calcular as calcular_tributos
from emissor.nfse.xml_reader import NFSeDoc
from emissor.services import arquivos, competencia, variaveis, webhooks
from emissor.services import bens as bens_service
from emissor.services import certificado as cert_service
from emissor.services import tributacao as trib_service
from emissor.services.clientes import para_tomador

log = logging.getLogger(__name__)


def _recusa_da_im(err: SefinError, amb: Ambiente, inp: DpsInput) -> bool:
    """E0120 (IM do prestador sem informações complementares no CNC do município) na homologação, com a IM na DPS."""
    return (
        amb is Ambiente.HOMOLOGACAO
        and bool(inp.config.inscricao_municipal)
        and err.tipo is TipoErro.REJEICAO
        and any(m.codigo == "E0120" for m in err.mensagens)
    )


ClientFactory = Callable[[Ambiente, Certificado], SefinClient]


class LoteError(Exception):
    """Erro que impede criar o lote (mensagem + detalhes por linha)."""

    def __init__(self, mensagem: str, detalhes: list[dict] | None = None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.detalhes = detalhes or []


# --- validação prévia -------------------------------------------------------------------


@dataclass
class ValidacaoLinha:
    linha_id: int
    erros: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def _valor(v: str) -> Decimal | None:
    try:
        d = Decimal(v)
    except (InvalidOperation, TypeError):
        return None
    return d if d > 0 else None


def validar_linhas(
    s: Session,
    linhas: list[LinhaTabela],
    ambiente: Ambiente,
    tributacao_avulsa: dict | None = None,
    notas: dict[int | None, DadosNota] | None = None,
) -> list[ValidacaoLinha]:
    """Erros e avisos de cada linha. Linhas sem aba (nota avulsa) usam ``tributacao_avulsa`` (None = padrões).

    ``notas``: dados só da nota (descontos, informações complementares) pelo id da linha (None = nota avulsa).
    """
    res = []
    inicio_mes = agora().replace(day=1, hour=0, minute=0, second=0)
    hoje = agora().date()
    abas = {a.id: a for a in trib_service.garantir_abas(s)}
    exclusivos = trib_service.clientes_exclusivos(list(abas.values()))
    erros_aba = _erros_tributacao_abas(s, list(abas.values()))
    base = obter_config(s).config_fiscal()
    efetivas: dict[int | None, ConfigFiscal | None] = {}
    cadastro = bens_service.Cadastro(s)

    def efetiva(aba) -> ConfigFiscal | None:
        chave = aba.id if aba is not None else None
        if chave not in efetivas:
            try:
                dados = trib_service.tributacao_da_aba(s, aba)[1] if aba is not None else tributacao_avulsa
            except trib_service.TributacaoError:
                dados = None
            efetivas[chave] = aplicar_tributacao(base, dados) if base else None
        return efetivas[chave]

    for ln in linhas:
        v = ValidacaoLinha(ln.id)
        aba = abas.get(ln.aba_id) if ln.aba_id is not None else None
        if aba is not None:
            v.erros.extend(erros_aba.get(aba.id, []))
        cfg_ef = efetiva(aba)
        iss_retido = cfg_ef is not None and cfg_ef.tp_ret_issqn in ("2", "3")
        erros_ext: list[str] = []
        erros_bem: list[str] = []
        nota = (notas or {}).get(ln.id)
        if nota is None:
            # Linha da tabela: o imóvel e o tomador no exterior vêm das colunas dela.
            tomador_ext, moeda, erros_ext = ext_tomador.da_linha(ln.exterior(), ln.nome)
            locacao, erros_bem = cadastro.completar(ln.locacao(), cfg_ef.c_trib_nac if cfg_ef else None)
            nota = DadosNota(locacao=locacao, tomador_exterior=tomador_ext, v_serv_moeda=moeda)
            v.erros.extend(erros_ext + erros_bem)
            if tomador_ext is not None and (ln.documento or "").strip():
                v.erros.append(
                    "Linha com CNPJ/CPF e com dados do tomador no exterior: para tomador no exterior, deixe o CNPJ/CPF "
                    "vazio (o NIF vai na coluna própria); para tomador no Brasil, apague as colunas do exterior."
                )
        exterior = nota.tomador()
        doc = "" if exterior else normalizar_documento(ln.documento) or ""
        cli = obter_cliente(s, doc) if doc else None
        # Sem tomador: escolhido na nota avulsa/API, ou linha da tabela sem CNPJ/CPF e sem nome (com aviso).
        sem_tomador = nota.sem_tomador or (
            ln.id is not None and not exterior and not doc and not (ln.nome or "").strip()
        )
        if sem_tomador:
            if exterior is not None or doc:
                v.erros.append("Nota marcada como sem tomador, mas com tomador informado: escolha um dos dois.")
            if cfg_ef is not None:
                v.erros.extend(erros_sem_tomador(cfg_ef))
            if not nota.sem_tomador:
                v.avisos.append("Sem CNPJ/CPF e sem nome: a nota sai sem tomador.")
        elif exterior is not None:
            erros_t = _erros_tomador_exterior(exterior)
            if any(e.startswith("País do tomador") for e in erros_ext):
                erros_t = [e for e in erros_t if not e.startswith("País do tomador")]  # a leitura já explicou
            v.erros.extend(erros_t)
        elif not doc:
            v.erros.append(
                "CNPJ/CPF não informado."
                + (" Para emitir sem tomador, apague também o nome." if ln.id is not None else "")
                + (
                    " Se o tomador fica no exterior, preencha as colunas do exterior (país, NIF e endereço)."
                    if ln.id is not None
                    and cfg_ef is not None
                    and (cfg_ef.comex_tp_moeda or exige_comext(cfg_ef, False))
                    else ""
                )
            )
        elif len(doc) not in (11, 14) or not documento_valido(doc):
            v.erros.append(f"CNPJ/CPF inválido: {ln.documento!r} (dígitos verificadores não conferem).")
        if not sem_tomador and not exterior and not (ln.nome or "").strip() and not (cli and cli.nome):
            v.erros.append("Nome da empresa não informado.")
        if cfg_ef is not None and exige_comext(cfg_ef, exterior is not None):
            na_tabela = ln.aba_id is not None
            faltam = [rotulo for campo, rotulo in trib_service._ROTULOS_COMEX.items() if not getattr(cfg_ef, campo)]
            if faltam:
                v.erros.append(
                    "Operação com o exterior: a tributação precisa dos dados de comércio exterior (E0330). "
                    f"Falta: {', '.join(faltam)}. "
                    + (
                        "Use nesta aba uma tributação de exportação ou com “O tomador fica no exterior?” marcado "
                        "(Configurações → Tributações), que tem a parte de comércio exterior."
                        if na_tabela
                        else "Use uma tributação de exportação ou com “O tomador fica no exterior?” marcado."
                    )
                )
            v_moeda = valor_na_moeda(cfg_ef, nota.v_serv_moeda, _valor(ln.valor))
            # Em reais, o que falta é o próprio valor da nota, que a conferência acusa mais abaixo.
            falta_moeda = (not v_moeda or v_moeda <= 0) and cfg_ef.comex_tp_moeda != codes.MOEDA_REAL
            if falta_moeda and not any("moeda estrangeira" in e for e in erros_ext):
                v.erros.append(
                    "Operação com o exterior: informe o valor do serviço na moeda estrangeira"
                    + (" (coluna “Valor na moeda estrangeira”)." if na_tabela else ".")
                )
        valor = _valor(ln.valor)
        if valor is None:
            v.erros.append(f"Valor inválido ou zerado: {ln.valor!r}.")
        compet, erros_c, avisos_c = competencia.erros_e_avisos(getattr(ln, "competencia", None) or nota.d_compet, hoje)
        v.erros.extend(erros_c)
        v.avisos.extend(avisos_c)
        info = getattr(ln, "info_adicional", None) or ""  # da tabela; a da nota avulsa é conferida mais abaixo
        for nome in variaveis.desconhecidas(info):
            v.erros.append(f"As informações adicionais têm {nome}, que não é uma variável conhecida.")
        if len(variaveis.substituir(info, compet or hoje, hoje)) > 2000:
            v.erros.append(f"Informações adicionais com {len(info)} caracteres (máximo 2000).")
        descricao = variaveis.substituir(ln.descricao or "", compet or hoje, hoje)
        if not descricao.strip():
            v.erros.append("Descrição do serviço não informada.")
        elif len(descricao) > 2000:
            v.erros.append(f"Descrição com {len(descricao)} caracteres (máximo 2000).")
        for nome in variaveis.desconhecidas(ln.descricao or ""):
            v.erros.append(
                f"A descrição tem {nome}, que não é uma variável conhecida. "
                f"Use {', '.join(i['valor'] for i in variaveis.lista())}."
            )
        if doc and aba is not None:
            dona = exclusivos.get(doc)
            if aba.clientes() and doc not in aba.clientes():
                v.erros.append(
                    f"A aba “{aba.nome}” é só dos clientes escolhidos para ela, e este CNPJ/CPF não está entre eles. "
                    "Mova a linha para outra aba ou inclua o cliente na aba."
                )
            elif dona is not None and dona.id != aba.id:
                v.avisos.append(
                    f"Este cliente tem aba própria (“{dona.nome}”); aqui a nota sai com a tributação desta aba."
                )
        if cfg_ef is not None:
            v.erros.extend(_erros_obra_evento(cfg_ef, nota, na_tabela=ln.aba_id is not None))
            if not erros_bem:  # com o bem fora do cadastro, "falta o CEP" só confundiria
                v.erros.extend(_erros_locacao(cfg_ef, nota, valor, ambiente))
        ajuste = nota.ajuste_bc(valor) if valor is not None else None
        if cfg_ef is not None and ajuste is not None and (erro := dps_builder.erro_ajuste_bc(cfg_ef)):
            v.erros.append(erro)
        if cfg_ef is not None and valor is not None:
            v.erros.extend(calcular_tributos(cfg_ef, valor, nota.v_desc_incond, nota.v_desc_cond, ajuste)[1])
        if nota.x_inf_comp and len(nota.x_inf_comp) > 2000:
            v.erros.append(f"Informações complementares com {len(nota.x_inf_comp)} caracteres (máximo 2000).")
        if len(nota.itens_pedido) > 99:
            v.erros.append("No máximo 99 itens do pedido.")
        for campo, rotulo in ((nota.x_ped, "Número do pedido"), *((i, "Item do pedido") for i in nota.itens_pedido)):
            if campo and len(campo) > 60:
                v.erros.append(f"{rotulo} com mais de 60 caracteres: {campo[:20]}…")
        if doc and iss_retido and not (cli and cli.endereco_completo):
            v.erros.append(
                "Com ISS retido a nota precisa do endereço do tomador (E0237): complete o cadastro do cliente."
            )
        if doc and not v.erros:
            if cli is None:
                v.avisos.append("Cliente sem cadastro: a nota sairá sem o endereço do tomador.")
            elif not cli.endereco_completo:
                v.avisos.append("Cadastro do cliente sem endereço completo: a nota sairá sem endereço.")
            if cli and cli.situacao_cadastral and cli.situacao_cadastral.upper() != "ATIVA":
                v.avisos.append(f"Situação cadastral do CNPJ na Receita: {cli.situacao_cadastral}.")
            dup = s.exec(
                select(Emissao).where(
                    Emissao.ambiente == ambiente.value,
                    Emissao.tomador_documento == doc,
                    Emissao.status == "autorizada",
                    Emissao.dh_emissao >= inicio_mes,
                )
            ).all()
            for e in dup:
                if valor is not None and Decimal(e.valor) == valor:
                    v.avisos.append(
                        f"Já existe NFS-e nº {e.numero_nfse} autorizada para este cliente com o mesmo valor "
                        f"neste mês ({e.dh_emissao:%d/%m/%Y})."
                    )
                    break
        # Nota avulsa (linha transitória, sem id): ``linha_id == None`` viraria IS NULL e qualquer avulsa na fila
        # bloquearia a próxima (duas cobranças pagas seguidas, duas chamadas da API).
        em_andamento = (
            ln.id is not None
            and s.exec(
                select(Emissao).where(Emissao.linha_id == ln.id, Emissao.status.in_(["pendente", "processando"]))
            ).first()
        )
        if em_andamento:
            v.erros.append("Esta linha já está em uma emissão em andamento.")
        res.append(v)
    return res


def valor_na_moeda(cfg: ConfigFiscal, digitado: Decimal | None, valor: Decimal | None) -> Decimal | None:
    """``comExt/vServMoeda``: o digitado ou, com a tributação em Real, o próprio valor da nota (nada a repetir)."""
    if digitado is None and cfg.comex_tp_moeda == codes.MOEDA_REAL:
        return valor
    return digitado


def _erros_obra_evento(cfg: ConfigFiscal, nota: DadosNota, *, na_tabela: bool) -> list[str]:
    """Obra (construção civil, E0370/E0372) e evento (item 12, E0390/E0392): dados de cada nota, só na avulsa."""
    if na_tabela and (codes.exige_obra(cfg.c_trib_nac) or codes.exige_evento(cfg.c_trib_nac)):
        grupo = "da obra" if codes.exige_obra(cfg.c_trib_nac) else "do evento"
        return [
            f"O serviço {cfg.c_trib_nac} exige os dados {grupo} em cada nota (E0370/E0390): emita pela nota avulsa."
        ]
    erros = []
    retido_interm = cfg.tp_ret_issqn == "3"
    com_referencia = (
        cfg.ibscbs
        and codes.exige_tp_oper(cfg.c_trib_nac, cfg.ibscbs_tp_ente_gov)
        and cfg.ibscbs_tp_oper in codes.TP_OPER_COM_REFERENCIA
    )
    if na_tabela and (retido_interm or com_referencia):
        falta = "o intermediário" if retido_interm else "a chave da NFS-e anterior"
        return [f"A tributação desta aba pede {falta} em cada nota: emita pela nota avulsa."]
    if retido_interm and not nota.intermediario:
        erros.append("ISS retido pelo intermediário: informe o intermediário.")
    if com_referencia and not nota.ref_nfse:
        erros.append("Com esse tipo de operação do IBS/CBS, informe a chave da NFS-e anterior (E0905).")
    if nota.destinatario and not cfg.ibscbs:
        erros.append("O destinatário diferente do tomador só vai com o IBS/CBS ligado na tributação.")
    for papel, p in (("intermediário", nota.intermediario_pessoa()), ("destinatário", nota.destinatario_pessoa())):
        if p is None:
            continue
        if not documento_valido(p.documento) or len(p.documento) not in (11, 14):
            erros.append(f"CNPJ/CPF do {papel} inválido.")
        if not p.nome.strip():
            erros.append(f"Nome do {papel} não informado.")
        if papel == "intermediário" and len(p.documento) == 14 and p.endereco is None:
            erros.append("Intermediário com CNPJ: informe o endereço completo dele (E1388).")
    serv = etree.Element("serv")
    for montar in (dps_builder.montar_obra, dps_builder.montar_evento):
        try:
            montar(serv, cfg, nota)
        except DpsBuildError as e:
            erros.append(str(e))
    return erros


def _erros_locacao(cfg: ConfigFiscal, nota: DadosNota, valor: Decimal | None, ambiente: Ambiente) -> list[str]:
    """Locação de imóvel (99.03) e de bens móveis (99.04.01): leiaute, tributação e os dados de cada nota (colunas ou
    nota avulsa)."""
    dh = agora_emissao()
    erro = dps_builder.erro_locacao(cfg, eh_nt009(leiaute(ambiente, dh, cfg.c_trib_nac)))
    if erro:
        return [erro]
    if codes.eh_bens_moveis(cfg.c_trib_nac):
        return bens_moveis.bens(nota.locacao)[1]
    if not codes.eh_locacao(cfg.c_trib_nac):
        return []
    erros = loc_imovel.erros_unidade(nota.locacao)
    if valor is not None:
        erros += loc_imovel.calcular(
            nota.locacao,
            valor,
            dh.date(),
            c_nbs=cfg.c_nbs,
            v_desc_incond=nota.v_desc_incond,
            v_desc_cond=nota.v_desc_cond,
        )[1]
    return erros


def erros_sem_tomador(cfg: ConfigFiscal) -> list[str]:
    """O que impede a nota sem tomador (``infDPS/toma`` é opcional no leiaute, mas algumas regras exigem)."""
    erros = []
    if cfg.tp_ret_issqn == "2":
        erros.append("Com ISS retido pelo tomador a nota precisa do CNPJ/CPF dele (E0204).")
    if cfg.c_trib_nac[:4] in codes.SUBITENS_DOMICILIO_TOMADOR:
        erros.append(
            f"No serviço {cfg.c_trib_nac} o ISS é devido no domicílio do tomador: a nota precisa do tomador com "
            "endereço (E0234)."
        )
    if cfg.ibscbs and cfg.ibscbs_c_ind_op in codes.C_IND_OP_EXIGE_TOMADOR:
        erros.append(
            f"Com o IBS/CBS e o indicador da operação {cfg.ibscbs_c_ind_op} (local no domicílio do tomador), a nota "
            "precisa do tomador com endereço (E0234/E0243). Escolha um indicador pelo local da prestação ou do "
            "prestador, ou informe o tomador."
        )
    if cfg.ibscbs and cfg.ibscbs_c_ind_op in codes.C_IND_OP_BEM_MOVEL_TOMADOR:
        erros.append(
            f"Com o indicador da operação {cfg.ibscbs_c_ind_op} o local da locação é o endereço ou o domicílio do "
            "tomador: a nota precisa do tomador. Escolha 010101 ou 010102 (retirada do bem), ou informe o tomador."
        )
    return erros


def _erros_tomador_exterior(t) -> list[str]:
    erros = []
    if not t.documento and t.c_nao_nif not in ("1", "2"):
        erros.append("Tomador no exterior: informe o NIF ou o motivo de não ter.")
    if len(t.documento) > 40:
        erros.append("NIF do tomador com mais de 40 caracteres.")
    if not t.nome.strip():
        erros.append("Nome do tomador não informado.")
    e = t.exterior
    if e.c_pais not in codes.paises():
        erros.append("País do tomador no exterior não informado ou inválido.")
    faltam = [
        rotulo
        for valor, rotulo in (
            (e.c_end_post, "código postal"),
            (e.cidade, "cidade"),
            (e.estado, "estado/província"),
            (e.logradouro, "logradouro"),
            (e.bairro, "bairro"),
        )
        if not (valor or "").strip()
    ]
    if faltam:
        erros.append(f"Endereço do tomador no exterior incompleto: falta {', '.join(faltam)} (E0242).")
    return erros


def _erros_tributacao_abas(s: Session, abas: list) -> dict[int, list[str]]:
    """Problemas da tributação de cada aba (excluída ou incoerente com o cadastro atual)."""
    base = obter_config(s).config_fiscal()
    res: dict[int, list[str]] = {}
    for aba in abas:
        try:
            nome, dados = trib_service.tributacao_da_aba(s, aba)
        except trib_service.TributacaoError as exc:
            res[aba.id] = [exc.mensagem]
            continue
        if base is None:
            continue
        erros = trib_service.coerencia(tributacao_de(aplicar_tributacao(base, dados)), base)
        if erros:
            origem = f"tributação “{nome}”" if nome else "tributação padrão"
            res[aba.id] = [f"{origem}: {e}" for e in erros]
    return res


def aliquotas_iss(
    s: Session, linhas: list[LinhaTabela], tributacao_avulsa: dict | None = None, tributacao_id: int | None = None
) -> list[dict]:
    """Tributações das linhas que exigem a alíquota do ISS retido (a emissão pergunta se mantém ou altera).

    ``origem``: ``tributacao`` (predefinida, ``tributacao_id``), ``padrao`` (Configurações) ou ``nota`` (tributação
    só desta nota avulsa, alterada só na tela).
    """
    base = obter_config(s).config_fiscal()
    if base is None:
        return []
    abas = {a.id: a for a in trib_service.garantir_abas(s)}
    grupos: dict[tuple, dict] = {}
    for ln in linhas:
        if ln.aba_id is not None:
            aba = abas.get(ln.aba_id)
            try:
                nome, dados = trib_service.tributacao_da_aba(s, aba)
            except trib_service.TributacaoError:
                continue
            tid = aba.tributacao_id if aba is not None and dados is not None else None
            origem = "tributacao" if tid is not None else "padrao"
        else:
            nome, dados, tid = None, tributacao_avulsa, tributacao_id
            origem = "tributacao" if tid is not None else ("nota" if dados is not None else "padrao")
        cfg = aplicar_tributacao(base, dados)
        if not iss_exige_aliquota(cfg):
            continue
        chave = (origem, tid)
        if chave not in grupos:
            grupos[chave] = {
                "origem": origem,
                "tributacao_id": tid,
                "nome": nome if origem == "tributacao" else ("Só desta nota" if origem == "nota" else "Padrão"),
                "p_aliq_iss": cfg.p_aliq_iss,
                "atualizada_em": cfg.p_aliq_iss_atualizada_em,
                "linhas": 0,
            }
        grupos[chave]["linhas"] += 1
    return list(grupos.values())


def _exigir_aliquotas(itens: list[dict]) -> None:
    faltando = [i["nome"] for i in itens if not i["p_aliq_iss"]]
    if faltando:
        raise LoteError(
            "Informe a alíquota do ISS retido antes de emitir.",
            [f"Tributação “{n}”: sem alíquota do ISS retido." for n in faltando],
        )


def problema_de_acesso(acesso: str | None, cnpj_certificado: str | None, cnpj_empresa: str | None) -> str | None:
    """O certificado combina com a forma de acesso da empresa (certificado dela ou por procuração)?"""
    if not cnpj_empresa:
        return None
    empresa = normalizar_documento(cnpj_empresa)
    if acesso == "procuracao":
        if cnpj_certificado and empresa == cnpj_certificado:
            return (
                "A empresa está marcada como “por procuração”, mas o certificado é dela mesma. Troque para "
                "“certificado da própria empresa” em Configurações → Certificado digital."
            )
        return None
    if not cnpj_certificado or cnpj_certificado == empresa:
        return None  # e-CPF só emite por procuração: o acesso é acertado ao guardar o certificado
    dono = f"do CNPJ {formatar_documento(cnpj_certificado)}"
    saida = (
        "Se ele é de um procurador da empresa, marque “sou procurador” em Configurações → Certificado digital."
        if empresas.procuracao_permitida()
        else "Envie o certificado A1 da própria empresa (e-CNPJ)."
    )
    return f"O certificado é {dono}, mas o prestador configurado é {formatar_documento(empresa)}. {saida}"


def verificar_prontidao(s: Session) -> list[str]:
    """Problemas de configuração que impedem qualquer emissão."""
    problemas = []
    cfg = obter_config(s)
    fiscal = cfg.config_fiscal()
    if not cfg.onboarding_concluido or fiscal is None:
        problemas.append("Configuração inicial não concluída.")
    info = cert_service.info()
    if info is None:
        problemas.append("Nenhum certificado digital carregado.")
    else:
        if info.vencido:
            problemas.append(f"Certificado vencido em {info.valido_ate:%d/%m/%Y}.")
        problema = problema_de_acesso(cfg.acesso, info.cnpj, fiscal.cnpj if fiscal else None)
        if problema:
            problemas.append(problema)
    return problemas


def _data_competencia(iso: str | None) -> date | None:
    try:
        return date.fromisoformat(iso) if iso else None
    except ValueError:
        return None


def dados_opcionais(ln: LinhaTabela) -> dict[str, str | None]:
    """Colunas opcionais da linha que vão com a nota: competência (já como data) e informações adicionais."""
    try:
        compet = competencia.interpretar(ln.competencia, agora().date())
    except ValueError:
        compet = None  # a validação já recusou
    info = " - ".join(p.strip() for p in (ln.info_adicional or "").splitlines() if p.strip())
    return {"d_compet": compet.isoformat() if compet else None, "x_inf_comp": info or None}


def criar_lote(linha_ids: list[int]) -> Lote:
    if not linha_ids:
        raise LoteError("Selecione ao menos uma linha para emitir.")
    with sessao() as s:
        problemas = verificar_prontidao(s)
        if problemas:
            raise LoteError("Não é possível emitir: " + " ".join(problemas))
        cfg = obter_config(s)
        linhas = [s.get(LinhaTabela, i) for i in linha_ids]
        faltando = [i for i, ln in zip(linha_ids, linhas, strict=True) if ln is None]
        if faltando:
            raise LoteError(f"Linhas não encontradas: {faltando}. Recarregue a tabela.")
        validacoes = validar_linhas(s, linhas, cfg.amb)
        com_erro = [asdict(v) for v in validacoes if v.erros]
        if com_erro:
            raise LoteError(f"{len(com_erro)} linha(s) com erro. Corrija antes de emitir.", com_erro)
        _exigir_aliquotas(aliquotas_iss(s, linhas))
        abas = {a.id: a for a in trib_service.garantir_abas(s)}
        cadastro = bens_service.Cadastro(s)
        itens, extras = [], []
        for ln in linhas:
            nome_trib, dados_trib = trib_service.tributacao_da_aba(s, abas.get(ln.aba_id))
            itens.append((ln.id, ln.nome, ln.documento, ln.valor, ln.descricao, nome_trib, dados_trib))
            # Os dados do imóvel ou dos bens vão com a nota (cópia, como a tributação): só nas abas de locação.
            cfg_ln = aplicar_tributacao(cfg.config_fiscal(), dados_trib)
            locacao = None
            if codes.tem_dados_locacao(cfg_ln.c_trib_nac):
                locacao = cadastro.completar(ln.locacao(), cfg_ln.c_trib_nac)[0]
            tomador_ext, moeda, _ = ext_tomador.da_linha(ln.exterior(), ln.nome)
            if tomador_ext is not None:  # o NIF fica no lugar do CNPJ/CPF, como na nota avulsa
                itens[-1] = (ln.id, ln.nome, tomador_ext.get("nif") or "", *itens[-1][3:])
            aba = abas.get(ln.aba_id)
            extras.append(
                {
                    "nota": DadosNota(
                        locacao=locacao,
                        tomador_exterior=tomador_ext,
                        v_serv_moeda=valor_na_moeda(cfg_ln, moeda, _valor(ln.valor))
                        if exige_comext(cfg_ln, tomador_ext is not None)
                        else None,
                        **dados_opcionais(ln),
                    ),
                    "aba_id": aba.id if aba else None,
                    "aba_nome": aba.nome if aba else None,
                }
            )
        lote = _gravar_lote(s, cfg.ambiente, itens, extras=extras)
    worker().enfileirar(lote.id)
    return lote


@dataclass
class NotaAvulsa:
    nome: str
    documento: str
    valor: str
    descricao: str
    tributacao_nome: str | None = None  # None com dados = tributação só desta nota
    tributacao: dict | None = None  # None = padrões das configurações
    tributacao_id: int | None = None  # tributação predefinida de onde vieram os dados
    nota: DadosNota = field(default_factory=DadosNota)  # informações complementares e descontos


def linha_avulsa(n: NotaAvulsa) -> LinhaTabela:
    """Linha transitória (fora do banco) para reaproveitar a validação da tabela (tomador no exterior: o NIF)."""
    ext = n.nota.tomador()
    if n.nota.sem_tomador and not ext:
        return LinhaTabela(id=None, aba_id=None, nome="", documento="", valor=n.valor, descricao=n.descricao)
    return LinhaTabela(
        id=None,
        aba_id=None,
        nome=ext.nome if ext else n.nome,
        documento=ext.documento if ext else normalizar_documento(n.documento) or "",
        valor=n.valor,
        descricao=n.descricao,
    )


def validar_avulsa(s: Session, n: NotaAvulsa, ambiente: Ambiente) -> ValidacaoLinha:
    return validar_linhas(s, [linha_avulsa(n)], ambiente, n.tributacao, {None: n.nota})[0]


def criar_avulsa(n: NotaAvulsa) -> Lote:
    """Uma nota só, fora da tabela, emitida como um lote de 1 (mesma fila e mesmas garantias)."""
    return criar_avulsas([n])


class ReferenciaEmUso(LoteError):
    """``referencia_externa`` que já tem nota válida (ou em andamento) neste ambiente: ``existentes`` = ref → id."""

    def __init__(self, existentes: dict[str, int]):
        super().__init__(
            "Já existe nota com esta referência externa: " + ", ".join(existentes),
            [{"referencia_externa": r, "nota_id": i} for r, i in existentes.items()],
        )
        self.existentes = existentes


# Situações em que a referência externa pode ser usada de novo (a nota não existe na Sefin).
REFERENCIA_LIVRE = ("rejeitada", "nao_enviada")
_lock_referencias = threading.Lock()


def notas_da_referencia(s: Session, referencias: list[str], ambiente: str) -> dict[str, int]:
    """Referências que já têm nota que conta (autorizada, na fila, com erro de comunicação ou cancelada)."""
    if not referencias:
        return {}
    q = (
        select(Emissao)
        .where(
            Emissao.referencia_externa.in_(referencias),  # type: ignore[union-attr]
            Emissao.ambiente == ambiente,
            Emissao.status.not_in(REFERENCIA_LIVRE),  # type: ignore[union-attr]
        )
        .order_by(Emissao.id)
    )
    return {e.referencia_externa: e.id for e in s.exec(q)}


def criar_avulsas(
    notas: list[NotaAvulsa],
    *,
    referencias: list[str | None] | None = None,
    origem: str | None = None,
) -> Lote:
    """Notas fora da tabela (nota avulsa, API) num lote só. Todas são conferidas antes; uma com erro recusa o lote.

    ``referencias`` (uma por nota, pode ser None) é a ``referencia_externa`` de cada uma: com nota que conta no mesmo
    ambiente, ``ReferenciaEmUso`` (quem integra repete o pedido sem gerar nota em duplicidade).
    """
    if not notas:
        raise LoteError("Envie ao menos uma nota.")
    referencias = referencias or [None] * len(notas)
    with _lock_referencias, sessao() as s:
        problemas = verificar_prontidao(s)
        if problemas:
            raise LoteError("Não é possível emitir: " + " ".join(problemas))
        cfg = obter_config(s)
        refs = [r for r in referencias if r]
        if len(refs) != len(set(refs)):
            raise LoteError("A mesma referência externa aparece mais de uma vez no lote.")
        existentes = notas_da_referencia(s, refs, cfg.ambiente)
        if existentes:
            raise ReferenciaEmUso(existentes)
        itens, extras, erros = [], [], []
        for i, n in enumerate(notas):
            v = validar_avulsa(s, n, cfg.amb)
            if v.erros:
                erros.append({"indice": i, "referencia_externa": referencias[i], "erros": v.erros})
                continue
            ln = linha_avulsa(n)
            try:
                _exigir_aliquotas(aliquotas_iss(s, [ln], n.tributacao, n.tributacao_id))
            except LoteError as exc:
                erros.append({"indice": i, "referencia_externa": referencias[i], "erros": [exc.mensagem]})
                continue
            cfg_n = aplicar_tributacao(cfg.config_fiscal(), n.tributacao)
            if exige_comext(cfg_n, n.nota.tomador() is not None):
                n.nota.v_serv_moeda = valor_na_moeda(cfg_n, n.nota.v_serv_moeda, _valor(n.valor))
            itens.append((None, ln.nome, ln.documento, ln.valor, ln.descricao, n.tributacao_nome, n.tributacao))
            extras.append({"nota": n.nota, "referencia_externa": referencias[i], "origem": origem})
        if erros:
            if len(notas) == 1:
                raise LoteError("A nota tem erros. Corrija antes de emitir.", erros[0]["erros"])
            raise LoteError(f"{len(erros)} nota(s) com erro. Corrija antes de emitir.", erros)
        lote = _gravar_lote(s, cfg.ambiente, itens, extras=extras)
    worker().enfileirar(lote.id)
    return lote


def _gravar_lote(
    s: Session, ambiente: str, itens: list[tuple], nota: DadosNota | None = None, extras: list[dict] | None = None
) -> Lote:
    """Grava o lote e uma emissão por item ``(linha_id, nome, documento, valor, descricao, trib_nome, trib)``.

    ``extras`` (um por item): ``nota`` (DadosNota), ``referencia_externa``, ``origem`` e a aba (``aba_id``,
    ``aba_nome``). A tributação é copiada para a emissão: mudar a tributação depois não altera notas já na fila.
    """
    lote = Lote(id=uuid.uuid4().hex[:12], ambiente=ambiente, total=len(itens))
    s.add(lote)
    for i, (linha_id, nome, documento, valor, descricao, trib_nome, trib) in enumerate(itens):
        extra = extras[i] if extras else {}
        dados_nota = extra.get("nota", nota)
        doc = normalizar_documento(documento) or ""
        cli = obter_cliente(s, doc)
        s.add(
            Emissao(
                lote_id=lote.id,
                linha_id=linha_id,
                ambiente=ambiente,
                tomador_documento=doc,
                tomador_nome=(nome or "").strip() or (cli.nome if cli else ""),
                valor=f"{Decimal(valor):.2f}",
                descricao=descricao.strip(),
                tributacao_nome=trib_nome if trib else None,
                tributacao_json=trib_service.dumps(trib) if trib else None,
                nota_json=trib_service.dumps(dados_nota.para_dict()) if dados_nota and not dados_nota.vazia else None,
                referencia_externa=extra.get("referencia_externa"),
                origem=extra.get("origem"),
                aba_id=extra.get("aba_id"),
                aba_nome=extra.get("aba_nome"),
            )
        )
    s.commit()
    log.info("lote criado", extra={"lote_id": lote.id, "total": lote.total, "ambiente": lote.ambiente})
    return lote


def entrada_dps(
    amb: Ambiente,
    serie: int | str,
    n_dps: int,
    dh: datetime,
    fiscal: ConfigFiscal,
    tributacao: dict | None,
    nota: DadosNota,
    cli,
    documento: str,
    nome: str,
    valor: Decimal,
    descricao: str,
) -> DpsInput:
    """Dados da DPS de uma emissão (variáveis trocadas pela competência); a prévia da nota usa o mesmo caminho."""
    compet = _data_competencia(nota.d_compet) or dh.date()
    if nota.x_inf_comp:
        nota.x_inf_comp = variaveis.substituir(nota.x_inf_comp, compet, dh.date())
    return DpsInput(
        ambiente=amb,
        serie=str(serie),
        n_dps=n_dps,
        dh_emi=dh,
        config=aplicar_tributacao(fiscal, tributacao),
        # Sem documento (e sem tomador no exterior) = nota sem tomador; a validação só deixa chegar aqui assim.
        tomador=nota.tomador() or (para_tomador(cli, documento, nome) if documento else None),
        valor=valor,
        descricao=variaveis.substituir(descricao, compet, dh.date()),
        nota=nota,
    )


# --- worker -----------------------------------------------------------------------------------


class _Interromper(Exception):
    def __init__(self, motivo: str):
        super().__init__(motivo)
        self.motivo = motivo


def _client_padrao(amb: Ambiente, cert: Certificado) -> SefinClient:
    return SefinClient(amb, cert)


class EmissionWorker:
    def __init__(self, client_factory: ClientFactory = _client_padrao, dormir=None):
        self.client_factory = client_factory
        self.dormir = dormir
        self._fila: queue.Queue[str] = queue.Queue()
        self._cancelados: set[str] = set()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.lote_atual: str | None = None

    # -- controle ------------------------------------------------------------------------
    def iniciar(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="emissao-worker", daemon=True)
            self._thread.start()
        for lote_id in self._lotes_para_retomar():
            log.warning("retomando lote interrompido por reinício do servidor", extra={"lote_id": lote_id})
            self.enfileirar(lote_id)

    def enfileirar(self, lote_id: str) -> None:
        self._fila.put(lote_id)

    def cancelar(self, lote_id: str) -> None:
        self._cancelados.add(lote_id)
        log.info("cancelamento de lote solicitado", extra={"lote_id": lote_id})

    def _lotes_para_retomar(self) -> list[str]:
        with sessao() as s:
            q = select(Lote).where(Lote.status == "em_andamento").order_by(Lote.criado_em)
            return [lt.id for lt in s.exec(q.execution_options(todas_empresas=True))]

    def _loop(self) -> None:
        while True:
            lote_id = self._fila.get()
            try:
                self.processar_lote(lote_id)
            except Exception:  # nunca derrubar o worker
                log.exception("falha inesperada ao processar lote", extra={"lote_id": lote_id})
            finally:
                self._fila.task_done()

    # -- processamento -------------------------------------------------------------------------
    def processar_lote(self, lote_id: str) -> None:
        """Processa o lote no contexto da empresa dele (numeração, certificado e configuração são os dela)."""
        with sessao() as s:
            q = select(Lote.empresa_id).where(Lote.id == lote_id).execution_options(todas_empresas=True)
            empresa_id = s.exec(q).first()
        if empresa_id is None:
            return
        with empresas.usar(empresa_id), bind_context(lote_id=lote_id, empresa_id=empresa_id):
            self._processar_lote(lote_id)

    def _processar_lote(self, lote_id: str) -> None:
        with sessao() as s:
            lote = s.get(Lote, lote_id)
            if lote is None or lote.status != "em_andamento":
                return
            amb = Ambiente(lote.ambiente)
            fiscal = obter_config(s).config_fiscal()
        self.lote_atual = lote_id
        cert = cert_service.carregar()
        motivo = None
        try:
            if cert is None or fiscal is None:
                raise _Interromper("Certificado ou configuração fiscal ausente.")
            client = self.client_factory(amb, cert)
            try:
                while True:
                    if lote_id in self._cancelados:
                        raise _Interromper("Cancelado pelo usuário.")
                    e = self._proxima(lote_id)
                    if e is None:
                        break
                    self._processar(e, client, cert, fiscal, amb)
            finally:
                client.close()
        except _Interromper as exc:
            motivo = exc.motivo
            log.warning("lote interrompido: %s", motivo)
        finally:
            self.lote_atual = None
            self._cancelados.discard(lote_id)
            self._finalizar_lote(lote_id, motivo)

    def _proxima(self, lote_id: str) -> Emissao | None:
        with sessao() as s:
            # Retomadas (processando) primeiro, depois pendentes, na ordem de criação.
            for status in ("processando", "pendente"):
                e = s.exec(
                    select(Emissao).where(Emissao.lote_id == lote_id, Emissao.status == status).order_by(Emissao.id)
                ).first()
                if e:
                    return e
        return None

    def _processar(self, e: Emissao, client: SefinClient, cert: Certificado, fiscal, amb: Ambiente) -> None:
        with bind_context(emissao_id=e.id):
            kw = {"dormir": self.dormir} if self.dormir else {}
            try:
                if e.status == "processando" and e.dps_path:
                    resultado = self._retomar(e, client, **kw)
                else:
                    preparado = self._preparar(e, cert, fiscal, amb)
                    if preparado is None:
                        return
                    id_dps, xml, inp = preparado
                    try:
                        resultado = self._enviar(e, inp, cert, amb, client, id_dps, xml, kw)
                    except SefinError as err:
                        if not _recusa_da_im(err, amb, inp):
                            raise
                        resultado = self._sem_im(e, err, inp, cert, amb, client, id_dps, kw)
            except SefinError as err:
                self._falha(e, err)
                return
            self._sucesso(e, resultado)

    def _enviar(
        self,
        e: Emissao,
        inp: DpsInput,
        cert: Certificado,
        amb: Ambiente,
        client: SefinClient,
        id_dps: str,
        xml: bytes,
        kw: dict,
    ) -> ResultadoEmissao:
        try:
            return enviar_dps(client, id_dps, xml, **kw)
        except SefinError as err:
            return self._outro_pacote(e, err, inp, cert, amb, client, id_dps, xml, kw)

    def _sem_im(
        self,
        e: Emissao,
        err: SefinError,
        inp: DpsInput,
        cert: Certificado,
        amb: Ambiente,
        client: SefinClient,
        id_dps: str,
        kw: dict,
    ) -> ResultadoEmissao:
        """E0120 na homologação: o CNC da Produção Restrita não tem a inscrição municipal da empresa (cadastro próprio e
        incompleto). A mesma DPS (mesmo Id, número e dhEmi) vai de novo sem o ``prest/IM``, sem a pessoa precisar apagar a
        inscrição das configurações (que a produção pode exigir). Nada foi registrado na recusa, então não há duplicidade."""
        sem = replace(inp, config=replace(inp.config, inscricao_municipal=None))
        try:
            _, outro = preparar_dps(sem, cert)
        except (DpsBuildError, SefinError) as exc:
            log.warning("a DPS sem a inscrição municipal não pôde ser montada: %s", exc)
            raise err from None
        log.warning(
            "a Sefin recusou a inscrição municipal do prestador na homologação (E0120); reenviando sem ela",
            extra={"id_dps": e.id_dps, "erro": err.as_dict()},
        )
        self._gravar_dps(e, outro)
        return self._enviar(e, sem, cert, amb, client, id_dps, outro, kw)

    def _outro_pacote(
        self,
        e: Emissao,
        err: SefinError,
        inp: DpsInput,
        cert: Certificado,
        amb: Ambiente,
        client: SefinClient,
        id_dps: str,
        xml: bytes,
        kw: dict,
    ) -> ResultadoEmissao:
        """A Sefin recusou a DPS por falha de esquema (E1235): está em outro pacote que o enviado (a Produção Restrita
        trocou o indDest de lugar sem aviso em 26 e 27/11/2026; a produção passa à NT 009 em 01/12/2026). Monta de novo
        a mesma DPS (mesmo Id, número e dhEmi) em cada um dos outros pacotes e reenvia; o primeiro que a Sefin não
        recusa por esquema passa a valer para o ambiente. A DPS de cada tentativa é gravada no lugar da anterior antes
        do envio (a retomada consulta /dps pelo mesmo Id). Nada foi registrado nas recusas, então não há duplicidade."""
        if not recusa_do_pacote(err) or leiaute_proprio(amb, inp.config.c_trib_nac, inp.dh_emi):
            # Locação na produção: só a 1.02 (/v2) a aceita, e o pacote das outras notas não muda por causa dela.
            raise err
        enviado = leiaute(amb, inp.dh_emi)
        recusado = enviado
        for novo in pacotes_alternativos(amb, enviado):
            usar_pacote(amb, novo)
            try:
                _, outro = preparar_dps(inp, cert)
            except (DpsBuildError, SefinError) as exc:
                log.warning("a DPS não pôde ser montada no pacote %s: %s", novo, exc)
                continue
            log.warning(
                "a Sefin recusou a DPS no pacote %s (E1235); reenviando no pacote %s",
                recusado,
                novo,
                extra={"id_dps": e.id_dps, "erro": err.as_dict()},
            )
            self._gravar_dps(e, outro)
            try:
                return enviar_dps(client, id_dps, outro, **kw)
            except SefinError as err2:
                if recusa_do_pacote(err2):
                    recusado = novo
                    continue
                raise  # o esquema passou: este é o pacote da Sefin, e o erro (outra recusa, comunicação) vale
        usar_pacote(amb, enviado)  # nenhum outro pacote passou: volta ao de antes e a recusa original vale
        self._gravar_dps(e, xml)
        raise err

    def _gravar_dps(self, e: Emissao, xml: bytes) -> None:
        with sessao() as s:
            reg = s.get(Emissao, e.id)
            if reg and reg.dps_path:
                arquivos.absoluto(reg.dps_path).write_bytes(xml)

    def _preparar(self, e: Emissao, cert: Certificado, fiscal, amb: Ambiente) -> tuple[str, bytes, DpsInput] | None:
        with sessao() as s:
            cfg = obter_config(s)
            n = cfg.proximo_ndps(amb)  # numeração do ambiente para onde a DPS vai, não o atual
            serie = cfg.serie
            cli = obter_cliente(s, e.tomador_documento)
        dh = agora_emissao()
        inp = entrada_dps(
            amb,
            serie,
            n,
            dh,
            fiscal,
            e.tributacao(),
            DadosNota.de_dict(e.nota()),
            cli,
            e.tomador_documento,
            e.tomador_nome,
            Decimal(e.valor),
            e.descricao,
        )
        try:
            id_dps, xml = preparar_dps(inp, cert)
        except DpsBuildError as exc:
            self._falha(
                e, SefinError(TipoErro.VALIDACAO_LOCAL, "Dados inválidos para a DPS", [MensagemSefin(None, str(exc))])
            )
            return None
        except SefinError as err:
            self._falha(e, err)
            return None
        caminho = arquivos.caminho_dps(amb.value, id_dps)
        caminho.write_bytes(xml)
        with sessao() as s:
            cfg = obter_config(s)
            if cfg.proximo_ndps(amb) != n:  # não deveria ocorrer com um único worker
                raise _Interromper("Contador de numeração alterado durante a emissão; lote interrompido.")
            cfg.avancar_ndps(n, amb)
            cfg.atualizado_em = agora()
            reg = s.get(Emissao, e.id)
            reg.status = "processando"
            reg.serie = serie
            reg.n_dps = n
            reg.id_dps = id_dps
            reg.dps_path = arquivos.relativo(caminho)
            reg.dh_emissao = para_local(dh)
            reg.descricao = inp.descricao  # o texto que foi na nota (variáveis trocadas)
            reg.atualizado_em = agora()
            s.add_all([cfg, reg])
            s.commit()
        log.info("DPS preparada", extra={"id_dps": id_dps, "n_dps": n, "serie": serie})
        return id_dps, xml, inp

    def _retomar(self, e: Emissao, client: SefinClient, **kw) -> ResultadoEmissao:
        xml = arquivos.absoluto(e.dps_path).read_bytes()
        log.warning("retomando emissão que estava em processamento", extra={"id_dps": e.id_dps})
        existente = buscar_nfse_da_dps(client, e.id_dps, xml)
        return existente or enviar_dps(client, e.id_dps, xml, **kw)

    def _sucesso(self, e: Emissao, r: ResultadoEmissao) -> None:
        finalizar_autorizada(e.id, r)

    def _falha(self, e: Emissao, err: SefinError) -> None:
        status = "rejeitada" if err.tipo in (TipoErro.REJEICAO, TipoErro.VALIDACAO_LOCAL) else "erro"
        with sessao() as s:
            reg = s.get(Emissao, e.id)
            reg.status = status
            reg.erro_json = json.dumps(err.as_dict(), ensure_ascii=False)
            reg.tentativas += 1
            reg.atualizado_em = agora()
            s.add(reg)
            _vincular_linha(s, reg)
            s.commit()
        log.warning("emissão %s: %s", status, err, extra={"erro": err.as_dict()})
        webhooks.notificar_emissao(e.id, "nota.rejeitada" if status == "rejeitada" else "nota.erro")
        if err.tipo == TipoErro.AUTENTICACAO:
            raise _Interromper(f"Certificado recusado pela Sefin: {err.resumo}")
        if isinstance(err, NumeracaoEmUso):  # os próximos números provavelmente também já foram usados
            raise _Interromper(
                "A numeração da DPS está atrás da Sefin: outro sistema emitiu com o mesmo CNPJ e série. "
                "Ajuste a série ou a próxima DPS em Configurações."
            )
        if err.tipo in (TipoErro.INDISPONIVEL, TipoErro.AMBIGUO, TipoErro.RESPOSTA_INVALIDA):
            raise _Interromper(f"Sefin Nacional indisponível ou sem resposta confirmada: {err.resumo}")

    def _finalizar_lote(self, lote_id: str, motivo: str | None) -> None:
        with sessao() as s:
            lote = s.get(Lote, lote_id)
            if lote is None:
                return
            pendentes = s.exec(select(Emissao).where(Emissao.lote_id == lote_id, Emissao.status == "pendente")).all()
            for p in pendentes:
                p.status = "nao_enviada"
                p.erro_json = json.dumps(
                    {"tipo": "nao_enviada", "resumo": f"Não enviada: {motivo or 'lote encerrado'}", "mensagens": []},
                    ensure_ascii=False,
                )
                p.atualizado_em = agora()
                s.add(p)
                _vincular_linha(s, p)
            if motivo is None:
                lote.status = "concluido"
            else:
                lote.status = "cancelado" if motivo.startswith("Cancelado") else "interrompido"
                lote.motivo_interrupcao = motivo
            lote.finalizado_em = agora()
            s.add(lote)
            s.commit()
        log.info("lote finalizado", extra={"lote_id": lote_id, "status": lote.status})
        webhooks.notificar_lote(lote_id)


def _vincular_linha(s: Session, e: Emissao) -> None:
    if e.linha_id is None:
        return
    ln = s.get(LinhaTabela, e.linha_id)
    if ln is not None:
        ln.ultima_emissao_id = e.id
        s.add(ln)


def finalizar_autorizada(emissao_id: int, r: ResultadoEmissao) -> Emissao:
    """Grava o XML da NFS-e autorizada e atualiza o registro (o PDF é gerado só no download)."""
    doc = NFSeDoc.from_bytes(r.nfse_xml)
    with sessao() as s:
        e = s.get(Emissao, emissao_id)
        data = e.dh_emissao or agora()
        prestador = doc.emitente_nome or "PRESTADOR"
        base = arquivos.nome_base(data, doc.numero, prestador, e.tomador_nome or "sem tomador", e.valor)
        xml_path = arquivos.caminho_xml(
            e.ambiente, data, base, e.empresa_id, doc.dps("prest/CNPJ") or doc.t("emit/CNPJ")
        )
        xml_path.write_bytes(r.nfse_xml)
        e.status = "autorizada"
        e.chave_acesso = r.chave_acesso
        e.numero_nfse = doc.numero
        e.dh_processamento = doc.data_processamento
        e.xml_path = arquivos.relativo(xml_path)
        e.alertas_json = json.dumps([asdict(a) for a in r.alertas], ensure_ascii=False) if r.alertas else None
        e.erro_json = None
        e.recuperada = r.recuperada
        e.tentativas += r.tentativas
        e.atualizado_em = agora()
        s.add(e)
        _vincular_linha(s, e)
        s.commit()
    log.info(
        "NFS-e registrada",
        extra={"chave": r.chave_acesso, "numero": doc.numero, "recuperada": r.recuperada, "xml": str(xml_path)},
    )
    webhooks.notificar_emissao(emissao_id, "nota.autorizada")
    return e


def verificar_na_sefin(emissao_id: int, client_factory: ClientFactory = _client_padrao) -> Emissao:
    """Para emissões com resultado incerto: consulta a DPS e recupera a NFS-e se existir."""
    with sessao() as s:
        e = s.get(Emissao, emissao_id)
    if e is None:
        raise LoteError("Emissão não encontrada.")
    if not e.id_dps or e.status not in ("erro", "processando"):
        raise LoteError("Só é possível verificar emissões com erro de comunicação que chegaram a ser enviadas.")
    if e.status == "processando":
        with sessao() as s:
            lote = s.get(Lote, e.lote_id) if e.lote_id else None
        if lote is not None and lote.status == "em_andamento":
            raise LoteError("Esta nota ainda está sendo enviada. Aguarde o lote terminar.")
    cert = cert_service.carregar()
    if cert is None:
        raise LoteError("Nenhum certificado carregado.")
    xml = arquivos.absoluto(e.dps_path).read_bytes() if e.dps_path else b""
    outra_nota: NumeracaoEmUso | None = None
    with bind_context(emissao_id=e.id), client_factory(Ambiente(e.ambiente), cert) as client:
        try:
            existente = buscar_nfse_da_dps(client, e.id_dps, xml)
        except NumeracaoEmUso as err:
            existente, outra_nota = None, err
        if existente:
            return finalizar_autorizada(e.id, existente)
    with sessao() as s:
        reg = s.get(Emissao, emissao_id)
        if reg.status != e.status or reg.id_dps != e.id_dps:
            return reg  # mudou durante a consulta (ex.: o worker registrou a nota): não sobrescreve
        if outra_nota is not None:
            reg.status = "rejeitada"
            reg.erro_json = json.dumps(outra_nota.as_dict(), ensure_ascii=False)
        else:
            reg.status = "erro"
            reg.erro_json = json.dumps(
                {
                    "tipo": "nao_encontrada",
                    "resumo": "A Sefin confirmou que esta DPS NÃO gerou NFS-e. É seguro emitir novamente pela tabela.",
                    "mensagens": [],
                },
                ensure_ascii=False,
            )
        reg.atualizado_em = agora()
        s.add(reg)
        s.commit()
    return reg


_worker: EmissionWorker | None = None


def worker() -> EmissionWorker:
    global _worker
    if _worker is None:
        _worker = EmissionWorker()
    return _worker


def definir_worker(w: EmissionWorker | None) -> None:
    """Injeção para testes."""
    global _worker
    _worker = w


def _dt(v: datetime | None) -> str | None:
    return v.isoformat() if v else None
