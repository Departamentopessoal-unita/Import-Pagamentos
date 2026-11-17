"""Obra alterada manualmente na aba Colaboradores (no lugar da obra da contabilidade). Dados fictícios."""
from backend.app import db, main
from backend.app.engine import processar
from backend.tests.test_db import CPF_A, CPF_B, _empregado, banco_vazio
from backend.tests.test_uau_instavel import _trocar

PARAMS = {"tipo_importacao": "salario", "tipo_codigo": "IS00152"}


def _origem(*empregados):
    return {"empregados": list(empregados), "liquidos": {"calculo": "Folha Mensal", "pagamentos": [
        {"cpf": e["cpf"], "nome": e["nome"], "valor": 1000.0, "centro_custo": None} for e in empregados]}}


def _depara(manuais):
    return {"empresas": {1: 9}, "obras": {(1, db.normalizar("Obra Alfa")): (9, "OB01")},
            "cargos": {(9, db.normalizar("Pedreiro"), "OB01"): {"insumo": "IP001"},
                       (9, db.normalizar("Pedreiro"), "OB02"): {"insumo": "IP002"}},
            "colaboradores": {}, "avulsos": {}, "obras_manuais": manuais}


def _linha(r, cpf):
    return next(l for l in r["linhas"] if l["_cpf"] == cpf)


def test_importacao_usa_a_obra_manual_e_avisa():
    origem = _origem(_empregado(CPF_A, "Ana Teste"), _empregado(CPF_B, "Bruno Teste"))
    manual = {f"{CPF_A}|1": {"empresa_erp": 9, "obra_erp": "OB02", "insumo": None, "obra_contabilidade": "OB01"}}
    r = processar(origem, {"pessoas": {}, "obras": {}, "classificacoes": {}}, _depara(manual), PARAMS)
    a, b = _linha(r, CPF_A), _linha(r, CPF_B)
    assert (a["EMPRESA"], a["OBRA"], a["INSUMO"]) == (9, "OB02", "IP002")  # vínculo pelo DE/PARA de Cargo da nova obra
    assert (b["OBRA"], b["INSUMO"]) == ("OB01", "IP001")  # sem troca: a da contabilidade
    aviso = [p for p in r["pendencias"] if p["codigo"] == "OBRA_MANUAL"]
    assert len(aviso) == 1 and aviso[0]["nivel"] == "aviso" and "OB01" in aviso[0]["mensagem"]
    # Vínculo escolhido na aba vale no lugar do DE/PARA; nova obra sem vínculo nenhum gera pendência.
    manual[f"{CPF_A}|1"]["insumo"] = "IP777"
    assert _linha(processar(origem, {"pessoas": {}, "obras": {}, "classificacoes": {}}, _depara(manual), PARAMS),
                  CPF_A)["INSUMO"] == "IP777"
    manual[f"{CPF_A}|1"].update(obra_erp="OB03", insumo=None)
    r = processar(origem, {"pessoas": {}, "obras": {}, "classificacoes": {}}, _depara(manual), PARAMS)
    assert any(p["codigo"] == "VINCULO_COLABORADOR" and p["cpf"] == CPF_A for p in r["pendencias"])


def test_aba_mostra_a_troca_e_volta_a_contabilidade():
    with banco_vazio():
        db.salvar_depara_empresa(1, 9)
        db.salvar_depara_obra(1, "Obra Alfa", "OB01")
        db.salvar_depara_cargo(9, "Pedreiro", "OB02", "IP002")
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste")]})
        chave = f"{CPF_A}|1"
        db.salvar_obra_manual(chave, CPF_A, 9, "OB02", None, "OB01")
        db.salvar_obra_manual(chave, CPF_A, 9, "OB05", None, "OB02")  # trocar de novo mantém a da contabilidade
        assert db.obras_manuais()[chave]["obra_contabilidade"] == "OB01"
        db.salvar_obra_manual(chave, CPF_A, 9, "OB02", None, None)
        c = db.relacao_colaboradores()["colaboradores"][0]
        assert (c["obra_erp"], c["insumo"], c["obra_manual"], c["obra_contabilidade"]) == ("OB02", "IP002", True, "OB01")
        assert db.carregar_depara()["obras_manuais"][chave]["obra_erp"] == "OB02"
        assert db.remover_obra_manual(chave) and not db.remover_obra_manual(chave)
        c = db.relacao_colaboradores()["colaboradores"][0]
        assert c["obra_erp"] == "OB01" and not c.get("obra_manual")


def test_rota_confere_na_uau_e_recusa_marka():
    from fastapi.testclient import TestClient
    with banco_vazio(), _trocar(main, _obra_e_vinculo_na_uau=lambda emp, obra, insumo: (obra.upper(), insumo)):
        cliente = TestClient(main.app)
        r = cliente.post("/api/depara/colaboradores/obra-manual",
                         json={"chave": f"{CPF_A}|1", "empresa_erp": 9, "obra_erp": "ob02", "obra_contabilidade": "OB01"})
        assert r.status_code == 200 and db.obras_manuais()[f"{CPF_A}|1"]["obra_erp"] == "OB02"
        assert cliente.post("/api/depara/colaboradores/obra-manual",
                            json={"chave": f"{CPF_A}|90193", "empresa_erp": 45, "obra_erp": "X"}).status_code == 400
        assert cliente.post("/api/depara/colaboradores/obra-manual/remover", json={"chave": f"{CPF_A}|1"}).status_code == 200
        assert cliente.post("/api/depara/colaboradores/obra-manual/remover", json={"chave": f"{CPF_A}|1"}).status_code == 404
