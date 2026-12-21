import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.agents.collective_negotiation_agent import (
    BuyerGroupRejectedError,
    CollectiveNegotiationAgent,
    StrategyGenerationError,
    VehicleEligibilityRejectedError,
)
from app.database import get_db
from app.rag.llm.groq_client import GroqClientError
from app.schemas.negotiation import (
    CollectiveNegotiationRequest,
    CollectiveNegotiationResponse,
)
from app.services import buyer_service, vehicle_service

logger = logging.getLogger(__name__)

router = APIRouter()
collective_negotiation_agent = CollectiveNegotiationAgent()


@router.post(
    "/strategy",
    response_model=CollectiveNegotiationResponse,
)
def create_negotiation_strategy(
    request: CollectiveNegotiationRequest,
    db: Session = Depends(get_db),
) -> CollectiveNegotiationResponse:
    buyers = buyer_service.get_buyers(db)
    buyers_by_id = {buyer.id: buyer for buyer in buyers}
    requested_ids = set(request.buyer_ids)
    missing_buyer_ids = sorted(requested_ids - buyers_by_id.keys())
    if missing_buyer_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Buyer(s) not found: {missing_buyer_ids}",
        )

    selected_buyers = [buyers_by_id[buyer_id] for buyer_id in request.buyer_ids]
    try:
        buyer_group = collective_negotiation_agent.build_buyer_group(
            selected_buyers,
            request.buyer_ids,
            min_group_size=request.min_group_size,
            max_group_size=request.max_group_size,
        )
    except BuyerGroupRejectedError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    vehicle = vehicle_service.get_vehicle(db, request.vehicle_id)
    if vehicle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehicle not found",
        )

    try:
        return collective_negotiation_agent.generate_strategy(
            buyer_group,
            vehicle,
            scenario=request.scenario,
        )
    except VehicleEligibilityRejectedError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except (StrategyGenerationError, GroqClientError):
        logger.exception("Collective negotiation strategy generation failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Collective negotiation strategy generation failed",
        ) from None

