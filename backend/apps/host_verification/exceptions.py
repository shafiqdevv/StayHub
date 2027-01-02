class HostVerificationError(Exception):
    """Base exception for the host verification domain."""


class VerificationAuthorizationError(HostVerificationError):
    """The actor is not authorized to perform this operation."""


class VerificationNotFound(HostVerificationError):
    """The requested verification record does not exist."""


class InvalidVerificationState(HostVerificationError):
    """The requested operation is not allowed in the current state."""


class VerificationValidationError(HostVerificationError):
    """The supplied verification data is invalid."""


class VerificationEligibilityError(HostVerificationError):
    """The host or listing does not satisfy verification requirements."""