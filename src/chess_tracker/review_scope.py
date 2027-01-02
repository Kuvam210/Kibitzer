"""Choose which flagged moves belong in weakness review and labeling."""

from sqlalchemy import ColumnElement, and_

from chess_tracker.models import MoveAnalysis, MoveVerification
from chess_tracker.move_verification import POLICY_VERSION

DECIDED_EVAL_CP = 500


def is_already_decided(before_cp: int, after_cp: int) -> bool:
    """Check whether the same side stays strictly past five pawns of advantage."""
    return (before_cp > DECIDED_EVAL_CP and after_cp > DECIDED_EVAL_CP) or (
        before_cp < -DECIDED_EVAL_CP and after_cp < -DECIDED_EVAL_CP
    )


def unstable_verification() -> ColumnElement[bool]:
    return and_(
        MoveVerification.move_id == MoveAnalysis.id,
        MoveVerification.policy_version == POLICY_VERSION,
        MoveVerification.status == "unstable",
    )
