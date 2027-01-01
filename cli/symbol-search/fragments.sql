CREATE INDEX IF NOT EXISTS term_id ON terms(id);
CREATE VIRTUAL TABLE IF NOT EXISTS fragments USING fts5(tokens,content='',tokenize='trigram',detail=none,columnsize=0);
INSERT INTO fragments(fragments) VALUES('delete-all');
INSERT INTO fragments(rowid,tokens) SELECT id,group_concat(term,' ') FROM terms GROUP BY id;
INSERT INTO fragments(fragments) VALUES('optimize');
PRAGMA user_version=1;
