"""Relatório de Líquidos sem arquivo de Empregados: valem os colaboradores já cadastrados (db simulado)."""
import json
from contextlib import contextmanager

from backend.app import db, servico
from backend.app.engine import processar
from backend.tests.test_uau_instavel import _trocar


def test_cadastrados_juntam_todos_os_envios_e_o_mais_recente_vale():
    lotes = [{"criado_em": "2026-10-01T10:00:00", "origem": json.dumps({"empregados": [
                 {"cpf": "11111111111", "nome": "A", "cargo": "PEDREIRO"}, {"cpf": "22222222222", "nome": "B"}]})},
             {"criado_em": "2026-10-20T10:00:00", "origem": json.dumps({"empregados": [
                 {"cpf": "11111111111", "nome": "A", "cargo": "MESTRE"}]})},
             {"criado_em": "2026-10-25T10:00:00", "origem": json.dumps({"empregados": []})}]

    class Conn:
        def execute(self, *_):
            return lotes

    @contextmanager
    def transacao():
        yield Conn()

    with _trocar(db, transacao=transacao):
        c = db.colaboradores_cadastrados()
    assert c["criado_em"] == "2026-10-20T10:00:00"
    assert {e["cpf"]: e.get("cargo") for e in c["empregados"]} == {"11111111111": "MESTRE", "22222222222": None}


def test_so_liquido_cria_lote_com_os_cadastrados():
    salvo = {}
    pagamentos = [{"cpf": "11111111111", "nome": "A", "valor": 10.0, "centro_custo": ""}]
    with _trocar(db, colaboradores_cadastrados=lambda: {"criado_em": "2026-10-20T10:00:00",
                                                        "empregados": [{"cpf": "11111111111"}]},
                 salvar_lote=lambda i, o: salvo.update(origem=o),
                 registrar_valores_contabilidade=lambda e: salvo.update(registrou=True)), \
            _trocar(servico, ler_liquidos=lambda c: {"empresa": "X", "cnpj": "", "calculo": "", "competencia": None,
                                                     "pagamentos": pagamentos},
                    _resultado_do_lote=lambda i: {"id": i}):
        servico.criar_lote([], ["liquido.xlsx"])
    o = salvo["origem"]
    assert o["empregados"] == [{"cpf": "11111111111"}] and o["empregados_do_cadastro"] and "registrou" not in salvo
    assert "já cadastrados" in o["arquivos"]["empregados"][0]


def test_so_liquido_nao_avisa_ativos_sem_liquido_e_aponta_cpf_sem_cadastro():
    origem = {"liquidos": {"pagamentos": [{"cpf": "33333333333", "nome": "N", "valor": 5.0, "centro_custo": ""}],
                           "calculo": "Folha Mensal"},
              "empregados": [{"cpf": "11111111111", "situacao": "Trabalhando"}], "empregados_do_cadastro": True}
    depara = {"empresas": {}, "obras": {}, "cargos": {}, "colaboradores": {}, "avulsos": {}}
    r = processar(origem, {"pessoas": {}, "obras": {}, "classificacoes": {}}, depara,
                  {"tipo_importacao": "salario", "tipo_codigo": "IS00152"})
    codigos = {(p["codigo"], p["cpf"]) for p in r["pendencias"]}
    assert ("SEM_CONTABIL", "33333333333") in codigos
    assert not any(c == "SEM_LIQUIDO" for c, _ in codigos)
