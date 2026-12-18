"""Cada importação gravada é uma gravação própria no Histórico, só com as linhas dela (db simulado)."""
from backend.app import db, servico
from backend.tests.test_uau_instavel import _trocar


def _linha(numero, empresa, valor, ok=True):
    return {"NUMERO": numero, "EMPRESA": empresa, "VALOR": valor, "_ok": ok, "_cpf": f"{numero:011d}"}


def test_competencia_por_importacao():
    from datetime import date
    origem = {"liquidos": {"competencia": date(2026, 10, 1)}}
    assert servico._competencia(origem, {}, "936b0292c684") == "2026-10-936b02"
    assert servico._competencia({**origem, "fonte": "marka"}, {}, "abc123ffff") == "2026-10-marka-abc123"
    assert servico.eh_marka("2026-10-marka-abc123") and servico.eh_marka("2026-10-marka")  # antigas: "-marka"
    assert not servico.eh_marka("2026-10-936b02")


def test_competencia_em_numero_serial_do_excel_vira_o_mes():
    from datetime import date, datetime

    from backend.app.parsers import data_excel
    assert data_excel(46296.0) == data_excel("46296.0") == date(2026, 10, 1)  # como ficou nos envios de 29-30/10
    assert data_excel(datetime(2026, 10, 1, 0, 0)) == date(2026, 10, 1)
    assert data_excel("10/2026") == "10/2026" and data_excel(2026) == 2026 and data_excel(None) is None
    assert servico._competencia({"liquidos": {"competencia": "46296.0"}}, {}, "936b0292c684") == "2026-10-936b02"


def _gravar(novas, ja_gravada=None, com_processo=False):
    """Roda servico.gravar_lote; devolve ("nova", registro) ou ("atualizada", id, registro, números removidos)."""
    feito = {}
    resultado = {"tipo": "salario", "competencia": "2026-10-936b02", "linhas": novas, "resumo": {"linhas": len(novas)}}
    with _trocar(servico, _resultado_do_lote=lambda _id: resultado, _tem_processos_no_uau=lambda _id: com_processo), \
            _trocar(db, historico_do_lote=lambda l, t: ja_gravada, obter_preenchimentos=lambda: {},
                    obter_historico=lambda _id, com_linhas=True: {"id": _id, "linhas": [_linha(1, 69, 1.0), _linha(2, 69, 2.0)]},
                    gravar_historico=lambda r: feito.update(nova=r) or 99,
                    atualizar_historico=lambda i, r, rem: feito.update(atualizada=(i, r, rem))):
        servico.gravar_lote("936b0292c684")
    return feito


def test_importacao_nova_vira_gravacao_propria_so_com_as_linhas_dela():
    feito = _gravar([_linha(1, 57, 50.0), _linha(2, 57, 60.0)])
    r = feito["nova"]
    assert r["competencia"] == "2026-10-936b02" and r["lote_id"] == "936b0292c684"
    assert [l["EMPRESA"] for l in r["linhas"]] == [57, 57] and r["resumo"]["empresas"] == [57]


def test_mesma_importacao_regravada_substitui_so_a_gravacao_dela():
    feito = _gravar([_linha(1, 57, 70.0)], ja_gravada={"id": 19})
    gravacao, registro, removidas = feito["atualizada"]
    assert gravacao == 19 and removidas == [1, 2] and registro["linhas"] == [_linha(1, 57, 70.0)]
    try:
        _gravar([_linha(1, 57, 70.0)], ja_gravada={"id": 19}, com_processo=True)
        raise AssertionError("deveria recusar")
    except servico.RegraDeNegocio as erro:
        assert "outras importações" in str(erro)


def test_aviso_quando_a_empresa_ja_foi_importada_no_mes():
    historico = [{"id": 19, "competencia": "2026-10", "gravado_em": "2026-10-29T17:41:00"},
                 {"id": 20, "competencia": "2026-10-aaaaaa", "gravado_em": "2026-10-30T09:00:00"},
                 {"id": 14, "competencia": "2026-10-marka", "gravado_em": "2026-10-27T18:00:00"},
                 {"id": 9, "competencia": "2026-09-bbbbbb", "gravado_em": "2026-09-30T09:00:00"}]
    empresas = {19: [69], 20: [57], 14: [45], 9: [57]}
    with _trocar(db, historico_do_lote=lambda l, t: None, listar_historico=lambda tipo=None: historico,
                 empresas_das_gravacoes=lambda metas: {m["id"]: empresas[m["id"]] for m in metas}):
        s = servico._situacao_gravacao_do_lote("salario", "lote", "2026-10-ccccc", [_linha(1, 57, 1.0), _linha(2, 8, 1.0)])
        assert s["gravado"] is None and s["empresas"] == "57, 8"
        assert [(g["id"], g["empresas"]) for g in s["ja_importadas"]] == [(20, "57")]  # nem outro mês, nem Marka
        s = servico._situacao_gravacao_do_lote("salario", "lote", "2026-10-ccccc", [_linha(1, 45, 1.0)])
        assert s["ja_importadas"] == []  # empresa 45 só na Marka, que é outra fonte
