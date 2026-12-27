CREATE TABLE IF NOT EXISTS staff_account (
    employee_id text PRIMARY KEY REFERENCES employee CHECK (employee_id NOT IN ('E102','E103')),
    key_digest text UNIQUE NOT NULL,
    manager text REFERENCES staff_account CHECK (manager <> employee_id)
);
CREATE TABLE IF NOT EXISTS leave_request (
    id uuid PRIMARY KEY,
    employee_id text NOT NULL REFERENCES staff_account,
    manager text NOT NULL REFERENCES staff_account CHECK (manager <> employee_id),
    starts date NOT NULL,
    ends date NOT NULL CHECK (ends >= starts AND extract(year FROM starts) = extract(year FROM ends)),
    days integer NOT NULL CHECK (days > 0),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','declined','withdrawn')),
    created timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided timestamptz,
    CHECK ((state='pending') = (decided IS NULL))
);
CREATE INDEX IF NOT EXISTS staff_requests ON leave_request(employee_id, created DESC);
CREATE INDEX IF NOT EXISTS manager_requests ON leave_request(manager, created DESC);
GRANT SELECT ON staff_account, leave_request, leave_balance TO workflow_writer;
GRANT INSERT, UPDATE(state, decided) ON leave_request TO workflow_writer;
GRANT UPDATE(used_days, updated_at) ON leave_balance TO workflow_writer;
