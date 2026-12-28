-- Existing accounts remain ordinary staff. Only the operator assigns HR.
ALTER TABLE staff_account ADD COLUMN IF NOT EXISTS is_hr boolean NOT NULL DEFAULT false;
ALTER TABLE staff_account ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0;
GRANT UPDATE(manager, revision) ON staff_account TO workflow_writer;
GRANT INSERT(employee_id, leave_year, allocated_days, used_days), UPDATE(allocated_days)
    ON leave_balance TO workflow_writer;

CREATE TABLE IF NOT EXISTS staff_notice (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recipient text NOT NULL REFERENCES staff_account,
    message text NOT NULL,
    created timestamptz NOT NULL DEFAULT clock_timestamp(),
    seen boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS inbox ON staff_notice(recipient, seen, id DESC);
GRANT SELECT, INSERT(recipient, message), UPDATE(seen) ON staff_notice TO workflow_writer;

CREATE TABLE IF NOT EXISTS staff_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor text NOT NULL REFERENCES staff_account,
    subject text NOT NULL REFERENCES staff_account,
    message text NOT NULL,
    created timestamptz NOT NULL DEFAULT clock_timestamp()
);
GRANT SELECT, INSERT(actor, subject, message) ON staff_audit TO workflow_writer;
