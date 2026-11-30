# Supabase — banco e permissões

> **Login:** desde 30/11/2026 o login é com a conta Microsoft, feito pelo servidor do sistema
> (`backend/app/acesso.py`). O Supabase é só o banco: o login do Supabase (Authentication), o hook
> `perfil_no_token`, a anon key e a service role key não são mais usados. Rode também
> `20261130000001_login_microsoft.sql` e veja a seção "Login com a conta Microsoft" no fim.

As *migrations* ficam em `migrations/` e rodam **nesta ordem**:

| Arquivo | O que cria |
|---|---|
| `20261110000001_tabelas.sql` | As tabelas do sistema (as mesmas do SQLite atual), as colunas de auditoria (`gravado_por`, `atualizado_por`, `enviado_por`, `criado_por`) e o cache da UAU (`uau_cache`). |
| `20261130000001_login_microsoft.sql` | Solta `perfis` do login do Supabase (`auth.users`): o admin cadastra a pessoa pelo e-mail e ela entra com a conta Microsoft. Acrescenta `entra_oid` e `ultimo_login_em`. |
| `20261110000002_perfis_permissoes.sql` | A tabela `perfis` (visualizador / importador / admin), o perfil automático para cada usuário novo, a função `perfil_no_token` (papel dentro do login) e o RLS fechando todas as tabelas para o navegador. |

Os dois arquivos podem ser rodados de novo sem estragar nada.

## Como rodar (SQL Editor)

1. No painel do Supabase, abra **SQL Editor › New query**.
2. Cole todo o conteúdo de `20261110000001_tabelas.sql` e clique em **Run**. O resultado esperado é "Success. No rows returned".
3. Abra outra *query*, cole `20261110000002_perfis_permissoes.sql` e clique em **Run**.
4. Em **Table Editor**, devem aparecer 19 tabelas, todas com o selo **RLS enabled**.

## Depois de rodar

- **Authentication › Sign In / Providers:**
  - deixar só **Email**;
  - *Allow new users to sign up* = **off**;
  - *Confirm email* = **on**.
- **Authentication › Hooks › Customize Access Token (JWT) Claims:**
  - ativar o hook;
  - em *Schema*, escolher `public`;
  - em *Function*, escolher `perfil_no_token`.
- **Authentication › Users › Invite user:** convidar cada pessoa. Todo usuário novo entra como **visualizador**.
- **Authentication › URL Configuration**, depois que a Vercel publicar o sistema (Etapa E):
  - em **Site URL**, colocar o endereço do sistema, por exemplo `https://import-pagamentos.vercel.app`;
  - em **Redirect URLs**, colocar o mesmo endereço com `/**` no fim.
  - É para lá que os links de convite e de "Esqueci minha senha" levam a pessoa. Lá ela cria a senha.
- **Trocar o papel**, pela tela do sistema (Parâmetros › Usuários, só para o admin) ou direto no Supabase:
  - abra **Table Editor › perfis**;
  - na linha da pessoa, mude `papel` para `importador` ou `admin`;
  - a pessoa precisa sair e entrar de novo para o papel novo valer.

## O que nunca fazer

- Nunca colocar no Git, no código ou no chat a `service_role key`, a `anon key` nem a senha do banco. Elas vão só para as variáveis de ambiente da Vercel.
- Nunca criar política de RLS liberando leitura de tabelas de dados para `anon` ou `authenticated`. Essas tabelas têm CPF, nomes e valores de pagamento, e todo acesso a elas passa pelo servidor.

## Login com a conta Microsoft

1. **Entra** (registro do aplicativo deste sistema › Autenticação): URI de redirecionamento do tipo **Web**
   `https://<endereço do sistema>/api/auth/microsoft/callback` — exatamente igual ao `APP_URL` + esse caminho.
2. **Vercel** (Settings › Environment Variables, Production): `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`,
   `ENTRA_CLIENT_SECRET`, `APP_URL` e `SESSION_SECRET` (gerar com
   `python -c "import secrets; print(secrets.token_hex(32))"`). Depois, **Redeploy**.
3. **Supabase › SQL Editor**: rodar `20261130000001_login_microsoft.sql`.
4. Cada pessoa precisa estar em **Parâmetros › Usuários** (ou na tabela `perfis`) com o e-mail da conta Microsoft
   da Unità e **ativa**. Quem não estiver cadastrado vê "Seu usuário ainda não tem acesso".
5. **Iframe do portal:** o login abre numa janela pop-up (a Microsoft não abre dentro de iframe). O `<iframe>` do
   portal precisa permitir pop-ups: se tiver o atributo `sandbox`, incluir `allow-popups`,
   `allow-popups-to-escape-sandbox`, `allow-scripts`, `allow-same-origin` e `allow-downloads` (extrações). O
   navegador também não pode bloquear pop-ups do endereço do sistema.
6. Anotar o vencimento do segredo do Entra e trocar `ENTRA_CLIENT_SECRET` antes dele, senão ninguém entra.
7. Depois de todos entrarem pela Microsoft, dá para tirar da Vercel `SUPABASE_URL`, `SUPABASE_ANON_KEY` e
   `SUPABASE_SERVICE_ROLE_KEY`, e desligar em Supabase › Authentication o hook `perfil_no_token`.
