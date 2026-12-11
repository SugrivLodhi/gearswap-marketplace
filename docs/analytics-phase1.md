# Analytics - Phase 1: data model changes and dev seeding

All changes are additive. Existing documents and flows keep working.

## Model changes (backend/src/modules)

| Model | Change |
|---|---|
| `User` | optional `name`, `city`, `state`, `country`; `isDeleted` (soft delete); `isSeedData`; indexes `updatedAt`, `role+updatedAt` |
| `Product` | `isSeedData`; index `updatedAt` |
| `Order` | new status `CANCELLED` (terminal), optional `cancelledAt`; `isSeedData`; index `updatedAt` |
| `Payment` (new) | `orderId`, `buyerId`, `amount`, `method`, `status` (CREATED / CAPTURED / FAILED / REFUNDED), `refundedAmount`, provider ids, `failureReason`; indexes `updatedAt`, `orderId+createdAt` |

`updatedAt` indexes are the watermark the incremental pipeline (Phase 3) will use.

`CANCELLED` is also added to the GraphQL `OrderStatus` enum. Nothing in the app sets it yet
(no cancel flow exists), so it only appears in seeded data for now.

### Payment rules (used by the revenue definition)
- `CAPTURED` = money collected. `refundedAmount > 0` on a CAPTURED payment is a partial refund.
- `REFUNDED` = fully refunded (`refundedAmount == amount`).
- Collected revenue = `amount - refundedAmount` over CAPTURED payments.
- The mock gateway does not report a payment method, so real captures are stored as `UNKNOWN`.
- Payment rows are written by `payment-integration.service.ts` (attempt -> CREATED, verified -> CAPTURED,
  failure -> FAILED). Write errors are logged and never block checkout.

## Dev seeding script

```
cd backend
ALLOW_SEED=true npm run seed:analytics -- [--customers N] [--sellers N] [--products N] [--orders N] \
                                           [--months N] [--seed N] [--now ISO] [--dry-run] [--reset | --purge]
```
Defaults: 1,000 customers, 50 sellers, 500 products, 10,000 orders over 12 months (also `SEED_*` env vars).

- **Blocked** when `NODE_ENV=production`, when `ALLOW_SEED` is not `true`, or when `MONGODB_URI` is not
  a local host (`ALLOW_REMOTE_SEED=true` overrides the last one).
- Every row has `isSeedData: true`; emails are `seed.*@seed.gearswap.test`, SKUs `SEED-*`.
  `--purge` deletes only those rows. Existing data is never modified.
- Deterministic: same `--seed` and `--now` give the same data.
- Seed users log in with password `password123`.
- Seeded products are not in Typesense: run `npm run sync-search` if you want them searchable.
- Seeded orders do not decrement variant stock.
