"""Export only the public MCP address and instructions. Never ship server secrets."""

import io
import json
import zipfile

from .plugin import INSTRUCTIONS


def doubao_zip(endpoint):
    display = {
        "displayName": {"zh": "饭搭子"},
        "displayDescription": {"zh": "找收藏的菜谱，逐步跟做，换算用量并记住口味。"},
    }
    manifest = {
        "name": "fandazi-kitchen",
        "version": "1.0.0",
        "extensions": {"com.doubao": {**display, "mcpServers": {"fandazi": display}}},
    }
    services = {"mcpServers": {"fandazi": {"type": "streamable-http", "url": endpoint}}}
    instructions = (
        """---
name: fandazi-cook
description: 当用户提到饭搭子、搜索收藏的教程、跟做菜肴、追问用量、调整进度或记录口味时使用。
metadata:
  display_name: 饭搭子跟做
  display_description: 从私人菜谱中选菜，按语音指示逐步跟做。
---
# 饭搭子跟做

"""
        + INSTRUCTIONS
        + """

进度操作都调用 cook 工具，以 action 指定动作。用 search_recipes 取得 recipe_id 和 version，再以 start 开始。需要重新开始时先让用户确认。
用户明确说下一步才调用 next。追问后如果返回的版本冲突，先调用 current_step。只查询不要调用 cook。明确要求收藏文字或公开链接才调用 collect_recipe。
"""
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f, obj in (("plugin.json", manifest), ("mcp.json", services)):
            z.writestr(f, json.dumps(obj, ensure_ascii=False, indent=2))
        z.writestr("skills/fandazi-cook/SKILL.md", instructions)
    return buf.getvalue()
