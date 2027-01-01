SELECT t.term, t.id, t.kind, t.priority
FROM terms AS t
/*JOIN*/
WHERE (/*MATCH*/) /*FILTER*/
ORDER BY /*ORDER*/ t.priority, t.n, t.kind, t.term, t.id
LIMIT ?1
