# Cab two-step chain: current blockers (2026-11-18)

Found by running the chain live (harness: `acc.ai/scripts/live_chain/cab_two_step.py`; details in `CHANGES-2026-11-18-cab-live-run.md`).
Status: a cab ride **cannot be booked through the API today**, so capture, final fare, cancel and the release sweep have never run live.

## What already works live
Quote, register a UPI ID, `demo/offer` (merchant publishes the offer, hash matches), create and authorize a reserve-pay block.
Three bugs on that path were fixed on 2026-11-18 (mock UPI request contract, `ACTIVE` vs `active`, payment-method error returned as a 500).

## Blockers, in the order the booking hits them

### 1. The artifact chain is flight-only (hard blocker, owner: protocol / cab owner)
`POST /trips/{id}/cabs/book-protected` stops with `scp_untrusted`, reason `SCP_WRONG_SCOPE`, before any SAC is requested.

| Where | What is flight-only |
|---|---|
| `services/i402-flight-merchant/src/scp.mjs:34` (the cab merchant reuses it) | every SCP gets `serviceType: 'flight'`, even the cab merchant's (`resourceType` is `cab_offer`) |
| `src/acc_ai/domains/travel/i402/scp.py:29-30` | expected scope defaults to `flight` / `flight_offer`; the cab wiring does not pass anything else |
| `src/acc_ai/domains/travel/i402/sac.py:151` | SAC resource type must be `flight_offer` |
| `src/acc_ai/domains/travel/i402/arp_mapper.py:51-53, 145` | builds a flight ARP: `travel.flight.*` features, `intentCategory travel.flight` |

Needed: scope, ARP and SAC checks that follow the domain (cab pack `i402.travel.cab`), and a decision on which cab accessibility features the ARP carries.
Changing this alters signed-artifact semantics, so it was not done here. Unit tests did not catch it because they use fakes.

### 2. Delegation confirmation is not implemented (owner: payments / app)
`POST /payment-instruments/upi/reserve-pay` answers `503 delegation confirmation is not configured`.
Its dependency `_delegation_port_unconfigured` (`domains/travel/api/router.py:112`) always raises; nothing implements `DelegationConfirmationPort`.
So a traveller cannot create the reserve-pay block the cab ride needs. The harness stands in a "yes" for it, and says so.

### 3. Gate 4.5 has no way to get the PIN on the cab path (likely, not yet seen live)
Gate 4.5 is required for every cab ride (decision U7e2-D28), but `ProtectedBookCabRequest` has no PIN field and
`i402_cab_two_step_routes.py` passes no evidence provider. Expect a confirmation stop right after blocker 1 is solved.
Not confirmed: the run never got that far.

### 4. Smaller
- The Payment Agent will not start without `I402_PAYMENT_AGENT_CARD_PROVIDER_BASE_URL`, even for UPI only (`trusted-payment-agent-runtime.mjs:520`).
  The README implies card is optional. Either the code or the README needs to change.
- The sign-in was replaced by a fixed user in the harness, so real auth on the cab routes is not exercised.
- `docs/travel_i402_cab_ui_integration.md`: "has not been run end to end" is still true; its section 4.1 booking answers are unverified live.

## Not blocked, only untested live
`demo/finish`, `capture` (final fare), `cancel`, the release sweep and the `released` status. They need a booked ride first.
Their Node and Python unit and integration tests pass (suite 4361 passed on 2026-11-18).

## Order to fix
1 -> 2 -> rerun the harness -> 3 if it shows up -> then extend the harness with finish, capture, cancel and the sweep.
