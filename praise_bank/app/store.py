"""칭찬통장 저장소.

통장 방식: 잔액을 직접 고치지 않고 ledger(거래 내역)에 한 줄씩 쌓은 뒤 합산한다.
연습 모드의 기록은 practice=1 로 따로 쌓여 진짜 점수와 섞이지 않는다.
칭찬 항목(reasons)은 규칙이므로 두 모드가 함께 쓴다.
"""
import datetime
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  points     INTEGER NOT NULL,          -- +받음 / -씀
  kind       TEXT    NOT NULL,          -- give | request | exchange
  reason     TEXT    NOT NULL,
  actor      TEXT    NOT NULL,          -- 처리한 사람(member id)
  ref_id     INTEGER,                   -- requests.id (있을 때)
  created_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_child ON ledger(practice, child, id);

CREATE TABLE IF NOT EXISTS requests(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  practice   INTEGER NOT NULL DEFAULT 0,
  child      TEXT    NOT NULL,
  kind       TEXT    NOT NULL,          -- points(점수 요청) | exchange(환전 신청)
  points     INTEGER NOT NULL,
  reason     TEXT    NOT NULL DEFAULT '',
  status     TEXT    NOT NULL DEFAULT 'pending',  -- pending | approved | rejected | cancelled
  note       TEXT    NOT NULL DEFAULT '',
  decided_by TEXT,
  created_at TEXT    NOT NULL,
  decided_at TEXT,
  source     TEXT    NOT NULL DEFAULT ''   -- preset(칭찬 단추로 보냄) | custom(직접 써서 보냄)
);
CREATE INDEX IF NOT EXISTS requests_status ON requests(practice, status, id);

CREATE TABLE IF NOT EXISTS reasons(
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  label  TEXT    NOT NULL,
  points INTEGER NOT NULL,
  emoji  TEXT    NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  sort   INTEGER NOT NULL DEFAULT 0     -- 화면에 보이는 순서 (작을수록 위)
);
"""

# 처음 한 번만 들어가는 예시. 진짜 항목은 가족회의에서 정해 화면에서 바꾼다.
SEED_REASONS = [
    ("아침에 잘 일어남", 1, ""),
    ("숙제", 1, ""),
    ("엄마 아빠 돕기", 1, ""),
]

MAX_POINTS = 100      # 한 번에 주거나 요청할 수 있는 최대 점수
MAX_REASON = 60       # 이유 글자 수
PRESET_WAIT = 60      # 칭찬 단추로 보내기: 한 번 보내면 이만큼(초) 기다린다
CUSTOM_WAIT = 30 * 60 # 직접 써서 보내기: 한 번 보내면 이만큼(초) 기다린다
MAX_PENDING = 10      # 아이 한 명이 쌓아 둘 수 있는 대기 요청 수


class RuleError(Exception):
    """규칙에 어긋난 요청. 메시지는 화면에 그대로 보여 준다."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def wait_text(seconds):
    """남은 시간을 아이가 읽기 쉬운 말로. 예: 45초, 12분 30초"""
    seconds = max(1, int(seconds))
    minutes, rest = divmod(seconds, 60)
    if not minutes:
        return f"{rest}초"
    return f"{minutes}분" + (f" {rest}초" if rest else "")


def _int(value, what="점수"):
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuleError(f"{what}는 숫자여야 해요.")
    return value


def _text(value, what, required=True):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RuleError(f"{what}를 글자로 적어 주세요.")
    value = " ".join(value.split())
    if required and not value:
        raise RuleError(f"{what}를 적어 주세요.")
    if len(value) > MAX_REASON:
        raise RuleError(f"{what}는 {MAX_REASON}자까지 쓸 수 있어요.")
    return value


class Store:
    def __init__(self, path, practice=False, preset_wait=PRESET_WAIT, custom_wait=CUSTOM_WAIT):
        self.practice = 1 if practice else 0
        self.waits = {"preset": max(0, int(preset_wait)), "custom": max(0, int(custom_wait))}
        self.clock = lambda: datetime.datetime.now(datetime.timezone.utc)   # 검사에서 시계를 바꿔 끼울 수 있게
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        # 예전 버전의 표에는 순서 칸이 없다. 있던 항목은 만든 순서 그대로 둔다.
        columns = [r["name"] for r in self.db.execute("PRAGMA table_info(reasons)")]
        if "source" not in [r["name"] for r in self.db.execute("PRAGMA table_info(requests)")]:
            self.db.execute("ALTER TABLE requests ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        if "sort" not in columns:
            self.db.execute("ALTER TABLE reasons ADD COLUMN sort INTEGER NOT NULL DEFAULT 0")
        with self._tx():
            # 예전 버전이 넣어 둔 항목 이름 끝의 "(예시)" 꼬리표를 뗀다.
            self.db.execute(
                "UPDATE reasons SET label = TRIM(REPLACE(label, '(예시)', '')) WHERE label LIKE '%(예시)%'"
            )
            # 예전에는 돈으로 바꾼 줄에 "환전"이라고 적었다. 쉬운 말로 맞춘다.
            self.db.execute("UPDATE ledger SET reason='돈으로 바꿈' WHERE kind='exchange' AND reason='환전'")
            if self.db.execute("SELECT COUNT(*) FROM reasons").fetchone()[0] == 0:
                self.db.executemany(
                    "INSERT INTO reasons(label, points, emoji) VALUES (?,?,?)", SEED_REASONS
                )
            self.db.execute("UPDATE reasons SET sort = id WHERE sort = 0")

    # -- 내부 도구 ---------------------------------------------------------
    def _tx(self):
        store = self

        class _Tx:
            def __enter__(self):
                store.lock.acquire()
                store.db.execute("BEGIN IMMEDIATE")

            def __exit__(self, exc_type, exc, tb):
                try:
                    store.db.execute("ROLLBACK" if exc_type else "COMMIT")
                finally:
                    store.lock.release()
                return False

        return _Tx()

    def _rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchone()[0]

    # -- 조회 ---------------------------------------------------------------
    def balance(self, child):
        return self._one(
            "SELECT COALESCE(SUM(points),0) FROM ledger WHERE practice=? AND child=?",
            (self.practice, child),
        )

    def reserved(self, child):
        """환전 신청해 두고 아직 받지 않은 점수."""
        return self._one(
            "SELECT COALESCE(SUM(points),0) FROM requests "
            "WHERE practice=? AND child=? AND kind='exchange' AND status='pending'",
            (self.practice, child),
        )

    def history(self, child=None, limit=50):
        sql = "SELECT id, child, points, kind, reason, actor, created_at FROM ledger WHERE practice=?"
        args = [self.practice]
        if child:
            sql += " AND child=?"
            args.append(child)
        return self._rows(sql + " ORDER BY id DESC LIMIT ?", args + [limit])

    def pending(self, child=None):
        sql = (
            "SELECT id, child, kind, points, reason, created_at FROM requests "
            "WHERE practice=? AND status='pending'"
        )
        args = [self.practice]
        if child:
            sql += " AND child=?"
            args.append(child)
        return self._rows(sql + " ORDER BY id", args)

    def recent_decisions(self, child, limit=5):
        """아이 화면용: 최근에 승인/거절된 내 요청."""
        return self._rows(
            "SELECT id, kind, points, reason, status, note, decided_at FROM requests "
            "WHERE practice=? AND child=? AND status IN ('approved','rejected') "
            "ORDER BY decided_at DESC, id DESC LIMIT ?",
            (self.practice, child, limit),
        )

    def reasons(self):
        return self._rows("SELECT id, label, points, emoji FROM reasons WHERE active=1 ORDER BY sort, id")

    # -- 점수 주기 (부모) ----------------------------------------------------
    def give(self, child, points, reason, actor, allow_minus=False):
        points = _int(points)
        reason = _text(reason, "이유")
        if points == 0 or abs(points) > MAX_POINTS:
            raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 줄 수 있어요.")
        if points < 0 and not allow_minus:
            raise RuleError("점수를 깎는 기능은 꺼져 있어요.")
        with self._tx():
            self.db.execute(
                "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, points, "give", reason, actor, _now()),
            )
            return self.balance(child)

    def give_presets(self, child, reason_ids, actor):
        """칭찬 단추를 골라서 주기. 고른 단추 하나마다 내역 한 줄이 된다. 준 것들을 돌려준다."""
        if not isinstance(reason_ids, list) or not reason_ids:
            raise RuleError("칭찬 단추를 하나 이상 골라 주세요.")
        ids = [_int(i, "번호") for i in reason_ids]
        if len(set(ids)) != len(ids):
            raise RuleError("같은 단추는 한 번만 고를 수 있어요.")
        with self._tx():
            known = {r["id"]: r for r in self.reasons()}
            if any(i not in known for i in ids):
                raise RuleError("없어진 단추가 있어요. 다시 골라 주세요.")
            given, now = [], _now()
            for i in ids:
                r = known[i]
                self.db.execute(
                    "INSERT INTO ledger(practice, child, points, kind, reason, actor, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (self.practice, child, r["points"], "give", r["label"], actor, now),
                )
                given.append({"points": r["points"], "reason": r["label"], "balance": self.balance(child)})
            return given

    # -- 요청 (아이) ---------------------------------------------------------
    def cooldown(self, child):
        """다시 보낼 수 있을 때까지 남은 시간(초). 지운(안 보낼래요) 것도 보낸 것으로 센다."""
        left = {}
        for source, wait in self.waits.items():
            last = self.db.execute(
                "SELECT MAX(created_at) FROM requests WHERE practice=? AND child=? AND kind='points' AND source=?",
                (self.practice, child, source),
            ).fetchone()[0]
            remain = 0
            if last and wait:
                passed = (self.clock() - datetime.datetime.fromisoformat(last)).total_seconds()
                remain = max(0, int(wait - passed + 0.999))
            left[source] = remain
        return left

    def _stamp(self):
        return self.clock().isoformat(timespec="seconds")

    def create_preset_requests(self, child, reason_ids):
        """칭찬 단추를 골라서 보내기. 고른 단추 하나마다 요청 한 건이 된다."""
        if not isinstance(reason_ids, list) or not reason_ids:
            raise RuleError("칭찬 단추를 하나 이상 골라 주세요.")
        ids = [_int(i, "번호") for i in reason_ids]
        if len(set(ids)) != len(ids):
            raise RuleError("같은 단추는 한 번만 고를 수 있어요.")
        with self._tx():
            known = {r["id"]: r for r in self.reasons()}
            if any(i not in known for i in ids):
                raise RuleError("없어진 단추가 있어요. 다시 골라 주세요.")
            remain = self.cooldown(child)["preset"]
            if remain:
                raise RuleError(f"방금 보냈어요. {wait_text(remain)} 뒤에 또 보낼 수 있어요.")
            room = MAX_PENDING - len(self.pending(child))
            if room <= 0:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            if len(ids) > room:
                raise RuleError(f"지금은 {room}개까지만 보낼 수 있어요. 엄마 아빠 답을 먼저 기다려요.")
            made, now = [], self._stamp()
            for i in ids:
                r = known[i]
                cur = self.db.execute(
                    "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (self.practice, child, "points", r["points"], r["label"], now, "preset"),
                )
                made.append({"id": cur.lastrowid, "child": child, "kind": "points",
                             "points": r["points"], "reason": r["label"]})
            return made

    def create_request(self, child, kind, points, reason=""):
        points = _int(points)
        if kind not in ("points", "exchange"):
            raise RuleError("무슨 말인지 모르겠어요.")
        with self._tx():
            if len(self.pending(child)) >= MAX_PENDING:
                raise RuleError("보낸 게 너무 많아요. 엄마 아빠 답을 먼저 기다려요.")
            if kind == "points":
                reason = _text(reason, "이유")
                if not 1 <= points <= MAX_POINTS:
                    raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 달라고 할 수 있어요.")
                remain = self.cooldown(child)["custom"]
                if remain:
                    raise RuleError(f"직접 쓰는 건 30분에 한 번이에요. {wait_text(remain)} 뒤에 또 보낼 수 있어요."
                                    if self.waits["custom"] == CUSTOM_WAIT else
                                    f"방금 보냈어요. {wait_text(remain)} 뒤에 또 보낼 수 있어요.")
            else:
                reason = ""
                available = self.balance(child) - self.reserved(child)
                if points < 1:
                    raise RuleError("1점부터 돈으로 바꿀 수 있어요.")
                if points > available:
                    raise RuleError(f"지금 돈으로 바꿀 수 있는 점수는 {max(available, 0)}점이에요.")
            cur = self.db.execute(
                "INSERT INTO requests(practice, child, kind, points, reason, created_at, source) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.practice, child, kind, points, reason, self._stamp(), "custom" if kind == "points" else ""),
            )
            return {"id": cur.lastrowid, "child": child, "kind": kind, "points": points, "reason": reason}

    def cancel_request(self, req_id, child):
        with self._tx():
            cur = self.db.execute(
                "UPDATE requests SET status='cancelled', decided_at=? "
                "WHERE id=? AND practice=? AND child=? AND status='pending'",
                (_now(), _int(req_id, "번호"), self.practice, child),
            )
            if cur.rowcount == 0:
                raise RuleError("지울 수 있는 게 없어요.")

    # -- 승인/거절 (부모) ----------------------------------------------------
    def decide(self, req_id, approve, actor, note=""):
        note = _text(note, "메모", required=False)
        with self._tx():
            row = self.db.execute(
                "SELECT * FROM requests WHERE id=? AND practice=? AND status='pending'",
                (_int(req_id, "번호"), self.practice),
            ).fetchone()
            if row is None:
                raise RuleError("벌써 답했거나 없는 거예요.")
            req = dict(row)
            if approve:
                if req["kind"] == "points":
                    delta, kind, reason = req["points"], "request", req["reason"]
                else:
                    if self.balance(req["child"]) < req["points"]:
                        raise RuleError("점수가 모자라서 돈으로 바꿀 수 없어요.")
                    delta, kind, reason = -req["points"], "exchange", "돈으로 바꿈"
                self.db.execute(
                    "INSERT INTO ledger(practice, child, points, kind, reason, actor, ref_id, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (self.practice, req["child"], delta, kind, reason, actor, req["id"], _now()),
                )
            self.db.execute(
                "UPDATE requests SET status=?, note=?, decided_by=?, decided_at=? WHERE id=?",
                ("approved" if approve else "rejected", note, actor, _now(), req["id"]),
            )
            req["approved"] = bool(approve)
            req["note"] = note
            req["balance"] = self.balance(req["child"])
            return req

    # -- 칭찬 항목 (부모) ----------------------------------------------------
    def _reason_fields(self, label, points, emoji):
        label = _text(label, "단추 이름")
        points = _int(points)
        emoji = _text(emoji, "그림", required=False)[:8]
        if not 1 <= points <= MAX_POINTS:
            raise RuleError(f"점수는 1점부터 {MAX_POINTS}점까지 정할 수 있어요.")
        return label, points, emoji

    def add_reason(self, label, points, emoji=""):
        label, points, emoji = self._reason_fields(label, points, emoji)
        with self._tx():
            last = self.db.execute("SELECT COALESCE(MAX(sort),0) FROM reasons").fetchone()[0]
            self.db.execute(
                "INSERT INTO reasons(label, points, emoji, sort) VALUES (?,?,?,?)",
                (label, points, emoji, last + 1),
            )

    def update_reason(self, reason_id, label, points, emoji=""):
        """항목의 이름·점수·그림을 고친다. 이미 준 점수의 내역은 바뀌지 않는다."""
        reason_id = _int(reason_id, "번호")
        label, points, emoji = self._reason_fields(label, points, emoji)
        with self._tx():
            cur = self.db.execute(
                "UPDATE reasons SET label=?, points=?, emoji=? WHERE id=? AND active=1",
                (label, points, emoji, reason_id),
            )
            if cur.rowcount == 0:
                raise RuleError("그 단추를 찾지 못했어요.")

    def move_reason(self, reason_id, direction):
        """항목을 한 칸 위(up)나 아래(down)로 옮긴다. 맨 끝에서는 그대로 둔다."""
        reason_id = _int(reason_id, "번호")
        if direction not in ("up", "down"):
            raise RuleError("위나 아래로만 옮길 수 있어요.")
        with self._tx():
            ids = [r["id"] for r in self.db.execute(
                "SELECT id FROM reasons WHERE active=1 ORDER BY sort, id")]
            if reason_id not in ids:
                raise RuleError("그 단추를 찾지 못했어요.")
            here = ids.index(reason_id)
            there = here - 1 if direction == "up" else here + 1
            if 0 <= there < len(ids):
                ids[here], ids[there] = ids[there], ids[here]
            self.db.executemany(
                "UPDATE reasons SET sort=? WHERE id=?", [(n, rid) for n, rid in enumerate(ids, 1)]
            )

    def delete_reason(self, reason_id):
        with self._tx():
            self.db.execute("UPDATE reasons SET active=0 WHERE id=?", (_int(reason_id, "번호"),))

    # -- 연습 기록 지우기 ----------------------------------------------------
    def clear_practice(self):
        if not self.practice:
            raise RuleError("연습 모드에서만 지울 수 있어요.")
        with self._tx():
            self.db.execute("DELETE FROM ledger WHERE practice=1")
            self.db.execute("DELETE FROM requests WHERE practice=1")
