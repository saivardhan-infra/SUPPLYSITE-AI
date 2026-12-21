from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.agents.fairness_evaluation_agent import (
    FairnessEvaluationAgent,
    FairnessEvaluationError,
)
from app.agents.fairness_experiment_agent import (
    FairnessExperimentAgent,
    FairnessExperimentError,
)
from app.agents.fairness_simulation_agent import (
    FairnessSimulationAgent,
    FairnessSimulationError,
)
from app.database import get_db
from app.schemas.fairness import (
    FairnessEvaluationRequest,
    FairnessEvaluationResponse,
)
from app.schemas.fairness_experiment import (
    FairnessExperimentRequest,
    FairnessExperimentResponse,
)
from app.schemas.fairness_simulation import (
    FairnessSimulationRequest,
    FairnessSimulationResponse,
)
from app.services import buyer_service, vehicle_service

router = APIRouter()


@router.post(
    "/evaluate",
    response_model=FairnessEvaluationResponse,
)
def evaluate_fairness(
    request: FairnessEvaluationRequest,
    db: Session = Depends(get_db),
) -> FairnessEvaluationResponse:
    buyers = buyer_service.get_buyers(db)
    buyers_by_id = {buyer.id: buyer for buyer in buyers}
    missing_buyer_ids = sorted(set(request.buyer_ids) - buyers_by_id.keys())
    if missing_buyer_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Buyer(s) not found: {missing_buyer_ids}",
        )

    vehicle = vehicle_service.get_vehicle(db, request.vehicle_id)
    if vehicle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehicle not found",
        )

    selected_buyers = [buyers_by_id[buyer_id] for buyer_id in request.buyer_ids]
    try:
        return FairnessEvaluationAgent().evaluate(
            buyers=selected_buyers,
            vehicle=vehicle,
            buyer_ids=request.buyer_ids,
            hypothetical_benefit_allocations=(
                request.hypothetical_benefit_allocations
            ),
        )
    except FairnessEvaluationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None


@router.post(
    "/simulate",
    response_model=FairnessSimulationResponse,
)
def simulate_fairness(
    request: FairnessSimulationRequest,
    db: Session = Depends(get_db),
) -> FairnessSimulationResponse:
    buyers = buyer_service.get_buyers(db)
    buyers_by_id = {buyer.id: buyer for buyer in buyers}
    missing_buyer_ids = sorted(set(request.buyer_ids) - buyers_by_id.keys())
    if missing_buyer_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Buyer(s) not found: {missing_buyer_ids}",
        )

    vehicle = vehicle_service.get_vehicle(db, request.vehicle_id)
    if vehicle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehicle not found",
        )

    selected_buyers = [buyers_by_id[buyer_id] for buyer_id in request.buyer_ids]
    try:
        return FairnessSimulationAgent().simulate(
            buyers=selected_buyers,
            vehicle=vehicle,
            request=request,
        )
    except FairnessSimulationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None


@router.post(
    "/experiments/simulate",
    response_model=FairnessExperimentResponse,
)
def simulate_fairness_experiment(
    request: FairnessExperimentRequest,
    db: Session = Depends(get_db),
) -> FairnessExperimentResponse:
    buyers = buyer_service.get_buyers(db)
    buyers_by_id = {buyer.id: buyer for buyer in buyers}
    requested_buyer_ids = {
        buyer_id
        for scenario in request.scenarios
        for buyer_id in scenario.buyer_ids
    }
    missing_buyer_ids = sorted(requested_buyer_ids - buyers_by_id.keys())
    if missing_buyer_ids:
        affected_scenarios = sorted(
            scenario.scenario_id
            for scenario in request.scenarios
            if set(scenario.buyer_ids).intersection(missing_buyer_ids)
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Buyer(s) not found: {missing_buyer_ids}; affected "
                f"scenario(s): {affected_scenarios}"
            ),
        )

    vehicle = vehicle_service.get_vehicle(db, request.vehicle_id)
    if vehicle is None:
        scenario_ids = sorted(
            scenario.scenario_id for scenario in request.scenarios
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Vehicle not found for scenario(s): {scenario_ids}",
        )

    try:
        return FairnessExperimentAgent().run_experiment(
            buyers=buyers,
            vehicle=vehicle,
            request=request,
        )
    except FairnessExperimentError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
