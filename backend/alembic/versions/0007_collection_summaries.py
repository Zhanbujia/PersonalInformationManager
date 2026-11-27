"""collection_summaries: 分类整合（知识综述）缓存

Revision ID: 0007_collection_summaries
Revises: 0006_collections_tree
Create Date: 2026-10-21

"分类整合"功能：对用户某个分类（含其子孙分类）下的文件，用 LLM 合成一份
结构化知识综述（核心主题 / 关键结论 / 待厘清 / 知识缺口）。
结果缓存在这张表里，避免每次都重新生成；`src_hash` 是"该分类下文件 id + 分析版本"
的指纹，一旦底层文件变动就标记综述过期，前端提示用户重新整合。

删除分类时级联删除其综述（`on delete cascade`）。
"""

from __future__ import annotations

from alembic import op

revision = "0007_collection_summaries"
down_revision = "0006_collections_tree"
branch_labels = None
depends_on = None

_UPGRADE = """
create table if not exists collection_summaries (
    id            uuid primary key default gen_random_uuid(),
    user_id       uuid not null,
    collection_id uuid not null references collections(id) on delete cascade,
    content_md    text not null,
    model         text,
    src_hash      text not null,
    created_at    timestamptz not null default now()
);
create index if not exists collection_summaries_user
    on collection_summaries (user_id, collection_id);

alter table collection_summaries enable row level security;
alter table collection_summaries force  row level security;
drop policy if exists collection_summaries_tenant on collection_summaries;
create policy collection_summaries_tenant on collection_summaries
    using (user_id = current_user_id()) with check (user_id = current_user_id());

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'pim_app') then
        execute 'grant select, insert, update, delete on collection_summaries to pim_app';
    end if;
    if exists (select 1 from pg_roles where rolname = 'pim_worker') then
        execute 'grant select, insert, update, delete on collection_summaries to pim_worker';
    end if;
end $$;
"""

_DOWNGRADE = """
drop table if exists collection_summaries;
"""


def _exec(sql: str) -> None:
    bind = op.get_bind()
    try:
        raw = bind.connection.dbapi_connection
        with raw.cursor() as cur:
            cur.execute(sql)
    except AttributeError:
        bind.exec_driver_sql(sql)


def upgrade() -> None:
    _exec(_UPGRADE)


def downgrade() -> None:
    _exec(_DOWNGRADE)
