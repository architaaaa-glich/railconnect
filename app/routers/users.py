"""The logged-in user's own profile."""
from fastapi import APIRouter, Depends

from app.deps import get_current_user
from app.models import User
from app.schemas import UserRead

router = APIRouter(prefix="/users", tags=["Accounts"])


@router.get("/me", response_model=UserRead)
def read_my_profile(user: User = Depends(get_current_user)):
    """Users can only ever see their own profile: the id comes from the token, not the URL."""
    return user
