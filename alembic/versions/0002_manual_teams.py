from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('teams') as batch_op:
        batch_op.alter_column(
            'telegram_id', existing_type=sa.BigInteger(), nullable=True
        )
        batch_op.add_column(
            sa.Column(
                'is_manual',
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column('added_by', sa.BigInteger(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table('teams') as batch_op:
        batch_op.drop_column('added_by')
        batch_op.drop_column('is_manual')
        batch_op.alter_column(
            'telegram_id', existing_type=sa.BigInteger(), nullable=False
        )
