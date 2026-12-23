"""Cadastro de bens para locação: imóveis (99.03) e equipamentos (bens móveis, 99.04.01).

O que não muda de uma nota para outra (o endereço do imóvel, o NCM do equipamento) fica aqui, com o nome que se digita na
planilha. A linha guarda só o nome (``locacao["nome_bem"]``); os dados entram na conferência e na criação do lote, que
copia tudo para a nota, então mudar o cadastro depois não muda nota na fila nem emitida.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sqlmodel import Session, select

from emissor.db import Bem, LinhaTabela, agora
from emissor.nfse import bens_moveis, codes
from emissor.nfse import locacao as loc_imovel
from emissor.nfse.models import limpar_texto
from emissor.services import tabela as tabela_service

IMOVEL = "imovel"
EQUIPAMENTO = "equipamento"
TIPOS = {IMOVEL: "Imóvel", EQUIPAMENTO: "Equipamento"}
CHAVE = loc_imovel.NOME_BEM
MAX_NOME = 80

# O que identifica o bem: com o nome do cadastro na linha, vem só daqui (nunca misturado com o que ficou na linha).
IDENTIFICACAO = {
    IMOVEL: loc_imovel.CAMPOS_IMOVEL,
    EQUIPAMENTO: ("ncm", "bem"),
}
# O que o cadastro sugere, mas a linha pode trocar.
PADROES = {IMOVEL: ("p_copropriedade",), EQUIPAMENTO: ()}
_LIMITES = {
    "logradouro": 255,
    "numero": 60,
    "complemento": 156,
    "bairro": 60,
    "insc_imob_fisc": 30,
    "bem": bens_moveis.MAX_DESCRICAO,
}
_ROTULOS = {"logradouro": "Endereço", "numero": "Número", "complemento": "Complemento", "bairro": "Bairro"} | {
    "insc_imob_fisc": "Inscrição imobiliária",
    "bem": "Descrição na nota",
}


class BemError(ValueError):
    def __init__(self, mensagem: str, detalhes: list[str] | None = None, status: int = 400):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.detalhes = detalhes or []
        self.status = status


def chave_nome(nome: str) -> str:
    """Nome para comparar: sem acento, sem caixa e sem espaço repetido."""
    return tabela_service._norm(nome)


def tipo_do_servico(c_trib_nac: str | None) -> str | None:
    if codes.eh_bens_moveis(c_trib_nac):
        return EQUIPAMENTO
    return IMOVEL if codes.eh_locacao(c_trib_nac) else None


def validar(tipo: str, nome: str, dados: dict) -> tuple[str, dict]:
    """(nome, dados) limpos; ``BemError`` com o que falta ou o que a Sefin recusaria."""
    if tipo not in TIPOS:
        raise BemError("Tipo do bem inválido: use imovel ou equipamento.")
    nome = re.sub(r"\s+", " ", limpar_texto(nome) or "").strip()
    erros = []
    if not nome:
        erros.append("Informe o nome que você vai digitar na planilha.")
    elif len(nome) > MAX_NOME:
        erros.append(f"Nome com {len(nome)} caracteres (máximo {MAX_NOME}).")
    elif ";" in nome:
        erros.append("O nome não pode ter ponto e vírgula: na planilha ele separa os bens de uma mesma nota.")
    limpo = {k: v for k, v in (loc_imovel.limpar(dados) or {}).items() if k in IDENTIFICACAO[tipo] + PADROES[tipo]}
    for campo, maximo in _LIMITES.items():
        if len(limpo.get(campo, "")) > maximo:
            erros.append(f"{_ROTULOS[campo]} com {len(limpo[campo])} caracteres (máximo {maximo}).")
    if tipo == IMOVEL:
        if limpo.get("cep"):
            limpo["cep"] = re.sub(r"\D", "", limpo["cep"])
        if limpo.get("c_mun") and not codes.municipio(limpo["c_mun"]):
            erros.append(f"Código IBGE de município inválido: {limpo['c_mun']}.")
        erros += loc_imovel.erros_unidade(limpo)
        if p := limpo.get("p_copropriedade"):
            v = loc_imovel._dec(p)
            if v is None or not 0 < v <= 100:
                erros.append("A sua parte no imóvel vai de 0,01% a 100% (E0940).")
            elif v == 100:
                del limpo["p_copropriedade"]  # 100% é o padrão
    else:
        if ";" in limpo.get("ncm", ""):
            erros.append("Um NCM por bem: cadastre cada equipamento separado.")
        else:
            erros += bens_moveis.bens(limpo | {"bem": limpo.get("bem", "").replace(";", ",")})[1]
        if limpo.get("ncm"):
            limpo["ncm"] = re.sub(r"[\s.-]", "", limpo["ncm"])
        if limpo.get("bem"):
            limpo["bem"] = limpo["bem"].replace(";", ",")
    if erros:
        raise BemError("O bem não foi salvo.", erros)
    return nome, limpo


def listar(s: Session) -> list[Bem]:
    return sorted(s.exec(select(Bem)), key=lambda b: (b.tipo != IMOVEL, chave_nome(b.nome)))


def usos(s: Session, bens: list[Bem]) -> dict[int, int]:
    """Quantas linhas da planilha usam cada bem (por id)."""
    por_nome: dict[str, int] = {}
    for ln in s.exec(select(LinhaTabela).where(LinhaTabela.locacao_json.is_not(None))):  # type: ignore[union-attr]
        for n in {chave_nome(x) for x in _nomes((ln.locacao() or {}).get(CHAVE))}:
            por_nome[n] = por_nome.get(n, 0) + 1
    return {b.id: por_nome.get(chave_nome(b.nome), 0) for b in bens}


def salvar(
    s: Session, tipo: str, nome: str, dados: dict, bem_id: int | None = None, existentes: list[Bem] | None = None
) -> Bem:
    """Cria ou altera. O nome é único na empresa (também entre os tipos). Trocar o nome troca nas linhas da planilha."""
    nome, limpo = validar(tipo, nome, dados)
    existentes = existentes if existentes is not None else list(s.exec(select(Bem)))
    atual = next((b for b in existentes if b.id == bem_id), None) if bem_id is not None else None
    if bem_id is not None and atual is None:
        raise BemError("Bem não encontrado. Recarregue a página.", status=404)
    if any(b.id != bem_id and chave_nome(b.nome) == chave_nome(nome) for b in existentes):
        raise BemError(
            f"Já existe um bem chamado “{nome}”.", ["Escolha outro nome: é por ele que a planilha acha o bem."]
        )
    if atual is None:
        atual = Bem(tipo=tipo, nome=nome)
    elif atual.nome != nome:
        _renomear_nas_linhas(s, atual.nome, nome)
    atual.tipo, atual.nome = tipo, nome
    atual.dados_json = json.dumps(limpo, ensure_ascii=False)
    atual.atualizado_em = agora()
    s.add(atual)
    s.flush()
    return atual


def _nomes(texto: str | None) -> list[str]:
    return [n.strip() for n in (texto or "").split(";") if n.strip()]


def _renomear_nas_linhas(s: Session, de: str, para: str) -> None:
    alvo = chave_nome(de)
    for ln in s.exec(select(LinhaTabela).where(LinhaTabela.locacao_json.is_not(None))):  # type: ignore[union-attr]
        loc = ln.locacao() or {}
        nomes = _nomes(loc.get(CHAVE))
        if not any(chave_nome(n) == alvo for n in nomes):
            continue
        loc[CHAVE] = "; ".join(para if chave_nome(n) == alvo else n for n in nomes)
        ln.locacao_json = json.dumps(loc, ensure_ascii=False)
        s.add(ln)


class Cadastro:
    """Os bens da empresa, lidos uma vez, para completar as linhas da planilha."""

    def __init__(self, s: Session):
        self._bens = {chave_nome(b.nome): b for b in s.exec(select(Bem))}

    def completar(self, loc: dict | None, c_trib_nac: str | None) -> tuple[dict | None, list[str]]:
        """(locação com os dados do cadastro, erros). Sem nome de bem na linha, ela volta como está."""
        tipo = tipo_do_servico(c_trib_nac)
        nomes = _nomes((loc or {}).get(CHAVE))
        if loc is None or not nomes or tipo is None:
            return loc, []
        resto = {k: v for k, v in loc.items() if k != CHAVE}
        digitados = [k for k in IDENTIFICACAO[tipo] if resto.get(k)]
        if digitados:
            o_que = "o endereço ou o CIB" if tipo == IMOVEL else "o NCM ou a descrição"
            return resto, [
                f"A linha tem “{'; '.join(nomes)}” do cadastro e também {o_que} digitado: deixe só um dos dois."
            ]
        if tipo == IMOVEL and len(nomes) > 1:
            return resto, ["Um imóvel por nota: separe os imóveis em linhas diferentes."]
        achados, erros = [], []
        for n in nomes:
            b = self._bens.get(chave_nome(n))
            if b is None:
                erros.append(f"“{n}” não está no cadastro de bens. Cadastre em Bens ou escolha um da lista.")
            elif b.tipo != tipo:
                erros.append(
                    f"“{b.nome}” está cadastrado como {TIPOS[b.tipo].lower()}, e esta aba é de locação de "
                    f"{'imóveis' if tipo == IMOVEL else 'bens móveis'}."
                )
            else:
                achados.append(b)
        if erros:
            return resto, erros
        if tipo == IMOVEL:
            return {**achados[0].dados(), **resto}, []
        dados = [b.dados() for b in achados]
        return {
            **resto,
            "ncm": "; ".join(d.get("ncm", "") for d in dados),
            # Descrição vazia usa a da tabela NCM (bens_moveis.bens).
            "bem": "; ".join(d.get("bem") or bens_moveis.descricao_curta(d.get("ncm")) for d in dados),
        }, []


# --- importação do cadastro -----------------------------------------------------------------------

# Título da coluna → chave. Os mesmos títulos da planilha das notas também valem ("CEP do imóvel", "NCM do bem"...).
COLUNAS = {
    "nome": "Nome na planilha",
    "tipo": "Tipo",
    "cep": "CEP",
    "logradouro": "Endereço",
    "numero": "Número",
    "complemento": "Complemento",
    "bairro": "Bairro",
    "c_mun": "Município",
    "p_copropriedade": "Sua parte (%)",
    "insc_imob_fisc": "Inscrição imobiliária",
    "c_cib": "CIB",
    "ncm": "NCM",
    "bem": "Descrição na nota",
}
_SINONIMOS = {
    "nome": ("nome", "nome do bem", "apelido", "imovel", "equipamento"),
    "logradouro": ("logradouro", "rua"),
    "numero": ("no", "n", "nro"),
    "c_mun": ("cidade", "municipio/uf", "codigo ibge", "ibge"),
    "bem": ("descricao", "descricao do equipamento"),
}


@dataclass
class ResultadoImportacao:
    criados: int = 0
    alterados: int = 0
    avisos: list[str] = field(default_factory=list)


def _municipio(texto: str) -> str | None:
    """Código IBGE a partir do código ou de "Nome / UF" (também "Nome - UF"); None se não reconhecer."""
    t = texto.strip()
    if re.fullmatch(r"\d{7}", t):
        return t if codes.municipio(t) else None
    m = re.fullmatch(r"(.+?)\s*[/,(-]\s*([A-Za-z]{2})\)?", t)
    return codes.codigo_municipio(m[1], m[2].upper()) if m else None


def importar(s: Session, nome_arquivo: str, conteudo: bytes) -> ResultadoImportacao:
    """Uma linha por bem; o nome que já existe é atualizado. Linha com erro fica de fora, com aviso."""
    linhas = [r for r in tabela_service.ler_linhas(nome_arquivo, conteudo) if any(str(c or "").strip() for c in r)]
    if not linhas:
        raise BemError("O arquivo está vazio.")
    aceitos = {
        campo: {
            chave_nome(x)
            for x in (
                titulo,
                *_SINONIMOS.get(campo, ()),
                *(loc_imovel.SINONIMOS | bens_moveis.SINONIMOS).get(campo, ()),
                (loc_imovel.CAMPOS | bens_moveis.CAMPOS).get(campo, titulo),
            )
        }
        - ({"imovel", "equipamento"} if campo in ("logradouro", "bem") else set())
        for campo, titulo in COLUNAS.items()
    }
    mapa: dict[str, int] = {}
    for i, titulo in enumerate(linhas[0]):
        for campo, nomes in aceitos.items():
            if campo not in mapa and chave_nome(titulo) in nomes:
                mapa[campo] = i
                break
    if "nome" not in mapa or not ({"cep", "c_cib", "ncm"} & set(mapa)):
        raise BemError(
            "Não encontrei as colunas do cadastro.",
            ["A primeira linha precisa ter os títulos: Nome na planilha e CEP (imóvel) ou NCM (equipamento)."],
        )
    existentes = list(s.exec(select(Bem)))
    por_nome = {chave_nome(b.nome): b for b in existentes}
    res = ResultadoImportacao()
    for n, row in enumerate(linhas[1:], start=2):
        dados = {}
        for campo, i in mapa.items():
            v = row[i] if i < len(row) else None
            if campo in ("cep", "ncm") and isinstance(v, int | float):
                v = f"{int(v):08d}"  # o Excel tira o zero à esquerda
            dados[campo] = tabela_service._sem_apostrofo(tabela_service._texto_celula(v))
        nome, tipo_txt = dados.pop("nome"), chave_nome(dados.pop("tipo", ""))
        if tipo_txt:
            tipo = IMOVEL if tipo_txt.startswith("im") else EQUIPAMENTO
        else:
            tipo = EQUIPAMENTO if dados.get("ncm") else IMOVEL
        if dados.get("c_mun") and tipo == IMOVEL:
            municipio = _municipio(dados["c_mun"])
            if municipio is None:
                res.avisos.append(f"Linha {n}: município {dados['c_mun']!r} não reconhecido (use Nome / UF).")
                continue
            dados["c_mun"] = municipio
        atual = por_nome.get(chave_nome(nome))
        try:
            b = salvar(s, tipo, nome, dados, atual.id if atual else None, existentes if atual else [])
        except BemError as e:
            res.avisos.append(f"Linha {n}: {' '.join(e.detalhes or [e.mensagem])}")
            continue
        por_nome[chave_nome(b.nome)] = b
        if atual:
            res.alterados += 1
        else:
            existentes.append(b)
            res.criados += 1
    return res
