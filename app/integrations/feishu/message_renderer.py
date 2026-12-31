from __future__ import annotations

import json

from app.integrations.feishu.models import FeishuMessageEvent

DEFAULT_WORKSPACE = "http://127.0.0.1:8000"


class MessageTextError(ValueError):
    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


def extract_text(event: FeishuMessageEvent) -> str:
    if event.message_type != "text":
        raise MessageTextError("UNSUPPORTED")
    try:
        content = json.loads(event.content_json)
        text = content["text"]
    except (json.JSONDecodeError, KeyError, TypeError):
        raise MessageTextError("UNSUPPORTED") from None
    if not isinstance(text, str):
        raise MessageTextError("UNSUPPORTED")
    return text


def record_url(base_url: str, record_id: str) -> str:
    return f"{base_url.rstrip('/')}/records/{record_id}"


def saved(base_url: str, record_id: str) -> str:
    return (
        "已保存到拾忆收件箱 · 未分类。可在工作台补充分类、隐私和事件时间："
        f"{record_url(base_url, record_id)}"
    )


def already_saved(base_url: str, record_id: str) -> str:
    return f"这条消息已保存过，未重复记录。可在工作台查看：{record_url(base_url, record_id)}"


def unsupported() -> str:
    return "目前仅支持直接发送文字保存；图片、语音、文件和其他格式尚未接入，也未保存其内容。"


def invalid_text(max_chars: int) -> str:
    return f"文字内容不能为空，且最多 {max_chars} 个字符；本次未保存，请修改后重新发送。"


def failed() -> str:
    return "暂时无法确认保存。请稍后在工作台核对；在确认前不要反复发送相同内容。"


def unknown() -> str:
    return "保存结果暂未确认。请先到工作台按接收时间核对；在确认前不要假定已保存或重复发送。"


def already_processed_deleted() -> str:
    return "这条平台消息此前已处理，未重复保存。若工作台中找不到，请检查记录的删除状态。"
