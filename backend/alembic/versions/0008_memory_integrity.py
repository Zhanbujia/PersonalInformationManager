"""memory integrity: bind analyses to source text and track embeddings

Revision ID: 0008_memory_integrity
Revises: 0007_collection_summaries
Create Date: 2026-10-21
"""

from __future__ import annotations

from alembic import op

revision = "0008_memory_integrity"
down_revision = "0007_collection_summaries"
branch_labels = None
depends_on = None

_UPGRADE = """
alter table items
    add column if not exists body_hash text not null default '';
update items
   set body_hash = encode(digest(body_md, 'sha256'), 'hex')
 where body_hash = '';

alter table item_analyses
    add column if not exists source_hash text not null default '';
create index if not exists item_analyses_source
    on item_analyses (item_id, source_hash, version desc);

alter table items
    add column if not exists embedding_status text not null default 'pending';

do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'items_embedding_status_check'
    ) then
        alter table items add constraint items_embedding_status_check
            check (embedding_status in ('pending','ready','partial','failed','skipped'));
    end if;
end $$;

update items i
   set embedding_status = case
       when i.analysis_status = 'skipped' then 'skipped'
       when exists (select 1 from chunks c where c.item_id = i.id and c.embedding is not null)
            and not exists (select 1 from chunks c where c.item_id = i.id and c.embedding is null)
           then 'ready'
       when exists (select 1 from chunks c where c.item_id = i.id) then 'partial'
       when i.analysis_status = 'failed' then 'failed'
       else 'pending'
   end;

update item_analyses a
   set source_hash = i.body_hash
  from items i
 where i.id = a.item_id and a.source_hash = '';
"""

_DOWNGRADE = """
drop index if exists item_analyses_source;
alter table item_analyses drop column if exists source_hash;
alter table items drop column if exists body_hash;
alter table items drop constraint if exists items_embedding_status_check;
alter table items drop column if exists embedding_status;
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
