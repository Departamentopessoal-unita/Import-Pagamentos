"""Leitura do arquivo de Empregados: layout antigo e layout novo (com Nome Banco)."""
import tempfile
from pathlib import Path

import openpyxl

from backend.app.parsers import ler_empregados


def _planilha(cabecalho, linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(cabecalho)
    for linha in linhas:
        ws.append(linha)
    caminho = Path(tempfile.mkdtemp()) / "empregados.xlsx"
    wb.save(caminho)
    return str(caminho)


def test_layout_antigo_continua_funcionando():
    caminho = _planilha(
        ["Cód Emp", "Razão Emp", "Nome do Empregado", "CPF", "Cód Ccusto", "Descrição Ccusto", "Nome cargo", "Situação"],
        [[1, "EMPRESA X", "ANA", "111.111.111-11", 5, "GERAL", "ANALISTA", "Trabalhando"]])
    (e,) = ler_empregados(caminho)
    assert (e["cpf"], e["cod_empresa"], e["razao_empresa"], e["nome"], e["cargo"], e["centro_custo"], e["banco"]) == \
        ("11111111111", 1, "EMPRESA X", "ANA", "ANALISTA", "GERAL", "")


def test_layout_novo_com_descricao_cargo_e_banco():
    caminho = _planilha(
        ["Cód Emp", "Cód Epr", "Nome", "Admissão", "Salário", "Cód Cargo", "Descrição cargo", "CBO", "Cód Função",
         "Descrição Função", "Cód Ccusto", "Descrição Ccusto", "Cód Dpto", "Descrição Dpto", "CPF", "Sexo",
         "Nome Banco", "Tipo Conta", "Agencia", "Conta", "Situação"],
        [["131", "1", "ANA", "10/11/2022", "8000.000000", "1", "MESTRE DE OBRA", "710205", "6", "OBRA", "6",
          "OBRA DOM BOSCO", None, None, "01111111111", "Feminino", "ITAU 6611", "Corrente", "6611", "123", "Trabalhando"]])
    (e,) = ler_empregados(caminho)
    assert (e["cpf"], e["cod_empresa"], e["razao_empresa"], e["nome"], e["cargo"], e["centro_custo"],
            e["cod_centro_custo"], e["banco"], e["situacao"]) == \
        ("01111111111", 131, "", "ANA", "MESTRE DE OBRA", "OBRA DOM BOSCO", "6", "ITAU 6611", "Trabalhando")
