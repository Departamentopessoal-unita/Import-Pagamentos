// Interface da Importação de Pagamentos (ERP UAU) — vanilla JS, sem dependências.
// Todo conteúdo vindo da API passa por esc() antes de ser colocado no HTML.

const app = document.getElementById("app");
const toastEl = document.getElementById("toast");
const LOTE_KEY = "importacao.ultimoLote";

const moeda = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const numero = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const inteiro = new Intl.NumberFormat("pt-BR");

const ROTULOS_PENDENCIA = {
  UAU_PESSOAS_INDISPONIVEL: "Colaboradores da UAU não consultados (sem conexão)",
  DEPARA_EMPRESA: "Empresa sem DE/PARA",
  DEPARA_OBRA: "Centro de custo sem obra no DE/PARA",
  DEPARA_CARGO: "Cargo sem vínculo de planejamento",
  ITEM_NAO_DEFINIDO: "Colaborador sem item de planejamento",
  SEM_CONTABIL: "CPF do líquido sem colaborador cadastrado",
  SEM_CADASTRO_ERP: "CPF sem cadastro na UAU",
  CPF_CONFLITO_ERP: "CPF com códigos conflitantes na UAU",
  LIQUIDO_DUPLICADO: "CPF repetido no Relatório de Líquidos",
  ESTAGIARIO_VALOR_MENOR_QUE_VT: "Estagiário com líquido menor ou igual ao VT",
  TIPO_DIVERGENTE_ARQUIVO: "Tipo escolhido diferente do informado no arquivo",
  GUIA_SEM_SALARIO: "Guia de empresa sem salários no mês de peso",
  GUIA_SEM_VENCIMENTO: "Guia sem data de vencimento",
  GUIA_VENCIDA: "Guia com vencimento já passado",
  SALARIO_SEM_EMPRESA: "Salários sem empresa fora do rateio",
  VALOR_ZERO: "Valor zerado (não importado)",
  CENTRO_CUSTO_DIVERGENTE: "Centro de custo divergente",
  SEM_LIQUIDO: "Ativos sem valor no líquido",
  PREENCHIMENTO_VENCIMENTO: "Vencimento não informado (Preenchimentos)",
  PREENCHIMENTO_MES_REFERENCIA: "Mês de referência não informado (Preenchimentos)",
  PREENCHIMENTO_MES_PLANEJAMENTO: "Mês de planejamento não informado (Preenchimentos)",
  PREENCHIMENTO_TIPO_CODIGO: "Tipo de lançamento não informado (Preenchimentos)",
  PREENCHIMENTO_OBSERVACAO: "Observação não informada (Preenchimentos)",
  VENCIMENTO_PASSADO: "Vencimento já passou (não se lança pagamento vencido)",
  BENEFICIO_REPETIDO: "Benefício repetido para o mesmo CPF",
  OBRA_UAU_INVALIDA: "Obra da planilha fora das obras ativas no UAU",
  FUNCAO_VAZIA: "Linha da planilha sem função",
  OBRA_COLABORADOR: "Colaborador da Marka sem obra",
  VINCULO_COLABORADOR: "Colaborador sem vínculo de planejamento (Marka ou obra alterada manualmente)",
  OBRA_MANUAL: "Obra alterada manualmente na aba Colaboradores",
  AVULSO_INCOMPLETO: "Colaborador fora do Empregados sem empresa, obra ou vínculo",
  BANCO_CONTA_EMPRESA: "Empresa sem banco e conta (Parâmetros)",
  BENEFICIO_DESTINO: "Empresa/obra da planilha de benefícios sem destino no UAU",
  BENEFICIO_VINCULO: "Obra sem vínculo de benefícios definido",
  ENCARGO_SEM_VINCULO: "Obra/composição sem o vínculo do encargo no planejamento (IP00641 / IP00642)",
  BOLETO_VENCIMENTO_ANTERIOR: "Código de barras vence antes do vencimento da guia (o UAU recusa)",
};
const ROTA_DE_PARA = {
  BENEFICIO_DESTINO: "#/preenchimentos/beneficios", BENEFICIO_VINCULO: "#/preenchimentos/beneficios",
  DEPARA_EMPRESA: "#/preenchimentos/empresas", DEPARA_OBRA: "#/preenchimentos/obras", DEPARA_CARGO: "#/preenchimentos/cargos",
  ITEM_NAO_DEFINIDO: "#/preenchimentos/colaboradores", OBRA_COLABORADOR: "#/preenchimentos/colaboradores",
  VINCULO_COLABORADOR: "#/preenchimentos/colaboradores", SEM_CONTABIL: "#/preenchimentos/colaboradores",
  AVULSO_INCOMPLETO: "#/preenchimentos/colaboradores", OBRA_MANUAL: "#/preenchimentos/colaboradores",
};

// De onde vem cada coluna da IMPORTAÇÃO (legenda da tela). Colunas fora da lista ficam vazias no modelo.
const ORIGEM_COLUNAS = [
  ["NUMERO", "Sistema", "Sequência 1..N, uma linha por valor a pagar do Relatório de Líquidos."],
  ["EMPRESA", "DE/PARA", "Empresa UAU da empresa contábil (Tabelas › Empresa / Obra)."],
  ["OBRA", "DE/PARA", "Obra UAU do centro de custo do colaborador (Tabelas › Obra)."],
  ["CODIGOFORNECEDOR", "UAU (API)", "Código da pessoa na UAU, pelo CPF do colaborador. Consignado: sempre 441."],
  ["VENCIMENTO", "Preenchimentos", "Data de vencimento informada na aba Preenchimentos."],
  ["NOMINALCHEQUE", "UAU (API)", "Nome da pessoa na UAU, pelo CPF. Consignado: sempre CAIXA ECONOMICA FEDERAL."],
  ["ITEMPROCESSO", "Importação", "Tipo escolhido no topo da IMPORTAÇÃO: Salários IS00152 / Adiantamento IS00153 / 13º Salário IS01708 / Consignado IS03041. Estagiários no salário: bolsa auxílio e vale-transporte; CPFs com código próprio (pró-labore) em Parâmetros."],
  ["VALOR", "Contabilidade", "Valor líquido do Relatório de Líquidos, pelo CPF. Estagiários: duas linhas, líquido − VT e VT. Consignado: soma dos contratos do CPF no PDF."],
  ["ITEMPL", "Classificação", "Item do planejamento do colaborador (Tabelas › Colaboradores)."],
  ["MESPL", "Preenchimentos", "Mês de planejamento informado na aba Preenchimentos."],
  ["PRODUTO", "Classificação", "Produto do planejamento da obra na UAU."],
  ["CONTRATO", "Classificação", "Contrato do planejamento da obra na UAU."],
  ["INSUMO", "DE/PARA", "Vínculo de planejamento do cargo na obra (Tabelas › Cargo)."],
  ["SERVICO", "Classificação", "Serviço do item do planejamento (Tabelas › Colaboradores)."],
  ["OBSERVPAGAMENTO", "Preenchimentos", "Observação informada na aba Preenchimentos."],
  ["GERARDOCFISCAL", "Fixo", "Sempre 1."],
  ["ESPECIEDOC", "Fixo", "Sempre \"ou\"."],
  ["DTDOCFISCAL", "Preenchimentos", "Último dia do mês de referência."],
  ["COMENTARIOPUBLICO", "Preenchimentos + UAU", "Observação + \" - \" + descrição da obra na UAU."],
  ["TIPOEMISSAO", "Contabilidade", "\"Débito C/C\" quando o Nome Banco do Empregados contém ITAU; os demais, \"Débito Eletrônico\" (salários, adiantamento, 13º e benefício admissional). Consignado: em branco."],
  ["BANCO / CONTA", "Parâmetros", "Banco e conta pagadora da empresa UAU (Parâmetros › Banco e conta por empresa). Sem cadastro: em branco, com aviso."],
];

// IMPORTAÇÃO do benefício admissional: uma linha por lançamento da planilha enviada pelos usuários.
const ORIGEM_BENEFICIO = [
  ["NUMERO", "Sistema", "Sequência 1..N, uma linha por lançamento da planilha de benefício admissional."],
  ["EMPRESA / OBRA", "DE/PARA", "Empresa e obra da aba LANÇAMENTO (pelo nome) ligadas à empresa/obra do UAU em Preenchimentos › Benefícios."],
  ["CODIGOFORNECEDOR / NOMINALCHEQUE", "UAU (API)", "Pessoa do colaborador na UAU, pelo CPF."],
  ["ITEMPROCESSO", "Fixo", "IS01715 (benefício admissional), sempre."],
  ["VALOR", "Planilha", "Coluna Valor da aba LANÇAMENTO, em centavos."],
  ["INSUMO / ITEMPL / SERVICO / PRODUTO / CONTRATO", "Planejamento", "Vínculo de benefícios do planejamento da obra (automático quando é um só; senão, escolhido em Preenchimentos › Benefícios)."],
  ["VENCIMENTO / OBSERVPAGAMENTO", "Importação", "Informados no quadro do topo da IMPORTAÇÃO."],
  ["MESPL", "Parâmetros", "Mês de planejamento."],
  ["DTDOCFISCAL", "Importação", "Último dia do mês de referência."],
  ["GERARDOCFISCAL / ESPECIEDOC", "Fixo", "1 e \"ou\"."],
  ["COMENTARIOPUBLICO", "Importação + UAU", "Observação + \" - \" + descrição da obra na UAU."],
  ["TIPOEMISSAO", "Contabilidade", "\"Débito C/C\" quando o Nome Banco do último Empregados contém ITAU; os demais, \"Débito Eletrônico\"."],
  ["BANCO / CONTA", "Parâmetros", "Banco e conta pagadora da empresa UAU (Parâmetros › Banco e conta por empresa). Sem cadastro: em branco, com aviso."],
];

// IMPORTAÇÃO ENCARGOS: guia por empresa rateada pelos salários da IMPORTAÇÃO do mês.
const ORIGEM_ENCARGOS = [
  ["NUMERO", "Sistema", "Sequência 1..N das linhas de rateio."],
  ["EMPRESA", "Preenchimentos", "Empresa UAU da guia (aba Preenchimentos)."],
  ["OBRA", "Rateio", "Mesmas obras dos salários da empresa na IMPORTAÇÃO."],
  ["INSUMO", "Encargo", "FGTS, IRRF e INSS: IP00641 (Encargos sobre folha de pagamento). SINTRACON, SECONCI e Seguro de Vida (PASI): IP00642 (Sindicato/Seconsi referente à folha)."],
  ["ITEMPL / SERVICO / PRODUTO / CONTRATO", "Planejamento", "Linha desse vínculo no planejamento da obra. DHOH, JDHO e DHO: a da mesma composição (serviço) da função do colaborador. Sem o vínculo ou a composição: linha incompleta e sinalizada."],
  ["CODIGOFORNECEDOR", "Encargo", "Fornecedor do encargo (INSS 3, FGTS 441, IRRF 154, Seguro de Vida 6871, SINTRACON 274, SECONCI 1000)."],
  ["NOMINALCHEQUE", "Encargo", "Nome do fornecedor do encargo."],
  ["ITEMPROCESSO", "Encargo", "INSS TR00004, FGTS TR00013, IRRF TR00005, Seguro de Vida IS00178, SINTRACON TR00010, SECONCI IS01692."],
  ["VALOR", "Rateio", "Valor da guia × (salário do destino ÷ salário total da empresa). A soma fecha a guia no centavo."],
  ["VENCIMENTO", "Guias de encargos", "Vencimento de cada guia (empresa × encargo), no campo de data abaixo do valor da guia."],
  ["CODIGOBARRAS / Pix", "Guias de encargos", "Código de barras (coluna CODIGOBARRAS) ou Pix copia e cola da guia: vão na parcela do processo no UAU (CodigoDeBarras / PixCopiaCola)."],
  ["TIPOEMISSAO", "Guias de encargos", "\"Débito Eletrônico\" quando a guia é paga por código de barras (o UAU exige); demais, em branco."],
  ["FORMAPAGAMENTO / TIPOPAGAMENTO", "Código de barras", "Automático pelo código: forma 30 (boleto do Itaú, começa com 341), 31 (outro banco) ou 13 (guia de arrecadação, começa com 8); tipo de pagamento 20."],
  ["MESPL", "Preenchimentos", "Mesmo dos salários (aba Preenchimentos)."],
  ["OBSERVPAGAMENTO", "Preenchimentos", "Encargo + \" - \" + observação."],
  ["GERARDOCFISCAL / ESPECIEDOC", "Fixo", "1 e \"ou\"."],
  ["DTDOCFISCAL", "Preenchimentos", "Último dia do mês de referência."],
  ["COMENTARIOPUBLICO", "Preenchimentos + UAU", "Encargo + observação + descrição da obra."],
];

// ---------------------------------------------------------------- utilidades
function esc(valor) {
  return String(valor ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function dataBr(iso) {
  if (!iso) return "";
  const [a, m, d] = String(iso).slice(0, 10).split("-");
  return `${d}/${m}/${a}`;
}

function formatarCelula(coluna, valor) {
  if (valor === null || valor === undefined || valor === "") return "";
  if (["VENCIMENTO", "MESPL", "DTDOCFISCAL"].includes(coluna)) return dataBr(valor);
  if (coluna === "VALOR") return numero.format(valor);
  return String(valor);
}

function cpfMascarado(cpf) {
  return cpf ? `***.${cpf.slice(3, 6)}.${cpf.slice(6, 9)}-**` : "";
}

function mesParaObservacao(mesIso) {
  if (!mesIso) return "";
  const [a, m] = mesIso.split("-");
  return `FOPAG ${m}/${a}`;
}

function mesAnterior() {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function toast(mensagem, erro = false) {
  toastEl.textContent = mensagem;
  toastEl.classList.toggle("toast--erro", erro);
  toastEl.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (toastEl.hidden = true), 4500);
}

// ---------------------------------------------------------------- login (conta Microsoft)
// No computador local o servidor diz que o login está desligado e nada disto aparece. Na versão publicada, quem
// cuida do login é o servidor e ele confere o papel a cada chamada. O sistema roda dentro de um iframe no portal:
// o login abre numa janela pop-up, que devolve a sessão assinada pelo postMessage. Como dentro do iframe o cookie
// costuma ser bloqueado (cookie de terceiros), a sessão fica nesta aba (sessionStorage) e vai no cabeçalho
// Authorization; aberto direto no navegador, o cookie HttpOnly também vale. Toda chamada leva X-Requested-With.
const SESSAO_KEY = "importacao.sessao.microsoft";
const auth = { ativo: false, usuario: null, sessao: null };
const CABECALHO_SISTEMA = { "X-Requested-With": "importacao" };
try { localStorage.removeItem("importacao.sessao"); } catch (_) { /* tokens do login antigo (Supabase) */ }
try { auth.sessao = sessionStorage.getItem(SESSAO_KEY); } catch (_) { /* sem armazenamento: só o cookie */ }

function guardarSessao(valor) {
  auth.sessao = valor || null;
  try { valor ? sessionStorage.setItem(SESSAO_KEY, valor) : sessionStorage.removeItem(SESSAO_KEY); } catch (_) { /* idem */ }
}
function cabecalhosDeLogin() {
  return { ...CABECALHO_SISTEMA, ...(auth.sessao ? { Authorization: `Bearer ${auth.sessao}` } : {}) };
}

// Barra fina no topo enquanto houver chamada em andamento: a tela nunca fica parada sem sinal de que está carregando.
let chamadasEmAndamento = 0;
function marcarCarregando(delta) {
  chamadasEmAndamento = Math.max(0, chamadasEmAndamento + delta);
  document.body.classList.toggle("is-carregando", chamadasEmAndamento > 0);
}

// Dados da UAU guardados e vencidos: o servidor respondeu com eles (sem a tela esperar a UAU) e pediu, no cabeçalho
// X-Uau-Renovar, que a tela peça a atualização numa chamada à parte. Ninguém espera essa chamada.
const renovacoesPedidas = new Map();
function pedirRenovacaoUau(valor) {
  const agora = Date.now();
  if ((renovacoesPedidas.get(valor) || 0) > agora - 120_000) return;
  renovacoesPedidas.set(valor, agora);
  api(`/api/uau/renovar?chaves=${encodeURIComponent(valor)}`, { semIndicador: true }).catch(() => {});
}

async function api(caminho, opcoes = {}) {
  const { semIndicador, ...opcoesFetch } = opcoes;
  opcoes = opcoesFetch;
  opcoes = { ...opcoes, headers: { ...(opcoes.headers || {}), ...cabecalhosDeLogin() } };
  if (!semIndicador) marcarCarregando(1);
  let resposta;
  try {
    resposta = await fetch(caminho, opcoes);
  } finally {
    if (!semIndicador) marcarCarregando(-1);
  }
  const renovar = resposta.headers.get("X-Uau-Renovar");
  if (renovar) pedirRenovacaoUau(renovar);
  if (resposta.status === 401 && auth.ativo) {
    guardarSessao(null);
    mostrarLogin("Sua sessão terminou. Entre de novo.");
    throw new Error("Entre de novo para continuar.");
  }
  if (!resposta.ok) {
    let detalhe = `Erro ${resposta.status}`;
    try {
      const corpo = await resposta.json();
      if (typeof corpo.detail === "string") detalhe = corpo.detail;
      else if (Array.isArray(corpo.detail)) detalhe = corpo.detail.map((d) => d.msg).join("; ");
    } catch (_) { /* sem JSON */ }
    throw new Error(detalhe);
  }
  return resposta.json();
}

const JSON_HEADERS = { "Content-Type": "application/json" };

// Altura real da barra superior (ela cresce quando as abas quebram linha): usada pelos cabeçalhos presos no topo.
(() => {
  const topo = document.querySelector(".topbar");
  if (!topo) return;
  const medir = () => document.documentElement.style.setProperty("--altura-topo", `${topo.offsetHeight}px`);
  medir();
  if (window.ResizeObserver) new ResizeObserver(medir).observe(topo);
})();

function loteSalvo() {
  try { return localStorage.getItem(LOTE_KEY); } catch (_) { return null; }
}
function salvarLoteId(id) {
  try { id ? localStorage.setItem(LOTE_KEY, id) : localStorage.removeItem(LOTE_KEY); } catch (_) { /* privado */ }
}

function irPara(hash) {
  if (location.hash === hash) rotear();
  else location.hash = hash;
}

// ---------------------------------------------------------------- roteamento
let colunasImportacao = [];

// Hash da tela aberta, para voltar a ela quando o usuário desiste de sair com alterações não gravadas.
let hashAtual = location.hash;
let voltandoHash = false;

async function rotear() {
  if (voltandoHash) { voltandoHash = false; return; }
  if (location.hash !== hashAtual && temAlteracoes()
      && !window.confirm("Há alterações não gravadas nesta tela.\n\nOK = sair sem gravar\nCancelar = voltar e clicar em Gravar")) {
    voltandoHash = true;
    location.hash = hashAtual;
    return;
  }
  rascunhoAtual = null;
  hashAtual = location.hash;
  listaSugestoes.hidden = true;
  const [rota, sub, extra] = location.hash.replace(/^#\//, "").split("/");
  // Endereços antigos continuam funcionando: redirecionam para o menu novo.
  const antigos = { planilha: "#/importacao/planilha", encargos: "#/importacao/encargos", configuracoes: "#/parametros",
    informacoes: "#/arquivos", erp: "#/arquivos", tabelas: `#/preenchimentos/${sub || "empresas"}` };
  if (antigos[rota]) return irPara(antigos[rota]);
  const nome = Object.keys(VIEWS).includes(rota) ? rota : "arquivos";
  // Usuários: só o administrador, e só com o login ligado (versão publicada).
  if (nome === "usuarios" && !(auth.ativo && auth.usuario?.papel === "admin")) return irPara("#/arquivos");
  // Visualizador não envia arquivos: a tela inicial dele é o Histórico.
  if (nome === "arquivos" && document.body.dataset.papel === "visualizador") return irPara("#/historico");
  document.querySelectorAll(".nav a").forEach((a) => a.classList.toggle("is-ativa", a.dataset.rota === nome));
  app.innerHTML = `<p class="carregando">Carregando…</p>`;
  try {
    if (nome === "preenchimentos" && !SUBS_PREENCHIMENTOS.includes(sub)) return irPara("#/preenchimentos/empresas");
    if (nome === "importacao" && !["planilha", "encargos"].includes(sub)) return irPara("#/importacao/planilha");
    await VIEWS[nome](sub, extra);
    if (location.hash === hashAtual) inserirBarraUau(nome, sub);
  } catch (erro) {
    app.innerHTML = `<div class="card"><p>Não foi possível carregar a página: ${esc(erro.message)}</p></div>`;
  }
  app.focus({ preventScroll: true });
}

// "Atualizar dados da UAU": o sistema guarda por um tempo o que lê da UAU (planejamento das obras até 2 h, obras,
// pessoas). Depois de cadastrar algo no ERP (ex.: um vínculo no planejamento), este botão faz o sistema ler de novo.
const TELAS_COM_UAU = { importacao: null, validacoes: null,
  preenchimentos: ["empresas", "obras", "cargos", "colaboradores", "beneficios", "guias"] };

function inserirBarraUau(nome, sub) {
  if (!(nome in TELAS_COM_UAU) || (TELAS_COM_UAU[nome] && !TELAS_COM_UAU[nome].includes(sub))) return;
  if (document.body.dataset.papel === "visualizador" || app.querySelector(".barra-uau")) return;
  const cabecalho = app.querySelector(".pagina__cabecalho, .cabecalho-compacto");
  if (!cabecalho) return;
  const barra = document.createElement("div");
  barra.className = "barra-uau";
  barra.innerHTML = `<span>Cadastrou ou alterou algo na UAU agora (vínculo no planejamento, pessoa, obra)?
      O sistema guarda essas informações por até 2 horas.</span>
    <button class="btn btn--secondary btn--sm" type="button" data-atualizar-uau data-leitura
      title="Lê de novo na UAU o planejamento das obras, as obras, as pessoas e o CAP dos insumos">↻ Atualizar dados da UAU</button>`;
  cabecalho.after(barra);
  barra.querySelector("[data-atualizar-uau]").addEventListener("click", async (evento) => {
    const botao = evento.currentTarget;
    if (temAlteracoes() && !window.confirm("Há alterações não gravadas nesta tela. Atualizar mesmo assim (elas se perdem)?")) return;
    botao.disabled = true;
    botao.textContent = "Atualizando…";
    try {
      await api("/api/uau/atualizar", { method: "POST" });
      esquecerUauNaTela();
      rascunhoAtual = null;
      await rotear();  // a tela é montada de novo, já com a UAU relida
      toast("Dados da UAU atualizados: a tela foi conferida de novo com o que está no ERP agora.");
    } catch (erro) {
      toast(erro.message, true);
      botao.disabled = false;
      botao.textContent = "↻ Atualizar dados da UAU";
    }
  });
}

function montar(templateId) {
  app.innerHTML = "";
  app.appendChild(document.getElementById(templateId).content.cloneNode(true));
  return app.firstElementChild;
}

// Menu: Inserção de Arquivos · Preenchimentos · Importação · Validações · Histórico · Parâmetros · Usuários (admin)
const SUBS_PREENCHIMENTOS = ["empresas", "obras", "cargos", "colaboradores", "beneficios", "guias"];
const VIEWS = {
  arquivos: viewImportacao,
  preenchimentos: viewTabelas,
  importacao: (sub) => (sub === "encargos" ? viewEncargos() : viewPlanilha()),
  validacoes: viewValidacoes,
  historico: viewHistorico,
  parametros: viewConfiguracoes,
  usuarios: viewUsuarios,
};

// ---------------------------------------------------------------- Importação
async function viewImportacao() {
  const pagina = montar("tpl-importacao");
  const form = pagina.querySelector("#form-importacao");

  // Arquivos anexados por campo (ex.: um Empregados e um Líquidos por empresa). Cada nova seleção soma à
  // lista; cada arquivo pode ser removido no ✕ (com confirmação) antes de processar.
  const anexos = { empregados: [], liquidos: [], consignado: [], beneficio: [], marka: [], miraus: [] };
  const desenharAnexos = (campo) => {
    const lista = anexos[campo];
    const caixa = form.querySelector(`[data-anexos="${campo}"]`);
    const zona = form.querySelector(`.dropzone[data-campo="${campo}"]`);
    zona.classList.toggle("is-preenchido", lista.length > 0);
    zona.querySelector(".dropzone__arquivo").textContent = lista.length
      ? `${lista.length} arquivo(s) anexado(s) · clique para adicionar mais` : "Clique ou arraste um ou mais arquivos";
    caixa.hidden = !lista.length;
    caixa.innerHTML = `${lista.map((a, i) => `<span class="anexo" title="${esc(a.name)}">
        <span class="anexo__nome">${esc(a.name)}</span>
        <button type="button" class="anexo__remover" data-remover="${i}" aria-label="Remover ${esc(a.name)}" title="Remover este arquivo">✕</button>
      </span>`).join("")}
      ${lista.length > 1 ? `<button type="button" class="btn btn--ghost btn--sm btn--excluir" data-remover-todos>Remover todos</button>` : ""}`;
    caixa.querySelectorAll("[data-remover]").forEach((b) => b.addEventListener("click", () => {
      const arquivo = lista[Number(b.dataset.remover)];
      if (!window.confirm(`Remover o arquivo "${arquivo.name}"?`)) return;
      lista.splice(Number(b.dataset.remover), 1);
      desenharAnexos(campo);
    }));
    caixa.querySelector("[data-remover-todos]")?.addEventListener("click", () => {
      if (!window.confirm(`Remover os ${lista.length} arquivos anexados neste campo?`)) return;
      lista.length = 0;
      desenharAnexos(campo);
    });
  };
  pagina.querySelectorAll(".dropzone input[type=file]").forEach((input) => {
    input.addEventListener("change", () => {
      const lista = anexos[input.name];
      [...input.files].forEach((a) => {
        if (!lista.some((x) => x.name === a.name && x.size === a.size)) lista.push(a); // não anexa o mesmo arquivo duas vezes
      });
      input.value = ""; // permite escolher de novo um arquivo removido
      desenharAnexos(input.name);
    });
  });

  form.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const consignado = anexos.consignado.length > 0;
    const beneficio = anexos.beneficio.length > 0;
    const marka = anexos.marka.length > 0;
    const miraus = anexos.miraus.length > 0;
    if (marka && miraus) return toast("Envie a Marka e a Miraus separadas: são contabilidades diferentes.", true);
    if ((marka || miraus) && (anexos.empregados.length || anexos.liquidos.length || consignado || beneficio)) {
      return toast(`Envie ${marka ? "o Extrato Mensal da Contabilidade Marka" : "o Líquido da Folha da Miraus"} sozinho: ele já traz colaboradores e líquidos.`, true);
    }
    if (beneficio && (anexos.liquidos.length || consignado)) {
      return toast("Envie a planilha de benefício admissional sozinha: é um lançamento diferente.", true);
    }
    if (consignado && anexos.liquidos.length) {
      return toast("Envie o consignado separado do Relatório de Líquidos: são lançamentos diferentes.", true);
    }
    // O Empregados é opcional: sem ele, valem os colaboradores já cadastrados (envios anteriores).
    if (!consignado && !beneficio && !marka && !miraus && !anexos.liquidos.length) {
      return toast("Anexe o Relatório de Líquidos (ou o PDF de consignado, a planilha de benefício, o Extrato Mensal da Marka ou o Líquido da Folha da Miraus).", true);
    }
    const botao = form.querySelector("button[type=submit]");
    botao.disabled = true;
    botao.textContent = "Processando…";
    try {
      const dados = new FormData();
      Object.entries(anexos).forEach(([campo, lista]) => lista.forEach((a) => dados.append(campo, a)));
      const lote = await api("/api/lotes", { method: "POST", body: dados });
      salvarLoteId(lote.id);
      const semCadastro = new Set((lote.pendencias || []).filter((p) => p.codigo === "SEM_CONTABIL").map((p) => p.cpf)).size;
      if (semCadastro) {
        window.alert(`${semCadastro} CPF(s) do Relatório de Líquidos não têm colaborador cadastrado no sistema.\n\n`
          + "Envie o arquivo de Empregados atualizado ou defina empresa, obra e vínculo deles em Preenchimentos › Colaboradores. "
          + "Eles aparecem nas pendências da IMPORTAÇÃO.");
      }
      toast(consignado ? "Consignado processado. Confira as datas no topo da IMPORTAÇÃO."
        : beneficio ? "Benefícios processados. Confira as datas e a observação no topo da IMPORTAÇÃO."
        : marka ? "Extrato da Marka processado. Informe o tipo e as datas; obra, vínculo e item em Preenchimentos › Colaboradores."
        : miraus ? "Líquido da Miraus processado (empresa 43, obra P021C). Informe o tipo, o mês de referência e as datas; vínculo das funções em Preenchimentos › Cargo."
        : "Arquivos processados. Informe o tipo e as datas no topo da IMPORTAÇÃO.");
      irPara("#/importacao/planilha");
    } catch (erro) {
      toast(erro.message, true);
    } finally {
      botao.disabled = false;
      botao.textContent = "Processar arquivos";
    }
  });
}

// Dados do lançamento no topo da IMPORTAÇÃO: o que está sendo importado (define o ITEMPROCESSO),
// vencimento, mês de referência e observação. Só são salvos no botão "Gravar dados".
const hojeIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

function renderDadosLancamento(lote) {
  const p = lote.preenchimentos || {};
  // Valores salvos com ano inválido (digitação pela metade em versões anteriores) não são reaproveitados.
  const valido = (v) => /^(20\d\d|2100)-/.test(v || "");
  const mesRef = valido(p.mes_referencia) ? p.mes_referencia : (lote.competencia || "").slice(0, 7) || mesAnterior();
  if (!valido(p.vencimento)) p.vencimento = "";
  if (!valido(p.mes_referencia) && /\/\d{4}$/.test(p.observacao || "") && !/\/(20\d\d)$/.test(p.observacao)) p.observacao = "";
  const tipos = [["salario", "Pagamento de Salários", "IS00152"], ["adiantamento", "Pagamento de Adiantamento", "IS00153"],
    ["decimo_terceiro", "13º Salário", "IS01708"], ["consignado", "Consignado", "IS03041"],
    ["beneficio", "Benefício admissional", "IS01715"]];
  // Consignado vem do PDF da guia e o benefício admissional da planilha própria: cada um só vale para o seu
  // arquivo, e nenhum dos dois vale para o Relatório de Líquidos.
  const ehConsignado = /consignado/i.test(lote.calculo_arquivo || "");
  const ehBeneficio = lote.tipo === "beneficio";
  const permitido = (valor) => (ehBeneficio ? valor === "beneficio" : valor !== "beneficio" && (valor === "consignado") === ehConsignado);
  return `<section class="card dados-lancamento">
    <div class="dados-lancamento__corpo">
      <fieldset class="escolha-tipo ${lote.tipo ? "" : "is-invalido"}">
        <legend>O que está sendo importado? <em>*</em></legend>
        ${tipos.map(([valor, rotulo, codigo]) => `<label title="${permitido(valor) ? `ITEMPROCESSO ${codigo}`
          : ehBeneficio ? "Este envio é uma planilha de benefício admissional" : ehConsignado ? "Este envio é um PDF de consignado"
          : valor === "beneficio" ? "Benefício admissional: envie a planilha em Inserção de Arquivos" : "Consignado: envie o PDF em Inserção de Arquivos"}"
          class="${permitido(valor) ? "" : "is-indisponivel"}">
          <input type="radio" name="tipo" value="${valor}" ${lote.tipo === valor ? "checked" : ""} ${permitido(valor) ? "" : "disabled"}> ${rotulo}</label>`).join("")}
        ${lote.calculo_arquivo ? `<span class="muted escolha-tipo__arquivo" title="Cálculo informado no cabeçalho do Relatório de Líquidos">Arquivo: <b>${esc(lote.calculo_arquivo)}</b></span>` : ""}
        ${lote.fonte === "marka" ? `<span class="chip" title="Extrato Mensal da Contabilidade Marka: empresa 45 no UAU; gravado à parte da nossa folha do mês">Contabilidade Marka</span>` : ""}
        ${lote.fonte === "miraus" ? `<span class="chip" title="Líquido da Folha da Contabilidade Miraus: empresa 43, obra P021C no UAU; gravado à parte da nossa folha do mês. O PDF não traz o mês: vale o mês de referência">Contabilidade Miraus</span>` : ""}
      </fieldset>
      <div class="dados-lancamento__campos">
        <label class="campo"><span>Vencimento <em>*</em></span>
          <input type="date" name="vencimento" min="${hojeIso()}" value="${esc(p.vencimento || "")}"></label>
        <label class="campo"><span>Mês de referência <em>*</em></span>
          <input type="month" name="mes_referencia" value="${esc(mesRef)}"></label>
        <label class="campo campo--observacao"><span>Observação <em>*</em></span>
          <input type="text" name="observacao" maxlength="120" value="${esc(p.observacao || mesParaObservacao(mesRef))}" placeholder="Ex.: FOPAG 09/2026"></label>
      </div>
    </div>
    <div class="dados-lancamento__acao">
      <button class="btn btn--primary btn--grande" type="button" data-gravar-dados>Gravar dados</button>
      <span class="muted" data-dados-status></span>
    </div>
  </section>`;
}

function ligarDadosLancamento(caixa, lote) {
  const p = lote.preenchimentos || {};
  const campo = (nome) => caixa.querySelector(`[name="${nome}"]`);
  const tipoEscolhido = () => caixa.querySelector('[name="tipo"]:checked')?.value || "";
  const estado = () => JSON.stringify([tipoEscolhido(), campo("vencimento").value, campo("mes_referencia").value, campo("observacao").value.trim()]);
  const inicial = estado();
  const botao = caixa.querySelector("[data-gravar-dados]");
  const status = caixa.querySelector("[data-dados-status]");

  // Alterações não gravadas entram no aviso de saída da tela.
  const alteracoes = new Map();
  rascunhoAtual = { alteracoes };
  const atualizar = () => {
    const mudou = estado() !== inicial;
    if (mudou) alteracoes.set("dados", true); else alteracoes.delete("dados");
    botao.classList.toggle("is-pendente", mudou);
    status.textContent = mudou ? "Alterações não gravadas" : "";
  };
  caixa.querySelectorAll('.dados-lancamento input').forEach((c) => c.addEventListener("input", atualizar));
  caixa.querySelectorAll('[name="tipo"]').forEach((c) => c.addEventListener("change", () => {
    caixa.querySelector(".escolha-tipo").classList.remove("is-invalido");
    atualizar();
  }));
  // A observação acompanha o mês de referência enquanto o usuário não a editar ("FOPAG MM/AAAA").
  const observacaoAutomatica = campo("observacao").value === mesParaObservacao(campo("mes_referencia").value);
  campo("mes_referencia").addEventListener("change", () => {
    if (observacaoAutomatica || !campo("observacao").value.trim()) campo("observacao").value = mesParaObservacao(campo("mes_referencia").value);
    atualizar();
  });

  botao.addEventListener("click", async () => {
    const tipo = tipoEscolhido();
    const vencimento = campo("vencimento").value;
    if (!tipo) return toast("Informe o que está sendo importado: Salários, Adiantamento, 13º Salário ou Consignado.", true);
    if (!vencimento || !campo("mes_referencia").value || !campo("observacao").value.trim()) {
      return toast("Preencha vencimento, mês de referência e observação.", true);
    }
    const anoValido = (v) => /^(20\d\d|2100)-/.test(v);
    if (!anoValido(vencimento) || !anoValido(campo("mes_referencia").value)) {
      return toast("Data inválida: confira o ano do vencimento e do mês de referência.", true);
    }
    if (vencimento < hojeIso()) {
      return toast("O vencimento não pode ser anterior a hoje.", true);
    }
    botao.disabled = true;
    botao.textContent = "Gravando…";
    try {
      if (tipo !== lote.tipo) {
        await api(`/api/lotes/${encodeURIComponent(lote.id)}/tipo`, { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ tipo }) });
      }
      await api("/api/preenchimentos", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({
        ...p, vencimento, mes_referencia: campo("mes_referencia").value, observacao: campo("observacao").value.trim() }) });
      rascunhoAtual = null;
      toast("Dados do lançamento gravados.");
      rotear();
    } catch (erro) {
      toast(erro.message, true);
      botao.disabled = false;
      botao.textContent = "Gravar dados";
    }
  });
}

// Valor digitado no formato brasileiro ("1.234,56") ou com ponto decimal ("1234.56"). Vazio = 0; inválido = NaN.
function lerMoeda(texto) {
  const t = String(texto ?? "").replace(/[R$\s]/g, "");
  if (!t) return 0;
  const n = Number(t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t);
  return Number.isFinite(n) && n >= 0 ? Math.round(n * 100) / 100 : NaN;
}

// Preenchimentos: um quadro por empresa com a base de rateio (salários gravados daquela empresa; sem nenhum, 13º)
// e o valor de cada guia. Todos os quadros são salvos de uma vez.
async function montarGuias(caixa) {
  let dados;
  try {
    dados = await api("/api/encargos/guias");
  } catch (erro) {
    caixa.innerHTML = `<p class="muted">Não foi possível carregar as empresas: ${esc(erro.message)}</p>`;
    return;
  }
  const { encargos, empresas } = dados;
  if (!empresas.length) {
    caixa.innerHTML = `<p class="muted">Nenhuma empresa ainda. Defina as empresas em Tabelas › Empresa e grave um Pagamento de Salários na IMPORTAÇÃO.</p>`;
    return;
  }
  const formatar = (v) => (v ? numero.format(v) : "");
  // Cada importação é uma gravação: no mesmo mês pode haver mais de uma; a data da gravação as diferencia.
  // Empresa sem salário gravado: as opções são gravações de 13º Salário (marcadas como "13º").
  const rotuloBase = (o) => `${o.tipo === "decimo_terceiro" ? "13º " : ""}${mesAno(o.competencia)} · ${moeda.format(o.salario)} · ${o.colaboradores} colab.`
    + ` · gravado ${dataBr(o.gravado_em)}${o.parcial ? " · parcial" : ""}`;

  // Compacto: um quadro de uma linha por empresa (empresa · base de rateio · 6 guias · total), cabeçalho único.
  caixa.innerHTML = `
    <div class="guias-empresas">
      <div class="guias-cabecalho" aria-hidden="true">
        <span>Empresa UAU</span><span>Base de rateio</span>
        ${encargos.map((e) => `<span class="num" title="${esc(e.fornecedor)} · fornecedor ${esc(e.codigo_fornecedor)}">${esc(e.nome)}<small>${esc(e.codigo)}</small></span>`).join("")}
        <span class="num">Total</span>
      </div>
      ${empresas.map((emp) => `
      <article class="card guia-empresa" data-empresa="${esc(emp.empresa)}">
        <div class="guia-empresa__nome" title="${esc(`${emp.empresa} – ${emp.nome || ""}`)}"><b>${esc(emp.empresa)}</b>${emp.nome ? ` – ${esc(emp.nome)}` : ""}</div>
        <div class="guia-empresa__base"><span class="guia-empresa__rotulo">Base de rateio</span>${emp.opcoes.length ? (() => {
          const atual = emp.opcoes.find((o) => o.id === emp.base_id);
          return `<input type="text" class="input-base" autocomplete="off" data-base placeholder="${emp.opcoes[0].tipo === "decimo_terceiro" ? "Sem salário: 13º do mês (ex.: 12/2026)…" : "Digite o mês (ex.: 10/2026)…"}"
            title="${emp.opcoes[0].tipo === "decimo_terceiro" ? "Empresa sem salário gravado: a base de rateio é uma gravação de 13º Salário" : ""}"
            data-valor="${atual ? atual.id : ""}" data-original="${atual ? atual.id : ""}" value="${esc(atual ? rotuloBase(atual) : "")}"
            aria-label="Base de rateio da empresa ${esc(emp.empresa)}">`;
        })() : `<span class="muted">Sem salário nem 13º gravado no Histórico</span>`}</div>
        ${encargos.map((e) => {
          const pg = (emp.pagamentos || {})[e.id] || {};
          const rotulo = `${e.nome} da empresa ${emp.empresa}`;
          return `<div class="guia-campo">
            <span class="guia-campo__rotulo" aria-hidden="true">${esc(e.nome)}</span>
            <input class="input-moeda" type="text" inputmode="decimal" placeholder="0,00" data-encargo="${esc(e.id)}"
              data-original="${Number(emp.guias[e.id] || 0)}" value="${esc(formatar(Number(emp.guias[e.id] || 0)))}"
              ${emp.opcoes.length ? "" : "disabled"} aria-label="${esc(rotulo)}" title="${esc(e.nome)}">
            <div class="guia-pagto" data-pagto="${esc(e.id)}" ${Number(emp.guias[e.id] || 0) > 0 ? "" : "hidden"}>
              <input type="date" data-venc min="${hojeIso()}" value="${esc(pg.vencimento || "")}" data-original="${esc(pg.vencimento || "")}"
                title="Vencimento da guia de ${esc(rotulo)}" aria-label="Vencimento da guia de ${esc(rotulo)}">
              <select data-forma data-original="${esc(pg.forma || "")}" aria-label="Forma de pagamento da guia de ${esc(rotulo)}">
                <option value="">Forma de pagamento…</option>
                ${Object.entries(dados.formas_pagamento || {}).map(([valor, nome]) =>
                  `<option value="${esc(valor)}" ${pg.forma === valor ? "selected" : ""}>${esc(nome)}</option>`).join("")}
              </select>
              <input type="text" data-codigo autocomplete="off" spellcheck="false" value="${esc(pg.codigo || "")}"
                data-original="${esc(pg.codigo || "")}" ${pg.forma ? "" : "hidden"} title="${esc(pg.codigo || "")}"
                placeholder="${pg.forma === "pix" ? "Cole o Pix copia e cola" : "Cole o código de barras"}"
                aria-label="Código de pagamento da guia de ${esc(rotulo)}">
            </div>
          </div>`;
        }).join("")}
        <span class="guia-empresa__total" data-total-empresa></span>
      </article>`).join("")}
    </div>
    <div class="barra-gravar barra-gravar--fixa" data-barra-guias>
      <span data-texto class="muted"></span>
      <span class="guias-total" data-total-geral></span>
      <div class="acoes-linha"><button class="btn btn--primary" type="button" data-salvar-guias>Salvar guias</button></div>
    </div>`;

  // Alterações não salvas entram no aviso de saída da tela (mesmo mecanismo do DE/PARA).
  const alteracoes = new Map();
  rascunhoAtual = { alteracoes };
  const barraTexto = caixa.querySelector("[data-barra-guias] [data-texto]");
  const campos = [...caixa.querySelectorAll("[data-encargo]")];
  // Base de rateio: campo de busca (digite o mês ou o valor); o id da gravação escolhida fica em dataset.valor.
  const seletores = [...caixa.querySelectorAll("[data-base]")];
  const baseEscolhida = (s) => s.dataset.valor || "";

  const recalcular = () => {
    let geral = 0;
    caixa.querySelectorAll(".guia-empresa").forEach((card) => {
      const soma = [...card.querySelectorAll("[data-encargo]")].reduce((t, c) => t + (lerMoeda(c.value) || 0), 0);
      card.querySelector("[data-total-empresa]").textContent = soma ? moeda.format(soma) : "—";
      const base = card.querySelector("[data-base]");
      card.classList.toggle("is-sem-base", Boolean(soma && base && !baseEscolhida(base)));
      geral += soma;
    });
    caixa.querySelector("[data-total-geral]").textContent = geral ? `Total das guias: ${moeda.format(geral)}` : "";
    const invalidos = campos.filter((c) => Number.isNaN(lerMoeda(c.value))).length;
    barraTexto.innerHTML = alteracoes.size
      ? `<b>${inteiro.format(alteracoes.size)}</b> alteração(ões) não salva(s)${invalidos ? ` · <span class="texto-erro">${invalidos} valor(es) inválido(s)</span>` : ""}`
      : `<span class="muted">Todos os valores estão salvos.</span>`;
    caixa.querySelector("[data-barra-guias]").classList.toggle("is-pendente", alteracoes.size > 0);
  };

  const marcar = (chave, mudou) => { if (mudou) alteracoes.set(chave, true); else alteracoes.delete(chave); recalcular(); };
  campos.forEach((campo) => {
    const chave = `${campo.closest("[data-empresa]").dataset.empresa}|${campo.dataset.encargo}`;
    campo.addEventListener("input", () => {
      const v = lerMoeda(campo.value);
      campo.classList.toggle("is-invalido", Number.isNaN(v));
      // Vencimento e pagamento só aparecem para a guia com valor.
      campo.closest(".guia-campo").querySelector("[data-pagto]").hidden = !(v > 0);
      marcar(chave, v !== Number(campo.dataset.original));
    });
    campo.addEventListener("blur", () => {
      const v = lerMoeda(campo.value);
      if (!Number.isNaN(v)) campo.value = formatar(v);
    });
  });
  // Vencimento, forma de pagamento e código de cada guia.
  const pagtos = [...caixa.querySelectorAll("[data-pagto]")];
  pagtos.forEach((p) => {
    const chave = `${p.closest("[data-empresa]").dataset.empresa}|${p.dataset.pagto}`;
    const venc = p.querySelector("[data-venc]");
    const forma = p.querySelector("[data-forma]");
    const codigo = p.querySelector("[data-codigo]");
    const avaliar = () => {
      codigo.hidden = !forma.value;
      codigo.placeholder = forma.value === "pix" ? "Cole o Pix copia e cola" : "Cole o código de barras";
      codigo.title = codigo.value;
      venc.classList.toggle("is-vazio", !venc.value);
      // Não se lança pagamento vencido: data anterior a hoje fica marcada (e o salvar recusa).
      venc.classList.toggle("is-invalido", Boolean(venc.value) && venc.value < hojeIso());
      venc.title = venc.classList.contains("is-invalido") ? "Vencimento já passou: informe hoje ou uma data futura" : "";
      codigo.classList.toggle("is-vazio", Boolean(forma.value) && !codigo.value.trim());
      marcar(`${chave}|pagto`, venc.value !== venc.dataset.original || forma.value !== forma.dataset.original
        || codigo.value.trim() !== codigo.dataset.original);
    };
    [venc, forma, codigo].forEach((c) => { c.addEventListener("input", avaliar); c.addEventListener("change", avaliar); });
    venc.classList.toggle("is-vazio", !venc.value);
    venc.classList.toggle("is-invalido", Boolean(venc.value) && venc.value < hojeIso());
  });

  seletores.forEach((s) => {
    const emp = empresas.find((e) => String(e.empresa) === s.closest("[data-empresa]").dataset.empresa);
    const avaliar = () => marcar(`${emp.empresa}|base`, baseEscolhida(s) !== s.dataset.original);
    ligarAutocompletar(s, { carregar: () => emp.opcoes, valor: (o) => o.id, rotulo: rotuloBase, exibir: rotuloBase,
      nome: emp.opcoes.length && emp.opcoes[0].tipo === "decimo_terceiro" ? "13º gravado(s)" : "salário(s) gravado(s)",
      vazio: "Nenhum salário gravado desta empresa", aoEscolher: avaliar });
    s.addEventListener("blur", avaliar);
    s.addEventListener("input", () => { if (!s.value.trim()) avaliar(); });
  });

  caixa.querySelector("[data-salvar-guias]").addEventListener("click", async (evento) => {
    if (campos.some((c) => Number.isNaN(lerMoeda(c.value)))) {
      return toast("Há valores inválidos. Use o formato 1.234,56.", true);
    }
    if (seletores.some((s) => s.value.trim() && !baseEscolhida(s))) {
      return toast("Escolha a base de rateio na lista de sugestões (digite o mês, ex.: 10/2026).", true);
    }
    const guias = {};
    const bases = {};
    caixa.querySelectorAll(".guia-empresa").forEach((card) => {
      const emp = card.dataset.empresa;
      const base = card.querySelector("[data-base]");
      if (base && baseEscolhida(base)) bases[emp] = Number(baseEscolhida(base));
      card.querySelectorAll("[data-encargo]").forEach((c) => {
        const v = lerMoeda(c.value);
        if (v) (guias[emp] ??= {})[c.dataset.encargo] = v;
      });
    });
    const semBase = Object.keys(guias).filter((emp) => !bases[emp]);
    if (semBase.length) return toast(`Escolha a base de rateio da(s) empresa(s) ${semBase.join(", ")}.`, true);
    // Pagamento de cada guia com valor: vencimento e, se escolhida a forma, o código colado.
    const pagamentos = {};
    let semVencimento = 0;
    let semCodigo = "";
    let vencida = "";
    pagtos.forEach((p) => {
      const emp = p.closest("[data-empresa]").dataset.empresa;
      if (!(guias[emp] || {})[p.dataset.pagto]) return;
      const vencimento = p.querySelector("[data-venc]").value;
      const forma = p.querySelector("[data-forma]").value;
      const codigo = p.querySelector("[data-codigo]").value.trim();
      const nomeGuia = `${encargos.find((e) => e.id === p.dataset.pagto)?.nome} da empresa ${emp}`;
      if (!vencimento) semVencimento += 1;
      else if (vencimento < hojeIso() && !vencida) vencida = `${nomeGuia} (${dataBr(vencimento)})`;
      if (forma && !codigo && !semCodigo) semCodigo = nomeGuia;
      (pagamentos[emp] ??= {})[p.dataset.pagto] = { vencimento, forma, codigo };
    });
    if (vencida) return toast(`O vencimento da guia de ${vencida} já passou: informe hoje ou uma data futura.`, true);
    if (semCodigo) return toast(`Cole o código de pagamento da guia de ${semCodigo} (ou deixe a forma de pagamento em branco).`, true);
    const botao = evento.currentTarget;
    botao.disabled = true;
    try {
      await api("/api/encargos/guias", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ bases, guias, pagamentos }) });
      campos.forEach((c) => { c.dataset.original = String(lerMoeda(c.value)); });
      seletores.forEach((s) => { s.dataset.original = baseEscolhida(s); });
      pagtos.forEach((p) => p.querySelectorAll("[data-venc], [data-forma], [data-codigo]").forEach((c) => {
        c.dataset.original = c.value.trim();
      }));
      alteracoes.clear();
      recalcular();
      toast(semVencimento ? `Guias salvas. ${semVencimento} guia(s) ainda sem vencimento: as linhas delas ficam incompletas.`
        : "Guias salvas. Confira o rateio na IMPORTAÇÃO ENCARGOS.", Boolean(semVencimento));
    } catch (erro) { toast(erro.message, true); }
    botao.disabled = false;
  });
  recalcular();
}

// ---------------------------------------------------------------- IMPORTAÇÃO (planilha) e IMPORTAÇÃO ENCARGOS
// Competência AAAA-MM (com sufixo: o lote "-<lote>", Contabilidade Marka "-marka", Miraus "-miraus").
const mesAno = (competencia) => {
  const [ano, mes, sufixo] = String(competencia || "").split("-");
  const fonte = { marka: " · Marka", miraus: " · Miraus" }[sufixo] || "";
  return ano && mes ? `${mes}/${ano}${fonte}` : "—";
};
const dataHoraBr = (iso) => (iso ? `${dataBr(iso)} ${String(iso).slice(11, 16)}` : "");

async function viewPlanilha() {
  const id = loteSalvo();
  return telaImportacao("tpl-planilha", {
    consultar: id && `/api/lotes/${encodeURIComponent(id)}`,
    gravar: id && `/api/lotes/${encodeURIComponent(id)}/gravar`,
    origens: (lote) => (lote.tipo === "beneficio" ? ORIGEM_BENEFICIO : ORIGEM_COLUNAS),
    rotuloLinhas: "Linhas (valores a pagar)",
    contexto: (d) => `Competência ${mesAno(d.competencia)}${d.tipo_rotulo ? ` · ${d.tipo_rotulo}` : ""}`,
    dadosLancamento: true,
  });
}

async function viewEncargos() {
  return telaImportacao("tpl-encargos", {
    consultar: "/api/encargos",
    gravar: "/api/encargos/gravar",
    origens: ORIGEM_ENCARGOS,
    rotuloLinhas: "Linhas (rateio das guias)",
    contexto: (d) => {
      const bases = Object.entries(d.bases || {});
      return bases.length ? `Base de rateio: ${bases.map(([emp, b]) => `empresa ${emp} → ${b.tipo === "decimo_terceiro" ? "13º" : "salários"} de ${mesAno(b.competencia)}`).join(" · ")}` : "";
    },
    semLinhas: () => `<div class="card estado-vazio">
      <h2 class="card__titulo">Nenhuma guia de encargo para ratear</h2>
      <p class="muted">Em Preenchimentos, escolha a base de rateio de cada empresa e informe o valor das guias.</p>
      <div class="acoes"><a class="btn btn--primary" href="#/preenchimentos/guias">Ir para Guias de encargos</a></div>
    </div>`,
  });
}

// Vínculos do planejamento sem verba para as linhas desta importação (antes ou depois de gravar).
function mostrarFaltaDeVerba(caixa, saldo, consultarDeNovo) {
  if (!caixa) return;
  const faltando = saldo.faltando || [];
  if (!faltando.length) { caixa.innerHTML = ""; return; }
  const motivo = { sem_vinculo: "Vínculo fora do planejamento da obra", sem_mes: "Sem verba no mês de planejamento" };
  caixa.innerHTML = `<section class="card falta-verba">
    <div class="falta-verba__topo">
      <h2 class="card__titulo">Vínculos sem verba no planejamento <span class="muted">· ${inteiro.format(faltando.length)} · falta ${esc(moeda.format(saldo.resumo.falta_total))}</span></h2>
      <button type="button" class="btn btn--secondary btn--sm" data-consultar-saldo title="Relê o planejamento na UAU (ex.: depois de inserir a verba)">Consultar saldo de novo</button>
    </div>
    <p class="muted">Insira a verba destes vínculos no planejamento da UAU (mês ${esc(faltando[0].mes_pl || "")}). Não é preciso gravar a importação antes.</p>
    <div class="tabela-wrap"><table class="tabela-falta-verba">
      <thead><tr><th>Empresa / Obra</th><th>Vínculo</th><th>Item / Serviço</th><th class="num">Saldo do mês</th>
        <th class="num">Necessário</th><th class="num">Falta</th><th class="num">Linhas</th></tr></thead>
      <tbody>${faltando.map((d) => `<tr>
        <td><b>${esc(d.empresa)}</b> · <b>${esc(d.obra)}</b>${d.descricao_obra ? `<br><span class="muted">${esc(d.descricao_obra)}</span>` : ""}</td>
        <td><b>${esc(d.insumo)}</b>${d.descricao_insumo ? `<br><span class="muted">${esc(d.descricao_insumo)}</span>` : ""}</td>
        <td>Item <b>${esc(d.item)}</b> · serviço ${esc(d.servico)}${d.descricao_servico ? `<br><span class="muted">${esc(d.descricao_servico)}</span>` : ""}
          ${motivo[d.situacao] ? `<br><span class="selo selo--erro">${motivo[d.situacao]}</span>` : ""}</td>
        <td class="num">${esc(moeda.format(d.saldo || 0))}</td>
        <td class="num">${esc(moeda.format(d.necessario))}</td>
        <td class="num"><b class="texto-erro">${esc(moeda.format(d.falta))}</b></td>
        <td class="num">${inteiro.format(d.linhas)}</td></tr>`).join("")}</tbody>
    </table></div>
  </section>`;
  caixa.querySelector("[data-consultar-saldo]").addEventListener("click", (evento) => {
    evento.currentTarget.disabled = true;
    evento.currentTarget.textContent = "Consultando…";
    consultarDeNovo();
  });
}

async function telaImportacao(template, { consultar, gravar, origens, rotuloLinhas, contexto, semLinhas, dadosLancamento }) {
  const pagina = montar(template);
  const conteudo = pagina.querySelector("#planilha-conteudo");
  const acoes = pagina.querySelector("#planilha-acoes");

  if (!consultar) return estadoVazio(conteudo, acoes);
  let lote;
  try {
    lote = await api(consultar);
  } catch (_) {
    if (template === "tpl-planilha") salvarLoteId(null);
    return estadoVazio(conteudo, acoes);
  }
  if (!colunasImportacao.length) colunasImportacao = (await api("/api/status")).colunas_importacao;
  if (typeof origens === "function") origens = origens(lote);

  const pendencias = lote.pendencias || [];
  const erros = pendencias.filter((p) => p.nivel === "erro");
  const r = lote.resumo;
  const pode = r.pode_gerar;
  const gravado = lote.gravado;
  const atualizado = Boolean(gravado && gravado.igual);

  // Fluxo: completar (100% OK) -> Gravar (vai para o Histórico) -> Extração (sai da gravação).
  // Gravar também aceita importação parcial, para acompanhar e testar o histórico.
  const textoContexto = contexto ? contexto(lote) : "";
  if (textoContexto) {
    pagina.querySelector("[data-contexto]").innerHTML = `<span class="selo selo--info" title="${esc(textoContexto)}">${esc(textoContexto)}</span>`;
  }
  const falta = dadosLancamento ? (!lote.tipo ? "Informe o que está sendo importado" : "")
    : (!lote.competencia ? "Escolha a base de rateio em Preenchimentos" : "");
  const podeGravar = !falta && r.linhas > 0 && !atualizado;
  acoes.innerHTML = `
    <span class="chip ${atualizado || pode ? "chip--ok" : "chip--erro"}">${atualizado
      ? `Gravado em ${esc(dataHoraBr(gravado.gravado_em))}${pode ? "" : " (parcial)"}`
      : falta || (pode ? (gravado ? "Alterado depois de gravar" : "Pronto para gravar")
      : `${inteiro.format(r.incompletas)} linha(s) a completar · ${inteiro.format(erros.length)} pendência(s)`)}</span>
    <button class="btn btn--secondary btn--grande" type="button" data-gravar-importacao ${podeGravar ? "" : "disabled"}
      title="${atualizado ? "Já gravado no Histórico" : falta || (pode ? "Grava esta importação no Histórico" : "Grava no Histórico mesmo com linhas a completar (parcial)")}">${atualizado ? "Gravado" : "Gravar"}</button>
    ${atualizado
      ? (r.completas ? `<a class="btn btn--primary btn--grande" href="/api/historico/${encodeURIComponent(gravado.id)}/importacao.xlsx"
          title="O arquivo leva só as ${inteiro.format(r.completas)} linha(s) 100% OK de ${inteiro.format(r.linhas)}">Extração (${inteiro.format(r.completas)})</a>
          <a class="btn btn--secondary btn--grande" href="#/historico/${encodeURIComponent(gravado.id)}/processos"
          title="Gera no UAU um processo de pagamento por linha 100% OK">Gerar Processos</a>`
        : `<button class="btn btn--primary btn--grande" type="button" disabled title="Nenhuma linha 100% OK para extrair">Extração</button>`)
      : `<button class="btn btn--primary btn--grande" type="button" disabled title="Grave antes de extrair">Extração</button>`}`;
  // Sinal do saldo do planejamento desta importação, já antes de gravar (linhas 100% OK): sem verba, o painel
  // abaixo dos números mostra cada vínculo e quanto falta inserir no planejamento. Carrega depois da tela (a UAU
  // pode demorar), sem atrasar a abertura.
  const carregarSaldo = (atualizar = false) => {
    const chip = acoes.querySelector("[data-saldo]");
    chip.className = "chip";
    chip.textContent = "Saldo: verificando…";
    return api(`${consultar.split("?")[0]}/saldo-planejamento${atualizar ? "?atualizar=1" : ""}`).then((s) => {
      const q = s.resumo;
      if (!chip.isConnected) return;
      mostrarFaltaDeVerba(conteudo.querySelector("[data-saldo-falta]"), s, () => carregarSaldo(true));
      if (q.sem_saldo) {
        chip.classList.add("chip--erro");
        chip.textContent = `Saldo insuficiente: ${inteiro.format(q.sem_saldo)} vínculo(s) · falta ${moeda.format(q.falta_total)}`;
        chip.title = "O planejamento não tem saldo para todas as linhas desta importação: os vínculos estão no quadro abaixo dos números.";
      } else if (q.sem_consulta || s.erros.length) {
        chip.textContent = "Saldo: UAU não respondeu";
        chip.title = s.erros.join(" · ") || "Não foi possível consultar o planejamento de alguma obra.";
      } else if (q.destinos) {
        chip.classList.add("chip--ok");
        chip.textContent = "Saldo suficiente";
        chip.title = `O planejamento tem saldo para as linhas desta importação (${inteiro.format(q.destinos)} destino(s)).`;
      } else {
        chip.remove();  // nada a lançar (tudo já virou processo)
      }
    }).catch(() => { if (chip.isConnected) { chip.textContent = "Saldo: não consultado"; } });
  };
  if (r.completas || (gravado && gravado.igual)) {
    acoes.insertAdjacentHTML("afterbegin", `<a class="chip" data-saldo href="#/validacoes/saldo"
      title="Saldo do planejamento na UAU para as linhas desta importação">Saldo: verificando…</a>`);
    carregarSaldo();
  }

  acoes.querySelector("[data-gravar-importacao]").addEventListener("click", async (evento) => {
    if (!pode && !window.confirm(`Há ${r.incompletas} linha(s) a completar e ${erros.length} pendência(s). Gravar assim mesmo (gravação parcial)?`)) return;
    // Pagamentos: cada importação é uma gravação própria. Gravar de novo a mesma importação substitui a gravação dela.
    if (gravado && !window.confirm(`Esta importação já foi gravada (${dataHoraBr(gravado.gravado_em)}). Substituir a gravação dela pela atual?`)) return;
    // Mesma empresa já importada em outra gravação do mês: aviso de pagamento em dobro.
    const repetidas = lote.ja_importadas || [];
    if (repetidas.length && !window.confirm(`Atenção: ${repetidas.map((g) => `empresa ${g.empresas} (gravada em ${dataHoraBr(g.gravado_em)})`).join("; ")} `
      + `já tem ${lote.tipo_rotulo || "esta importação"} desta competência no Histórico.\n\nGravar mesmo assim cria outra gravação com pagamentos dessa(s) empresa(s). Continuar?`)) return;
    evento.currentTarget.disabled = true;
    try {
      await api(gravar, { method: "POST" });
      toast("Importação gravada no Histórico. A extração já está liberada.");
      rotear();
    } catch (erro) {
      toast(erro.message, true);
      evento.currentTarget.disabled = false;
    }
  });

  if (!r.linhas && semLinhas) {
    conteudo.innerHTML = `${renderPendencias(pendencias)}${semLinhas(lote)}`;
    return;
  }

  const metrica = (rotulo, valor, classe = "") =>
    `<div class="metrica ${classe}"><div class="metrica__rotulo">${rotulo}</div><div class="metrica__valor">${valor}</div></div>`;
  conteudo.innerHTML = `
    ${dadosLancamento ? renderDadosLancamento(lote) : ""}
    <div class="cards-resumo cards-resumo--compacto">
      ${metrica(rotuloLinhas, inteiro.format(r.linhas))}
      ${metrica("100% OK", inteiro.format(r.completas), "metrica--sucesso")}
      ${metrica("A completar", inteiro.format(r.incompletas), r.incompletas ? "metrica--alerta" : "")}
      ${metrica("Valor total", moeda.format(r.valor_importado))}
    </div>
    <div data-saldo-falta></div>
    <div class="paineis-linha">
      ${renderOrigens(origens)}
      ${renderPendencias(pendencias)}
    </div>
    <div class="segmentos" role="tablist" aria-label="Filtrar processos">
      <button type="button" role="tab" class="is-ativa" aria-selected="true" data-filtro="todas">Todos <span>${inteiro.format(r.linhas)}</span></button>
      <button type="button" role="tab" aria-selected="false" data-filtro="ok">100% OK <span>${inteiro.format(r.completas)}</span></button>
      <button type="button" role="tab" aria-selected="false" data-filtro="pendentes">A completar <span>${inteiro.format(r.incompletas)}</span></button>
    </div>
    ${renderEstrutura(lote.linhas || [], origens)}`;

  if (dadosLancamento) ligarDadosLancamento(conteudo, lote);

  // Seletor "Todos / 100% OK / A completar", no mesmo estilo das subabas.
  conteudo.querySelectorAll(".segmentos [data-filtro]").forEach((botao) => botao.addEventListener("click", () => {
    conteudo.querySelectorAll(".segmentos [data-filtro]").forEach((b) => {
      b.classList.toggle("is-ativa", b === botao);
      b.setAttribute("aria-selected", String(b === botao));
    });
    const filtro = botao.dataset.filtro;
    conteudo.querySelectorAll(".planilha tbody tr[data-ok]").forEach((tr) => {
      tr.hidden = (filtro === "ok" && tr.dataset.ok !== "1") || (filtro === "pendentes" && tr.dataset.ok === "1");
    });
  }));
}

// ---------------------------------------------------------------- Validações
// Para cada pendência: em que tela se resolve, o que fazer e o atalho para lá.
const AJUSTES_PENDENCIA = {
  DEPARA_EMPRESA: ["Preenchimentos › Empresa", "Escolha a empresa UAU de cada empresa da contabilidade e clique em Gravar.", "#/preenchimentos/empresas"],
  DEPARA_OBRA: ["Preenchimentos › Obra", "Escolha a obra UAU de cada centro de custo e clique em Gravar.", "#/preenchimentos/obras"],
  DEPARA_CARGO: ["Preenchimentos › Cargo", "Informe o vínculo de planejamento de cada cargo na obra e clique em Gravar.", "#/preenchimentos/cargos"],
  ITEM_NAO_DEFINIDO: ["Preenchimentos › Colaboradores", "Escolha o item de cada colaborador pela descrição do serviço e clique em Gravar.", "#/preenchimentos/colaboradores"],
  SEM_CADASTRO_ERP: ["UAU", "Cadastre a pessoa (CPF) na UAU; depois abra a Importação de novo.", "#/importacao/planilha"],
  CPF_CONFLITO_ERP: ["UAU", "Deixe um único código de pessoa por CPF na UAU; depois abra a Importação de novo.", "#/importacao/planilha"],
  UAU_PESSOAS_INDISPONIVEL: ["UAU", "A UAU não respondeu. Aguarde alguns minutos e abra a Importação de novo.", "#/importacao/planilha"],
  SEM_CONTABIL: ["Preenchimentos › Colaboradores", "O CPF do líquido não está no arquivo de Empregados: envie o Empregados atualizado ou, se ele não vai constar lá, defina empresa, obra e vínculo do colaborador (uma única vez).", "#/preenchimentos/colaboradores"],
  AVULSO_INCOMPLETO: ["Preenchimentos › Colaboradores", "Termine de definir empresa, obra e vínculo do colaborador fora do Empregados.", "#/preenchimentos/colaboradores"],
  BOLETO_VENCIMENTO_ANTERIOR: ["Preenchimentos › Guias de encargos", "Cole o código de barras atualizado do boleto reprogramado (com o vencimento novo) e salve as guias.", "#/preenchimentos/guias"],
  ENCARGO_SEM_VINCULO: ["UAU › Planejamento", "Insira no planejamento da obra o vínculo IP00641 (FGTS, IRRF, INSS) ou IP00642 (Sindicato, SECONCI, PASI) — nas obras DHOH, JDHO e DHO, na composição da função — e abra a IMPORTAÇÃO ENCARGOS de novo.", "#/importacao/encargos"],
  BENEFICIO_DESTINO: ["Preenchimentos › Benefícios", "Escolha a empresa e a obra do UAU de cada empresa/obra da planilha de benefícios (uma única vez).", "#/preenchimentos/beneficios"],
  BENEFICIO_VINCULO: ["Preenchimentos › Benefícios", "Escolha o vínculo de benefícios do planejamento da obra (ou insira o vínculo no planejamento da UAU).", "#/preenchimentos/beneficios"],
  BANCO_CONTA_EMPRESA: ["Parâmetros", "Informe o banco e a conta pagadora da empresa em Parâmetros › Banco e conta por empresa (não impede a extração nem o envio).", "#/parametros"],
  LIQUIDO_DUPLICADO: ["Inserção de Arquivos", "Confira o Relatório de Líquidos: o mesmo CPF aparece mais de uma vez.", "#/arquivos"],
  TIPO_DIVERGENTE_ARQUIVO: ["Importação", "Confira se é Salários, Adiantamento, 13º Salário ou Consignado e clique em Gravar dados.", "#/importacao/planilha"],
  PREENCHIMENTO_TIPO_CODIGO: ["Importação", "Escolha o que está sendo importado e clique em Gravar dados.", "#/importacao/planilha"],
  PREENCHIMENTO_VENCIMENTO: ["Importação", "Informe o vencimento no quadro do topo e clique em Gravar dados.", "#/importacao/planilha"],
  PREENCHIMENTO_MES_REFERENCIA: ["Importação", "Informe o mês de referência no quadro do topo e clique em Gravar dados.", "#/importacao/planilha"],
  PREENCHIMENTO_OBSERVACAO: ["Importação", "Informe a observação no quadro do topo e clique em Gravar dados.", "#/importacao/planilha"],
  PREENCHIMENTO_MES_PLANEJAMENTO: ["Parâmetros", "Informe o mês de planejamento (MESPL).", "#/parametros"],
  ESTAGIARIO_VALOR_MENOR_QUE_VT: ["Parâmetros", "Confira o valor do VT do estagiário ou o líquido no arquivo.", "#/parametros"],
  GUIA_SEM_SALARIO: ["Preenchimentos › Guias de encargos", "Escolha uma base de rateio com salários da empresa (ou 13º, se ela não tiver salário gravado) ou retire a guia.", "#/preenchimentos/guias"],
  GUIA_SEM_VENCIMENTO: ["Preenchimentos › Guias de encargos", "Informe o vencimento no campo de data logo abaixo do valor da guia e clique em Salvar guias.", "#/preenchimentos/guias"],
  GUIA_VENCIDA: ["Preenchimentos › Guias de encargos", "Não se lança pagamento vencido: informe um vencimento de hoje em diante e clique em Salvar guias.", "#/preenchimentos/guias"],
  SALARIO_SEM_EMPRESA: ["Preenchimentos › Empresa", "Defina a empresa UAU dos salários que ficaram fora do rateio.", "#/preenchimentos/empresas"],
  VALOR_ZERO: ["Inserção de Arquivos", "Valores zerados não entram na importação (apenas informativo).", "#/importacao/planilha"],
  CENTRO_CUSTO_DIVERGENTE: ["Inserção de Arquivos", "Centro de custo do líquido diferente do Empregados: foi usado o de Empregados. Confira se está certo.", "#/importacao/planilha"],
  SEM_LIQUIDO: ["Inserção de Arquivos", "Colaboradores ativos sem valor no líquido: confira se pertencem a este relatório.", "#/arquivos"],
  VENCIMENTO_PASSADO: ["Importação", "Não se lança pagamento vencido: informe hoje ou uma data futura no vencimento (topo da IMPORTAÇÃO) e clique em Gravar dados.", "#/importacao/planilha"],
  BENEFICIO_REPETIDO: ["Inserção de Arquivos", "Confira na planilha se o mesmo benefício não foi lançado duas vezes para o colaborador.", "#/importacao/planilha"],
  OBRA_UAU_INVALIDA: ["Inserção de Arquivos", "Corrija na planilha a empresa/obra (códigos do UAU, obra ativa) e envie de novo.", "#/arquivos"],
  FUNCAO_VAZIA: ["Inserção de Arquivos", "Preencha a função na planilha de benefícios e envie de novo.", "#/arquivos"],
  OBRA_COLABORADOR: ["Preenchimentos › Colaboradores", "Escolha a obra de cada colaborador da Contabilidade Marka.", "#/preenchimentos/colaboradores"],
  OBRA_MANUAL: ["Preenchimentos › Colaboradores", "Só confira: a obra foi trocada manualmente. Para voltar à da contabilidade, use voltar à da contabilidade na linha do colaborador.", "#/preenchimentos/colaboradores"],
  VINCULO_COLABORADOR: ["Preenchimentos › Colaboradores", "Escolha o vínculo de planejamento de cada colaborador da Contabilidade Marka ou com obra alterada manualmente.", "#/preenchimentos/colaboradores"],
};

async function viewValidacoes(sub) {
  const pagina = montar("tpl-validacoes");
  const conteudo = pagina.querySelector("#validacoes-conteudo");
  const acoes = pagina.querySelector("#validacoes-acoes");
  const aba = sub === "saldo" ? "saldo" : "pendencias";
  pagina.querySelectorAll(".subtabs a").forEach((a) => a.classList.toggle("is-ativa", a.dataset.sub === aba));
  if (aba === "saldo") return saldoPlanejamento(pagina, conteudo, acoes);
  const itens = []; // { nivel: "erro" | "aviso", tela, descricao, acao, link }
  const adicionar = (nivel, tela, descricao, acao, link) => itens.push({ nivel, tela, descricao, acao, link });
  const dePendencias = (pendencias, origem) => agrupar(pendencias).forEach(([codigo, lista]) => {
    const [tela, acao, link] = AJUSTES_PENDENCIA[codigo] || ["Importação", "Confira a pendência na Importação.", "#/importacao/planilha"];
    const pessoas = lista.filter((p) => p.cpf).length;
    adicionar(lista[0].nivel, tela, `${ROTULOS_PENDENCIA[codigo] || codigo}${pessoas ? ` (${inteiro.format(pessoas)} colaborador(es))` : ""} · ${origem}`, acao, link);
  });

  const id = loteSalvo();
  const [lote, encargos, valores] = await Promise.all([
    id ? api(`/api/lotes/${encodeURIComponent(id)}`).catch(() => null) : null,
    api("/api/encargos").catch(() => null),
    api("/api/contabilidade/valores").catch(() => null),
  ]);

  // 1. Arquivos e importação atual.
  if (!lote) {
    adicionar("erro", "Inserção de Arquivos", "Nenhum arquivo da contabilidade enviado.", "Envie o arquivo de Empregados e o Relatório de Líquidos.", "#/arquivos");
  } else {
    dePendencias(lote.pendencias || [], "Importação");
    if (lote.tipo && lote.resumo.linhas && !(lote.gravado && lote.gravado.igual)) {
      adicionar("aviso", "Importação", lote.gravado ? "A importação mudou depois de gravada." : "A importação ainda não foi gravada no Histórico.",
        "Clique em Gravar na Importação para registrar e liberar a extração.", "#/importacao/planilha");
    }
  }

  // 2. Encargos.
  if (encargos) {
    const temGuias = (encargos.resumo?.linhas || 0) > 0 || (encargos.pendencias || []).length > 0;
    if (!temGuias) {
      adicionar("aviso", "Preenchimentos › Guias de encargos", "Nenhuma guia de encargo preenchida.", "Escolha a base de rateio e informe o valor das guias por empresa.", "#/preenchimentos/guias");
    } else {
      dePendencias((encargos.pendencias || []).filter((p) => !p.codigo.startsWith("PREENCHIMENTO_")), "Encargos");
      if (encargos.resumo.incompletas) {
        adicionar("erro", "Importação › Encargos", `${inteiro.format(encargos.resumo.incompletas)} linha(s) de encargos a completar.`,
          "Os salários da base de rateio têm destinos sem obra, vínculo ou item: complete os Preenchimentos e grave os salários de novo.", "#/importacao/encargos");
      }
    }
  }

  // 3. DE/PARA geral (vale para os próximos arquivos também).
  if (valores) {
    const empresas = valores.empresas.filter((e) => e.empresa_erp === null || e.empresa_erp === undefined).length;
    const centros = valores.centros.filter((c) => c.empresa_erp !== null && c.empresa_erp !== undefined && !c.obra_erp).length;
    const cargos = valores.cargos.filter((c) => c.empresa_erp !== null && c.empresa_erp !== undefined && c.obra_erp && !c.insumo).length;
    if (empresas) adicionar("aviso", "Preenchimentos › Empresa", `${inteiro.format(empresas)} empresa(s) da contabilidade sem empresa UAU.`, AJUSTES_PENDENCIA.DEPARA_EMPRESA[1], "#/preenchimentos/empresas");
    if (centros) adicionar("aviso", "Preenchimentos › Obra", `${inteiro.format(centros)} centro(s) de custo sem obra UAU.`, AJUSTES_PENDENCIA.DEPARA_OBRA[1], "#/preenchimentos/obras");
    if (cargos) adicionar("aviso", "Preenchimentos › Cargo", `${inteiro.format(cargos)} combinação(ões) empresa – obra – cargo sem vínculo de planejamento.`, AJUSTES_PENDENCIA.DEPARA_CARGO[1], "#/preenchimentos/cargos");
  }

  itens.sort((a, b) => (a.nivel === b.nivel ? 0 : a.nivel === "erro" ? -1 : 1));
  const erros = itens.filter((i) => i.nivel === "erro").length;
  acoes.innerHTML = `<span class="chip ${erros ? "chip--erro" : "chip--ok"}">${itens.length
    ? `${inteiro.format(erros)} impede(m) · ${inteiro.format(itens.length - erros)} aviso(s)` : "Tudo preenchido"}</span>`;
  conteudo.innerHTML = itens.length ? `
    <div class="tabela-wrap tabela-validacoes"><table>
      <thead><tr><th>Situação</th><th>Tela</th><th>O que falta</th><th>O que fazer</th><th></th></tr></thead>
      <tbody>${itens.map((i) => `<tr>
        <td><span class="selo selo--${i.nivel === "erro" ? "erro" : "aviso"}">${i.nivel === "erro" ? "Impede" : "Aviso"}</span></td>
        <td><b>${esc(i.tela)}</b></td>
        <td>${esc(i.descricao)}</td>
        <td>${esc(i.acao)}</td>
        <td class="direita"><a class="btn btn--secondary btn--sm" href="${i.link}">Ir para o ajuste →</a></td>
      </tr>`).join("")}</tbody>
    </table></div>`
    : `<div class="aviso-status aviso-status--ok"><strong>Tudo preenchido.</strong> Não há pendências na importação atual, nos encargos nem no DE/PARA.</div>`;
}

// ---------------------------------------------------------------- Validações › Saldo do planejamento
// Saldo do mês de planejamento (UAU) x linhas das gravações do Histórico que ainda vão virar processo, por
// empresa, obra, vínculo e item. Mostra quanto falta inserir no planejamento para todos os lançamentos.
const SITUACAO_SALDO = {
  insuficiente: ["selo--erro", "Saldo insuficiente"],
  sem_mes: ["selo--erro", "Sem planejamento no mês"],
  sem_vinculo: ["selo--erro", "Vínculo fora do planejamento"],
  sem_consulta: ["selo--aviso", "UAU não respondeu"],
  ok: ["selo--ok", "Saldo suficiente"],
};
const SALDO_GRAVACOES_KEY = "importacao.saldoGravacoes";

function tabelaSaldo(destinos) {
  return `<div class="tabela-wrap"><table class="tabela-saldo">
    <thead><tr><th>Situação</th><th>Empresa / Obra</th><th>Vínculo</th><th>Item / Serviço</th><th>Mês PL</th>
      <th class="num">Saldo planejamento</th><th class="num">A lançar</th><th class="num">Falta inserir</th><th>Lançamentos</th></tr></thead>
    <tbody>${destinos.map((d) => {
      const [classe, rotulo] = SITUACAO_SALDO[d.situacao];
      return `<tr data-ok="${d.falta ? "" : "1"}">
        <td><span class="selo ${classe}">${rotulo}</span></td>
        <td><b>${esc(d.empresa)}</b> / <b>${esc(d.obra)}</b>${d.descricao_obra ? `<br><span class="muted">${esc(d.descricao_obra)}</span>` : ""}</td>
        <td><b>${esc(d.insumo)}</b>${d.descricao_insumo ? `<br><span class="muted">${esc(d.descricao_insumo)}</span>` : ""}</td>
        <td><b>${esc(d.item)}</b> · ${esc(d.servico)}${d.descricao_servico ? `<br><span class="muted">${esc(d.descricao_servico)}</span>` : ""}
          <br><span class="muted">Produto ${esc(d.produto)} · contrato ${esc(d.contrato)}</span></td>
        <td>${esc(d.mes_pl || "—")}</td>
        <td class="num">${d.saldo === null ? "—" : esc(moeda.format(d.saldo))}</td>
        <td class="num">${esc(moeda.format(d.necessario))}</td>
        <td class="num">${d.falta ? `<b class="texto-erro">${esc(moeda.format(d.falta))}</b>` : d.falta === 0 ? "—" : "?"}</td>
        <td>${inteiro.format(d.linhas)} linha(s)<br><span class="muted">${esc(d.gravacoes.join(" · "))}</span></td>
      </tr>`;
    }).join("")}</tbody>
  </table></div>`;
}

async function saldoPlanejamento(pagina, conteudo, acoes, atualizar = false) {
  pagina.querySelector("[data-descricao]").textContent = "Saldo do mês de planejamento na UAU x lançamentos do Histórico que ainda não "
    + "viraram processo, por empresa, obra, vínculo e item. A coluna \"Falta inserir\" é o valor a incluir no planejamento.";
  let escolhidas = null; // ids das gravações marcadas (null = todas)
  try { escolhidas = JSON.parse(localStorage.getItem(SALDO_GRAVACOES_KEY) || "null"); } catch (_) { escolhidas = null; }
  conteudo.innerHTML = `<p class="carregando">Consultando o planejamento das obras na UAU…</p>`;
  let dados;
  try {
    const ids = Array.isArray(escolhidas) && escolhidas.length ? escolhidas.join(",") : "";
    dados = await api(`/api/validacoes/saldo-planejamento?ids=${encodeURIComponent(ids)}${atualizar ? "&atualizar=1" : ""}`);
  } catch (erro) {
    conteudo.innerHTML = `<div class="aviso-status"><span>Não foi possível consultar o saldo: ${esc(erro.message)}</span></div>`;
    return;
  }
  const r = dados.resumo;
  acoes.innerHTML = `<span class="chip ${r.sem_saldo ? "chip--erro" : "chip--ok"}">${r.sem_saldo
      ? `${inteiro.format(r.sem_saldo)} destino(s) sem saldo` : r.destinos ? "Saldo suficiente" : "Nada a lançar"}</span>
    <button class="btn btn--secondary" type="button" data-atualizar-saldo title="Lê de novo o planejamento das obras na UAU">Atualizar saldo da UAU</button>`;
  acoes.querySelector("[data-atualizar-saldo]").addEventListener("click", () => saldoPlanejamento(pagina, conteudo, acoes, true));

  const comPendentes = dados.gravacoes.filter((g) => g.pendentes);
  const metrica = (rotulo, valor, classe = "") =>
    `<div class="metrica ${classe}"><div class="metrica__rotulo">${rotulo}</div><div class="metrica__valor">${valor}</div></div>`;
  conteudo.innerHTML = `
    <fieldset class="saldo-gravacoes">
      <legend>Lançamentos considerados <span class="muted">(gravações do Histórico com linhas ainda sem processo no UAU)</span></legend>
      ${comPendentes.length ? comPendentes.map((g) => `<label class="saldo-gravacoes__item">
        <input type="checkbox" value="${g.id}" ${g.incluida ? "checked" : ""}>
        ${esc(g.rotulo)} ${esc(mesAno(g.competencia))}${g.empresas ? ` · empresa ${esc(g.empresas)}` : ""} · ${inteiro.format(g.pendentes)} linha(s) · ${esc(moeda.format(g.valor))}</label>`).join("")
        : `<span class="muted">Nenhuma gravação com linhas a lançar. Grave a importação no Histórico.</span>`}
    </fieldset>
    ${dados.erros.length ? `<div class="aviso-status"><span><strong>Planejamento não consultado:</strong> ${dados.erros.map(esc).join(" · ")}</span></div>` : ""}
    ${r.sem_destino ? `<div class="aviso-status"><span><strong>${inteiro.format(r.sem_destino)} linha(s)</strong> (${esc(moeda.format(r.valor_sem_destino))})
      sem empresa, obra, vínculo ou item: ficaram fora da conta.</span></div>` : ""}
    <div class="cards-resumo cards-resumo--compacto">
      ${metrica("Destinos (empresa · obra · vínculo · item)", inteiro.format(r.destinos))}
      ${metrica("Sem saldo suficiente", inteiro.format(r.sem_saldo), r.sem_saldo ? "metrica--alerta" : "metrica--sucesso")}
      ${metrica("Valor a lançar", moeda.format(r.necessario))}
      ${metrica("Falta inserir no planejamento", moeda.format(r.falta_total), r.falta_total ? "metrica--alerta" : "")}
    </div>
    ${r.destinos ? `<div class="segmentos" role="tablist" aria-label="Filtrar destinos">
      <button type="button" role="tab" data-filtro="faltando">Sem saldo <span>${inteiro.format(r.sem_saldo)}</span></button>
      <button type="button" role="tab" data-filtro="todos">Todos <span>${inteiro.format(r.destinos)}</span></button>
    </div>
    ${tabelaSaldo(dados.destinos)}` : ""}`;

  conteudo.querySelectorAll(".saldo-gravacoes input").forEach((c) => c.addEventListener("change", () => {
    const marcadas = [...conteudo.querySelectorAll(".saldo-gravacoes input:checked")].map((x) => Number(x.value));
    try { localStorage.setItem(SALDO_GRAVACOES_KEY, JSON.stringify(marcadas.length === comPendentes.length ? null : marcadas)); } catch (_) { /* privado */ }
    if (!marcadas.length) return toast("Marque pelo menos uma gravação.", true);
    saldoPlanejamento(pagina, conteudo, acoes);
  }));
  const filtrar = (filtro) => {
    conteudo.querySelectorAll(".segmentos [data-filtro]").forEach((b) => {
      b.classList.toggle("is-ativa", b.dataset.filtro === filtro);
      b.setAttribute("aria-selected", String(b.dataset.filtro === filtro));
    });
    conteudo.querySelectorAll(".tabela-saldo tbody tr").forEach((tr) => { tr.hidden = filtro === "faltando" && tr.dataset.ok === "1"; });
  };
  conteudo.querySelectorAll(".segmentos [data-filtro]").forEach((b) => b.addEventListener("click", () => filtrar(b.dataset.filtro)));
  if (r.destinos) filtrar(r.sem_saldo ? "faltando" : "todos");
  encaixarNaTela(conteudo.querySelector(".tabela-wrap"));
}

// Antes do Gerar Processos: confere se o planejamento tem saldo para as linhas que vão ao UAU.
// Devolve true para seguir com o envio (saldo suficiente ou o usuário confirmou mesmo assim).
async function conferirSaldoAntesDeGerar(id, numeros) {
  let dados;
  try {
    dados = await api(`/api/historico/${id}/saldo-planejamento${numeros ? `?numeros=${numeros.join(",")}` : ""}`);
  } catch (erro) {
    return window.confirm(`Não foi possível conferir o saldo do planejamento (${erro.message}).\n\nGerar assim mesmo?`);
  }
  const faltando = dados.destinos.filter((d) => d.falta);
  if (!faltando.length) return true;
  const lista = faltando.slice(0, 6).map((d) => `• Empresa ${d.empresa} / obra ${d.obra} · ${d.insumo} · item ${d.item}: `
    + `saldo ${d.saldo === null ? "—" : moeda.format(d.saldo)}, a lançar ${moeda.format(d.necessario)}, falta ${moeda.format(d.falta)}`).join("\n");
  return window.confirm(`Saldo do planejamento insuficiente em ${faltando.length} destino(s) — falta inserir ${moeda.format(dados.resumo.falta_total)}:\n\n`
    + `${lista}${faltando.length > 6 ? `\n… e mais ${faltando.length - 6} (veja Validações › Saldo do planejamento)` : ""}\n\nGerar assim mesmo?`);
}

// ---------------------------------------------------------------- Histórico
const TIPOS_HISTORICO = [
  ["salario", "Salários", ORIGEM_COLUNAS],
  ["adiantamento", "Adiantamentos", ORIGEM_COLUNAS],
  ["decimo_terceiro", "13º Salário", ORIGEM_COLUNAS],
  ["consignado", "Consignado", ORIGEM_COLUNAS],
  ["beneficio", "Benefício admissional", ORIGEM_BENEFICIO],
  ["encargos", "Encargos", ORIGEM_ENCARGOS],
];

async function viewHistorico(id, extra) {
  const pagina = montar("tpl-historico");
  const conteudo = pagina.querySelector("#historico-conteudo");
  const acoes = pagina.querySelector("#historico-acoes");
  if (id && extra === "resumo") return resumoHistorico(Number(id), pagina, conteudo, acoes);
  if (id && extra === "processos") return processosHistorico(Number(id), pagina, conteudo, acoes);
  if (id) return detalheHistorico(Number(id), pagina, conteudo, acoes);

  const registros = await api("/api/historico");

  // Filtros: empresa UAU e mês da competência (padrão: o mês anterior). A escolha vale até fechar o navegador.
  const lerFiltro = () => { try { return JSON.parse(sessionStorage.getItem("historico.filtro")) || null; } catch (_) { return null; } };
  const filtro = lerFiltro() || { mes: mesAnterior(), empresa: "" };
  const meses = [...new Set([...registros.map((h) => String(h.competencia).slice(0, 7)), mesAnterior()])].sort().reverse();
  const empresas = new Map();
  registros.forEach((h) => (h.empresas || []).forEach((e) => {
    if (e.codigo !== null && e.codigo !== undefined) empresas.set(String(e.codigo), e.nome || "");
  }));
  if (filtro.empresa && !empresas.has(filtro.empresa)) filtro.empresa = "";
  const rotuloMes = (m) => { const [ano, mes] = m.split("-"); return `${mes}/${ano}`; };
  conteudo.innerHTML = `
    <div class="barra-filtro filtros-historico">
      <label class="campo-filtro"><span>Empresa</span>
        <select data-filtro-empresa>
          <option value="">Todas as empresas</option>
          ${[...empresas].sort((a, b) => Number(a[0]) - Number(b[0])).map(([codigo, nome]) =>
            `<option value="${esc(codigo)}">${esc(codigo)}${nome ? ` – ${esc(nome)}` : ""}</option>`).join("")}
        </select></label>
      <label class="campo-filtro"><span>Mês competência</span>
        <select data-filtro-mes>
          <option value="">Todos os meses</option>
          ${meses.map((m) => `<option value="${esc(m)}">${esc(rotuloMes(m))}</option>`).join("")}
        </select></label>
      <span class="muted" data-filtro-contagem></span>
    </div>
    <div data-historico-lista></div>`;
  const selEmpresa = conteudo.querySelector("[data-filtro-empresa]");
  const selMes = conteudo.querySelector("[data-filtro-mes]");
  selEmpresa.value = filtro.empresa;
  selMes.value = filtro.mes;
  const aoFiltrar = () => {
    filtro.empresa = selEmpresa.value;
    filtro.mes = selMes.value;
    try { sessionStorage.setItem("historico.filtro", JSON.stringify(filtro)); } catch (_) { /* privado */ }
    desenharHistorico();
  };
  selEmpresa.addEventListener("change", aoFiltrar);
  selMes.addEventListener("change", aoFiltrar);

  const desenharHistorico = () => {
  const visiveis = registros.filter((h) => (!filtro.mes || String(h.competencia).startsWith(filtro.mes))
    && (!filtro.empresa || (h.empresas || []).some((e) => String(e.codigo) === filtro.empresa)));
  conteudo.querySelector("[data-filtro-contagem]").textContent = filtro.mes || filtro.empresa
    ? `${inteiro.format(visiveis.length)} de ${inteiro.format(registros.length)} gravação(ões)` : "";
  const caixa = conteudo.querySelector("[data-historico-lista]");
  caixa.innerHTML = `<div class="historico-colunas">${TIPOS_HISTORICO.map(([tipo, titulo]) => {
    const lista = visiveis.filter((h) => h.tipo === tipo);
    return `<section class="historico-coluna">
      <h2 class="historico-coluna__titulo">${esc(titulo)} <span>${inteiro.format(lista.length)}</span></h2>
      ${lista.length ? lista.map((h) => `
        <article class="historico-item">
          <div class="historico-item__topo">
            <b>${esc(mesAno(h.competencia))} ${h.resumo.pode_gerar ? "" : `<span class="selo selo--aviso" title="${inteiro.format(h.resumo.incompletas)} linha(s) a completar">Parcial</span>`}</b>
            <span class="muted">gravado em ${esc(dataHoraBr(h.gravado_em))}</span>
          </div>
          ${(h.empresas || []).length ? `<div class="historico-item__empresas" title="Empresas UAU importadas nesta gravação">
            ${h.empresas.length > 1 ? "Empresas" : "Empresa"}: ${h.empresas.map((e) => e.codigo === null
              ? "sem empresa UAU" : `<b>${esc(e.codigo)}</b>${e.nome ? ` – ${esc(e.nome)}` : ""}`).join(" · ")}</div>` : ""}
          <div class="historico-item__valores">
            <span>${inteiro.format(h.resumo.linhas)} linha(s)</span>
            <b>${esc(moeda.format(h.resumo.valor_importado))}</b>
          </div>
          <div class="acoes-linha">
            <a class="btn btn--primary btn--sm" href="#/historico/${h.id}/resumo">Resumo</a>
            <a class="btn btn--ghost btn--sm" href="#/historico/${h.id}">Ver linhas</a>
            ${h.resumo.completas ? `<a class="btn btn--secondary btn--sm" href="/api/historico/${h.id}/importacao.xlsx"
              title="Só as linhas 100% OK">Extração (${inteiro.format(h.resumo.completas)})</a>
              <a class="btn btn--secondary btn--sm" href="#/historico/${h.id}/processos" title="Um processo de pagamento no UAU por linha 100% OK">Gerar Processos</a>`
              : `<button class="btn btn--secondary btn--sm" type="button" disabled title="Nenhuma linha 100% OK">Extração</button>`}
            <button class="btn btn--ghost btn--sm btn--excluir" type="button" data-excluir="${h.id}"
              data-rotulo="${esc(`${titulo} ${mesAno(h.competencia)}`)}">Excluir</button>
          </div>
        </article>`).join("") : `<p class="muted historico-vazio">${filtro.mes || filtro.empresa ? "Nenhuma gravação neste filtro." : "Nenhuma gravação."}</p>`}
    </section>`;
  }).join("")}</div>`;
  caixa.querySelectorAll("[data-excluir]").forEach((botao) => botao.addEventListener("click", () =>
    excluirHistorico(Number(botao.dataset.excluir), botao.dataset.rotulo)));
  };
  desenharHistorico();
}

async function excluirHistorico(id, rotulo) {
  if (!window.confirm(`Excluir a gravação "${rotulo}" do Histórico?\n\nA extração dela deixa de existir. `
    + "Se ela for base de rateio de encargos, a empresa fica sem base. Esta ação não pode ser desfeita.")) return;
  try {
    await api(`/api/historico/${id}`, { method: "DELETE" });
    toast("Gravação excluída do Histórico.");
    irPara("#/historico");
  } catch (erro) { toast(erro.message, true); }
}

function acoesGravacao(h, atual) {
  return `<a class="btn btn--ghost" href="#/historico">← Voltar</a>
    ${atual === "resumo" ? `<a class="btn btn--secondary" href="#/historico/${h.id}">Ver linhas</a>`
      : `<a class="btn btn--secondary" href="#/historico/${h.id}/resumo">Resumo</a>`}
    <button class="btn btn--ghost btn--excluir" type="button" data-excluir>Excluir</button>
    <a class="btn btn--primary btn--grande" href="/api/historico/${h.id}/importacao.xlsx" title="O arquivo leva só as linhas 100% OK">Extração</a>
    <a class="btn btn--secondary btn--grande" href="#/historico/${h.id}/processos" title="Um processo de pagamento no UAU por linha 100% OK">Gerar Processos</a>`;
}

async function detalheHistorico(id, pagina, conteudo, acoes) {
  const h = await api(`/api/historico/${id}`);
  const [, titulo, origens] = TIPOS_HISTORICO.find(([tipo]) => tipo === h.tipo);
  if (!colunasImportacao.length) colunasImportacao = (await api("/api/status")).colunas_importacao;
  pagina.querySelector("h1").textContent = `${titulo} · ${mesAno(h.competencia)}`;
  pagina.querySelector(".pagina__cabecalho .muted").textContent =
    `Gravado em ${dataHoraBr(h.gravado_em)} · ${inteiro.format(h.resumo.linhas)} linha(s) · ${moeda.format(h.resumo.valor_importado)}`
    + (h.resumo.pode_gerar ? "" : ` · gravação parcial: ${inteiro.format(h.resumo.incompletas)} linha(s) a completar`);
  acoes.innerHTML = acoesGravacao(h, "linhas");
  acoes.querySelector("[data-excluir]").addEventListener("click", () => excluirHistorico(h.id, `${titulo} ${mesAno(h.competencia)}`));
  conteudo.innerHTML = renderEstrutura(h.linhas, origens);
}

// Gerar Processos no UAU: um processo de pagamento (GerarProcesso) por linha 100% OK da gravação.
// O servidor envia uma linha por vez em segundo plano; a tela acompanha o andamento a cada 2 segundos.
const SITUACAO_PROCESSO = {
  pendente: ["selo--info", "Pendente"], enviando: ["selo--aviso", "Enviando…"], gerado: ["selo--ok", "Gerado"],
  erro: ["selo--erro", "Erro"], conferir: ["selo--aviso", "Conferir no UAU"],
  incompleto: ["selo--aviso", "Gerado · incompleto"],
  integrado: ["selo--info", "Aguardando confirmação no UAU"],
};

async function processosHistorico(id, pagina, conteudo, acoes) {
  const hashDaTela = location.hash;
  // Ao abrir, confere na UAU se os processos gerados ainda existem: excluído lá volta a ficar pendente.
  const conferir = async () => {
    const s = await api(`/api/historico/${id}/processos?conferir=true`);
    if (s.conferencia && s.conferencia.liberados) {
      toast(`${s.conferencia.liberados} processo(s) excluído(s) no UAU: linha(s) liberada(s) para novo envio.`);
    }
    if (s.conferencia && s.conferencia.confirmados) {
      toast(`${s.conferencia.confirmados} processo(s) confirmado(s) no UAU e localizado(s).`);
    }
    if (s.conferencia && s.conferencia.recuperados) {
      toast(`${s.conferencia.recuperados} linha(s) com erro de conexão já tinham processo criado no UAU: registradas como geradas (não serão enviadas de novo).`);
    }
    return s;
  };
  const inicial = await conferir().catch((erro) => {
    toast(`Não foi possível conferir na UAU: ${erro.message}`, true);
    return api(`/api/historico/${id}/processos`);
  });
  const [, titulo] = TIPOS_HISTORICO.find(([tipo]) => tipo === inicial.tipo) || [];
  // Filtro escolhido nos indicadores (ex.: só as incompletas); vale também enquanto o envio redesenha a tela.
  let filtro = "";
  const ROTULO_FILTRO = { gerado: "geradas", incompleto: "incompletas", pendente: "pendentes", erro: "com erro",
    conferir: "a conferir no UAU", integrado: "aguardando confirmação no UAU" };

  // Durante o envio a tela é redesenhada a cada 2 s: guarda e devolve a rolagem da página e da tabela, para o
  // usuário ir descendo e conferindo sem a lista voltar ao topo.
  const desenhar = (s) => {
    const tabelaAntes = conteudo.querySelector(".tabela-wrap");
    const rolagem = { pagina: window.scrollY, topo: tabelaAntes?.scrollTop || 0, lado: tabelaAntes?.scrollLeft || 0 };
    desenharTela(s);
    const tabela = conteudo.querySelector(".tabela-wrap");
    if (tabela) { tabela.scrollTop = rolagem.topo; tabela.scrollLeft = rolagem.lado; }
    window.scrollTo(0, rolagem.pagina);
  };

  const desenharTela = (s) => {
    const andando = Boolean(s.andamento);
    // Versão publicada (passo a passo): a fila fica no servidor e é esta tela que pede cada linha. Se quem começou
    // saiu da tela, o envio fica pausado até alguém clicar em Continuar (ou Cancelar o que falta).
    const pausado = Boolean(s.andamento?.passo_a_passo && s.andamento.pausado && !conduzindo);
    // "enviando" sem envio em curso = o sistema parou no meio da chamada: o usuário confere no UAU.
    // Rota XML: "integrado" = na fila de integração do UAU (a 1ª versão gravava "enviando" com "Integrado no UAU").
    const naFila = (l) => l.situacao === "integrado" || (l.situacao === "enviando" && String(l.mensagem || "").startsWith("Integrado no UAU"));
    const sit = (l) => (naFila(l) ? "integrado" : l.situacao === "enviando" && !andando ? "conferir" : l.incompleto ? "incompleto" : l.situacao);
    // Pendentes e com erro geram o processo; os incompletos só recebem o documento fiscal e a observação.
    const aEnviar = s.linhas.filter((l) => ["pendente", "erro", "incompleto"].includes(sit(l)));
    const valorAEnviar = aEnviar.reduce((t, l) => t + (l.valor || 0), 0);
    const aConferir = s.linhas.filter((l) => sit(l) === "conferir").length;
    pagina.querySelector("h1").textContent = `Gerar Processos · ${titulo || ""} · ${mesAno(s.competencia)}`;
    pagina.querySelector(".pagina__cabecalho .muted").textContent =
      "Um processo de pagamento no UAU por linha 100% OK desta gravação. Confirme linha a linha (botão Gerar) "
      + "ou o lote completo. Linha já gerada nunca é enviada de novo.";
    const bloqueio = !s.liberado ? "Envio ainda não liberado em Parâmetros › Gerar processos no UAU."
      : pausado ? "Envio pausado: use Continuar envio ou Cancelar o restante."
      : andando ? "Envio em andamento." : aConferir ? "Resolva antes as linhas \"Conferir no UAU\"."
      : !aEnviar.length ? "Todas as linhas já têm processo no UAU." : "";
    acoes.innerHTML = `<a class="btn btn--ghost" href="#/historico">← Voltar</a>
      <a class="btn btn--secondary" href="#/historico/${id}">Ver linhas</a>
      <button class="btn btn--secondary" type="button" data-conferir ${andando ? "disabled" : ""}
        title="Confere na UAU se os processos gerados ainda existem; os excluídos lá voltam a ficar pendentes">Conferir no UAU</button>
      <button class="btn btn--primary btn--grande" type="button" data-gerar ${bloqueio ? "disabled" : ""} title="${esc(bloqueio)}">
        ${pausado ? `Pausado: ${inteiro.format(s.andamento.feitos)} de ${inteiro.format(s.andamento.total)}`
          : andando ? `Enviando ${inteiro.format(s.andamento.feitos)} de ${inteiro.format(s.andamento.total)}…`
          : `Gerar lote completo (${inteiro.format(aEnviar.length)})`}</button>`;
    const c = s.contagem;
    // Indicadores clicáveis: filtram a tabela por situação (clicar de novo, ou em "Linhas 100% OK", mostra tudo).
    const qtd = (situacao) => s.linhas.filter((l) => sit(l) === situacao).length;
    if (filtro && !qtd(filtro)) filtro = "";  // a última linha desse filtro mudou de situação: volta a mostrar tudo
    const indicador = (situacao, rotulo, quantidade, classe = "", dica = "") => `<button type="button"
      class="chip chip--filtro ${classe} ${filtro === situacao ? "is-ativo" : ""}" data-filtro-sit="${situacao}"
      aria-pressed="${filtro === situacao}" title="${esc(dica ? `${dica} · ` : "")}Clique para ver só estas linhas"
      ${quantidade ? "" : "disabled"}>${rotulo}: <b>${inteiro.format(quantidade)}</b></button>`;
    const visiveis = filtro ? s.linhas.filter((l) => sit(l) === filtro) : s.linhas;
    conteudo.innerHTML = `
      ${!s.liberado ? `<div class="aviso-status"><span><strong>Envio travado.</strong> Confira o tipo de emissão
        e libere o envio em <a class="link" href="#/parametros">Parâmetros</a>. Enquanto isso, use "Ver envio" para conferir o que seria mandado.</span></div>` : ""}
      ${pausado ? `<div class="aviso-status aviso-status--pausado"><span><strong>Envio pausado</strong>:
        ${inteiro.format(s.andamento.feitos)} de ${inteiro.format(s.andamento.total)} linha(s) já processada(s). A tela que começou
        o envio foi fechada antes do fim. As linhas que faltam ainda não foram mandadas ao UAU.</span>
        <span class="acoes-linha"><button class="btn btn--primary btn--sm" type="button" data-continuar>Continuar envio</button>
        <button class="btn btn--ghost btn--sm" type="button" data-cancelar-envio>Cancelar o restante</button></span></div>` : ""}
      ${andando ? `<div class="barra-progresso" role="progressbar" aria-valuemin="0" aria-valuemax="${s.andamento.total}" aria-valuenow="${s.andamento.feitos}">
        <span style="width:${(100 * s.andamento.feitos / s.andamento.total).toFixed(1)}%"></span></div>` : ""}
      <div class="metricas-processo">
        <button type="button" class="chip chip--filtro ${filtro ? "" : "is-ativo"}" data-filtro-sit="" aria-pressed="${!filtro}"
          title="Mostra todas as linhas">Linhas 100% OK: <b>${inteiro.format(s.linhas.length)}</b></button>
        ${indicador("gerado", "Geradas", qtd("gerado"), "chip--ok")}
        ${s.linhas.some(naFila) ? indicador("integrado", "Aguardando confirmação no UAU", qtd("integrado"), "",
          "Confirme o lote no UAU (Customização › Integrações › Integração Processos Pagamento) e clique em Conferir no UAU") : ""}
        ${c.incompleto ? indicador("incompleto", "Incompletas", qtd("incompleto"), "chip--erro", "Processo criado sem documento fiscal ou sem observação") : ""}
        ${indicador("pendente", "Pendentes", qtd("pendente"))}
        ${indicador("erro", "Com erro", qtd("erro"), qtd("erro") ? "chip--erro" : "")}
        ${aConferir ? indicador("conferir", "Conferir no UAU", aConferir, "chip--erro") : ""}
        <span class="chip">A enviar: <b>${esc(moeda.format(valorAEnviar))}</b></span>
      </div>
      ${filtro ? `<p class="filtro-processos">Mostrando só as linhas <b>${esc(ROTULO_FILTRO[filtro] || filtro)}</b>
        (${inteiro.format(visiveis.length)} de ${inteiro.format(s.linhas.length)}).
        <button type="button" class="link" data-filtro-sit="">Mostrar todas</button></p>` : ""}
      <div class="tabela-wrap"><table class="tabela-processos">
        <thead><tr><th class="num">Linha</th><th>Colaborador</th><th>Empresa / Obra</th><th class="num">Valor</th>
          <th>Situação</th><th class="num">Processo UAU</th><th>Mensagem do UAU</th><th></th></tr></thead>
        <tbody>${visiveis.map((l) => {
          const [classe, rotulo] = SITUACAO_PROCESSO[sit(l)];
          return `<tr>
            <td class="num">${l.numero}</td>
            <td>${esc(l.nome || "")}<br><span class="muted">${esc(cpfMascarado(l.cpf))}</span></td>
            <td>${esc(l.empresa ?? "")} / ${esc(l.obra ?? "")}</td>
            <td class="num">${esc(numero.format(l.valor || 0))}</td>
            <td><span class="selo ${classe}">${rotulo}</span></td>
            <td class="num">${l.numero_processo ? `<b>${esc(l.numero_processo)}</b>` : ""}${l.numero_nota
              ? `<br><span class="muted" title="Número do documento fiscal">doc. ${esc(l.numero_nota)}</span>` : ""}</td>
            <td class="tabela-processos__msg">${esc(l.mensagem || "")}</td>
            <td class="direita"><div class="acoes-linha">
              ${["pendente", "erro", "incompleto"].includes(sit(l)) ? `<button class="btn btn--primary btn--sm" type="button" data-gerar-linha="${l.numero}"
                ${bloqueio && aEnviar.length ? "disabled" : ""} title="${esc(bloqueio && aEnviar.length ? bloqueio
                  : sit(l) === "incompleto" ? "Gera o documento fiscal e grava a observação deste processo" : "Gera o processo só desta linha")}">${
                  { erro: "Reenviar", incompleto: "Completar" }[sit(l)] || "Gerar"}</button>` : ""}
              ${sit(l) === "conferir" ? `<button class="btn btn--secondary btn--sm" type="button" data-informar="${l.numero}">Informar nº</button>
                <button class="btn btn--ghost btn--sm" type="button" data-nao-criado="${l.numero}">Não foi criado</button>` : ""}
              <button class="btn btn--ghost btn--sm" type="button" data-previa="${l.numero}">Ver envio</button></div></td>
          </tr>`;
        }).join("")}</tbody>
      </table></div>`;
    encaixarNaTela(conteudo.querySelector(".tabela-wrap"));
    conteudo.querySelectorAll("[data-filtro-sit]").forEach((b) => b.addEventListener("click", () => {
      filtro = b.dataset.filtroSit === filtro ? "" : b.dataset.filtroSit;
      desenharTela(s);
      conteudo.querySelector(".tabela-wrap").scrollTop = 0;  // novo filtro: a lista começa do topo
    }));

    conteudo.querySelector("[data-continuar]")?.addEventListener("click", () => acompanhar());
    conteudo.querySelector("[data-cancelar-envio]")?.addEventListener("click", async () => {
      if (!window.confirm("Cancelar as linhas que ainda não foram enviadas?\nElas continuam pendentes para um novo Gerar Processos.")) return;
      try { desenhar(await api(`/api/historico/${id}/processos/envio`, { method: "DELETE" })); toast("Envio cancelado. As linhas que faltavam continuam pendentes."); }
      catch (erro) { toast(erro.message, true); }
    });
    acoes.querySelector("[data-conferir]").addEventListener("click", async (evento) => {
      evento.currentTarget.disabled = true;
      try {
        const novo = await conferir();
        if (!novo.conferencia?.liberados && !novo.conferencia?.confirmados && !novo.conferencia?.recuperados) {
          const fila = novo.linhas.filter((l) => l.situacao === "integrado"
            || (l.situacao === "enviando" && String(l.mensagem || "").startsWith("Integrado no UAU"))).length;
          toast(fila ? `${fila} linha(s) ainda aguardando a confirmação do lote no UAU.`
            : `Conferido: os ${novo.conferencia?.verificados ?? 0} processo(s) gerados continuam no UAU.`);
        }
        desenhar(novo);
      } catch (erro) { toast(erro.message, true); evento.currentTarget.disabled = false; }
    });
    acoes.querySelector("[data-gerar]").addEventListener("click", async () => {
      if (!window.confirm(`Gerar ${aEnviar.length} processo(s) de pagamento no UAU, no total de ${moeda.format(valorAEnviar)}?\n\n`
        + "Cada linha vira um processo real no ERP. Linhas já geradas não são enviadas de novo.")) return;
      if (aEnviar.some((l) => !l.incompleto) && !(await conferirSaldoAntesDeGerar(id))) return;
      try { desenhar(await api(`/api/historico/${id}/processos`, { method: "POST" })); acompanhar(); }
      catch (erro) { toast(erro.message, true); }
    });
    conteudo.querySelectorAll("[data-gerar-linha]").forEach((b) => b.addEventListener("click", async () => {
      const l = s.linhas.find((x) => String(x.numero) === b.dataset.gerarLinha);
      const pergunta = l.incompleto
        ? `Completar no UAU o processo ${l.numero_processo} da linha ${l.numero} (documento fiscal e observação)?`
        : `Gerar no UAU o processo da linha ${l.numero} (${l.nome || ""}), no valor de ${moeda.format(l.valor || 0)}?`;
      if (!window.confirm(pergunta)) return;
      if (!l.incompleto && !(await conferirSaldoAntesDeGerar(id, [l.numero]))) return;
      try {
        desenhar(await api(`/api/historico/${id}/processos`, { method: "POST", headers: JSON_HEADERS,
          body: JSON.stringify({ numeros: [l.numero] }) }));
        acompanhar();
      } catch (erro) { toast(erro.message, true); }
    }));
    conteudo.querySelectorAll("[data-previa]").forEach((b) => b.addEventListener("click", async () => {
      try {
        const corpo = await api(`/api/historico/${id}/processos/${b.dataset.previa}/previa`);
        mostrarPrevia(b.dataset.previa, corpo);
      } catch (erro) { toast(erro.message, true); }
    }));
    const resolver = async (numeroLinha, numeroProcesso) => {
      try {
        desenhar(await api(`/api/historico/${id}/processos/${numeroLinha}`, { method: "PUT", headers: JSON_HEADERS,
          body: JSON.stringify({ numero_processo: numeroProcesso }) }));
      } catch (erro) { toast(erro.message, true); }
    };
    conteudo.querySelectorAll("[data-informar]").forEach((b) => b.addEventListener("click", () => {
      const n = window.prompt(`Linha ${b.dataset.informar}: número do processo criado no UAU`);
      if (n && /^\d+$/.test(n.trim())) resolver(b.dataset.informar, Number(n.trim()));
      else if (n) toast("Informe só o número do processo.", true);
    }));
    conteudo.querySelectorAll("[data-nao-criado]").forEach((b) => b.addEventListener("click", () => {
      if (window.confirm(`Confirma que o processo da linha ${b.dataset.naoCriado} NÃO foi criado no UAU?\nA linha volta a ser enviada no próximo "Gerar Processos".`)) {
        resolver(b.dataset.naoCriado, null);
      }
    }));
  };

  const mostrarPrevia = (numeroLinha, corpo) => {
    const caixa = document.createElement("dialog");
    caixa.className = "dialogo-previa";
    caixa.innerHTML = `<h2>Linha ${esc(numeroLinha)} · o que será enviado ao UAU</h2>
      ${corpo.rota ? `<p class="muted">${esc(corpo.rota)}</p>` : ""}
      <pre>${esc(corpo.xml_proc || JSON.stringify(corpo, null, 2))}</pre>
      <div class="acoes-linha"><button class="btn btn--primary" type="button">Fechar</button></div>`;
    caixa.querySelector("button").addEventListener("click", () => caixa.close());
    caixa.addEventListener("close", () => caixa.remove());
    document.body.appendChild(caixa);
    caixa.showModal();
  };

  // Versão publicada: esta tela conduz o envio, pedindo ao servidor uma linha por vez até a fila acabar.
  let conduzindo = false;
  const conduzir = async () => {
    if (conduzindo) return;
    conduzindo = true;
    let feitosAntes = -1;
    try {
      while (location.hash === hashDaTela) {
        let s;
        try {
          s = await api(`/api/historico/${id}/processos/proxima`, { method: "POST" });
        } catch (erro) {
          toast(erro.message, true);
          conduzindo = false;
          const atual = await api(`/api/historico/${id}/processos`).catch(() => null);
          if (atual) desenhar(atual);
          return;
        }
        desenhar(s);
        if (!s.andamento) {
          toast(`Envio concluído: ${s.contagem.gerado} gerado(s), ${s.contagem.erro} com erro.`, Boolean(s.contagem.erro));
          return;
        }
        // Outra aba está enviando a linha da vez: espera um pouco em vez de insistir.
        if (s.andamento.feitos === feitosAntes) await new Promise((r) => setTimeout(r, 2000));
        feitosAntes = s.andamento.feitos;
      }
    } finally { conduzindo = false; }
  };

  // Acompanha o envio até terminar (ou até o usuário sair da tela).
  const acompanhar = async () => {
    const atual = await api(`/api/historico/${id}/processos`).catch(() => null);
    if (atual?.andamento?.passo_a_passo) return conduzir();
    while (location.hash === hashDaTela) {
      await new Promise((r) => setTimeout(r, 2000));
      if (location.hash !== hashDaTela) return;
      const s = await api(`/api/historico/${id}/processos`).catch(() => null);
      if (!s) return;
      desenhar(s);
      if (!s.andamento) {
        toast(`Envio concluído: ${s.contagem.gerado} gerado(s), ${s.contagem.erro} com erro.`, Boolean(s.contagem.erro));
        return;
      }
    }
  };

  desenhar(inicial);
  // Local: acompanha o envio em segundo plano. Publicada: um envio pausado espera o usuário (Continuar / Cancelar).
  if (inicial.andamento && !inicial.andamento.passo_a_passo) acompanhar();
  else if (inicial.andamento && !inicial.andamento.pausado) acompanhar();  // outra aba conduz: acompanha
}

// Resumo (dashboard) de uma gravação: indicadores no topo e rankings por empresa, obra, cargo e tipo.
// Uma cor só (magnitude); o valor fica em texto ao lado da barra e o detalhe aparece ao passar o mouse.
async function resumoHistorico(id, pagina, conteudo, acoes) {
  const r = await api(`/api/historico/${id}/resumo`);
  const [, titulo] = TIPOS_HISTORICO.find(([tipo]) => tipo === r.tipo);
  pagina.querySelector("h1").textContent = `Resumo · ${titulo} · ${mesAno(r.competencia)}`;
  pagina.querySelector(".pagina__cabecalho .muted").textContent =
    `Gravado em ${dataHoraBr(r.gravado_em)}${r.parcial ? ` · gravação parcial: ${inteiro.format(r.totais.incompletas)} linha(s) a completar` : ""}`;
  acoes.innerHTML = acoesGravacao(r, "resumo");
  acoes.querySelector("[data-excluir]").addEventListener("click", () => excluirHistorico(r.id, `${titulo} ${mesAno(r.competencia)}`));

  const t = r.totais;
  const metrica = (rotulo, valor) =>
    `<div class="metrica"><div class="metrica__rotulo">${rotulo}</div><div class="metrica__valor">${valor}</div></div>`;
  const ranking = (tituloBloco, itens, limite = 12) => {
    const maximo = Math.max(...itens.map((i) => i.valor), 0) || 1;
    const visiveis = itens.slice(0, limite);
    const resto = itens.slice(limite);
    const outros = resto.length ? [{ rotulo: `Outros (${resto.length})`, valor: resto.reduce((s, i) => s + i.valor, 0),
      pessoas: resto.reduce((s, i) => s + i.pessoas, 0), linhas: resto.reduce((s, i) => s + i.linhas, 0), outros: true }] : [];
    return `<section class="card painel-bloco">
      <h2 class="card__titulo">${esc(tituloBloco)} <span class="muted">· ${inteiro.format(itens.length)}</span></h2>
      <table class="ranking">
        <thead><tr><th>${esc(tituloBloco.replace(/^Por /, ""))}</th><th class="num">Pessoas</th><th class="num">Valor</th><th class="ranking__barra-col" title="% do total">%<span class="ranking__total"> do total</span></th></tr></thead>
        <tbody>${[...visiveis, ...outros].map((i) => {
          const pct = t.valor ? i.valor / t.valor : 0;
          const dica = `${i.rotulo}: ${moeda.format(i.valor)} · ${(pct * 100).toFixed(1).replace(".", ",")}% · ${inteiro.format(i.pessoas)} pessoa(s) · ${inteiro.format(i.linhas)} linha(s)`;
          return `<tr title="${esc(dica)}" class="${i.outros ? "ranking__outros" : ""}">
            <td>${esc(i.rotulo)}</td>
            <td class="num">${inteiro.format(i.pessoas)}</td>
            <td class="num">${esc(moeda.format(i.valor))}</td>
            <td class="ranking__barra-col"><span class="ranking__barra"><span style="width:${Math.max(2, (i.valor / maximo) * 100).toFixed(1)}%"></span></span>
              <span class="ranking__pct">${(pct * 100).toFixed(1).replace(".", ",")}%</span></td>
          </tr>`;
        }).join("")}</tbody>
      </table>
    </section>`;
  };

  conteudo.innerHTML = `
    <div class="cards-resumo painel-kpis">
      ${metrica("Valor importado", moeda.format(t.valor))}
      ${metrica(r.tipo === "encargos" ? "Linhas de rateio" : "Pessoas", inteiro.format(r.tipo === "encargos" ? t.linhas : t.pessoas))}
      ${metrica("Linhas", inteiro.format(t.linhas))}
      ${metrica("Empresas", inteiro.format(t.empresas))}
      ${metrica("Obras", inteiro.format(t.obras))}
    </div>
    <div class="painel-grade">
      ${ranking("Por empresa", r.por_empresa)}
      ${ranking(r.tipo === "encargos" ? "Por encargo" : "Por tipo de lançamento", r.por_tipo)}
      ${ranking("Por obra", r.por_obra)}
      ${r.tipo === "encargos" ? "" : ranking("Por cargo", r.por_cargo)}
    </div>`;
}

// Legenda: de onde vem cada coluna preenchida.
function renderOrigens(origens) {
  return `<details class="painel-pendencias">
    <summary>Como cada coluna é preenchida <span class="muted">· clique para ver</span></summary>
    <div class="tabela-wrap"><table>
      <thead><tr><th>Coluna</th><th>Origem</th><th>Regra</th></tr></thead>
      <tbody>${origens.map(([coluna, origem, regra]) =>
        `<tr><td><b>${esc(coluna)}</b></td><td>${esc(origem)}</td><td>${esc(regra)}</td></tr>`).join("")}</tbody>
    </table></div>
    <p class="muted rodape-tabela">As demais colunas do modelo ficam vazias.</p>
  </details>`;
}

function estadoVazio(conteudo, acoes) {
  acoes.innerHTML = "";
  conteudo.innerHTML = `
    <div class="card estado-vazio">
      <h2 class="card__titulo">Nenhuma planilha processada</h2>
      <p class="muted">Envie os arquivos da contabilidade na aba Importação para montar a planilha.</p>
      <div class="acoes"><a class="btn btn--primary" href="#/arquivos">Ir para Inserção de Arquivos</a></div>
    </div>`;
}

function renderPendencias(pendencias) {
  if (!pendencias.length) {
    return `<div class="aviso-status aviso-status--ok"><strong>Sem pendências.</strong></div>`;
  }
  const grupos = agrupar(pendencias);
  const erros = pendencias.filter((p) => p.nivel === "erro").length;
  return `<details class="painel-pendencias">
    <summary>${erros ? `${inteiro.format(erros)} pendência(s) impedem a extração` : "Avisos para conferir"}
      <span class="muted">· ${inteiro.format(pendencias.length)} no total · clique para ver</span></summary>
    <div class="pendencias">
      ${grupos.map(([codigo, itens]) => {
        const nivel = itens[0].nivel;
        const link = ROTA_DE_PARA[codigo] ? ` <a href="${ROTA_DE_PARA[codigo]}" class="link">Abrir Preenchimentos →</a>` : "";
        const mesma = itens.every((p) => p.mensagem === itens[0].mensagem);
        return `<details class="pendencia-grupo" ${nivel === "erro" ? "open" : ""}>
          <summary>
            <span class="selo selo--${nivel === "erro" ? "erro" : "aviso"}">${nivel === "erro" ? "Impede" : "Aviso"}</span>
            <span>${esc(ROTULOS_PENDENCIA[codigo] || codigo)}</span>
            <span class="muted">(${inteiro.format(itens.length)})</span>${link}
          </summary>
          ${mesma ? `<p class="pendencia-grupo__explicacao">${esc(itens[0].mensagem)}</p>` : ""}
          <ul>
            ${itens.map((p) => {
              const detalhe = mesma ? "" : ` — ${esc(p.mensagem)}`;
              const quem = p.nome ? `<b>${esc(p.nome)}</b>${p.cpf ? ` · ${esc(cpfMascarado(p.cpf))}` : ""}` : esc(p.mensagem);
              return `<li>${quem}${detalhe}</li>`;
            }).join("")}
          </ul>
        </details>`;
      }).join("")}
    </div>
  </details>`;
}

function mesmaMensagem(itens) {
  return itens.every((p) => p.mensagem === itens[0].mensagem);
}

function agrupar(pendencias) {
  const mapa = new Map();
  for (const p of pendencias) {
    if (!mapa.has(p.codigo)) mapa.set(p.codigo, []);
    mapa.get(p.codigo).push(p);
  }
  return [...mapa.entries()].sort((a, b) => (a[1][0].nivel === b[1][0].nivel ? 0 : a[1][0].nivel === "erro" ? -1 : 1));
}

function renderEstrutura(linhas, listaOrigens = ORIGEM_COLUNAS) {
  const origens = Object.fromEntries(listaOrigens.map(([c, origem, regra]) => [c, `${origem}: ${regra}`]));
  const cabecalho = colunasImportacao.map((c) =>
    `<th class="${ehNumerica(c) ? "num" : ""}" title="${esc(origens[c] ?? "Vazia no modelo")}">${esc(c)}</th>`).join("");
  const corpo = linhas.length
    ? linhas.map((linha) => {
        const faltando = new Set(linha._faltando || []);
        const titulo = [linha._nome, linha._tipo].filter(Boolean).join(" · ");
        return `<tr data-ok="${linha._ok ? "1" : ""}" class="${linha._ok ? "linha-ok" : ""}${linha._tipo ? " linha-estagiario" : ""}" title="${esc(titulo)}">${colunasImportacao.map((c) => {
          const falta = faltando.has(c);
          return `<td class="${ehNumerica(c) ? "num" : ""}${falta ? " celula-falta" : ""}"${falta ? ` title="Falta preencher: ${esc(origens[c] ?? c)}"` : ""}>${
            falta && (linha[c] === null || linha[c] === undefined || linha[c] === "") ? "—" : esc(formatarCelula(c, linha[c]))}</td>`;
        }).join("")}</tr>`;
      }).join("")
    : `<tr><td class="tabela-vazia" colspan="${colunasImportacao.length}">Nenhum valor a pagar no Relatório de Líquidos.</td></tr>`;
  return `<div class="planilha-wrap" role="region" aria-label="Estrutura da planilha IMPORTAÇÃO">
    <table class="planilha">
      <thead><tr>${cabecalho}</tr></thead>
      <tbody>${corpo}</tbody>
    </table>
  </div>
  <p class="muted rodape-tabela">${inteiro.format(linhas.length)} linha(s) · role horizontalmente para ver todas as colunas.</p>`;
}

function ehNumerica(coluna) {
  return ["NUMERO", "EMPRESA", "CODIGOFORNECEDOR", "VALOR", "PRODUTO", "CONTRATO", "GERARDOCFISCAL"].includes(coluna);
}

// ---------------------------------------------------------------- Tabelas
async function viewTabelas(sub) {
  const pagina = montar("tpl-tabelas");
  pagina.querySelectorAll(".subtabs a").forEach((a) => a.classList.toggle("is-ativa", a.dataset.sub === sub));

  const conteudo = pagina.querySelector("#tabelas-conteudo");
  if (sub === "guias") {
    pagina.classList.add("pagina--guias"); // versão compacta, para caber na tela sem rolar
    return montarGuias(conteudo);
  }
  const montarTabela = { empresas: tabelaEmpresas, cargos: tabelaCargos, colaboradores: tabelaColaboradores,
    beneficios: tabelaBeneficios }[sub] || tabelaObras;
  await montarTabela(conteudo);
  encaixarNaTela(conteudo.querySelector(".tabela-wrap"));
}

// A tabela termina no fim da janela: a barra de rolagem lateral fica sempre visível, sem rolar a página.
function encaixarNaTela(wrap) {
  if (!wrap) return;
  const ajustar = () => {
    if (!wrap.isConnected) return window.removeEventListener("resize", ajustar);
    const topo = wrap.getBoundingClientRect().top + window.scrollY;
    wrap.style.maxHeight = `${Math.max(280, window.innerHeight - topo - 16)}px`;
  };
  ajustar();
  window.addEventListener("resize", ajustar);
}

function vazio(texto) {
  return `<div class="tabela-wrap"><p class="tabela-vazia">${esc(texto)}</p></div>`;
}

function filtroHtml() {
  return `<div class="barra-filtro"><input type="search" placeholder="Filtrar…" data-filtro aria-label="Filtrar registros">${botaoPendentes()}</div>`;
}

// Botão "Somente pendentes": ligado ao entrar na subaba, mostra só as linhas que ainda faltam preencher
// (marcadas com data-pendente="1"). Desligado, mostra tudo o que já foi preenchido.
function botaoPendentes() {
  return `<button type="button" class="filtro-pendentes is-ativo" aria-pressed="true" data-so-pendentes
      title="Mostra só o que ainda falta preencher. Clique para ver tudo.">
    <span class="filtro-pendentes__chave" aria-hidden="true"></span>Somente pendentes
    <span class="filtro-pendentes__qtd" data-qtd-pendentes></span></button>`;
}

function ligarPendentes(area) {
  const botao = area.querySelector("[data-so-pendentes]");
  if (!botao) return () => {};
  const lista = area.querySelector(".tabela-wrap, .guias-empresas");
  const aviso = document.createElement("div");
  aviso.className = "aviso-status aviso-status--ok";
  aviso.innerHTML = `<span><strong>Nada pendente nesta aba.</strong> Desligue "Somente pendentes" para ver tudo o que já foi preenchido.</span>`;
  lista?.insertAdjacentElement("afterend", aviso);
  const aplicar = () => {
    const ativo = botao.classList.contains("is-ativo");
    const pendentes = area.querySelectorAll('[data-pendente="1"]').length;
    area.classList.toggle("so-pendentes", ativo);
    botao.setAttribute("aria-pressed", String(ativo));
    botao.querySelector("[data-qtd-pendentes]").textContent = inteiro.format(pendentes);
    const vazio = ativo && pendentes === 0;
    aviso.hidden = !vazio;
    if (lista) lista.hidden = vazio;
  };
  botao.addEventListener("click", () => { botao.classList.toggle("is-ativo"); aplicar(); });
  aplicar();
  return aplicar;
}

function ligarFiltro(conteudo) {
  ligarPendentes(conteudo);
  const filtro = conteudo.querySelector("[data-filtro]");
  if (!filtro) return;
  filtro.addEventListener("input", () => {
    const termo = filtro.value.trim().toLowerCase();
    conteudo.querySelectorAll("tbody tr[data-busca]").forEach((tr) => {
      tr.hidden = Boolean(termo) && !tr.dataset.busca.includes(termo);
    });
  });
}

function seloSituacao(ok, pendente = "Pendente") {
  return ok ? `<span class="selo selo--ok">Mapeada</span>` : `<span class="selo selo--aviso">${esc(pendente)}</span>`;
}

const botaoLimpar = (temValor) =>
  `<button class="btn btn--ghost btn--sm" data-limpar type="button" title="Limpar este preenchimento" ${temValor ? "" : "hidden"}>Limpar</button>`;

// ---------------------------------------------------------------- Rascunho (alterações não gravadas)
// Nas abas do DE/PARA o usuário preenche à vontade; nada vai para o banco até clicar em Gravar.
// Sair da tela (outra aba, outro menu ou fechar o navegador) com alterações pendentes pede confirmação.
let rascunhoAtual = null;

function temAlteracoes() {
  return Boolean(rascunhoAtual && rascunhoAtual.alteracoes.size);
}

window.addEventListener("beforeunload", (evento) => {
  if (temAlteracoes()) { evento.preventDefault(); evento.returnValue = ""; }
});

// gravar(entradas) recebe [[chave, dados]] e devolve { gravadas: [chaves], erros: [mensagens] }.
function iniciarRascunho(conteudo, { gravar, recarregar }) {
  const alteracoes = new Map();
  const controles = new Map(); // chave -> { confirmar() } para atualizar a linha depois de gravar
  const barra = document.createElement("div");
  barra.className = "barra-gravar";
  // Os botões são criados uma vez só: o clique em Gravar tira o foco do campo e atualiza a barra;
  // se os botões fossem recriados nesse momento, o clique se perderia.
  barra.innerHTML = `<span data-texto></span>
    <div class="acoes-linha" data-botoes>
      <button class="btn btn--ghost btn--sm" data-descartar type="button">Descartar</button>
      <button class="btn btn--primary btn--sm" data-gravar type="button">Gravar</button>
    </div>`;
  conteudo.prepend(barra);
  const texto = barra.querySelector("[data-texto]");
  const botoes = barra.querySelector("[data-botoes]");

  const desenhar = () => {
    const total = alteracoes.size;
    const invalidas = [...alteracoes.values()].filter((d) => d.invalido).length;
    barra.classList.toggle("is-pendente", total > 0);
    botoes.hidden = !total;
    texto.innerHTML = total
      ? `<b>${inteiro.format(total)}</b> alteração(ões) não gravada(s)${invalidas
          ? ` · <span class="texto-erro">${inteiro.format(invalidas)} com texto fora da lista</span>` : ""}`
      : `<span class="muted">Nenhuma alteração pendente. Preencha os campos e clique em Gravar.</span>`;
  };

  barra.addEventListener("click", async (evento) => {
    if (evento.target.closest("[data-descartar]")) {
      if (!window.confirm("Descartar todas as alterações não gravadas?")) return;
      alteracoes.clear();
      return recarregar();
    }
    const botao = evento.target.closest("[data-gravar]");
    if (!botao) return;
    const invalidas = [...alteracoes.values()].filter((d) => d.invalido).length;
    if (invalidas) {
      return toast(`${invalidas} campo(s) com texto que não está na lista. Escolha uma opção da lista ou limpe o campo.`, true);
    }
    const exclusoes = [...alteracoes.values()].filter((d) => !d.valor).length;
    if (exclusoes && !window.confirm(`${exclusoes} preenchimento(s) serão apagados ao gravar. Confirmar?`)) return;
    botao.disabled = true;
    botao.textContent = "Gravando…";
    const total = alteracoes.size;
    let resultado;
    try {
      resultado = await gravar([...alteracoes.entries()]);
    } catch (erro) {
      resultado = { gravadas: [], erros: [erro.message] };
    }
    resultado.gravadas.forEach((chave) => { alteracoes.delete(chave); controles.get(chave)?.confirmar(); });
    if (!resultado.erros.length) {
      toast(`${inteiro.format(total)} alteração(ões) gravada(s).`);
      alteracoes.clear();
      return recarregar();
    }
    toast(`Gravadas ${inteiro.format(resultado.gravadas.length)} de ${inteiro.format(total)}. ${resultado.erros.join(" · ")}`, true);
    botao.disabled = false;
    botao.textContent = "Gravar";
    desenhar();
  });

  const rascunho = {
    alteracoes, controles,
    marcar(chave, dados) { alteracoes.set(chave, dados); desenhar(); },
    desmarcar(chave) { alteracoes.delete(chave); desenhar(); },
  };
  rascunhoAtual = rascunho;
  desenhar();
  return rascunho;
}

// Grava as alterações linha a linha, até 6 ao mesmo tempo. fn(chave, dados) lança erro se falhar.
async function gravarUmPorUm(entradas, fn, simultaneas = 6) {
  const gravadas = [];
  const erros = [];
  const fila = [...entradas];
  const trabalhar = async () => {
    while (fila.length) {
      const [chave, dados] = fila.shift();
      try {
        await fn(chave, dados);
        gravadas.push(chave);
      } catch (erro) {
        erros.push(erro.message);
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(simultaneas, fila.length) }, trabalhar));
  return { gravadas, erros };
}

// Liga um campo de autocompletar ao rascunho: compara com o valor gravado e marca ou desmarca a alteração.
// Texto que não veio da lista fica marcado como inválido e impede a gravação.
function ligarRascunho(rascunho, { campo, chave, aoMudar }) {
  const tr = campo.closest("tr");
  const situacao = tr.querySelector("[data-situacao]");
  let situacaoGravada = situacao ? situacao.innerHTML : "";
  const limpar = tr.querySelector("[data-limpar]");

  const avaliar = () => {
    const texto = campo.value.trim();
    const valor = campo.dataset.valor || "";
    const original = campo.dataset.original || "";
    const estado = texto && !valor ? "invalido" : valor === original ? "igual" : "alterado";
    if (estado === "igual") rascunho.desmarcar(chave);
    else rascunho.marcar(chave, estado === "invalido" ? { invalido: true } : { valor: valor || null });
    tr.classList.toggle("is-alterada", estado !== "igual");
    if (situacao) {
      situacao.innerHTML = estado === "igual" ? situacaoGravada
        : estado === "invalido" ? `<span class="selo selo--erro">Escolha da lista</span>`
        : valor ? `<span class="selo selo--info">Não gravado</span>`
        : `<span class="selo selo--info">Será limpo ao gravar</span>`;
    }
    if (limpar) limpar.hidden = !texto;
    if (aoMudar) aoMudar(valor);
  };
  campo.addEventListener("blur", avaliar);
  campo.addEventListener("input", () => { if (!campo.value.trim()) avaliar(); });
  limpar?.addEventListener("click", () => {
    if (!window.confirm(`Limpar "${campo.value.trim()}" desta linha?\nO preenchimento é apagado quando você clicar em Gravar.`)) return;
    campo.value = "";
    campo.dataset.valor = "";
    campo.classList.remove("is-invalido");
    avaliar();
  });
  rascunho.controles.set(chave, {
    confirmar() {
      campo.dataset.original = campo.dataset.valor || "";
      tr.classList.remove("is-alterada");
      situacaoGravada = `<span class="selo selo--ok">Gravado</span>`;
      if (situacao) situacao.innerHTML = situacaoGravada;
    },
  });
  return avaliar;
}

// ---------------------------------------------------------------- Autocompletar
// Campo de texto com sugestões: filtra pelo começo do código ou de qualquer palavra da descrição.
// O valor escolhido fica em campo.dataset.valor; texto digitado sem escolher da lista não vale.
function semAcento(texto) {
  return String(texto ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

const listaSugestoes = document.createElement("ul");
listaSugestoes.className = "sugestoes";
listaSugestoes.setAttribute("role", "listbox");
listaSugestoes.hidden = true;
document.body.appendChild(listaSugestoes);
listaSugestoes.addEventListener("mousedown", (evento) => evento.preventDefault()); // mantém o foco no campo
let campoSugestoes = null; // campo dono da lista aberta

function posicionarSugestoes() {
  if (!campoSugestoes) return;
  const r = campoSugestoes.getBoundingClientRect();
  Object.assign(listaSugestoes.style, {
    left: `${r.left + window.scrollX}px`, top: `${r.bottom + window.scrollY + 2}px`, width: `${Math.max(r.width, 360)}px`,
  });
}
// Página ou tabela rolou: a lista acompanha o campo.
window.addEventListener("scroll", (evento) => {
  if (evento.target !== listaSugestoes && !listaSugestoes.hidden) posicionarSugestoes();
}, true);
window.addEventListener("resize", posicionarSugestoes);

// Planejamento de uma obra na UAU (produtos e vínculos), pedido uma vez por obra enquanto a página estiver aberta.
const planejamentosObra = new Map();
function planejamentoDaObra(empresa, obra) {
  const chave = `${empresa}|${obra}`;
  if (!planejamentosObra.has(chave)) {
    const pedido = api(`/api/uau/planejamento-obra?empresa=${encodeURIComponent(empresa)}&obra=${encodeURIComponent(obra)}`);
    pedido.catch(() => planejamentosObra.delete(chave)); // falhou: tenta de novo na próxima vez
    planejamentosObra.set(chave, pedido);
  }
  return planejamentosObra.get(chave);
}

// Várias obras de uma vez (uma chamada; o servidor consulta a UAU em paralelo). O navegador só abre 6 conexões por
// vez, então uma chamada por obra deixava as telas esperando em fila. Depois, planejamentoDaObra usa o resultado.
async function precarregarPlanejamentos(obras) {
  const faltam = [...new Set(obras.filter(([e, o]) => e !== null && e !== undefined && o).map(([e, o]) => `${e}|${o}`))]
    .filter((chave) => !planejamentosObra.has(chave));
  if (!faltam.length) return;
  let resposta;
  try {
    resposta = await api(`/api/uau/planejamento-obras?obras=${encodeURIComponent(faltam.join(","))}`);
  } catch (_) { return; } // cada obra é consultada sozinha quando a tela pedir
  Object.entries(resposta).forEach(([chave, plano]) => {
    if (!plano.erro) planejamentosObra.set(chave, Promise.resolve(plano));
  });
}

// config: { carregar: () => lista | Promise<lista>, valor: (o) => código, rotulo: (o) => texto da sugestão,
//           exibir: (o) => texto no campo depois de escolher (padrão: o código), nome, vazio, aoEscolher }.
// A lista é carregada no primeiro foco. Ao entrar no campo, mostra todas as opções.
function ligarAutocompletar(campo, config, maximo = 50) {
  const { carregar, valor, rotulo, exibir = valor, nome = "item(ns)", vazio: textoVazio = "Nada encontrado", aoEscolher } = config;
  let itens = null;       // null = ainda não carregou
  let carregando = null;
  let erroCarga = "";
  let filtrados = [];
  let ativo = -1;
  let mostrarTudo = false; // logo após o foco: lista completa até o usuário digitar

  const montarItens = (opcoes) => opcoes.map((o) => ({
    valor: String(valor(o)), texto: rotulo(o), exibir: String(exibir(o)), original: o,
    palavras: semAcento(rotulo(o)).split(/[\s\-—–/().,]+/).filter(Boolean),
  }));
  const garantirItens = () => {
    if (itens || carregando) return carregando;
    carregando = Promise.resolve(carregar())
      .then((opcoes) => { itens = montarItens(opcoes); })
      .catch((erro) => { itens = []; erroCarga = erro.message; })
      .finally(() => { carregando = null; });
    return carregando;
  };

  const fechar = () => { listaSugestoes.hidden = true; ativo = -1; campoSugestoes = null; };
  const escolher = (item) => {
    campo.value = item.exibir;
    campo.dataset.valor = item.valor;
    campo.title = item.texto;
    campo.classList.remove("is-invalido");
    fechar();
    if (aoEscolher) aoEscolher(item.original);
  };
  const mostrar = (html) => {
    campoSugestoes = campo;
    posicionarSugestoes();
    listaSugestoes.innerHTML = html;
    listaSugestoes.hidden = false;
  };
  const desenhar = () => {
    if (document.activeElement !== campo) return;
    if (!itens) return mostrar(`<li class="sugestoes__mais">Carregando ${esc(nome)} da UAU…</li>`);
    if (erroCarga) return mostrar(`<li class="sugestoes__mais">Não foi possível carregar: ${esc(erroCarga)}</li>`);
    mostrar(filtrados.length
      ? filtrados.slice(0, maximo).map((item, i) =>
          `<li role="option" data-i="${i}" class="${i === ativo ? "is-ativa" : ""}">${esc(item.texto)}</li>`).join("")
        + (filtrados.length > maximo ? `<li class="sugestoes__mais">+ ${filtrados.length - maximo} ${esc(nome)}. Continue digitando…</li>` : "")
      : `<li class="sugestoes__mais">${esc(textoVazio)}${campo.value.trim() ? ` começando com "${esc(campo.value.trim())}"` : ""}.</li>`);
    listaSugestoes.querySelectorAll("[data-i]").forEach((li) =>
      li.addEventListener("click", () => escolher(filtrados[Number(li.dataset.i)])));
    listaSugestoes.querySelector(".is-ativa")?.scrollIntoView({ block: "nearest" });
  };
  const filtrar = () => {
    const termo = mostrarTudo ? "" : semAcento(campo.value.trim());
    filtrados = !itens ? [] : termo
      ? itens.filter((item) => item.palavras.some((p) => p.startsWith(termo)) || semAcento(item.texto).startsWith(termo))
      : itens;
    const atual = filtrados.findIndex((item) => item.valor === campo.dataset.valor);
    ativo = atual >= 0 ? atual : filtrados.length ? 0 : -1;
    desenhar();
  };
  const exato = () => (itens || []).find((item) =>
    [item.valor, item.exibir].some((v) => semAcento(v) === semAcento(campo.value.trim())));

  const abrir = () => {
    if (campo.readOnly || campo.disabled) return;
    filtrar();
    garantirItens()?.then(filtrar);
  };
  campo.addEventListener("focus", () => { mostrarTudo = true; campo.select(); abrir(); });
  campo.addEventListener("input", () => { mostrarTudo = false; campo.dataset.valor = ""; abrir(); });
  campo.addEventListener("keydown", (evento) => {
    if (listaSugestoes.hidden && ["ArrowDown", "ArrowUp"].includes(evento.key)) return filtrar();
    const total = Math.min(filtrados.length, maximo);
    if (evento.key === "ArrowDown" && total) { ativo = (ativo + 1) % total; desenhar(); evento.preventDefault(); }
    else if (evento.key === "ArrowUp" && total) { ativo = (ativo - 1 + total) % total; desenhar(); evento.preventDefault(); }
    else if ((evento.key === "Enter" || evento.key === "Tab") && !listaSugestoes.hidden && ativo >= 0) {
      escolher(filtrados[ativo]);
      if (evento.key === "Enter") evento.preventDefault();
    } else if (evento.key === "Escape") fechar();
  });
  campo.addEventListener("blur", () => {
    fechar();
    mostrarTudo = false;
    if (!campo.dataset.valor) {
      // Aceita o código digitado por extenso; qualquer outro texto fica marcado como inválido.
      const item = exato();
      if (item) escolher(item);
      else campo.classList.toggle("is-invalido", Boolean(campo.value.trim()));
    }
  });
}

// Empresas e obras da UAU guardadas na tela por 10 minutos (e esquecidas em "Atualizar dados da UAU"): trocar de aba
// não pede tudo de novo. As obras vêm numa chamada só (antes era uma por empresa).
const listasUau = new Map();
function listaUau(caminho) {
  const guardada = listasUau.get(caminho);
  if (guardada && Date.now() - guardada.em < 10 * 60_000) return guardada.pedido;
  const pedido = api(caminho);
  pedido.catch(() => listasUau.delete(caminho)); // falhou: tenta de novo na próxima vez
  listasUau.set(caminho, { pedido, em: Date.now() });
  return pedido;
}
function esquecerUauNaTela() {
  listasUau.clear();
  planejamentosObra.clear();
}

// Ao abrir o sistema, empresas e obras são lidas de novo na UAU em segundo plano (a tela não espera): uma empresa
// ou obra cadastrada no ERP aparece sem precisar de "Atualizar dados da UAU". Chegando empresa nova, a tela de
// Preenchimentos aberta é montada de novo (se não houver alteração por gravar).
async function atualizarCadastrosUauAoAbrir() {
  const empresasAntes = listasUau.get("/api/uau/consultas/empresas")?.pedido.catch(() => null);
  const pedirNovo = (caminho, novo) => {
    const pedido = api(novo, { semIndicador: true });
    pedido.then(() => listasUau.set(caminho, { pedido, em: Date.now() })).catch(() => {});
    return pedido;
  };
  try {
    const [antes, empresas] = await Promise.all([
      empresasAntes || api("/api/uau/consultas/empresas", { semIndicador: true }).catch(() => null),
      pedirNovo("/api/uau/consultas/empresas", "/api/uau/consultas/empresas?atualizar=1"),
      pedirNovo("/api/uau/obras", "/api/uau/obras?atualizar=1"),
    ]);
    const conhecidas = new Set((antes || []).map((e) => Number(e.Codigo_emp)));
    const novas = antes ? empresas.filter((e) => !conhecidas.has(Number(e.Codigo_emp))) : [];
    if (!novas.length) return;
    toast(`${novas.length} empresa(s) nova(s) da UAU: ${novas.slice(0, 3).map((e) => `${e.Codigo_emp} – ${e.Desc_emp}`).join(", ")}`
      + (novas.length > 3 ? "…" : ""));
    if (location.hash.startsWith("#/preenchimentos") && !temAlteracoes()) rotear();
  } catch (_) { /* UAU fora: vale o que já estava guardado */ }
}

// Nomes da UAU (empresas ativas e obras de cada empresa), para mostrar a descrição ao lado dos códigos.
async function nomesUau(empresas) {
  const nomesEmpresa = new Map();
  const obrasPorEmpresa = {};
  const falhas = [];
  await Promise.all([
    listaUau("/api/uau/consultas/empresas")
      .then((lista) => lista.forEach((e) => nomesEmpresa.set(Number(e.Codigo_emp), e.Desc_emp)))
      .catch((erro) => falhas.push(`empresas: ${erro.message}`)),
    !empresas.length ? null : listaUau("/api/uau/obras")
      // Só as obras cadastradas em cada empresa na UAU (a API devolve as obras de todas as empresas).
      .then((lista) => empresas.forEach((emp) => {
        obrasPorEmpresa[emp] = lista.filter((o) => String(o.Empresa_obr).trim() === String(emp));
      }))
      .catch((erro) => {
        empresas.forEach((emp) => { obrasPorEmpresa[emp] = []; });
        falhas.push(`obras: ${erro.message}`);
      }),
  ]);
  const nomeObra = (emp, obra) => (obrasPorEmpresa[emp] || []).find((o) => o.Cod_obr === obra)?.Descr_obr;
  return { nomesEmpresa, obrasPorEmpresa, nomeObra, falhas };
}

const codigoENome = (codigo, nome) => (codigo === null || codigo === undefined || codigo === ""
  ? `<span class="muted">—</span>` : `<b>${esc(codigo)}</b>${nome ? ` – ${esc(nome)}` : ""}`);

// ---------------------------------------------------------------- Empresa
// Empresa da contabilidade -> empresa ativa da UAU. O campo mostra o número; o nome fica na coluna ao lado.
async function tabelaEmpresas(conteudo) {
  const valores = await api("/api/contabilidade/valores");
  if (!valores.empresas.length) {
    conteudo.innerHTML = vazio("Nenhuma empresa ainda. Envie os arquivos na aba Importação para listar as empresas da contabilidade.");
    return;
  }
  let empresasUau;
  try {
    empresasUau = await listaUau("/api/uau/consultas/empresas");
  } catch (erro) {
    conteudo.innerHTML = vazio(`Não foi possível ler as empresas ativas da UAU: ${erro.message}`);
    return;
  }
  const nomeUau = new Map(empresasUau.map((e) => [Number(e.Codigo_emp), e.Desc_emp]));
  const ordenadas = [...empresasUau].sort((a, b) => Number(a.Codigo_emp) - Number(b.Codigo_emp));
  const nomeCelula = (numero) => {
    if (numero === null || numero === undefined || numero === "") return `<span class="muted">—</span>`;
    return nomeUau.has(Number(numero)) ? esc(nomeUau.get(Number(numero)))
      : `<span class="selo selo--erro">Empresa ${esc(numero)} inativa na UAU</span>`;
  };

  conteudo.innerHTML = `${filtroHtml()}
    <div class="tabela-wrap"><table>
      <thead><tr><th class="num">Cód. contabilidade</th><th>Razão social (contabilidade)</th>
        <th>Nº empresa UAU</th><th>Nome da empresa na UAU</th><th>Situação</th><th></th></tr></thead>
      <tbody>${valores.empresas.map((e) => `
        <tr data-pendente="${e.empresa_erp !== null && e.empresa_erp !== undefined && nomeUau.has(Number(e.empresa_erp)) ? "" : "1"}"
          data-busca="${esc(`${e.cod_empresa} ${e.razao} ${e.empresa_erp ?? ""} ${nomeUau.get(Number(e.empresa_erp)) ?? ""}`.toLowerCase())}">
          <td class="num">${esc(e.cod_empresa)}</td><td>${esc(e.razao)}</td>
          <td><input type="text" class="input-codigo" autocomplete="off" placeholder="Nº ou nome…" data-empresa="${esc(e.cod_empresa)}"
            data-valor="${esc(e.empresa_erp ?? "")}" data-original="${esc(e.empresa_erp ?? "")}" value="${esc(e.empresa_erp ?? "")}"
            aria-label="Número da empresa UAU de ${esc(e.razao)}"></td>
          <td data-nome-uau>${nomeCelula(e.empresa_erp)}</td>
          <td data-situacao>${seloSituacao(e.empresa_erp && nomeUau.has(Number(e.empresa_erp)))}</td>
          <td class="direita">${botaoLimpar(e.empresa_erp !== null && e.empresa_erp !== undefined)}</td>
        </tr>`).join("")}</tbody>
    </table></div>`;
  ligarFiltro(conteudo);

  const rascunho = iniciarRascunho(conteudo, {
    recarregar: () => tabelaEmpresas(conteudo),
    gravar: (entradas) => gravarUmPorUm(entradas, (cod, dados) => (dados.valor
      ? api("/api/depara/empresas", { method: "PUT", headers: JSON_HEADERS,
          body: JSON.stringify({ cod_empresa_contabilidade: Number(cod), empresa_erp: Number(dados.valor) }) })
      : api(`/api/depara/empresas/${encodeURIComponent(cod)}`, { method: "DELETE" }))),
  });
  conteudo.querySelectorAll("[data-empresa]").forEach((campo) => {
    const nome = campo.closest("tr").querySelector("[data-nome-uau]");
    const avaliar = ligarRascunho(rascunho, { campo, chave: campo.dataset.empresa,
      aoMudar: (valor) => { nome.innerHTML = nomeCelula(valor); } });
    ligarAutocompletar(campo, {
      carregar: () => ordenadas, valor: (e) => e.Codigo_emp, rotulo: (e) => `${e.Codigo_emp} — ${e.Desc_emp}`,
      nome: "empresa(s)", vazio: "Nenhuma empresa ativa na UAU", aoEscolher: avaliar,
    });
  });
}

// ---------------------------------------------------------------- Obra
// Empresa contábil + centro de custo -> obra ativa da UAU da empresa definida na aba Empresa.
// O campo mostra o código; descrição e produto ficam nas colunas ao lado.
async function tabelaObras(conteudo) {
  const valores = await api("/api/contabilidade/valores");
  if (!valores.centros.length) {
    conteudo.innerHTML = vazio("Nenhum centro de custo ainda. Envie os arquivos na aba Importação para listar as obras da contabilidade.");
    return;
  }
  const empresasErp = [...new Set(valores.centros.map((c) => c.empresa_erp).filter((e) => e !== null && e !== undefined))];
  const { obrasPorEmpresa, nomeObra, falhas } = await nomesUau(empresasErp);

  const obraValida = (emp, obra) => (obrasPorEmpresa[emp] || []).some((o) => o.Cod_obr === obra);
  const situacaoObra = (c) => (c.obra_erp && !obraValida(c.empresa_erp, c.obra_erp)
    ? `<span class="selo selo--erro">${esc(c.obra_erp)} não existe na empresa ${esc(c.empresa_erp)}</span>`
    : seloSituacao(c.obra_erp));

  conteudo.innerHTML = `
    ${falhas.length ? `<div class="aviso-status"><strong>Não foi possível ler as obras da UAU</strong> (${esc(falhas.join(" · "))})</div>` : ""}
    ${filtroHtml()}
    <div class="tabela-wrap"><table>
      <thead><tr><th>Cód. empresa contabilidade – Centro de custo (contabilidade)</th>
        <th class="num">Empresa UAU</th><th>Obra UAU</th><th>Descrição da obra</th><th>Produto</th><th>Situação</th><th></th></tr></thead>
      <tbody>${valores.centros.map((c) => {
        const chave = `${c.cod_empresa}|${c.chave}`;
        const temEmpresa = c.empresa_erp !== null && c.empresa_erp !== undefined;
        const valida = obraValida(c.empresa_erp, c.obra_erp);
        return `
        <tr data-pendente="${temEmpresa && valida ? "" : "1"}"
          data-busca="${esc(`${c.cod_empresa} ${c.descricao} ${c.empresa_erp ?? ""} ${c.obra_erp ?? ""} ${nomeObra(c.empresa_erp, c.obra_erp) ?? ""}`.toLowerCase())}">
          <td><b>${esc(c.cod_empresa)}</b> – ${esc(c.descricao)}</td>
          <td class="num">${temEmpresa ? esc(c.empresa_erp) : `<a class="link" href="#/preenchimentos/empresas">definir na aba Empresa</a>`}</td>
          <td>${temEmpresa
            ? `<input type="text" class="input-codigo" autocomplete="off" placeholder="Código ou nome da obra…"
                data-obra="${esc(chave)}" data-empresa-erp="${esc(c.empresa_erp)}" data-valor="${esc(valida ? c.obra_erp : "")}"
                data-original="${esc(c.obra_erp ?? "")}" value="${esc(c.obra_erp ?? "")}" aria-label="Obra UAU de ${esc(c.descricao)}">`
            : `<span class="muted">—</span>`}</td>
          <td data-desc-obra>${esc(nomeObra(c.empresa_erp, c.obra_erp) ?? "")}</td>
          <td data-produto><span class="muted">—</span></td>
          <td data-situacao>${temEmpresa ? situacaoObra(c) : seloSituacao(false)}</td>
          <td class="direita">${temEmpresa ? botaoLimpar(Boolean(c.obra_erp)) : ""}</td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>`;
  ligarFiltro(conteudo);

  // Produto da obra, lido do planejamento na UAU. Preenchido depois que a tabela aparece.
  const mostrarProduto = async (campo, obra) => {
    const td = campo.closest("tr").querySelector("[data-produto]");
    if (!obra) { td.innerHTML = `<span class="muted">—</span>`; return; }
    td.innerHTML = `<span class="muted">Carregando…</span>`;
    try {
      const { produtos } = await planejamentoDaObra(campo.dataset.empresaErp, obra);
      if (campo.dataset.valor !== obra) return; // a obra mudou no meio
      td.innerHTML = produtos.length
        ? produtos.map((p) => `<b>${esc(p.produto)}</b>${p.descricao ? ` – ${esc(p.descricao)}` : ""}`
            + (p.contrato !== 1 ? ` <span class="muted">(contrato ${esc(p.contrato)})</span>` : "")).join("<br>")
        : `<span class="selo selo--aviso">Sem planejamento na UAU</span>`;
    } catch (erro) {
      td.innerHTML = `<span class="muted">Não foi possível ler (${esc(erro.message)})</span>`;
    }
  };

  const centroDe = (chave) => valores.centros.find((c) => `${c.cod_empresa}|${c.chave}` === chave);
  const rascunho = iniciarRascunho(conteudo, {
    recarregar: () => tabelaObras(conteudo),
    gravar: (entradas) => gravarUmPorUm(entradas, (chave, dados) => {
      const c = centroDe(chave);
      return dados.valor
        ? api("/api/depara/obras", { method: "PUT", headers: JSON_HEADERS,
            body: JSON.stringify({ cod_empresa_contabilidade: c.cod_empresa, centro_descricao: c.descricao, obra_erp: dados.valor }) })
        : api("/api/depara/obras/limpar", { method: "POST", headers: JSON_HEADERS,
            body: JSON.stringify({ cod_empresa_contabilidade: c.cod_empresa, centro_chave: c.chave }) });
    }),
  });
  conteudo.querySelectorAll("[data-obra]").forEach((campo) => {
    const emp = campo.dataset.empresaErp;
    const descricao = campo.closest("tr").querySelector("[data-desc-obra]");
    const avaliar = ligarRascunho(rascunho, { campo, chave: campo.dataset.obra, aoMudar: (obra) => {
      descricao.textContent = obra ? nomeObra(emp, obra) ?? "" : "";
      mostrarProduto(campo, obra);
    } });
    ligarAutocompletar(campo, { carregar: () => obrasPorEmpresa[emp] || [], valor: (o) => o.Cod_obr,
      rotulo: (o) => `${o.Cod_obr} — ${o.Descr_obr}`, nome: "obra(s)", vazio: "Nenhuma obra desta empresa", aoEscolher: avaliar });
    if (campo.dataset.valor) mostrarProduto(campo, campo.dataset.valor);
  });
}

// ---------------------------------------------------------------- Cargo
// Empresa - obra - cargo da contabilidade -> código de vínculo de planejamento (preenchido pelo operador).
async function tabelaCargos(conteudo) {
  const valores = await api("/api/contabilidade/valores");
  const linhas = valores.cargos;
  if (!linhas.length) {
    conteudo.innerHTML = vazio("Nenhum cargo ainda. Envie os arquivos na aba Importação para listar empresa, obra e cargo da contabilidade.");
    return;
  }

  const empresasErp = [...new Set(linhas.filter((l) => l.obra_erp).map((l) => l.empresa_erp))];
  // Mês do saldo: o mês de planejamento (MESPL) da aba Preenchimentos, no formato da UAU (MM/AAAA).
  let mesPl = "";
  const [{ nomesEmpresa, nomeObra }] = await Promise.all([
    nomesUau(empresasErp),
    api("/api/preenchimentos").then((p) => {
      const [ano, mes] = String(p.mes_planejamento || "").split("-");
      if (ano && mes) mesPl = `${mes}/${ano}`;
    }).catch(() => {}),
  ]);

  const chaveLinha = (l) => `${l.cod_empresa}|${l.centro_chave}|${l.cargo_chave}`;
  const pronta = (l) => l.empresa_erp !== null && l.empresa_erp !== undefined && Boolean(l.obra_erp);
  const destinoUau = (l) => {
    if (l.empresa_erp === null || l.empresa_erp === undefined) {
      return `<a class="link" href="#/preenchimentos/empresas">definir na aba Empresa</a>`;
    }
    const empresa = codigoENome(l.empresa_erp, nomesEmpresa.get(Number(l.empresa_erp)));
    if (!l.obra_erp) return `${empresa}<br><a class="link" href="#/preenchimentos/obras">definir na aba Obra</a>`;
    return `${empresa}<br>${codigoENome(l.obra_erp, nomeObra(l.empresa_erp, l.obra_erp))}`;
  };
  const prontas = linhas.filter(pronta);

  conteudo.innerHTML = `
    <p class="muted">${inteiro.format(linhas.length)} combinação(ões) empresa – obra – cargo da contabilidade ·
      ${inteiro.format(prontas.length)} com empresa e obra da UAU definidas · ${inteiro.format(prontas.filter((l) => !l.insumo).length)} aguardando o vínculo de planejamento.</p>
    ${filtroHtml()}
    <div class="tabela-wrap"><table class="tabela-cargos">
      <thead><tr><th>Empresa – Obra – Cargo (contabilidade)</th><th>Empresa / Obra UAU</th>
        <th>Vínculo de planejamento</th><th>Descrição do vínculo</th><th>Código do item</th><th>Código do serviço</th>
        <th>Descrição do serviço</th><th class="num">Saldo planejamento${mesPl ? ` (${esc(mesPl)})` : ""}</th>
        <th>Situação</th><th></th></tr></thead>
      <tbody>${linhas.map((l) => `
        <tr data-linha="${esc(chaveLinha(l))}" data-pendente="${l.insumo ? "" : "1"}" data-busca="${esc(`${l.cod_empresa} ${l.centro} ${l.cargo} ${l.empresa_erp ?? ""} ${l.obra_erp ?? ""} ${nomeObra(l.empresa_erp, l.obra_erp) ?? ""} ${l.insumo ?? ""}`.toLowerCase())}">
          <td>${l.fonte === "miraus" ? `<span class="selo selo--info" title="Função do Líquido da Folha da Contabilidade Miraus (sempre empresa 43, obra P021C)">Miraus</span> ${esc(l.centro)}`
            : l.beneficio ? `<span class="selo selo--info" title="Função vinda da planilha de benefício admissional (empresa e obra do UAU)">Benefício</span> ${esc(l.centro)}`
            : `<b>${esc(l.cod_empresa)}</b> – ${esc(l.centro)}`} – <b>${esc(l.cargo)}</b></td>
          <td>${destinoUau(l)}</td>
          <td>${pronta(l) ? `<input class="input-codigo" type="text" autocomplete="off" data-insumo data-valor="${esc(l.insumo ?? "")}"
            data-original="${esc(l.insumo ?? "")}" value="${esc(l.insumo ?? "")}" placeholder="Código ou nome do vínculo…"
            aria-label="Vínculo de planejamento de ${esc(l.cargo)}">` : `<span class="muted">—</span>`}</td>
          <td data-det="descricao"></td><td data-det="item"></td><td data-det="servico"></td>
          <td data-det="descricao_servico"></td><td class="num" data-det="saldo"></td>
          <td data-situacao>${pronta(l) ? seloSituacao(l.insumo) : seloSituacao(false)}</td>
          <td class="direita">${pronta(l) ? botaoLimpar(Boolean(l.insumo)) : ""}</td>
        </tr>`).join("")}</tbody>
    </table></div>`;
  ligarFiltro(conteudo);

  // Detalhes do vínculo no planejamento da obra (ConsultarSaldoSIPlanejada): descrição, item, serviço e saldo
  // do mês de planejamento. Um vínculo com vários itens/serviços na obra mostra um por linha.
  const mostrarDetalhe = async (tr, l, insumo) => {
    const celulas = Object.fromEntries([...tr.querySelectorAll("[data-det]")].map((td) => [td.dataset.det, td]));
    const preencher = (dados) => Object.entries(celulas).forEach(([k, td]) => { td.innerHTML = dados[k] ?? ""; });
    tr.dataset.detalhe = insumo;
    if (!insumo) return preencher({});
    preencher({ descricao: `<span class="muted">Carregando…</span>` });
    let vinculo;
    try {
      vinculo = (await planejamentoDaObra(l.empresa_erp, l.obra_erp)).vinculos.find((v) => v.codigo === insumo);
    } catch (erro) {
      if (tr.dataset.detalhe === insumo) preencher({ descricao: `<span class="muted">Não foi possível ler (${esc(erro.message)})</span>` });
      return;
    }
    if (tr.dataset.detalhe !== insumo) return; // o vínculo mudou enquanto carregava
    if (!vinculo) {
      return preencher({ descricao: `<span class="selo selo--erro">Não existe no planejamento da obra ${esc(l.obra_erp)}</span>` });
    }
    const doItem = vinculo.linhas.filter((x) => !l.item || x.item === l.item);
    const doMes = doItem.filter((x) => x.mes_pl === mesPl);
    // Sem saldo no mês: mostra item e serviço do planejamento (sem repetir) e avisa no saldo.
    const base = doMes.length ? doMes : [...new Map(doItem.map((x) => [`${x.item}|${x.servico}`, x])).values()];
    const coluna = (fn) => base.map(fn).join("<br>");
    preencher({
      descricao: esc(vinculo.descricao),
      item: coluna((x) => esc(x.item ?? "—")),
      servico: coluna((x) => esc(x.servico ?? "—")),
      descricao_servico: coluna((x) => esc(x.descricao_servico ?? "—")),
      saldo: doMes.length ? coluna((x) => (typeof x.saldo === "number" ? esc(moeda.format(x.saldo)) : "—"))
        : `<span class="muted">Sem planejamento em ${esc(mesPl || "—")}</span>`,
    });
  };

  const linhaDe = (chave) => linhas.find((x) => chaveLinha(x) === chave);
  const rascunho = iniciarRascunho(conteudo, {
    recarregar: () => tabelaCargos(conteudo),
    gravar: (entradas) => gravarUmPorUm(entradas, async (chave, dados) => {
      const l = linhaDe(chave);
      if (!dados.valor) {
        if (l.id) await api(`/api/depara/cargos/${l.id}`, { method: "DELETE" });
        return;
      }
      // O item já definido (planilha DE/PARA) é mantido; esta tela preenche só o vínculo.
      await api("/api/depara/cargos", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({
        empresa_erp: Number(l.empresa_erp), cargo: l.cargo, obra_erp: l.obra_erp, insumo: dados.valor, item: l.item || null }) });
    }),
  });
  // Detalhe dos vínculos já preenchidos: o planejamento dessas obras vem numa chamada só.
  await precarregarPlanejamentos(linhas.filter((l) => l.insumo).map((l) => [l.empresa_erp, l.obra_erp]));
  // Sugestões: só os vínculos do planejamento da empresa + obra UAU da linha, carregados no primeiro clique
  // e compartilhados entre as linhas da mesma obra.
  conteudo.querySelectorAll("[data-insumo]").forEach((campo) => {
    const tr = campo.closest("tr");
    const l = linhaDe(tr.dataset.linha);
    const avaliar = ligarRascunho(rascunho, { campo, chave: tr.dataset.linha, aoMudar: (insumo) => mostrarDetalhe(tr, l, insumo) });
    ligarAutocompletar(campo, {
      carregar: () => planejamentoDaObra(l.empresa_erp, l.obra_erp).then((p) => p.vinculos),
      valor: (v) => v.codigo, rotulo: (v) => `${v.codigo} — ${v.descricao}`,
      nome: "vínculo(s)", vazio: `Nenhum vínculo do planejamento da obra ${l.obra_erp}`, aoEscolher: avaliar,
    });
    if (l.insumo) mostrarDetalhe(tr, l, l.insumo);
  });
}

// ---------------------------------------------------------------- Colaboradores
// Cada pessoa do último arquivo de Empregados, já com empresa, obra e vínculo da UAU (DE/PARA).
// Quando o vínculo tem mais de um item na obra, o usuário escolhe pela descrição do serviço; o campo mostra
// só o código do item. A escolha fica salva por CPF e vale nas próximas importações enquanto empresa, obra e
// vínculo forem os mesmos.
function formatarCpf(cpf) {
  const d = String(cpf ?? "");
  return d.length === 11 ? `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}` : d;
}

// Contabilidade Marka (marka = true): empresa 45 fixa; a obra e o vínculo são escolhidos aqui mesmo, por
// colaborador (gravados na hora), e depois o item, como para os demais.
// Fora do Empregados (avulso = true): quem está no Relatório de Líquidos sem estar no Empregados, ou foi
// cadastrado pelo CPF: empresa, obra e vínculo são escolhidos aqui uma única vez e valem nas próximas importações.
async function tabelaColaboradores(conteudo, estado = {}) {
  // A tabela é montada de novo depois de cada gravação: uma montagem antiga que ainda espera o planejamento da UAU
  // não pode escrever nas linhas da nova (nem gravar classificação antiga).
  const montagem = (conteudo.__montagem || 0) + 1;
  conteudo.__montagem = montagem;
  const valeAinda = () => conteudo.__montagem === montagem && conteudo.isConnected;
  const dados = await api("/api/depara/colaboradores");
  if (!valeAinda()) return;
  const pessoas = dados.colaboradores;
  const formAvulso = `
    <form class="barra-avulso" data-form-avulso>
      <label for="cpf-avulso">Colaborador fora do arquivo de Empregados</label>
      <input id="cpf-avulso" name="cpf" type="text" inputmode="numeric" autocomplete="off" placeholder="CPF" required
        pattern="\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}" title="CPF com 11 dígitos">
      <button class="btn btn--secondary btn--sm" type="submit">Adicionar</button>
      <span class="muted">Empresa, obra e vínculo ficam gravados para as próximas importações.</span>
    </form>`;
  const ligarFormAvulso = () => conteudo.querySelector("[data-form-avulso]").addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const cpf = evento.target.elements.cpf.value.replace(/\D/g, "");
    try {
      const r = await api("/api/depara/colaboradores/avulso", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ cpf }) });
      toast(`${r.nome || formatarCpf(r.cpf)} adicionado. Escolha a empresa, a obra e o vínculo.`);
      await tabelaColaboradores(conteudo, { filtro: r.cpf });
    } catch (erro) { toast(erro.message, true); }
  });
  if (!pessoas.length) {
    conteudo.innerHTML = formAvulso + vazio("Nenhum colaborador ainda. Envie os arquivos na aba Importação para listar os colaboradores da contabilidade.");
    ligarFormAvulso();
    return;
  }
  const empresasErp = [...new Set(pessoas.filter((p) => p.obra_erp || p.marka || (p.avulso && p.empresa_erp != null))
    .map((p) => p.empresa_erp))];
  // O planejamento das obras (o mais demorado) é pedido já, junto com os nomes da UAU, e não depois da tabela.
  const obras = [...new Set(pessoas.filter((p) => p.insumo).map((p) => `${p.empresa_erp}|${p.obra_erp}`))];
  const precarga = precarregarPlanejamentos(obras.map((chave) => chave.split("|")));
  const { nomesEmpresa, nomeObra, obrasPorEmpresa } = await nomesUau(empresasErp);
  if (!valeAinda()) return;
  const manual = (p) => p.marka || p.avulso || p.obra_manual; // vínculo escolhido nesta aba
  // Troca manual da empresa e da obra (nossa contabilidade e Miraus): no lugar das que vêm da contabilidade.
  const podeAlterarObra = (p) => !p.marka && !p.avulso;

  // Opções de item de uma pessoa: linhas do planejamento do vínculo na obra, sem repetir item + serviço.
  const opcoesDe = (plano, insumo) => {
    const vinculo = plano.vinculos.find((v) => v.codigo === insumo);
    if (!vinculo) return null;
    const vistas = new Map();
    vinculo.linhas.forEach((l) => {
      const chave = `${l.produto}|${l.contrato}|${l.item}|${l.servico ?? ""}`;
      if (!vistas.has(chave)) vistas.set(chave, { chave, ...l });
    });
    return [...vistas.values()].sort((a, b) => String(a.item).localeCompare(String(b.item)));
  };
  const chaveDe = (c) => (c ? `${c.produto}|${c.contrato}|${c.item}|${c.servico ?? ""}` : "");
  const falta = (p) => (p.empresa_erp === null || p.empresa_erp === undefined ? "Empresa"
    : !p.obra_erp ? "Obra" : !p.insumo ? "Cargo" : "");
  const rotas = { Empresa: "empresas", Obra: "obras", Cargo: "cargos" };
  const escolher = { Empresa: "Escolher empresa", Obra: "Escolher obra", Cargo: "Escolher vínculo" };
  const campoManual = (tipo, i, p, valor, placeholder, rotulo) => `<input class="input-codigo" type="text" autocomplete="off"
    placeholder="${placeholder}" data-${tipo}-manual="${i}" data-valor="${esc(valor ?? "")}" value="${esc(valor ?? "")}"
    aria-label="${rotulo} de ${esc(p.nome)}">`;
  const celulaEmpresa = (p, i) => (!p.avulso ? codigoENome(p.empresa_erp, nomesEmpresa.get(Number(p.empresa_erp)))
    : `${campoManual("empresa", i, p, p.empresa_erp, "Empresa…", "Empresa")}${p.empresa_erp != null
      ? `<br><span class="muted">${esc(nomesEmpresa.get(Number(p.empresa_erp)) ?? "")}</span>` : ""}`);
  const contabilidadeDe = (p) => `${p.empresa_contabilidade != null && Number(p.empresa_contabilidade) !== Number(p.empresa_erp)
    ? `empresa <b>${esc(p.empresa_contabilidade)}</b> · ` : ""}${p.obra_contabilidade ? `obra <b>${esc(p.obra_contabilidade)}</b>` : "sem obra"}`;
  const celulaObra = (p, i) => (!(p.marka || p.avulso)
    ? `${codigoENome(p.obra_erp, nomeObra(p.empresa_erp, p.obra_erp))}${podeAlterarObra(p)
      ? ` <button type="button" class="link link--acao" data-alterar-obra="${i}"
          title="Trocar a empresa e a obra deste colaborador manualmente (no lugar das da contabilidade)">alterar</button>` : ""}${p.obra_manual
      ? `<span class="obra-contabilidade">Contabilidade: ${contabilidadeDe(p)}
          <button type="button" class="link link--acao" data-obra-contabilidade="${i}"
            title="Desfaz a troca manual: volta à empresa e à obra que vêm da contabilidade">voltar à da contabilidade</button></span>` : ""}`
    : p.empresa_erp == null ? `<span class="muted">escolha a empresa</span>`
      : `${campoManual("obra", i, p, p.obra_erp, "Obra…", "Obra")}${p.obra_erp
        ? `<br><span class="muted">${esc(nomeObra(p.empresa_erp, p.obra_erp) ?? "")}</span>` : ""}`)
    + (p.obra_sem_cadastro ? `<span class="obra-contabilidade">Planilha de benefício: <b>${esc(p.obra_planilha || "")}</b>, sem cadastro na UAU ·
        <a class="link" href="#/preenchimentos/beneficios">ligar em Benefícios</a></span>` : "");
  const celulaVinculo = (p, i) => (!manual(p) ? esc(p.insumo ?? "—")
    : p.obra_erp ? campoManual("vinculo", i, p, p.insumo, "Vínculo…", "Vínculo de planejamento")
      : `<span class="muted">escolha a obra</span>`);
  const selos = (p) => [
    p.beneficio && `<span class="selo selo--info" title="${esc(`Admitido na última planilha de benefício admissional${p.obra_planilha ? ` (${p.empresa_planilha || ""} · ${p.obra_planilha})` : ""}. Empresa, obra e vínculo ficam gravados para as próximas importações.`)}">Benefício</span>`,
    p.marka && `<span class="selo selo--info" title="Do último Extrato Mensal da Contabilidade Marka: obra e vínculo são definidos aqui">Marka</span>`,
    p.miraus && `<span class="selo selo--info" title="Do último Líquido da Folha da Contabilidade Miraus: empresa 43, obra P021C; vínculo pela função na aba Cargo">Miraus</span>`,
    p.avulso && !p.beneficio && `<span class="selo selo--info" title="Não consta no arquivo de Empregados: empresa, obra e vínculo são definidos aqui, uma única vez">Fora do Empregados</span>`,
    p.avulso && p.cadastrado && `<button type="button" class="link link--remover" data-remover-avulso="${esc(p.cpf)}"
      title="Apaga empresa, obra e vínculo gravados para este CPF">remover</button>`,
    p.voltou && `<span class="selo selo--aviso" title="Estava excluído desta lista e voltou a ter pagamento num envio feito depois da exclusão">Voltou a receber</span>`,
    p.obra_manual && `<span class="selo selo--manual" title="${esc(`Trocado nesta aba: empresa ${p.empresa_erp} / obra ${p.obra_erp} (contabilidade: empresa ${p.empresa_contabilidade ?? "—"} / obra ${p.obra_contabilidade || "sem obra"})${p.alterado_em ? ` · em ${dataBr(p.alterado_em)}` : ""}`)}">${p.empresa_contabilidade != null && Number(p.empresa_contabilidade) !== Number(p.empresa_erp) ? "Empresa e obra alteradas manualmente" : "Obra alterada manualmente"}</span>`,
  ].filter(Boolean).join(" ");
  // Situação na folha (ex.: Demitido, Afastado): ajuda a achar quem saiu da empresa para excluir da lista.
  const situacaoFolha = (p) => {
    const s = String(p.situacao_folha || "").trim();
    return s && !/^(trabalhando|ativo|fora do empregados|admitido \(benefício\))$/i.test(s) ? ` · <span class="texto-situacao-folha">${esc(s)}</span>` : "";
  };
  const excluidos = dados.excluidos || [];
  const listaExcluidos = !excluidos.length ? "" : `
    <details class="excluidos" data-excluidos>
      <summary>Colaboradores excluídos da lista (${inteiro.format(excluidos.length)})</summary>
      <p class="muted">Não aparecem nesta aba. Se voltarem a ter pagamento num envio novo, reaparecem sozinhos, com o selo "Voltou a receber".</p>
      <ul class="excluidos__lista">${excluidos.map((e) => `
        <li><span><b>${esc(e.nome || "—")}</b> · ${esc(formatarCpf(e.cpf))}${e.empresa ? ` · ${esc(e.empresa)}` : ""}
            <span class="muted">· excluído em ${esc(dataBr(e.excluido_em))}</span></span>
          <button type="button" class="btn btn--ghost btn--sm" data-restaurar="${esc(e.chave)}"
            title="Volta a mostrar este colaborador na lista">Restaurar</button></li>`).join("")}
      </ul>
    </details>`;

  conteudo.innerHTML = `
    <p class="muted" data-resumo>Arquivo de Empregados enviado em ${esc(dataBr(dados.lote.criado_em))} · ${inteiro.format(pessoas.length)} colaborador(es).</p>
    ${formAvulso}
    <div class="barra-filtro">
      <input type="search" placeholder="Filtrar por nome, CPF, obra, vínculo, situação…" data-filtro-colab aria-label="Filtrar colaboradores">
      ${botaoPendentes()}
      <button type="button" class="btn btn--secondary btn--sm btn--excluir" data-excluir-selecionados hidden
        title="Tira da lista os colaboradores marcados (quem saiu da empresa)">Excluir selecionados</button>
    </div>
    <div class="tabela-wrap"><table class="tabela-colaboradores">
      <thead><tr><th class="col-sel"><input type="checkbox" data-sel-todos aria-label="Marcar todos os colaboradores visíveis"></th>
        <th class="col-nome">Nome · CPF</th><th class="col-local">Empresa / Obra UAU</th><th>Vínculo</th>
        <th class="col-item">Item</th><th class="col-servico">Serviço</th><th>Situação</th><th></th></tr></thead>
      <tbody>${pessoas.map((p, i) => {
        const motivo = falta(p);
        return `
        <tr data-i="${i}" data-pendente="${!motivo && p.classificacao ? "" : "1"}" data-busca="${esc(`${p.nome} ${p.cpf} ${formatarCpf(p.cpf)} ${p.empresa_erp ?? ""} ${nomesEmpresa.get(Number(p.empresa_erp)) ?? ""} ${p.obra_erp ?? ""} ${nomeObra(p.empresa_erp, p.obra_erp) ?? ""} ${p.insumo ?? ""} ${p.cargo ?? ""} ${p.situacao_folha ?? ""}`.toLowerCase())}">
          <td class="col-sel"><input type="checkbox" data-sel="${i}" aria-label="Marcar ${esc(p.nome)}"></td>
          <td class="col-nome"><b>${esc(p.nome)}</b>
            <span class="col-nome__cpf">${esc(formatarCpf(p.cpf))}</span>
            ${p.cargo || situacaoFolha(p) ? `<span class="muted col-nome__cargo">${esc(p.cargo ?? "")}${situacaoFolha(p)}</span>` : ""}
            ${selos(p) ? `<span class="col-nome__selos">${selos(p)}</span>` : ""}</td>
          <td class="col-local"><div>${celulaEmpresa(p, i)}</div><div class="col-local__obra">${celulaObra(p, i)}</div></td>
          <td>${celulaVinculo(p, i)}</td>
          <td class="col-item" data-item>${motivo ? `<span class="muted">—</span>` : p.classificacao ? `<span class="item-gravado">${esc(p.classificacao.item)}</span>`
            : `<span class="muted">Carregando…</span>`}</td>
          <td class="col-servico"><b data-servico>${!motivo && p.classificacao ? esc(p.classificacao.servico ?? "") : ""}</b>
            <span class="muted" data-desc-servico>${!motivo && p.classificacao ? esc(p.classificacao.descricao_servico ?? "") : ""}</span></td>
          <td data-situacao>${!motivo ? (p.classificacao ? `<span class="selo selo--ok">Classificado</span>` : "") : manual(p)
            ? `<span class="selo selo--aviso">${escolher[motivo]}</span>`
            : `<a class="link" href="#/preenchimentos/${rotas[motivo]}">definir na aba ${motivo}</a>`}</td>
          <td class="direita col-acoes"><span data-acao></span>
            <button type="button" class="btn btn--ghost btn--sm btn--excluir" data-excluir="${i}"
              title="Tira ${esc(p.nome)} da lista (quem saiu da empresa). Dá para restaurar depois.">Excluir</button></td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>
    ${listaExcluidos}`;

  // Filtro por texto + "Somente pendentes" (as linhas ficam pendentes até o planejamento da obra carregar).
  const filtro = conteudo.querySelector("[data-filtro-colab]");
  const atualizarPendentes = ligarPendentes(conteudo);
  const aplicarFiltro = () => {
    const termo = filtro.value.trim().toLowerCase();
    conteudo.querySelectorAll("tbody tr").forEach((tr) => {
      tr.hidden = Boolean(termo) && !tr.dataset.busca.includes(termo);
    });
    atualizarPendentes();
  };
  filtro.addEventListener("input", aplicarFiltro);
  filtro.value = estado.filtro || "";

  // Excluir da lista (quem saiu da empresa): uma pessoa pelo botão da linha ou várias pelas caixas de seleção.
  const botaoExcluirSel = conteudo.querySelector("[data-excluir-selecionados]");
  const marcados = () => [...conteudo.querySelectorAll("tbody [data-sel]:checked")].map((c) => pessoas[Number(c.dataset.sel)]);
  const atualizarSelecao = () => {
    const qtd = marcados().length;
    botaoExcluirSel.hidden = !qtd;
    botaoExcluirSel.textContent = `Excluir selecionados (${inteiro.format(qtd)})`;
  };
  const excluir = async (lista) => {
    if (!lista.length) return;
    const nomes = lista.slice(0, 8).map((p) => `• ${p.nome}`).join("\n") + (lista.length > 8 ? `\n… e mais ${lista.length - 8}` : "");
    if (!window.confirm(`Excluir ${lista.length === 1 ? "este colaborador" : `estes ${lista.length} colaboradores`} da lista?\n\n${nomes}\n\n`
      + "Eles deixam de aparecer nesta aba. Classificação e cadastro ficam guardados: dá para restaurar no fim da página, "
      + "e quem voltar a ter pagamento reaparece sozinho.")) return;
    try {
      await api("/api/depara/colaboradores/excluir", { method: "POST", headers: JSON_HEADERS,
        body: JSON.stringify(lista.map((p) => ({ chave: p.chave, nome: p.nome,
          empresa: p.empresa_erp != null ? `${p.empresa_erp} – ${nomesEmpresa.get(Number(p.empresa_erp)) ?? ""}`.replace(/ – $/, "") : null }))) });
      toast(lista.length === 1 ? `${lista[0].nome} excluído da lista.` : `${inteiro.format(lista.length)} colaboradores excluídos da lista.`);
      await recarregarMantendo();
    } catch (erro) { toast(erro.message, true); }
  };
  conteudo.querySelector("tbody").addEventListener("change", (evento) => {
    if (evento.target.matches("[data-sel]")) atualizarSelecao();
  });
  conteudo.querySelector("[data-sel-todos]").addEventListener("change", (evento) => {
    // Marca só as linhas visíveis (respeita o filtro e o "Somente pendentes").
    conteudo.querySelectorAll("tbody tr").forEach((tr) => {
      const caixa = tr.querySelector("[data-sel]");
      if (caixa) caixa.checked = evento.target.checked && tr.offsetParent !== null;
    });
    atualizarSelecao();
  });
  botaoExcluirSel.addEventListener("click", () => excluir(marcados()));
  conteudo.querySelectorAll("[data-excluir]").forEach((botao) => botao.addEventListener("click", () => {
    excluir([pessoas[Number(botao.dataset.excluir)]]);
  }));
  conteudo.querySelectorAll("[data-restaurar]").forEach((botao) => botao.addEventListener("click", async () => {
    try {
      await api("/api/depara/colaboradores/restaurar", { method: "POST", headers: JSON_HEADERS,
        body: JSON.stringify({ chave: botao.dataset.restaurar }) });
      toast("Colaborador restaurado na lista.");
      await recarregarMantendo();
    } catch (erro) { toast(erro.message, true); }
  }));

  // Marka e fora do Empregados: empresa, obra e vínculo são gravados assim que escolhidos; a tabela recarrega
  // para mostrar o passo seguinte (trocar a empresa limpa a obra; trocar a obra limpa o vínculo).
  const recarregarMantendo = async () => {
    const rolagem = window.scrollY;
    await tabelaColaboradores(conteudo, { filtro: filtro.value });
    window.scrollTo(0, rolagem);
  };
  const salvarDestino = async (p, corpo, campo, anterior) => {
    const itensNaoGravados = [...conteudo.querySelectorAll("[data-item] input")]
      .some((c) => (c.dataset.valor || "") !== (c.dataset.original || ""));
    if (itensNaoGravados && !window.confirm("Há itens escolhidos e ainda não gravados nesta tela. Continuar e descartá-los?")) {
      campo.value = campo.dataset.valor = anterior ?? "";
      return;
    }
    try {
      if (!p.marka && !p.avulso) {
        // Troca manual da obra: vínculo escolhido aqui ou, sem ele, o do DE/PARA de Cargo da nova obra.
        const r = await api("/api/depara/colaboradores/obra-manual", { method: "POST", headers: JSON_HEADERS,
          body: JSON.stringify({ chave: p.chave, empresa_erp: Number(p.empresa_erp), obra_erp: corpo.obra_erp,
            insumo: corpo.insumo ?? null, obra_contabilidade: p.obra_manual ? p.obra_contabilidade : p.obra_erp,
            empresa_contabilidade: p.obra_manual ? p.empresa_contabilidade : p.empresa_erp }) });
        toast(corpo.insumo ? `Vínculo ${corpo.insumo} gravado para ${p.nome}.`
          : `Obra ${r.obra_erp} gravada para ${p.nome} (alteração manual).${r.insumo
            ? ` Vínculo ${r.insumo} pelo DE/PARA de Cargo.` : " Agora escolha o vínculo."}`);
        await recarregarMantendo();
        return;
      }
      await api(p.avulso ? "/api/depara/colaboradores/avulso" : "/api/depara/colaboradores/destino",
        { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ cpf: p.cpf, ...corpo }) });
      toast(corpo.insumo ? `Vínculo ${corpo.insumo} gravado para ${p.nome}.`
        : corpo.obra_erp ? `Obra ${corpo.obra_erp} gravada para ${p.nome}. Agora escolha o vínculo.`
          : `Empresa ${corpo.empresa_erp} gravada para ${p.nome}. Agora escolha a obra.`);
      await recarregarMantendo();
    } catch (erro) {
      toast(erro.message, true);
      campo.classList.add("is-invalido");
    }
  };
  // Na Marka a empresa é fixa (o servidor usa a 45); no avulso ela vai junto em cada gravação.
  const comEmpresa = (p, corpo) => (p.avulso ? { empresa_erp: Number(p.empresa_erp), ...corpo } : corpo);
  conteudo.querySelectorAll("[data-empresa-manual]").forEach((campo) => {
    const p = pessoas[Number(campo.dataset.empresaManual)];
    ligarAutocompletar(campo, {
      carregar: () => [...nomesEmpresa].map(([codigo, nome]) => ({ codigo, nome })).sort((a, b) => a.codigo - b.codigo),
      valor: (e) => e.codigo, rotulo: (e) => `${e.codigo} — ${e.nome}`, nome: "empresa(s)", vazio: "Nenhuma empresa ativa na UAU",
      aoEscolher: (e) => { if (e.codigo !== p.empresa_erp) salvarDestino(p, { empresa_erp: e.codigo }, campo, p.empresa_erp); },
    });
  });
  const ligarCampoObra = (campo, p) => ligarAutocompletar(campo, {
    carregar: () => obrasPorEmpresa[p.empresa_erp] || [], valor: (o) => o.Cod_obr,
    rotulo: (o) => `${o.Cod_obr} — ${o.Descr_obr}`, nome: "obra(s)", vazio: `Nenhuma obra da empresa ${p.empresa_erp}`,
    aoEscolher: (o) => { if (o.Cod_obr !== p.obra_erp) salvarDestino(p, comEmpresa(p, { obra_erp: o.Cod_obr }), campo, p.obra_erp); },
  });
  conteudo.querySelectorAll("[data-obra-manual]").forEach((campo) => ligarCampoObra(campo, pessoas[Number(campo.dataset.obraManual)]));
  // "alterar": empresa e obra viram campos. Escolhe-se a empresa (ativa na UAU) e depois uma obra dela; ao escolher a
  // obra, a troca é gravada. Trocar a empresa limpa a obra.
  conteudo.querySelectorAll("[data-alterar-obra]").forEach((botao) => botao.addEventListener("click", () => {
    const i = Number(botao.dataset.alterarObra);
    const p = pessoas[i];
    const local = botao.closest(".col-local");
    let empresa = p.empresa_erp != null ? Number(p.empresa_erp) : null;
    local.innerHTML = `<div class="edicao-local">
        <label>Empresa ${campoManual("empresa-alt", i, p, empresa ?? "", "Empresa…", "Nova empresa")}</label>
        <label>Obra <span data-obra-alt></span></label>
        <span class="obra-contabilidade">Contabilidade: ${p.obra_manual ? contabilidadeDe(p)
          : `empresa <b>${esc(p.empresa_erp ?? "—")}</b> · obra <b>${esc(p.obra_erp ?? "sem obra")}</b>`}
          · <button type="button" class="link link--acao" data-cancelar-alt>cancelar</button></span>
      </div>`;
    const montarObra = () => {
      // Campo novo a cada troca de empresa: a lista de obras é a da empresa escolhida.
      const lugar = local.querySelector("[data-obra-alt]");
      lugar.innerHTML = campoManual("obra-alt", i, p, "", empresa == null ? "Escolha a empresa" : "Obra…", "Nova obra");
      const campo = lugar.querySelector("input");
      campo.disabled = empresa == null;
      ligarAutocompletar(campo, {
        carregar: () => listaUau("/api/uau/obras").then((lista) => lista.filter((o) => String(o.Empresa_obr).trim() === String(empresa))),
        valor: (o) => o.Cod_obr, rotulo: (o) => `${o.Cod_obr} — ${o.Descr_obr}`, nome: "obra(s)",
        vazio: `Nenhuma obra ativa da empresa ${empresa}`,
        aoEscolher: (o) => {
          if (Number(empresa) === Number(p.empresa_erp) && o.Cod_obr === p.obra_erp) return;
          // empresa e obra da contabilidade: as de antes da primeira troca
          salvarDestino({ ...p, empresa_erp: empresa, obra_manual: true,
            empresa_contabilidade: p.obra_manual ? p.empresa_contabilidade : p.empresa_erp,
            obra_contabilidade: p.obra_manual ? p.obra_contabilidade : p.obra_erp }, { obra_erp: o.Cod_obr }, campo, "");
        },
      });
      return campo;
    };
    const campoEmpresa = local.querySelector("input");
    ligarAutocompletar(campoEmpresa, {
      carregar: () => [...nomesEmpresa].map(([codigo, nome]) => ({ codigo, nome })).sort((a, b) => a.codigo - b.codigo),
      valor: (e) => e.codigo, rotulo: (e) => `${e.codigo} — ${e.nome}`, nome: "empresa(s)", vazio: "Nenhuma empresa ativa na UAU",
      aoEscolher: (e) => { empresa = Number(e.codigo); montarObra().focus(); },
    });
    local.querySelector("[data-cancelar-alt]").addEventListener("click", () => recarregarMantendo());
    montarObra().focus();
  }));
  conteudo.querySelectorAll("[data-obra-contabilidade]").forEach((botao) => botao.addEventListener("click", async () => {
    const p = pessoas[Number(botao.dataset.obraContabilidade)];
    if (!window.confirm(`Voltar ${p.nome} para a obra da contabilidade (${p.obra_contabilidade || "sem obra"})?`)) return;
    try {
      await api("/api/depara/colaboradores/obra-manual/remover", { method: "POST", headers: JSON_HEADERS,
        body: JSON.stringify({ chave: p.chave }) });
      toast(`${p.nome} voltou para a obra da contabilidade.`);
      await recarregarMantendo();
    } catch (erro) { toast(erro.message, true); }
  }));
  conteudo.querySelectorAll("[data-vinculo-manual]").forEach((campo) => {
    const p = pessoas[Number(campo.dataset.vinculoManual)];
    ligarAutocompletar(campo, {
      carregar: () => planejamentoDaObra(p.empresa_erp, p.obra_erp).then((plano) => plano.vinculos),
      valor: (v) => v.codigo, rotulo: (v) => `${v.codigo} — ${v.descricao}`,
      nome: "vínculo(s)", vazio: `Nenhum vínculo do planejamento da obra ${p.obra_erp}`,
      aoEscolher: (v) => { if (v.codigo !== p.insumo) salvarDestino(p, comEmpresa(p, { obra_erp: p.obra_erp, insumo: v.codigo }), campo, p.insumo); },
    });
  });
  ligarFormAvulso();
  conteudo.querySelectorAll("[data-remover-avulso]").forEach((botao) => botao.addEventListener("click", async () => {
    const p = pessoas.find((x) => x.cpf === botao.dataset.removerAvulso);
    if (!window.confirm(`Apagar empresa, obra e vínculo gravados para ${p.nome}? Nas próximas importações ele volta a ficar pendente.`)) return;
    try {
      await api(`/api/depara/colaboradores/avulso/${encodeURIComponent(p.cpf)}`, { method: "DELETE" });
      toast(`Cadastro de ${p.nome} removido.`);
      await recarregarMantendo();
    } catch (erro) { toast(erro.message, true); }
  }));

  const linhaDe = (i) => conteudo.querySelector(`tr[data-i="${i}"]`);
  const mostrarServico = (tr, opcao) => {
    tr.querySelector("[data-servico]").textContent = opcao?.servico ?? "";
    tr.querySelector("[data-desc-servico]").textContent = opcao?.descricao_servico ?? "";
  };
  const corpoClassificacao = (p, o, automatica) => ({ cpf: p.cpf, empresa_erp: Number(p.empresa_erp), obra_erp: p.obra_erp,
    insumo: p.insumo, produto: o.produto, contrato: o.contrato, item: o.item, servico: o.servico ?? null, automatica });
  const opcoesPorPessoa = new Map(); // índice -> opções de item (para gravar)

  const rascunho = iniciarRascunho(conteudo, {
    recarregar: () => tabelaColaboradores(conteudo),
    // Grava tudo em duas chamadas: classificações escolhidas e classificações limpas.
    gravar: async (entradas) => {
      const classificar = [];
      const limpar = [];
      entradas.forEach(([i, d]) => {
        const p = pessoas[Number(i)];
        if (!d.valor) limpar.push(p.cpf);
        else classificar.push(corpoClassificacao(p, opcoesPorPessoa.get(Number(i)).find((o) => o.chave === d.valor), false));
      });
      if (classificar.length) {
        await api("/api/depara/colaboradores/classificar", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(classificar) });
      }
      if (limpar.length) {
        await api("/api/depara/colaboradores/limpar", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ cpfs: limpar }) });
      }
      return { gravadas: entradas.map(([i]) => i), erros: [] };
    },
  });

  // Carrega o planejamento de cada obra (uma vez por obra) e monta a coluna Item.
  const automaticas = [];
  await precarga;
  if (!valeAinda()) return;
  await Promise.all(obras.map(async (chaveObra) => {
    const [emp, obra] = chaveObra.split("|");
    const daObra = pessoas.map((p, i) => [p, i]).filter(([p]) => p.insumo && `${p.empresa_erp}|${p.obra_erp}` === chaveObra);
    let plano;
    try {
      plano = await planejamentoDaObra(emp, obra);
    } catch (erro) {
      if (!valeAinda()) return;
      daObra.forEach(([, i]) => {
        linhaDe(i).querySelector("[data-item]").innerHTML = `<span class="muted">Não foi possível ler a UAU</span>`;
      });
      return;
    }
    if (!valeAinda()) return;
    daObra.forEach(([p, i]) => {
      const tr = linhaDe(i);
      const celula = tr.querySelector("[data-item]");
      const situacao = tr.querySelector("[data-situacao]");
      const opcoes = opcoesDe(plano, p.insumo);
      if (!opcoes || !opcoes.length) {
        celula.innerHTML = "";
        situacao.innerHTML = `<span class="selo selo--erro">Vínculo fora do planejamento da obra</span>`;
        tr.dataset.pendente = "1";
        return;
      }
      if (opcoes.length === 1) {
        // Uma única opção: classificação automática (gravada na hora, sem depender do botão Gravar).
        const o = opcoes[0];
        celula.textContent = o.item;
        mostrarServico(tr, o);
        if (chaveDe(p.classificacao) !== o.chave) automaticas.push(corpoClassificacao(p, o, true));
        situacao.innerHTML = `<span class="selo selo--ok">Automático</span>`;
        tr.dataset.pendente = "";
        return;
      }
      // Vários itens: o usuário escolhe pela descrição do serviço; o campo mostra só o código do item.
      opcoesPorPessoa.set(i, opcoes);
      const atual = opcoes.find((o) => o.chave === chaveDe(p.classificacao));
      celula.innerHTML = `<input class="input-codigo" type="text" autocomplete="off" placeholder="Descrição do serviço…"
        data-valor="${esc(atual ? atual.chave : "")}" data-original="${esc(atual ? atual.chave : "")}"
        value="${esc(atual ? atual.item : "")}" aria-label="Item de ${esc(p.nome)}">`;
      tr.querySelector("[data-acao]").innerHTML = botaoLimpar(Boolean(atual));
      mostrarServico(tr, atual);
      situacao.innerHTML = atual ? `<span class="selo selo--ok">Classificado</span>`
        : `<span class="selo selo--aviso">${p.reclassificar ? "Reclassificar (mudou de obra ou vínculo)" : "Escolher item"}</span>`;
      tr.dataset.pendente = atual ? "" : "1";
      const campo = celula.querySelector("input");
      const avaliar = ligarRascunho(rascunho, { campo, chave: String(i),
        aoMudar: (chave) => mostrarServico(tr, opcoes.find((o) => o.chave === chave)) });
      ligarAutocompletar(campo, {
        carregar: () => opcoes, valor: (o) => o.chave, exibir: (o) => o.item,
        rotulo: (o) => `${o.descricao_servico ?? o.servico} — item ${o.item}`,
        nome: "item(ns)", vazio: `Nenhum serviço do vínculo ${p.insumo}`, aoEscolher: avaliar,
      });
    });
  }));
  if (!valeAinda()) return;
  if (automaticas.length) {
    try {
      await api("/api/depara/colaboradores/classificar", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(automaticas) });
    } catch (erro) { toast(`Classificação automática não gravada: ${erro.message}`, true); }
  }

  const pendentes = conteudo.querySelectorAll('tbody tr[data-pendente="1"]').length;
  conteudo.querySelector("[data-resumo]").textContent =
    `Arquivo de Empregados enviado em ${dataBr(dados.lote.criado_em)} · ${inteiro.format(pessoas.length)} colaborador(es) · `
    + `${inteiro.format(pessoas.length - pendentes)} classificado(s) · ${inteiro.format(pendentes)} pendente(s).`;
  aplicarFiltro();
}

// ---------------------------------------------------------------- Benefícios
// Planilha de benefício admissional (aba LANÇAMENTO): cada empresa + obra da planilha (pelo nome) é ligada uma
// única vez à empresa/obra do UAU; o vínculo é o de benefícios do planejamento da obra (automático quando é um só).
async function tabelaBeneficios(conteudo) {
  const dados = await api("/api/depara/beneficios");
  const pares = dados.pares;
  if (!pares.length) {
    conteudo.innerHTML = vazio("Nenhuma planilha de benefício admissional ainda. Envie a planilha (aba LANÇAMENTO) em Inserção de Arquivos.");
    return;
  }
  const empresasErp = [...new Set(pares.flatMap((p) => [p.empresa_erp, p.sugestao?.empresa_erp]).filter((e) => e != null))];
  const { nomesEmpresa, nomeObra, obrasPorEmpresa } = await nomesUau(empresasErp);
  const rotuloVinculo = (v) => `<b>${esc(v.insumo)}</b>${v.descricao ? ` – ${esc(v.descricao)}` : ""}<br><span class="muted">item ${esc(v.item)}`
    + `${v.servico ? ` · serviço ${esc(v.servico)}` : ""}${v.descricao_servico ? ` – ${esc(v.descricao_servico)}` : ""}</span>`;
  const situacao = (p) => (p.empresa_erp == null || !p.obra_erp ? ["aviso", "Escolher empresa e obra"]
    : !p.vinculo?.insumo ? ["erro", p.vinculo?.opcoes?.length ? "Escolher o vínculo" : "Sem vínculo de benefícios na obra"]
      : p.vinculo.automatico ? ["ok", "Automático"] : ["ok", "Definido"]);

  conteudo.innerHTML = `
    <p class="muted">Planilha enviada em ${esc(dados.lote ? dataBr(dados.lote.criado_em) : "—")} · ${inteiro.format(pares.filter((p) => p.na_planilha).length)} empresa(s)/obra(s).
      Sempre no insumo <b>IS01715</b> e no vínculo de benefícios da obra (escolhido sozinho quando o planejamento tem um só).</p>
    ${filtroHtml()}
    <div class="tabela-wrap"><table class="tabela-beneficios">
      <thead><tr><th>Empresa / Obra (planilha)</th><th class="num">Linhas</th><th>Empresa UAU</th><th>Obra UAU</th>
        <th>Vínculo de benefícios</th><th>Situação</th></tr></thead>
      <tbody>${pares.map((p, i) => {
        const [nivel, texto] = situacao(p);
        const v = p.vinculo || {};
        // Sugestão pelo nome (o usuário confirma em "usar"): empresa + obra, ou só a empresa.
        const sugerida = p.sugestao && (p.sugestao.obra_erp || p.empresa_erp == null) ? p.sugestao : null;
        const sugestao = sugerida
          ? `<br><span class="muted">Sugestão: ${sugerida.obra_erp ? `${esc(sugerida.empresa_erp)} · ${esc(sugerida.obra_erp)}
              ${esc(nomeObra(sugerida.empresa_erp, sugerida.obra_erp) ?? "")}`
              : `empresa ${esc(sugerida.empresa_erp)} – ${esc(nomesEmpresa.get(Number(sugerida.empresa_erp)) ?? "")}`}</span>
              <button type="button" class="link link--acao" data-usar-sugestao="${i}">usar</button>` : "";
        return `<tr data-i="${i}" data-pendente="${nivel === "ok" ? "" : "1"}"
            data-busca="${esc(`${p.empresa_nome} ${p.obra_nome} ${p.empresa_erp ?? ""} ${p.obra_erp ?? ""} ${v.insumo ?? ""}`.toLowerCase())}">
          <td><b>${esc(p.empresa_nome)}</b><br>${esc(p.obra_nome)}${p.na_planilha ? "" : ` <span class="selo selo--info" title="Não está na última planilha">anterior</span>`}</td>
          <td class="num">${p.linhas ? `${inteiro.format(p.linhas)}<br><span class="muted">${esc(moeda.format(p.valor))}</span>` : "—"}</td>
          <td><input class="input-codigo" type="text" autocomplete="off" placeholder="Empresa…" data-empresa-ben="${i}"
              value="${esc(p.empresa_erp ?? "")}" aria-label="Empresa UAU de ${esc(p.empresa_nome)}">
            ${p.empresa_erp != null ? `<br><span class="muted">${esc(nomesEmpresa.get(Number(p.empresa_erp)) ?? "")}</span>`
              : sugerida && !sugerida.obra_erp ? sugestao : ""}</td>
          <td>${p.empresa_erp == null ? `<span class="muted">escolha a empresa</span>${sugerida?.obra_erp ? sugestao : ""}`
            : `<input class="input-codigo" type="text" autocomplete="off" placeholder="Obra…" data-obra-ben="${i}"
              value="${esc(p.obra_erp ?? "")}" aria-label="Obra UAU de ${esc(p.obra_nome)}">
              ${p.obra_erp ? `<br><span class="muted">${esc(nomeObra(p.empresa_erp, p.obra_erp) ?? "")}</span>` : sugestao}
              ${p.automatico ? `<br><span class="selo selo--info" title="Deduzido do cadastro dos colaboradores desta empresa/obra">pelo cadastro</span>` : ""}`}</td>
          <td>${!p.obra_erp ? `<span class="muted">—</span>` : `${v.insumo ? rotuloVinculo(v) : `<span class="muted">${esc(v.motivo || "")}</span>`}
            ${!v.insumo || (v.opcoes || []).length !== 1 ? `<br><input class="input-codigo input-vinculo-ben" type="text" autocomplete="off"
              placeholder="${v.insumo ? "Trocar vínculo…" : "Escolher vínculo…"}" data-vinculo-ben="${i}" aria-label="Vínculo de benefícios da obra ${esc(p.obra_erp)}">` : ""}`}</td>
          <td><span class="selo selo--${nivel}">${esc(texto)}</span></td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>`;
  ligarFiltro(conteudo);

  const recarregar = async () => {
    const rolagem = { pagina: window.scrollY, tabela: conteudo.querySelector(".tabela-wrap")?.scrollTop || 0 };
    await tabelaBeneficios(conteudo);
    encaixarNaTela(conteudo.querySelector(".tabela-wrap"));
    const wrap = conteudo.querySelector(".tabela-wrap");
    if (wrap) wrap.scrollTop = rolagem.tabela;
    window.scrollTo(0, rolagem.pagina);
  };
  const gravarDestino = async (p, empresa, obra, campo) => {
    try {
      await api("/api/depara/beneficios/destino", { method: "POST", headers: JSON_HEADERS,
        body: JSON.stringify({ empresa_nome: p.empresa_nome, obra_nome: p.obra_nome, empresa_erp: empresa, obra_erp: obra }) });
      toast(obra ? `${p.obra_nome}: obra ${obra} gravada. Vale para as próximas planilhas.` : `Empresa ${empresa} gravada. Agora escolha a obra.`);
      await recarregar();
    } catch (erro) { toast(erro.message, true); campo?.classList.add("is-invalido"); }
  };
  conteudo.querySelectorAll("[data-usar-sugestao]").forEach((b) => b.addEventListener("click", () => {
    const p = pares[Number(b.dataset.usarSugestao)];
    gravarDestino(p, p.sugestao.empresa_erp, p.sugestao.obra_erp || null);
  }));
  conteudo.querySelectorAll("[data-empresa-ben]").forEach((campo) => {
    const p = pares[Number(campo.dataset.empresaBen)];
    ligarAutocompletar(campo, {
      carregar: () => [...nomesEmpresa].map(([codigo, nome]) => ({ codigo, nome })).sort((a, b) => a.codigo - b.codigo),
      valor: (e) => e.codigo, rotulo: (e) => `${e.codigo} — ${e.nome}`, nome: "empresa(s)", vazio: "Nenhuma empresa ativa na UAU",
      aoEscolher: (e) => { if (e.codigo !== p.empresa_erp) gravarDestino(p, e.codigo, null, campo); },
    });
  });
  conteudo.querySelectorAll("[data-obra-ben]").forEach((campo) => {
    const p = pares[Number(campo.dataset.obraBen)];
    ligarAutocompletar(campo, {
      carregar: () => obrasPorEmpresa[p.empresa_erp] || [], valor: (o) => o.Cod_obr,
      rotulo: (o) => `${o.Cod_obr} — ${o.Descr_obr}`, nome: "obra(s)", vazio: `Nenhuma obra da empresa ${p.empresa_erp}`,
      aoEscolher: (o) => { if (o.Cod_obr !== p.obra_erp) gravarDestino(p, p.empresa_erp, o.Cod_obr, campo); },
    });
  });
  // Vínculo: as opções de benefícios do planejamento; se a obra não tem nenhuma, qualquer vínculo do planejamento.
  conteudo.querySelectorAll("[data-vinculo-ben]").forEach((campo) => {
    const p = pares[Number(campo.dataset.vinculoBen)];
    const opcoes = async () => {
      if ((p.vinculo?.opcoes || []).length) return p.vinculo.opcoes;
      const plano = await planejamentoDaObra(p.empresa_erp, p.obra_erp);
      const vistas = new Map();
      plano.vinculos.forEach((v) => v.linhas.forEach((l) => {
        const o = { insumo: v.codigo, descricao: v.descricao, produto: l.produto, contrato: l.contrato, item: String(l.item),
          servico: l.servico ?? null, descricao_servico: l.descricao_servico };
        vistas.set(`${o.insumo}|${o.produto}|${o.contrato}|${o.item}|${o.servico}`, o);
      }));
      return [...vistas.values()];
    };
    ligarAutocompletar(campo, {
      carregar: opcoes, valor: (o) => `${o.insumo}|${o.produto}|${o.contrato}|${o.item}|${o.servico ?? ""}`, exibir: (o) => o.insumo,
      rotulo: (o) => `${o.insumo} — ${o.descricao ?? ""} · item ${o.item}${o.descricao_servico ? ` · ${o.descricao_servico}` : ""}`,
      nome: "vínculo(s)", vazio: `Nenhum vínculo no planejamento da obra ${p.obra_erp}`,
      aoEscolher: async (o) => {
        try {
          await api("/api/depara/beneficios/vinculo", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({
            empresa_erp: Number(p.empresa_erp), obra_erp: p.obra_erp,
            escolha: { insumo: o.insumo, produto: o.produto, contrato: o.contrato, item: o.item, servico: o.servico } }) });
          toast(`Obra ${p.obra_erp}: vínculo ${o.insumo} (item ${o.item}) gravado para os benefícios.`);
          await recarregar();
        } catch (erro) { toast(erro.message, true); campo.classList.add("is-invalido"); }
      },
    });
  });
}

// ---------------------------------------------------------------- Configurações
async function viewConfiguracoes() {
  const pagina = montar("tpl-configuracoes");
  const lista = pagina.querySelector("#tipos-lista");
  const [{ tipos_lancamento: tipos }, estagiario, preenchimentos] = await Promise.all([
    api("/api/status"), api("/api/configuracoes/estagiario"), api("/api/preenchimentos")]);

  // Mês de planejamento (MESPL): raro de alterar, por isso fica em Configurações.
  const formMespl = pagina.querySelector("#form-mespl");
  formMespl.elements.mes_planejamento.value = preenchimentos.mes_planejamento || "";
  formMespl.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    if (!formMespl.checkValidity()) return formMespl.reportValidity();
    try {
      await api("/api/preenchimentos", { method: "PUT", headers: JSON_HEADERS,
        body: JSON.stringify({ ...preenchimentos, mes_planejamento: formMespl.elements.mes_planejamento.value }) });
      toast("Mês de planejamento gravado.");
    } catch (erro) { toast(erro.message, true); }
  });

  // Estagiários: valor do VT e códigos de ITEMPROCESSO das duas linhas.
  const formEstagiario = pagina.querySelector("#form-estagiario");
  Object.entries(estagiario).forEach(([campo, valor]) => { formEstagiario.elements[campo].value = valor; });
  formEstagiario.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    if (!formEstagiario.checkValidity()) return formEstagiario.reportValidity();
    const e = formEstagiario.elements;
    try {
      await api("/api/configuracoes/estagiario", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({
        valor_vt: Number(e.valor_vt.value), codigo_bolsa: e.codigo_bolsa.value.trim(), codigo_vt: e.codigo_vt.value.trim() }) });
      toast("Configuração de estagiários gravada.");
    } catch (erro) { toast(erro.message, true); }
  });

  // Tipos de lançamento: uma linha compacta por tipo (descrição · código · remover).
  const adicionarLinha = (tipo = { rotulo: "", codigo: "" }) => {
    const linha = document.createElement("div");
    linha.className = "tipos-tabela__linha";
    linha.innerHTML = `
      <input type="text" name="rotulo" required aria-label="Descrição do tipo" placeholder="Descrição">
      <input type="text" name="codigo" required aria-label="Código ITEMPROCESSO" placeholder="IS00000">
      <button class="btn btn--ghost btn--sm btn--excluir" type="button" title="Remover este tipo" aria-label="Remover este tipo">✕</button>`;
    linha.querySelector('[name="rotulo"]').value = tipo.rotulo;
    linha.querySelector('[name="codigo"]').value = tipo.codigo;
    linha.querySelector("button").addEventListener("click", () => {
      const nome = linha.querySelector('[name="rotulo"]').value.trim() || "sem descrição";
      if (!window.confirm(`Remover o tipo "${nome}"?\nA remoção vale depois de clicar em Gravar.`)) return;
      linha.remove();
    });
    lista.appendChild(linha);
  };
  tipos.forEach((t) => adicionarLinha(t));
  pagina.querySelector("#tipo-adicionar").addEventListener("click", () => adicionarLinha());
  pagina.querySelector("#tipos-salvar").addEventListener("click", async () => {
    const itens = [...lista.querySelectorAll(".tipos-tabela__linha")].map((linha) => ({
      rotulo: linha.querySelector('[name="rotulo"]').value.trim(),
      codigo: linha.querySelector('[name="codigo"]').value.trim(),
    }));
    if (itens.some((i) => !i.rotulo || !i.codigo)) return toast("Preencha descrição e código de todos os tipos.", true);
    try {
      await api("/api/configuracoes/tipos-lancamento", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(itens) });
      toast("Tipos de lançamento gravados.");
    } catch (erro) { toast(erro.message, true); }
  });

  // Banco e conta pagadora por empresa UAU (colunas BANCO e CONTA). As empresas usadas nas importações já
  // aparecem; as sem banco/conta ficam marcadas para preencher (não trava nada).
  const listaContas = pagina.querySelector("#contas-lista");
  const [contasEmpresas, { nomesEmpresa }] = await Promise.all([
    api("/api/configuracoes/contas-empresas"), nomesUau([]).catch(() => ({ nomesEmpresa: new Map() }))]);
  const marcarConta = (linha) => {
    const vazio = ["banco", "conta"].some((c) => !linha.querySelector(`[name="${c}"]`).value.trim());
    linha.classList.toggle("is-pendente", vazio);
    linha.querySelector("[data-situacao-conta]").textContent = vazio ? "Preencher" : "";
  };
  const adicionarConta = (empresa = "", conta = {}) => {
    const linha = document.createElement("div");
    linha.className = "tipos-tabela__linha";
    linha.innerHTML = `
      <span class="conta-empresa">${empresa !== "" ? `<b>${esc(empresa)}</b> <span class="muted">${esc(nomesEmpresa.get(Number(empresa)) || "")}</span>`
        : `<input type="text" name="empresa" inputmode="numeric" required aria-label="Código da empresa no UAU" placeholder="Empresa">`}
        <span class="selo selo--aviso" data-situacao-conta></span></span>
      <input type="text" name="banco" inputmode="numeric" maxlength="10" aria-label="Banco da empresa ${esc(empresa)}" placeholder="Ex.: 341">
      <input type="text" name="conta" maxlength="30" aria-label="Conta da empresa ${esc(empresa)}" placeholder="Ex.: 98423-0">
      <button class="btn btn--ghost btn--sm btn--excluir" type="button" title="Limpar banco e conta desta empresa" aria-label="Limpar banco e conta">✕</button>`;
    linha.dataset.empresa = empresa;
    linha.querySelector('[name="banco"]').value = conta.banco || "";
    linha.querySelector('[name="conta"]').value = conta.conta || "";
    linha.querySelectorAll("input").forEach((i) => i.addEventListener("input", () => marcarConta(linha)));
    linha.querySelector("button").addEventListener("click", () => {
      linha.querySelector('[name="banco"]').value = linha.querySelector('[name="conta"]').value = "";
      marcarConta(linha);
    });
    listaContas.appendChild(linha);
    marcarConta(linha);
  };
  contasEmpresas.empresas.forEach((e) => adicionarConta(String(e), contasEmpresas.contas[String(e)]));
  pagina.querySelector("#conta-adicionar").addEventListener("click", () => adicionarConta());
  pagina.querySelector("#contas-salvar").addEventListener("click", async () => {
    const contas = {};
    for (const linha of listaContas.querySelectorAll(".tipos-tabela__linha")) {
      const empresa = linha.dataset.empresa || linha.querySelector('[name="empresa"]').value.trim();
      if (!empresa) continue;
      if (!/^\d+$/.test(empresa)) return toast(`Empresa "${empresa}": use o código numérico da empresa no UAU.`, true);
      contas[empresa] = { banco: linha.querySelector('[name="banco"]').value.trim(), conta: linha.querySelector('[name="conta"]').value.trim() };
    }
    try {
      await api("/api/configuracoes/contas-empresas", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(contas) });
      const faltam = Object.values(contas).filter((c) => !c.banco || !c.conta).length;
      toast(faltam ? `Banco e conta gravados. ${faltam} empresa(s) ainda sem banco/conta (as linhas delas ficam em branco).`
        : "Banco e conta das empresas gravados.");
    } catch (erro) { toast(erro.message, true); }
  });

  // Gerar processos no UAU: rota, campos de teste e a trava do envio.
  const formProcessos = pagina.querySelector("#form-processos");
  const cfgProcessos = await api("/api/configuracoes/processos-uau");
  formProcessos.elements.liberado.checked = Boolean(cfgProcessos.liberado);
  formProcessos.elements.rota.value = cfgProcessos.rota || "somente_gerarprocesso";
  formProcessos.elements.numero_nota_teste.value = cfgProcessos.numero_nota_teste || "";
  formProcessos.elements.aplicacao_teste.value = cfgProcessos.aplicacao_teste || "";
  formProcessos.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const e = formProcessos.elements;
    if (e.liberado.checked && !cfgProcessos.liberado && !window.confirm(
      "Liberar o envio ao UAU?\n\nA partir daqui, o botão Gerar Processos cria processos de pagamento reais no ERP.")) return;
    try {
      await api("/api/configuracoes/processos-uau", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({
        liberado: e.liberado.checked, rota: e.rota.value,
        numero_nota_teste: e.numero_nota_teste.value.trim(), aplicacao_teste: e.aplicacao_teste.value.trim() }) });
      cfgProcessos.liberado = e.liberado.checked;
      toast(e.liberado.checked ? "Parâmetros gravados. Envio ao UAU liberado." : "Parâmetros gravados. Envio ao UAU travado.");
    } catch (erro) { toast(erro.message, true); }
  });
  travarLiberacao(pagina);

  // ITEMPROCESSO por colaborador: CPFs com código próprio (ex.: pró-labore).
  const listaCpf = pagina.querySelector("#cpf-lista");
  const adicionarCpf = (regra = { descricao: "", cpf: "", codigo: "" }) => {
    const linha = document.createElement("div");
    linha.className = "tipos-tabela__linha";
    linha.innerHTML = `
      <input type="text" name="descricao" aria-label="Descrição" placeholder="Descrição">
      <input type="text" name="cpf" required inputmode="numeric" aria-label="CPF" placeholder="Somente números">
      <input type="text" name="codigo" required aria-label="Código ITEMPROCESSO" placeholder="IS00000">
      <button class="btn btn--ghost btn--sm btn--excluir" type="button" title="Remover este CPF" aria-label="Remover este CPF">✕</button>`;
    ["descricao", "cpf", "codigo"].forEach((c) => { linha.querySelector(`[name="${c}"]`).value = regra[c] || ""; });
    linha.querySelector("button").addEventListener("click", () => {
      const cpf = linha.querySelector('[name="cpf"]').value.trim() || "sem CPF";
      if (!window.confirm(`Remover o CPF ${cpf}?\nA remoção vale depois de clicar em Gravar.`)) return;
      linha.remove();
    });
    listaCpf.appendChild(linha);
  };
  (await api("/api/configuracoes/itemprocesso-cpf")).forEach((r) => adicionarCpf(r));
  pagina.querySelector("#cpf-adicionar").addEventListener("click", () => adicionarCpf());
  pagina.querySelector("#cpf-salvar").addEventListener("click", async () => {
    const itens = [...listaCpf.querySelectorAll(".tipos-tabela__linha")].map((linha) => ({
      descricao: linha.querySelector('[name="descricao"]').value.trim(),
      cpf: linha.querySelector('[name="cpf"]').value.trim(),
      codigo: linha.querySelector('[name="codigo"]').value.trim(),
    }));
    if (itens.some((i) => !i.cpf || !i.codigo)) return toast("Preencha CPF e código de todas as linhas.", true);
    try {
      await api("/api/configuracoes/itemprocesso-cpf", { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(itens) });
      toast("ITEMPROCESSO por colaborador gravado. Vale para as próximas importações abertas.");
    } catch (erro) { toast(erro.message, true); }
  });
}

// ---------------------------------------------------------------- Usuários (tela própria, só administrador)
const ROTULOS_PAPEL = { visualizador: "Visualizador", importador: "Importador", admin: "Administrador" };

function dataHoraCurta(valor) {
  if (!valor) return "";
  const data = new Date(valor);
  return Number.isNaN(data.getTime()) ? "" : data.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

async function viewUsuarios() {
  const pagina = montar("tpl-usuarios");
  const corpo = pagina.querySelector("#usuarios-lista");
  const busca = pagina.querySelector("#usuarios-busca");
  const vazio = pagina.querySelector("#usuarios-vazio");
  const resumo = pagina.querySelector("#usuarios-resumo");
  let usuarios = [];

  const desenharResumo = () => {
    const ativos = usuarios.filter((u) => u.ativo);
    const contar = (papel) => ativos.filter((u) => u.papel === papel).length;
    const item = (rotulo, valor) => `<div class="usuarios-resumo__item"><span>${rotulo}</span><strong>${valor}</strong></div>`;
    resumo.innerHTML = item("Ativos", ativos.length) + item("Administradores", contar("admin"))
      + item("Importadores", contar("importador")) + item("Visualizadores", contar("visualizador"))
      + item("Inativos", usuarios.length - ativos.length);
  };

  const desenharLista = () => {
    const termo = busca.value.trim().toLowerCase();
    const visiveis = usuarios.filter((u) => !termo || `${u.email} ${u.nome || ""}`.toLowerCase().includes(termo));
    vazio.hidden = visiveis.length > 0;
    corpo.innerHTML = visiveis.map((u) => `
      <tr data-id="${esc(u.id)}" class="${u.ativo ? "" : "usuario--inativo"}">
        <td>${esc(u.email)}${u.id === auth.usuario.id ? ' <span class="muted">(você)</span>' : ""}</td>
        <td><input type="text" name="nome" maxlength="120" value="${esc(u.nome || "")}" aria-label="Nome de ${esc(u.email)}"></td>
        <td><select name="papel" aria-label="Papel de ${esc(u.email)}">${Object.entries(ROTULOS_PAPEL).map(([v, r]) =>
          `<option value="${v}" ${u.papel === v ? "selected" : ""}>${r}</option>`).join("")}</select></td>
        <td><input type="checkbox" name="ativo" ${u.ativo ? "checked" : ""} aria-label="${esc(u.email)} ativo"></td>
        <td class="muted">${esc(dataHoraCurta(u.ultimo_login_em)) || "nunca entrou"}</td>
        <td><button class="btn btn--secondary btn--sm" type="button">Gravar</button></td>
      </tr>`).join("");
    corpo.querySelectorAll("tr").forEach((linha) => linha.querySelector("button").addEventListener("click", async () => {
      const c = (n) => linha.querySelector(`[name="${n}"]`);
      try {
        await api(`/api/usuarios/${encodeURIComponent(linha.dataset.id)}`, { method: "PUT", headers: JSON_HEADERS,
          body: JSON.stringify({ papel: c("papel").value, ativo: c("ativo").checked, nome: c("nome").value.trim() }) });
        toast("Usuário gravado. O papel novo vale na próxima ação da pessoa.");
        await carregar();
      } catch (erro) { toast(erro.message, true); }
    }));
  };

  const carregar = async () => {
    usuarios = await api("/api/usuarios");
    desenharResumo();
    desenharLista();
  };

  busca.addEventListener("input", desenharLista);
  const form = pagina.querySelector("#form-convite");
  form.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    if (!form.checkValidity()) return form.reportValidity();
    const e = form.elements;
    try {
      await api("/api/usuarios", { method: "POST", headers: JSON_HEADERS,
        body: JSON.stringify({ email: e.email.value.trim(), nome: e.nome.value.trim(), papel: e.papel.value }) });
      toast(`${e.email.value.trim()} cadastrado. A pessoa já pode entrar com a conta Microsoft da Unità.`);
      form.reset();
      await carregar();
    } catch (erro) { toast(erro.message, true); }
  });
  await carregar();
}

// ---------------------------------------------------------------- papel na tela
// A tela esconde o que o papel não permite (é só conforto: quem barra de verdade é o servidor).
const VERBOS_DE_GRAVACAO = /^(\+|✕|gravar|salvar|excluir|enviar|gerar|reenviar|completar|limpar|remover|adicionar|importar|classificar|convidar|substituir|processar|desfazer|aplicar|usar|trocar|conferir no uau|selecionar arquivo|continuar envio|cancelar o restante|informar nº|não foi criado|restaurar)/i;

function esconderAcoesDeGravacao(raiz) {
  if (document.body.dataset.papel !== "visualizador") return;
  raiz.querySelectorAll("button, a.btn, input[type=submit], .dropzone, input[type=file]").forEach((el) => {
    if (el.closest("[data-leitura]") || el.hasAttribute("data-leitura") || el.closest(".usuario, .login")) return;
    const texto = (el.textContent || el.value || "").trim();
    const download = el.tagName === "A" && /\/api\/.*\.xlsx/.test(el.getAttribute("href") || "");
    if (!download && (VERBOS_DE_GRAVACAO.test(texto) || el.classList.contains("btn--excluir")
        || el.matches(".dropzone, input[type=file]"))) el.hidden = true;
  });
}

let observandoPapel = false;
function aplicarPapel() {
  const u = auth.usuario;
  document.body.dataset.papel = u ? u.papel : "admin";
  document.getElementById("nav-usuarios").hidden = !(auth.ativo && u?.papel === "admin");
  const chip = document.getElementById("usuario");
  chip.hidden = !(auth.ativo && u);
  if (auth.ativo && u) {
    const nomeEl = document.getElementById("usuario-nome");
    nomeEl.textContent = (u.nome || u.email.split("@")[0]).split(" ")[0];
    nomeEl.title = `${u.nome ? `${u.nome} · ` : ""}${u.email} · ${ROTULOS_PAPEL[u.papel] || u.papel}`;
    document.getElementById("usuario-papel").textContent = ROTULOS_PAPEL[u.papel] || u.papel;
  }
  if (!observandoPapel) {
    observandoPapel = true;
    new MutationObserver(() => esconderAcoesDeGravacao(app)).observe(app, { childList: true, subtree: true });
  }
}

// Liberação do envio à UAU: só o administrador muda a caixa.
function travarLiberacao(pagina) {
  if (!auth.ativo || auth.usuario?.papel === "admin") return;
  const caixa = pagina.querySelector('#form-processos [name="liberado"]');
  if (caixa) caixa.disabled = true;
  const aviso = pagina.querySelector("[data-so-admin-aviso]");
  if (aviso) aviso.hidden = false;
}

// Downloads (<a href="/api/...xlsx">) dentro do iframe: o link comum não leva a sessão, então baixa por fetch.
document.addEventListener("click", async (evento) => {
  const link = evento.target.closest('a[href^="/api/"]');
  if (!link || !auth.ativo || !auth.sessao) return;
  evento.preventDefault();
  try {
    const resposta = await fetch(link.getAttribute("href"), { headers: cabecalhosDeLogin() });
    if (resposta.status === 401) { guardarSessao(null); return mostrarLogin("Sua sessão terminou. Entre de novo."); }
    if (!resposta.ok) throw new Error((await resposta.json().catch(() => ({}))).detail || `Erro ${resposta.status}`);
    const nome = (resposta.headers.get("content-disposition") || "").match(/filename\*?=(?:UTF-8'')?"?([^";]+)/i);
    const url = URL.createObjectURL(await resposta.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: nome ? decodeURIComponent(nome[1]) : "extracao.xlsx" });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  } catch (erro) { toast(erro.message, true); }
});

// ---------------------------------------------------------------- tela de login
const telaLogin = document.getElementById("tela-login");
const botaoMicrosoft = document.getElementById("login-microsoft");
const textoBotaoMicrosoft = botaoMicrosoft.innerHTML;

function mensagemLogin(texto, erro = true) {
  const aviso = document.getElementById("login-mensagem");
  aviso.textContent = texto || "";
  aviso.hidden = !texto;
  aviso.classList.toggle("ul-aviso-info", !erro);
}

function mostrarLogin(mensagem, erro = true) {
  document.body.classList.add("sem-login");
  telaLogin.hidden = false;
  mensagemLogin(mensagem, erro);
  botaoMicrosoft.focus();
}

async function entrouNoSistema() {
  auth.usuario = await api("/api/eu");
  telaLogin.hidden = true;
  document.body.classList.remove("sem-login");
  mensagemLogin("");
  aplicarPapel();
  if (!location.hash || location.hash === "#/") {
    location.hash = auth.usuario.papel === "visualizador" ? "#/historico" : "#/arquivos";
  }
  rotear();
  atualizarCadastrosUauAoAbrir();
}

function botaoAguardando(sim) {
  if (sim) {
    botaoMicrosoft.setAttribute("aria-disabled", "true");
    botaoMicrosoft.innerHTML = '<span class="ul-girando"></span>Entrando pela janela da Microsoft…';
  } else {
    botaoMicrosoft.removeAttribute("aria-disabled");
    botaoMicrosoft.innerHTML = textoBotaoMicrosoft;
  }
}

// O login abre numa janela pop-up (a Microsoft não abre dentro do iframe do portal). Se o navegador bloquear o
// pop-up: aberto direto, segue pelo redirecionamento comum; dentro do iframe, pede para liberar os pop-ups.
let janelaLogin = null;
botaoMicrosoft.addEventListener("click", (evento) => {
  evento.preventDefault();
  if (janelaLogin && !janelaLogin.closed) { janelaLogin.focus(); return; }
  const largura = 520, altura = 680;
  const esquerda = Math.max(0, (window.screenX || 0) + ((window.outerWidth || largura) - largura) / 2);
  const topo = Math.max(0, (window.screenY || 0) + ((window.outerHeight || altura) - altura) / 2);
  janelaLogin = window.open("/api/auth/microsoft/start?popup=1", "importacao-login-microsoft",
    `popup=yes,width=${largura},height=${altura},left=${Math.round(esquerda)},top=${Math.round(topo)}`);
  if (!janelaLogin) {
    if (window.top === window) { location.href = "/api/auth/microsoft/start"; return; }
    return mensagemLogin("O navegador bloqueou a janela de login. Permita pop-ups para este site e clique de novo.");
  }
  mensagemLogin("");
  botaoAguardando(true);
  const vigia = setInterval(() => {  // janela fechada sem concluir: o botão volta ao normal
    if (!janelaLogin || janelaLogin.closed) { clearInterval(vigia); janelaLogin = null; botaoAguardando(false); }
  }, 600);
});
window.addEventListener("pageshow", () => botaoAguardando(false));

// Resultado do pop-up: só vale mensagem da própria origem do sistema.
window.addEventListener("message", async (evento) => {
  if (evento.origin !== location.origin || evento.data?.tipo !== "importacao-login") return;
  botaoAguardando(false);
  if (evento.data.erro) return mostrarLogin(evento.data.erro);
  if (!evento.data.sessao) return;
  guardarSessao(evento.data.sessao);
  try { await entrouNoSistema(); } catch (falha) { if (!telaLogin.hidden) return; mostrarLogin(falha.message); }
});

document.getElementById("usuario-sair").addEventListener("click", async () => {
  if (temAlteracoes() && !window.confirm("Há alterações não gravadas nesta tela. Sair mesmo assim?")) return;
  await fetch("/api/auth/logout", { method: "POST", headers: CABECALHO_SISTEMA }).catch(() => {});
  guardarSessao(null);
  auth.usuario = null;
  app.innerHTML = "";
  document.getElementById("usuario").hidden = true;
  mostrarLogin("Você saiu do sistema.", false);
});

// Erro devolvido pelo servidor no retorno da Microsoft (/?erro=...): mostra no cartão e limpa o endereço.
function erroDoEndereco() {
  const erro = new URLSearchParams(location.search).get("erro");
  if (erro) history.replaceState(null, "", location.pathname + location.hash);
  return erro;
}

// ---------------------------------------------------------------- início
async function iniciarSistema() {
  const config = await fetch("/api/auth/config").then((r) => r.json()).catch(() => ({ ativo: false }));
  auth.ativo = Boolean(config.ativo);
  window.addEventListener("hashchange", () => { if (!auth.ativo || auth.usuario) rotear(); });
  if (!auth.ativo) {  // computador local: sem login, como sempre
    auth.usuario = null;
    aplicarPapel();
    if (!location.hash) location.hash = "#/arquivos";
    rotear();
    atualizarCadastrosUauAoAbrir();
    return;
  }
  const erro = erroDoEndereco();
  if (erro) return mostrarLogin(erro);
  // Já tem sessão (cookie)? Confere sem mostrar "sessão terminou" a quem só está abrindo o sistema.
  const sessao = await fetch("/api/eu", { headers: cabecalhosDeLogin() }).catch(() => null);
  if (!sessao || sessao.status === 401) { guardarSessao(null); return mostrarLogin(); }
  try { await entrouNoSistema(); } catch (falha) { if (!telaLogin.hidden) return; mostrarLogin(falha.message); }
}

iniciarSistema();
