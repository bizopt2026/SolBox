"""되돌리기 약속 (2027-01-01): 배포 전 개선을 되돌려 85번 코드로 돌아가도, 새 코드가 쓰던 DB 를 그대로 열고 저장할 수 있어야 한다.
`fixtures/release_85.json` 은 85번(d74783e)이 만드는 표와 칸, 코드 목록이다. 85번으로 돌아갈 일이 없어지면 이 파일과 함께 지운다."""
import json
import sqlite3
from pathlib import Path

import pytest

from app import ontology

OLD = json.loads((Path(__file__).parent / "fixtures" / "release_85.json").read_text(encoding="utf-8"))


@pytest.fixture
def con(app, settings):
    c = sqlite3.connect(settings.db_path)
    yield c
    c.close()


def test_every_old_table_and_column_is_still_there(con):
    for table, columns in OLD["tables"].items():
        now = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
        assert set(columns) <= now, table


def test_new_columns_accept_rows_written_by_the_old_code(con):
    """옛 코드는 새 칸을 모르고 줄을 넣는다: 새 칸은 비어도 되거나 DB 기본값이 있어야 한다."""
    for table, columns in OLD["tables"].items():
        for _, name, _, notnull, default, pk in con.execute(f'PRAGMA table_info("{table}")'):
            assert name in columns or pk or not notnull or default is not None, f"{table}.{name}"


def test_existing_code_lists_have_no_value_the_old_code_does_not_know():
    for key, codes in OLD["codes"].items():
        assert set(ontology.CODE_LISTS[key].items) <= set(codes), key
