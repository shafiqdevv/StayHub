# StayHub Architecture Blueprint

## 1. Purpose, status, and decision labels

This blueprint describes a production-oriented architecture for the approved StayHub MVP and a path for later growth. The initial project foundation has since been created separately; it contains service scaffolding only and does not implement marketplace behavior.

- **Approved decision** identifies the product and database direction recorded in the root README and [the database design](../database/ERD_DESIGN.md).
- **Recommended engineering default** identifies a practical implementation choice that can be reviewed during planning.
- **Requires external validation** identifies legal, provider, country, or deployment constraints that must not be assumed.
- **Deferred beyond MVP** identifies an expressly deferred capability or an option that should not be built until justified.

The database baseline is **10 business domains, 11 approved Django Apps, and 54 currently named business tables**. No dedicated `common` database tables are approved. The previously mentioned sixth Booking table remains undefined and is not part of this architecture or table count. Django's own framework tables (such as auth, content type, migration, and session tables) are separate from this business-table baseline.

## 2. System architecture

### Approved direction

- StayHub is a marketplace for guests, individual hosts, and professional accommodation businesses.
- France is the initial launch market; international expansion is the longer-term direction.
- The backend is a Django modular monolith using Django REST Framework.
- The frontend is React with feature-based organization.
- PostgreSQL is the primary persistent database. Redis supports caching and messaging/task-broker needs; Celery runs background work.
- Docker is the development and deployment packaging direction. This design does not introduce microservices.

### Recommended system shape

```text
Browser
  ├── React application (static assets)
  └── HTTPS API / optional WebSocket connection
          │
     Reverse proxy / TLS
       ├── Django + DRF (one modular-monolith codebase)
       ├── Django ASGI endpoint for optional real-time messaging
       └── Private object-storage interface for uploaded media
                │
       ┌────────┴─────────┐
   PostgreSQL           Redis
 (persistent truth)  (cache/broker/channel layer)
                         │
                 Celery worker(s) + one Beat scheduler
                         │
            Email / Stripe / KYC / mapping providers
```

The Django web process, Celery workers, and Celery Beat use the same backend code and domain services but run as separate process roles. Scaling a worker or web process does not create a separately deployed business service.

### Component responsibilities

| Component | Responsibility |
| --- | --- |
| React | Guest and host user experiences, form interaction, and presentation of server-owned state. |
| Django / DRF | Authentication, authorization, API contract, validation, and orchestration of domain operations. |
| Django Apps | Own business rules and writes for their domain within one deployable monolith. |
| PostgreSQL | Durable source of truth for listings, availability, bookings, payments, ledger, messages, and other business records. Enforces relational and concurrency invariants. |
| Redis | Cache and Celery broker; also the recommended Django Channels layer for WebSocket fan-out if real-time messaging is enabled. It is not the authoritative store for bookings, payments, or messages. |
| Celery | Executes retryable, idempotent work outside HTTP requests and handles scheduled expiry/cleanup sweeps. |
| Docker | Provides reproducible local processes and deployable images; it is packaging, not an application boundary. |
| Reverse proxy | Terminates TLS, routes same-origin frontend/API traffic, enforces request-size/time limits, and adds trusted forwarding/security headers. |
| Object storage | Stores private photos and documents; PostgreSQL stores references and metadata, not image/document bytes. |
| External providers | Email delivery, payment processing, delegated identity checks, and optional mapping/geocoding. Each remains behind an adapter. |

## 3. Backend structure

### Proposed directory tree

```text
backend/
├── manage.py
├── config/
│   ├── __init__.py
│   ├── asgi.py
│   ├── wsgi.py
│   ├── urls.py
│   ├── celery.py
│   └── settings/
│       ├── __init__.py
│       ├── base.py
│       ├── development.py
│       ├── production.py
│       └── testing.py
├── application/
│   └── use_cases/
│       └── (cross-domain orchestration only when needed)
├── apps/
│   ├── accounts/
│   ├── listings/
│   ├── bookings/
│   ├── payments/
│   ├── host_verification/
│   ├── reviews/
│   ├── messaging/
│   ├── wishlists/
│   ├── notifications/
│   ├── support/
│   └── common/
└── tests/
    ├── integration/
    └── architecture/
```

Each Django App contains its own `apps.py`, domain models and migrations as needed, and `admin.py` where staff operations need Django Admin. Add `selectors.py`, `services.py`, `validators.py`, `tasks.py`, or `api/` only when the domain has a real need for them; the tree does not require empty files in every App.

An App with API behavior can organize its interface as:

```text
apps/<domain>/
├── api/
│   └── v1/
│       ├── serializers.py
│       ├── views.py
│       ├── permissions.py
│       └── urls.py
├── migrations/
├── models.py
├── selectors.py
├── services.py
└── tests/
```

Split these into packages when a file becomes difficult to navigate. Do not create separate Django projects, databases, or deployable services per App.

### Configuration and environments

- **`base.py`:** installed Apps and middleware, shared API/auth defaults, timezone (`USE_TZ=True`), static/media configuration, and logging shape.
- **`development.py`:** local-only debug behavior and developer-friendly diagnostics; never weaken production settings by inheriting development configuration.
- **`production.py`:** secure cookies, TLS/proxy handling, strict hosts, production logging, and required secret validation.
- **`testing.py`:** test-specific behavior while retaining PostgreSQL for constraint/concurrency tests.
- Read configuration from environment variables. Fail startup when required production variables are absent or malformed; do not silently use insecure secret defaults.
- Keep `.env` local and ignored. `.env.example` contains names only. In production use the deployment platform's secret injection mechanism; no particular paid secrets service is mandatory.
- Set the custom User model in project settings before the first migration. Treat a later user-model swap as a migration-risk event to avoid by planning first.

### API and shared infrastructure layout

Mount versioned API URLs below `/api/v1/`. `config/urls.py` includes the version router; domain Apps own their own URL patterns and API behavior. `config/asgi.py` and `config/wsgi.py` are deployment entry points, not places for domain logic. `config/celery.py` loads the same settings and task registry.

`common` is a leaf package for shared utilities, abstract base classes, provider interfaces, and cross-cutting helpers. Abstract Django base models do not create tables. Keep business decisions in their owning Apps. `application/use_cases/` is optional composition code for a workflow that genuinely coordinates multiple Apps; it calls each App's public service rather than writing another App's models.

## 4. Django App internal design

Use the following responsibilities consistently, without requiring a file for every category in every App.

| Element | Responsibility and guidance |
| --- | --- |
| Models | Define owned persistent state, relations, local invariants, and database constraints. Keep models focused; do not put provider calls or large workflow orchestration in `save()`. |
| Selectors | Read-only query functions that encapsulate joins, filtering, annotations, and access-aware data loading. Use when a query is reused or nontrivial; simple lookups can stay in the view/service. |
| Services | Execute business operations and state transitions. Own transaction boundaries, call selectors, validate domain rules, and write only the owning App's models. Make operations idempotent where retries are possible. |
| Serializers | Validate and transform API input/output. They may perform field-level validation but should call services for business operations and must not become an alternate write layer. |
| API views | Thin DRF adapters: authenticate, authorize, validate serializer input, call a service/selector, and return a response. Avoid domain decisions and cross-domain ORM workflows in views. |
| Permissions | Express role, ownership, and object-level API access. Apply checks to list, retrieve, update, upload, download, and WebSocket paths, not only detail views. |
| Validators | Hold reusable format or domain validation that does not itself orchestrate a write. Keep database race protection in database constraints/transactions, not only validators. |
| Tasks | Provide thin Celery entry points for background work; call an idempotent service and acknowledge/retry according to failure type. Do not duplicate domain rules in tasks. |
| Tests | Test owned business behavior at the nearest useful layer. Include database-backed transaction/constraint cases where correctness depends on PostgreSQL. |

For simple CRUD with no nontrivial business rule, a serializer and view may use a straightforward model operation. Introduce a service, selector, validator, or task when it improves an actual boundary; avoid empty boilerplate.

## 5. Application boundaries and permitted dependencies

### Domain ownership

| Django App | Owns |
| --- | --- |
| `accounts` | Custom User, authentication identity, profiles, ordinary `guest`/`host` roles, and contact-verification records. Admin/Support authorization uses Django Groups and Permissions. |
| `listings` | Accommodation listing state, listing address, photos, amenities, availability blocks, and listing rules. It controls listing publication state but does not own host identity verification. |
| `bookings` | Reservation lifecycle, pending holds, booking status history/cancellations, and immutable booking-price snapshots. It owns reservation allocation, not payment-provider state. |
| `payments` | Provider attempts/events, refunds, host payout-account references, payout records, and the immutable internal ledger. It alone creates refunds and financial postings. |
| `host_verification` | Host verification cases/checks, business and listing authorization checks, verification documents/references, and verification status history. It does not own ordinary user roles or payout credentials. |
| `reviews` | Guest reviews of completed stays, category ratings, photos, host replies, reports, and moderation actions. |
| `messaging` | Private guest-host conversations, participants, messages, message attachments, and conversation reports. |
| `wishlists` | Personal wishlists and listing membership. Collaborative lists and activity logs are not part of the MVP. |
| `notifications` | In-app/email notifications, preferences, templates, delivery records, and delivery attempts. It stores content/delivery intent; it does not become source of truth for the source domain object. |
| `support` | Customer support tickets, ticket messages/attachments, status/assignment history, and booking disputes. Refund execution remains in `payments`. |
| `common` | Shared base classes, small generic utilities, and infrastructure adapters/interfaces. No dedicated database tables or domain policy are approved. |

### Listings implementation boundary

The core `Listing` model and the six remaining database models are implemented
in the `listings` App: Address, Photo, Amenity, ListingAmenity, Availability
Block, and ListingRules. The implementation owns persistent Listing data and
row integrity. The Listings App also owns service-layer editing, publication
completeness validation, moderation transitions, archival, and append-only
status history. A versioned DRF API under `/api/v1/listings/` and
`/api/v1/staff/listings/` is an adapter to those services; it does not duplicate
transition or ownership rules. Host Verification remains a separate domain.
Approval records a moderation decision only; public bookability also depends
on the applicable host identity and listing-authority checks and booking rules.

### Dependency rules

- `common` has no dependency on business Apps. Business Apps may depend on `common`.
- `accounts` is the identity root and does not import feature Apps.
- `listings` may depend on `accounts`.
- `host_verification` may depend on `accounts` and `listings` for its user/listing references.
- `bookings` may depend on `accounts`, `listings`, and host-verification eligibility.
- `payments` may depend on `accounts`, `bookings`, and host-verification eligibility. It does not depend on `support`.
- `reviews` may depend on `accounts`, `bookings`, and `listings`.
- `messaging` may depend on `accounts` and the optional booking context.
- `wishlists` may depend on `accounts` and `listings`.
- `notifications` may depend on `accounts`; it does not import feature-domain models to resolve generic polymorphic references.
- `support` may depend on `accounts`, `bookings`, and the Payments refund service.
- Apps that produce notifications may call the public Notifications service; `notifications` must not call back into producer Apps. This keeps the dependency one-way.

These are permitted directions, not a requirement that every listed App import another. Cross-App Django foreign keys should use stable string model references to avoid import-time cycles. If a workflow would create a reverse dependency, place composition in `application/use_cases/` or pass a narrow service contract; do not add reciprocal imports.

### Ownership and cross-domain writes

Each App is the sole writer for its business records. Another App may request a change only through the owning App's service. A workflow can use a single PostgreSQL transaction across those service calls when atomicity is required, but it must not update another App's model directly. Read access should use an owning selector or a narrow service contract where query complexity/access rules matter.

Specific ownership boundaries:

- **Authentication:** `accounts`; staff permissions are Django Groups/Permissions, not `user_roles`.
- **Listings and availability:** `listings`.
- **Reservation allocation and booking-price snapshot:** `bookings`.
- **Payments, refunds, payouts, and ledger:** `payments`.
- **Host identity and listing authorization:** `host_verification`; public bookability also requires an approved listing.
- **Reviews:** `reviews`; one review per completed booking and one host reply per review.
- **Guest-host conversation:** `messaging`; Support ticket conversations remain separate.
- **Notifications:** `notifications`; durable notification rows, not Redis, represent pending delivery.
- **Customer support/disputes:** `support`; refund operations are delegated to `payments`.

## 6. Frontend architecture

### Recommended structure

Keep the React app feature-based, with a small app shell and shared primitives:

```text
frontend/src/
├── app/
│   ├── router/
│   ├── providers/
│   └── layouts/
├── features/
│   ├── auth/
│   ├── search/
│   ├── listings/
│   ├── bookings/
│   ├── host-dashboard/
│   ├── messaging/
│   ├── notifications/
│   ├── wishlists/
│   ├── reviews/
│   ├── support/
│   └── staff/
├── shared/
│   ├── api/
│   ├── ui/
│   ├── forms/
│   ├── lib/
│   └── assets/
└── main.tsx
```

Feature code owns its screens, feature components, API functions, hooks, and schemas. `shared/` contains genuinely reusable UI, transport, and utility code; it must not become a second feature layer. Keep guest, host, and staff route layouts separate while sharing authentication and design primitives.

### State and tool recommendations

- **Build and language:** Vite with TypeScript for a quick React build and compile-time checks without a larger framework commitment.
- **Routing:** React Router for public, guest, host, and staff route layouts and guarded navigation.
- **Server state:** TanStack Query for API cache, request lifecycle, invalidation, and optimistic UI only where rollback is safe. The backend remains authoritative.
- **Forms:** React Hook Form with Zod schemas for client-side ergonomics; repeat all security/business validation on the server.
- **Client-only state:** URL query parameters own shareable search/filter/sort state. Component state handles local UI. React Context with a small reducer is sufficient for session presentation and low-volume global UI state; do not mirror server data into a second global store.
- **Auth:** expose a small current-user/session query and route guards. Do not store session secrets or bearer tokens in `localStorage`.
- **Maps:** isolate map and geocoding APIs behind a feature adapter. Search remains usable without a paid map SDK; select a provider only after France coverage, privacy, and cost validation.

Search/filter state belongs in the URL where practical. Booking flow state may be local until persisted by the booking API; the server owns quotes, expiry, and confirmation. Messaging must refresh from persistent API state after reconnecting. Notifications and booking states must not be treated as authoritative merely because a client cache says so.

For real-time guest-host messaging, **recommended default:** serve Django through ASGI and use Django Channels with the existing Redis deployment as a channel layer. WebSocket events carry notifications/wake-ups only; message persistence, authorization, and recovery remain in PostgreSQL/API services. The Channels package/version is an implementation dependency to validate, not a new service or data store.

Staff tools can use Django Admin for initial operational CRUD. Add React staff workflows only when there is a distinct product need; protect them with server-side staff permissions and object-level checks.

## 7. API architecture

### REST conventions

- Use resource-oriented JSON APIs under `/api/v1/`; use plural resource paths, stable identifiers, and HTTP methods/statuses consistently. Do not expose every internal table as a public endpoint.
- Version breaking contract changes through an explicit new version. Additive optional response fields should remain backward compatible.
- Use one documented error envelope based on RFC 9457 Problem Details (`type`, `title`, `status`, `detail`, `instance`) with structured field errors and a correlation/request ID where applicable. Never return stack traces or provider secrets.
- Use DRF pagination consistently. Page-number pagination is suitable for ordinary search/admin lists; cursor pagination is preferred for time-ordered messages, notification feeds, and other append-heavy lists. Cap page size.
- Whitelist filter and ordering fields. Recommend `django-filter` when filtering complexity warrants the dependency; do not expose arbitrary ORM lookups.
- Generate and maintain an OpenAPI schema. Recommend `drf-spectacular` as the DRF schema tool; validate schema changes and keep example/error responses current.

### Authentication and authorization

- **Recommended MVP default:** Django server-side sessions with secure, `HttpOnly`, `SameSite` cookies and `SessionAuthentication`. Route React and `/api/` through the same site/reverse proxy where possible. Require CSRF tokens on unsafe methods; use TLS, secure cookie flags, and strict trusted-origin settings.
- Do not put session identifiers, refresh tokens, or payment/provider credentials in browser local storage. If a future native or third-party client requires token authentication, make a separate threat-modelled decision; do not bolt JWT onto the MVP by default.
- Authenticate first, then authorize every object operation. Combine DRF permissions with service/selector checks for ownership, host relationship, booking participant, staff capability, and listing state. A hidden UI control is not authorization.
- Use Django Groups/Permissions for admin/support capabilities; keep ordinary `guest` and `host` roles separate from staff privileges.

### Filtering, uploads, and abuse controls

- Validate filtering, date ranges, sorting, and page sizes at the API boundary. Booking availability is rechecked in the booking transaction and cannot be trusted from search results.
- Authorize uploads before issuing short-lived private object-storage upload credentials. Restrict size and allowed formats, inspect file signatures, scan where operationally available, and store only object references in PostgreSQL. Downloads require fresh object-level authorization and short-lived URLs.
- Apply DRF throttles and reverse-proxy limits to unauthenticated/authenticated traffic. Add stricter per-account/IP controls for login, OTP, password recovery, booking attempts, uploads, and provider callbacks. Use Redis for counters only; enforce durable uniqueness and financial limits in PostgreSQL.
- Payment webhooks use provider signature verification and idempotent processing, not user-session auth. Webhook endpoints must be isolated from generic API throttles that could block legitimate provider retries, while still having bounded request sizes and abuse monitoring.

## 8. Transactions and concurrency

Follow the PostgreSQL strategy in [the ERD](../database/ERD_DESIGN.md). Use `transaction.atomic()`, row locks, uniqueness/exclusion constraints, and append-only history. Network calls happen outside locks and transactions.

| Operation | Transaction boundary |
| --- | --- |
| Create reservation | Start an atomic transaction; lock the parent listing row `FOR UPDATE`; validate listing publication/host verification, requester is registered and not the listing host, guest capacity, check-in/check-out range, availability blocks, and existing blocking bookings. Expire stale holds synchronously while holding the lock. Insert a pending booking, price snapshot, and status-history row. The GiST exclusion constraint is the booking-vs-booking race backstop. Commit before calling a payment provider. |
| Confirm booking | Lock booking and relevant payment/attempt rows. Verify it is still pending and unexpired, the required provider state is verified, and host approval exists for Request to Book. Update booking and history atomically. Never confirm from a browser redirect. |
| Create/update availability block | In one transaction lock the same listing row used by booking creation, check for blocking bookings/other blocks, then write the block. This shared protocol is required because ordinary PostgreSQL constraints cannot span the two tables. |
| Cancel booking | Lock booking and relevant payment rows; validate the cancellation policy; transition to `cancelled`, append status/cancellation records, and commit atomically so dates are released once. Create/queue the refund intent through Payments after the booking decision; execute provider work outside the transaction. |
| Process refund | Lock the source payment attempt and refund balance; enforce the refundable amount and an idempotency key; persist the refund intent before the provider call. On provider result/webhook, atomically update refund/payment state and post the ledger group once. Concurrent refund requests must not exceed the captured refundable balance. |
| Post financial ledger entries | Lock the internal source record and use a unique source/idempotency reference. In one transaction write the complete posting group, assert currency consistency, update the source state, and require debit/credit balance at commit via the recommended deferred database trigger. On any imbalance, roll back all entries. Reverse an erroneous posting with a new linked reversal; never edit or delete historical ledger entries. |
| Create review | In one transaction verify completed booking, guest ownership, listing match, and one-review-per-booking constraint; create the review. Use the unique constraint for concurrent duplicate submissions. Send any notification only after commit or persist it atomically through the Notifications service. |

For booking overlap, use the half-open `[check_in, check_out)` date range. Pending host-approval, pending-payment, and confirmed reservations block dates; expired and cancelled reservations do not. The pending expiry worker and the synchronous reservation path both transition stale rows to expired. Use the same listing-row lock for reservation and availability-block writes. Avoid broad table locks and do not hold listing locks during provider calls.

## 9. Background processing

Use Celery workers for bounded, retry-safe work. PostgreSQL remains durable state; a queued task is a wake-up, not the only record that work exists.

| Task family | Recommended behavior |
| --- | --- |
| Email and notifications | Create notification/delivery rows durably, claim pending rows with short `SELECT ... FOR UPDATE SKIP LOCKED` transactions, then call the provider outside the transaction. Append each attempt. Retry transient errors with capped backoff; mark permanent failures terminal and observable. |
| Booking expiration | Periodically scan indexed pending rows by expiry time, lock each booking/listing as required, transition to `expired`, append status history, and release availability. Reservation creation also expires stale rows synchronously so Beat delay cannot cause overbooking. |
| Payment support | Create provider attempts through Payments services with idempotency keys. Never retry a charge/refund/payout as a blind task replay; check provider and local state before retry, and rely on provider idempotency where supported. |
| Payment webhooks | Persist verified provider event IDs; process once under unique `(provider, provider_event_id)` protection. Retry transient internal failures from persisted events without reapplying completed effects. |
| Payout processing | Check booking check-in eligibility, host payout-account ownership verification, and provider readiness before submission. Reconcile provider outcome before marking complete. Provider and legal eligibility are external validations. |
| Periodic cleanup | Run retention-controlled tasks only after approved periods, legal holds, and privacy rules are defined. Clean expired temporary state and safe caches; never purge financial or verification records by an unapproved generic TTL. |

**Retry defaults:** tasks should have explicit retryable/permanent error classification, bounded retries, jittered backoff, and structured logs/metrics. Assume Celery delivery is at-least-once. Acknowledgement, worker loss, and retry configuration must not be used as a substitute for database idempotency.

Run a single Celery Beat scheduler per environment (or use a deployment-level singleton/lock if high availability requires multiple schedulers). Scheduled jobs must be safe if run twice. Do not add another scheduler service or persistent scheduler table for the MVP.

## 10. Events and domain communication

- Use direct synchronous service calls for operations whose result is required before the request can succeed: listing eligibility, booking allocation, host approval, payment/refund eligibility, and authorization.
- Use asynchronous tasks for email, notification delivery, file inspection, provider reconciliation, expiry sweeps, and other work that can safely happen after the core transaction commits.
- Keep a simple explicit event vocabulary at service boundaries (for example, booking confirmed or refund completed); do not build a generic event bus or introduce Kafka/RabbitMQ.
- `transaction.on_commit()` prevents dispatch before a transaction commits, but it does not by itself prevent a lost task if the process exits between commit and enqueue. For MVP work already represented by durable rows (`notification_deliveries`, `payment_webhook_events`, pending bookings), workers should poll/recover from those rows; dispatch is an optimization. Use unique event/idempotency keys to tolerate duplicate enqueue.
- When a business operation must create a notification atomically, call the Notifications service inside the same database transaction to persist its notification/delivery intent; dispatch delivery only after commit. The Notifications App must not query back into producer domains to reconstruct truth.
- **Transactional Outbox:** not required as an additional table for the current MVP if durable domain/notification rows are polled and idempotent. Consider an outbox only when a committed change must reliably publish an event to an independent system and no existing durable row can serve as the delivery record. If justified, add one table through a separate approved database design change; do not add it preemptively.

## 11. Security architecture

- **Secrets:** inject secrets through environment/deployment secret facilities; validate production configuration at startup; rotate credentials; never commit secrets or log them. Keep provider credentials server-side and scope them to the minimum required operations.
- **Sessions and CSRF:** use HTTPS, secure `HttpOnly` cookies, `SameSite`, CSRF protection, strict host/origin configuration, and session rotation after authentication/privilege changes. Keep API and SPA same-site where possible.
- **Authentication:** Django password hashing, secure recovery, generic responses where account enumeration is a risk, and throttled login/OTP flows. Never store raw OTPs.
- **RBAC and object access:** Django Groups/Permissions for staff and explicit object-level policies for guest, host, booking participant, conversation participant, ticket requester/assignee, and listing owner. Recheck at every API, WebSocket, and storage access boundary.
- **Admin:** require MFA for staff/admin accounts before production access, least privilege, separate operational accounts, and audit sensitive changes. MFA may be provided by a validated identity provider or an approved Django-compatible mechanism; do not build custom cryptography.
- **Rate limits:** enforce at the edge and API for authentication, OTP, search abuse, booking creation, upload, and webhook traffic. Protect Redis and PostgreSQL from unbounded expensive queries.
- **Audit:** append booking/payment/ledger/verification/status/assignment history through their owning Apps. Log actor, action, target ID, result, and correlation ID without secrets, full payment credentials, OTPs, or unnecessary identity data. Restrict and retain logs under an approved policy.
- **Uploads:** private object storage, short-lived authorization, size/type/signature validation, safe filenames, malware scanning where practical, and no executable/public-by-default content.
- **Payments:** isolate provider adapters and credentials in Payments. Never store raw bank account details or card data. Verify webhook signatures, deduplicate event IDs, and reconcile internal records with provider state.
- **Privacy:** collect minimum personal and verification data; restrict access; define retention, anonymization, and legal-hold behavior before launch. The retention matrix in the ERD is guidance, not legal advice.

## 12. Infrastructure roles

| Service or integration | Development | Production role and boundary |
| --- | --- | --- |
| React | Local dev server, optionally containerized; proxy `/api/` to Django. | Build static assets into an image or static hosting layer behind the reverse proxy/CDN. No mandatory hosting vendor is selected. |
| Django | Run with development settings and debug tooling only on a trusted local machine. | Run the API as a container behind TLS proxy; production settings, health/readiness checks, structured logs, and graceful shutdown. Use ASGI if WebSockets are enabled. |
| PostgreSQL | Docker Compose database with disposable local data and realistic constraints. | Primary durable database with backups, restore tests, encryption/network access controls, monitoring, and connection limits. Managed or self-hosted deployment remains a platform decision. |
| Redis | One local container can serve cache and Celery broker needs, with Channels enabled when testing real-time messages. | Redis cache/broker and optional Channels layer with authentication, TLS/private networking where supported, persistence/eviction settings appropriate to each role, and monitoring. Prefer logical/resource isolation so cache eviction cannot discard broker work; separate instances only when scale/operations justify them. |
| Celery worker | Run locally against the same PostgreSQL/Redis services; task failures visible in logs. | Separate container process from Django web; scale by queue/workload, bounded concurrency, graceful termination, and retry monitoring. |
| Celery Beat | Optional local process for testing periodic work. | Exactly one active scheduler or a proven singleton/lock mechanism. |
| Reverse proxy | Optional local proxy for same-origin cookie/CSRF behavior. | TLS termination, SPA/API routing, request-size/time limits, security headers, and trusted forwarding configuration. Vendor/platform not prescribed. |
| Object storage | Local filesystem or optional S3-compatible emulator for development; not committed media. | Private object storage with lifecycle, encryption, backups/replication as needed, and short-lived signed access. Choose a provider after region, GDPR, and cost review. |
| Email | Console/local sink for development. | Adapter to a selected transactional email provider after deliverability, data residency, and cost review. |
| Stripe | Test mode and mocked adapters; no live charges in development. | Preferred payment provider, subject to France/product eligibility, contractual, and regulatory validation. Keep live credentials isolated. |
| Stripe Connect | Test mode only until business model and connected-account onboarding are verified. | Preferred payout solution, subject to supported-country, account type, KYC, tax, and legal validation. |
| Mapping/geocoding | Stub or local fake data; do not require a paid API to run the app. | Optional provider adapter for search/maps. Validate France coverage, privacy, terms, and costs before selection; address/country data remains usable without map rendering. |

Docker Compose is the recommended local composition tool for PostgreSQL, Redis, Django, worker, and frontend. Beat and object-storage emulation can be opt-in profiles. Production can use containers on any suitable platform; do not treat a local Compose topology as a production high-availability design.

## 13. Testing architecture

Use the smallest test that proves each invariant, with PostgreSQL for behavior that depends on PostgreSQL. Do not use SQLite as evidence for booking exclusion, row locking, partial indexes, or deferred triggers.

| Test layer | Coverage |
| --- | --- |
| Unit | Pure validation, price arithmetic/rounding, state transition decisions, provider adapter mapping, and retry classification. No live provider calls. |
| Service | Each App's ownership rules, state transitions, authorization decisions, idempotency, and transactional behavior. |
| API | DRF request/response shape, authentication, validation, pagination/filter bounds, CSRF, and error envelope. |
| Permission | Guest/host/staff/booking participant/conversation participant/ticket access matrix, including unauthorized list and file access. |
| Integration | PostgreSQL constraints, foreign-key policy, exclusion constraints, deferred ledger balance, webhook deduplication, and Celery/database interaction. |
| Transaction/concurrency | Parallel reservation attempts for overlapping dates; booking against availability block; expiration racing with reservation; duplicate webhook/refund tasks; concurrent partial refunds. Use independent connections and assert exactly one winner/effect. |
| Financial integrity | Decimal precision, currency equality, balanced debit/credit groups, rollback on imbalance, immutable entries, reversal postings, and no duplicate effect on webhook/task replay. |
| End-to-end | Critical user journeys: register/login, host verification/listing publication, search, instant/request booking, payment test mode, cancellation/refund, completed-stay review, and support access. |

Recommended tooling: Django `TestCase`/`TransactionTestCase`, DRF `APIClient`, mocked HTTP provider adapters, and Playwright for browser end-to-end tests. Use `TransactionTestCase` or equivalent independent-connection tests for locks/commit constraints; Django `TestCase` wraps tests in a transaction and can hide concurrency behavior. Run all external-provider integration tests in provider sandbox/test mode only.

Prioritize the booking and payment paths, including failure, retry, duplicate delivery, and race conditions, before visual polish or broad low-risk coverage.

## 14. Dependency-aware implementation roadmap

1. **Project foundation:** finalize repository conventions, environment validation, Docker development composition, logging/health strategy, supported runtime versions, API skeleton, and test harness. Do not deploy unfinished business modules.
2. **Custom User model:** implement and test the custom UUID User model and authentication settings before the first migration. Confirm Group/Permission and session behavior; this is a migration gate.
3. **Accounts:** registration, login/session/CSRF, profile, guest/host roles, email/phone verification, and staff Groups/Permissions.
4. **Listings:** listings, addresses, photos, amenities, availability blocks, rules, status publication, private upload handling, and search. Build the Host Verification integration in this stage; keep listings non-public until required identity and listing-authorization checks pass. Validate availability constraints before launch.
5. **Bookings:** date/capacity checks, Instant Booking and Request to Book, pending expiry, listing-row locking, exclusion constraints, booking history, and pricing snapshots. Run the architecture spike for `btree_gist`, SQL constraints, and concurrent booking before accepting real reservations.
6. **Payments:** provider adapter/test mode, payment attempts, idempotent webhooks, refunds, payout accounts/items, and immutable double-entry ledger. Validate Stripe/Connect eligibility and run financial integrity tests before live payments or payouts.
7. **Reviews and wishlists:** completed-booking review eligibility/ownership constraints and personal wishlist ownership/unique items.
8. **Messaging and notifications:** participant security, attachments, persistent messages, notification preferences/templates/delivery attempts, webhook/task retries, and recommended ASGI/Channels real-time delivery. Validate WebSocket authentication before enabling it.
9. **Support:** separate tickets/messages/attachments, staff assignment and history, booking disputes, and integration with Payments for refund requests.
10. **Production readiness:** threat model, MFA, retention/privacy review, backups/restore drill, observability/alerts, load/concurrency checks, accessibility, and deployment rollback/forward migration procedure.

Each step should be demonstrated with focused tests and a review checkpoint before its dependent step. Build only the approved MVP features; architecture labels do not authorize additional product scope.

## 15. MVP boundaries and final consistency review

### Preserved approved decisions

- Initial launch in France, with international expansion as the long-term direction.
- Accommodation marketplace for guests, individual hosts, and professional accommodation businesses.
- React feature-based frontend; Django/DRF modular-monolith backend; PostgreSQL.
- Instant Booking and Request to Book; registered users only.
- Custom Django User model before the first migration; UUIDs for major entities; exact money uses decimal/numeric, never floating point.
- Host identity and listing authorization are separate from ordinary user roles; required verification precedes public bookability.
- Host commission, no separate guest service fee in the MVP, and host payout after guest check-in subject to provider/legal validation.
- One-way guest reviews of completed stays, personal wishlists, in-app/email notifications, and separate customer support.
- Stripe and Stripe Connect are preferred but require validation. Redis/Celery and Docker remain the approved technology direction.
- Existing database baseline: 54 named tables across 10 business domains; 11 Apps including `common`; no extra `common` tables and no invented sixth Booking table.

### Recommended engineering defaults

- Same-site React/API deployment with secure Django sessions and CSRF.
- Domain-owned services/selectors, thin DRF views, explicit one-way dependencies, and a small workflow-composition layer only when needed.
- PostgreSQL constraints and transactions for booking, ownership, and ledger integrity; Celery/Redis for retryable non-authoritative work.
- Durable PostgreSQL records as the source of truth; idempotent at-least-once tasks; no general-purpose event broker or outbox table at MVP.
- Private object storage and provider adapters so no paid vendor is an architectural hard dependency.

### Requires external validation or field-level decisions

- Stripe/Stripe Connect country eligibility, business onboarding, fees, payment/payout timing, tax/accounting treatment, and refund behavior.
- Delegated KYC provider and country coverage; privacy/legal retention periods, GDPR handling, and legal-hold requirements.
- Email, object-storage, mapping, and production hosting providers, including region, service terms, cost, and operational support.
- Final field-level schemas, enum/status catalogs, `listing_rules`, cancellation policy, availability-block overlap policy, per-FK deletion choices, and notification event mapping in the ERD.
- Production PostgreSQL permissions/compatibility for `btree_gist`, exclusion constraints, composite-FK SQL, and deferred ledger triggers. Validate with an architecture spike before migrations.
- Validate the Django Channels/ASGI/Redis compatibility and operational configuration for real-time messaging; PostgreSQL remains the source of truth.

### Deferred beyond MVP

- AI, LLM, RAG, and agent features; microservices; native mobile applications; collaborative wishlists; reciprocal reviews; push notifications; separate guest service fees; and additional infrastructure not justified by a verified requirement.
- A generic transactional outbox or event broker. Reconsider only if a durable existing record cannot support reliable delivery to a new independent integration.

The initial project foundation implements application configuration, empty business-App scaffolds, and the approved custom User model. It does not add the remaining business models, migrations, or additional database tables.
