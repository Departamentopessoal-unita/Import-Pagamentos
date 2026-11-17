"""Leitura dos arquivos de entrada: contabilidade, DE/PARA e cadastros do ERP.

Cada leitor localiza colunas pelo nome do cabeçalho (e não por posição fixa),
para tolerar pequenas mudanças de layout nos relatórios mensais.
"""
import os
import re
import shutil
import tempfile
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

import openpyxl


class ArquivoInvalido(ValueError):
    """Arquivo não tem a estrutura esperada."""


def normalizar(texto: Any) -> str:
    """Chave comparável: sem acento, maiúscula e com espaços colapsados."""
    if texto is None:
        return ""
    s = unicodedata.normalize("NFKD", str(texto))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.upper().split())


def so_digitos(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return re.sub(r"\D", "", str(valor))


def data_excel(valor: Any) -> Any:
    """Data de uma célula: datetime vira date; número serial do Excel (ex.: 46296 ou "46296.0" = 01/10/2026) vira
    date. Outros valores voltam como vieram."""
    if isinstance(valor, datetime):
        return valor.date()
    try:
        serial = float(valor)
    except (TypeError, ValueError):
        return valor
    if 20000 <= serial <= 80000:  # 1954 a 2119: faixa de datas, não um ano ou mês solto
        return date(1899, 12, 30) + timedelta(days=int(serial))
    return valor


def cpf_valido(valor: Any) -> Optional[str]:
    digitos = so_digitos(valor)
    return digitos.zfill(11) if 0 < len(digitos) <= 11 else None


def _xls_pelo_excel(caminho: str) -> str:
    """Converte para .xlsx com o Excel instalado. O .xls exportado pela folha de pagamento não segue o formato
    padrão (as bibliotecas recusam), mas o Excel abre normalmente. Devolve o caminho do .xlsx temporário."""
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise ArquivoInvalido("Não foi possível ler o arquivo .xls. Abra no Excel, salve como .xlsx e envie de novo.")
    destino = os.path.join(tempfile.mkdtemp(), "convertido.xlsx")
    pythoncom.CoInitialize()
    excel = None
    try:
        excel = win32com.client.DispatchEx("Excel.Application")  # instância própria, sem mexer no Excel aberto
        excel.DisplayAlerts = False
        excel.Visible = False
        livro = excel.Workbooks.Open(os.path.abspath(caminho), 0, True)
        livro.SaveAs(destino, 51)  # 51 = .xlsx
        livro.Close(False)
    except Exception:
        raise ArquivoInvalido("Não foi possível ler o arquivo .xls. Abra no Excel, salve como .xlsx e envie de novo.")
    finally:
        if excel is not None:
            excel.Quit()
        pythoncom.CoUninitialize()
    return destino


def _xls_com_indice_corrigido(caminho: str) -> Optional[bytes]:
    """O .xls exportado pela folha de pagamento grava no índice das planilhas (registro BOUNDSHEET) a posição errada
    do início de cada planilha; por isso o xlrd recusa o arquivo. Devolve o conteúdo do livro (stream "Workbook") com
    as posições trocadas pelas reais (registros BOF de planilha, na mesma ordem), só em memória — o arquivo não muda.
    None quando o arquivo não tem esse formato (aí vale a conversão pelo Excel)."""
    import struct

    import xlrd.compdoc

    try:
        with open(caminho, "rb") as f, open(os.devnull, "w") as silencio:
            livro = bytearray(xlrd.compdoc.CompDoc(f.read(), logfile=silencio).get_named_stream("Workbook") or b"")
    except Exception:
        return None
    pos, indices, planilhas = 0, [], []
    while pos + 4 <= len(livro):
        registro, tamanho = struct.unpack_from("<HH", livro, pos)
        if registro == 0x0085:  # BOUNDSHEET: os 4 primeiros bytes são a posição da planilha
            indices.append(pos + 4)
        elif registro == 0x0809 and pos and struct.unpack_from("<H", livro, pos + 6)[0] == 0x0010:  # BOF de planilha
            planilhas.append(pos)
        pos += 4 + tamanho
    if pos != len(livro) or not indices or len(indices) != len(planilhas):
        return None
    for indice, inicio in zip(indices, planilhas):
        struct.pack_into("<I", livro, indice, inicio)
    return bytes(livro)


def _linhas(caminho: str, sheet: Optional[str] = None) -> Iterable[tuple]:
    with open(caminho, "rb") as f:
        assinatura = f.read(8)
    if assinatura == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # Excel 97-2003 (.xls)
        import xlrd

        try:
            with open(os.devnull, "w") as silencio:  # o xlrd escreve avisos de formato no console
                livro = xlrd.open_workbook(caminho, logfile=silencio)
        except xlrd.XLRDError:
            livro = None
            corrigido = _xls_com_indice_corrigido(caminho)
            if corrigido:
                try:
                    with open(os.devnull, "w") as silencio:
                        livro = xlrd.open_workbook(file_contents=corrigido, logfile=silencio)
                except xlrd.XLRDError:
                    livro = None
        if livro is None:  # formato que nem a correção resolve: o Excel instalado converte (lento, ~6 s)
            convertido = _xls_pelo_excel(caminho)
            try:
                yield from _linhas(convertido, sheet)
            finally:
                shutil.rmtree(os.path.dirname(convertido), ignore_errors=True)
            return
        ws = livro.sheet_by_name(sheet) if sheet else livro.sheet_by_index(0)

        def valor(c):
            if c.ctype == xlrd.XL_CELL_EMPTY:
                return None
            if c.ctype == xlrd.XL_CELL_DATE:  # o xlrd devolve a data como número serial do Excel
                try:
                    return xlrd.xldate.xldate_as_datetime(c.value, livro.datemode)
                except (ValueError, OverflowError):
                    return c.value
            return c.value

        for i in range(ws.nrows):
            yield tuple(valor(c) for c in ws.row(i))
        return
    wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        for linha in ws.iter_rows(values_only=True):
            yield linha
    finally:
        wb.close()


def _localizar_cabecalho(linhas: List[tuple], obrigatorios: List[Any]) -> Tuple[int, Dict[str, int]]:
    """Retorna (índice da linha de cabeçalho, mapa nome normalizado -> coluna).
    Cada obrigatório é um nome ou uma tupla de nomes alternativos (layouts antigo e novo)."""
    opcoes = [o if isinstance(o, tuple) else (o,) for o in obrigatorios]
    for i, linha in enumerate(linhas[:50]):
        mapa = {normalizar(c): j for j, c in enumerate(linha) if c not in (None, "")}
        if all(any(normalizar(n) in mapa for n in nomes) for nomes in opcoes):
            return i, mapa
    raise ArquivoInvalido("Cabeçalho não encontrado. Colunas esperadas: "
                          + ", ".join(" ou ".join(nomes) for nomes in opcoes) + ".")


def _coluna(mapa: Dict[str, int], *nomes: str) -> Optional[int]:
    """Coluna do primeiro nome encontrado (aceita nomes alternativos); None se nenhum existir."""
    return next((mapa[normalizar(n)] for n in nomes if normalizar(n) in mapa), None)


# ---------------------------------------------------------------------------
# Empregados em Excel (contabilidade)
# ---------------------------------------------------------------------------
def ler_empregados(caminho: str) -> List[Dict[str, Any]]:
    """Aceita o layout antigo ('Nome cargo', 'Nome do Empregado', 'Razão Emp') e o novo
    ('Descrição cargo', 'Nome', 'Nome Banco'; sem a razão social da empresa)."""
    linhas = list(_linhas(caminho))
    i_cabecalho, mapa = _localizar_cabecalho(linhas, ["CPF", "Cód Emp", "Descrição Ccusto", ("Descrição cargo", "Nome cargo")])

    c_cpf = _coluna(mapa, "CPF")
    c_emp = _coluna(mapa, "Cód Emp")
    c_ccusto = _coluna(mapa, "Descrição Ccusto")
    c_cod_ccusto = _coluna(mapa, "Cód Ccusto")
    c_cargo = _coluna(mapa, "Descrição cargo", "Nome cargo")
    c_nome = _coluna(mapa, "Nome do Empregado", "Nome")
    c_razao = _coluna(mapa, "Razão Emp")
    c_situacao = _coluna(mapa, "Situação")
    c_banco = _coluna(mapa, "Nome Banco")

    empregados = []
    for linha in linhas[i_cabecalho + 1:]:
        cpf = cpf_valido(linha[c_cpf]) if c_cpf < len(linha) else None
        if not cpf:  # linhas de totalização e separadores
            continue
        def celula(c):
            return linha[c] if c is not None and c < len(linha) else None
        empregados.append({
            "cpf": cpf,
            "nome": str(celula(c_nome) or "").strip(),
            "cod_empresa": int(so_digitos(linha[c_emp])) if so_digitos(linha[c_emp]) else None,
            "razao_empresa": str(celula(c_razao) or "").strip(),
            "centro_custo": str(celula(c_ccusto) or "").strip(),
            "cod_centro_custo": so_digitos(celula(c_cod_ccusto)) or None,
            "cargo": str(linha[c_cargo] or "").strip(),
            "situacao": str(celula(c_situacao) or "").strip(),
            "banco": str(celula(c_banco) or "").strip(),
        })
    if not empregados:
        raise ArquivoInvalido("Nenhum colaborador com CPF válido foi encontrado no arquivo de Empregados.")
    return empregados


# ---------------------------------------------------------------------------
# Relatório de Líquidos (contabilidade)
# ---------------------------------------------------------------------------
def _rotulo(linhas: List[tuple], rotulo: str) -> Optional[Any]:
    """Valor da primeira célula não vazia à direita do rótulo (ex.: 'Cálculo:')."""
    alvo = normalizar(rotulo)
    for linha in linhas[:15]:
        for j, c in enumerate(linha):
            if normalizar(c) == alvo:
                for v in linha[j + 1:]:
                    if v not in (None, ""):
                        return v
    return None


def ler_liquidos(caminho: str) -> Dict[str, Any]:
    linhas = list(_linhas(caminho))
    i_cabecalho, mapa = _localizar_cabecalho(linhas, ["CPF", "Nome do empregado"])
    c_cpf = _coluna(mapa, "CPF")
    c_nome = _coluna(mapa, "Nome do empregado")

    pagamentos: List[Dict[str, Any]] = []
    centro_atual: Optional[str] = None
    for linha in linhas[i_cabecalho + 1:]:
        if len(linha) > 1 and isinstance(linha[1], str) and linha[1].strip().lower().startswith("centro de custo"):
            centro_atual = linha[1].split(":", 1)[-1].strip()
            continue
        cpf = cpf_valido(linha[c_cpf]) if c_cpf < len(linha) else None
        if not cpf or len(so_digitos(linha[c_cpf])) != 11:
            continue
        valores = [v for v in linha[c_cpf + 1:] if isinstance(v, (int, float))]
        if not valores:
            continue
        pagamentos.append({
            "cpf": cpf,
            "nome": str(linha[c_nome] or "").strip(),
            "valor": round(float(valores[-1]), 2),  # 'Valor' é a última coluna numérica da linha
            "centro_custo": centro_atual,
        })
    if not pagamentos:
        raise ArquivoInvalido("Nenhum pagamento com CPF foi encontrado no Relatório de Líquidos.")

    competencia = _rotulo(linhas, "Competência:")
    return {
        "empresa": str(_rotulo(linhas, "Empresa:") or "").strip(),
        "cnpj": so_digitos(_rotulo(linhas, "CNPJ:")),
        "calculo": str(_rotulo(linhas, "Cálculo:") or "").strip(),
        "competencia": data_excel(competencia),
        "pagamentos": pagamentos,
    }


# ---------------------------------------------------------------------------
# Demonstrativo da guia de Consignado (PDF do eSocial / FGTS Digital)
# ---------------------------------------------------------------------------
# Linha da relação de trabalhadores, como o texto sai do PDF:
#   371,0020/10/2026 11 000.000.000-0009/2026 A002QR6G 531NOME DO TRABALHADOR
#   valor   vencimento  matrícula  CPF  competência  contrato  instituição+nome
_RE_CONSIGNADO = re.compile(
    r"^(?P<valor>\d{1,3}(?:\.\d{3})*,\d{2})(?P<vencimento>\d{2}/\d{2}/\d{4}) (?P<matricula>\S+) "
    r"(?P<cpf>\d{3}\.\d{3}\.\d{3}-\d{2})(?P<competencia>\d{2}/\d{4}) \S+ \d{3}(?P<nome>.*)$", re.MULTILINE)


def _valor_br(texto: str) -> float:
    return float(texto.replace(".", "").replace(",", "."))


def ler_consignado(caminho: str) -> Dict[str, Any]:
    """Demonstrativo da guia de consignado: um registro por contrato. O CPF se repete (um por contrato)
    e os valores são somados por CPF. Confere a soma com o 'Total Consignado' do PDF."""
    from pypdf import PdfReader

    try:
        texto = "\n".join(p.extract_text() or "" for p in PdfReader(caminho).pages)
    except Exception as erro:  # PDF corrompido ou protegido
        raise ArquivoInvalido(f"Não foi possível ler o PDF do consignado ({erro}).")
    registros = list(_RE_CONSIGNADO.finditer(texto))
    if not registros:
        raise ArquivoInvalido("Nenhum trabalhador encontrado no PDF. Envie o Demonstrativo da guia de Consignado.")

    por_cpf: Dict[str, Dict[str, Any]] = {}
    for r in registros:
        cpf = so_digitos(r["cpf"])
        p = por_cpf.setdefault(cpf, {"cpf": cpf, "nome": r["nome"].strip(), "valor": 0.0, "centro_custo": None,
                                     "contratos": 0})
        p["valor"] = round(p["valor"] + _valor_br(r["valor"]), 2)
        p["contratos"] += 1

    soma = round(sum(_valor_br(r["valor"]) for r in registros), 2)
    total = re.search(r"Total Consignado\s*([\d.]+,\d{2})", texto)
    if total and abs(_valor_br(total.group(1)) - soma) > 0.005:
        raise ArquivoInvalido(f"A soma lida do PDF (R$ {soma:.2f}) não bate com o Total Consignado "
                              f"(R$ {_valor_br(total.group(1)):.2f}). O layout do PDF pode ter mudado.")
    mes, ano = registros[0]["competencia"].split("/")
    empregador = re.search(r"Nome Empregador:\s*(.+)", texto)
    vencimento = re.search(r"Vencimento da Guia:.*?(\d{2}/\d{2}/\d{4})", texto, re.S)
    return {
        "empresa": empregador.group(1).strip() if empregador else "",
        "cnpj": "",
        "calculo": "Consignado",
        "competencia": date(int(ano), int(mes), 1),
        "vencimento_guia": datetime.strptime(vencimento.group(1), "%d/%m/%Y").date() if vencimento else None,
        "pagamentos": list(por_cpf.values()),
    }


# ---------------------------------------------------------------------------
# Extrato Mensal da Contabilidade Marka (PDF): faz o papel do Empregados + Relatório de Líquidos
# ---------------------------------------------------------------------------
# Como o texto sai do PDF (o próprio PDF desenha vários campos colados):
#   16 NOME DO COLABORADOR Empr.: 07/04/2025Adm:000.000.000-00Trabalhando CPF:Situação:
#   CeletistaVínculo: 220,00Horas Mês:43 Depto:CC:
#   Cargo: 56 PEDREIRO 2.801,98Salário:C.B.O: Filial: 1715210
#   ND: 0 Proventos: 5.809,16 Líquido:Descontos: 2.008,81 Informativa: 209,73 Informativa Dedutora: 0 3.800,35
_VALOR = r"\d{1,3}(?:\.\d{3})*,\d{2}"
_RE_MARKA_PESSOA = re.compile(r"^(?P<matricula>\d+) ?(?P<nome>.+?)\s*Empr\.:\s*\d{2}/\d{2}/\d{4}Adm:"
                              r"(?P<cpf>\d{3}\.\d{3}\.\d{3}-\d{2})(?P<situacao>.*?)\s*CPF:Situação:\s*$")
_RE_MARKA_VINCULO = re.compile(r"^(?P<vinculo>\S+?)Vínculo:")
_RE_MARKA_CARGO = re.compile(rf"^Cargo:\s*\d+\s+(?P<cargo>.+?)\s+{_VALOR}Salário:")
_RE_MARKA_LIQUIDO = re.compile(rf"^ND:.*Informativa Dedutora:\s*\S+\s+(?P<liquido>{_VALOR})\s*$")
# O "CC: 3 Depto: 4" só sai separado na extração por layout (na normal vira "43 Depto:CC:").
_RE_MARKA_CC = re.compile(r"CC:\s*(\d+)\s*Depto:\s*(\d+)")
# Código da empresa da Marka somado a esta base: não se confunde com os códigos da nossa contabilidade.
MARKA_BASE_EMPRESA = 90000


def ler_extrato_marka(caminho: str) -> Dict[str, Any]:
    """Extrato Mensal (folha ou adiantamento) da Contabilidade Marka. Devolve {empregados, liquidos} no mesmo
    formato do arquivo de Empregados + Relatório de Líquidos, para seguir o mesmo fluxo da importação.
    Centro de custo = "CC x · Depto y" (a obra é definida em Preenchimentos › Obra). Confere a soma dos líquidos
    com o "Líquido Geral" do PDF."""
    from pypdf import PdfReader

    try:
        paginas = PdfReader(caminho).pages
        texto = "\n".join(p.extract_text() or "" for p in paginas)
        layout = "\n".join(p.extract_text(extraction_mode="layout") or "" for p in paginas)
    except Exception as erro:  # PDF corrompido ou protegido
        raise ArquivoInvalido(f"Não foi possível ler o PDF do Extrato Mensal ({erro}).")
    return extrato_marka_do_texto(texto, layout)


def extrato_marka_do_texto(texto: str, layout: str) -> Dict[str, Any]:
    """Interpreta o texto do Extrato Mensal (extração normal + por layout) — ver ler_extrato_marka."""
    if "EXTRATO MENSAL" not in normalizar(texto):
        raise ArquivoInvalido("O PDF não é um Extrato Mensal da Contabilidade Marka.")

    pessoas: List[Dict[str, Any]] = []
    for linha in texto.splitlines():
        linha = linha.strip()
        m = _RE_MARKA_PESSOA.match(linha)
        if m:
            pessoas.append({"cpf": so_digitos(m["cpf"]), "nome": " ".join(m["nome"].split()),
                            "situacao": " ".join(m["situacao"].split()), "vinculo": "", "cargo": "", "liquido": None})
            continue
        if not pessoas:
            continue
        atual = pessoas[-1]
        if not atual["vinculo"] and (m := _RE_MARKA_VINCULO.match(linha)):
            atual["vinculo"] = m["vinculo"]
        elif not atual["cargo"] and (m := _RE_MARKA_CARGO.match(linha)):
            atual["cargo"] = " ".join(m["cargo"].split())
        elif atual["liquido"] is None and (m := _RE_MARKA_LIQUIDO.match(linha)):
            atual["liquido"] = _valor_br(m["liquido"])
    if not pessoas:
        raise ArquivoInvalido("Nenhum colaborador encontrado no PDF. Envie o Extrato Mensal da Contabilidade Marka.")
    incompletos = [p["nome"] for p in pessoas if p["liquido"] is None or not p["cargo"]]
    if incompletos:
        raise ArquivoInvalido(f"Não foi possível ler cargo ou líquido de {len(incompletos)} colaborador(es) "
                              f"({', '.join(incompletos[:3])}). O layout do PDF pode ter mudado.")
    soma = round(sum(p["liquido"] for p in pessoas), 2)
    total = re.search(rf"Líquido Geral:\s*({_VALOR})", texto)
    if total and abs(_valor_br(total.group(1)) - soma) > 0.005:
        raise ArquivoInvalido(f"A soma dos líquidos lida do PDF (R$ {soma:.2f}) não bate com o Líquido Geral "
                              f"(R$ {_valor_br(total.group(1)):.2f}). O layout do PDF pode ter mudado.")

    centros = _RE_MARKA_CC.findall(layout)
    if len(centros) != len(pessoas):  # sem como parear com segurança: um centro único para o arquivo
        centros = [("", "")] * len(pessoas)
    empresa = re.search(r"^\s*(\d+)\s*-\s*(.+?)\s*$", texto, re.MULTILINE)
    if not empresa:
        raise ArquivoInvalido("Empresa não encontrada no cabeçalho do Extrato Mensal.")
    cod_empresa, razao = MARKA_BASE_EMPRESA + int(empresa.group(1)), f"MARKA · {empresa.group(1)} - {empresa.group(2)}"
    calculo = re.search(r"Cálculo:\s*(.+?)\s*$", texto, re.MULTILINE)
    competencia = re.search(r"^\s*(\d{2})/(\d{4})\s*$", texto, re.MULTILINE)
    cnpj = re.search(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)

    empregados, pagamentos = [], []
    for p, (cc, depto) in zip(pessoas, centros):
        centro = f"CC {cc} · Depto {depto}" if cc else "Extrato Mensal"
        # O cargo do estagiário pode vir sem a palavra (ex.: "BOLSISTA"): o vínculo "Estagiário" garante a regra.
        cargo = p["cargo"] if "ESTAGI" not in normalizar(p["vinculo"]) or "ESTAGIARI" in normalizar(p["cargo"]) \
            else f"ESTAGIARIO - {p['cargo']}"
        empregados.append({"cpf": p["cpf"], "nome": p["nome"], "cod_empresa": cod_empresa, "razao_empresa": razao,
                           "centro_custo": centro, "cod_centro_custo": None, "cargo": cargo,
                           "situacao": p["situacao"], "banco": ""})
        pagamentos.append({"cpf": p["cpf"], "nome": p["nome"], "valor": round(p["liquido"], 2), "centro_custo": None})
    return {
        "empregados": empregados,
        "liquidos": {
            "empresa": razao,
            "cnpj": so_digitos(cnpj.group(0)) if cnpj else "",
            "calculo": calculo.group(1).strip() if calculo else "",
            "competencia": date(int(competencia.group(2)), int(competencia.group(1)), 1) if competencia else None,
            "pagamentos": pagamentos,
        },
    }


# ---------------------------------------------------------------------------
# Líquido da Folha da Contabilidade Miraus (PDF): faz o papel do Empregados + Relatório de Líquidos
# ---------------------------------------------------------------------------
# Uma linha por colaborador (a página é girada; o pypdf às vezes põe espaços no meio de palavras e números):
#   NOME DO COLABORADOR 14 19/03/2025 Encarregado de Obras II 3.453,96  000.000.000-00
# O PDF não traz competência nem cálculo: vêm do mês de referência e do tipo escolhidos na IMPORTAÇÃO.
# A pypdf 7 junta as palavras ("BRAZ3 13/01/2025Analista"): os espaços entre nome, código, data e função são opcionais.
_RE_MIRAUS_PESSOA = re.compile(r"^(?P<nome>\D+?)\s*(?P<codigo>\d+)\s*(?P<adm>\d{2}/\d{2}/\d{4})\s*(?P<resto>.+)$")
_RE_MIRAUS_FIM = re.compile(rf"(?P<valor>{_VALOR})(?:\d{{2}}/\d{{2}}/\d{{4}})?(?P<cpf>\d{{3}}\.\d{{3}}\.\d{{3}}-\d{{2}})$")
# Código reservado (fora da faixa da nossa contabilidade e da Marka): empresa 43 / obra P021C fixas no motor.
MIRAUS_COD_EMPRESA = 80043
# A partir deste código as empresas são de outra contabilidade (Miraus, Marka): fora das abas Empresa/Obra/Cargo.
BASE_CONTABILIDADE_EXTERNA = 80000


def chave_cargo_miraus(cargo: Any) -> str:
    """Cargo sem espaços: o mesmo cargo pode sair do PDF como "Servente" ou "Serv ente"."""
    return normalizar(cargo).replace(" ", "")


def ler_liquido_miraus(caminho: str) -> Dict[str, Any]:
    """Líquido da Folha (salário ou adiantamento) da Contabilidade Miraus. Devolve {empregados, liquidos} no
    formato do Empregados + Relatório de Líquidos. Confere quantidade e soma com o "Total Geral da Empresa"."""
    from pypdf import PdfReader

    try:
        texto = "\n".join(p.extract_text() or "" for p in PdfReader(caminho).pages)
    except Exception as erro:  # PDF corrompido ou protegido
        raise ArquivoInvalido(f"Não foi possível ler o PDF do Líquido da Folha ({erro}).")
    return liquido_miraus_do_texto(texto)


def liquido_miraus_do_texto(texto: str) -> Dict[str, Any]:
    """Interpreta o texto do Líquido da Folha da Miraus — ver ler_liquido_miraus."""
    if "TOTAL GERAL DA EMPRESA" not in normalizar(texto) or "NOME DO COLABORADOR" not in normalizar(texto):
        raise ArquivoInvalido("O PDF não é um Líquido da Folha da Contabilidade Miraus.")
    centro = re.search(r"Centro de custo:\s*(.+?)\s*$", texto, re.MULTILINE)
    centro = " ".join(centro.group(1).split()) if centro else "Líquido da Folha"
    pessoas, nao_lidas = [], []
    for linha in texto.splitlines():
        m = _RE_MIRAUS_PESSOA.match(linha.strip())
        if not m or normalizar(m["nome"]).startswith("PAGAMENTO EM"):
            continue
        resto = m["resto"].strip()
        compacto = resto.replace(" ", "")
        fim = _RE_MIRAUS_FIM.search(compacto)
        if not fim:
            nao_lidas.append(" ".join(m["nome"].split()))
            continue
        # A função é o começo do resto, sem os caracteres (não brancos) do valor/data/CPF do fim.
        sobra, i = len(fim.group(0)), len(resto)
        while sobra:
            i -= 1
            if not resto[i].isspace():
                sobra -= 1
        pessoas.append({"cpf": so_digitos(fim["cpf"]), "nome": " ".join(m["nome"].split()),
                        "cargo": " ".join(resto[:i].split()), "liquido": _valor_br(fim["valor"])})
    if nao_lidas:
        raise ArquivoInvalido(f"Não foi possível ler valor ou CPF de {len(nao_lidas)} colaborador(es) "
                              f"({', '.join(nao_lidas[:3])}). O layout do PDF pode ter mudado.")
    if not pessoas:
        raise ArquivoInvalido("Nenhum colaborador encontrado no PDF. Envie o Líquido da Folha da Contabilidade Miraus.")
    total = re.search(r"Total Geral da Empresa\s*=>\s*(\d+)\s+([\d.,\s]+?)\s*$", texto, re.MULTILINE)
    soma = round(sum(p["liquido"] for p in pessoas), 2)
    if total:
        qtd, valor = int(total.group(1)), _valor_br(total.group(2).replace(" ", ""))
        if qtd != len(pessoas) or abs(valor - soma) > 0.005:
            raise ArquivoInvalido(f"O PDF tem {qtd} colaborador(es) e R$ {valor:.2f} no Total Geral, mas foram lidos "
                                  f"{len(pessoas)} e R$ {soma:.2f}. O layout do PDF pode ter mudado.")
    pagamento = re.search(r"Pagamento em\s*(\d{2}/\d{2}/\d{4})", texto)
    razao = f"MIRAUS · {centro}"
    empregados = [{"cpf": p["cpf"], "nome": p["nome"], "cod_empresa": MIRAUS_COD_EMPRESA, "razao_empresa": razao,
                   "centro_custo": centro, "cod_centro_custo": None, "cargo": p["cargo"],
                   "situacao": "Trabalhando", "banco": ""} for p in pessoas]
    return {
        "empregados": empregados,
        "liquidos": {
            "empresa": razao, "cnpj": "", "calculo": "", "competencia": None,
            "data_pagamento": datetime.strptime(pagamento.group(1), "%d/%m/%Y").date() if pagamento else None,
            "pagamentos": [{"cpf": p["cpf"], "nome": p["nome"], "valor": round(p["liquido"], 2), "centro_custo": None}
                           for p in pessoas],
        },
    }


# ---------------------------------------------------------------------------
# Benefício admissional (planilha enviada pelos usuários)
# ---------------------------------------------------------------------------
def _valor_planilha(valor: Any) -> Optional[float]:
    """Valor numérico da célula ou texto no formato brasileiro ("R$ 1.234,56")."""
    if valor is None or valor == "":
        return None
    if isinstance(valor, (int, float)):
        return round(float(valor), 2)
    texto = re.sub(r"[R$\s]", "", str(valor))
    try:
        return round(float(texto.replace(".", "").replace(",", ".") if "," in texto else texto), 2)
    except ValueError:
        return None


def _aba_lancamento(caminho: str) -> Optional[str]:
    """Nome da aba "LANÇAMENTO" da planilha de benefício admissional (None = primeira aba)."""
    try:
        wb = openpyxl.load_workbook(caminho, read_only=True)
    except Exception:  # .xls ou arquivo que o openpyxl não abre: lê a primeira aba
        return None
    try:
        return next((n for n in wb.sheetnames if normalizar(n) == "LANCAMENTO"), None)
    finally:
        wb.close()


def ler_beneficios(caminho: str) -> List[Dict[str, Any]]:
    """Planilha de benefício admissional, aba LANÇAMENTO (modelo de 06/11/2026): Nome, CPF, Cargo, Obra, Empresa e
    Valor, com empresa e obra pelo NOME (como vêm do sistema de RH). Cada par empresa + obra da planilha é ligado
    à empresa/obra do UAU em Preenchimentos › Benefícios. Valor arredondado em centavos."""
    linhas = list(_linhas(caminho, _aba_lancamento(caminho)))
    try:
        i_cabecalho, mapa = _localizar_cabecalho(linhas, ["Nome", "CPF", "Cargo", "Obra", "Empresa", "Valor"])
    except ArquivoInvalido:
        return _ler_beneficios_codigos(linhas)  # layout anterior (empresa e obra com o código do UAU)
    c_nome, c_cpf, c_cargo, c_obra, c_emp, c_valor = (_coluna(mapa, c) for c in ("Nome", "CPF", "Cargo", "Obra", "Empresa", "Valor"))
    if _coluna(mapa, "Benefício", "Tipo do benefício", "Lançamento") is not None and \
            all(so_digitos(l[c_emp]) for l in linhas[i_cabecalho + 1:] if c_emp < len(l) and l[c_emp] not in (None, "")):
        return _ler_beneficios_codigos(linhas)  # layout anterior com Cargo no lugar de Função
    beneficios = []
    for n, linha in enumerate(linhas[i_cabecalho + 1:], start=i_cabecalho + 2):
        def celula(c):
            return linha[c] if c is not None and c < len(linha) else None
        if all(celula(c) in (None, "") for c in (c_cpf, c_valor, c_emp, c_obra)):
            continue  # linha em branco
        cpf = cpf_valido(celula(c_cpf))
        valor = _valor_planilha(celula(c_valor))
        empresa, obra = (" ".join(str(celula(c) or "").split()) for c in (c_emp, c_obra))
        if not cpf or len(so_digitos(celula(c_cpf))) > 11:
            raise ArquivoInvalido(f"Linha {n} da aba LANÇAMENTO: CPF inválido.")
        if valor is None:
            raise ArquivoInvalido(f"Linha {n} da aba LANÇAMENTO: valor inválido ({celula(c_valor)}).")
        if not empresa or not obra:
            raise ArquivoInvalido(f"Linha {n} da aba LANÇAMENTO: informe a empresa e a obra.")
        beneficios.append({"linha_arquivo": n, "cpf": cpf, "nome": " ".join(str(celula(c_nome) or "").split()),
                           "empresa_planilha": empresa, "obra_planilha": obra,
                           "funcao": " ".join(str(celula(c_cargo) or "").split()), "valor": valor, "beneficio": ""})
    if not beneficios:
        raise ArquivoInvalido("Nenhum lançamento encontrado na aba LANÇAMENTO da planilha de benefício admissional.")
    return beneficios


def chave_beneficio(texto: Any) -> str:
    """Chave de empresa/obra da planilha de benefícios (sem acento, caixa, espaços e pontuação)."""
    return re.sub(r"[^A-Z0-9]", "", normalizar(texto))


def _ler_beneficios_codigos(linhas: List[tuple]) -> List[Dict[str, Any]]:
    """Layout anterior: empresa e obra com o código do UAU, CPF, função, valor e o nome do benefício."""
    i_cabecalho, mapa = _localizar_cabecalho(linhas, [
        "Empresa", "Obra", "CPF", ("Função", "Cargo"), "Valor",
        ("Benefício", "Tipo do benefício", "Tipo de benefício", "Lançamento", "O que será o lançamento")])
    c_emp = _coluna(mapa, "Empresa")
    c_obra = _coluna(mapa, "Obra")
    c_cpf = _coluna(mapa, "CPF")
    c_funcao = _coluna(mapa, "Função", "Cargo")
    c_valor = _coluna(mapa, "Valor")
    c_beneficio = _coluna(mapa, "Benefício", "Tipo do benefício", "Tipo de benefício", "Lançamento", "O que será o lançamento")
    c_nome = _coluna(mapa, "Nome", "Colaborador", "Nome do colaborador")

    beneficios = []
    for n, linha in enumerate(linhas[i_cabecalho + 1:], start=i_cabecalho + 2):
        def celula(c):
            return linha[c] if c is not None and c < len(linha) else None
        if all(celula(c) in (None, "") for c in (c_emp, c_obra, c_cpf, c_valor, c_beneficio)):
            continue  # linha em branco
        cpf = cpf_valido(celula(c_cpf))
        valor = _valor_planilha(celula(c_valor))
        empresa = so_digitos(celula(c_emp))
        if not cpf or len(so_digitos(celula(c_cpf))) > 11:
            raise ArquivoInvalido(f"Linha {n} da planilha de benefícios: CPF inválido ({celula(c_cpf)}).")
        if valor is None:
            raise ArquivoInvalido(f"Linha {n} da planilha de benefícios: valor inválido ({celula(c_valor)}).")
        if not empresa or not str(celula(c_obra) or "").strip():
            raise ArquivoInvalido(f"Linha {n} da planilha de benefícios: informe empresa e obra do UAU.")
        beneficios.append({
            "linha_arquivo": n,
            "cpf": cpf,
            "nome": str(celula(c_nome) or "").strip(),
            "empresa": int(empresa),
            "obra": str(celula(c_obra)).strip().upper(),
            "funcao": str(celula(c_funcao) or "").strip(),
            "valor": valor,
            "beneficio": str(celula(c_beneficio) or "").strip(),
        })
    if not beneficios:
        raise ArquivoInvalido("Nenhum lançamento encontrado na planilha de benefício admissional.")
    return beneficios


# ---------------------------------------------------------------------------
# Planilha de DE/PARA (layout 'Estrutura do DE-PARA')
# ---------------------------------------------------------------------------
_RE_CARGO = re.compile(r"^\s*(\d+)\s*-\s*(.+?)\s*-\s*(\S+)\s*$")
_RE_EMPRESA_CARGO = re.compile(r"^\s*(\d+)\s*-\s*(.+?)\s*$")


def ler_depara_template(caminho: str) -> Dict[str, List[Dict[str, Any]]]:
    """Lê os blocos 'Cadastro de Obras' (B:H) e 'Cargos' (R:V) da planilha de DE/PARA."""
    linhas = list(_linhas(caminho))
    obras, cargos = [], []
    for linha in linhas[3:]:
        def c(i):
            return linha[i] if i < len(linha) else None
        # Bloco de obras: B=cód. empresa contab., E=desc. obra contab., F=empresa ERP, H=código da obra
        if c(1) not in (None, "") and c(7) not in (None, ""):
            obras.append({
                "cod_empresa_contabilidade": int(so_digitos(c(1))),
                "obra_contabilidade": str(c(4)).strip(),
                "empresa_erp": int(so_digitos(c(5))),
                "obra_erp": str(c(7)).strip(),
            })
        # Bloco de cargos: R='Empresa - Código do Cargo - Obra', T=descrição, V=vínculo PL
        if c(17) not in (None, "") and c(21) not in (None, ""):
            m = _RE_CARGO.match(str(c(17)))
            if not m:
                continue
            cargos.append({
                "empresa_erp": int(m.group(1)),
                "cargo_contabilidade": m.group(2).strip(),
                "obra_erp": m.group(3).strip(),
                "insumo": str(c(21)).strip(),
            })
    return {"obras": obras, "cargos": cargos}
