"""공용 기록 저장소: Google Sheets (설정 시) → 실패하면 로컬 SQLite 자동 폴백.

비밀값은 코드에 두지 않는다. 다음 중 하나로만 읽는다.
  - 환경변수 / .env : GSHEET_ID, GOOGLE_SERVICE_ACCOUNT_FILE (서비스 계정 JSON 파일 경로)
  - .streamlit/secrets.toml : [gsheet] id=..., [gcp_service_account] ...
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

COLUMNS = ["saved_at", "inspected_at", "zone", "inspector", "crew", "n_bad", "n_high",
           "max_score", "top3", "bad_items", "tbm_text", "is_demo"]
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "tongro_records.db"


class SQLiteStore:
    name = "로컬 SQLite (폴백)"

    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with sqlite3.connect(self.path) as c:
            c.execute(f"CREATE TABLE IF NOT EXISTS records ({', '.join(col + ' TEXT' for col in COLUMNS)})")

    def append(self, rec: dict):
        with sqlite3.connect(self.path) as c:
            c.execute(f"INSERT INTO records VALUES ({','.join('?' * len(COLUMNS))})",
                      [str(rec.get(k, "")) for k in COLUMNS])

    def append_many(self, recs: list[dict]):
        with sqlite3.connect(self.path) as c:
            c.executemany(f"INSERT INTO records VALUES ({','.join('?' * len(COLUMNS))})",
                          [[str(r.get(k, "")) for k in COLUMNS] for r in recs])

    def read_all(self) -> list[dict]:
        with sqlite3.connect(self.path) as c:
            rows = c.execute("SELECT * FROM records").fetchall()
        return [dict(zip(COLUMNS, r)) for r in rows]

    def clear_demo(self):
        with sqlite3.connect(self.path) as c:
            c.execute("DELETE FROM records WHERE is_demo='True'")


class SheetsStore:
    name = "Google Sheets"

    def __init__(self, sheet_id: str, creds_info: dict):
        import gspread  # 지연 import: 설치·설정이 없으면 폴백

        gc = gspread.service_account_from_dict(creds_info)
        self.ws = gc.open_by_key(sheet_id).sheet1
        if self.ws.row_values(1) != COLUMNS:
            self.ws.update("A1", [COLUMNS])

    def append(self, rec: dict):
        self.ws.append_row([str(rec.get(k, "")) for k in COLUMNS], value_input_option="RAW")

    def append_many(self, recs: list[dict]):  # 데모 14일치를 한 번의 요청으로 (구글 사용량 한도 대비)
        self.ws.append_rows([[str(r.get(k, "")) for k in COLUMNS] for r in recs], value_input_option="RAW")

    def read_all(self) -> list[dict]:
                return self.ws.get_all_records(expected_headers=COLUMNS, numericise_ignore=["all"])
    def clear_demo(self):
        rows = self.ws.get_all_values()
        idx = COLUMNS.index("is_demo")
        for i in range(len(rows), 1, -1):
            if rows[i - 1][idx] == "True":
                self.ws.delete_rows(i)


def _sheet_config(secrets=None):
    sid = os.getenv("GSHEET_ID")
    info = None
    f = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
    if f and Path(f).exists():
        info = json.loads(Path(f).read_text(encoding="utf-8"))
    if secrets is not None:
        try:
            sid = sid or secrets["gsheet"]["id"]
            info = info or dict(secrets["gcp_service_account"])
        except Exception:
            pass
    return sid, info


def get_store(secrets=None):
    """(store, 상태 메시지) 반환. 메시지에는 비밀값을 절대 넣지 않는다."""
    sid, info = _sheet_config(secrets)
    if sid and info:
        try:
            return SheetsStore(sid, info), "Google Sheets 연결됨"
        except Exception as e:  # 네트워크·권한 오류 → 폴백
            return SQLiteStore(), f"Sheets 연결 실패({type(e).__name__}) → 로컬 SQLite로 저장"
    return SQLiteStore(), "Sheets 미설정 → 로컬 SQLite로 저장 (오프라인/데모 모드)"
