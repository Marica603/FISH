PRAGMA foreign_keys = ON;

CREATE TABLE ponds (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  species TEXT NOT NULL,
  area_mu REAL,
  available_kg REAL NOT NULL,
  size_range TEXT NOT NULL,
  harvest_date TEXT NOT NULL,
  readiness TEXT NOT NULL CHECK(readiness IN ('待确认','可出塘','暂缓')),
  temperature_c REAL,
  salinity_ppt REAL,
  notes TEXT
);

CREATE TABLE buyers (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  contact TEXT,
  delivery_area TEXT,
  notes TEXT
);

CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  order_no TEXT NOT NULL UNIQUE,
  buyer_id INTEGER NOT NULL REFERENCES buyers(id),
  species TEXT NOT NULL,
  size_range TEXT NOT NULL,
  required_kg REAL NOT NULL,
  quoted_price REAL NOT NULL,
  delivery_date TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('待匹配','部分匹配','已匹配','待协商')),
  packing_requirement TEXT,
  transport_cost REAL NOT NULL DEFAULT 0,
  notes TEXT
);

CREATE TABLE allocations (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  pond_id INTEGER NOT NULL REFERENCES ponds(id),
  allocated_kg REAL NOT NULL CHECK(allocated_kg > 0),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(order_id, pond_id)
);

CREATE TABLE configurable_rules (
  id INTEGER PRIMARY KEY,
  rule_key TEXT NOT NULL UNIQUE,
  rule_name TEXT NOT NULL,
  rule_value TEXT NOT NULL,
  source_status TEXT NOT NULL CHECK(source_status IN ('待核验','已核验')),
  source_note TEXT,
  enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1))
);

CREATE TABLE exception_logs (
  id INTEGER PRIMARY KEY,
  order_id INTEGER REFERENCES orders(id),
  pond_id INTEGER REFERENCES ponds(id),
  type TEXT NOT NULL,
  description TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('待处理','处理中','已关闭')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
