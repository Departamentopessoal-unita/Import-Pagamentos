"""Persistência: valores da contabilidade, DE/PARA, classificação dos colaboradores, preenchimentos do ciclo e
lotes de importação. Os cadastros do ERP vêm da API da UAU.

Dois bancos, o mesmo código:
  • SQLite (data/importacao_v2.sqlite3) quando a variável DATABASE_URL não existe — o sistema local de hoje;
  • Postgres (Supabase) quando DATABASE_URL existe — a versão publicada. As tabelas vêm de supabase/migrations.
O SQL daqui é escrito no formato que os dois aceitam (ON CONFLICT, RETURNING); só os "?" viram "%s" no Postgres."""
import json
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .config import (BENEFICIOS_PADRAO, CONTAS_EMPRESAS_PADRAO, DATABASE_URL, DB_PATH, ESTAGIARIO_PADRAO,
                     ITEMPROCESSO_POR_CPF_PADRAO, MARKA, MIRAUS, MES_PLANEJAMENTO_PADRAO, PROCESSOS_UAU_PADRAO,
                     TIPOS_LANCAMENTO_PADRAO)
from .parsers import BASE_CONTABILIDADE_EXTERNA, MIRAUS_COD_EMPRESA, chave_beneficio, normalizar

SCHEMA = """
-- Valores únicos que a contabilidade já enviou. Base dos DE/PARA.
CREATE TABLE IF NOT EXISTS ctb_empresas (
    cod_empresa INTEGER PRIMARY KEY,
    razao       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ctb_centros (
    cod_empresa INTEGER NOT NULL,
    chave       TEXT NOT NULL,
    descricao   TEXT NOT NULL,
    PRIMARY KEY (cod_empresa, chave)
);
CREATE TABLE IF NOT EXISTS ctb_cargos (
    chave       TEXT PRIMARY KEY,
    descricao   TEXT NOT NULL
);
-- Combinações empresa + centro de custo + cargo vistas na contabilidade. Base do DE/PARA de cargos.
CREATE TABLE IF NOT EXISTS ctb_cargos_obra (
    cod_empresa  INTEGER NOT NULL,
    centro_chave TEXT NOT NULL,
    cargo_chave  TEXT NOT NULL,
    PRIMARY KEY (cod_empresa, centro_chave, cargo_chave)
);
-- Combinações empresa + obra (já do UAU) + função vistas nas planilhas de benefício admissional.
-- Aparecem em Preenchimentos › Cargo para receber o vínculo de planejamento.
CREATE TABLE IF NOT EXISTS ben_cargos_obra (
    empresa_erp  INTEGER NOT NULL,
    obra_erp     TEXT NOT NULL,
    cargo_chave  TEXT NOT NULL,
    PRIMARY KEY (empresa_erp, obra_erp, cargo_chave)
);
-- DE/PARA
CREATE TABLE IF NOT EXISTS depara_empresas (
    cod_empresa_contabilidade INTEGER PRIMARY KEY,
    empresa_erp               INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS depara_obras (
    cod_empresa_contabilidade INTEGER NOT NULL,
    centro_chave              TEXT NOT NULL,
    obra_erp                  TEXT NOT NULL,
    PRIMARY KEY (cod_empresa_contabilidade, centro_chave)
);
CREATE TABLE IF NOT EXISTS depara_cargos (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    empresa_erp         INTEGER NOT NULL,
    cargo_chave         TEXT NOT NULL,
    obra_erp            TEXT NOT NULL,
    insumo              TEXT NOT NULL,
    item                TEXT,               -- obrigatório quando o vínculo tem vários itens na obra
    UNIQUE (empresa_erp, cargo_chave, obra_erp)
);
-- Classificação de cada colaborador (por CPF) numa linha do planejamento da UAU. Vale para as próximas
-- importações enquanto empresa, obra e vínculo do colaborador continuarem os mesmos.
CREATE TABLE IF NOT EXISTS colaborador_classificacao (
    cpf                 TEXT PRIMARY KEY,
    empresa_erp         INTEGER NOT NULL,
    obra_erp            TEXT NOT NULL,
    insumo              TEXT NOT NULL,
    produto             INTEGER NOT NULL,
    contrato            INTEGER NOT NULL,
    item                TEXT NOT NULL,
    servico             TEXT,
    descricao_servico   TEXT,
    descricao_obra      TEXT,
    automatica          INTEGER NOT NULL DEFAULT 0,   -- 1 = vínculo com uma única opção na obra
    atualizado_em       TEXT NOT NULL
);
-- Obra e vínculo de planejamento definidos por colaborador (aba Colaboradores), no lugar do DE/PARA de obra e
-- cargo. Usado na Contabilidade Marka: a empresa UAU é fixa (45) e cada pessoa recebe a sua obra e o seu vínculo.
CREATE TABLE IF NOT EXISTS colaborador_destino (
    cpf           TEXT PRIMARY KEY,
    empresa_erp   INTEGER NOT NULL,
    obra_erp      TEXT,
    insumo        TEXT,
    atualizado_em TEXT NOT NULL
);
-- Colaboradores que não constam no arquivo de Empregados (ex.: só no Relatório de Líquidos): empresa, obra e
-- vínculo preenchidos uma única vez na aba Colaboradores e usados em todas as importações seguintes.
CREATE TABLE IF NOT EXISTS colaborador_avulso (
    cpf           TEXT PRIMARY KEY,
    nome          TEXT,
    empresa_erp   INTEGER,
    obra_erp      TEXT,
    insumo        TEXT,
    atualizado_em TEXT NOT NULL
);
-- Benefício admissional (aba LANÇAMENTO): empresa e obra vêm pelo nome; cada par é ligado uma vez à empresa e
-- obra do UAU (automatico = 1: deduzido do cadastro dos colaboradores do par).
CREATE TABLE IF NOT EXISTS beneficio_destino (
    empresa_chave TEXT NOT NULL,
    obra_chave    TEXT NOT NULL,
    empresa_nome  TEXT,
    obra_nome     TEXT,
    empresa_erp   INTEGER,
    obra_erp      TEXT,
    automatico    INTEGER NOT NULL DEFAULT 0,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (empresa_chave, obra_chave)
);
-- Vínculo de benefícios escolhido para uma obra do UAU (quando o planejamento não tem um único vínculo de
-- benefícios com uma única linha, que é escolhido sozinho).
CREATE TABLE IF NOT EXISTS beneficio_vinculo (
    empresa_erp   INTEGER NOT NULL,
    obra_erp      TEXT NOT NULL,
    insumo        TEXT NOT NULL,
    produto       INTEGER NOT NULL,
    contrato      INTEGER NOT NULL,
    item          TEXT NOT NULL,
    servico       TEXT,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (empresa_erp, obra_erp)
);
-- Histórico: foto de cada importação gravada (uma por tipo + competência; gravar de novo substitui).
-- tipo: salario | adiantamento | encargos. A extração do arquivo sai sempre desta foto.
CREATE TABLE IF NOT EXISTS historico (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo          TEXT NOT NULL,
    competencia   TEXT NOT NULL,          -- AAAA-MM
    gravado_em    TEXT NOT NULL,
    lote_id       TEXT,
    base_id       INTEGER,                -- encargos: histórico de salários usado como peso
    assinatura    TEXT NOT NULL,          -- hash das linhas, para saber se a tela mudou depois de gravar
    resumo        TEXT NOT NULL,
    linhas        TEXT NOT NULL,
    preenchimentos TEXT NOT NULL,
    UNIQUE (tipo, competencia)
);
CREATE TABLE IF NOT EXISTS configuracoes (
    chave   TEXT PRIMARY KEY,
    valor   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lotes (
    id          TEXT PRIMARY KEY,
    criado_em   TEXT NOT NULL,
    origem      TEXT NOT NULL    -- JSON com os dados da contabilidade já lidos
);
-- Processos gerados no UAU (ProcessoPagamento/GerarProcesso): um por linha da gravação.
-- situacao: enviando (chamada em curso; se o sistema cair aqui, conferir no UAU) | gerado | erro |
--           integrado (rota XML: na fila de integração do UAU, aguardando a confirmação do lote).
CREATE TABLE IF NOT EXISTS processos_uau (
    historico_id     INTEGER NOT NULL,
    numero           INTEGER NOT NULL,      -- NUMERO da linha na gravação
    situacao         TEXT NOT NULL,
    numero_processo  INTEGER,
    mensagem         TEXT,
    atualizado_em    TEXT NOT NULL,
    numero_nota      TEXT,                  -- documento fiscal (GerarNotaFiscal) vinculado ao processo
    observacao_ok    INTEGER NOT NULL DEFAULT 0,  -- ObservacaoPagamento gravada (ManutencaoProcesso)
    PRIMARY KEY (historico_id, numero)
);
"""

PREENCHIMENTOS_PADRAO = {
    "vencimento": None,
    "mes_referencia": None,
    "mes_planejamento": MES_PLANEJAMENTO_PADRAO,
    "observacao": "",
    "tipo_codigo": None,
}


POSTGRES = bool(DATABASE_URL)
_pool = None
# Usuário logado na requisição em curso (id em "perfis"). Preenchido pelo servidor; vazio no sistema local.
usuario_atual: ContextVar[Optional[str]] = ContextVar("usuario_atual", default=None)


def _auditoria(coluna: str) -> Tuple[str, str, tuple]:
    """Trecho de INSERT para gravar quem fez a ação (só no Postgres, que tem as colunas de auditoria):
    (", coluna", ", ?", (id,)) ou vazio."""
    if POSTGRES:
        return f", {coluna}", ", ?", (usuario_atual.get(),)
    return "", "", ()


def _agora() -> str:
    """Data/hora no horário de Brasília (na Vercel o relógio do servidor é UTC)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None).isoformat(timespec="seconds")
    except Exception:  # Windows sem a base de fusos: o relógio local já é o de Brasília
        return datetime.now().isoformat(timespec="seconds")


def _json(valor: Any) -> Any:
    """Parâmetro de coluna JSON: texto no SQLite, jsonb no Postgres."""
    texto = json.dumps(valor, ensure_ascii=False, default=str)
    if POSTGRES:
        from psycopg.types.json import Jsonb
        return Jsonb(json.loads(texto), dumps=lambda v: json.dumps(v, ensure_ascii=False))
    return texto


def _ler_json(valor: Any) -> Any:
    """Coluna JSON lida do banco: o SQLite devolve texto; o Postgres, o objeto pronto."""
    return json.loads(valor) if isinstance(valor, (str, bytes)) else valor


class Linha(dict):
    """Linha de consulta que aceita r["coluna"], r[0] e dict(r), nos dois bancos."""

    def __getitem__(self, chave):
        if isinstance(chave, int):
            return list(self.values())[chave]
        return super().__getitem__(chave)


def _linha_sqlite(cursor: sqlite3.Cursor, valores: tuple) -> Linha:
    return Linha(zip([c[0] for c in cursor.description], valores))


def _linha_postgres(cursor):
    nomes = [c.name for c in cursor.description] if cursor.description else []
    return lambda valores: Linha(zip(nomes, valores))


class _ConexaoPostgres:
    """Mesma interface usada aqui com o sqlite3 (execute/executemany devolvendo cursor), trocando ? por %s."""

    def __init__(self, conn):
        self._conn = conn

    @staticmethod
    def _sql(sql: str) -> str:
        return sql.replace("%", "%%").replace("?", "%s")

    def execute(self, sql: str, parametros: Any = ()):
        cur = self._conn.cursor(row_factory=_linha_postgres)
        if parametros:
            cur.execute(self._sql(sql), parametros)
        else:
            cur.execute(sql)
        return cur

    def executemany(self, sql: str, lista: Any):
        cur = self._conn.cursor(row_factory=_linha_postgres)
        lista = list(lista)
        if lista:
            cur.executemany(self._sql(sql), lista)
        return cur


def _pool_postgres():
    global _pool
    if _pool is None:
        from psycopg_pool import ConnectionPool
        # prepare_threshold=None: o pooler do Supabase (modo transaction) não aceita prepared statements.
        _pool = ConnectionPool(DATABASE_URL, min_size=0, max_size=4, open=True, timeout=30,
                               kwargs={"prepare_threshold": None, "autocommit": False})
    return _pool


def _conectar() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)  # envio de processos grava de várias threads ao mesmo tempo
    conn.row_factory = _linha_sqlite
    return conn


@contextmanager
def transacao() -> Iterator[Any]:
    if POSTGRES:
        with _pool_postgres().connection() as conn:  # commit no fim; rollback se der erro
            yield _ConexaoPostgres(conn)
        return
    conn = _conectar()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def inicializar() -> None:
    with transacao() as conn:
        if not POSTGRES:  # no Postgres as tabelas vêm das migrations (supabase/migrations)
            conn.executescript(SCHEMA)
            # Bancos criados antes do documento fiscal/observação nos processos: acrescenta as colunas.
            colunas = {r["name"] for r in conn.execute("PRAGMA table_info(processos_uau)")}
            if "numero_nota" not in colunas:
                conn.execute("ALTER TABLE processos_uau ADD COLUMN numero_nota TEXT")
            if "observacao_ok" not in colunas:
                conn.execute("ALTER TABLE processos_uau ADD COLUMN observacao_ok INTEGER NOT NULL DEFAULT 0")
        for chave, valor in (("tipos_lancamento", TIPOS_LANCAMENTO_PADRAO),
                             ("preenchimentos", PREENCHIMENTOS_PADRAO)):
            conn.execute("INSERT INTO configuracoes (chave, valor) VALUES (?, ?) ON CONFLICT (chave) DO NOTHING",
                         (chave, _json(valor)))
        vazia = conn.execute("SELECT COUNT(*) FROM ctb_cargos_obra").fetchone()[0] == 0
        lotes = [_ler_json(r["origem"]) for r in conn.execute("SELECT origem FROM lotes")] if vazia else []
    # Bancos criados antes da tabela ctb_cargos_obra: reconstrói as combinações a partir dos lotes salvos.
    for origem in lotes:
        registrar_valores_contabilidade(origem.get("empregados") or [])


def _config(chave: str) -> Any:
    with transacao() as conn:
        r = conn.execute("SELECT valor FROM configuracoes WHERE chave = ?", (chave,)).fetchone()
    return _ler_json(r["valor"]) if r else None


def _salvar_config(chave: str, valor: Any) -> None:
    col, marca, quem = _auditoria("atualizado_por")
    extra = ", atualizado_por = excluded.atualizado_por, atualizado_em_utc = now()" if POSTGRES else ""
    with transacao() as conn:
        conn.execute(f"INSERT INTO configuracoes (chave, valor{col}) VALUES (?, ?{marca}) "
                     f"ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor{extra}", (chave, _json(valor)) + quem)


def obter_config(chave: str) -> Any:
    return _config(chave)


def criar_config(chave: str, valor: Any) -> bool:
    """Cria a configuração só se ela ainda não existe (True = criou). Base do envio passo a passo."""
    with transacao() as conn:
        return conn.execute("INSERT INTO configuracoes (chave, valor) VALUES (?, ?) ON CONFLICT (chave) DO NOTHING",
                            (chave, _json(valor))).rowcount == 1


def trocar_config(chave: str, antes: Any, depois: Any) -> bool:
    """Troca atômica: grava `depois` só se o valor atual ainda é `antes` (ninguém mexeu no meio)."""
    with transacao() as conn:
        return conn.execute("UPDATE configuracoes SET valor = ? WHERE chave = ? AND valor = ?",
                            (_json(depois), chave, _json(antes))).rowcount == 1


def remover_config_se_igual(chave: str, antes: Any) -> bool:
    with transacao() as conn:
        return conn.execute("DELETE FROM configuracoes WHERE chave = ? AND valor = ?", (chave, _json(antes))).rowcount == 1


# ---------------------------------------------------------------------------
# Preenchimentos do ciclo e tipos de lançamento
# ---------------------------------------------------------------------------
def obter_preenchimentos() -> Dict[str, Any]:
    return {**PREENCHIMENTOS_PADRAO, **(_config("preenchimentos") or {})}


def salvar_preenchimentos(dados: Dict[str, Any]) -> None:
    _salvar_config("preenchimentos", {k: dados.get(k) for k in PREENCHIMENTOS_PADRAO})


def obter_tipos_lancamento() -> List[Dict[str, str]]:
    return _config("tipos_lancamento") or TIPOS_LANCAMENTO_PADRAO


def salvar_tipos_lancamento(tipos: List[Dict[str, str]]) -> None:
    _salvar_config("tipos_lancamento", tipos)


# ---------------------------------------------------------------------------
# Histórico de importações gravadas
# ---------------------------------------------------------------------------
_CAMPOS_HISTORICO = "id, tipo, competencia, gravado_em, lote_id, base_id, assinatura, resumo"


def gravar_historico(registro: Dict[str, Any]) -> int:
    """Grava (ou substitui) a foto da importação do tipo + competência. Devolve o id."""
    with transacao() as conn:
        conn.execute("DELETE FROM historico WHERE tipo = ? AND competencia = ?", (registro["tipo"], registro["competencia"]))
        col, marca, quem = _auditoria("gravado_por")
        cur = conn.execute(
            "INSERT INTO historico (tipo, competencia, gravado_em, lote_id, base_id, assinatura, resumo, linhas, "
            f"preenchimentos{col}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?{marca}) RETURNING id",
            (registro["tipo"], registro["competencia"], _agora(),
             registro.get("lote_id"), registro.get("base_id"), registro["assinatura"],
             _json(registro["resumo"]), _json(registro["linhas"]), _json(registro["preenchimentos"])) + quem)
        return cur.fetchone()[0]


def atualizar_historico(id_registro: int, registro: Dict[str, Any], numeros_removidos: List[int]) -> None:
    """Atualiza a gravação mantendo o id (os processos do UAU e as bases de rateio continuam ligados a ela).
    Tira do registro de processos as linhas que saíram (só linhas sem processo no UAU chegam aqui)."""
    quem = ", gravado_por = ?" if POSTGRES else ""
    with transacao() as conn:
        conn.execute("UPDATE historico SET gravado_em = ?, lote_id = ?, assinatura = ?, resumo = ?, linhas = ?, "
                     f"preenchimentos = ?{quem} WHERE id = ?",
                     (_agora(), registro.get("lote_id"), registro["assinatura"], _json(registro["resumo"]),
                      _json(registro["linhas"]), _json(registro["preenchimentos"]))
                     + ((usuario_atual.get(),) if POSTGRES else ()) + (id_registro,))
        conn.executemany("DELETE FROM processos_uau WHERE historico_id = ? AND numero = ?",
                         [(id_registro, n) for n in numeros_removidos])


def _historico_meta(r: Linha) -> Dict[str, Any]:
    return {"id": r["id"], "tipo": r["tipo"], "competencia": r["competencia"], "gravado_em": r["gravado_em"],
            "lote_id": r["lote_id"], "base_id": r["base_id"], "assinatura": r["assinatura"], "resumo": _ler_json(r["resumo"])}


def listar_historico(tipo: Optional[str] = None) -> List[Dict[str, Any]]:
    with transacao() as conn:
        sql = f"SELECT {_CAMPOS_HISTORICO} FROM historico" + (" WHERE tipo = ?" if tipo else "") + \
              " ORDER BY competencia DESC, gravado_em DESC"
        return [_historico_meta(r) for r in conn.execute(sql, (tipo,) if tipo else ())]


def obter_historico(id_registro: int, com_linhas: bool = True) -> Optional[Dict[str, Any]]:
    with transacao() as conn:
        r = conn.execute("SELECT * FROM historico WHERE id = ?", (id_registro,)).fetchone()
    if not r:
        return None
    registro = _historico_meta(r)
    if com_linhas:
        registro["linhas"] = _ler_json(r["linhas"])
        registro["preenchimentos"] = _ler_json(r["preenchimentos"])
    return registro


# Linhas das gravações guardadas em memória enquanto a gravação não muda (gravar de novo troca gravado_em e
# assinatura). As telas de Guias e de encargos liam todas as gravações de salário, uma consulta por gravação, a cada
# abertura; agora é uma consulta só, e só das que mudaram. Quem recebe as linhas não pode alterá-las.
_linhas_em_memoria: Dict[int, Tuple[Tuple[Any, Any], List[Dict[str, Any]]]] = {}


def linhas_das_gravacoes(metas: List[Dict[str, Any]]) -> Dict[int, List[Dict[str, Any]]]:
    """{id: linhas} das gravações listadas (metas de listar_historico)."""
    versao = {m["id"]: (str(m["gravado_em"]), m["assinatura"]) for m in metas}
    faltam = [i for i, v in versao.items() if (_linhas_em_memoria.get(i) or (None,))[0] != v]
    if faltam:
        if len(_linhas_em_memoria) > 300:
            _linhas_em_memoria.clear()
        with transacao() as conn:
            for r in conn.execute("SELECT id, gravado_em, assinatura, linhas FROM historico WHERE id IN ("
                                  + ", ".join("?" for _ in faltam) + ")", tuple(faltam)):
                _linhas_em_memoria[r["id"]] = ((str(r["gravado_em"]), r["assinatura"]), _ler_json(r["linhas"]) or [])
    return {i: (_linhas_em_memoria.get(i) or (None, []))[1] for i in versao}


def historico_do_lote(id_lote: str, tipo: str) -> Optional[Dict[str, Any]]:
    """Gravação feita a partir desta importação (lote), deste tipo."""
    with transacao() as conn:
        r = conn.execute(f"SELECT {_CAMPOS_HISTORICO} FROM historico WHERE lote_id = ? AND tipo = ? ORDER BY id DESC LIMIT 1",
                         (id_lote, tipo)).fetchone()
    return _historico_meta(r) if r else None


def empresas_das_gravacoes(metas: List[Dict[str, Any]]) -> Dict[int, List[Any]]:
    """{id: empresas UAU} das gravações listadas (metas de listar_historico). Vem do resumo; só as gravações antigas,
    que não guardam a lista no resumo, leem as linhas (uma consulta só, com o cache de linhas_das_gravacoes).
    Antes a tela do Histórico lia a gravação inteira, uma consulta por gravação, só para saber as empresas."""
    empresas = {m["id"]: (m.get("resumo") or {}).get("empresas") for m in metas}
    antigas = [m for m in metas if empresas[m["id"]] is None]
    if antigas:
        for i, linhas in linhas_das_gravacoes(antigas).items():
            empresas[i] = sorted({l.get("EMPRESA") for l in linhas}, key=lambda e: (e is None, str(e)))
    return empresas


def empresas_do_historico(id_registro: int) -> List[Any]:
    """Empresas UAU das linhas da gravação (gravações antigas não guardam a lista no resumo)."""
    with transacao() as conn:
        r = conn.execute(f"SELECT {_CAMPOS_HISTORICO} FROM historico WHERE id = ?", (id_registro,)).fetchone()
    return empresas_das_gravacoes([_historico_meta(r)])[id_registro] if r else []


def historico_do_tipo(tipo: str, competencia: str) -> Optional[Dict[str, Any]]:
    with transacao() as conn:
        r = conn.execute(f"SELECT {_CAMPOS_HISTORICO} FROM historico WHERE tipo = ? AND competencia = ?",
                         (tipo, competencia)).fetchone()
    return _historico_meta(r) if r else None


def processos_das_gravacoes(ids: List[int]) -> Dict[int, Dict[int, Dict[str, Any]]]:
    """processos_da_gravacao de várias gravações numa consulta só: {id da gravação: {NUMERO: situação...}}."""
    por_gravacao: Dict[int, Dict[int, Dict[str, Any]]] = {i: {} for i in ids}
    if not ids:
        return por_gravacao
    with transacao() as conn:
        for r in conn.execute("SELECT historico_id, numero, situacao, numero_processo, mensagem, atualizado_em, numero_nota, "
                              "observacao_ok FROM processos_uau WHERE historico_id IN (" + ", ".join("?" for _ in ids)
                              + ")", tuple(ids)):
            linha = dict(r)
            por_gravacao.setdefault(linha.pop("historico_id"), {})[r["numero"]] = linha
    return por_gravacao


def processos_da_gravacao(id_registro: int) -> Dict[int, Dict[str, Any]]:
    """Situação de cada linha já enviada ao UAU: {NUMERO da linha: {situacao, numero_processo, mensagem, ...}}."""
    with transacao() as conn:
        return {r["numero"]: dict(r) for r in conn.execute(
            "SELECT numero, situacao, numero_processo, mensagem, atualizado_em, numero_nota, observacao_ok "
            "FROM processos_uau WHERE historico_id = ?", (id_registro,))}


def registrar_processo(id_registro: int, numero: int, situacao: str, numero_processo: Optional[int] = None,
                       mensagem: Optional[str] = None) -> None:
    """Nova situação da linha (zera documento fiscal e observação: valem para o processo registrado aqui)."""
    col, marca, quem = _auditoria("enviado_por")
    extra = ", enviado_por = excluded.enviado_por" if POSTGRES else ""
    with transacao() as conn:
        conn.execute("INSERT INTO processos_uau (historico_id, numero, situacao, numero_processo, mensagem, "
                     f"atualizado_em, numero_nota, observacao_ok{col}) VALUES (?, ?, ?, ?, ?, ?, NULL, 0{marca}) "
                     "ON CONFLICT (historico_id, numero) DO UPDATE SET situacao = excluded.situacao, "
                     "numero_processo = excluded.numero_processo, mensagem = excluded.mensagem, "
                     f"atualizado_em = excluded.atualizado_em, numero_nota = NULL, observacao_ok = 0{extra}",
                     (id_registro, numero, situacao, numero_processo, mensagem, _agora()) + quem)


def registrar_complemento(id_registro: int, numero: int, numero_nota: Optional[str], observacao_ok: bool,
                          mensagem: Optional[str]) -> None:
    """Documento fiscal e observação de um processo já gerado (não muda a situação nem o número do processo)."""
    with transacao() as conn:
        conn.execute("UPDATE processos_uau SET numero_nota = ?, observacao_ok = ?, mensagem = ?, atualizado_em = ? "
                     "WHERE historico_id = ? AND numero = ?",
                     (numero_nota, int(observacao_ok), mensagem, _agora(), id_registro, numero))


def qtd_processos_no_uau(id_registro: int) -> int:
    """Linhas com processo gerado (ou com envio em curso) no UAU: a gravação não pode mais ser trocada."""
    with transacao() as conn:
        # "integrado" (fila de integração XML, lote não confirmado) não é processo: não trava exclusão/substituição.
        return conn.execute("SELECT COUNT(*) FROM processos_uau WHERE historico_id = ? "
                            "AND situacao IN ('gerado', 'enviando')",
                            (id_registro,)).fetchone()[0]


def obter_bases_encargos() -> Dict[str, int]:
    """Base de rateio de cada empresa: {empresa UAU: id do histórico de salários}. Aceita o formato antigo
    (uma base só para todas as empresas), que vira a base de cada empresa com guia."""
    bases = _config("bases_encargos")
    if bases is None and _config("base_encargos"):
        bases = {emp: _config("base_encargos") for emp in obter_guias()}
    return {str(k): int(v) for k, v in (bases or {}).items() if v}


def salvar_bases_encargos(bases: Dict[str, int]) -> None:
    _salvar_config("bases_encargos", {str(int(k)): int(v) for k, v in bases.items() if v})


def excluir_historico(id_registro: int) -> bool:
    """Exclui a gravação e tira-a das bases de rateio que a usavam."""
    with transacao() as conn:
        apagou = conn.execute("DELETE FROM historico WHERE id = ?", (id_registro,)).rowcount > 0
        conn.execute("DELETE FROM processos_uau WHERE historico_id = ?", (id_registro,))
    if apagou:
        salvar_bases_encargos({k: v for k, v in obter_bases_encargos().items() if v != id_registro})
    return apagou


def obter_guias() -> Dict[str, Dict[str, float]]:
    """Valor das guias de encargos do ciclo: {empresa UAU: {id do encargo: valor}}."""
    return _config("guias_encargos") or {}


def salvar_guias(guias: Dict[str, Dict[str, float]]) -> None:
    limpas = {str(int(emp)): {k: round(float(v), 2) for k, v in valores.items() if v}
              for emp, valores in guias.items()}
    _salvar_config("guias_encargos", {emp: v for emp, v in limpas.items() if v})


def obter_pagamentos_guias() -> Dict[str, Dict[str, Dict[str, str]]]:
    """Vencimento e forma de pagamento de cada guia:
    {empresa UAU: {id do encargo: {"vencimento": "AAAA-MM-DD", "forma": "barras" | "pix" | "", "codigo": "..."}}}."""
    return _config("pagamentos_guias") or {}


def salvar_pagamentos_guias(pagamentos: Dict[str, Dict[str, Dict[str, str]]]) -> None:
    limpos = {str(int(emp)): {enc: {k: str(p.get(k) or "").strip() for k in ("vencimento", "forma", "codigo")}
                              for enc, p in guias.items() if any(p.values())}
              for emp, guias in pagamentos.items()}
    _salvar_config("pagamentos_guias", {emp: g for emp, g in limpos.items() if g})


def obter_contas_empresas() -> Dict[str, Dict[str, str]]:
    """Banco e conta pagadora por empresa UAU: {"8": {"banco": "341", "conta": "98423-0"}}."""
    contas = _config("contas_empresas")
    return CONTAS_EMPRESAS_PADRAO if contas is None else contas


def salvar_contas_empresas(contas: Dict[str, Dict[str, str]]) -> None:
    limpas = {str(int(emp)): {k: str(c.get(k) or "").strip() for k in ("banco", "conta")} for emp, c in contas.items()}
    _salvar_config("contas_empresas", {emp: c for emp, c in limpas.items() if c["banco"] or c["conta"]})


def obter_processos_uau() -> Dict[str, Any]:
    salvo = _config("processos_uau") or {}
    # Versões anteriores guardavam unidade(s) e o tipo de emissão do Itaú; hoje o TipoEmissao é o da linha.
    return {**PROCESSOS_UAU_PADRAO, **{k: v for k, v in salvo.items() if k in PROCESSOS_UAU_PADRAO}}


def salvar_processos_uau(dados: Dict[str, Any]) -> None:
    _salvar_config("processos_uau", {k: dados[k] for k in PROCESSOS_UAU_PADRAO})


def obter_itemprocesso_por_cpf() -> List[Dict[str, str]]:
    """ITEMPROCESSO próprio de alguns colaboradores (ex.: pró-labore): [{cpf, codigo, descricao}]."""
    regras = _config("itemprocesso_por_cpf")
    return ITEMPROCESSO_POR_CPF_PADRAO if regras is None else regras


def salvar_itemprocesso_por_cpf(regras: List[Dict[str, str]]) -> None:
    _salvar_config("itemprocesso_por_cpf", regras)


def obter_beneficios() -> List[Dict[str, str]]:
    """Benefícios admissionais: [{nome usado na planilha, codigo ITEMPROCESSO}]."""
    beneficios = _config("beneficios")
    return BENEFICIOS_PADRAO if beneficios is None else beneficios


def salvar_beneficios(beneficios: List[Dict[str, str]]) -> None:
    _salvar_config("beneficios", beneficios)


def obter_estagiario() -> Dict[str, Any]:
    return {**ESTAGIARIO_PADRAO, **(_config("estagiario") or {})}


def salvar_estagiario(dados: Dict[str, Any]) -> None:
    _salvar_config("estagiario", {k: dados[k] for k in ESTAGIARIO_PADRAO})


# ---------------------------------------------------------------------------
# Valores únicos da contabilidade
# ---------------------------------------------------------------------------
def registrar_valores_contabilidade(empregados: List[Dict[str, Any]]) -> None:
    """Acumula empresas, centros de custo e cargos vistos nos arquivos da contabilidade."""
    empresas = {e["cod_empresa"]: e["razao_empresa"] for e in empregados if e["cod_empresa"] is not None}
    centros = {(e["cod_empresa"], normalizar(e["centro_custo"])): e["centro_custo"]
               for e in empregados if e["cod_empresa"] is not None and e["centro_custo"]}
    cargos = {normalizar(e["cargo"]): e["cargo"] for e in empregados if e["cargo"]}
    cargos_obra = {(e["cod_empresa"], normalizar(e["centro_custo"]), normalizar(e["cargo"]))
                   for e in empregados if e["cod_empresa"] is not None and e["centro_custo"] and e["cargo"]}
    with transacao() as conn:
        # O Empregados novo não traz a razão social: mantém a já gravada quando vier vazia.
        conn.executemany("INSERT INTO ctb_empresas VALUES (?, ?) ON CONFLICT (cod_empresa) "
                         "DO UPDATE SET razao = CASE WHEN excluded.razao <> '' THEN excluded.razao ELSE ctb_empresas.razao END",
                         list(empresas.items()))
        conn.executemany("INSERT INTO ctb_centros VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                         [(cod, chave, desc) for (cod, chave), desc in centros.items()])
        conn.executemany("INSERT INTO ctb_cargos VALUES (?, ?) ON CONFLICT DO NOTHING", list(cargos.items()))
        conn.executemany("INSERT INTO ctb_cargos_obra VALUES (?, ?, ?) ON CONFLICT DO NOTHING", sorted(cargos_obra))


def registrar_cargos_beneficio(beneficios: List[Dict[str, Any]]) -> None:
    """Acumula as combinações empresa + obra (UAU) + função das planilhas de benefício admissional."""
    with transacao() as conn:
        conn.executemany("INSERT INTO ctb_cargos VALUES (?, ?) ON CONFLICT DO NOTHING",
                         sorted({(normalizar(b["funcao"]), b["funcao"]) for b in beneficios if b.get("funcao")}))
        conn.executemany("INSERT INTO ben_cargos_obra VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                         sorted({(b["empresa"], b["obra"], normalizar(b["funcao"])) for b in beneficios if b.get("funcao")}))


def descricoes_cargos(cod_empresa: int) -> List[str]:
    """Nomes dos cargos já vistos numa empresa da contabilidade (ex.: a Miraus)."""
    with transacao() as conn:
        return [r[0] for r in conn.execute(
            "SELECT DISTINCT cg.descricao FROM ctb_cargos_obra co JOIN ctb_cargos cg ON cg.chave = co.cargo_chave "
            "WHERE co.cod_empresa = ?", (cod_empresa,))]


def valores_contabilidade() -> Dict[str, List[Dict[str, Any]]]:
    """Listas de DE/PARA: cada item já vem com o destino ERP configurado (ou None)."""
    with transacao() as conn:
        empresas = [dict(r) for r in conn.execute(
            "SELECT e.cod_empresa, e.razao, d.empresa_erp FROM ctb_empresas e "
            "LEFT JOIN depara_empresas d ON d.cod_empresa_contabilidade = e.cod_empresa "
            "ORDER BY e.cod_empresa")]
        centros = [dict(r) for r in conn.execute(
            "SELECT c.cod_empresa, c.chave, c.descricao, e.empresa_erp, o.obra_erp "
            "FROM ctb_centros c "
            "LEFT JOIN depara_empresas e ON e.cod_empresa_contabilidade = c.cod_empresa "
            "LEFT JOIN depara_obras o ON o.cod_empresa_contabilidade = c.cod_empresa "
            "AND o.centro_chave = c.chave ORDER BY c.cod_empresa, c.descricao")]
        # Empresa - Obra - Cargo da contabilidade, com a empresa/obra do ERP (DE/PARA) e o vínculo preenchido.
        cargos = [dict(r) for r in conn.execute(
            "SELECT co.cod_empresa, co.centro_chave, co.cargo_chave, "
            "COALESCE(ce.descricao, co.centro_chave) AS centro, COALESCE(cg.descricao, co.cargo_chave) AS cargo, "
            "e.empresa_erp, o.obra_erp, d.id, d.insumo, d.item "
            "FROM ctb_cargos_obra co "
            "LEFT JOIN ctb_centros ce ON ce.cod_empresa = co.cod_empresa AND ce.chave = co.centro_chave "
            "LEFT JOIN ctb_cargos cg ON cg.chave = co.cargo_chave "
            "LEFT JOIN depara_empresas e ON e.cod_empresa_contabilidade = co.cod_empresa "
            "LEFT JOIN depara_obras o ON o.cod_empresa_contabilidade = co.cod_empresa "
            "AND o.centro_chave = co.centro_chave "
            "LEFT JOIN depara_cargos d ON d.empresa_erp = e.empresa_erp AND d.obra_erp = o.obra_erp "
            "AND d.cargo_chave = co.cargo_chave "
            "ORDER BY co.cod_empresa, centro, cargo")]
        # (Benefício admissional não entra aqui desde 06/11/2026: usa o vínculo de benefícios da obra.)
        # Funções da Contabilidade Miraus: empresa 43 / obra P021C fixas; só falta o vínculo de cada função.
        miraus = [dict(r) for r in conn.execute(
            "SELECT 'Miraus' AS cod_empresa, 'MIRAUS|' || ? AS centro_chave, co.cargo_chave, "
            "'Obra ' || ? AS centro, COALESCE(cg.descricao, co.cargo_chave) AS cargo, "
            "? AS empresa_erp, ? AS obra_erp, d.id, d.insumo, d.item, 'miraus' AS fonte "
            "FROM (SELECT DISTINCT cargo_chave FROM ctb_cargos_obra WHERE cod_empresa = ?) co "
            "LEFT JOIN ctb_cargos cg ON cg.chave = co.cargo_chave "
            "LEFT JOIN depara_cargos d ON d.empresa_erp = ? AND d.obra_erp = ? AND d.cargo_chave = co.cargo_chave "
            "ORDER BY cargo",
            (MIRAUS["obra_erp"], MIRAUS["obra_erp"], MIRAUS["empresa_erp"], MIRAUS["obra_erp"], MIRAUS_COD_EMPRESA,
             MIRAUS["empresa_erp"], MIRAUS["obra_erp"]))]
    vistos = {(c["empresa_erp"], c["obra_erp"], c["cargo_chave"]) for c in cargos}
    cargos += [c for c in miraus if (c["empresa_erp"], c["obra_erp"], c["cargo_chave"]) not in vistos]
    # Marka e Miraus (outras contabilidades): fora das abas Empresa e Obra; os códigos delas ficam acima da base.
    da_nossa = lambda x: not isinstance(x["cod_empresa"], int) or x["cod_empresa"] < BASE_CONTABILIDADE_EXTERNA  # noqa: E731
    return {"empresas": [e for e in empresas if da_nossa(e)], "centros": [c for c in centros if da_nossa(c)],
            "cargos": [c for c in cargos if da_nossa(c)]}


# ---------------------------------------------------------------------------
# DE/PARA
# ---------------------------------------------------------------------------
def salvar_depara_empresa(cod_empresa: int, empresa_erp: int) -> None:
    with transacao() as conn:
        conn.execute("INSERT INTO depara_empresas VALUES (?, ?) ON CONFLICT (cod_empresa_contabilidade) "
                     "DO UPDATE SET empresa_erp = excluded.empresa_erp", (cod_empresa, empresa_erp))


def empresas_erp_do_depara() -> List[int]:
    with transacao() as conn:
        return [r[0] for r in conn.execute("SELECT DISTINCT empresa_erp FROM depara_empresas ORDER BY empresa_erp")]


def remover_depara_empresa(cod_empresa: int) -> bool:
    with transacao() as conn:
        return conn.execute("DELETE FROM depara_empresas WHERE cod_empresa_contabilidade = ?",
                            (cod_empresa,)).rowcount > 0


def remover_classificacoes(cpfs: List[str]) -> int:
    with transacao() as conn:
        return conn.executemany("DELETE FROM colaborador_classificacao WHERE cpf = ?", [(c,) for c in cpfs]).rowcount


def empresa_erp_da_contabilidade(cod_empresa: int) -> Optional[int]:
    with transacao() as conn:
        r = conn.execute("SELECT empresa_erp FROM depara_empresas WHERE cod_empresa_contabilidade = ?",
                         (cod_empresa,)).fetchone()
    return r["empresa_erp"] if r else None


def salvar_depara_obra(cod_empresa: int, centro_descricao: str, obra_erp: str) -> None:
    with transacao() as conn:
        conn.execute("INSERT INTO depara_obras VALUES (?, ?, ?) ON CONFLICT "
                     "(cod_empresa_contabilidade, centro_chave) DO UPDATE SET obra_erp = excluded.obra_erp",
                     (cod_empresa, normalizar(centro_descricao), obra_erp))


def listar_depara_obras() -> List[Dict[str, Any]]:
    with transacao() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT o.cod_empresa_contabilidade, o.centro_chave, o.obra_erp, e.empresa_erp, c.descricao "
            "FROM depara_obras o "
            "LEFT JOIN depara_empresas e ON e.cod_empresa_contabilidade = o.cod_empresa_contabilidade "
            "LEFT JOIN ctb_centros c ON c.cod_empresa = o.cod_empresa_contabilidade AND c.chave = o.centro_chave "
            "ORDER BY o.cod_empresa_contabilidade, o.obra_erp")]


def remover_depara_obra(cod_empresa: int, centro_chave: str) -> bool:
    with transacao() as conn:
        return conn.execute("DELETE FROM depara_obras WHERE cod_empresa_contabilidade = ? AND centro_chave = ?",
                            (cod_empresa, centro_chave)).rowcount > 0


def salvar_depara_cargo(empresa_erp: int, cargo: str, obra_erp: str, insumo: str,
                        item: Optional[str] = None) -> None:
    with transacao() as conn:
        conn.execute(
            "INSERT INTO depara_cargos (empresa_erp, cargo_chave, obra_erp, insumo, item) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (empresa_erp, cargo_chave, obra_erp) DO UPDATE SET "
            "insumo = excluded.insumo, item = excluded.item",
            (empresa_erp, normalizar(cargo), obra_erp, insumo, item or None))


def listar_depara_cargos() -> List[Dict[str, Any]]:
    with transacao() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT d.id, d.empresa_erp, d.obra_erp, d.insumo, d.item, d.cargo_chave, "
            "COALESCE(c.descricao, d.cargo_chave) AS cargo "
            "FROM depara_cargos d LEFT JOIN ctb_cargos c ON c.chave = d.cargo_chave "
            "ORDER BY d.empresa_erp, d.obra_erp, cargo")]


def remover_depara_cargo(id_registro: int) -> bool:
    with transacao() as conn:
        return conn.execute("DELETE FROM depara_cargos WHERE id = ?", (id_registro,)).rowcount > 0


def importar_depara(obras: List[Dict[str, Any]], cargos: List[Dict[str, Any]]) -> Dict[str, int]:
    """Carga a partir da planilha 'Estrutura do DE-PARA'. Substitui o DE/PARA inteiro."""
    empresas = {o["cod_empresa_contabilidade"]: o["empresa_erp"] for o in obras}
    with transacao() as conn:
        conn.execute("DELETE FROM depara_empresas")
        conn.execute("DELETE FROM depara_obras")
        conn.execute("DELETE FROM depara_cargos")
        conn.executemany("INSERT INTO depara_empresas VALUES (?, ?)", list(empresas.items()))
        conn.executemany("INSERT INTO depara_obras VALUES (?, ?, ?) ON CONFLICT (cod_empresa_contabilidade, centro_chave) "
                         "DO UPDATE SET obra_erp = excluded.obra_erp",
                         [(o["cod_empresa_contabilidade"], normalizar(o["obra_contabilidade"]), o["obra_erp"])
                          for o in obras])
        conn.executemany(
            "INSERT INTO depara_cargos (empresa_erp, cargo_chave, obra_erp, insumo, item) "
            "VALUES (?, ?, ?, ?, NULL) ON CONFLICT (empresa_erp, cargo_chave, obra_erp) "
            "DO UPDATE SET insumo = excluded.insumo, item = NULL",
            [(c["empresa_erp"], normalizar(c["cargo_contabilidade"]), c["obra_erp"], c["insumo"]) for c in cargos])
    return {"obras": len(obras), "cargos": len(cargos)}


def classificacao_vale(classificacao: Optional[Dict[str, Any]], empresa_erp: Any, obra_erp: Any, insumo: Any) -> bool:
    """A classificação salva só vale se o colaborador continua na mesma empresa, obra e vínculo."""
    return bool(classificacao) and (classificacao["empresa_erp"], classificacao["obra_erp"], classificacao["insumo"]) \
        == (empresa_erp, obra_erp, insumo)


def carregar_destinos() -> Dict[str, Dict[str, Any]]:
    """Obra e vínculo definidos por colaborador (Contabilidade Marka), por CPF."""
    with transacao() as conn:
        return {r["cpf"]: dict(r) for r in conn.execute("SELECT * FROM colaborador_destino")}


def salvar_destino(cpf: str, empresa_erp: int, obra_erp: Optional[str], insumo: Optional[str]) -> None:
    with transacao() as conn:
        conn.execute("INSERT INTO colaborador_destino (cpf, empresa_erp, obra_erp, insumo, atualizado_em) "
                     "VALUES (?, ?, ?, ?, ?) ON CONFLICT (cpf) DO UPDATE SET empresa_erp = excluded.empresa_erp, "
                     "obra_erp = excluded.obra_erp, insumo = excluded.insumo, atualizado_em = excluded.atualizado_em",
                     (cpf, empresa_erp, obra_erp or None, insumo or None, _agora()))


def carregar_avulsos() -> Dict[str, Dict[str, Any]]:
    """Colaboradores fora do arquivo de Empregados, com empresa, obra e vínculo definidos à mão, por CPF."""
    with transacao() as conn:
        return {r["cpf"]: dict(r) for r in conn.execute("SELECT * FROM colaborador_avulso")}


def salvar_avulso(cpf: str, nome: Optional[str], empresa_erp: Optional[int], obra_erp: Optional[str],
                  insumo: Optional[str]) -> None:
    with transacao() as conn:
        conn.execute("INSERT INTO colaborador_avulso (cpf, nome, empresa_erp, obra_erp, insumo, atualizado_em) "
                     "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (cpf) DO UPDATE SET nome = excluded.nome, "
                     "empresa_erp = excluded.empresa_erp, obra_erp = excluded.obra_erp, insumo = excluded.insumo, "
                     "atualizado_em = excluded.atualizado_em",
                     (cpf, nome or None, empresa_erp, obra_erp or None, insumo or None, _agora()))


def remover_avulso(cpf: str) -> bool:
    with transacao() as conn:
        return conn.execute("DELETE FROM colaborador_avulso WHERE cpf = ?", (cpf,)).rowcount > 0


def carregar_destinos_beneficio() -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Empresa/obra do UAU de cada par empresa + obra da planilha de benefícios, pela chave dos nomes."""
    with transacao() as conn:
        return {(r["empresa_chave"], r["obra_chave"]): dict(r) for r in conn.execute("SELECT * FROM beneficio_destino")}


def salvar_destino_beneficio(empresa_nome: str, obra_nome: str, empresa_erp: Optional[int], obra_erp: Optional[str],
                             automatico: bool = False) -> None:
    with transacao() as conn:
        conn.execute("INSERT INTO beneficio_destino (empresa_chave, obra_chave, empresa_nome, obra_nome, empresa_erp, "
                     "obra_erp, automatico, atualizado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                     "ON CONFLICT (empresa_chave, obra_chave) DO UPDATE SET empresa_nome = excluded.empresa_nome, "
                     "obra_nome = excluded.obra_nome, empresa_erp = excluded.empresa_erp, obra_erp = excluded.obra_erp, "
                     "automatico = excluded.automatico, atualizado_em = excluded.atualizado_em",
                     (chave_beneficio(empresa_nome), chave_beneficio(obra_nome), empresa_nome, obra_nome, empresa_erp,
                      obra_erp or None, int(automatico), _agora()))


def ultimo_lote_beneficio() -> Optional[Dict[str, Any]]:
    """Último lote de benefício admissional enviado: {id, criado_em, origem}."""
    with transacao() as conn:
        filtro = "origem ->> 'tipo' = 'beneficio'" if POSTGRES else "origem LIKE '%\"tipo\": \"beneficio\"%'"
        r = conn.execute(f"SELECT id, criado_em, origem FROM lotes WHERE {filtro} "
                         "ORDER BY criado_em DESC LIMIT 1").fetchone()
    return r and {"id": r["id"], "criado_em": r["criado_em"], "origem": _ler_json(r["origem"])}


def carregar_vinculos_beneficio() -> Dict[Tuple[int, str], Dict[str, Any]]:
    with transacao() as conn:
        return {(r["empresa_erp"], r["obra_erp"]): dict(r) for r in conn.execute("SELECT * FROM beneficio_vinculo")}


def salvar_vinculo_beneficio(empresa_erp: int, obra_erp: str, linha: Optional[Dict[str, Any]]) -> None:
    """Vínculo de benefícios escolhido para a obra (linha do planejamento); None volta para o automático."""
    with transacao() as conn:
        conn.execute("DELETE FROM beneficio_vinculo WHERE empresa_erp = ? AND obra_erp = ?", (empresa_erp, obra_erp))
        if linha:
            conn.execute("INSERT INTO beneficio_vinculo (empresa_erp, obra_erp, insumo, produto, contrato, item, servico, "
                         "atualizado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (empresa_erp, obra_erp, linha["insumo"], linha["produto"], linha["contrato"], linha["item"],
                          linha.get("servico"), _agora()))


def carregar_classificacoes() -> Dict[str, Dict[str, Any]]:
    with transacao() as conn:
        return {r["cpf"]: dict(r) for r in conn.execute("SELECT * FROM colaborador_classificacao")}


def salvar_classificacoes(itens: List[Dict[str, Any]]) -> None:
    agora = _agora()
    with transacao() as conn:
        conn.executemany(
            "INSERT INTO colaborador_classificacao (cpf, empresa_erp, obra_erp, insumo, produto, contrato, "
            "item, servico, descricao_servico, descricao_obra, automatica, atualizado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (cpf) DO UPDATE SET "
            "empresa_erp = excluded.empresa_erp, obra_erp = excluded.obra_erp, insumo = excluded.insumo, "
            "produto = excluded.produto, contrato = excluded.contrato, item = excluded.item, "
            "servico = excluded.servico, descricao_servico = excluded.descricao_servico, "
            "descricao_obra = excluded.descricao_obra, automatica = excluded.automatica, "
            "atualizado_em = excluded.atualizado_em",
            [(i["cpf"], i["empresa_erp"], i["obra_erp"], i["insumo"], i["produto"], i["contrato"], i["item"],
              i.get("servico"), i.get("descricao_servico"), i.get("descricao_obra"), int(bool(i.get("automatica"))), agora)
             for i in itens])


# Lotes da nossa contabilidade (Marka e Miraus gravam "fonte": "marka" | "miraus" na origem).
def _sem_fonte() -> str:
    return "origem ->> 'fonte' IS NULL" if POSTGRES else "origem NOT LIKE '%\"fonte\": \"%'"


def _da_fonte() -> str:
    return "origem ->> 'fonte' = ?" if POSTGRES else "origem LIKE ?"


def _parametro_fonte(fonte: str) -> str:
    return fonte if POSTGRES else f'%"fonte": "{fonte}"%'


# Colaboradores excluídos da aba Preenchimentos › Colaboradores (quem saiu da empresa). Ficam numa configuração,
# por linha da aba: chave "CPF|código da empresa na contabilidade" ("CPF|avulso" para quem está fora do Empregados),
# {chave: {"cpf", "nome", "empresa", "excluido_em"}}. A chave inclui a empresa porque a mesma pessoa pode estar
# demitida numa empresa e trabalhando em outra (ex.: Miraus): excluir a linha demitida não esconde a outra.
# Nada mais é apagado (classificação, destino e cadastro fora do Empregados continuam gravados): "restaurar" devolve
# a linha como estava e a IMPORTAÇÃO não muda.
CHAVE_EXCLUIDOS = "colaboradores_excluidos"


def chave_exclusao(cpf: str, cod_empresa: Any = None, avulso: bool = False) -> str:
    if avulso:
        return f"{cpf}|avulso"
    return f"{cpf}|{'' if cod_empresa is None else cod_empresa}"


# Obra alterada manualmente na aba Colaboradores (no lugar da obra que vem da contabilidade pelo DE/PARA). Por linha
# da aba (mesma chave da exclusão: "CPF|código da empresa na contabilidade"), numa configuração:
# {chave: {"cpf", "empresa_erp", "obra_erp", "insumo", "obra_contabilidade", "alterado_em"}}. O vínculo (insumo) é
# o escolhido na aba ou, sem ele, o do DE/PARA de Cargo da nova obra. Vale para a IMPORTAÇÃO (aviso OBRA_MANUAL).
CHAVE_OBRAS_MANUAIS = "colaboradores_obra_manual"


def obras_manuais() -> Dict[str, Dict[str, Any]]:
    return _config(CHAVE_OBRAS_MANUAIS) or {}


def salvar_obra_manual(chave: str, cpf: str, empresa_erp: int, obra_erp: str, insumo: Optional[str],
                       obra_contabilidade: Optional[str], empresa_contabilidade: Optional[int] = None) -> None:
    manuais = obras_manuais()
    anterior = manuais.get(chave) or {}
    manuais[chave] = {"cpf": cpf, "empresa_erp": empresa_erp, "obra_erp": obra_erp, "insumo": insumo or None,
                      # empresa e obra da contabilidade são as de antes da primeira troca (trocar de novo não as perde)
                      "obra_contabilidade": anterior.get("obra_contabilidade", obra_contabilidade),
                      "empresa_contabilidade": anterior.get("empresa_contabilidade", empresa_contabilidade),
                      "alterado_em": _agora()}
    _salvar_config(CHAVE_OBRAS_MANUAIS, manuais)


def remover_obra_manual(chave: str) -> bool:
    manuais = obras_manuais()
    if manuais.pop(chave, None) is None:
        return False
    _salvar_config(CHAVE_OBRAS_MANUAIS, manuais)
    return True


def colaboradores_excluidos() -> Dict[str, Dict[str, Any]]:
    return _config(CHAVE_EXCLUIDOS) or {}


def excluir_colaboradores(linhas: List[Dict[str, Any]]) -> int:
    """Tira da aba Colaboradores as linhas informadas ([{chave, cpf, nome, empresa}]). Devolve quantas foram
    excluídas agora."""
    excluidos = colaboradores_excluidos()
    agora = _agora()
    novos = 0
    for linha in linhas:
        chave = linha["chave"]
        if chave not in excluidos:
            novos += 1
        anterior = excluidos.get(chave, {})
        excluidos[chave] = {"cpf": linha["cpf"], "nome": linha.get("nome") or anterior.get("nome"),
                            "empresa": linha.get("empresa") or anterior.get("empresa"), "excluido_em": agora}
    _salvar_config(CHAVE_EXCLUIDOS, excluidos)
    return novos


def restaurar_colaborador(chave: str) -> bool:
    excluidos = colaboradores_excluidos()
    if excluidos.pop(chave, None) is None:
        return False
    _salvar_config(CHAVE_EXCLUIDOS, excluidos)
    return True


def _pagos_no_lote(origem: Dict[str, Any]) -> set:
    """CPFs com pagamento no lote: Relatório de Líquidos ou, na Marka/Miraus, o próprio PDF (só traz quem recebe)."""
    cpfs = {p.get("cpf") for p in (origem.get("liquidos") or {}).get("pagamentos") or []}
    if origem.get("fonte") in ("marka", "miraus"):
        cpfs |= {e.get("cpf") for e in origem.get("empregados") or []}
    return cpfs


def relacao_colaboradores() -> Dict[str, Any]:
    """Colaboradores do último arquivo de Empregados enviado, com empresa, obra e vínculo da UAU pelo DE/PARA
    e a classificação (item/serviço) salva para cada CPF.

    As linhas excluídas (colaboradores_excluidos) não aparecem, a não ser que a pessoa volte a ter pagamento, no
    envio de onde a linha vem, feito depois da exclusão, e não tenha outra linha à vista: aí a linha aparece de novo
    com "voltou" = True, para não sumir uma pendência da IMPORTAÇÃO."""
    with transacao() as conn:
        # Nossa contabilidade (último Empregados) e, à parte, o último envio da Marka e o da Miraus.
        lote = conn.execute(f"SELECT id, criado_em, origem FROM lotes WHERE {_sem_fonte()} "
                            "ORDER BY criado_em DESC LIMIT 1").fetchone()
        externos = [r for r in (conn.execute(f"SELECT id, criado_em, origem FROM lotes WHERE {_da_fonte()} "
                                             "ORDER BY criado_em DESC LIMIT 1", (_parametro_fonte(f),)).fetchone()
                                for f in ("marka", "miraus")) if r]
        lote = lote or (externos[0] if externos else None)
        empresas = {r["cod_empresa_contabilidade"]: r["empresa_erp"] for r in conn.execute("SELECT * FROM depara_empresas")}
        obras = {(r["cod_empresa_contabilidade"], r["centro_chave"]): r["obra_erp"]
                 for r in conn.execute("SELECT * FROM depara_obras")}
        cargos = {(r["empresa_erp"], r["cargo_chave"], r["obra_erp"]): r["insumo"]
                  for r in conn.execute("SELECT * FROM depara_cargos")}
    if not lote:
        return {"lote": None, "colaboradores": [], "excluidos": []}
    classificacoes = carregar_classificacoes()

    destinos = carregar_destinos()
    manuais = obras_manuais()

    def colaborador(cpf, nome, empresa_erp, obra_erp, cargo, insumo=..., **extra):
        # Obra alterada manualmente (nossa contabilidade e Miraus): vale no lugar da obra do DE/PARA.
        manual = manuais.get(chave_exclusao(cpf, extra.get("cod_empresa"))) if not extra.get("marka") else None
        if manual and insumo is ...:
            extra.update(obra_manual=True, obra_contabilidade=obra_erp, empresa_contabilidade=empresa_erp,
                         alterado_em=manual.get("alterado_em"))
            empresa_erp, obra_erp = manual["empresa_erp"], manual["obra_erp"]
            insumo = manual.get("insumo") or cargos.get((empresa_erp, normalizar(cargo), obra_erp))
        if insumo is ...:  # pelo DE/PARA de cargo; na Marka vem do próprio colaborador
            insumo = cargos.get((empresa_erp, normalizar(cargo), obra_erp)) if empresa_erp is not None and obra_erp else None
        classificacao = classificacoes.get(cpf)
        return {
            "nome": nome, "cpf": cpf, "cargo": cargo, "empresa_erp": empresa_erp, "obra_erp": obra_erp, "insumo": insumo,
            "classificacao": classificacao if classificacao_vale(classificacao, empresa_erp, obra_erp, insumo) else None,
            "reclassificar": bool(classificacao) and insumo is not None
                             and not classificacao_vale(classificacao, empresa_erp, obra_erp, insumo),
            **extra,
        }

    colaboradores = []
    origens = [lote] + [r for r in externos if r["id"] != lote["id"]]
    for origem in origens:
        dados_origem = _ler_json(origem["origem"])
        fonte = dados_origem.get("fonte")
        marka = fonte == "marka"
        pagos, desde = _pagos_no_lote(dados_origem), len(colaboradores)
        for e in dados_origem.get("empregados") or []:
            if fonte == "miraus":
                # Contabilidade Miraus: empresa 43 / obra P021C fixas; vínculo pela função (aba Cargo).
                colaboradores.append(colaborador(
                    e.get("cpf"), e.get("nome"), MIRAUS["empresa_erp"], MIRAUS["obra_erp"], e.get("cargo"),
                    situacao_folha=e.get("situacao"), cod_empresa=e.get("cod_empresa"),
                    centro_custo=e.get("centro_custo"), miraus=True))
                continue
            if marka:
                # Contabilidade Marka: empresa 45 fixa; obra e vínculo escolhidos na própria aba Colaboradores.
                d = destinos.get(e.get("cpf")) or {}
                colaboradores.append(colaborador(
                    e.get("cpf"), e.get("nome"), MARKA["empresa_erp"], d.get("obra_erp"), e.get("cargo"),
                    insumo=d.get("insumo") if d.get("obra_erp") else None, situacao_folha=e.get("situacao"),
                    cod_empresa=e.get("cod_empresa"), centro_custo=e.get("centro_custo"), marka=True))
                continue
            colaboradores.append(colaborador(
                e.get("cpf"), e.get("nome"), empresas.get(e.get("cod_empresa")),
                obras.get((e.get("cod_empresa"), normalizar(e.get("centro_custo")))), e.get("cargo"),
                situacao_folha=e.get("situacao"), cod_empresa=e.get("cod_empresa"), centro_custo=e.get("centro_custo")))
        for c in colaboradores[desde:]:
            c["chave"] = chave_exclusao(c["cpf"], c.get("cod_empresa"))
            c["_pago_em"] = origem["criado_em"] if c["cpf"] in pagos else ""
    # Fora do Empregados: os cadastrados à mão e quem está no Relatório de Líquidos do último lote sem estar no
    # Empregados. Empresa, obra e vínculo são definidos aqui, uma única vez.
    avulsos = carregar_avulsos()
    origem_lote = _ler_json(lote["origem"])
    no_empregados = {e.get("cpf") for e in origem_lote.get("empregados") or []}
    fora = {p["cpf"]: p.get("nome") for p in (origem_lote.get("liquidos") or {}).get("pagamentos") or []
            if p.get("cpf") not in no_empregados}
    # Admitidos da última planilha de benefício admissional que ainda não estão na lista: viram linhas novas (selo
    # Benefício), com empresa e obra do par empresa + obra da planilha quando ele já está ligado à UAU (aba
    # Benefícios). O cadastro fica como "fora do Empregados" e vale para as importações seguintes.
    ja_na_lista = {c["cpf"] for c in colaboradores}
    admitidos: Dict[str, Dict[str, Any]] = {}
    lote_beneficio = ultimo_lote_beneficio()
    if lote_beneficio:
        destinos_beneficio = carregar_destinos_beneficio()
        for b in (lote_beneficio["origem"] or {}).get("beneficios") or []:
            cpf = b.get("cpf")
            if not cpf or cpf in ja_na_lista or cpf in no_empregados or cpf in admitidos:
                continue
            par = (chave_beneficio(b.get("empresa_planilha")), chave_beneficio(b.get("obra_planilha"))) \
                if "empresa_planilha" in b else None
            d = (destinos_beneficio.get(par) or {}) if par else {}
            admitidos[cpf] = {"nome": b.get("nome"), "cargo": b.get("cargo") or b.get("funcao"),
                              "empresa_erp": d.get("empresa_erp") if d.get("obra_erp") else b.get("empresa"),
                              "obra_erp": d.get("obra_erp") or b.get("obra"),  # layout antigo: códigos do UAU
                              "empresa_planilha": b.get("empresa_planilha"), "obra_planilha": b.get("obra_planilha"),
                              "obra_sem_cadastro": bool(par) and not d.get("obra_erp")}
    for cpf in sorted(set(fora) | set(avulsos) | set(admitidos)):
        if cpf in no_empregados:
            continue  # passou a constar no Empregados: vale o DE/PARA
        a = avulsos.get(cpf) or {}
        adm = admitidos.get(cpf) or {}
        if a:
            empresa_erp = a.get("empresa_erp")
            obra_erp = a.get("obra_erp") if empresa_erp is not None else None
        else:  # ainda sem cadastro: o da planilha de benefício, se houver
            empresa_erp, obra_erp = adm.get("empresa_erp"), adm.get("obra_erp")
        extra = {"beneficio": True, "empresa_planilha": adm.get("empresa_planilha"),
                 "obra_planilha": adm.get("obra_planilha"), "obra_sem_cadastro": adm.get("obra_sem_cadastro")} \
            if adm else {}
        colaboradores.append(colaborador(
            cpf, a.get("nome") or fora.get(cpf) or adm.get("nome") or f"CPF {cpf}", empresa_erp, obra_erp,
            adm.get("cargo"), insumo=a.get("insumo") if obra_erp else None,
            situacao_folha="Admitido (benefício)" if adm and cpf not in fora else "Fora do Empregados",
            avulso=True, cadastrado=bool(a), chave=chave_exclusao(cpf, avulso=True),
            _pago_em=lote["criado_em"] if cpf in fora else "", **extra))
    # O lançamento do benefício em si continua no vínculo de benefícios da obra (Preenchimentos › Benefícios); a
    # linha do admitido aqui serve para o cadastro dele nas importações de salário seguintes.
    excluidos = colaboradores_excluidos()
    if excluidos:
        visiveis = [c for c in colaboradores if c["chave"] not in excluidos]
        cpfs_visiveis = {c["cpf"] for c in visiveis}
        for c in colaboradores:
            excluido = excluidos.get(c["chave"])
            # Voltou a receber (no envio de onde a linha vem, depois da exclusão) e não tem outra linha à vista.
            if excluido and c["cpf"] not in cpfs_visiveis and c["_pago_em"] > excluido.get("excluido_em", ""):
                visiveis.append({**c, "voltou": True})
                cpfs_visiveis.add(c["cpf"])
        colaboradores = visiveis
    for c in colaboradores:
        c.pop("_pago_em", None)
    colaboradores.sort(key=lambda f: normalizar(f["nome"]))
    lista_excluidos = sorted(({"chave": chave, **dados} for chave, dados in excluidos.items()),
                             key=lambda e: normalizar(e.get("nome") or ""))
    return {"lote": {"id": lote["id"], "criado_em": lote["criado_em"]}, "colaboradores": colaboradores,
            "excluidos": lista_excluidos}


def carregar_depara() -> Dict[str, Dict]:
    """Mapas de busca para o motor: chave -> destino."""
    obras: Dict[Any, Any] = {}
    cargos: Dict[Any, Any] = {}
    with transacao() as conn:
        empresas = {r["cod_empresa_contabilidade"]: r["empresa_erp"] for r in conn.execute("SELECT * FROM depara_empresas")}
        for r in conn.execute(
            "SELECT o.cod_empresa_contabilidade AS cod, o.centro_chave AS chave, "
            "e.empresa_erp, o.obra_erp FROM depara_obras o "
            "JOIN depara_empresas e ON e.cod_empresa_contabilidade = o.cod_empresa_contabilidade"):
            obras[(r["cod"], r["chave"])] = (r["empresa_erp"], r["obra_erp"])
        for r in conn.execute("SELECT * FROM depara_cargos"):
            cargos[(r["empresa_erp"], r["cargo_chave"], r["obra_erp"])] = {"insumo": r["insumo"], "item": r["item"]}
    return {"empresas": empresas, "obras": obras, "cargos": cargos, "colaboradores": carregar_destinos(),
            "avulsos": carregar_avulsos(), "obras_manuais": obras_manuais()}


# ---------------------------------------------------------------------------
# Lotes
# ---------------------------------------------------------------------------
def salvar_lote(id_lote: str, origem: Dict[str, Any]) -> None:
    col, marca, quem = _auditoria("criado_por")
    with transacao() as conn:
        conn.execute(f"INSERT INTO lotes (id, criado_em, origem{col}) VALUES (?, ?, ?{marca}) ON CONFLICT (id) "
                     "DO UPDATE SET criado_em = excluded.criado_em, origem = excluded.origem",
                     (id_lote, _agora(), _json(origem)) + quem)


# ---------------------------------------------------------------------------
# Cache da UAU no banco (só na versão publicada: compartilhado entre as instâncias da Vercel)
# ---------------------------------------------------------------------------
def cache_uau_ler(chaves: List[str]) -> Dict[str, Tuple[float, Any]]:
    """{chave: (momento em que foi guardado, em segundos epoch, valor)} das chaves que existem no cache."""
    if not POSTGRES or not chaves:
        return {}
    with transacao() as conn:
        linhas = conn.execute("SELECT chave, extract(epoch FROM atualizado_em) AS quando, valor FROM uau_cache "
                              "WHERE chave = ANY(?)", (list(chaves),)).fetchall()
    return {r["chave"]: (float(r["quando"]), _ler_json(r["valor"])) for r in linhas}


def cache_uau_limpar() -> None:
    if POSTGRES:
        with transacao() as conn:
            conn.execute("DELETE FROM uau_cache")


def cache_uau_gravar(valores: Dict[str, Any]) -> None:
    if not POSTGRES or not valores:
        return
    with transacao() as conn:
        conn.executemany("INSERT INTO uau_cache (chave, valor, atualizado_em) VALUES (?, ?, now()) ON CONFLICT (chave) "
                         "DO UPDATE SET valor = excluded.valor, atualizado_em = excluded.atualizado_em",
                         [(k, _json(v)) for k, v in valores.items()])


# ---------------------------------------------------------------------------
# Perfis de acesso (só na versão publicada: a tabela vem das migrations do Supabase)
# ---------------------------------------------------------------------------
_CAMPOS_PERFIL = "id, email, nome, papel, ativo, criado_em, atualizado_em, ultimo_login_em"


def obter_perfil(id_usuario: Optional[str]) -> Optional[Dict[str, Any]]:
    if not POSTGRES or not id_usuario:
        return None
    with transacao() as conn:
        r = conn.execute(f"SELECT {_CAMPOS_PERFIL} FROM perfis WHERE id = ?", (id_usuario,)).fetchone()
    return dict(r) if r else None


def listar_perfis() -> List[Dict[str, Any]]:
    if not POSTGRES:
        return []
    with transacao() as conn:
        return [dict(r) for r in conn.execute(f"SELECT {_CAMPOS_PERFIL} FROM perfis ORDER BY lower(email)")]


def perfil_para_login(oid: Optional[str], email: str) -> Optional[Dict[str, Any]]:
    """Perfil de quem entrou com a Microsoft: pelo oid (não muda se o e-mail mudar) ou, no primeiro login, pelo
    e-mail cadastrado."""
    if not POSTGRES or not (oid or email):
        return None
    with transacao() as conn:
        r = None
        if oid:
            r = conn.execute(f"SELECT {_CAMPOS_PERFIL} FROM perfis WHERE entra_oid = ?", (oid,)).fetchone()
        if not r and email:
            r = conn.execute(f"SELECT {_CAMPOS_PERFIL} FROM perfis WHERE lower(email) = ? AND entra_oid IS NULL",
                             (email.lower(),)).fetchone()
    return dict(r) if r else None


def registrar_login(id_usuario: str, oid: Optional[str], nome: Optional[str]) -> None:
    """Guarda o oid da Microsoft e a hora do login; preenche o nome se ainda estiver vazio."""
    if not POSTGRES:
        return
    with transacao() as conn:
        conn.execute("UPDATE perfis SET entra_oid = coalesce(entra_oid, ?), ultimo_login_em = now(), "
                     "nome = coalesce(nullif(nome, ''), ?) WHERE id = ?", (oid, nome or None, id_usuario))


def criar_perfil(email: str, papel: str, nome: Optional[str]) -> Optional[str]:
    """Cadastra uma pessoa (ela entra com a conta Microsoft deste e-mail). None se o e-mail já existir."""
    with transacao() as conn:
        if conn.execute("SELECT 1 FROM perfis WHERE lower(email) = ?", (email.lower(),)).fetchone():
            return None
        r = conn.execute("INSERT INTO perfis (email, nome, papel, atualizado_por) VALUES (?, ?, ?, ?) RETURNING id",
                         (email.lower(), nome or None, papel, usuario_atual.get())).fetchone()
    return str(r[0])


def salvar_perfil(id_usuario: str, papel: str, ativo: bool, nome: Optional[str]) -> bool:
    with transacao() as conn:
        return conn.execute("UPDATE perfis SET papel = ?, ativo = ?, nome = ?, atualizado_em = now(), "
                            "atualizado_por = ? WHERE id = ?",
                            (papel, ativo, nome or None, usuario_atual.get(), id_usuario)).rowcount > 0


def qtd_admins_ativos(exceto: Optional[str] = None) -> int:
    with transacao() as conn:
        return conn.execute("SELECT COUNT(*) FROM perfis WHERE papel = 'admin' AND ativo AND id::text <> ?",
                            (exceto or "",)).fetchone()[0]


def ultimos_empregados() -> Optional[Dict[str, Any]]:
    """Arquivo de Empregados do último lote enviado (usado quando o consignado vem sem Empregados).
    O Extrato Mensal da Contabilidade Marka não conta: é de outra contabilidade."""
    with transacao() as conn:
        r = conn.execute(f"SELECT criado_em, origem FROM lotes WHERE {_sem_fonte()} ORDER BY criado_em DESC LIMIT 1").fetchone()
    if not r:
        return None
    origem = _ler_json(r["origem"])
    return {"criado_em": r["criado_em"], "empregados": origem.get("empregados") or [],
            "arquivos": (origem.get("arquivos") or {}).get("empregados") or []}


def colaboradores_cadastrados() -> Optional[Dict[str, Any]]:
    """Todos os colaboradores já enviados em arquivos de Empregados da nossa contabilidade (um por CPF; o envio
    mais recente vale). Usado quando o Relatório de Líquidos vem sem Empregados."""
    por_cpf: Dict[str, Dict[str, Any]] = {}
    ultimo = None
    with transacao() as conn:
        for r in conn.execute(f"SELECT criado_em, origem FROM lotes WHERE {_sem_fonte()} ORDER BY criado_em"):
            empregados = _ler_json(r["origem"]).get("empregados") or []
            for e in empregados:
                if e.get("cpf"):
                    por_cpf[e["cpf"]] = e
            if empregados:
                ultimo = r["criado_em"]
    if not por_cpf:
        return None
    return {"criado_em": ultimo, "empregados": sorted(por_cpf.values(), key=lambda e: normalizar(e.get("nome")))}


def atualizar_tipo_lote(id_lote: str, tipo: str) -> bool:
    lote = obter_lote(id_lote)
    if lote is None:
        return False
    origem = {**lote["origem"], "tipo": tipo}
    with transacao() as conn:
        conn.execute("UPDATE lotes SET origem = ? WHERE id = ?", (_json(origem), id_lote))
    return True


def obter_lote(id_lote: str) -> Optional[Dict[str, Any]]:
    with transacao() as conn:
        r = conn.execute("SELECT * FROM lotes WHERE id = ?", (id_lote,)).fetchone()
    if not r:
        return None
    return {"id": r["id"], "criado_em": r["criado_em"], "origem": _ler_json(r["origem"])}
