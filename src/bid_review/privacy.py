"""담당자 개인정보(이름·전화·이메일) 제거. 이 프로그램은 담당자 정보를 쓰지 않으므로 읽는 즉시 없앤다.

- strip_contact_fields: 나라장터 API 레코드에서 담당 공무원 이름·전화·팩스·이메일 필드를 지운다.
- scrub_text: 문서 텍스트에서 전화·이메일과 '담당자: 홍길동' 같은 이름을 지운다(줄은 남긴다 → 기관명 추출은 그대로).
- drop_contact_lines: 검색 색인용. 연락처가 있는 줄(과 '연락처' 같은 라벨 다음 값 줄)을 통째로 뺀다.
원본 PDF는 바꾸지 않는다.
"""
from __future__ import annotations

import re
from typing import Any

REMOVED = "[개인정보 삭제]"

# 나라장터 응답의 담당자 필드: ntceInsttOfclNm·ntceInsttOfclTelNo·ntceInsttOfclEmailAdrs·exctvNm 등
CONTACT_FIELD = re.compile(r"Ofcl|Email|Emal|TelNo|FaxNo|Mbtl|Phone|ceoNm|exctvNm|^telNo$|^faxNo$", re.IGNORECASE)

EMAIL = re.compile(r"[A-Z0-9._%+-]+\s?@\s?[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
PHONE = re.compile(
    r"(?:\+?82[- .]?)?\(?0\d{1,2}\)?[- .)]?\s?\d{3,4}[- .]\d{4}"   # 02-123-4567, (02) 1234-5678, 010 1234 5678
    r"|(?<!\d)01[016789]\d{7,8}(?!\d)"                           # 01012345678
    r"|(?<![\d-])1[5-8]\d{2}-\d{4}(?![\d-])"                       # 1588-1234 대표번호
)
# 라벨 뒤 사람 이름(2~4자). 기관명처럼 끝나는 말(청·부·과·팀·센터 등)은 이름으로 보지 않는다.
NAME_AFTER_LABEL = re.compile(
    r"((?:담\s*당\s*자|담당관|주무관|성\s*명|작성자|문의)\s*(?:명)?\s*[:：]?\s*)"
    r"([가-힣]{2,4})(?![가-힣])(?<![청부처원과팀실국소단청사교])")
CONTACT_LABEL = re.compile(r"성명|연락처|이메일|전자우편|E-?mail|전화번호|휴대전화|팩스번호|Tel\b|☎|담당자\s*[:：]|문의처\s*[:：]",
                           re.IGNORECASE)


def strip_contact_fields(record: Any) -> Any:
    """dict/list 안의 담당자 필드를 재귀적으로 지운다(원본을 바꾸지 않고 새 객체)."""
    if isinstance(record, dict):
        return {k: strip_contact_fields(v) for k, v in record.items() if not CONTACT_FIELD.search(str(k))}
    if isinstance(record, list):
        return [strip_contact_fields(v) for v in record]
    return record


def scrub_text(text: str) -> str:
    if not text:
        return text
    text = EMAIL.sub(REMOVED, text)
    text = PHONE.sub(REMOVED, text)
    return NAME_AFTER_LABEL.sub(lambda m: m.group(1) + REMOVED, text)


def has_contact(text: str) -> bool:
    return bool(EMAIL.search(text) or PHONE.search(text) or NAME_AFTER_LABEL.search(text))


def drop_contact_lines(text: str) -> tuple[str, int]:
    """검색 색인용: 연락처가 있는 줄, 연락처 라벨 줄과 바로 다음 값 줄을 뺀다. 반환: (남은 텍스트, 뺀 줄 수)."""
    kept: list[str] = []
    removed_rows = 0
    skip_next_value_row = False
    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            skip_next_value_row = False
            continue
        contact = bool(EMAIL.search(line) or PHONE.search(line))
        label = bool(CONTACT_LABEL.search(line))
        if contact or label:
            removed_rows += 1
            skip_next_value_row = label and not contact
            continue
        if skip_next_value_row:
            removed_rows += 1
            skip_next_value_row = False
            continue
        kept.append(scrub_text(line))  # 라벨 없이 이름만 남은 경우까지 한 번 더
    return "\n".join(kept), removed_rows
