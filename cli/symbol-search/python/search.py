"""Rank symbol completions and spelling variants with integer scores."""

import json
import unicodedata

from instruments import ALIASES, ROOT, Problem

SQL = (ROOT / "candidates.sql").read_text("utf8")
KINDS = (
    "quote_symbol",
    "name",
    "order_symbol",
    "stream_key",
    "name_en",
    "alias",
    "initials",
)
PREFIX = "t.term>=?2 AND t.term<?3"
INFIX = "instr(t.term,?2)>1"
# @rule 첫 두 글자 중 하나가 일치하는 후보를 찾는다. 첫 글자 오타와 인접 전도도 포함한다.
FUZZY = """((substr(t.term,1,1) IN (?2,?3) AND t.n BETWEEN ?4 AND ?5)
    OR (substr(t.term,2,1) IN (?2,?3) AND t.n BETWEEN ?4 AND ?5))"""
FORDER = "(substr(t.term,1,2)=?6) DESC, (substr(t.term,2,2)=?7) DESC, abs(t.n-?8), "
EXACT = "t.term=?2"


def normalize(text):
    return "".join(
        c
        for c in unicodedata.normalize("NFKC", text).upper()
        if "0" <= c <= "9"
        or "A" <= c <= "Z"
        or "가" <= c <= "힣"
        or "\u1100" <= c <= "\u1112"
    )


def initials(text):
    return "".join(
        chr(0x1100 + (ord(c) - 0xAC00) // 588) if "가" <= c <= "힣" else c for c in text
    )


def terms(row):
    values = {}
    for i, key in enumerate(KINDS[:5]):
        if v := normalize(row[key] or ""):
            values.setdefault(v, i)
    if row["asset"] == "kr-stock":
        for a in ALIASES.get(row["quote_symbol"], []):
            values.setdefault(normalize(a), 5)
            values.setdefault(initials(normalize(a)), 6)
    name = normalize(row["name"])
    if name:
        values.setdefault(initials(name), 6)
    return values


def query_key(text):
    if (
        not isinstance(text, str)
        or len(text) > 128
        or not 1 <= len(value := normalize(text)) <= 64
    ):
        raise Problem("invalid_query")
    return value


def distance(a, b):
    """Optimal string alignment with a single edit for an adjacent transposition."""
    if a == b:
        return 0
    previous = list(range(len(b) + 1))
    before = None
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            m = min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and y == a[i - 2]:
                m = min(m, before[j - 2] + 1)
            current.append(m)
        before, previous = previous, current
    return previous[-1]


def score(q, term, kind, priority):
    # @rule 정확히 일치하는 코드, 이름, 접두어를 우선한다. 점수는 검색 순위로만 쓴다.
    if term == q:
        return 1000 - kind, "exact"
    penalty = min(40, max(0, len(term) - len(q)) * 2) + kind
    if priority in (5, 6, 7) and kind == 1:
        penalty += 20
    if priority == 8:
        penalty += 24
    if term.startswith(q):
        return 950 - penalty, "prefix"
    if q in term:
        return 840 - penalty - min(30, term.find(q)), "contains"
    if len(q) < 2 or len(q) > 32 or len(term) < len(q) - 2:
        return None
    target = term
    if len(term) > len(q) and kind in (1, 4, 5, 6) and len(q) >= 3:
        prefix = term[: len(q)]
        if distance(q, prefix) == 1:
            target = prefix
    if len(target) > len(q) + 2:
        return None
    d = distance(q, target)
    if d > (1 if len(q) < 5 else 2):
        return None
    # @edge 한글 한 음절 차이는 초·중·종성 차이로 다시 비교한다. 예) 삼성전쟈, 삼성전자.
    jd = (
        d
        if q.isascii() and target.isascii()
        else distance(
            unicodedata.normalize("NFD", q), unicodedata.normalize("NFD", target)
        )
    )
    if len(q) == 2 and (len(term) < 2 or jd > 1):
        return None
    return 760 - 50 * d - min(80, jd * 12) - penalty, "fuzzy"


def search(db, query, limit=4, asset=None, market=None, exact=False):
    q = query_key(query)
    if not 1 <= limit <= 100:
        raise Problem("invalid_limit")
    base = SQL.replace(
        "/*JOIN*/", "JOIN instrument i ON i.id=t.id" if asset or market else ""
    )
    matches = {}

    def candidates(where, args, order="", n=0):
        filters = ""
        params = [n or max(48, limit * 4), *args]
        if asset:
            filters += f" AND i.asset=?{len(params) + 1}"
            params.append(asset)
        if market:
            filters += f" AND instr(i.venues,?{len(params) + 1})>0"
            params.append("," + market + ",")
        sql = (
            base.replace("/*MATCH*/", where)
            .replace("/*ORDER*/", order)
            .replace("/*FILTER*/", filters)
        )
        for term, idx, kind, priority in db.execute(sql, params):
            hit = score(q, term, kind, priority)
            if hit is None:
                continue
            points, reason = hit
            rank = (-points, priority, kind, idx, term)
            if idx not in matches or rank < matches[idx][0]:
                matches[idx] = (rank, reason)

    candidates(EXACT, [q])

    def enough():
        return sum(rank[1] != 8 for rank, _ in matches.values()) >= limit

    if not exact and not enough():
        candidates(PREFIX, [q, q + "\uffff"], "t.n, ")
    if not exact and not enough() and len(q) >= 2:
        infix = INFIX
        if (
            len(q) >= 3
            and db.execute("PRAGMA user_version").fetchone()[0] == 1
            and db.execute(
                "SELECT 1 FROM pragma_module_list WHERE name='fts5'"
            ).fetchone()
        ):
            # @rule 첫 세 글자로 후보를 찾고 전체 문자열을 다시 비교한다.
            infix += """ AND t.id IN (SELECT rowid FROM fragments WHERE fragments MATCH ('"'||substr(?2,1,3)||'"'))"""
        candidates(infix, [q], "t.n, ")
    if not exact and not enough() and 2 <= len(q) <= 32:
        candidates(
            FUZZY,
            [q[0], q[1], max(2, len(q) - 2), len(q) + 5, q[:2], q[1:3], len(q)],
            FORDER,
            600,
        )
    result = []
    names = set()
    for (negative, priority, kind, idx, _), reason in sorted(matches.values()):
        row = json.loads(
            db.execute("SELECT payload FROM instrument WHERE id=?", (idx,)).fetchone()[
                0
            ]
        )
        if priority == 8 and (kind != 0 or reason != "exact") and row["name"] in names:
            continue
        names.add(row["name"])
        result.append(dict(row, match=reason, matched_by=KINDS[kind], score=-negative))
        if len(result) == limit:
            break
    return result
