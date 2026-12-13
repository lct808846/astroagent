"""Expose the same authenticated handlers for account and project resources."""

from functools import partial
from inspect import signature

from fastapi import APIRouter

PROJECT_PREFIX = "/api/v1/projects/{project_id}/"


class ResourceRouter(APIRouter):
    """Bind an absent project on account routes, never from an optional query argument."""

    def add_api_route(self, path, endpoint, **options):
        super().add_api_route(path, endpoint, **options)
        if not path.startswith(PROJECT_PREFIX) or path.endswith("/snapshot"):
            return
        account_path = path.replace(PROJECT_PREFIX, "/api/v1/account/", 1)
        bound = partial(endpoint, project_id=None)
        # Resolve postponed annotations in the original module before binding.
        original = signature(endpoint, eval_str=True)
        bound.__signature__ = original.replace(
            parameters=[p for name, p in original.parameters.items() if name != "project_id"]
        )
        bound.__name__ = f"account_{endpoint.__name__}"
        super().add_api_route(account_path, bound, **options)


def project_key(value):
    return str(value) if value is not None else None
