"""Constantes do domínio: colunas da planilha IMPORTAÇÃO e padrões de preenchimento."""
import os
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
# Pasta de trabalho (banco SQLite local, uploads temporários e extrações). Na Vercel só /tmp aceita gravação: lá
# (variável VERCEL ou DATABASE_URL presentes) ela vai para a pasta temporária; os dados ficam no Supabase.
_PUBLICADO = bool(os.environ.get("VERCEL") or os.environ.get("DATABASE_URL", "").strip())
DATA_DIR = Path(os.environ.get("IMPORTACAO_DATA_DIR")
                or (Path(tempfile.gettempdir()) / "importacao" if _PUBLICADO else BASE_DIR / "data"))
DB_PATH = DATA_DIR / "importacao_v2.sqlite3"
# Postgres (Supabase, pooler em modo transaction). Sem ela, o sistema usa o SQLite local acima.
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

def _env(nome: str) -> str:
    """Variável de ambiente sem espaços, quebras de linha e aspas coladas junto do valor."""
    valor = os.environ.get(nome, "").strip()
    if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "'\"":
        valor = valor[1:-1].strip()
    return valor


# Login com a conta Microsoft (Entra ID), feito pelo próprio servidor (Kit Login Microsoft, trilha A).
# Na Vercel o login está sempre ligado; no computador local, só se ENTRA_CLIENT_ID estiver definida (sem ela o
# sistema abre direto, como sempre). Os valores vão só nas variáveis de ambiente, nunca no código.
ENTRA_TENANT_ID = _env("ENTRA_TENANT_ID")
ENTRA_CLIENT_ID = _env("ENTRA_CLIENT_ID")
ENTRA_CLIENT_SECRET = _env("ENTRA_CLIENT_SECRET")
SESSION_SECRET = _env("SESSION_SECRET")
# Endereço público do sistema, sem barra no fim (a URL de retorno registrada no Entra sai dele). Na Vercel, sem
# APP_URL, usa o domínio de produção do projeto.
APP_URL = (_env("APP_URL") or (f"https://{_env('VERCEL_PROJECT_PRODUCTION_URL')}"
                               if _env("VERCEL_PROJECT_PRODUCTION_URL") else "")).rstrip("/")
LOGIN_LIGADO = bool(os.environ.get("VERCEL") or ENTRA_CLIENT_ID)

# Arquivo com os dados de acesso à API UAU. Fica fora da pasta do sistema (nunca copie para cá).
ACESSO_UAU_PATH = Path(os.environ.get(
    "IMPORTACAO_ACESSO_UAU",
    BASE_DIR.parent / "06 - Informações de Acesso" / "Instruções de Acesso.txt",
))

# Colunas da aba IMPORTAÇÃO, na ordem exata exigida pelo módulo de customização do ERP UAU.
COLUNAS_IMPORTACAO = [
    "NUMERO", "EMPRESA", "OBRA", "CODIGOFORNECEDOR", "VENCIMENTO", "NOMINALCHEQUE",
    "ITEMPROCESSO", "VALOR", "ITEMPL", "MESPL", "PRODUTO", "CONTRATO", "INSUMO",
    "SERVICO", "HISTORICOPAGAMENTO", "HISTORICOCONTABIL", "OBSERVPAGAMENTO",
    "GERARDOCFISCAL", "GRUPORATEIORECIBO", "BANCO", "CONTA", "CONVENIO", "TIPOEMISSAO",
    "ESPECIEDOC", "FORMAPAGAMENTO", "TIPOPAGAMENTO", "CODIGOBARRAS", "DTDOCFISCAL",
    "COMENTARIOPUBLICO", "CODIGOBENEFICIARIO", "CATEGORIAMOVIMENTACAOFINANCEIRA",
    "DEPARTAMENTO", "REPLANEJAR_AUTOMATICAMENTE", "TIPOPROCESSO", "QUANTIDADE",
]

# Regras fixas do processo (documento "Instruções Iniciais", seções 8.1).
CONTRATO_PADRAO = 1
GERAR_DOC_FISCAL = 1
ESPECIE_DOC_PADRAO = "ou"

# Tipos de lançamento iniciais (códigos de ITEMPROCESSO do modelo atual).
# Podem ser alterados pelo usuário na tela de Configurações.
TIPOS_LANCAMENTO_PADRAO = [
    {"rotulo": "Salários", "codigo": "IS00152"},
    {"rotulo": "Adiantamento de Salários", "codigo": "IS00153"},
    {"rotulo": "Bolsa Auxílio - Estagiário", "codigo": "IS01345"},
    {"rotulo": "13º Salário - CLT", "codigo": "IS01708"},
    {"rotulo": "Auxílio Transporte", "codigo": "IS00179"},
    {"rotulo": "Vale refeição (Obra)", "codigo": "IS01670"},
    {"rotulo": "Pró-labore", "codigo": "IS00205"},
]

MES_PLANEJAMENTO_PADRAO = "2026-12-01"

# Tipo do Relatório de Líquidos, escolhido pelo usuário ao enviar os arquivos. Define o ITEMPROCESSO das linhas.
TIPOS_IMPORTACAO = {
    "salario": {"rotulo": "Pagamento de Salários", "codigo": "IS00152"},
    "adiantamento": {"rotulo": "Pagamento de Adiantamento", "codigo": "IS00153"},
    "decimo_terceiro": {"rotulo": "Pagamento de 13º Salário", "codigo": "IS01708"},
    # Consignado: valores do PDF da guia (somados por CPF); empresa, obra e vínculo como no salário,
    # mas o fornecedor é sempre a Caixa.
    "consignado": {"rotulo": "Consignado", "codigo": "IS03041",
                   "fornecedor": {"codigo": 441, "nome": "CAIXA ECONOMICA FEDERAL"}},
    # Benefício admissional: planilha dos usuários (empresa e obra do UAU, CPF, função, valor, benefício).
    # ITEMPROCESSO sempre IS01715, qualquer que seja o benefício ou a obra (decisão de 29/10/2026); o nome do
    # benefício na planilha fica só como descrição da linha.
    "beneficio": {"rotulo": "Benefício admissional", "codigo": "IS01715"},
}

# Contabilidade Marka (Extrato Mensal em PDF): mesmo fluxo de salários/adiantamento, mas os colaboradores são
# sempre da empresa 45 - Marka Prime no UAU. Cada envio vira uma gravação própria no Histórico (sufixo na
# competência), para não substituir a folha da nossa contabilidade do mesmo mês.
MARKA = {"rotulo": "Contabilidade Marka", "empresa_erp": 45, "sufixo": "marka"}
# Contabilidade Miraus (Líquido da Folha em PDF): todos os colaboradores vão para a empresa 43, obra P021C; o
# vínculo de planejamento sai da função (Preenchimentos › Cargo) e o item da aba Colaboradores, como de costume.
MIRAUS = {"rotulo": "Contabilidade Miraus", "empresa_erp": 43, "obra_erp": "P021C", "sufixo": "miraus"}
# Contabilidades de fora (campo "fonte" da origem do lote): cada envio vira uma gravação própria no Histórico.
FONTES_EXTERNAS = {"marka": MARKA, "miraus": MIRAUS}

# Benefícios admissionais: nome usado na planilha -> ITEMPROCESSO (alterável em Parâmetros).
# A comparação do nome ignora maiúsculas, acentos e espaços repetidos.
BENEFICIOS_PADRAO = [
    {"nome": "Vale refeição (Obra)", "codigo": "IS01670"},
    {"nome": "Auxílio Transporte", "codigo": "IS00179"},
]

# TIPOEMISSAO dos pagamentos a colaboradores (decisão de 05/11/2026): conta no Itaú (coluna "Nome Banco" do
# Empregados contém ITAU) = "Débito C/C"; os demais = "Débito Eletrônico". Vai também no TipoEmissao do
# GerarProcesso. No consignado (pago à Caixa) e nos encargos fica em branco.
TIPOEMISSAO_DEBITO_CC = {"banco": "ITAU", "itau": "Débito C/C", "demais": "Débito Eletrônico",
                         "tipos": ["salario", "adiantamento", "decimo_terceiro", "beneficio"]}

# BANCO e CONTA de cada empresa UAU (conta pagadora), preenchidos em Parâmetros e levados a todas as linhas da
# empresa. Empresa sem banco/conta: aviso na IMPORTAÇÃO, sem travar.
CONTAS_EMPRESAS_PADRAO = {"8": {"banco": "341", "conta": "98423-0"}, "68": {"banco": "341", "conta": "97787-9"}}

# Gerar Processos no UAU (ProcessoPagamento/GerarProcesso, um processo por linha 100% OK da gravação).
# Unidade do item: sempre verba (VB). CAP do item: vem do cadastro do insumo (InsumosGeral/ConsultarInsumosGeral).
# TipoEmissao: o da linha (TIPOEMISSAO). O envio fica travado até o usuário liberar em Parâmetros.
UNIDADE_ITEM_PROCESSO = "VB"
# rota: "gerarprocesso" (padrão: ProcessoPagamento/GerarProcesso) ou "xml" (IntegrarProcessoPagamentoUAUWS,
# mesmo mecanismo da customização/planilha: o UAU cria o documento fiscal com GerarDocFiscalProc = 1).
# numero_nota_teste: valor fixo para o NumeroNota do documento fiscal no GerarProcesso (teste); vazio = aleatório
# de 1 a 99 sem repetir número que o mesmo fornecedor já tenha.
# aplicacao_teste: aplicação fiscal enviada no GerarNotaFiscal (teste; o contrato não tem esse campo).
PROCESSOS_UAU_PADRAO = {"liberado": False, "rota": "somente_gerarprocesso",
                        "numero_nota_teste": "", "aplicacao_teste": ""}
# somente_gerarprocesso (decisão do usuário, 23/10/2026): uma chamada ao GerarProcesso com o documento fiscal na
# parcela; nenhuma outra API de escrita (sem GerarNotaFiscal e sem ManutencaoProcesso).
ROTAS_PROCESSO = {"somente_gerarprocesso": "Somente GerarProcesso (doc. fiscal na parcela)",
                  "gerarprocesso": "GerarProcesso + GerarNotaFiscal + Manutenção",
                  "xml": "Integração XML (igual à customização)"}

# Estagiários: o líquido é quebrado em duas linhas — bolsa (líquido - VT) e vale-transporte (VT).
# O valor do VT e os códigos de ITEMPROCESSO são alterados na tela de Configurações.
ESTAGIARIO_PADRAO = {"valor_vt": 465.0, "codigo_bolsa": "IS01345", "codigo_vt": "IS00179"}

# Colaboradores com ITEMPROCESSO próprio (ex.: pró-labore), no lugar do código do tipo de importação.
# Os CPFs ficam só no banco (Parâmetros › ITEMPROCESSO por colaborador), nunca no código: o repositório vai para o Git.
ITEMPROCESSO_POR_CPF_PADRAO: list = []

# Encargos (IMPORTAÇÃO ENCARGOS), na ordem de lançamento. "codigo" é o ITEMPROCESSO do encargo.
# A guia de cada encargo é informada por empresa UAU em Preenchimentos e rateada pelos salários do mês.
# INSS = TR00004 e FGTS = TR00013 (corrigido a pedido da Controladoria em 16/11/2026; antes estava o contrário).
# Fornecedor: INSS = 3 e FGTS = 441 (corrigido a pedido da Controladoria em 16/12/2026; antes estava o contrário).
# Forma de pagamento de cada guia (Preenchimentos › Guias de encargos): o código colado vai para a parcela do
# processo no UAU — código de barras em CodigoDeBarras (coluna CODIGOBARRAS da IMPORTAÇÃO) e Pix copia e cola em
# PixCopiaCola (fora da planilha do modelo, que não tem coluna de Pix).
FORMAS_PAGAMENTO_GUIA = {"barras": "Código de barras", "pix": "Pix (copia e cola)"}
# Guia por código de barras: o UAU exige tipo de emissão, forma e tipo de pagamento. Forma pelo próprio código
# (automático, decisão de 09/11/2026): boleto do Itaú (começa com 341) = 30, de outro banco = 31; guia de arrecadação
# (começa com 8: concessionárias/tributos) = 13, como nos processos já lançados no UAU. Tipo de pagamento: 20
# (fornecedores), o usado em todos os processos com código de barras do UAU.
FORMA_PAGAMENTO_BOLETO = {"itau": 30, "outro": 31, "arrecadacao": 13}
TIPO_PAGAMENTO_CODIGO_BARRAS = 20

# vinculo: vínculo de planejamento (INSUMO) de cada encargo (decisão de 09/11/2026):
#   FGTS, IRRF, INSS -> IP00641 - Encargos sobre folha de pagamento
#   Sindicato, SECONCI, PASI (seguro de vida) -> IP00642 - Sindicato/Seconsi referente à folha de pagamento
ENCARGOS = [
    {"id": "INSS", "nome": "INSS", "fornecedor": "MINISTERIO DA PREVIDENCIA SOCIAL", "codigo_fornecedor": 3, "codigo": "TR00004",
     "vinculo": "IP00641"},
    {"id": "FGTS", "nome": "FGTS", "fornecedor": "CAIXA ECONOMICA FEDERAL", "codigo_fornecedor": 441, "codigo": "TR00013",
     "vinculo": "IP00641"},
    {"id": "IRRF", "nome": "IRRF", "fornecedor": "MINISTERIO DA FAZENDA", "codigo_fornecedor": 154, "codigo": "TR00005",
     "vinculo": "IP00641"},
    {"id": "SEGURO_VIDA", "nome": "Seguro de Vida", "fornecedor": "CLUBE P A S I DE SEGUROS", "codigo_fornecedor": 6871, "codigo": "IS00178",
     "vinculo": "IP00642"},
    {"id": "SINTRACON", "nome": "SINTRACON",
     "fornecedor": "SINDICATO DOS TRABALHADORES NAS INDUSTRIAS DA CONSTRUCAO CIVIL DE SAO PAULO-SINTRACON-SP",
     "codigo_fornecedor": 274, "codigo": "TR00010", "vinculo": "IP00642"},
    {"id": "SECONCI", "nome": "SECONCI", "fornecedor": "SERVICO SOCIAL DA INDUSTRIA DA CONSTRUCAO CIVIL",
     "codigo_fornecedor": 1000, "codigo": "IS01692", "vinculo": "IP00642"},
]
# Obras administrativas: o encargo vai na linha do vínculo (IP00641/IP00642) com a mesma composição (serviço) da
# função do colaborador; nas demais, na linha do vínculo da obra (de preferência a da mesma composição).
OBRAS_ENCARGO_POR_COMPOSICAO = {"DHOH", "JDHO", "DHO"}
