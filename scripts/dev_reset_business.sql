-- Never invoked by Update. Keep identity, deployment settings and astronomy_catalog intact.
BEGIN;
SET LOCAL lock_timeout = '5s';
DO $reset$
DECLARE
    item record;
    targets text;
    qualified text;
    busy boolean;
    accounts bigint;
BEGIN
    IF current_database() <> 'astroagent_dev' OR to_regclass('public.auth_users') IS NULL THEN
        RAISE EXCEPTION 'Expected the local development identity database';
    END IF;
    LOCK TABLE public.auth_users IN SHARE MODE;
    SELECT count(*) INTO accounts FROM public.auth_users;
    IF accounts = 0 THEN RAISE EXCEPTION 'No development accounts'; END IF;
    FOR item IN
        SELECT schemaname, tablename FROM pg_tables
        WHERE (schemaname = 'public' AND tablename IN
               ('compute_tasks','digest_schedule_index','auth_feedback','auth_feedback_replies',
                'mcp_external_servers','mcp_external_tool_approvals'))
           OR (schemaname = 'paper_collab' AND tablename <> 'metadata')
           OR (schemaname ~ '^aa_[0-9a-f]{32}$'
               AND schemaname IN (SELECT namespace FROM public.auth_users)
               AND tablename NOT IN ('knowledge_meta','literature_meta','memory_meta','plot_meta',
                                     'run_trace_meta','skill_meta','table_meta'))
        ORDER BY schemaname, tablename
    LOOP
        qualified := format('%I.%I',item.schemaname,item.tablename);
        IF item.tablename = 'astroagent_meta' THEN
            EXECUTE format('DELETE FROM %s WHERE key = %L',qualified,'default_workspace_project_id');
            CONTINUE;
        ELSIF item.tablename = 'local_assistant_meta' THEN
            EXECUTE format('UPDATE %s SET record = %L WHERE key = %L',qualified,'{}','preferences');
            CONTINUE;
        END IF;
        EXECUTE format('LOCK TABLE %s IN ACCESS EXCLUSIVE MODE',qualified);
        IF item.tablename IN ('turns','workflows','reruns','plot_operations','compute_tasks',
                              'knowledge_operations','rag_indexes','rag_answers','compile_jobs') THEN
            EXECUTE format('SELECT EXISTS (SELECT FROM %s WHERE %I IN
                            (''queued'',''running'',''cancelling'',''parsing''))',
                            qualified, CASE WHEN item.tablename='compile_jobs' THEN 'status' ELSE 'state' END)
                INTO busy;
            IF busy THEN RAISE EXCEPTION 'Active work in %', qualified; END IF;
        END IF;
        targets := concat_ws(',',targets,qualified);
    END LOOP;
    IF targets IS NULL THEN RAISE EXCEPTION 'No development business tables'; END IF;
    -- Fail and roll back on any reference from outside the selected set.
    EXECUTE 'TRUNCATE TABLE ' || targets || ' RESTRICT';
    IF (SELECT count(*) FROM public.auth_users) <> accounts THEN
        RAISE EXCEPTION 'Account count changed';
    END IF;
END
$reset$;
COMMIT;
SELECT count(*) AS retained_accounts FROM public.auth_users;
