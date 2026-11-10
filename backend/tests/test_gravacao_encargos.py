"""Encargos: cada gravação é identificada pelas guias (empresa × encargo); outra guia vira outra gravação (db simulado)."""
from backend.app import db, servico
from backend.tests.test_uau_instavel import _trocar

SINTRACON_45 = [{"NUMERO": 1, "EMPRESA": 45, "ITEMPROCESSO": "TR00010", "VALOR": 10.0}]
SECONCI_38 = [{"NUMERO": 1, "EMPRESA": 38, "ITEMPROCESSO": "IS01692", "VALOR": 20.0}]
HISTORICO = [{"id": 16, "competencia": "2026-10", "gravado_em": "2026-10-28T10:01:47", "assinatura": "x"}]


def _com_historico(linhas_por_id):
    return _trocar(db, listar_historico=lambda tipo=None: HISTORICO,
                   obter_historico=lambda i, com_linhas=True: {"id": i, "linhas": linhas_por_id[i]})


def test_outra_guia_nao_e_a_gravacao_existente_e_guia_repetida_avisa():
    with _com_historico({16: SINTRACON_45}):
        s = servico._situacao_encargos("2026-10", SECONCI_38)
        assert s["gravado"] is None and s["ja_importadas"] == []  # SECONCI da 38 não tem nada com o SINTRACON da 45
        s = servico._situacao_encargos("2026-10", SINTRACON_45 + SECONCI_38)
        assert s["gravado"] is None and s["ja_importadas"][0]["empresas"] == "45 (SINTRACON)"
        s = servico._situacao_encargos("2026-10", SINTRACON_45)
        assert s["gravado"]["id"] == 16


def test_gravar_cria_nova_gravacao_sem_travar_pela_que_tem_processos():
    feito = {}
    resultado = {"linhas": SECONCI_38, "competencia": "2026-10", "resumo": {"linhas": 1}, "gravado": None}
    with _trocar(servico, consultar_encargos=lambda: resultado, _tem_processos_no_uau=lambda i: True), \
            _trocar(db, gravar_historico=lambda r: feito.update(nova=r) or 30, obter_preenchimentos=lambda: {},
                    obter_guias=lambda: {}, obter_bases_encargos=lambda: {}, obter_pagamentos_guias=lambda: {},
                    obter_historico=lambda i, com_linhas=True: {"id": i}):
        servico.gravar_encargos()
    assert feito["nova"]["tipo"] == "encargos" and feito["nova"]["competencia"].startswith("2026-10-")
    assert feito["nova"]["resumo"]["empresas"] == [38]
    # As mesmas guias de uma gravação com processos no UAU: recusa (não substitui o que já foi enviado).
    with _trocar(servico, consultar_encargos=lambda: {**resultado, "gravado": {"id": 16}}, _tem_processos_no_uau=lambda i: True), \
            _trocar(db, obter_preenchimentos=lambda: {}, obter_guias=lambda: {}, obter_bases_encargos=lambda: {},
                    obter_pagamentos_guias=lambda: {}):
        try:
            servico.gravar_encargos()
            raise AssertionError("deveria recusar")
        except servico.RegraDeNegocio as erro:
            assert "outras empresas" in str(erro)
