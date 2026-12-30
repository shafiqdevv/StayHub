# Listings API

The Listings API is mounted below `/api/v1/`. It uses the configured Django
`SessionAuthentication`; unsafe requests require the normal Django CSRF token.
Requests and responses use JSON. No bearer-token or temporary authentication
mechanism is introduced.

Host reads are scoped to the authenticated user's listings. Listing writes
delegate to the Listings services, which remain authoritative for host-role,
ownership, state, and publication checks. Staff endpoints require the
permissions shown below and the corresponding service rechecks permissions
for state-changing operations.

## Host endpoints

| Method and path | Authorization | Behavior |
| --- | --- | --- |
| `GET /api/v1/listings/` | Authenticated user; results scoped to own listings | Paginated listing collection |
| `POST /api/v1/listings/` | Authenticated user with the host role (service-enforced) | Create an incomplete draft; responds `201` |
| `GET /api/v1/listings/{listing_id}/` | Authenticated owner | Retrieve own listing or `404` |
| `PATCH /api/v1/listings/{listing_id}/` | Authenticated owner; service permits own draft/rejected listings only | Update listing fields |
| `PATCH /api/v1/listings/{listing_id}/address/` | Authenticated owner; service state rules apply | Update address |
| `PATCH /api/v1/listings/{listing_id}/rules/` | Authenticated owner; service state rules apply | Update listing rules |
| `POST /api/v1/listings/{listing_id}/photos/` | Authenticated owner; service state rules apply | Add a photo |
| `PATCH /api/v1/listings/{listing_id}/photos/{photo_id}/` | Authenticated owner; service state rules apply | Update a photo |
| `DELETE /api/v1/listings/{listing_id}/photos/{photo_id}/` | Authenticated owner; service state rules apply | Remove a photo; responds `204` |
| `POST /api/v1/listings/{listing_id}/submit/` | Authenticated owner; service validates completeness and state | Submit for review |
| `POST /api/v1/listings/{listing_id}/archive/` | Authenticated owner; service permits draft/rejected only | Archive without permanent deletion |

Listing writes accept only the fields supported by their operation. `host`,
`host_id`, `status`, `archived_at`, database identifiers, and unknown fields
are rejected. Listing edits accept title, description, accommodation type,
booking mode, guest capacity, bedroom/bed/bathroom counts, nightly price,
currency, and cancellation policy. Address and rules accept their respective
model fields. Photo creation requires `storage_key`; updates may change photo
metadata, including storage key.

## Staff endpoints

| Method and path | Authorization | Behavior |
| --- | --- | --- |
| `GET /api/v1/staff/listings/` | Staff with `listings.moderate_listing` | Paginated pending-review collection |
| `GET /api/v1/staff/listings/{listing_id}/` | Staff with `listings.moderate_listing` or `listings.suspend_listing` | Retrieve moderation details |
| `POST /api/v1/staff/listings/{listing_id}/approve/` | Staff with `listings.moderate_listing` | Approve pending listing; verification boundary must confirm identity and authority |
| `POST /api/v1/staff/listings/{listing_id}/reject/` | Staff with `listings.moderate_listing` | Reject pending listing; requires `reason` |
| `POST /api/v1/staff/listings/{listing_id}/suspend/` | Staff with `listings.suspend_listing` | Suspend approved listing; requires `reason` |
| `POST /api/v1/staff/listings/{listing_id}/reinstate/` | Staff with `listings.suspend_listing` | Reinstate suspended listing after verification succeeds |

The response for an action contains the resulting listing representation.
Approval is a moderation decision only; `approved` does not by itself mean
that a listing is publicly available or bookable.

## Response and privacy

Successful listing responses include listing fields, status, timestamps,
address, rules, and photo identifiers and safe metadata. Exact address data
and coordinates are returned only to the listing's authenticated host or
authorized staff. Other users cannot retrieve the object through these
endpoints.

Photo responses never contain object-storage keys or URLs. A public/signed
photo URL is not exposed because no safe URL provider is implemented.
Responses do not include host contact data or identity-verification data.

Collections use page-number pagination with `page` and optional `page_size`
(default 20, maximum 100). Responses use `count`, `next`, `previous`, and
`results`.

Errors use an RFC 9457-style Problem Details object:

```json
{
  "type": "about:blank",
  "title": "Bad Request",
  "status": 400,
  "detail": "The request could not be completed.",
  "instance": "/api/v1/listings/",
  "errors": {
    "field": ["Validation message."]
  }
}
```

`errors` is included when there are field-level errors. Common domain mappings
are `400` for invalid input, `403` for authorization failure, `404` for a
missing/inaccessible host listing, `409` for an invalid current state or
failed verification prerequisite, and `503` when the verification boundary
is unavailable. The project does not yet provide a server-generated
correlation/request ID.
