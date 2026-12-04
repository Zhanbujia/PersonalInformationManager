"""回顾请求与任务产出幂等。"""
from alembic import op

revision = "0013_digest_jobs"
down_revision = "0012_file_titles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        create unique index digest_job_request_key on jobs
        ((payload->>'userId'), (payload->>'requestKey'))
        where kind = 'digest' and payload->>'requestKey' is not null;
        alter table digests add column source_job_id bigint unique references jobs(id);
    """)


def downgrade() -> None:
    op.execute("alter table digests drop column source_job_id")
    op.execute("drop index digest_job_request_key")
