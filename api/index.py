"""Entrada da Vercel: a função Python que atende o sistema inteiro (API e telas).

O vercel.json manda todos os endereços para cá. O app é o mesmo do computador local (backend/app/main.py); o que
muda é o ambiente, pelas variáveis da Vercel:
  • DATABASE_URL → banco no Supabase (Postgres) em vez do SQLite local;
  • ENTRA_* / APP_URL / SESSION_SECRET → login com a conta Microsoft (ligado sempre na Vercel);
  • UAU_* → credenciais da API UAU (no computador local vêm da pasta 06).
"""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from backend.app.main import app  # noqa: E402,F401  (a Vercel procura a variável "app")
