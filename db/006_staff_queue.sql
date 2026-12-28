CREATE OR REPLACE VIEW staff_queue AS
    SELECT reference, actor, topic, progress, coalesce(updated, changed) AS modified
    FROM mock_ticket JOIN ticket_intent USING(operation)
    JOIN staff_account ON employee_id = actor
    WHERE state = 'success';
GRANT SELECT ON staff_queue TO workflow_writer;
GRANT SELECT(reference, progress), UPDATE(progress, updated) ON mock_ticket TO workflow_writer;
