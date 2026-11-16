"""Vencimento e forma de pagamento (código de barras ou Pix) por guia de encargo, até a parcela do processo no UAU."""
from datetime import date

from backend.app.config import ENCARGOS
from backend.app.engine import processar_encargos
from backend.app.processos import montar_processo, montar_processo_modelo
from backend.app.servico import RegraDeNegocio, limpar_codigo_pagamento

SALARIOS = [
    {"EMPRESA": 8, "OBRA": "P054H", "PRODUTO": 3, "CONTRATO": 1, "ITEMPL": "01.07", "INSUMO": "IP00044", "SERVICO": "CPL1", "VALOR": 3000.0},
    {"EMPRESA": 8, "OBRA": "P054W", "PRODUTO": 3, "CONTRATO": 1, "ITEMPL": "01.08", "INSUMO": "IP00045", "SERVICO": "CPL2", "VALOR": 1000.0},
]
PARAMS = {"vencimento": date(2026, 11, 5), "mes_referencia": "2026-10", "mes_planejamento": date(2026, 12, 1),
          "observacao": "FOPAG 10/2026", "hoje": date(2026, 10, 29)}

def _plano(*linhas_servico):
    """Planejamento com IP00641 e IP00642, uma linha por serviço informado."""
    linhas = [{"produto": 12, "contrato": 1, "item": f"16.0{i + 5}", "servico": s, "mes_pl": "12/2026"}
              for i, s in enumerate(linhas_servico)]
    return {"vinculos": [{"codigo": "IP00641", "descricao": "Encargos sobre folha de pagamento", "linhas": linhas},
                         {"codigo": "IP00642", "descricao": "Sindicato/Seconsi", "linhas": linhas}]}


PLANEJAMENTOS = {(8, "P054H"): _plano("CPL00162"), (8, "P054W"): _plano("CPL00162")}
BARRAS = "8" * 48                      # guia de arrecadação (começa com 8)
BOLETO_ITAU = "341" + "9" * 44           # boleto do Itaú
BOLETO_SANTANDER = "033" + "9" * 44      # boleto de outro banco
PIX = "00020126580014br.gov.bcb.pix0136teste5204000053039865802BR6304ABCD"


def test_cada_guia_leva_o_seu_vencimento_e_codigo_para_todas_as_linhas_do_rateio():
    guias = {"8": {"INSS": 1000.0, "FGTS": 400.0, "IRRF": 50.0}}
    pagamentos = {"8": {"INSS": {"vencimento": date(2026, 11, 20), "forma": "barras", "codigo": BOLETO_ITAU},
                        "FGTS": {"vencimento": date(2026, 11, 7), "forma": "pix", "codigo": PIX}}}
    r = processar_encargos(SALARIOS, guias, ENCARGOS, PARAMS, pagamentos, PLANEJAMENTOS)
    por = {}
    for l in r["linhas"]:
        por.setdefault(l["ITEMPROCESSO"], []).append(l)
    inss, fgts, irrf = por["TR00004"], por["TR00013"], por["TR00005"]
    assert len(inss) == 2 and {l["VENCIMENTO"] for l in inss} == {date(2026, 11, 20)}  # não o vencimento geral
    assert {l["CODIGOBARRAS"] for l in inss} == {BOLETO_ITAU} and not any(l["_pix"] for l in inss)
    assert {l["TIPOEMISSAO"] for l in inss} == {"Débito Eletrônico"} and {l["TIPOEMISSAO"] for l in fgts} == {None}
    # Forma e tipo de pagamento automáticos pelo código: boleto do Itaú = 30, tipo 20; Pix sem forma nem tipo.
    assert {(l["FORMAPAGAMENTO"], l["TIPOPAGAMENTO"]) for l in inss} == {(30, 20)}
    assert {(l["FORMAPAGAMENTO"], l["TIPOPAGAMENTO"]) for l in fgts} == {(None, None)}
    outro = processar_encargos(SALARIOS, guias, ENCARGOS, PARAMS,
                               {"8": {"INSS": {**pagamentos["8"]["INSS"], "codigo": BOLETO_SANTANDER}}}, PLANEJAMENTOS)
    assert {l["FORMAPAGAMENTO"] for l in outro["linhas"] if l["ITEMPROCESSO"] == "TR00004"} == {31}
    assert {l["_pix"] for l in fgts} == {PIX} and not any(l["CODIGOBARRAS"] for l in fgts)
    assert all(l["_ok"] for l in inss + fgts)
    # IRRF sem vencimento: linhas incompletas e pendência apontando para a guia.
    assert all(not l["_ok"] and "VENCIMENTO" in l["_faltando"] for l in irrf)
    assert "GUIA_SEM_VENCIMENTO" in {p["codigo"] for p in r["pendencias"]}
    assert "PREENCHIMENTO_VENCIMENTO" not in {p["codigo"] for p in processar_encargos(
        SALARIOS, guias, ENCARGOS, {**PARAMS, "vencimento": None}, pagamentos)["pendencias"]}


def test_guia_vencida_nao_entra():
    guias = {"8": {"INSS": 1000.0, "FGTS": 400.0}}
    pagamentos = {"8": {"INSS": {"vencimento": date(2026, 10, 28), "forma": "", "codigo": ""},   # ontem
                        "FGTS": {"vencimento": date(2026, 10, 29), "forma": "", "codigo": ""}}}  # hoje: vale
    r = processar_encargos(SALARIOS, guias, ENCARGOS, PARAMS, pagamentos, PLANEJAMENTOS)
    inss = [l for l in r["linhas"] if l["ITEMPROCESSO"] == "TR00004"]
    fgts = [l for l in r["linhas"] if l["ITEMPROCESSO"] == "TR00013"]
    assert all(not l["_ok"] and l["VENCIMENTO"] is None for l in inss)
    assert all(l["_ok"] and l["VENCIMENTO"] == date(2026, 10, 29) for l in fgts)
    assert [p["codigo"] for p in r["pendencias"] if p["nivel"] == "erro"] == ["GUIA_VENCIDA"]


def test_encargo_vai_no_vinculo_dele_e_obra_administrativa_segue_a_composicao():
    salarios = SALARIOS + [
        {"EMPRESA": 8, "OBRA": "P054H", "PRODUTO": 3, "CONTRATO": 1, "ITEMPL": "01.09", "INSUMO": "IP00046", "SERVICO": "CPL9", "VALOR": 1000.0},
        {"EMPRESA": 8, "OBRA": "DHOH", "PRODUTO": 5, "CONTRATO": 1, "ITEMPL": "01.14", "INSUMO": "IP00010", "SERVICO": "CPL00236", "VALOR": 500.0},
        {"EMPRESA": 8, "OBRA": "DHOH", "PRODUTO": 5, "CONTRATO": 1, "ITEMPL": "01.15", "INSUMO": "IP00011", "SERVICO": "CPL00237", "VALOR": 500.0},
        {"EMPRESA": 8, "OBRA": "P099X", "PRODUTO": 3, "CONTRATO": 1, "ITEMPL": "01.07", "INSUMO": "IP00044", "SERVICO": "CPL1", "VALOR": 1000.0}]
    planejamentos = {**PLANEJAMENTOS, (8, "DHOH"): _plano("CPL00236"), (8, "P099X"): {"vinculos": []}}
    guias = {"8": {"INSS": 600.0, "SECONCI": 60.0}}
    pagamentos = {"8": {e: {"vencimento": date(2026, 11, 20), "forma": "", "codigo": ""} for e in ("INSS", "SECONCI")}}
    r = processar_encargos(salarios, guias, ENCARGOS, PARAMS, pagamentos, planejamentos)
    inss = {(l["OBRA"], l["SERVICO"]): l for l in r["linhas"] if l["ITEMPROCESSO"] == "TR00004"}
    seconci = [l for l in r["linhas"] if l["ITEMPROCESSO"] == "IS01692"]
    # Obra comum: os dois salários da P054H caem na mesma linha do IP00641 (uma linha de rateio só).
    assert inss[("P054H", "CPL00162")]["INSUMO"] == "IP00641" and inss[("P054H", "CPL00162")]["VALOR"] == 342.86  # 600 x 4.000/7.000
    assert {l["INSUMO"] for l in seconci} == {"IP00642"}
    # Obra administrativa: só a composição da função que existe no vínculo; a outra fica incompleta e sinalizada.
    assert inss[("DHOH", "CPL00236")]["_ok"] and inss[("DHOH", "CPL00236")]["ITEMPL"] == "16.05"
    sem = [l for l in r["linhas"] if l["OBRA"] in ("DHOH", "P099X") and not l["_ok"]]
    assert sem and all(l["INSUMO"] in ("IP00641", "IP00642") and "ITEMPL" in l["_faltando"] for l in sem)
    motivos = [p["mensagem"] for p in r["pendencias"] if p["codigo"] == "ENCARGO_SEM_VINCULO"]
    assert any("DHOH" in m and "composição CPL00237" in m for m in motivos)
    assert any("P099X" in m and "sem o vínculo IP00641" in m for m in motivos)
    assert round(sum(l["VALOR"] for l in r["linhas"]), 2) == 660.0  # nada se perde no rateio


def test_boleto_com_vencimento_antes_da_guia_e_sinalizado():
    from backend.app.engine import vencimento_do_boleto
    # Fator 1000 = 22/02/2025; 1585 = 30/09/2026 (linha digitável de 47: fator nas posições 34-37).
    reprogramado = "0339" + "0" * 29 + "1585" + "0000099693"
    assert vencimento_do_boleto(reprogramado) == date(2026, 9, 30)
    assert vencimento_do_boleto("341" + "9" + "1" + "1585" + "0" * 35) == date(2026, 9, 30)  # código de 44
    assert vencimento_do_boleto(BARRAS) is None  # arrecadação não tem fator
    pagamentos = {"8": {"INSS": {"vencimento": date(2026, 11, 10), "forma": "barras", "codigo": reprogramado}}}
    r = processar_encargos(SALARIOS, {"8": {"INSS": 100.0}}, ENCARGOS, PARAMS, pagamentos, PLANEJAMENTOS)
    (aviso,) = [p for p in r["pendencias"] if p["codigo"] == "BOLETO_VENCIMENTO_ANTERIOR"]
    assert aviso["nivel"] == "aviso" and "30/09/2026" in aviso["mensagem"] and "10/11/2026" in aviso["mensagem"]


def test_salvar_guia_com_vencimento_passado_e_recusado():
    from backend.app.servico import salvar_guias_e_bases
    try:  # a validação do pagamento vem antes de qualquer gravação
        salvar_guias_e_bases({"8": {"INSS": 100.0}}, {"8": 1},
                             {"8": {"INSS": {"vencimento": "2020-01-10", "forma": "", "codigo": ""}}})
        raise AssertionError("deveria recusar")
    except RegraDeNegocio as erro:
        assert "já passou" in str(erro) and "10/01/2020" in str(erro)


def test_gerar_processos_recusa_encargo_vencido():
    """Gravação de encargos feita antes e enviada depois do vencimento: o Gerar Processos recusa."""
    from backend.app import db, processos
    from backend.tests.test_uau_instavel import _trocar
    linha = {"NUMERO": 1, "_ok": True, "VENCIMENTO": "2020-01-10", "ITEMPROCESSO": "TR00004"}
    for tipo, onde in (("encargos", "Guias de encargos"), ("salario", "topo da IMPORTAÇÃO")):  # todos os lançamentos
        registro = {"tipo": tipo, "linhas": [linha]}
        with _trocar(db, obter_historico=lambda _id: registro, processos_da_gravacao=lambda _id: {},
                     obter_processos_uau=lambda: {"rota": "somente_gerarprocesso", "liberado": True}):
            try:
                processos.iniciar(999)
                raise AssertionError("deveria recusar")
            except processos.ProcessoRecusado as erro:
                assert "vencido" in str(erro) and "10/01/2020" in str(erro) and onde in str(erro)


def test_codigo_vai_na_parcela_do_processo():
    linha = {"EMPRESA": 8, "OBRA": "P054H", "CODIGOFORNECEDOR": 441, "VENCIMENTO": "2026-11-20", "ITEMPROCESSO": "TR00004",
             "VALOR": 750.0, "ITEMPL": "01.07", "MESPL": "2026-12-01", "PRODUTO": 3, "CONTRATO": 1, "INSUMO": "IP00044",
             "SERVICO": "CPL1", "TIPOEMISSAO": None, "CODIGOBARRAS": BARRAS, "_pix": None}
    parcela = montar_processo(linha, {})["Parcelas"][0]
    # O UAU exige Débito Eletrônico, forma e tipo de pagamento com código de barras — também nas gravações feitas
    # antes (sem as colunas): forma pelo código (arrecadação 13, Itaú 30, outro banco 31) e tipo 20.
    assert parcela["CodigoDeBarras"] == BARRAS and parcela["TipoEmissao"] == "Débito Eletrônico"
    assert (parcela["FormaPagamento"], parcela["TipoPagamento"]) == (13, 20)
    for codigo, forma in ((BOLETO_ITAU, 30), (BOLETO_SANTANDER, 31)):
        for corpo in (montar_processo({**linha, "CODIGOBARRAS": codigo}, {}),
                      montar_processo_modelo({**linha, "CODIGOBARRAS": codigo, "FORMAPAGAMENTO": 31}, {}, {}, None)):
            assert (corpo["Parcelas"][0]["FormaPagamento"], corpo["Parcelas"][0]["TipoPagamento"]) == (forma, 20)
    pix = montar_processo_modelo({**linha, "CODIGOBARRAS": None, "_pix": PIX}, {}, {}, None)["Parcelas"][0]
    assert pix["PixCopiaCola"] == PIX and "CodigoDeBarras" not in pix
    sem = montar_processo({**linha, "CODIGOBARRAS": None}, {})["Parcelas"][0]
    assert "CodigoDeBarras" not in sem and "PixCopiaCola" not in sem  # salários: nada muda


def test_valida_codigo_colado():
    # Linha digitável colada com pontos e espaços: ficam só os dígitos.
    assert limpar_codigo_pagamento("barras", " 1234.5678 " + "9" * 39) == "12345678" + "9" * 39
    assert len(limpar_codigo_pagamento("barras", "8" * 44)) == 44
    assert limpar_codigo_pagamento("pix", PIX + "\n") == PIX
    assert limpar_codigo_pagamento("", "qualquer") == ""
    for forma, codigo in (("barras", "123"), ("pix", "chave@email.com")):
        try:
            limpar_codigo_pagamento(forma, codigo)
            raise AssertionError("deveria recusar")
        except RegraDeNegocio:
            pass
