"""Live run of the cab two-step payment (UPI Reserve Pay) over real processes. Not part of a deployment.

    cd acc.ai && PYTHONPATH=src .venv/Scripts/python.exe scripts/live_chain/cab_two_step.py [work dir]

Real processes, on loopback, with throw-away generated keys: mock UPI, mock cab, cab merchant, AVR issuer, verification sidecar,
consent issuer, PCE issuer and the Payment Agent. acc.ai itself runs in this process (the real app, its real lifespan wiring, the
real routes through an ASGI client); only the sign-in is replaced, by a fixed user. It writes only to the throw-away PostgreSQL
(127.0.0.1:55432, database cab_live_test) and refuses any other.

The prepared Node copies (npm ci done) are read from NODE_COPIES (default C:/t26/nodechk1117) and DEMO_HOME (live2, live4).
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import date, timedelta
from pathlib import Path

DB_URL = os.environ.get("CAB_LIVE_DATABASE_URL", "postgresql+asyncpg://audit_test@127.0.0.1:55432/cab_live_test")
if not re.fullmatch(r"postgresql\+asyncpg://[\w]+@(127\.0\.0\.1|localhost):55432/\w+_test", DB_URL):
    raise SystemExit("cab_two_step.py only runs on the throw-away cluster: 127.0.0.1:55432, a database whose name ends _test")
os.environ["DATABASE_URL"] = DB_URL  # before anything of acc_ai is imported: the app's settings read it, never .env's

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run  # noqa: E402  (spawn(), material(), the prepared AVR / sidecar copies)

WORK = Path(sys.argv[1] if len(sys.argv) > 1 else run.DEMO_HOME / "live6")
ACC = run.ACC
COPIES = Path(os.environ.get("NODE_COPIES") or "C:/t26/nodechk1117")
FRESH = run.DEMO_HOME / "live4"  # consent issuer and PCE issuer copies
# Own ports (the 8402-8406 / 4410 range may be held by a running payment stack: it is never touched).
PORTS = {"upi": 4510, "cabsrc": 4520, "cab": 8700, "sidecar": 8702, "pce": 8703, "agent": 8704, "avr": 8705, "consent": 8706, "card": 4511}
TOK = {"upi": "live-upi-token-0001-live-upi-token-0001", "cabsrc": "live-cabsrc-token-0001", "cab": "live-cab-merchant-token-0001",
       "pce": "live-pce-token-0001", "agent": "live-agent-token-0001", "consent": "live-consent-token-0001", "avr": "live-avr-token-0001"}
SELLER, AUDIENCE, VERIFIER = "cab-seller-1", "acc.ai-payment-agent", "accai-pce-verifier"
TENANT, PIN = "DEFAULT", "2468"
CAB_PACK_DIGEST = os.environ.get("CAB_PACK_DIGEST", "41482dda51d31a8e91958880ff480066f268ecb3b9b27804b77c8912e99f7cde")


def refresh(copy: Path, service: str) -> None:
    """A stale copy would test old code: the repo's src/ and test/ replace the copy's."""
    for part in ("src",):
        if (ACC / "services" / service / part).is_dir():
            shutil.rmtree(copy / part, ignore_errors=True)
            shutil.copytree(ACC / "services" / service / part, copy / part)


def start_services() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    node = run.NODE
    for svc in ("i402-flight-merchant", "i402-cab-merchant", "i402-mock-cab", "i402-mock-upi", "i402-payment-agent"):
        if not (COPIES / svc).is_dir():
            raise SystemExit(f"{COPIES / svc} is missing: copy services/{svc} there and run npm ci (never put node_modules in the repo)")
        refresh(COPIES / svc, svc)
    for svc in ("i402-consent-issuer", "i402-pce-issuer"):
        refresh(FRESH / svc, svc)
    run.WORK = WORK
    (WORK / "cab-merchant.sqlite").unlink(missing_ok=True)
    os.environ.update({"MATERIAL_SELLER": SELLER, "MATERIAL_VOCAB": "i402.travel.cab"})
    shutil.copy(HERE / "material.mjs", run.MERCHANT / "scripts/material.mjs")
    mat = WORK / "mat"
    run.material("setup", mat)
    from acc_ai.domains.travel.i402.mandate import AGENT

    run.spawn("upi", [node, "src/index.mjs"], {"MOCK_UPI_API_TOKEN": TOK["upi"], "MOCK_UPI_PORT": str(PORTS["upi"])},
              COPIES / "i402-mock-upi", f"http://127.0.0.1:{PORTS['upi']}/health", any_answer=True)
    run.spawn("cabsrc", [node, "src/server.mjs"], {"MOCK_CAB_TOKEN": TOK["cabsrc"], "MOCK_CAB_PORT": str(PORTS["cabsrc"]), "MOCK_CAB_DEMO_CONTROLS": "true"},
              COPIES / "i402-mock-cab", f"http://127.0.0.1:{PORTS['cabsrc']}/health", any_answer=True)
    run.spawn("cab", [node, "src/server.mjs"], {
        "I402_MERCHANT_ENABLED": "true", "I402_CAB_MERCHANT_PORT": str(PORTS["cab"]), "I402_MERCHANT_BASE_URL": "https://cab.example",
        "I402_SELLER_ID": SELLER, "I402_SELLER_AGENT_ID": "cab-seller-agent-1", "I402_SELLER_NAME": "Live Cabs", "I402_SELLER_KEY_ID": "seller-key-live",
        "I402_SELLER_KEY_PROVIDER_REF": "mounted-file", "I402_SELLER_SIGNING_PRIVATE_KEY_FILE": str(mat / "seller.pem"),
        "I402_PAYMENT_AGENT_AUDIENCE": AUDIENCE, "I402_CAB_PACK_DIGEST": CAB_PACK_DIGEST,
        "I402_MERCHANT_CLIENT_TOKEN_SHA256": hashlib.sha256(TOK["cab"].encode()).hexdigest(), "I402_ENGINE_KEYS_FILE": str(mat / "merchant-engine-keys.json"),
        "I402_MERCHANT_DB": str(WORK / "cab-merchant.sqlite"), "I402_MERCHANT_DB_JOURNAL_MODE": "delete",
        "CAB_SERVICE_URL": f"http://127.0.0.1:{PORTS['cabsrc']}", "CAB_MERCHANT_SOURCE_TOKEN": TOK["cabsrc"],
    }, COPIES / "i402-cab-merchant", f"http://127.0.0.1:{PORTS['cab']}/health")
    run.spawn("avr", [node, "src/server.mjs"], {
        "I402_AVR_ISSUER_BEARER_TOKEN": TOK["avr"], "I402_AVR_ISSUER_CALLER_ID": "accai", "I402_AVR_ISSUER_SIGNING_KEY_ID": "avr-key-live",
        "I402_AVR_ISSUER_SIGNING_PRIVATE_KEY_FILE": str(mat / "avr.pem"), "I402_AVR_ISSUER_TRUSTED_KEYS_FILE": str(mat / "avr-issuer-trusted.json"),
        "I402_AVR_ISSUER_ACCEPTED_VOCABULARIES_FILE": str(mat / "vocabularies.json"), "I402_AVR_ISSUER_VALIDATOR_ID": AGENT,
        "I402_AVR_ISSUER_POLICY_VERSION": "1.0", "I402_AVR_ISSUER_PORT": str(PORTS["avr"]),
    }, run.AVR, f"http://127.0.0.1:{PORTS['avr']}/health/live")
    run.spawn("sidecar", [node, "src/server.mjs"], {
        "I402_SIDECAR_PORT": str(PORTS["sidecar"]), "I402_CONFIRMATION_POLICY_ID": "accai.payment-confirmation.v1", "I402_CONFIRMATION_POLICY_VERSION": "1.0",
        "I402_CONFIRMATION_VERIFICATION_KEY_ID": "pce-verify-live", "I402_CONFIRMATION_VERIFICATION_PUBLIC_KEY_FILE": str(mat / "pce-verify.pem"),
        "I402_REPLAY_DATABASE_URL": DB_URL.replace("+asyncpg", ""), "I402_CONFIRMATION_VERIFIER_ID": VERIFIER,
    }, run.SIDECAR, f"http://127.0.0.1:{PORTS['sidecar']}/health/live")
    run.spawn("consent", [node, "src/server.mjs"], {
        "I402_CONSENT_ISSUER_PORT": str(PORTS["consent"]), "I402_CONSENT_ISSUER_BEARER_TOKEN": TOK["consent"], "I402_CONSENT_ISSUER_CALLER_ID": "accai",
        "I402_CONSENT_ISSUER_SIGNING_KEY_ID": "engine-key-live", "I402_CONSENT_ISSUER_SIGNING_PRIVATE_KEY_FILE": str(mat / "engine.pem"),
    }, FRESH / "i402-consent-issuer", f"http://127.0.0.1:{PORTS['consent']}/health/live")
    run.spawn("pce", [node, "src/server.mjs"], {
        "I402_PCE_ISSUER_PORT": str(PORTS["pce"]), "I402_PCE_ISSUER_BEARER_TOKEN": TOK["pce"], "I402_PCE_ISSUER_CALLER_ID": "accai",
        "I402_PCE_ISSUER_VERIFIER_ID": VERIFIER, "I402_PCE_ISSUER_SIGNING_KEY_ID": "pce-verify-live",
        "I402_PCE_ISSUER_SIGNING_PRIVATE_KEY_FILE": str(mat / "pce.pem"),
    }, FRESH / "i402-pce-issuer", f"http://127.0.0.1:{PORTS['pce']}/health/live")
    # The Payment Agent needs a card provider configured even when only UPI is used (it stops at start-up without one).
    run.spawn("card", [node, "src/server.js"], {"PORT": str(PORTS["card"])}, COPIES / "credit_card_simulator",
              f"http://127.0.0.1:{PORTS['card']}/v1/instruments/none", any_answer=True)
    run.spawn("agent", [node, "src/server.mjs"], {
        "I402_PAYMENT_AGENT_PORT": str(PORTS["agent"]), "I402_PAYMENT_AGENT_BEARER_TOKEN": TOK["agent"], "I402_PAYMENT_AGENT_CALLER_ID": "accai",
        "I402_PAYMENT_AGENT_DPT_KEY_ID": "dpt-key-live", "I402_PAYMENT_AGENT_DPT_PRIVATE_KEY_FILE": str(mat / "dpt.pem"),
        "I402_PAYMENT_AGENT_PAYMENT_PROOF_KEY_ID": "pp-key-live", "I402_PAYMENT_AGENT_PAYMENT_PROOF_PRIVATE_KEY_FILE": str(mat / "pp.pem"),
        "I402_PAYMENT_AGENT_UPI_PROVIDER_BASE_URL": f"http://127.0.0.1:{PORTS['upi']}", "I402_PAYMENT_AGENT_UPI_PROVIDER_TOKEN": TOK["upi"],
        "I402_PAYMENT_AGENT_UPI_RAILS": "upi.reserve_pay",
        "I402_PAYMENT_AGENT_CARD_PROVIDER_BASE_URL": f"http://127.0.0.1:{PORTS['card']}",
    }, COPIES / "i402-payment-agent", f"http://127.0.0.1:{PORTS['agent']}/v1/dpt/issue", any_answer=True)


def app_env() -> None:
    mat = WORK / "mat"
    cab = f"http://127.0.0.1:{PORTS['cab']}"
    os.environ.update({
        "TRAVEL_I402_ENABLED": "true", "TRAVEL_I402_PAYMENT_ENABLED": "false", "TRAVEL_I402_CAB_TWO_STEP_ENABLED": "true", "TRAVEL_I402_CAB_DEMO_ENABLED": "true",
        "TRAVEL_I402_MERCHANT_BASE_URL": cab, "TRAVEL_I402_MERCHANT_TOKEN": TOK["cab"], "TRAVEL_I402_AUDIENCE": AUDIENCE, "TRAVEL_I402_SELLER_ID": SELLER,
        "TRAVEL_I402_TRUSTED_KEYS_FILE": str(mat / "python-trusted.json"),
        "TRAVEL_I402_CAB_MERCHANT_BASE_URL": cab, "TRAVEL_I402_CAB_MERCHANT_TOKEN": TOK["cab"], "TRAVEL_I402_CAB_SELLER_ID": SELLER,
        "TRAVEL_I402_CAB_TRUSTED_KEYS_FILE": str(mat / "python-trusted.json"),
        "TRAVEL_I402_CAB_DEMO_SOURCE_URL": f"http://127.0.0.1:{PORTS['cabsrc']}", "TRAVEL_I402_CAB_DEMO_SOURCE_TOKEN": TOK["cabsrc"],
        "I402_APPLICATION_RUNTIME_ENABLED": "true", "I402_SIDECAR_BASE_URL": f"http://127.0.0.1:{PORTS['sidecar']}",
        "I402_AVR_ISSUER_BASE_URL": f"http://127.0.0.1:{PORTS['avr']}", "I402_AVR_ISSUER_BEARER_TOKEN": TOK["avr"],
        "I402_PCE_ISSUER_BASE_URL": f"http://127.0.0.1:{PORTS['pce']}", "I402_PCE_ISSUER_BEARER_TOKEN": TOK["pce"],
        "I402_PAYMENT_AGENT_BASE_URL": f"http://127.0.0.1:{PORTS['agent']}", "I402_PAYMENT_AGENT_BEARER_TOKEN": TOK["agent"],
        "I402_CONSENT_ISSUER_BASE_URL": f"http://127.0.0.1:{PORTS['consent']}", "I402_CONSENT_ISSUER_BEARER_TOKEN": TOK["consent"],
        "PAYMENTS_UPI_BASE_URL": f"http://127.0.0.1:{PORTS['upi']}", "PAYMENTS_UPI_BEARER_TOKEN": TOK["upi"], "PAYMENTS_UPI_SIMULATE_AUTHORIZATION": "true",  # the labelled demo authorization of the block
    })


BASE = "/accai/api/v1/travel"


async def seed():
    """A user with an enrolled PIN and payment limits, and a trip."""
    from sqlalchemy import text

    from acc_ai.capabilities.protocol_confirmation.service import ProtocolConfirmationService
    from acc_ai.db.engine import engine
    from acc_ai.db.session import AsyncSessionFactory
    from acc_ai.domains.travel.application.services.i402_mandate_service import MandateLimitValues, set_limits

    url = engine.url  # the last look before anything is written
    if url.host not in ("127.0.0.1", "localhost") or url.port != 55432 or not (url.database or "").endswith("_test"):
        raise SystemExit(f"refusing to write to {url.host}:{url.port}/{url.database}")
    async with AsyncSessionFactory() as session:
        user = (await session.execute(text("INSERT INTO acc_ai_schema.users (email, username) VALUES (:e, :u) RETURNING user_id"),
                                      {"e": f"cab-live-{time.time_ns()}@example.test", "u": "cablive"})).scalar_one()
        await ProtocolConfirmationService(session).enroll_numeric_pin(user_id=user, tenant_id=TENANT, pin=PIN)
        trip = (await session.execute(text(
            "INSERT INTO acc_ai_schema.trips (tenant_id, user_id, title, planned_start_date, date_precision) VALUES (:t, :u, :n, :d, 'exact') RETURNING trip_id"),
            {"t": TENANT, "u": user, "n": "Goa cab trip", "d": date.today() + timedelta(days=10)})).scalar_one()
        await session.commit()
    await set_limits(AsyncSessionFactory, tenant_id=TENANT, user_id=user, values=MandateLimitValues(1_000_000, "INR", 0))
    return user, trip


async def scenarios() -> int:
    import httpx
    import logging

    logging.basicConfig(level=logging.WARNING)
    from acc_ai.domains.travel.api.dependencies import TravelRequestScope, get_travel_request_scope
    from acc_ai.main import create_app

    # The merchant makes its SCP on the first request, stamped with its own second; verified in that same second it is "not valid yet".
    import urllib.request

    urllib.request.urlopen(f"http://127.0.0.1:{PORTS['cab']}/.well-known/i402/scp", timeout=5).read()
    time.sleep(1.2)
    # Harness only: say what the chain stopped on (the API's answer is the generic "could not be authorized").
    from acc_ai.domains.travel.application.services import i402_cab_two_step_service as two_step

    real_refusal = two_step._chain_refusal  # noqa: SLF001

    def say_refusal(jid, state, outcome):
        stop = getattr(getattr(outcome, "chain", None), "result", None)
        print("CHAIN STOP " + json.dumps({"code": str(getattr(stop, "code", None)), "reason_codes": sorted(map(str, getattr(stop, "reason_codes", ()) or ())),
                                           "retryable": getattr(stop, "retryable", None), "state": state}))
        return real_refusal(jid, state, outcome)

    two_step._chain_refusal = say_refusal  # noqa: SLF001
    user, trip = await seed()
    app = create_app()
    app.dependency_overrides[get_travel_request_scope] = lambda: TravelRequestScope(tenant_id=TENANT, user_id=user)

    # No delegation confirmation exists in acc.ai (the route's dependency always answers 503): this stand-in says yes, only here.
    from acc_ai.capabilities.payments.domain.ports import DelegationConfirmation
    from acc_ai.domains.travel.api.router import _delegation_port_unconfigured

    class HarnessDelegation:
        async def confirm_delegation(self, **_kw):
            return DelegationConfirmation(confirmation_ref="harness-delegation-confirmation")

    app.dependency_overrides[_delegation_port_unconfigured] = lambda: HarnessDelegation()
    out: list[dict] = []

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://acc.test", timeout=60) as http:
            async def call(step, method, path, body=None, expect=None):
                r = await http.request(method, BASE + path, json=body)
                try:
                    data = r.json()
                except ValueError:
                    data = {"raw": r.text[:300]}
                row = {"step": step, "http": r.status_code, "ok": expect is None or r.status_code in (expect if isinstance(expect, tuple) else (expect,))}
                print(json.dumps({**row, "body": data})[:1400])
                out.append(row)
                return r.status_code, data

            t = str(trip)
            ride = {"pickup": "Goa airport", "dropoff": "Panaji", "product_id": "uber-go-goa"}
            _, q = await call("1 quote", "POST", f"/trips/{t}/cabs/quote", {k: ride[k] for k in ("pickup", "dropoff")}, 200)
            _, inst = await call("2 register UPI", "POST", "/payment-instruments/upi",
                                 {"vpa": "live.traveller@mockupi", "holder_name": "Live Traveller", "make_default": True}, (200, 201))
            inst_id = inst.get("payment_instrument_id") or inst.get("id") or (inst.get("instrument") or {}).get("payment_instrument_id")
            _, block = await call("3 reserve-pay block", "POST", "/payment-instruments/upi/reserve-pay",
                                  {"parent_payment_instrument_id": inst_id, "merchant_ref": SELLER, "block_amount_minor": 100_000, "validity_days": 7,
                                   "idempotency_key": "live-block-1"}, (200, 201))
            _, offer = await call("4 demo offer", "POST", f"/trips/{t}/cabs/demo/offer", ride, 200)
            block_id = (block.get("instrument") or {}).get("payment_instrument_id")
            book = {**ride, "offer_id": offer.get("offer_id"), "offer_hash": offer.get("offer_hash"), "fare_high_minor": offer.get("fare_high_minor"),
                    "currency": "INR", "payment_instrument_id": block_id, "idempotency_key": "live-book-1"}
            # The parent UPI id is not a payable instrument for a cab ride: what does the API answer?
            await call("4b book with the parent UPI id", "POST", f"/trips/{t}/cabs/book-protected", {**book, "payment_instrument_id": inst_id, "idempotency_key": "live-book-0"}, (409, 422))
            code, body5 = await call("5 book-protected", "POST", f"/trips/{t}/cabs/book-protected", {**book, "idempotency_key": "live-book-2"}, 200)
            if code == 500:  # show why: the same call, with the app's exception allowed through
                import traceback

                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://acc.test", timeout=60) as raw:
                    try:
                        await raw.post(BASE + f"/trips/{t}/cabs/book-protected", json={**book, "idempotency_key": "live-book-3"})
                    except Exception:  # noqa: BLE001 - harness diagnostics
                        print("UNHANDLED " + traceback.format_exc()[-2500:])
    print(json.dumps({"results": [(r["step"], r["http"], r["ok"]) for r in out]}))
    return 0 if all(r["ok"] for r in out) else 1


def main() -> int:
    start_services()
    app_env()
    return asyncio.run(scenarios())


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        for p in run.procs:
            p.terminate()
