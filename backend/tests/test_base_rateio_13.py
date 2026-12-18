"""Base de rateio dos encargos: empresa sem salário gravado pode usar o 13º; com salário, só salários (db simulado)."""
from backend.app import db, servico
from backend.tests.test_uau_instavel import _trocar

L = lambda emp, valor: {"EMPRESA": emp, "VALOR": valor, "_cpf": f"{emp}-{valor}", "OBRA": "X"}
METAS = {
    "salario": [{"id": 1, "tipo": "salario", "competencia": "2026-11", "gravado_em": "2026-12-01", "assinatura": "a",
                 "resumo": {"pode_gerar": True}}],
    "decimo_terceiro": [{"id": 2, "tipo": "decimo_terceiro", "competencia": "2026-12", "gravado_em": "2026-12-15",
                         "assinatura": "b", "resumo": {"pode_gerar": True}}],
}
LINHAS = {1: [L(8, 3000.0)], 2: [L(8, 1500.0), L(45, 2000.0)]}


def _historico():
    return _trocar(db, listar_historico=lambda tipo=None: METAS.get(tipo, []),
                   linhas_das_gravacoes=lambda metas: {m["id"]: LINHAS[m["id"]] for m in metas},
                   obter_historico=lambda i, com_linhas=True: {**next(m for ms in METAS.values() for m in ms if m["id"] == i),
                                                               "linhas": LINHAS[i]})


def test_opcoes_13_so_para_empresa_sem_salario():
    with _historico():
        opcoes = servico._opcoes_base_rateio()
    assert [(o["id"], o["tipo"]) for o in opcoes[8]] == [(1, "salario")]          # tem salário: 13º não aparece
    assert [(o["id"], o["tipo"]) for o in opcoes[45]] == [(2, "decimo_terceiro")]  # sem salário: base pelo 13º


def test_salvar_e_ratear_com_13():
    salvo = {}
    with _historico(), _trocar(db, salvar_bases_encargos=lambda b: salvo.update(bases=b),
                               salvar_guias=lambda g: salvo.update(guias=g)):
        servico.salvar_guias_e_bases({"45": {"INSS": 100.0}}, {"45": 2})
        assert salvo["bases"] == {"45": 2}
        base = servico._linhas_base({"45": 2})
        assert base["bases"]["45"]["tipo"] == "decimo_terceiro" and [l["VALOR"] for l in base["linhas"]] == [2000.0]
        try:
            servico.salvar_guias_e_bases({"8": {"INSS": 100.0}}, {"8": 2})
            raise AssertionError("deveria recusar o 13º para empresa com salário")
        except servico.RegraDeNegocio as erro:
            assert "tem salário gravado" in str(erro)
        assert servico._linhas_base({"8": 2})["bases"] == {}  # base de 13º antiga não vale mais com salário gravado
