from __future__ import annotations


class SynapseError(Exception):
    code = "synapse_error"
    status_code = 400

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFound(SynapseError):
    code = "not_found"
    status_code = 404


class Unauthorized(SynapseError):
    code = "unauthorized"
    status_code = 401


class Forbidden(SynapseError):
    code = "forbidden"
    status_code = 403


class Conflict(SynapseError):
    code = "version_conflict"
    status_code = 409


class ValidationFailure(SynapseError):
    code = "validation_failed"
    status_code = 422


class RateLimited(SynapseError):
    code = "rate_limited"
    status_code = 429


class Gone(SynapseError):
    code = "resource_closed"
    status_code = 410


class DependencyUnavailable(SynapseError):
    code = "dependency_unavailable"
    status_code = 503
