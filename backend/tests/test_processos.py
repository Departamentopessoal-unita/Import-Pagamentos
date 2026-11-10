"""Corpo do GerarProcesso montado a partir de uma linha da IMPORTAÇÃO (não chama o UAU)."""
from backend.app.processos import montar_processo

LINHA = {"NUMERO": 1, "EMPRESA": 8, "OBRA": "P054H", "CODIGOFORNECEDOR": 1234, "VENCIMENTO": "2026-10-30",
         "ITEMPROCESSO": "IS00152", "VALOR": 1520.456, "ITEMPL": "01.07", "MESPL": "2026-12-01", "PRODUTO": 3,
         "CONTRATO": 1, "INSUMO": "IP00044", "SERVICO": "CPL00187", "TIPOEMISSAO": None}
PARAMETROS = {"liberado": True}
CAPS = {"IS00152": "RHU0001", "IS00153": "RHU0002"}


def test_monta_processo_de_insumo_planejado():
    p = montar_processo(LINHA, PARAMETROS, CAPS)
    # Item = insumo geral (IS) e VinculoPL.Insumo = insumo do planejamento (IP): TipoItem 0 (insumos gerais).
    assert (p["Empresa"], p["Obra"], p["CodigoFornecedor"], p["TipoProcesso"], p["TipoItem"]) == (8, "P054H", 1234, 1, 0)
    assert p["Parcelas"] == [{"Datavencimento": "2026-10-30T00:00:00", "Valor": 1520.46}]
    (item,) = p["Itens"]
    assert (item["Item"], item["Quantidade"], item["Preco"], item["Unidade"], item["Cap"]) == ("IS00152", 1, 1520.46, "VB", "RHU0001")
    outro = montar_processo({**LINHA, "ITEMPROCESSO": "IS00153"}, PARAMETROS, CAPS)["Itens"][0]
    assert (outro["Unidade"], outro["Cap"]) == ("VB", "RHU0002")  # unidade sempre verba
    assert item["VinculoPL"] == [{"Item": "01.07", "CodigoProduto": 3, "Contrato": 1, "Servico": "CPL00187", "Insumo": "IP00044",
                                  "MesPlanejamento": "2026-12-01T00:00:00", "Quantidade": 1, "Preco": 1520.46}]


def test_xml_da_integracao_como_a_planilha():
    """XML do IntegrarProcessoPagamentoUAUWS: mesma informação da planilha da customização, na ordem do XSD."""
    from xml.etree import ElementTree as ET
    from backend.app.processos import montar_xml
    linha = {**LINHA, "DTDOCFISCAL": "2026-10-31", "OBSERVPAGAMENTO": "FOPAG 10/2026", "NOMINALCHEQUE": "ANA ERP",
             "GERARDOCFISCAL": 1, "ESPECIEDOC": "ou", "COMENTARIOPUBLICO": "FOPAG 10/2026 - Obra X",
             "TIPOEMISSAO": "Débito C/C"}
    from backend.app.processos import lote_da_linha
    assert lote_da_linha(8, 7) == "800007"  # só dígitos: a UAU recusa texto no LoteRegistrosProc
    raiz = ET.fromstring(montar_xml(linha, 7, lote_da_linha(8, 7)))
    proc = raiz.find("tcProcessoPagamento/Processos")
    assert [e.tag for e in proc][:9] == ["EmpresaProc", "NumProc", "ObraProc", "CodFornProc", "LoteRegistrosProc",
                                         "ReplanejarAutomaticoProc", "GerarDocFiscalProc", "dtDocFiscalProc",
                                         "DadosProcParamIntegracao"]
    assert proc.findtext("LoteRegistrosProc") == "800007"
    assert proc.find("EmpPagaProc") is None and proc.find("EmpFaturaProc") is None  # pagadora/faturada em branco
    assert (proc.findtext("GerarDocFiscalProc"), proc.findtext("dtDocFiscalProc")) == ("1", "2026-10-31")
    parc = proc.find("ParcProcIntegracao")
    assert {t: parc.findtext(t) for t in ("DtVencParcProc", "ValorParcProc", "ProvParcProc", "ChqNomeProc", "ObsPagProc",
                                          "ObraFiscProc", "TipoChqProc", "EspecieDocproc")} == {
        "DtVencParcProc": "2026-10-30", "ValorParcProc": "1520.46", "ProvParcProc": "1", "ChqNomeProc": "ANA ERP",
        "ObsPagProc": "FOPAG 10/2026", "ObraFiscProc": "P054H", "TipoChqProc": "Débito C/C", "EspecieDocproc": "OU"}
    assert proc.findtext("DadosProcParamIntegracao/ComentarioProcPar") == "FOPAG 10/2026 - Obra X"
    assert proc.findtext("ItensProcIntegracao/CodInsProcitem") == "IS00152"
    si = proc.find("ItemProcSiIntegracao")
    assert {t: si.findtext(t) for t in ("InsumoProcitsi", "Itemitsi", "Proditsi", "Contratoitsi", "Servitsi", "InsumoPLitsi", "PLMesitsi")} == {
        "InsumoProcitsi": "IS00152", "Itemitsi": "01.07", "Proditsi": "3", "Contratoitsi": "1", "Servitsi": "CPL00187",
        "InsumoPLitsi": "IP00044", "PLMesitsi": "2026-12-01"}


def test_corpo_no_modelo_processopagamento():
    """Formato indicado pelo usuário (modelo ProcessoPagamento) + obrigatórios do envio; doc. fiscal na parcela."""
    from backend.app.processos import corpo_completo, esqueleto_modelo_processo, montar_processo_modelo
    linha = {**LINHA, "DTDOCFISCAL": "2026-10-31", "OBSERVPAGAMENTO": "FOPAG 10/2026", "NOMINALCHEQUE": "ANA ERP"}
    c = montar_processo_modelo(linha, PARAMETROS, CAPS, "34")
    p = c["Parcelas"][0]
    assert (p["NumeroDocumentofiscal"], p["DataDocumentoFiscal"], p["DocumentoFiscalEntregue"], p["ValorTotalDocumentoFiscal"],
            p["Provisionado"], p["ObservacaoPagamento"], p["Nominal"]) == ("34", "2026-10-31T00:00:00", 1, 1520.46, 1,
                                                                          "FOPAG 10/2026", "ANA ERP")
    assert (c["TipoItem"], c["ControlarEstoque"], c["AcompanhaEntrega"]) == (0, 0, 0)  # obrigatórios do envio
    item = c["Itens"][0]
    assert item["VinculosPL"][0]["Produto"] == item["VinculoPL"][0]["CodigoProduto"] == 3
    assert "EmpresaPagadora" not in c and "DocumentoFiscal" not in p  # em branco = não enviado
    completo = corpo_completo(c, esqueleto_modelo_processo())
    assert completo["EmpresaPagadora"] is None and completo["Parcelas"][0]["NumeroDocumentofiscal"] == "34"
    assert len(completo["Parcelas"][0]) == 52 and len(completo["Parametro"]) == 25


def test_documento_fiscal_vai_junto_na_parcela():
    parcela = montar_processo(LINHA, PARAMETROS, CAPS, "32")["Parcelas"][0]
    assert parcela["DocumentoFiscal"] == {"NumeroNota": 32, "SerieNota": "R/O", "EspecieNota": "OU", "TipoNota": 1, "NFEletronica": 0}
    assert "DocumentoFiscal" not in montar_processo(LINHA, PARAMETROS, CAPS)["Parcelas"][0]
    # Número de teste em texto vai como está
    assert montar_processo(LINHA, PARAMETROS, CAPS, "Imp-5")["Parcelas"][0]["DocumentoFiscal"]["NumeroNota"] == "Imp-5"


def test_documento_fiscal_e_observacao_como_a_customizacao():
    from backend.app.processos import montar_nota_fiscal, montar_observacao
    linha = {**LINHA, "DTDOCFISCAL": "2026-09-30", "OBSERVPAGAMENTO": "FOPAG 09/2026"}
    nota = montar_nota_fiscal(linha, 4044, "32")
    assert (nota["Especie"], nota["Serie"], nota["TipoNF"], nota["NFEletronica"]) == ("OU", "R/O", 1, False)
    assert (nota["NumeroProcesso"], nota["NumeroNotaFiscal"], nota["CodigoRemetente"]) == (4044, "32", 1234)
    assert nota["DataEmissao"] == nota["DataEntrada"] == "2026-09-30T00:00:00"
    assert "Aplicacao" not in nota
    assert montar_nota_fiscal(linha, 4044, "Imp-5", "1")["Aplicacao"] == "1"  # teste de aplicação fiscal
    assert montar_observacao(linha, 4044) == {"Numero": 4044, "Empresa": 8, "Obra": "P054H",
                                              "Parcela": {"Numero": 1, "ObservacaoPagamento": "FOPAG 09/2026",
                                                          "Provisionado": 1}}  # Operação: 1 - Provisionado


def test_tipo_emissao_banco_e_conta_da_linha_vao_na_parcela():
    from backend.app.processos import montar_processo_modelo
    linha = {**LINHA, "TIPOEMISSAO": "Débito C/C", "BANCO": "341", "CONTA": "98423-0"}
    for parcela in (montar_processo(linha, PARAMETROS)["Parcelas"][0],
                    montar_processo_modelo(linha, PARAMETROS, CAPS, None)["Parcelas"][0]):
        assert (parcela["TipoEmissao"], parcela["Banco"], parcela["Conta"]) == ("Débito C/C", 341, "98423-0")
    vazia = montar_processo(LINHA, PARAMETROS)["Parcelas"][0]  # sem tipo/banco/conta: o UAU usa o padrão dele
    assert not {"TipoEmissao", "Banco", "Conta"} & set(vazia)
