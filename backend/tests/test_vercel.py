"""Entrada da Vercel (api/index.py + vercel.json): carrega o mesmo app e atende API e telas."""
import json

from backend.app.config import BASE_DIR
from backend.tests.test_acesso import ClienteASGI


def test_entrada_da_vercel_e_o_mesmo_app():
    import importlib.util
    spec = importlib.util.spec_from_file_location("entrada_vercel", BASE_DIR / "api" / "index.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    from backend.app.main import app
    assert modulo.app is app
    c = ClienteASGI(modulo.app)
    assert c.get("/api/auth/config").status_code == 200
    assert c.get("/").status_code == 200 and c.get("/js/app.js").status_code == 200


def test_vercel_json():
    cfg = json.loads((BASE_DIR / "vercel.json").read_text(encoding="utf-8"))
    funcao = cfg["functions"]["api/index.py"]
    assert cfg["regions"] == ["gru1"] and funcao["maxDuration"] <= 300
    assert "web/**" in funcao["includeFiles"] and "backend/app/**" in funcao["includeFiles"]
    assert cfg["rewrites"][0]["destination"] == "/api/index"
    # Nada sensível no repositório: as credenciais vêm só das variáveis de ambiente da Vercel.
    assert "env" not in cfg
