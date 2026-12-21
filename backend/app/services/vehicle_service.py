from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import ValidationError

from app.models.vehicle import Vehicle
from app.schemas.vehicle import VehicleCreate, VehicleUpdate


class VehicleUpdateValidationError(Exception):
    pass


def create_vehicle(db: Session, vehicle_data: VehicleCreate) -> Vehicle:
    vehicle = Vehicle(**vehicle_data.model_dump())
    db.add(vehicle)
    db.commit()
    db.refresh(vehicle)
    return vehicle


def get_vehicles(
    db: Session,
    manufacturer: str | None = None,
    vehicle_type: str | None = None,
    fuel_type: str | None = None,
    transmission: str | None = None,
) -> list[Vehicle]:
    statement = select(Vehicle)
    if manufacturer is not None:
        statement = statement.where(Vehicle.manufacturer == manufacturer)
    if vehicle_type is not None:
        statement = statement.where(Vehicle.vehicle_type == vehicle_type)
    if fuel_type is not None:
        statement = statement.where(Vehicle.fuel_type == fuel_type)
    if transmission is not None:
        statement = statement.where(Vehicle.transmission == transmission)

    return list(db.scalars(statement.order_by(Vehicle.id)).all())


def get_vehicles_by_ids(db: Session, vehicle_ids: list[int]) -> list[Vehicle]:
    if not vehicle_ids:
        return []
    statement = (
        select(Vehicle)
        .where(Vehicle.id.in_(vehicle_ids))
        .order_by(Vehicle.id)
    )
    return list(db.scalars(statement).all())


def get_vehicle(db: Session, vehicle_id: int) -> Vehicle | None:
    return db.get(Vehicle, vehicle_id)


def update_vehicle(
    db: Session,
    vehicle_id: int,
    vehicle_data: VehicleUpdate,
) -> Vehicle | None:
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        return None

    candidate_data = {
        field_name: getattr(vehicle, field_name)
        for field_name in VehicleCreate.model_fields
    }
    candidate_data.update(vehicle_data.model_dump(exclude_unset=True))
    try:
        validated_data = VehicleCreate.model_validate(candidate_data)
    except ValidationError as error:
        raise VehicleUpdateValidationError from error

    for field_name, value in validated_data.model_dump().items():
        setattr(vehicle, field_name, value)

    db.commit()
    db.refresh(vehicle)
    return vehicle


def delete_vehicle(db: Session, vehicle_id: int) -> bool:
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        return False

    db.delete(vehicle)
    db.commit()
    return True
