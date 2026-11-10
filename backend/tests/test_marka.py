"""Extrato Mensal da Contabilidade Marka (texto sintético no formato que sai do PDF; sem chamar a UAU)."""
from backend.app.engine import processar
from backend.app.parsers import ArquivoInvalido, MARKA_BASE_EMPRESA, extrato_marka_do_texto, normalizar

TEXTO = """Página: 1/2
EXTRATO MENSAL
10/2026
Empresa:
Competência:
Cálculo: Folha Mensal
11.111.111/0001-11
193 - MK SPE TESTE EMPREENDIMENTOS
CNPJ:
16 ANA TESTE Empr.: 07/04/2025Adm:111.111.111-11Susp contr rescisão indireta CPF:Situação:
CeletistaVínculo: 220,00Horas Mês:43 Depto:CC:
Cargo: 56 PEDREIRO 2.801,98Salário:C.B.O: Filial: 1715210
ND: 0 Proventos: 2.830,00 Líquido:Descontos: 2.830,00 Informativa: 0 Informativa Dedutora: 0 0,00
4 BRUNO TESTE SILVAEmpr.: 01/08/2024Adm:222.222.222-22Trabalhando CPF:Situação:
CeletistaVínculo: 220,00Horas Mês:43 Depto:CC:
Cargo: 242 ENCARREGADO DE INSTALACOES I 6.162,14Salário:C.B.O: Filial: 1950105
981 1.120,79 DDESC.ADIANT.SALARIAL 1.120,79
ND: 0 Proventos: 5.809,16 Líquido:Descontos: 2.008,81 Informativa: 209,73 Informativa Dedutora: 0 3.800,35
24 CARLA TESTE Empr.: 23/03/2026Adm:333.333.333-33Trabalhando CPF:Situação:
EstagiárioVínculo: 220,00Horas Mês:43 Depto:CC:
Cargo: 2 BOLSISTA 1.749,00Salário:C.B.O: Filial: 1411005
ND: 0 Proventos: 2.214,00 Líquido:Descontos: 0,00 Informativa: 0 Informativa Dedutora: 0 2.214,00
Total Geral Proventos: Total Geral Descontos:10.853,16 4.838,81
                              Líquido Geral: 6.014,35
"""
LAYOUT = "Vínculo: 220,00CeletistaCC:3 Depto:4Horas Mês:\n" * 2 + "Vínculo: 220,00EstagiárioCC:7 Depto:4Horas Mês:\n"


def test_le_extrato_como_empregados_mais_liquidos():
    r = extrato_marka_do_texto(TEXTO, LAYOUT)
    a, b, c = r["empregados"]
    assert (a["cpf"], a["nome"], a["cargo"], a["situacao"]) == ("11111111111", "ANA TESTE", "PEDREIRO", "Susp contr rescisão indireta")
    assert (b["nome"], b["cargo"], b["centro_custo"], c["centro_custo"]) == \
        ("BRUNO TESTE SILVA", "ENCARREGADO DE INSTALACOES I", "CC 3 · Depto 4", "CC 7 · Depto 4")
    assert a["cod_empresa"] == MARKA_BASE_EMPRESA + 193 and a["razao_empresa"].startswith("MARKA · 193 - ")
    assert "ESTAGIARI" in normalizar(c["cargo"])  # vínculo Estagiário: segue a regra do estagiário
    l = r["liquidos"]
    assert [p["valor"] for p in l["pagamentos"]] == [0.0, 3800.35, 2214.0]
    assert (l["calculo"], str(l["competencia"]), l["cnpj"]) == ("Folha Mensal", "2026-10-01", "11111111000111")


def test_soma_diferente_do_liquido_geral_recusa():
    try:
        extrato_marka_do_texto(TEXTO.replace("6.014,35", "6.000,00"), LAYOUT)
        raise AssertionError("deveria recusar")
    except ArquivoInvalido as erro:
        assert "Líquido Geral" in str(erro)


def test_obra_e_vinculo_vem_do_colaborador_e_liquido_zero_fica_fora():
    r = extrato_marka_do_texto(TEXTO, LAYOUT)
    # Obra e vínculo definidos por colaborador (aba Colaboradores); o DE/PARA de obra/cargo não é usado.
    depara = {"empresas": {}, "obras": {}, "cargos": {},
              "colaboradores": {"22222222222": {"obra_erp": "OBRA1", "insumo": "IP00047"},
                                "33333333333": {"obra_erp": "OBRA1", "insumo": None}}}
    resultado = processar(r, {"pessoas": {}, "obras": {}, "classificacoes": {}}, depara,
                          {"tipo_importacao": "salario", "tipo_codigo": "IS00152"})
    bruno = next(l for l in resultado["linhas"] if l["_cpf"] == "22222222222")
    assert (bruno["VALOR"], bruno["EMPRESA"], bruno["OBRA"], bruno["INSUMO"]) == (3800.35, 45, "OBRA1", "IP00047")
    assert all(l["_cpf"] != "11111111111" for l in resultado["linhas"])  # Líquido 0 não entra
    codigos = {(p["codigo"], p["cpf"]) for p in resultado["pendencias"]}
    assert ("VALOR_ZERO", "11111111111") in codigos and ("VINCULO_COLABORADOR", "33333333333") in codigos
    assert not any(c in {"DEPARA_EMPRESA", "DEPARA_OBRA", "DEPARA_CARGO"} for c, _ in codigos)
    sem_obra = processar(r, {"pessoas": {}, "obras": {}, "classificacoes": {}}, {**depara, "colaboradores": {}},
                         {"tipo_importacao": "salario", "tipo_codigo": "IS00152"})
    assert ("OBRA_COLABORADOR", "22222222222") in {(p["codigo"], p["cpf"]) for p in sem_obra["pendencias"]}
