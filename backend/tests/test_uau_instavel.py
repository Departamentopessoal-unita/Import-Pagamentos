"""UAU instável (503, deadlock, conexão caída): repete o que é seguro e nunca duplica processo (UAU simulada)."""
from contextlib import contextmanager

from backend.app import db, processos, uau

LINHA = {"NUMERO": 1, "EMPRESA": 68, "OBRA": "P050W", "CODIGOFORNECEDOR": 77, "ITEMPROCESSO": "IS00152", "VALOR": 1388.0,
         "VENCIMENTO": "2026-10-30", "ITEMPL": "16.05", "MESPL": "2026-12-01", "PRODUTO": 57, "CONTRATO": 1,
         "INSUMO": "IP00047", "SERVICO": "CPL00161", "TIPOEMISSAO": None, "OBSERVPAGAMENTO": "FOPAG", "_ok": True}
PROCESSO_NO_UAU = {"NumeroProcesso": 398, "CodigoFornecedor": 77, "Itens": [{"Item": "IS00152"}],
                   "Parcelas": [{"Valor": 1388.0, "NumeroDocumentofiscal": "12", "ObservacaoPagamento": "FOPAG",
                                 "Provisionado": processos.PROVISIONADO}]}


@contextmanager
def _trocar(objeto, **novos):
    antigos = {k: getattr(objeto, k) for k in novos}
    for k, v in novos.items():
        setattr(objeto, k, v)
    try:
        yield
    finally:
        for k, v in antigos.items():
            setattr(objeto, k, v)


def _post_em_sequencia(respostas, chamadas):
    def post(url, _cabecalhos, _corpo):
        chamadas.append(url.rsplit("/", 1)[-1])
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return post


def _uau_falsa(respostas, chamadas):
    acesso = {"UAU_BASE_URL": "https://uau.teste", "UAU_INTEGRATION_TOKEN": "t"}
    return _trocar(uau, _post=_post_em_sequencia(respostas, chamadas), ler_acesso=lambda: acesso,
                   _token_sessao=lambda *_a, **_k: "sessao", time=type("T", (), {"sleep": staticmethod(lambda s: None),
                                                                                "time": staticmethod(lambda: 0)}))


def test_escrita_repete_503_e_marca_deadlock_e_conexao_como_incertos():
    chamadas = []
    with _uau_falsa([uau._ErroHttp(503, "<h2>Service Unavailable</h2>"), '{"NumeroProcesso": 10}'], chamadas):
        assert uau.gerar_processo({})["NumeroProcesso"] == 10  # 503: nada foi gravado, repete sozinho
    assert chamadas == ["GerarProcesso", "GerarProcesso"]
    for falha in (uau._ErroHttp(500, '{"ExceptionMessage": "Transaction was deadlocked ... deadlock victim"}'),
                  uau._ErroConexao("Não foi possível conectar na API UAU (Remote end closed connection).")):
        chamadas = []
        with _uau_falsa([falha], chamadas):
            try:
                uau.gerar_processo({})
                raise AssertionError("deveria falhar")
            except uau.ErroTransitorio as erro:
                assert erro.incerto  # pode ter gravado: não repete às cegas
        assert chamadas == ["GerarProcesso"]
    with _uau_falsa([uau._ErroHttp(503, "x")] * 4, []):
        try:
            uau.gerar_processo({})
        except uau.ErroTransitorio as erro:
            assert not erro.incerto and "fora do ar" in str(erro)


def test_consulta_repete_quando_a_uau_esta_indisponivel():
    chamadas = []
    with _uau_falsa([uau._ErroConexao("caiu"), uau._ErroHttp(503, "x"), "[]"], chamadas):
        assert uau.chamar("ProcessoPagamento/ConsultarProcessos", {}) == []
    assert len(chamadas) == 3


def _envio_simulado(gerar, consultar):
    """Roda processos._enviar para uma linha com db e UAU simulados; devolve o registro da linha."""
    registro = {}
    base = dict(situacao=None, numero_processo=None, mensagem=None, numero_nota=None, observacao_ok=False)

    def registrar_processo(_id, _n, situacao, numero_processo=None, mensagem=None):
        registro.update(base, situacao=situacao, numero_processo=numero_processo, mensagem=mensagem)

    def registrar_complemento(_id, _n, nota, obs, mensagem):
        registro.update(numero_nota=nota, observacao_ok=obs, mensagem=mensagem)

    falsos_db = dict(obter_historico=lambda _id: {"linhas": [LINHA]}, registrar_processo=registrar_processo,
                     registrar_complemento=registrar_complemento,
                     processos_da_gravacao=lambda _id: {1: dict(registro)} if registro.get("numero_processo") else {})
    falsos_uau = dict(gerar_processo=gerar, chamar=consultar, gerar_nota_fiscal=lambda c: {}, manutencao_processo=lambda c: {})
    processos._em_andamento[999] = {"total": 1, "feitos": 0}
    with _trocar(db, **falsos_db), _trocar(uau, **falsos_uau), \
            _trocar(processos, ESPERA_TRANSITORIO=0, numeros_documentos=lambda *_: []):
        processos._enviar(999, [LINHA], {"rota": "gerarprocesso", "caps": {"IS00152": "RHU"}, "tipo_emissao_debito_cc": "x"}, {})
    return registro


def test_conexao_caida_com_processo_criado_registra_sem_reenviar():
    envios = []

    def gerar(_corpo):
        envios.append(1)
        raise uau.ErroTransitorio("Não foi possível conectar na API UAU (Remote end closed).", incerto=True)

    r = _envio_simulado(gerar, lambda rota, corpo: [PROCESSO_NO_UAU])
    assert envios == [1]  # mandou uma vez só
    assert (r["situacao"], r["numero_processo"]) == ("gerado", 398)


def test_deadlock_sem_processo_criado_repete_e_gera():
    envios = []

    def gerar(_corpo):
        envios.append(1)
        if len(envios) == 1:
            raise uau.ErroTransitorio("UAU recusou: deadlock.", incerto=True)
        return {"NumeroProcesso": 401}

    consultas = lambda rota, corpo: ([] if "EmpresaObraPeriodo" in corpo else [{**PROCESSO_NO_UAU, "NumeroProcesso": 401}])  # noqa: E731
    r = _envio_simulado(gerar, consultas)
    assert envios == [1, 1] and (r["situacao"], r["numero_processo"]) == ("gerado", 401)


def test_sem_conseguir_conferir_fica_para_conferir_no_uau():
    def gerar(_corpo):
        raise uau.ErroTransitorio("Remote end closed.", incerto=True)

    def consultar(rota, corpo):
        raise uau.ErroTransitorio("A UAU está indisponível no momento.", incerto=False)

    r = _envio_simulado(gerar, consultar)
    assert r["situacao"] == "enviando"  # a tela mostra "Conferir no UAU"; o Gerar não reenvia


def test_erro_antigo_de_conexao_e_reconhecido_como_incerto():
    assert processos._incerta({"situacao": "erro", "mensagem": "Não foi possível conectar na API UAU (Remote end closed)."})
    assert processos._incerta({"situacao": "erro", "mensagem": "UAU recusou (HTTP 500): ... deadlocked ... deadlock victim"})
    assert not processos._incerta({"situacao": "erro", "mensagem": "UAU recusou (HTTP 503): Service Unavailable"})
    assert not processos._incerta({"situacao": "enviando", "mensagem": "Integrado no UAU · lote X"})
