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
