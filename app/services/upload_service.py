import csv, io, json, re
from sqlalchemy.orm import Session
from ..models import Dataset, Record

FIELDS = ["domain", "email", "username", "phone", "company", "url", "notes"]
EMAIL_RE = re.compile(r"^[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}$", re.I)
URL_RE = re.compile(r"^https?://", re.I)
DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$", re.I)
PHONE_RE = re.compile(r"^\+?[0-9][0-9\-\s()]{6,}$")

def _clean(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None

def _normalized_record(row):
    out = {field: _clean(row.get(field)) for field in FIELDS}
    if out.get("email") and not out.get("domain") and "@" in out["email"]:
        out["domain"] = out["email"].split("@", 1)[1].lower()
    if out.get("domain"):
        out["domain"] = out["domain"].lower()
    if not any(out.values()):
        return {}
    return out

def _infer_single_value_record(line):
    line = line.strip()
    if not line:
        return {}
    if URL_RE.match(line):
        return {"url": line}
    if EMAIL_RE.match(line):
        return {"email": line, "domain": line.split("@", 1)[1].lower()}
    if DOMAIN_RE.match(line):
        return {"domain": line.lower()}
    if PHONE_RE.match(line):
        return {"phone": line}
    return {"notes": line}

def _try_parse_json_line(line):
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return {}
    return _normalized_record(obj) if isinstance(obj, dict) else {}

def _parse_delimited_line(line):
    for delim in ["|", ",", "\\t", ";", ":"]:
        if delim in line:
            parts = [p.strip() for p in line.split(delim)]
            row = {}
            for idx, value in enumerate(parts[:len(FIELDS)]):
                row[FIELDS[idx]] = value
            return _normalized_record(row)
    return {}

def create_dataset(db: Session, name: str, uploaded_by_telegram_id: int | None = None):
    dataset = Dataset(name=name, source_type="upload", uploaded_by_telegram_id=uploaded_by_telegram_id)
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return dataset

def _add_record(db: Session, dataset: Dataset, row):
    norm = _normalized_record(row)
    if not norm:
        return False
    db.add(Record(
        dataset_id=dataset.id,
        record_type="generic",
        domain=norm.get("domain"),
        email=norm.get("email"),
        username=norm.get("username"),
        phone=norm.get("phone"),
        company=norm.get("company"),
        url=norm.get("url"),
        notes=norm.get("notes"),
        source_name=dataset.name,
        source_type="upload",
    ))
    return True

def import_csv_bytes(db: Session, raw_bytes: bytes, dataset_name: str, uploaded_by_telegram_id: int | None = None):
    dataset = create_dataset(db, dataset_name, uploaded_by_telegram_id)
    reader = csv.DictReader(io.StringIO(raw_bytes.decode("utf-8", errors="ignore")))
    imported = skipped = 0
    for row in reader:
        if _add_record(db, dataset, row):
            imported += 1
        else:
            skipped += 1
    dataset.record_count = imported
    dataset.skipped_count = skipped
    db.commit()
    db.refresh(dataset)
    return dataset

def import_txt_or_jsonl_bytes(db: Session, raw_bytes: bytes, dataset_name: str, uploaded_by_telegram_id: int | None = None):
    dataset = create_dataset(db, dataset_name, uploaded_by_telegram_id)
    imported = skipped = 0
    for raw_line in io.StringIO(raw_bytes.decode("utf-8", errors="ignore")):
        line = raw_line.strip()
        if not line:
            continue
        record = _try_parse_json_line(line) or _parse_delimited_line(line) or _infer_single_value_record(line)
        if _add_record(db, dataset, record):
            imported += 1
        else:
            skipped += 1
    dataset.record_count = imported
    dataset.skipped_count = skipped
    db.commit()
    db.refresh(dataset)
    return dataset

def import_by_filename(db: Session, filename: str, raw_bytes: bytes, dataset_name: str, uploaded_by_telegram_id: int | None = None):
    low = filename.lower()
    if low.endswith(".csv"):
        return import_csv_bytes(db, raw_bytes, dataset_name, uploaded_by_telegram_id)
    if low.endswith(".txt") or low.endswith(".jsonl"):
        return import_txt_or_jsonl_bytes(db, raw_bytes, dataset_name, uploaded_by_telegram_id)
    raise ValueError("Unsupported file format. Use .csv, .txt, or .jsonl")
