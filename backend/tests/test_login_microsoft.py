"""Login com a conta Microsoft (Entra ID) pelo servidor, com a Microsoft simulada — os mesmos casos do kit:
cadastrado entra; sem cadastro e inativo são barrados; state trocado, outra organização e nonce trocado são
recusados; erro e cancelamento viram mensagem; cookie adulterado não vale."""
import base64
import json
from contextlib import contextmanager
from urllib.parse import parse_qs, unquote, urlparse

from backend.app import acesso, config, db
from backend.tests.test_acesso import login_ligado

TENANT = "11111111-aaaa-bbbb-cccc-000000000000"
PERFIS = {
    "ana@unita.com.br": {"id": "p-ana", "email": "ana@unita.com.br", "nome": None, "papel": "importador", "ativo": True},
    "bia@unita.com.br": {"id": "p-bia", "email": "bia@unita.com.br", "nome": "Bia", "papel": "admin", "ativo": False},
}


def _id_token(**declaracoes):
    corpo = base64.urlsafe_b64encode(json.dumps(declaracoes).encode()).rstrip(b"=").decode()
    return f"cabecalho.{corpo}.assinatura"


@contextmanager
def microsoft(declaracoes_extra=None, resposta=None):
    """Login ligado e configurado; a Microsoft devolve um id_token com o nonce que o sistema mandou."""
    nomes = ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET", "APP_URL")
    antes = {n: getattr(config, n) for n in nomes}
    funcoes = (acesso._trocar_codigo, db.perfil_para_login, db.registrar_login)
    logins = []
    with login_ligado() as c:
        try:
            config.ENTRA_TENANT_ID, config.ENTRA_CLIENT_ID = TENANT, "cliente"
            config.ENTRA_CLIENT_SECRET, config.APP_URL = "segredo", "https://importacao.exemplo"
            estado = {}

            def trocar(codigo):
                if resposta is not None:
                    return resposta
                return {"id_token": _id_token(**{"tid": TENANT, "nonce": estado["nonce"], "oid": "oid-1",
                                                 "preferred_username": "Ana@Unita.com.br", "name": "Ana Souza",
                                                 **(declaracoes_extra or {})})}
            acesso._trocar_codigo = trocar
            db.perfil_para_login = lambda oid, email: PERFIS.get(email)
            db.registrar_login = lambda id_usuario, oid, nome: logins.append((id_usuario, oid, nome))
            yield c, estado, logins
        finally:
            acesso._trocar_codigo, db.perfil_para_login, db.registrar_login = funcoes
            for n, v in antes.items():
                setattr(config, n, v)


def _cookies(resposta):
    return [v for k, v in resposta.headers if k == "set-cookie"]


def _inicio(c, estado, popup=False):
    r = c.get("/api/auth/microsoft/start", query="popup=1" if popup else "")
    assert r.status_code == 302
    destino = urlparse(dict(r.headers)["location"])
    q = parse_qs(destino.query)
    assert destino.netloc == "login.microsoftonline.com" and TENANT in destino.path
    assert q["redirect_uri"] == ["https://importacao.exemplo/api/auth/microsoft/callback"]
    assert q["prompt"] == ["select_account"] and q["scope"] == ["openid profile email"]
    estado["nonce"] = q["nonce"][0]
    cookie = _cookies(r)[0]
    assert "HttpOnly" in cookie and "Secure" in cookie
    return q["state"][0], cookie.split(";")[0]


def _retorno(c, state, cookie_oidc, codigo="abc"):
    return c.get("/api/auth/microsoft/callback", headers={"Cookie": cookie_oidc},
                 query=f"code={codigo}&state={state}")


def _erro(resposta):
    assert resposta.status_code == 302
    local = dict(resposta.headers)["location"]
    return unquote(local.split("erro=", 1)[1]) if "erro=" in local else None


def test_cadastrado_entra_e_usa_o_sistema():
    with microsoft() as (c, estado, logins):
        state, cookie_oidc = _inicio(c, estado)
        r = _retorno(c, state, cookie_oidc)
        assert _erro(r) is None and dict(r.headers)["location"] == "/"
        sessao = next(v for v in _cookies(r) if v.startswith(acesso.COOKIE_SESSAO + "=") and "Max-Age=0" not in v)
        assert "HttpOnly" in sessao and "Max-Age=43200" in sessao
        assert logins == [("p-ana", "oid-1", "Ana Souza")]
        assert acesso._conferir(unquote(sessao.split(";")[0].split("=", 1)[1]), "s") == "p-ana"


def test_sem_cadastro_e_inativo_sao_barrados():
    for email in ("ze@unita.com.br", "bia@unita.com.br"):
        with microsoft({"preferred_username": email}) as (c, estado, logins):
            state, cookie_oidc = _inicio(c, estado)
            assert _erro(_retorno(c, state, cookie_oidc)) == acesso.SEM_ACESSO
            assert logins == []


def test_outra_organizacao_e_nonce_trocado():
    with microsoft({"tid": "outra"}) as (c, estado, _):
        state, cookie_oidc = _inicio(c, estado)
        assert "outra organização" in _erro(_retorno(c, state, cookie_oidc))
    with microsoft({"nonce": "trocado"}) as (c, estado, _):
        state, cookie_oidc = _inicio(c, estado)
        assert "inválido" in _erro(_retorno(c, state, cookie_oidc))


def test_state_trocado_ou_sem_cookie():
    with microsoft() as (c, estado, _):
        state, cookie_oidc = _inicio(c, estado)
        outro, _ = _inicio(c, estado)
        assert "expirou" in _erro(_retorno(c, outro, cookie_oidc))
        assert "expirou" in _erro(_retorno(c, state, "x=y"))


def test_cancelado_e_erro_da_microsoft():
    with microsoft() as (c, _, _):
        r = c.get("/api/auth/microsoft/callback", query="error=access_denied&error_description=o+usuario+cancelou")
        assert _erro(r) == "Login cancelado."
        r = c.get("/api/auth/microsoft/callback", query="error=server_error&error_description=AADSTS50011%3A+URL+errada")
        assert "AADSTS50011" in _erro(r)


def test_sem_configuracao_nao_entra_ninguem():
    with microsoft() as (c, _, _):
        config.ENTRA_CLIENT_SECRET = ""
        assert "ENTRA_CLIENT_SECRET" in _erro(c.get("/api/auth/microsoft/start"))


def test_sair_apaga_o_cookie():
    with microsoft() as (c, _, _):
        r = c.post("/api/auth/logout")
        assert r.status_code == 200
        assert any(v.startswith(acesso.COOKIE_SESSAO + "=;") and "Max-Age=0" in v for v in _cookies(r))


def test_cookie_de_outro_segredo_nao_vale():
    with login_ligado():
        valor = acesso._assinar("s", "p-ana", 3600)
        config.SESSION_SECRET = "t" * 40
        assert acesso._conferir(valor, "s") is None
        assert acesso._conferir(acesso._assinar("o", "p-ana", 3600), "s") is None  # state não serve de sessão
        assert acesso._conferir(acesso._assinar("s", "p-ana", -1), "s") is None  # vencido


def test_popup_entrega_a_sessao_a_tela_e_ela_vale_no_cabecalho():
    with microsoft() as (c, estado, _):
        state, cookie_oidc = _inicio(c, estado, popup=True)
        assert estado["nonce"].startswith("p.")
        r = _retorno(c, state, cookie_oidc)
        assert r.status_code == 200
        pagina = r._corpo.decode()
        assert "window.opener.postMessage(dados, alvo)" in pagina
        assert '"https://importacao.exemplo"' in pagina  # só a origem do sistema recebe a sessão
        sessao = json.loads(pagina.split("const dados = ", 1)[1].split(";", 1)[0])["sessao"]
        assert acesso._conferir(sessao, "s") == "p-ana"
        # dentro do iframe o cookie não chega: a sessão vai no cabeçalho Authorization
        perfis = {"p-ana": {"id": "p-ana", "email": "ana@unita.com.br", "nome": None, "papel": "importador"}}
        acesso.usuario_da_sessao = perfis.get
        h = {"Authorization": f"Bearer {sessao}", "X-Requested-With": "importacao"}
        assert c.get("/api/eu", headers=h).json()["papel"] == "importador"
        assert c.get("/api/eu", headers={"Authorization": "Bearer falso"}).status_code == 401


def test_popup_com_erro_mostra_a_mensagem_na_tela():
    with microsoft({"preferred_username": "ze@unita.com.br"}) as (c, estado, _):
        state, cookie_oidc = _inicio(c, estado, popup=True)
        pagina = _retorno(c, state, cookie_oidc)._corpo.decode()
        assert "ainda não tem acesso" in pagina and '"sessao"' not in pagina
    with microsoft() as (c, estado, _):
        state, _ = _inicio(c, estado, popup=True)
        r = c.get("/api/auth/microsoft/callback", query=f"error=access_denied&state={state}")
        assert r.status_code == 200 and "Login cancelado." in r._corpo.decode()
        config.ENTRA_CLIENT_SECRET = ""
        r = c.get("/api/auth/microsoft/start", query="popup=1")
        assert r.status_code == 200 and "ENTRA_CLIENT_SECRET" in r._corpo.decode()
