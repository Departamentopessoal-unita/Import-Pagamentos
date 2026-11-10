"""Geração do arquivo final no formato da aba IMPORTAÇÃO."""
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .config import COLUNAS_IMPORTACAO
from .engine import valores_coluna_importacao

COLUNAS_DATA = {"VENCIMENTO", "MESPL", "DTDOCFISCAL"}
# Formato de data embutido do Excel nº 14 ("data abreviada", no Brasil DD/MM/AAAA) — o mesmo da Planilha de
# Importação modelo. Com formato personalizado ("dd/mm/yyyy") o leitor da customização do UAU não reconhece a
# célula como data e recusa: "O vencimento não está no padrão 'DD/MM/YYYY'".
FORMATO_DATA = "mm-dd-yy"  # nome que o openpyxl usa para o formato embutido 14
COLUNAS_MOEDA = {"VALOR"}
COLUNAS_NUMERO = {"NUMERO", "EMPRESA", "CODIGOFORNECEDOR", "CONTRATO", "GERARDOCFISCAL", "PRODUTO"}


def gerar_importacao(linhas: List[Dict[str, Any]], destino: Path) -> Path:
    """Escreve a planilha IMPORTAÇÃO com os nomes, a ordem e as colunas do modelo."""
    wb = Workbook()
    ws = wb.active
    ws.title = "IMPORTAÇÃO"

    ws.append(COLUNAS_IMPORTACAO)
    for celula in ws[1]:
        celula.font = Font(bold=True)

    for linha in linhas:
        ws.append(valores_coluna_importacao(linha))

    for indice, coluna in enumerate(COLUNAS_IMPORTACAO, start=1):
        letra = get_column_letter(indice)
        formato = None
        if coluna in COLUNAS_DATA:
            formato = FORMATO_DATA
        elif coluna in COLUNAS_MOEDA:
            formato = "#,##0.00"
        elif coluna in COLUNAS_NUMERO:
            formato = "0"
        for celula in ws[letra][1:]:
            if formato:
                celula.number_format = formato
        ws.column_dimensions[letra].width = max(12, min(40, len(coluna) + 4))

    ws.freeze_panes = "A2"
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino
