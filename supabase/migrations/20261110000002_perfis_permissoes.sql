-- =====================================================================================================
-- Perfis de acesso (visualizador / importador / admin), RLS e o papel dentro do token de login.
--
-- Como a segurança funciona:
--   • O navegador só usa a chave pública (anon) para fazer login. Com ela, um usuário logado consegue ler
--     APENAS a própria linha de "perfis". Todas as outras tabelas ficam fechadas para anon/authenticated.
--   • Todo o resto passa pelo servidor (Vercel), que confere o papel do token e acessa o banco com a conexão
--     de serviço, que nunca vai para o navegador.
--   • O papel vai no token pelo Custom Access Token Hook (função perfil_no_token, abaixo).
--     Usuário inativo ou sem perfil recebe papel null → o servidor recusa tudo.
--
-- Rodar depois de 20261110000001_tabelas.sql. Pode rodar mais de uma vez.
-- =====================================================================================================

-- ---------- Tabela de perfis ----------
create table if not exists public.perfis (
    id            uuid primary key references auth.users (id) on delete cascade,
    email         text not null,
    nome          text,
    papel         text not null default 'visualizador'
                  check (papel in ('visualizador', 'importador', 'admin')),
    ativo         boolean not null default true,
    criado_em     timestamptz not null default now(),
    atualizado_em timestamptz not null default now(),
    atualizado_por uuid
);

-- Todo usuário novo (convidado em Authentication › Users) ganha um perfil de visualizador.
-- O admin promove depois para importador/admin.
create or replace function public.criar_perfil_do_usuario()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.perfis (id, email)
    values (new.id, coalesce(new.email, ''))
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists ao_criar_usuario on auth.users;
create trigger ao_criar_usuario
    after insert on auth.users
    for each row execute function public.criar_perfil_do_usuario();

-- Usuários que já existiam antes desta migration também ganham perfil.
insert into public.perfis (id, email)
select u.id, coalesce(u.email, '') from auth.users u
on conflict (id) do nothing;

-- ---------- Papel dentro do token (Custom Access Token Hook) ----------
create or replace function public.perfil_no_token(event jsonb)
returns jsonb
language plpgsql
stable
set search_path = ''
as $$
declare
    claims jsonb;
    papel_usuario text;
begin
    select p.papel into papel_usuario
      from public.perfis p
     where p.id = (event ->> 'user_id')::uuid
       and p.ativo;

    claims := coalesce(event -> 'claims', '{}'::jsonb);
    if papel_usuario is null then
        claims := jsonb_set(claims, '{papel}', 'null'::jsonb);
    else
        claims := jsonb_set(claims, '{papel}', to_jsonb(papel_usuario));
    end if;

    return jsonb_set(event, '{claims}', claims);
end;
$$;

-- Só o serviço de autenticação do Supabase executa o hook.
grant usage on schema public to supabase_auth_admin;
grant execute on function public.perfil_no_token(jsonb) to supabase_auth_admin;
revoke execute on function public.perfil_no_token(jsonb) from authenticated, anon, public;
grant select on table public.perfis to supabase_auth_admin;

-- ---------- RLS ligado em todas as tabelas ----------
alter table public.perfis                    enable row level security;
alter table public.ctb_empresas              enable row level security;
alter table public.ctb_centros               enable row level security;
alter table public.ctb_cargos                enable row level security;
alter table public.ctb_cargos_obra           enable row level security;
alter table public.ben_cargos_obra           enable row level security;
alter table public.depara_empresas           enable row level security;
alter table public.depara_obras              enable row level security;
alter table public.depara_cargos             enable row level security;
alter table public.colaborador_classificacao enable row level security;
alter table public.colaborador_destino       enable row level security;
alter table public.colaborador_avulso        enable row level security;
alter table public.beneficio_destino         enable row level security;
alter table public.beneficio_vinculo         enable row level security;
alter table public.historico                 enable row level security;
alter table public.configuracoes             enable row level security;
alter table public.lotes                     enable row level security;
alter table public.processos_uau             enable row level security;
alter table public.uau_cache                 enable row level security;

-- Além do RLS sem políticas, tira os acessos padrão que o Supabase dá à chave pública
-- (as tabelas têm CPF, nome e valores de pagamento: nada disso pode ser lido do navegador).
revoke all on table
    public.ctb_empresas, public.ctb_centros, public.ctb_cargos, public.ctb_cargos_obra, public.ben_cargos_obra,
    public.depara_empresas, public.depara_obras, public.depara_cargos,
    public.colaborador_classificacao, public.colaborador_destino, public.colaborador_avulso,
    public.beneficio_destino, public.beneficio_vinculo,
    public.historico, public.configuracoes, public.lotes, public.processos_uau, public.uau_cache
from anon, authenticated;

-- perfis: o usuário logado só lê a própria linha; ninguém altera pelo navegador (troca de papel é pelo servidor, admin).
revoke all on table public.perfis from anon, authenticated;
grant select on table public.perfis to authenticated;

drop policy if exists "usuario le o proprio perfil" on public.perfis;
create policy "usuario le o proprio perfil" on public.perfis
    for select to authenticated
    using ((select auth.uid()) = id);

drop policy if exists "hook de autenticacao le perfis" on public.perfis;
create policy "hook de autenticacao le perfis" on public.perfis
    for select to supabase_auth_admin
    using (true);

-- Tabelas criadas no futuro também nascem fechadas para a chave pública.
alter default privileges in schema public revoke all on tables from anon, authenticated;
