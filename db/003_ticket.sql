CREATE TABLE IF NOT EXISTS ticket_intent (
    offer text PRIMARY KEY,
    operation uuid UNIQUE NOT NULL,
    owner_session text NOT NULL,
    actor text NOT NULL,
    topic text NOT NULL,
    destination text NOT NULL,
    title text UNIQUE NOT NULL,
    receipt text UNIQUE NOT NULL,
    expires timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','cancelled','expired','sending','unknown','rejected','success')),
    generation bigint NOT NULL,
    changed timestamptz NOT NULL DEFAULT clock_timestamp(),
    dispatch_started boolean NOT NULL DEFAULT false,
    item text,
    link text
);
CREATE UNIQUE INDEX IF NOT EXISTS ticket_active
    ON ticket_intent(actor,topic,destination) WHERE state IN ('pending','sending','unknown');
CREATE INDEX IF NOT EXISTS ticket_history ON ticket_intent(actor,topic,destination,generation DESC);
CREATE TABLE IF NOT EXISTS mock_ticket (
    operation uuid PRIMARY KEY REFERENCES ticket_intent(operation),
    reference text UNIQUE NOT NULL,
    title text NOT NULL
);
REVOKE ALL ON ticket_intent, mock_ticket FROM PUBLIC, policy_reader, leave_reader;
GRANT SELECT, INSERT, UPDATE(state,changed,dispatch_started,item,link) ON ticket_intent TO ticket_writer;
GRANT SELECT, INSERT ON mock_ticket TO ticket_writer;

-- A tenant may change its hostname without changing its board or account.
-- Keep the exact reviewed destination, including the hostname, for confirmation.
ALTER TABLE ticket_intent ADD COLUMN IF NOT EXISTS destination_key text
    GENERATED ALWAYS AS (CASE WHEN destination LIKE '%.monday.com/boards/%'
        THEN split_part(destination, '/', 3) ELSE destination END) STORED;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM ticket_intent WHERE state IN ('pending','sending','unknown')
        GROUP BY actor,topic,destination_key HAVING count(*) > 1
    ) THEN
        CREATE UNIQUE INDEX IF NOT EXISTS ticket_active_destination
            ON ticket_intent(actor,topic,destination_key) WHERE state IN ('pending','sending','unknown');
    ELSE
        -- Never discard previously unresolved work to make a migration succeed.
        RAISE WARNING 'Review overlapping active ticket destinations and rerun migration';
    END IF;
END $$;

-- Delivery success and the work of resolving a local issue are separate.
ALTER TABLE mock_ticket ADD COLUMN IF NOT EXISTS progress text NOT NULL DEFAULT 'open'
    CHECK (progress IN ('open','working','resolved'));
ALTER TABLE mock_ticket ADD COLUMN IF NOT EXISTS updated timestamptz;
