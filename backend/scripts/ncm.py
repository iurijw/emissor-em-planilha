"""Gera ``src/emissor/data/ncm.json``: os códigos NCM de 8 dígitos vigentes, com uma descrição curta de cada um.

Fonte oficial: a tabela NCM do Portal Único Siscomex (Receita Federal), em JSON:
  https://portalunico.siscomex.gov.br/classif/api/publico/nomenclatura/download/json

Uso (de ``backend/``):
  curl -L -o /tmp/ncm.json "<url acima>"
  python scripts/ncm.py /tmp/ncm.json

Usada na locação de bens móveis (99.04.01): a Sefin recusa NCM que não existe (E0973). Gerar de novo quando a
Receita publicar NCM nova (o ato e a data de vigência ficam em ``fonte``).
"""

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

DESTINO = Path(__file__).resolve().parents[1] / "src/emissor/data/ncm.json"
GENERICOS = re.compile(r"^(outr[oa]s?|outr[oa]s? .{0,25}|de outr.*|.{0,24})$", re.I)


def limpo(txt: str) -> str:
    """Tira os traços de nível ("-- Outros") e as marcas de nota ("<i>...</i>")."""
    txt = re.sub(r"<[^>]+>", "", txt or "")
    return re.sub(r"\s+", " ", re.sub(r"^[\s–-]+", "", txt)).strip().rstrip(":").strip()


def curto(txt: str) -> str:
    """Começo de uma descrição longa (até o primeiro ";", ":" ou "(", no máximo 70 caracteres)."""
    txt = re.split(r"[;:(]", txt)[0].strip().rstrip(".")
    return txt if len(txt) <= 70 else txt[:69].rsplit(" ", 1)[0] + "…"


def main() -> None:
    tabela = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    hoje = date.today()
    desc: dict[str, str] = {}
    for n in tabela["Nomenclaturas"]:
        fim = datetime.strptime(n.get("Data_Fim") or "31/12/9999", "%d/%m/%Y").date()
        if fim < hoje:
            continue
        desc[re.sub(r"\D", "", n["Codigo"])] = limpo(n["Descricao"])
    ncm = {}
    for codigo, texto in sorted(desc.items()):
        if len(codigo) != 8:
            continue
        # Posição (4 dígitos) e subposição (6) resumidas + a folha; o nível de 7 dígitos só quando a folha é
        # genérica ("Outros", "De algodão").
        partes = [curto(desc.get(codigo[:4], ""))]
        for tam in (6, 7):
            nivel = desc.get(codigo[:tam])
            if nivel and (tam == 6 or GENERICOS.match(texto)) and curto(nivel) not in partes and nivel != texto:
                partes.append(curto(nivel))
        partes.append(texto)
        ncm[codigo] = " › ".join(p for p in dict.fromkeys(partes) if p)
    dados = {"fonte": f"{tabela.get('Ato', '')} ({tabela.get('Data_Ultima_Atualizacao_NCM', '')})", "ncm": ncm}
    DESTINO.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(ncm)} NCM -> {DESTINO} ({DESTINO.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
