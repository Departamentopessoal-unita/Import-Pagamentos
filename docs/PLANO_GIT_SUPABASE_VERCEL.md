# Importação de Pagamentos ERP UAU — passo a passo para Git, Supabase e Vercel

Versão 1 · 10/11/2026

- **Código:** GitHub `Departamentopessoal-unita/Import-Pagamentos`
- **Banco e login:** Supabase, projeto `luakjeopyqbmrgnwksko`
- **Publicação:** Vercel, time `departamento-pessoal-unita`

Hoje o sistema roda no seu computador: `INICIAR_SISTEMA.bat`, FastAPI, banco SQLite em `data/` e as credenciais da UAU lidas da pasta `06 - Informações de Acesso`. A mudança põe o código no Git e o banco no Supabase (Postgres, com login e permissões), e publica na Vercel. Cada pessoa passa a entrar com usuário e senha pelo navegador, de qualquer lugar.

---

## 0. Decisões e pontos de atenção (ler antes de começar)

| Tema | O que muda | Por quê |
|---|---|---|
| **Credenciais da UAU** | Saem do arquivo da pasta `06` e passam para **variáveis de ambiente da Vercel**. Nunca vão para o Git. | A pasta 06 é sigilosa, e o Git e a Vercel não leem arquivos do seu computador. |
| **Banco** | SQLite → Postgres do Supabase. As tabelas são as mesmas; os campos de texto JSON viram `jsonb`. | A Vercel não guarda arquivos entre uma requisição e outra. Isso também resolve o problema de o OneDrive "voltar" o banco. |
| **Gerar Processos** | Hoje envia em uma *thread* em segundo plano e acompanha o andamento na memória. Na Vercel isso não funciona: a função termina quando responde. Passa a enviar **um processo por requisição**: a tela pede "envie o próximo" até acabar, e o andamento fica no banco. | A Vercel congela a função depois da resposta, então uma thread em segundo plano pararia no meio do envio. |
| **Cache da UAU** | O aquecimento ao iniciar e a atualização em segundo plano deixam de existir. O cache passa a ser por requisição, mais uma tabela de cache no banco para planejamento e obras. | Pelo mesmo motivo da linha anterior. Sem isso, as telas ficariam lentas a cada "partida a frio". |
| **Arquivo .xls antigo** | Hoje existe uma última alternativa que abre o arquivo no Excel do Windows. Ela não existe na Vercel (Linux). | A leitura direta corrigida (`_xls_com_indice_corrigido`) já resolve o arquivo de Empregados atual. Só um .xls fora do padrão deixaria de ser lido. |
| **Tamanho do envio** | A Vercel aceita no máximo **4,5 MB por requisição**. | Se algum Empregados ou PDF passar disso, o envio vai direto para o Storage do Supabase. |
| **Tempo por requisição** | Plano Hobby: até 60 s. Plano Pro: até 300 s. | Algumas telas (encargos com o planejamento de várias obras, Conferir no UAU) levam de 5 a 30 s. Cabe, mas é preciso configurar `maxDuration`. |
| **Plano da Vercel** | O plano **Hobby é só para uso pessoal, não comercial**. Para uso da empresa, o correto é o **Pro** (por usuário/mês). | Termos de uso da Vercel. |
| **Região** | Vercel em `gru1` (São Paulo), e o Supabase também em São Paulo (`sa-east-1`), se o projeto foi criado lá. | Menos atraso entre a tela, o banco e a UAU. |
| **API da UAU** | Testei em 10/11/2026: o endereço é **público** (HTTPS, IP público) e responde pela internet. | **Confirmar com a Globaltec/UAU se há liberação por IP.** Se houver, a Vercel precisa de IP fixo (recurso pago) ou de um proxy com IP fixo. |

---

## 1. Perfis de acesso (permissionamento)

São três papéis. O **administrador** é opcional, mas alguém precisa cadastrar os usuários e liberar o envio à UAU.

| O que pode fazer | Visualizador | Importador | Administrador |
|---|:-:|:-:|:-:|
| Entrar no sistema e ver Histórico, Resumo, Ver linhas, Validações e Saldo | ✅ | ✅ | ✅ |
| Baixar a Extração (.xlsx) de uma gravação | ✅ | ✅ | ✅ |
| Ver Preenchimentos e Parâmetros (somente leitura) | ✅ | ✅ | ✅ |
| Inserção de Arquivos (enviar Empregados, Líquidos, Marka, Miraus, benefício, consignado) | — | ✅ | ✅ |
| Preencher DE/PARA (Empresa, Obra, Cargo, Colaboradores, Benefícios) e Guias de encargos | — | ✅ | ✅ |
| Gravar importação, gravar encargos, excluir gravação | — | ✅ | ✅ |
| **Gerar Processos na UAU**, Reenviar, Completar, Conferir no UAU | — | ✅ | ✅ |
| Alterar Parâmetros (tipos, estagiários, banco e conta, MESPL) | — | ✅ | ✅ |
| **Liberar ou travar o envio à UAU** (Parâmetros › Gerar processos) | — | — | ✅ |
| Cadastrar usuários e trocar o papel deles | — | — | ✅ |

**Como fica no sistema:**

- **Login** pelo Supabase Auth, com e-mail e senha. A tela de login é nova e segue o padrão visual v2.
- **Tabela `perfis`** no banco, com o papel de cada usuário (`visualizador`, `importador` ou `admin`). O papel também vai no token de login, por um *hook* do Supabase.
- **O servidor confere o papel em toda requisição.** Leitura (GET) é liberada para qualquer usuário logado. Gravação (POST/PUT/DELETE) exige `importador`. Liberar envio e gerenciar usuários exige `admin`. Quem não pode recebe "403 – sem permissão".
- **A tela esconde** os botões que o papel não permite. É só conforto: quem bloqueia de verdade é o servidor.
- **RLS (Row Level Security)** fica ligado em todas as tabelas. Com a chave pública, um usuário só lê o próprio perfil; todo o resto passa pelo servidor, com a chave de serviço, que nunca vai para o navegador.
- **Registro de quem fez o quê:** gravações, processos e alterações de DE/PARA passam a guardar o usuário e a data.

---

## 2. Passo a passo

A coluna **Quem** indica se o passo é seu (contas, chaves, cliques nos painéis) ou meu (código). Credenciais você cola direto nos painéis; eu não preciso vê-las.

### Etapa A — Preparação

| # | Quem | Passo |
|---|---|---|
| A1 | Você | Confirmar com o suporte UAU/Globaltec se a API aceita acesso de qualquer IP. Se pedirem IP fixo, me avise antes de seguir. |
| A2 | Você | Escolher o plano da Vercel (**Pro**, para uso da empresa) e quem serão os membros do time. |
| A3 | Você | No Supabase, conferir a **região** do projeto (Settings › General). O ideal é São Paulo. |
| A4 | Você | Instalar o **Git** no computador (git-scm.com). Hoje ele não está instalado. |
| A5 | Você | Definir a lista de usuários e o papel de cada um (visualizador / importador / admin). |

### Etapa B — Git (GitHub)

> **Status em 10/11/2026**
>
> **Feito:**
> - `.gitignore`, `.gitattributes` e `.env.exemplo` criados.
> - Os CPFs do pró-labore saíram do código: agora estão só no banco, com backup antes.
> - Varredura dos 41 arquivos que vão para o Git: nenhum CPF, segredo, e-mail, endereço da UAU ou nome de colaborador.
> - O sistema local continua igual e os 90 testes passam.
>
> **Concluída em 10/11/2026:**
> - Repositório trocado para **privado**.
> - Git instalado e primeiro `push` feito: 1 commit ("Versão inicial"), 41 arquivos, branch `main`.

| # | Quem | Passo |
|---|---|---|
| B1 | Eu | Organizar o projeto para o repositório:<br>• `api/index.py` (entrada da Vercel)<br>• `public/` (as telas, hoje em `web/`)<br>• `backend/app`<br>• `supabase/migrations/`<br>• `docs/`<br>• `vercel.json`<br>• `requirements.txt` |
| B2 | Eu | Criar o `.gitignore`, para que **nunca** subam: `data/`, `*.sqlite3`, `.env*`, `_versoes/`, `_backup*`, a pasta `06 - Informações de Acesso` e as planilhas e PDFs de exemplo com dados pessoais. |
| B3 | Eu | Rodar uma checagem para garantir que nenhum segredo, CPF ou nome de colaborador vai no primeiro *commit*. |
| B4 | Você | Dar acesso ao repositório (ou fazer o primeiro `git push`, se preferir) e proteger a branch `main` (Settings › Branches). |
| B5 | Nós | Combinar a regra: `main` = produção; cada mudança em uma branch própria, que a Vercel publica como prévia antes de ir para produção. |

### Etapa C — Supabase (banco, login e permissões)

> **Status em 10/11/2026:** Etapa C concluída.
> - *Migrations* rodadas no Supabase.
> - Login só por convite.
> - Hook `perfil_no_token` ativo.
> - Primeiro usuário admin criado.
> - As *migrations* também foram testadas num Postgres local: são repetíveis, RLS fecha os dados para o navegador e o hook põe o papel no token.

| # | Quem | Passo |
|---|---|---|
| C1 | Eu | Escrever as *migrations* SQL em `supabase/migrations/`:<br>• tabelas atuais convertidas para Postgres (lotes, histórico, processos UAU, DE/PARA, classificações, colaboradores avulsos, destinos e vínculos de benefício, configurações);<br>• tabela `perfis`;<br>• tabela de cache da UAU;<br>• coluna de auditoria `gravado_por`;<br>• RLS ligado com as políticas. |
| C2 | Você | Rodar as *migrations* no projeto, em SQL Editor › colar › Run (ou eu rodo, se você me passar a conexão por variável de ambiente). |
| C3 | Você | Authentication › Providers: deixar só **E-mail**, desligar o cadastro aberto (*Allow new users to sign up* = off) e ativar a confirmação de e-mail. |
| C4 | Você | Authentication › Hooks: ativar o *Custom Access Token Hook* com a função `perfil_no_token` (vem nas migrations). É ela que coloca o papel no token. |
| C5 | Você | Criar os usuários em Authentication › Users › Invite. Depois, definir o papel de cada um na tabela `perfis` (ou pela tela de usuários do próprio sistema, para o admin). |
| C6 | Você | Copiar de Settings › API: `Project URL`, `anon key` e `service_role key`. **Não mande essas chaves por e-mail ou chat**; elas vão direto na Vercel (Etapa E). |
| C7 | Você | Copiar de Settings › Database a *connection string* do **pooler** (modo *transaction*, porta 6543). |

### Etapa D — Mudanças no código (comportamento igual ao de hoje)

> **Status em 10/11/2026:**
> - **D1 feito:** `db.py` funciona com SQLite (sem `DATABASE_URL`, o sistema local de hoje) ou Postgres (com `DATABASE_URL`). Teste novo `test_db.py` passa nos dois bancos.
> - **D2 feito:** credenciais da UAU pelas variáveis `UAU_*` quando existem; senão, pelo arquivo da pasta 06.
> - **D3 feito:** login e permissões.
>   - Tela de login com "Esqueci minha senha" e criação de senha pelo link do convite.
>   - Token conferido no Supabase e papel lido da tabela `perfis` em toda chamada. Mudar o papel ou desativar alguém vale em até 1 minuto.
>   - Visualizador: só leitura. Na tela não aparecem "Inserção de Arquivos" nem botões de gravar.
>   - Liberar o envio à UAU: só o admin.
>   - Parâmetros › Usuários (admin): trocar papel, ativar/desativar e convidar. O convite precisa de `SUPABASE_SERVICE_ROLE_KEY`.
>   - Auditoria: `gravado_por`, `enviado_por`, `criado_por` e `atualizado_por` gravados no Postgres.
>   - No computador local (sem `SUPABASE_URL`) nada muda: o sistema abre sem login.
> - 102 testes passando no SQLite, mais o teste de banco no Postgres.
> - Teste de ponta a ponta com Postgres local e um Supabase Auth simulado: login, recusa de senha errada, 401/403 por papel, convite com criação de senha, último admin protegido.
> - **D4 feito:** Gerar Processos sem thread na versão publicada.
>   - A fila fica no banco (`configuracoes`, chave `envio_processos:<id>`) e a tela pede uma linha por vez (`POST .../processos/proxima`).
>   - Cada linha é "reservada" com troca atômica: duas abas nunca enviam a mesma linha.
>   - Se a função cair no meio, a linha fica "Conferir no UAU" e a fila segue, sem reenviar às cegas.
>   - Fechar a tela pausa o envio; ao voltar aparecem **Continuar envio** e **Cancelar o restante**.
>   - UAU fora do ar devolve o resto como pendente. Envio travado no meio pelo admin para na hora.
>   - No computador local continua a thread de sempre.
> - **D5 feito:** cache da UAU na versão publicada.
>   - Fica também na tabela `uau_cache`, compartilhado entre as instâncias da Vercel.
>   - Vencido, é atualizado na hora, sem segundo plano. Com a UAU fora, vale o guardado até a idade máxima.
>   - O aquecimento ao iniciar só existe no local.
> - 109 testes no SQLite e 11 no Postgres.
> - Na tela, testado com Postgres e login simulados e a UAU desligada de propósito: envio pausado, Continuar, trava do admin e fila até o fim.
> - **D6 em parte:** na versão publicada, uploads temporários e extrações vão para `/tmp`.
>   - Falta: envio de arquivo acima de 4,5 MB pelo Storage do Supabase, só se algum arquivo real passar disso.
> - Próximo: Etapa E (`vercel.json`, `api/index.py`, variáveis na Vercel).

| # | Quem | Passo |
|---|---|---|
| D1 | Eu | Camada de banco: trocar SQLite por Postgres (psycopg) mantendo as mesmas funções do `db.py`, para que telas e regras não mudem. |
| D2 | Eu | Credenciais da UAU por variáveis de ambiente (`UAU_BASE_URL`, `UAU_INTEGRATION_TOKEN`, `UAU_LOGIN`, `UAU_PASSWORD`). O arquivo da pasta 06 continua valendo só para rodar localmente. |
| D3 | Eu | Login e permissões:<br>• tela de login;<br>• token do Supabase enviado em toda chamada;<br>• verificação do papel no servidor;<br>• botões escondidos conforme o papel. |
| D4 | Eu | Gerar Processos sem thread: envio linha a linha com o andamento no banco. A tela continua igual (barra, filtros, rolagem). Também fica mais seguro: se a conexão cair, a fila retoma de onde parou. |
| D5 | Eu | Cache da UAU no banco, sem tarefas em segundo plano. |
| D6 | Eu | Extração e arquivos temporários em `/tmp`. Envio grande pelo Storage do Supabase, se algum arquivo passar de 4,5 MB. |
| D7 | Eu | Rodar os 90 testes automáticos e mais testes de permissão (visualizador tentando gravar → recusado). |

### Etapa E — Vercel (publicação)

> **Status em 10/11/2026:** E3 pronto.
> - `api/index.py`: entrada da Vercel, que carrega o mesmo app do computador local.
> - `vercel.json`:
>   - região `gru1` (São Paulo);
>   - `maxDuration` de 300 s;
>   - todos os endereços vão para a função Python, que serve a API e as telas.
> - Testado localmente: 111 testes. Na Vercel de verdade só dá para conferir no primeiro deploy (E4).
>
> **Decidido em 10/11/2026:**
> - A1: a API da UAU aceita acesso de qualquer IP. Não precisa de IP fixo.
> - A2: plano **Hobby**, por decisão do usuário. Ele já foi avisado de que os termos da Vercel o reservam a uso pessoal.
> - Limites do Hobby que importam aqui:
>   - até 300 s por chamada, com o Fluid Compute, que é o padrão;
>   - 4,5 MB por envio de arquivo;
>   - o repositório precisa ser de uma **conta pessoal** do GitHub. Repositório privado de **organização** só funciona no Pro.

**Como fazer cada passo (Etapa E):**

1. **E1 — Importar o projeto.**
   - Na Vercel (time *departamento-pessoal-unita*), clique em **Add New › Project**.
   - Escolha o repositório `Import-Pagamentos` e clique em **Import**. Se ele não aparecer, autorize o GitHub da Vercel a ver esse repositório.
   - Em *Framework Preset*, escolha **Other**.
   - Deixe *Root Directory*, *Build* e *Output* em branco ou no padrão.
   - **Ainda não clique em Deploy:** abra antes *Environment Variables* (passo E2).
2. **E2 — Variáveis.** Cole cada uma com o valor copiado do Supabase ou da pasta 06, direto no campo, sem passar por chat ou e-mail:

   | Nome | De onde vem |
   |---|---|
   | `DATABASE_URL` | Supabase › **Connect** › *Transaction pooler* (porta **6543**), com a senha do banco no lugar de `[YOUR-PASSWORD]` |
   | `SUPABASE_URL` | Supabase › Settings › API › *Project URL* |
   | `SUPABASE_ANON_KEY` | Supabase › Settings › API › chave **anon / public** |
   | `SUPABASE_SERVICE_ROLE_KEY` | Supabase › Settings › API › chave **service_role** (secreta; só para os convites) |
   | `UAU_BASE_URL`, `UAU_INTEGRATION_TOKEN`, `UAU_LOGIN`, `UAU_PASSWORD` | Arquivo da pasta 06, os mesmos valores, sem as aspas |

   Marque **Production** e **Preview** em todas. Depois clique em **Deploy**.
3. **E4 — Primeiro teste, com o envio à UAU travado.**
   - Abra o endereço que a Vercel mostrar.
   - Deve aparecer a tela de login. Entre com o seu usuário admin.
   - Confira Parâmetros: "Envio ao UAU liberado" deve estar **desmarcado**. O banco do Supabase ainda está vazio, e a cópia dos dados é a Etapa F.
   - Se aparecer erro, me mande o print. Mande também o log em Vercel › Deployments › (o deploy) › **Logs**.
4. **Supabase › Authentication › URL Configuration.**
   - Em *Site URL*, coloque o endereço da Vercel.
   - Em *Redirect URLs*, coloque o mesmo endereço com `/**` no fim.
   - Sem isso, os links de convite e de "Esqueci minha senha" não voltam para o sistema.
5. **E5 — Domínio.** Opcional, em Settings › Domains.

| # | Quem | Passo |
|---|---|---|
| E1 | Você | Em Add New › Project, importar o repositório `Import-Pagamentos` (Framework: **Other**). |
| E2 | Você | Em Settings › Environment Variables, cadastrar para **Production** e **Preview**:<br>• `SUPABASE_URL`<br>• `SUPABASE_ANON_KEY`<br>• `SUPABASE_SERVICE_ROLE_KEY`<br>• `DATABASE_URL` (pooler)<br>• `UAU_BASE_URL`<br>• `UAU_INTEGRATION_TOKEN`<br>• `UAU_LOGIN`<br>• `UAU_PASSWORD` |
| E3 | Eu | `vercel.json`: função Python com região `gru1`, `maxDuration` adequado e as telas servidas como estáticas. |
| E4 | Você | Primeiro deploy pela branch de prévia: testar login, telas e uma importação **com o envio à UAU travado**. |
| E5 | Você | Settings › Domains: definir o endereço (por exemplo, `import-pagamentos.vercel.app` ou um domínio da Unità). |

### Etapa F — Migração dos dados e virada

> **Status em 10/11/2026:** F1 e F2 feitos.
> - O script `ferramentas/migrar_para_supabase.py` copiou o banco local para o Supabase e conferiu: 17 tabelas iguais, 10 gravações, 216 processos da UAU.
> - O envio à UAU ficou travado no Supabase.
> - Falta F3: conferir o Histórico e os processos no sistema publicado e, depois, o admin libera o envio.
> - Falta F4: deixar de usar o sistema local.
> - Atenção: o Supabase está em `us-east-1` (EUA) e a Vercel em `gru1`. Avaliar a velocidade; se ficar lenta, mudar a região da Vercel ou do banco.

| # | Quem | Passo |
|---|---|---|
| F1 | Eu | Script que copia o banco atual (SQLite) para o Supabase: lotes, Histórico, processos já gerados na UAU, DE/PARA, classificações, guias, parâmetros e banco/conta. Depois, ele confere contagens e totais. |
| F2 | Nós | Escolher um horário sem importação em andamento. Parar o sistema local, rodar o script e conferir lado a lado (Histórico, processos gerados, saldo). |
| F3 | Você | Liberar o envio à UAU no sistema novo (admin) e fazer um primeiro Gerar Processos acompanhado. |
| F4 | Você | Deixar de usar o `INICIAR_SISTEMA.bat`. O sistema local fica guardado por 30 dias como plano de volta, **sem ser usado**, para não haver dois bancos com dados diferentes. |

---

## 3. Ordem recomendada e o que não pode acontecer

1. **A** e **B** primeiro, porque o código precisa estar no Git antes de tudo.
2. **C** e **D** juntos. Eu testo localmente apontando para o Supabase antes de publicar.
3. **E** com o envio à UAU **travado** até a conferência da **F**.

Nunca:

- Pôr credenciais da UAU ou chaves do Supabase no código, no Git ou no chat.
- Usar o sistema local e o da Vercel ao mesmo tempo depois da virada, porque um Gerar Processos poderia duplicar pagamentos.
- Liberar o envio à UAU antes de conferir os processos já gerados no banco novo.
