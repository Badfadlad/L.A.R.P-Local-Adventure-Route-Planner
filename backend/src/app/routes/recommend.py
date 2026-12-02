"""Home-page recommendations: anonymous visitors get the rules parser, logged-in users may get Claude."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, get_optional_user
from app.models import User
from app.schemas.intent import RecommendationRequest, RecommendationResponse
from app.services import recommend as recommend_service

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.post("", response_model=RecommendationResponse)
def create_recommendations(
    data: RecommendationRequest,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    return recommend_service.recommend(db, data.prompt, user)
