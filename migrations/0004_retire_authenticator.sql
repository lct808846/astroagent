-- Retire optional authenticator storage only when no enrolled accounts exist.
-- Run after deploying the password-only code and stopping older API/worker
-- processes. The migration is transactional and does not delete accounts,
-- password hashes, email tokens, or sessions.
BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';
LOCK TABLE public.auth_users IN ACCESS EXCLUSIVE MODE;
LOCK TABLE public.auth_sessions IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'auth_users'
          AND column_name = 'totp_secret'
    ) THEN
        IF EXISTS (SELECT 1 FROM public.auth_users WHERE totp_secret IS NOT NULL) THEN
            RAISE EXCEPTION 'Cannot retire authenticator storage: enrolled accounts still exist';
        END IF;
    END IF;
    IF to_regclass('public.auth_recovery') IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM public.auth_recovery) THEN
            RAISE EXCEPTION 'Cannot retire authenticator storage: recovery records still exist';
        END IF;
    END IF;
END $$;
ALTER TABLE public.auth_users
    DROP COLUMN IF EXISTS totp_secret,
    DROP COLUMN IF EXISTS totp_pending,
    DROP COLUMN IF EXISTS totp_pending_until,
    DROP COLUMN IF EXISTS totp_step;
ALTER TABLE public.auth_sessions DROP COLUMN IF EXISTS mfa_at;
DROP TABLE IF EXISTS public.auth_recovery;
COMMIT;
