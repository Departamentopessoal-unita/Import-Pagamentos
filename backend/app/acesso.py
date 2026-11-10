"""Login (Supabase Auth) e permissões por papel.

- Sem SUPABASE_URL/SUPABASE_ANON_KEY (computador local) o login fica desligado e tudo é liberado, como hoje.
- Com eles (versão publicada), toda chamada /api/ precisa do token do Supabase. O token é conferido no próprio
  Supabase (/auth/v1/user) e o papel vem da tabela perfis, a cada 60 s no máximo: mudar o papel ou desativar
  alguém vale em até um minuto, sem esperar o token vencer.
- Regras: leitura (GET) = qualquer usuário ativo; gravação (POST/PUT/DELETE) = importador ou admin;
  usuários e liberar o envio à UAU = admin.
"""
import hashlib
import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from . import db
from .config import SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_URL

PAPEIS = ("visualizador", "importador", "admin")
NIVEL = {"visualizador": 1, "importador": 2, "admin": 3}
VALIDADE_CACHE_SEGUNDOS = 60
# Rotas abertas, sem login: a configuração pública do login (endereço do Supabase e a anon key).
ROTAS_PUBLICAS = {"/api/auth/config"}

_cache: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}


class SemAcesso(Exception):
    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status


def ativo() -> bool:
    return bool(SUPABASE_URL and SUPABASE_ANON_KEY)


def configuracao_publica() -> Dict[str, Any]:
    return {"ativo": ativo(), "supabase_url": SUPABASE_URL if ativo() else None,
            "anon_key": SUPABASE_ANON_KEY if ativo() else None, "convites": bool(SUPABASE_SERVICE_ROLE_KEY)}


def papel_exigido(metodo: str, caminho: str) -> str:
    """Papel mínimo para a chamada."""
    if caminho.startswith("/api/usuarios"):
        return "admin"
    if metodo in ("GET", "HEAD", "OPTIONS"):
        return "visualizador"
    return "importador"


def _auth_get(caminho: str, token: str) -> Dict[str, Any]:
    requisicao = urllib.request.Request(SUPABASE_URL + caminho, headers={
        "apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(requisicao, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def usuario_do_token(token: str) -> Optional[Dict[str, Any]]:
    """{id, email, nome, papel} do usuário dono do token, ou None (token inválido/vencido, usuário inativo)."""
    chave = hashlib.sha256(token.encode()).hexdigest()
    agora = time.time()
    guardado = _cache.get(chave)
    if guardado and agora - guardado[0] < VALIDADE_CACHE_SEGUNDOS:
        return guardado[1]
    try:
        usuario = _auth_get("/auth/v1/user", token)
    except urllib.error.HTTPError as erro:
        if erro.code in (401, 403):
            _cache[chave] = (agora, None)
            return None
        raise SemAcesso(503, "Não foi possível conferir o login agora. Tente de novo em instantes.") from None
    except (urllib.error.URLError, OSError):
        raise SemAcesso(503, "Não foi possível conferir o login agora. Tente de novo em instantes.") from None
    perfil = db.obter_perfil(usuario.get("id"))
    resultado = None
    if perfil and perfil.get("ativo") and perfil.get("papel") in NIVEL:
        resultado = {"id": str(perfil["id"]), "email": perfil.get("email") or usuario.get("email"),
                     "nome": perfil.get("nome"), "papel": perfil["papel"]}
    if len(_cache) > 500:
        _cache.clear()
    _cache[chave] = (agora, resultado)
    return resultado


def autorizar(metodo: str, caminho: str, cabecalho_authorization: Optional[str]) -> Optional[Dict[str, Any]]:
    """Confere a chamada. Devolve o usuário (None com o login desligado). Levanta SemAcesso (401/403)."""
    if not ativo() or not caminho.startswith("/api/") or caminho in ROTAS_PUBLICAS:
        return None
    token = (cabecalho_authorization or "").removeprefix("Bearer ").strip()
    if not token:
        raise SemAcesso(401, "Entre com seu e-mail e senha.")
    usuario = usuario_do_token(token)
    if not usuario:
        raise SemAcesso(401, "Sessão encerrada ou usuário sem acesso. Entre de novo.")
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


def convidar(email: str, redirecionar_para: str) -> str:
    """Convida pelo Supabase (e-mail com link para criar a senha). Devolve o id do usuário."""
    if not SUPABASE_SERVICE_ROLE_KEY:
        raise SemAcesso(501, "Convites pelo sistema precisam da variável SUPABASE_SERVICE_ROLE_KEY. "
                             "Enquanto isso, convide em Supabase › Authentication › Users.")
    corpo = json.dumps({"email": email}).encode("utf-8")
    url = SUPABASE_URL + "/auth/v1/invite?redirect_to=" + urllib.request.quote(redirecionar_para, safe="")
    requisicao = urllib.request.Request(url, data=corpo, method="POST", headers={
        "apikey": SUPABASE_SERVICE_ROLE_KEY, "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(requisicao, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))["id"]
    except urllib.error.HTTPError as erro:
        texto = erro.read().decode("utf-8", errors="replace")[:300]
        raise SemAcesso(409 if erro.code in (409, 422) else 502, f"O Supabase recusou o convite: {texto}") from None
