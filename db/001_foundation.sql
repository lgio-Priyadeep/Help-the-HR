CREATE TABLE IF NOT EXISTS policy_document (
    slug text NOT NULL,
    version text NOT NULL,
    title text NOT NULL,
    domain text NOT NULL CHECK (domain IN ('HR', 'IT')),
    source_path text NOT NULL,
    PRIMARY KEY (slug, version)
);

CREATE TABLE IF NOT EXISTS policy_chunk (
    chunk_id text PRIMARY KEY,
    slug text NOT NULL,
    version text NOT NULL,
    section_anchor text NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    body text NOT NULL,
    FOREIGN KEY (slug, version) REFERENCES policy_document,
    UNIQUE (slug, version, section_anchor, ordinal)
);

CREATE TABLE IF NOT EXISTS embedding_profile (
    profile_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider text NOT NULL,
    model text NOT NULL,
    dimensions integer NOT NULL CHECK (dimensions = 768),
    UNIQUE (provider, model, dimensions)
);

CREATE TABLE IF NOT EXISTS policy_embedding (
    chunk_id text REFERENCES policy_chunk,
    profile_id bigint REFERENCES embedding_profile,
    embedding vector(768) NOT NULL,
    PRIMARY KEY (chunk_id, profile_id)
);

CREATE TABLE IF NOT EXISTS employee (
    employee_id text PRIMARY KEY CHECK (employee_id ~ '^E[0-9]{3}$')
);

CREATE TABLE IF NOT EXISTS leave_balance (
    employee_id text REFERENCES employee,
    leave_year integer NOT NULL,
    allocated_days numeric NOT NULL CHECK (allocated_days >= 0 AND allocated_days < 'Infinity'),
    used_days numeric NOT NULL CHECK (used_days BETWEEN 0 AND allocated_days),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (employee_id, leave_year)
);

GRANT SELECT ON policy_document, policy_chunk, embedding_profile, policy_embedding TO policy_reader;
GRANT SELECT ON leave_balance TO leave_reader;
