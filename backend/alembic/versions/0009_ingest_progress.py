"""items: 入库进度（阶段 / 百分比 / 起止时间 / 吞吐基数）

Revision ID: 0009_ingest_progress
Revises: 0008_memory_integrity
Create Date: 2026-10-22

为什么要在 items 上存进度，而不是让前端去读 `jobs` 表：

* `jobs` 没有租户列，app 角色只被授予 insert（拿不到别人投了什么），
  接口层没法按用户过滤；`items` 天然有 RLS，读到的一定是自己的。
* 队列位置、等待时长、处理耗时都能由 `captured_at` / `ingest_started_at`
  推出来，不需要额外表。

进度是**阶段级**的（抽取 → 规范 → 分析 → 向量 → 关联）：
每一步的耗时无法再细分（解析和模型调用都是单次阻塞调用），
所以 `ingest_progress` 只在阶段切换时跳变，这是诚实的上限，
不要在前端把它做成动画递增，否则会误导成"卡住了"。
"""

from __future__ import annotations

from alembic import op

revision = "0009_ingest_progress"
down_revision = "0008_memory_integrity"
branch_labels = None
depends_on = None

_UPGRADE = """
alter table items
    add column if not exists ingest_stage      text not null default 'queued',
    add column if not exists ingest_progress   smallint not null default 0,
    add column if not exists ingest_started_at timestamptz,
    add column if not exists ingest_finished_at timestamptz,
    add column if not exists ingest_chars      integer not null default 0,
    add column if not exists ingest_attempts   integer not null default 0;

do $$
begin
    if not exists (select 1 from pg_constraint where conname = 'items_ingest_stage_check') then
        alter table items add constraint items_ingest_stage_check
            check (ingest_stage in
                   ('queued','extract','normalize','analyze','embed','link',
                    'done','failed','skipped'));
    end if;
    if not exists (select 1 from pg_constraint where conname = 'items_ingest_progress_check') then
        alter table items add constraint items_ingest_progress_check
            check (ingest_progress between 0 and 100);
    end if;
end $$;

-- 老数据按已有 analysis_status 回填：不做假进度，只标注真实终态。
update items
   set ingest_stage = case
           when analysis_status = 'done'    then 'done'
           when analysis_status = 'failed'  then 'failed'
           when analysis_status = 'skipped' then 'skipped'
           when analysis_status = 'running' then 'analyze'
           else 'queued'
       end,
       ingest_progress = case
           when analysis_status in ('done', 'failed', 'skipped') then 100
           when analysis_status = 'running' then 40
           else 0
       end,
       ingest_finished_at = case
           when analysis_status in ('done', 'failed', 'skipped') then updated_at
           else null
       end
 where ingest_stage = 'queued' and analysis_status <> 'pending';

create index if not exists items_ingest_active
    on items (user_id, ingest_stage)
    where deleted_at is null;
"""

_DOWNGRADE = """
drop index if exists items_ingest_active;
alter table items drop constraint if exists items_ingest_progress_check;
alter table items drop constraint if exists items_ingest_stage_check;
alter table items
    drop column if exists ingest_attempts,
    drop column if exists ingest_chars,
    drop column if exists ingest_finished_at,
    drop column if exists ingest_started_at,
    drop column if exists ingest_progress,
    drop column if exists ingest_stage;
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
