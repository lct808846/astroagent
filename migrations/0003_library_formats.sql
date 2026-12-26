-- Apply separately after approval. Existing PDF and EPUB files remain unchanged.
BEGIN;
ALTER TABLE research_library.files DROP CONSTRAINT IF EXISTS files_format_check;
ALTER TABLE research_library.files ADD CONSTRAINT files_format_check
    CHECK (format IN ('pdf','epub','docx','txt','md','tex','html'));
COMMIT;
