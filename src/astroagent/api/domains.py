from fastapi import APIRouter

from astroagent.domains import enabled_domains

router = APIRouter(prefix="/api/v1/domains", tags=["domains"])


@router.get("")
def list_domains():
    return {"domains": [d.public() for d in enabled_domains()]}
