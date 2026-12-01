"""Declared roles are read from the document introduction before extraction."""

import pytest

from bast_agent.modules.doc_analysis.role_hints import declared_role_names
from tests.fakes.ingest import stage_one

pytestmark = pytest.mark.integration


def test_only_the_introductory_role_table_supplies_document_roles() -> None:
    document = """# معرفی
## ۲. نقش‌ها

| نقش | توضیح |
|---|---|
| درخواست‌کننده | ثبت درخواست |
| مدیر واحد | مدیریت واحد |

# پیگیری
## نقش‌های دخیل

| نقش | توضیح |
|---|---|
| درخواست‌کننده و مدیر واحد | مشاهدهٔ وضعیت |
| بارگذارنده | بارگذاری مدرک |
"""

    blocks = stage_one(document)

    assert declared_role_names(blocks.blocks) == ("درخواست‌کننده", "مدیر واحد")
