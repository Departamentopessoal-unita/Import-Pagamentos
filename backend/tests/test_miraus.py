"""Contabilidade Miraus: Líquido da Folha em PDF, sempre empresa 43 / obra P021C (dados fictícios)."""
from backend.app import db, servico
from backend.app.engine import processar
from backend.app.parsers import MIRAUS_COD_EMPRESA, ArquivoInvalido, liquido_miraus_do_texto
from backend.tests.test_uau_instavel import _trocar

# Como o pypdf extrai o PDF (espaços no meio de palavras, valores e CPFs acontecem de verdade).
TEXTO = """Centro de custo: 352 - OBRA MIRAUS - JOSÉ NEVES
Nome do colaborador Código Salário Líquido Data Adm. Função Setor Data Dem. CPF
ANA DE SOUZA 3 13/01/2025 Analista Administrativo d 2.599,06  111.111.111-11
BRUNO LIMA 8 13/01/2025 Operador de Cremalheira 2.671,26  222.222 .222-22
CARLOS PEREIRA 22 06/06/2025 Serv ente 619,15  333.333.333-33
DIEGO ALVES 26 21/07/2025 Servente 2.253,85  44 4.444.444-44
EDUARDO REIS 29 03/11/2025 Operador de Cr emalheira 2.097, 07  555.555.555-55
Pagamento em 07/11/2026 no total para depósito de =>
10.240,39
Total Geral da Empresa =>             5 10.240,39
"""


def test_le_pessoas_valores_e_cpfs_mesmo_com_espacos_quebrados():
    r = liquido_miraus_do_texto(TEXTO)
    pagamentos = r["liquidos"]["pagamentos"]
    assert [p["valor"] for p in pagamentos] == [2599.06, 2671.26, 619.15, 2253.85, 2097.07]
    assert [p["cpf"] for p in pagamentos][-2:] == ["44444444444", "55555555555"]
    assert [e["cargo"] for e in r["empregados"]][:3] == ["Analista Administrativo d", "Operador de Cremalheira", "Serv ente"]
    assert {e["cod_empresa"] for e in r["empregados"]} == {MIRAUS_COD_EMPRESA}
    assert r["liquidos"]["competencia"] is None and str(r["liquidos"]["data_pagamento"]) == "2026-11-07"


def test_total_geral_diferente_recusa():
    try:
        liquido_miraus_do_texto(TEXTO.replace("5 10.240,39", "5 10.000,00"))
        raise AssertionError("deveria recusar")
    except ArquivoInvalido as erro:
        assert "Total Geral" in str(erro)


def test_cargos_quebrados_viram_um_nome_so():
    empregados = liquido_miraus_do_texto(TEXTO)["empregados"]
    with _trocar(db, descricoes_cargos=lambda cod: []):
        servico._cargos_miraus_padronizados(empregados)
    assert [e["cargo"] for e in empregados][1:] == ["Operador de Cremalheira", "Servente", "Servente", "Operador de Cremalheira"]
    # Em envio seguinte, vale o nome já conhecido, mesmo que o PDF traga outro jeito.
    outro = [{"cargo": "Ser vente"}]
    with _trocar(db, descricoes_cargos=lambda cod: ["Servente"]):
        servico._cargos_miraus_padronizados(outro)
    assert outro[0]["cargo"] == "Servente"


def test_empresa_43_obra_p021c_e_vinculo_pela_funcao():
    r = liquido_miraus_do_texto(TEXTO)
    depara = {"empresas": {}, "obras": {}, "cargos": {(43, "SERVENTE", "P021C"): {"insumo": "IP00001"}},
              "colaboradores": {}, "avulsos": {}}
    for e in r["empregados"]:
        e["cargo"] = "Servente" if "ente" in e["cargo"] else e["cargo"]
    resultado = processar(r, {"pessoas": {}, "obras": {}, "classificacoes": {}}, depara,
                          {"tipo_importacao": "salario", "tipo_codigo": "IS00152"})
    assert {(l["EMPRESA"], l["OBRA"]) for l in resultado["linhas"]} == {(43, "P021C")}
    servente = next(l for l in resultado["linhas"] if l["_cpf"] == "33333333333")
    assert servente["INSUMO"] == "IP00001"
    sem_vinculo = {p["cpf"] for p in resultado["pendencias"] if p["codigo"] == "DEPARA_CARGO"}
    assert "11111111111" in sem_vinculo and "33333333333" not in sem_vinculo


def test_competencia_e_rotulo_da_miraus():
    from datetime import date
    origem = {"liquidos": {"competencia": None}, "fonte": "miraus"}
    competencia = servico._competencia(origem, {"mes_referencia": "2026-11"}, "abc123ffff")
    assert competencia == "2026-11-miraus-abc123"
    assert servico.fonte_da_competencia(competencia) == "miraus" and not servico.eh_marka(competencia)
    assert servico._rotulo_gravacao("salario", competencia) == "Salários · Miraus"
    assert servico._competencia({"liquidos": {"competencia": date(2026, 10, 1)}}, {}, "x1") == "2026-10-x1"


def test_saldo_da_importacao_lista_os_vinculos_sem_verba():
    destinos = [{"empresa": 43, "obra": "P021C", "insumo": "IP00001", "falta": 150.0, "gravacoes": [], "situacao": "insuficiente"},
                {"empresa": 43, "obra": "P021C", "insumo": "IP00002", "falta": 0.0, "gravacoes": [], "situacao": "ok"}]
    with _trocar(servico, _confrontar_saldo=lambda linhas, atualizar=False: {
            "destinos": destinos, "erros": [], "resumo": {"sem_saldo": 1, "falta_total": 150.0}}):
        s = servico.saldo_da_importacao({"gravado": None, "linhas": [{"_ok": True}]})
    assert [d["insumo"] for d in s["faltando"]] == ["IP00001"] and "gravacoes" not in s["faltando"][0]


def test_le_texto_com_palavras_grudadas_da_pypdf_7():
    """A pypdf 7 extrai sem os espaços entre nome, código, data e função (ex.: "BRAZ3 13/01/2025Analista")."""
    texto = TEXTO.replace("ANA DE SOUZA 3 13/01/2025 Analista", "ANA DE SOUZA3 13/01/2025Analista") \
                 .replace("BRUNO LIMA 8 13/01/2025 Operador", "BRUNO LIMA8 13/01/2025Operador") \
                 .replace("Nome do colaborador Código", "Nome do colaboradorCódigo")
    r = liquido_miraus_do_texto(texto)
    assert [e["nome"] for e in r["empregados"]][:2] == ["ANA DE SOUZA", "BRUNO LIMA"]
    assert [e["cargo"] for e in r["empregados"]][:2] == ["Analista Administrativo d", "Operador de Cremalheira"]
    assert [p["valor"] for p in r["liquidos"]["pagamentos"]][:2] == [2599.06, 2671.26]
