-- 0017 · contract-1.1: Phase 6 trading signals, backtests with costs and paper trading (roadmap-0.3 §2.3; DP 6.01;
-- OQ-76). Append only: new tables and enums; no existing column, enum value or table changes meaning.
-- Research system only: nothing here sends an order anywhere. Paper orders are simulated fills on official closes.
-- * signal_definitions: versioned rules (entry, direction, sizing, stop / take, holding period, invalidation), pinned
--   to the model versions they read; content is frozen at insert, only `status` moves, through the functions below.
-- * signals: every trigger, naming the locked forecasts it used. backtest_runs / backtest_trades: walk-forward
--   out-of-sample backtests with the cost model version. paper_orders / paper_fills / paper_positions: the paper
--   book. signal_performance: per definition x mode x ref (backtest run id, or 'paper') x session, rebuilt from the
--   trades (derived, like rollups); paper rows carry the paper-versus-backtest comparison in `deviation`.
-- * Approval is the model flow: a researcher submits, a different reviewer approves, every step is audited. Approval
--   only marks a definition usable for Phase 7 step 7a (reminders); it never trades.

alter type job_type add value if not exists 'signal_paper';

create type signal_status as enum ('draft', 'backtested', 'paper', 'pending_approval', 'approved', 'rejected', 'retired');
create type signal_action as enum ('enter', 'exit', 'no_entry');
create type trade_direction as enum ('long', 'short');
create type signal_state as enum ('open', 'filled', 'expired', 'cancelled');
create type order_side as enum ('buy', 'sell');
create type paper_order_status as enum ('open', 'filled', 'cancelled', 'rejected');
create type position_status as enum ('open', 'closed');
create type performance_mode as enum ('backtest', 'paper');
create type backtest_status as enum ('completed', 'failed');

create table signal_definitions (
  signal_definition_id text primary key check (signal_definition_id ~ '^sigdef_'),
  name text not null check (name ~ '^[a-z0-9_]+$'),
  version int not null check (version >= 1),
  rules jsonb not null check (rules ?& array['entry', 'direction', 'sizing', 'exit', 'invalidation']),
  input_targets target_id[] not null check (cardinality(input_targets) > 0),
  input_model_version_ids text[] not null,
  cost_model_version text not null,
  gate_config_version text not null,
  status signal_status not null default 'draft',
  created_by text not null,
  created_at timestamptz not null default now(),
  supersedes_definition_id text references signal_definitions,
  unique (name, version),
  check (not ('close_20d' = any(input_targets)))  -- roadmap §0A.5: the 20-session target never feeds signals
);

create table signals (
  signal_id text primary key check (signal_id ~ '^sig_'),
  signal_definition_id text not null references signal_definitions,
  security_id text not null references securities,
  session_date date not null,
  generated_at timestamptz not null,
  action signal_action not null,
  direction trade_direction,
  size_pct numeric check (size_pct >= 0 and size_pct <= 100),
  stop_rel_pp numeric,
  take_rel_pp numeric,
  max_hold_sessions int check (max_hold_sessions > 0),
  prediction_ids text[] not null default '{}',
  reasons jsonb not null,
  state signal_state not null,
  idempotency_key text not null unique,
  check (action <> 'enter' or (direction is not null and size_pct is not null and max_hold_sessions is not null and cardinality(prediction_ids) > 0))
);
create index signals_definition_idx on signals (signal_definition_id, session_date);

create table backtest_runs (
  backtest_run_id text primary key check (backtest_run_id ~ '^bt_'),
  signal_definition_id text not null references signal_definitions,
  cost_model_version text not null,
  data_range jsonb not null,
  folds jsonb not null,
  config_hash text not null,
  code_version text not null,
  status backtest_status not null,
  metrics jsonb not null,
  gate_config_version text not null,
  gate_result gate_result not null,
  failed_conditions text[] not null default '{}',
  created_at timestamptz not null default now(),
  idempotency_key text not null unique,
  check (gate_result <> 'pass' or cardinality(failed_conditions) = 0)
);

create table backtest_trades (
  backtest_run_id text not null references backtest_runs,
  seq int not null check (seq >= 0),
  security_id text not null references securities,
  direction trade_direction not null,
  entry_session date not null,
  exit_session date not null,
  weight numeric not null check (weight > 0),
  gross_ret_pp numeric not null,
  basket_ret_pp numeric,
  cost_pp numeric not null check (cost_pp >= 0),
  net_ret_pp numeric not null,
  exit_reason text not null,
  model_ref text not null,
  primary key (backtest_run_id, seq),
  check (exit_session >= entry_session)
);

create table paper_orders (
  paper_order_id text primary key check (paper_order_id ~ '^po_'),
  signal_id text not null references signals,
  security_id text not null references securities,
  side order_side not null,
  order_type text not null check (order_type in ('moc')),
  weight numeric not null check (weight > 0),
  session_date date not null,
  created_at timestamptz not null,
  status paper_order_status not null default 'open',
  reason text not null,
  idempotency_key text not null unique
);

create table paper_fills (
  paper_fill_id text primary key check (paper_fill_id ~ '^pf_'),
  paper_order_id text not null unique references paper_orders,
  fill_ts timestamptz not null,
  price numeric not null check (price > 0),
  weight numeric not null check (weight > 0),
  cost_bp numeric not null check (cost_bp >= 0),
  modeled_cost_bp numeric not null check (modeled_cost_bp >= 0),
  reference_quote_id text references reference_quotes
);

create table paper_positions (
  paper_position_id text primary key check (paper_position_id ~ '^pp_'),
  signal_definition_id text not null references signal_definitions,
  signal_id text not null unique references signals,
  security_id text not null references securities,
  direction trade_direction not null,
  weight numeric not null check (weight > 0),
  entry_session date not null,
  entry_price numeric not null check (entry_price > 0),
  hedged boolean not null,
  status position_status not null default 'open',
  exit_session date,
  exit_price numeric check (exit_price > 0),
  exit_reason text,
  net_ret_pp numeric,
  check ((status = 'closed') = (exit_session is not null and exit_reason is not null and net_ret_pp is not null))
);

create table signal_performance (
  signal_definition_id text not null references signal_definitions,
  mode performance_mode not null,
  session_date date not null,
  ref_id text not null,
  daily_net_return numeric not null,
  equity numeric not null,
  drawdown numeric not null check (drawdown <= 0),
  n_open int not null check (n_open >= 0),
  turnover numeric not null check (turnover >= 0),
  deviation jsonb,
  computed_at timestamptz not null,
  primary key (signal_definition_id, mode, ref_id, session_date)
);

-- ---------------------------------------------------------------- immutability
create trigger backtest_runs_guard before update or delete on backtest_runs
  for each row execute function append_only_guard();
create trigger backtest_trades_guard before update or delete on backtest_trades
  for each row execute function append_only_guard();
create trigger paper_fills_guard before update or delete on paper_fills
  for each row execute function append_only_guard();

-- a definition's content never changes; only its status, and only forward through the lifecycle functions
create function signal_definitions_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'IMMUTABLE: signal definition % cannot be deleted', old.signal_definition_id using errcode = 'P0001';
  end if;
  if (to_jsonb(new) - 'status') is distinct from (to_jsonb(old) - 'status') then
    raise exception 'IMMUTABLE: signal definition % is published; make a new version', old.signal_definition_id
      using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger signal_definitions_guard before update or delete on signal_definitions
  for each row execute function signal_definitions_guard();

-- a signal's content is frozen; only its state moves
create function signals_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' or (to_jsonb(new) - 'state') is distinct from (to_jsonb(old) - 'state') then
    raise exception 'IMMUTABLE: signal % is append-only', old.signal_id using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger signals_guard before update or delete on signals for each row execute function signals_guard();

-- orders: only status moves (open -> filled / cancelled / rejected, once)
create function paper_orders_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' or (to_jsonb(new) - 'status') is distinct from (to_jsonb(old) - 'status') or old.status <> 'open' then
    raise exception 'IMMUTABLE: paper order % can only leave open once', old.paper_order_id using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger paper_orders_guard before update or delete on paper_orders for each row execute function paper_orders_guard();

-- positions: opened once, closed once (the exit fields are set together)
create function paper_positions_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' or old.status = 'closed'
     or (to_jsonb(new) - array['status', 'exit_session', 'exit_price', 'exit_reason', 'net_ret_pp'])
        is distinct from (to_jsonb(old) - array['status', 'exit_session', 'exit_price', 'exit_reason', 'net_ret_pp']) then
    raise exception 'IMMUTABLE: paper position % can only be closed once', old.paper_position_id using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger paper_positions_guard before update or delete on paper_positions
  for each row execute function paper_positions_guard();

-- ---------------------------------------------------------------- lifecycle (researcher submits, a different reviewer approves)
create or replace function paper_session_count(p_definition text) returns int
language sql stable security definer set search_path = public as $$
  select count(*)::int from signal_performance where signal_definition_id = p_definition and mode = 'paper'
$$;

create or replace function signal_definition_submit(p_definition text, p_backtest_run_id text, p_note text default null)
returns text language plpgsql security definer set search_path = public as $$
declare
  d signal_definitions%rowtype;
  b backtest_runs%rowtype;
  need int;
  have int;
  m text;
  t target_id;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  select * into d from signal_definitions where signal_definition_id = p_definition for update;
  if d.signal_definition_id is null or d.status <> 'paper' then
    raise exception 'only a definition in paper trading can be submitted' using errcode = '22023';
  end if;
  select * into b from backtest_runs where backtest_run_id = p_backtest_run_id and signal_definition_id = p_definition;
  if b.backtest_run_id is null or b.gate_result <> 'pass' then
    raise exception 'backtest_not_passed: %', coalesce(array_to_string(b.failed_conditions, ', '), 'unknown run')
      using errcode = '22023';
  end if;
  need := (b.metrics -> 'gate' ->> 'paper_sessions_min')::int;
  have := paper_session_count(p_definition);
  if need is null or have < need then
    raise exception 'paper_sessions_lt_%: % paper sessions', coalesce(need, 0), have using errcode = '22023';
  end if;
  -- the latest paper-versus-backtest comparison must not show a significant deviation (roadmap §2.2 ④)
  if coalesce((select (deviation ->> 'ok')::boolean from signal_performance
                where signal_definition_id = p_definition and mode = 'paper' and deviation is not null
                order by session_date desc limit 1), false) is not true then
    raise exception 'paper_deviates_from_backtest (or not compared yet)' using errcode = '22023';
  end if;
  -- every model the rules read must still be the live one for its target (a model change restarts the clock)
  foreach m in array d.input_model_version_ids loop
    if not exists (select 1 from model_deployments where to_model_version_id = m and state = 'active') then
      raise exception 'input_model_not_live: %', m using errcode = '22023';
    end if;
  end loop;
  update signal_definitions set status = 'pending_approval' where signal_definition_id = p_definition;
  perform _audit('signal_submitted', 'signal_definition', p_definition,
                 jsonb_build_object('backtest_run_id', p_backtest_run_id, 'paper_sessions', have, 'note', p_note));
  return p_definition;
end $$;

create or replace function signal_definition_approve(p_definition text, p_note text) returns text
language plpgsql security definer set search_path = public as $$
declare
  st signal_status;
  sub text;
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_note), '') = '' then raise exception 'an approval note is required' using errcode = '22023'; end if;
  select status into st from signal_definitions where signal_definition_id = p_definition for update;
  if st is distinct from 'pending_approval' then
    raise exception 'definition is not waiting for approval' using errcode = '22023';
  end if;
  select actor into sub from audit_log where object_id = p_definition and action = 'signal_submitted' order by at desc limit 1;
  if sub = app_user_id() then
    raise exception 'the submitter cannot approve their own signal' using errcode = '42501';
  end if;
  update signal_definitions set status = 'approved' where signal_definition_id = p_definition;
  perform _audit('signal_approved', 'signal_definition', p_definition, jsonb_build_object('note', p_note));
  return p_definition;
end $$;

create or replace function signal_definition_set_status(p_definition text, p_status text, p_note text) returns text
language plpgsql security definer set search_path = public as $$
declare st signal_status;
begin
  if coalesce(btrim(p_note), '') = '' then raise exception 'a reason is required' using errcode = '22023'; end if;
  select status into st from signal_definitions where signal_definition_id = p_definition for update;
  if st is null then raise exception 'unknown definition' using errcode = '22023'; end if;
  if p_status = 'rejected' then
    if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
    if st not in ('backtested', 'paper', 'pending_approval') then
      raise exception 'cannot reject a % definition', st using errcode = '22023'; end if;
  elsif p_status = 'retired' then
    if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
    if st in ('rejected', 'retired') then raise exception 'already %', st using errcode = '22023'; end if;
  else
    raise exception 'use the pipeline for %', p_status using errcode = '22023';
  end if;
  update signal_definitions set status = p_status::signal_status where signal_definition_id = p_definition;
  perform _audit('signal_' || p_status, 'signal_definition', p_definition, jsonb_build_object('from', st, 'note', p_note));
  return p_definition;
end $$;

-- ---------------------------------------------------------------- reads (research back office: researcher+)
do $$
declare t text;
begin
  foreach t in array array['signal_definitions', 'signals', 'backtest_runs', 'backtest_trades', 'paper_orders',
                           'paper_fills', 'paper_positions', 'signal_performance'] loop
    execute format('grant select on %I to authenticated', t);
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (app_has_role(''researcher''))',
                   t || '_read_researcher', t);
  end loop;
  foreach t in array array['paper_session_count(text)', 'signal_definition_submit(text, text, text)',
                           'signal_definition_approve(text, text)', 'signal_definition_set_status(text, text, text)'] loop
    execute format('revoke all on function %s from public', t);
    execute format('grant execute on function %s to authenticated', t);
  end loop;
end $$;
