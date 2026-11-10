"""BANCO e CONTA pela empresa UAU (Parâmetros); empresa sem cadastro só gera aviso, sem travar."""
from backend.app.config import CONTAS_EMPRESAS_PADRAO
from backend.app.engine import AVISO, aplicar_conta_da_empresa


def test_banco_e_conta_pela_empresa_e_aviso_sem_travar():
    resultado = {"linhas": [{"EMPRESA": 8, "_ok": True}, {"EMPRESA": 68, "_ok": True}, {"EMPRESA": 57, "_ok": True},
                            {"EMPRESA": 57, "_ok": True}, {"EMPRESA": None, "_ok": False}],
                 "pendencias": [], "resumo": {"avisos": 0, "pode_gerar": True}}
    aplicar_conta_da_empresa(resultado, CONTAS_EMPRESAS_PADRAO)
    l8, l68, l57 = resultado["linhas"][:3]
    assert (l8["BANCO"], l8["CONTA"]) == ("341", "98423-0") and (l68["BANCO"], l68["CONTA"]) == ("341", "97787-9")
    assert (l57["BANCO"], l57["CONTA"]) == (None, None) and l57["_ok"]  # continua 100% OK
    (aviso,) = resultado["pendencias"]
    assert aviso["nivel"] == AVISO and aviso["codigo"] == "BANCO_CONTA_EMPRESA" and "Empresa 57" in aviso["mensagem"]
    assert "2 linha(s)" in aviso["mensagem"] and resultado["resumo"] == {"avisos": 1, "pode_gerar": True}
