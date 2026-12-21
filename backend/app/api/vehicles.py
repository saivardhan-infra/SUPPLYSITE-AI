from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.agents.buyer_grouping_agent import BuyerGroupingAgent
from app.agents.vehicle_comparison_agent import VehicleComparisonAgent
from app.agents.vehicle_matching_agent import VehicleMatchingAgent
from app.database import get_db
from app.models.vehicle import Vehicle
from app.schemas.buyer import BuyerGroupResponse
from app.schemas.vehicle import (
    VehicleCreate,
    VehicleComparisonRequest,
    VehicleComparisonResponse,
    VehicleMatchingRequest,
    VehicleMatchingResponse,
    VehicleResponse,
    VehicleUpdate,
)
from app.services import buyer_service, vehicle_service
from app.services.vehicle_service import VehicleUpdateValidationError

router = APIRouter()


@router.post(
    "",
    response_model=VehicleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_vehicle(
    vehicle_data: VehicleCreate,
    db: Session = Depends(get_db),
) -> Vehicle:
    return vehicle_service.create_vehicle(db, vehicle_data)


@router.get("", response_model=list[VehicleResponse])
def list_vehicles(
    manufacturer: str | None = Query(default=None, min_length=1),
    vehicle_type: str | None = Query(default=None, min_length=1),
    fuel_type: str | None = Query(default=None, min_length=1),
    transmission: str | None = Query(default=None, min_length=1),
    db: Session = Depends(get_db),
) -> list[Vehicle]:
    return vehicle_service.get_vehicles(
        db,
        manufacturer=manufacturer,
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        transmission=transmission,
    )


@router.post("/match", response_model=VehicleMatchingResponse)
def match_vehicles(
    matching_request: VehicleMatchingRequest,
    db: Session = Depends(get_db),
) -> VehicleMatchingResponse:
    buyers = buyer_service.get_buyers(db)
    requested_buyer_ids = set(matching_request.buyer_ids)
    buyers_by_id = {buyer.id: buyer for buyer in buyers}
    missing_buyer_ids = sorted(requested_buyer_ids - buyers_by_id.keys())
    if missing_buyer_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Buyer(s) not found: {missing_buyer_ids}",
        )

    selected_buyers = [
        buyers_by_id[buyer_id]
        for buyer_id in matching_request.buyer_ids
    ]
    grouping_result = BuyerGroupingAgent(
        min_group_size=matching_request.min_group_size,
        max_group_size=matching_request.max_group_size,
    ).group_buyers(selected_buyers)
    exact_groups = [
        group
        for group in grouping_result["groups"]
        if len(group["buyer_ids"]) == len(requested_buyer_ids)
        and set(group["buyer_ids"]) == requested_buyer_ids
    ]
    if len(exact_groups) != 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The requested buyers do not form exactly one compatible "
                "group within the specified group-size limits."
            ),
        )

    buyer_group = BuyerGroupResponse.model_validate(exact_groups[0])
    vehicles = vehicle_service.get_vehicles(db)
    matches = VehicleMatchingAgent().match_vehicles(buyer_group, vehicles)
    return VehicleMatchingResponse(matches=matches)


@router.post("/compare", response_model=VehicleComparisonResponse)
def compare_vehicles(
    comparison_request: VehicleComparisonRequest,
    db: Session = Depends(get_db),
) -> VehicleComparisonResponse:
    buyer_group = None
    if comparison_request.buyer_ids is not None:
        buyers = buyer_service.get_buyers(db)
        requested_buyer_ids = set(comparison_request.buyer_ids)
        buyers_by_id = {buyer.id: buyer for buyer in buyers}
        missing_buyer_ids = sorted(requested_buyer_ids - buyers_by_id.keys())
        if missing_buyer_ids:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Buyer(s) not found: {missing_buyer_ids}",
            )

        selected_buyers = [
            buyers_by_id[buyer_id]
            for buyer_id in comparison_request.buyer_ids
        ]
        grouping_result = BuyerGroupingAgent(
            min_group_size=comparison_request.min_group_size,
            max_group_size=comparison_request.max_group_size,
        ).group_buyers(selected_buyers)
        exact_groups = [
            group
            for group in grouping_result["groups"]
            if len(group["buyer_ids"]) == len(requested_buyer_ids)
            and set(group["buyer_ids"]) == requested_buyer_ids
        ]
        if len(exact_groups) != 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "The requested buyers do not form exactly one compatible "
                    "group within the specified group-size limits."
                ),
            )
        buyer_group = BuyerGroupResponse.model_validate(exact_groups[0])

    vehicles = vehicle_service.get_vehicles_by_ids(
        db,
        comparison_request.vehicle_ids,
    )
    found_vehicle_ids = {vehicle.id for vehicle in vehicles}
    missing_vehicle_ids = sorted(set(comparison_request.vehicle_ids) - found_vehicle_ids)
    if missing_vehicle_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Vehicle(s) not found: {missing_vehicle_ids}",
        )

    return VehicleComparisonAgent().compare_vehicles(
        vehicles=vehicles,
        vehicle_ids=comparison_request.vehicle_ids,
        buyer_group=buyer_group,
        criteria=comparison_request.criteria,
        sort_by=comparison_request.sort_by,
    )


@router.get("/{vehicle_id}", response_model=VehicleResponse)
def read_vehicle(
    vehicle_id: int,
    db: Session = Depends(get_db),
) -> Vehicle:
    vehicle = vehicle_service.get_vehicle(db, vehicle_id)
    if vehicle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehicle not found",
        )
    return vehicle


@router.patch("/{vehicle_id}", response_model=VehicleResponse)
def update_vehicle(
    vehicle_id: int,
    vehicle_data: VehicleUpdate,
    db: Session = Depends(get_db),
) -> Vehicle:
    try:
        vehicle = vehicle_service.update_vehicle(db, vehicle_id, vehicle_data)
    except VehicleUpdateValidationError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Update would make the vehicle data invalid",
        ) from None

    if vehicle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehicle not found",
        )
    return vehicle


@router.delete(
    "/{vehicle_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def remove_vehicle(
    vehicle_id: int,
    db: Session = Depends(get_db),
) -> Response:
    if not vehicle_service.delete_vehicle(db, vehicle_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehicle not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
