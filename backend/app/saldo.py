"""Saldo do planejamento x lançamentos que ainda vão virar processo no UAU.

Função pura (sem I/O): recebe as linhas pendentes das gravações e o planejamento de cada obra
(uau.planejamento_obra) e devolve, por destino (empresa, obra, produto, contrato, vínculo, item, serviço e mês),
o saldo do mês, o valor necessário e quanto falta inserir no planejamento.
"""
from typing import Any, Dict, Iterable, List, Optional, Tuple

# Destino de planejamento de uma linha da IMPORTAÇÃO.
CHAVE_DESTINO = ("EMPRESA", "OBRA", "PRODUTO", "CONTRATO", "INSUMO", "ITEMPL", "SERVICO", "MESPL")


def mes_uau(mespl: Any) -> Optional[str]:
    """MESPL da linha ("2026-12-01") no formato do planejamento da UAU ("12/2026")."""
    texto = str(mespl or "")
    return f"{texto[5:7]}/{texto[:4]}" if len(texto) >= 7 and texto[4] == "-" else None


def _texto(valor: Any) -> str:
    return "" if valor is None else str(valor).strip().upper()


def agrupar(linhas: Iterable[Dict[str, Any]]) -> Tuple[Dict[tuple, Dict[str, Any]], List[Dict[str, Any]]]:
    """Soma o VALOR das linhas por destino. Linhas sem algum campo do destino ficam de fora (sem_destino)."""
    destinos: Dict[tuple, Dict[str, Any]] = {}
    sem_destino: List[Dict[str, Any]] = []
    for l in linhas:
        if any(l.get(c) in (None, "") for c in CHAVE_DESTINO):
            sem_destino.append(l)
            continue
        chave = (int(l["EMPRESA"]), _texto(l["OBRA"]), int(l["PRODUTO"]), int(l["CONTRATO"]), _texto(l["INSUMO"]),
                 str(l["ITEMPL"]).strip(), _texto(l["SERVICO"]), mes_uau(l["MESPL"]))
        d = destinos.setdefault(chave, {"necessario": 0.0, "linhas": 0, "gravacoes": set(), "descricao_obra": None})
        d["necessario"] += float(l.get("VALOR") or 0)
        d["linhas"] += 1
        if l.get("_gravacao"):
            d["gravacoes"].add(l["_gravacao"])
        d["descricao_obra"] = d["descricao_obra"] or l.get("_descricao_obra")
    return destinos, sem_destino


def confrontar(destinos: Dict[tuple, Dict[str, Any]], planejamentos: Dict[Tuple[int, str], Optional[Dict[str, Any]]]
               ) -> List[Dict[str, Any]]:
    """Um registro por destino com saldo do mês, necessário e falta. planejamentos[(empresa, obra)] é o retorno
    de uau.planejamento_obra (None quando a UAU não respondeu: saldo desconhecido)."""
    resultado = []
    for chave, d in destinos.items():
        empresa, obra, produto, contrato, insumo, item, servico, mes = chave
        plano = planejamentos.get((empresa, obra))
        vinculo = next((v for v in (plano or {}).get("vinculos", []) if _texto(v["codigo"]) == insumo), None)
        do_destino = [x for x in (vinculo or {}).get("linhas", [])
                     if (x["produto"], x["contrato"], str(x["item"]).strip(), _texto(x["servico"])) == (produto, contrato, item, servico)]
        do_mes = [x for x in do_destino if x.get("mes_pl") == mes]
        if plano is None:
            situacao, saldo = "sem_consulta", None
        elif not vinculo:
            situacao, saldo = "sem_vinculo", 0.0
        elif not do_mes:
            situacao, saldo = "sem_mes", 0.0
        else:
            saldo = round(sum(float(x.get("saldo") or 0) for x in do_mes), 2)
            situacao = "ok" if saldo >= round(d["necessario"], 2) else "insuficiente"
        necessario = round(d["necessario"], 2)
        resultado.append({
            "empresa": empresa, "obra": obra, "descricao_obra": d["descricao_obra"], "produto": produto,
            "contrato": contrato, "insumo": insumo, "descricao_insumo": (vinculo or {}).get("descricao"),
            "item": item, "servico": servico,
            "descricao_servico": next((x.get("descricao_servico") for x in do_destino if x.get("descricao_servico")), None),
            "mes_pl": mes, "saldo": saldo, "necessario": necessario,
            "falta": None if saldo is None else round(max(0.0, necessario - saldo), 2),
            "linhas": d["linhas"], "gravacoes": sorted(d["gravacoes"]), "situacao": situacao,
        })
    ordem = {"insuficiente": 0, "sem_mes": 0, "sem_vinculo": 0, "sem_consulta": 1, "ok": 2}
    resultado.sort(key=lambda r: (ordem[r["situacao"]], -(r["falta"] or 0), r["empresa"], r["obra"], r["insumo"], r["item"]))
    return resultado
