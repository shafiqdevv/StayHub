class ListingServiceError(Exception):
    """Base exception for Listings domain service failures."""


class ListingNotFound(ListingServiceError):
    pass


class ListingAuthorizationError(ListingServiceError):
    pass


class InvalidListingState(ListingServiceError):
    pass


class ListingValidationError(ListingServiceError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("Listing data is invalid.")


class ListingVerificationRequired(ListingServiceError):
    pass


class ListingVerificationUnavailable(ListingServiceError):
    pass
