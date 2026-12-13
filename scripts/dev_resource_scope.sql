BEGIN;
SET LOCAL lock_timeout = '5s';
DO $migration$
DECLARE
    item record;
BEGIN
    IF current_database() <> 'astroagent_dev' OR to_regclass('public.auth_users') IS NULL THEN
        RAISE EXCEPTION 'Expected the local development identity database';
    END IF;
    PERFORM pg_advisory_xact_lock(456419927012700);
    FOR item IN
        SELECT schemaname, tablename FROM pg_tables
        WHERE schemaname IN (SELECT namespace FROM public.auth_users)
        AND schemaname ~ '^aa_[0-9a-f]{32}$'
        AND tablename IN ('analysis_datasets','analysis_runs','plot_datasets','plot_operations')
        ORDER BY schemaname, tablename
    LOOP
        EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN project_id DROP NOT NULL',
                       item.schemaname, item.tablename);
    END LOOP;
    IF to_regclass('public.compute_tasks') IS NOT NULL THEN
        ALTER TABLE public.compute_tasks ALTER COLUMN project_id DROP NOT NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS compute_account_request
            ON public.compute_tasks(account_id,namespace,request_id) WHERE project_id IS NULL;
    END IF;
END
$migration$;
COMMIT;
SELECT 'Resource migration committed';
