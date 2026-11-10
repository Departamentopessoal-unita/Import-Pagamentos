"""Etapa F — copia o banco local (SQLite) para o Supabase (Postgres), tudo ou nada, e confere.

Como usar (na pasta "04 - Sistema", com o sistema local FECHADO):
    python ferramentas/migrar_para_supabase.py              -> copia e confere
    python ferramentas/migrar_para_supabase.py --conferir   -> só confere (não grava nada)

O endereço do banco (DATABASE_URL do Supabase) é pedido na hora e não aparece na tela nem fica salvo.

Regras:
- O banco local é aberto SOMENTE PARA LEITURA: nada muda nele.
- Tudo numa transação: se algo falhar, o Supabase fica como estava.
- Recusa se o Supabase já tiver Histórico ou importações (para não misturar), a menos que se use --substituir.
- Os perfis de acesso (usuários) NUNCA são tocados.
- O envio à UAU fica TRAVADO no Supabase depois da cópia: o admin libera só depois de conferir (Etapa F3).
- Só imprime quantidades e totais, nunca CPFs, nomes ou valores de linhas.
"""
import argparse
import getpass
import json
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BANCO_LOCAL = RAIZ / "data" / "importacao_v2.sqlite3"

# Ordem da cópia e colunas JSON (texto no SQLite, jsonb no Postgres).
TABELAS = [
    "ctb_empresas", "ctb_centros", "ctb_cargos", "ctb_cargos_obra", "ben_cargos_obra",
    "depara_empresas", "depara_obras", "depara_cargos",
    "colaborador_classificacao", "colaborador_destino", "colaborador_avulso",
    "beneficio_destino", "beneficio_vinculo",
    "lotes", "historico", "processos_uau", "configuracoes",
]
COLUNAS_JSON = {"lotes": {"origem"}, "historico": {"resumo", "linhas", "preenchimentos"}, "configuracoes": {"valor"}}
COM_IDENTITY = {"historico": "id", "depara_cargos": "id"}


def ler_local(caminho: Path):
    if not caminho.is_file():
        sys.exit(f"Banco local não encontrado: {caminho}")
    conn = sqlite3.connect(f"file:{caminho.as_posix()}?mode=ro", uri=True)  # somente leitura
    conn.row_factory = sqlite3.Row
    return conn


def colunas_postgres(cur, tabela):
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                (tabela,))
    return {r[0] for r in cur.fetchall()}


def contagens(local, cur):
    linhas = []
    for t in TABELAS:
        n_local = local.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        cur.execute(f"SELECT COUNT(*) FROM public.{t}")
        linhas.append((t, n_local, cur.fetchone()[0]))
    return linhas


def conferir(local, cur) -> bool:
    """Contagens por tabela e a "assinatura" de cada gravação e de cada processo gerado (sem mostrar dados)."""
    ok = True
    print(f"\n{'Tabela':28} {'Local':>8} {'Supabase':>9}")
    for t, n_local, n_pg in contagens(local, cur):
        # configuracoes: o Supabase pode ter a mais o envio passo a passo em curso; o resto tem de bater
        bate = n_pg >= n_local if t == "configuracoes" else n_pg == n_local
        ok &= bate
        print(f"{t:28} {n_local:>8} {n_pg:>9}  {'ok' if bate else 'DIFERENTE'}")
    gravacoes_local = {(r[0], r[1], r[2], r[3]) for r in local.execute(
        "SELECT id, tipo, competencia, assinatura FROM historico")}
    cur.execute("SELECT id, tipo, competencia, assinatura FROM public.historico")
    gravacoes_pg = {tuple(r) for r in cur.fetchall()}
    processos_local = {(r[0], r[1], r[2], r[3]) for r in local.execute(
        "SELECT historico_id, numero, situacao, numero_processo FROM processos_uau")}
    cur.execute("SELECT historico_id, numero, situacao, numero_processo FROM public.processos_uau")
    processos_pg = {tuple(r) for r in cur.fetchall()}
    for nome, a, b in (("Gravações do Histórico (id, tipo, competência, assinatura)", gravacoes_local, gravacoes_pg),
                       ("Processos da UAU (gravação, linha, situação, nº do processo)", processos_local, processos_pg)):
        bate = a == b
        ok &= bate
        print(f"{nome}: {'iguais' if bate else f'DIFERENTES ({len(a - b)} só no local, {len(b - a)} só no Supabase)'}")
    cur.execute("SELECT valor ->> 'liberado' FROM public.configuracoes WHERE chave = 'processos_uau'")
    linha = cur.fetchone()
    print("Envio à UAU no Supabase:", "LIBERADO" if linha and linha[0] == "true" else "travado")
    return ok


def copiar(local, cur, substituir: bool) -> None:
    from psycopg.types.json import Jsonb

    cur.execute("SELECT (SELECT COUNT(*) FROM public.historico) + (SELECT COUNT(*) FROM public.lotes)")
    if cur.fetchone()[0] and not substituir:
        sys.exit("O Supabase já tem Histórico ou importações. Nada foi copiado.\n"
                 "Se for para trocar tudo pelo banco local, rode de novo com --substituir.")
    # Esvazia as tabelas de dados (não os perfis). Com --substituir, ou num banco novo que só tem as configurações
    # padrão criadas pelo sistema ao abrir.
    cur.execute("TRUNCATE " + ", ".join(f"public.{t}" for t in TABELAS) + " RESTART IDENTITY")

    for t in TABELAS:
        destino = colunas_postgres(cur, t)
        origem = [r[1] for r in local.execute(f"PRAGMA table_info({t})")]
        colunas = [c for c in origem if c in destino]
        faltando = [c for c in origem if c not in destino]
        if faltando:
            sys.exit(f"A tabela {t} do Supabase não tem as colunas {faltando}. Rode as migrations mais novas antes.")
        json_cols = COLUNAS_JSON.get(t, set())
        sql = (f"INSERT INTO public.{t} ({', '.join(colunas)}) "
               f"{'OVERRIDING SYSTEM VALUE ' if t in COM_IDENTITY else ''}"
               f"VALUES ({', '.join(['%s'] * len(colunas))})")
        lote, total = [], 0
        for r in local.execute(f"SELECT {', '.join(colunas)} FROM {t}"):
            lote.append(tuple(Jsonb(json.loads(r[c])) if c in json_cols and r[c] is not None else r[c] for c in colunas))
            if len(lote) >= 200:
                cur.executemany(sql, lote)
                total += len(lote)
                lote = []
        if lote:
            cur.executemany(sql, lote)
            total += len(lote)
        print(f"  {t}: {total} linha(s)")

    for t, coluna in COM_IDENTITY.items():  # próximos ids continuam depois dos copiados
        cur.execute(f"SELECT setval(pg_get_serial_sequence('public.{t}', '{coluna}'), "
                    f"GREATEST((SELECT COALESCE(MAX({coluna}), 0) FROM public.{t}), 1), "
                    f"(SELECT COUNT(*) > 0 FROM public.{t}))")
    # Envio à UAU travado até o admin conferir (Etapa F3).
    cur.execute("UPDATE public.configuracoes SET valor = jsonb_set(valor, '{liberado}', 'false') "
                "WHERE chave = 'processos_uau'")


def main() -> None:
    parser = argparse.ArgumentParser(description="Copia o banco local para o Supabase e confere.")
    parser.add_argument("--conferir", action="store_true", help="só confere, não grava nada")
    parser.add_argument("--substituir", action="store_true", help="apaga os dados do Supabase antes de copiar")
    parser.add_argument("--banco-local", default=str(BANCO_LOCAL), help=argparse.SUPPRESS)
    parser.add_argument("--destino", default=None, help=argparse.SUPPRESS)  # só para os testes
    args = parser.parse_args()

    import psycopg
    destino = args.destino or getpass.getpass("Cole a DATABASE_URL do Supabase (não aparece na tela) e tecle Enter: ").strip()
    if not destino.startswith("postgres"):
        sys.exit("Isso não parece uma DATABASE_URL (deve começar com postgresql://). Nada foi feito.")
    vezes = destino.count("postgresql://") + destino.count("postgres://")
    if vezes > 1:
        sys.exit(f"O endereço foi colado {vezes} vezes seguidas (a tela não mostra o que é colado). "
                 "Rode de novo e cole UMA vez só, depois tecle Enter. Nada foi feito.")
    if "[" in destino or "]" in destino or " " in destino:
        sys.exit("O endereço ainda tem [ ] ou espaço: troque [YOUR-PASSWORD] (com os colchetes) pela senha do banco. "
                 "Nada foi feito.")
    print(f"Endereço recebido ({len(destino)} caracteres; o normal é de 100 a 200). Conectando...")
    local = ler_local(Path(args.banco_local))
    with psycopg.connect(destino, prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            if not args.conferir:
                print("Copiando o banco local para o Supabase (tudo ou nada)...")
                copiar(local, cur, args.substituir)
            ok = conferir(local, cur)
            if args.conferir:
                conn.rollback()
            elif ok:
                conn.commit()
                print("\nCÓPIA CONCLUÍDA E CONFERIDA. O envio à UAU está travado no Supabase.")
            else:
                conn.rollback()
                sys.exit("\nA conferência não bateu: NADA foi gravado no Supabase.")
    if args.conferir:
        print("\nConferência:", "tudo igual." if ok else "há diferenças (veja acima).")


if __name__ == "__main__":
    main()
