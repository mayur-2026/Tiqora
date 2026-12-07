import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.user import User
from app.schemas import HoldCreateIn, HoldOut
from app.services.inventory import create_hold_atomic, get_valid_hold, release_hold_by_id
from app.services.security import get_optional_user
from app.services.serializers import to_hold_out

router = APIRouter(prefix="/holds", tags=["holds"])


@router.post("", response_model=HoldOut, status_code=status.HTTP_201_CREATED)
def create_hold(
    payload: HoldCreateIn,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> HoldOut:
    try:
        show_uuid = uuid.UUID(payload.showId)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid show ID"
        ) from exc
    hold = create_hold_atomic(db, show_uuid, payload.selection, user.id if user else None)
    return to_hold_out(hold)


@router.get("/{hold_id}", response_model=HoldOut)
def get_hold(hold_id: uuid.UUID, db: Session = Depends(get_db)) -> HoldOut:
    hold = get_valid_hold(db, hold_id)
    return to_hold_out(hold)


@router.delete("/{hold_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_hold(hold_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    release_hold_by_id(db, hold_id)
