"""Testes do motor de cruzamento com dados sintéticos (sem dados reais da folha).

Execução (a partir da pasta do sistema):
    python -m backend.tests.test_engine
"""
from datetime import date

from backend.app.config import COLUNAS_IMPORTACAO
from backend.app.engine import processar
from backend.app.parsers import normalizar

PARAMS = {
    "hoje": date(2026, 10, 1),  # dia fixo: o vencimento abaixo não pode ficar "no passado" com o tempo
    "vencimento": date(2026, 10, 6),
    "mes_referencia": "2026-09",
    "mes_planejamento": date(2026, 12, 1),
    "observacao": "FOPAG 09/2026",
    "tipo_codigo": "IS00152",
    "tipo_importacao": "salario",
}

EMPREGADO = {"cpf": "11111111111", "nome": "ANA", "cod_empresa": 1, "centro_custo": "GERAL",
             "cod_centro_custo": "1", "cargo": "ANALISTA", "situacao": "Trabalhando"}


def _origem(pagamentos, empregados=None):
    return {"empregados": empregados if empregados is not None else [EMPREGADO],
            "liquidos": {"pagamentos": pagamentos}}


def _pagamento(cpf="11111111111", valor=922.0):
    return {"cpf": cpf, "nome": "ANA", "valor": valor, "centro_custo": "1 - Geral"}


CLASSIFICACAO = {"cpf": "11111111111", "empresa_erp": 1, "obra_erp": "DHO", "insumo": "IP00044", "produto": 3,
                 "contrato": 1, "item": "01.07", "servico": "CPL00187", "descricao_obra": "DHO pela classificação"}

CADASTROS = {
    "pessoas": {"11111111111": [{"codigo": 100, "nome": "Ana Erp"}]},
    "obras": {(1, "DHO"): "Desenvolvimento Humano"},
    "classificacoes": {"11111111111": CLASSIFICACAO},
}

DEPARA = {
    "empresas": {1: 1},
    "obras": {(1, normalizar("GERAL")): (1, "DHO")},
    "cargos": {(1, normalizar("ANALISTA"), "DHO"): {"insumo": "IP00044", "item": None}},
}


def _codigos(resultado):
    return {p["codigo"] for p in resultado["pendencias"]}


def test_fluxo_feliz_gera_linha_completa():
    r = processar(_origem([_pagamento()]), CADASTROS, DEPARA, PARAMS)
    assert r["resumo"]["pode_gerar"], r["pendencias"]
    linha = r["linhas"][0]
    assert {k for k in linha if not k.startswith("_")} <= set(COLUNAS_IMPORTACAO)
    assert linha["_faltando"] == [] and linha["_ok"]
    assert linha["NUMERO"] == 1 and linha["EMPRESA"] == 1 and linha["OBRA"] == "DHO" and linha["INSUMO"] == "IP00044"
    assert linha["CODIGOFORNECEDOR"] == 100 and linha["NOMINALCHEQUE"] == "Ana Erp"
    assert (linha["ITEMPL"], linha["SERVICO"], linha["PRODUTO"], linha["CONTRATO"]) == ("01.07", "CPL00187", 3, 1)
    assert linha["DTDOCFISCAL"] == date(2026, 9, 30)
    assert linha["COMENTARIOPUBLICO"] == "FOPAG 09/2026 - Desenvolvimento Humano"
    assert linha["GERARDOCFISCAL"] == 1 and linha["ESPECIEDOC"] == "ou"


def test_cada_valor_a_pagar_vira_uma_linha_mesmo_incompleta():
    pagamentos = [_pagamento(), _pagamento("22222222222"), _pagamento("33333333333", 0.0)]
    r = processar(_origem(pagamentos), CADASTROS, DEPARA, PARAMS)
    assert [l["NUMERO"] for l in r["linhas"]] == [1, 2]  # o valor zero não entra
    incompleta = r["linhas"][1]
    assert incompleta["VALOR"] == 922.0 and incompleta["VENCIMENTO"] == date(2026, 10, 6)
    assert {"CODIGOFORNECEDOR", "EMPRESA", "OBRA", "INSUMO", "ITEMPL"} <= set(incompleta["_faltando"])
    assert {"SEM_CADASTRO_ERP", "SEM_CONTABIL", "VALOR_ZERO"} <= _codigos(r)
    assert r["resumo"]["completas"] == 1 and r["resumo"]["incompletas"] == 1
    assert not r["resumo"]["pode_gerar"]


def test_empresa_preenchida_mesmo_sem_obra_no_depara():
    depara = {**DEPARA, "obras": {}}
    r = processar(_origem([_pagamento()]), CADASTROS, depara, PARAMS)
    linha = r["linhas"][0]
    assert linha["EMPRESA"] == 1 and linha["OBRA"] is None
    assert "DEPARA_OBRA" in _codigos(r) and "DEPARA_EMPRESA" not in _codigos(r)
    assert linha["CODIGOFORNECEDOR"] == 100  # o fornecedor não depende do DE/PARA


def test_cpf_com_codigos_conflitantes_deixa_fornecedor_vazio():
    cadastros = {**CADASTROS, "pessoas": {"11111111111": [{"codigo": 200, "nome": "A"}, {"codigo": 201, "nome": "A"}]}}
    r = processar(_origem([_pagamento()]), cadastros, DEPARA, PARAMS)
    assert "CPF_CONFLITO_ERP" in _codigos(r)
    assert r["linhas"][0]["CODIGOFORNECEDOR"] is None and "CODIGOFORNECEDOR" in r["linhas"][0]["_faltando"]


def test_uau_indisponivel_gera_linhas_sem_fornecedor():
    r = processar(_origem([_pagamento()]), {**CADASTROS, "pessoas": None}, DEPARA, PARAMS)
    assert "UAU_PESSOAS_INDISPONIVEL" in _codigos(r)
    assert r["linhas"][0]["EMPRESA"] == 1 and r["linhas"][0]["CODIGOFORNECEDOR"] is None


def test_cargo_sem_depara_gera_pendencia():
    r = processar(_origem([_pagamento()]), CADASTROS, {**DEPARA, "cargos": {}}, PARAMS)
    assert "DEPARA_CARGO" in _codigos(r)
    assert "INSUMO" in r["linhas"][0]["_faltando"]


def test_sem_classificacao_deixa_item_servico_produto_contrato_vazios():
    r = processar(_origem([_pagamento()]), {**CADASTROS, "classificacoes": {}}, DEPARA, PARAMS)
    linha = r["linhas"][0]
    assert "ITEM_NAO_DEFINIDO" in _codigos(r)
    assert all(linha[c] is None for c in ("ITEMPL", "SERVICO", "PRODUTO", "CONTRATO"))
    assert linha["INSUMO"] == "IP00044"


def test_classificacao_de_outra_obra_nao_vale():
    outra = {**CLASSIFICACAO, "obra_erp": "P054W"}
    r = processar(_origem([_pagamento()]), {**CADASTROS, "classificacoes": {"11111111111": outra}}, DEPARA, PARAMS)
    assert "ITEM_NAO_DEFINIDO" in _codigos(r)


def test_classificacao_define_contrato_diferente_de_1():
    classif = {**CLASSIFICACAO, "contrato": 2}
    r = processar(_origem([_pagamento()]), {**CADASTROS, "classificacoes": {"11111111111": classif}}, DEPARA, PARAMS)
    assert r["linhas"][0]["CONTRATO"] == 2


def test_preenchimento_ausente_marca_coluna_e_bloqueia():
    r = processar(_origem([_pagamento()]), CADASTROS, DEPARA, {**PARAMS, "vencimento": None})
    assert "PREENCHIMENTO_VENCIMENTO" in _codigos(r)
    assert "VENCIMENTO" in r["linhas"][0]["_faltando"]
    assert not r["resumo"]["pode_gerar"]


def test_cpf_duplicado_aparece_e_bloqueia():
    r = processar(_origem([_pagamento(), _pagamento()]), CADASTROS, DEPARA, PARAMS)
    assert len(r["linhas"]) == 2 and "LIQUIDO_DUPLICADO" in _codigos(r)
    assert not r["resumo"]["pode_gerar"]


def _estagiario(cargo="ESTAGIARIO(A) ADMINISTRATIVO"):
    return [{**EMPREGADO, "cargo": cargo}]


def _depara_estagiario(cargo="ESTAGIARIO(A) ADMINISTRATIVO"):
    return {**DEPARA, "cargos": {(1, normalizar(cargo), "DHO"): {"insumo": "IP00044", "item": None}}}


def test_reconhece_variacoes_de_estagiario():
    from backend.app.engine import eh_estagiario
    for cargo in ("ESTAGIARIO", "Estagiária", "ESTAGIARIO (A) DE ENGENHARIA  V", "ESTAGIARIO(A) DE DEPARTAMENTO PESSOAL",
                  "estagiário de TI", "ESTAGIÁRIA DE ENGENHARIA II C"):
        assert eh_estagiario(cargo), cargo
    for cargo in ("ANALISTA", "COORDENADOR DE ESTAGIO", "AUXILIAR DE ESTÁGIO", None):
        assert not eh_estagiario(cargo), cargo


def test_estagiario_vira_duas_linhas_bolsa_e_vt():
    params = {**PARAMS, "estagiario": {"valor_vt": 465.0, "codigo_bolsa": "IS01345", "codigo_vt": "IS00179"}}
    r = processar(_origem([_pagamento(valor=2000.0)], _estagiario()), CADASTROS, _depara_estagiario(), params)
    assert r["resumo"]["pode_gerar"], r["pendencias"]
    bolsa, vt = r["linhas"]
    assert (bolsa["NUMERO"], bolsa["VALOR"], bolsa["ITEMPROCESSO"]) == (1, 1535.0, "IS01345")
    assert (vt["NUMERO"], vt["VALOR"], vt["ITEMPROCESSO"]) == (2, 465.0, "IS00179")
    assert bolsa["CODIGOFORNECEDOR"] == vt["CODIGOFORNECEDOR"] == 100 and bolsa["OBRA"] == vt["OBRA"] == "DHO"
    assert r["resumo"]["valor_importado"] == 2000.0


def test_estagiario_usa_vt_das_configuracoes():
    params = {**PARAMS, "estagiario": {"valor_vt": 300.0, "codigo_bolsa": "IS01345", "codigo_vt": "IS00179"}}
    r = processar(_origem([_pagamento(valor=1000.0)], _estagiario("ESTAGIARIA")), CADASTROS, _depara_estagiario("ESTAGIARIA"), params)
    assert [l["VALOR"] for l in r["linhas"]] == [700.0, 300.0]


def test_estagiario_com_liquido_menor_que_vt_bloqueia():
    r = processar(_origem([_pagamento(valor=400.0)], _estagiario()), CADASTROS, _depara_estagiario(), PARAMS)
    assert "ESTAGIARIO_VALOR_MENOR_QUE_VT" in _codigos(r)
    assert len(r["linhas"]) == 1 and not r["linhas"][0]["_ok"]


def test_cpf_com_itemprocesso_proprio_substitui_o_tipo():
    params = {**PARAMS, "itemprocesso_por_cpf": {"11111111111": "IS00205"}}
    r = processar(_origem([_pagamento(valor=2000.0)], _estagiario()), CADASTROS, _depara_estagiario(), params)
    assert [(l["VALOR"], l["ITEMPROCESSO"]) for l in r["linhas"]] == [(2000.0, "IS00205")]  # sem quebra de estagiário
    r = processar(_origem([_pagamento()]), CADASTROS, DEPARA, {**params, "tipo_importacao": None, "tipo_codigo": None})
    assert r["linhas"][0]["ITEMPROCESSO"] == "IS00205" and "ITEMPROCESSO" not in r["linhas"][0]["_faltando"]
    r = processar(_origem([_pagamento()]), CADASTROS, DEPARA, {**PARAMS, "tipo_codigo": "IS00153"})
    assert r["linhas"][0]["ITEMPROCESSO"] == "IS00153"


def test_consignado_usa_fornecedor_fixo_e_is03041():
    origem = _origem([_pagamento(valor=500.0)], _estagiario())
    origem["liquidos"]["calculo"] = "Consignado"
    params = {**PARAMS, "tipo_importacao": "consignado", "tipo_codigo": "IS03041",
              "fornecedor_fixo": {"codigo": 441, "nome": "CAIXA ECONOMICA FEDERAL"}}
    # Sem consulta de pessoas na UAU: o fornecedor é sempre a Caixa; estagiário não é quebrado.
    r = processar(origem, {**CADASTROS, "pessoas": None}, _depara_estagiario(), params)
    assert r["resumo"]["pode_gerar"], r["pendencias"]
    (linha,) = r["linhas"]
    assert (linha["CODIGOFORNECEDOR"], linha["NOMINALCHEQUE"], linha["ITEMPROCESSO"], linha["VALOR"]) == \
        (441, "CAIXA ECONOMICA FEDERAL", "IS03041", 500.0)
    assert linha["OBRA"] == "DHO" and linha["ITEMPL"] == "01.07"
    from backend.app.engine import tipo_do_calculo
    assert tipo_do_calculo("Consignado") == "consignado"


def test_itau_debito_cc_demais_debito_eletronico_e_consignado_em_branco():
    for banco, esperado in (("ITAU 6611", "Débito C/C"), ("0333 itau", "Débito C/C"), ("7128 ITAUBANK", "Débito C/C"),
                            ("NUBANK", "Débito Eletrônico"), ("", "Débito Eletrônico")):
        r = processar(_origem([_pagamento()], [{**EMPREGADO, "banco": banco}]), CADASTROS, DEPARA, PARAMS)
        assert r["linhas"][0]["TIPOEMISSAO"] == esperado, banco
    # Estagiário: as duas linhas (bolsa e VT) levam o débito em conta.
    r = processar(_origem([_pagamento(valor=2000.0)], [{**_estagiario()[0], "banco": "ITAU 1"}]),
                  CADASTROS, _depara_estagiario(), PARAMS)
    assert [l["TIPOEMISSAO"] for l in r["linhas"]] == ["Débito C/C", "Débito C/C"]
    r = processar(_origem([_pagamento()], [{**EMPREGADO, "banco": "ITAU 1"}]), CADASTROS, DEPARA,
                  {**PARAMS, "tipo_importacao": "consignado", "tipo_codigo": "IS03041"})
    assert r["linhas"][0]["TIPOEMISSAO"] is None


def test_linha_ok_exige_completa_e_sem_erro_do_cpf():
    r = processar(_origem([_pagamento(), _pagamento("22222222222")]), CADASTROS, DEPARA, PARAMS)
    assert [l["_ok"] for l in r["linhas"]] == [True, False]
    assert r["resumo"]["completas"] == 1


def test_tipo_escolhido_diferente_do_calculo_do_arquivo_bloqueia():
    origem = _origem([_pagamento()])
    origem["liquidos"]["calculo"] = "Adiantamento"
    r = processar(origem, CADASTROS, DEPARA, {**PARAMS, "tipo_importacao": "salario"})
    assert "TIPO_DIVERGENTE_ARQUIVO" in _codigos(r) and not r["resumo"]["pode_gerar"]
    r = processar(origem, CADASTROS, DEPARA, {**PARAMS, "tipo_importacao": "adiantamento", "tipo_codigo": "IS00153"})
    assert "TIPO_DIVERGENTE_ARQUIVO" not in _codigos(r)
    assert r["linhas"][0]["ITEMPROCESSO"] == "IS00153"


def test_sem_tipo_escolhido_itemprocesso_fica_a_completar():
    origem = _origem([_pagamento()])
    origem["liquidos"]["calculo"] = "Adiantamento"
    r = processar(origem, CADASTROS, DEPARA, {**PARAMS, "tipo_importacao": None, "tipo_codigo": None})
    assert "PREENCHIMENTO_TIPO_CODIGO" in _codigos(r) and "TIPO_DIVERGENTE_ARQUIVO" not in _codigos(r)
    assert "ITEMPROCESSO" in r["linhas"][0]["_faltando"] and r["linhas"][0]["EMPRESA"] == 1


def test_decimo_terceiro_usa_is01708_e_confere_o_arquivo():
    from backend.app.engine import tipo_do_calculo
    assert [tipo_do_calculo(c) for c in ("Adiantamento", "13º Salário", "Décimo Terceiro", "Folha Mensal", None)] == \
        ["adiantamento", "decimo_terceiro", "decimo_terceiro", "salario", None]
    origem = _origem([_pagamento(valor=800.0)], _estagiario())
    origem["liquidos"]["calculo"] = "13º Salário"
    params = {**PARAMS, "tipo_importacao": "decimo_terceiro", "tipo_codigo": "IS01708"}
    r = processar(origem, CADASTROS, _depara_estagiario(), params)
    assert "TIPO_DIVERGENTE_ARQUIVO" not in _codigos(r)
    assert [(l["VALOR"], l["ITEMPROCESSO"]) for l in r["linhas"]] == [(800.0, "IS01708")]  # sem quebra de estagiário
    r = processar(origem, CADASTROS, DEPARA, {**PARAMS, "tipo_importacao": "salario"})
    assert "TIPO_DIVERGENTE_ARQUIVO" in _codigos(r)


def test_adiantamento_nao_quebra_estagiario():
    params = {**PARAMS, "tipo_importacao": "adiantamento", "tipo_codigo": "IS00153"}
    r = processar(_origem([_pagamento(valor=800.0)], _estagiario()), CADASTROS, _depara_estagiario(), params)
    assert [(l["VALOR"], l["ITEMPROCESSO"]) for l in r["linhas"]] == [(800.0, "IS00153")]


def test_varios_relatorios_de_liquidos_sao_juntados():
    from backend.app.servico import RegraDeNegocio, _juntar_liquidos
    rel = lambda emp, comp, calc, cpf: {"empresa": emp, "cnpj": "1", "calculo": calc, "competencia": comp,  # noqa: E731
                                        "pagamentos": [{"cpf": cpf, "nome": "X", "valor": 10.0, "centro_custo": None}]}
    junto = _juntar_liquidos([rel("PLUGIN", "2026-10-01", "Adiantamento", "1"), rel("PERSONA", "2026-10-01", "Adiantamento", "2")])
    assert junto["empresa"] == "PLUGIN · PERSONA" and [p["cpf"] for p in junto["pagamentos"]] == ["1", "2"]
    for diferentes in ([rel("A", "2026-10-01", "Adiantamento", "1"), rel("B", "2026-09-01", "Adiantamento", "2")],
                       [rel("A", "2026-10-01", "Adiantamento", "1"), rel("B", "2026-10-01", "Folha Mensal", "2")]):
        try:
            _juntar_liquidos(diferentes)
        except RegraDeNegocio:
            pass
        else:
            raise AssertionError("deveria recusar competência ou tipo diferentes")


ENCARGOS_TESTE = [{"id": "INSS", "nome": "INSS", "fornecedor": "MINISTERIO DA PREVIDENCIA SOCIAL",
                   "codigo_fornecedor": 441, "codigo": "TR00004"}]


def _salario(empresa, obra, item, valor):
    return {"EMPRESA": empresa, "OBRA": obra, "PRODUTO": 3, "CONTRATO": 1, "ITEMPL": item, "INSUMO": "IP00044",
            "SERVICO": f"CPL-{item}", "VALOR": valor, "_descricao_obra": f"Obra {obra}"}


def test_ratear_fecha_o_total_em_centavos():
    from backend.app.engine import ratear
    partes = ratear(100.0, [1, 1, 1])
    assert sum(round(p * 100) for p in partes) == 10000 and sorted(partes) == [33.33, 33.33, 33.34]


def test_encargo_rateado_pelos_salarios_da_empresa():
    from backend.app.engine import processar_encargos
    salarios = [_salario(1, "DHO", "01.07", 3000.0), _salario(1, "DHO", "01.07", 1000.0),
                _salario(1, "DHO", "01.15", 4000.0), _salario(8, "P058H", "16.05", 5000.0)]
    r = processar_encargos(salarios, {"1": {"INSS": 800.0}}, ENCARGOS_TESTE, {**PARAMS, "hoje": date(2026, 10, 1)},
                           {"1": {"INSS": {"vencimento": date(2026, 10, 20), "forma": "", "codigo": ""}}})
    assert r["resumo"]["pode_gerar"], r["pendencias"]
    assert [(l["ITEMPL"], l["VALOR"]) for l in r["linhas"]] == [("01.07", 400.0), ("01.15", 400.0)]
    linha = r["linhas"][0]
    assert (linha["EMPRESA"], linha["CODIGOFORNECEDOR"], linha["ITEMPROCESSO"], linha["NUMERO"]) == (1, 441, "TR00004", 1)
    assert linha["NOMINALCHEQUE"] == "MINISTERIO DA PREVIDENCIA SOCIAL"
    assert linha["COMENTARIOPUBLICO"] == "INSS - FOPAG 09/2026 - Obra DHO"
    assert r["resumo"]["valor_importado"] == r["resumo"]["total_guias"] == 800.0


def test_estagiarios_ficam_fora_da_base_do_rateio():
    from backend.app.engine import processar, processar_encargos
    params = {**PARAMS, "estagiario": {"valor_vt": 465.0, "codigo_bolsa": "IS01345", "codigo_vt": "IS00179"}}
    empregados = _estagiario() + [{**EMPREGADO, "cpf": "22222222222", "cargo": "ANALISTA"}]
    depara = {**_depara_estagiario(), "cargos": {**_depara_estagiario()["cargos"], **DEPARA["cargos"]}}
    cadastros = {**CADASTROS, "pessoas": {**CADASTROS["pessoas"], "22222222222": [{"codigo": 200, "nome": "B"}]},
                 "classificacoes": {**CADASTROS["classificacoes"], "22222222222": {**CLASSIFICACAO, "cpf": "22222222222", "item": "01.15"}}}
    salarios = processar(_origem([_pagamento(valor=2000.0), _pagamento("22222222222", 1000.0)], empregados),
                         cadastros, depara, params)["linhas"]
    assert len(salarios) == 3 and sum(1 for l in salarios if l.get("_estagiario")) == 2
    r = processar_encargos(salarios, {"1": {"INSS": 100.0}}, ENCARGOS_TESTE, params)
    assert [(l["ITEMPL"], l["VALOR"]) for l in r["linhas"]] == [("01.15", 100.0)]  # só o salário do analista


def test_guia_de_empresa_sem_salario_bloqueia():
    from backend.app.engine import processar_encargos
    r = processar_encargos([_salario(1, "DHO", "01.07", 100.0)], {"68": {"INSS": 50.0}}, ENCARGOS_TESTE, PARAMS)
    assert "GUIA_SEM_SALARIO" in _codigos(r) and r["linhas"] == [] and not r["resumo"]["pode_gerar"]


def test_encargo_de_salario_sem_planejamento_fica_a_completar():
    from backend.app.engine import processar_encargos
    incompleto = {**_salario(1, None, None, 100.0), "PRODUTO": None, "CONTRATO": None, "INSUMO": None, "SERVICO": None}
    r = processar_encargos([incompleto], {"1": {"INSS": 10.0}}, ENCARGOS_TESTE, PARAMS)
    assert r["linhas"][0]["VALOR"] == 10.0 and "OBRA" in r["linhas"][0]["_faltando"] and not r["linhas"][0]["_ok"]


if __name__ == "__main__":
    funcoes = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for f in funcoes:
        f()
        print("OK", f.__name__)
    print(f"{len(funcoes)} testes passaram")


def test_fornecedores_inss_e_fgts():
    from backend.app.config import ENCARGOS
    por_id = {e["id"]: e for e in ENCARGOS}
    assert (por_id["INSS"]["codigo"], por_id["INSS"]["codigo_fornecedor"]) == ("TR00004", 3)
    assert (por_id["FGTS"]["codigo"], por_id["FGTS"]["codigo_fornecedor"]) == ("TR00013", 441)
