-- =====================================================================================================
-- Login com a conta Microsoft feito pelo servidor do sistema (sem o login do Supabase).
--
--   • "perfis" deixa de depender de auth.users: cada pessoa é cadastrada pelo admin (Parâmetros › Usuários)
--     só com o e-mail, e entra com a conta Microsoft da Unità desse e-mail.
--   • entra_oid: identificador da pessoa na Microsoft, gravado no primeiro login (vale mesmo se o e-mail mudar).
--   • Os perfis que já existem continuam com o mesmo id, papel e auditoria.
--
-- Rodar depois de 20261110000002_perfis_permissoes.sql. Pode rodar mais de uma vez.
-- =====================================================================================================

-- Solta o vínculo com auth.users (o id passa a ser gerado aqui).
do $$
declare
    restricao record;
begin
    for restricao in
        select c.conname
          from pg_constraint c
         where c.conrelid = 'public.perfis'::regclass
           and c.contype = 'f'
           and c.confrelid = 'auth.users'::regclass
    loop
        execute format('alter table public.perfis drop constraint %I', restricao.conname);
    end loop;
end;
$$;

alter table public.perfis alter column id set default gen_random_uuid();

alter table public.perfis add column if not exists entra_oid       text;
alter table public.perfis add column if not exists ultimo_login_em timestamptz;

create unique index if not exists perfis_entra_oid_unico on public.perfis (entra_oid) where entra_oid is not null;
create unique index if not exists perfis_email_unico     on public.perfis (lower(email)) where email <> '';

-- Usuários novos do Supabase Auth não criam mais perfil sozinhos (o cadastro é pela tela do sistema).
drop trigger if exists ao_criar_usuario on auth.users;
