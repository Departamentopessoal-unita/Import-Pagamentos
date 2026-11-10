"""Gerar Processos passo a passo (versão publicada, sem thread): a fila fica no banco e cada chamada envia uma
linha. Banco de teste (SQLite temporário, ou Postgres com TESTE_DATABASE_URL) e UAU simulada."""
from contextlib import contextmanager
from datetime import datetime, timedelta

from backend.app import db, processos, uau
from backend.tests.test_db import banco_vazio
from backend.tests.test_uau_instavel import LINHA, _trocar


def _linha(n):
    return {**LINHA, "NUMERO": n, "VENCIMENTO": "2099-12-31", "_nome": f"Pessoa {n}", "_cpf": f"0000000000{n}"}


@contextmanager
def cenario(respostas_gerar=None):
    """Gravação com 3 linhas 100% OK, envio liberado e UAU simulada. Devolve (id, chamadas ao GerarProcesso)."""
    chamadas = []

    def gerar(_corpo):
        chamadas.append(1)
        if respostas_gerar:
            r = respostas_gerar.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        return {"NumeroProcesso": 100 + len(chamadas), "Parcelas": [{"NumeroDocumentofiscal": "5"}]}

    with banco_vazio(), _trocar(processos, FORCAR_PASSO_A_PASSO=True,
                                 caps_das_linhas=lambda linhas: {"IS00152": "RHU"},
                                 numeros_documentos=lambda *a: [],
                                 montar_processo_modelo=lambda *a, **k: {}), \
            _trocar(uau, gerar_processo=gerar):
        db.salvar_processos_uau({"liberado": True, "rota": "somente_gerarprocesso", "numero_nota_teste": "",
                                 "aplicacao_teste": ""})
        id_h = db.gravar_historico({"tipo": "salario", "competencia": "2026-10", "assinatura": "h", "resumo": {},
                                    "linhas": [_linha(1), _linha(2), _linha(3)], "preenchimentos": {}})
        yield id_h, chamadas


def _situacoes(id_h):
    return {n: p["situacao"] for n, p in db.processos_da_gravacao(id_h).items()}


def test_fila_no_banco_uma_linha_por_chamada():
    with cenario() as (id_h, chamadas):
        s = processos.iniciar(id_h)
        assert s["andamento"]["total"] == 3 and s["andamento"]["feitos"] == 0 and s["andamento"]["passo_a_passo"]
        assert chamadas == []  # iniciar não envia nada: só monta a fila
        try:
            processos.iniciar(id_h)
            raise AssertionError("não pode começar dois envios da mesma gravação")
        except processos.ProcessoRecusado as erro:
            assert "andamento" in str(erro)
        s = processos.proxima_linha(id_h)
        assert len(chamadas) == 1 and s["andamento"]["feitos"] == 1 and _situacoes(id_h) == {1: "gerado"}
        processos.proxima_linha(id_h)
        s = processos.proxima_linha(id_h)
        assert len(chamadas) == 3 and s["andamento"] is None and s["contagem"]["gerado"] == 3
        assert processos.proxima_linha(id_h)["andamento"] is None and len(chamadas) == 3  # fila vazia: nada a fazer
        try:
            processos.iniciar(id_h)
            raise AssertionError("tudo gerado: não há o que enviar")
        except processos.ProcessoRecusado as erro:
            assert "Não há linhas" in str(erro)


def test_reserva_em_curso_nao_envia_de_novo_e_reserva_vencida_vira_conferir():
    with cenario() as (id_h, chamadas):
        processos.iniciar(id_h)
        chave = processos._chave_envio(id_h)
        estado = db.obter_config(chave)
        # Outra aba está enviando a linha 1 agora: esta chamada não faz nada.
        db.trocar_config(chave, estado, {**estado, "em_curso": 1, "desde": datetime.now().isoformat(timespec="seconds")})
        assert processos.proxima_linha(id_h)["andamento"]["pausado"] is False and chamadas == []
        # A função que enviava a linha 1 caiu (reserva vencida): a linha 1 não é reenviada às cegas.
        db.registrar_processo(id_h, 1, "enviando")
        atual = db.obter_config(chave)
        velho = (datetime.now() - timedelta(seconds=processos.SEGUNDOS_RESERVA_VENCIDA + 5)).isoformat(timespec="seconds")
        db.trocar_config(chave, atual, {**atual, "desde": velho})
        s = processos.proxima_linha(id_h)
        assert len(chamadas) == 1 and _situacoes(id_h) == {1: "enviando", 2: "gerado"}
        assert s["andamento"]["feitos"] == 2
        processos.proxima_linha(id_h)
        assert _situacoes(id_h)[3] == "gerado" and processos.situacao(id_h)["andamento"] is None


def test_uau_fora_do_ar_para_o_envio_e_devolve_o_resto_como_pendente():
    fora = uau.ErroTransitorio("UAU fora do ar (HTTP 503).", incerto=False)
    with cenario([fora]) as (id_h, chamadas):
        processos.iniciar(id_h)
        s = processos.proxima_linha(id_h)
        assert len(chamadas) == 1 and s["andamento"] is None  # as que sobraram não chamaram a UAU
        sit = db.processos_da_gravacao(id_h)
        assert sit[1]["situacao"] == "erro"
        assert sit[2]["situacao"] == sit[3]["situacao"] == "pendente" and "pausado" in sit[2]["mensagem"]


def test_cancelar_e_trava_no_meio():
    with cenario() as (id_h, chamadas):
        processos.iniciar(id_h)
        processos.proxima_linha(id_h)
        s = processos.cancelar_envio(id_h)
        assert s["andamento"] is None and s["contagem"]["pendente"] == 2 and len(chamadas) == 1
        processos.iniciar(id_h)
        db.salvar_processos_uau({**db.obter_processos_uau(), "liberado": False})
        try:
            processos.proxima_linha(id_h)
            raise AssertionError("envio travado no meio deve parar")
        except processos.ProcessoRecusado as erro:
            assert "travado" in str(erro)
        assert processos.situacao(id_h)["andamento"] is None and len(chamadas) == 1


def test_sistema_local_continua_com_thread():
    with _trocar(processos, FORCAR_PASSO_A_PASSO=False):
        assert not processos.passo_a_passo()
