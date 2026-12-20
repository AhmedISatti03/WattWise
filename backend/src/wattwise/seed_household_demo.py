"""Seed two accounts into a fresh local demonstration database through HTTP."""

import argparse
import json
from datetime import datetime, timedelta
from uuid import uuid4

import httpx

from .reference_finance import CUTOFF, REFERENCE_CYCLE, RUN, seed_reference

PASSWORD = "local-synthetic-wattwise"


def seed_second(client, origin):
    headers = {"Origin": origin}

    def post(path, body, **extra):
        response = client.post(f"/api/v1{path}", json=body, headers={**headers, **extra})
        response.raise_for_status()
        return response.json()

    credentials = {"email": "demo-b@example.com", "password": PASSWORD}
    post("/accounts", credentials)
    session = post("/sessions", credentials)
    headers["X-CSRF-Token"] = session["csrfToken"]
    home = post("/households", {
        "name": "Stored sample household B", "timezone": "Europe/Istanbul", "billingCycle": REFERENCE_CYCLE,
        "budget": {"value": "500.00", "unit": "TRY", "chargeBasis": "energy_only"},
        "tariff": {"kind": "fictional_flat_energy", "currency": "TRY", "ratePerKwh": "2.000000",
                   "effectiveFrom": REFERENCE_CYCLE["start"], "effectiveUntilExclusive": None, "source": "synthetic",
                   "includedComponents": ["energy"], "excludedComponents": ["other_invoice_charges"]},
    })
    base = f"/households/{home['householdId']}"

    def register(path, body):
        return post(base + path, body, **{"Idempotency-Key": str(uuid4())})

    collector = register("/collectors", {"name": "Sample B collector", "sourceType": "synthetic"})
    monitor = register("/devices", {"name": "Sample B monitor", "scope": "household", "sourceType": "synthetic",
                                     "collectorId": collector["collectorId"]})
    register("/ingestion-runs", {"runId": RUN, "collectorId": collector["collectorId"],
                                  "clockAt": CUTOFF, "resetSchedule": []})
    start = datetime.fromisoformat(REFERENCE_CYCLE["start"])
    points = [((start + timedelta(days=index)).isoformat(), index * 5) for index in range(19)]
    events = [{"event_id": str(uuid4()), "collector_id": collector["collectorId"], "device_id": monitor["deviceId"],
               "measurement_scope": "household", "source_kind": "simulated", "sample_run_id": RUN,
               "device_measured_at": None, "collected_at": stamp, "timestamp_basis": "collector_observation",
               "power_w": None, "energy_import_total_kwh": value, "counter_epoch": 0,
               "quality_flags": ["partial_measurement"], "reset_evidence": None}
              for stamp, value in [*points, (CUTOFF, 94)]]
    result = post("/collector/readings/batch", {"schema_version": 1, "events": events},
                  Authorization=f"Bearer {collector['token']}")
    if any(row["status"] != "accepted" for row in result["results"]):
        raise RuntimeError("Sample B readings were not accepted.")
    client.delete("/api/v1/session", headers=headers).raise_for_status()
    return home["householdId"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--origin", required=True)
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=60) as client:
        first = seed_reference(client, "demo-a@example.com", PASSWORD, args.origin)
        second = seed_second(client, args.origin)
    print(json.dumps({"demo-a@example.com": first["householdId"], "demo-b@example.com": second}))


if __name__ == "__main__":
    main()
