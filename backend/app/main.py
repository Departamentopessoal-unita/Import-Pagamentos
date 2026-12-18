"""API REST e servidor da interface (FastAPI)."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import acesso, db, processos, servico, uau
from .config import BASE_DIR, COLUNAS_IMPORTACAO, DATA_DIR, MARKA, MIRAUS, ROTAS_PROCESSO
from .parsers import MARKA_BASE_EMPRESA, ArquivoInvalido, normalizar, so_digitos

WEB_DIR = BASE_DIR / "web"
TEMP_DIR = DATA_DIR / "tmp"

app = FastAPI(title="Importação de Pagamentos ERP UAU", version="2.1.0")
# Respostas comprimidas: a lista de colaboradores e o planejamento das obras passam de 700 KB sem compressão.
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def login_e_permissao(request: Request, call_next):
    """Com o login ligado (versão publicada), toda chamada /api/ precisa de um usuário com o papel exigido."""
    try:
        usuario = await run_in_threadpool(acesso.autorizar, request.method, request.url.path,
                                          request.headers.get("cookie"), request.headers.get("x-requested-with"),
                                          request.headers.get("authorization"))
    except acesso.SemAcesso as erro:
        return JSONResponse(status_code=erro.status, content={"detail": str(erro)})
    request.state.usuario = usuario
    marca = db.usuario_atual.set(usuario["id"] if usuario else None)
    marca_renovar = uau.abrir_renovacao()
    renovar = None
    try:
        resposta = await call_next(request)
    finally:
        renovar = uau.fechar_renovacao(marca_renovar)
        db.usuario_atual.reset(marca)
    if renovar:  # a tela recebeu dados guardados vencidos: ela pede a atualização à parte (/api/uau/renovar)
        resposta.headers[uau.CABECALHO_RENOVAR] = renovar
    return resposta


@app.middleware("http")
async def sem_cache_nas_telas(request: Request, call_next):
    # Sem isso o navegador reaproveita o app.js/styles.css antigos depois de uma atualização do sistema.
    resposta = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resposta.headers["Cache-Control"] = "no-cache"
    return resposta


@app.on_event("startup")
def _iniciar() -> None:
    db.inicializar()
    # Aquece o cache da UAU em segundo plano (empresas, obras e as pessoas do último envio), para a primeira tela
    # depois de iniciar o sistema não esperar essas consultas. Na versão publicada não: lá nada roda depois da
    # resposta, e o cache compartilhado fica no banco.
    if not uau.sem_segundo_plano():
        threading.Thread(target=_aquecer_cache_uau, daemon=True, name="uau-aquecer").start()


def _aquecer_cache_uau() -> None:
    try:
        uau.consultar("empresas")
        uau.consultar("obras", {"empresa": (db.empresas_erp_do_depara() or [1])[0]})
        ultimo = db.ultimos_empregados()
        if ultimo and ultimo["empregados"]:
            uau.pessoas_por_cpf([e["cpf"] for e in ultimo["empregados"]])
        # Planejamento das obras em uso (aba Colaboradores e Cargo): as obras dos colaboradores classificados,
        # do DE/PARA de cargo e dos colaboradores da Contabilidade Marka.
        obras = {(c["empresa_erp"], c["obra_erp"]) for c in db.carregar_classificacoes().values()}
        obras |= {(c["empresa_erp"], c["obra_erp"]) for c in db.listar_depara_cargos()}
        obras |= {(d["empresa_erp"], d["obra_erp"]) for d in db.carregar_destinos().values() if d.get("obra_erp")}
        obras |= {(d["empresa_erp"], d["obra_erp"]) for d in db.carregar_avulsos().values()
                  if d.get("obra_erp") and d.get("empresa_erp") is not None}
        with ThreadPoolExecutor(max_workers=6) as execucao:
            list(execucao.map(lambda o: _sem_erro(uau.planejamento_obra, *o), sorted(obras)))
    except Exception:  # sem UAU (ou sem arquivo de acesso): as telas consultam quando precisarem
        pass


def _sem_erro(funcao, *args):
    try:
        return funcao(*args)
    except uau.ErroUAU:
        return None


@app.exception_handler(acesso.SemAcesso)
def _sem_acesso(_, exc: acesso.SemAcesso):
    return JSONResponse(status_code=exc.status, content={"detail": str(exc)})


@app.exception_handler(ArquivoInvalido)
def _arquivo_invalido(_, exc: ArquivoInvalido):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(uau.ErroUAU)
def _erro_uau(_, exc: uau.ErroUAU):
    if isinstance(exc, uau.ConsultaInvalida):
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    if isinstance(exc, uau.ConsultaNaoConfigurada):
        return JSONResponse(status_code=501, content={"detail": str(exc)})
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(servico.RegraDeNegocio)
def _regra(_, exc: servico.RegraDeNegocio):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(processos.ProcessoRecusado)
def _processo_recusado(_, exc: processos.ProcessoRecusado):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


# ---------------------------------------------------------------------------
# Modelos de entrada
# ---------------------------------------------------------------------------
class Preenchimentos(BaseModel):
    vencimento: Optional[str] = None
    mes_referencia: Optional[str] = None
    mes_planejamento: Optional[str] = None
    observacao: Optional[str] = ""
    tipo_codigo: Optional[str] = None


class EmpresaDePara(BaseModel):
    cod_empresa_contabilidade: int
    empresa_erp: int


class ObraDePara(BaseModel):
    cod_empresa_contabilidade: int
    centro_descricao: str = Field(min_length=1)
    obra_erp: str = Field(min_length=1)


class CargoDePara(BaseModel):
    empresa_erp: int
    cargo: str = Field(min_length=1)
    obra_erp: str = Field(min_length=1)
    insumo: str = Field(min_length=1)
    item: Optional[str] = None


class TipoLancamento(BaseModel):
    rotulo: str = Field(min_length=1)
    codigo: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# Status e preenchimentos
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Login e usuários
# ---------------------------------------------------------------------------
@app.get("/api/auth/config")
def configuracao_login() -> Dict[str, Any]:
    """Pública: diz à tela se há login (no computador local, sem ENTRA_CLIENT_ID, não há)."""
    return acesso.configuracao_publica()


def _para_o_login(erro: Optional[str] = None, cookies: Tuple[str, ...] = ()) -> RedirectResponse:
    resposta = RedirectResponse("/" + ("?erro=" + quote(erro) if erro else ""), status_code=302)
    resposta.headers["Cache-Control"] = "no-store"
    for cookie in cookies:
        resposta.headers.append("set-cookie", cookie)
    return resposta


def _resposta_popup(dados: Dict[str, Any], cookies: Tuple[str, ...] = ()) -> HTMLResponse:
    resposta = HTMLResponse(acesso.pagina_popup(dados))
    resposta.headers["Cache-Control"] = "no-store"
    for cookie in cookies:
        resposta.headers.append("set-cookie", cookie)
    return resposta


@app.get("/api/auth/microsoft/start")
def login_microsoft_inicio(popup: bool = False) -> Any:
    """Manda o navegador para a tela de login da Microsoft (com popup=1, a tela abriu numa janela pop-up)."""
    try:
        endereco, cookie_state = acesso.inicio(popup)
    except acesso.LoginRecusado as erro:
        return _resposta_popup({"erro": str(erro)}) if popup else _para_o_login(str(erro))
    resposta = RedirectResponse(endereco, status_code=302)
    resposta.headers["Cache-Control"] = "no-store"
    resposta.headers.append("set-cookie", cookie_state)
    return resposta


@app.get("/api/auth/microsoft/callback")
def login_microsoft_retorno(request: Request) -> Any:
    """Volta da Microsoft (URL registrada no Entra): confere e grava a sessão. Erros vão para a tela de login.
    No pop-up, a resposta é uma página que entrega a sessão (ou o erro) à tela do sistema e fecha a janela."""
    parametros = dict(request.query_params)
    popup = acesso.em_popup(parametros)
    try:
        id_usuario = acesso.retorno(parametros, request.headers.get("cookie"))
    except acesso.LoginRecusado as erro:
        mensagem = str(erro)
    except Exception:
        mensagem = "Não foi possível entrar. Tente de novo."
    else:
        sessao = acesso.valor_sessao(id_usuario)
        cookies = (acesso.cookie_oidc_apagado(), acesso.cookie_sessao(id_usuario, sessao))
        return _resposta_popup({"sessao": sessao}, cookies) if popup else _para_o_login(cookies=cookies)
    if popup:
        return _resposta_popup({"erro": mensagem}, (acesso.cookie_oidc_apagado(),))
    return _para_o_login(mensagem, (acesso.cookie_oidc_apagado(),))


@app.post("/api/auth/logout")
def sair() -> JSONResponse:
    resposta = JSONResponse({"ok": True})
    resposta.headers.append("set-cookie", acesso.cookie_sair())
    return resposta


@app.get("/api/eu")
def eu(request: Request) -> Dict[str, Any]:
    usuario = request.state.usuario
    if not usuario:  # login desligado (computador local): acesso completo, como sempre foi
        return {"login": False, "papel": "admin", "email": None, "nome": None}
    return {"login": True, **usuario}


class PerfilUsuario(BaseModel):
    papel: str
    ativo: bool = True
    nome: Optional[str] = Field(default=None, max_length=120)


class NovoUsuario(BaseModel):
    email: str = Field(min_length=5, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    papel: str = "visualizador"
    nome: Optional[str] = Field(default=None, max_length=120)


def _exige_banco_publicado() -> None:
    if not db.POSTGRES:
        raise HTTPException(status_code=501, detail="Usuários só existem na versão publicada (Supabase).")


@app.get("/api/usuarios")
def listar_usuarios() -> List[Dict[str, Any]]:
    _exige_banco_publicado()
    return db.listar_perfis()


@app.put("/api/usuarios/{id_usuario}")
def salvar_usuario(id_usuario: str, dados: PerfilUsuario, request: Request) -> Dict[str, Any]:
    _exige_banco_publicado()
    if dados.papel not in acesso.PAPEIS:
        raise HTTPException(status_code=400, detail="Papel inválido.")
    perdendo_admin = dados.papel != "admin" or not dados.ativo
    if perdendo_admin and (db.obter_perfil(id_usuario) or {}).get("papel") == "admin" \
            and db.qtd_admins_ativos(exceto=id_usuario) == 0:
        raise HTTPException(status_code=409, detail="Precisa sobrar pelo menos um administrador ativo.")
    if not db.salvar_perfil(id_usuario, dados.papel, dados.ativo, (dados.nome or "").strip()):
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    acesso.esquecer_cache()  # o papel novo vale já na próxima chamada
    return {"ok": True}


@app.post("/api/usuarios", status_code=201)
def cadastrar_usuario(dados: NovoUsuario) -> Dict[str, Any]:
    """Cadastra uma pessoa: ela entra com a conta Microsoft da Unità deste e-mail."""
    _exige_banco_publicado()
    if dados.papel not in acesso.PAPEIS:
        raise HTTPException(status_code=400, detail="Papel inválido.")
    id_usuario = db.criar_perfil(dados.email.strip().lower(), dados.papel, (dados.nome or "").strip())
    if not id_usuario:
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado.")
    return {"ok": True, "id": id_usuario}


@app.get("/api/status")
def status() -> Dict[str, Any]:
    return {
        "tipos_lancamento": db.obter_tipos_lancamento(),
        "colunas_importacao": COLUNAS_IMPORTACAO,
    }


@app.get("/api/preenchimentos")
def obter_preenchimentos() -> Dict[str, Any]:
    return db.obter_preenchimentos()


@app.put("/api/preenchimentos")
def salvar_preenchimentos(dados: Preenchimentos) -> Dict[str, Any]:
    # Vencimento não pode ser anterior a hoje (só é checado quando muda, para não travar o MESPL).
    # Datas com ano fora do normal (ex.: "0002-10", digitação pela metade) são recusadas.
    for campo, valor in (("vencimento", dados.vencimento), ("mês de referência", dados.mes_referencia),
                         ("mês de planejamento", dados.mes_planejamento)):
        ano = str(valor or "")[:4]
        if valor and not (ano.isdigit() and 2000 <= int(ano) <= 2100):
            raise HTTPException(status_code=400, detail=f"Data inválida no {campo}: confira o ano.")
    atual = db.obter_preenchimentos().get("vencimento")
    if dados.vencimento and dados.vencimento != atual and dados.vencimento < date.today().isoformat():
        raise HTTPException(status_code=400, detail="O vencimento não pode ser anterior a hoje.")
    db.salvar_preenchimentos(dados.model_dump())
    return {"ok": True}


class Estagiario(BaseModel):
    valor_vt: float = Field(gt=0)
    codigo_bolsa: str = Field(min_length=1)
    codigo_vt: str = Field(min_length=1)


@app.get("/api/configuracoes/estagiario")
def obter_estagiario() -> Dict[str, Any]:
    return db.obter_estagiario()


@app.put("/api/configuracoes/estagiario")
def salvar_estagiario(dados: Estagiario) -> Dict[str, Any]:
    db.salvar_estagiario({"valor_vt": round(dados.valor_vt, 2), "codigo_bolsa": dados.codigo_bolsa.strip().upper(),
                          "codigo_vt": dados.codigo_vt.strip().upper()})
    return {"ok": True}


class ItemprocessoCpf(BaseModel):
    cpf: str = Field(min_length=1)
    codigo: str = Field(min_length=1)
    descricao: str = ""


@app.get("/api/configuracoes/itemprocesso-cpf")
def obter_itemprocesso_cpf() -> List[Dict[str, str]]:
    return db.obter_itemprocesso_por_cpf()


@app.put("/api/configuracoes/itemprocesso-cpf")
def salvar_itemprocesso_cpf(regras: List[ItemprocessoCpf]) -> Dict[str, Any]:
    limpas = []
    for r in regras:
        cpf = so_digitos(r.cpf).zfill(11)
        if len(cpf) != 11:
            raise HTTPException(400, f"CPF inválido: {r.cpf}")
        limpas.append({"cpf": cpf, "codigo": r.codigo.strip().upper(), "descricao": r.descricao.strip()})
    if len({r["cpf"] for r in limpas}) != len(limpas):
        raise HTTPException(400, "O mesmo CPF aparece mais de uma vez.")
    db.salvar_itemprocesso_por_cpf(limpas)
    return {"ok": True}


class Beneficio(BaseModel):
    nome: str = Field(min_length=1)
    codigo: str = Field(min_length=1)


@app.get("/api/configuracoes/beneficios")
def obter_beneficios() -> List[Dict[str, str]]:
    return db.obter_beneficios()


@app.put("/api/configuracoes/beneficios")
def salvar_beneficios(beneficios: List[Beneficio]) -> Dict[str, Any]:
    """Benefício admissional: nome usado na planilha -> ITEMPROCESSO."""
    limpos = [{"nome": b.nome.strip(), "codigo": b.codigo.strip().upper()} for b in beneficios]
    nomes = [normalizar(b["nome"]) for b in limpos]
    if len(set(nomes)) != len(nomes):
        raise HTTPException(400, "O mesmo benefício aparece mais de uma vez.")
    db.salvar_beneficios(limpos)
    return {"ok": True}


@app.put("/api/configuracoes/tipos-lancamento")
def salvar_tipos(tipos: List[TipoLancamento]) -> Dict[str, Any]:
    db.salvar_tipos_lancamento([t.model_dump() for t in tipos])
    return {"ok": True}


# ---------------------------------------------------------------------------
# Tabelas: valores da contabilidade e DE/PARA
# ---------------------------------------------------------------------------
@app.get("/api/contabilidade/valores")
def valores_contabilidade() -> Dict[str, Any]:
    return db.valores_contabilidade()


@app.put("/api/depara/empresas")
def salvar_empresa(item: EmpresaDePara) -> Dict[str, Any]:
    uau.validar_empresa_ativa(item.empresa_erp)
    db.salvar_depara_empresa(item.cod_empresa_contabilidade, item.empresa_erp)
    return {"ok": True}


@app.delete("/api/depara/empresas/{cod_empresa}")
def remover_empresa(cod_empresa: int) -> Dict[str, Any]:
    if not db.remover_depara_empresa(cod_empresa):
        raise HTTPException(status_code=404, detail="Vínculo de empresa não encontrado.")
    return {"ok": True}


@app.get("/api/depara/obras")
def listar_obras() -> List[Dict[str, Any]]:
    return db.listar_depara_obras()


@app.put("/api/depara/obras")
def salvar_obra(item: ObraDePara) -> Dict[str, Any]:
    empresa_erp = db.empresa_erp_da_contabilidade(item.cod_empresa_contabilidade)
    if empresa_erp is None:
        raise HTTPException(status_code=409, detail="Defina primeiro a empresa ERP desta empresa na aba Empresa.")
    uau.validar_obra_ativa(empresa_erp, item.obra_erp)
    db.salvar_depara_obra(item.cod_empresa_contabilidade, item.centro_descricao, item.obra_erp)
    return {"ok": True}


class ObraLimpar(BaseModel):
    cod_empresa_contabilidade: int
    centro_chave: str = Field(min_length=1)


@app.post("/api/depara/obras/limpar")
def limpar_obra(item: ObraLimpar) -> Dict[str, Any]:
    # Corpo JSON em vez de URL: o centro de custo pode conter "/".
    if not db.remover_depara_obra(item.cod_empresa_contabilidade, item.centro_chave):
        raise HTTPException(status_code=404, detail="Vínculo não encontrado.")
    return {"ok": True}


@app.get("/api/depara/colaboradores")
def colaboradores_depara() -> Dict[str, Any]:
    return db.relacao_colaboradores()


class Classificacao(BaseModel):
    cpf: str = Field(min_length=11, max_length=11)
    empresa_erp: int
    obra_erp: str = Field(min_length=1)
    insumo: str = Field(min_length=1)
    produto: int
    contrato: int
    item: str = Field(min_length=1)
    servico: Optional[str] = None
    automatica: bool = False


class CpfsLimpar(BaseModel):
    cpfs: List[str]


class DestinoColaborador(BaseModel):
    cpf: str = Field(min_length=11, max_length=11)
    obra_erp: Optional[str] = None
    insumo: Optional[str] = None


def _obra_e_vinculo_na_uau(empresa: int, obra: Optional[str], insumo: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Confere obra (ativa na empresa) e vínculo (no planejamento da obra) na UAU. Devolve o código da obra exatamente
    como está no UAU e o vínculo (None sem obra)."""
    obra = (obra or "").strip().upper() or None
    insumo = (insumo or "").strip().upper() or None
    try:
        if obra:
            uau.validar_obra_ativa(empresa, obra)
            # Código exatamente como está no UAU (a obra pode ter minúsculas no cadastro).
            obra = next(str(o["Cod_obr"]).strip() for o in uau.consultar("obras", {"empresa": empresa})
                        if str(o.get("Cod_obr") or "").strip().upper() == obra)
        if obra and insumo:
            uau.validar_vinculo(empresa, obra, insumo)
    except uau.ConsultaInvalida as erro:
        raise HTTPException(status_code=400, detail=str(erro))
    return obra, insumo if obra else None


@app.post("/api/depara/colaboradores/destino")
def destino_colaborador(item: DestinoColaborador) -> Dict[str, Any]:
    """Contabilidade Marka: obra e vínculo de planejamento do colaborador (empresa UAU fixa). Trocar a obra limpa o
    vínculo. Obra e vínculo são conferidos na UAU."""
    empresa = MARKA["empresa_erp"]
    obra, insumo = _obra_e_vinculo_na_uau(empresa, item.obra_erp, item.insumo)
    db.salvar_destino(item.cpf, empresa, obra, insumo)
    return {"ok": True, "empresa_erp": empresa, "obra_erp": obra, "insumo": insumo}


@app.get("/api/depara/beneficios")
def depara_beneficios() -> Dict[str, Any]:
    return servico.depara_beneficios()


class DestinoBeneficio(BaseModel):
    empresa_nome: str = Field(min_length=1)
    obra_nome: str = Field(min_length=1)
    empresa_erp: Optional[int] = None
    obra_erp: Optional[str] = None


@app.post("/api/depara/beneficios/destino")
def destino_beneficio(item: DestinoBeneficio) -> Dict[str, Any]:
    """Empresa e obra do UAU de um par empresa + obra da planilha de benefícios (uma vez; vale nas próximas)."""
    try:
        return servico.gravar_destino_beneficio(item.empresa_nome, item.obra_nome, item.empresa_erp, item.obra_erp)
    except uau.ConsultaInvalida as erro:
        raise HTTPException(status_code=400, detail=str(erro))


class OpcaoVinculo(BaseModel):
    insumo: str = Field(min_length=1)
    produto: int
    contrato: int
    item: str = Field(min_length=1)
    servico: Optional[str] = None


class VinculoBeneficio(BaseModel):
    empresa_erp: int
    obra_erp: str = Field(min_length=1)
    escolha: Optional[OpcaoVinculo] = None


@app.post("/api/depara/beneficios/vinculo")
def vinculo_beneficio(item: VinculoBeneficio) -> Dict[str, Any]:
    """Vínculo/item de benefícios da obra (quando o planejamento não tem um só); escolha vazia = automático."""
    escolha = item.escolha and (item.escolha.model_dump() if hasattr(item.escolha, "model_dump") else item.escolha.dict())
    try:
        return servico.gravar_vinculo_beneficio(item.empresa_erp, item.obra_erp, escolha)
    except servico.RegraDeNegocio as erro:
        raise HTTPException(status_code=400, detail=str(erro))


class ColaboradorAvulso(BaseModel):
    cpf: str
    empresa_erp: Optional[int] = None
    obra_erp: Optional[str] = None
    insumo: Optional[str] = None


@app.post("/api/depara/colaboradores/avulso")
def colaborador_avulso(item: ColaboradorAvulso) -> Dict[str, Any]:
    """Colaborador fora do arquivo de Empregados: empresa, obra e vínculo definidos uma única vez (aba Colaboradores).
    Trocar a empresa limpa a obra; trocar a obra limpa o vínculo. Tudo é conferido na UAU."""
    cpf = so_digitos(item.cpf).zfill(11)
    if len(cpf) != 11 or not so_digitos(item.cpf):
        raise HTTPException(status_code=400, detail="Informe um CPF com 11 dígitos.")
    atual = db.carregar_avulsos().get(cpf) or {}
    nome = atual.get("nome")
    if not nome:
        try:  # nome da pessoa na UAU, para exibir na aba (sem cadastro, a importação já aponta a pendência)
            nome = next((p["nome"] for p in uau.pessoas_por_cpf([cpf]).get(cpf) or [] if p.get("nome")), None)
        except Exception:
            nome = None
    empresa = item.empresa_erp
    if empresa is not None:
        try:
            uau.validar_empresa_ativa(empresa)
        except uau.ConsultaInvalida as erro:
            raise HTTPException(status_code=400, detail=str(erro))
        obra, insumo = _obra_e_vinculo_na_uau(empresa, item.obra_erp, item.insumo)
    else:
        obra = insumo = None
    db.salvar_avulso(cpf, nome, empresa, obra, insumo)
    return {"ok": True, "cpf": cpf, "nome": nome, "empresa_erp": empresa, "obra_erp": obra, "insumo": insumo}


@app.delete("/api/depara/colaboradores/avulso/{cpf}")
def remover_colaborador_avulso(cpf: str) -> Dict[str, Any]:
    if not db.remover_avulso(so_digitos(cpf).zfill(11)):
        raise HTTPException(status_code=404, detail="Colaborador não encontrado.")
    return {"ok": True}


class ColaboradorExcluir(BaseModel):
    chave: str = Field(min_length=12, max_length=40)  # "CPF|código da empresa na contabilidade" (ou "CPF|avulso")
    nome: Optional[str] = None
    empresa: Optional[str] = None


def _chave_exclusao_valida(chave: str) -> str:
    cpf, separador, empresa = chave.partition("|")
    if not (separador and len(cpf) == 11 and cpf.isdigit() and (empresa in ("avulso", "") or empresa.isdigit())):
        raise HTTPException(status_code=400, detail=f"Colaborador inválido: {chave}")
    return chave


@app.post("/api/depara/colaboradores/excluir")
def excluir_colaboradores(itens: List[ColaboradorExcluir]) -> Dict[str, Any]:
    """Tira da aba Colaboradores quem saiu da empresa (uma linha = CPF + empresa da contabilidade). Os dados gravados
    (classificação, destino) ficam guardados: restaurar devolve a linha como estava; se a pessoa voltar a ter
    pagamento, a linha reaparece sozinha."""
    if not itens:
        raise HTTPException(status_code=400, detail="Nenhum colaborador informado.")
    linhas = [{"chave": _chave_exclusao_valida(i.chave), "cpf": i.chave.split("|")[0],
               "nome": (i.nome or "").strip() or None, "empresa": (i.empresa or "").strip()[:120] or None} for i in itens]
    return {"ok": True, "excluidos": db.excluir_colaboradores(linhas)}


class ObraManual(BaseModel):
    chave: str = Field(min_length=12, max_length=40)  # "CPF|código da empresa na contabilidade"
    empresa_erp: int
    obra_erp: str = Field(min_length=1)
    insumo: Optional[str] = None
    obra_contabilidade: Optional[str] = None
    empresa_contabilidade: Optional[int] = None


@app.post("/api/depara/colaboradores/obra-manual")
def obra_manual_colaborador(item: ObraManual) -> Dict[str, Any]:
    """Troca manual da empresa e da obra de um colaborador (no lugar das da contabilidade). Empresa, obra e vínculo
    são conferidos na UAU; sem vínculo escolhido, vale o do DE/PARA de Cargo da nova obra."""
    chave = _chave_exclusao_valida(item.chave)
    if chave.endswith("|avulso") or int(chave.split("|")[1] or 0) >= MARKA_BASE_EMPRESA:
        raise HTTPException(status_code=400, detail="Para este colaborador a obra já é escolhida nesta aba.")
    try:
        uau.validar_empresa_ativa(item.empresa_erp)
    except uau.ConsultaInvalida as erro:
        raise HTTPException(status_code=400, detail=str(erro))
    obra, insumo = _obra_e_vinculo_na_uau(item.empresa_erp, item.obra_erp, item.insumo)
    db.salvar_obra_manual(chave, chave.split("|")[0], item.empresa_erp, obra, insumo,
                          (item.obra_contabilidade or "").strip() or None, item.empresa_contabilidade)
    return {"ok": True, "obra_erp": obra, "insumo": insumo}


@app.post("/api/depara/colaboradores/obra-manual/remover")
def remover_obra_manual_colaborador(item: ColaboradorExcluir) -> Dict[str, Any]:
    """Volta à obra da contabilidade."""
    if not db.remover_obra_manual(_chave_exclusao_valida(item.chave)):
        raise HTTPException(status_code=404, detail="Este colaborador não tem obra alterada manualmente.")
    return {"ok": True}


@app.post("/api/depara/colaboradores/restaurar")
def restaurar_colaborador(item: ColaboradorExcluir) -> Dict[str, Any]:
    if not db.restaurar_colaborador(_chave_exclusao_valida(item.chave)):
        raise HTTPException(status_code=404, detail="Colaborador não está entre os excluídos.")
    return {"ok": True}


@app.post("/api/depara/colaboradores/limpar")
def limpar_classificacoes(item: CpfsLimpar) -> Dict[str, Any]:
    return {"ok": True, "removidos": db.remover_classificacoes(item.cpfs)}


@app.post("/api/depara/colaboradores/classificar")
def classificar_colaboradores(itens: List[Classificacao]) -> Dict[str, Any]:
    """Salva o item/serviço de cada colaborador. Cada opção precisa existir no planejamento da obra na UAU;
    descrições vêm da UAU, não do navegador."""
    validos = []
    for c in itens:
        plano = uau.planejamento_obra(c.empresa_erp, c.obra_erp)
        vinculo = next((v for v in plano["vinculos"] if v["codigo"] == c.insumo.strip().upper()), None)
        linha = vinculo and next((l for l in vinculo["linhas"] if (l["produto"], l["contrato"], l["item"], l["servico"])
                                  == (c.produto, c.contrato, c.item, c.servico)), None)
        if not linha:
            raise HTTPException(status_code=400, detail=f"Item {c.item} não existe para o vínculo {c.insumo} "
                                                         f"no planejamento da obra {c.obra_erp} na UAU.")
        obra = next((o for o in uau.consultar("obras", {"empresa": c.empresa_erp}) if o.get("Cod_obr") == c.obra_erp), {})
        validos.append({**c.model_dump(), "insumo": vinculo["codigo"], "descricao_servico": linha["descricao_servico"],
                        "descricao_obra": obra.get("Descr_obr")})
    db.salvar_classificacoes(validos)
    return {"ok": True, "salvos": len(validos)}


@app.delete("/api/depara/obras/{cod_empresa}/{centro_chave}")
def remover_obra(cod_empresa: int, centro_chave: str) -> Dict[str, Any]:
    if not db.remover_depara_obra(cod_empresa, centro_chave):
        raise HTTPException(status_code=404, detail="Vínculo não encontrado.")
    return {"ok": True}


@app.get("/api/depara/cargos")
def listar_cargos() -> List[Dict[str, Any]]:
    return db.listar_depara_cargos()


@app.post("/api/depara/cargos", status_code=201)
def salvar_cargo(item: CargoDePara) -> Dict[str, Any]:
    uau.validar_vinculo(item.empresa_erp, item.obra_erp, item.insumo)
    db.salvar_depara_cargo(item.empresa_erp, item.cargo, item.obra_erp, item.insumo.strip().upper(), item.item)
    return {"ok": True}


@app.delete("/api/depara/cargos/{id_registro}")
def remover_cargo(id_registro: int) -> Dict[str, Any]:
    if not db.remover_depara_cargo(id_registro):
        raise HTTPException(status_code=404, detail="Vínculo não encontrado.")
    return {"ok": True}


@app.post("/api/depara/importar")
async def importar_depara(arquivo: UploadFile = File(...)) -> Dict[str, Any]:
    caminho = servico.salvar_upload(arquivo, TEMP_DIR)
    try:
        return {"importado": servico.importar_depara(caminho)}
    finally:
        caminho.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Lotes de importação
# ---------------------------------------------------------------------------
@app.post("/api/lotes", status_code=201)
async def criar_lote(empregados: List[UploadFile] = File(default=[]), liquidos: List[UploadFile] = File(default=[]),
                     consignado: List[UploadFile] = File(default=[]),
                     beneficio: List[UploadFile] = File(default=[]),
                     marka: List[UploadFile] = File(default=[]),
                     miraus: List[UploadFile] = File(default=[])) -> Dict[str, Any]:
    """Um ou mais arquivos de Empregados e de Relatório de Líquidos (ex.: um de cada por empresa) — o tipo
    (salário, adiantamento ou 13º) é escolhido depois, no topo da IMPORTAÇÃO —, PDFs de consignado,
    planilhas de benefício admissional, PDFs do Extrato Mensal da Contabilidade Marka ou do Líquido da Folha
    da Contabilidade Miraus."""
    caminhos_emp = [servico.salvar_upload(a, TEMP_DIR) for a in empregados]
    caminhos_liq = [servico.salvar_upload(a, TEMP_DIR) for a in liquidos]
    caminhos_cons = [servico.salvar_upload(a, TEMP_DIR) for a in consignado]
    caminhos_ben = [servico.salvar_upload(a, TEMP_DIR) for a in beneficio]
    caminhos_marka = [servico.salvar_upload(a, TEMP_DIR) for a in marka]
    caminhos_miraus = [servico.salvar_upload(a, TEMP_DIR) for a in miraus]
    try:
        nomes = {"empregados": [a.filename for a in empregados], "liquidos": [a.filename for a in liquidos],
                 "consignado": [a.filename for a in consignado], "beneficio": [a.filename for a in beneficio],
                 "marka": [a.filename for a in marka], "miraus": [a.filename for a in miraus]}
        return servico.criar_lote(caminhos_emp, caminhos_liq, nomes, caminhos_cons, caminhos_ben, caminhos_marka,
                                  caminhos_miraus)
    finally:
        for caminho in caminhos_emp + caminhos_liq + caminhos_cons + caminhos_ben + caminhos_marka + caminhos_miraus:
            caminho.unlink(missing_ok=True)


@app.get("/api/lotes/{id_lote}")
def consultar_lote(id_lote: str) -> Dict[str, Any]:
    resultado = servico.consultar_lote(id_lote)
    if resultado is None:
        raise HTTPException(status_code=404, detail="Lote não encontrado.")
    return resultado


class TipoLote(BaseModel):
    tipo: str


@app.put("/api/lotes/{id_lote}/tipo")
def definir_tipo_lote(id_lote: str, dados: TipoLote) -> Dict[str, Any]:
    """'salario' (Pagamento de Salários, IS00152) ou 'adiantamento' (Pagamento de Adiantamento, IS00153)."""
    return servico.definir_tipo_lote(id_lote, dados.tipo)


@app.post("/api/lotes/{id_lote}/gravar")
def gravar_lote(id_lote: str) -> Dict[str, Any]:
    return servico.gravar_lote(id_lote)


# ---------------------------------------------------------------------------
# IMPORTAÇÃO ENCARGOS
# ---------------------------------------------------------------------------
@app.get("/api/encargos")
def consultar_encargos() -> Dict[str, Any]:
    return servico.consultar_encargos()


@app.get("/api/encargos/saldo-planejamento")
def saldo_encargos(atualizar: str = "") -> Dict[str, Any]:
    """Sinal de saldo do planejamento das linhas de encargos na tela de IMPORTAÇÃO ENCARGOS (atualizar=1 relê
    o planejamento na UAU, ex.: depois de inserir verba)."""
    return servico.saldo_dos_encargos(atualizar == "1")


@app.get("/api/lotes/{id_lote}/saldo-planejamento")
def saldo_lote(id_lote: str, atualizar: str = "") -> Dict[str, Any]:
    """Sinal de saldo do planejamento das linhas desta importação, com os vínculos sem verba (atualizar=1 relê
    o planejamento na UAU)."""
    return servico.saldo_do_lote(id_lote, atualizar == "1")


@app.post("/api/encargos/gravar")
def gravar_encargos() -> Dict[str, Any]:
    return servico.gravar_encargos()


@app.get("/api/encargos/guias")
def guias_encargos() -> Dict[str, Any]:
    """Um quadro por empresa: opções de base de rateio (salários gravados dela), base escolhida e guias."""
    return servico.guias_para_preenchimento()


class PagamentoGuia(BaseModel):
    vencimento: str = ""            # AAAA-MM-DD
    forma: str = ""                 # "barras" | "pix" | ""
    codigo: str = Field(default="", max_length=600)


class GuiasEncargos(BaseModel):
    bases: Dict[str, int]
    guias: Dict[str, Dict[str, float]]
    pagamentos: Optional[Dict[str, Dict[str, PagamentoGuia]]] = None


@app.put("/api/encargos/guias")
def salvar_guias(dados: GuiasEncargos) -> Dict[str, Any]:
    if any(v < 0 for valores in dados.guias.values() for v in valores.values()):
        raise HTTPException(status_code=400, detail="O valor da guia não pode ser negativo.")
    pagamentos = None if dados.pagamentos is None else \
        {emp: {enc: p.model_dump() for enc, p in g.items()} for emp, g in dados.pagamentos.items()}
    servico.salvar_guias_e_bases(dados.guias, dados.bases, pagamentos)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Histórico de importações gravadas (a extração sai sempre da gravação)
# ---------------------------------------------------------------------------
@app.get("/api/historico")
def listar_historico() -> List[Dict[str, Any]]:
    """Gravações com as empresas importadas em cada uma (código e nome na UAU), para a descrição do Histórico."""
    try:
        nomes = {int(e["Codigo_emp"]): e.get("Desc_emp") for e in uau.consultar("empresas")}
    except uau.ErroUAU:
        nomes = {}
    metas = db.listar_historico()
    empresas = db.empresas_das_gravacoes(metas)  # do resumo, sem ler as linhas de cada gravação
    return [{**h, "empresas": [{"codigo": e, "nome": nomes.get(e) if isinstance(e, int) else None}
                               for e in empresas[h["id"]]]}
            for h in metas]


@app.get("/api/historico/{id_registro}")
def obter_historico(id_registro: int) -> Dict[str, Any]:
    registro = db.obter_historico(id_registro)
    if registro is None:
        raise HTTPException(status_code=404, detail="Gravação não encontrada.")
    return registro


@app.delete("/api/historico/{id_registro}")
def excluir_historico(id_registro: int) -> Dict[str, Any]:
    if not servico.excluir_gravacao(id_registro):
        raise HTTPException(status_code=404, detail="Gravação não encontrada.")
    return {"ok": True}


@app.get("/api/historico/{id_registro}/processos")
def situacao_processos(id_registro: int, conferir: bool = False) -> Dict[str, Any]:
    """conferir=true: antes, confere na UAU se os processos gerados ainda existem (excluído lá libera a linha)."""
    conferencia = processos.conferir_no_uau(id_registro) if conferir else None
    return {**processos.situacao(id_registro), "conferencia": conferencia}


class GerarProcessos(BaseModel):
    numeros: Optional[List[int]] = None  # vazio = lote completo; com números = só essas linhas


@app.post("/api/historico/{id_registro}/processos")
def gerar_processos(id_registro: int, dados: Optional[GerarProcessos] = None) -> Dict[str, Any]:
    """Gerar Processos no UAU: envia em segundo plano as linhas 100% OK ainda sem processo
    (todas da gravação ou só as linhas informadas)."""
    return processos.iniciar(id_registro, dados.numeros if dados else None)


@app.post("/api/historico/{id_registro}/processos/proxima")
def proxima_linha_processo(id_registro: int) -> Dict[str, Any]:
    """Versão publicada (passo a passo): envia a próxima linha da fila e devolve a situação. A tela chama em sequência."""
    return processos.proxima_linha(id_registro)


@app.delete("/api/historico/{id_registro}/processos/envio")
def cancelar_envio_processos(id_registro: int) -> Dict[str, Any]:
    """Passo a passo: desiste das linhas que ainda não foram enviadas (continuam pendentes)."""
    return processos.cancelar_envio(id_registro)


@app.get("/api/historico/{id_registro}/processos/{numero}/previa")
def previa_processo(id_registro: int, numero: int) -> Dict[str, Any]:
    """O corpo que será enviado ao GerarProcesso para uma linha (para conferência; não envia nada)."""
    registro = db.obter_historico(id_registro)
    linha = next((l for l in (registro or {}).get("linhas", []) if l.get("NUMERO") == numero and l.get("_ok")), None)
    if linha is None:
        raise HTTPException(status_code=404, detail="Linha 100% OK não encontrada nesta gravação.")
    if db.obter_processos_uau().get("rota") == "xml":
        from xml.dom import minidom
        xml = processos.montar_xml(linha, numero, processos.lote_da_linha(id_registro, numero))
        return {"rota": "Integração XML — ProcessoPagamento/IntegrarProcessoPagamentoUAUWS (igual à customização)",
                "xml_proc": minidom.parseString(xml).toprettyxml(indent="  ")}
    try:
        caps = processos.caps_das_linhas([linha])
    except processos.ProcessoRecusado:
        caps = {}  # sem UAU a prévia sai sem o CAP; o envio confere de novo antes de mandar
    if db.obter_processos_uau().get("rota") == "somente_gerarprocesso":
        cfg = db.obter_processos_uau()
        teste = str(cfg.get("numero_nota_teste") or "").strip()
        try:
            existentes = sorted(processos.numeros_documentos(int(linha["EMPRESA"]), int(linha["CODIGOFORNECEDOR"])))
        except uau.ErroUAU:
            existentes = None
        exemplo = teste or processos.sortear_numero_nota(set(existentes or []))
        corpo = processos.montar_processo_modelo(linha, cfg, caps, exemplo)
        return {"rota": "Somente ProcessoPagamento/GerarProcesso — uma chamada, nenhuma outra API de escrita",
                "como_ler": "Corpo completo no modelo ProcessoPagamento (+ TipoItem, ControlarEstoque, AcompanhaEntrega e "
                            "VinculoPL, obrigatórios do envio). Valor preenchido = enviado; null = em branco (não vai no "
                            "envio). NumeroDocumentofiscal: " + ("valor de teste dos Parâmetros" if teste else
                            "sorteado (1–99) entre os que o colaborador ainda não tem; no envio é sorteado de novo"),
                "documentos_que_o_colaborador_ja_tem (empresa / fornecedor, OU R/O)": {
                    "empresa": linha["EMPRESA"], "fornecedor": linha["CODIGOFORNECEDOR"], "numeros": existentes},
                "GerarProcesso": processos.corpo_completo(corpo, processos.esqueleto_modelo_processo())}
    numero_processo = (db.processos_da_gravacao(id_registro).get(numero) or {}).get("numero_processo") or 0
    observacao = processos.montar_observacao(linha, numero_processo)
    if not numero_processo:  # ainda não gerado: o número vem da resposta do GerarProcesso
        observacao["Numero"] = "(número devolvido pelo GerarProcesso)"
    teste = str(db.obter_processos_uau().get("numero_nota_teste") or "").strip()
    processo = processos.montar_processo(linha, db.obter_processos_uau(), caps, teste or None)
    cfg = db.obter_processos_uau()
    nota = processos.montar_nota_fiscal(linha, numero_processo, teste or "(aleatório 1–99, que o colaborador ainda não tem no UAU)",
                                        str(cfg.get("aplicacao_teste") or "").strip() or None)
    if not numero_processo:
        nota["NumeroProcesso"] = "(número devolvido pelo GerarProcesso)"
    return {"1. GerarProcesso": processo,
            "2. GerarNotaFiscal (cria o Doc. fiscal no processo)": nota,
            "3. ManutencaoProcesso (observação e Operação = 1 Provisionado)": observacao}


class ResolverProcesso(BaseModel):
    numero_processo: Optional[int] = None


@app.put("/api/historico/{id_registro}/processos/{numero}")
def resolver_processo(id_registro: int, numero: int, dados: ResolverProcesso) -> Dict[str, Any]:
    return processos.resolver_interrompida(id_registro, numero, dados.numero_processo)


class ProcessosUau(BaseModel):
    liberado: bool = False
    rota: str = "gerarprocesso"
    numero_nota_teste: str = ""
    aplicacao_teste: str = ""


@app.get("/api/configuracoes/processos-uau")
def obter_processos_uau() -> Dict[str, Any]:
    return db.obter_processos_uau()


@app.put("/api/configuracoes/processos-uau")
def salvar_processos_uau(dados: ProcessosUau, request: Request) -> Dict[str, Any]:
    if dados.rota not in ROTAS_PROCESSO:
        raise HTTPException(status_code=400, detail="Rota de envio inválida.")
    if dados.liberado != bool(db.obter_processos_uau().get("liberado")):
        acesso.exige_admin(request.state.usuario, "liberar ou travar o envio à UAU")
    db.salvar_processos_uau({"liberado": dados.liberado, "rota": dados.rota,
                             "numero_nota_teste": dados.numero_nota_teste.strip(),
                             "aplicacao_teste": dados.aplicacao_teste.strip()})
    return {"ok": True}


class ContaEmpresa(BaseModel):
    banco: str = Field(default="", max_length=10)
    conta: str = Field(default="", max_length=30)


@app.get("/api/configuracoes/contas-empresas")
def obter_contas_empresas() -> Dict[str, Any]:
    """Banco e conta pagadora por empresa UAU, mais as empresas usadas nas importações (para listar as que faltam)."""
    contas = db.obter_contas_empresas()
    usadas = set(db.empresas_erp_do_depara()) | {MARKA["empresa_erp"], MIRAUS["empresa_erp"]}
    usadas |= {int(e) for e in contas if str(e).isdigit()}
    return {"contas": contas, "empresas": sorted(usadas)}


@app.put("/api/configuracoes/contas-empresas")
def salvar_contas_empresas(contas: Dict[str, ContaEmpresa]) -> Dict[str, Any]:
    if any(not str(e).isdigit() for e in contas):
        raise HTTPException(status_code=400, detail="Empresa inválida (use o código numérico da empresa no UAU).")
    db.salvar_contas_empresas({e: c.model_dump() if hasattr(c, "model_dump") else c.dict() for e, c in contas.items()})
    return {"ok": True, "contas": db.obter_contas_empresas()}


@app.get("/api/validacoes/saldo-planejamento")
def saldo_planejamento(ids: str = "", atualizar: str = "") -> Dict[str, Any]:
    """Saldo do planejamento (UAU, mês do MESPL) x linhas das gravações que ainda vão virar processo.
    ids: gravações consideradas, separadas por vírgula (vazio = todas); atualizar=1 relê o planejamento na UAU."""
    escolhidas = [int(i) for i in ids.split(",") if i.strip().isdigit()]
    return servico.saldo_planejamento(escolhidas or None, atualizar == "1")


@app.get("/api/historico/{id_registro}/saldo-planejamento")
def saldo_da_gravacao(id_registro: int, numeros: str = "") -> Dict[str, Any]:
    """Conferência de saldo antes do Gerar Processos: só as linhas desta gravação ainda sem processo
    (numeros = só essas linhas, separadas por vírgula)."""
    return servico.saldo_da_gravacao(id_registro, [int(n) for n in numeros.split(",") if n.strip().isdigit()] or None)


@app.get("/api/historico/{id_registro}/resumo")
def resumo_historico(id_registro: int) -> Dict[str, Any]:
    resumo = servico.resumo_historico(id_registro)
    if resumo is None:
        raise HTTPException(status_code=404, detail="Gravação não encontrada.")
    return resumo


@app.get("/api/historico/{id_registro}/importacao.xlsx")
def extrair_historico(id_registro: int) -> FileResponse:
    arquivo = servico.arquivo_do_historico(id_registro)
    return FileResponse(arquivo, filename=arquivo.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------------------
# Informações ERP (API UAU, somente consulta)
# ---------------------------------------------------------------------------
@app.get("/api/uau/teste")
def testar_uau() -> Dict[str, Any]:
    uau.testar_conexao()
    return {"ok": True, "mensagem": "Conexão com a UAU realizada."}


@app.post("/api/uau/atualizar")
def atualizar_dados_uau() -> Dict[str, Any]:
    """"Atualizar dados da UAU": descarta o que estava guardado (planejamento, obras, pessoas, CAP) para as próximas
    telas lerem a UAU de novo — por exemplo, depois de inserir um vínculo no planejamento da obra."""
    uau.esquecer_cache()
    return {"ok": True}


@app.get("/api/uau/planejamento-obra")
def planejamento_obra_uau(empresa: int, obra: str, atualizar: str = "") -> Dict[str, Any]:
    return uau.planejamento_obra(empresa, obra, atualizar == "1")


@app.get("/api/uau/planejamento-obras")
def planejamento_obras_uau(obras: str) -> Dict[str, Any]:
    """Planejamento de várias obras numa chamada só (obras = "empresa|obra,empresa|obra"), consultadas em paralelo
    aqui no servidor. O navegador abre só 6 conexões por vez: uma chamada por obra fazia as telas esperarem em fila.
    Cada obra devolve o planejamento ou {"erro": mensagem}."""
    pedidos = []
    for par in dict.fromkeys(p.strip() for p in obras.split(",") if p.strip()):
        empresa, _, obra = par.partition("|")
        if not empresa.strip().isdigit() or not obra.strip():
            raise HTTPException(status_code=400, detail=f"Obra inválida: {par} (use empresa|obra).")
        pedidos.append((par, int(empresa), obra.strip()))

    def ler(pedido):
        par, empresa, obra = pedido
        try:
            return par, uau.planejamento_obra(empresa, obra)
        except uau.ErroUAU as erro:
            return par, {"erro": str(erro)}

    return dict(uau.em_paralelo_com_contexto(ler, pedidos, max_workers=8))


@app.get("/api/uau/obras")
def obras_uau(atualizar: str = "") -> List[Dict[str, Any]]:
    """Obras ativas de todas as empresas numa chamada só (a tela separa por Empresa_obr). Antes era uma chamada
    por empresa, e na Vercel cada chamada pode abrir uma instância nova. atualizar=1 lê de novo na UAU."""
    return uau.todas_as_obras(atualizar == "1")


@app.get("/api/uau/renovar")
def renovar_uau(chaves: str) -> Dict[str, Any]:
    """Atualiza o cache das consultas que a tela recebeu vencidas (cabeçalho X-Uau-Renovar). A tela não espera."""
    return {"renovadas": uau.renovar(chaves)}


@app.get("/api/uau/consultas/{nome}")
def consultar_uau(nome: str, request: Request) -> List[Dict[str, Any]]:
    if nome not in uau.CONSULTAS:
        raise HTTPException(status_code=404, detail="Consulta desconhecida.")
    parametros = dict(request.query_params)
    atualizar = parametros.pop("atualizar", "") == "1"
    return uau.consultar(nome, parametros, atualizar=atualizar)


# Interface estática (index.html, css, js, assets) na raiz.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
