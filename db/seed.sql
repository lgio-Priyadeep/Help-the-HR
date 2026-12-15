INSERT INTO employee VALUES ('E102'), ('E103') ON CONFLICT DO NOTHING;

INSERT INTO leave_balance (employee_id, leave_year, allocated_days, used_days)
VALUES ('E102', extract(year FROM now() AT TIME ZONE 'UTC')::integer, 20, 8)
ON CONFLICT (employee_id, leave_year) DO UPDATE
SET allocated_days = excluded.allocated_days, used_days = excluded.used_days, updated_at = now()
WHERE (leave_balance.allocated_days, leave_balance.used_days)
   IS DISTINCT FROM (excluded.allocated_days, excluded.used_days);
