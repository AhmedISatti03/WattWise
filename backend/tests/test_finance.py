from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from wattwise.main import create_app
from wattwise.finance import REFERENCE_CYCLE, warning_for
from test_ingestion import BASE, ORIGIN, create, event_for, owner, provision, results, submit

RUN='WW-SYN-001'
CUTOFF='2026-11-19T23:59:00+03:00'

@pytest.fixture
def config(migrated):
    return migrated.model_copy(update={'cors_origins':[ORIGIN['Origin']]})


def prepare(client, name='finance@example.com', daily=True, finish=True):
    home,headers=owner(client,name)
    settings={'revision':1,'billingCycle':REFERENCE_CYCLE,'budget':{'value':'1200.00','unit':'TRY','chargeBasis':'energy_only'},
              'tariff':{'kind':'fictional_flat_energy','currency':'TRY','ratePerKwh':'3.000000',
                        'effectiveFrom':REFERENCE_CYCLE['start'],'effectiveUntilExclusive':None,'source':'synthetic',
                        'includedComponents':['energy'],'excludedComponents':['other_invoice_charges']}}
    saved=client.patch(home,headers=headers,json=settings)
    assert saved.status_code==200,saved.text
    collector,monitor=provision(client,home,headers)
    create(client,home+'/ingestion-runs',headers,{'runId':RUN,'collectorId':collector['collectorId'],'clockAt':CUTOFF,'resetSchedule':[]})
    events=[]
    first=datetime.fromisoformat(REFERENCE_CYCLE['start'])
    for day in (range(19) if daily else [0,18]):
        events.append(event_for(collector,monitor,(first+timedelta(days=day)).isoformat(),
                                sample_run_id=RUN,energy_import_total_kwh=day*10))
    if finish:
        events.append(event_for(collector,monitor,CUTOFF,sample_run_id=RUN,energy_import_total_kwh=260))
    assert all(r['status']=='accepted' for r in results(submit(client,collector,*events)))
    return home,headers,collector,monitor


def get(client,home,path='/billing-context',mode='reference'):
    response=client.get(home+path,params={'sampleRunId':RUN,'forecastMode':mode})
    assert response.status_code==200,response.text
    return response.json()


def patch(client,home,headers,**changes):
    revision=client.get(home).json()['revision']
    response=client.patch(home,headers=headers,json={'revision':revision,**changes})
    assert response.status_code==200,response.text


def test_reference_cost_forecast_and_warning_share_authorized_evidence(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers,_,_=prepare(client)
        body=get(client,home)
        assert body['cost']['value']==780 and body['cost']['observedEnergyKwh']==260
        assert body['cost']['chargeBasis']=='energy_only'
        forecast=body['forecast']
        assert forecast['value']==1350 and forecast['totalEnergyKwh']==450 and forecast['projectedEnergyKwh']==190
        assert forecast['period']==REFERENCE_CYCLE and forecast['fixtureExpectation'] is True
        assert 'fixture expectation' in forecast['explanation']
        assert forecast['calculatedAt']==body['meta']['asOf']
        warning=body['budgetWarning']
        assert warning['active'] and warning['state']=='forecast_over'
        assert warning['remainingBudget']==420 and warning['projectedDifference']==150
        assert warning['evidence']['spendingToDate']==780 and warning['evidence']['projectedExcess']==150
        assert warning['evidence']['actualExcess'] is None
        assert get(client,home,'/budget-warning')['budgetWarning']==warning
        assert get(client,home,'/budget-warning/evidence')['evidence']==warning['evidence']
        assert get(client,home,'/forecast')['forecast']==forecast
        overview=client.get(home+'/overview',params={'sampleRunId':RUN,'start':REFERENCE_CYCLE['start'],
                    'endExclusive':CUTOFF,'forecastMode':'reference'}).json()
        assert overview['cost']==body['cost'] and overview['budgetWarning']==warning
        assert overview['selectedPeriodEnergy']['value']==260
        cookie=client.cookies
    with TestClient(create_app(config),base_url=BASE) as restarted:
        restarted.cookies.update(cookie)
        assert get(restarted,home)['cost']==body['cost']
        assert get(restarted,home)['budgetWarning']==warning
        prepare(restarted,'second@example.com')
        for path in ['/billing-context','/forecast','/budget-warning','/budget-warning/evidence']:
            assert restarted.get(home+path,params={'sampleRunId':RUN,'forecastMode':'reference'}).status_code==404
    with TestClient(create_app(config),base_url=BASE) as anonymous:
        assert anonymous.get(home+'/billing-context').status_code==401


def test_baseline_uses_midnight_not_intraday_or_stipulated_forecast(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,*_=prepare(client)
        body=get(client,home,mode='baseline')
        f=body['forecast']
        assert body['cost']['value']==780
        assert f['eligible'] and f['energyEligible'] and not f['fixtureExpectation']
        assert f['calculatedAt']=='2026-11-18T21:00:00Z' # Nov19 household midnight
        assert f['observedEnergyKwh']==180 and f['projectedEnergyKwh']==120 and f['totalEnergyKwh']==300
        assert f['value']==900 and f['validDays']==7 and len(f['historyDays'])==7
        assert body['budgetWarning']['state']=='on_track' and not body['budgetWarning']['active']
        assert body['budgetWarning']['remainingBudget']==420 # accrued cost, not 1200-900
        assert body['budgetWarning']['evidence']['projectedExcess']==0


@pytest.mark.parametrize('budget,state,active,remaining', [('1500.00','on_track',False,720),('1350.00','at_target',False,570),('700.00','actual_over',True,-80)])
def test_budget_equality_within_and_actual_overspend(config,budget,state,active,remaining):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers,*_=prepare(client)
        patch(client,home,headers,budget={'value':budget,'unit':'TRY','chargeBasis':'energy_only'})
        warning=get(client,home)['budgetWarning']
        assert warning['state']==state and warning['active']==active and warning['remainingBudget']==remaining
        assert get(client,home)['budgetWarning']['warningId']==warning['warningId']
        baseline=get(client,home,mode='baseline')['budgetWarning']
        assert baseline['evidence']['evidenceId']!=warning['evidence']['evidenceId']


def test_missing_tariff_budget_and_cycle_preserve_independent_data(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers,*_=prepare(client)
        saved=client.get(home).json()
        patch(client,home,headers,tariff=None)
        body=get(client,home)
        assert body['cost']['value'] is None and body['cost']['unavailableReason']=='tariff_missing'
        assert body['forecast']['value'] is None and body['forecast']['totalEnergyKwh']==450 and body['forecast']['energyEligible']
        assert body['budget']['value']==1200 and body['budgetWarning']['remainingBudget'] is None
        assert body['budgetWarning']['unavailableReason']=='tariff_missing'
        patch(client,home,headers,tariff=saved['tariff'],budget=None)
        body=get(client,home)
        assert body['cost']['value']==780 and body['forecast']['value']==1350
        assert body['budgetWarning']['unavailableReason']=='budget_missing'
        patch(client,home,headers,billingCycle=None)
        body=get(client,home,mode='baseline')
        assert body['cost']['unavailableReason']=='billing_cycle_missing'
        assert not body['forecast']['energyEligible'] and body['budgetWarning']['unavailableReason']=='billing_cycle_missing'


def test_effective_tariff_must_cover_the_actual_and_full_forecast_period(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers,*_=prepare(client)
        tariff=client.get(home).json()['tariff']
        tariff['effectiveUntilExclusive']='2026-11-20T00:00:00+03:00'
        patch(client,home,headers,tariff=tariff)
        body=get(client,home)
        assert body['cost']['value']==780
        assert body['forecast']['energyEligible'] and body['forecast']['value'] is None
        assert body['forecast']['unavailableReason']=='tariff_period_mismatch'
        assert body['budgetWarning']['remainingBudget']==420 and body['budgetWarning']['projectedDifference'] is None
        tariff['effectiveFrom']='2026-11-02T00:00:00+03:00'
        patch(client,home,headers,tariff=tariff)
        assert get(client,home)['cost']['unavailableReason']=='tariff_period_mismatch'


def test_no_fabricated_forecast_without_daily_evidence_or_cutoff_coverage(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,*_=prepare(client,daily=False)
        body=get(client,home,mode='baseline')
        assert body['cost']['value']==780 # broad counter interval is supported
        assert body['forecast']['value'] is None and body['forecast']['unavailableReason']=='insufficient_history'
    with TestClient(create_app(config),base_url=BASE) as client:
        # Fresh app shares the database, use a second independent owned household.
        home,*_=prepare(client,'incomplete@example.com',finish=False)
        body=get(client,home,mode='baseline')
        assert body['cost']['coverage']['status']=='partial'
        assert body['cost']['value']==540
        assert body['budgetWarning']['remainingBudget'] is None
        assert body['budgetWarning']['unavailableReason']=='coverage_incomplete'
        assert client.get(home+'/forecast',params={'sampleRunId':RUN,'forecastMode':'reference'}).status_code==422


@pytest.mark.parametrize('change,reason', [({'period':{'start':'wrong'}},'forecast_period_mismatch'),
    ({'settingsRevision':999},'forecast_revision_mismatch'),({'readingRevisions':{}},'forecast_revision_mismatch'),
    ({'sampleRunId':'other-run'},'forecast_source_mismatch'),({'unit':'USD'},'forecast_basis_mismatch'),
    ({'chargeBasis':'invoice_total'},'forecast_basis_mismatch'),({'isStale':True},'forecast_stale'),
    ({'value':700},'forecast_cutoff_outdated')])
def test_warning_rejects_incompatible_forecast_snapshots(config,change,reason):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,*_=prepare(client)
        body=get(client,home)
        settings=client.get(home).json()
        row=SimpleNamespace(id=settings['householdId'],revision=settings['revision'],billing_cycle=settings['billingCycle'],budget=settings['budget'])
        forecast=deepcopy(body['forecast']);forecast.update(change)
        warning=warning_for(row,body['meta'],body['cost'],forecast,body['budget'])
        assert not warning['active'] and warning['unavailableReason']==reason
        assert warning['evidence']['projectedCost'] is None and warning['remainingBudget']==420


def test_reproducible_reference_command_ingests_a_fresh_owned_account(config):
    from wattwise.reference_finance import seed_reference
    with TestClient(create_app(config),base_url=BASE) as client:
        result=seed_reference(client,'november@example.com','A long synthetic password',ORIGIN['Origin'])
        assert result['acceptedReadings']==32
        assert (result['costToDate'],result['forecastCost'],result['remainingBudget'],result['projectedExcess'])==(780,1350,420,150)
        assert client.get('/api/v1/session').status_code==401 # helper signs out
        signed=client.post('/api/v1/sessions',headers=ORIGIN,json={'email':'november@example.com','password':'A long synthetic password'})
        assert signed.status_code==200
        home='/api/v1/households/'+result['householdId']
        query={'sampleRunId':RUN,'forecastMode':'reference','start':'2026-11-16T00:00:00+03:00','endExclusive':CUTOFF}
        overview=client.get(home+'/overview',params=query).json()
        assert overview['selectedPeriodEnergy']['value']==84
        assert sorted(a['value'] for a in overview['contributions']['appliances'])==[6,8,14,18]
        assert overview['contributions']['other']['value']==38
        assert overview['budgetWarning']['evidence']['projectedExcess']==150
        assert get(client,home,mode='baseline')['forecast']['methodId']=='recent-7-complete-days'
        # The real computed baseline must not silently become the stipulated reference.
        assert not get(client,home,mode='baseline')['forecast']['fixtureExpectation']


def test_selected_period_costs_and_explicit_forecast_cycle(config):
    from wattwise.reference_finance import seed_reference
    with TestClient(create_app(config),base_url=BASE) as client:
        seeded=seed_reference(client,'cost-detail@example.com','A long synthetic password',ORIGIN['Origin'])
        client.post('/api/v1/sessions',headers=ORIGIN,json={'email':'cost-detail@example.com','password':'A long synthetic password'})
        home='/api/v1/households/'+seeded['householdId']
        query={'sampleRunId':RUN,'start':'2026-11-16T00:00:00+03:00','endExclusive':CUTOFF}
        response=client.get(home+'/costs',params=query)
        assert response.status_code==200,response.text
        assert response.json()['cost']['value']==252
        device=next(d for d in client.get(home+'/devices',params={'sampleRunId':RUN}).json()['devices'] if d['name']=='Washing machine')
        detail=client.get(home+'/costs',params=query|{'deviceId':device['deviceId']})
        assert detail.status_code==200 and detail.json()['cost']['value']==54
        assert client.get(home+'/costs',params=query|{'deviceId':'foreign'}).status_code==404
        assert client.get(home+'/costs',params={'sampleRunId':RUN,'start':query['start']}).status_code==422
        assert client.get(home+'/forecast',params={'sampleRunId':RUN,'cycleStart':'2026-10-01T00:00:00Z','cycleEndExclusive':'2026-11-01T00:00:00Z'}).status_code==422
        assert client.get(home+'/forecast',params={'sampleRunId':RUN,'cycleStart':REFERENCE_CYCLE['start'],'cycleEndExclusive':REFERENCE_CYCLE['endExclusive']}).status_code==200


def test_true_zero_money_is_available(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers,*_=prepare(client)
        tariff=client.get(home).json()['tariff']
        tariff['ratePerKwh']='0.000000'
        patch(client,home,headers,tariff=tariff)
        result=get(client,home)
        assert result['cost']['value']==0 and result['cost']['unavailableReason'] is None
        assert result['forecast']['value']==0 and result['forecast']['eligible']
        assert result['budgetWarning']['state']=='on_track' and result['budgetWarning']['remainingBudget']==1200


def test_large_saved_cycle_does_not_hide_independent_usage(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers,*_=prepare(client)
        patch(client,home,headers,billingCycle={'start':'2025-01-01T00:00:00+03:00','endExclusive':REFERENCE_CYCLE['endExclusive']})
        response=client.get(home+'/overview',params={'sampleRunId':RUN,'start':'2026-11-16T00:00:00+03:00','endExclusive':CUTOFF})
        assert response.status_code==200,response.text
        result=response.json()
        assert result['selectedPeriodEnergy']['value']==110 # 260 at cutoff minus 150 at Nov16
        assert not result['forecast']['energyEligible']
        assert result['forecast']['energyUnavailableReason']=='cycle_range_unsupported'
