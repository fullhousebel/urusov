begin;

create table public.reporting_shops (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 1 and 120)
);

create table public.reporting_admins (
  user_id uuid primary key references auth.users(id) on delete cascade
);

create table public.reporting_members (
  shop_id uuid not null references public.reporting_shops(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  primary key (shop_id, user_id)
);

create table public.monthly_market_reports (
  shop_id uuid not null references public.reporting_shops(id) on delete restrict,
  marketplace text not null check (marketplace in ('ozon', 'wb')),
  month date not null check (extract(day from month) = 1),
  sold integer not null check (sold between 0 and 100000000),
  returned integer not null check (returned between 0 and 100000000),
  sales_kopecks bigint not null check (sales_kopecks between 0 and 9999999999999),
  returns_kopecks bigint not null check (returns_kopecks between 0 and 9999999999999),
  note text not null default '' check (char_length(note) <= 500),
  revision integer not null default 1,
  updated_at timestamptz not null default now(),
  primary key (shop_id, marketplace, month)
);

create function public.can_access_reporting_shop(target uuid)
returns boolean language sql stable security definer set search_path = ''
as $$
  select exists (select 1 from public.reporting_admins where user_id = auth.uid())
    or exists (select 1 from public.reporting_members where shop_id = target and user_id = auth.uid())
$$;
revoke all on function public.can_access_reporting_shop(uuid) from public;
grant execute on function public.can_access_reporting_shop(uuid) to authenticated;

create function public.bump_reporting_revision() returns trigger
language plpgsql set search_path = ''
as $$
begin
  new.revision = old.revision + 1;
  new.updated_at = now();
  return new;
end;
$$;

create trigger reporting_revision before update on public.monthly_market_reports
for each row execute function public.bump_reporting_revision();

alter table public.reporting_shops enable row level security;
alter table public.reporting_members enable row level security;
alter table public.reporting_admins enable row level security;
alter table public.monthly_market_reports enable row level security;

revoke all on public.reporting_shops, public.reporting_members, public.reporting_admins,
  public.monthly_market_reports from public, anon, authenticated;
grant select on public.reporting_shops to authenticated;
grant select on public.monthly_market_reports to authenticated;
grant insert (shop_id, marketplace, month, sold, returned, sales_kopecks, returns_kopecks, note)
  on public.monthly_market_reports to authenticated;
grant update (sold, returned, sales_kopecks, returns_kopecks, note)
  on public.monthly_market_reports to authenticated;

create policy reporting_read_shops on public.reporting_shops for select to authenticated
  using (public.can_access_reporting_shop(id));
create policy reporting_read on public.monthly_market_reports for select to authenticated
  using (public.can_access_reporting_shop(shop_id));
create policy reporting_insert on public.monthly_market_reports for insert to authenticated
  with check (public.can_access_reporting_shop(shop_id));
create policy reporting_update on public.monthly_market_reports for update to authenticated
  using (public.can_access_reporting_shop(shop_id))
  with check (public.can_access_reporting_shop(shop_id));

commit;
