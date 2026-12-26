CREATE TABLE IF NOT EXISTS datasets(ds TEXT PRIMARY KEY NOT NULL,kind TEXT NOT NULL,provenance TEXT NOT NULL CHECK(json_valid(provenance)));
CREATE TABLE IF NOT EXISTS snapshots(snapshot_at TEXT PRIMARY KEY NOT NULL,source_digest TEXT NOT NULL UNIQUE,n_rows INTEGER NOT NULL CHECK(n_rows>0),note TEXT);
CREATE TABLE IF NOT EXISTS incidents(ds TEXT NOT NULL REFERENCES datasets,source_id TEXT NOT NULL,snapshot_at TEXT NOT NULL REFERENCES snapshots,event_at TEXT NOT NULL,h3_r8 TEXT NOT NULL,h3_r9 TEXT,primary_type TEXT NOT NULL,category TEXT NOT NULL,beat TEXT,district TEXT,lat REAL NOT NULL,lon REAL NOT NULL,time_suspect INTEGER NOT NULL CHECK(time_suspect IN(0,1)),PRIMARY KEY(ds,source_id,snapshot_at));
CREATE INDEX IF NOT EXISTS incidents_cell_time ON incidents(ds,h3_r8,event_at);
CREATE INDEX IF NOT EXISTS incidents_version ON incidents(snapshot_at,event_at);
CREATE TABLE IF NOT EXISTS grid_cells(ds TEXT NOT NULL REFERENCES datasets,cell TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,boundary TEXT NOT NULL CHECK(json_valid(boundary)),area_m2 REAL NOT NULL CHECK(area_m2>0),beat TEXT,district TEXT,PRIMARY KEY(ds,cell));
CREATE TABLE IF NOT EXISTS shift_risk(ds TEXT NOT NULL,cutoff TEXT NOT NULL,cell TEXT NOT NULL,shift_start TEXT NOT NULL,shift_end TEXT NOT NULL,score REAL NOT NULL CHECK(score>=0),lower INTEGER NOT NULL CHECK(lower>=0),upper INTEGER NOT NULL CHECK(upper>=lower),reason TEXT NOT NULL CHECK(json_valid(reason)),model_version TEXT NOT NULL,created_at TEXT NOT NULL,
PRIMARY KEY(ds,cutoff,cell,shift_start),FOREIGN KEY(ds,cell) REFERENCES grid_cells(ds,cell),
CHECK(shift_end>shift_start AND shift_start>=cutoff),
CHECK(COALESCE(json_type(reason,'$.static') IN ('real','integer') AND json_type(reason,'$.near_repeat') IN ('real','integer') AND json_type(reason,'$.shift') IN ('real','integer') AND json_type(reason,'$.text')='text' AND abs(score-json_extract(reason,'$.static')-json_extract(reason,'$.near_repeat')-json_extract(reason,'$.shift'))<=1e-6,0)));
CREATE INDEX IF NOT EXISTS risk_time ON shift_risk(ds,cutoff,shift_start);
CREATE TABLE IF NOT EXISTS alerts(ds TEXT NOT NULL,id TEXT NOT NULL,cell TEXT NOT NULL,rule_id TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('TRIGGERED','ASSIGNED','ACKNOWLEDGED','ARRIVED','VERIFIED','CLOSED','DISMISSED','EXPIRED')),level INTEGER NOT NULL CHECK(level BETWEEN 1 AND 3),owner TEXT,due_at TEXT NOT NULL,reason TEXT NOT NULL CHECK(json_valid(reason)),risk_ref TEXT NOT NULL CHECK(json_valid(risk_ref)),revision INTEGER NOT NULL CHECK(revision>0),PRIMARY KEY(ds,id),FOREIGN KEY(ds,cell) REFERENCES grid_cells(ds,cell));
CREATE UNIQUE INDEX IF NOT EXISTS alerts_active ON alerts(ds,cell,rule_id) WHERE state NOT IN ('CLOSED','EXPIRED','DISMISSED');
CREATE INDEX IF NOT EXISTS alerts_queue ON alerts(ds,state,due_at);
CREATE TABLE IF NOT EXISTS alert_events(ds TEXT NOT NULL,alert_id TEXT NOT NULL,seq INTEGER NOT NULL,at TEXT NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,from_state TEXT,to_state TEXT NOT NULL,detail TEXT NOT NULL CHECK(json_valid(detail)),PRIMARY KEY(ds,alert_id,seq),FOREIGN KEY(ds,alert_id) REFERENCES alerts(ds,id));
CREATE UNIQUE INDEX IF NOT EXISTS event_request ON alert_events(ds,json_extract(detail,'$.request_id'));
CREATE TABLE IF NOT EXISTS patrol_outcomes(ds TEXT NOT NULL,alert_id TEXT NOT NULL,revision INTEGER NOT NULL,observed_at TEXT NOT NULL,arrived INTEGER NOT NULL CHECK(arrived IN(0,1)),duration_min INTEGER NOT NULL CHECK(duration_min>=0),finding INTEGER NOT NULL CHECK(finding IN(0,1)),note TEXT,PRIMARY KEY(ds,alert_id,revision),FOREIGN KEY(ds,alert_id) REFERENCES alerts(ds,id));
CREATE TABLE IF NOT EXISTS backtest_runs(ds TEXT NOT NULL REFERENCES datasets,run_id TEXT NOT NULL,spec TEXT NOT NULL CHECK(json_valid(spec)),status TEXT NOT NULL,metrics TEXT CHECK(metrics IS NULL OR json_valid(metrics)),created_at TEXT NOT NULL,PRIMARY KEY(ds,run_id));
CREATE TABLE IF NOT EXISTS job_runs(ds TEXT NOT NULL REFERENCES datasets,job TEXT NOT NULL,started_at TEXT NOT NULL,finished_at TEXT,status TEXT NOT NULL,detail TEXT NOT NULL CHECK(json_valid(detail)),PRIMARY KEY(ds,job,started_at));
CREATE TABLE IF NOT EXISTS model_registry(ds TEXT NOT NULL,version TEXT NOT NULL,family TEXT NOT NULL,alpha REAL,gamma REAL,rs_coef TEXT CHECK(rs_coef IS NULL OR json_valid(rs_coef)),train_start TEXT,train_end TEXT,metrics TEXT NOT NULL CHECK(json_valid(metrics)),pit TEXT CHECK(pit IS NULL OR json_valid(pit)),run_id TEXT,active INTEGER NOT NULL DEFAULT 0 CHECK(active IN(0,1)),created_at TEXT NOT NULL,PRIMARY KEY(ds,version));
CREATE UNIQUE INDEX IF NOT EXISTS model_one_active ON model_registry(ds) WHERE active=1;
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,name TEXT NOT NULL UNIQUE,role TEXT NOT NULL CHECK(role IN ('analyst','dispatcher','admin')),pw_hash TEXT NOT NULL,salt TEXT NOT NULL,must_change INTEGER NOT NULL DEFAULT 1 CHECK(must_change IN(0,1)));
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),created_at TEXT NOT NULL,expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),kind TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),seen INTEGER NOT NULL DEFAULT 0 CHECK(seen IN(0,1)),created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS notif_user ON notifications(user_id,seen,created_at);
CREATE TABLE IF NOT EXISTS cell_kde(ds TEXT NOT NULL,cutoff TEXT NOT NULL,cell TEXT NOT NULL,density REAL NOT NULL,PRIMARY KEY(ds,cutoff,cell),FOREIGN KEY(ds,cell) REFERENCES grid_cells(ds,cell));
CREATE TABLE IF NOT EXISTS model_activations(ds TEXT NOT NULL,seq INTEGER NOT NULL,version TEXT NOT NULL,activated_at TEXT NOT NULL,actor TEXT,PRIMARY KEY(ds,seq));

CREATE TABLE IF NOT EXISTS scan_clusters(
  ds TEXT NOT NULL, run_at TEXT NOT NULL, cluster_id INTEGER NOT NULL,
  cells TEXT NOT NULL CHECK(json_valid(cells)),
  t_start TEXT NOT NULL, t_end TEXT NOT NULL,
  observed INTEGER NOT NULL, expected REAL NOT NULL,
  rr REAL NOT NULL, p_value REAL NOT NULL,
  center_lat REAL, center_lon REAL, radius_m REAL NOT NULL,
  PRIMARY KEY(ds, run_at, cluster_id));

CREATE TABLE IF NOT EXISTS import_batches(
  batch_id TEXT PRIMARY KEY,
  ds TEXT NOT NULL, dataset_id TEXT NOT NULL,
  source_file TEXT, file_sha256 TEXT, snapshot_at TEXT NOT NULL,
  rows_read INTEGER NOT NULL, rows_imported INTEGER NOT NULL,
  rows_duplicate INTEGER NOT NULL, rows_rejected INTEGER NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
  detail TEXT CHECK(detail IS NULL OR json_valid(detail)));

CREATE TABLE IF NOT EXISTS import_rejects(
  batch_id TEXT NOT NULL REFERENCES import_batches(batch_id),
  line_no INTEGER NOT NULL, reason TEXT NOT NULL, raw TEXT,
  PRIMARY KEY(batch_id, line_no, reason));

CREATE TABLE IF NOT EXISTS pull_cursors(
  ds TEXT NOT NULL, dataset_id TEXT NOT NULL,
  cursor_field TEXT NOT NULL, cursor_value TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY(ds, dataset_id));
