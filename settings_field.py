"""Configuration field parsing and translated validation errors."""

from dataclasses import dataclass
import math
import re

from product_field_policy import PRODUCT_FIELD_PARSERS, PRODUCT_FIELD_RULES
from ui_text import tr as _tr


@dataclass(frozen=True)
class Field:
    path: tuple
    label: str
    default: object
    kind: str = "number"
    minimum: float = 0
    maximum: float | None = None

    def parse(self, value):
        if self.kind == "language":
            from ui_text import LANGUAGES

            if value not in LANGUAGES:
                raise ValueError(_tr("言語を一覧から選択してください。"))
            return value
        try:
            if self.kind in ("text", "path"):
                if not isinstance(value, str) or any(c in value for c in ("\0", "\r", "\n")):
                    raise ValueError()
                if self.kind == "path" and '"' in value:
                    raise ValueError()
                return value.strip()
            if self.kind == "bool":
                if type(value) is not bool:
                    raise ValueError()
                return value
            if self.kind in PRODUCT_FIELD_PARSERS:
                return PRODUCT_FIELD_PARSERS[self.kind](value)
            if self.kind == "color":
                value = str(value).strip()
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    raise ValueError()
                return value
            if isinstance(value, bool):
                raise ValueError()
            number = float(value)
            if (
                not math.isfinite(number)
                or number < self.minimum
                or (self.maximum is not None and number > self.maximum)
                or (self.kind == "int" and not number.is_integer())
            ):
                raise ValueError()
            return int(number) if self.kind == "int" else number
        except (ValueError, TypeError, OverflowError):
            if self.kind in ("text", "path"):
                rule = (
                    _tr("改行・引用符を含まないパス")
                    if self.kind == "path"
                    else _tr("改行を含まない文字列")
                )
            elif self.kind == "color":
                rule = _tr("#RRGGBB 形式（例: #909090）")
            elif self.kind == "bool":
                rule = _tr("オンまたはオフ")
            elif self.kind in PRODUCT_FIELD_RULES:
                rule = _tr(PRODUCT_FIELD_RULES[self.kind])
            else:
                rule = _tr("{v0:g}以上", v0=self.minimum) + (
                    _tr("、{v0:g}以下", v0=self.maximum) if self.maximum is not None else ""
                )
                rule += _tr("の整数") if self.kind == "int" else _tr("の数値")
            raise ValueError(
                _tr("「{v0}」は{v1}を指定してください。", v0=_tr(self.label), v1=rule)
            ) from None
