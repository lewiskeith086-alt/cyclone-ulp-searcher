# CYCLONE ULP SEARCHER + Drag & Drop Uploader UI

Why you got 0 records before:
the old TXT importer only accepted JSON per line.
This update also accepts:
- CSV with headers
- JSONL
- TXT with email/domain/phone/url one per line
- TXT with comma, pipe, tab, or semicolon-delimited lines

Run:
python -m pip install -r requirements.txt
python -m uvicorn app.api:app --reload --port 8000
python -m app.bot

Open uploader:
http://127.0.0.1:8000/ui
