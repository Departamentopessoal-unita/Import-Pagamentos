"""Conexão de leitura com a API UAU (Swagger).

Regras:
- As credenciais são lidas em tempo de execução (variáveis de ambiente na versão publicada; arquivo de acesso da
  pasta 06 no computador local). Nunca são copiadas para o sistema,
  gravadas em banco, enviadas ao navegador ou escritas em log.
- Somente rotas de consulta são permitidas (Consultar, Obter, Buscar, Exportar, Retornar, Listar).
- O token de sessão vale por 59 minutos e é guardado somente em memória.
"""
import base64
import contextvars
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import ACESSO_UAU_PATH, BASE_DIR

CHAVES_OBRIGATORIAS = ("UAU_BASE_URL", "UAU_INTEGRATION_TOKEN", "UAU_LOGIN", "UAU_PASSWORD")
PREFIXOS_LEITURA = ("Consultar", "Obter", "Buscar", "Exportar", "Retornar", "Listar")
VALIDADE_SESSAO_SEGUNDOS = 59 * 60
VALIDADE_CACHE_SEGUNDOS = 30 * 60
TIMEOUT_SEGUNDOS = 120

_trava = threading.Lock()
_sessao: Dict[str, Any] = {"token": None, "expira": 0.0}
_cache: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}


class ErroUAU(Exception):
    """Erro de conexão ou de resposta da UAU. A mensagem nunca contém credenciais."""


class ErroTransitorio(ErroUAU):
    """UAU indisponível ou sobrecarregada (HTTP 502/503/504, deadlock no banco dela, conexão caída). Vale tentar de
    novo depois de alguns segundos. incerto=True: a escrita pode ter sido gravada antes da falha (conferir antes de
    repetir, senão o processo duplica)."""

    def __init__(self, mensagem: str, incerto: bool):
        super().__init__(mensagem)
        self.incerto = incerto


class _ErroConexao(ErroUAU):
    """Falha de rede (conexão recusada, caída no meio ou tempo esgotado)."""


class _ErroHttp(Exception):
    def __init__(self, status: int, texto: str):
        super().__init__(status)
        self.status = status
        self.texto = texto


HTTP_INDISPONIVEL = (502, 503, 504)
# Esperas entre as tentativas quando a UAU está indisponível (segundos).
ESPERAS_INDISPONIVEL = (5, 15, 30)
# Uma escrita por vez na UAU: chamadas simultâneas de GerarProcesso travam o banco dela (deadlock) e derrubam o
# serviço (HTTP 503).
_trava_escrita = threading.Lock()


def _deadlock(texto: str) -> bool:
    return "deadlock" in texto.lower()


# ---------------------------------------------------------------------------
# Arquivo de acesso
# ---------------------------------------------------------------------------
def acesso_do_ambiente() -> Optional[Dict[str, str]]:
    """Credenciais pelas variáveis de ambiente (versão publicada: painel da Vercel). None se faltar alguma."""
    valores = {}
    for chave in CHAVES_OBRIGATORIAS:
        valor = os.environ.get(chave, "").strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "'\"":
            valor = valor[1:-1].strip()  # colado com as aspas do arquivo da pasta 06
        valores[chave] = valor
    if not all(valores.values()):
        return None
    # Valor colado com mais de uma linha do arquivo (ex.: endereço + a linha do token): erro claro, sem mostrar valores.
    quebradas = [c for c, v in valores.items() if any(ch in v for ch in "\r\n\t") or (c != "UAU_PASSWORD" and " " in v)]
    if quebradas:
        raise ErroUAU("Variável(is) da UAU com quebra de linha ou espaço no valor (" + ", ".join(quebradas) + "). "
                      "Na Vercel, edite cada uma e deixe só o valor, numa linha, sem aspas.")
    return valores


def ler_acesso(caminho: Path = ACESSO_UAU_PATH) -> Dict[str, str]:
    """Credenciais da API UAU. Na versão publicada vêm das variáveis de ambiente; no computador local, do arquivo
    da pasta '06 - Informações de Acesso' (KEY=VALUE, sem as aspas que envolvem cada valor)."""
    if caminho == ACESSO_UAU_PATH:
        do_ambiente = acesso_do_ambiente()
        if do_ambiente:
            return do_ambiente
    if BASE_DIR.resolve() in caminho.resolve().parents:
        raise ErroUAU("O arquivo de acesso não pode ficar dentro da pasta do sistema.")
    if not caminho.is_file():
        raise ErroUAU("Arquivo de acesso à API não encontrado. Confira a pasta '06 - Informações de Acesso'.")

    valores: Dict[str, str] = {}
    for linha in caminho.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "'\"":
            valor = valor[1:-1]
        valores[chave.strip()] = valor

    faltando = [chave for chave in CHAVES_OBRIGATORIAS if not valores.get(chave)]
    if faltando:
        raise ErroUAU("Arquivo de acesso incompleto. Faltam: " + ", ".join(faltando) + ".")
    return valores


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def _post(url: str, cabecalhos: Dict[str, str], corpo: Any) -> str:
    dados = json.dumps(corpo).encode("utf-8")
    requisicao = urllib.request.Request(
        url, data=dados, method="POST",
        headers={**cabecalhos, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(requisicao, timeout=TIMEOUT_SEGUNDOS, context=ssl.create_default_context()) as r:
            return r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as erro:
        texto = erro.read().decode("utf-8", errors="replace")[:4000]  # validação do XSD lista vários erros
        raise _ErroHttp(erro.code, texto) from None
    except (urllib.error.URLError, OSError) as erro:
        motivo = getattr(erro, "reason", erro)
        raise _ErroConexao(f"Não foi possível conectar na API UAU ({str(motivo)[:160]}).") from None


# ---------------------------------------------------------------------------
# Sessão
# ---------------------------------------------------------------------------
def _autenticar(acesso: Dict[str, str]) -> str:
    url = acesso["UAU_BASE_URL"].rstrip("/") + "/api/v1.0/Autenticador/AutenticarUsuario"
    cabecalhos = {"X-INTEGRATION-Authorization": acesso["UAU_INTEGRATION_TOKEN"]}
    try:
        resposta = _post(url, cabecalhos, {"Login": acesso["UAU_LOGIN"], "Senha": acesso["UAU_PASSWORD"]})
    except _ErroHttp as erro:
        raise ErroUAU(
            f"Login recusado pela UAU (HTTP {erro.status}). Confira usuário, senha e token de integração."
        ) from None
    token = resposta.strip().strip('"')
    if not token:
        raise ErroUAU("A UAU não devolveu token de sessão.")
    return token


def _token_sessao(acesso: Dict[str, str], renovar: bool = False) -> str:
    with _trava:
        agora = time.time()
        if renovar or not _sessao["token"] or agora >= _sessao["expira"]:
            _sessao["token"] = _autenticar(acesso)
            _sessao["expira"] = agora + VALIDADE_SESSAO_SEGUNDOS
        return _sessao["token"]


def testar_conexao() -> None:
    """Faz um novo login na UAU. Levanta ErroUAU se o acesso falhar."""
    _token_sessao(ler_acesso(), renovar=True)


# ---------------------------------------------------------------------------
# Chamada de rotas
# ---------------------------------------------------------------------------
def _linha_de_tipos(linha: Any) -> bool:
    return isinstance(linha, dict) and any(
        isinstance(v, str) and v.startswith(("System.", "mscorlib")) for v in linha.values()
    )


def _limpar(valor: Any) -> Any:
    if isinstance(valor, dict):
        return {chave: _limpar(v) for chave, v in valor.items()}
    if isinstance(valor, list):
        return [_limpar(v) for v in valor]
    if isinstance(valor, str) and valor == "null":
        return None
    return valor


def normalizar_resposta(dados: Any) -> List[Dict[str, Any]]:
    """Converte a resposta da UAU em lista de registros.

    A UAU devolve lista simples ou DataSet ([{MyTable: [linhaDeTipos, ...linhas]}]; algumas rotas usam Table1).
    """
    tabela = next((k for k in ("MyTable", "Table1") if isinstance(dados, list) and dados
                   and isinstance(dados[0], dict) and k in dados[0]), None)
    if tabela:
        linhas = dados[0].get(tabela) or []
        if linhas and _linha_de_tipos(linhas[0]):
            linhas = linhas[1:]
        dados = linhas
    if not isinstance(dados, list):
        raise ErroUAU("Resposta inesperada da UAU.")
    return _limpar(dados)


def chamar(rota: str, corpo: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Chama uma rota de consulta. Ex.: 'Empresa/ObterEmpresasAtivas'."""
    _, _, metodo = rota.partition("/")
    if not metodo or not metodo.startswith(PREFIXOS_LEITURA):
        raise ErroUAU(f"Rota '{rota}' bloqueada: este sistema faz somente consultas (a única escrita é gerar_processo).")

    acesso = ler_acesso()
    url = acesso["UAU_BASE_URL"].rstrip("/") + f"/api/v1.0/{rota}"

    # Consulta não grava nada: com a UAU indisponível (503, deadlock, conexão caída) espera e repete.
    esperas = list(ESPERAS_INDISPONIVEL)
    renovar = False
    while True:
        token = _token_sessao(acesso, renovar=renovar)
        cabecalhos = {"X-INTEGRATION-Authorization": acesso["UAU_INTEGRATION_TOKEN"], "Authorization": token}
        try:
            resposta = _post(url, cabecalhos, corpo or {})
        except _ErroConexao as erro:
            if esperas:
                time.sleep(esperas.pop(0))
                continue
            raise ErroTransitorio(str(erro), incerto=False) from None
        except _ErroHttp as erro:
            if erro.status == 401:
                sem_acesso = any(palavra in erro.texto.lower() for palavra in ("acesso", "permiss"))
                if sem_acesso:
                    raise ErroUAU(f"O usuário da UAU não tem acesso a esta consulta: {erro.texto[:300]}") from None
                if not renovar:
                    renovar = True
                    continue  # token vencido: novo login e repete uma vez
            elif erro.status in HTTP_INDISPONIVEL or _deadlock(erro.texto):
                if esperas:
                    time.sleep(esperas.pop(0))
                    continue
                raise ErroTransitorio(f"A UAU está indisponível no momento (consulta '{rota}', HTTP {erro.status}). "
                                      "Tente de novo em alguns minutos.", incerto=False) from None
            raise ErroUAU(f"A UAU recusou a consulta '{rota}' (HTTP {erro.status}).") from None
        try:
            dados = json.loads(resposta)
        except ValueError:
            raise ErroUAU(f"Resposta inesperada da UAU na consulta '{rota}'.") from None
        return normalizar_resposta(dados)


def _mensagem_uau(texto: str) -> str:
    """Mensagem legível de um erro da UAU (ResponseHandler: Mensagem / Descricao)."""
    try:
        dados = json.loads(texto)
    except ValueError:
        return texto.strip()[:1500]
    if isinstance(dados, list):  # lista de erros de validação: [{Detalhe, Mensagem, Descricao}, ...]
        return " · ".join(dict.fromkeys(str(d.get("Mensagem") or d) for d in dados if d))[:1500] or texto[:1500]
    if isinstance(dados, dict):  # a validação do XSD vem inteira em Descricao (vários erros, linha a linha)
        partes = [" ".join(str(dados.get(k)).split()) for k in ("Mensagem", "Descricao", "Message") if dados.get(k)]
        return " · ".join(dict.fromkeys(partes))[:1500] or texto[:1500]
    return str(dados)[:1500]


_caps: Dict[str, Tuple[float, Optional[str]]] = {}


def cap_dos_insumos(codigos: List[str]) -> Dict[str, Optional[str]]:
    """CAP de cada insumo no cadastro da UAU (InsumosGeral/ConsultarInsumosGeral, cache de 30 min).
    patrimonio/item_manutencao = 2 ("não filtrar"): sem isso a UAU deixa de fora parte dos insumos."""
    agora = time.time()
    resultado: Dict[str, Optional[str]] = {}
    for codigo in sorted({str(c).strip().upper() for c in codigos if c}):
        if codigo in _caps and agora - _caps[codigo][0] < VALIDADE_CACHE_SEGUNDOS and _vale(_caps[codigo][0]):
            resultado[codigo] = _caps[codigo][1]
            continue
        registros = chamar("InsumosGeral/ConsultarInsumosGeral",
                           {"codigo_insumo": codigo, "patrimonio": 2, "item_manutencao": 2})
        cap = next((str(r.get("Cap_ins") or "").strip() or None for r in registros
                    if str(r.get("Cod_ins") or "").strip().upper() == codigo), None)
        _caps[codigo] = (agora, cap)
        resultado[codigo] = cap
    return resultado


# Únicas escritas no UAU: gerar o processo de pagamento e completá-lo (documento fiscal e observação).
ROTAS_ESCRITA = ("ProcessoPagamento/GerarProcesso", "ProcessoPagamento/GerarNotaFiscal", "ProcessoPagamento/ManutencaoProcesso",
                 "ProcessoPagamento/IntegrarProcessoPagamentoUAUWS")


def integrar_processo_xml(xml: str) -> Dict[str, Any]:
    """ProcessoPagamento/IntegrarProcessoPagamentoUAUWS: integração por XML (mesmo mecanismo da customização).
    Devolve {sucesso, mensagem}; integração recusada pela UAU (sucesso falso) vira ErroUAU com a mensagem."""
    resposta = _escrever("ProcessoPagamento/IntegrarProcessoPagamentoUAUWS", {"xml_proc": xml})
    valores = {k.lower(): v for k, v in (resposta or {}).items()}
    sucesso = next((v for k, v in valores.items() if "sucesso" in k), None)
    mensagem = str(next((v for k, v in valores.items() if "mensagem" in k), "") or valores.get("resposta") or "").strip()
    if sucesso is False or (isinstance(sucesso, str) and sucesso.lower() == "false"):
        raise ErroUAU(f"UAU recusou a integração: {mensagem or 'sem mensagem'}")
    return {"sucesso": bool(sucesso) if sucesso is not None else None, "mensagem": mensagem}


def gerar_processo(corpo: Dict[str, Any]) -> Dict[str, Any]:
    """ProcessoPagamento/GerarProcesso (um processo de pagamento por chamada); devolve o ProcessoPagamento."""
    return _escrever("ProcessoPagamento/GerarProcesso", corpo)


def gerar_nota_fiscal(corpo: Dict[str, Any]) -> Dict[str, Any]:
    """ProcessoPagamento/GerarNotaFiscal: documento fiscal vinculado a um processo já gerado."""
    return _escrever("ProcessoPagamento/GerarNotaFiscal", corpo)


def manutencao_processo(corpo: Dict[str, Any]) -> Dict[str, Any]:
    """ProcessoPagamento/ManutencaoProcesso: ajusta dados da parcela (ex.: observação do pagamento)."""
    return _escrever("ProcessoPagamento/ManutencaoProcesso", corpo)


def _escrever(rota: str, corpo: Dict[str, Any]) -> Dict[str, Any]:
    """Chamada de escrita (só as rotas de ROTAS_ESCRITA). Erros viram ErroUAU com a mensagem da UAU."""
    if rota not in ROTAS_ESCRITA:
        raise ErroUAU(f"Rota '{rota}' bloqueada: escrita não permitida.")
    acesso = ler_acesso()
    url = acesso["UAU_BASE_URL"].rstrip("/") + f"/api/v1.0/{rota}"
    esperas = list(ESPERAS_INDISPONIVEL)
    renovar = False
    while True:
        token = _token_sessao(acesso, renovar=renovar)
        cabecalhos = {"X-INTEGRATION-Authorization": acesso["UAU_INTEGRATION_TOKEN"], "Authorization": token}
        try:
            with _trava_escrita:
                resposta = _post(url, cabecalhos, corpo)
        except _ErroConexao as erro:
            # A conexão caiu sem resposta: a UAU pode ter gravado. Não repete aqui (quem chamou confere antes).
            raise ErroTransitorio(f"{erro} A UAU pode ter gravado mesmo assim: conferir antes de enviar de novo.",
                                  incerto=True) from None
        except _ErroHttp as erro:
            # 401 por sessão vencida: o processo não foi criado, então é seguro logar de novo e repetir uma vez.
            if erro.status == 401 and not renovar and not any(p in erro.texto.lower() for p in ("acesso", "permiss")):
                renovar = True
                continue
            # 502/503: o servidor da UAU recusou antes de processar (serviço fora do ar ou sobrecarregado): espera e repete.
            if erro.status in (502, 503):
                if esperas:
                    time.sleep(esperas.pop(0))
                    continue
                raise ErroTransitorio(f"A UAU está fora do ar ou sobrecarregada (HTTP {erro.status}, Service Unavailable). "
                                      "Nada foi gravado; tente de novo em alguns minutos.", incerto=False) from None
            # 504 (tempo esgotado no servidor) e deadlock: a gravação pode ter acontecido em parte.
            if erro.status == 504 or _deadlock(erro.texto):
                motivo = ("o banco da UAU travou com outra operação ao mesmo tempo (deadlock)" if _deadlock(erro.texto)
                          else "o servidor da UAU demorou demais para responder (HTTP 504)")
                raise ErroTransitorio(f"UAU recusou: {motivo}.", incerto=True) from None
            raise ErroUAU(f"UAU recusou (HTTP {erro.status}): {_mensagem_uau(erro.texto)}") from None
        try:
            dados = json.loads(resposta)
        except ValueError:
            if rota != "ProcessoPagamento/GerarProcesso":  # nota/manutenção podem responder só um texto de sucesso
                return {"resposta": resposta.strip()[:300]}
            raise ErroUAU("Resposta inesperada da UAU ao gerar o processo.") from None
        if isinstance(dados, list) and dados and isinstance(dados[0], dict):
            dados = dados[0]
        return dados if isinstance(dados, dict) else {"resposta": dados}


# ---------------------------------------------------------------------------
# Consultas do módulo Informações ERP
# ---------------------------------------------------------------------------
class ConsultaNaoConfigurada(ErroUAU):
    """Consulta do menu existe, mas os parâmetros da rota ainda não foram definidos."""


class ConsultaInvalida(ErroUAU):
    """Parâmetros da consulta ausentes ou inválidos (erro do pedido, não da UAU)."""


def _inteiro(parametros: Dict[str, Any], chave: str) -> int:
    try:
        return int(parametros[chave])
    except (KeyError, TypeError, ValueError):
        raise ConsultaInvalida(f"Informe o código da empresa ({chave}).") from None


def _corpo_obras(parametros: Dict[str, Any]) -> Dict[str, Any]:
    return {"empresa": _inteiro(parametros, "empresa")}


def _corpo_pessoas(_parametros: Dict[str, Any]) -> Dict[str, Any]:
    # Condição sempre verdadeira: traz todas as pessoas. Campo de texto livre não é aceito
    # porque a condição é um WHERE enviado diretamente ao ERP.
    return {"condicaoConsultarPessoa": "1 = 1"}


# Campos devolvidos ao navegador, por consulta. Quando a consulta está listada aqui, só estes
# campos entram na resposta (a senha de login nunca sai do servidor).
CAMPOS_PERMITIDOS: Dict[str, List[str]] = {"colaboradores": ["CodigoPessoa", "NomePessoa", "CpfPessoa"]}

# Consultas liberadas no menu Informações ERP. Só estas rotas podem ser chamadas pelo sistema.
# corpo=None significa que os parâmetros da rota ainda precisam ser definidos.
CONSULTAS: Dict[str, Dict[str, Any]] = {
    "empresas": {"rota": "Empresa/ObterEmpresasAtivas", "corpo": lambda _p: {}},
    "obras": {"rota": "Obras/ObterObrasAtivas", "corpo": _corpo_obras},
    "colaboradores": {"rota": "Pessoas/ConsultarPessoasPorCondicao", "corpo": _corpo_pessoas},
}


# Cache dos cadastros (empresas, obras, pessoas): depois de VALIDADE_CACHE_SEGUNDOS a tela recebe na hora o que já
# está em memória e a UAU é consultada de novo em segundo plano (a tela não espera). Só acima da idade máxima a
# consulta volta a ser feita na hora.
IDADE_MAXIMA_CACHE_SEGUNDOS = 12 * 60 * 60
_trava_cache = threading.Lock()
_atualizando: set = set()


def _atualizar_em_segundo_plano(chave: Any, buscar: Callable[[], Any], guardar: Callable[[Any], None]) -> None:
    with _trava_cache:
        if chave in _atualizando:
            return
        _atualizando.add(chave)

    def rodar() -> None:
        try:
            guardar(buscar())
        except ErroUAU:
            pass  # UAU indisponível: continua valendo o que está em memória
        finally:
            with _trava_cache:
                _atualizando.discard(chave)

    threading.Thread(target=rodar, daemon=True, name=f"uau-cache-{chave}").start()


_travas_chave: Dict[Any, threading.Lock] = {}


def _trava_da(chave: Any) -> threading.Lock:
    with _trava_cache:
        return _travas_chave.setdefault(chave, threading.Lock())


def sem_segundo_plano() -> bool:
    """Versão publicada (Vercel): nada roda depois da resposta, então não há atualização em segundo plano. O cache
    em memória vale só para a instância; o compartilhado fica no banco (tabela uau_cache)."""
    from . import db
    return db.POSTGRES


def _chave_texto(chave: Tuple[str, str]) -> str:
    return f"{chave[0]}|{chave[1]}"


# "Atualizar dados da UAU": descarta tudo que foi guardado antes deste momento. Na versão publicada o momento fica no
# banco, para valer em todas as instâncias da Vercel (cada uma tem a sua memória); é relido a cada 15 s no máximo.
CHAVE_LIMPEZA = "uau_cache_limpo_em"
_limpeza = {"momento": 0.0, "lido_em": 0.0}


def _limpo_em() -> float:
    if not sem_segundo_plano():
        return _limpeza["momento"]
    agora = time.time()
    if agora - _limpeza["lido_em"] > 15:
        from . import db
        _limpeza["momento"] = float(db.obter_config(CHAVE_LIMPEZA) or 0)
        _limpeza["lido_em"] = agora
    return _limpeza["momento"]


def _vale(momento: float) -> bool:
    """O valor guardado nesse momento ainda vale (não foi descartado por "Atualizar dados da UAU")."""
    return momento >= _limpo_em()


def esquecer_cache() -> None:
    """Descarta o que foi guardado da UAU (planejamento, obras, empresas, pessoas e CAP dos insumos): as próximas
    telas consultam a UAU de novo. Usado depois de cadastrar algo no ERP (ex.: um vínculo no planejamento)."""
    agora = time.time()
    with _trava_cache:
        _cache.clear()
        _pessoas.clear()
        _caps.clear()
    _limpeza.update(momento=agora, lido_em=agora)
    if sem_segundo_plano():
        from . import db
        db.cache_uau_limpar()
        db._salvar_config(CHAVE_LIMPEZA, agora)


# Renovação pedida pelo navegador (versão publicada, onde nada roda depois da resposta): o middleware abre a lista
# da chamada; o que venceu e foi respondido com o guardado entra nela e volta no cabeçalho X-Uau-Renovar; a tela
# chama /api/uau/renovar com essas chaves, sem esperar. Fora de uma chamada (lista None) o vencido é lido na hora.
_a_renovar: contextvars.ContextVar = contextvars.ContextVar("uau_a_renovar", default=None)
CABECALHO_RENOVAR = "X-Uau-Renovar"
MAXIMO_RENOVAR = 120


def _chave_renovavel(chave: Tuple[str, str]) -> bool:
    nome, parametros = chave
    return nome == "planejamento_obra" or nome in CONSULTAS


def abrir_renovacao() -> Any:
    return _a_renovar.set([])


def fechar_renovacao(marca: Any) -> Optional[str]:
    """Fecha a lista da chamada e devolve o valor do cabeçalho X-Uau-Renovar (ou None)."""
    pendentes = _a_renovar.get() or []
    _a_renovar.reset(marca)
    if not pendentes:
        return None
    unicas = list(dict.fromkeys(pendentes))[:MAXIMO_RENOVAR]
    texto = json.dumps([list(c) for c in unicas], separators=(",", ":"))
    return base64.urlsafe_b64encode(texto.encode("utf-8")).decode("ascii")


def em_paralelo_com_contexto(funcao: Callable[[Any], Any], itens: List[Any], max_workers: int) -> List[Any]:
    """ThreadPoolExecutor.map que leva o contexto da chamada (a lista de renovação) para cada thread."""
    contextos = [contextvars.copy_context() for _ in itens]
    with ThreadPoolExecutor(max_workers=max_workers) as execucao:
        return list(execucao.map(lambda par: par[0].run(funcao, par[1]), zip(contextos, itens)))


def renovar(valor_cabecalho: str) -> int:
    """Lê de novo na UAU as consultas listadas no cabeçalho X-Uau-Renovar e grava no cache. Só aceita as chaves que
    o próprio sistema gera (planejamento de obra e as consultas de CONSULTAS); todas são de leitura."""
    try:
        chaves = json.loads(base64.urlsafe_b64decode(valor_cabecalho.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeError):
        raise ConsultaInvalida("Lista de renovação inválida.") from None
    if not isinstance(chaves, list):
        raise ConsultaInvalida("Lista de renovação inválida.")
    tarefas: List[Callable[[], Any]] = []
    for item in chaves[:MAXIMO_RENOVAR]:
        if not (isinstance(item, list) and len(item) == 2 and all(isinstance(x, str) for x in item)):
            continue
        nome, parametros = item
        if nome == "planejamento_obra":
            empresa, _, obra = parametros.partition("|")
            if empresa.isdigit() and obra.strip() and len(obra) <= 20:
                tarefas.append(lambda e=int(empresa), o=obra.strip(): planejamento_obra(e, o, atualizar=True))
        elif nome == "obras" and parametros == "*":  # uma consulta traz as obras de todas as empresas
            tarefas.append(lambda: consultar("obras", {"empresa": "1"}, atualizar=True))
        elif nome in CONSULTAS and nome != "obras":
            try:
                filtros = json.loads(parametros)
            except ValueError:
                continue
            if isinstance(filtros, dict) and all(isinstance(v, str) for v in filtros.values()):
                tarefas.append(lambda n=nome, f=filtros: consultar(n, f, atualizar=True))

    def rodar(tarefa: Callable[[], Any]) -> bool:
        try:
            tarefa()
            return True
        except ErroUAU:
            return False  # UAU fora: continua valendo o guardado

    with ThreadPoolExecutor(max_workers=6) as execucao:
        return sum(execucao.map(rodar, tarefas))


def _com_cache(chave: Tuple[str, str], buscar: Callable[[], Any], atualizar: bool = False,
               idade_maxima: float = IDADE_MAXIMA_CACHE_SEGUNDOS, renovar_como: Optional[Tuple[str, str]] = None) -> Any:
    """Valor da consulta pelo cache (ver IDADE_MAXIMA_CACHE_SEGUNDOS). atualizar=True consulta na hora.
    Versão publicada: o cache também fica no banco e, vencido, é atualizado na hora (sem segundo plano); se a UAU
    não responder, vale o que está guardado até a idade máxima."""
    from . import db
    publicado = sem_segundo_plano()
    guardado = _cache.get(chave)
    if guardado and not _vale(guardado[0]):  # outra instância clicou em "Atualizar dados da UAU"
        guardado = None
    if guardado is None and publicado and not atualizar:
        guardado = db.cache_uau_ler([_chave_texto(chave)]).get(_chave_texto(chave))
        if guardado:
            _cache[chave] = guardado
    idade = time.time() - guardado[0] if guardado else None
    if guardado and not atualizar and idade < idade_maxima:
        if idade < VALIDADE_CACHE_SEGUNDOS:
            return guardado[1]
        if not publicado:
            _atualizar_em_segundo_plano(chave, buscar, lambda valor: _cache.__setitem__(chave, (time.time(), valor)))
            return guardado[1]
        # Versão publicada, dentro de uma chamada da tela: responde com o guardado e o navegador pede a atualização
        # numa chamada à parte (/api/uau/renovar), sem a tela esperar a UAU.
        # renovar_como: como pedir de novo (ex.: a obra com as letras como estão na UAU; a chave usa maiúsculas).
        pendentes = _a_renovar.get()
        if pendentes is not None and _chave_renovavel(renovar_como or chave):
            pendentes.append(renovar_como or chave)
            return guardado[1]
    # Várias telas pedindo a mesma consulta ao mesmo tempo: só uma vai à UAU, as outras esperam o resultado.
    pedido = time.time()
    with _trava_da(chave):
        recente = _cache.get(chave)
        if recente and recente[0] >= pedido:
            return recente[1]
        try:
            valor = buscar()
        except ErroUAU:
            if publicado and guardado and not atualizar and idade < idade_maxima:
                return guardado[1]  # UAU fora: segue com o guardado (ainda dentro da idade máxima)
            raise
        _cache[chave] = (time.time(), valor)
        if publicado:
            db.cache_uau_gravar({_chave_texto(chave): valor})
        return valor


def consultar(nome: str, parametros: Optional[Dict[str, Any]] = None, atualizar: bool = False) -> List[Dict[str, Any]]:
    """Devolve todos os registros da consulta, com todos os campos que a API trouxer.

    O resultado fica em memória (ver _com_cache), para não refazer a consulta na UAU a cada abertura da tela.
    atualizar=True ignora o cache.
    """
    if nome not in CONSULTAS:
        raise ErroUAU("Consulta desconhecida.")
    config = CONSULTAS[nome]
    if config["corpo"] is None:
        raise ConsultaNaoConfigurada(
            "Esta consulta ainda não está configurada. Faltam os parâmetros da rota no Swagger."
        )
    # Chave do cache com os valores como texto: {"empresa": 8} e {"empresa": "8"} são a mesma consulta.
    parametros = {k: str(v).strip() for k, v in (parametros or {}).items()}
    if nome == "obras":
        # A UAU devolve as obras de todas as empresas, qualquer que seja a empresa pedida: uma consulta só, guardada
        # para todas, e o filtro da empresa é feito aqui (antes era uma consulta inteira por empresa).
        empresa = _inteiro(parametros, "empresa")
        todas = _com_cache(("obras", "*"), lambda: chamar(config["rota"], config["corpo"](parametros)), atualizar)
        return [r for r in todas if str(r.get("Empresa_obr")).strip() == str(empresa)]

    def buscar() -> List[Dict[str, Any]]:
        registros = chamar(config["rota"], config["corpo"](parametros))
        permitidos = CAMPOS_PERMITIDOS.get(nome)
        return [{k: r.get(k) for k in permitidos} for r in registros] if permitidos else registros

    return _com_cache((nome, json.dumps(parametros, sort_keys=True)), buscar, atualizar)


# ---------------------------------------------------------------------------
# Validação do DE/PARA: destinos só podem ser empresas e obras ativas na UAU
# ---------------------------------------------------------------------------
def validar_empresa_ativa(empresa: int) -> None:
    codigos = {int(e["Codigo_emp"]) for e in consultar("empresas") if e.get("Codigo_emp") is not None}
    if int(empresa) not in codigos:
        raise ConsultaInvalida(f"A empresa {empresa} não está entre as empresas ativas da UAU.")


VALIDADE_PESSOAS_SEGUNDOS = 30 * 60
LOTE_CPFS = 400
_pessoas: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}


def pessoas_por_cpf(cpfs: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Cadastro de pessoa da UAU (código e nome) de cada CPF. Um CPF pode ter mais de um código.

    Consulta só os CPFs pedidos (bem mais rápido que trazer todas as pessoas) e guarda 30 minutos.
    O filtro é montado só com CPFs de 11 dígitos, nunca com texto livre.
    """
    validos = sorted({c for c in cpfs if isinstance(c, str) and len(c) == 11 and c.isdigit()})
    publicado = sem_segundo_plano()
    if publicado:  # o que outra instância já consultou está no banco
        from . import db
        for chave, guardado in db.cache_uau_ler([f"pessoa|{c}" for c in validos if c not in _pessoas]).items():
            _pessoas[chave.split("|", 1)[1]] = guardado
    agora = time.time()

    def idade(c: str) -> float:
        return agora - _pessoas[c][0] if c in _pessoas and _vale(_pessoas[c][0]) else float("inf")

    # Na hora: CPF nunca consultado, sem cadastro na UAU (pode ter sido cadastrado agora; reconsulta após
    # PESSOAS_SEM_CADASTRO_SEGUNDOS) ou guardado há mais da idade máxima.
    # Em segundo plano: cadastro já encontrado e vencido (a tela não espera).
    faltam = [c for c in validos if idade(c) >= IDADE_MAXIMA_CACHE_SEGUNDOS
              or (not _pessoas[c][1] and idade(c) >= PESSOAS_SEM_CADASTRO_SEGUNDOS)]
    vencidos = [c for c in validos if c not in faltam and idade(c) >= VALIDADE_PESSOAS_SEGUNDOS]
    if publicado:  # sem segundo plano: os vencidos também são consultados agora
        faltam, vencidos = faltam + vencidos, []
    lotes = [faltam[i:i + LOTE_CPFS] for i in range(0, len(faltam), LOTE_CPFS)]
    with ThreadPoolExecutor(max_workers=3) as execucao:  # lotes de CPFs em paralelo
        for achados in execucao.map(_consultar_cpfs, lotes):
            _guardar_pessoas(achados)
            if publicado:
                from . import db
                db.cache_uau_gravar({f"pessoa|{c}": lista for c, lista in achados.items()})
    if vencidos:
        _atualizar_em_segundo_plano(("pessoas", ",".join(vencidos)), lambda: _consultar_cpfs(vencidos), _guardar_pessoas)
    return {c: _pessoas[c][1] for c in validos}


PESSOAS_SEM_CADASTRO_SEGUNDOS = 2 * 60


def _consultar_cpfs(cpfs: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    achados: Dict[str, List[Dict[str, Any]]] = {c: [] for c in cpfs}
    for i in range(0, len(cpfs), LOTE_CPFS):
        condicao = "cpf_pes IN (" + ",".join(f"'{c}'" for c in cpfs[i:i + LOTE_CPFS]) + ")"
        for p in chamar("Pessoas/ConsultarPessoasPorCondicao", {"condicaoConsultarPessoa": condicao}):
            cpf = "".join(ch for ch in str(p.get("CpfPessoa") or "") if ch.isdigit())
            if cpf in achados and p.get("CodigoPessoa") is not None:
                achados[cpf].append({"codigo": p["CodigoPessoa"], "nome": p.get("NomePessoa")})
    return achados


def _guardar_pessoas(achados: Dict[str, List[Dict[str, Any]]]) -> None:
    agora = time.time()
    for cpf, lista in achados.items():
        _pessoas[cpf] = (agora, lista)


def todas_as_obras(atualizar: bool = False) -> List[Dict[str, Any]]:
    """Obras ativas de todas as empresas (a UAU devolve todas numa consulta só; o mesmo cache de consultar("obras"))."""
    config = CONSULTAS["obras"]
    return _com_cache(("obras", "*"), lambda: chamar(config["rota"], config["corpo"]({"empresa": "1"})), atualizar)


def descricoes_obras(empresas: List[int]) -> Dict[Tuple[int, str], str]:
    """Descrição de cada obra ativa das empresas pedidas: {(empresa, obra): descrição}."""
    descricoes: Dict[Tuple[int, str], str] = {}
    for empresa in sorted(set(empresas)):
        for o in consultar("obras", {"empresa": empresa}):
            if o.get("Cod_obr"):
                descricoes[(int(empresa), o["Cod_obr"])] = o.get("Descr_obr") or ""
    return descricoes


def planejamento_obra(empresa: int, obra: str, atualizar: bool = False) -> Dict[str, Any]:
    """Planejamento de uma obra na UAU: produtos/contratos e vínculos (insumos) com seus itens e saldos.

    Produto e contrato da obra vêm de ConsultarServicoPlanejamentoPorObra; para cada par, o saldo do
    planejamento (ConsultarSaldoSIPlanejada) traz os insumos, um registro por item/serviço/mês.
    """
    empresa, obra = int(empresa), obra.strip()
    # Traz o saldo: o que está em memória vale no máximo IDADE_MAXIMA_PLANEJAMENTO_SEGUNDOS (depois, consulta na hora).
    return _com_cache(("planejamento_obra", f"{empresa}|{obra.upper()}"), lambda: _ler_planejamento(empresa, obra),
                      atualizar, IDADE_MAXIMA_PLANEJAMENTO_SEGUNDOS, renovar_como=("planejamento_obra", f"{empresa}|{obra}"))


IDADE_MAXIMA_PLANEJAMENTO_SEGUNDOS = 2 * 60 * 60


def _ler_planejamento(empresa: int, obra: str) -> Dict[str, Any]:
    servicos = chamar("Planejamento/ConsultarServicoPlanejamentoPorObra", {"Empresa": empresa, "Obra": obra})
    pares = sorted({(int(s["Prod_plt"]), int(s["Contrato_plt"])) for s in servicos
                    if s.get("Prod_plt") is not None and s.get("Contrato_plt") is not None})
    produtos: List[Dict[str, Any]] = []
    vinculos: Dict[str, Dict[str, Any]] = {}

    def saldo(par: Tuple[int, int]) -> List[Dict[str, Any]]:
        return chamar("Planejamento/ConsultarSaldoSIPlanejada",
                      {"Empresa": empresa, "Obra": obra, "Produto": par[0], "Contrato": par[1]})

    with ThreadPoolExecutor(max_workers=4) as execucao:  # um saldo por produto/contrato, em paralelo
        saldos = list(execucao.map(saldo, pares))
    for (produto, contrato), linhas in zip(pares, saldos):
        primeira = linhas[0] if linhas else {}
        produtos.append({"produto": produto, "descricao": primeira.get("DescProduto") or "",
                         "contrato": contrato, "descricao_contrato": primeira.get("DescContrato") or ""})
        for linha in linhas:
            codigo = str(linha.get("Insumo") or "").strip().upper()
            if not codigo:
                continue
            v = vinculos.setdefault(codigo, {"codigo": codigo, "descricao": linha.get("DescInsumo") or "", "linhas": []})
            v["linhas"].append({
                "produto": produto, "contrato": contrato,
                "item": linha.get("Item"), "servico": linha.get("Servico"),
                "descricao_servico": linha.get("DescServico"), "mes_pl": linha.get("MesPl"),
                "saldo": linha.get("TotalDisponivelMes"),
            })
    return {"produtos": produtos, "vinculos": sorted(vinculos.values(), key=lambda v: v["codigo"])}


def validar_vinculo(empresa: int, obra: str, insumo: str) -> None:
    codigos = {v["codigo"] for v in planejamento_obra(empresa, obra)["vinculos"]}
    if insumo.strip().upper() not in codigos:
        raise ConsultaInvalida(f"O vínculo {insumo} não existe no planejamento da obra {obra} (empresa {empresa}) na UAU.")


def validar_obra_ativa(empresa: int, obra: str) -> None:
    obras = {str(o["Cod_obr"]).strip().upper() for o in consultar("obras", {"empresa": empresa}) if o.get("Cod_obr")}
    if obra.strip().upper() not in obras:
        raise ConsultaInvalida(f"A obra {obra} não está entre as obras ativas da empresa {empresa} na UAU.")

