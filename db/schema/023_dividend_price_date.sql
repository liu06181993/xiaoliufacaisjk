-- schema 23：股息率计算记录「实际使用的行情日期」
-- 背景（v9.13 源码复核第 4 项）：compute(as_of) 以前取的是最新价（不限 date<=as_of），
-- 重算历史日期时会引用未来行情。修复后查询限定 date <= as_of，并把实际取到的行情日期落在 price_date；
-- 若 as_of 当日没有行情（非交易日），使用截至该日最近一条有效行情，price_date 与 note 里如实标出滞后天数。
ALTER TABLE dividend_ttm ADD COLUMN price_date TEXT;
