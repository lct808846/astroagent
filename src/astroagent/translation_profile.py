"""Account-scoped translation preferences and validated personal terminology."""

import csv
import io
import re
import threading
import unicodedata
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from astroagent.errors import ServiceError
from astroagent.pdf_translation import Language, PdfTerm, save

_LOCK = threading.RLock()
BUILTINS = (
    ("proper motion", "自行"),
    ("tidal radius", "潮汐半径"),
    ("binary cluster", "双星团"),
    ("open cluster", "疏散星团"),
    ("globular cluster", "球状星团"),
    ("radial velocity", "视向速度"),
    ("parallax", "视差"),
    ("redshift", "红移"),
    ("distance modulus", "距离模数"),
    ("main sequence", "主序"),
    ("stellar mass", "恒星质量"),
    ("light curve", "光变曲线"),
    ("right ascension", "赤经"),
    ("declination", "赤纬"),
    ("extinction", "消光"),
    ("effective temperature", "有效温度"),
    ("black hole", "黑洞"),
    ("angular momentum", "角动量"),
    ("gravitational wave", "引力波"),
    ("velocity dispersion", "速度弥散"),
    ("standard deviation", "标准差"),
    ("confidence interval", "置信区间"),
    ("likelihood", "似然"),
    ("posterior distribution", "后验分布"),
    ("covariance", "协方差"),
    ("maximum likelihood estimation", "极大似然估计"),
    ("variance", "方差"),
)


def invalid(message):
    return ServiceError(422, "translation_invalid", message)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Term(Input):
    target: Language
    source: str = Field(min_length=1, max_length=80)
    translation: str = Field(min_length=1, max_length=80)

    @field_validator("source", "translation")
    @classmethod
    def plain_text(cls, value):
        if re.search(r"[\x00-\x1f\x7f]|^[=+@-]|__PDF", value, re.I):
            raise ValueError("非法术语或公式")
        return value

    @property
    def key(self):
        return self.target, unicodedata.normalize("NFKC", self.source).casefold()


class Profile(Input):
    revision: int = 0
    model: str = ""
    target: Language = "zh"
    auto: bool | None = None
    bilingual: bool = True
    terms: list[Term] = Field(default_factory=list, max_length=1000)

    def glossary(self, target, local=()):
        terms = [PdfTerm(en=en, zh=zh) for en, zh in BUILTINS]
        terms.extend(local)
        for term in self.terms:
            if term.target == target:
                en, zh = (
                    (term.source, term.translation)
                    if target == "zh"
                    else (term.translation, term.source)
                )
                terms.append(PdfTerm(en=en, zh=zh))
        return terms


class Change(Input):
    revision: int = Field(ge=0)
    model: str | None = Field(None, max_length=256)
    target: Language | None = None
    auto: bool | None = None
    bilingual: bool | None = None
    add: list[Term] = Field(default_factory=list, max_length=1000)
    remove: Term | None = None
    csv_text: str | None = Field(None, max_length=256000)


def read(repo):
    path = Path(repo.settings.data_dir) / "translation-profile.json"
    profile = Profile.model_validate_json(path.read_bytes()) if path.exists() else Profile()
    if profile.auto is None and hasattr(repo, "connection"):
        from astroagent.api.workspace_preferences import load_defaults

        existing = load_defaults(SimpleNamespace(repository=repo)).values.get("autoTranslate")
        if existing in {"on", "off"}:
            profile.auto = existing == "on"
    return profile


def parse_terms(text, target):
    terms = []
    try:
        for line in text.lstrip("\ufeff").splitlines():
            line = line.strip()
            if not line or re.fullmatch(r"\[物理页 \d+\]", line):
                continue
            if "\t" in line:
                row = next(csv.reader([line], delimiter="\t", strict=True))
            elif "→" in line or "->" in line:
                row = re.split(r"→|->", line)
            elif "|" in line:
                row = line.strip("|").split("|")
            else:
                row = next(csv.reader([line], strict=True))
            row = [cell.strip() for cell in row]
            if not terms and [s.lower() for s in row] in (
                ["source", "translation", "target"],
                ["source", "translation"],
                ["原文", "译文"],
                ["原文", "译文", "目标语言"],
                ["en", "zh"],
            ):
                continue
            if not terms and all(re.fullmatch(r":?-+:?", cell) for cell in row):
                continue
            if len(row) not in (2, 3):
                raise invalid("请提供明确的两列术语，或第三列填写 zh / en。")
            terms.append(
                Term(source=row[0], translation=row[1], target=row[2] if len(row) == 3 else target)
            )
    except (csv.Error, ValidationError) as exc:
        raise invalid("术语格式有误，请检查原文、译文和目标语言。") from exc
    if not terms:
        raise invalid("未找到可导入的术语。")
    return terms


def export(terms):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["source", "translation", "target"])
    for term in terms:
        writer.writerow([term.source, term.translation, term.target])
    return stream.getvalue()


def update(service, request, change):
    from astroagent.api.models import catalog

    if change.model:
        available = catalog(request)
        if not available.configured or change.model not in {m.id for m in available.models}:
            raise invalid("翻译模型不可用，请重新选择。")
    repo = service.repository
    with _LOCK:
        profile = read(repo)
        if profile.revision != change.revision:
            raise ServiceError(409, "translation_changed", "翻译设置已更新，请核对后重试。")
        for key in ("model", "target", "auto", "bilingual"):
            value = getattr(change, key)
            if value is not None:
                setattr(profile, key, value)
        terms = {term.key: term for term in profile.terms}
        if change.remove:
            if terms.get(change.remove.key) != change.remove:
                raise invalid("原术语已变化，请重新确认。")
            del terms[change.remove.key]
        additions = change.add
        if change.csv_text is not None:
            additions = [*additions, *parse_terms(change.csv_text, profile.target)]
        for term in additions:
            if term.key in terms and terms[term.key].translation != term.translation:
                raise invalid(f"术语 {term.source} 存在不同译法，请确认后编辑。")
            terms.setdefault(term.key, term)
        if len(terms) > 1000:
            raise invalid("个人术语最多 1000 条。")
        profile.terms = list(terms.values())
        profile.revision += 1
        save(Path(repo.settings.data_dir) / "translation-profile.json", profile.model_dump())
        return profile
