from dataclasses import dataclass

from .exceptions import ListingVerificationUnavailable


@dataclass(frozen=True)
class VerificationResult:
    identity_verified: bool
    authority_verified: bool


def check_host_and_listing_verification(host_id, listing_id):
    del host_id, listing_id
    raise ListingVerificationUnavailable(
        "Host identity and listing-authority verification is unavailable."
    )
