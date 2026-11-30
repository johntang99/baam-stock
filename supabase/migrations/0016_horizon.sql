-- 0016 · contract-1.0: Phase 5 mid-horizon forecasts (roadmap-0.3 §1.5; DP 5.01; OQ-75). Append only: new target_id
-- values, three new tables and (in the seed) three prediction_targets rows and schedule sched-0.2. No existing
-- column, enum value or table changes meaning; sched-0.1 stays as it is.
-- * daily_bars: one row per security x session x bar_version. `close` is the raw (unadjusted) official close;
--   `split_ratio` / `dividend_cash` are that session's ex-date factors from the vendor, so adjusted series are
--   derived at read time from what was available by as_of. A correction is a new bar_version (never an update).
-- * fundamental_snapshots: point-in-time filings facts (SEC XBRL companyfacts); available from the filing, never from
--   the fiscal period end. A restatement is a new row naming the one it restates.
-- * valuation_snapshots: point-in-time valuation values (D-16 source not chosen; nothing writes it until then).

alter type target_id add value if not exists 'close_1d';
alter type target_id add value if not exists 'close_5d';
alter type target_id add value if not exists 'close_20d';
alter type job_type add value if not exists 'horizon_publish';
alter type job_type add value if not exists 'horizon_settle';

create table daily_bars (
  security_id text not null references securities,
  session_date date not null,
  bar_version int not null check (bar_version >= 1),
  open numeric(20, 6),
  high numeric(20, 6),
  low numeric(20, 6),
  close numeric(20, 6) not null check (close > 0),
  official_close_ts timestamptz not null,
  volume bigint check (volume >= 0),
  split_ratio numeric not null default 1 check (split_ratio > 0),
  dividend_cash numeric not null default 0 check (dividend_cash >= 0),
  source_id text not null references data_sources,
  received_at timestamptz not null,
  available_at timestamptz not null,
  primary key (security_id, session_date, bar_version),
  check (available_at >= received_at),
  check (received_at >= official_close_ts)
);
create index daily_bars_available_idx on daily_bars (security_id, available_at);

create table fundamental_snapshots (
  fundamental_id text primary key check (fundamental_id ~ '^fun_'),
  security_id text not null references securities,
  metric text not null check (metric ~ '^[a-z0-9_]+$'),
  fiscal_period text not null,
  period_end date not null,
  value numeric not null,
  unit text not null,
  form text,
  accession text,
  source_id text not null references data_sources,
  filed_at timestamptz not null,
  available_at timestamptz not null,
  restates_fundamental_id text references fundamental_snapshots,
  unique (security_id, metric, fiscal_period, accession),
  check (available_at >= filed_at),
  check (period_end <= (filed_at at time zone 'America/New_York')::date)
);
create index fundamental_snapshots_pit_idx on fundamental_snapshots (security_id, metric, available_at);

create table valuation_snapshots (
  valuation_id text primary key check (valuation_id ~ '^val_'),
  security_id text not null references securities,
  metric text not null check (metric ~ '^[a-z0-9_]+$'),
  value numeric not null,
  as_of_date date not null,
  source_id text not null references data_sources,
  received_at timestamptz not null,
  available_at timestamptz not null,
  unique (security_id, metric, as_of_date, source_id),
  check (available_at >= received_at)
);

create trigger daily_bars_guard before update or delete on daily_bars
  for each row execute function append_only_guard();
create trigger fundamental_snapshots_guard before update or delete on fundamental_snapshots
  for each row execute function append_only_guard();
create trigger valuation_snapshots_guard before update or delete on valuation_snapshots
  for each row execute function append_only_guard();

-- reads: daily bars and SEC fundamentals are reference data (viewer+); valuation waits for a licence (researcher+)
grant select on daily_bars, fundamental_snapshots, valuation_snapshots to authenticated;
alter table daily_bars enable row level security;
alter table fundamental_snapshots enable row level security;
alter table valuation_snapshots enable row level security;
create policy daily_bars_read_viewer on daily_bars for select to authenticated using (app_has_role('viewer'));
create policy fundamental_snapshots_read_viewer on fundamental_snapshots for select to authenticated
  using (app_has_role('viewer'));
create policy valuation_snapshots_read_researcher on valuation_snapshots for select to authenticated
  using (app_has_role('researcher'));
