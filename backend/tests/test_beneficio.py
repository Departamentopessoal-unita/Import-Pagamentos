"""Benefício admissional e saldo do planejamento (dados sintéticos, sem chamar a UAU)."""
from datetime import date

import openpyxl

from backend.app import servico
from backend.app.engine import processar_beneficios
from backend.app.parsers import chave_beneficio, ler_beneficios
from backend.app.saldo import agrupar, confrontar, mes_uau
from backend.tests.test_uau_instavel import _trocar

PARAMS = {"vencimento": date(2026, 11, 5), "mes_referencia": "2026-10", "mes_planejamento": date(2026, 12, 1),
          "observacao": "BENEFICIO 10/2026", "tipo_codigo": "IS01715", "hoje": date(2026, 10, 29)}
# Aba LANÇAMENTO: empresa e obra pelo nome.
BENEFICIO = {"linha_arquivo": 2, "cpf": "11111111111", "nome": "Ana", "empresa_planilha": "PERSONA PRESTADORA LTDA",
             "obra_planilha": "HABITA SACOMA", "funcao": "PEDREIRO", "valor": 711.4, "beneficio": ""}
VINCULO = {"insumo": "IP00047", "produto": 3, "contrato": 1, "item": "16.07", "servico": "CPL00190"}
CADASTROS = {"pessoas": {"11111111111": [{"codigo": 100, "nome": "Ana Erp"}]}, "obras": {(8, "P064H"): "Habita Sacomã"},
             "vinculos_beneficio": {(8, "P064H"): VINCULO}}
DEPARA = {"empresas": {}, "obras": {}, "cargos": {},
          "beneficio_destinos": {(chave_beneficio("PERSONA PRESTADORA LTDA"), chave_beneficio("HABITA SACOMA")):
                                 {"empresa_erp": 8, "obra_erp": "P064H"}}}


def _codigos(r):
    return {p["codigo"] for p in r["pendencias"]}


def test_beneficio_usa_is01715_e_o_vinculo_de_beneficios_da_obra():
    origem = {"beneficios": [BENEFICIO], "empregados": [{"cpf": "11111111111", "banco": "ITAU 1"}]}
    r = processar_beneficios(origem, CADASTROS, DEPARA, PARAMS)
    assert r["resumo"]["pode_gerar"], r["pendencias"]
    (l,) = r["linhas"]
    assert (l["EMPRESA"], l["OBRA"], l["CODIGOFORNECEDOR"], l["NOMINALCHEQUE"], l["ITEMPROCESSO"], l["VALOR"]) == \
        (8, "P064H", 100, "Ana Erp", "IS01715", 711.4)
    assert (l["INSUMO"], l["ITEMPL"], l["SERVICO"], l["PRODUTO"], l["CONTRATO"], l["TIPOEMISSAO"]) == \
        ("IP00047", "16.07", "CPL00190", 3, 1, "Débito C/C")
    assert l["COMENTARIOPUBLICO"] == "BENEFICIO 10/2026 - Habita Sacomã" and l["_tipo"] == "Benefício admissional"


def test_par_sem_destino_e_obra_sem_vinculo_ficam_pendentes():
    outro = {**BENEFICIO, "cpf": "22222222222", "obra_planilha": "MARKETING"}
    origem = {"beneficios": [BENEFICIO, outro], "empregados": []}
    r = processar_beneficios(origem, {**CADASTROS, "vinculos_beneficio": {(8, "P064H"): {"motivo": "escolha"}}}, DEPARA, PARAMS)
    assert {"BENEFICIO_DESTINO", "BENEFICIO_VINCULO"} <= _codigos(r)
    assert [l["_ok"] for l in r["linhas"]] == [False, False]
    assert "INSUMO" in r["linhas"][0]["_faltando"] and "OBRA" in r["linhas"][1]["_faltando"]
    assert r["linhas"][1]["TIPOEMISSAO"] == "Débito Eletrônico"  # sem conta Itaú conhecida


def test_layout_anterior_com_codigos_do_uau_continua_valendo():
    antigo = {"linha_arquivo": 2, "cpf": "11111111111", "nome": "", "empresa": 8, "obra": "p064h", "funcao": "Pedreiro",
              "valor": 350.0, "beneficio": "VALE REFEICAO (OBRA)"}
    r = processar_beneficios({"beneficios": [antigo], "empregados": []}, CADASTROS, DEPARA, PARAMS)
    assert r["resumo"]["pode_gerar"] and r["linhas"][0]["OBRA"] == "P064H" and r["linhas"][0]["INSUMO"] == "IP00047"


def test_vencimento_passado_nao_entra_em_nenhum_lancamento():
    origem = {"beneficios": [BENEFICIO], "empregados": []}
    r = processar_beneficios(origem, CADASTROS, DEPARA, {**PARAMS, "vencimento": date(2026, 10, 28)})
    assert "VENCIMENTO_PASSADO" in _codigos(r)
    assert not r["linhas"][0]["_ok"] and "VENCIMENTO" in r["linhas"][0]["_faltando"]
    hoje = processar_beneficios(origem, CADASTROS, DEPARA, {**PARAMS, "vencimento": date(2026, 10, 29)})
    assert "VENCIMENTO_PASSADO" not in _codigos(hoje) and hoje["linhas"][0]["_ok"]  # hoje vale


def test_le_aba_lancamento():
    import tempfile
    from pathlib import Path
    caminho = Path(tempfile.mkdtemp()) / "beneficios.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "Outra aba"
    ws = wb.create_sheet("LANÇAMENTO")
    ws.append(["Nome", "CPF", "Cargo", "Obra", "Empresa", "Valor"])
    ws.append(["Ana", "111.111.111-11", "PEDREIRO", "HABITA  SACOMA", "PERSONA PRESTADORA LTDA", 894.7368421052633])
    ws.append([None, None, None, None, None, None])
    ws.append(["Bia", 22222222222, "SERVENTE", "TEEN - BUMERANGUE", "NEXUS LTDA", "R$ 1.067,84"])
    wb.save(caminho)
    (a, b) = ler_beneficios(str(caminho))
    assert (a["cpf"], a["valor"], a["empresa_planilha"], a["obra_planilha"], a["funcao"]) == \
        ("11111111111", 894.74, "PERSONA PRESTADORA LTDA", "HABITA SACOMA", "PEDREIRO")
    assert (b["cpf"], b["valor"], b["linha_arquivo"]) == ("22222222222", 1067.84, 4)


def test_vinculo_automatico_so_com_uma_opcao_de_beneficios():
    def plano(vinculos):
        return lambda e, o, atualizar=False: {"vinculos": vinculos}
    linha = {"produto": 3, "contrato": 1, "item": "16.07", "servico": "CPL00190", "mes_pl": "12/2026"}
    um = [{"codigo": "IP00047", "descricao": "Benefícios (Plano de Saúde e afins)", "linhas": [linha, {**linha, "mes_pl": "11/2026"}]},
          {"codigo": "IP00001", "descricao": "Pedreiro", "linhas": [linha]}]
    with _trocar(servico.uau, planejamento_obra=plano(um)):
        v = servico.vinculo_beneficio_da_obra(8, "P064H", {})
    assert v["automatico"] and (v["insumo"], v["item"]) == ("IP00047", "16.07") and len(v["opcoes"]) == 1
    dois = um + [{"codigo": "IP00046", "descricao": "Benefícios (Alimentação)", "linhas": [linha]}]
    with _trocar(servico.uau, planejamento_obra=plano(dois)):
        v = servico.vinculo_beneficio_da_obra(8, "P064H", {})
        assert not v.get("insumo") and "2 opções" in v["motivo"]
        escolhido = servico.vinculo_beneficio_da_obra(8, "P064H", {(8, "P064H"): {**linha, "insumo": "IP00046"}})
    assert escolhido["insumo"] == "IP00046" and not escolhido["automatico"]
    with _trocar(servico.uau, planejamento_obra=plano(um[1:])):
        assert "sem vínculo de benefícios" in servico.vinculo_beneficio_da_obra(8, "P064H", {})["motivo"]


def test_saldo_do_planejamento_mostra_quanto_falta():
    linha = {"EMPRESA": 8, "OBRA": "P054H", "PRODUTO": 3, "CONTRATO": 1, "INSUMO": "IP00044", "ITEMPL": "01.07",
             "SERVICO": "CPL00187", "MESPL": "2026-12-01", "VALOR": 700.0, "_gravacao": "Salários 10/2026"}
    destinos, sem = agrupar([linha, {**linha, "VALOR": 500.0}, {**linha, "ITEMPL": None},
                             {**linha, "INSUMO": "IP00099"}])
    assert len(sem) == 1 and mes_uau("2026-12-01") == "12/2026"
    plano = {"vinculos": [{"codigo": "IP00044", "descricao": "Mão de obra", "linhas": [
        {"produto": 3, "contrato": 1, "item": "01.07", "servico": "CPL00187", "mes_pl": "12/2026", "saldo": 1000.0,
         "descricao_servico": "Serviço"},
        {"produto": 3, "contrato": 1, "item": "01.07", "servico": "CPL00187", "mes_pl": "11/2026", "saldo": 9999.0}]}]}
    r = {d["insumo"]: d for d in confrontar(destinos, {(8, "P054H"): plano})}
    assert (r["IP00044"]["saldo"], r["IP00044"]["necessario"], r["IP00044"]["falta"], r["IP00044"]["situacao"]) == \
        (1000.0, 1200.0, 200.0, "insuficiente")
    assert (r["IP00099"]["falta"], r["IP00099"]["situacao"]) == (700.0, "sem_vinculo")
    sem_uau = confrontar(destinos, {(8, "P054H"): None})
    assert all(d["situacao"] == "sem_consulta" and d["falta"] is None for d in sem_uau)
