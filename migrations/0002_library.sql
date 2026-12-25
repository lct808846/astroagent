-- Apply explicitly as the application schema owner, after a verified backup.
BEGIN;
CREATE SCHEMA IF NOT EXISTS research_library;
CREATE TABLE IF NOT EXISTS research_library.works (
    id uuid PRIMARY KEY, title text NOT NULL
);
CREATE TABLE IF NOT EXISTS research_library.editions (
    id uuid PRIMARY KEY, work_id uuid NOT NULL REFERENCES research_library.works,
    book jsonb NOT NULL, revision integer NOT NULL DEFAULT 1,
    published_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS edition_subjects ON research_library.editions USING gin ((book->'subjects'));
CREATE INDEX IF NOT EXISTS edition_kind ON research_library.editions ((book->>'kind'));
CREATE INDEX IF NOT EXISTS edition_title ON research_library.editions (lower(book->>'title'));
CREATE INDEX IF NOT EXISTS edition_identifier ON research_library.editions (lower(book->>'identifier'));
CREATE TABLE IF NOT EXISTS research_library.submissions (
    id uuid PRIMARY KEY, owner_id text REFERENCES public.auth_users(id) ON DELETE SET NULL,
    revision integer NOT NULL DEFAULT 1, book jsonb NOT NULL, rights text NOT NULL,
    status text NOT NULL CHECK (status IN ('pending','returned','withdrawn','published','removed')),
    reason text NOT NULL DEFAULT '', submitted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS submission_queue ON research_library.submissions (status, submitted_at DESC);
CREATE INDEX IF NOT EXISTS submission_owner ON research_library.submissions (owner_id, submitted_at DESC);
CREATE TABLE IF NOT EXISTS research_library.files (
    id uuid PRIMARY KEY REFERENCES research_library.submissions,
    edition_id uuid REFERENCES research_library.editions,
    format text NOT NULL CHECK (format IN ('pdf','epub')), identifier text NOT NULL,
    sha256 text NOT NULL, content bytea NOT NULL, analysis jsonb NOT NULL,
    size integer GENERATED ALWAYS AS (octet_length(content)) STORED,
    published boolean NOT NULL DEFAULT false, CHECK (NOT published OR edition_id IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS published_format ON research_library.files (edition_id, format) WHERE published;
CREATE UNIQUE INDEX IF NOT EXISTS published_hash ON research_library.files (sha256) WHERE published;
CREATE TABLE IF NOT EXISTS research_library.events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id text REFERENCES public.auth_users(id) ON DELETE SET NULL,
    target uuid NOT NULL, action text NOT NULL, revision integer NOT NULL, detail jsonb NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE OR REPLACE VIEW research_library.published AS
SELECT e.id, e.work_id, e.book, e.revision, e.published_at,
       jsonb_agg(jsonb_build_object('id',f.id,'format',f.format,'size',f.size,
           'identifier',f.identifier,'sha256',f.sha256) ORDER BY f.format) AS files
FROM research_library.editions e JOIN research_library.files f ON f.edition_id=e.id
WHERE f.published GROUP BY e.id;
-- Invoker rights. Only initialize the active tenant when its first private write occurs.
CREATE OR REPLACE FUNCTION research_library.prepare_private() RETURNS void
LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
    IF current_schema() !~ '^aa_[0-9a-f]{32}$' OR current_schema() IS NULL THEN
        RAISE EXCEPTION 'tenant schema required';
    END IF;
    CREATE TABLE IF NOT EXISTS literature_classification (
        item_id text PRIMARY KEY REFERENCES literature_items ON DELETE CASCADE,
        subjects text[] NOT NULL, kind text NOT NULL, manual boolean NOT NULL DEFAULT false
    );
    CREATE TABLE IF NOT EXISTS literature_files (
        id uuid PRIMARY KEY, item_id text NOT NULL REFERENCES literature_items ON DELETE CASCADE,
        format text NOT NULL, sha256 text NOT NULL, analysis jsonb NOT NULL, content bytea NOT NULL,
        UNIQUE (item_id,sha256)
    );
    CREATE TABLE IF NOT EXISTS literature_library_links (
        edition_id uuid PRIMARY KEY, item_id text NOT NULL REFERENCES literature_items ON DELETE CASCADE
    );
END $$;
COMMIT;
