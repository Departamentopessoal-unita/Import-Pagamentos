"""Excluir colaborador da aba Preenchimentos › Colaboradores (quem saiu da empresa). Dados fictícios."""
from backend.app import db
from backend.tests.test_db import CPF_A, CPF_B, CPF_C, _empregado, banco_vazio


def _linhas():
    return {c["chave"]: c for c in db.relacao_colaboradores()["colaboradores"]}


def _excluir(*chaves):
    return db.excluir_colaboradores([{"chave": c, "cpf": c.split("|")[0], "nome": "Teste"} for c in chaves])


def _excluido_em(data):
    excluidos = db.colaboradores_excluidos()
    for dados in excluidos.values():
        dados["excluido_em"] = data
    db._salvar_config(db.CHAVE_EXCLUIDOS, excluidos)


def test_excluir_esconde_e_restaurar_devolve():
    with banco_vazio():
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste"), _empregado(CPF_B, "Bruno Teste")],
                              "liquidos": {"pagamentos": [{"cpf": CPF_A, "nome": "Ana Teste"}]}})
        db.salvar_classificacoes([{"cpf": CPF_B, "empresa_erp": 9, "obra_erp": "OB01", "insumo": "IP002",
                                   "produto": 1, "contrato": 1, "item": "1.1"}])
        assert set(_linhas()) == {f"{CPF_A}|1", f"{CPF_B}|1"}

        assert _excluir(f"{CPF_B}|1") == 1
        assert _excluir(f"{CPF_B}|1") == 0  # já estava
        rel = db.relacao_colaboradores()
        assert {c["cpf"] for c in rel["colaboradores"]} == {CPF_A}
        assert [e["chave"] for e in rel["excluidos"]] == [f"{CPF_B}|1"] and rel["excluidos"][0]["cpf"] == CPF_B
        assert CPF_B in db.carregar_classificacoes()  # nada além da lista é apagado

        assert db.restaurar_colaborador(f"{CPF_B}|1") and not db.restaurar_colaborador(f"{CPF_B}|1")
        assert set(_linhas()) == {f"{CPF_A}|1", f"{CPF_B}|1"} and db.relacao_colaboradores()["excluidos"] == []


def test_demitido_numa_empresa_e_ativo_em_outra():
    """Excluir a linha demitida (empresa 131) não esconde a mesma pessoa trabalhando na Miraus."""
    with banco_vazio():
        demitido = {**_empregado(CPF_A, "Ana Teste", cod=131), "situacao": "Demitido"}
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [demitido],
                              "liquidos": {"pagamentos": [{"cpf": CPF_A, "nome": "Ana Teste"}]}})
        db.salvar_lote("M1", {"fonte": "miraus", "empregados": [_empregado(CPF_A, "Ana Teste", cod=80043)],
                              "liquidos": {"pagamentos": [{"cpf": CPF_A, "nome": "Ana Teste"}]}})
        assert set(_linhas()) == {f"{CPF_A}|131", f"{CPF_A}|80043"}
        _excluir(f"{CPF_A}|131")
        _excluido_em("2000-01-01T00:00:00")  # os envios são "depois" da exclusão
        # Paga de novo, mas a outra linha da mesma pessoa está à vista: a demitida continua fora.
        assert set(_linhas()) == {f"{CPF_A}|80043"}


def test_excluido_que_volta_a_receber_reaparece():
    with banco_vazio():
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste"), _empregado(CPF_B, "Bruno Teste")],
                              "liquidos": {"pagamentos": [{"cpf": CPF_A, "nome": "Ana Teste"}]}})
        _excluir(f"{CPF_A}|1", f"{CPF_B}|1", f"{CPF_C}|avulso")
        # Envio anterior à exclusão: o pagamento dele não traz ninguém de volta.
        _excluido_em("2999-01-01T00:00:00")
        assert _linhas() == {}
        # O mesmo lote reenviado depois da exclusão, com pagamento para a Ana e a Carla (fora do Empregados): voltam
        # com o selo; o Bruno, sem pagamento, continua fora.
        _excluido_em("2000-01-01T00:00:00")
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste"), _empregado(CPF_B, "Bruno Teste")],
                              "liquidos": {"pagamentos": [{"cpf": CPF_A, "nome": "Ana Teste"},
                                                          {"cpf": CPF_C, "nome": "Carla Teste"}]}})
        linhas = _linhas()
        assert set(linhas) == {f"{CPF_A}|1", f"{CPF_C}|avulso"}
        assert linhas[f"{CPF_A}|1"]["voltou"] and linhas[f"{CPF_C}|avulso"]["voltou"]
        assert all("_pago_em" not in c for c in linhas.values())


def test_rota_excluir_e_restaurar():
    from fastapi.testclient import TestClient
    from backend.app.main import app
    with banco_vazio():
        db.salvar_lote("L1", {"tipo": "salario", "empregados": [_empregado(CPF_A, "Ana Teste")]})
        cliente = TestClient(app)
        chave = f"{CPF_A}|1"
        r = cliente.post("/api/depara/colaboradores/excluir", json=[{"chave": chave, "nome": "Ana Teste", "empresa": "9 – TESTE"}])
        assert r.status_code == 200 and r.json()["excluidos"] == 1
        dados = cliente.get("/api/depara/colaboradores").json()
        assert dados["colaboradores"] == [] and dados["excluidos"][0]["empresa"] == "9 – TESTE"
        assert cliente.post("/api/depara/colaboradores/excluir", json=[]).status_code == 400
        assert cliente.post("/api/depara/colaboradores/excluir", json=[{"chave": "123|1"}]).status_code in (400, 422)
        assert cliente.post("/api/depara/colaboradores/excluir", json=[{"chave": f"{CPF_A}|x; drop"}]).status_code == 400
        assert cliente.post("/api/depara/colaboradores/restaurar", json={"chave": chave}).status_code == 200
        assert cliente.post("/api/depara/colaboradores/restaurar", json={"chave": chave}).status_code == 404
        assert [c["cpf"] for c in cliente.get("/api/depara/colaboradores").json()["colaboradores"]] == [CPF_A]
