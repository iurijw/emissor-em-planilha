"""Erros da Sefin Nacional normalizados para exibição ao usuário.

A API devolve erros em formatos variados (``erros``/``erro``/lista/``codigo``+``mensagem``,
com chaves em maiúsculas ou minúsculas). Tudo vira ``MensagemSefin``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class TipoErro(StrEnum):
    VALIDACAO_LOCAL = "validacao_local"  # nem chegou a ser enviado
    REJEICAO = "rejeicao"  # Sefin analisou e recusou
    AUTENTICACAO = "autenticacao"  # certificado recusado no mTLS / sem permissão
    INDISPONIVEL = "indisponivel"  # 5xx, 429, falha de conexão: não processado
    AMBIGUO = "ambiguo"  # pode ter sido processado (timeout de leitura etc.)
    RESPOSTA_INVALIDA = "resposta_invalida"


@dataclass
class MensagemSefin:
    codigo: str | None
    descricao: str
    complemento: str | None = None
    dica: str | None = None

    def texto(self) -> str:
        partes = [f"[{self.codigo}] " if self.codigo else "", self.descricao]
        if self.complemento:
            partes.append(f" — {self.complemento}")
        return "".join(partes)


@dataclass(eq=False)
class SefinError(Exception):
    tipo: TipoErro
    resumo: str
    mensagens: list[MensagemSefin] = field(default_factory=list)
    http_status: int | None = None
    corpo: str | None = None
    # tpAmb de onde veio a resposta ("1" produção, "2" homologação); None = não veio da Sefin
    ambiente: str | None = None

    def __post_init__(self) -> None:
        super().__init__(self.resumo)

    def __str__(self) -> str:
        detalhes = "; ".join(m.texto() for m in self.mensagens)
        return f"{self.resumo}: {detalhes}" if detalhes else self.resumo

    @property
    def pode_ter_sido_processada(self) -> bool:
        return self.tipo == TipoErro.AMBIGUO

    @property
    def transitorio(self) -> bool:
        return self.tipo in (TipoErro.INDISPONIVEL, TipoErro.AMBIGUO)

    @property
    def indica_duplicidade(self) -> bool:
        texto = " ".join(m.texto().lower() for m in self.mensagens)
        return any(k in texto for k in ("já existe", "ja existe", "duplic", "já foi", "ja foi"))

    def as_dict(self) -> dict[str, Any]:
        d = {
            "tipo": self.tipo.value,
            "resumo": self.resumo,
            "http_status": self.http_status,
            "mensagens": [asdict(m) for m in self.mensagens],
        }
        return com_aviso_homologacao(d, self.ambiente)


# A Produção Restrita usa um cadastro de contribuintes (CNC) próprio, que a maioria das prefeituras não mantém
# atualizado: inscrição municipal, estabelecimento no município e situação da empresa costumam faltar ou estar
# desatualizados. Recusas desse tipo (ex.: E0120, E0084) podem não acontecer em produção.
AVISO_HOMOLOGACAO = (
    "Esta recusa veio da homologação (Produção Restrita), o ambiente de testes do governo. O cadastro das empresas "
    "nesse ambiente costuma estar incompleto ou desatualizado, então recusas sobre o cadastro do prestador "
    "(inscrição municipal, estabelecimento no município, situação do CNPJ) podem não acontecer em produção, que usa "
    "o cadastro da prefeitura. Recusas sobre os dados da nota (serviço, valores, tomador) acontecem nos dois "
    "ambientes."
)


def com_dicas_atuais(erro: dict[str, Any]) -> dict[str, Any]:
    """Troca a dica gravada pela atual nos códigos conhecidos (emissões gravadas antes de a dica existir)."""
    mensagens = erro.get("mensagens") or []
    if not any((m.get("codigo") or "").upper() in _DICAS_CODIGO for m in mensagens if isinstance(m, dict)):
        return erro
    novas = [
        m | {"dica": _DICAS_CODIGO[m["codigo"].upper()]}
        if isinstance(m, dict) and (m.get("codigo") or "").upper() in _DICAS_CODIGO
        else m
        for m in mensagens
    ]
    return erro | {"mensagens": novas}


def com_aviso_homologacao(erro: dict[str, Any], ambiente: str | None) -> dict[str, Any]:
    """Acrescenta ``aviso`` a uma recusa da Sefin na homologação (também nas emissões já gravadas)."""
    if ambiente == "2" and erro.get("tipo") == TipoErro.REJEICAO.value and not erro.get("aviso"):
        return erro | {"aviso": AVISO_HOMOLOGACAO}
    return erro


# Dicas por código conhecido (confirmado em documentação/comunidade).
_DICAS_CODIGO = {
    "E0014": "Este número de DPS já gerou uma NFS-e. Se não foi por este sistema, outro sistema emite com o mesmo "
    "CNPJ e série: use uma série só para este sistema ou ajuste a próxima DPS em Configurações.",
    "E0312": "A prefeitura do município de incidência do ISS não tem este código de tributação nacional na lista de "
    "serviços dela no Sistema Nacional. Em Configurações → Tributações, procure o serviço pela descrição: a tela "
    "consulta a prefeitura e avisa se o código não está cadastrado. Na dúvida, confirme o código com a contabilidade "
    "ou com a prefeitura.",
    "E0314": "A prefeitura não tem este código de tributação municipal (os 3 dígitos depois do código nacional, "
    "como o 001 de 06.04.01.001) no Sistema Nacional, na competência da nota. Em Configurações → Tributações, confira "
    "o código municipal com a contabilidade ou com a prefeitura (a tela consulta a prefeitura e avisa se ele não "
    "existe); se a prefeitura não usa código municipal, deixe-o em branco. Na homologação o cadastro das prefeituras "
    "pode ser diferente do de produção.",
    "E0120": "Apague a inscrição municipal em Configurações → Dados da empresa e emita de novo: o cadastro nacional "
    "(CNC) do município não tem a inscrição desta empresa, e assim a Sefin só aceita a nota sem ela. É comum na "
    "homologação, que tem um cadastro próprio e incompleto. Se em produção a prefeitura exigir a inscrição na nota, "
    "peça a ela que complete o cadastro da empresa no Sistema Nacional.",
    "E0116": "A prefeitura não liberou a emissão desta empresa no Sistema Nacional da NFS-e. Se a inscrição municipal "
    "está vazia em Configurações → Dados da empresa, preencha igual ao cadastro da prefeitura (só os números, sem "
    "pontos) e emita de novo. Se ela já está preenchida e certa, a recusa vem do cadastro da prefeitura no sistema "
    "nacional, não da nota: alguns municípios só liberam o MEI e o Simples Nacional (em São Paulo, por exemplo, quem "
    "está fora do Simples continua emitindo pela Nota Fiscal Paulistana). Nesse caso, pergunte à prefeitura se ela "
    "habilita a empresa no emissor nacional; até lá, a nota não passa.",
    "E1235": "A Sefin recusou o XML pelo leiaute (o sistema confere o leiaute antes de enviar, então a Sefin pode "
    "estar usando uma versão diferente). Baixe o arquivo de diagnóstico em Configurações e envie ao suporte.",
    "E0084": "O cadastro nacional (CNC) não tem um estabelecimento deste CNPJ no município emissor. Confira o "
    "município da empresa em Configurações → Dados da empresa. Na homologação esse cadastro costuma estar "
    "incompleto e o erro pode não acontecer em produção; se acontecer em produção, procure a prefeitura para "
    "atualizar o cadastro da empresa no Sistema Nacional.",
    "E0010": "A série não pertence à faixa do canal de emissão. Para sistema próprio use série entre 1 e 49999 "
    "(Configurações → Série).",
    # Eventos (cancelamento) — Anexo II do leiaute.
    "E0621": "Com ISS retido no Simples (ISS apurado pelo Simples), a alíquota é obrigatória: informe a alíquota "
    "efetiva do mês na tributação da aba (a emissão pergunta antes de enviar).",
    "E0625": "Sem retenção, a alíquota do ISS não pode ir na nota: confira a retenção do ISS na tributação.",
    "E0617": "O município define a alíquota do ISS: confira o regime do prestador e a retenção nas configurações.",
    "E0635": "O município define a alíquota do ISS: confira o regime de apuração do Simples nas configurações.",
    "E0237": "Com ISS retido pelo tomador, a nota precisa do endereço do cliente: complete o cadastro em Clientes.",
    "E0712": "Optante do Simples (ME/EPP) precisa do percentual aproximado de tributos do Simples na tributação.",
    "E0713": "Prestador fora do Simples: informe os tributos aproximados federais, estaduais e municipais (%) na "
    "tributação, no lugar do percentual do Simples.",
    "E0720": "A retenção escolhida em PIS/COFINS diz que a CSLL não é retida: apague o percentual de CSLL retida.",
    "E0724": "A retenção escolhida em PIS/COFINS inclui a CSLL: informe o percentual de CSLL retida na tributação.",
    "E0822": "O prazo que o município dá para cancelar a nota já passou. Fora do prazo, peça a "
    "“Solicitação de Análise Fiscal para Cancelamento” no Portal Nacional da NFS-e ou procure a prefeitura.",
    "E0823": "O valor da nota passa do limite que o município permite cancelar direto. Peça a análise fiscal "
    "para cancelamento no Portal Nacional da NFS-e ou procure a prefeitura.",
    "E0824": "O município não permite cancelar direto nota sem tomador identificado. Procure a prefeitura.",
    "E0827": "A nota já tem tributos recolhidos vinculados e o município não permite cancelá-la. Procure a prefeitura.",
    "E0831": "O cancelamento deve ser pedido ao sistema que gerou a nota (ex.: emissor próprio da prefeitura).",
    "E0840": "A nota já tem um evento que impede o cancelamento (já cancelada, substituída ou bloqueada). "
    "Use “Atualizar situação” para trazer o estado atual do Ambiente Nacional.",
    "E0812": "O CNPJ do autor do cancelamento precisa ser o mesmo do certificado digital carregado.",
    "E0813": (
        "O autor do cancelamento precisa ser a empresa que emitiu a nota. Por procuração, confira em Configurações → "
        'Empresas se o CNPJ da empresa está certo e use "Conferir procuração".'
    ),
    "E1831": "A nota não foi encontrada no Ambiente Nacional. Confira se ela é deste ambiente (homologação/produção).",
    "E1843": "Data/hora do pedido posterior à da Sefin: confira o relógio do servidor (data, hora e fuso).",
    "E1845": "O ambiente do pedido (homologação/produção) é diferente do ambiente da nota.",
    "E1805": "Este evento já foi registrado antes (pedido em duplicidade).",
    "E0802": "Este evento já foi registrado antes (pedido em duplicidade).",
}

# Texto curto para a tela: o que houve (``titulo``) e o que fazer (``acao``), uma frase cada. A descrição da Sefin e a
# dica longa continuam na mensagem (a tela mostra em "Mais detalhes"). Só para a tela: a API pública não muda.
_CURTOS_CODIGO: dict[str, tuple[str, str]] = {
    "E0014": ("Este número de DPS já gerou outra nota", "Use uma série só para este sistema ou ajuste a próxima DPS."),
    "E0010": ("Série fora da faixa de sistema próprio", "Use uma série entre 1 e 49999 em Configurações."),
    "E0084": ("A empresa não tem estabelecimento no município", "Confira o município em Dados da empresa."),
    "E0116": (
        "A prefeitura não liberou esta empresa",
        "Confira a inscrição municipal; se estiver certa, fale com a prefeitura.",
    ),
    "E0120": ("Inscrição municipal não encontrada", "Apague a inscrição em Dados da empresa e emita de novo."),
    "E0237": ("Falta o endereço do cliente", "Com ISS retido a nota exige o endereço: complete o cadastro."),
    "E0240": ("CEP do cliente não existe", "Corrija o CEP no cadastro do cliente."),
    "E0312": ("A prefeitura não tem este serviço", "Confira o código do serviço na tributação."),
    "E0314": (
        "A prefeitura não tem este código municipal",
        "Confira o código municipal na tributação ou deixe-o em branco.",
    ),
    "E0621": ("Falta a alíquota do ISS retido", "Informe a alíquota efetiva do mês na tributação."),
    "E0625": ("Alíquota do ISS sem retenção", "Confira a retenção do ISS na tributação."),
    "E0617": ("A alíquota do ISS é do município", "Confira o regime e a retenção nas configurações."),
    "E0635": ("A alíquota do ISS é do município", "Confira o regime de apuração do Simples."),
    "E0712": ("Falta o % de tributos do Simples", "Preencha o valor aproximado dos tributos na tributação."),
    "E0713": ("Faltam os % aproximados de tributos", "Preencha federais, estaduais e municipais na tributação."),
    "E0720": ("CSLL retida não cabe nesta retenção", "Apague o percentual de CSLL retida."),
    "E0724": ("Falta a CSLL retida", "Informe o percentual de CSLL retida na tributação."),
    "E1235": ("A Sefin recusou o leiaute do XML", "Baixe o diagnóstico em Configurações e envie ao suporte."),
    "E0822": ("Prazo para cancelar já passou", "Peça a análise fiscal no Portal Nacional ou à prefeitura."),
    "E0823": (
        "Valor acima do que dá para cancelar direto",
        "Peça a análise fiscal no Portal Nacional ou à prefeitura.",
    ),
    "E0840": ("A nota já foi cancelada ou substituída", "Use “Atualizar situação” para ver o estado atual."),
}


def com_textos_curtos(erro: dict[str, Any] | None) -> dict[str, Any] | None:
    """Acrescenta ``titulo`` e ``acao`` às mensagens de códigos conhecidos (para a tela)."""
    if not erro or not erro.get("mensagens"):
        return erro
    novas = []
    for m in erro["mensagens"]:
        curto = _CURTOS_CODIGO.get((m.get("codigo") or "").upper()) if isinstance(m, dict) else None
        novas.append(m | {"titulo": curto[0], "acao": curto[1]} if curto else m)
    return erro | {"mensagens": novas}


# Dicas por palavra-chave, para códigos ainda não mapeados.
_DICAS_TEXTO = [
    (
        ("forbidden", "access is denied", "acesso negado", "não autorizado"),
        "A Sefin recusou o certificado. Confira se é um e-CNPJ A1 ICP-Brasil válido, do mesmo CNPJ do prestador, "
        "e se a empresa está habilitada no ambiente escolhido (homologação ou produção).",
    ),
    (
        ("certificado",),
        "Verifique se o certificado A1 carregado é da empresa emitente e está válido (Configurações → Certificado).",
    ),
    (("assinatura",), "Problema na assinatura digital do XML. Envie o arquivo de diagnóstico para suporte."),
    (("série", "serie"), "Confira a série configurada (faixa 1–49999 para sistema próprio)."),
    (("data de emissão", "dhemi", "data/hora"), "Confira se o relógio do servidor está correto (data, hora e fuso)."),
    (
        ("competência", "dcompet"),
        "Confira a competência da nota (coluna Competência; em branco é o dia da emissão) e o relógio do servidor.",
    ),
    (("tomador",), "Revise o cadastro do cliente (CNPJ/CPF, nome e endereço) em Clientes."),
    (("cep",), "Revise o CEP do endereço do cliente em Clientes."),
    (
        ("inscrição municipal", "inscricao municipal", "im do prestador", "a im deve"),
        "Confira a inscrição municipal em Configurações → Dados da empresa (prestador) ou no cadastro do cliente.",
    ),
    (("município", "municipio"), "Revise o código IBGE do município (cliente ou configurações)."),
    (
        ("simples nacional", "opsimpnac", "regaptribsn"),
        "Confira o regime do Simples Nacional nas configurações fiscais.",
    ),
    (
        ("código de tributação", "ctribnac", "nbs"),
        "Confira o código de tributação nacional/NBS nas configurações fiscais.",
    ),
    (
        ("alíquota", "aliquota"),
        "Alíquota definida pelo município; confira a parametrização municipal ou as configurações.",
    ),
    (("convênio", "convenio", "conveniado"), "O município precisa estar conveniado ao Sistema Nacional NFS-e."),
]


# Validação local do leiaute (XSD): a mensagem começa pelo campo do XML ("cTribMun: ..."); aqui vira onde corrigir.
_DICAS_XSD = [
    (
        ("ctribmun",),
        "O Código de Tributação Municipal tem só 3 dígitos (ex.: 001), sem o código nacional na frente. "
        "Corrija em Configurações → Tributações.",
    ),
    (("ctribnac",), "Escolha o Código de Tributação Nacional pela busca em Configurações → Tributações."),
    (("cnbs",), "Escolha o código NBS da lista do serviço em Configurações → Tributações."),
    (("xdescserv",), "Revise a descrição do serviço na tabela (não pode ficar vazia nem passar de 2.000 caracteres)."),
    (
        ("xnome",),
        "Revise o nome do cliente na tabela ou em Clientes (não pode ficar vazio nem passar de 300 caracteres).",
    ),
    (
        ("im",),
        "Revise a inscrição municipal (só números e letras, até 15 caracteres) em Configurações → Dados da empresa "
        "ou no cliente.",
    ),
    (("cep",), "Revise o CEP do cliente em Clientes (8 dígitos)."),
    (("xlgr", "nro", "xbairro", "xcpl"), "Revise o endereço do cliente em Clientes."),
    (("fone",), "Revise o telefone (só números, com DDD) em Configurações → Dados da empresa ou no cliente."),
    (("email",), "Revise o e-mail em Configurações → Dados da empresa ou no cliente."),
    (("cnpj", "cpf"), "Revise o CNPJ/CPF do cliente na tabela."),
    (("vserv", "vliq", "vbc"), "Revise o valor da linha na tabela (maior que zero, com até 2 casas decimais)."),
    (
        ("paliq", "ptottribsn", "ptottribfed", "ptottribest", "ptottribmun", "vretcp", "vretirrf", "vretcsll"),
        "Revise as alíquotas e retenções em Configurações → Tributações.",
    ),
]


def dica_xsd(texto: str) -> str:
    campo = texto.split(":", 1)[0].strip().lower() if ":" in texto else ""
    for campos, dica in _DICAS_XSD:
        if campo in campos:
            return dica
    return "Baixe o arquivo de diagnóstico em Configurações e envie ao suporte: um campo da nota está fora do leiaute."


def dica_para(codigo: str | None, texto: str) -> str | None:
    if codigo and codigo.upper() in _DICAS_CODIGO:
        return _DICAS_CODIGO[codigo.upper()]
    t = texto.lower()
    for chaves, dica in _DICAS_TEXTO:
        if any(k in t for k in chaves):
            return dica
    return None


def _ci(d: dict, *nomes: str) -> Any:
    """Busca chave ignorando maiúsculas/minúsculas."""
    lower = {k.lower(): v for k, v in d.items()} if isinstance(d, dict) else {}
    for n in nomes:
        if n.lower() in lower and lower[n.lower()] not in (None, ""):
            return lower[n.lower()]
    return None


def _mensagem(item: Any) -> MensagemSefin:
    if isinstance(item, str):
        return MensagemSefin(codigo=None, descricao=item, dica=dica_para(None, item))
    codigo = _ci(item, "codigo", "code", "cod")
    descricao = _ci(item, "descricao", "mensagem", "message", "descricaoErro", "detail", "title") or json.dumps(
        item, ensure_ascii=False
    )
    complemento = _ci(item, "complemento", "correcao", "detalhe")
    codigo = str(codigo) if codigo is not None else None
    return MensagemSefin(
        codigo=codigo,
        descricao=str(descricao),
        complemento=str(complemento) if complemento else None,
        dica=dica_para(codigo, f"{descricao} {complemento or ''}"),
    )


def extrair_mensagens(corpo: Any) -> list[MensagemSefin]:
    """Extrai mensagens de erro/alerta de qualquer formato conhecido."""
    if corpo is None:
        return []
    if isinstance(corpo, list):
        return [_mensagem(i) for i in corpo]
    if isinstance(corpo, dict):
        for chave in ("erros", "erro", "errors", "error", "mensagens"):
            v = _ci(corpo, chave)
            if v:
                return extrair_mensagens(v if isinstance(v, list) else [v])
        if _ci(corpo, "codigo", "mensagem", "descricao", "message", "title"):
            return [_mensagem(corpo)]
    if isinstance(corpo, str) and corpo.strip():
        texto = texto_de_html(corpo) if _parece_html(corpo) else corpo.strip()
        return [MensagemSefin(codigo=None, descricao=texto[:2000], dica=dica_para(None, texto))]
    return []


def _parece_html(s: str) -> bool:
    inicio = s.lstrip()[:200].lower()
    return inicio.startswith("<!doctype html") or inicio.startswith("<html") or "<body" in s[:2000].lower()


def texto_de_html(html: str) -> str:
    """Páginas de erro do servidor web (ex.: IIS 403) viram texto legível.

    Prioriza título e cabeçalhos (h1-h3); ignora CSS/JS.
    """
    import html as html_mod
    import re

    sem_script = re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", " ", html)
    partes = []
    for tag in ("title", "h1", "h2", "h3"):
        for m in re.findall(rf"(?is)<{tag}[^>]*>(.*?)</{tag}>", sem_script):
            t = " ".join(html_mod.unescape(re.sub(r"<[^>]+>", " ", m)).split())
            if t and t not in partes and t.lower() not in ("server error",):
                partes.append(t)
    if not partes:
        partes = [" ".join(html_mod.unescape(re.sub(r"<[^>]+>", " ", sem_script)).split())]
    return " — ".join(partes)


def extrair_alertas(corpo: Any) -> list[MensagemSefin]:
    if isinstance(corpo, dict):
        v = _ci(corpo, "alertas", "alerts")
        if v:
            return [_mensagem(i) for i in (v if isinstance(v, list) else [v])]
    return []
