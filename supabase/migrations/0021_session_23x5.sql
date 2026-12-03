-- 0021 · contract-1.5: 23/5 trading sessions (D-49..D-51; docs/SESSION_23x5_DESIGN_CN.md; OQ-90).
-- Routine append-only increment (user authorisation of 2026-11-28; the user asked on 2026-12-03 to fold 23/5 into the
-- system and left the shape to Claude). Append only: enum values added, new columns with defaults and a backfill;
-- no existing column, enum value, target or constraint changes meaning. regular_60m, regular_60m_move,
-- regular_to_close and next_regular_session keep their windows; next_regular_session now locks its trade date.

-- ---------------------------------------------------------------------------------------------------------------
-- Enums (values only appended)
-- ---------------------------------------------------------------------------------------------------------------
alter type session_type add value if not exists 'overnight';
alter type session_type add value if not exists 'transition';
alter type session_type add value if not exists 'break';

alter type quote_quality_flag add value if not exists 'thin_liquidity';
alter type quote_quality_flag add value if not exists 'outside_overnight_band';
alter type quote_quality_flag add value if not exists 'session_transition';
alter type quote_quality_flag add value if not exists 'ats_only';
alter type quote_quality_flag add value if not exists 'no_sip_dissemination';

alter type abstain_reason add value if not exists 'thin_liquidity';
alter type abstain_reason add value if not exists 'session_boundary';
alter type abstain_reason add value if not exists 'session_model_missing';
alter type abstain_reason add value if not exists 'regime_not_active';

alter type invalid_reason add value if not exists 'thin_liquidity';
alter type invalid_reason add value if not exists 'session_transition';
alter type invalid_reason add value if not exists 'overnight_halt';
alter type invalid_reason add value if not exists 'no_sip_dissemination';

-- sip_nms: consolidated tape (main basis for training and settlement); ats_overnight: ATS-only overnight data
-- (Blue Ocean etc.; pre-training experiments only); combined: both.
create type venue_scope as enum ('sip_nms', 'ats_overnight', 'combined');

-- ---------------------------------------------------------------------------------------------------------------
-- Trade date (21:00 ET cutover) from the stored XNYS calendar. sr.calendar.segments is the reference
-- implementation; this SQL twin only fills rows a writer left without a trade date and backfills old rows.
-- Null when the calendar rows needed are not stored yet.
-- ---------------------------------------------------------------------------------------------------------------
create function sr_trade_date(ts timestamptz) returns date
language sql stable as $$
  select case
    when (ts at time zone 'America/New_York')::time < time '21:00'
     and exists (select 1 from trading_sessions s
                  where s.exchange = 'XNYS' and s.status <> 'closed'
                    and s.session_date = (ts at time zone 'America/New_York')::date)
      then (ts at time zone 'America/New_York')::date
    else (select min(s.session_date) from trading_sessions s
           where s.exchange = 'XNYS' and s.status <> 'closed'
             and s.session_date > (ts at time zone 'America/New_York')::date)
  end
$$;

-- first trade date whose regular segment has not started at `ts` (next_regular_session's target, D-51)
create function sr_next_regular_trade_date(ts timestamptz) returns date
language sql stable as $$
  select min(s.session_date) from trading_sessions s
   where s.exchange = 'XNYS' and s.status <> 'closed' and s.open_at > ts
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- reference_quotes: trade_date, venue_scope, is_form_t (session_type keeps being the session tag; its enum grew)
-- ---------------------------------------------------------------------------------------------------------------
alter table reference_quotes add column trade_date date;
alter table reference_quotes add column venue_scope venue_scope not null default 'sip_nms';
alter table reference_quotes add column is_form_t boolean not null default false;

-- one-time backfill of the new columns only (the append-only guard is lifted for this statement alone)
alter table reference_quotes disable trigger reference_quotes_append_only;
update reference_quotes set trade_date = sr_trade_date(quote_ts) where trade_date is null;
alter table reference_quotes enable trigger reference_quotes_append_only;

create function reference_quotes_fill_trade_date() returns trigger
language plpgsql as $$
begin
  if new.trade_date is null then
    new.trade_date := sr_trade_date(new.quote_ts);
  end if;
  return new;
end $$;
create trigger reference_quotes_fill_trade_date before insert on reference_quotes
  for each row execute function reference_quotes_fill_trade_date();

-- ---------------------------------------------------------------------------------------------------------------
-- predictions.target_trade_date: locked at publication for next_regular_session (null for other targets)
-- ---------------------------------------------------------------------------------------------------------------
alter table predictions add column target_trade_date date;

update predictions p
   set target_trade_date = sr_next_regular_trade_date(coalesce(p.published_at, p.scheduled_for))
  from prediction_targets t
 where t.target_row_id = p.target_row_id and t.target_id = 'next_regular_session'
   and p.target_trade_date is null and coalesce(p.published_at, p.scheduled_for) is not null;

create function predictions_target_trade_date() returns trigger
language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    if new.target_trade_date is null and coalesce(new.published_at, new.scheduled_for) is not null
       and exists (select 1 from prediction_targets t
                    where t.target_row_id = new.target_row_id and t.target_id = 'next_regular_session') then
      new.target_trade_date := sr_next_regular_trade_date(coalesce(new.published_at, new.scheduled_for));
    end if;
    return new;
  end if;
  -- frozen once the prediction leaves pending_evaluation (same rule as the other forecast fields)
  if old.status <> 'pending_evaluation' and new.target_trade_date is distinct from old.target_trade_date then
    raise exception 'IMMUTABLE: prediction % target_trade_date is locked', old.prediction_id using errcode = 'P0001';
  end if;
  -- set at the moment of publication when the writer did not
  if new.target_trade_date is null and new.status <> 'pending_evaluation' and new.published_at is not null
     and exists (select 1 from prediction_targets t
                  where t.target_row_id = new.target_row_id and t.target_id = 'next_regular_session') then
    new.target_trade_date := sr_next_regular_trade_date(new.published_at);
  end if;
  return new;
end $$;
create trigger predictions_target_trade_date before insert or update on predictions
  for each row execute function predictions_target_trade_date();
