"""Login (sessão em cookie) e permissões por papel. Sem rede; banco SQLite temporário."""
import asyncio
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path

from backend.app import acesso, config, db

USUARIOS = {
    "tk-vis": {"id": "11111111-1111-1111-1111-111111111111", "email": "v@x", "nome": None, "papel": "visualizador"},
    "tk-imp": {"id": "22222222-2222-2222-2222-222222222222", "email": "i@x", "nome": None, "papel": "importador"},
    "tk-adm": {"id": "33333333-3333-3333-3333-333333333333", "email": "a@x", "nome": None, "papel": "admin"},
}


class _Resposta:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo

    def json(self):
        return json.loads(self._corpo or b"null")


class ClienteASGI:
    """Chama o app FastAPI direto pelo protocolo ASGI (sem servidor e sem bibliotecas extras)."""

    def __init__(self, app):
        self.app = app

    def _chamar(self, metodo, caminho, json_corpo=None, headers=None, query=""):
        corpo = json.dumps(json_corpo).encode() if json_corpo is not None else b""
        cab = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        if json_corpo is not None:
            cab.append((b"content-type", b"application/json"))
        escopo = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo,
                  "scheme": "http", "path": caminho, "raw_path": caminho.encode(), "query_string": query.encode(),
                  "root_path": "", "headers": cab, "client": ("127.0.0.1", 1), "server": ("teste", 80)}
        enviado, saida = [False], {"status": None, "corpo": b"", "headers": []}

        async def receber():
            if not enviado[0]:
                enviado[0] = True
                return {"type": "http.request", "body": corpo, "more_body": False}
            await asyncio.sleep(3600)

        async def enviar(msg):
            if msg["type"] == "http.response.start":
                saida["status"] = msg["status"]
                saida["headers"] = [(k.decode(), v.decode()) for k, v in msg.get("headers", [])]
            elif msg["type"] == "http.response.body":
                saida["corpo"] += msg.get("body", b"")

        asyncio.run(self.app(escopo, receber, enviar))
        resposta = _Resposta(saida["status"], saida["corpo"])
        resposta.headers = saida["headers"]
        return resposta

    def get(self, caminho, headers=None, query=""):
        return self._chamar("GET", caminho, headers=headers, query=query)

    def post(self, caminho, json=None, headers=None):
        return self._chamar("POST", caminho, json, headers)

    def put(self, caminho, json=None, headers=None):
        return self._chamar("PUT", caminho, json, headers)


@contextmanager
def login_ligado():
    antes = (config.LOGIN_LIGADO, config.SESSION_SECRET, acesso.usuario_da_sessao, db.DB_PATH, db.POSTGRES)
    try:
        config.LOGIN_LIGADO, config.SESSION_SECRET = True, "s" * 40
        acesso.usuario_da_sessao = lambda id_usuario: USUARIOS.get(id_usuario)
        db.POSTGRES = False
        db.DB_PATH = Path(tempfile.mkdtemp()) / "teste.sqlite3"
        db.inicializar()
        from backend.app.main import app
        yield ClienteASGI(app)
    finally:
        config.LOGIN_LIGADO, config.SESSION_SECRET, acesso.usuario_da_sessao, db.DB_PATH, db.POSTGRES = antes


def _h(usuario, csrf=True):
    """Cabeçalhos de quem está logado: o cookie de sessão assinado (e o cabeçalho que a tela manda)."""
    sessao = acesso._assinar("s", usuario, 3600)
    return {"Cookie": f"{acesso.COOKIE_SESSAO}={sessao}", **({"X-Requested-With": "importacao"} if csrf else {})}


PREENCHIMENTOS = {"vencimento": None, "mes_referencia": None, "mes_planejamento": None, "observacao": "", "tipo_codigo": None}


def test_papeis_por_rota():
    assert acesso.papel_exigido("GET", "/api/historico") == "visualizador"
    assert acesso.papel_exigido("POST", "/api/lotes") == "importador"
    assert acesso.papel_exigido("DELETE", "/api/historico/1") == "importador"
    assert acesso.papel_exigido("GET", "/api/usuarios") == "admin"


def test_login_desligado_libera_tudo():
    antes = config.LOGIN_LIGADO
    try:
        config.LOGIN_LIGADO = False  # computador local: sem ENTRA_CLIENT_ID
        assert not acesso.ativo()
        assert acesso.autorizar("PUT", "/api/preenchimentos", None) is None
    finally:
        config.LOGIN_LIGADO = antes


def test_sem_login_e_visualizador():
    with login_ligado() as c:
        assert c.get("/api/auth/config").json()["ativo"] is True  # pública
        assert c.get("/api/status").status_code == 401
        assert c.get("/api/status", headers=_h("tk-invalido")).status_code == 401
        assert c.get("/api/status", headers=_h("tk-vis")).status_code == 200
        assert c.get("/api/eu", headers=_h("tk-vis")).json()["papel"] == "visualizador"
        r = c.put("/api/preenchimentos", json=PREENCHIMENTOS, headers=_h("tk-vis"))
        assert r.status_code == 403 and "visualizador" in r.json()["detail"]
        assert c.get("/api/usuarios", headers=_h("tk-vis")).status_code == 403
        assert c.get("/", headers={}).status_code == 200  # as telas abrem (a tela de login fica nelas)
        # cookie adulterado não vale
        falso = {"Cookie": f"{acesso.COOKIE_SESSAO}={acesso._assinar('s', 'tk-vis', 3600)[:-2]}xx"}
        assert c.get("/api/status", headers=falso).status_code == 401


def test_gravacao_exige_cabecalho_do_sistema():
    with login_ligado() as c:
        r = c.put("/api/preenchimentos", json=PREENCHIMENTOS, headers=_h("tk-imp", csrf=False))
        assert r.status_code == 403  # sem X-Requested-With: chamada de outro site (CSRF)
        assert c.get("/api/status", headers=_h("tk-imp", csrf=False)).status_code == 200  # leitura não precisa


def test_importador_e_admin():
    with login_ligado() as c:
        assert c.put("/api/preenchimentos", json=PREENCHIMENTOS, headers=_h("tk-imp")).status_code == 200
        assert c.get("/api/usuarios", headers=_h("tk-imp")).status_code == 403
        assert c.get("/api/usuarios", headers=_h("tk-adm")).status_code == 501  # SQLite: usuários só no Supabase

        base = {"rota": "gerarprocesso", "numero_nota_teste": "", "aplicacao_teste": ""}
        assert c.put("/api/configuracoes/processos-uau", json={**base, "liberado": False},
                     headers=_h("tk-imp")).status_code == 200  # parâmetros sem mexer na liberação
        r = c.put("/api/configuracoes/processos-uau", json={**base, "liberado": True}, headers=_h("tk-imp"))
        assert r.status_code == 403 and "administrador" in r.json()["detail"]
        assert c.put("/api/configuracoes/processos-uau", json={**base, "liberado": True},
                     headers=_h("tk-adm")).status_code == 200
        assert db.obter_processos_uau()["liberado"] is True


def test_auditoria_grava_o_usuario_da_requisicao():
    marca = db.usuario_atual.set("abc")
    try:
        assert db._auditoria("gravado_por") == ((", gravado_por", ", ?", ("abc",)) if db.POSTGRES else ("", "", ()))
    finally:
        db.usuario_atual.reset(marca)
