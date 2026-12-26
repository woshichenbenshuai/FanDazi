from __future__ import annotations

import hashlib
import time
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update

from .db import History, Progress, Recipe


class UserError(Exception):
    """可安全展示给用户的提示。"""


class NeedsMaterial(UserError):
    """A source needs a screenshot, recording or detailed cooking instructions."""


class Value(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        str_max_length=400,
        allow_inf_nan=False,
        extra="ignore",
    )


class Ingredient(Value):
    name: str = Field(min_length=1, max_length=50)
    amount: float | None = Field(default=None, gt=0, le=100000)
    unit: str = Field(default="", max_length=16)
    original: str = Field(default="", max_length=100)
    suggestion: str = Field(default="", max_length=120)


class Step(Value):
    action: str = Field(min_length=1, max_length=260)
    heat: str = ""
    duration: str = ""
    done: str = ""
    seconds: int | None = Field(default=None, ge=0, le=86400)
    uses: list[str] = Field(default_factory=list, max_length=40)
    tip: str = ""


class Dish(Value):
    title: str = Field(min_length=1, max_length=60)
    author: str = Field(default="", max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=15)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=100)
    steps: list[Step] = Field(min_length=1, max_length=60)
    notes: str = ""


def digest(data):
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def examples():
    for spicy in (False, True):
        name = "临沂风味炒鸡" if spicy else "家常葱香炒鸡"
        ingredients = [
            ("鸡肉", 500, "克"),
            ("姜", 10, "克"),
            ("蒜", 4, "瓣"),
            ("食用油", 20, "毫升"),
            ("生抽", 15, "毫升"),
            ("热水", 150, "毫升"),
            ("葱", 2, "根"),
        ]
        if spicy:
            ingredients += [("青椒", 1, "个"), ("干辣椒", 3, "个"), ("花椒", 2, "克")]
        steps = [
            Step(
                action="鸡肉切成大小相近的小块，用厨房纸吸干表面水分。",
                uses=["鸡肉"],
                tip="处理生鸡肉后洗手，生熟砧板分开。",
            ),
            Step(
                action="姜切片，蒜拍散，葱切段"
                + ("，青椒切块，干辣椒剪段。" if spicy else "。"),
                uses=["葱", "蒜", "姜"] + (["青椒", "干辣椒"] if spicy else []),
            ),
            Step(
                action="热锅倒油，放姜片和蒜"
                + ("、干辣椒和花椒" if spicy else "和葱白")
                + "，小火炒出香味。",
                uses=["食用油", "姜", "蒜"] + (["干辣椒", "花椒"] if spicy else ["葱"]),
                heat="小火",
                done="闻到香味",
            ),
            Step(
                action="下鸡块，转中大火翻炒到表面微黄。",
                heat="中大火",
                done="表面微黄",
                uses=["鸡肉"],
            ),
            Step(action="沿锅边淋入生抽，翻炒均匀。", uses=["生抽"], heat="中火"),
            Step(
                action="倒入热水，煮开后盖上锅盖，转小火焖约十五分钟，中途留意水量。",
                uses=["热水"],
                duration="约15分钟",
                heat="小火",
            ),
            Step(
                action="测量最厚处的鸡肉中心，避开骨头，未达到 74℃ 就继续加热并复测。",
                done="中心温度达到 74℃",
            ),
            Step(
                action=("放青椒和葱段" if spicy else "放入剩下的葱段")
                + "，大火翻炒收汁后装盘。",
                uses=(["青椒"] if spicy else []) + ["葱"],
                heat="大火",
            ),
        ]
        dish = Dish(
            title=name,
            author="饭搭子示例",
            tags=["炒鸡", "香辣" if spicy else "不辣", "家常菜"],
            ingredients=[
                Ingredient(name=n, amount=a, unit=u, original=f"{a}{u}")
                for n, a, u in ingredients
            ],
            steps=steps,
        )
        yield Recipe(
            id="linyi" if spicy else "home",
            fingerprint=digest(name),
            source="内置示例",
            content=dish.model_dump(),
        )


def amount_text(i, ratio=1):
    if i["amount"] is None:
        return i["original"] or "原教程未说明"
    return f"{float(Decimal(str(i['amount'])) * Decimal(str(ratio))):.4g}{i['unit']}"


def summary(r):
    d = r.content
    return {
        "id": r.id,
        "title": d["title"],
        "source": r.source,
        "author": d["author"],
        "tags": d["tags"],
        "count": len(d["steps"]),
        "created": r.created,
        "last_cooked": r.last_cooked,
    }


class Kitchen:
    def __init__(self, sessions):
        self.sessions = sessions

    def search(self, query="", source="", tag="", recently_cooked=False):
        with self.sessions() as db:
            rows = db.scalars(
                select(Recipe).order_by(
                    Recipe.last_cooked.desc()
                    if recently_cooked
                    else Recipe.created.desc(),
                    Recipe.created.desc(),
                )
            )
            items = []
            for r in rows:
                d = r.content
                words = " ".join(
                    [
                        d["title"],
                        *d["tags"],
                        d["author"],
                        r.source,
                        *[i["name"] for i in d["ingredients"]],
                    ]
                ).casefold()
                if not all(q.casefold() in words for q in query.strip().split()):
                    continue
                if source and source.lower() not in r.source.lower():
                    continue
                if tag and tag not in d["tags"]:
                    continue
                if recently_cooked and not r.last_cooked:
                    continue
                items.append(summary(r))
            return {"items": items, "version": db.get(Progress, 1).version}

    @staticmethod
    def _view(db, p):
        if not p.recipe_id:
            return {
                "status": "idle",
                "say": "还没开始，今天想做什么菜？",
                "version": p.version,
            }
        r = db.get(Recipe, p.recipe_id)
        d = r.content
        common = {
            "recipe_id": r.id,
            "title": d["title"],
            "version": p.version,
            "feedback": r.note,
            "ratio": p.ratio,
        }
        if p.finished:
            return dict(
                **common,
                status="finished",
                say=f"{d['title']}已做完，可以告诉我下次怎么调整。",
            )
        s = d["steps"][p.step]
        used = {
            i["name"]: amount_text(i, p.ratio)
            for i in d["ingredients"]
            if i["name"] in s["uses"]
        }
        prefix = ("上次你记下了「" + r.note + "」。") if p.step == 0 and r.note else ""
        return dict(
            **common,
            status="cooking",
            number=p.step + 1,
            total=len(d["steps"]),
            step=s,
            amounts=used,
            say=f"{prefix}第{p.step + 1}步，{s['action']}",
            last=p.step == len(d["steps"]) - 1,
        )

    def current(self):
        with self.sessions() as db:
            return self._view(db, db.get(Progress, 1))

    def change(self, action, version, recipe_id="", note="", ingredient="", grams=0):
        with self.sessions.begin() as db:
            # One kitchen for all clients. A stale call must never skip another step.
            result = db.execute(
                update(Progress)
                .where(Progress.id == 1, Progress.version == version)
                .values(version=Progress.version + 1)
            )
            p = db.get(Progress, 1)
            if not result.rowcount:
                return dict(
                    **self._view(db, p),
                    conflict="进度已更新，本次没有操作。请复述当前进度。",
                )
            if action in ("start", "restart"):
                if not db.get(Recipe, recipe_id):
                    raise UserError("请先选择已收藏的菜。")
                if not p.finished and action == "start":
                    if p.recipe_id != recipe_id:
                        raise UserError(
                            "另一道菜还在进行中，确认放弃进度后才能重新开始。"
                        )
                else:
                    p.recipe_id, p.step, p.finished, p.ratio, p.started = (
                        recipe_id,
                        0,
                        False,
                        1,
                        time.time(),
                    )
            elif action == "feedback":
                if not p.recipe_id or not note.strip() or len(note) > 160:
                    raise UserError("请先选菜，口味备注限 160 字。")
                db.get(Recipe, p.recipe_id).note = note.strip()
            elif not p.recipe_id or p.finished:
                raise UserError("请先开始做一道菜。")
            elif action == "next":
                if p.step + 1 == len(db.get(Recipe, p.recipe_id).content["steps"]):
                    raise UserError("已经是最后一步，确认出锅后请说做完了。")
                p.step += 1
            elif action == "back":
                if not p.step:
                    raise UserError("已经是第一步。")
                p.step -= 1
            elif action == "finish":
                p.finished = True
                db.get(Recipe, p.recipe_id).last_cooked = time.time()
                db.add(History(recipe_id=p.recipe_id, ratio=p.ratio, started=p.started))
            elif action == "scale":
                r = db.get(Recipe, p.recipe_id)
                item = next(
                    (i for i in r.content["ingredients"] if i["name"] == ingredient),
                    None,
                )
                units = {
                    "克": 1,
                    "g": 1,
                    "千克": 1000,
                    "公斤": 1000,
                    "kg": 1000,
                    "斤": 500,
                    "两": 50,
                }
                if (
                    not item
                    or not item["amount"]
                    or item["unit"] not in units
                    or not 0 < grams <= 100000
                ):
                    raise UserError("需要原教程有明确重量的食材和你手头的克数。")
                p.ratio = grams / (item["amount"] * units[item["unit"]])
                if not 0.01 <= p.ratio <= 100:
                    raise UserError("换算比例异常，请再次确认用量。")
            else:
                raise UserError("没听清楚，请再说一遍。")
            answer = self._view(db, p)
            if action == "scale":
                answer["suggested_amounts"] = {
                    i["name"]: amount_text(i, p.ratio) for i in r.content["ingredients"]
                }
                answer["say"] = (
                    f"按原方的 {p.ratio:.3g} 倍估算，调料先少放，火候和时间不按比例缩放。"
                )
            if action == "feedback":
                answer["say"] = "记下了，下次做这道菜会提醒你。"
            return answer

    def ask(self, ingredient="", number=0, recipe_id=""):
        with self.sessions() as db:
            p = db.get(Progress, 1)
            r = db.get(Recipe, recipe_id or p.recipe_id)
            if not r:
                raise UserError("请先选菜。")
            ratio = p.ratio if r.id == p.recipe_id and not p.finished else 1
            d = r.content
            result = {
                "title": d["title"],
                "version": p.version,
                "notes": d["notes"],
                "source": r.source,
                "link": r.url,
                "feedback": r.note,
                "ratio": ratio,
            }
            if number:
                if not 1 <= number <= len(d["steps"]):
                    raise UserError("没有这个步骤。")
                return dict(**result, number=number, step=d["steps"][number - 1])
            matches = []
            for i in d["ingredients"]:
                if ingredient and ingredient not in i["name"]:
                    continue
                uses = [
                    n
                    for n, s in enumerate(d["steps"], 1)
                    if i["name"] in s["uses"] or i["name"] in s["action"]
                ]
                matches.append(
                    {
                        "name": i["name"],
                        "original": i["original"] or amount_text(i),
                        "scaled": amount_text(i, ratio),
                        "used_at": uses,
                        "suggestion": i["suggestion"],
                    }
                )
            if ingredient:
                # A later stir or garnish can refer to an ingredient already added.
                # Keep the actions so clients need not infer additions from step numbers.
                numbers = sorted({n for item in matches for n in item["used_at"]})
                result["related_steps"] = [
                    {"number": n, "action": d["steps"][n - 1]["action"]}
                    for n in numbers
                ]
            return dict(
                **result,
                ingredients=matches,
                message="" if matches else "原教程没写这项用料，请勿猜测原方。",
            )
