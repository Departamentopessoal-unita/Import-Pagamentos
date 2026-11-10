"""Gerar Processos no UAU: cada linha 100% OK de uma gravação do Histórico vira um processo de pagamento
(ProcessoPagamento/GerarProcesso). O envio roda em segundo plano, uma linha por vez, e o resultado de cada
linha fica gravado (processos_uau): linha já gerada nunca é enviada de novo; clicar outra vez reenvia só as
linhas com erro."""
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from . import db, uau
from .config import (ESPECIE_DOC_PADRAO, GERAR_DOC_FISCAL, TIPO_PAGAMENTO_CODIGO_BARRAS, TIPOEMISSAO_DEBITO_CC,
                     UNIDADE_ITEM_PROCESSO)
from .engine import forma_pagamento_boleto


class ProcessoRecusado(Exception):
    """Envio recusado antes de chamar o UAU (parâmetros faltando, gravação inválida, envio em curso)."""


# Uma linha por vez: com 4 ao mesmo tempo o banco da UAU entrava em deadlock e o serviço caía (HTTP 503).
PROCESSOS_EM_PARALELO = 1
# Escrita que falhou por indisponibilidade da UAU: tentativas por linha (conferindo antes se já foi criada).
TENTATIVAS_TRANSITORIO = 3
ESPERA_TRANSITORIO = 10
# Mensagens de erro em que o processo pode ter sido criado mesmo assim (o "Conferir no UAU" procura).
SINAIS_INCERTO = ("deadlock", "pode ter gravado", "conectar na api uau", "http 504", "demorou demais")
# Operação da parcela: 1 - Provisionado (0 - Não provisionado, 2 - Adiantamento).
PROVISIONADO = 1

_trava = threading.Lock()
_em_andamento: Dict[int, Dict[str, Any]] = {}  # histórico -> {total, feitos}


def _data_uau(valor: Any) -> Optional[str]:
    return f"{str(valor)[:10]}T00:00:00" if valor else None


def _tipo_emissao(linha: Dict[str, Any]) -> Optional[str]:
    """TIPOEMISSAO da linha; com código de barras e sem tipo (encargos gravados antes de 09/11/2026), Débito
    Eletrônico — o UAU recusa código de barras com outro tipo de emissão."""
    if linha.get("TIPOEMISSAO"):
        return linha["TIPOEMISSAO"]
    return TIPOEMISSAO_DEBITO_CC["demais"] if linha.get("CODIGOBARRAS") else None


def _forma_pagamento(linha: Dict[str, Any]) -> Optional[int]:
    """Com código de barras, a forma pelo próprio código (341 Itaú = 30, arrecadação = 13, outro banco = 31) — o UAU
    recusa código de barras sem ela. Vale também para gravações anteriores (sem a coluna ou com o valor antigo)."""
    if linha.get("CODIGOBARRAS"):
        return forma_pagamento_boleto(linha["CODIGOBARRAS"])
    return int(linha["FORMAPAGAMENTO"]) if linha.get("FORMAPAGAMENTO") not in (None, "") else None


def _tipo_pagamento(linha: Dict[str, Any]) -> Optional[int]:
    """Com código de barras, o tipo de pagamento 20 (fornecedores) — o UAU recusa código de barras sem ele."""
    if linha.get("TIPOPAGAMENTO") not in (None, ""):
        return int(linha["TIPOPAGAMENTO"])
    return TIPO_PAGAMENTO_CODIGO_BARRAS if linha.get("CODIGOBARRAS") else None


def _emissao_e_conta(linha: Dict[str, Any]) -> Dict[str, Any]:
    """Campos da parcela vindos da linha: TipoEmissao (Débito C/C no Itaú, Débito Eletrônico nos demais) e o banco e a
    conta pagadora da empresa (Parâmetros). Linha sem o campo não leva a chave (o UAU usa o padrão dele)."""
    banco = str(linha.get("BANCO") or "").strip()
    campos = {"TipoEmissao": _tipo_emissao(linha), "FormaPagamento": _forma_pagamento(linha),
              "TipoPagamento": _tipo_pagamento(linha),
              "Banco": int(banco) if banco.isdigit() else (banco or None),
              "Conta": str(linha.get("CONTA") or "").strip() or None}
    return {k: v for k, v in campos.items() if v is not None}


def _pagamento_da_guia(linha: Dict[str, Any]) -> Dict[str, Any]:
    """Encargos: código de barras ou Pix copia e cola da guia (Preenchimentos › Guias de encargos), na parcela."""
    return {k: v for k, v in (("CodigoDeBarras", linha.get("CODIGOBARRAS")), ("PixCopiaCola", linha.get("_pix"))) if v}


def montar_processo(linha: Dict[str, Any], parametros: Dict[str, Any], caps: Optional[Dict[str, Optional[str]]] = None,
                    numero_nota: Optional[str] = None) -> Dict[str, Any]:
    """Corpo do GerarProcesso para uma linha da IMPORTAÇÃO: processo de pagamento (tipo 1) de insumo geral,
    com uma parcela (vencimento e valor da linha) e um item vinculado ao planejamento (quantidade 1 x valor,
    unidade verba, CAP do cadastro do insumo). Com numero_nota, o documento fiscal vai junto, na parcela
    (Parcelas[].DocumentoFiscal), no padrão da customização: espécie OU, série R/O, tipo 1, não eletrônica."""
    valor = round(float(linha["VALOR"]), 2)
    parcela: Dict[str, Any] = {"Datavencimento": _data_uau(linha["VENCIMENTO"]), "Valor": valor,
                               **_pagamento_da_guia(linha), **_emissao_e_conta(linha)}
    if numero_nota:
        # Número vai como inteiro (tipo do contrato); um valor de teste não numérico vai como texto.
        parcela["DocumentoFiscal"] = {"NumeroNota": int(numero_nota) if str(numero_nota).isdigit() else str(numero_nota),
                                      "SerieNota": "R/O", "EspecieNota": "OU", "TipoNota": 1, "NFEletronica": 0}
    return {
        "Empresa": int(linha["EMPRESA"]),
        "Obra": str(linha["OBRA"]),
        "CodigoFornecedor": int(linha["CODIGOFORNECEDOR"]),
        "TipoProcesso": 1,        # 1 - Processo de Pagamento
        "ControlarEstoque": 0,
        "AcompanhaEntrega": 0,
        # 0 - Insumos gerais: o item é o insumo geral (ITEMPROCESSO, IS...) e o VinculoPL liga ao insumo do
        # planejamento (INSUMO, IP...), como nos processos de salário já existentes no UAU. Com 1 (insumos
        # planejados) o UAU procura o próprio IS no planejamento e recusa.
        "TipoItem": 0,
        "Parametro": {},
        "Parcelas": [parcela],
        "Itens": [{
            "Item": str(linha["ITEMPROCESSO"]),
            "Quantidade": 1,
            "Preco": valor,
            "Unidade": UNIDADE_ITEM_PROCESSO,
            "Cap": (caps or {}).get(str(linha["ITEMPROCESSO"]).upper()),
            "VinculoPL": [{
                "Item": str(linha["ITEMPL"]),
                "CodigoProduto": int(linha["PRODUTO"]),
                "Contrato": linha["CONTRATO"],
                "Servico": str(linha["SERVICO"]),
                "Insumo": str(linha["INSUMO"]),
                "MesPlanejamento": _data_uau(linha["MESPL"]),
                "Quantidade": 1,
                "Preco": valor,
            }],
        }],
    }


def _num(valor: Any) -> str:
    """Decimal no formato do XSD (ponto, duas casas)."""
    return f"{round(float(valor), 2):.2f}"


def esqueleto_modelo_processo() -> Dict[str, Any]:
    """Todos os campos do modelo ProcessoPagamento (o JSON indicado pelo usuário, 23/10/2026) + os campos
    obrigatórios do envio do GerarProcesso (GravarProcessoRequest) que não existem nesse modelo."""
    return {
        "Empresa": None, "DescrEmpresa": None, "Obra": None, "DescrObra": None, "NumeroProcesso": None,
        "ObraFiscal": None, "CodigoFornecedor": None, "NomeFornecedor": None, "CnpjFornecedor": None,
        "CnpjEmpresa": None, "InternoExterno": None, "TipoProcesso": None, "EmpresaPagadora": None,
        "CNPJEmpresaPagadora": None, "EmpresaFaturar": None, "CNPJEmpresaFaturar": None, "Contato": None,
        "Cotacao": None, "Medicao": None, "OrdemCompra": None, "NumeroEntrega": None, "Usuario": None, "Data": None,
        "Contrato": None,
        # obrigatórios do envio (GravarProcessoRequest)
        "ControlarEstoque": None, "AcompanhaEntrega": None, "TipoItem": None,
        "Parcelas": [{
            "Numero": None, "DataVencimento": None, "DataPagamento": None, "Valor": None, "Provisionado": None,
            "ValorTotalDocumentoFiscal": None, "Status": None, "FormaPagamento": None, "Prioridade": None,
            "UsuarioConfirmouData": None, "UsuarioConfirmouValor": None, "UsuarioConfirmouQuantidade": None,
            "UsuarioConfirmouEmissao": None, "ConfirmarDVQ": None, "ConfirmarEmissao": None, "TipoEmissao": None,
            "Nominal": None, "Acrescimo": None, "Desconto": None, "DocumentoFiscalEntregue": None,
            "DataConferenciaDataProcesso": None, "DataConferenciaValor": None, "DataConferenciaQuantidade": None,
            "CodigoDeBarras": None, "PixCopiaCola": None, "TXID": None, "AgenciaCedente": None, "CodigoCedente": None,
            "TipoPagamento": None, "GrupoParcelas": None, "NumeroDocumentofiscal": None, "ObservacaoPagamento": None,
            "ObservacaoEntrega": None, "DataDocumentoFiscal": None, "DataEnvioAoBanco": None, "NossoNumero": None,
            "ObraFiscal": None, "EnderecoEntrega": None, "EnderecoPagamento": None, "NumeroRegistro": None,
            "HistoricoLancamentoContabil": None, "CategoriaMovimentacaoFinanceira": None,
            "HistoricoLancamentoContabilPago": None, "Convenio": None, "DataAprovacaoEmissao": None,
            "UsuarioAprovouEmissao": None, "DataInicioReajuste": None, "IndiceReajuste": None,
            "EnviadoComoRiscoSacado": None, "Banco": None, "Conta": None, "NovoBeneficiario": None}],
        "Parametro": {
            "QtdeCasaDecimais": None, "QtdeCasaDecimaisPreco": None, "CodigoDepartamento": None, "ReterImposto": None,
            "TipoImposto": None, "Aliquota": None, "DataBaseImposto": None, "Protocolo": None, "Antecipado": None,
            "TipoFolha": None, "MedicaoZero": None, "TaxaJurosAtraso": None, "TaxaMultaAtraso": None, "TipoJuros": None,
            "QtdeParcelas": None, "Retroagir": None, "CodigoServicoFiscal": None, "CidadePracaPgto": None,
            "ChaveNFe": None, "StatusNFe": None, "EmpresaPaiReembolso": None, "ObraPaiReembolso": None,
            "ProcessoPaiReembolso": None, "NovoBeneficiario": None, "ApropriarDataPgto": None},
        "Itens": [{
            "Item": None, "DescrItem": None, "NumeroCotacao": None, "Quantidade": None, "Preco": None, "Cap": None,
            "CategoriaMovimentacaoFinanceira": None, "Unidade": None, "ValorDiferenca": None, "SubTotal": None,
            "Total": None, "CodigoItemContrato": None,
            "VinculosPL": [{"CodigoInsumo": None, "Item": None, "Produto": None, "Contrato": None, "Servico": None,
                            "Insumo": None, "MesPlanejamento": None, "Quantidade": None, "Preco": None,
                            "TaxaAprovacao": None, "Desconto": None, "Acrescimo": None, "ValorExcluido": None,
                            "TaxaItem": None}],
            # obrigatório do envio (GravarProcessoRequest): vínculo PL com estes nomes
            "VinculoPL": [{"Item": None, "CodigoProduto": None, "Contrato": None, "Servico": None, "Insumo": None,
                           "MesPlanejamento": None, "Quantidade": None, "Preco": None}]}],
    }


def montar_processo_modelo(linha: Dict[str, Any], parametros: Dict[str, Any], caps: Optional[Dict[str, Optional[str]]],
                           numero_nota: Optional[str]) -> Dict[str, Any]:
    """Corpo do GerarProcesso no formato do modelo ProcessoPagamento indicado pelo usuário, com os campos de
    documento fiscal da parcela preenchidos (NumeroDocumentofiscal, DataDocumentoFiscal, DocumentoFiscalEntregue = 1,
    ValorTotalDocumentoFiscal), observação, nominal e Operação 1, mais os obrigatórios do envio."""
    valor = round(float(linha["VALOR"]), 2)
    vencimento = _data_uau(linha["VENCIMENTO"])
    obra, item = str(linha["OBRA"]), str(linha["ITEMPROCESSO"])
    parcela = {
        "Numero": 1, "DataVencimento": vencimento, "DataPagamento": vencimento, "Valor": valor,
        "Provisionado": PROVISIONADO, "ValorTotalDocumentoFiscal": valor, "Nominal": linha.get("NOMINALCHEQUE"),
        "DocumentoFiscalEntregue": 1, "NumeroDocumentofiscal": str(numero_nota) if numero_nota else None,
        "ObservacaoPagamento": linha.get("OBSERVPAGAMENTO"), "DataDocumentoFiscal": _data_uau(linha.get("DTDOCFISCAL")),
        "ObraFiscal": obra, **_pagamento_da_guia(linha), **_emissao_e_conta(linha),
    }
    vinculo = {"Item": str(linha["ITEMPL"]), "Contrato": linha["CONTRATO"], "Servico": str(linha["SERVICO"]),
               "Insumo": str(linha["INSUMO"]), "MesPlanejamento": _data_uau(linha["MESPL"]), "Quantidade": 1, "Preco": valor}
    corpo = {
        "Empresa": int(linha["EMPRESA"]), "Obra": obra, "ObraFiscal": obra, "CodigoFornecedor": int(linha["CODIGOFORNECEDOR"]),
        "NomeFornecedor": linha.get("NOMINALCHEQUE"), "InternoExterno": "E", "TipoProcesso": 1,
        "ControlarEstoque": 0, "AcompanhaEntrega": 0, "TipoItem": 0,
        "Parcelas": [parcela],
        "Parametro": {"QtdeCasaDecimais": 5, "QtdeCasaDecimaisPreco": 5, "QtdeParcelas": 1},
        "Itens": [{
            "Item": item, "Quantidade": 1, "Preco": valor, "Cap": (caps or {}).get(item.upper()),
            "Unidade": UNIDADE_ITEM_PROCESSO, "SubTotal": valor, "Total": valor,
            "VinculosPL": [{**vinculo, "CodigoInsumo": item, "Produto": int(linha["PRODUTO"])}],
            "VinculoPL": [{**vinculo, "CodigoProduto": int(linha["PRODUTO"])}],
        }],
    }
    return _sem_vazios(corpo)


def _sem_vazios(valor: Any) -> Any:
    """Tira os campos sem valor (None): o envio leva só o que foi preenchido."""
    if isinstance(valor, dict):
        return {k: _sem_vazios(v) for k, v in valor.items() if v is not None}
    if isinstance(valor, list):
        return [_sem_vazios(v) for v in valor]
    return valor


def esqueleto_gerarprocesso() -> Dict[str, Any]:
    """Todos os campos do corpo do GerarProcesso (GravarProcessoRequest), como no swagger da UAU, em branco."""
    return {
        "Empresa": None, "Obra": None, "CodigoFornecedor": None, "TipoProcesso": None, "ControlarEstoque": None,
        "AcompanhaEntrega": None, "DataPrevisaoEntrega": None, "TipoItem": None, "HistoricoLancContabil": None,
        "HistoricoLancContabilPago": None, "CategoriaMovimentacaoFinanceira": None, "NumeroContrato": None,
        "Parametro": {"CodigoDepartamento": None, "TaxaJuros": None, "TaxaMulta": None, "TipoJuros": None,
                      "Retroagir": None, "IndiceReajuste": None, "DataIncioReajuste": None, "CodigoMunicipio": None,
                      "VincularDocFiscalTodosProcessos": None},
        "Parcelas": [{"Datavencimento": None, "Valor": None,
                      "Descontos": [{"Descricao": None, "Valor": None, "DataVencimento": None, "Cap": None,
                                     "HistoricoLancamentoContabil": None}],
                      "DocumentoFiscal": {"NumeroNota": None, "SerieNota": None, "EspecieNota": None, "TipoNota": None,
                                          "NFEletronica": None, "ChaveNFe": None},
                      "Banco": None, "Conta": None, "Convenio": None, "TipoEmissao": None, "FormaPagamento": None,
                      "TipoPagamento": None, "CodigoDeBarras": None, "PixCopiaCola": None, "TXID": None}],
        "Itens": [{"Item": None, "Quantidade": None, "Preco": None, "Cap": None, "CategoriaMovimentacaoFinanceira": None,
                   "Unidade": None,
                   "VinculoPL": [{"Item": None, "CodigoProduto": None, "Contrato": None, "Servico": None, "Insumo": None,
                                  "MesPlanejamento": None, "Quantidade": None, "Preco": None, "NumeroItemContrato": None}],
                   "CodJustificativa": None, "Justificativa": None}],
        "DescontoVinculado": [{"Descricao": None, "DataVencimento": None, "Valor": None, "Cap": None,
                               "CodigoFornecedor": None, "Nominal": None, "ItemProcesso": None, "ObraFiscal": None,
                               "HistoricoLancamentoContabilPagar": None, "HistoricoLancamentoContabilPago": None,
                               "CategoriaMovimentacaoFinanceira": None}],
        "SolicitacaoCaixaObra": {"NumeroSolicitacao": None, "UsuarioAprovacao": None, "Empresa": None, "Obra": None,
                                 "NumeroProcesso": None},
        "PermiteBoletoVencido": None,
    }


def corpo_completo(corpo: Dict[str, Any], esqueleto: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Corpo enviado encaixado no esqueleto: campos preenchidos com o valor, os demais em null (para conferência)."""
    def juntar(modelo, valor):
        if isinstance(modelo, dict):
            valor = valor if isinstance(valor, dict) else {}
            return {k: juntar(m, valor.get(k)) for k, m in modelo.items()}
        if isinstance(modelo, list):
            itens = valor if isinstance(valor, list) and valor else [None]
            return [juntar(modelo[0], v) for v in itens]
        return valor
    return juntar(esqueleto or esqueleto_gerarprocesso(), corpo)


def lote_do_envio() -> str:
    """LoteRegistrosProc de um envio (todas as linhas juntas, para confirmar uma vez só no UAU). A UAU da Unità
    só aceita número nesse campo (recusou "IMPORTACAO-8-3"): MMDDHHMMSS do envio, dentro do limite de um inteiro."""
    return datetime.now().strftime("%m%d%H%M%S").lstrip("0")


def lote_da_linha(id_registro: int, numero: int) -> str:
    """Lote só para a prévia ("Ver envio") de uma linha: gravação × 100000 + linha."""
    return str(int(id_registro) * 100000 + int(numero))


def mensagem_integrado(lote: str) -> str:
    return (f"Na fila de integração do UAU (lote {lote}). Confirme o lote no UAU em Customização › Integrações › "
            "Integração Processos Pagamento; depois clique em Conferir no UAU.")


def montar_xml(linha: Dict[str, Any], numero_local: int, lote: str) -> str:
    """XML da integração de processos (IntegrarProcessoPagamentoUAUWS, mesmo mecanismo da customização/planilha)
    para uma linha da IMPORTAÇÃO. Segue a ordem de elementos do XSD ProcPagamentoXSD. Com GerarDocFiscalProc = 1
    o próprio UAU gera o documento fiscal (data dtDocFiscalProc = DTDOCFISCAL), como na planilha.
    Empresa pagadora/faturada (EmpPagaProc/EmpFaturaProc) não vão: ficam em branco no processo."""
    from xml.etree import ElementTree as ET

    def sub(pai, nome, valor):
        if valor not in (None, ""):
            ET.SubElement(pai, nome).text = str(valor)

    empresa, obra, num = int(linha["EMPRESA"]), str(linha["OBRA"]), int(numero_local)
    valor, data = _num(linha["VALOR"]), lambda c: str(linha.get(c) or "")[:10] or None
    raiz = ET.Element("ProcessoPagamentoIntegracao")
    proc = ET.SubElement(ET.SubElement(raiz, "tcProcessoPagamento"), "Processos")
    sub(proc, "EmpresaProc", empresa)
    sub(proc, "NumProc", num)
    sub(proc, "ObraProc", obra)
    sub(proc, "CodFornProc", int(linha["CODIGOFORNECEDOR"]))
    sub(proc, "LoteRegistrosProc", lote)
    sub(proc, "ReplanejarAutomaticoProc", 0)
    sub(proc, "GrupoRateioReciboProc", linha.get("GRUPORATEIORECIBO"))
    sub(proc, "GerarDocFiscalProc", 1 if str(linha.get("GERARDOCFISCAL") or GERAR_DOC_FISCAL) == "1" else 0)
    sub(proc, "dtDocFiscalProc", data("DTDOCFISCAL"))
    # TipoProcesso (opcional) não vai: o padrão já é processo de pagamento e a planilha não tem essa coluna.
    par = ET.SubElement(proc, "DadosProcParamIntegracao")
    sub(par, "EmpresaProcPar", empresa)
    sub(par, "NumProcProcPar", num)
    sub(par, "ObraProcPar", obra)
    sub(par, "CasaDecQtdeProcPar", 5)  # como os processos que a customização gera
    sub(par, "CasaDecPrecoProcPar", 5)
    sub(par, "ComentarioProcPar", linha.get("COMENTARIOPUBLICO"))
    parc = ET.SubElement(proc, "ParcProcIntegracao")
    sub(parc, "Empresa_Proc", empresa)
    sub(parc, "Num_Proc", num)
    sub(parc, "ObraParcProc", obra)
    sub(parc, "NumParc_Proc", 1)
    sub(parc, "DtVencParcProc", data("VENCIMENTO"))
    sub(parc, "DtPagParcProc", data("VENCIMENTO"))
    sub(parc, "ValorParcProc", valor)
    sub(parc, "ProvParcProc", PROVISIONADO)  # Operação: 1 - Provisionado
    sub(parc, "ChqNomeProc", str(linha.get("NOMINALCHEQUE") or "")[:150])
    sub(parc, "AcrescParcProc", "0.00")
    sub(parc, "descParcProc", "0.00")
    sub(parc, "ObsPagProc", str(linha.get("OBSERVPAGAMENTO") or "")[:300])
    sub(parc, "ObraFiscProc", obra)
    sub(parc, "HistLancProc", linha.get("HISTORICOCONTABIL"))
    sub(parc, "CategMovFinProc", linha.get("CATEGORIAMOVIMENTACAOFINANCEIRA"))
    sub(parc, "BancoProc", linha.get("BANCO"))
    sub(parc, "ContaProc", linha.get("CONTA"))
    sub(parc, "ConvenioProc", linha.get("CONVENIO"))
    sub(parc, "TipoChqProc", _tipo_emissao(linha))  # ex.: "Débito Eletrônico" (Itaú)
    sub(parc, "EspecieDocproc", str(linha.get("ESPECIEDOC") or ESPECIE_DOC_PADRAO).upper())
    sub(parc, "FormaPgtoproc", _forma_pagamento(linha))
    sub(parc, "TipoPgtoproc", linha.get("TIPOPAGAMENTO"))
    sub(parc, "CodigoBarraproc", linha.get("CODIGOBARRAS"))
    sub(parc, "NovoBeneficiario", linha.get("CODIGOBENEFICIARIO"))
    item = ET.SubElement(proc, "ItensProcIntegracao")
    sub(item, "Empresaitem", empresa)
    sub(item, "NumProcitem", num)
    sub(item, "ObraProcitem", obra)
    sub(item, "CodInsProcitem", linha["ITEMPROCESSO"])
    sub(item, "QtdeProcitem", "1")
    sub(item, "ValUnitProcitem", valor)
    sub(item, "SubTotalitem", valor)
    si = ET.SubElement(proc, "ItemProcSiIntegracao")
    sub(si, "Empresaitsi", empresa)
    sub(si, "NumProcitsi", num)
    sub(si, "Obraitsi", obra)
    sub(si, "InsumoProcitsi", linha["ITEMPROCESSO"])
    sub(si, "Itemitsi", linha["ITEMPL"])
    sub(si, "Proditsi", int(linha["PRODUTO"]))
    sub(si, "Contratoitsi", int(linha["CONTRATO"]))
    sub(si, "Servitsi", linha["SERVICO"])
    sub(si, "InsumoPLitsi", linha["INSUMO"])
    sub(si, "PLMesitsi", data("MESPL"))
    sub(si, "Qtdeitsi", "1")
    sub(si, "Precoitsi", valor)
    return ET.tostring(raiz, encoding="unicode")


def montar_nota_fiscal(linha: Dict[str, Any], numero_processo: int, numero_nota: str,
                       aplicacao: Optional[str] = None) -> Dict[str, Any]:
    """Documento fiscal do processo igual ao que a customização (planilha) gera: espécie OU, série R/O, tipo 1,
    não eletrônica, emissão e entrada na DTDOCFISCAL. O valor do documento é o do processo.
    aplicacao (teste): o contrato do GerarNotaFiscal não tem campo de aplicação fiscal; vai nos nomes usados pela
    UAU (cadastro de insumo: "Aplicacao"; nota: "CodigoAplicacao"/"NumeroAplicacao"). Se a API não reconhecer, ignora."""
    data = _data_uau(linha["DTDOCFISCAL"])
    corpo = {
        "Empresa": int(linha["EMPRESA"]), "Obra": str(linha["OBRA"]), "NumeroProcesso": int(numero_processo),
        "Parcela": 1, "TipoNF": 1, "Especie": "OU", "Serie": "R/O", "NFEletronica": False,
        "NumeroNotaFiscal": str(numero_nota), "CodigoRemetente": int(linha["CODIGOFORNECEDOR"]),
        "DataEmissao": data, "DataDeEmissaoMaiorQueCadastro": True,
        "DataEntrada": data, "DataDeEntradaMaiorQueCadastro": True,
    }
    if aplicacao:
        corpo.update({"Aplicacao": str(aplicacao), "CodigoAplicacao": str(aplicacao), "NumeroAplicacao": str(aplicacao)})
    return corpo


def montar_observacao(linha: Dict[str, Any], numero_processo: int) -> Dict[str, Any]:
    """Ajustes da parcela depois de criar o processo (ManutencaoProcesso): ObservacaoPagamento = OBSERVPAGAMENTO da
    linha (ex.: "FOPAG 10/2026") e Operação (Provisionado) = 1 - Provisionado (o GerarProcesso grava 2 - Adiantamento)."""
    return {"Numero": int(numero_processo), "Empresa": int(linha["EMPRESA"]), "Obra": str(linha["OBRA"]),
            "Parcela": {"Numero": 1, "ObservacaoPagamento": str(linha.get("OBSERVPAGAMENTO") or ""),
                        "Provisionado": PROVISIONADO}}


def sortear_numero_nota(usados: set) -> str:
    """Número aleatório de 1 a 99 fora dos já usados pelo fornecedor (passa para 100–9999 se acabarem)."""
    livres = [n for n in range(1, 100) if n not in usados] or [n for n in range(100, 10000) if n not in usados]
    return str(random.choice(livres))


def numeros_documentos(empresa: int, fornecedor: int) -> List[int]:
    """Números dos documentos fiscais (espécie OU, série R/O) que o fornecedor já tem na empresa (só leitura)."""
    notas = uau.chamar("NotasFiscais/ConsultarNFEntrada", {
        "CodigoEmpresa": int(empresa), "CodigoFornecedor": str(fornecedor),
        "DataInicial": "2000-01-01T00:00:00", "DataFinal": "2100-12-31T23:59:59", "TipoPeriodo": 0})
    return [int(n["NumeroNotaFiscal"]) for n in notas
            if n.get("Especie") == "OU" and n.get("Serie") == "R/O" and str(n.get("NumeroNotaFiscal") or "").isdigit()]


def _incompleto(p: Dict[str, Any], rota: Optional[str] = None) -> bool:
    """Processo gerado sem o documento fiscal ou sem a observação. Na rota "Somente GerarProcesso" não existe
    complemento (nenhuma outra API), então nada fica incompleto para o botão Completar."""
    if (rota or db.obter_processos_uau().get("rota")) == "somente_gerarprocesso":
        return False
    return p.get("situacao") == "gerado" and (not p.get("numero_nota") or not p.get("observacao_ok"))


def caps_das_linhas(linhas: List[Dict[str, Any]]) -> Dict[str, Optional[str]]:
    """CAP de cada ITEMPROCESSO das linhas, lido do cadastro do insumo na UAU."""
    try:
        return uau.cap_dos_insumos([str(l["ITEMPROCESSO"]) for l in linhas])
    except uau.ErroUAU as erro:
        raise ProcessoRecusado(f"Não foi possível ler o CAP dos insumos no cadastro da UAU: {erro}") from None


def _parametros_validos(linhas: List[Dict[str, Any]]) -> Dict[str, Any]:
    parametros = db.obter_processos_uau()
    if not parametros.get("liberado"):
        raise ProcessoRecusado("O envio ao UAU ainda não foi liberado em Parâmetros › Gerar processos no UAU.")
    caps = caps_das_linhas(linhas)
    sem_cap = sorted(c for c, cap in caps.items() if not cap)
    if sem_cap:
        raise ProcessoRecusado(f"Item(ns) sem CAP no cadastro do insumo na UAU: {', '.join(sem_cap)}. "
                               "Corrija o cadastro do insumo no UAU e tente de novo.")
    return {**parametros, "caps": caps}


def situacao(id_registro: int) -> Dict[str, Any]:
    """Cada linha 100% OK da gravação com a situação no UAU, e o andamento do envio."""
    registro = db.obter_historico(id_registro)
    if registro is None:
        raise ProcessoRecusado("Gravação não encontrada no Histórico.")
    log = db.processos_da_gravacao(id_registro)
    rota = db.obter_processos_uau().get("rota")
    linhas = []
    for l in registro["linhas"]:
        if not l.get("_ok"):
            continue
        p = log.get(l["NUMERO"]) or {}
        linhas.append({"numero": l["NUMERO"], "nome": l.get("_nome") or l.get("NOMINALCHEQUE"), "cpf": l.get("_cpf"),
                       "empresa": l.get("EMPRESA"), "obra": l.get("OBRA"), "valor": l.get("VALOR"),
                       "situacao": p.get("situacao") or "pendente", "numero_processo": p.get("numero_processo"),
                       "mensagem": p.get("mensagem"), "atualizado_em": p.get("atualizado_em"),
                       "numero_nota": p.get("numero_nota"), "observacao_ok": bool(p.get("observacao_ok")),
                       "incompleto": _incompleto(p, rota)})
    contagem = {s: sum(1 for l in linhas if l["situacao"] == s) for s in ("pendente", "enviando", "gerado", "erro", "integrado")}
    contagem["incompleto"] = sum(1 for l in linhas if l["incompleto"])
    andamento = _andamento(id_registro)
    parametros = db.obter_processos_uau()
    return {"id": id_registro, "tipo": registro["tipo"], "competencia": registro["competencia"],
            "linhas": linhas, "contagem": contagem, "andamento": andamento,
            "liberado": bool(parametros.get("liberado"))}


def iniciar(id_registro: int, numeros: Optional[List[int]] = None) -> Dict[str, Any]:
    """Começa a enviar, em segundo plano, as linhas 100% OK ainda sem processo (pendentes ou com erro):
    todas da gravação (lote completo) ou só as linhas indicadas (confirmação por linha).
    Encargos sobem como os salários: um processo por linha de rateio (o time junta no ERP)."""
    registro = db.obter_historico(id_registro)
    if registro is None:
        raise ProcessoRecusado("Gravação não encontrada no Histórico.")
    log = db.processos_da_gravacao(id_registro)
    rota = db.obter_processos_uau().get("rota")
    # Linha da 1ª versão da rota XML ("Integrado no UAU"): é fila de integração, não envio interrompido.
    em_curso = _andamento(id_registro)
    if em_curso:
        raise ProcessoRecusado("O envio desta gravação já está em andamento" + (
            " (pausado: use Continuar ou Cancelar)." if em_curso.get("pausado") else "."))
    if any(p["situacao"] == "enviando" and not str(p.get("mensagem") or "").startswith("Integrado no UAU")
           for p in log.values()):
        raise ProcessoRecusado("Há linha com envio interrompido (situação 'Conferir no UAU'). Confira no UAU se o "
                               "processo foi criado antes de reenviar.")
    # Sem processo (pendente/erro): gera tudo. Processo gerado sem documento fiscal ou observação: só completa.
    fila = [l for l in registro["linhas"] if l.get("_ok") and (numeros is None or l["NUMERO"] in numeros)
            and ((log.get(l["NUMERO"]) or {}).get("situacao") in (None, "pendente", "erro")
                 or _incompleto(log.get(l["NUMERO"]) or {}, rota))]
    if not fila:
        raise ProcessoRecusado("Não há linhas a enviar: as linhas escolhidas já têm processo completo no UAU." if numeros
                               else "Não há linhas a enviar: todas as linhas 100% OK já têm processo completo no UAU.")
    # Não se lança pagamento vencido (todos os tipos). Vale para processo novo: completar um já gerado não muda o
    # vencimento. Ex.: gravação feita antes e enviada depois do vencimento.
    vencidas = sorted({str(l["VENCIMENTO"])[:10] for l in fila
                       if (log.get(l["NUMERO"]) or {}).get("situacao") != "gerado" and l.get("VENCIMENTO")
                       and date.fromisoformat(str(l["VENCIMENTO"])[:10]) < date.today()})
    if vencidas:
        datas = ", ".join(date.fromisoformat(d).strftime("%d/%m/%Y") for d in vencidas)
        onde = ("na guia em Preenchimentos › Guias de encargos e grave os encargos de novo" if registro["tipo"] == "encargos"
                else "no topo da IMPORTAÇÃO (Gravar dados) e grave a importação de novo")
        raise ProcessoRecusado(f"Há linha(s) com vencimento já passado ({datas}): não se envia pagamento vencido. "
                               f"Informe a nova data {onde}.")
    parametros = _parametros_validos(fila)
    if passo_a_passo():
        # Versão publicada: a fila fica no banco e a tela pede uma linha por vez (POST .../processos/proxima).
        estado = {"total": len(fila), "feitos": 0, "fila": [l["NUMERO"] for l in fila], "caps": parametros["caps"],
                  "lote": lote_do_envio(), "usados": {}, "parar": False, "em_curso": None, "desde": None}
        if not db.criar_config(_chave_envio(id_registro), estado):
            raise ProcessoRecusado("O envio desta gravação já está em andamento.")
        return situacao(id_registro)
    with _trava:
        if id_registro in _em_andamento:
            raise ProcessoRecusado("O envio desta gravação já está em andamento.")
        _em_andamento[id_registro] = {"total": len(fila), "feitos": 0}
    threading.Thread(target=_enviar_em_segundo_plano, args=(id_registro, fila, parametros, log), daemon=True).start()
    return situacao(id_registro)


def conferir_no_uau(id_registro: int) -> Dict[str, int]:
    """Confere na UAU (ConsultarProcessos, só leitura) se os processos marcados como gerados ainda existem.
    Processo excluído no UAU libera a linha (volta a pendente) para um novo envio."""
    if _andamento(id_registro):
        return {"verificados": 0, "liberados": 0, "confirmados": 0, "recuperados": 0}
    registro = db.obter_historico(id_registro)
    if registro is None:
        raise ProcessoRecusado("Gravação não encontrada no Histórico.")
    linhas = {l["NUMERO"]: l for l in registro["linhas"]}
    recuperados = _recuperar_incertos(id_registro, linhas)
    gerados = [(n, p["numero_processo"]) for n, p in db.processos_da_gravacao(id_registro).items()
               if p["situacao"] == "gerado" and p["numero_processo"] and n in linhas]
    if not gerados:
        return {"verificados": 0, "liberados": 0, "confirmados": _localizar_integrados(id_registro, linhas),
                "recuperados": recuperados}
    chave = lambda empresa, obra, processo: (int(empresa), str(obra).strip().upper(), int(processo))  # noqa: E731
    existentes = set()
    for i in range(0, len(gerados), 50):
        lote = gerados[i:i + 50]
        consulta = [{"NumeroProcesso": int(proc), "Empresa": int(linhas[n]["EMPRESA"]), "Obra": str(linhas[n]["OBRA"])}
                    for n, proc in lote]
        try:
            resposta = uau.chamar("ProcessoPagamento/ConsultarProcessos", {"Processos": consulta})
        except uau.ErroUAU as erro:
            raise ProcessoRecusado(f"Não foi possível conferir os processos na UAU: {erro}") from None
        existentes |= {chave(p["Empresa"], p["Obra"], p["NumeroProcesso"]) for p in resposta
                       if p.get("Empresa") is not None and p.get("NumeroProcesso") is not None}
    liberados = 0
    for n, proc in gerados:
        if chave(linhas[n]["EMPRESA"], linhas[n]["OBRA"], proc) not in existentes:
            db.registrar_processo(id_registro, n, "pendente", None,
                                  f"Processo nº {proc} não existe mais no UAU (excluído). Linha liberada para novo envio.")
            liberados += 1
    return {"verificados": len(gerados), "liberados": liberados, "confirmados": _localizar_integrados(id_registro, linhas),
            "recuperados": recuperados}


def _incerta(p: Dict[str, Any]) -> bool:
    """Linha cujo envio falhou de um jeito em que o UAU pode ter criado o processo (conexão caída, deadlock, 504),
    ou ficou "enviando" porque o sistema parou no meio (fora a fila da rota XML)."""
    mensagem = str(p.get("mensagem") or "")
    if p.get("situacao") == "enviando":
        return not mensagem.startswith("Integrado no UAU")
    return p.get("situacao") == "erro" and any(s in mensagem.lower() for s in SINAIS_INCERTO)


def _obra(linha: Dict[str, Any]) -> tuple:
    return int(linha["EMPRESA"]), str(linha["OBRA"]).strip().upper()


def _registrados(log: Dict[int, Dict[str, Any]], linhas: Dict[int, Dict[str, Any]]) -> set:
    """(empresa, obra, nº do processo) já ligados a uma linha da gravação (o UAU numera por obra)."""
    return {(*_obra(linhas[n]), int(p["numero_processo"])) for n, p in log.items()
            if n in linhas and p.get("numero_processo")}


def processos_criados(linha: Dict[str, Any], ja_registrados: set, desde: Optional[date] = None) -> List[int]:
    """Processos do UAU (só leitura) cadastrados desde a data na empresa/obra, do mesmo fornecedor, item e valor da
    linha, ainda não registrados aqui (mais recente primeiro). Serve para saber se um envio que falhou criou o processo.
    ja_registrados: (empresa, obra, nº do processo)."""
    inicio, hoje = (desde or date.today()).isoformat(), date.today().isoformat()
    valor = round(float(linha["VALOR"]), 2)
    processos_uau = uau.chamar("ProcessoPagamento/ConsultarProcessos", {"EmpresaObraPeriodo": {
        "EmpresaObra": [{"Empresa": int(linha["EMPRESA"]), "Obra": str(linha["OBRA"])}],
        "PeriodoInicial": f"{inicio}T00:00:00", "PeriodoFinal": f"{hoje}T23:59:59"}})
    return sorted((p["NumeroProcesso"] for p in processos_uau
                   if str(p.get("CodigoFornecedor")) == str(linha["CODIGOFORNECEDOR"])
                   and p.get("NumeroProcesso") is not None
                   and (*_obra(linha), int(p["NumeroProcesso"])) not in ja_registrados
                   and any(str(i.get("Item")) == str(linha["ITEMPROCESSO"]) for i in p.get("Itens") or [])
                   and any(round(float(x.get("Valor") or 0), 2) == valor for x in p.get("Parcelas") or [])), reverse=True)


def _recuperar_incertos(id_registro: int, linhas: Dict[int, Dict[str, Any]]) -> int:
    """Linhas com envio incerto: se o processo existe no UAU, registra como gerado (o Gerar só completa o que falta,
    sem duplicar). Linha "enviando" sem processo no UAU continua para o usuário resolver; com erro, segue como erro."""
    log = db.processos_da_gravacao(id_registro)
    registrados = _registrados(log, linhas)
    recuperados = 0
    for n, p in log.items():
        if n not in linhas or not _incerta(p):
            continue
        desde = datetime.fromisoformat(p["atualizado_em"]).date() if p.get("atualizado_em") else None
        try:
            candidatos = processos_criados(linhas[n], registrados, desde=desde)
        except uau.ErroUAU:
            continue
        if not candidatos:
            continue
        registrados.add((*_obra(linhas[n]), candidatos[0]))
        db.registrar_processo(id_registro, n, "gerado", candidatos[0],
                              f"Processo nº {candidatos[0]} localizado no UAU: tinha sido criado apesar da falha no envio.")
        try:
            no_uau = _o_que_ja_tem_no_uau(linhas[n], candidatos[0])
        except uau.ErroUAU:
            no_uau = {"numero_nota": None, "observacao_ok": False}
        db.registrar_complemento(id_registro, n, no_uau["numero_nota"], no_uau["observacao_ok"],
                                 None if no_uau["numero_nota"] and no_uau["observacao_ok"] else
                                 f"Processo nº {candidatos[0]} localizado no UAU após a falha no envio; clique em Completar.")
        recuperados += 1
    return recuperados


def _localizar_integrados(id_registro: int, linhas: Dict[int, Dict[str, Any]]) -> int:
    """Rota XML: linhas na fila de integração (ou da 1ª versão, que ficavam "enviando" com "Integrado no UAU"). Depois
    que o lote é confirmado no UAU, localiza o processo criado (só leitura) e registra número e Doc. fiscal."""
    log = db.processos_da_gravacao(id_registro)
    na_fila = [(n, p) for n, p in log.items() if n in linhas and not p.get("numero_processo")
               and (p["situacao"] == "integrado"
                    or (p["situacao"] == "enviando" and str(p.get("mensagem") or "").startswith("Integrado no UAU")))]
    registrados = {p["numero_processo"] for p in log.values() if p.get("numero_processo")}
    confirmados = 0
    for n, p in na_fila:
        desde = datetime.fromisoformat(p["atualizado_em"]).date() if p.get("atualizado_em") else None
        try:
            candidatos = localizar_processo_integrado(linhas[n], registrados, desde=desde)
        except uau.ErroUAU:
            continue
        if not candidatos:
            continue
        numero_processo = candidatos[0]
        registrados.add(numero_processo)
        db.registrar_processo(id_registro, n, "gerado", numero_processo)
        try:
            no_uau = _o_que_ja_tem_no_uau(linhas[n], numero_processo)
        except uau.ErroUAU:
            no_uau = {"numero_nota": None, "observacao_ok": False}
        db.registrar_complemento(id_registro, n, no_uau["numero_nota"], no_uau["observacao_ok"],
                                 None if no_uau["numero_nota"] else "Processo confirmado no UAU, mas sem Doc. fiscal.")
        confirmados += 1
    return confirmados


def resolver_interrompida(id_registro: int, numero: int, numero_processo: Optional[int]) -> Dict[str, Any]:
    """Linha que ficou 'enviando' (o sistema caiu durante a chamada): o usuário conferiu no UAU e informa o
    número do processo criado, ou que nada foi criado (a linha volta a ficar pendente)."""
    if _andamento(id_registro):
        raise ProcessoRecusado("Aguarde o fim do envio em andamento.")
    if (db.processos_da_gravacao(id_registro).get(numero) or {}).get("situacao") != "enviando":
        raise ProcessoRecusado("Só linhas com envio interrompido podem ser resolvidas assim.")
    if numero_processo:
        db.registrar_processo(id_registro, numero, "gerado", int(numero_processo), "Informado pelo usuário após conferir no UAU.")
    else:
        db.registrar_processo(id_registro, numero, "erro", None, "Envio interrompido; usuário conferiu que o processo não foi criado.")
    return situacao(id_registro)


def localizar_processo_integrado(linha: Dict[str, Any], ja_registrados: set, tentativas: int = 1,
                                desde: Optional[date] = None) -> List[int]:
    """Rota XML: a integração não devolve o número do processo. Procura no UAU (só leitura) os processos cadastrados
    desde a data do envio (padrão: hoje) na empresa/obra, do mesmo fornecedor, item, valor e observação, ainda não
    registrados aqui (mais recente primeiro)."""
    inicio, hoje = (desde or date.today()).isoformat(), date.today().isoformat()
    valor = round(float(linha["VALOR"]), 2)
    obs = str(linha.get("OBSERVPAGAMENTO") or "").strip()
    for tentativa in range(tentativas):
        processos_uau = uau.chamar("ProcessoPagamento/ConsultarProcessos", {"EmpresaObraPeriodo": {
            "EmpresaObra": [{"Empresa": int(linha["EMPRESA"]), "Obra": str(linha["OBRA"])}],
            "PeriodoInicial": f"{inicio}T00:00:00", "PeriodoFinal": f"{hoje}T23:59:59"}})
        candidatos = [p["NumeroProcesso"] for p in processos_uau
                      if str(p.get("CodigoFornecedor")) == str(linha["CODIGOFORNECEDOR"])
                      and p.get("NumeroProcesso") not in ja_registrados
                      and any(str(i.get("Item")) == str(linha["ITEMPROCESSO"]) for i in p.get("Itens") or [])
                      and any(round(float(x.get("Valor") or 0), 2) == valor and (x.get("ObservacaoPagamento") or "").strip() == obs
                              for x in p.get("Parcelas") or [])]
        if candidatos:
            return sorted(candidatos, reverse=True)
        if tentativa < tentativas - 1:
            time.sleep(2)
    return []


def _o_que_ja_tem_no_uau(linha: Dict[str, Any], numero_processo: int) -> Dict[str, Any]:
    """Para completar um processo de uma tentativa anterior sem duplicar: lê a parcela no UAU (só leitura) e diz
    se o documento fiscal e a observação já estão lá."""
    processos_uau = uau.chamar("ProcessoPagamento/ConsultarProcessos", {"Processos": [
        {"NumeroProcesso": int(numero_processo), "Empresa": int(linha["EMPRESA"]), "Obra": str(linha["OBRA"])}]})
    parcela = next((p for proc in processos_uau for p in proc.get("Parcelas") or []), {}) or {}
    return {"numero_nota": str(parcela.get("NumeroDocumentofiscal") or "").strip() or None,
            "observacao_ok": (parcela.get("ObservacaoPagamento") or "").strip() == str(linha.get("OBSERVPAGAMENTO") or "").strip()
            and parcela.get("Provisionado") == PROVISIONADO}


class _ConferirNoUau(Exception):
    """A escrita falhou de um jeito incerto e a UAU nem respondeu à conferência: a linha fica "Conferir no UAU"."""


MENSAGEM_PAUSADO = ("Não enviada: a UAU ficou indisponível durante o envio e ele foi pausado. "
                    "Clique em Gerar de novo em alguns minutos.")


class _Parar:
    """Mesmo uso do threading.Event (set/is_set), guardado no estado do envio passo a passo."""

    def __init__(self, ligado: bool = False):
        self.ligado = ligado

    def set(self) -> None:
        self.ligado = True

    def is_set(self) -> bool:
        return self.ligado


def _contar_em_memoria(id_registro: int) -> None:
    with _trava:
        if id_registro in _em_andamento:
            _em_andamento[id_registro]["feitos"] += 1


def _enviar(id_registro: int, fila: List[Dict[str, Any]], parametros: Dict[str, Any],
            log: Dict[int, Dict[str, Any]], usados: Optional[Dict[tuple, set]] = None, lote: Optional[str] = None,
            parar: Any = None, contar: Any = None) -> None:
    """Envia as linhas da fila, uma por vez. No sistema local roda numa thread com a fila inteira; na versão
    publicada (passo a passo) recebe uma linha por chamada e o estado (usados, lote, parar) vem do banco."""
    # Números de documento já usados por (empresa, fornecedor): os do UAU + os sorteados neste envio.
    usados = {} if usados is None else usados
    # Rota XML: todas as linhas deste envio vão no mesmo lote, para confirmar uma vez só no UAU.
    lote = lote or lote_do_envio()
    # A UAU ficou indisponível no meio do envio: as linhas seguintes não são enviadas (ficam pendentes).
    parar = parar if parar is not None else threading.Event()
    contar = contar or (lambda: _contar_em_memoria(id_registro))
    todas = {l["NUMERO"]: l for l in (db.obter_historico(id_registro) or {}).get("linhas", [])}

    def gerar_seguro(linha: Dict[str, Any], corpo: Dict[str, Any]) -> Dict[str, Any]:
        """GerarProcesso com a UAU instável. Falha em que o processo pode ter sido criado (conexão caída, deadlock):
        espera, confere no UAU e só repete se o processo não existir. Nunca duplica."""
        for tentativa in range(1, TENTATIVAS_TRANSITORIO + 1):
            try:
                return uau.gerar_processo(corpo)
            except uau.ErroTransitorio as erro:
                if not erro.incerto:  # 503: o uau.py já esperou e repetiu; nada foi gravado
                    raise
                time.sleep(ESPERA_TRANSITORIO * tentativa)
                try:
                    criados = processos_criados(linha, _registrados(db.processos_da_gravacao(id_registro), todas))
                except uau.ErroUAU:
                    raise _ConferirNoUau(f"{erro} Não foi possível conferir na UAU se o processo foi criado.") from None
                if criados:
                    return {"NumeroProcesso": criados[0], "_localizado": True}
                if tentativa == TENTATIVAS_TRANSITORIO:
                    raise uau.ErroTransitorio(f"{erro} Conferido no UAU: o processo não foi criado.", incerto=False) from None
        raise AssertionError("inalcançável")

    def enviar_por_xml(linha: Dict[str, Any]) -> None:
        """Integração por XML (mesmo mecanismo da customização). O UAU grava a linha nas tabelas de integração; o
        processo e o documento fiscal só são gerados quando o lote é confirmado no UAU (Customização › Integrações ›
        Integração Processos Pagamento, ou pelo agendamento do ProUau). Depois, "Conferir no UAU" localiza o processo."""
        numero = linha["NUMERO"]
        try:
            uau.integrar_processo_xml(montar_xml(linha, numero, lote))
        except (uau.ErroUAU, KeyError, TypeError, ValueError) as erro:
            db.registrar_processo(id_registro, numero, "erro", None, str(erro)[:1500])
            return
        db.registrar_processo(id_registro, numero, "integrado", None, mensagem_integrado(lote))

    def enviar_somente_gerarprocesso(linha: Dict[str, Any]) -> None:
        """Só o GerarProcesso, numa chamada, com o documento fiscal na parcela. Nenhuma outra API de escrita: se o UAU
        recusar, a linha mostra a resposta dele; se criar, registra o processo e o Doc. fiscal que o UAU devolveu."""
        numero = linha["NUMERO"]
        teste = str(parametros.get("numero_nota_teste") or "").strip()
        numero_nota = None
        try:
            numero_nota = teste or novo_numero_nota(linha)
            resposta = gerar_seguro(linha, montar_processo_modelo(linha, parametros, parametros["caps"], numero_nota))
        except _ConferirNoUau as erro:
            parar.set()
            db.registrar_processo(id_registro, numero, "enviando", None, str(erro)[:1500])
            return
        except (uau.ErroUAU, KeyError, TypeError, ValueError) as erro:
            if isinstance(erro, uau.ErroTransitorio):
                parar.set()
            db.registrar_processo(id_registro, numero, "erro", None, f"(Doc. fiscal enviado: {numero_nota}) {erro}"[:1500])
            return
        numero_processo = resposta.get("NumeroProcesso")
        parcela = next(iter(resposta.get("Parcelas") or []), {}) or {}
        doc = str(parcela.get("NumeroDocumentofiscal") or "").strip() or None
        db.registrar_processo(id_registro, numero, "gerado", numero_processo,
                              None if numero_processo else "UAU não devolveu o número do processo.")
        db.registrar_complemento(id_registro, numero, doc, False,
                                 f"Somente GerarProcesso (modelo ProcessoPagamento) · NumeroDocumentofiscal enviado: "
                                 f"{numero_nota} · devolvido pelo UAU: "
                                 f"{doc or 'em branco'}"
                                 + (f" ({str(parcela.get('DataDocumentoFiscal'))[:10]})" if doc else ""))

    def novo_numero_nota(linha: Dict[str, Any]) -> str:
        """Número aleatório de 1 a 99 para o documento fiscal. Nunca um número que o mesmo fornecedor já tem na
        empresa (no UAU ou já usado neste envio): o mesmo documento não pode ir para dois processos do mesmo
        fornecedor. Entre fornecedores diferentes o número pode repetir."""
        chave = (int(linha["EMPRESA"]), int(linha["CODIGOFORNECEDOR"]))
        with _trava:
            carregado = chave in usados
        if not carregado:
            existentes = set(numeros_documentos(*chave))  # leitura fora da trava (pode demorar)
            with _trava:
                usados.setdefault(chave, set()).update(existentes)
        with _trava:
            numero = sortear_numero_nota(usados[chave])
            usados[chave].add(int(numero))
        return numero

    def completar(linha: Dict[str, Any], numero_processo: int, nota: Optional[str], obs_ok: bool,
                  aviso: Optional[str] = None) -> None:
        """Documento fiscal (GerarNotaFiscal) e observação (ManutencaoProcesso) de um processo já gerado."""
        numero, falhas = linha["NUMERO"], ([aviso] if aviso and not nota else [])
        teste = str(parametros.get("numero_nota_teste") or "").strip()
        aplicacao = str(parametros.get("aplicacao_teste") or "").strip() or None
        if not nota:
            ultimo = ""
            for _tentativa in range(1 if teste else 3):  # número recusado: tenta o seguinte (com número de teste, 1 vez)
                try:
                    candidato = teste or novo_numero_nota(linha)
                except uau.ErroUAU as erro:
                    ultimo = f"não foi possível consultar a numeração dos documentos: {erro}"
                    break
                try:
                    uau.gerar_nota_fiscal(montar_nota_fiscal(linha, numero_processo, candidato, aplicacao))
                    nota = candidato
                    break
                except uau.ErroTransitorio as erro:
                    # UAU instável: espera; se o documento pode ter sido gravado, confere antes de tentar de novo.
                    ultimo = str(erro)
                    time.sleep(ESPERA_TRANSITORIO)
                    if erro.incerto:
                        nota = _o_que_ja_tem_no_uau(linha, numero_processo)["numero_nota"]
                        if nota:
                            break
                except uau.ErroUAU as erro:
                    ultimo = str(erro)
            if not nota:
                if aplicacao:  # teste: mostra a resposta do UAU como veio
                    ultimo = f"(enviado com aplicação {aplicacao}) {ultimo.strip()}"
                elif "aplicação" in ultimo.lower() or "aplicacao" in ultimo.lower():
                    ultimo = (f"falta a aplicação fiscal no cadastro do insumo {linha['ITEMPROCESSO']} (ou da empresa "
                              f"{linha['EMPRESA']}) no UAU. Depois de configurar, clique em Completar. ({ultimo.strip()})")
                falhas.append(f"documento fiscal não gerado: {ultimo}")
        if not obs_ok:
            for tentativa in range(1, TENTATIVAS_TRANSITORIO + 1):  # grava sempre o mesmo texto: pode repetir
                try:
                    uau.manutencao_processo(montar_observacao(linha, numero_processo))
                    obs_ok = True
                    break
                except uau.ErroTransitorio as erro:
                    if tentativa == TENTATIVAS_TRANSITORIO:
                        falhas.append(f"observação não gravada: {erro}")
                    else:
                        time.sleep(ESPERA_TRANSITORIO * tentativa)
                except uau.ErroUAU as erro:
                    falhas.append(f"observação não gravada: {erro}")
                    break
        if falhas and any(s in "; ".join(falhas).lower() for s in ("indisponível", "fora do ar", "deadlock", "conectar")):
            parar.set()  # a UAU caiu: não segue com as próximas linhas
        db.registrar_complemento(id_registro, numero, nota, obs_ok,
                                 ("Processo criado; " + "; ".join(falhas))[:500] if falhas else None)

    def enviar_linha(linha: Dict[str, Any]) -> None:
        numero = linha["NUMERO"]
        anterior = log.get(numero) or {}
        if parar.is_set():
            if anterior.get("situacao") != "gerado":
                db.registrar_processo(id_registro, numero, "pendente", None, MENSAGEM_PAUSADO)
            contar()
            return
        try:
            if anterior.get("situacao") == "gerado":
                # Processo já existe: só completa o que falta (conferindo antes no UAU, para não duplicar).
                if anterior.get("numero_processo"):
                    no_uau = _o_que_ja_tem_no_uau(linha, anterior["numero_processo"])
                    completar(linha, anterior["numero_processo"], anterior.get("numero_nota") or no_uau["numero_nota"],
                              no_uau["observacao_ok"])  # observação e Operação: vale o que está no UAU
            else:
                # Marca antes de chamar: se o sistema cair no meio, a linha fica "enviando" e não é reenviada às cegas.
                db.registrar_processo(id_registro, numero, "enviando")
                if parametros.get("rota") == "xml":
                    enviar_por_xml(linha)
                    contar()
                    return
                if parametros.get("rota") == "somente_gerarprocesso":
                    enviar_somente_gerarprocesso(linha)
                    contar()
                    return
                # Caminho A (decisão 10/2026): GerarProcesso cria o processo no contas a pagar; em seguida o
                # GerarNotaFiscal cria o Doc. fiscal novo (número aleatório que o colaborador ainda não tem, data =
                # DTDOCFISCAL) — exige a aplicação fiscal padrão na empresa (ou no insumo) no UAU — e o
                # ManutencaoProcesso grava observação + Operação 1. O documento não vai na parcela do GerarProcesso:
                # ali o UAU só vincula documento já existente. Exceção: "Nº do doc. fiscal (teste)" em Parâmetros.
                aviso = None
                teste = str(parametros.get("numero_nota_teste") or "").strip()
                try:
                    numero_nota = teste or None
                    try:
                        resposta = gerar_seguro(linha, montar_processo(linha, parametros, parametros["caps"], numero_nota))
                    except uau.ErroUAU as erro:
                        # Número de teste: mostra a resposta do UAU como veio (não manda de novo sem o documento).
                        if (isinstance(erro, uau.ErroTransitorio) or teste or not numero_nota
                                or not any(p in str(erro).lower() for p in ("documento", "nota", "fiscal", "aplica"))):
                            raise
                        aviso = f"documento junto com o processo recusado: {erro}"
                        resposta = gerar_seguro(linha, montar_processo(linha, parametros, parametros["caps"]))
                except _ConferirNoUau as erro:
                    parar.set()
                    db.registrar_processo(id_registro, numero, "enviando", None, str(erro)[:1500])
                except (uau.ErroUAU, KeyError, TypeError, ValueError) as erro:
                    if isinstance(erro, uau.ErroTransitorio):
                        parar.set()
                    db.registrar_processo(id_registro, numero, "erro", None, str(erro)[:1500])
                else:
                    numero_processo = resposta.get("NumeroProcesso")
                    db.registrar_processo(id_registro, numero, "gerado", numero_processo,
                                          None if numero_processo else "UAU não devolveu o número do processo.")
                    if numero_processo:
                        no_uau = _o_que_ja_tem_no_uau(linha, numero_processo)
                        completar(linha, numero_processo, no_uau["numero_nota"], no_uau["observacao_ok"], aviso)
        except uau.ErroUAU as erro:  # leitura do UAU ao completar
            if isinstance(erro, uau.ErroTransitorio):
                parar.set()
            db.registrar_complemento(id_registro, numero, anterior.get("numero_nota"), bool(anterior.get("observacao_ok")),
                                     f"Processo criado; não foi possível completar: {erro}"[:500])
        contar()

    # Cada linha é um processo independente, enviado um por vez (PROCESSOS_EM_PARALELO), cada um com o seu registro.
    with ThreadPoolExecutor(max_workers=PROCESSOS_EM_PARALELO) as execucao:
        list(execucao.map(enviar_linha, fila))


def _enviar_em_segundo_plano(id_registro: int, fila: List[Dict[str, Any]], parametros: Dict[str, Any],
                             log: Dict[int, Dict[str, Any]]) -> None:
    """Sistema local: a fila inteira numa thread; a tela acompanha pelo andamento em memória."""
    try:
        _enviar(id_registro, fila, parametros, log)
    finally:
        with _trava:
            _em_andamento.pop(id_registro, None)


# ---------------------------------------------------------------------------
# Envio passo a passo (versão publicada: a Vercel não mantém thread viva depois da resposta)
# ---------------------------------------------------------------------------
# A fila fica no banco (configuracoes "envio_processos:<id>") e a tela pede uma linha por vez. Só uma requisição
# envia de cada vez: a linha é "reservada" com troca atômica do estado. Reserva mais antiga que o tempo máximo de
# uma requisição = a função caiu no meio; a linha ficou "enviando" (Conferir no UAU) e a fila segue.
SEGUNDOS_RESERVA_VENCIDA = 330
# None = automático (passo a passo só na versão publicada, com Postgres). Os testes forçam True/False.
FORCAR_PASSO_A_PASSO: Optional[bool] = None


def passo_a_passo() -> bool:
    return db.POSTGRES if FORCAR_PASSO_A_PASSO is None else FORCAR_PASSO_A_PASSO


def _chave_envio(id_registro: int) -> str:
    return f"envio_processos:{int(id_registro)}"


def _estado_envio(id_registro: int) -> Optional[Dict[str, Any]]:
    return db.obter_config(_chave_envio(id_registro))


def _reserva_vale(estado: Dict[str, Any]) -> bool:
    desde = estado.get("desde")
    return bool(estado.get("em_curso") is not None and desde
                and (datetime.now() - datetime.fromisoformat(desde)).total_seconds() < SEGUNDOS_RESERVA_VENCIDA)


def _andamento(id_registro: int) -> Optional[Dict[str, Any]]:
    """{total, feitos} do envio em curso desta gravação (None se não há). Passo a passo: mais "pausado" (ninguém
    enviando agora; a tela que começou saiu) — a tela oferece Continuar ou Cancelar."""
    if passo_a_passo():
        estado = _estado_envio(id_registro)
        if not estado:
            return None
        return {"total": estado["total"], "feitos": estado["feitos"], "passo_a_passo": True,
                "pausado": not _reserva_vale(estado)}
    with _trava:
        return dict(_em_andamento[id_registro]) if id_registro in _em_andamento else None


def _usados_para_json(usados: Dict[tuple, set]) -> Dict[str, List[int]]:
    return {f"{e}:{f}": sorted(v) for (e, f), v in usados.items()}


def _usados_do_json(dados: Dict[str, List[int]]) -> Dict[tuple, set]:
    return {tuple(int(x) for x in k.split(":")): set(v) for k, v in (dados or {}).items()}


def proxima_linha(id_registro: int) -> Dict[str, Any]:
    """Passo a passo: envia a próxima linha da fila (uma) e devolve a situação atualizada. Se a UAU caiu (parar),
    as linhas que sobraram voltam para pendente de uma vez, como no envio local."""
    estado = _estado_envio(id_registro)
    if not estado:
        return situacao(id_registro)
    if _reserva_vale(estado):  # outra requisição (outra aba) está enviando agora
        return situacao(id_registro)
    fila = list(estado["fila"])
    if estado.get("em_curso") is not None and fila and fila[0] == estado["em_curso"]:
        fila = fila[1:]  # reserva vencida: a linha ficou "enviando" (Conferir no UAU); não reenvia às cegas
        estado_base = {**estado, "fila": fila, "feitos": estado["feitos"] + 1, "em_curso": None, "desde": None}
        if not db.trocar_config(_chave_envio(id_registro), estado, estado_base):
            return situacao(id_registro)
        estado = estado_base
    if not fila:
        db.remover_config_se_igual(_chave_envio(id_registro), estado)
        return situacao(id_registro)
    numero = fila[0]
    reservado = {**estado, "em_curso": numero, "desde": datetime.now().isoformat(timespec="seconds")}
    if not db.trocar_config(_chave_envio(id_registro), estado, reservado):
        return situacao(id_registro)  # outra requisição pegou a mesma linha antes

    cfg = db.obter_processos_uau()
    if not cfg.get("liberado"):  # o admin travou o envio no meio: para aqui; o que falta continua pendente
        db.remover_config_se_igual(_chave_envio(id_registro), reservado)
        raise ProcessoRecusado("O envio ao UAU foi travado em Parâmetros. As linhas que faltavam continuam pendentes.")
    registro = db.obter_historico(id_registro) or {}
    linhas = {l["NUMERO"]: l for l in registro.get("linhas", [])}
    parametros = {**cfg, "caps": estado["caps"]}
    usados = _usados_do_json(estado.get("usados"))
    parar = _Parar(bool(estado.get("parar")))

    def enviar(n: int) -> None:
        if n in linhas:
            _enviar(id_registro, [linhas[n]], parametros, db.processos_da_gravacao(id_registro), usados=usados,
                    lote=estado.get("lote"), parar=parar, contar=lambda: None)

    feitas = [numero]
    try:
        enviar(numero)
        if parar.is_set():
            # A UAU caiu: as linhas que sobraram voltam para pendente agora (com parar ligado, não chamam a UAU).
            for n in fila[1:]:
                enviar(n)
            feitas = fila
    finally:
        restante = [n for n in fila if n not in feitas]
        novo = {**reservado, "fila": restante, "feitos": reservado["feitos"] + len(feitas),
                "usados": _usados_para_json(usados), "parar": parar.is_set(), "em_curso": None, "desde": None}
        if restante:
            db.trocar_config(_chave_envio(id_registro), reservado, novo)
        else:
            db.remover_config_se_igual(_chave_envio(id_registro), reservado)
    return situacao(id_registro)


def cancelar_envio(id_registro: int) -> Dict[str, Any]:
    """Passo a passo: desiste das linhas que ainda não foram enviadas (continuam pendentes para um novo Gerar)."""
    estado = _estado_envio(id_registro)
    if estado and _reserva_vale(estado):
        raise ProcessoRecusado("Uma linha está sendo enviada agora. Aguarde alguns segundos e tente de novo.")
    if estado:
        db.remover_config_se_igual(_chave_envio(id_registro), estado)
    return situacao(id_registro)
