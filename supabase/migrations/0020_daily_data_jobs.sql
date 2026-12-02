-- 0020 · contract-1.4: daily shadow line on free data (OQ-88; routine append-only increment, user authorisation of
-- 2026-11-28 for routine contract changes; the user chose "research tool with shadow forecasts" on 2026-12-01).
-- Append only: three job types for the daily data refresh that feeds the 16:30 horizon forecasts. No table or column
-- changes; existing enum values keep their meaning. The data source row src_alpaca is seed data (config/data_sources.yaml).
alter type job_type add value if not exists 'fundamentals_sync';
alter type job_type add value if not exists 'bars_daily';
alter type job_type add value if not exists 'filings_sync';
