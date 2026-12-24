INSERT INTO employee VALUES ('E102'), ('E103') ON CONFLICT DO NOTHING;

INSERT INTO leave_balance (employee_id, leave_year, allocated_days, used_days)
VALUES ('E102', extract(year FROM now() AT TIME ZONE 'UTC')::integer, 20, 8)
ON CONFLICT (employee_id, leave_year) DO NOTHING;
