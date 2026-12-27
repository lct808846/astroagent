"""Tenant-local cumulative usage: numeric receipts, never conversation content.

A completed logical run is counted once (including pause/resume). The SQL
capture triggers and historical backfill share a single idempotent upsert.
"""

DDL = (
    """
    CREATE TABLE IF NOT EXISTS usage_ledger (
        event_key text PRIMARY KEY,
        source_key text NOT NULL,
        channel text NOT NULL CHECK (channel IN ('chat','plot','rag')),
        model text NOT NULL,
        succeeded boolean NOT NULL,
        used_at text,
        input_tokens bigint CHECK(input_tokens >= 0),
        output_tokens bigint CHECK(output_tokens >= 0),
        total_tokens bigint CHECK(total_tokens >= 0),
        simbad_queries bigint NOT NULL DEFAULT 0 CHECK(simbad_queries >= 0),
        ads_queries bigint NOT NULL DEFAULT 0 CHECK(ads_queries >= 0),
        gaia_queries bigint NOT NULL DEFAULT 0 CHECK(gaia_queries >= 0)
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS usage_ledger_source ON usage_ledger(source_key)",
    "CREATE INDEX IF NOT EXISTS usage_ledger_model ON usage_ledger(model,channel)",
    "CREATE TABLE IF NOT EXISTS usage_ledger_meta (version integer PRIMARY KEY CHECK(version=1))",
    """
    CREATE OR REPLACE FUNCTION usage_nonnegative(value jsonb) RETURNS bigint
    LANGUAGE plpgsql IMMUTABLE SET search_path FROM CURRENT AS $$
    DECLARE n numeric;
    BEGIN
        IF jsonb_typeof(value) IS DISTINCT FROM 'number' THEN RETURN NULL; END IF;
        n := (value #>> '{}')::numeric;
        IF n < 0 OR n <> trunc(n) OR n > 9223372036854775807 THEN RETURN NULL; END IF;
        RETURN n::bigint;
    END $$
    """,
    """
    CREATE OR REPLACE FUNCTION usage_array_count(value jsonb) RETURNS bigint
    LANGUAGE sql IMMUTABLE SET search_path FROM CURRENT AS $$
        SELECT CASE WHEN jsonb_typeof(value)='array' THEN jsonb_array_length(value) ELSE 0 END
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION usage_key(kind text, identifier text) RETURNS text
    LANGUAGE sql IMMUTABLE SET search_path FROM CURRENT AS $$
        SELECT encode(sha256(convert_to(kind || ':' || identifier, 'UTF8')), 'hex')
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION usage_capture(
        kind text, source_id text, conversation text, raw_record text
    ) RETURNS void LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
    DECLARE
        r jsonb; u jsonb; tr jsonb; sp jsonb; t text; mid text; st text;
        source_hash text; logical_key text; run_key text;
        i bigint; o bigint; total bigint; si bigint; so bigint; stot bigint;
        a bigint := 0; b bigint := 0; c bigint := 0;
        ok boolean := false;
    BEGIN
        -- Existing source records are application JSON. Skip a malformed old row
        -- rather than making its conversation undeletable.
        BEGIN r := raw_record::jsonb; EXCEPTION WHEN invalid_text_representation THEN RETURN; END;
        IF jsonb_typeof(r) IS DISTINCT FROM 'object' THEN RETURN; END IF;
        source_hash := usage_key(kind, source_id);
        IF kind = 'chat' THEN
            st := r->>'execution_status';
            IF st IS NULL OR st NOT IN ('completed','failed','interrupted') THEN RETURN; END IF;
            ok := st='completed'; mid := r->>'model'; t := r->>'received_at';
            a := usage_array_count(r->'response'->'results');
            b := usage_array_count(r->'response'->'literature_results');
            c := usage_array_count(r->'response'->'gaia_results');
        ELSIF kind = 'plot' THEN
            st := r->>'state';
            IF st IS NULL OR st NOT IN ('completed','failed','interrupted')
                OR r->>'imported'='true' OR r->'request'->'proposal' IS NOT NULL THEN
                    RETURN; END IF;
            mid := coalesce(r->'request'->>'model_id', r->'request'->>'model', '');
            IF mid IN ('direct-table-plot','chat-proposal') THEN RETURN; END IF;
            mid := coalesce(nullif(mid,''),'绘图方案模型');
            ok := st='completed'; t := r->>'created_at';
        ELSIF kind = 'rag' THEN
            st := r->>'state';
            IF st IS NULL OR st NOT IN ('completed','insufficient_evidence','failed','interrupted')
                THEN RETURN; END IF;
            mid := r->>'model'; t := r->>'created_at';
            ok := st IN ('completed','insufficient_evidence');
        ELSE RETURN;
        END IF;
        u := r->'model_usage';
        i := coalesce(usage_nonnegative(u->'input_tokens'), usage_nonnegative(u->'prompt_tokens'));
        o := coalesce(usage_nonnegative(u->'output_tokens'),
                    usage_nonnegative(u->'completion_tokens'));
        total := usage_nonnegative(u->'total_tokens');
        IF i=0 AND o=0 AND coalesce(total,0)=0 THEN i:=NULL; o:=NULL; total:=NULL; END IF;
        IF kind='chat' AND i IS NULL AND o IS NULL AND total IS NULL
            AND to_regclass('run_traces') IS NOT NULL THEN
            SELECT record::jsonb INTO tr FROM run_traces WHERE turn_id=source_id;
            u := tr->'usage';
            IF u->>'usage_source' IS DISTINCT FROM 'unknown' THEN
                i := usage_nonnegative(u->'input_tokens');
                o := usage_nonnegative(u->'output_tokens');
                total := usage_nonnegative(u->'total_tokens');
            END IF;
            IF i IS NULL AND o IS NULL AND total IS NULL
                AND jsonb_typeof(tr->'spans')='array' THEN
                SELECT sum(usage_nonnegative(v->'usage'->'input_tokens'))::bigint,
                       sum(usage_nonnegative(v->'usage'->'output_tokens'))::bigint,
                       sum(coalesce(usage_nonnegative(v->'usage'->'total_tokens'),
                             usage_nonnegative(v->'usage'->'input_tokens') +
                             usage_nonnegative(v->'usage'->'output_tokens')))::bigint
                     INTO i,o,total FROM jsonb_array_elements(tr->'spans') v
                     WHERE v->>'kind'='model' AND v->'usage'->>'usage_source' IS
                    DISTINCT FROM 'unknown';
            END IF;
        END IF;
        IF total IS NULL AND (i IS NOT NULL OR o IS NOT NULL) THEN
            total := coalesce(i,0)+coalesce(o,0);
        END IF;
        -- Stable logical Agent run key prevents resumed cumulative snapshots from
        -- being charged once for the stopped turn and again for the resumed turn.
        SELECT event_key INTO logical_key FROM usage_ledger WHERE source_key=source_hash;
        IF logical_key IS NULL AND kind='chat' AND to_regclass('agent_runs') IS NOT NULL THEN
            SELECT id INTO run_key FROM agent_runs
              WHERE conversation_id=conversation AND
                    (id=nullif(current_setting('astroagent.usage_run_id',true),'') OR
                    turn_id=source_id)
              ORDER BY CASE WHEN id=nullif(current_setting('astroagent.usage_run_id',true),'')
                            THEN 0 ELSE 1 END LIMIT 1;
            IF run_key IS NOT NULL THEN logical_key:=usage_key('run',run_key); END IF;
        END IF;
        logical_key := coalesce(logical_key,source_hash);
        INSERT INTO usage_ledger(event_key,source_key,channel,model,succeeded,used_at,
            input_tokens,output_tokens,total_tokens,simbad_queries,ads_queries,gaia_queries)
        VALUES(logical_key,source_hash,kind,coalesce(nullif(trim(mid),''),'未记录模型'),ok,t,
            i,o,total,a,b,c)
        ON CONFLICT(event_key) DO UPDATE SET
            source_key=excluded.source_key,
            model=CASE WHEN excluded.model='未记录模型' THEN usage_ledger.model ELSE
                    excluded.model END,
            succeeded=usage_ledger.succeeded OR excluded.succeeded,
            used_at=greatest(usage_ledger.used_at,excluded.used_at),
            input_tokens=greatest(usage_ledger.input_tokens,excluded.input_tokens),
            output_tokens=greatest(usage_ledger.output_tokens,excluded.output_tokens),
            total_tokens=greatest(usage_ledger.total_tokens,excluded.total_tokens),
            simbad_queries=greatest(usage_ledger.simbad_queries,excluded.simbad_queries),
            ads_queries=greatest(usage_ledger.ads_queries,excluded.ads_queries),
            gaia_queries=greatest(usage_ledger.gaia_queries,excluded.gaia_queries);
    END $$
    """,
    """
    CREATE OR REPLACE FUNCTION usage_capture_source() RETURNS trigger
    LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
    DECLARE r record; k text; cid text;
    BEGIN
        IF TG_OP='DELETE' THEN r:=OLD; ELSE r:=NEW; END IF;
        IF TG_TABLE_NAME='turns' THEN k:='chat'; cid:=r.conversation_id;
        ELSIF TG_TABLE_NAME='plot_operations' THEN
            IF r.kind<>'plan' THEN RETURN r; END IF;
            k:='plot';
        ELSIF TG_TABLE_NAME='rag_answers' THEN k:='rag';
        ELSE RETURN r; END IF;
        PERFORM usage_capture(k,r.id,cid,r.record);
        RETURN r;
    END $$
    """,
)


SOURCES = (
    ("turns", "chat", "conversation_id", ""),
    ("plot_operations", "plot", "NULL", " WHERE kind='plan'"),
    ("rag_answers", "rag", "NULL", ""),
)


def ready(db):
    if getattr(db, "dialect", None) != "postgresql":
        return False
    if not db.execute("SELECT to_regclass('usage_ledger_meta')").fetchone()[0]:
        return False
    return bool(db.execute("SELECT 1 FROM usage_ledger_meta WHERE version=1").fetchone())


def initialize(repository):
    """Additive initialization and one-time backfill for this account only."""
    with repository.connection() as db, repository.transaction(db):
        if ready(db):
            return
        for statement in DDL:
            db.execute(statement)
        for table, kind, conversation, condition in SOURCES:
            if not db.execute("SELECT to_regclass(?)", (table,)).fetchone()[0]:
                continue
            # The three relations are code constants, never supplied by a user.
            db.execute(f"DROP TRIGGER IF EXISTS capture_usage_write ON {table}")
            db.execute(
                f"CREATE TRIGGER capture_usage_write AFTER INSERT OR UPDATE OF record ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION usage_capture_source()"
            )
            db.execute(f"DROP TRIGGER IF EXISTS capture_usage_delete ON {table}")
            db.execute(
                f"CREATE TRIGGER capture_usage_delete BEFORE DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION usage_capture_source()"
            )
            db.execute(
                f"SELECT usage_capture(?,id,{conversation},record) FROM {table}{condition}", (kind,)
            )
        db.execute("INSERT INTO usage_ledger_meta(version) VALUES(1) ON CONFLICT DO NOTHING")


def associate_current_run(db):
    """Bind a completed turn to its actual authenticated logical runtime."""
    if not ready(db):
        return
    from astroagent.agent_runtime_hooks import active_run_hooks

    hooks = active_run_hooks.get()
    if hooks is not None:
        db.execute("SELECT set_config('astroagent.usage_run_id', ?, true)", (hooks.run_id,))
