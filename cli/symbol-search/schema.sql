CREATE TABLE IF NOT EXISTS stamp(
    id INTEGER PRIMARY KEY CHECK(id=1),
    checked INTEGER NOT NULL,
    indexed INTEGER NOT NULL,
    total INTEGER NOT NULL,
    revision TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS archives(
    source TEXT PRIMARY KEY,
    etag TEXT NOT NULL,
    modified TEXT NOT NULL,
    size INTEGER NOT NULL,
    body BLOB NOT NULL,
    checked INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS instrument(
    id INTEGER PRIMARY KEY,
    asset TEXT NOT NULL,
    venues TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS terms(
    term TEXT NOT NULL,
    id INTEGER NOT NULL,
    kind INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    n INTEGER NOT NULL,
    PRIMARY KEY(term,id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS term_first ON terms(substr(term,1,1), n);
CREATE INDEX IF NOT EXISTS term_second ON terms(substr(term,2,1), n);
