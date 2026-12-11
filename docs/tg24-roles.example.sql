-- Optional operator-run roles after migrations. No LOGIN passwords are defined here.
CREATE ROLE flood_reader NOLOGIN;
CREATE ROLE flood_ingestor NOLOGIN;
GRANT USAGE ON SCHEMA flood TO flood_reader,flood_ingestor;
GRANT SELECT ON ALL TABLES IN SCHEMA flood TO flood_reader,flood_ingestor;
GRANT INSERT ON flood.boundaries,flood.models,flood.grids,flood.classifications,
    flood.runs,flood.assets,flood.class_statistics,flood.boundary_coverage,
    flood.boundary_classes,flood.shap_summaries,flood.shap_contributions TO flood_ingestor;
GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA flood TO flood_ingestor;
-- Grant one of these roles to an existing operator-managed LOGIN role separately.
-- Neither role may migrate, overwrite or delete stored history.
