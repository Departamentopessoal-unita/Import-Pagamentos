"""Casos de uso: orquestra leitura, cruzamento, persistência e geração do arquivo."""
import hashlib
import json
import shutil
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import db, processos, saldo, uau
from .config import (DATA_DIR, ENCARGOS, FONTES_EXTERNAS, FORMAS_PAGAMENTO_GUIA, MARKA, MES_PLANEJAMENTO_PADRAO,
                     TIPOS_IMPORTACAO)
from .engine import aplicar_conta_da_empresa, processar, processar_beneficios, processar_encargos, tipo_do_calculo
from .exporter import gerar_importacao
from .parsers import (MIRAUS_COD_EMPRESA, chave_beneficio, chave_cargo_miraus, data_excel, normalizar, ler_beneficios, ler_consignado, ler_depara_template,
                      ler_empregados, ler_extrato_marka, ler_liquido_miraus, ler_liquidos)


class RegraDeNegocio(Exception):
    """Operação recusada por uma regra de negócio (ex.: pendências impeditivas)."""


def _data(valor: Any) -> Optional[date]:
    if not valor:
        return None
    if isinstance(valor, date):
        return valor
    return datetime.strptime(str(valor)[:10], "%Y-%m-%d").date()


def _tipo_do_lote(origem: Dict[str, Any]) -> Optional[str]:
    """Tipo escolhido na IMPORTAÇÃO (salario | adiantamento) ou None enquanto não for escolhido."""
    return origem.get("tipo") if origem.get("tipo") in TIPOS_IMPORTACAO else None


def _competencia(origem: Dict[str, Any], preenchimentos: Dict[str, Any], id_lote: str = "") -> str:
    """Competência da gravação: AAAA-MM (a do cabeçalho do Relatório de Líquidos; senão, o mês de referência) +
    o lote. Cada importação gravada é uma gravação própria no Histórico, só com as linhas dela (ex.: uma empresa
    hoje, outra amanhã, no mesmo mês); gravar de novo a mesma importação substitui a gravação dela.
    Contabilidade Marka: AAAA-MM-marka-<lote>; Miraus: AAAA-MM-miraus-<lote>."""
    # data_excel: importações de 29-30/10/2026 guardaram a competência do .xls como número serial ("46296.0").
    mes = str(data_excel(origem["liquidos"].get("competencia")) or preenchimentos.get("mes_referencia") or "")[:7]
    if not mes or not id_lote:
        return mes
    if origem.get("fonte") in FONTES_EXTERNAS:
        return f"{mes}-{FONTES_EXTERNAS[origem['fonte']]['sufixo']}-{id_lote[:6]}"
    return f"{mes}-{id_lote[:6]}"


def fonte_da_competencia(competencia: Any) -> Optional[str]:
    """Contabilidade de fora (marka | miraus) de uma gravação, pelo sufixo da competência; None = a nossa."""
    return next((f for f, c in FONTES_EXTERNAS.items() if f"-{c['sufixo']}" in str(competencia or "")), None)


def eh_marka(competencia: Any) -> bool:
    return fonte_da_competencia(competencia) == "marka"


def _assinatura(linhas: List[Dict[str, Any]]) -> str:
    return hashlib.sha1(json.dumps(linhas, sort_keys=True, default=str).encode()).hexdigest()


def _parametros_para_motor(bruto: Dict[str, Any], tipo: Optional[str] = None) -> Dict[str, Any]:
    """Converte os preenchimentos básicos (texto salvo) em tipos do domínio."""
    return {
        "vencimento": _data(bruto.get("vencimento")),
        "mes_referencia": bruto.get("mes_referencia") or None,
        "mes_planejamento": _data(bruto.get("mes_planejamento") or MES_PLANEJAMENTO_PADRAO),
        "observacao": (bruto.get("observacao") or "").strip(),
        "tipo_codigo": TIPOS_IMPORTACAO[tipo]["codigo"] if tipo else None,
        "tipo_importacao": tipo,
        "fornecedor_fixo": TIPOS_IMPORTACAO[tipo].get("fornecedor") if tipo else None,
        "estagiario": db.obter_estagiario(),
        # O ITEMPROCESSO por colaborador (ex.: pró-labore) vale para pagamentos; no consignado é sempre IS03041.
        "itemprocesso_por_cpf": {} if tipo == "consignado" else
        {r["cpf"]: r["codigo"] for r in db.obter_itemprocesso_por_cpf()},
    }


def _serializar(valor: Any) -> Any:
    if isinstance(valor, (date, datetime)):
        return valor.isoformat()[:10]
    return valor


def _cadastros_uau(origem: Dict[str, Any], depara: Dict[str, Dict]) -> Dict[str, Any]:
    """Dados da UAU para o motor: pessoas (pelos CPFs do líquido) e descrição das obras do DE/PARA.
    Se a UAU não responder, pessoas fica None e o motor gera as linhas sem o fornecedor."""
    cpfs = [p["cpf"] for p in origem["liquidos"]["pagamentos"]]
    pessoas: Optional[Dict[str, Any]] = {}
    if not (TIPOS_IMPORTACAO.get(_tipo_do_lote(origem) or "") or {}).get("fornecedor"):  # fornecedor fixo: sem consulta
        try:
            pessoas = uau.pessoas_por_cpf(cpfs)
        except uau.ErroUAU:
            pessoas = None
    try:
        empresas = [emp for emp, _ in depara["obras"].values()]
        if origem.get("fonte") in FONTES_EXTERNAS:
            empresas.append(FONTES_EXTERNAS[origem["fonte"]]["empresa_erp"])
        obras = uau.descricoes_obras(empresas)
    except uau.ErroUAU:
        obras = {}
    return {"pessoas": pessoas, "obras": obras, "classificacoes": db.carregar_classificacoes()}


def _serializar_resultado(resultado: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "resumo": resultado["resumo"],
        "pendencias": resultado["pendencias"],
        "linhas": [{k: _serializar(v) for k, v in linha.items()} for linha in resultado["linhas"]],
    }


def _destino_do_beneficio(b: Dict[str, Any], destinos: Dict[Tuple[str, str], Dict[str, Any]]) -> Tuple[Any, Any]:
    """Empresa e obra do UAU de uma linha da planilha (aba LANÇAMENTO pelo DE/PARA; layout anterior, direto)."""
    if "empresa_planilha" not in b:
        return b["empresa"], b["obra"]
    d = destinos.get((chave_beneficio(b["empresa_planilha"]), chave_beneficio(b["obra_planilha"]))) or {}
    return d.get("empresa_erp"), d.get("obra_erp")


def vinculo_beneficio_da_obra(empresa: int, obra: str, escolhidos: Optional[Dict[Tuple[int, str], Dict[str, Any]]] = None
                              ) -> Dict[str, Any]:
    """Vínculo de benefícios da obra: o escolhido pelo usuário ou, se o planejamento tiver um único vínculo de
    benefícios (descrição com "Benefício") com uma única linha, ele mesmo. Devolve também as opções (para a tela)."""
    escolhidos = db.carregar_vinculos_beneficio() if escolhidos is None else escolhidos
    try:
        plano = uau.planejamento_obra(empresa, obra)
    except uau.ErroUAU as erro:
        escolhido = escolhidos.get((empresa, obra))
        return {**(escolhido or {}), "opcoes": [], "automatico": False,
                "motivo": None if escolhido else f"Obra {obra} (empresa {empresa}): a UAU não respondeu ({erro})."}
    opcoes, vistas = [], set()
    for v in plano["vinculos"]:
        if "BENEF" not in normalizar(v.get("descricao")):
            continue
        for l in v["linhas"]:
            chave = (v["codigo"], l["produto"], l["contrato"], str(l["item"]), l.get("servico"))
            if chave not in vistas:
                vistas.add(chave)
                opcoes.append({"insumo": v["codigo"], "descricao": v.get("descricao"), "produto": l["produto"],
                               "contrato": l["contrato"], "item": str(l["item"]), "servico": l.get("servico"),
                               "descricao_servico": l.get("descricao_servico")})
    escolhido = escolhidos.get((empresa, obra))
    if escolhido:
        # Descrições do vínculo e do serviço, pelo planejamento (a escolha guarda só os códigos).
        vinculo = next((v for v in plano["vinculos"] if str(v["codigo"]).upper() == str(escolhido["insumo"]).upper()), {})
        servico = next((l.get("descricao_servico") for l in vinculo.get("linhas", [])
                        if str(l["item"]) == str(escolhido["item"]) and l.get("servico") == escolhido.get("servico")), None)
        return {**escolhido, "descricao": vinculo.get("descricao"), "descricao_servico": servico,
                "opcoes": opcoes, "automatico": False}
    if len(opcoes) == 1:
        return {**opcoes[0], "opcoes": opcoes, "automatico": True}
    motivo = (f"Obra {obra} (empresa {empresa}) sem vínculo de benefícios no planejamento: escolha o vínculo em "
              "Preenchimentos › Benefícios.") if not opcoes else \
        (f"Obra {obra} (empresa {empresa}) tem {len(opcoes)} opções de vínculo/item de benefícios no planejamento: "
         "escolha em Preenchimentos › Benefícios.")
    return {"opcoes": opcoes, "automatico": False, "motivo": motivo}


def _sugestao_destino(empresa_nome: str, obra_nome: str, empresas: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Sugestão pelo nome (só quando única): empresa do UAU cujo nome começa igual e obra dela com as palavras da
    obra da planilha. O usuário confirma — nunca é gravada sozinha."""
    chave = chave_beneficio(empresa_nome)[:18]
    candidatas = [e for e in empresas if chave and chave_beneficio(e.get("Desc_emp")).startswith(chave)]
    if len(candidatas) != 1:
        return None
    empresa = int(candidatas[0]["Codigo_emp"])
    sugestao: Dict[str, Any] = {"empresa_erp": empresa, "obra_erp": None}
    palavras = [p for p in normalizar(obra_nome).replace("|", " ").replace("-", " ").split() if len(p) > 3]
    try:
        obras = [o for o in uau.consultar("obras", {"empresa": empresa}) if str(o.get("Empresa_obr")).strip() == str(empresa)]
    except uau.ErroUAU:
        return sugestao
    # A obra com mais palavras em comum (pelo menos metade), se for a única com essa pontuação.
    pontos = sorted(((sum(p in normalizar(o.get("Descr_obr")) for p in palavras), o) for o in obras),
                    key=lambda x: -x[0])
    if pontos and pontos[0][0] >= max(1, -(-len(palavras) // 2)) and (len(pontos) == 1 or pontos[1][0] < pontos[0][0]):
        sugestao["obra_erp"] = str(pontos[0][1]["Cod_obr"]).strip()
    return sugestao


def depara_beneficios() -> Dict[str, Any]:
    """Preenchimentos › Benefícios: cada par empresa + obra da última planilha de benefício admissional (e os já
    ligados) com o destino no UAU e o vínculo de benefícios da obra."""
    lote = db.ultimo_lote_beneficio()
    destinos = db.carregar_destinos_beneficio()
    pares: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for b in ((lote or {}).get("origem") or {}).get("beneficios") or []:
        if "empresa_planilha" not in b:
            continue
        p = pares.setdefault((chave_beneficio(b["empresa_planilha"]), chave_beneficio(b["obra_planilha"])),
                             {"empresa_nome": b["empresa_planilha"], "obra_nome": b["obra_planilha"], "linhas": 0,
                              "valor": 0.0, "na_planilha": True})
        p["linhas"] += 1
        p["valor"] = round(p["valor"] + b["valor"], 2)
    for chave, d in destinos.items():
        pares.setdefault(chave, {"empresa_nome": d["empresa_nome"], "obra_nome": d["obra_nome"], "linhas": 0,
                                 "valor": 0.0, "na_planilha": False})
    try:
        empresas = uau.consultar("empresas")
    except uau.ErroUAU:
        empresas = []
    escolhidos = db.carregar_vinculos_beneficio()
    obras = sorted({(d["empresa_erp"], d["obra_erp"]) for k, d in destinos.items()
                    if k in pares and d.get("empresa_erp") is not None and d.get("obra_erp")}, key=str)
    with ThreadPoolExecutor(max_workers=4) as execucao:
        vinculos = dict(zip(obras, execucao.map(lambda o: vinculo_beneficio_da_obra(o[0], o[1], escolhidos), obras)))
    itens = []
    for chave, p in sorted(pares.items(), key=lambda x: (not x[1]["na_planilha"], x[1]["empresa_nome"], x[1]["obra_nome"])):
        d = destinos.get(chave) or {}
        destino = (d.get("empresa_erp"), d.get("obra_erp")) if d.get("empresa_erp") is not None and d.get("obra_erp") else None
        itens.append({**p, "empresa_erp": d.get("empresa_erp"), "obra_erp": d.get("obra_erp"),
                      "automatico": bool(d.get("automatico")),
                      "sugestao": None if destino else _sugestao_destino(p["empresa_nome"], p["obra_nome"], empresas),
                      "vinculo": vinculos.get(destino) if destino else None})
    return {"lote": lote and {"id": lote["id"], "criado_em": lote["criado_em"]}, "pares": itens}


def gravar_destino_beneficio(empresa_nome: str, obra_nome: str, empresa: Optional[int], obra: Optional[str]) -> Dict[str, Any]:
    """Liga o par da planilha à empresa/obra do UAU (obra conferida: ativa na empresa)."""
    obra = (obra or "").strip().upper() or None
    if empresa is not None:
        uau.validar_empresa_ativa(empresa)
    if empresa is not None and obra:
        uau.validar_obra_ativa(empresa, obra)
        obra = next(str(o["Cod_obr"]).strip() for o in uau.consultar("obras", {"empresa": empresa})
                    if str(o.get("Cod_obr") or "").strip().upper() == obra)
    db.salvar_destino_beneficio(empresa_nome, obra_nome, empresa, obra if empresa is not None else None)
    return {"empresa_erp": empresa, "obra_erp": obra}


def gravar_vinculo_beneficio(empresa: int, obra: str, escolha: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Vínculo/item de benefícios escolhido para a obra; precisa existir no planejamento da obra. None = automático."""
    if escolha:
        plano = uau.planejamento_obra(empresa, obra)
        existe = any(str(v["codigo"]).upper() == str(escolha["insumo"]).upper()
                     and any((l["produto"], l["contrato"], str(l["item"]), l.get("servico")) ==
                             (escolha["produto"], escolha["contrato"], str(escolha["item"]), escolha.get("servico"))
                             for l in v["linhas"]) for v in plano["vinculos"])
        if not existe:
            raise RegraDeNegocio(f"O vínculo {escolha['insumo']} / item {escolha['item']} não está no planejamento "
                                 f"da obra {obra} (empresa {empresa}).")
    db.salvar_vinculo_beneficio(empresa, obra, escolha)
    return vinculo_beneficio_da_obra(empresa, obra)


def _cadastros_beneficio(origem: Dict[str, Any]) -> Dict[str, Any]:
    """Benefício admissional: pessoas pelos CPFs da planilha, obras ativas das empresas e o vínculo de benefícios
    de cada obra (None quando a UAU não responde)."""
    beneficios = origem["beneficios"]
    destinos = db.carregar_destinos_beneficio()
    obras_usadas = sorted({d for d in (_destino_do_beneficio(b, destinos) for b in beneficios)
                           if d[0] is not None and d[1]}, key=str)
    try:
        pessoas: Optional[Dict[str, Any]] = uau.pessoas_por_cpf([b["cpf"] for b in beneficios])
    except uau.ErroUAU:
        pessoas = None
    try:
        obras: Optional[Dict[Any, str]] = uau.descricoes_obras(sorted({e for e, _ in obras_usadas} | {
            b["empresa"] for b in beneficios if "empresa" in b}))
    except uau.ErroUAU:
        obras = None
    escolhidos = db.carregar_vinculos_beneficio()
    with ThreadPoolExecutor(max_workers=4) as execucao:  # planejamento de cada obra, em paralelo
        vinculos = dict(zip(obras_usadas, execucao.map(
            lambda o: vinculo_beneficio_da_obra(o[0], o[1], escolhidos), obras_usadas)))
    return {"pessoas": pessoas, "obras": obras, "vinculos_beneficio": vinculos}


def _executar(origem: Dict[str, Any]) -> Dict[str, Any]:
    """Cruza a contabilidade com DE/PARA, UAU e preenchimentos atuais."""
    depara = db.carregar_depara()
    parametros = _parametros_para_motor(db.obter_preenchimentos(), _tipo_do_lote(origem))
    if _tipo_do_lote(origem) == "beneficio":
        depara = {**depara, "beneficio_destinos": db.carregar_destinos_beneficio()}
        resultado = processar_beneficios(origem, _cadastros_beneficio(origem), depara, parametros)
    else:
        resultado = processar(origem, _cadastros_uau(origem, depara), depara, parametros)
    # BANCO e CONTA: conta pagadora da empresa UAU (Parâmetros); sem ela, só um aviso.
    return _serializar_resultado(aplicar_conta_da_empresa(resultado, db.obter_contas_empresas()))


def _tem_processos_no_uau(id_registro: int) -> bool:
    """Se a gravação ainda tem processos no UAU. Antes de responder, confere na UAU: processo excluído lá
    libera a linha. Sem conexão com a UAU, vale o que está registrado (bloqueia, por segurança)."""
    if not db.qtd_processos_no_uau(id_registro):
        return False
    try:
        processos.conferir_no_uau(id_registro)
    except processos.ProcessoRecusado:
        pass
    return bool(db.qtd_processos_no_uau(id_registro))


def excluir_gravacao(id_registro: int) -> bool:
    if _tem_processos_no_uau(id_registro):
        raise RegraDeNegocio("Esta gravação ainda tem processos no UAU. Exclua-os no UAU antes de excluir a gravação.")
    return db.excluir_historico(id_registro)


# Pagamentos (salário, adiantamento, 13º, consignado, benefício, Marka): cada importação gravada é uma gravação
# própria no Histórico, só com as linhas dela. A próxima importação do mês (ex.: outra empresa) vira outra gravação.
def _empresas(linhas: List[Dict[str, Any]]) -> List[Any]:
    return sorted({l.get("EMPRESA") for l in linhas}, key=lambda e: (e is None, str(e)))


def _rotulo_empresas(empresas) -> str:
    return ", ".join(str(e) if e is not None else "sem empresa UAU" for e in empresas)


def _situacao_gravacao_do_lote(tipo: str, id_lote: str, competencia: str, linhas: List[Dict[str, Any]]) -> Dict[str, Any]:
    """A gravação desta importação (se já foi gravada e se está igual à tela) e as outras gravações do mesmo tipo e
    mês com alguma das mesmas empresas (aviso de pagamento em dobro)."""
    gravado = db.historico_do_lote(id_lote, tipo)
    empresas = set(_empresas(linhas))
    mes, fonte = str(competencia)[:7], fonte_da_competencia(competencia)
    repetidas = []
    do_mes = [h for h in db.listar_historico(tipo) if not (gravado and h["id"] == gravado["id"])
              and str(h["competencia"])[:7] == mes and fonte_da_competencia(h["competencia"]) == fonte]
    empresas_de = db.empresas_das_gravacoes(do_mes)
    for h in do_mes:
        em_comum = [e for e in empresas_de[h["id"]] if e in empresas]
        if em_comum:
            repetidas.append({"id": h["id"], "gravado_em": h["gravado_em"], "empresas": _rotulo_empresas(em_comum)})
    return {"gravado": gravado and {"id": gravado["id"], "gravado_em": gravado["gravado_em"],
                                    "igual": gravado["assinatura"] == _assinatura(linhas)},
            "empresas": _rotulo_empresas(_empresas(linhas)), "ja_importadas": repetidas}


def _resultado_do_lote(id_lote: str) -> Optional[Dict[str, Any]]:
    lote = db.obter_lote(id_lote)
    if lote is None:
        return None
    tipo = _tipo_do_lote(lote["origem"])
    resultado = _executar(lote["origem"])
    competencia = _competencia(lote["origem"], db.obter_preenchimentos(), id_lote)
    gravacao = _situacao_gravacao_do_lote(tipo, id_lote, competencia, resultado["linhas"]) if tipo else {"gravado": None}
    return {"id": id_lote, "tipo": tipo, "tipo_rotulo": TIPOS_IMPORTACAO[tipo]["rotulo"] if tipo else None,
            "fonte": lote["origem"].get("fonte"),
            "competencia": competencia, "calculo_arquivo": lote["origem"]["liquidos"].get("calculo"),
            "preenchimentos": db.obter_preenchimentos(), **resultado, **gravacao}


def definir_tipo_lote(id_lote: str, tipo: str) -> Dict[str, Any]:
    """Tipo escolhido no topo da IMPORTAÇÃO: define o ITEMPROCESSO (Salários IS00152 / Adiantamento IS00153)."""
    if tipo not in TIPOS_IMPORTACAO:
        raise RegraDeNegocio("Escolha Salários, Adiantamento, 13º Salário ou Consignado.")
    lote = db.obter_lote(id_lote)
    if lote is None:
        raise RegraDeNegocio("Lote não encontrado.")
    # Benefício admissional vem de uma planilha própria: o tipo não troca com os demais.
    if (lote["origem"].get("tipo") == "beneficio") != (tipo == "beneficio"):
        raise RegraDeNegocio("Benefício admissional só vale para a planilha de benefícios (envie em Inserção de Arquivos).")
    fonte = FONTES_EXTERNAS.get(lote["origem"].get("fonte") or "")
    if fonte and tipo == "consignado":
        raise RegraDeNegocio(f"O arquivo da {fonte['rotulo']} é de salários, adiantamento ou 13º.")
    db.atualizar_tipo_lote(id_lote, tipo)
    return _resultado_do_lote(id_lote)


def _juntar_liquidos(relatorios: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Junta vários Relatórios de Líquidos (ex.: um por empresa) num só. Todos precisam ser da mesma
    competência e do mesmo tipo de cálculo (folha, adiantamento ou 13º)."""
    competencias = {str(r.get("competencia") or "")[:7] for r in relatorios if r.get("competencia")}
    if len(competencias) > 1:
        raise RegraDeNegocio(f"Os Relatórios de Líquidos são de competências diferentes ({', '.join(sorted(competencias))}). "
                             "Envie os arquivos de uma competência por vez.")
    tipos = {tipo_do_calculo(r.get("calculo")) for r in relatorios if r.get("calculo")}
    if len(tipos) > 1:
        raise RegraDeNegocio("Os Relatórios de Líquidos misturam tipos de cálculo ("
                             + ", ".join(sorted({str(r.get('calculo')) for r in relatorios if r.get('calculo')}))
                             + "). Envie um tipo por vez (salário, adiantamento ou 13º).")
    empresas = list(dict.fromkeys(r.get("empresa") for r in relatorios if r.get("empresa")))
    return {
        "empresa": " · ".join(empresas),
        "cnpj": relatorios[0].get("cnpj"),
        "calculo": next((r["calculo"] for r in relatorios if r.get("calculo")), ""),
        "competencia": next((r["competencia"] for r in relatorios if r.get("competencia")), None),
        "pagamentos": [p for r in relatorios for p in r["pagamentos"]],
    }


def _juntar_consignados(guias: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Junta um ou mais PDFs de consignado, somando os valores do mesmo CPF."""
    competencias = {str(g["competencia"])[:7] for g in guias}
    if len(competencias) > 1:
        raise RegraDeNegocio(f"Os PDFs de consignado são de competências diferentes ({', '.join(sorted(competencias))}).")
    por_cpf: Dict[str, Dict[str, Any]] = {}
    for p in (p for g in guias for p in g["pagamentos"]):
        atual = por_cpf.setdefault(p["cpf"], {**p, "valor": 0.0, "contratos": 0})
        atual["valor"] = round(atual["valor"] + p["valor"], 2)
        atual["contratos"] += p["contratos"]
    return {**guias[0], "empresa": " · ".join(dict.fromkeys(g["empresa"] for g in guias if g["empresa"])),
            "pagamentos": list(por_cpf.values())}


def _criar_lote_beneficio(caminhos: List[Path], caminhos_empregados: List[Path],
                          nomes: Dict[str, List[str]]) -> Dict[str, Any]:
    """Lote da planilha de benefício admissional. O arquivo de Empregados é opcional (vale o do último envio):
    ele só informa o banco do colaborador (TIPOEMISSAO) e mantém a aba Colaboradores."""
    beneficios = [b for c in caminhos for b in ler_beneficios(str(c))]
    empregados = [e for c in caminhos_empregados for e in ler_empregados(str(c))]
    if not empregados:
        anterior = db.ultimos_empregados()
        empregados = (anterior or {}).get("empregados") or []
    # Nome do admitido pela UAU quando a planilha não traz (só para exibição).
    sem_nome = [b["cpf"] for b in beneficios if not b["nome"]]
    if sem_nome:
        try:
            pessoas = uau.pessoas_por_cpf(sem_nome)
            for b in beneficios:
                if not b["nome"] and len(pessoas.get(b["cpf"]) or []) == 1:
                    b["nome"] = pessoas[b["cpf"]][0]["nome"] or ""
        except uau.ErroUAU:
            pass
    origem = {"tipo": "beneficio", "empregados": empregados, "beneficios": beneficios, "arquivos": nomes,
              "liquidos": {"empresa": "", "cnpj": "", "calculo": "Benefício admissional", "competencia": None,
                           "pagamentos": []}}
    id_lote = uuid.uuid4().hex[:12]
    db.salvar_lote(id_lote, origem)
    if caminhos_empregados:
        db.registrar_valores_contabilidade(empregados)
    _destinos_beneficio_pelo_cadastro(beneficios)
    return _resultado_do_lote(id_lote)


def _destinos_beneficio_pelo_cadastro(beneficios: List[Dict[str, Any]]) -> None:
    """Par empresa + obra da planilha ainda sem destino: se os colaboradores dele já cadastrados no sistema
    (Empregados + DE/PARA, ou colaborador fora do Empregados) estão todos na mesma empresa/obra do UAU, o par
    é ligado a ela (automático; o usuário pode trocar em Preenchimentos › Benefícios)."""
    destinos = db.carregar_destinos_beneficio()
    pares: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for b in beneficios:
        if "empresa_planilha" in b:
            par = pares.setdefault((chave_beneficio(b["empresa_planilha"]), chave_beneficio(b["obra_planilha"])),
                                   {"empresa": b["empresa_planilha"], "obra": b["obra_planilha"], "cpfs": set()})
            par["cpfs"].add(b["cpf"])
    pendentes = {k: p for k, p in pares.items() if k not in destinos}
    if not pendentes:
        return
    depara = db.carregar_depara()
    conhecidos: Dict[str, Tuple[Any, Any]] = {}
    for e in (db.colaboradores_cadastrados() or {}).get("empregados") or []:
        destino = depara["obras"].get((e.get("cod_empresa"), normalizar(e.get("centro_custo"))))
        if destino:
            conhecidos[e["cpf"]] = destino
    for cpf, a in db.carregar_avulsos().items():
        if a.get("empresa_erp") is not None and a.get("obra_erp"):
            conhecidos.setdefault(cpf, (a["empresa_erp"], a["obra_erp"]))
    for par in pendentes.values():
        achados = {conhecidos[c] for c in par["cpfs"] if c in conhecidos}
        if len(achados) == 1:
            empresa, obra = achados.pop()
            db.salvar_destino_beneficio(par["empresa"], par["obra"], empresa, obra, automatico=True)


def _criar_lote_marka(caminhos: List[Path], nomes: Dict[str, List[str]]) -> Dict[str, Any]:
    """Lote do Extrato Mensal da Contabilidade Marka (um PDF por empresa da Marka). Cada PDF faz o papel do
    Empregados + Relatório de Líquidos; a empresa UAU é sempre a 45. Obra e vínculo não vêm do DE/PARA (abas
    Obra e Cargo): o usuário define por colaborador na aba Colaboradores, e depois o item, como de costume."""
    extratos = [ler_extrato_marka(str(c)) for c in caminhos]
    empregados = [e for x in extratos for e in x["empregados"]]
    origem = {"tipo": None, "fonte": "marka", "empregados": empregados,
              "liquidos": _juntar_liquidos([x["liquidos"] for x in extratos]), "arquivos": nomes}
    id_lote = uuid.uuid4().hex[:12]
    db.salvar_lote(id_lote, origem)
    return _resultado_do_lote(id_lote)


def _cargos_miraus_padronizados(empregados: List[Dict[str, Any]]) -> None:
    """O pypdf às vezes quebra palavras do PDF da Miraus ("Serv ente"). Cargos iguais sem os espaços passam a ter um
    nome só — o já conhecido (envios anteriores) ou, no primeiro envio, o com menos espaços —, para o DE/PARA de
    cargo valer de um mês para o outro."""
    nomes: Dict[str, str] = {}
    for descricao in sorted((e["cargo"] for e in empregados if e["cargo"]), key=lambda c: c.count(" ")):
        nomes.setdefault(chave_cargo_miraus(descricao), descricao)
    nomes.update({chave_cargo_miraus(d): d for d in db.descricoes_cargos(MIRAUS_COD_EMPRESA)})
    for e in empregados:
        if e["cargo"]:
            e["cargo"] = nomes[chave_cargo_miraus(e["cargo"])]


def _criar_lote_miraus(caminhos: List[Path], nomes: Dict[str, List[str]]) -> Dict[str, Any]:
    """Lote do Líquido da Folha da Contabilidade Miraus (PDF). Todos vão para a empresa 43, obra P021C; o vínculo
    sai da função (Preenchimentos › Cargo) e o item da aba Colaboradores. Competência e tipo vêm da IMPORTAÇÃO."""
    arquivos = [ler_liquido_miraus(str(c)) for c in caminhos]
    empregados = [e for x in arquivos for e in x["empregados"]]
    _cargos_miraus_padronizados(empregados)
    pagamentos = [p for x in arquivos for p in x["liquidos"]["pagamentos"]]
    liquidos = {**arquivos[0]["liquidos"], "empresa": " · ".join(dict.fromkeys(x["liquidos"]["empresa"] for x in arquivos)),
                "pagamentos": pagamentos}
    origem = {"tipo": None, "fonte": "miraus", "empregados": empregados, "liquidos": liquidos, "arquivos": nomes}
    id_lote = uuid.uuid4().hex[:12]
    db.salvar_lote(id_lote, origem)
    db.registrar_valores_contabilidade(empregados)  # funções da Miraus na aba Cargo (empresa 43 / obra P021C)
    return _resultado_do_lote(id_lote)


def criar_lote(caminhos_empregados: List[Path], caminhos_liquidos: List[Path],
               nomes: Optional[Dict[str, List[str]]] = None,
               caminhos_consignado: Optional[List[Path]] = None,
               caminhos_beneficio: Optional[List[Path]] = None,
               caminhos_marka: Optional[List[Path]] = None,
               caminhos_miraus: Optional[List[Path]] = None) -> Dict[str, Any]:
    """Lote a partir de arquivos de Empregados + Relatório de Líquidos, de PDFs de consignado, da planilha
    de benefício admissional, do Extrato Mensal da Contabilidade Marka ou do Líquido da Folha da Miraus. No
    consignado e no benefício o tipo já fica definido e, sem arquivo de Empregados, vale o do último envio."""
    nomes = dict(nomes or {})
    if caminhos_marka and caminhos_miraus:
        raise RegraDeNegocio("Envie a Marka e a Miraus separadas (são contabilidades diferentes).")
    if caminhos_marka or caminhos_miraus:
        if caminhos_empregados or caminhos_liquidos or caminhos_consignado or caminhos_beneficio:
            rotulo = "o Extrato Mensal da Contabilidade Marka" if caminhos_marka else "o Líquido da Folha da Miraus"
            raise RegraDeNegocio(f"Envie {rotulo} sozinho (ele já traz colaboradores e líquidos; é um lançamento "
                                 "separado da nossa contabilidade).")
        return _criar_lote_marka(caminhos_marka, nomes) if caminhos_marka else _criar_lote_miraus(caminhos_miraus, nomes)
    if caminhos_beneficio:
        if caminhos_liquidos or caminhos_consignado:
            raise RegraDeNegocio("Envie a planilha de benefício admissional separada dos demais arquivos "
                                 "(são lançamentos diferentes).")
        return _criar_lote_beneficio(caminhos_beneficio, caminhos_empregados, nomes)
    if caminhos_consignado and caminhos_liquidos:
        raise RegraDeNegocio("Envie o PDF de consignado separado do Relatório de Líquidos (são lançamentos diferentes).")
    if not caminhos_consignado and not caminhos_liquidos:
        raise RegraDeNegocio("Envie o Relatório de Líquidos, o PDF de consignado ou a planilha de benefício admissional.")
    empregados = [e for c in caminhos_empregados for e in ler_empregados(str(c))]
    if not empregados and caminhos_consignado:
        anterior = db.ultimos_empregados()
        if not anterior or not anterior["empregados"]:
            raise RegraDeNegocio("Envie também o arquivo de Empregados.")
        empregados = anterior["empregados"]
        nomes["empregados"] = [f"{n} (do envio de {anterior['criado_em'][:10]})" for n in anterior["arquivos"]] \
            or [f"Empregados do envio de {anterior['criado_em'][:10]}"]
    elif not empregados:
        # Só o Relatório de Líquidos: vale o cadastro dos colaboradores já enviados (todos os Empregados
        # anteriores). Quem não estiver lá vira pendência (definir em Preenchimentos › Colaboradores).
        cadastrados = db.colaboradores_cadastrados()
        empregados = (cadastrados or {}).get("empregados") or []
        nomes["empregados"] = [f"Colaboradores já cadastrados ({len(empregados)}, último Empregados em "
                               f"{cadastrados['criado_em'][:10]})" if cadastrados else "Nenhum colaborador cadastrado"]
    if caminhos_consignado:
        tipo, liquidos = "consignado", _juntar_consignados([ler_consignado(str(c)) for c in caminhos_consignado])
    else:
        tipo, liquidos = None, _juntar_liquidos([ler_liquidos(str(c)) for c in caminhos_liquidos])
    origem = {
        "tipo": tipo,  # salário/adiantamento/13º: escolhido depois, no topo da IMPORTAÇÃO
        "empregados": empregados,
        "liquidos": liquidos,
        "arquivos": nomes,
    }
    if not caminhos_empregados and not caminhos_consignado:
        origem["empregados_do_cadastro"] = True  # sem Empregados neste envio: não avisa "ativos sem líquido"
    id_lote = uuid.uuid4().hex[:12]
    db.salvar_lote(id_lote, origem)
    if caminhos_empregados:  # os de envios anteriores já foram registrados quando chegaram
        db.registrar_valores_contabilidade(origem["empregados"])
    return _resultado_do_lote(id_lote)


def consultar_lote(id_lote: str) -> Optional[Dict[str, Any]]:
    """Recalcula o lote com os DE/PARA e preenchimentos atuais."""
    return _resultado_do_lote(id_lote)


def gravar_lote(id_lote: str) -> Dict[str, Any]:
    """Grava a foto da IMPORTAÇÃO no histórico. Pode ser parcial (com linhas a completar): o resumo guarda isso."""
    resultado = _resultado_do_lote(id_lote)
    if resultado is None:
        raise RegraDeNegocio("Lote não encontrado.")
    if not resultado["tipo"]:
        raise RegraDeNegocio("Informe no topo da IMPORTAÇÃO o que está sendo importado antes de gravar.")
    if not resultado["linhas"]:
        raise RegraDeNegocio("Não há linhas para gravar.")
    if not resultado["competencia"]:
        raise RegraDeNegocio("Competência não identificada: informe o mês de referência em Preenchimentos.")
    registro = {"lote_id": id_lote, "assinatura": _assinatura(resultado["linhas"]),
                "resumo": {**resultado["resumo"], "empresas": _empresas(resultado["linhas"])},
                "linhas": resultado["linhas"], "preenchimentos": db.obter_preenchimentos()}
    atual = db.historico_do_lote(id_lote, resultado["tipo"])
    if not atual:  # importação nova: gravação nova, só com as linhas dela
        id_registro = db.gravar_historico({**registro, "tipo": resultado["tipo"], "competencia": resultado["competencia"]})
        return db.obter_historico(id_registro, com_linhas=False)
    # A mesma importação gravada de novo: substitui a gravação dela (mantém o id e a competência). Não pode se ela já
    # tem processos no UAU (antes de recusar, confere na UAU: processo excluído lá libera a linha).
    if _tem_processos_no_uau(atual["id"]):
        raise RegraDeNegocio("Esta importação já tem processos no UAU gerados a partir da gravação dela. Exclua-os no "
                             "UAU (ou confira em Gerar Processos) antes de gravá-la de novo. As outras importações "
                             "do mês não são afetadas.")
    antigas = (db.obter_historico(atual["id"]) or {}).get("linhas") or []
    db.atualizar_historico(atual["id"], registro, [l["NUMERO"] for l in antigas])
    return db.obter_historico(atual["id"], com_linhas=False)


# ---------------------------------------------------------------------------
# IMPORTAÇÃO ENCARGOS: cada empresa usa como peso os salários dela num mês gravado no histórico
# ---------------------------------------------------------------------------
def _salarios_por_empresa(registro: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """Total de salários (sem estagiários) e colaboradores de cada empresa numa gravação de salários."""
    por_empresa: Dict[int, Dict[str, Any]] = {}
    for l in registro.get("linhas", []):
        if l.get("EMPRESA") is None or l.get("_estagiario"):  # estagiários não entram no rateio
            continue
        e = por_empresa.setdefault(int(l["EMPRESA"]), {"salario": 0.0, "colaboradores": set()})
        e["salario"] += l["VALOR"]
        e["colaboradores"].add(l.get("_cpf"))
    return por_empresa


# Base de rateio dos encargos: uma gravação de salários da empresa. Empresa sem nenhum salário gravado no Histórico
# pode usar uma gravação de 13º Salário (decisão de 18/12/2026); com algum salário gravado, só salários.
TIPOS_BASE_RATEIO = ("salario", "decimo_terceiro")


def _opcoes_base_rateio() -> Dict[int, List[Dict[str, Any]]]:
    """{empresa: gravações que podem ser a base de rateio dela}: as de salário com salários dela; sem nenhuma, as de
    13º. Cada opção leva o tipo (salario | decimo_terceiro)."""
    metas = [h for tipo in TIPOS_BASE_RATEIO for h in db.listar_historico(tipo)]
    linhas = db.linhas_das_gravacoes(metas)  # uma consulta só (antes, uma por gravação)
    por_tipo: Dict[str, Dict[int, List[Dict[str, Any]]]] = {t: {} for t in TIPOS_BASE_RATEIO}
    for g in metas:
        for empresa, e in _salarios_por_empresa({"linhas": linhas[g["id"]]}).items():
            por_tipo[g["tipo"]].setdefault(empresa, []).append({
                "id": g["id"], "tipo": g["tipo"], "competencia": g["competencia"], "gravado_em": g["gravado_em"],
                "parcial": not g["resumo"].get("pode_gerar"), "salario": round(e["salario"], 2),
                "colaboradores": len(e["colaboradores"])})
    empresas = set(por_tipo["salario"]) | set(por_tipo["decimo_terceiro"])
    return {emp: por_tipo["salario"].get(emp) or por_tipo["decimo_terceiro"].get(emp, []) for emp in empresas}


def _linhas_base(bases: Dict[str, int]) -> Dict[str, Any]:
    """Linhas de salário (ou de 13º, para empresa sem salário gravado) de cada empresa, tiradas da gravação
    escolhida como base dela. Uma base de 13º deixa de valer quando a empresa passa a ter salário gravado."""
    linhas: List[Dict[str, Any]] = []
    usadas: Dict[str, Dict[str, Any]] = {}
    cache: Dict[int, Optional[Dict[str, Any]]] = {}
    permitidas: Optional[Dict[int, set]] = None
    for empresa, id_base in bases.items():
        if not id_base:
            continue
        if id_base not in cache:
            cache[id_base] = db.obter_historico(id_base)
        registro = cache[id_base]
        if not registro or registro["tipo"] not in TIPOS_BASE_RATEIO:
            continue
        if registro["tipo"] != "salario":
            if permitidas is None:
                permitidas = {emp: {o["id"] for o in ops} for emp, ops in _opcoes_base_rateio().items()}
            if registro["id"] not in permitidas.get(int(empresa), set()):
                continue
        linhas += [l for l in registro["linhas"] if str(l.get("EMPRESA")) == str(empresa)]
        usadas[str(empresa)] = {"id": registro["id"], "tipo": registro["tipo"], "competencia": registro["competencia"]}
    return {"linhas": linhas, "bases": usadas}


def _planejamentos_das_obras(linhas: List[Dict[str, Any]], empresas: set) -> Dict[Tuple[int, str], Optional[Dict[str, Any]]]:
    """Planejamento (UAU) de cada obra dos salários das empresas com guia, para achar o vínculo de cada encargo
    (None = a UAU não respondeu para aquela obra). Consultas em paralelo e com cache."""
    obras = sorted({(int(l["EMPRESA"]), l["OBRA"]) for l in linhas
                    if l.get("EMPRESA") is not None and l.get("OBRA") and int(l["EMPRESA"]) in empresas}, key=str)

    def ler(obra):
        try:
            return uau.planejamento_obra(*obra)
        except uau.ErroUAU:
            return None
    with ThreadPoolExecutor(max_workers=6) as execucao:
        return dict(zip(obras, execucao.map(ler, obras)))


def consultar_encargos() -> Dict[str, Any]:
    guias = db.obter_guias()
    base = _linhas_base(db.obter_bases_encargos())
    vazio = {"bases": base["bases"], "competencia": None, "pendencias": [], "linhas": [], "gravado": None,
             "resumo": {"linhas": 0, "completas": 0, "incompletas": 0, "valor_importado": 0, "pode_gerar": False}}
    if not guias:
        return vazio
    parametros = _parametros_para_motor(db.obter_preenchimentos())
    pagamentos = {emp: {enc: {**p, "vencimento": _data(p.get("vencimento"))} for enc, p in g.items()}
                  for emp, g in db.obter_pagamentos_guias().items()}
    resultado = _serializar_resultado(aplicar_conta_da_empresa(
        processar_encargos(base["linhas"], guias, ENCARGOS, parametros, pagamentos, _planejamentos_das_obras(
            base["linhas"], {int(e) for e in guias})), db.obter_contas_empresas()))
    # Competência dos encargos: a mais recente entre as bases usadas pelas empresas com guia (AAAA-MM; a base da
    # Contabilidade Marka tem sufixo na competência).
    competencias = sorted({str(b["competencia"])[:7] for emp, b in base["bases"].items() if emp in guias})
    competencia = competencias[-1] if competencias else None
    gravacao = _situacao_encargos(competencia, resultado["linhas"]) if competencia else {"gravado": None}
    return {"bases": base["bases"], "competencia": competencia, **resultado, **gravacao}


# Encargos: cada gravação é identificada pelas guias que leva (empresa × encargo). Gravar as mesmas guias de novo
# substitui só aquela gravação; guias diferentes (ex.: SECONCI da empresa 38 depois do SINTRACON da 45) viram outra
# gravação do mês — a base de rateio (salários) é só o peso, não amarra as gravações (decisão de 09/11/2026).
_NOME_ENCARGO = {e["codigo"]: e["nome"] for e in ENCARGOS}


def _guias_das_linhas(linhas: List[Dict[str, Any]]) -> set:
    return {(l.get("EMPRESA"), l.get("ITEMPROCESSO")) for l in linhas}


def _rotulo_guias(guias: set) -> str:
    # Sem a palavra "empresa": a tela já escreve "empresa <rótulo>" no aviso de pagamento em dobro.
    return ", ".join(f"{e} ({_NOME_ENCARGO.get(i, i)})" for e, i in sorted(guias, key=str))


def _situacao_encargos(competencia: str, linhas: List[Dict[str, Any]]) -> Dict[str, Any]:
    """A gravação de encargos do mês com exatamente estas guias (se houver, e se está igual à tela) e as outras
    gravações do mês que já têm alguma destas guias (aviso de pagamento em dobro)."""
    guias, mes = _guias_das_linhas(linhas), str(competencia)[:7]
    gravado, repetidas = None, []
    do_mes = [h for h in db.listar_historico("encargos") if str(h["competencia"])[:7] == mes]
    linhas_do_mes = db.linhas_das_gravacoes(do_mes)
    for h in do_mes:
        delas = _guias_das_linhas(linhas_do_mes[h["id"]])
        if delas == guias and gravado is None:
            gravado = {"id": h["id"], "gravado_em": h["gravado_em"], "igual": h["assinatura"] == _assinatura(linhas)}
        elif delas & guias:
            repetidas.append({"id": h["id"], "gravado_em": h["gravado_em"], "empresas": _rotulo_guias(delas & guias)})
    return {"gravado": gravado, "ja_importadas": repetidas, "empresas": _rotulo_empresas(_empresas(linhas))}


def gravar_encargos() -> Dict[str, Any]:
    resultado = consultar_encargos()
    if not resultado["linhas"]:
        raise RegraDeNegocio("Não há linhas de encargos para gravar. Informe as guias e a base de rateio em Preenchimentos.")
    if not resultado["competencia"]:
        raise RegraDeNegocio("Escolha em Preenchimentos a base de rateio de cada empresa.")
    registro = {
        "assinatura": _assinatura(resultado["linhas"]), "lote_id": None,
        "resumo": {**resultado["resumo"], "empresas": _empresas(resultado["linhas"])}, "linhas": resultado["linhas"],
        "preenchimentos": {**db.obter_preenchimentos(), "guias": db.obter_guias(), "bases": db.obter_bases_encargos(),
                           "pagamentos_guias": db.obter_pagamentos_guias()},
    }
    atual = resultado.get("gravado")
    if not atual:  # guias que ainda não têm gravação neste mês: gravação nova
        competencia = f"{resultado['competencia'][:7]}-{uuid.uuid4().hex[:6]}"
        id_registro = db.gravar_historico({**registro, "tipo": "encargos", "competencia": competencia})
        return db.obter_historico(id_registro, com_linhas=False)
    if _tem_processos_no_uau(atual["id"]):
        raise RegraDeNegocio(f"As guias desta tela (empresa {_rotulo_guias(_guias_das_linhas(resultado['linhas']))}) já foram "
                             "gravadas e têm processos no UAU. Exclua-os no UAU (ou confira em Gerar Processos) antes de "
                             "gravar de novo. Guias de outras empresas ou encargos não são afetadas.")
    antigas = (db.obter_historico(atual["id"]) or {}).get("linhas") or []
    db.atualizar_historico(atual["id"], registro, [l["NUMERO"] for l in antigas])
    return db.obter_historico(atual["id"], com_linhas=False)


def guias_para_preenchimento() -> Dict[str, Any]:
    """Um quadro por empresa: as gravações de salário que têm salários dela (opções de base de rateio; sem nenhuma,
    as de 13º Salário), a base escolhida e as guias já preenchidas."""
    opcoes = _opcoes_base_rateio()
    guias = db.obter_guias()
    bases = db.obter_bases_encargos()
    pagamentos = db.obter_pagamentos_guias()
    # Todas as empresas: as do DE/PARA, as com salário gravado e as com guia já preenchida.
    empresas = set(opcoes) | {int(e) for e in guias} | set(db.empresas_erp_do_depara())
    try:
        nomes = {int(e["Codigo_emp"]): e.get("Desc_emp") for e in uau.consultar("empresas")}
    except uau.ErroUAU:
        nomes = {}
    return {
        "encargos": ENCARGOS,
        "formas_pagamento": FORMAS_PAGAMENTO_GUIA,
        "empresas": [{"empresa": emp, "nome": nomes.get(emp), "opcoes": opcoes.get(emp, []),
                      "base_id": bases.get(str(emp)), "guias": guias.get(str(emp), {}),
                      "pagamentos": pagamentos.get(str(emp), {})} for emp in sorted(empresas)],
    }


def limpar_codigo_pagamento(forma: str, codigo: str) -> str:
    """Código de barras: só os dígitos (código de 44 ou linha digitável de 47/48). Pix copia e cola: o texto como
    veio (sem quebras de linha), começando por 000201 como todo código Pix. Recusa o que não tiver esse formato."""
    codigo = (codigo or "").strip()
    if not forma or not codigo:
        return ""
    if forma == "barras":
        digitos = "".join(c for c in codigo if c.isdigit())
        if len(digitos) not in (44, 47, 48):
            raise RegraDeNegocio(f"Código de barras com {len(digitos)} dígitos: use o código (44) ou a linha digitável "
                                 "(47 ou 48 dígitos).")
        return digitos
    if forma == "pix":
        pix = "".join(codigo.split("\n")).strip()
        if not pix.startswith("000201"):
            raise RegraDeNegocio("O Pix copia e cola deve começar com 000201. Cole o código completo do Pix da guia.")
        return pix
    raise RegraDeNegocio("Forma de pagamento inválida: escolha Código de barras ou Pix.")


def salvar_guias_e_bases(guias: Dict[str, Dict[str, float]], bases: Dict[str, int],
                         pagamentos: Optional[Dict[str, Dict[str, Dict[str, str]]]] = None) -> None:
    """Valida que a base de cada empresa é uma gravação de salários com salários daquela empresa, e o vencimento e o
    código (barras ou Pix) de cada guia. Só guarda pagamento das guias com valor."""
    limpos: Dict[str, Dict[str, Dict[str, str]]] = {}
    if pagamentos is not None:
        for emp, por_encargo in pagamentos.items():
            for enc, p in por_encargo.items():
                if not (guias.get(emp) or {}).get(enc):
                    continue
                nome = next((e["nome"] for e in ENCARGOS if e["id"] == enc), enc)
                try:
                    codigo = limpar_codigo_pagamento(p.get("forma") or "", p.get("codigo") or "")
                except RegraDeNegocio as erro:
                    raise RegraDeNegocio(f"Guia de {nome} da empresa {emp}: {erro}") from None
                if p.get("vencimento") and _data(p["vencimento"]) < date.today():
                    raise RegraDeNegocio(f"Guia de {nome} da empresa {emp}: o vencimento "
                                         f"{_data(p['vencimento']).strftime('%d/%m/%Y')} já passou. Informe hoje ou uma "
                                         "data futura (não se lança pagamento vencido).")
                limpos.setdefault(emp, {})[enc] = {"vencimento": p.get("vencimento") or "",
                                                   "forma": (p.get("forma") or "") if codigo else "", "codigo": codigo}
    opcoes = _opcoes_base_rateio() if any(bases.values()) else {}
    for empresa, id_base in bases.items():
        if not id_base:
            continue
        validas = opcoes.get(int(empresa)) or []
        if int(id_base) not in {o["id"] for o in validas}:
            if validas and validas[0]["tipo"] == "salario" and \
                    (db.obter_historico(int(id_base), com_linhas=False) or {}).get("tipo") == "decimo_terceiro":
                raise RegraDeNegocio(f"A empresa {empresa} tem salário gravado no Histórico: a base de rateio dela "
                                     "precisa ser uma gravação de salários (o 13º só vale para empresa sem salário).")
            raise RegraDeNegocio(f"A base de rateio da empresa {empresa} precisa ser uma gravação de salários dessa "
                                 "empresa (ou de 13º Salário, se ela não tiver salário gravado).")
    sem_base = [emp for emp, valores in guias.items() if any(valores.values()) and not bases.get(emp)]
    if sem_base:
        raise RegraDeNegocio(f"Escolha a base de rateio da(s) empresa(s) {', '.join(sorted(sem_base))} antes de salvar as guias.")
    db.salvar_bases_encargos(bases)
    db.salvar_guias(guias)
    if pagamentos is not None:
        db.salvar_pagamentos_guias(limpos)


# ---------------------------------------------------------------------------
# Validações › Saldo do planejamento
# ---------------------------------------------------------------------------
# Linha que já virou processo no UAU (ou está sendo enviada) já consumiu o saldo: fica fora da conta.
_JA_NO_UAU = ("gerado", "enviando")


def linhas_a_lancar(id_registro: int) -> Dict[str, Any]:
    """Linhas 100% OK da gravação que ainda não viraram processo no UAU, e quantas faltam completar."""
    registro = db.obter_historico(id_registro)
    if registro is None:
        return {"registro": None, "linhas": [], "incompletas": 0}
    return _a_lancar(registro, registro["linhas"], db.processos_da_gravacao(id_registro),
                     db.empresas_das_gravacoes([registro])[id_registro])


def _a_lancar(registro: Dict[str, Any], todas: List[Dict[str, Any]], enviados: Dict[int, Dict[str, Any]],
              empresas: List[Any]) -> Dict[str, Any]:
    rotulo = (f"{_rotulo_gravacao(registro['tipo'], registro['competencia'])} {_mes_ano(registro['competencia'])}"
              f" · empresa {_rotulo_empresas(empresas)}")
    linhas = [{**l, "_gravacao": rotulo} for l in todas
              if l.get("_ok") and (enviados.get(l.get("NUMERO")) or {}).get("situacao") not in _JA_NO_UAU]
    return {"registro": registro, "linhas": linhas, "incompletas": sum(1 for l in todas if not l.get("_ok"))}


def _mes_ano(competencia: Any) -> str:
    partes = str(competencia or "").split("-")
    return f"{partes[1]}/{partes[0]}" if len(partes) >= 2 else str(competencia or "")


def saldo_planejamento(ids: Optional[List[int]] = None, atualizar: bool = False) -> Dict[str, Any]:
    """Saldo do mês de planejamento (UAU) x valor das linhas que ainda vão virar processo, por empresa, obra,
    vínculo e item. ids = gravações do Histórico consideradas (vazio = todas)."""
    gravacoes, linhas = [], []
    # Tudo de uma vez (antes eram quatro consultas por gravação, cada uma lendo a gravação inteira).
    metas = db.listar_historico()
    todas = db.linhas_das_gravacoes(metas)
    enviados = db.processos_das_gravacoes([h["id"] for h in metas])
    empresas = db.empresas_das_gravacoes(metas)
    for h in metas:
        a_lancar = _a_lancar(h, todas[h["id"]], enviados[h["id"]], empresas[h["id"]])
        gravacoes.append({"id": h["id"], "tipo": h["tipo"], "rotulo": ROTULOS_HISTORICO.get(h["tipo"], h["tipo"]),
                          "empresas": _rotulo_empresas(empresas[h["id"]]),
                          "competencia": h["competencia"], "pendentes": len(a_lancar["linhas"]),
                          "valor": round(sum(l.get("VALOR") or 0 for l in a_lancar["linhas"]), 2),
                          "incompletas": a_lancar["incompletas"],
                          "incluida": not ids or h["id"] in ids})
        if not ids or h["id"] in ids:
            linhas += a_lancar["linhas"]
    return {"gravacoes": gravacoes, **_confrontar_saldo(linhas, atualizar)}


def _confrontar_saldo(linhas: List[Dict[str, Any]], atualizar: bool = False) -> Dict[str, Any]:
    destinos, sem_destino = saldo.agrupar(linhas)
    obras = sorted({(chave[0], chave[1]) for chave in destinos})
    planejamentos: Dict[Tuple[int, str], Optional[Dict[str, Any]]] = {}
    erros: List[str] = []

    def ler(obra):
        try:
            return obra, uau.planejamento_obra(obra[0], obra[1], atualizar), None
        except uau.ErroUAU as erro:
            return obra, None, f"Obra {obra[1]} (empresa {obra[0]}): {erro}"

    with ThreadPoolExecutor(max_workers=4) as executor:  # uma consulta de planejamento por obra, em paralelo
        for obra, plano, erro in executor.map(ler, obras):
            planejamentos[obra] = plano
            if erro:
                erros.append(erro)
    registros = saldo.confrontar(destinos, planejamentos)
    faltando = [r for r in registros if r["falta"]]
    return {
        "destinos": registros,
        "erros": erros,
        "resumo": {
            "destinos": len(registros), "sem_saldo": len(faltando),
            "falta_total": round(sum(r["falta"] for r in faltando), 2),
            "necessario": round(sum(r["necessario"] for r in registros), 2),
            "linhas": sum(r["linhas"] for r in registros),
            "sem_destino": len(sem_destino), "valor_sem_destino": round(sum(l.get("VALOR") or 0 for l in sem_destino), 2),
            "sem_consulta": sum(1 for r in registros if r["situacao"] == "sem_consulta"),
        },
    }


def saldo_da_importacao(resultado: Optional[Dict[str, Any]], atualizar: bool = False) -> Dict[str, Any]:
    """Sinal de saldo do planejamento para a tela de IMPORTAÇÃO (a validação completa fica em Validações): só as
    linhas desta importação. Ainda não gravada: as linhas 100% OK. Gravada e igual: as linhas da gravação dela que
    ainda não viraram processo (as já enviadas já consumiram o saldo no UAU). "faltando" traz cada vínculo sem verba
    suficiente, para o usuário inserir no planejamento antes mesmo de gravar."""
    if resultado is None:
        raise RegraDeNegocio("Importação não encontrada.")
    gravado = resultado.get("gravado")
    if gravado and gravado.get("igual"):
        linhas = linhas_a_lancar(gravado["id"])["linhas"]
    else:
        linhas = [l for l in resultado["linhas"] if l.get("_ok")]
    saldo_atual = _confrontar_saldo(linhas, atualizar)
    return {"resumo": saldo_atual["resumo"], "erros": saldo_atual["erros"],
            "faltando": [{k: v for k, v in r.items() if k != "gravacoes"} for r in saldo_atual["destinos"] if r["falta"]]}


def saldo_do_lote(id_lote: str, atualizar: bool = False) -> Dict[str, Any]:
    return saldo_da_importacao(_resultado_do_lote(id_lote), atualizar)


def saldo_dos_encargos(atualizar: bool = False) -> Dict[str, Any]:
    return saldo_da_importacao(consultar_encargos(), atualizar)


def saldo_da_gravacao(id_registro: int, numeros: Optional[List[int]] = None) -> Dict[str, Any]:
    """Conferência antes do Gerar Processos: só as linhas desta gravação que ainda vão para o UAU
    (ou só as linhas informadas)."""
    a_lancar = linhas_a_lancar(id_registro)
    if a_lancar["registro"] is None:
        raise RegraDeNegocio("Gravação não encontrada no histórico.")
    linhas = [l for l in a_lancar["linhas"] if not numeros or l.get("NUMERO") in numeros]
    return _confrontar_saldo(linhas)


# ---------------------------------------------------------------------------
# Histórico
# ---------------------------------------------------------------------------
ROTULOS_HISTORICO = {"salario": "Salários", "adiantamento": "Adiantamento", "decimo_terceiro": "13º Salário",
                     "consignado": "Consignado", "encargos": "Encargos", "beneficio": "Benefício admissional"}


def _rotulo_gravacao(tipo: str, competencia: Any) -> str:
    rotulo = ROTULOS_HISTORICO.get(tipo, tipo)
    fonte = fonte_da_competencia(competencia)
    return f"{rotulo} · {fonte.capitalize()}" if fonte else rotulo


def resumo_historico(id_registro: int) -> Optional[Dict[str, Any]]:
    """Painel de uma gravação: totais e agrupamentos por empresa, obra, cargo e ITEMPROCESSO."""
    registro = db.obter_historico(id_registro)
    if registro is None:
        return None
    linhas = registro["linhas"]
    try:
        nomes_empresa = {int(e["Codigo_emp"]): e.get("Desc_emp") for e in uau.consultar("empresas")}
    except uau.ErroUAU:
        nomes_empresa = {}

    def agrupar(chave, rotulo):
        grupos: Dict[Any, Dict[str, Any]] = {}
        for l in linhas:
            k = chave(l)
            g = grupos.setdefault(k, {"rotulo": rotulo(l), "valor": 0.0, "linhas": 0, "pessoas": set()})
            g["valor"] += l.get("VALOR") or 0
            g["linhas"] += 1
            if l.get("_cpf"):
                g["pessoas"].add(l["_cpf"])
        return sorted(({"rotulo": g["rotulo"], "valor": round(g["valor"], 2), "linhas": g["linhas"],
                        "pessoas": len(g["pessoas"])} for g in grupos.values()), key=lambda g: -g["valor"])

    def rotulo_empresa(l):
        emp = l.get("EMPRESA")
        return f"{emp} – {nomes_empresa.get(int(emp), '')}".strip(" –") if emp is not None else "Sem empresa"

    def rotulo_obra(l):
        if not l.get("OBRA"):
            return f"{l['EMPRESA']} – sem obra no DE/PARA" if l.get("EMPRESA") is not None else "Sem empresa e sem obra"
        return " – ".join(str(p) for p in (l.get("EMPRESA"), l.get("OBRA"), l.get("_descricao_obra")) if p)

    total = round(sum(l.get("VALOR") or 0 for l in linhas), 2)
    pessoas = {l["_cpf"] for l in linhas if l.get("_cpf")}
    return {
        "id": registro["id"], "tipo": registro["tipo"], "competencia": registro["competencia"],
        "gravado_em": registro["gravado_em"], "parcial": not registro["resumo"].get("pode_gerar"),
        "totais": {"valor": total, "linhas": len(linhas), "pessoas": len(pessoas),
                   "empresas": len({l.get("EMPRESA") for l in linhas if l.get("EMPRESA") is not None}),
                   "obras": len({(l.get("EMPRESA"), l.get("OBRA")) for l in linhas if l.get("OBRA")}),
                   "incompletas": sum(1 for l in linhas if not l.get("_ok"))},
        "por_empresa": agrupar(lambda l: l.get("EMPRESA"), rotulo_empresa),
        "por_obra": agrupar(lambda l: (l.get("EMPRESA"), l.get("OBRA")), rotulo_obra),
        "por_cargo": agrupar(lambda l: l.get("_cargo") or "", lambda l: l.get("_cargo") or "Cargo não registrado"),
        "por_tipo": agrupar(lambda l: l.get("ITEMPROCESSO"),
                            lambda l: " – ".join(p for p in (l.get("ITEMPROCESSO"), l.get("_tipo") if registro["tipo"] != "encargos"
                                                             else l.get("NOMINALCHEQUE")) if p) or "Sem ITEMPROCESSO"),
    }


def arquivo_do_historico(id_registro: int) -> Path:
    registro = db.obter_historico(id_registro)
    if registro is None:
        raise RegraDeNegocio("Gravação não encontrada no histórico.")
    nome = {"salario": "SALARIOS", "adiantamento": "ADIANTAMENTO", "decimo_terceiro": "13_SALARIO",
            "consignado": "CONSIGNADO", "encargos": "ENCARGOS", "beneficio": "BENEFICIO_ADMISSIONAL"}.get(registro["tipo"], registro["tipo"].upper())
    if fonte_da_competencia(registro["competencia"]):
        nome += "_" + fonte_da_competencia(registro["competencia"]).upper()
    # Só as linhas 100% OK vão para o arquivo; a numeração é refeita em sequência (1..N).
    linhas_ok = [dict(l) for l in registro["linhas"] if l.get("_ok")]
    if not linhas_ok:
        raise RegraDeNegocio("Nenhuma linha 100% OK nesta gravação para extrair.")
    for numero, linha in enumerate(linhas_ok, start=1):
        linha["NUMERO"] = numero
    saida = DATA_DIR / "saida" / f"IMPORTACAO_{nome}_{registro['competencia']}_{registro['id']}.xlsx"
    return gerar_importacao(_linhas_para_exportacao(linhas_ok), saida)


def _linhas_para_exportacao(linhas_serializadas):
    """Reconverte datas ISO para objetos date antes de escrever a planilha."""
    convertidas = []
    for linha in linhas_serializadas:
        nova = dict(linha)
        for campo in ("VENCIMENTO", "MESPL", "DTDOCFISCAL"):
            nova[campo] = _data(nova.get(campo))
        convertidas.append(nova)
    return convertidas


def importar_depara(caminho: Path) -> Dict[str, int]:
    dados = ler_depara_template(str(caminho))
    return db.importar_depara(dados["obras"], dados["cargos"])


def salvar_upload(arquivo, pasta: Path) -> Path:
    """Grava um UploadFile em disco temporário dentro da pasta indicada."""
    pasta.mkdir(parents=True, exist_ok=True)
    sufixo = Path(arquivo.filename or "arquivo.xlsx").suffix or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, dir=pasta, suffix=sufixo) as destino:
        shutil.copyfileobj(arquivo.file, destino)
        return Path(destino.name)
