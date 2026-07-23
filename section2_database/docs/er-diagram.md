# Section 2 — Entity-Relationship Diagram

Source of truth for this diagram is `section2_database/initdb/01_schema.sql`. If the two
ever disagree, the DDL is right and this file is stale.

```mermaid
erDiagram
    MANUFACTURERS ||--o{ ITEMS : "manufactures"
    MEMBERS ||--o{ TRANSACTIONS : "places"
    TRANSACTIONS ||--|{ TRANSACTION_ITEMS : "contains (at least one)"
    ITEMS ||--o{ TRANSACTION_ITEMS : "appears in"

    MANUFACTURERS {
        bigint manufacturer_id PK
        text manufacturer_name UK
        timestamptz created_at
    }

    MEMBERS {
        bigint member_id PK
        text membership_id "business key, non-unique, indexed"
        text first_name
        text last_name
        text email UK
        date date_of_birth
        text mobile_no "8 digits, CHECK"
        boolean above_18
        text status "CHECK active|inactive|suspended"
        timestamptz joined_at
        timestamptz created_at
    }

    ITEMS {
        bigint item_id PK
        text sku UK "catalogue natural key"
        text item_name
        bigint manufacturer_id FK
        numeric cost "mutable, snapshotted at sale"
        numeric weight_kg "mutable, snapshotted at sale"
        boolean is_active "soft delete flag"
        timestamptz discontinued_at
    }

    TRANSACTIONS {
        bigint transaction_id PK
        bigint member_id FK
        text status "CHECK pending|completed|cancelled|refunded"
        timestamptz transacted_at
        timestamptz completed_at
    }

    TRANSACTION_ITEMS {
        bigint transaction_item_id PK
        bigint transaction_id FK "UK with item_id"
        bigint item_id FK "UK with transaction_id"
        int quantity
        numeric unit_price "snapshot at sale"
        numeric unit_weight_kg "snapshot at sale"
        numeric line_price "generated: quantity times unit_price"
        numeric line_weight_kg "generated: quantity times unit_weight_kg"
    }
```

This is a fenced `mermaid` code block, not an image, because Mermaid renders natively in
GitHub's markdown viewer — a reviewer sees the diagram just by opening this file, with no
tool to install and no exported PNG to go stale against the schema. It was also rendered
locally with `@mermaid-js/mermaid-cli` against this exact source during this task to confirm
it parses cleanly before being committed.

One relationship is asymmetric on purpose: `TRANSACTIONS ||--|{ TRANSACTION_ITEMS` is
one-to-**at-least-one** (`|{`), not one-to-zero-or-more (`o{`) like the other three. A
transaction with no line items describes nothing that was bought — it isn't a valid resting
state for the model, only a transient one while a checkout is mid-write. The schema does not
enforce this at the constraint level (a same-transaction insert of the parent row and its
first line item is not atomic without deferring the check, which is more machinery than a
seed-and-report take-home warrants), so treat the `|{` as documenting the intended invariant,
not a guarantee the database itself would refuse to violate.

## Reading the diagram

**Why `transaction_items` is a join table with a quantity, not a plain many-to-many link.**
A transaction and an item don't just co-occur — a transaction can include five units of one
item, and that fact (quantity, and the price/weight at the moment of sale — see below) has to
live somewhere. A bare join table of `(transaction_id, item_id)` can't hold it. The
`UNIQUE (transaction_id, item_id)` constraint on `transaction_items` also encodes a specific
business rule: buying the same item twice in one order increases the quantity on the existing
line rather than creating a second line for it.

**Why totals are a view (`v_transaction_totals`), not columns on `transactions`.** The brief
lists "Total items price" and "Total items weight" as if they belonged to the transaction
itself. Storing them as columns there would create two representations of the same fact — the
line items, and the header's cached sum of them — that an `UPDATE` to either one could let
drift apart. The view computes both from `transaction_items` on every read, so a total can
never disagree with its own line items; there is nothing to keep in sync because nothing is
duplicated. The cost is recomputing a `SUM()`/`GROUP BY` per query instead of reading a
column, which is a reasonable trade at this data volume and is exactly what an index (not a
denormalized column) is for if it ever isn't.

**Why `membership_id` is not the primary key.** `membership_id` is the brief's own ID format,
`<last_name>_<sha256(YYYYMMDD)[:5]>`, and it collides: two members can share a surname and a
birthday, and in Section 1's real output two of them do (`Williamson_2b72a`, shared by Kenneth
and Bethany Williamson — 706 successful applicants mint only 705 distinct IDs). A primary key
that isn't unique isn't a key. `members` instead has a surrogate `member_id`
(`BIGINT GENERATED ALWAYS AS IDENTITY`) as the primary key, and `membership_id` is kept as an
indexed (`idx_members_membership_id`), non-unique business attribute — present because
downstream systems and analysts need to look members up by it, but never relied on to
disambiguate a row.
