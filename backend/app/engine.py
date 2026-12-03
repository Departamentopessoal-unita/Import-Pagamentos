"""Motor de cruzamento: contabilidade x DE/PARA x UAU -> linhas da IMPORTAÇÃO.

Função pura (sem I/O): recebe dados já lidos e devolve as linhas e a lista de pendências.
Cada valor a pagar (maior que zero) do Relatório de Líquidos vira uma linha, preenchida com tudo
o que for possível. O que não pôde ser preenchido fica vazio, é listado em "_faltando" e gera
pendência; a planilha só pode ser extraída quando não houver pendência impeditiva.
"""
import calendar
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .config import (COLUNAS_IMPORTACAO, ESPECIE_DOC_PADRAO, ESTAGIARIO_PADRAO, FORMA_PAGAMENTO_BOLETO, GERAR_DOC_FISCAL,
                     MARKA, MIRAUS, OBRAS_ENCARGO_POR_COMPOSICAO, TIPO_PAGAMENTO_CODIGO_BARRAS, TIPOEMISSAO_DEBITO_CC)
from .parsers import MARKA_BASE_EMPRESA, MIRAUS_COD_EMPRESA, chave_beneficio, normalizar, so_digitos

ERRO = "erro"
AVISO = "aviso"

# Cargo de estagiário: qualquer palavra que comece com ESTAGIARI (sem acento, maiúscula), cobrindo
# ESTAGIARIO, ESTAGIARIA, ESTAGIARIO(A), "ESTAGIARIO (A) DE ENGENHARIA II", etc. "ESTAGIO" não conta.
_RE_ESTAGIARIO = re.compile(r"\bESTAGIARI")


def eh_estagiario(cargo: Any) -> bool:
    return bool(_RE_ESTAGIARIO.search(normalizar(cargo)))


ROTULOS_TIPO = {"salario": "Pagamento de Salários", "adiantamento": "Pagamento de Adiantamento",
                "decimo_terceiro": "Pagamento de 13º Salário", "consignado": "Consignado",
                "beneficio": "Benefício admissional"}


def tipo_do_calculo(calculo: Any) -> Optional[str]:
    """Tipo informado no cabeçalho do arquivo: consignado (PDF), adiantamento, 13º salário ou salário (folha)."""
    texto = normalizar(calculo)
    if not texto:
        return None
    if "CONSIGNADO" in texto:
        return "consignado"
    if "ADIANT" in texto:
        return "adiantamento"
    if "13" in texto or "DECIMO" in texto:
        return "decimo_terceiro"
    return "salario"

# Colunas que dependem de cada etapa (usadas para marcar o que falta em cada linha).
COLUNAS_PESSOA = ["CODIGOFORNECEDOR", "NOMINALCHEQUE"]
COLUNAS_PLANEJAMENTO = ["ITEMPL", "SERVICO", "PRODUTO", "CONTRATO"]
COLUNAS_PREENCHIMENTO = {
    "vencimento": ["VENCIMENTO"],
    "mes_referencia": ["DTDOCFISCAL"],
    "mes_planejamento": ["MESPL"],
    "tipo_codigo": ["ITEMPROCESSO"],
    "observacao": ["OBSERVPAGAMENTO", "COMENTARIOPUBLICO"],
}


def _pendencia(nivel: str, codigo: str, mensagem: str, cpf: Optional[str] = None,
               nome: Optional[str] = None) -> Dict[str, Any]:
    return {"nivel": nivel, "codigo": codigo, "mensagem": mensagem, "cpf": cpf, "nome": nome}


def forma_pagamento_boleto(codigo_barras: Optional[str]) -> int:
    """FormaPagamento do UAU para guia paga por código de barras, pelo próprio código: boleto do Itaú (341) = 30,
    guia de arrecadação (começa com 8) = 13, boleto de outro banco = 31."""
    codigo = "".join(c for c in str(codigo_barras or "") if c.isdigit())
    if codigo.startswith("8"):
        return FORMA_PAGAMENTO_BOLETO["arrecadacao"]
    return FORMA_PAGAMENTO_BOLETO["itau" if codigo.startswith("341") else "outro"]


def vencimento_do_boleto(codigo_barras: Any) -> Optional[date]:
    """Data de vencimento embutida no código de barras de um boleto bancário (fator de vencimento: 1000 =
    22/02/2025, depois da virada do fator). Guia de arrecadação (começa com 8) ou código sem fator: None."""
    d = "".join(c for c in str(codigo_barras or "") if c.isdigit())
    if not d or d[0] == "8":
        return None
    fator = d[33:37] if len(d) == 47 else d[5:9] if len(d) == 44 else ""
    if not fator.isdigit() or int(fator) < 1000:
        return None
    return date(2025, 2, 22) + timedelta(days=int(fator) - 1000)


def tipo_emissao(banco_do_colaborador: Any) -> str:
    """TIPOEMISSAO do pagamento ao colaborador: Itaú = Débito C/C; demais (ou banco desconhecido) = Débito Eletrônico."""
    eh_itau = TIPOEMISSAO_DEBITO_CC["banco"] in normalizar(banco_do_colaborador)
    return TIPOEMISSAO_DEBITO_CC["itau"] if eh_itau else TIPOEMISSAO_DEBITO_CC["demais"]


def aplicar_conta_da_empresa(resultado: Dict[str, Any], contas: Dict[str, Dict[str, str]]) -> Dict[str, Any]:
    """BANCO e CONTA de cada linha pela empresa UAU (Parâmetros › Banco e conta por empresa). Empresa sem banco ou
    conta: um aviso por empresa, sem travar (a linha continua 100% OK)."""
    sem_conta: Dict[Any, int] = {}
    for linha in resultado["linhas"]:
        empresa = linha.get("EMPRESA")
        if empresa is None:
            continue
        conta = contas.get(str(empresa)) or {}
        linha["BANCO"] = conta.get("banco") or None
        linha["CONTA"] = conta.get("conta") or None
        if not (linha["BANCO"] and linha["CONTA"]):
            sem_conta[empresa] = sem_conta.get(empresa, 0) + 1
    for empresa, qtd in sorted(sem_conta.items(), key=lambda e: str(e[0])):
        resultado["pendencias"].append(_pendencia(
            AVISO, "BANCO_CONTA_EMPRESA",
            f"Empresa {empresa} sem banco e conta em Parâmetros › Banco e conta por empresa: {qtd} linha(s) ficam "
            "com BANCO e CONTA em branco. Preencha para levar a conta pagadora (não impede a extração nem o envio)."))
    if sem_conta and "avisos" in resultado.get("resumo", {}):
        resultado["resumo"]["avisos"] += len(sem_conta)
    return resultado


def _ultimo_dia_do_mes(ano_mes: str) -> date:
    ano, mes = (int(p) for p in ano_mes.split("-"))
    return date(ano, mes, calendar.monthrange(ano, mes)[1])


def _validar_preenchimentos(parametros: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Preenchimentos básicos obrigatórios (seção 10 do documento)."""
    faltas = [
        ("vencimento", "Informe a data de vencimento."),
        ("mes_referencia", "Informe o mês de referência do lançamento."),
        ("mes_planejamento", "Informe o mês de referência do planejamento (MESPL)."),
        ("tipo_codigo", "Informe na IMPORTAÇÃO o que está sendo importado (Salários, Adiantamento, 13º ou Consignado)."),
        ("observacao", "Informe a observação do pagamento."),
    ]
    pendencias = [_pendencia(ERRO, f"PREENCHIMENTO_{campo.upper()}", msg)
                  for campo, msg in faltas if not parametros.get(campo)]
    if _vencimento_passado(parametros):
        pendencias.append(_pendencia(
            ERRO, "VENCIMENTO_PASSADO",
            f"O vencimento {parametros['vencimento'].strftime('%d/%m/%Y')} já passou: não se lança pagamento vencido. "
            "Informe hoje ou uma data futura no topo da IMPORTAÇÃO e clique em Gravar dados."))
    return pendencias


def _vencimento_passado(parametros: Dict[str, Any]) -> bool:
    """Vencimento anterior a hoje (parametros["hoje"] fixa o dia nos testes)."""
    vencimento = parametros.get("vencimento")
    return bool(vencimento) and vencimento < (parametros.get("hoje") or date.today())


def _faltando_preenchimentos(parametros: Dict[str, Any], ignorar: tuple = ()) -> List[str]:
    """Colunas que ficam incompletas por falta de preenchimento básico (vencimento passado conta como falta)."""
    faltando = [col for campo, cols in COLUNAS_PREENCHIMENTO.items()
                if campo not in ignorar and not parametros.get(campo) for col in cols]
    if "vencimento" not in ignorar and _vencimento_passado(parametros):
        faltando += COLUNAS_PREENCHIMENTO["vencimento"]
    return faltando


def processar(origem: Dict[str, Any], cadastros: Dict[str, Any], depara: Dict[str, Dict],
              parametros: Dict[str, Any]) -> Dict[str, Any]:
    """Cruza a contabilidade com o DE/PARA e os dados da UAU.

    origem:     {"empregados": [...], "liquidos": {"pagamentos": [...], ...}}
    cadastros:  {"pessoas": {cpf: [{"codigo", "nome"}]} ou None se a UAU não respondeu,
                 "obras": {(empresa, obra): descrição}, "classificacoes": {cpf: {...}}}
    depara:     {"empresas": {cod_emp: empresa_erp},
                 "obras": {(cod_emp, chave_centro): (empresa_erp, obra_erp)},
                 "cargos": {(empresa_erp, chave_cargo, obra_erp): {"insumo": ..., "item": ...}}}
    parametros: preenchimentos básicos.
    """
    pendencias = _validar_preenchimentos(parametros)
    faltando_geral = _faltando_preenchimentos(parametros)

    empregados = {e["cpf"]: e for e in origem["empregados"]}
    pagamentos = origem["liquidos"]["pagamentos"]
    pessoas = cadastros.get("pessoas")
    descricoes_obra = cadastros.get("obras") or {}
    classificacoes = cadastros.get("classificacoes") or {}
    # Fornecedor fixo (ex.: consignado é pago à Caixa): não depende do cadastro do colaborador na UAU.
    fornecedor_fixo = parametros.get("fornecedor_fixo")
    if pessoas is None and not fornecedor_fixo:
        pendencias.append(_pendencia(
            ERRO, "UAU_PESSOAS_INDISPONIVEL",
            "Não foi possível consultar os colaboradores na UAU: CODIGOFORNECEDOR e NOMINALCHEQUE ficaram vazios. "
            "Confira a conexão na aba Informações ERP e abra a IMPORTAÇÃO novamente."))

    estagiario = {**ESTAGIARIO_PADRAO, **(parametros.get("estagiario") or {})}
    # ITEMPROCESSO próprio de alguns colaboradores (ex.: pró-labore), no lugar do código do tipo (Parâmetros).
    itemprocesso_por_cpf = {so_digitos(c).zfill(11): v for c, v in (parametros.get("itemprocesso_por_cpf") or {}).items() if v}
    # Tipo escolhido pelo usuário x cálculo informado no cabeçalho do Relatório de Líquidos.
    tipo_importacao = parametros.get("tipo_importacao")  # None enquanto o usuário não escolhe na IMPORTAÇÃO
    tipo_arquivo = tipo_do_calculo(origem["liquidos"].get("calculo"))
    if tipo_importacao and tipo_arquivo and tipo_arquivo != tipo_importacao:
        pendencias.append(_pendencia(
            ERRO, "TIPO_DIVERGENTE_ARQUIVO",
            f"O arquivo foi importado como {ROTULOS_TIPO.get(tipo_importacao, tipo_importacao)}, "
            f"mas o Relatório de Líquidos informa o cálculo '{origem['liquidos'].get('calculo')}'. "
            "Confira o que está sendo importado no topo da IMPORTAÇÃO."))
    vencimento = parametros.get("vencimento")
    mes_referencia = parametros.get("mes_referencia")
    data_doc_fiscal = _ultimo_dia_do_mes(mes_referencia) if mes_referencia else None
    observacao = parametros.get("observacao") or ""

    linhas: List[Dict[str, Any]] = []
    cpfs_vistos = set()

    for pagamento in pagamentos:
        cpf = pagamento["cpf"]
        nome = pagamento["nome"]
        valor = pagamento["valor"]

        if valor <= 0:
            pendencias.append(_pendencia(AVISO, "VALOR_ZERO",
                                         "Valor zero ou negativo: não entra na importação (zeros não são aceitos).",
                                         cpf, nome))
            continue
        if cpf in cpfs_vistos:
            pendencias.append(_pendencia(ERRO, "LIQUIDO_DUPLICADO",
                                         "CPF aparece mais de uma vez no Relatório de Líquidos.", cpf, nome))
        cpfs_vistos.add(cpf)

        linha: Dict[str, Any] = {coluna: None for coluna in COLUNAS_IMPORTACAO}
        linha.update({
            "VENCIMENTO": vencimento,
            "ITEMPROCESSO": itemprocesso_por_cpf.get(cpf) or parametros.get("tipo_codigo"),
            "VALOR": valor,
            "MESPL": parametros.get("mes_planejamento"),
            "OBSERVPAGAMENTO": observacao or None,
            "GERARDOCFISCAL": GERAR_DOC_FISCAL,
            "ESPECIEDOC": ESPECIE_DOC_PADRAO,
            "DTDOCFISCAL": data_doc_fiscal,
        })
        faltando = list(faltando_geral)
        if cpf in itemprocesso_por_cpf:
            faltando = [c for c in faltando if c != "ITEMPROCESSO"]
            linha["_tipo"] = "ITEMPROCESSO próprio do colaborador"

        # Fornecedor: código e nome do colaborador na UAU, pelo CPF (ou o fornecedor fixo do tipo).
        if fornecedor_fixo:
            linha["CODIGOFORNECEDOR"] = fornecedor_fixo["codigo"]
            linha["NOMINALCHEQUE"] = fornecedor_fixo["nome"]
        else:
            _fornecedor_pela_pessoa(linha, pessoas, cpf, nome, pendencias, faltando)

        # Empresa, obra, vínculo e item: arquivo de Empregados + DE/PARA + classificação do colaborador.
        emp = empregados.get(cpf)
        empresa_erp = obra_erp = insumo = None
        avulso = (depara.get("avulsos") or {}).get(cpf) if emp is None else None
        # Obra alterada manualmente na aba Colaboradores (nossa contabilidade e Miraus; a Marka já escolhe lá).
        manual = ((depara.get("obras_manuais") or {}).get(f"{cpf}|{emp.get('cod_empresa')}")
                  if emp is not None and (emp.get("cod_empresa") or 0) < MARKA_BASE_EMPRESA else None)
        if avulso:
            # Fora do Empregados: empresa, obra e vínculo definidos uma única vez na aba Colaboradores.
            empresa_erp = avulso.get("empresa_erp")
            obra_erp = avulso.get("obra_erp") if empresa_erp is not None else None
            insumo = avulso.get("insumo") if obra_erp else None
            if empresa_erp is None or not obra_erp or not insumo:
                falta = "empresa" if empresa_erp is None else "obra" if not obra_erp else "vínculo de planejamento"
                pendencias.append(_pendencia(ERRO, "AVULSO_INCOMPLETO",
                                             f"Colaborador fora do arquivo de Empregados sem {falta}: defina em "
                                             "Preenchimentos › Colaboradores.", cpf, nome))
        elif emp is None:
            pendencias.append(_pendencia(ERRO, "SEM_CONTABIL",
                                         "Colaborador sem cadastro no sistema (não veio em nenhum arquivo de Empregados). "
                                         "Envie o Empregados atualizado ou defina empresa, obra e vínculo em "
                                         "Preenchimentos › Colaboradores (uma única vez).", cpf, nome))
        elif manual:
            empresa_erp, obra_erp = manual["empresa_erp"], manual["obra_erp"]
            destino_cargo = depara["cargos"].get((empresa_erp, normalizar(emp["cargo"]), obra_erp))
            insumo = manual.get("insumo") or (destino_cargo or {}).get("insumo")
            pendencias.append(_pendencia(
                AVISO, "OBRA_MANUAL",
                f"Empresa/obra alterada manualmente para {empresa_erp} / {obra_erp} na aba Colaboradores "
                f"(contabilidade: {manual.get('empresa_contabilidade') or '—'} / "
                f"{manual.get('obra_contabilidade') or 'sem obra'}).", cpf, nome))
            if not insumo:
                pendencias.append(_pendencia(
                    ERRO, "VINCULO_COLABORADOR",
                    f"Obra alterada manualmente para {obra_erp} sem vínculo de planejamento: escolha o vínculo em "
                    "Preenchimentos › Colaboradores.", cpf, nome))
        elif emp.get("cod_empresa") == MIRAUS_COD_EMPRESA:
            # Contabilidade Miraus: empresa e obra UAU fixas; vínculo pela função (Preenchimentos › Cargo).
            empresa_erp, obra_erp = MIRAUS["empresa_erp"], MIRAUS["obra_erp"]
            destino_cargo = depara["cargos"].get((empresa_erp, normalizar(emp["cargo"]), obra_erp))
            if destino_cargo:
                insumo = destino_cargo["insumo"]
            else:
                pendencias.append(_pendencia(
                    ERRO, "DEPARA_CARGO",
                    f"Função '{emp['cargo']}' (Contabilidade Miraus) sem vínculo de planejamento para a empresa "
                    f"{empresa_erp} na obra {obra_erp}.", cpf, nome))
        elif (emp.get("cod_empresa") or 0) >= MARKA_BASE_EMPRESA:
            # Contabilidade Marka: empresa UAU fixa; obra e vínculo definidos por colaborador (aba Colaboradores).
            empresa_erp = MARKA["empresa_erp"]
            destino = (depara.get("colaboradores") or {}).get(cpf) or {}
            obra_erp = destino.get("obra_erp")
            insumo = destino.get("insumo") if obra_erp else None
            if not obra_erp:
                pendencias.append(_pendencia(ERRO, "OBRA_COLABORADOR",
                                             "Colaborador da Contabilidade Marka sem obra: defina em Preenchimentos › "
                                             "Colaboradores.", cpf, nome))
            elif not insumo:
                pendencias.append(_pendencia(ERRO, "VINCULO_COLABORADOR",
                                             f"Colaborador da Contabilidade Marka sem vínculo de planejamento na obra "
                                             f"{obra_erp}: defina em Preenchimentos › Colaboradores.", cpf, nome))
        else:
            destino_obra = depara["obras"].get((emp["cod_empresa"], normalizar(emp["centro_custo"])))
            if destino_obra:
                empresa_erp, obra_erp = destino_obra
            else:
                empresa_erp = depara.get("empresas", {}).get(emp["cod_empresa"])
                if empresa_erp is None:
                    pendencias.append(_pendencia(
                        ERRO, "DEPARA_EMPRESA",
                        f"Empresa {emp['cod_empresa']} da contabilidade sem empresa UAU no DE/PARA.", cpf, nome))
                pendencias.append(_pendencia(
                    ERRO, "DEPARA_OBRA",
                    f"Empresa {emp['cod_empresa']} / centro de custo '{emp['centro_custo']}' sem DE/PARA de obra.",
                    cpf, nome))
            if empresa_erp is not None and obra_erp:
                destino_cargo = depara["cargos"].get((empresa_erp, normalizar(emp["cargo"]), obra_erp))
                if destino_cargo:
                    insumo = destino_cargo["insumo"]
                else:
                    pendencias.append(_pendencia(
                        ERRO, "DEPARA_CARGO",
                        f"Cargo '{emp['cargo']}' sem vínculo de planejamento para a empresa {empresa_erp} "
                        f"na obra {obra_erp}.", cpf, nome))

            codigo_cc_liquido = so_digitos((pagamento.get("centro_custo") or "").split("-")[0])
            if codigo_cc_liquido and emp.get("cod_centro_custo") and codigo_cc_liquido != emp["cod_centro_custo"]:
                pendencias.append(_pendencia(
                    AVISO, "CENTRO_CUSTO_DIVERGENTE",
                    f"Centro de custo no Relatório de Líquidos ('{pagamento['centro_custo']}') difere do arquivo "
                    f"de Empregados ('{emp['centro_custo']}'). Foi usado o de Empregados.", cpf, nome))

        linha["EMPRESA"] = empresa_erp
        linha["OBRA"] = obra_erp
        linha["INSUMO"] = insumo
        if empresa_erp is None:
            faltando.append("EMPRESA")
        if not obra_erp:
            faltando.append("OBRA")
        if not insumo:
            faltando.append("INSUMO")

        # Item, serviço, produto e contrato: classificação do colaborador no planejamento da UAU
        # (aba Tabelas › Colaboradores). Só vale se empresa, obra e vínculo continuam os mesmos.
        classif = classificacoes.get(cpf)
        if insumo and classif and (classif["empresa_erp"], classif["obra_erp"], classif["insumo"]) == (empresa_erp, obra_erp, insumo):
            linha.update({"ITEMPL": classif["item"], "SERVICO": classif["servico"],
                          "PRODUTO": classif["produto"], "CONTRATO": classif["contrato"]})
        else:
            faltando += COLUNAS_PLANEJAMENTO
            if insumo:
                pendencias.append(_pendencia(
                    ERRO, "ITEM_NAO_DEFINIDO",
                    f"Colaborador sem item de planejamento para o vínculo {insumo} na obra {obra_erp}. "
                    "Classifique em Tabelas › Colaboradores.", cpf, nome))

        descricao_obra = None
        if obra_erp:
            descricao_obra = descricoes_obra.get((empresa_erp, obra_erp))
            if not descricao_obra and classif and classif.get("obra_erp") == obra_erp:
                descricao_obra = classif.get("descricao_obra")
        linha["COMENTARIOPUBLICO"] = " - ".join(p for p in (observacao, descricao_obra) if p) or None
        linha["_descricao_obra"] = descricao_obra

        linha["_cpf"] = cpf
        linha["_nome"] = nome
        linha["_cargo"] = emp.get("cargo") if emp else None
        # Conta no Itaú (coluna "Nome Banco" do Empregados): Débito C/C; os demais colaboradores, Débito Eletrônico.
        if tipo_importacao in TIPOEMISSAO_DEBITO_CC["tipos"]:
            linha["TIPOEMISSAO"] = tipo_emissao((emp or {}).get("banco"))
        linha["_faltando"] = sorted(set(faltando), key=COLUNAS_IMPORTACAO.index)

        # A quebra bolsa + VT vale só para o pagamento de salários; no adiantamento o estagiário segue normal.
        # (Colaborador com ITEMPROCESSO próprio também não é quebrado.)
        if (emp is None or tipo_importacao != "salario" or cpf in itemprocesso_por_cpf
                or not eh_estagiario(emp.get("cargo"))):
            linhas.append(linha)
            continue

        # Estagiário: o líquido vira duas linhas — bolsa (líquido - VT) e vale-transporte (VT),
        # cada uma com o seu ITEMPROCESSO (valor do VT e códigos definidos em Configurações).
        vt = round(float(estagiario["valor_vt"]), 2)
        sem_tipo = [c for c in linha["_faltando"] if c != "ITEMPROCESSO"]
        bolsa = {**linha, "ITEMPROCESSO": estagiario["codigo_bolsa"], "_faltando": sem_tipo, "_tipo": "Estagiário · bolsa auxílio",
                 "_estagiario": True}
        if valor <= vt:
            pendencias.append(_pendencia(
                ERRO, "ESTAGIARIO_VALOR_MENOR_QUE_VT",
                f"Estagiário com líquido de R$ {valor:.2f}, menor ou igual ao VT de R$ {vt:.2f}: "
                "não dá para separar bolsa e vale-transporte. Confira o valor ou o VT em Configurações.", cpf, nome))
            linhas.append(bolsa)
            continue
        bolsa["VALOR"] = round(valor - vt, 2)
        linhas.append(bolsa)
        linhas.append({**linha, "VALOR": vt, "ITEMPROCESSO": estagiario["codigo_vt"], "_faltando": list(sem_tipo),
                       "_tipo": "Estagiário · vale-transporte", "_estagiario": True})

    # Colaboradores ativos do arquivo de Empregados sem valor no líquido (informativo, agregado).
    sem_liquido = [e for cpf, e in empregados.items()
                   if cpf not in cpfs_vistos and e.get("situacao") == "Trabalhando"]
    # No consignado só uma parte dos colaboradores aparece; só com o Líquido o cadastro é de todas as empresas.
    if sem_liquido and tipo_importacao != "consignado" and not origem.get("empregados_do_cadastro"):
        pendencias.append(_pendencia(
            AVISO, "SEM_LIQUIDO",
            f"{len(sem_liquido)} colaborador(es) ativo(s) no Empregados não aparecem no Relatório de Líquidos. "
            "Confira se pertencem a este relatório."))

    # Linha 100% OK: todas as colunas preenchidas e nenhuma pendência impeditiva do colaborador
    # (ex.: CPF repetido ou estagiário com líquido menor que o VT ficam fora, mesmo completos).
    cpfs_com_erro = {p["cpf"] for p in pendencias if p["nivel"] == ERRO and p["cpf"]}
    for numero, linha in enumerate(linhas, start=1):
        linha["NUMERO"] = numero
        linha["_ok"] = not linha["_faltando"] and linha["_cpf"] not in cpfs_com_erro

    total_liquidos = round(sum(p["valor"] for p in pagamentos), 2)
    total_importado = round(sum(l["VALOR"] for l in linhas), 2)
    qtd_erros = sum(1 for p in pendencias if p["nivel"] == ERRO)
    completas = sum(1 for l in linhas if l["_ok"])
    return {
        "linhas": linhas,
        "pendencias": pendencias,
        "resumo": {
            "linhas": len(linhas),
            "completas": completas,
            "incompletas": len(linhas) - completas,
            "valor_importado": total_importado,
            "total_liquidos": total_liquidos,
            "diferenca": round(total_liquidos - total_importado, 2),
            "erros": qtd_erros,
            "avisos": len(pendencias) - qtd_erros,
            "pode_gerar": qtd_erros == 0 and len(linhas) > 0 and completas == len(linhas),
        },
    }


# ---------------------------------------------------------------------------
# Benefício admissional
# ---------------------------------------------------------------------------
def _fornecedor_pela_pessoa(linha: Dict[str, Any], pessoas: Optional[Dict[str, Any]], cpf: str, nome: str,
                            pendencias: List[Dict[str, Any]], faltando: List[str]) -> str:
    """CODIGOFORNECEDOR e NOMINALCHEQUE pela pessoa do CPF na UAU. Devolve o nome para exibição."""
    if pessoas is None:
        faltando += COLUNAS_PESSOA
        return nome
    cadastros_cpf = pessoas.get(cpf) or []
    codigos = sorted({p["codigo"] for p in cadastros_cpf})
    if not codigos:
        faltando += COLUNAS_PESSOA
        pendencias.append(_pendencia(ERRO, "SEM_CADASTRO_ERP", "CPF sem cadastro de pessoa na UAU.", cpf, nome))
        return nome
    if len(codigos) > 1:
        faltando += COLUNAS_PESSOA
        pendencias.append(_pendencia(
            ERRO, "CPF_CONFLITO_ERP", f"CPF com mais de um código na UAU ({', '.join(str(c) for c in codigos)}). "
            "Corrija o cadastro no UAU antes de importar.", cpf, nome))
        return nome
    linha["CODIGOFORNECEDOR"] = codigos[0]
    linha["NOMINALCHEQUE"] = cadastros_cpf[0]["nome"]
    return cadastros_cpf[0]["nome"] or nome


def processar_beneficios(origem: Dict[str, Any], cadastros: Dict[str, Any], depara: Dict[str, Dict],
                         parametros: Dict[str, Any]) -> Dict[str, Any]:
    """Benefício admissional: cada linha da planilha vira uma linha da IMPORTAÇÃO para o colaborador
    (fornecedor = pessoa do CPF na UAU).

    origem:     {"beneficios": [{cpf, nome, empresa, obra, funcao, valor, beneficio}], "empregados": [...]}
                (empregados: último arquivo enviado, só para o banco do colaborador)
    cadastros:  {"pessoas": {cpf: [...]} | None, "obras": {(empresa, obra): descrição} | None (UAU sem resposta),
                 "vinculos_beneficio": {(empresa, obra): {insumo, produto, contrato, item, servico} |
                                        {"motivo": "..."} (sem vínculo definido)}}
    depara:     "beneficio_destinos": {(chave empresa, chave obra) da planilha: {empresa_erp, obra_erp}}
    parametros: preenchimentos; tipo_codigo = ITEMPROCESSO do benefício admissional (sempre IS01715).

    Planilha atual (aba LANÇAMENTO): empresa e obra pelo nome, ligadas à empresa/obra do UAU em
    Preenchimentos › Benefícios. Layout anterior: empresa e obra já com o código do UAU. Em todos os casos o
    vínculo é o de benefícios do planejamento da obra (escolhido sozinho quando é um só; senão, pelo usuário).
    """
    pendencias = _validar_preenchimentos(parametros)
    faltando_geral = _faltando_preenchimentos(parametros)
    pessoas = cadastros.get("pessoas")
    obras_uau = cadastros.get("obras")
    vinculos = cadastros.get("vinculos_beneficio") or {}
    destinos = (depara or {}).get("beneficio_destinos") or {}
    obras_sem_vinculo = set()
    bancos = {e["cpf"]: e.get("banco") for e in origem.get("empregados") or []}
    if pessoas is None:
        pendencias.append(_pendencia(
            ERRO, "UAU_PESSOAS_INDISPONIVEL",
            "Não foi possível consultar os colaboradores na UAU: CODIGOFORNECEDOR e NOMINALCHEQUE ficaram vazios. "
            "Abra a IMPORTAÇÃO novamente em alguns minutos."))
    # Código exato da obra no UAU (a planilha pode vir em minúsculas).
    obras_por_codigo = {(e, o.upper()): o for e, o in obras_uau} if obras_uau is not None else None

    mes_referencia = parametros.get("mes_referencia")
    data_doc_fiscal = _ultimo_dia_do_mes(mes_referencia) if mes_referencia else None
    observacao = parametros.get("observacao") or ""
    linhas: List[Dict[str, Any]] = []
    vistos = set()

    for b in origem["beneficios"]:
        cpf, valor = b["cpf"], b["valor"]
        nome = b.get("nome") or cpf
        if valor <= 0:
            pendencias.append(_pendencia(AVISO, "VALOR_ZERO",
                                         f"Linha {b.get('linha_arquivo')} da planilha com valor zero ou negativo: não entra "
                                         "na importação (zeros não são aceitos).", cpf, nome))
            continue
        if (cpf, normalizar(b["beneficio"])) in vistos:
            pendencias.append(_pendencia(AVISO, "BENEFICIO_REPETIDO",
                                         "O mesmo CPF aparece mais de uma vez na planilha. Confira se não está em "
                                         "duplicidade.", cpf, nome))
        vistos.add((cpf, normalizar(b["beneficio"])))

        linha: Dict[str, Any] = {coluna: None for coluna in COLUNAS_IMPORTACAO}
        linha.update({
            "VENCIMENTO": parametros.get("vencimento"),
            "VALOR": valor,
            "MESPL": parametros.get("mes_planejamento"),
            "OBSERVPAGAMENTO": observacao or None,
            "GERARDOCFISCAL": GERAR_DOC_FISCAL,
            "ESPECIEDOC": ESPECIE_DOC_PADRAO,
            "DTDOCFISCAL": data_doc_fiscal,
        })
        faltando = list(faltando_geral)
        linha["ITEMPROCESSO"] = parametros.get("tipo_codigo")

        nome = _fornecedor_pela_pessoa(linha, pessoas, cpf, nome, pendencias, faltando)

        if "empresa_planilha" in b:
            # Aba LANÇAMENTO: empresa e obra pelo nome, ligadas ao UAU em Preenchimentos › Benefícios.
            destino = destinos.get((chave_beneficio(b["empresa_planilha"]), chave_beneficio(b["obra_planilha"]))) or {}
            empresa, obra = destino.get("empresa_erp"), destino.get("obra_erp") or None
            if empresa is None or not obra:
                obra = None
                pendencias.append(_pendencia(
                    ERRO, "BENEFICIO_DESTINO",
                    f"Empresa '{b['empresa_planilha']}' / obra '{b['obra_planilha']}' da planilha sem empresa e obra do "
                    "UAU: defina em Preenchimentos › Benefícios (uma única vez).", cpf, nome))
        else:
            # Layout anterior: empresa e obra do UAU na planilha; a obra precisa estar ativa na empresa.
            empresa, obra = b["empresa"], b["obra"]
            if obras_por_codigo is not None:
                obra = obras_por_codigo.get((empresa, obra.upper()))
                if obra is None:
                    pendencias.append(_pendencia(
                        ERRO, "OBRA_UAU_INVALIDA",
                        f"Obra {b['obra']} não está entre as obras ativas da empresa {empresa} no UAU.", cpf, nome))
        linha["EMPRESA"] = empresa
        linha["OBRA"] = obra
        if empresa is None:
            faltando.append("EMPRESA")
        if not obra:
            faltando.append("OBRA")

        # Vínculo de benefícios do planejamento da obra (insumo do planejamento + item/serviço).
        vinculo = vinculos.get((empresa, obra)) if obra else None
        if vinculo and vinculo.get("insumo"):
            linha.update({"INSUMO": vinculo["insumo"], "ITEMPL": vinculo["item"], "SERVICO": vinculo.get("servico"),
                          "PRODUTO": vinculo["produto"], "CONTRATO": vinculo["contrato"]})
        else:
            faltando += ["INSUMO", *COLUNAS_PLANEJAMENTO]
            if obra and (empresa, obra) not in obras_sem_vinculo:
                obras_sem_vinculo.add((empresa, obra))
                pendencias.append(_pendencia(
                    ERRO, "BENEFICIO_VINCULO",
                    (vinculo or {}).get("motivo") or f"Obra {obra} (empresa {empresa}) sem vínculo de benefícios definido: "
                    "escolha em Preenchimentos › Benefícios."))

        descricao_obra = (obras_uau or {}).get((empresa, obra)) if obra else None
        linha["COMENTARIOPUBLICO"] = " - ".join(p for p in (observacao, descricao_obra) if p) or None
        linha["_descricao_obra"] = descricao_obra
        # Conta no Itaú (banco do último arquivo de Empregados, quando o colaborador já estiver nele).
        if "beneficio" in TIPOEMISSAO_DEBITO_CC["tipos"]:
            linha["TIPOEMISSAO"] = tipo_emissao(bancos.get(cpf))
        linha.update({"_cpf": cpf, "_nome": nome, "_cargo": b.get("funcao") or None,
                      "_tipo": b["beneficio"] or "Benefício admissional",
                      "_faltando": sorted(set(faltando), key=COLUNAS_IMPORTACAO.index)})
        linhas.append(linha)

    # Aqui as pendências valem para a linha (o mesmo CPF pode ter um benefício certo e outro sem código).
    for numero, linha in enumerate(linhas, start=1):
        linha["NUMERO"] = numero
        linha["_ok"] = not linha["_faltando"]

    total_planilha = round(sum(b["valor"] for b in origem["beneficios"]), 2)
    total_importado = round(sum(l["VALOR"] for l in linhas), 2)
    qtd_erros = sum(1 for p in pendencias if p["nivel"] == ERRO)
    completas = sum(1 for l in linhas if l["_ok"])
    return {
        "linhas": linhas,
        "pendencias": pendencias,
        "resumo": {
            "linhas": len(linhas),
            "completas": completas,
            "incompletas": len(linhas) - completas,
            "valor_importado": total_importado,
            "total_liquidos": total_planilha,
            "diferenca": round(total_planilha - total_importado, 2),
            "erros": qtd_erros,
            "avisos": len(pendencias) - qtd_erros,
            "pode_gerar": qtd_erros == 0 and len(linhas) > 0 and completas == len(linhas),
        },
    }


# ---------------------------------------------------------------------------
# IMPORTAÇÃO ENCARGOS
# ---------------------------------------------------------------------------
# O encargo cai nos mesmos destinos de planejamento dos salários da empresa, na proporção do salário.
CHAVE_RATEIO = ("OBRA", "PRODUTO", "CONTRATO", "ITEMPL", "INSUMO", "SERVICO")


def ratear(total: float, pesos: List[Any]) -> List[float]:
    """Divide total em centavos proporcionalmente aos pesos; a soma das partes é exatamente o total."""
    centavos = round(total * 100)
    soma = sum(pesos)
    brutos = [centavos * p / soma for p in pesos]
    partes = [int(b) for b in brutos]
    resto = centavos - sum(partes)
    for i in sorted(range(len(brutos)), key=lambda i: brutos[i] - partes[i], reverse=True)[:resto]:
        partes[i] += 1
    return [p / 100 for p in partes]


def _destino_do_encargo(vinculo: str, empresa: int, salario: Dict[str, Any],
                        planejamentos: Dict[Tuple[int, str], Optional[Dict[str, Any]]]) -> Tuple[tuple, Optional[str]]:
    """Linha do planejamento (na ordem de CHAVE_RATEIO) onde cai o encargo de um destino de salário: o vínculo do
    encargo (IP00641 / IP00642) na obra do salário. Obras administrativas (OBRAS_ENCARGO_POR_COMPOSICAO): a linha com a
    mesma composição (serviço) da função; demais obras: a da mesma composição ou, se o vínculo tiver uma linha só, ela.
    Sem linha: devolve o destino incompleto e o motivo (pendência)."""
    obra, servico = salario.get("OBRA"), salario.get("SERVICO")
    incompleto = (obra, None, None, None, vinculo, None)
    if not obra:
        return incompleto, None  # salário sem obra: a linha já fica incompleta (OBRA)
    plano = planejamentos.get((empresa, obra))
    if plano is None:
        return incompleto, f"Obra {obra} (empresa {empresa}): não foi possível ler o planejamento na UAU para o vínculo {vinculo}."
    v = next((v for v in plano.get("vinculos", []) if str(v["codigo"]).strip().upper() == vinculo), None)
    if not v:
        return incompleto, f"Obra {obra} (empresa {empresa}) sem o vínculo {vinculo} no planejamento."
    linhas, vistas = [], set()
    for l in v["linhas"]:
        chave = (l["produto"], l["contrato"], str(l["item"]), l.get("servico"))
        if chave not in vistas:
            vistas.add(chave)
            linhas.append(chave)
    mesma = sorted([l for l in linhas if (l[3] or "").upper() == str(servico or "").upper()],
                   key=lambda l: (l[0], l[1]) != (salario.get("PRODUTO"), salario.get("CONTRATO")))
    if mesma:
        escolhida = mesma[0]
    elif str(obra).upper() in OBRAS_ENCARGO_POR_COMPOSICAO:
        return incompleto, (f"Obra {obra} (empresa {empresa}): o vínculo {vinculo} não tem a composição {servico or '—'} "
                            "da função do colaborador no planejamento.")
    elif len(linhas) == 1:
        escolhida = linhas[0]
    else:
        return incompleto, (f"Obra {obra} (empresa {empresa}): o vínculo {vinculo} tem {len(linhas)} linhas no planejamento "
                            f"e nenhuma da composição {servico or '—'}.")
    produto, contrato, item, servico_pl = escolhida
    return (obra, produto, contrato, item, vinculo, servico_pl), None


def processar_encargos(linhas_salario: List[Dict[str, Any]], guias: Dict[str, Dict[str, float]],
                       encargos: List[Dict[str, Any]], parametros: Dict[str, Any],
                       pagamentos: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
                       planejamentos: Optional[Dict[Tuple[int, str], Optional[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """Rateia a guia de cada encargo, por empresa UAU, pelos salários do mês (linhas da IMPORTAÇÃO).

    linhas_salario: linhas montadas por processar() (base do rateio: VALOR por empresa e destino de planejamento).
    guias:          {empresa: {id do encargo: valor da guia}} informado em Preenchimentos.
    pagamentos:     {empresa: {id do encargo: {"vencimento": date, "forma": "barras"|"pix"|"", "codigo": str}}}:
                    o vencimento de cada guia (não o geral da IMPORTAÇÃO) e o código de barras ou Pix, que vale para
                    todas as linhas do rateio daquela guia.
    planejamentos:  {(empresa, obra): uau.planejamento_obra (None = UAU sem resposta)}: o encargo vai no vínculo dele
                    (encargo["vinculo"]: IP00641 / IP00642) da obra, não no vínculo do salário (decisão de 09/11/2026).
    """
    planejamentos = planejamentos or {}
    sinalizados = set()
    # Vencimento e tipo vêm de cada guia: os preenchimentos gerais desses campos não valem nos encargos.
    pendencias: List[Dict[str, Any]] = [p for p in _validar_preenchimentos(parametros) if p["codigo"] not in
                                        ("PREENCHIMENTO_TIPO_CODIGO", "PREENCHIMENTO_VENCIMENTO", "VENCIMENTO_PASSADO")]
    faltando_geral = _faltando_preenchimentos(parametros, ignorar=("tipo_codigo", "vencimento"))
    pagamentos = pagamentos or {}

    # Base do rateio: soma dos salários por empresa e destino de planejamento.
    # Estagiários (bolsa auxílio e vale-transporte) não entram: não geram encargos.
    base: Dict[int, Dict[tuple, float]] = {}
    descricoes: Dict[tuple, Any] = {}
    sem_empresa = 0.0
    for l in linhas_salario:
        if l.get("_estagiario"):
            continue
        if l.get("EMPRESA") is None:
            sem_empresa += l["VALOR"]
            continue
        chave = tuple(l.get(c) for c in CHAVE_RATEIO)
        destinos = base.setdefault(int(l["EMPRESA"]), {})
        destinos[chave] = destinos.get(chave, 0.0) + l["VALOR"]
        descricoes.setdefault((int(l["EMPRESA"]), l.get("OBRA")), l.get("_descricao_obra"))
    if sem_empresa:
        pendencias.append(_pendencia(
            AVISO, "SALARIO_SEM_EMPRESA",
            f"R$ {sem_empresa:.2f} de salários sem empresa UAU ficaram fora do rateio dos encargos "
            "(defina a empresa no DE/PARA)."))

    observacao = parametros.get("observacao") or ""
    linhas: List[Dict[str, Any]] = []
    total_guias = 0.0
    for encargo in encargos:
        for empresa_txt, valores in sorted(guias.items(), key=lambda kv: int(kv[0])):
            valor_guia = round(float(valores.get(encargo["id"]) or 0), 2)
            if valor_guia <= 0:
                continue
            total_guias += valor_guia
            empresa = int(empresa_txt)
            destinos = base.get(empresa)
            if not destinos:
                pendencias.append(_pendencia(
                    ERRO, "GUIA_SEM_SALARIO",
                    f"Guia de {encargo['nome']} da empresa {empresa} (R$ {valor_guia:.2f}) sem salários desta empresa "
                    "na IMPORTAÇÃO para ratear."))
                continue
            pagamento = (pagamentos.get(empresa_txt) or {}).get(encargo["id"]) or {}
            vencimento = pagamento.get("vencimento")
            if not vencimento:
                pendencias.append(_pendencia(
                    ERRO, "GUIA_SEM_VENCIMENTO",
                    f"Guia de {encargo['nome']} da empresa {empresa} sem data de vencimento (Preenchimentos › Guias de "
                    "encargos)."))
            elif vencimento < (parametros.get("hoje") or date.today()):
                # Não se lança pagamento vencido: a guia fica incompleta até receber um vencimento de hoje em diante.
                pendencias.append(_pendencia(
                    ERRO, "GUIA_VENCIDA",
                    f"Guia de {encargo['nome']} da empresa {empresa} com vencimento {vencimento.strftime('%d/%m/%Y')}, "
                    "anterior a hoje. Informe uma nova data em Preenchimentos › Guias de encargos."))
                vencimento = None
            forma, codigo = pagamento.get("forma"), (pagamento.get("codigo") or "").strip() or None
            # O UAU recusa código de barras com vencimento anterior ao da parcela (boleto reprogramado com o código antigo).
            venc_boleto = vencimento_do_boleto(codigo) if forma == "barras" else None
            if venc_boleto and vencimento and venc_boleto < vencimento:
                pendencias.append(_pendencia(
                    AVISO, "BOLETO_VENCIMENTO_ANTERIOR",
                    f"Guia de {encargo['nome']} da empresa {empresa}: o código de barras vence em "
                    f"{venc_boleto.strftime('%d/%m/%Y')}, antes do vencimento da guia ({vencimento.strftime('%d/%m/%Y')}). "
                    "O UAU recusa esse código com essa data: cole o código atualizado do boleto reprogramado."))
            # Destino do encargo: o vínculo dele (IP00641/IP00642) na obra de cada destino de salário; salários que
            # caem na mesma linha do planejamento somam (uma linha de rateio por linha do planejamento).
            alvo = destinos
            if encargo.get("vinculo"):
                alvo = {}
                for chave_salario, valor_salario in destinos.items():
                    chave, motivo = _destino_do_encargo(encargo["vinculo"], empresa,
                                                        dict(zip(CHAVE_RATEIO, chave_salario)), planejamentos)
                    alvo[chave] = alvo.get(chave, 0.0) + valor_salario
                    if motivo and motivo not in sinalizados:
                        sinalizados.add(motivo)
                        pendencias.append(_pendencia(ERRO, "ENCARGO_SEM_VINCULO", motivo))
            chaves = sorted(alvo, key=lambda k: tuple("" if v is None else str(v) for v in k))
            for chave, valor in zip(chaves, ratear(valor_guia, [alvo[k] for k in chaves])):
                if valor <= 0:
                    continue
                destino = dict(zip(CHAVE_RATEIO, chave))
                observacao_encargo = f"{encargo['nome']} - {observacao}" if observacao else encargo["nome"]
                descricao_obra = descricoes.get((empresa, destino["OBRA"]))
                linha: Dict[str, Any] = {coluna: None for coluna in COLUNAS_IMPORTACAO}
                linha.update(destino)
                linha.update({
                    "EMPRESA": empresa,
                    "CODIGOFORNECEDOR": encargo["codigo_fornecedor"],
                    "VENCIMENTO": vencimento,
                    "CODIGOBARRAS": codigo if forma == "barras" else None,
                    # O UAU só aceita código de barras com o tipo de emissão Débito Eletrônico.
                    "TIPOEMISSAO": TIPOEMISSAO_DEBITO_CC["demais"] if forma == "barras" and codigo else None,
                    # ... e com a forma (pelo código: Itaú 30, outro banco 31, arrecadação 13) e o tipo de pagamento (20).
                    "FORMAPAGAMENTO": forma_pagamento_boleto(codigo) if forma == "barras" and codigo else None,
                    "TIPOPAGAMENTO": TIPO_PAGAMENTO_CODIGO_BARRAS if forma == "barras" and codigo else None,
                    "_pix": codigo if forma == "pix" else None,
                    "NOMINALCHEQUE": encargo["fornecedor"],
                    "ITEMPROCESSO": encargo["codigo"],
                    "VALOR": valor,
                    "MESPL": parametros.get("mes_planejamento"),
                    "OBSERVPAGAMENTO": observacao_encargo,
                    "GERARDOCFISCAL": GERAR_DOC_FISCAL,
                    "ESPECIEDOC": ESPECIE_DOC_PADRAO,
                    "DTDOCFISCAL": _ultimo_dia_do_mes(parametros["mes_referencia"]) if parametros.get("mes_referencia") else None,
                    "COMENTARIOPUBLICO": " - ".join(p for p in (observacao_encargo, descricao_obra) if p),
                })
                faltando = list(faltando_geral) + [c for c in CHAVE_RATEIO if destino[c] in (None, "")] \
                    + ([] if vencimento else ["VENCIMENTO"])
                linha["_faltando"] = sorted(set(faltando), key=COLUNAS_IMPORTACAO.index)
                linha["_ok"] = not linha["_faltando"]
                linha["_nome"] = f"{encargo['nome']} · empresa {empresa}"
                linha["_tipo"] = f"Rateio: {alvo[chave] / sum(alvo.values()):.1%} dos salários da empresa"
                linha["_cpf"] = None
                linhas.append(linha)

    for numero, linha in enumerate(linhas, start=1):
        linha["NUMERO"] = numero
    qtd_erros = sum(1 for p in pendencias if p["nivel"] == ERRO)
    completas = sum(1 for l in linhas if l["_ok"])
    return {
        "linhas": linhas,
        "pendencias": pendencias,
        "resumo": {
            "linhas": len(linhas),
            "completas": completas,
            "incompletas": len(linhas) - completas,
            "valor_importado": round(sum(l["VALOR"] for l in linhas), 2),
            "total_guias": round(total_guias, 2),
            "erros": qtd_erros,
            "avisos": len(pendencias) - qtd_erros,
            "pode_gerar": qtd_erros == 0 and len(linhas) > 0 and completas == len(linhas),
        },
    }


def valores_coluna_importacao(linha: Dict[str, Any]) -> List[Any]:
    """Valores na ordem das colunas da IMPORTAÇÃO (colunas não usadas ficam vazias)."""
    return [linha.get(coluna) for coluna in COLUNAS_IMPORTACAO]
