"""问答知识范围：None 表示全库，空列表表示无可访问分类。"""

from uuid import UUID

from app.errors import InvalidInput
from app.repo import library as library_repo


async def expand_scope(conn, raw_ids) -> list[UUID] | None:
    if raw_ids is None or raw_ids == []:
        return None
    if not isinstance(raw_ids, list):
        raise InvalidInput("collectionIds 必须是数组")
    try:
        ids = list(dict.fromkeys(UUID(str(raw)) for raw in raw_ids))
    except (ValueError, TypeError) as exc:
        raise InvalidInput("collectionId 格式不正确") from exc
    expanded = await library_repo.expand_collection_ids(conn, ids)
    if not set(ids).issubset(set(expanded)):
        raise InvalidInput("知识分类已失效或无权访问，请重新选择范围")
    return expanded


def scope_clause(scope, params: dict, alias: str = "items") -> str:
    if scope is None:
        return ""
    params["scope_ids"] = [str(cid) for cid in scope]
    return f"and {alias}.collection_id = any(%(scope_ids)s::uuid[])"
