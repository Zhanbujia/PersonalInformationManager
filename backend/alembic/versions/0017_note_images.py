"""笔记插图：note_images。

为什么不把图片塞进正文（base64 data URL）：

1. 一张 4K 截图 base64 后约 1.5MB，`bodyHtml` 上限 200 万字符，几张图就顶到天花板；
2. 每次自动保存都要把这坨字符整段发一遍，打字会变卡；
3. 版本快照（`note_revisions.body_html`）会跟着复制，历史表迅速膨胀。

所以图片单独存文件 + 一行元数据，正文里只留一个 URL。
URL 形如 `/notes/images/{id}?u={user_id}&k={签名}`：`<img>` 带不了 Bearer 头，
只能靠 URL 里的能力串自证（见 `app/infra/security.py: sign_capability`）。

RLS 照旧 enable + force：即便拿到能力串，读元数据仍然走 `db.tx(user_id)`，
签名里的 user_id 与事实不符时 RLS 自然查不到行（双保险）。
"""

from __future__ import annotations

from alembic import op

revision = "0017_note_images"
down_revision = "0016_notes"
branch_labels = None
depends_on = None

_UPGRADE = """
create table if not exists note_images (
    id          uuid primary key default gen_random_uuid(),
    user_id     uuid not null,
    storage_key text not null,
    file_name   text not null default '',
    mime_type   text not null default 'application/octet-stream',
    byte_size   bigint not null default 0 check (byte_size >= 0),
    created_at  timestamptz not null default now()
);
create index if not exists note_images_user on note_images (user_id, created_at desc);

alter table note_images enable row level security;
alter table note_images force  row level security;

drop policy if exists note_images_tenant on note_images;
create policy note_images_tenant on note_images
    using (user_id = current_user_id()) with check (user_id = current_user_id());

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'pim_app') then
        execute 'grant select, insert, update, delete on note_images to pim_app';
    end if;
    if exists (select 1 from pg_roles where rolname = 'pim_worker') then
        execute 'grant select, insert, update, delete on note_images to pim_worker';
    end if;
end $$;
"""

_DOWNGRADE = """
drop table if exists note_images;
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
