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


def test_troca_de_empresa_e_obra():
    with banco_vazio():
        db.salvar_depara_empresa(1, 9)
        db.salvar_depara_obra(1, "Obra Alfa", "OB01")
        db.salvar_depara_cargo(57, "Pedreiro", "OB57", "IP057")
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste")]})
        db.salvar_obra_manual(f"{CPF_A}|1", CPF_A, 57, "OB57", None, "OB01", 9)
        c = db.relacao_colaboradores()["colaboradores"][0]
        assert (c["empresa_erp"], c["obra_erp"], c["insumo"]) == (57, "OB57", "IP057")
        assert (c["empresa_contabilidade"], c["obra_contabilidade"]) == (9, "OB01")
    origem = _origem(_empregado(CPF_A, "Ana Teste"))
    manual = {f"{CPF_A}|1": {"empresa_erp": 57, "obra_erp": "OB57", "insumo": "IP057",
                             "obra_contabilidade": "OB01", "empresa_contabilidade": 9}}
    r = processar(origem, {"pessoas": {}, "obras": {}, "classificacoes": {}}, _depara(manual), PARAMS)
    assert (_linha(r, CPF_A)["EMPRESA"], _linha(r, CPF_A)["OBRA"]) == (57, "OB57")
    assert "57 / OB57" in next(p["mensagem"] for p in r["pendencias"] if p["codigo"] == "OBRA_MANUAL")


def test_rota_recusa_empresa_inativa():
    from fastapi.testclient import TestClient
    from backend.app import uau

    def inativa(empresa):
        raise uau.ConsultaInvalida(f"A empresa {empresa} não está entre as empresas ativas da UAU.")
    with banco_vazio(), _trocar(uau, validar_empresa_ativa=inativa):
        r = TestClient(main.app).post("/api/depara/colaboradores/obra-manual",
                                      json={"chave": f"{CPF_A}|1", "empresa_erp": 999, "obra_erp": "X"})
        assert r.status_code == 400 and db.obras_manuais() == {}


def test_admitidos_do_beneficio_viram_linhas_de_colaboradores():
    with banco_vazio():
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste")]})
        db.salvar_destino_beneficio("EMPRESA X", "OBRA LIGADA", 8, "P020H")
        db.salvar_lote("B1", {"tipo": "beneficio", "empregados": [], "beneficios": [
            {"cpf": CPF_A, "nome": "Ana Teste", "empresa_planilha": "EMPRESA X", "obra_planilha": "OBRA LIGADA",
             "funcao": "PEDREIRO", "valor": 100.0},  # já na lista: não repete
            {"cpf": CPF_B, "nome": "Bruno Teste", "empresa_planilha": "EMPRESA X", "obra_planilha": "OBRA LIGADA",
             "funcao": "SERVENTE", "valor": 100.0},
            {"cpf": "00000000434", "nome": "Carla Teste", "empresa_planilha": "EMPRESA X", "obra_planilha": "OBRA NOVA",
             "funcao": "SERVENTE", "valor": 100.0}]})
        por_cpf = {}
        for c in db.relacao_colaboradores()["colaboradores"]:
            assert c["cpf"] not in por_cpf  # ninguém repetido
            por_cpf[c["cpf"]] = c
        bruno, carla = por_cpf[CPF_B], por_cpf["00000000434"]
        assert bruno["beneficio"] and bruno["avulso"] and not bruno["cadastrado"]
        assert (bruno["empresa_erp"], bruno["obra_erp"], bruno["nome"]) == (8, "P020H", "Bruno Teste")
        assert carla["obra_sem_cadastro"] and carla["obra_erp"] is None and carla["obra_planilha"] == "OBRA NOVA"
        assert not por_cpf[CPF_A].get("beneficio")
        # Cadastrado na aba (empresa, obra e vínculo): vale o cadastro.
        db.salvar_avulso(CPF_B, "Bruno Teste", 57, "OB57", "IP057")
        bruno = next(c for c in db.relacao_colaboradores()["colaboradores"] if c["cpf"] == CPF_B)
        assert (bruno["empresa_erp"], bruno["obra_erp"], bruno["insumo"], bruno["cadastrado"]) == (57, "OB57", "IP057", True)
