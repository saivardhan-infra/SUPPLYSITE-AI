from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.buyer import Buyer
from app.schemas.buyer import BuyerCreate


def create_buyer(db: Session, buyer_data: BuyerCreate) -> Buyer:
    buyer = Buyer(**buyer_data.model_dump())
    db.add(buyer)
    db.commit()
    db.refresh(buyer)
    return buyer


def get_buyers(db: Session) -> list[Buyer]:
    return list(db.scalars(select(Buyer).order_by(Buyer.id)).all())


def get_buyer(db: Session, buyer_id: int) -> Buyer | None:
    return db.get(Buyer, buyer_id)


def delete_buyer(db: Session, buyer_id: int) -> bool:
    buyer = db.get(Buyer, buyer_id)
    if buyer is None:
        return False

    db.delete(buyer)
    db.commit()
    return True
