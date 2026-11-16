"""Camada de banco: cada função do db.py num banco vazio. Roda no SQLite (temporário); com a variável
TESTE_DATABASE_URL, roda também no Postgres (um banco descartável com as migrations de supabase/migrations).
Dados fictícios: nenhum CPF ou nome real."""
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from backend.app import db

CPF_A, CPF_B, CPF_C = "00000000191", "00000000272", "00000000353"
TABELAS = ("ctb_empresas", "ctb_centros", "ctb_cargos", "ctb_cargos_obra", "ben_cargos_obra", "depara_empresas",
           "depara_obras", "depara_cargos", "colaborador_classificacao", "colaborador_destino", "colaborador_avulso",
           "beneficio_destino", "beneficio_vinculo", "historico", "configuracoes", "lotes", "processos_uau")


@contextmanager
def banco_vazio():
    """SQLite temporário ou, com TESTE_DATABASE_URL, o Postgres de teste com as tabelas esvaziadas."""
    antes = (db.POSTGRES, db.DATABASE_URL, db.DB_PATH, db._pool)
    url = os.environ.get("TESTE_DATABASE_URL")
    try:
        if url:
            db.POSTGRES, db.DATABASE_URL, db._pool = True, url, None
            with db.transacao() as conn:
                conn.execute("TRUNCATE " + ", ".join(TABELAS) + " RESTART IDENTITY")
        else:
            db.POSTGRES, db._pool = False, None
            db.DB_PATH = Path(tempfile.mkdtemp()) / "teste.sqlite3"
        db.inicializar()
        yield
    finally:
        if db._pool is not None and db._pool is not antes[3]:
            db._pool.close()
        db.POSTGRES, db.DATABASE_URL, db.DB_PATH, db._pool = antes


def _empregado(cpf, nome, cod=1, centro="Obra Alfa", cargo="Pedreiro"):
    return {"cpf": cpf, "nome": nome, "cod_empresa": cod, "razao_empresa": "EMPRESA TESTE", "centro_custo": centro,
            "cargo": cargo, "situacao": "Ativo"}


def test_configuracoes_e_parametros():
    with banco_vazio():
        assert db.obter_tipos_lancamento()
        db.salvar_preenchimentos({"vencimento": "2026-11-10", "observacao": "teste ç"})
        assert db.obter_preenchimentos()["observacao"] == "teste ç"
        db.salvar_contas_empresas({"8": {"banco": "341", "conta": "1-0"}})
        db.salvar_contas_empresas({"8": {"banco": "341", "conta": "2-0"}})  # substitui
        assert db.obter_contas_empresas() == {"8": {"banco": "341", "conta": "2-0"}}
        db.salvar_guias({"38": {"fgts": 10.567}})
        assert db.obter_guias() == {"38": {"fgts": 10.57}}
        db.salvar_itemprocesso_por_cpf([{"cpf": CPF_A, "codigo": "1", "descricao": "x"}])
        assert db.obter_itemprocesso_por_cpf()[0]["cpf"] == CPF_A


def test_historico_e_processos():
    with banco_vazio():
        reg = {"tipo": "salario", "competencia": "2026-10", "lote_id": "L1", "assinatura": "h1",
               "resumo": {"total": 10.5, "empresas": [8]}, "linhas": [{"NUMERO": 1, "EMPRESA": 8, "NOME": "Fulano ã"}],
               "preenchimentos": {"vencimento": "2026-11-05"}}
        id1 = db.gravar_historico(reg)
        assert isinstance(id1, int)
        h = db.obter_historico(id1)
        assert h["resumo"]["total"] == 10.5 and h["linhas"][0]["NOME"] == "Fulano ã"
        assert db.historico_do_tipo("salario", "2026-10")["id"] == id1
        assert db.historico_do_lote("L1", "salario")["id"] == id1
        assert db.empresas_do_historico(id1) == [8]
        id2 = db.gravar_historico({**reg, "competencia": "2026-11", "lote_id": "L2"})
        assert [r["competencia"] for r in db.listar_historico("salario")] == ["2026-11", "2026-10"]

        db.registrar_processo(id1, 1, "enviando")
        db.registrar_processo(id1, 1, "gerado", 555, "ok")
        db.registrar_processo(id1, 2, "erro", None, "recusado")
        db.registrar_complemento(id1, 1, "NF1", True, "completo")
        p = db.processos_da_gravacao(id1)
        assert p[1]["numero_processo"] == 555 and p[1]["numero_nota"] == "NF1" and p[1]["observacao_ok"] == 1
        assert db.qtd_processos_no_uau(id1) == 1
        db.registrar_processo(id1, 1, "gerado", 556)  # nova situação zera nota e observação
        assert db.processos_da_gravacao(id1)[1]["numero_nota"] is None

        db.atualizar_historico(id1, {**reg, "assinatura": "h2"}, [2])
        assert db.obter_historico(id1)["assinatura"] == "h2" and 2 not in db.processos_da_gravacao(id1)
        db.salvar_bases_encargos({"38": id1})
        assert db.excluir_historico(id1) and db.obter_historico(id1) is None
        assert db.obter_bases_encargos() == {} and db.processos_da_gravacao(id1) == {}
        assert db.gravar_historico({**reg, "competencia": "2026-11", "lote_id": "L3"}) != id2  # substitui


def test_contabilidade_depara_e_colaboradores():
    with banco_vazio():
        empregados = [_empregado(CPF_A, "Ana Teste"), _empregado(CPF_B, "Bruno Teste", cargo="Servente")]
        db.registrar_valores_contabilidade(empregados)
        db.registrar_valores_contabilidade([{**empregados[0], "razao_empresa": ""}])  # razão vazia não apaga
        v = db.valores_contabilidade()
        assert v["empresas"][0]["razao"] == "EMPRESA TESTE" and len(v["cargos"]) == 2

        db.salvar_depara_empresa(1, 8)
        db.salvar_depara_empresa(1, 9)
        assert db.empresa_erp_da_contabilidade(1) == 9 and db.empresas_erp_do_depara() == [9]
        db.salvar_depara_obra(1, "Obra Alfa", "OB01")
        db.salvar_depara_cargo(9, "Pedreiro", "OB01", "IP001")
        db.salvar_depara_cargo(9, "Pedreiro", "OB01", "IP002", "1.1")
        cargos = db.listar_depara_cargos()
        assert len(cargos) == 1 and cargos[0]["insumo"] == "IP002" and cargos[0]["item"] == "1.1"
        assert db.listar_depara_obras()[0]["obra_erp"] == "OB01"
        mapa = db.carregar_depara()
        assert mapa["obras"][(1, db.normalizar("Obra Alfa"))] == (9, "OB01")

        db.salvar_lote("L1", {"tipo": "salario", "empregados": empregados,
                              "liquidos": {"pagamentos": [{"cpf": CPF_C, "nome": "Carla Teste"}]}})
        db.salvar_classificacoes([{"cpf": CPF_A, "empresa_erp": 9, "obra_erp": "OB01", "insumo": "IP002",
                                   "produto": 1, "contrato": 2, "item": "1.1", "automatica": True}])
        db.salvar_classificacoes([{"cpf": CPF_A, "empresa_erp": 9, "obra_erp": "OB01", "insumo": "IP002",
                                   "produto": 1, "contrato": 3, "item": "1.1"}])
        assert db.carregar_classificacoes()[CPF_A]["contrato"] == 3
        db.salvar_avulso(CPF_C, "Carla Teste", 9, "OB01", "IP002")
        db.salvar_avulso(CPF_C, "Carla Teste", 9, "OB02", None)
        assert db.carregar_avulsos()[CPF_C]["obra_erp"] == "OB02"
        rel = db.relacao_colaboradores()
        por_cpf = {c["cpf"]: c for c in rel["colaboradores"]}
        assert rel["lote"]["id"] == "L1" and set(por_cpf) == {CPF_A, CPF_B, CPF_C}
        assert por_cpf[CPF_A]["classificacao"]["contrato"] == 3 and por_cpf[CPF_C]["avulso"]
        assert db.remover_avulso(CPF_C) and not db.remover_avulso(CPF_C)
        assert db.remover_classificacoes([CPF_A]) >= 1

        db.salvar_destino(CPF_B, 45, "OB09", "IP009")
        db.salvar_destino(CPF_B, 45, "OB10", "IP010")
        assert db.carregar_destinos()[CPF_B]["obra_erp"] == "OB10"

        assert db.ultimos_empregados()["empregados"][0]["cpf"] == CPF_A
        db.salvar_lote("M1", {"fonte": "marka", "empregados": [_empregado(CPF_C, "Carla Teste", cod=80045)]})
        assert db.ultimos_empregados()["criado_em"]  # Marka não conta como Empregados
        assert {e["cpf"] for e in db.colaboradores_cadastrados()["empregados"]} == {CPF_A, CPF_B}
        assert db.atualizar_tipo_lote("L1", "adiantamento") and db.obter_lote("L1")["origem"]["tipo"] == "adiantamento"

        assert db.importar_depara([{"cod_empresa_contabilidade": 2, "empresa_erp": 7, "obra_contabilidade": "Obra B",
                                    "obra_erp": "OB07"}],
                                  [{"empresa_erp": 7, "cargo_contabilidade": "Servente", "obra_erp": "OB07",
                                    "insumo": "IP777"}]) == {"obras": 1, "cargos": 1}
        assert db.empresas_erp_do_depara() == [7] and db.listar_depara_cargos()[0]["insumo"] == "IP777"
        assert db.remover_depara_cargo(db.listar_depara_cargos()[0]["id"])
        assert db.remover_depara_obra(2, db.normalizar("Obra B")) and db.remover_depara_empresa(2)


def test_perfis_e_auditoria_no_postgres():
    """Só com TESTE_DATABASE_URL (a tabela perfis e as colunas de auditoria existem só no Supabase)."""
    if not os.environ.get("TESTE_DATABASE_URL"):
        return
    with banco_vazio():
        with db.transacao() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM perfis ORDER BY email")]
        assert len(ids) >= 2, "o script de teste cria dois usuários em auth.users"
        admin, outro = str(ids[0]), str(ids[1])
        assert db.salvar_perfil(admin, "admin", True, "Admin Teste")
        assert db.obter_perfil(admin)["papel"] == "admin" and db.obter_perfil(admin)["nome"] == "Admin Teste"
        assert db.qtd_admins_ativos() == 1 and db.qtd_admins_ativos(exceto=admin) == 0
        assert db.salvar_perfil(outro, "importador", False, None) and not db.obter_perfil(outro)["ativo"]
        assert len(db.listar_perfis()) == len(ids)

        marca = db.usuario_atual.set(admin)
        try:
            id_h = db.gravar_historico({"tipo": "salario", "competencia": "2026-10", "assinatura": "h", "resumo": {},
                                        "linhas": [], "preenchimentos": {}})
            db.registrar_processo(id_h, 1, "gerado", 1)
            db.salvar_lote("L1", {"tipo": "salario"})
            db.salvar_preenchimentos({})
        finally:
            db.usuario_atual.reset(marca)
        with db.transacao() as conn:
            assert str(conn.execute("SELECT gravado_por FROM historico").fetchone()[0]) == admin
            assert str(conn.execute("SELECT enviado_por FROM processos_uau").fetchone()[0]) == admin
            assert str(conn.execute("SELECT criado_por FROM lotes").fetchone()[0]) == admin
            assert str(conn.execute("SELECT atualizado_por FROM configuracoes WHERE chave = 'preenchimentos'")
                       .fetchone()[0]) == admin


def test_cache_uau_no_postgres():
    if not os.environ.get("TESTE_DATABASE_URL"):
        assert db.cache_uau_ler(["x"]) == {} if not db.POSTGRES else True  # SQLite: sem cache no banco
        return
    with banco_vazio():
        with db.transacao() as conn:
            conn.execute("DELETE FROM uau_cache")
        db.cache_uau_gravar({"empresas|{}": [{"Codigo_emp": 8}], "pessoa|00000000191": []})
        db.cache_uau_gravar({"empresas|{}": [{"Codigo_emp": 9}]})
        lido = db.cache_uau_ler(["empresas|{}", "pessoa|00000000191", "nao-existe"])
        assert set(lido) == {"empresas|{}", "pessoa|00000000191"}
        assert lido["empresas|{}"][1] == [{"Codigo_emp": 9}] and lido["pessoa|00000000191"][1] == []
        import time
        assert abs(lido["empresas|{}"][0] - time.time()) < 120


def test_beneficio_e_miraus():
    with banco_vazio():
        db.salvar_destino_beneficio("Empresa X", "Obra Y", 9, "OB01", automatico=True)
        db.salvar_destino_beneficio("Empresa X", "Obra Y", 9, "OB02")
        d = list(db.carregar_destinos_beneficio().values())[0]
        assert d["obra_erp"] == "OB02" and d["automatico"] == 0
        linha = {"insumo": "IS01715", "produto": 1, "contrato": 2, "item": "3.1", "servico": "S1"}
        db.salvar_vinculo_beneficio(9, "OB02", linha)
        db.salvar_vinculo_beneficio(9, "OB02", {**linha, "item": "3.2"})
        assert db.carregar_vinculos_beneficio()[(9, "OB02")]["item"] == "3.2"
        db.salvar_vinculo_beneficio(9, "OB02", None)
        assert db.carregar_vinculos_beneficio() == {}
        db.salvar_lote("B1", {"tipo": "beneficio", "beneficios": []})
        assert db.ultimo_lote_beneficio()["id"] == "B1"
        db.registrar_cargos_beneficio([{"empresa": 9, "obra": "OB02", "funcao": "Servente"}])

        db.registrar_valores_contabilidade([_empregado(CPF_A, "Ana Teste", cod=db.MIRAUS_COD_EMPRESA,
                                                       centro="Miraus", cargo="Eletricista")])
        assert db.descricoes_cargos(db.MIRAUS_COD_EMPRESA) == ["Eletricista"]
        miraus = [c for c in db.valores_contabilidade()["cargos"] if c.get("fonte") == "miraus"]
        assert miraus and miraus[0]["obra_erp"] == db.MIRAUS["obra_erp"]


def test_linhas_das_gravacoes_numa_consulta_e_em_memoria():
    with banco_vazio():
        db._linhas_em_memoria.clear()
        base = {"tipo": "salario", "resumo": {}, "preenchimentos": {}}
        id1 = db.gravar_historico({**base, "competencia": "2026-10-a", "assinatura": "a1", "linhas": [{"VALOR": 1}]})
        id2 = db.gravar_historico({**base, "competencia": "2026-10-b", "assinatura": "b1", "linhas": [{"VALOR": 2}]})
        metas = db.listar_historico("salario")
        assert db.linhas_das_gravacoes(metas) == {id1: [{"VALOR": 1}], id2: [{"VALOR": 2}]}
        consultas = []
        original = db.transacao
        db.transacao = lambda: (consultas.append(1), original())[1]
        try:
            assert db.linhas_das_gravacoes(metas)[id2] == [{"VALOR": 2}] and consultas == []  # da memória
        finally:
            db.transacao = original
        db.atualizar_historico(id2, {**base, "assinatura": "b2", "linhas": [{"VALOR": 3}]}, [])
        assert db.linhas_das_gravacoes(db.listar_historico("salario"))[id2] == [{"VALOR": 3}]  # mudou: lê de novo
