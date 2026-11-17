# Customer Privacy Workflow

**Important:** this describes the *mechanism*. The business has not decided the policy (P5-03): consent wording, retention periods, what a deletion removes, handling of minors' data. None of that is written, assumed or seeded in the system. Legal review of the wording and of the deletion process is required before real customers use it.

## 1. Consent
- **Texts** are authored by a person with `privacy.manage` (owner by default) under *Customer portal → Consent texts*: a purpose key (lower case, e.g. `marketing`), a title and the full text.
- Status: `draft` → `published` → `retired`. A draft can be published; a published text **cannot be edited** (no privilege, no code path); a change is a **new version** of the same purpose (version number assigned by the server). Retired texts disappear from the customer's page but remain in history.
- **Nothing is seeded.** Until the owner publishes a text the customer sees "The salon has not published any consent requests yet."
- **Decisions** are recorded by the customer on *Privacy & consent* (`granted` / `withdrawn`), one new row per decision (`customer_consents`: customer, version, decision, source `portal`|`staff`, recorded by, timestamp). Rows are never updated or deleted; the latest row per version is the current answer. Consent is only accepted for a **published** version, only for the caller's own record (database policy + API), and every decision is audited.
- **Use of consent:** no feature currently depends on a consent (there is no marketing channel, no AI processing, no external messaging). The records exist so later features can check them.

## 2. Data access ("copy of my data")
- **Self-service:** *Download my data* returns one JSON document with the customer's profile, appointments (upcoming and past, in the same customer-safe shape as the portal), consents and privacy requests. It is generated in the customer's own session and audited (`privacy.data_viewed`).
- **Formal request:** a customer may also file an *access* request; a reviewer handles it like any other request (e.g. to include information the self-service document does not contain).

## 3. Privacy requests (access, deletion)
```
submitted ──► in_review ──► approved ──► fulfilled
    │             └──────► rejected          (final: rejected, fulfilled, cancelled)
    ├──────────────────► rejected
    └─ customer withdraws (only while submitted) ──► cancelled
```
- One **open** request per kind per customer (`submitted`/`in_review`/`approved`), enforced by a unique index.
- Reviewers: `privacy.read` to see, `privacy.manage` to decide (owner by default). Every transition appends a `privacy_request_events` row (who, from, to, note) and an audit event; the customer is told in-app. A transition guard rejects illegal moves **even for the database owner**.
- **Approving or fulfilling a deletion request deletes nothing in the system.** Customer records are referenced by appointments, history, notifications and audit logs, whose retention and anonymisation rules are an unresolved business/legal matter. A human performs any removal outside the system under an approved policy, then marks the request `fulfilled` with a note. Row deletion is impossible for the application role by design (no DELETE privilege on any table).
- **Minors:** unresolved. There is no age field and no special handling.

## 4. What is explicitly not done
- No automatic deletion, anonymisation or expiry.
- No retention schedule.
- No sensitive health, allergy, skin or hair information is collected (P5-04).
- No customer data leaves the system: no external service, no LLM, no e-mail/SMS/WhatsApp.
- No consent text, privacy notice or terms are bundled.

## 5. Operating checklist before real customers
1. Owner writes and legally reviews the consent texts and privacy notice; publishes them.
2. Owner decides retention, what "fulfilled deletion" means, who performs it, and the minors' rule; records it in `OWNER_DECISIONS.md`.
3. Owner decides whether self-registration should be enabled (`organization_portal_settings`) and sets the branch time zone, schedules, durations and slot length for verified times.
4. Confirm the hosted sign-up e-mail confirmation settings (after credential rotation).
5. Train reviewers: link requests need a real identity check; deletion requests need the agreed process.
