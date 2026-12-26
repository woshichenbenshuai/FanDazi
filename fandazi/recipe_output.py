"""Normalize frequent provider variations without inventing steps or quantities."""

import json
import re

from pydantic import ValidationError

from .kitchen import Dish, NeedsMaterial, UserError


class ReviewRequired(UserError):
    def __init__(self, reason, answer, notice, fields=None):
        super().__init__(reason + "。请到饭搭子首页校对草稿，保存时不会再次调用模型。")
        self.draft = {
            "answer": answer[:24000],
            "notice": notice,
            "fields": fields or {},
        }


def _object(answer):
    decoder = json.JSONDecoder()
    # A relay may add a Markdown fence, an explanation, or a JSON wrapper.
    for match in list(re.finditer(r"\{", answer[:60000]))[:12]:
        try:
            obj, _ = decoder.raw_decode(answer, match.start())
        except (ValueError, RecursionError):
            continue
        if isinstance(obj.get("recipe"), dict):
            obj = obj["recipe"]
        if any(
            k in obj for k in ("incomplete", "ingredients", "steps", "食材", "步骤")
        ):
            return obj
    return None


def _text(value, separator="、"):
    if isinstance(value, list):
        return separator.join(str(x) for x in value if isinstance(x, str) and x.strip())
    if isinstance(value, bool):
        return ""
    return str(value).strip() if isinstance(value, (str, int, float)) else ""


def _names(value):
    return [x.strip() for x in re.split(r"[,，、;；\n]", _text(value)) if x.strip()]


def _seconds(value, duration):
    if duration is None or value is None:
        return None
    s = _text(value).removesuffix("秒").strip().replace("：", ":")
    if re.fullmatch(r"(?:\d{1,2}:)?\d{1,3}:[0-5]\d", s):
        total = 0
        for part in s.split(":"):
            total = 60 * total + int(part)
        return total if total <= duration else None
    if re.fullmatch(r"\d{1,6}(?:\.\d+)?", s) and float(s) <= duration:
        return int(float(s))
    return None


MEASURE = r"(?:千克|公斤|克|斤|两|毫升|升|大勺|小勺|勺|个|只|根|片|瓣|颗|块|条|把|碗|杯|袋|枚|kg|g|ml|l)"


def _ingredient(raw):
    if isinstance(raw, str):
        raw = raw.strip()
        if len(raw) > 160:
            return {"name": raw}
        match = re.fullmatch(
            r"(.+?)[：:\s]*(\d+(?:\.\d+)?\s*" + MEASURE + r"|少许|适量|少量)",
            raw,
            re.IGNORECASE,
        )
        # Avoid parsing the tail of a quantity range as an exact amount.
        if match and not re.search(r"[\d./~至到—-]$", match[1]):
            raw = {"name": match[1], "original": match[2]}
        else:
            return {"name": raw}
    if not isinstance(raw, dict):
        return {}
    amount = _text(raw.get("amount"))
    original = _text(raw.get("original") or raw.get("用量"))
    unit = _text(raw.get("unit") or raw.get("单位"))
    number = None
    measured = re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*(" + MEASURE + r")", amount or original, re.IGNORECASE
    )
    if measured:
        amount, unit = measured.groups()
    if re.fullmatch(r"\d+(?:\.\d+)?", amount) and 0 < float(amount) <= 100000:
        number = float(amount)
        original = original or (amount + unit)
    elif amount and amount.lower() not in ("null", "none"):
        original = original or amount
    return {
        "name": _text(raw.get("name") or raw.get("食材名") or raw.get("名称")),
        "original": original,
        "amount": number,
        "unit": unit,
        "suggestion": _text(raw.get("suggestion") or raw.get("参考建议")),
    }


def _step(raw, duration, ingredients):
    if isinstance(raw, str):
        raw = {"action": raw}
    if not isinstance(raw, dict):
        return {}
    action = _text(
        raw.get("action")
        or raw.get("操作")
        or raw.get("instruction")
        or raw.get("动作")
    )
    uses = _names(raw.get("uses") or raw.get("用料")) or [
        i["name"] for i in ingredients if i.get("name") and i["name"] in action
    ]
    return dict(
        action=action,
        uses=uses,
        seconds=_seconds(raw.get("seconds", raw.get("时间点")), duration),
        **{
            key: _text(raw.get(key) or raw.get(zh))
            for key, zh in (
                ("duration", "时长"),
                ("heat", "火候"),
                ("done", "完成标志"),
                ("tip", "提示"),
            )
        },
    )


def parse_dish(answer, duration, notice):
    if len(answer) > 100000:
        raise ReviewRequired("模型回复过长，请核对食材和步骤", answer, notice)
    obj = _object(answer)
    if obj is None:
        raise ReviewRequired("模型没有返回完整的菜谱格式", answer, notice)
    if obj.get("incomplete") in (True, "true", "True", "是"):
        raise NeedsMaterial("没有找到完整做法，请补充视频、截图或详细文字。")
    ingredients = obj.get("ingredients") or obj.get("食材")
    steps = obj.get("steps") or obj.get("步骤")
    if isinstance(ingredients, dict):
        ingredients = [{"name": k, "original": v} for k, v in ingredients.items()]
    if isinstance(ingredients, str):
        ingredients = _names(ingredients)
    if isinstance(steps, str):
        steps = [s for s in steps.splitlines() if s.strip()]
    if (
        not isinstance(ingredients, list)
        or not isinstance(steps, list)
        or len(ingredients) > 100
        or len(steps) > 60
    ):
        raise ReviewRequired("模型返回的食材或步骤格式不完整", answer, notice)
    items = [_ingredient(x) for x in ingredients]
    fields = {
        "title": _text(obj.get("title") or obj.get("菜名")),
        "author": _text(obj.get("author") or obj.get("作者")),
        "tags": _names(obj.get("tags") or obj.get("标签")),
        "ingredients": items,
        "steps": [_step(s, duration, items) for s in steps],
        "notes": _text(obj.get("notes") or obj.get("注意事项"), "\n"),
    }
    try:
        dish = Dish(**fields)
    except ValidationError as exc:
        field = exc.errors(include_input=False)[0]["loc"][0]
        label = {
            "ingredients": "食材",
            "steps": "步骤",
            "title": "菜名",
            "tags": "标签",
            "notes": "注意事项",
            "author": "作者",
        }.get(field, "菜谱")
        raise ReviewRequired(
            f"模型返回的{label}格式需要校对", answer, notice, fields
        ) from None

    placeholders = {
        "菜名",
        "食材名",
        "食材",
        "未知",
        "不详",
        "无",
        "未提供",
        "未说明",
        "不清楚",
        "null",
        "none",
        "n/a",
        "一句简短操作",
    }
    if (
        dish.title.lower() in placeholders
        or any(i.name.lower() in placeholders for i in dish.ingredients)
        or any(
            s.action.lower() in placeholders or s.action == dish.title
            for s in dish.steps
        )
        or not any(
            re.search(
                r"切|剁|洗|拌|搅|炒|煮|烤|蒸|炸|焖|炖|烹|煎|煲|烫|熬|煨|焯|入|加|倒|放|撒|淋|浇|混合|调|腌|揉|压|挤|打|泡|卷|包|搓|捣|浸|刷|抹|拧|擀|冷藏|冷冻|烘|开火|烧|煸|拌匀|装盘",
                s.action,
            )
            for s in dish.steps
        )
    ):
        raise ReviewRequired("请确认食材和制作步骤是否完整", answer, notice, fields)
    return dish
