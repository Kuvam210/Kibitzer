"""Choose which flagged moves belong in weakness review and labeling."""

DECIDED_EVAL_CP = 500


def is_already_decided(before_cp: int, after_cp: int) -> bool:
    """Check whether the same side stays strictly past five pawns of advantage."""
    return (before_cp > DECIDED_EVAL_CP and after_cp > DECIDED_EVAL_CP) or (
        before_cp < -DECIDED_EVAL_CP and after_cp < -DECIDED_EVAL_CP
    )
