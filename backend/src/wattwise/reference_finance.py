"""Create a fresh synthetic November account through the public application APIs."""
import argparse
from datetime import datetime, timedelta
from getpass import getpass
from uuid import uuid4

import httpx

from .finance import REFERENCE_CYCLE

RUN = "WW-SYN-001"
CUTOFF = "2026-11-19T23:59:00+03:00"


def seed_reference(client, email, password, origin):
    def send(method, path, body=None, headers=None):
        response = client.request(method, path, json=body, headers=headers)
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path}: HTTP {response.status_code}")
        return response.json() if response.content else None

    browser = {"Origin": origin}
    # Existing accounts are deliberately not modified by this helper.
    credentials = {"email": email, "password": password}
    send("POST", "/api/v1/accounts", credentials, browser)
    session = send("POST", "/api/v1/sessions", credentials, browser)
    browser["X-CSRF-Token"] = session["csrfToken"]
    home = send("POST", "/api/v1/households", {
        "name": "Synthetic November reference", "timezone": "Europe/Istanbul", "billingCycle": REFERENCE_CYCLE,
        "budget": {"value": "1200.00", "unit": "TRY", "chargeBasis": "energy_only"},
        "tariff": {"kind": "fictional_flat_energy", "currency": "TRY", "ratePerKwh": "3.000000",
                   "effectiveFrom": REFERENCE_CYCLE["start"], "effectiveUntilExclusive": None, "source": "synthetic",
                   "includedComponents": ["energy"], "excludedComponents": ["other_invoice_charges"]}}, browser)
    base = f"/api/v1/households/{home['householdId']}"

    def register(path, body):
        return send("POST", base + path, body, {**browser, "Idempotency-Key": str(uuid4())})

    collector = register("/collectors", {"name": "WW-SYN-001 reference replay", "sourceType": "synthetic"})
    monitor = register("/devices", {"name": "Household monitor", "scope": "household", "sourceType": "synthetic",
                                     "collectorId": collector["collectorId"]})
    appliances = [register("/devices", {"name": name, "scope": "appliance", "sourceType": "synthetic",
                                       "collectorId": collector["collectorId"]})
                  for name in ["Washing machine", "Refrigerator", "Television", "Computer"]]
    register("/ingestion-runs", {"runId": RUN, "collectorId": collector["collectorId"], "clockAt": CUTOFF, "resetSchedule": []})
    readings = []

    def append(device, at, counter):
        readings.append({"event_id": str(uuid4()), "collector_id": collector["collectorId"], "device_id": device["deviceId"],
                         "measurement_scope": device["scope"], "source_kind": "simulated", "sample_run_id": RUN,
                         "device_measured_at": None, "collected_at": at, "timestamp_basis": "collector_observation",
                         "power_w": None, "energy_import_total_kwh": counter, "counter_epoch": 0,
                         "quality_flags": ["partial_measurement"], "reset_evidence": None})

    beginning = datetime.fromisoformat(REFERENCE_CYCLE["start"])
    cumulative = 0
    append(monitor, beginning.isoformat(), cumulative)
    # These chosen daily boundaries preserve the approved reference totals. They
    # are a stipulated replay, not the seeded #18 simulator or observed hardware.
    daily = [8] * 8 + [16, 17, 18, 19] + [14] * 3 + [18, 20, 22]
    for day, amount in enumerate(daily, 1):
        cumulative += amount
        append(monitor, (beginning + timedelta(days=day)).isoformat(), cumulative)
    append(monitor, CUTOFF, 260)
    for device, energy in zip(appliances, [18, 14, 8, 6], strict=True):
        append(device, beginning.isoformat(), 0)
        append(device, "2026-11-16T00:00:00+03:00", 0)
        append(device, CUTOFF, energy)
    outcomes = send("POST", "/api/v1/collector/readings/batch", {"schema_version": 1, "events": readings},
                    {"Authorization": f"Bearer {collector['token']}"})
    if any(item["status"] != "accepted" for item in outcomes["results"]):
        raise RuntimeError("Reference readings were not all accepted; inspect the owned run before retrying with a fresh account.")
    result = send("GET", base + "/billing-context?sampleRunId=WW-SYN-001&forecastMode=reference")
    # A fresh sign-in can retrieve these persisted values; never print tokens.
    send("DELETE", "/api/v1/session", headers=browser)
    return {"householdId": home["householdId"], "sampleRunId": RUN,
            "fixtureExpectation": True, "acceptedReadings": len(readings),
            "costToDate": result["cost"]["value"], "forecastCost": result["forecast"]["value"],
            "remainingBudget": result["budgetWarning"]["remainingBudget"],
            "projectedExcess": result["budgetWarning"]["evidence"]["projectedExcess"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8100")
    parser.add_argument("--origin", default="http://127.0.0.1:5173")
    parser.add_argument("--email", required=True, help="Use a new synthetic test account; existing accounts are never modified.")
    options = parser.parse_args()
    password = getpass("New synthetic account password (15–128 characters): ")
    try:
        with httpx.Client(base_url=options.base_url, timeout=60) as client:
            result = seed_reference(client, options.email, password, options.origin)
    except (httpx.HTTPError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    import json
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
