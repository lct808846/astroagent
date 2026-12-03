CREATE INDEX IF NOT EXISTS catalog_datasets_tags_gin
  ON astronomy_catalog.datasets USING GIN (tags)
  WHERE NOT archived;

CREATE INDEX IF NOT EXISTS catalog_datasets_facility
  ON astronomy_catalog.datasets (facility)
  WHERE NOT archived AND facility <> '';
