import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.collective_purchase_workflow import (
    CollectivePurchaseWorkflowRequest,
    CollectivePurchaseWorkflowResponse,
)
from app.services.collective_purchase_workflow_service import (
    CollectivePurchaseWorkflowService,
    WorkflowNotFoundError,
    WorkflowStrategyError,
    WorkflowValidationError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workflow", tags=["workflow"])
workflow_service = CollectivePurchaseWorkflowService()


def get_workflow_service() -> CollectivePurchaseWorkflowService:
    return workflow_service


@router.post(
    "/collective-purchase",
    response_model=CollectivePurchaseWorkflowResponse,
)
def run_collective_purchase_workflow(
    request: CollectivePurchaseWorkflowRequest,
    db: Session = Depends(get_db),
    service: CollectivePurchaseWorkflowService = Depends(get_workflow_service),
) -> CollectivePurchaseWorkflowResponse:
    try:
        return service.run(db, request)
    except WorkflowNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from None
    except WorkflowValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except WorkflowStrategyError:
        logger.exception("Collective purchase workflow strategy generation failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Collective negotiation strategy generation failed",
        ) from None
