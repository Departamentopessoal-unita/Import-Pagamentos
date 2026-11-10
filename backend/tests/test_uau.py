"""Testes da conexão de leitura com a UAU, sem rede e sem credenciais reais.

Execução (a partir da pasta do sistema):
    python -m backend.tests.test_uau
"""
import tempfile
from pathlib import Path

from backend.app import uau


def _arquivo_acesso(conteudo: str) -> Path:
    pasta = Path(tempfile.mkdtemp())
    caminho = pasta / "acesso.txt"
    caminho.write_text(conteudo, encoding="utf-8")
    return caminho


EXEMPLO = """# comentário
UAU_MODE=real
UAU_BASE_URL='https://servidor.exemplo/uauAPI'
UAU_INTEGRATION_TOKEN='token-fake'
UAU_LOGIN='USUARIO'
UAU_PASSWORD='senha-fake'
"""


def test_ler_acesso_pelas_variaveis_de_ambiente():
    import os
    falsos = {"UAU_BASE_URL": "https://servidor.exemplo/uauAPI", "UAU_INTEGRATION_TOKEN": "token-fake",
              "UAU_LOGIN": "USUARIO", "UAU_PASSWORD": "senha-fake"}
    antes = {k: os.environ.get(k) for k in falsos}
    try:
        os.environ.update(falsos)
        assert uau.ler_acesso() == falsos  # versão publicada: não precisa do arquivo da pasta 06
        os.environ["UAU_LOGIN"] = "'USUARIO'"  # colado com as aspas do arquivo
        assert uau.ler_acesso()["UAU_LOGIN"] == "USUARIO"
        os.environ["UAU_BASE_URL"] = "https://servidor.exemplo/uauAPI'\nUAU_INTEGRATION_TOKEN='token-fake"
        try:
            uau.ler_acesso()
            raise AssertionError("valor com duas linhas deve ser recusado com mensagem clara")
        except uau.ErroUAU as erro:
            assert "UAU_BASE_URL" in str(erro) and "token-fake" not in str(erro)  # nunca mostra o valor
        os.environ["UAU_BASE_URL"] = falsos["UAU_BASE_URL"]
        os.environ["UAU_PASSWORD"] = ""
        assert uau.acesso_do_ambiente() is None  # faltando uma: volta para o arquivo
    finally:
        for k, v in antes.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_ler_acesso_remove_aspas_e_ignora_comentarios():
    acesso = uau.ler_acesso(_arquivo_acesso(EXEMPLO))
    assert acesso["UAU_BASE_URL"] == "https://servidor.exemplo/uauAPI"
    assert acesso["UAU_PASSWORD"] == "senha-fake"
    assert "# comentário" not in acesso


def test_ler_acesso_reclama_de_chave_faltando_sem_mostrar_valores():
    try:
        uau.ler_acesso(_arquivo_acesso("UAU_LOGIN='X'\n"))
    except uau.ErroUAU as erro:
        assert "UAU_PASSWORD" in str(erro) and "X" not in str(erro)
    else:
        raise AssertionError("deveria falhar")


def test_arquivo_dentro_da_pasta_do_sistema_e_recusado():
    dentro = uau.BASE_DIR / "credencial_teste.txt"
    try:
        uau.ler_acesso(dentro)
    except uau.ErroUAU as erro:
        assert "não pode ficar dentro" in str(erro)
    else:
        raise AssertionError("deveria recusar arquivo dentro do sistema")


def test_rotas_de_escrita_sao_bloqueadas():
    for rota in ("Insumos/InserirInsumos", "ProcessoPagamento/GerarProcesso", "Obras/AtualizarObra"):
        try:
            uau.chamar(rota, {})
        except uau.ErroUAU as erro:
            assert "bloqueada" in str(erro)
        else:
            raise AssertionError(rota)


def test_normaliza_dataset_removendo_linha_de_tipos():
    dados = [{"MyTable": [
        {"Codigo_emp": "System.Int32", "Desc_emp": "System.String"},
        {"Codigo_emp": 203, "Desc_emp": "UNITA", "CGC_emp": "null"},
    ]}]
    linhas = uau.normalizar_resposta(dados)
    assert linhas == [{"Codigo_emp": 203, "Desc_emp": "UNITA", "CGC_emp": None}]


def test_normaliza_lista_simples():
    assert uau.normalizar_resposta([{"Cod_obr": "P054W"}]) == [{"Cod_obr": "P054W"}]


if __name__ == "__main__":
    funcoes = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for f in funcoes:
        f()
        print("OK", f.__name__)
    print(f"{len(funcoes)} testes passaram")
