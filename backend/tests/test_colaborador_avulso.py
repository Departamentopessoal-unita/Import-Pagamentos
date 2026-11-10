"""Colaborador fora do arquivo de Empregados: empresa, obra e vínculo definidos uma única vez (aba Colaboradores)."""
from backend.app.engine import processar

PAGAMENTOS = [{"cpf": "44444444444", "nome": "FORA DO EMPREGADOS", "valor": 1500.0, "centro_custo": "2 - GERAL"},
              {"cpf": "55555555555", "nome": "SEM CADASTRO", "valor": 900.0, "centro_custo": "2 - GERAL"}]
ORIGEM = {"liquidos": {"pagamentos": PAGAMENTOS, "calculo": "Folha Mensal"}, "empregados": []}
CADASTROS = {"pessoas": {}, "obras": {}, "classificacoes": {}}
PARAMS = {"tipo_importacao": "salario", "tipo_codigo": "IS00152"}


def _depara(avulsos):
    return {"empresas": {}, "obras": {}, "cargos": {}, "colaboradores": {}, "avulsos": avulsos}


def _codigos(resultado):
    return {(p["codigo"], p["cpf"]) for p in resultado["pendencias"]}


def test_avulso_usa_empresa_obra_e_vinculo_gravados():
    avulsos = {"44444444444": {"empresa_erp": 69, "obra_erp": "OBRA1", "insumo": "IP00047"}}
    r = processar(ORIGEM, CADASTROS, _depara(avulsos), PARAMS)
    linha = next(l for l in r["linhas"] if l["_cpf"] == "44444444444")
    assert (linha["EMPRESA"], linha["OBRA"], linha["INSUMO"]) == (69, "OBRA1", "IP00047")
    codigos = _codigos(r)
    assert not any(cpf == "44444444444" and c in {"SEM_CONTABIL", "AVULSO_INCOMPLETO"} for c, cpf in codigos)
    assert ("SEM_CONTABIL", "55555555555") in codigos  # quem não foi cadastrado continua pendente


def test_avulso_incompleto_fica_pendente():
    for avulso, falta in (({"empresa_erp": None}, "empresa"), ({"empresa_erp": 69, "obra_erp": None}, "obra"),
                          ({"empresa_erp": 69, "obra_erp": "OBRA1", "insumo": None}, "vínculo")):
        r = processar(ORIGEM, CADASTROS, _depara({"44444444444": avulso}), PARAMS)
        p = next(p for p in r["pendencias"] if p["cpf"] == "44444444444" and p["codigo"] == "AVULSO_INCOMPLETO")
        assert f"sem {falta}" in p["mensagem"]


def test_no_empregados_o_avulso_nao_vale():
    origem = {**ORIGEM, "empregados": [{"cpf": "44444444444", "nome": "X", "cod_empresa": 130, "centro_custo": "2 - GERAL",
                                        "cargo": "PEDREIRO", "situacao": "Trabalhando"}]}
    depara = {**_depara({"44444444444": {"empresa_erp": 69, "obra_erp": "OBRA1", "insumo": "IP00047"}}),
              "obras": {(130, "2 - GERAL"): (57, "OBRA9")}, "cargos": {(57, "PEDREIRO", "OBRA9"): {"insumo": "IP00001"}}}
    r = processar(origem, CADASTROS, depara, PARAMS)
    linha = next(l for l in r["linhas"] if l["_cpf"] == "44444444444")
    assert (linha["EMPRESA"], linha["OBRA"], linha["INSUMO"]) == (57, "OBRA9", "IP00001")
