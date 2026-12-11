CREATE EXTENSION IF NOT EXISTS postgis;

CREATE DOMAIN flood.sha256 AS text CHECK (VALUE ~ '^[0-9a-f]{64}$');
CREATE DOMAIN flood.data_kind AS text CHECK (VALUE IN ('real', 'synthetic_test'));
CREATE DOMAIN flood.nonempty AS text CHECK (length(btrim(VALUE)) > 0);
CREATE DOMAIN flood.finite_float AS double precision
    CHECK (VALUE > '-Infinity'::float8 AND VALUE < 'Infinity'::float8);

CREATE TABLE flood.cities (
    city_id flood.nonempty PRIMARY KEY,
    names jsonb NOT NULL CHECK (jsonb_typeof(names) = 'object'),
    region flood.nonempty NOT NULL
);
INSERT INTO flood.cities VALUES
    ('petropavl', '{"en":"Petropavl","ru":"Петропавловск","kk":"Петропавл"}',
     'North Kazakhstan Region'),
    ('oral', '{"en":"Oral","ru":"Уральск","kk":"Орал"}', 'West Kazakhstan Region'),
    ('kulsary', '{"en":"Kulsary","ru":"Кульсары","kk":"Құлсары"}', 'Atyrau Region'),
    ('atyrau', '{"en":"Atyrau","ru":"Атырау","kk":"Атырау"}', 'Atyrau Region');

CREATE TABLE flood.boundaries (
    boundary_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    city_id text NOT NULL REFERENCES flood.cities,
    data_kind flood.data_kind NOT NULL,
    boundary_kind text NOT NULL CHECK (boundary_kind IN ('city', 'district')),
    admin_code flood.nonempty NOT NULL,
    name flood.nonempty NOT NULL,
    version flood.nonempty NOT NULL,
    source_uri flood.nonempty NOT NULL,
    source_sha256 flood.sha256 NOT NULL,
    license flood.nonempty NOT NULL,
    geometry_sha256 flood.sha256 NOT NULL,
    geom geometry(MultiPolygon,4326) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (NOT ST_IsEmpty(geom) AND ST_IsValid(geom)),
    CHECK (ST_CoveredBy(geom, ST_MakeEnvelope(-180,-90,180,90,4326))),
    UNIQUE (city_id, data_kind, boundary_kind, admin_code, version),
    UNIQUE (boundary_id, city_id, data_kind)
);
CREATE INDEX boundaries_geom_gist ON flood.boundaries USING gist (geom);
CREATE INDEX boundaries_filter ON flood.boundaries (data_kind, city_id, version, boundary_kind);

CREATE TABLE flood.score_spaces (
    method text NOT NULL,
    output_space text NOT NULL,
    semantics text NOT NULL,
    PRIMARY KEY (method, output_space)
);
INSERT INTO flood.score_spaces VALUES
    ('random_forest','class_1_rf_score','Uncalibrated class-1 RF sampling score'),
    ('ahp','ahp_index','Dimensionless AHP susceptibility index'),
    ('frequency_ratio','fr_index','Frequency-ratio susceptibility index'),
    ('calibrated_model','calibrated_probability',
     'Calibrated probability: calibration protocol and target required in provenance');

CREATE TABLE flood.models (
    data_kind flood.data_kind NOT NULL,
    model_id flood.sha256 NOT NULL,
    split_id flood.sha256 NOT NULL,
    method text NOT NULL,
    output_space text NOT NULL,
    feature_schema jsonb NOT NULL CHECK (jsonb_typeof(feature_schema) = 'array'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (data_kind, model_id, split_id),
    FOREIGN KEY (method,output_space) REFERENCES flood.score_spaces,
    UNIQUE (data_kind,model_id,split_id,output_space)
);

CREATE TABLE flood.grids (
    data_kind flood.data_kind NOT NULL,
    city_id text NOT NULL REFERENCES flood.cities,
    grid_id flood.nonempty NOT NULL,
    grid_sha256 flood.sha256 NOT NULL,
    definition jsonb NOT NULL CHECK (jsonb_typeof(definition) = 'object'),
    footprint geometry(MultiPolygon,4326) NOT NULL,
    PRIMARY KEY (data_kind,city_id,grid_id),
    UNIQUE (data_kind,city_id,grid_id,grid_sha256),
    CHECK (NOT ST_IsEmpty(footprint) AND ST_IsValid(footprint)),
    CHECK (ST_CoveredBy(footprint, ST_MakeEnvelope(-180,-90,180,90,4326)))
);
CREATE INDEX grids_footprint_gist ON flood.grids USING gist (footprint);

CREATE TABLE flood.classifications (
    data_kind flood.data_kind NOT NULL,
    classification_id flood.sha256 NOT NULL,
    definition jsonb NOT NULL CHECK (jsonb_typeof(definition) = 'object'),
    PRIMARY KEY (data_kind,classification_id)
);

CREATE TABLE flood.runs (
    run_pk bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    data_kind flood.data_kind NOT NULL,
    city_id text NOT NULL,
    run_id flood.nonempty NOT NULL,
    model_id flood.sha256 NOT NULL,
    split_id flood.sha256 NOT NULL,
    classification_id flood.sha256 NOT NULL,
    grid_id flood.nonempty NOT NULL,
    grid_sha256 flood.sha256 NOT NULL,
    output_space text NOT NULL,
    bundle_sha256 flood.sha256 NOT NULL,
    manifest_sha256 flood.sha256 NOT NULL,
    training_manifest_sha256 flood.sha256 NOT NULL,
    shap_manifest_sha256 flood.sha256,
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata) = 'object'),
    input_versions jsonb NOT NULL CHECK (jsonb_typeof(input_versions) = 'object'),
    domain_cells bigint NOT NULL CHECK (domain_cells > 0),
    valid_cells bigint NOT NULL CHECK (valid_cells BETWEEN 0 AND domain_cells),
    pixel_area_m2 flood.finite_float NOT NULL CHECK (pixel_area_m2 > 0),
    valid_area_m2 float8 GENERATED ALWAYS AS (valid_cells * pixel_area_m2) STORED,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (data_kind,city_id,run_id),
    UNIQUE (run_pk,city_id,data_kind),
    FOREIGN KEY (data_kind,model_id,split_id,output_space)
        REFERENCES flood.models (data_kind,model_id,split_id,output_space),
    FOREIGN KEY (data_kind,classification_id) REFERENCES flood.classifications,
    FOREIGN KEY (data_kind,city_id,grid_id,grid_sha256)
        REFERENCES flood.grids (data_kind,city_id,grid_id,grid_sha256)
);
CREATE INDEX runs_results ON flood.runs (data_kind,city_id,model_id,created_at DESC);

CREATE TABLE flood.assets (
    run_pk bigint NOT NULL REFERENCES flood.runs ON DELETE CASCADE,
    bundle text NOT NULL CHECK (bundle IN ('maps','shap','training')),
    filename flood.nonempty NOT NULL CHECK (filename !~ '[/\\]'),
    uri flood.nonempty NOT NULL,
    sha256 flood.sha256 NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes > 0),
    role flood.nonempty NOT NULL,
    unit flood.nonempty NOT NULL,
    raster_metadata jsonb,
    PRIMARY KEY (run_pk,bundle,filename)
);

CREATE TABLE flood.class_statistics (
    run_pk bigint NOT NULL REFERENCES flood.runs ON DELETE CASCADE,
    class_id smallint NOT NULL CHECK (class_id BETWEEN 1 AND 5),
    name flood.nonempty NOT NULL,
    lower_bound flood.finite_float NOT NULL,
    upper_bound flood.finite_float NOT NULL,
    lower_inclusive boolean NOT NULL,
    upper_inclusive boolean NOT NULL CHECK (upper_inclusive),
    colour text NOT NULL CHECK (colour ~ '^#[0-9a-fA-F]{6}$'),
    pixel_count bigint NOT NULL CHECK (pixel_count >= 0),
    area_m2 flood.finite_float NOT NULL CHECK (area_m2 >= 0),
    share_valid_area flood.finite_float NOT NULL CHECK (share_valid_area BETWEEN 0 AND 1),
    PRIMARY KEY (run_pk,class_id),
    CHECK (lower_bound >= 0 AND upper_bound <= 1 AND lower_bound < upper_bound),
    CHECK (lower_inclusive = (class_id = 1))
);

CREATE TABLE flood.shap_summaries (
    summary_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_pk bigint NOT NULL,
    city_id text NOT NULL,
    data_kind flood.data_kind NOT NULL,
    boundary_id bigint,
    scope text NOT NULL CHECK (scope IN ('analysis_domain','administrative')),
    output_space text NOT NULL CHECK (output_space = 'class_1_rf_score'),
    domain_cells bigint NOT NULL CHECK (domain_cells >= 0),
    valid_cells bigint NOT NULL CHECK (valid_cells BETWEEN 0 AND domain_cells),
    valid_area_m2 flood.finite_float NOT NULL CHECK (valid_area_m2 >= 0),
    mean_base flood.finite_float,
    mean_score flood.finite_float CHECK (mean_score BETWEEN 0 AND 1),
    provenance jsonb NOT NULL,
    CHECK ((scope = 'administrative') = (boundary_id IS NOT NULL)),
    CHECK ((valid_cells = 0) = (mean_base IS NULL)),
    CHECK ((valid_cells = 0) = (mean_score IS NULL)),
    FOREIGN KEY (run_pk,city_id,data_kind) REFERENCES flood.runs (run_pk,city_id,data_kind),
    FOREIGN KEY (boundary_id,city_id,data_kind)
        REFERENCES flood.boundaries (boundary_id,city_id,data_kind)
);
CREATE TABLE flood.boundary_coverage (
    run_pk bigint NOT NULL,
    boundary_id bigint NOT NULL,
    city_id text NOT NULL,
    data_kind flood.data_kind NOT NULL,
    domain_cells bigint NOT NULL CHECK (domain_cells >= 0),
    valid_cells bigint NOT NULL CHECK (valid_cells BETWEEN 0 AND domain_cells),
    rasterization text NOT NULL DEFAULT 'pixel_centre_all_touched_false'
        CHECK (rasterization='pixel_centre_all_touched_false'),
    PRIMARY KEY (run_pk,boundary_id),
    FOREIGN KEY (run_pk,city_id,data_kind) REFERENCES flood.runs (run_pk,city_id,data_kind),
    FOREIGN KEY (boundary_id,city_id,data_kind)
        REFERENCES flood.boundaries (boundary_id,city_id,data_kind)
);
CREATE TABLE flood.boundary_classes (
    run_pk bigint NOT NULL,
    boundary_id bigint NOT NULL,
    class_id smallint NOT NULL CHECK (class_id BETWEEN 1 AND 5),
    pixel_count bigint NOT NULL CHECK (pixel_count >= 0),
    PRIMARY KEY (run_pk,boundary_id,class_id),
    FOREIGN KEY (run_pk,boundary_id) REFERENCES flood.boundary_coverage ON DELETE CASCADE,
    FOREIGN KEY (run_pk,class_id) REFERENCES flood.class_statistics
);
CREATE UNIQUE INDEX shap_analysis_unique ON flood.shap_summaries (run_pk)
    WHERE boundary_id IS NULL;
CREATE UNIQUE INDEX shap_boundary_unique ON flood.shap_summaries (run_pk,boundary_id)
    WHERE boundary_id IS NOT NULL;
CREATE TABLE flood.shap_contributions (
    summary_id bigint NOT NULL REFERENCES flood.shap_summaries ON DELETE CASCADE,
    feature_id flood.nonempty NOT NULL,
    signed_mean flood.finite_float,
    mean_absolute flood.finite_float CHECK (mean_absolute >= 0),
    unit text NOT NULL CHECK (unit = 'class_1_rf_score'),
    PRIMARY KEY (summary_id,feature_id),
    CHECK ((signed_mean IS NULL) = (mean_absolute IS NULL)),
    CHECK (mean_absolute + 1e-7 >= abs(signed_mean))
);

CREATE FUNCTION flood.check_run_statistics() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target bigint;
    r flood.runs;
    n bigint;
    total bigint;
    bad bigint;
    rule jsonb;
BEGIN
  FOR target IN SELECT DISTINCT v FROM unnest(ARRAY[NEW.run_pk,OLD.run_pk]) v
    WHERE v IS NOT NULL LOOP
    SELECT * INTO r FROM flood.runs WHERE run_pk = target;
    IF NOT FOUND THEN CONTINUE; END IF;
    SELECT definition INTO rule FROM flood.classifications
        WHERE data_kind=r.data_kind AND classification_id=r.classification_id;
    SELECT count(*), sum(pixel_count), count(*) FILTER (
        WHERE abs(area_m2 - pixel_count * r.pixel_area_m2) > greatest(1e-6, area_m2 * 1e-9)
        OR abs(share_valid_area - CASE WHEN r.valid_cells = 0 THEN 0.0
            ELSE pixel_count::float8 / r.valid_cells END) > 1e-9
        OR lower_bound <> (rule->'boundaries'->>(class_id-1))::float8
        OR upper_bound <> (rule->'boundaries'->>class_id)::float8
        OR name <> (rule->'class_names'->>(class_id-1))
    ) INTO n,total,bad FROM flood.class_statistics WHERE run_pk = target;
    IF n <> 5 OR total <> r.valid_cells OR bad <> 0 THEN
        RAISE EXCEPTION 'Incomplete/inconsistent five-class statistics for run %', target
            USING ERRCODE = '23514';
    END IF;
  END LOOP;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER run_statistics_complete AFTER INSERT OR UPDATE ON flood.runs
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION flood.check_run_statistics();

CREATE FUNCTION flood.check_shap_summary() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target bigint;
    s flood.shap_summaries;
    r flood.runs;
    schema jsonb;
    n bigint;
    bad bigint;
    signed_sum float8;
    tolerance float8;
BEGIN
  FOR target IN SELECT DISTINCT v FROM unnest(ARRAY[NEW.summary_id,OLD.summary_id]) v
    WHERE v IS NOT NULL LOOP
    SELECT * INTO s FROM flood.shap_summaries WHERE summary_id=target;
    IF NOT FOUND THEN CONTINUE; END IF;
    SELECT * INTO r FROM flood.runs WHERE run_pk=s.run_pk;
    SELECT feature_schema INTO schema FROM flood.models
        WHERE data_kind=r.data_kind AND model_id=r.model_id AND split_id=r.split_id;
    SELECT count(*),sum(signed_mean),count(*) FILTER (
        WHERE (s.valid_cells=0) <> (signed_mean IS NULL)
           OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(schema) f
                          WHERE f->>'name'=feature_id)
    ) INTO n,signed_sum,bad FROM flood.shap_contributions WHERE summary_id=target;
    tolerance := COALESCE((r.metadata->'shap'->'config'->>'export_atol')::float8,0)
        + COALESCE((r.metadata->'shap'->'config'->>'rtol')::float8,0)*abs(s.mean_score)+1e-10;
    IF n <> jsonb_array_length(schema) OR bad <> 0 OR r.shap_manifest_sha256 IS NULL
       OR s.domain_cells > r.domain_cells
       OR abs(s.valid_area_m2-s.valid_cells*r.pixel_area_m2) > greatest(1e-6,s.valid_area_m2*1e-9)
       OR (s.scope='analysis_domain' AND
           (s.domain_cells<>r.domain_cells OR s.valid_cells<>r.valid_cells))
       OR (s.valid_cells>0 AND abs(s.mean_base+signed_sum-s.mean_score)>tolerance) THEN
        RAISE EXCEPTION 'Incomplete/inconsistent SHAP summary %',target USING ERRCODE='23514';
    END IF;
  END LOOP;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER shap_summary_complete
    AFTER INSERT OR UPDATE ON flood.shap_summaries
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION flood.check_shap_summary();
CREATE CONSTRAINT TRIGGER shap_contributions_complete
    AFTER INSERT OR UPDATE OR DELETE ON flood.shap_contributions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION flood.check_shap_summary();
CREATE CONSTRAINT TRIGGER class_statistics_complete
    AFTER INSERT OR UPDATE OR DELETE ON flood.class_statistics
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION flood.check_run_statistics();

CREATE FUNCTION flood.check_boundary_statistics() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target record;
    b flood.boundary_coverage;
    n bigint;
    total bigint;
    max_cells bigint;
BEGIN
  FOR target IN SELECT DISTINCT * FROM (VALUES (NEW.run_pk,NEW.boundary_id),
    (OLD.run_pk,OLD.boundary_id)) AS v(run_pk,boundary_id)
    WHERE v.run_pk IS NOT NULL LOOP
    SELECT * INTO b FROM flood.boundary_coverage
        WHERE run_pk=target.run_pk AND boundary_id=target.boundary_id;
    IF NOT FOUND THEN CONTINUE; END IF;
    SELECT count(*),sum(pixel_count) INTO n,total FROM flood.boundary_classes
        WHERE run_pk=target.run_pk AND boundary_id=target.boundary_id;
    SELECT domain_cells INTO max_cells FROM flood.runs WHERE run_pk=b.run_pk;
    IF n <> 5 OR total <> b.valid_cells OR b.domain_cells>max_cells THEN
        RAISE EXCEPTION 'Incomplete/inconsistent administrative class statistics'
            USING ERRCODE='23514';
    END IF;
  END LOOP;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER boundary_coverage_complete
    AFTER INSERT OR UPDATE ON flood.boundary_coverage
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION flood.check_boundary_statistics();
CREATE CONSTRAINT TRIGGER boundary_classes_complete
    AFTER INSERT OR UPDATE OR DELETE ON flood.boundary_classes
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION flood.check_boundary_statistics();
