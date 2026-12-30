# StayHub Database Design

## 1. Document purpose and status

This document consolidates StayHub's approved conceptual ERDs and recommended PostgreSQL/Django technical design for architecture and implementation planning.

**Status:** Ten business domains are documented across 11 approved Django Apps. The baseline contains 54 currently named database tables. Technical recommendations in this document are labeled separately from approved business decisions and reuse the existing tables; no additional table is proposed. The previously mentioned sixth Booking table remains undefined and unapproved; it is not included in the count.

## 2. Database architecture

### Approved technology direction

- **Database:** PostgreSQL.
- **Backend architecture:** Django modular monolith.
- **User model:** Implement a custom Django User model before the first database migration.
- **Identifiers:** Use UUID identifiers for major entities.
- **Money:** Represent monetary values securely; do not use floating-point types for money.
- **Integrity and concurrency:** Use database constraints and transaction safety to protect data integrity.

### Recommended database conventions

- Use PostgreSQL's native `uuid` type and Django `UUIDField(default=uuid.uuid4)` for primary keys. Prefer UUIDs for all domain entities, including history and association rows, unless a specific reviewed exception is justified.
- Store timestamps as timezone-aware PostgreSQL `timestamptz`; use Django timezone-aware datetimes with `USE_TZ=True` and UTC for persisted instants. Use `DATE` for accommodation check-in/check-out calendar dates, interpreted in the listing's local market.
- Use `created_at` and `updated_at` consistently on mutable records. Append-only history and ledger rows need `created_at`; do not imply mutable `updated_at` on immutable records. Set timestamps in the application consistently and retain database defaults as a defensive fallback where practical.
- Use PostgreSQL `NUMERIC`, mapped to Django `DecimalField`, never floating point. Recommended general amount precision is `NUMERIC(20,6)` with currency-specific rounding to the ISO 4217 minor-unit exponent at the payable/settlement boundary. Persist an uppercase ISO 4217 currency code with every monetary snapshot or ledger posting.
- Store country codes as uppercase ISO 3166-1 alpha-2 values. Validate actual country and currency membership in the application; a shape check alone does not prove a code is valid.
- Name Django foreign-key attributes for their target, conventionally `<target>_id` in the database. Use explicit, stable names for multi-column constraints and indexes.
- Add indexes for foreign keys and demonstrated query paths. PostgreSQL does not automatically index the referencing side of every foreign key. Avoid duplicate indexes already supplied by primary-key, unique, exclusion, or composite indexes.
- Use `transaction.atomic()` for state transitions and multi-row writes. Use database constraints for row-local and same-table invariants; use locked service transactions for cross-table rules that PostgreSQL cannot express as ordinary constraints.
- Keep provider network calls outside database transactions. Persist the intended state and use `transaction.on_commit()` or a worker that polls durable pending rows; make worker processing idempotent.
- Create the custom User model before the first migration. Apply schema changes through reviewed migrations; use staged nullable/backfill/constraint steps and concurrent index creation where table size and PostgreSQL migration constraints warrant it.

These are **recommended technical design** choices, not additional approved product requirements. Production PostgreSQL and Django versions should be selected from supported releases at implementation time.

## 3. Django Apps overview

The approved Django App inventory and current table count are:

1. `accounts`
2. `listings`
3. `bookings`
4. `payments`
5. `host_verification`
6. `reviews`
7. `messaging`
8. `wishlists`
9. `notifications`
10. `support`
11. `common`

The first 10 Apps correspond to the documented business domains. The `common` App provides shared utilities, base classes, and reusable infrastructure. No dedicated `common` database tables have been approved.

**Baseline:** 10 business domains, 11 Django Apps, and 54 currently named tables. The five named Booking tables are the approved set currently documented; the previously mentioned sixth table is undefined and unapproved.

## 4. Accounts ERD

**Status: Approved design; implementation details listed as unresolved remain open.**

**Django App:** `accounts`

**Responsibility:** User accounts, authentication identities, profiles, ordinary user roles, and contact verification.

### `users`

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | User identifier |
| `email` | Email | Required, unique | User email address |
| `password` | String | Required; securely managed by Django | Password credential |
| `first_name` | String | Required | First name |
| `last_name` | String | Required | Last name |
| `is_active` | Boolean | Not specified | Account active state |
| `is_staff` | Boolean | Not specified | Django staff flag |
| `is_superuser` | Boolean | Not specified | Django superuser flag |
| `date_joined` | Timestamp | Not specified | Account creation/join time |
| `updated_at` | Timestamp | Not specified | Last update time |

A custom Django User model must be established before the first migration.

### `user_profiles`

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Profile identifier |
| `user_id` | UUID | Foreign key to `users.id`; unique; Django `CASCADE` on user deletion | Owning user |
| `phone_number` | String | Not specified | Profile phone number |
| `profile_photo` | String | Not specified | Profile photo reference |
| `preferred_language` | String | Not specified | Preferred language |
| `created_at` | Timestamp | Not specified | Creation time |
| `updated_at` | Timestamp | Not specified | Last update time |

Every user must have exactly one profile. The supported `create_user` and `create_superuser` manager methods create the User and UserProfile together in one database transaction; no Django signal is used. The OneToOne constraint enforces at most one profile per user, while manager creation provides the exactly-one application invariant. Profiles cannot be deleted independently.

### `user_roles`

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Role assignment identifier |
| `user_id` | UUID | Foreign key to `users.id`; Django `CASCADE` on user deletion | User assigned the role |
| `role` | String | Guest or host | Ordinary user role |
| `created_at` | Timestamp | Not specified | Assignment creation time |

**Unique constraint:** (`user_id`, `role`).

One user may have both Guest and Host roles. Admin and Support access must use Django Groups and Permissions, not ordinary user roles. Host verification status belongs to the `host_verification` domain, not `user_roles`.

### `contact_verifications`

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Verification record identifier |
| `user_id` | UUID | Foreign key to `users.id`; Django `CASCADE` on user deletion | User associated with verification |
| `contact_type` | String | `email` or `phone` | Contact verification type |
| `challenge_digest` | Binary | Nullable; PostgreSQL check: NULL or exactly 32 bytes | Keyed HMAC-SHA-256 digest; never store the raw OTP |
| `expires_at` | Timestamp | Required | Challenge expiration time |
| `attempt_count` | Nonnegative integer | Default 0; maximum 5 | Failed verification attempts |
| `verified_at` | Timestamp | Nullable | Time verification completed |
| `created_at` | Timestamp | Required | Record creation time |

One user may have multiple contact verification records. The digest is cleared after successful verification, exhaustion, replacement, contact changes, or expiration when checked. Expiration cleanup is lazy.

### Approved technical decisions

- Generate OTPs securely and store only a keyed HMAC-SHA-256 digest. The HMAC key is a secret and must not be logged or stored in the database.
- Set challenge lifetime to 10 minutes, allow at most 5 failed attempts, enforce a 60-second resend cooldown, and allow at most 5 issued challenges per hour per user/contact type.
- Check expiration during verification. If an expired challenge is checked, clear its digest; no proactive expiry cleanup is required.
- Enforce `challenge_digest IS NULL OR octet_length(challenge_digest) = 32` in PostgreSQL in addition to the application-generated 32-byte digest.
- Use Django `CASCADE` for the user relationships to `user_profiles`, `user_roles`, and `contact_verifications`. Production account erasure must use an explicit account-erasure workflow, not routine direct deletion. That workflow is not implemented here.

### Unresolved technical details

- Detailed normalization behavior for internationalized email addresses beyond the recommended trim/lowercase policy.
- Account status and email/phone verification behavior.

### Recommended technical design

- Enforce case-insensitive email uniqueness using the expression index in Database constraints and integrity; normalize by trimming and lowercasing before storage. Keep Django's custom User model as the authentication authority and establish it before the first migration.
- Follow the approved OTP lifecycle above: generate codes securely, store only the keyed HMAC-SHA-256 digest, enforce expiration and attempt/issuance limits, clear digests on the approved lifecycle events, and never log OTP values.
- Use `is_active` to prevent authentication for disabled accounts. Require email and phone verification for hosts before public listing publication, as specified in Host Verification; do not conflate `is_staff`/`is_superuser` with ordinary guest/host roles.

## 5. Listings ERD

**Status: Approved design; implementation details listed as unresolved remain open.**

**Django App:** `listings`

**Responsibility:** Accommodations, listing details, addresses, photos, amenities, availability, and listing rules.

### `listings`

**Implementation status:** The Listing and related address, photo, amenity,
availability, and rules models are implemented. Listings services enforce draft
editing, publication completeness, moderation transitions, suspension,
reinstatement, and archival. Host Verification remains a separate domain; its
current Listings boundary fails closed until an implementation can confirm
both host identity and listing authority.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Listing identifier |
| `host_id` | UUID | Foreign key to `users.id`; `PROTECT` | Listing host |
| `title` | VARCHAR(255) | Not specified | Listing title |
| `description` | TEXT | Not specified | Listing description |
| `accommodation_type` | VARCHAR(32) | Nullable; approved value check | Accommodation type |
| `status` | VARCHAR(32) | Non-null; approved value check | Listing review/publication status |
| `booking_mode` | VARCHAR(16) | Nullable; approved value check | Booking mode |
| `max_guests` | SMALLINT | Not specified | Maximum guest count |
| `bedrooms` | SMALLINT | Not specified | Bedroom count |
| `beds` | SMALLINT | Not specified | Bed count |
| `bathrooms` | NUMERIC(4,1) | Nullable; nonnegative; 0.5 increments | Bathroom quantity |
| `nightly_price` | NUMERIC(20,6) | Nullable; nonnegative; do not use FLOAT | Nightly price |
| `currency` | CHAR(3) | Nullable; EUR default; uppercase three-letter shape | Currency code |
| `cancellation_policy` | VARCHAR(32) | Nullable; approved value check | Cancellation policy |
| `created_at` | TIMESTAMPTZ | Non-null | Creation time |
| `updated_at` | TIMESTAMPTZ | Non-null | Last update time |
| `archived_at` | TIMESTAMPTZ | Nullable | Listing archival timestamp |

**Listing statuses:** `draft`, `pending_review`, `approved`, `rejected`, `suspended`.

**Booking modes:** `instant`, `request`.

**Accommodation types:** `apartment`, `house`, `villa`, `private_room`,
`shared_room`, `cabin`, `guesthouse`, `unique_stays`.

**Cancellation policies:** `flexible`, `moderate`, `strict`.

Use NUMERIC, not FLOAT, for monetary values. The Listing currency field
remains extensible, while the centralized publication configuration currently
permits EUR only for the France launch.

The core table permits incomplete Draft Listings. Numeric constraints apply
only when a numeric value is provided; publication completeness is validated
by the Listings service and is not a database completeness constraint.
`archived_at` represents archive state only; it is separate from Listing
status.

The Listings service permits these status transitions:

| From | To | Action |
| --- | --- | --- |
| `draft` or `rejected` | `pending_review` | Host submits a complete listing |
| `pending_review` | `approved` | Authorized staff approves after identity and listing-authority verification |
| `pending_review` | `rejected` | Authorized staff rejects with a nonempty reason |
| `approved` | `suspended` | Authorized staff suspends with a nonempty reason |
| `suspended` | `approved` | Authorized staff reinstates after identity and listing-authority verification |

Hosts may edit only their own `draft` or `rejected` listings. Edits to rejected
listings leave them rejected until resubmission. Hosts may archive their own
draft or rejected listings; archival sets `archived_at` without changing
status. Archived listings cannot be edited or submitted. Approval alone does
not make a listing bookable; booking eligibility must also enforce current
host verification, listing authority, and booking-domain rules.

Submission requires title, description, accommodation type, booking mode,
capacity, bedroom/bed/bathroom details, a strictly positive nightly price,
EUR currency for the initial France launch, cancellation policy, a complete
country/city/postal-code/street address, valid listing rules, at least five
valid photos, and exactly one cover photo. Coordinates remain optional.
Drafts may have missing or incomplete pricing. Existing database constraints
continue to allow zero price values and zero where permitted for bedroom, bed,
and bathroom quantities; publication validation applies only the stricter
positive price rule.

### `listing_status_history`

An append-only audit record is created in the same transaction as each draft
creation, submission, moderation decision, suspension, reinstatement, or
archival action. A draft creation has a null previous status; archival records
the unchanged status in both status columns because `archived_at` represents
the archive state.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | History identifier |
| `listing_id` | UUID | Foreign key to `listings.id`; CASCADE | Listing |
| `actor_id` | UUID | Nullable; `SET_NULL` on user deletion | User who performed the action |
| `action` | VARCHAR(16) | Required; approved action value | Recorded operation |
| `previous_status` | VARCHAR(32) | Nullable; approved status value | Status before the operation |
| `new_status` | VARCHAR(32) | Required; approved status value | Status after the operation |
| `reason` | TEXT | Nullable; nonempty when present | Moderation/archive reason |
| `created_at` | TIMESTAMPTZ | Non-null | Event time |

The database constrains action/status values, valid action-specific transitions,
and mandatory rejection/suspension reasons. Indexes support listing history
ordered by time and action/time queries.
Application writes are append-only; Django Admin is read-only for this model.
PostgreSQL also rejects direct updates and deletes. Actor references use a
native database `ON DELETE SET NULL` foreign-key action. The trigger permits
the resulting nested referential-action update only when the referenced user
row is gone, `actor_id` alone changes to NULL, and PostgreSQL reports nested
trigger execution. Ordinary SQL cannot null an actor reference while its user
row still exists. The Django model uses `DO_NOTHING` so its deletion collector
does not issue an indistinguishable application-level update; the database
foreign key performs actor redaction during supported Django user deletion.
Other account foreign keys may independently prohibit direct SQL user deletion.
Downgrading to migration 0007 restores its stricter history trigger and
non-cascading actor foreign key; user deletion then fails closed until
migration 0008 is reapplied. The migration is reversible.

### `listing_addresses`

**Implementation status:** Implemented as `ListingAddress`.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Address identifier |
| `listing_id` | UUID | Foreign key to `listings.id`; unique; CASCADE | Associated listing |
| `country` | CHAR(2) | Nullable; FR default; uppercase ASCII shape | Country |
| `city` | VARCHAR(120) | Nullable for Draft | City |
| `postal_code` | VARCHAR(20) | Nullable for Draft | Postal code |
| `street_address` | VARCHAR(255) | Nullable for Draft | Street address |
| `latitude` | NUMERIC(9,6) | Nullable; paired with longitude; [-90,90] | Latitude |
| `longitude` | NUMERIC(9,6) | Nullable; paired with latitude; [-180,180] | Longitude |
| `created_at` | TIMESTAMPTZ | Non-null | Creation time |
| `updated_at` | TIMESTAMPTZ | Non-null | Last update time |

One listing has one address.
Publication completeness and public-address privacy remain future service
responsibilities. Exact street address and coordinates are not to be exposed
publicly before the approved booking state.

### `listing_photos`

**Implementation status:** Implemented as `ListingPhoto`; private storage-key
integration is not yet connected to a provider.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Photo identifier |
| `listing_id` | UUID | Foreign key to `listings.id`; CASCADE | Associated listing |
| `storage_key` | VARCHAR(512) | Non-null; relative private object key | Private storage reference |
| `caption` | VARCHAR(255) | Nullable | Photo caption |
| `display_order` | INTEGER | Nonnegative; default 0 | Display ordering value |
| `is_cover` | BOOLEAN | Default false | Whether this is the cover photo |
| `mime_type` | VARCHAR(127) | Nullable | Optional MIME metadata |
| `byte_size` | INTEGER | Nullable; nonnegative | Optional byte size |
| `width` | INTEGER | Nullable; positive | Optional width |
| `height` | INTEGER | Nullable; positive | Optional height |
| `created_at` | TIMESTAMPTZ | Non-null | Creation time |
| `updated_at` | TIMESTAMPTZ | Non-null | Last update time |

One listing may have multiple photos. Only one photo per listing may be marked as the cover photo. The recommended database backstop is a partial unique index on the listing reference for rows where `is_cover = TRUE` (see Database constraints and integrity).
At least five photos and exactly one cover are future publication requirements,
not database completeness constraints. Signed URLs, upload validation,
orphan cleanup, and cover replacement remain future responsibilities.

### `amenities`

**Implementation status:** Implemented as `Amenity`.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Amenity identifier |
| `name` | VARCHAR(120) | Unique; non-empty | Amenity name |
| `slug` | VARCHAR(120) | Unique; non-empty | Stable catalog identifier |
| `category` | VARCHAR(64) | Non-empty | Amenity category |
| `icon` | VARCHAR(512) | Nullable | Icon reference |
| `is_active` | BOOLEAN | Non-null; default true | Catalog availability |
| `created_at` | TIMESTAMPTZ | Non-null | Creation time |
| `updated_at` | TIMESTAMPTZ | Non-null | Last update time |

Amenities are reusable across listings and administrator-managed.
Deactivation does not remove existing Listing associations.

### `listing_amenities`

**Implementation status:** Implemented as `ListingAmenity`.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Listing-amenity association identifier |
| `listing_id` | UUID | Foreign key to `listings.id`; CASCADE | Associated listing |
| `amenity_id` | UUID | Foreign key to `amenities.id`; PROTECT | Associated amenity |

**Unique constraint:** (`listing_id`, `amenity_id`).

### `availability_blocks`

**Implementation status:** Implemented as `AvailabilityBlock`. PostgreSQL
`btree_gist` and an immediate Listing/date exclusion constraint prohibit
overlapping blocks for the same Listing.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Availability block identifier |
| `listing_id` | UUID | Foreign key to `listings.id`; CASCADE | Associated listing |
| `start_date` | DATE | Required | Start of unavailable period |
| `end_date` | DATE | Required; later than start_date | End of unavailable period |
| `reason` | VARCHAR(64) | Nullable | Optional reason |
| `created_at` | TIMESTAMPTZ | Non-null | Creation time |
| `updated_at` | TIMESTAMPTZ | Non-null | Last update time |

Availability blocks represent unavailable periods. Overlapping blocks for
the same Listing are prohibited by the PostgreSQL exclusion constraint.
Reservation/block conflicts will be handled by the shared Listing-row lock
protocol in the future Bookings implementation.

### `listing_rules`

**Implementation status:** Implemented as `ListingRules`.

| Field | Type | Nullability / constraints | Description |
| --- | --- | --- | --- |
| `id` | UUID | Primary key | Rules identifier |
| `listing_id` | UUID | Foreign key to `listings.id`; unique; CASCADE | Associated listing |
| `check_in_time` | TIME | Nullable; paired with check-out | Local check-in time |
| `check_out_time` | TIME | Nullable; paired with check-in | Local check-out time |
| `min_nights` | SMALLINT | Non-null; default 1; >=1 | Minimum stay |
| `max_nights` | SMALLINT | Nullable; >= min_nights | Maximum stay |
| `pets_allowed` | BOOLEAN | Non-null; default false | Pet policy |
| `smoking_allowed` | BOOLEAN | Non-null; default false | Smoking policy |
| `events_allowed` | BOOLEAN | Non-null; default false | Party/event policy |
| `children_allowed` | BOOLEAN | Non-null; default true | Children policy |
| `infants_allowed` | BOOLEAN | Non-null; default true | Infant policy |
| `additional_rules` | TEXT | Nullable; non-empty text only | Additional house rules |
| `created_at` | TIMESTAMPTZ | Non-null | Creation time |
| `updated_at` | TIMESTAMPTZ | Non-null | Last update time |

The Listing Rules model is intentionally limited to the fields above. Times
are local accommodation times rather than UTC timestamps.

### Unresolved technical details

- Remaining cross-domain `ON DELETE` policies for future dependent models.
- Retention and hard-purge policy for Listing-owned historical media and addresses.

No additional fields or behavior are implied by these unresolved items.

### Recommended technical design

- Treat availability blocks as half-open date ranges `[start_date, end_date)`, matching booking ranges, and enforce `end_date > start_date` with a database `CHECK`.
- Coordinate every availability-block write with reservation writes by locking the parent listing row in the Bookings transaction protocol. An exclusion constraint can reject block/block overlap in `availability_blocks`; reservation/block conflicts are checked under the shared listing lock because PostgreSQL does not provide an ordinary cross-table exclusion constraint.

## 6. Bookings ERD

**Status: Approved table set and business rules; detailed schema and lifecycle implementation remain unresolved.**

**Django App:** `bookings`

**Responsibility:** Accommodation reservations, booking pricing, booking lifecycle, and cancellations.

### Approved tables

#### `bookings`

Represents a guest reservation; references the guest and accommodation listing; stores check-in and check-out dates, guest count, and booking status; and uses UUID as its primary key. Exact columns and data types are unresolved.

#### `booking_pricing`

Stores the pricing breakdown of a booking, uses DECIMAL for monetary values, and references the related booking. Exact columns and data types are unresolved.

#### `booking_price_items`

Stores individual pricing components, such as accommodation price, cleaning fee, taxes, and discounts, and references `booking_pricing`. Exact columns and data types are unresolved.

#### `booking_status_history`

Records booking status changes and references the related booking. Exact columns and data types are unresolved.

#### `booking_cancellations`

Stores cancellation information and references the related booking. Exact columns and data types are unresolved.

The five tables above are the currently defined and approved Booking tables. A sixth table was previously mentioned but has not been defined or approved; it is intentionally not invented here.

### Approved business rules

- Only registered users can create bookings.
- A guest cannot book their own listing.
- Check-out must be later than check-in.
- Booking dates must not conflict with existing reservations.
- Both Instant Booking and Request to Book are supported.
- Only completed bookings are eligible for reviews.
- Host payouts occur after check-in, subject to payment rules.

### Unresolved technical details

- Exact booking columns and data types.
- Exact booking status transitions and cancellation/refund calculations.
- Exact `ON DELETE` policies.
- The previously mentioned sixth booking table remains undefined and unapproved.

### Recommended technical design

- Recommended booking states: `pending_host_approval` (Request to Book), `pending_payment` (Instant Booking or host-accepted request), `confirmed`, `expired`, `cancelled`, and `completed`. Record transitions in `booking_status_history`. Both pending states and `confirmed` block availability. `expired` and `cancelled` release it. `completed` is historical, set after the stay has ended, and is required for review eligibility. Final status names/transitions remain subject to product approval.
- Add an expiry timestamp to the existing `bookings` design (not a new table) for pending states. Recommended initial expiry windows: 24 hours for a Request to Book awaiting host response, and 15 minutes for an Instant Booking payment hold or a host-accepted request awaiting payment. Treat these as initial product defaults, not legal/provider guarantees. A Celery worker marks stale pending bookings `expired`; reservation processing also expires stale rows synchronously before allocating dates, so worker delay cannot extend a hold indefinitely.
- Transition an Instant Booking to `confirmed` only after the provider reports the required successful payment state. For Request to Book, require host approval and then the required successful payment state before confirmation. Exact authorization/capture behavior is subject to provider validation. Cancellation releases dates atomically when the booking transitions to `cancelled`; any provider refund is a separate asynchronous Payments operation and does not rewrite the booking history.
- Interpret each stay as a half-open date range `[check_in, check_out)`, allowing same-day checkout/check-in. Add a database `CHECK (check_out > check_in)`.
- Recommended PostgreSQL backstop for booking-vs-booking overlap: enable `btree_gist` and create a partial GiST exclusion constraint on listing equality and `daterange(check_in, check_out, '[)')` overlap for `pending_host_approval`, `pending_payment`, and `confirmed`. Expiration must transition a pending booking to `expired`, since a partial index cannot depend on the moving value of the current time.
- A normal constraint cannot compare bookings with `availability_blocks` in another table. Serialize every reservation create/date change and availability-block create/date change in `transaction.atomic()` by selecting the same parent listing row `FOR UPDATE`; while holding that lock, expire stale holds, check both tables for overlap, then write. Require every application write path to use this protocol. An exclusion constraint may also reject overlapping availability blocks themselves. The cross-table guarantee depends on restricting direct writes that bypass the service protocol.
- Check requested guest count against listing capacity in the same locked service transaction; a simple `CHECK` cannot compare values from the listing row.
- Use `booking_pricing` and `booking_price_items` as the immutable quote snapshot; do not add a pricing table. Snapshot currency, nightly rate(s), number of nights, accommodation subtotal, fees, taxes, discounts, and final total. Store nightly rates as itemized price components (one item per night or per contiguous same-rate segment); keep line amounts exact `NUMERIC(20,6)` values in the snapshot currency. Recommended convention: positive component amounts, with component type determining whether a line is added or deducted. The total is the deterministic sum of the signed components. Freeze the quote when the guest submits the request; any changed quote requires guest acceptance before confirmation. No separate guest service fee is included in the MVP; host commission is accounted for under Payments.
- Create/confirm/cancel/expire transitions and their history atomically. Never make a provider network call while holding the listing lock. Host payout remains after guest check-in, subject to Payments rules and provider/legal validation.

## 7. Payments ERD

**Status: Approved table set and business rules; detailed schema and implementation remain unresolved.**

**Django App:** `payments`

**Responsibility:** Payment processing, refunds, host payouts, provider events, and financial ledger records.

### Approved tables

#### `host_payment_accounts`

Stores host payout account information and references the host account. Raw bank account details must not be stored. The recommended reference target is the host's `users` row; exact columns remain unresolved.

#### `payment_attempts`

Stores payment attempts for bookings, references the related booking, and supports multiple payment attempts. Exact columns and data types are unresolved.

#### `refunds`

Stores refund records and references the related payment or booking. The recommended authoritative relationship is to the specific payment attempt, with the booking derived through it; exact columns remain unresolved.

#### `host_payouts`

Stores host payout transactions. Exact columns and data types are unresolved.

#### `payout_items`

Stores individual payout components and references `host_payouts`. Exact columns and data types are unresolved.

#### `payment_webhook_events`

Stores payment provider webhook events and supports idempotent event processing. The recommended unique provider/event constraint is described in Database constraints and integrity; exact columns remain unresolved.

#### `ledger_accounts`

Represents financial accounts within the system. Exact columns and data types are unresolved.

#### `ledger_entries`

Stores immutable financial transaction entries and follows double-entry accounting principles. Ledger entries must not be modified after creation. Exact columns, balancing mechanism, and data types are unresolved.

### Approved business rules

- Stripe is the preferred payment provider.
- Stripe Connect is the preferred host payout solution.
- Provider availability and eligibility remain subject to validation.
- StayHub earns revenue through host commission.
- No separate guest service fee is planned for the MVP.
- Host payouts are intended to occur after guest check-in.
- Refund ownership belongs to the Payments domain.
- Ledger entries must not be modified after creation.

### Unresolved technical details

- Exact columns and data types for all payment tables.
- Refund calculation rules.
- Host payout timing and legal requirements.
- Exact `ON DELETE` policies.

Secure money representation is an approved architectural requirement. The recommended representation is `NUMERIC(20,6)` with currency-specific rounding; exact supported currency set and final rounding policy remain to be validated.

### Recommended technical design

- Keep `payment_attempts`, `refunds`, `host_payment_accounts`, `host_payouts`, `payout_items`, and the internal ledger as StayHub records. Store provider identifiers, status, and minimal reconciliation metadata, not provider-managed bank credentials or raw bank account details. Stripe is preferred and Stripe Connect is preferred for payouts, but provider availability, country eligibility, and compliance requirements **require external validation**.
- Use one-to-many `bookings` → `payment_attempts`; failed attempts remain recorded and a booking may have multiple attempts. Recommend that each refund reference the specific payment attempt being refunded; derive the booking through that attempt rather than storing an ambiguous second parent. Record partial and multiple refunds as separate refund records, constrained in the service transaction against the refundable captured balance.
- Recommend `host_payment_accounts` reference the host `users` row and retain only the provider's connected-account identifier and verification state. Recommend `host_payouts` reference that account; `payout_items` reference the payout and the booking whose proceeds are being settled, with components for gross proceeds, host commission, refunds/adjustments, and net payout. This keeps booking-level reconciliation without adding tables. These are technical relationship recommendations, not newly approved business fields.
- Double-entry design without another table: each set of `ledger_entries` for one financial operation shares a posting-group UUID. Each entry references one `ledger_accounts` row, uses one currency per posting group, and records a positive amount plus debit/credit side. Recommend currency-specific ledger accounts and require entry currency to match the account. Require total debits to equal total credits per group and currency before posting. Post all entries and the source payment/refund/payout state change in one PostgreSQL transaction.
- Keep ledger postings traceable to an existing internal source. Recommended design: each entry references exactly one `payment_attempts`, `refunds`, or `host_payouts` record, with a database check enforcing one source and foreign keys enforcing it exists; all entries in a posting group share the same source. Provider event IDs remain in `payment_webhook_events` and are not used as the internal accounting source. This adds relationships/fields to the existing ledger table, not a new table.
- Row-local `CHECK` constraints can require positive entry amount and valid side/currency shape but cannot sum sibling rows. Recommended enforcement is a deferred constraint trigger that validates group balance at commit, backed by the posting service performing the same check. Restrict ledger permissions/trigger behavior to prevent `UPDATE` or `DELETE`; correct mistakes only with linked reversing entries and a new posting. Use a unique source-event/idempotency reference so retries cannot post twice.
- Separate provider state from accounting state. `payment_attempts` and `payment_webhook_events` represent provider interactions; `ledger_entries` represent StayHub's internal financial truth. A webhook's unique provider/event key is inserted and claimed in the same transaction as its internal state transition/posting. Duplicate events become no-ops after the uniqueness conflict; verify provider signatures before accepting the event. Reconcile provider balances and payouts asynchronously.
- Use the same uppercase ISO currency on every line in a posting group. Do not net different currencies in one balanced group; any future FX conversion requires linked, separately balanced currency groups and an approved rate/source policy.
- Payment attempt, refund, and payout states should be explicit and monotonic; exact names and provider mappings require provider validation. Never infer successful payment from a browser redirect. A payout is eligible only after guest check-in, with account ownership verified and provider/legal checks passed.
- Commission is revenue from the host. The MVP has no separate guest service fee. Tax collection, commission treatment, payout timing, and statutory record retention require qualified legal/accounting and provider validation; this document does not assert those requirements.

## 8. Host Verification ERD

**Status: Six-table database layer implemented. Provider integration and workflow services remain out of scope.**

**Django App:** `host_verification`

**Responsibility:** Persist host identity, professional-host business and per-listing authority verification attempts, supporting document references, and immutable status history.

### Implemented schema

All six tables use UUID primary keys and timezone-aware timestamps. Case, check, listing, and audit subject references use `PROTECT`; child attempts and historical records are retained. The app does not store raw identity numbers, dates of birth, provider payloads, or document bytes.

#### `host_verification_cases`

References the host user and stores `host_kind` (`individual` or `professional`), an opaque professional `business_subject_key`, the trusted host-classification review timestamp and reviewer, case status, submission/verification/closure timestamps, and creation/update timestamps. A partial unique constraint permits one current case per host; rejected, expired, revoked, and withdrawn cases remain as history and permit a replacement.

Case statuses: `draft`, `submitted`, `in_review`, `action_required`, `verified`, `rejected`, `expired`, `revoked`, and `withdrawn`. Database checks constrain valid status/kind values and timestamp/business-key consistency. A verified case requires reviewed host classification.

#### `identity_verification_checks`

Stores numbered identity-check attempts for a case. Attempts include status, decision source, opaque provider identifiers and sequence metadata, outcome/failure codes, requested/decision/validity timestamps, optional reviewer, and audit timestamps. Provider fields are nullable because no provider is selected. A partial unique constraint allows one active/current attempt per case; provider references/events and attempt numbers are unique where present.

#### `business_verifications`

Stores numbered business-check attempts for professional cases, with the same check metadata as identity checks plus the opaque case business-subject key. A composite foreign key binds each attempt to its case's subject. Business checks are required for professional hosts; individual cases cannot carry a business subject.

#### `verification_documents`

Stores a case-owned private object-storage key, optional 32-byte content digest, purpose (`identity`, `business`, `listing_authority`, or `supporting`), document status, media type, positive byte size, upload/review/retention/deletion timestamps, and optional uploader. The model validates storage-key shape; deletion clears the key and records a deletion timestamp. Document bytes are not stored in PostgreSQL. Admin metadata viewing requires the explicit `view_verification_document` permission and does not display the storage key or digest.

#### `listing_authorization_checks`

Stores numbered authority-check attempts for one case, listing, and responsible host, plus authority basis and common check metadata. Composite PostgreSQL foreign keys require the case host, check host, and listing host to match. A partial unique constraint permits only one current attempt per listing; expired or revoked attempts do not permanently block replacement.

#### `verification_status_history`

Stores UUID, case, subject type and optional typed subject reference, event type, previous/new status, optional reason code, optional actor, and creation timestamp. Checks bind each subject reference to the same case. Django application methods reject update/delete, and a PostgreSQL trigger rejects direct SQL update/delete.

### Constraints, lifecycle, and security

- Identity checks apply to every host; business checks apply to professional hosts; authority checks are separate for each listing. Email and phone verification remain in Accounts. Payout-account verification remains outside this module.
- Check statuses are `pending`, `in_review`, `action_required`, `verified`, `rejected`, `expired`, `revoked`, `failed`, and `superseded`. Document statuses are `uploaded`, `quarantined`, `accepted`, `rejected`, and `deleted`. Checks constrain valid status, attempt number, provider metadata, and status/timestamp combinations.
- Partial uniqueness is status-based and does not use a time-dependent index predicate. Eligibility must compare `valid_until` with the current timestamp. When a verified check expires, the future workflow service must lock the relevant case/listing, set the prior attempt to `expired` with a decision timestamp, append status history, and then create a replacement attempt in the same transaction.
- A database composite foreign key enforces case/listing host equality for authority checks. The cross-domain service must also recheck host role, case classification, current email/phone state, required identity/business checks, listing-specific authority, revocation, and current expiry before granting eligibility.
- `APPROVED` Listing status alone does not grant bookability. Listing approval/reinstatement consumes a fail-closed verification interface; public availability and booking eligibility require a separate cross-domain decision and are not implemented here.
- The history actor FK uses native PostgreSQL `ON DELETE SET NULL`. Its trigger permits only the nested FK actor-nulling update after the referenced user is gone and only if every other history column is unchanged. Ordinary SQL actor erasure, all other updates, and deletes fail. History remains present after actor deletion. Host deletion is separately protected by the case FK; data-retention/privacy obligations must be resolved before host-account deletion is supported.
- Manual reviews must use explicit staff permissions in the future workflow/API layer. This database phase does not implement a provider, provider callbacks, workflow services, APIs, co-host support, or payout verification.

### Next-phase transaction and product decisions

- Future state-changing services must use `transaction.atomic()`, lock the case before its checks, and use a consistent case → check/document lock order. Listing authority and Listings state changes must lock the Listing before the authority attempt, then recheck state and eligibility before commit. External provider calls must remain outside long database transactions; persist and audit their results in a short transaction.
- The verification adapter consumed by Listings must expose only fail-closed identity and listing-authority eligibility results; no provider payload or identity evidence crosses the boundary.
- Provider selection/availability, document retention and deletion policy, exact review permissions and workflow transitions, trusted-host classification policy, and handling/deletion of a host account with retained verification history remain explicit future decisions. No French legal requirements or provider capabilities are assumed here.

## 9. Reviews ERD

**Status: Approved table set and business rules; detailed schema and moderation workflow remain unresolved.**

**Django App:** `reviews`

**Responsibility:** Guest accommodation reviews, host replies, review reporting, and moderation.

### Approved tables

#### `reviews`

Represents a guest review of a completed stay. References the booking, listing, and guest; uses UUID as its primary key; stores the overall rating and review content; and stores creation and update timestamps. Exact columns and data types beyond these approved details are unresolved.

#### `review_category_ratings`

Stores individual category ratings and references the related review. Exact columns and data types are unresolved.

#### `review_photos`

Stores photos attached to reviews and references the related review. Exact columns and data types are unresolved.

#### `review_replies`

Stores the host's public reply and references the related review. Exact columns and data types are unresolved.

#### `review_reports`

Stores reports about inappropriate reviews and references the related review. Exact columns and data types are unresolved.

#### `review_moderation_actions`

Stores moderation actions and references the related review. Exact columns and data types are unresolved.

### Approved business rules

- Only guests with completed bookings can submit reviews.
- Each booking may have only one guest review.
- The review concerns the accommodation and stay.
- The review listing must match the booking listing.
- Only the relevant host may reply.
- Each review may have only one host reply.
- Hosts cannot review guests in the MVP.
- Reciprocal reviews are deferred.

### Unresolved technical details

- Rating scale and database constraints.
- Review editing and publication rules.
- Moderation status transitions.
- Review photo storage.
- Exact `ON DELETE` policies.

### Recommended technical design

- Enforce one review per booking with a unique constraint on the review's booking reference and one reply per review with a unique constraint on the reply's review reference.
- Preserve all three approved review references (booking, listing, guest). To prevent mismatches at the database boundary, use a composite foreign key from the review's `(booking, listing, guest)` references to the corresponding booking tuple, backed by a unique constraint on that tuple in `bookings`. The booking identifier remains its primary key; this composite uniqueness exists to support the integrity relationship.
- In the review creation service transaction, require the referenced booking to be completed, require the requester to be that booking's guest, and require the review listing to be the booking listing. These cross-row state/authorization checks cannot be expressed as ordinary `CHECK` constraints. Completed bookings should not transition back to an active state.
- Authorize replies by comparing the actor to the host of the reviewed listing in the service layer. Do not trust a client-supplied host identity. Enforce rating range and any category rating bounds with `CHECK` constraints once the approved scale is selected.
- Keep host-to-guest and reciprocal reviews deferred beyond the MVP. Store review photo objects outside PostgreSQL and retain only private object references/metadata; apply review moderation and deletion policy before exposing content.

## 10. Messaging ERD

**Status: Approved table set and business rules; detailed schema and delivery implementation remain unresolved.**

**Django App:** `messaging`

**Responsibility:** Private guest-host conversations, messages, attachments, and conversation reporting.

### Approved tables

#### `conversations`

Represents a private conversation between users and may be associated with a booking. Exact columns and data types are unresolved.

#### `conversation_participants`

Stores conversation participants, references the conversation and user, and supports participant-specific conversation data. Exact columns and data types are unresolved.

#### `messages`

Stores messages sent within conversations, references the conversation and sender, and supports text messages. Exact columns and data types are unresolved.

#### `message_attachments`

Stores attachments associated with messages, references the related message, and supports image attachments. Exact columns and data types are unresolved.

#### `conversation_reports`

Stores reports concerning conversations and references the related conversation. Exact columns and data types are unresolved.

### Approved business rules

- Guest-host messaging is supported.
- Messaging supports text and images.
- Real-time messaging and notifications are supported.
- PostgreSQL remains the source of truth.
- WebSockets may be used for real-time delivery.
- Support ticket communication must remain separate from guest-host messaging.
- Only authorized conversation participants may access private messages.

### Unresolved technical details

- Conversation creation and uniqueness rules.
- Attachment storage and validation.
- WebSocket authentication and authorization.
- Message reporting and moderation lifecycle.
- Exact `ON DELETE` policies.

### Recommended technical design

- Enforce one participant row per `(conversation, user)`. Keep participant membership records while messages reference them; if a participant is removed from access, deactivate membership rather than deleting history needed for referential integrity.
- Enforce that a message sender is a participant using a composite foreign key from `(conversation, sender)` to the unique `(conversation, user)` participant pair. Every message read, attachment fetch, WebSocket subscription, and send operation must also authorize the current user against conversation membership in the service layer; database relationships alone do not secure reads.
- Use participant-specific read state already supported by `conversation_participants`: recommend a `last_read_at` timestamp and derive unread messages from later messages in that conversation. This avoids a per-message read-receipt table for the MVP.
- Keep PostgreSQL as the persistent source of truth. WebSockets may deliver transient updates, but clients recover from persisted messages. Publish real-time notifications only after the message transaction commits.
- Store image bytes in private object storage, not PostgreSQL. Validate size, content type, actual file signature, and access rights before accepting an attachment; serve through short-lived authorized URLs.
- Keep customer support communication in `support`, never in guest-host conversations. Report state and moderation transitions should be auditable; exact workflow remains a product decision.

## 11. Wishlists ERD

**Status: Approved table set and business rules; remaining schema and privacy details remain unresolved.**

**Django App:** `wishlists`

**Responsibility:** Personal wishlists and saved accommodation listings.

### Approved tables

#### `wishlists`

Represents a personal wishlist, references its owner, uses UUID as its primary key, and stores the wishlist name and creation/update timestamps. Exact data types and remaining columns are unresolved.

#### `wishlist_items`

Represents a saved accommodation, references the wishlist and listing, uses UUID as its primary key, and stores the creation timestamp. Exact data types and remaining columns are unresolved.

### Relationships

- One user may have multiple wishlists.
- One wishlist may contain multiple listings.
- One listing may belong to multiple wishlists.

### Approved business rules

- Users may create multiple personal wishlists.
- The same listing must not appear twice in one wishlist.
- Only the wishlist owner may modify it.
- Collaborative wishlists are deferred beyond the MVP.
- Wishlist activity logs are deferred beyond the MVP.

### Unresolved technical details

- Wishlist naming and uniqueness rules.
- Exact `ON DELETE` policies.

### Recommended technical design

- Enforce uniqueness on `(wishlist, listing)` in `wishlist_items`; this is the database backstop for the no-duplicate-listing business rule.
- Enforce that a wishlist's owner is the only user allowed to create, rename, or remove its items in the service layer. Keep the owner relationship immutable for the MVP; do not add collaborative membership.
- Default personal wishlists to private. If public sharing is later approved, introduce an explicit visibility policy rather than relying on guessable identifiers.
- Do not create activity-log tables for the MVP. Collaborative wishlists and activity logs remain deferred.

## 12. Notifications ERD

**Status: Approved table set and business rules; detailed schema and delivery behavior remain unresolved.**

**Django App:** `notifications`

**Responsibility:** In-app notifications, email notifications, delivery preferences, templates, and delivery tracking.

### Approved tables

#### `notifications`

Represents a notification for a user and references the recipient user. Exact columns and data types are unresolved.

#### `notification_deliveries`

Stores notification delivery records and references the notification. Exact columns and data types are unresolved.

#### `notification_preferences`

Stores user notification preferences and references the user. Exact columns and data types are unresolved.

#### `notification_templates`

Stores reusable notification templates. Exact columns and data types are unresolved.

#### `notification_delivery_attempts`

Records individual delivery attempts and references the notification delivery. Exact columns and data types are unresolved.

### Approved business rules

- In-app and email notifications are supported in the MVP.
- Push notifications are deferred beyond the MVP.
- Users may configure applicable notification preferences.
- Delivery attempts must be trackable.
- Notification templates support reusable content.
- Background delivery may use Celery.

### Unresolved technical details

- Notification types and event mapping.
- Whether any event needs a typed foreign-key reference to a related domain object.
- Exact `ON DELETE` policies.

### Recommended technical design

- Keep notifications and delivery state persisted in PostgreSQL; Celery is a worker/transport mechanism, not the source of truth. Create the notification and its channel delivery rows atomically with the originating business transaction where possible. Workers poll durable pending rows and claim them using short `SELECT ... FOR UPDATE SKIP LOCKED` transactions; perform provider calls after the claim transaction.
- Recommended delivery lifecycle: `pending` → `processing` → `sent`/`delivered`, or retryable failure → `pending` with a next-attempt time, and finally terminal `failed`. Treat provider acceptance as `sent`; use `delivered` only when the provider confirms delivery. Append every attempt to `notification_delivery_attempts`.
- Delivery is at-least-once: a worker may crash after an external provider accepts a message but before the database records success. Retry transient errors up to five retries after the initial attempt, using capped exponential delays (recommended schedule: 1, 5, 15, 60, and 240 minutes, with jitter). Do not retry permanent recipient/content/provider errors; mark terminal `failed` and surface operational metrics. Make each delivery idempotent using a stable notification/channel key and provider idempotency support where available; where the provider offers no idempotency, duplicate external delivery cannot be completely ruled out.
- Enforce one delivery per `(notification, channel)`, one preference per `(user, notification type, channel)`, and template uniqueness per `(template key, channel, locale)`. These keys are recommended technical design and require the corresponding fields in final schemas.
- Represent in-app read state with a nullable `read_at` timestamp on the notification; unread means `read_at IS NULL`. Email delivery state does not change in-app read state. Users may configure applicable in-app/email preferences; push remains deferred beyond the MVP.
- Render reusable templates into a persisted notification content snapshot before sending, so later template edits do not change queued messages. Keep templates keyed by stable purpose, channel, and locale.
- Do not add a generic polymorphic domain-object foreign key for the MVP. Keep event type mapping explicit and persist a rendered notification/content snapshot; a navigation target may be included as non-authoritative content, not as an unvalidated database reference. Add a typed domain relationship only if a later approved requirement needs referential integrity.
- For payment webhooks, enforce unique `(provider, provider_event_id)`. Verify signatures, persist/claim the event, and apply the internal state transition in one transaction. A duplicate key must acknowledge/no-op without repeating financial effects. Retain enough event metadata for audit and replay without storing unnecessary sensitive payload data.

## 13. Support ERD

**Status: Approved table set and business rules; detailed schema and workflows remain unresolved.**

**Django App:** `support`

**Responsibility:** Customer support tickets, ticket communication, assignment history, and booking disputes.

### Approved tables

#### `support_tickets`

Represents a customer support request, references the requesting user, and may reference a booking. Exact columns and data types are unresolved.

#### `ticket_messages`

Stores communication within support tickets and references the related ticket and sender. Exact columns and data types are unresolved.

#### `ticket_attachments`

Stores attachments related to support tickets. The recommended canonical owner is the support ticket, as described below; exact columns and data types are unresolved.

#### `ticket_status_history`

Records ticket status changes and references the related ticket. Exact columns and data types are unresolved.

#### `ticket_assignment_history`

Records support ticket assignments and changes and references the related ticket. Exact columns and data types are unresolved.

#### `dispute_cases`

Represents a booking-related dispute and references the related booking and support ticket. Exact columns and data types are unresolved.

### Approved business rules

- Customer support is separate from guest-host messaging.
- Booking-related disputes are supported.
- Support tickets may be assigned to authorized staff.
- Ticket status and assignment changes must be recorded.
- Refund ownership remains in the Payments domain.
- Support communication must follow appropriate access controls.

### Unresolved technical details

- Ticket categories, priorities, and status transitions.
- Dispute lifecycle and resolution rules.
- Staff assignment behavior.
- Exact `ON DELETE` policies.

### Recommended technical design

- Make `support_tickets` the canonical owner of `ticket_attachments` for the MVP: each attachment belongs to exactly one ticket, not a generic object and not an implicitly shared message/attachment owner. Authorize download/upload through the ticket's access policy. If attachment-to-message association is later required, enforce that message and attachment ticket references match.
- Keep ticket messages, status history, assignment history, and dispute cases in the Support domain, separate from guest-host messaging. A dispute references its booking and support ticket; refunds remain owned by Payments and are initiated through the Payments domain rather than duplicated in Support.
- Enforce staff assignment and ticket/message/attachment access in the service layer using Django Groups and Permissions. Record every assignment and status change in the approved history tables in the same transaction as the current ticket update.
- Store attachment bytes in private object storage and validate them as for messaging attachments. Do not make support attachments public.

## 14. Database constraints and integrity

### Approved business requirements

- Enforce data integrity with database constraints where appropriate.
- Use transaction safety for operations that must be atomic.
- Use UUID identifiers for major entities.
- Use a secure, non-floating-point representation for monetary values.

### Recommended database constraints

These recommendations make the approved rules enforceable without adding tables. Constraint names should be stable and explicit in Django migrations.

| Invariant | Recommended database enforcement |
| --- | --- |
| Email is case-insensitively unique | Normalize email by trimming and lowercasing in the account service; enforce uniqueness with a unique expression index on `lower(email)` (or equivalent Django `UniqueConstraint(Lower(...))`) instead of relying on a case-sensitive unique constraint. Do not rely on application checks alone. |
| One profile per user | Unique constraint on `user_profiles.user_id`. |
| One instance of each ordinary role per user | Unique constraint on `(user_id, role)` and a `CHECK` limiting `role` to `guest` or `host`. |
| One address per listing | Unique constraint on `listing_addresses.listing_id`. |
| No duplicate listing amenity | Unique constraint on `(listing_id, amenity_id)`. |
| At most one cover photo per listing | Partial unique index on `listing_photos.listing_id WHERE is_cover = TRUE`. |
| Allowed listing status and booking mode | `CHECK` status is one of `draft`, `pending_review`, `approved`, `rejected`, `suspended`; `CHECK` booking mode is `instant` or `request`. |
| Valid availability interval | `CHECK (end_date > start_date)`; use half-open date intervals. |
| No booking overlap for a listing | `btree_gist` GiST exclusion constraint over listing equality and booking date-range overlap for `pending_host_approval`, `pending_payment`, and `confirmed`, as described in Bookings. |
| Booking dates valid | `CHECK (check_out > check_in)`. |
| Allowed booking lifecycle state | `CHECK` against `pending_host_approval`, `pending_payment`, `confirmed`, `expired`, `cancelled`, and `completed`, subject to product approval of the recommended state names. |
| One guest review per booking | Unique constraint on the review booking reference. |
| One host reply per review | Unique constraint on the reply review reference. |
| Review booking/listing/guest agree | Composite FK from review booking/listing/guest references to the corresponding booking tuple, backed by a unique constraint on that tuple; service validation additionally requires completed status. |
| No duplicate wishlist item | Unique constraint on `(wishlist_id, listing_id)`. |
| Message sender belongs to conversation | Unique `(conversation_id, user_id)` on participants plus composite FK from message `(conversation_id, sender_id)` to that participant pair. |
| Ticket attachment has one support owner | Direct FK from `ticket_attachments` to `support_tickets`; do not use a generic polymorphic owner. |
| Idempotent payment webhook | Unique constraint on `(provider, provider_event_id)`. |
| Idempotent payment/notification work | Unique provider idempotency key scoped to provider/operation; unique notification delivery per notification/channel; unique preference per user/type/channel; unique template key/channel/locale. |
| Valid monetary values | Use `NUMERIC(20,6)`, currency code, and nonnegative checks for non-ledger component magnitudes. Enforce total and currency consistency in the transaction/service; enforce posting-group ledger balance at commit as described in Payments. |
| Currency code shape | Require uppercase three-character code with a database shape check; validate membership in the ISO 4217 code set in the application. |
| Country code shape | Require uppercase two-character code with a database shape check; validate membership in ISO 3166-1 alpha-2 in the application. |
| Valid counts and coordinates | Add row-local checks after field nullability is fixed: guest capacity positive, room/bed counts nonnegative, latitude in [-90,90], longitude in [-180,180], and prices nonnegative. |

PostgreSQL `CHECK` constraints cannot validate values in another row/table or aggregate sibling rows. Use the documented exclusion constraint, composite foreign keys, deferred ledger constraint trigger, or locked service transaction as appropriate; do not treat a service-only check as a database constraint.

Standard Django `ForeignKey` fields do not directly express composite foreign keys or deferred aggregate constraint triggers. Keep ordinary ORM foreign keys for navigation, and add these PostgreSQL backstops with reviewed reversible SQL migrations (or an equivalent database-level mechanism); test them against the actual Django/PostgreSQL versions before implementation.

### Database constraints versus service-layer validation

**Database-enforced:** primary/foreign keys, uniqueness, row-local checks, the booking exclusion constraint, the partial cover-photo uniqueness constraint, and ledger posting-group balance enforcement. Use conditional/partial constraints for status-dependent invariants.

**Service-layer validation inside `transaction.atomic()`:** guest is not the listing host; listing host and verification prerequisites permit publication; capacity against the listing row; availability blocks versus bookings (serialized on the listing row); review is by the booking's guest and only after completion; only the listing's host may reply; authorization of conversation reads/sends and ticket access; payout eligibility and provider state; notification preference evaluation; and legal/provider validation. Where an invariant is representable as a constraint, retain that constraint as the race-safe backstop.

**Indexes:** Index every foreign-key column used for joins or deletion checks. Add indexes only for actual query paths: pending-booking expiry (`status`, expiry time), booking lookup by listing/status/date, message pagination by conversation/time/id, review pagination by listing/time, and pending notification delivery (`status`, next-attempt time). Unique, partial, exclusion, and composite indexes may cover these paths; avoid redundant indexes. Add listing search indexes after query patterns are measured; do not assume PostGIS or add a spatial extension before it is approved.

### Transaction and migration safety

- Default to PostgreSQL `READ COMMITTED` plus explicit row locks and constraints rather than raising isolation globally. Retry deadlocks/serialization failures only for idempotent transactions with bounded retries.
- Lock rows in a consistent order (listing before booking/availability state; source financial object before ledger posting) to reduce deadlocks. Never hold database locks while calling Stripe, email, KYC, storage, or other external services.
- Use an atomic migration for small changes. For large live tables, add nullable columns, backfill in batches, validate data, then add/validate constraints and set non-null in a later migration. Use concurrent index creation where supported and account for its non-atomic migration behavior.
- Install `btree_gist` through a reviewed migration before adding the exclusion constraint. Confirm production database permissions and test migration rollback/forward behavior. No application models or migrations are created by this design document.

## 15. Security, deletion, and data retention

### Security direction

- Use Django password hashing; never store raw passwords or OTPs. Keep payment credentials at the provider; store only provider account identifiers and minimal status metadata.
- Restrict verification documents and support/messaging attachments to private storage and authorized access. Encrypt sensitive retained documents at rest and in transit, minimize copies, and avoid including secrets or unnecessary personal data in webhook/worker logs.
- Use Django Groups and Permissions for staff; ordinary `guest`/`host` roles are not staff authorization. Enforce participant and ticket access on every read/write endpoint and WebSocket operation.
- Verify provider webhook signatures, process idempotently, and retain only the payload fields needed for audit/replay.

### Recommended retention and deletion matrix

Retention durations are not specified here. Apply the action below only for the stated purpose and period after qualified privacy/legal/accounting review. GDPR rights and statutory duties are fact-specific; this document is not a legal determination.

| Data area | Recommended retention action | Recommended relationship/deletion behavior |
| --- | --- | --- |
| User accounts | Keep while active. On an erasure request, deactivate promptly, then erase or anonymize personal fields that are not lawfully required. Preserve a non-identifying reference only where needed for a valid record/claim. | Do not cascade-delete a user referenced by bookings, reviews, financial records, or support history. Prefer `PROTECT`/`RESTRICT` plus anonymization. Remove disposable role/profile data only after dependent retention needs are checked. |
| Listings | Unpublish when host or listing eligibility ends. Soft-delete/archive rather than physically deleting a listing referenced by bookings or disputes. Purge unneeded photos/address data after retention and claims checks. | `PROTECT` historical booking references. `CASCADE` only listing-owned media and join rows after an authorized permanent purge; do not cascade through historical bookings. |
| Bookings | Retain the booking and its immutable pricing/status history for service, dispute, and accounting needs; minimize or anonymize personal data when no longer needed. | `PROTECT`/`RESTRICT` deletion while payment, refund, review, or dispute records depend on the booking. Do not cascade-delete booking history. |
| Financial records | Preserve payment, refund, payout, webhook audit, and immutable ledger records for the applicable statutory/accounting and dispute period; exact period requires external legal/accounting validation. Anonymize directly identifying data where lawful. | `PROTECT`/`RESTRICT`; never cascade-delete ledger entries or rewrite them. Correct with reversal entries. |
| Verification documents | Prefer delegated KYC storage. If StayHub must retain a document, restrict and encrypt it, set a documented short purpose-based retention period, then securely delete it after decision/appeal needs expire unless a legal hold applies. Retain minimal outcome/audit metadata separately where lawful. | Documents may be deleted independently of case/status history after review of dependencies. Do not cascade-delete required verification audit history. |
| Reviews | Retain published reviews and moderation evidence only as long as justified for marketplace integrity and legal obligations. Respond to valid erasure requests by removing or anonymizing author-identifying data where required; preserve moderation/legal-hold evidence only as permitted. | Do not cascade-delete a review solely because its user account is erased; apply the approved moderation/anonymization policy. |
| Messages | Define a purpose-based retention period before launch. On account erasure, remove or anonymize author identifiers/content where required while preserving the other participant's record or an active dispute only when lawful. Delete attachments with their owning message after holds expire. | Avoid cascading an entire conversation when one participant leaves. Retain participant/history references or anonymize them; use `PROTECT` while an active case/hold requires the messages. |
| Notifications | Keep in-app notification content only for a short product-defined period; retain delivery attempts only as long as needed for operational reliability and abuse investigation. Avoid storing message content in email delivery logs. | Dependent deliveries/attempts may `CASCADE` only when the notification reaches its approved purge point; user deletion should not delete financial/audit records. |
| Support tickets | Retain for resolution, complaint/dispute handling, and legally justified claims; redact unnecessary sensitive data and apply a legal hold only when appropriate. Delete attachments when their ticket retention ends. | `PROTECT` tickets linked to disputes or bookings while required; ticket-owned attachments may `CASCADE` only on authorized ticket purge after holds expire. |

### Deletion semantics

- Set Django `ForeignKey.on_delete` deliberately for every relation. Django `PROTECT` is enforced by the ORM collector; retain PostgreSQL foreign-key enforcement (`RESTRICT`/`NO ACTION`) as a backstop for direct SQL. Do not assume ORM deletion policy alone protects out-of-band database operations.
- **`CASCADE`:** only for disposable, strictly dependent rows (for example, listing-amenity join rows after permitted listing purge, or delivery attempts after notification purge). Never allow a cascade to erase financial or required audit history.
- **`PROTECT` / `RESTRICT`:** default for users, listings, bookings, payments, refunds, ledger entries, disputes, and records needed for audit/claims. Resolve erasure requests through anonymization where legally appropriate.
- **`SET_NULL`:** only for optional references where the parent may lawfully be erased without invalidating the child (for example, an optional booking association on a conversation or support ticket). The reference must be nullable; preserve required dispute/payment relationships.
- **Soft deletion:** use for accounts/listings that must disappear from active use but remain referenced. Do not overload `suspended` to mean deleted; final soft-delete representation is a field-level decision.
- **Anonymization:** preferred over deleting an entire historical aggregate when records must remain but personal identity is no longer necessary. Validate re-identification risk across linked tables.
- **Time-based retention:** implement scheduled purge/anonymization only after an approved retention schedule, hold checks, and audit record are defined. No durations are asserted in this document.

## 16. MVP boundaries and remaining decisions

### Preserved MVP decisions

- France is the initial market, with international expansion as the long-term direction.
- Support both Instant Booking and Request to Book; registered users only; individual and professional hosts.
- Reviews are one-way guest reviews of completed stays. Reciprocal reviews are deferred.
- Wishlists are personal; collaborative lists and activity logs are deferred.
- In-app and email notifications are in the MVP; push is deferred.
- Customer support remains separate from guest-host messaging.
- Stripe and Stripe Connect are preferred, subject to provider/country eligibility and external validation.
- The MVP has host commission and no separate guest service fee.
- No microservices, AI/LLM/RAG/agent schema, or additional infrastructure are introduced by this ERD.

### Remaining blockers for field-level schema approval

- Final columns, data types, and status vocabularies for remaining conceptual tables; rating scale; notification event/template catalog; and support categories/priorities.
- Product acceptance of the recommended booking hold defaults (24-hour host response and 15-minute payment hold) and exact state transitions, including cancellation/refund outcomes.
- Exact event-to-notification mapping and template catalog; the MVP recommendation is no generic polymorphic database reference.
- Verification status transitions/manual review; review editing/publication/moderation workflow; conversation creation uniqueness and attachment/WebSocket policies; wishlist naming uniqueness; and support assignment/dispute lifecycle.
- Payment/refund/payout status mapping, refund calculations, supported currencies and rounding policy, and final host payout timing.
- Legal/accounting determination of retention durations, taxes, commission treatment, statutory financial records, privacy/erasure exceptions, and payout timing.
- Provider/country validation for Stripe/Stripe Connect and selection of a delegated KYC provider.
- Confirm that production PostgreSQL supports `btree_gist` installation and deferred constraint triggers under the deployment role.
- Field-level deletion policy for every foreign key, including how optional references use `SET_NULL` and which dependent rows may `CASCADE`.
- The previously mentioned sixth Booking table remains undefined and unapproved. Do not include it in the ERD or table count unless a separate approval defines it.

The approved App inventory is complete at 11 Apps (10 business-domain Apps plus `common`); `common` has no approved database tables. The current baseline remains 54 named tables.

## 17. Implementation checklist

- [x] Record the approved 11-App inventory, 10 business domains, and 54 currently named tables.
- [x] Preserve the five named Booking tables; do not invent the unapproved sixth.
- [x] Establish PostgreSQL/Django UUID, UTC, decimal-money, currency, FK, constraint, index, transaction, and migration conventions for planning.
- [x] Define a recommended listing-lock and PostgreSQL exclusion strategy for booking concurrency and availability.
- [x] Define booking pricing snapshots using the existing pricing tables, without adding a table.
- [x] Define a recommended immutable, balanced, idempotent double-entry ledger using existing Payments tables.
- [x] Define cross-domain ownership and verification gates, database constraints, and service-layer checks.
- [x] Define notification/webhook delivery and idempotency behavior using existing durable tables.
- [x] Define support attachment ownership recommendation and a retention/deletion policy matrix.
- [ ] Approve remaining field-level schemas, enum/state catalogs, and exact per-FK deletion policies.
- [ ] Validate legal/accounting retention, tax, commission, payout, and privacy requirements with qualified experts.
- [ ] Validate provider/country eligibility and select payment/KYC providers.
- [ ] Review PostgreSQL extension/trigger deployment permissions and test the proposed constraints in an architecture spike.
- [ ] Only after these decisions, prepare implementation plans and migrations; keep the custom User model before the first migration.
