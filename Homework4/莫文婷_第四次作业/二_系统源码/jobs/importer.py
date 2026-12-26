"""Stream records under the local catalog contract."""
from contextlib import closing, ExitStack
import csv
from datetime import datetime, timedelta
import hashlib
import io
from itertools import chain, islice
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from db import conn
from jobs import catalog


def _contract(dataset_id, contract_path=None):
    if contract_path:
        try:
            data = json.loads(Path(contract_path).read_text("utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"契约 JSON 解析失败：{exc}") from None
        return data.get("import", data)
    item = next((i for i in catalog.load() if i["id"] == dataset_id), None)
    if not item:
        raise ValueError(f"未找到数据集 {dataset_id}")
    spec = item.get("import")
    if not spec:
        raise ValueError(f"数据集 {dataset_id} 没有接入契约")
    return spec


def _identifier(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError(f"无效表名或列名 {name}")
    return f'"{name}"'


def _convert(row, spec):
    for name in spec["required"]:
        if row.get(name) is None or not str(row[name]).strip():
            raise ValueError(f"必填列 {name} 为空")
    values = {target: row.get(source) for target, source in spec["mapping"].items()}
    for name, kind in spec["types"].items():
        try:
            value = values[name]
            if kind == "int" and isinstance(value, float) and not value.is_integer():
                raise ValueError
            values[name] = {"float": float, "int": int}[kind](value)
        except (ValueError, TypeError, OverflowError):
            raise ValueError(f"列 {name} 无法解析为 {kind}") from None
    for name, (lo, hi) in spec["ranges"].items():
        if not lo <= values[name] <= hi:
            raise ValueError(f"列 {name} 超出范围 [{lo}, {hi}]")
    return values


class _Record(dict):
    """Source fields only. Keep the physical CSV line outside the mapping."""


def _records(stream, spec, url=None):
    fmt = spec.get("format", "csv")
    if not isinstance(stream.read(0), str):
        stream = io.TextIOWrapper(stream, encoding=spec.get("encoding", "utf-8-sig"), newline="")
    try:
        if fmt == "csv":
            reader = csv.DictReader(stream)
            header = reader.fieldnames or []
            missing = [name for name in spec["required"] if name not in header]
            if missing:
                raise ValueError("CSV 表头缺少必填列 " + "、".join(missing))
            if len(set(header)) != len(header):
                raise ValueError("CSV 表头有重复列")
            for fields in reader:
                row = _Record(fields)
                row.line_no = reader.line_num
                yield row
            return
        if fmt == "json":
            rows = json.load(stream)
            if spec.get("json_path"):
                for key in spec["json_path"].split("."):
                    if not isinstance(rows, dict) or key not in rows:
                        raise ValueError("找不到 JSON 路径 " + spec["json_path"])
                    rows = rows[key]
            if not isinstance(rows, list):
                raise ValueError("JSON 记录必须为数组")
        elif fmt == "ndjson":
            rows = (json.loads(line) for line in stream if line.strip())
        else:
            raise ValueError("不支持的接入格式")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("JSON 每条记录必须是对象")
            yield row
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(f"{fmt} 数据解析失败：{exc}") from None


def _pull(spec, url, cursor_value, page):
    if urllib.parse.urlsplit(url).scheme not in ("http", "https") or spec.get("method", "GET") != "GET":
        raise ValueError("仅支持 HTTP/HTTPS GET")
    base, fragment, tail = url.partition("#")
    parts = []
    if cursor_value is not None:
        value = urllib.parse.quote(cursor_value, safe=":")
        parts.append(spec["cursor"]["template"].replace("{cursor}", value))
    pg = spec.get("pagination")
    if pg:
        if bool(pg.get("page_param")) == bool(pg.get("offset_param")):
            raise ValueError("分页须指定 page_param 或 offset_param 之一")
        size = pg.get("size", 1000)
        name = pg.get("page_param") or pg["offset_param"]
        parts.append(urllib.parse.urlencode({name: page if pg.get("page_param") else (page-1)*size,
                                             "size": size}))
    if parts:
        base += ("&" if "?" in base else "?") + "&".join(parts)
    request = urllib.request.Request(base + fragment + tail, headers=spec.get("headers", {}))
    try:
        with urllib.request.urlopen(request, timeout=spec.get("timeout", 20)) as response:
            status = getattr(response, "status", 200)
            if not 200 <= status < 300:
                raise ValueError(f"HTTP 拉取失败，状态码 {status}")
            return response.read(), getattr(response, "headers", {})
    except urllib.error.HTTPError as exc:
        raise ValueError(f"HTTP 拉取失败，状态码 {exc.code}") from None
    except OSError as exc:
        raise ValueError(f"网络拉取失败：{exc}") from None


def _readonly():
    return closing(sqlite3.connect(Path(conn.DATABASE).resolve().as_uri() + "?mode=ro", uri=True))


def _cursor(db, dataset_id):
    row = db.execute("SELECT cursor_value FROM pull_cursors WHERE ds=? AND dataset_id=?",
                     (conn.DS, dataset_id)).fetchone()
    return row[0] if row else None


def _fetch(spec, url, cursor, limit, spool):
    # Stage pages outside the write transaction. A failed page discards the whole batch.
    pg = spec.get("pagination") or {}
    size, pages = pg.get("size", 1000), pg.get("max_pages", 50) if pg else 1
    if any(type(n) is not int or n < 1 for n in (size, pages)):
        raise ValueError("分页大小与页数必须为正整数")
    digest = hashlib.sha256()
    total = 0
    for page in range(1, pages + 1):
        if limit is not None and total >= limit:
            break
        body, _ = _pull(spec, url, cursor, page)
        digest.update(body)
        count = 0
        for row in _records(io.BytesIO(body), spec, url):
            total += 1
            count += 1
            spool.write(json.dumps([getattr(row, "line_no", total), row]) + "\n")
            if total == limit:
                break
        if count < size:
            break
    spool.seek(0)
    return digest.hexdigest()


def _target(db, table, spec, dry):
    info = db.execute(f"PRAGMA table_info({table})").fetchall()
    if info:
        return {r[1] for r in info}, {r[1] for r in info if r[5]}, True
    if spec.get("auto_create") is not True:
        raise ValueError("目标表不存在，未开启自动建表")
    schema = spec.get("schema")
    if not schema or not schema.get("columns"):
        raise ValueError("自动建表缺少 schema 或列定义")
    types = {}
    for col in schema["columns"]:
        name, kind = col["name"], col["type"]
        _identifier(name)
        if kind not in ("TEXT", "INTEGER", "REAL") or name in types:
            raise ValueError(f"列类型不允许或列名重复：{name} {kind}")
        types[name] = kind
    standard = {"ds", "snapshot_at"}
    for name in ("ds", "snapshot_at"):
        if types.setdefault(name, "TEXT") != "TEXT":
            raise ValueError("ds 与 snapshot_at 必须为 TEXT")
    pk = schema.get("primary_key", [])
    if not standard <= set(pk) <= types.keys() or len(set(pk)) != len(pk):
        raise ValueError("主键必须包含 ds 和 snapshot_at 且各列有效")
    definitions = [_identifier(k) + " " + v + (" NOT NULL" if k in standard else "")
                   for k, v in types.items()]
    definitions.append("PRIMARY KEY(" + ",".join(map(_identifier, pk)) + ")")
    if not dry:
        db.execute(f"CREATE TABLE {table} (" + ",".join(definitions) + ")")
    return set(types), set(pk), not dry


def run(dataset_id="chicago_crime", path=None, snapshot_at=None,
        limit=None, dry_run=False, publish=False, contract_path=None, url=None):
    start = time.perf_counter()
    spec = {"format": "csv", "encoding": "utf-8-sig", "types": {}, "ranges": {},
            "defaults": {}, **_contract(dataset_id, contract_path)}
    url = spec.get("url") if url is None else url
    if not url and not path:
        raise ValueError("请指定 --file 本地文件或数据源 URL")
    if not url:
        spec.pop("cursor", None)
    if limit is not None and limit < 0:
        raise ValueError("limit 不能为负数")
    started = conn.stamp()
    version = started if snapshot_at is None else snapshot_at
    try:
        parsed = datetime.fromisoformat(version)
        if parsed.tzinfo or conn.stamp(parsed) != version:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("快照时间格式应为 YYYY-MM-DDTHH:MM:SS") from None
    note = "published" if publish else "staging"
    batch_id = None if dry_run else uuid.uuid4().hex
    cursor = None
    with ExitStack() as stack:
        if url:
            if spec.get("cursor"):
                with _readonly() as db:
                    cursor = _cursor(db, dataset_id)
            spool = stack.enter_context(tempfile.TemporaryFile(mode="w+", encoding="utf8"))
            digest = _fetch(spec, url, cursor, limit, spool)
            reader = map(json.loads, spool)
            filename = None
        else:
            path = Path(path)
            filename = path.name
            stream = stack.enter_context(path.open(encoding=spec["encoding"], newline=""))
            records = _records(stream, spec)
            # Validate the header even with --limit 0 and before taking a write lock.
            if spec["format"] == "csv":
                records = chain(list(islice(records, 1)), records)
            reader = ((getattr(row, "line_no", i), row) for i, row in enumerate(records, 1))
            digest = None
            if not dry_run:
                with path.open("rb") as raw:
                    digest = hashlib.file_digest(raw, "sha256").hexdigest()
        db = stack.enter_context(_readonly() if dry_run else conn.write())
        if dry_run:
            db.execute("BEGIN")
        if spec.get("cursor") and _cursor(db, dataset_id) != cursor:
            raise ValueError("同步期间游标已更新，请重试")
        if snapshot_at is None and url:
            while db.execute("SELECT 1 FROM snapshots WHERE snapshot_at=?", (version,)).fetchone():
                parsed += timedelta(seconds=1)
                version = conn.stamp(parsed)
        result = _load(db, reader, spec, dataset_id, filename, digest, version,
                       limit, note, batch_id, started)
        result.update(source=spec["format"], url="有" if url else "无",
                      cursor=_cursor(db, dataset_id) if spec.get("cursor") else None)
    result["elapsed"] = round(time.perf_counter() - start, 3)
    return result


def _load(db, reader, spec, dataset_id, filename, digest, version,
          limit, note, batch_id, started):
    dry = batch_id is None
    ds = conn.DS
    table = _identifier(spec["write_to"])
    keys = spec["dedupe_on"]
    columns = ["ds", "snapshot_at", *spec["mapping"]]
    defaults = {k: v for k, v in spec["defaults"].items() if k not in columns}
    columns.extend(defaults)
    names = ",".join(map(_identifier, columns))
    sql = f"INSERT INTO {table}({names}) VALUES({','.join('?' for _ in columns)}) ON CONFLICT DO NOTHING"
    fields, primary, exists = _target(db, table, spec, dry)
    if not set(columns) <= fields or len(set(columns)) != len(columns):
        raise ValueError("接入契约与目标表列不匹配")
    if primary != {"ds", "snapshot_at", *keys}:
        raise ValueError("去重列与目标表主键不匹配")
    existing = db.execute("SELECT note FROM snapshots WHERE snapshot_at=?", (version,)).fetchone()
    if existing and existing[0] not in ("staging", note):
        raise ValueError("该快照已发布或正在加载，请指定新的快照时间")
    where = f" FROM {table} WHERE ds=? AND snapshot_at=?"
    params = (ds, version)
    before = db.execute("SELECT count(*)" + where, params).fetchone()[0] if exists else 0
    if existing and not before:
        raise ValueError("该快照已由其他命名空间或目标表占用，请指定新的快照时间")
    seen = set()
    # A limited dry run should not materialize an entire existing snapshot.
    lookup = "SELECT 1" + where + "".join(f" AND {_identifier(k)}=?" for k in keys)

    if not dry:
        db.execute("""INSERT INTO import_batches(batch_id,ds,dataset_id,source_file,file_sha256,
            snapshot_at,rows_read,rows_imported,rows_duplicate,rows_rejected,started_at,status)
            VALUES(?,?,?,?,?,?,0,0,0,0,?,'running')""",
            (batch_id, ds, dataset_id, filename, digest, version, started))

    read = rejected = imported = 0
    rejects, pending = [], []
    cursor = spec.get("cursor")
    maximum = None
    for line_no, row in islice(reader, limit):
        read += 1
        try:
            values = _convert(row, spec)
        except ValueError as exc:
            rejected += 1
            if len(rejects) < 500:
                rejects.append(dict(line_no=line_no, reason=str(exc),
                                    raw=json.dumps(row, ensure_ascii=False)))
            continue
        if dry:
            key = tuple(values[k] if k in values else defaults[k] for k in keys)
            if key not in seen:
                seen.add(key)
                if not before or db.execute(lookup, (*params, *key)).fetchone() is None:
                    imported += 1
            continue
        if read - rejected == 1:
            db.execute("INSERT OR IGNORE INTO datasets(ds,kind,provenance) VALUES(?,?,?)",
                       (ds, dataset_id, json.dumps({"dataset_id": dataset_id})))
            # Existing schema requires n_rows > 0 and globally unique source_digest.
            identity = json.dumps([ds, dataset_id, version, digest]).encode()
            db.execute("""INSERT OR IGNORE INTO snapshots(snapshot_at,source_digest,n_rows,note)
                          VALUES(?,?,1,?)""", (version, hashlib.sha256(identity).hexdigest(), note))
        record = (*params, *values.values(), *defaults.values())
        if cursor:
            # Per-statement rowcount distinguishes conflicts even within this page.
            if db.execute(sql, record).rowcount:
                field = cursor["field"]
                value = row.get(field, values.get(field))
                if value is not None:
                    maximum = max(maximum or "", str(value))
            continue
        pending.append(record)
        if len(pending) == 5000:
            db.executemany(sql, pending)
            pending.clear()
    if not dry:
        if pending:
            db.executemany(sql, pending)
        total = db.execute("SELECT count(*)" + where, params).fetchone()[0]
        imported = total - before
        if imported and maximum is not None:
            db.execute("""INSERT INTO pull_cursors VALUES(?,?,?,?,?)
                          ON CONFLICT(ds,dataset_id) DO UPDATE SET
                          cursor_field=excluded.cursor_field,cursor_value=excluded.cursor_value,
                          updated_at=excluded.updated_at""",
                       (ds, dataset_id, cursor["field"], maximum, conn.stamp()))
        if total and read > rejected:
            db.execute("UPDATE snapshots SET n_rows=?,note=? WHERE snapshot_at=?",
                       (total, note, version))
        db.executemany("INSERT INTO import_rejects(batch_id,line_no,reason,raw) VALUES(?,?,?,?)",
                       ((batch_id, r["line_no"], r["reason"], r["raw"]) for r in rejects))
    duplicate = read - rejected - imported
    status = "empty" if read and not imported else "ok"
    if not dry:
        db.execute("""UPDATE import_batches SET finished_at=?, status=?, rows_read=?,
            rows_imported=?, rows_duplicate=?, rows_rejected=?, detail=? WHERE batch_id=?""",
            (conn.stamp(), status, read, imported, duplicate, rejected,
             json.dumps({"note": note, "write_to": spec["write_to"], "limit": limit,
                         "format": spec["format"], "line_no": "CSV 行号" if spec["format"] == "csv" else "记录序号（从 1 起）"}), batch_id))
    return dict(dataset_id=dataset_id, write_to=spec["write_to"], snapshot_at=version,
                note=note, dry_run=dry, rows_read=read, rows_imported=imported,
                rows_duplicate=duplicate, rows_rejected=rejected, batch_id=batch_id,
                rejects=rejects[:5], status=status)
