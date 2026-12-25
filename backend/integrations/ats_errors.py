"""What can go wrong when talking to an ATS. ``api.exceptions`` turns these into the API's error shape."""
from __future__ import annotations

from proctoring.services import ProctorError


class AtsError(ProctorError):
    #: Seconds the vendor asked us to wait.
    retry_after: float = 0
    #: True when repeating the call later cannot create a duplicate and may succeed.
    retry_safe: bool = False

    def __init__(self, code: str, message: str, http_status: int = 409):
        super().__init__(code, message, http_status)


class AtsRejected(AtsError):
    """The vendor refused the request; repeating it will not help."""

    def __init__(self, message: str, code: str = 'ats_rejected', http_status: int = 502):
        super().__init__(code, message, http_status)


class AtsAuthFailed(AtsRejected):
    """Wrong or revoked credentials. Not a 401: that would read as the recruiter's own session ending."""

    def __init__(self, message: str):
        super().__init__(message, 'ats_credentials_rejected', 422)


class AtsPermissionDenied(AtsRejected):
    def __init__(self, message: str):
        super().__init__(message, 'ats_permission_denied', 422)


class AtsRateLimited(AtsError):
    retry_safe = True

    def __init__(self, vendor: str, retry_after: float):
        self.retry_after = retry_after
        super().__init__('ats_rate_limited', f'{vendor} is limiting requests. Try again in {int(retry_after) + 1} seconds.', 429)


class AtsUnavailable(AtsError):
    def __init__(self, message: str, *, retry_safe: bool):
        self.retry_safe = retry_safe
        super().__init__('ats_unavailable', message, 502)
