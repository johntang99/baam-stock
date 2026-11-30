-- 0018 · contract-1.2: Phase 7 trader service, schema `trading` (roadmap-0.3 §3; CLAUDE.md 交易执行; DP 7.01; OQ-77).
-- Append only: a new schema; nothing in `public` changes meaning.
-- * Separate from the research system: the service connects as role `trader_service`, which can READ the research
--   signals it needs and nothing else in `public`, and owns `trading`. Research roles (authenticated) cannot see
--   `trading` at all.
-- * Real orders are OFF. There is no automatic switch-on anywhere: a mode (7a reminders -> 7b person confirms each
--   order -> 7c small automatic orders) and real orders are switched on only by a `mode_changes` row that names two
--   different people (researcher + reviewer) and their written sign-off. Real orders also need a `real` broker
--   account, and no real broker is implemented in this repository (only the paper one).
-- * Risk limits are versioned and signed the same way; a kill switch event (manual or automatic) stops new orders
--   until a person resumes. Every step is written to `audit_events`, an append-only hash chain.

create schema if not exists trading;

do $$
begin
  if not exists (select from pg_roles where rolname = 'trader_service') then create role trader_service nologin; end if;
end $$;

create type trading.broker_kind as enum ('paper', 'real');
create type trading.trading_mode as enum ('off', 'alerts_7a', 'confirm_7b', 'auto_7c');
create type trading.order_side as enum ('buy', 'sell');
create type trading.order_status as enum ('pending_confirmation', 'rejected_by_person', 'risk_rejected', 'submitted',
                                          'filled', 'cancelled', 'broker_rejected', 'expired');
create type trading.kill_action as enum ('trigger', 'resume');
create type trading.kill_source as enum ('manual', 'daily_loss', 'consecutive_rejects', 'broker_disconnect',
                                         'reconciliation_mismatch', 'drill');
create type trading.recon_status as enum ('match', 'mismatch');
create type trading.approval_decision as enum ('confirm', 'reject');

create table trading.broker_accounts (
  account_id text primary key check (account_id ~ '^acct_'),
  broker text not null,
  kind trading.broker_kind not null,
  label text not null,
  base_currency text not null default 'USD',
  credentials_ref text,
  created_by text not null,
  created_at timestamptz not null default now(),
  check (kind = 'paper' or credentials_ref is not null),
  check (credentials_ref is null or credentials_ref !~ '[A-Za-z0-9]{32,}')
);

create table trading.risk_limits (
  risk_limits_id text primary key check (risk_limits_id ~ '^rl_'),
  account_id text not null references trading.broker_accounts,
  version int not null check (version >= 1),
  limits jsonb not null check (limits ?& array['max_order_notional', 'max_position_notional', 'max_gross_exposure', 'max_daily_loss', 'max_orders_per_day', 'max_consecutive_rejects', 'whitelist']),
  signed_by_researcher text not null,
  signed_by_reviewer text not null,
  signoff_ref text not null check (btrim(signoff_ref) <> ''),
  note text not null,
  effective_at timestamptz not null default now(),
  unique (account_id, version),
  check (signed_by_researcher <> signed_by_reviewer)
);

create table trading.mode_changes (
  mode_change_id text primary key check (mode_change_id ~ '^mc_'),
  seq bigint not null generated always as identity,
  account_id text not null references trading.broker_accounts,
  mode trading.trading_mode not null,
  real_orders boolean not null default false,
  requested_by text not null,
  approved_by text not null,
  signoff_ref text not null check (btrim(signoff_ref) <> ''),
  note text not null,
  at timestamptz not null default now(),
  check (requested_by <> approved_by),
  check (not real_orders or mode in ('confirm_7b', 'auto_7c'))
);

create table trading.reminders (
  reminder_id text primary key check (reminder_id ~ '^rem_'),
  account_id text not null references trading.broker_accounts,
  signal_id text not null,
  security_id text not null,
  payload jsonb not null,
  created_at timestamptz not null,
  unique (account_id, signal_id)
);

create table trading.orders (
  order_id text primary key check (order_id ~ '^ord_'),
  account_id text not null references trading.broker_accounts,
  signal_id text not null,
  security_id text not null,
  symbol text not null,
  side trading.order_side not null,
  qty numeric not null check (qty > 0),
  order_type text not null check (order_type in ('moc')),
  notional_est numeric not null check (notional_est >= 0),
  session_date date not null,
  mode trading.trading_mode not null,
  real_order boolean not null,
  status trading.order_status not null,
  risk_check jsonb not null,
  broker_order_id text,
  client_order_id text not null unique,
  reason text not null,
  created_at timestamptz not null,
  updated_at timestamptz not null
);

create table trading.trade_approvals (
  approval_id text primary key check (approval_id ~ '^tap_'),
  order_id text not null unique references trading.orders,
  decision trading.approval_decision not null,
  decided_by text not null check (decided_by !~ '^system'),
  note text,
  at timestamptz not null default now()
);

create table trading.fills (
  fill_id text primary key check (fill_id ~ '^tfl_'),
  order_id text not null references trading.orders,
  broker_fill_id text not null,
  qty numeric not null check (qty > 0),
  price numeric not null check (price > 0),
  fee numeric not null default 0 check (fee >= 0),
  filled_at timestamptz not null,
  received_at timestamptz not null,
  unique (order_id, broker_fill_id)
);

create table trading.positions (
  position_snapshot_id text primary key check (position_snapshot_id ~ '^tps_'),
  account_id text not null references trading.broker_accounts,
  security_id text not null,
  qty numeric not null,
  avg_price numeric,
  source text not null check (source in ('internal', 'broker')),
  as_of timestamptz not null
);
create index trading_positions_latest_idx on trading.positions (account_id, security_id, source, as_of desc);

create table trading.kill_switch_events (
  event_id text primary key check (event_id ~ '^ks_'),
  seq bigint not null generated always as identity,
  account_id text not null references trading.broker_accounts,
  action trading.kill_action not null,
  source trading.kill_source not null,
  reason text not null check (btrim(reason) <> ''),
  actor text not null,
  flatten boolean not null default false,
  detail jsonb not null default '{}'::jsonb,
  at timestamptz not null default now(),
  check (action = 'trigger' or (source = 'manual' and actor !~ '^system'))
);

create table trading.reconciliations (
  recon_id text primary key check (recon_id ~ '^rc_'),
  account_id text not null references trading.broker_accounts,
  session_date date not null,
  status trading.recon_status not null,
  diffs jsonb not null,
  at timestamptz not null default now()
);

create table trading.audit_events (
  audit_id text primary key check (audit_id ~ '^tae_'),
  seq bigint not null generated always as identity,
  account_id text,
  actor text not null,
  action text not null check (action ~ '^[a-z0-9_]+$'),
  object_type text not null,
  object_id text not null,
  detail jsonb not null default '{}'::jsonb,
  at timestamptz not null default now(),
  prev_hash text not null,
  hash text not null unique
);

-- ---------------------------------------------------------------- immutability
create function trading.append_only() returns trigger language plpgsql as $$
begin
  raise exception 'IMMUTABLE: trading.% rows are append-only', tg_table_name using errcode = 'P0001';
end $$;
do $$
declare t text;
begin
  foreach t in array array['broker_accounts', 'risk_limits', 'mode_changes', 'reminders', 'trade_approvals', 'fills',
                           'positions', 'kill_switch_events', 'reconciliations', 'audit_events'] loop
    execute format('create trigger %I before update or delete on trading.%I for each row execute function trading.append_only()',
                   t || '_guard', t);
  end loop;
end $$;

-- orders: only status / broker_order_id / updated_at move, never backwards out of a final status
create function trading.orders_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then raise exception 'IMMUTABLE: orders cannot be deleted' using errcode = 'P0001'; end if;
  if (to_jsonb(new) - array['status', 'broker_order_id', 'updated_at']) is distinct from
     (to_jsonb(old) - array['status', 'broker_order_id', 'updated_at']) then
    raise exception 'IMMUTABLE: order % content is frozen', old.order_id using errcode = 'P0001';
  end if;
  if old.status in ('rejected_by_person', 'risk_rejected', 'filled', 'cancelled', 'broker_rejected', 'expired')
     and new.status is distinct from old.status then
    raise exception 'IMMUTABLE: order % is final (%)', old.order_id, old.status using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger orders_guard before update or delete on trading.orders for each row execute function trading.orders_guard();

-- audit chain: each row's hash covers the previous hash and its own content (tampering breaks the chain)
create function trading.audit_chain() returns trigger language plpgsql as $$
declare prev text;
begin
  perform pg_advisory_xact_lock(hashtext('trading.audit_events'));
  select hash into prev from trading.audit_events order by seq desc limit 1;
  new.prev_hash := coalesce(prev, 'genesis');
  new.hash := encode(sha256(convert_to(new.prev_hash || '|' || new.audit_id || '|' || coalesce(new.account_id, '') || '|'
                            || new.actor || '|' || new.action || '|' || new.object_type || '|' || new.object_id || '|'
                            || new.detail::text || '|' || to_char(new.at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'),
                            'UTF8')), 'hex');
  return new;
end $$;
create trigger audit_events_chain before insert on trading.audit_events for each row execute function trading.audit_chain();

-- ---------------------------------------------------------------- access
revoke all on schema trading from public;
grant usage on schema trading to trader_service;
grant select, insert on all tables in schema trading to trader_service;
grant update (status, broker_order_id, updated_at) on trading.orders to trader_service;
-- the trader reads what the research system publishes, and writes nothing there
grant usage on schema public to trader_service;
grant select on public.signals, public.signal_definitions, public.securities, public.security_identifiers,
  public.daily_bars, public.reference_quotes, public.security_state_snapshots, public.model_deployments,
  public.alerts, public.trading_sessions to trader_service;
do $$
declare t text;
begin
  foreach t in array array['signals', 'signal_definitions', 'securities', 'security_identifiers', 'daily_bars',
                           'reference_quotes', 'security_state_snapshots', 'model_deployments', 'alerts', 'trading_sessions'] loop
    execute format('create policy %I on public.%I for select to trader_service using (true)', t || '_read_trader', t);
  end loop;
end $$;
