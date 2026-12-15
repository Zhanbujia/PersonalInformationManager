"""笔记：notebooks / notes / note_revisions。

为什么不复用 `items`（备忘录）：

1. `items` 有 `unique (user_id, content_hash)`，两篇内容相同的笔记会 409；
2. `items` 正文上限按 50k 处理，长文容易触顶；
3. `items` 正文一变就重建分析、向量、关联并入队 ingest——笔记是**人工组织**的长文，
   不该因为敲了几个字就烧一次模型。

所以笔记单独成表，且**不参与**「问一句」（用户已定案）：这里不产生 embedding，
检索只走 `search_text` 全文索引与标题前缀匹配。

正文真值用 `body_html`（富文本编辑器直出）而不是 Markdown：
富文本 → Markdown → 富文本 的往返会丢结构（嵌套列表、表格、行内样式），
存 HTML 才是无损的。`body_text` 是保存时抽出的纯文本投影，只用于搜索与摘要，
不承担展示。导出 Markdown 在导出环节按需转换，不进保存链路。
"""

from __future__ import annotations

from alembic import op

revision = "0016_notes"
down_revision = "0015_digest_actions"
branch_labels = None
depends_on = None

# 根节点的唯一索引需要一个哨兵值：Postgres 的 unique 索引里 NULL 互不相等，
# 不填哨兵就会出现「同一父级下两个同名根笔记本」。
_ZERO = "00000000-0000-0000-0000-000000000000"

_UPGRADE = f"""
create table if not exists notebooks (
    id         uuid primary key default gen_random_uuid(),
    user_id    uuid not null,
    name       text not null check (char_length(btrim(name)) between 1 and 80),
    parent_id  uuid references notebooks(id) on delete cascade,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create unique index if not exists notebooks_user_name
    on notebooks (user_id, lower(btrim(name)), coalesce(parent_id, '{_ZERO}'::uuid));
create index if not exists notebooks_user_parent
    on notebooks (user_id, parent_id, sort_order);

create table if not exists notes (
    id              uuid primary key default gen_random_uuid(),
    user_id         uuid not null,
    notebook_id     uuid references notebooks(id) on delete set null,
    title           text not null default '',
    body_html       text not null default '',
    body_text       text not null default '',
    search_text     text not null default '',
    excerpt         text not null default '',
    word_count      integer not null default 0 check (word_count >= 0),
    tags            text[] not null default '{{}}',
    pinned          boolean not null default false,
    content_version bigint not null default 1 check (content_version > 0),
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    deleted_at      timestamptz,
    -- 笔记本被删时笔记不跟着消失（on delete set null），但笔记必须属于本人：
    -- 跨用户挂载由 RLS + 应用层校验双重拦住
    constraint notes_title_len check (char_length(title) <= 200)
);
create index if not exists notes_user_updated
    on notes (user_id, updated_at desc) where deleted_at is null;
create index if not exists notes_user_notebook
    on notes (user_id, notebook_id, updated_at desc) where deleted_at is null;
create index if not exists notes_search
    on notes using gin (to_tsvector('simple', search_text));
create index if not exists notes_body_trgm
    on notes using gin (body_text gin_trgm_ops);
create index if not exists notes_tags on notes using gin (tags);

create table if not exists note_revisions (
    id              uuid primary key default gen_random_uuid(),
    note_id         uuid not null references notes(id) on delete cascade,
    user_id         uuid not null,
    title           text not null default '',
    body_html       text not null default '',
    body_text       text not null default '',
    content_version bigint not null,
    created_at      timestamptz not null default now()
);
create index if not exists note_revisions_note
    on note_revisions (note_id, created_at desc);

alter table notebooks      enable row level security;
alter table notebooks      force  row level security;
alter table notes          enable row level security;
alter table notes          force  row level security;
alter table note_revisions enable row level security;
alter table note_revisions force  row level security;

drop policy if exists notebooks_tenant on notebooks;
create policy notebooks_tenant on notebooks
    using (user_id = current_user_id()) with check (user_id = current_user_id());

drop policy if exists notes_tenant on notes;
create policy notes_tenant on notes
    using (user_id = current_user_id()) with check (user_id = current_user_id());

drop policy if exists note_revisions_tenant on note_revisions;
create policy note_revisions_tenant on note_revisions
    using (user_id = current_user_id()) with check (user_id = current_user_id());

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'pim_app') then
        execute 'grant select, insert, update, delete on notebooks to pim_app';
        execute 'grant select, insert, update, delete on notes to pim_app';
        execute 'grant select, insert, update, delete on note_revisions to pim_app';
    end if;
    if exists (select 1 from pg_roles where rolname = 'pim_worker') then
        execute 'grant select, insert, update, delete on notebooks to pim_worker';
        execute 'grant select, insert, update, delete on notes to pim_worker';
        execute 'grant select, insert, update, delete on note_revisions to pim_worker';
    end if;
end $$;
"""

_DOWNGRADE = """
drop table if exists note_revisions;
drop table if exists notes;
drop table if exists notebooks;
"""


def _exec(sql: str) -> None:
    # 多语句必须走简单查询协议；带参数会切到扩展协议并报 "cannot insert multiple commands"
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
