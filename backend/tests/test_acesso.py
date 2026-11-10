"""Login e permissões por papel (sem rede: o Supabase é simulado). Banco SQLite temporário."""
import asyncio
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path

from backend.app import acesso, db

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

    def _chamar(self, metodo, caminho, json_corpo=None, headers=None):
        corpo = json.dumps(json_corpo).encode() if json_corpo is not None else b""
        cab = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        if json_corpo is not None:
            cab.append((b"content-type", b"application/json"))
        escopo = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo,
                  "scheme": "http", "path": caminho, "raw_path": caminho.encode(), "query_string": b"",
                  "root_path": "", "headers": cab, "client": ("127.0.0.1", 1), "server": ("teste", 80)}
        enviado, saida = [False], {"status": None, "corpo": b""}

        async def receber():
            if not enviado[0]:
                enviado[0] = True
                return {"type": "http.request", "body": corpo, "more_body": False}
            await asyncio.sleep(3600)

        async def enviar(msg):
            if msg["type"] == "http.response.start":
                saida["status"] = msg["status"]
            elif msg["type"] == "http.response.body":
                saida["corpo"] += msg.get("body", b"")

        asyncio.run(self.app(escopo, receber, enviar))
        return _Resposta(saida["status"], saida["corpo"])

    def get(self, caminho, headers=None):
        return self._chamar("GET", caminho, headers=headers)

    def put(self, caminho, json=None, headers=None):
        return self._chamar("PUT", caminho, json, headers)


@contextmanager
def login_ligado():
    antes = (acesso.SUPABASE_URL, acesso.SUPABASE_ANON_KEY, acesso.usuario_do_token, db.DB_PATH, db.POSTGRES)
    try:
        acesso.SUPABASE_URL, acesso.SUPABASE_ANON_KEY = "https://projeto.exemplo", "anon-falsa"
        acesso.usuario_do_token = lambda token: USUARIOS.get(token)
        db.POSTGRES = False
        db.DB_PATH = Path(tempfile.mkdtemp()) / "teste.sqlite3"
        db.inicializar()
        from backend.app.main import app
        yield ClienteASGI(app)
    finally:
        acesso.SUPABASE_URL, acesso.SUPABASE_ANON_KEY, acesso.usuario_do_token, db.DB_PATH, db.POSTGRES = antes


def _h(token):
    return {"Authorization": f"Bearer {token}"}


PREENCHIMENTOS = {"vencimento": None, "mes_referencia": None, "mes_planejamento": None, "observacao": "", "tipo_codigo": None}


def test_papeis_por_rota():
    assert acesso.papel_exigido("GET", "/api/historico") == "visualizador"
    assert acesso.papel_exigido("POST", "/api/lotes") == "importador"
    assert acesso.papel_exigido("DELETE", "/api/historico/1") == "importador"
    assert acesso.papel_exigido("GET", "/api/usuarios") == "admin"


def test_login_desligado_libera_tudo():
    antes = (acesso.SUPABASE_URL, acesso.SUPABASE_ANON_KEY)
    try:
        acesso.SUPABASE_URL = acesso.SUPABASE_ANON_KEY = ""  # computador local: sem variáveis do Supabase
        assert not acesso.ativo()
        assert acesso.autorizar("PUT", "/api/preenchimentos", None) is None
    finally:
        acesso.SUPABASE_URL, acesso.SUPABASE_ANON_KEY = antes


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
