"""O usuário marcado pelo middleware chega às rotas síncronas (que rodam em outra thread) — base da auditoria."""
from backend.app import acesso, db
from backend.tests.test_acesso import USUARIOS, _h, login_ligado


def test_usuario_chega_na_rota():
    with login_ligado() as c:
        from backend.app.main import app

        @app.get("/api/_teste_contexto")
        def _rota():
            return {"usuario": db.usuario_atual.get()}

        app.router.routes.insert(0, app.router.routes.pop())  # antes do mount("/") das telas
        try:
            r = c.get("/api/_teste_contexto", headers=_h("tk-imp"))
            assert r.json()["usuario"] == USUARIOS["tk-imp"]["id"]
            assert db.usuario_atual.get() is None  # não vaza para fora da requisição
        finally:
            app.router.routes[:] = [rt for rt in app.router.routes if getattr(rt, "path", "") != "/api/_teste_contexto"]
    assert acesso.papel_exigido("PUT", "/api/usuarios/x") == "admin"
