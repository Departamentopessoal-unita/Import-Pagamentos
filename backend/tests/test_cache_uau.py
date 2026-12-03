"""Cache das consultas da UAU (UAU simulada): uma consulta de obras para todas as empresas e cache vencido
respondido na hora, com a atualização em segundo plano."""
import time

from backend.app import uau
from backend.tests.test_uau_instavel import _trocar


def _limpar():
    uau._cache.clear()
    uau._pessoas.clear()


def test_obras_uma_consulta_para_todas_as_empresas():
    _limpar()
    chamadas = []

    def chamar(rota, corpo):
        chamadas.append(rota)
        return [{"Empresa_obr": "1", "Cod_obr": "DHO"}, {"Empresa_obr": "8", "Cod_obr": "P054H"},
                {"Empresa_obr": "8", "Cod_obr": "P058H"}]

    with _trocar(uau, chamar=chamar):
        assert [o["Cod_obr"] for o in uau.consultar("obras", {"empresa": 8})] == ["P054H", "P058H"]
        assert [o["Cod_obr"] for o in uau.consultar("obras", {"empresa": "1"})] == ["DHO"]
        assert uau.descricoes_obras([1, 8, 45]) == {(1, "DHO"): "", (8, "P054H"): "", (8, "P058H"): ""}
    assert chamadas == ["Obras/ObterObrasAtivas"]  # antes: uma consulta inteira por empresa
    _limpar()


def test_cache_vencido_responde_na_hora_e_atualiza_em_segundo_plano():
    _limpar()
    versao = {"n": 1}

    def chamar(rota, corpo):
        time.sleep(0.2)  # UAU lenta
        return [{"Codigo_emp": versao["n"]}]

    with _trocar(uau, chamar=chamar):
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}]
        chave = next(iter(uau._cache))
        uau._cache[chave] = (time.time() - uau.VALIDADE_CACHE_SEGUNDOS - 1, uau._cache[chave][1])  # venceu
        versao["n"] = 2
        inicio = time.perf_counter()
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}]  # o que tem, sem esperar a UAU
        assert time.perf_counter() - inicio < 0.1
        for _ in range(50):  # a atualização chega logo depois
            if uau._cache[chave][1] == [{"Codigo_emp": 2}]:
                break
            time.sleep(0.05)
        assert uau.consultar("empresas") == [{"Codigo_emp": 2}]
        uau._cache[chave] = (time.time() - uau.IDADE_MAXIMA_CACHE_SEGUNDOS - 1, uau._cache[chave][1])  # velho demais
        versao["n"] = 3
        assert uau.consultar("empresas") == [{"Codigo_emp": 3}]  # aí consulta na hora
    _limpar()


def test_versao_publicada_cache_no_banco_e_sem_segundo_plano():
    """Vercel: o cache é compartilhado pelo banco (outra instância aproveita), vencido é atualizado na hora (sem
    thread) e, com a UAU fora, vale o guardado até a idade máxima."""
    from backend.app import db
    _limpar()
    banco = {}  # imita a tabela uau_cache
    chamadas = []
    versao = {"n": 1, "fora": False}

    def chamar(rota, corpo):
        chamadas.append(rota)
        if versao["fora"]:
            raise uau.ErroUAU("UAU fora do ar")
        if rota.startswith("Pessoas/"):
            return [{"CpfPessoa": "11111111111", "CodigoPessoa": 10, "NomePessoa": "X"}]
        return [{"Codigo_emp": versao["n"]}]

    ler = lambda chaves: {k: banco[k] for k in chaves if k in banco}  # noqa: E731
    gravar = lambda valores: banco.update({k: (time.time(), v) for k, v in valores.items()})  # noqa: E731
    threads_antes = uau.threading.active_count()
    with _trocar(uau, chamar=chamar, sem_segundo_plano=lambda: True), \
            _trocar(db, cache_uau_ler=ler, cache_uau_gravar=gravar):
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}] and len(chamadas) == 1
        uau._cache.clear()  # outra instância da Vercel (memória vazia)
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}] and len(chamadas) == 1  # veio do banco
        chave = next(iter(banco))
        banco[chave] = (time.time() - uau.VALIDADE_CACHE_SEGUNDOS - 1, banco[chave][1])
        uau._cache.clear()
        versao["n"] = 2
        assert uau.consultar("empresas") == [{"Codigo_emp": 2}]  # vencido: atualizado na hora, não depois
        assert uau.threading.active_count() == threads_antes  # nenhuma thread de segundo plano
        banco[chave] = (time.time() - uau.VALIDADE_CACHE_SEGUNDOS - 1, banco[chave][1])
        uau._cache.clear()
        versao["fora"] = True
        assert uau.consultar("empresas") == [{"Codigo_emp": 2}]  # UAU fora: segue com o guardado
        versao["fora"] = False

        assert len(uau.pessoas_por_cpf(["11111111111"])["11111111111"]) == 1
        uau._pessoas.clear()
        antes = len(chamadas)
        assert len(uau.pessoas_por_cpf(["11111111111"])["11111111111"]) == 1 and len(chamadas) == antes  # do banco
    _limpar()


def test_atualizar_dados_da_uau_descarta_o_guardado():
    """Cadastrou um vínculo no planejamento da UAU: "Atualizar dados da UAU" faz a próxima tela ler de novo, inclusive
    nas outras instâncias da Vercel (que só têm a memória delas)."""
    from backend.app import db
    _limpar()
    versao = {"n": 1}

    def chamar(rota, corpo):
        return [{"Codigo_emp": versao["n"]}]

    with _trocar(uau, chamar=chamar):  # sistema local
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}]
        versao["n"] = 2
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}]  # guardado
        uau.esquecer_cache()
        assert uau.consultar("empresas") == [{"Codigo_emp": 2}]  # lido de novo na hora

    _limpar()
    banco, config = {}, {}
    ler = lambda chaves: {k: banco[k] for k in chaves if k in banco}  # noqa: E731
    gravar = lambda valores: banco.update({k: (time.time(), v) for k, v in valores.items()})  # noqa: E731
    with _trocar(uau, chamar=chamar, sem_segundo_plano=lambda: True), \
            _trocar(db, cache_uau_ler=ler, cache_uau_gravar=gravar, cache_uau_limpar=banco.clear,
                    obter_config=config.get, _salvar_config=config.__setitem__):
        versao["n"] = 3
        assert uau.consultar("empresas") == [{"Codigo_emp": 3}]
        memoria_da_outra_instancia = dict(uau._cache)
        time.sleep(0.01)
        uau.esquecer_cache()  # clicado numa instância
        assert banco == {} and config[uau.CHAVE_LIMPEZA] > 0
        uau._cache.update(memoria_da_outra_instancia)  # outra instância ainda tem o valor antigo na memória
        uau._limpeza["lido_em"] = 0  # e relê o momento da limpeza no banco
        versao["n"] = 4
        assert uau.consultar("empresas") == [{"Codigo_emp": 4}]  # não usa o antigo
    uau._limpeza.update(momento=0.0, lido_em=0.0)
    _limpar()


def test_cpf_sem_cadastro_e_consultado_de_novo():
    _limpar()
    cadastrados = {"11111111111"}
    consultas = []

    def chamar(rota, corpo):
        consultas.append(corpo["condicaoConsultarPessoa"])
        return [{"CpfPessoa": c, "CodigoPessoa": 10, "NomePessoa": "X"} for c in sorted(cadastrados) if c in corpo["condicaoConsultarPessoa"]]

    with _trocar(uau, chamar=chamar, PESSOAS_SEM_CADASTRO_SEGUNDOS=0):
        r = uau.pessoas_por_cpf(["11111111111", "22222222222"])
        assert r["22222222222"] == [] and len(r["11111111111"]) == 1
        cadastrados.add("22222222222")  # cadastrado na UAU depois
        consultas.clear()
        r = uau.pessoas_por_cpf(["11111111111", "22222222222"])
        assert len(r["22222222222"]) == 1  # o novo aparece
        assert consultas == ["cpf_pes IN ('22222222222')"]  # o já encontrado não foi consultado de novo
    _limpar()


def test_publicada_vencido_responde_na_hora_e_a_tela_pede_a_renovacao():
    """Vercel: dentro de uma chamada da tela, o vencido (mais de 30 min) volta na hora e a chave sai no cabeçalho
    X-Uau-Renovar; /api/uau/renovar lê de novo na UAU. A obra é pedida com as letras como estão na UAU."""
    from backend.app import db
    _limpar()
    banco = {}
    pedidos = []
    versao = {"n": 1}

    def chamar(rota, corpo):
        pedidos.append((rota, dict(corpo)))
        if rota.startswith("Planejamento/ConsultarServico"):
            return [{"Prod_plt": 1, "Contrato_plt": 1}]
        if rota.startswith("Planejamento/ConsultarSaldo"):
            return [{"Insumo": f"IP{versao['n']:05d}", "Item": "1.1"}]
        return [{"Codigo_emp": versao["n"]}]

    ler = lambda chaves: {k: banco[k] for k in chaves if k in banco}  # noqa: E731
    gravar = lambda valores: banco.update({k: (time.time(), v) for k, v in valores.items()})  # noqa: E731
    with _trocar(uau, chamar=chamar, sem_segundo_plano=lambda: True), \
            _trocar(db, cache_uau_ler=ler, cache_uau_gravar=gravar):
        assert uau.planejamento_obra(8, "P0x1")["vinculos"][0]["codigo"] == "IP00001"
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}]
        for chave in list(banco):  # tudo venceu
            banco[chave] = (time.time() - uau.VALIDADE_CACHE_SEGUNDOS - 1, banco[chave][1])
        uau._cache.clear()
        versao["n"] = 2
        marca = uau.abrir_renovacao()
        antes = len(pedidos)
        assert uau.planejamento_obra(8, "P0x1")["vinculos"][0]["codigo"] == "IP00001"  # o guardado, na hora
        assert uau.consultar("empresas") == [{"Codigo_emp": 1}]
        cabecalho = uau.fechar_renovacao(marca)
        assert len(pedidos) == antes and cabecalho  # a UAU não foi chamada
        assert uau.renovar(cabecalho) == 2
        assert ("Planejamento/ConsultarServicoPlanejamentoPorObra", {"Empresa": 8, "Obra": "P0x1"}) in pedidos[antes:]
        assert uau.planejamento_obra(8, "P0x1")["vinculos"][0]["codigo"] == "IP00002"
        assert uau.consultar("empresas") == [{"Codigo_emp": 2}]
        # Fora de uma chamada da tela (sem lista aberta) continua como antes: vencido é lido na hora.
        assert uau.fechar_renovacao(uau.abrir_renovacao()) is None
    _limpar()


def test_renovar_recusa_chaves_que_o_sistema_nao_gera():
    import base64
    import json
    import pytest
    _limpar()
    chamadas = []
    with _trocar(uau, chamar=lambda rota, corpo: chamadas.append(rota) or []):
        lixo = base64.urlsafe_b64encode(json.dumps([["planejamento_obra", "x|P1"], ["Pessoas/Gravar", "{}"],
                                                    ["colaboradores", "{\"a\": 1}"], "texto"]).encode()).decode()
        assert uau.renovar(lixo) == 0 and chamadas == []
        with pytest.raises(uau.ConsultaInvalida):
            uau.renovar("@@@")
    _limpar()


def test_rotas_cabecalho_de_renovacao_e_compressao():
    """Pela API: a resposta com dado vencido traz X-Uau-Renovar, /api/uau/renovar atualiza e respostas grandes vão
    comprimidas (gzip)."""
    from fastapi.testclient import TestClient
    from backend.app import db
    from backend.app.main import app
    _limpar()
    banco = {}
    versao = {"n": 1}

    def chamar(rota, corpo):
        return [{"Codigo_emp": versao["n"], "Desc_emp": "EMPRESA " * 200}]

    ler = lambda chaves: {k: banco[k] for k in chaves if k in banco}  # noqa: E731
    gravar = lambda valores: banco.update({k: (time.time(), v) for k, v in valores.items()})  # noqa: E731
    with _trocar(uau, chamar=chamar, sem_segundo_plano=lambda: True), \
            _trocar(db, cache_uau_ler=ler, cache_uau_gravar=gravar, obter_config=lambda chave: None):
        cliente = TestClient(app)
        r = cliente.get("/api/uau/consultas/empresas", headers={"Accept-Encoding": "gzip"})
        assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
        assert uau.CABECALHO_RENOVAR not in r.headers  # novo: nada a renovar
        for chave in list(banco):
            banco[chave] = (time.time() - uau.VALIDADE_CACHE_SEGUNDOS - 1, banco[chave][1])
        uau._cache.clear()
        versao["n"] = 2
        r = cliente.get("/api/uau/consultas/empresas")
        assert r.json()[0]["Codigo_emp"] == 1 and r.headers.get(uau.CABECALHO_RENOVAR)
        renovar = cliente.get("/api/uau/renovar", params={"chaves": r.headers[uau.CABECALHO_RENOVAR]})
        assert renovar.json() == {"renovadas": 1}
        assert cliente.get("/api/uau/consultas/empresas").json()[0]["Codigo_emp"] == 2
        assert cliente.get("/api/uau/obras").status_code == 200
    _limpar()


def test_obras_com_atualizar_le_de_novo_na_uau():
    """Ao abrir o sistema a tela pede empresas e obras com atualizar=1: empresa/obra nova no ERP aparece logo."""
    from fastapi.testclient import TestClient
    from backend.app.main import app
    _limpar()
    versao = {"n": 1}

    def chamar(rota, corpo):
        return [{"Empresa_obr": str(e), "Cod_obr": f"OB{e}"} for e in range(1, versao["n"] + 1)]

    with _trocar(uau, chamar=chamar):
        cliente = TestClient(app)
        assert len(cliente.get("/api/uau/obras").json()) == 1
        versao["n"] = 2  # obra/empresa nova cadastrada no ERP
        assert len(cliente.get("/api/uau/obras").json()) == 1  # guardado
        assert len(cliente.get("/api/uau/obras", params={"atualizar": "1"}).json()) == 2
        assert len(cliente.get("/api/uau/obras").json()) == 2
    _limpar()
