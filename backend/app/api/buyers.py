from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.agents.buyer_grouping_agent import BuyerGroupingAgent
from app.agents.buyer_profile_agent import (
    BuyerProfileAgent,
    BuyerProfileGenerationError,
)
from app.database import get_db
from app.models.buyer import Buyer
from app.rag.llm.groq_client import GroqClientError
from app.schemas.buyer import (
    BuyerCreate,
    BuyerGroupingRequest,
    BuyerGroupingResponse,
    BuyerProfileResponse,
    BuyerResponse,
)
from app.services import buyer_service

router = APIRouter()
buyer_profile_agent = BuyerProfileAgent()


@router.post(
    "",
    response_model=BuyerResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_buyer(
    buyer_data: BuyerCreate,
    db: Session = Depends(get_db),
) -> Buyer:
    return buyer_service.create_buyer(db, buyer_data)


@router.get("", response_model=list[BuyerResponse])
def list_buyers(db: Session = Depends(get_db)) -> list[Buyer]:
    return buyer_service.get_buyers(db)


@router.get("/{buyer_id}", response_model=BuyerResponse)
def read_buyer(
    buyer_id: int,
    db: Session = Depends(get_db),
) -> Buyer:
    buyer = buyer_service.get_buyer(db, buyer_id)
    if buyer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Buyer not found",
        )
    return buyer


@router.post(
    "/{buyer_id}/profile",
    response_model=BuyerProfileResponse,
)
def create_buyer_profile(
    buyer_id: int,
    db: Session = Depends(get_db),
) -> BuyerProfileResponse:
    buyer = buyer_service.get_buyer(db, buyer_id)
    if buyer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Buyer not found",
        )

    try:
        return buyer_profile_agent.generate_profile(buyer)
    except (BuyerProfileGenerationError, GroqClientError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Buyer profile generation failed",
        ) from None


@router.post("/group", response_model=BuyerGroupingResponse)
def group_buyers(
    grouping_request: BuyerGroupingRequest,
    db: Session = Depends(get_db),
) -> BuyerGroupingResponse:
    buyers = buyer_service.get_buyers(db)
    agent = BuyerGroupingAgent(
        min_group_size=grouping_request.min_group_size,
        max_group_size=grouping_request.max_group_size,
    )
    return agent.group_buyers(buyers)


@router.delete(
    "/{buyer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def remove_buyer(
    buyer_id: int,
    db: Session = Depends(get_db),
) -> Response:
    if not buyer_service.delete_buyer(db, buyer_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Buyer not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
