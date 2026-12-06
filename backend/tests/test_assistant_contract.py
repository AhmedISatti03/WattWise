"""Proposal transport/examples for #25, not live authorization or assistant tests."""
from datetime import datetime, timedelta
from decimal import Decimal
import json
import re
from zoneinfo import ZoneInfo

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from wattwise.config import REPO_ROOT

API = REPO_ROOT / 'docs/api'
EXAMPLES = API / 'examples/assistant-v0.1'
FORMATS = FormatChecker()


@FORMATS.checks('date-time', raises=(ValueError, TypeError))
def offset_datetime(value):
    # Pinned jsonschema lacks its optional date-time dependency.
    if not isinstance(value, str):
        return True
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})', value):
        return False
    return datetime.fromisoformat(value.replace('t', 'T').replace('z', 'Z')).tzinfo is not None


def example(prefix):
    paths = list(EXAMPLES.glob(f'{prefix}-*.json'))
    assert len(paths) == 1
    return json.loads(paths[0].read_text(encoding='utf-8'))


def data(prefix):
    return example(prefix)['response']['data']


def validator(definition):
    schema = json.loads((API / 'assistant-contract.schema.json').read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator({'$schema': schema['$schema'], '$defs': schema['$defs'], '$ref': f'#/$defs/{definition}'}, format_checker=FORMATS)


def bounds(period):
    return datetime.fromisoformat(period['start']), datetime.fromisoformat(period['endExclusive'])


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


@pytest.mark.parametrize('path', sorted(EXAMPLES.glob('*.json')), ids=lambda p: p.name)
def test_all_named_transport_examples(path):
    payload = json.loads(path.read_text())
    if 'request' not in payload:
        validator('ErrorResponse').validate(payload)
        return
    chat = 'message' in payload['request']
    validator('ChatRequest' if chat else 'FunctionCall').validate(payload['request'])
    validator('ChatResponse' if chat else 'FunctionResult').validate(payload['response'])
    if chat:
        for key in ('clientMessageId', 'locale'):
            assert payload['response'][key] == payload['request'][key]
    else:
        assert payload['response']['name'] == payload['request']['name']


@pytest.mark.parametrize('prefix', ['01', '02', '03', '04', '05', '07'])
@pytest.mark.parametrize('field,value', [('householdId', 'other'), ('ownerId', 'other'), ('url', 'https://example.invalid'), ('sql', 'SELECT * FROM readings')])
def test_model_cannot_supply_owner_or_executable_access(prefix, field, value):
    call = example(prefix)['request']
    call['arguments'][field] = value
    assert not validator('FunctionCall').is_valid(call)
    # Rejected transport fields do not prove runtime ownership enforcement.


@pytest.mark.parametrize('call', [
    {'name': 'get_household_summary', 'arguments': {}},
    {'name': 'get_consumption_trend', 'arguments': {'period': {'start': '2026-11-01T00:00:00Z', 'endExclusive': '2026-11-02T00:00:00Z'}, 'resolution': 'minute'}},
    {'name': 'get_insight_evidence', 'arguments': {}},
    {'name': 'get_insight_evidence', 'arguments': {'insightId': 'owned', 'topic': 'budget'}},
    {'name': 'get_insight_evidence', 'arguments': {'topic': 'fault_diagnosis'}},
    {'name': 'get_forecast', 'arguments': {'target': 'calendar_month'}},
    {'name': 'turn_off_device', 'arguments': {'deviceId': 'washing-machine'}},
])
def test_missing_invalid_or_ambiguous_function_selectors(call):
    assert not validator('FunctionCall').is_valid(call)


@pytest.mark.parametrize('timestamp', ['2026-11-16T00:00:00', '2026-02-31T00:00:00Z', '2026-11-16T25:00:00Z'])
def test_dates_need_offset_and_valid_calendar_value(timestamp):
    call = example('01')['request']
    call['arguments']['period']['start'] = timestamp
    assert not validator('FunctionCall').is_valid(call)


def test_duplicate_selection_cannot_double_count_device():
    call = example('01')['request']
    call['arguments']['deviceIds'] = ['washing-machine', 'washing-machine']
    assert not validator('FunctionCall').is_valid(call)


@pytest.mark.parametrize('field', ['unavailableReason', 'explanation'])
def test_null_metric_requires_reason_and_explanation(field):
    metric = data('09')['appliances'][1]['energy']
    validator('Metric').validate(metric)
    metric[field] = None
    assert not validator('Metric').is_valid(metric)


@pytest.mark.parametrize('field,value', [('sample', False), ('sampleLabel', None), ('sampleRunId', None), ('clockMode', 'wall_clock')])
def test_synthetic_responses_require_label_and_run_context(field, value):
    result = example('01')['response']
    result['meta'][field] = value
    assert not validator('FunctionResult').is_valid(result)


def test_clarification_needs_question_and_no_invented_references():
    response = example('18')['response']
    validator('ChatResponse').validate(response)
    response['clarification'] = None
    assert not validator('ChatResponse').is_valid(response)
    response = example('18')['response']
    response['references'] = example('16')['response']['references']
    assert not validator('ChatResponse').is_valid(response)


@pytest.mark.parametrize('change', [{'message': '   '}, {'message': 'x'*4001}, {'locale': 'de'}, {'householdId': 'other'}, {'clientMessageId': 'not-a-uuid'}])
def test_invalid_chat_requests(change):
    request = example('16')['request']
    request.update(change)
    assert not validator('ChatRequest').is_valid(request)


def test_household_appliance_comparison_and_combined_followup_arithmetic():
    summary = data('01')
    total, appliances = summary['household']['value'], summary['appliances']
    assert total == 84
    assert [a['energy']['value'] for a in appliances] == [18, 14, 8, 6]
    assert sum(a['energy']['value'] for a in appliances) == 46
    assert sum(a['energy']['value'] for a in appliances) + summary['other']['value'] == total
    assert summary['other']['value'] == 38
    for rank, appliance in enumerate(appliances, 1):
        assert appliance['rank'] == rank
        assert appliance['energy']['period'] == summary['household']['period']
        assert appliance['share']['value'] == pytest.approx(appliance['energy']['value']/total*100)
    selection = summary['selection']
    assert selection['deviceIds'] == ['washing-machine', 'refrigerator']
    assert selection['energy']['value'] == 32
    assert selection['share']['value'] == pytest.approx(32/84*100)
    comparison = summary['comparison']
    assert comparison['comparable'] is True
    assert comparison['previous']['value'] == 70
    assert comparison['absoluteChange']['value'] == total-70 == 14
    assert comparison['percentChange']['value'] == (total-70)/70*100 == 20
    start, end = bounds(comparison['current']['period'])
    prior_start, prior_end = bounds(comparison['previous']['period'])
    assert end-start == prior_end-prior_start
    assert start-prior_start == end-prior_end == timedelta(days=7)
    assert end.isoformat() == example('01')['response']['meta']['asOf']


def test_trend_bucket_arithmetic_and_elapsed_period():
    trend = data('02')
    buckets = trend['buckets']
    assert [b['energy']['value'] for b in buckets] == [18, 20, 22, 24]
    assert sum(b['energy']['value'] for b in buckets) == trend['total']['value'] == 84
    assert buckets[0]['start'] == trend['period']['start']
    assert buckets[-1]['endExclusive'] == trend['period']['endExclusive']
    for previous, current in zip(buckets, buckets[1:]):
        assert previous['endExclusive'] == current['start']
    assert [b['partialBucket'] for b in buckets] == [False, False, False, True]
    assert buckets[-1]['energy']['coverage']['status'] == 'complete'
    assert trend['highIntervalIds'] == [buckets[-1]['energy']['id']]


def test_billing_and_forecast_budget_arithmetic_and_basis():
    billing = data('04')
    rate = Decimal(billing['tariffSegments'][0]['ratePerKwh'])
    assert rate == Decimal('3.000000')
    assert billing['chargeBasis'] == 'energy_only'
    assert billing['excludedComponents'] == ['other_invoice_charges']
    assert billing['selectedCost']['value'] == rate*84 == 252
    assert [a['cost']['value'] for a in billing['appliances']] == [54, 42, 24, 18]
    assert billing['selectionCost']['value'] == 96
    assert all(a['cost']['period'] == billing['period'] for a in billing['appliances'])
    budget, actual = billing['budget']['value'], billing['cycleCostToDate']['value']
    assert actual == 260*rate == 780
    assert billing['remainingBudget']['value'] == budget-actual == 420
    assert billing['budgetUtilization']['value'] == actual/budget*100 == 65
    for field in ('budget', 'remainingBudget', 'budgetUtilization'):
        assert billing[field]['period'] == billing['billingCycle']
    projected = billing['forecastBudget']
    assert projected['projectedCost']['value'] == 1350
    assert projected['excess']['value'] == 1350-budget == 150
    assert projected['excessPercent']['value'] == 150/budget*100 == 12.5
    assert projected['conditionalReduction']['value'] == 150/rate == 50
    for field in ('projectedCost', 'excess', 'excessPercent', 'conditionalReduction'):
        assert projected[field]['period'] == billing['billingCycle']


def test_forecast_remaining_energy_is_not_full_total():
    forecast = data('05')
    observed, remaining, total = [forecast[key] for key in ('observedEnergy', 'remainingEnergy', 'totalEnergy')]
    assert observed['value'] == 260
    assert remaining['value'] == 190
    assert total['value'] == observed['value']+remaining['value'] == 450
    assert observed['period']['endExclusive'] == remaining['period']['start'] == forecast['calculatedAt']
    assert observed['period']['start'] == total['period']['start']
    assert remaining['period']['endExclusive'] == total['period']['endExclusive']
    assert total['period'] == forecast['cost']['period'] == forecast['period'] == data('04')['billingCycle']
    assert forecast['cost']['value'] == 450*3 == 1350
    assert forecast['methodId'] == 'stipulated_reference'
    assert forecast['maturity'] == 'stipulated_not_validated'
    tomorrow = data('06')
    assert tomorrow['remainingEnergy']['value'] == tomorrow['totalEnergy']['value'] == 21
    assert tomorrow['cost']['value'] == 21*3 == 63
    start, end = bounds(tomorrow['period'])
    assert end-start == timedelta(days=1)
    assert start.date() == datetime.fromisoformat(forecast['calculatedAt']).date()+timedelta(days=1)
    assert tomorrow['observedEnergy']['value'] is None
    assert data('11')['reason'] == 'next_day_forecast_not_implemented'
    assert data('12')['reason'] == 'forecast_history_not_retained'
    assert data('13')['reason'] == 'topic_lookup_not_implemented'


def test_zero_missing_disconnected_and_missing_tariff_are_distinct():
    zero = data('08')
    assert zero['household']['value'] == zero['other']['value'] == 0
    assert zero['household']['unavailableReason'] is None
    assert zero['comparison']['absoluteChange']['value'] == 0
    assert zero['comparison']['percentChange']['value'] is None
    assert zero['comparison']['percentChange']['unavailableReason'] == 'zero_baseline'
    assert all(a['energy']['value'] == 0 and a['share']['unavailableReason'] == 'zero_denominator' for a in zero['appliances'])
    disconnected = data('09')
    assert disconnected['household']['value'] == 84
    assert disconnected['appliances'][1]['energy']['value'] is None
    assert disconnected['other']['unavailableReason'] == 'appliance_coverage_incomplete'
    assert data('14')['reason'] == 'no_readings'
    assert data('15')['reason'] == 'insufficient_history'
    missing = data('10')
    assert missing['budget']['value'] == 1200 and missing['forecastBudget'] is None
    for key in ('selectedCost', 'cycleCostToDate', 'remainingBudget', 'budgetUtilization'):
        assert missing[key]['value'] is None and missing[key]['unavailableReason'] == 'tariff_missing'


def test_yesterday_and_calendar_month_use_reference_clock():
    clock = datetime.fromisoformat(example('01')['response']['meta']['asOf']).astimezone(ZoneInfo('Europe/Istanbul'))
    start, end = bounds(data('25')['household']['period'])
    assert start.date() == clock.date()-timedelta(days=1)
    assert end-start == timedelta(days=1)
    assert data('25')['household']['value'] == 22
    assert data('25')['household']['value']*3 == 66
    month = data('26')['household']
    start, end = bounds(month['period'])
    assert start.day == 1 and start.hour == 0 and end == clock
    assert month['value'] == 260 and month['value']*3 == 780


def test_bilingual_chat_references_match_source_values_and_provenance():
    en, tr = [example(prefix)['response'] for prefix in ('16', '17')]
    assert en['locale'] == 'en' and tr['locale'] == 'tr'
    assert en['answerText'] != tr['answerText']
    assert en['references'] == tr['references']
    metrics = {m['id']: m for m in data('01')['comparison'].values() if isinstance(m, dict)}
    assert [r['value'] for r in en['references']] == [84, 70, 14, 20]
    for reference in en['references']:
        metric = metrics[reference['id']]
        for key in ('id', 'value', 'unit', 'classification', 'period', 'asOf', 'coverage', 'unavailableReason', 'explanation'):
            assert reference[key] == metric[key]
        for key in ('sourceType', 'sampleRunId', 'settingsRevision', 'dataRevision'):
            assert reference[key] == en['meta'][key] == tr['meta'][key]
    assert all(str(n) in en['answerText'] and str(n) in tr['answerText'] for n in (84, 70, 20))
    partial = example('21')['response']
    assert partial['status'] == 'partial'
    assert [r['value'] for r in partial['references']] == [None, 84]
    assert partial['references'][0]['unavailableReason'] == 'device_disconnected'
    assert example('19')['response']['references'] == []
    assert example('20')['response']['status'] == 'unsupported'


def test_all_example_metrics_preserve_period_and_unavailable_semantics():
    for path in EXAMPLES.glob('*.json'):
        for item in walk(json.loads(path.read_text())):
            if {'start', 'endExclusive'}.issubset(item):
                start, end = bounds(item)
                assert start < end, path.name
            if {'id', 'value', 'unit', 'unavailableReason', 'coverage'}.issubset(item):
                if item['value'] is None:
                    assert item['unavailableReason'] and item['explanation'], path.name
                else:
                    assert item['unavailableReason'] is None, path.name


def test_alternative_variants_have_distinct_run_and_revision_contexts():
    normal = example('01')['response']['meta']
    variants = [example(f'{index:02}')['response']['meta'] for index in range(8, 16)]
    assert len({meta['sampleRunId'] for meta in variants}) == len(variants)
    assert len({meta['dataRevision'] for meta in variants}) == len(variants)
    for meta in variants:
        assert meta['sampleRunId'] != normal['sampleRunId']
        assert meta['dataRevision'] != normal['dataRevision']
        assert meta['sampleLabel'] and meta['fixtureId'] == 'WW-SYN-001'
    for chat_prefix, source_prefix in [('19', '11'), ('21', '09')]:
        chat_meta = example(chat_prefix)['response']['meta']
        source_meta = example(source_prefix)['response']['meta']
        for key in ('sampleRunId', 'dataRevision', 'settingsRevision'):
            assert chat_meta[key] == source_meta[key]


def test_all_chat_references_remain_in_their_response_snapshot():
    for index in range(16, 22):
        response = example(f'{index:02}')['response']
        for reference in response['references']:
            for key in ('sourceType', 'sampleRunId', 'settingsRevision', 'dataRevision', 'asOf'):
                assert reference[key] == response['meta'][key]
    response = example('21')['response']
    source = data('09')
    metrics = {source['household']['id']: source['household'], source['appliances'][1]['energy']['id']: source['appliances'][1]['energy']}
    for reference in response['references']:
        assert reference['value'] == metrics[reference['id']]['value']
        assert reference['unavailableReason'] == metrics[reference['id']]['unavailableReason']
