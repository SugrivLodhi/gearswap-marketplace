# Business metrics: definitions

These rules are implemented once, in `snowflake/sql/refresh/02_facts.sql` (FACT_ORDERS), and every view reads the result. Change a rule there, never in a view.

## Revenue

**Net revenue = money actually collected, excluding GST.** Order value is never revenue.

| Situation | Collected amount |
|---|---|
| Order CANCELLED | 0 |
| Payment FAILED / CREATED (never captured) | 0 |
| Payment CAPTURED | payment amount |
| Payment partly/fully REFUNDED | captured minus `refundedAmount` |
| Several payments on one order | summed, then capped at the order's grand total |

`COLLECTED_EX_GST = ROUND(COLLECTED * (TAXABLE_SUBTOTAL - DISCOUNT) / GRAND_TOTAL, 2)`. The headline metric is the ex-GST figure (`NET_REVENUE`); the with-GST figure is kept as `GROSS_COLLECTED`. GST is a pass-through to the tax authority, so it is not the business's revenue. This is a choice, and is easy to flip in the views.

Revenue is attributed to the **order date**, not the payment or refund date. A refund therefore lowers the original day's revenue on the next pipeline run.

Order-level money is spread over order lines pro-rata by `LINE_TOTAL`, using running totals with rounding at each step, so line amounts always sum exactly to the order amount.

## Other metrics

- **Order value** (`ORDER_VALUE`): grand total as placed. Informational only.
- **Revenue order** (`IS_REVENUE_ORDER`): an order with collected amount > 0.
- **Repeat customer**: a customer with 2 or more revenue orders.
- **Cohort**: the month of a customer's first revenue order.

## Privacy

Analytics tables and views carry no email, name, phone, address or password. Customers appear only as an opaque surrogate key.
