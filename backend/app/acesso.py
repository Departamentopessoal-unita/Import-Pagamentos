"""Login com a conta Microsoft (Entra ID) e permissões por papel.

Adaptação em Python do "Kit - Login Microsoft" (trilha A, servidor próprio), o mesmo do Cadastro de Fornecedores:
  1. GET  /api/auth/microsoft/start     → manda para a Microsoft (state assinado em cookie + nonce)
  2. GET  /api/auth/microsoft/callback  → troca o código pelo id_token no servidor, confere state, nonce e a
                                          organização (Unità), acha a pessoa CADASTRADA e ATIVA em "perfis" e grava
                                          o cookie de sessão (HMAC-SHA256, HttpOnly, 12 h)
  3. POST /api/auth/logout              → apaga o cookie
O navegador nunca recebe token da Microsoft, e o Supabase é só o banco: o login não depende dele.

Pop-up (o sistema roda dentro de um iframe no portal): a Microsoft não abre dentro de iframe, então a tela abre o
login numa janela pop-up (/start?popup=1). No retorno, a janela devolve a sessão à tela pelo postMessage (só para a
origem do APP_URL) e fecha. Dentro do iframe o cookie costuma ser bloqueado (cookie de terceiros), por isso a tela
manda a sessão no cabeçalho Authorization: Bearer; aberto direto no navegador, o cookie também vale.

- No computador local, sem ENTRA_CLIENT_ID, o login fica desligado e tudo é liberado, como sempre.
- Na Vercel o login está sempre ligado; faltando variável, ninguém entra (a tela diz o que falta).
- O perfil é relido do banco a cada 60 s no máximo: mudar o papel ou desativar alguém vale em até um minuto
  (na hora, quando a mudança é feita pela tela de Usuários).
- Regras: leitura (GET) = qualquer usuário ativo; gravação (POST/PUT/DELETE) = importador ou admin;
  usuários e liberar o envio à UAU = admin. Toda gravação exige o cabeçalho X-Requested-With (contra CSRF).
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from . import config, db

PAPEIS = ("visualizador", "importador", "admin")
NIVEL = {"visualizador": 1, "importador": 2, "admin": 3}
VALIDADE_CACHE_SEGUNDOS = 60
HORAS_SESSAO = 12
COOKIE_SESSAO = "importacao_sess"
COOKIE_OIDC = "importacao_oidc"
CABECALHO_CSRF = "importacao"  # valor de X-Requested-With que a tela manda em toda chamada
CAMINHO_RETORNO = "/api/auth/microsoft/callback"
ESCOPOS = "openid profile email"
SEM_ACESSO = "Seu usuário ainda não tem acesso. Peça a liberação a quem administra a ferramenta."
# Rotas abertas, sem login.
ROTAS_PUBLICAS = {"/api/auth/config", "/api/auth/microsoft/start", CAMINHO_RETORNO, "/api/auth/logout"}

_cache: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}


class SemAcesso(Exception):
    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status


class LoginRecusado(Exception):
    """Erro no retorno da Microsoft: vira mensagem na tela de login (?erro=)."""


# ----------------------------------------------------------------------------- configuração

def ativo() -> bool:
    return config.LOGIN_LIGADO


def faltando() -> List[str]:
    """Variáveis que faltam para o login Microsoft funcionar (vazio = pronto)."""
    falta = [nome for nome in ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET", "APP_URL")
             if not getattr(config, nome)]
    if len(config.SESSION_SECRET) < 32:
        falta.append("SESSION_SECRET (mínimo 32 caracteres)")
    return falta


def configuracao_publica() -> Dict[str, Any]:
    return {"ativo": ativo()}


def _cookie_seguro() -> bool:
    return config.APP_URL.startswith("https://")


def _url_retorno() -> str:
    return config.APP_URL + CAMINHO_RETORNO


def _base_microsoft() -> str:
    return f"https://login.microsoftonline.com/{urllib.parse.quote(config.ENTRA_TENANT_ID, safe='')}/oauth2/v2.0"


# ----------------------------------------------------------------------------- valores assinados (HMAC)

def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _assinar(tipo: str, sujeito: str, validade_segundos: int) -> str:
    corpo = _b64(json.dumps({"k": tipo, "sub": sujeito, "exp": int(time.time()) + validade_segundos}).encode())
    assinatura = hmac.new(config.SESSION_SECRET.encode(), corpo.encode(), hashlib.sha256).digest()
    return f"{corpo}.{_b64(assinatura)}"


def _conferir(valor: Optional[str], tipo: str) -> Optional[str]:
    """Sujeito do valor assinado, ou None (assinatura errada, outro tipo ou vencido)."""
    if not valor or "." not in valor or len(config.SESSION_SECRET) < 32:
        return None
    corpo, assinatura = valor.split(".", 1)
    esperada = hmac.new(config.SESSION_SECRET.encode(), corpo.encode(), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(_de_b64(assinatura), esperada):
            return None
        dados = json.loads(_de_b64(corpo))
    except (ValueError, TypeError):
        return None
    if dados.get("k") != tipo or not isinstance(dados.get("sub"), str) or dados.get("exp", 0) < time.time():
        return None
    return dados["sub"]


def ler_cookie(cabecalho: Optional[str], nome: str) -> Optional[str]:
    for parte in (cabecalho or "").split(";"):
        chave, _, valor = parte.strip().partition("=")
        if chave == nome:
            return urllib.parse.unquote(valor)
    return None


def _cookie(nome: str, valor: str, segundos: int) -> str:
    return (f"{nome}={urllib.parse.quote(valor, safe='')}; Path=/; HttpOnly; SameSite=Lax; Max-Age={segundos}"
            + ("; Secure" if _cookie_seguro() else ""))


def valor_sessao(id_usuario: str) -> str:
    """Sessão assinada (vai no cookie e, no pop-up, para a tela usar no cabeçalho Authorization)."""
    return _assinar("s", id_usuario, HORAS_SESSAO * 3600)


def cookie_sessao(id_usuario: str, valor: Optional[str] = None) -> str:
    return _cookie(COOKIE_SESSAO, valor or valor_sessao(id_usuario), HORAS_SESSAO * 3600)


def cookie_sair() -> str:
    return _cookie(COOKIE_SESSAO, "", 0)


def cookie_oidc_apagado() -> str:
    return _cookie(COOKIE_OIDC, "", 0)


# ----------------------------------------------------------------------------- login Microsoft

def inicio(popup: bool = False) -> Tuple[str, str]:
    """Passo 1: (endereço da Microsoft, cookie do state). Levanta LoginRecusado se faltar configuração."""
    falta = faltando()
    if falta:
        raise LoginRecusado("Login Microsoft não configurado: falta " + ", ".join(falta) + ".")
    nonce = ("p." if popup else "") + secrets.token_urlsafe(16)  # "p." = login aberto em pop-up
    state = _assinar("o", nonce, 600)
    parametros = urllib.parse.urlencode({
        "client_id": config.ENTRA_CLIENT_ID, "response_type": "code", "redirect_uri": _url_retorno(),
        "response_mode": "query", "scope": ESCOPOS, "state": state, "nonce": nonce,
        # sempre pergunta a conta: computador compartilhado ou mais de uma conta Microsoft no navegador
        "prompt": "select_account",
    })
    return f"{_base_microsoft()}/authorize?{parametros}", _cookie(COOKIE_OIDC, state, 600)


def em_popup(parametros: Dict[str, str]) -> bool:
    """O login foi aberto em pop-up? (marcado no state assinado; vale também na volta com erro)."""
    nonce = _conferir(parametros.get("state"), "o")
    return bool(nonce and nonce.startswith("p."))


def _json_no_script(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False).replace("<", "\\u003c")


def pagina_popup(dados: Dict[str, Any]) -> str:
    """Página que o pop-up mostra na volta: entrega o resultado à tela (só na origem do sistema) e fecha."""
    origem = urllib.parse.urlsplit(config.APP_URL)
    alvo = f"{origem.scheme}://{origem.netloc}" if origem.netloc else ""
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Entrando…</title>
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="font-family:Inter,system-ui,sans-serif;color:#3d3937;padding:32px;text-align:center">
<p id="msg">Entrando no sistema…</p>
<script>
  const dados = {_json_no_script({"tipo": "importacao-login", **dados})};
  const alvo = {_json_no_script(alvo)} || location.origin;
  if (window.opener && !window.opener.closed) {{
    window.opener.postMessage(dados, alvo);
    window.close();
  }} else {{
    document.getElementById("msg").textContent = dados.erro
      || "Login feito. Feche esta janela e clique de novo em Entrar com Microsoft 365 no sistema.";
  }}
</script></body></html>"""


def _trocar_codigo(codigo: str) -> Dict[str, Any]:
    """Troca o código pelo id_token no endpoint de token da Microsoft. Devolve a resposta JSON."""
    corpo = urllib.parse.urlencode({
        "client_id": config.ENTRA_CLIENT_ID, "client_secret": config.ENTRA_CLIENT_SECRET,
        "grant_type": "authorization_code", "code": codigo, "redirect_uri": _url_retorno(), "scope": ESCOPOS,
    }).encode()
    requisicao = urllib.request.Request(_base_microsoft() + "/token", data=corpo, method="POST",
                                        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(requisicao, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as erro:
        try:
            dados = json.loads(erro.read().decode("utf-8"))
        except ValueError:
            dados = {}
        motivo = str(dados.get("error_description") or "").splitlines()[0:1]
        raise LoginRecusado(("A Microsoft recusou o login. " + (motivo[0] if motivo else "")).strip()) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise LoginRecusado("Não foi possível falar com a Microsoft agora. Tente de novo em instantes.") from None


def retorno(parametros: Dict[str, str], cabecalho_cookie: Optional[str]) -> str:
    """Passo 2: confere a volta da Microsoft e devolve o id do usuário. Levanta LoginRecusado (mensagem pronta)."""
    if parametros.get("error"):
        if parametros["error"] == "access_denied":
            raise LoginRecusado("Login cancelado.")
        raise LoginRecusado((parametros.get("error_description") or "Login cancelado.").splitlines()[0])
    codigo, state = parametros.get("code"), parametros.get("state")
    if not codigo or not state:
        raise LoginRecusado("Login cancelado.")
    if faltando():
        raise LoginRecusado("Login Microsoft não configurado.")
    nonce = _conferir(state, "o")
    if not nonce or not hmac.compare_digest(state, ler_cookie(cabecalho_cookie, COOKIE_OIDC) or ""):
        raise LoginRecusado("O login expirou. Entre de novo.")
    resposta = _trocar_codigo(codigo)
    id_token = resposta.get("id_token")
    if not id_token:
        raise LoginRecusado("A Microsoft recusou o login.")
    # O id_token veio direto do endpoint de token (TLS + segredo do aplicativo): as declarações são lidas sem nova
    # conferência de assinatura, como no kit.
    try:
        declaracoes = json.loads(_de_b64(id_token.split(".")[1]))
    except (ValueError, IndexError):
        raise LoginRecusado("A Microsoft devolveu um login inválido. Tente de novo.") from None
    if declaracoes.get("tid") != config.ENTRA_TENANT_ID:
        raise LoginRecusado("Esta conta é de outra organização. Entre com a sua conta da Unità.")
    if declaracoes.get("nonce") != nonce:
        raise LoginRecusado("Login inválido. Entre de novo.")
    email = str(declaracoes.get("email") or declaracoes.get("preferred_username") or "").strip().lower()
    perfil = db.perfil_para_login(declaracoes.get("oid"), email)
    if not perfil or not perfil.get("ativo") or perfil.get("papel") not in NIVEL:
        raise LoginRecusado(SEM_ACESSO)
    db.registrar_login(str(perfil["id"]), declaracoes.get("oid"), declaracoes.get("name"))
    _cache.pop(str(perfil["id"]), None)
    return str(perfil["id"])


# ----------------------------------------------------------------------------- permissões

def papel_exigido(metodo: str, caminho: str) -> str:
    """Papel mínimo para a chamada."""
    if caminho.startswith("/api/usuarios"):
        return "admin"
    if metodo in ("GET", "HEAD", "OPTIONS"):
        return "visualizador"
    return "importador"


def usuario_da_sessao(id_usuario: str) -> Optional[Dict[str, Any]]:
    """{id, email, nome, papel} do usuário da sessão, ou None (sem perfil ou inativo)."""
    agora = time.time()
    guardado = _cache.get(id_usuario)
    if guardado and agora - guardado[0] < VALIDADE_CACHE_SEGUNDOS:
        return guardado[1]
    try:
        perfil = db.obter_perfil(id_usuario)
    except Exception:
        raise SemAcesso(503, "Não foi possível conferir o login agora. Tente de novo em instantes.") from None
    resultado = None
    if perfil and perfil.get("ativo") and perfil.get("papel") in NIVEL:
        resultado = {"id": str(perfil["id"]), "email": perfil.get("email"), "nome": perfil.get("nome"),
                     "papel": perfil["papel"]}
    if len(_cache) > 500:
        _cache.clear()
    _cache[id_usuario] = (agora, resultado)
    return resultado


def autorizar(metodo: str, caminho: str, cabecalho_cookie: Optional[str],
              cabecalho_csrf: Optional[str] = None, cabecalho_authorization: Optional[str] = None
              ) -> Optional[Dict[str, Any]]:
    """Confere a chamada. Devolve o usuário (None com o login desligado). Levanta SemAcesso (401/403).
    A sessão vem no cabeçalho Authorization (tela dentro do iframe) ou no cookie (tela aberta direto)."""
    if not ativo() or not caminho.startswith("/api/") or caminho in ROTAS_PUBLICAS:
        return None
    portador = (cabecalho_authorization or "").removeprefix("Bearer ").strip()
    id_usuario = _conferir(portador or ler_cookie(cabecalho_cookie, COOKIE_SESSAO), "s")
    if not id_usuario:
        raise SemAcesso(401, "Entre com a sua conta Microsoft.")
    usuario = usuario_da_sessao(id_usuario)
    if not usuario:
        raise SemAcesso(401, "Sessão encerrada ou usuário sem acesso. Entre de novo.")
    if metodo not in ("GET", "HEAD", "OPTIONS") and cabecalho_csrf != CABECALHO_CSRF:
        raise SemAcesso(403, "Chamada recusada: use as telas do sistema.")
    exigido = papel_exigido(metodo, caminho)
    if NIVEL[usuario["papel"]] < NIVEL[exigido]:
        raise SemAcesso(403, "Seu perfil é de " + usuario["papel"] + ": esta ação é só para "
                        + ("administrador." if exigido == "admin" else "quem faz a importação."))
    return usuario


def exige_admin(usuario: Optional[Dict[str, Any]], acao: str) -> None:
    """Para ações de admin dentro de rotas de importador (ex.: liberar o envio à UAU)."""
    if ativo() and (not usuario or usuario["papel"] != "admin"):
        raise SemAcesso(403, f"Só o administrador pode {acao}.")


def esquecer_cache() -> None:
    _cache.clear()
