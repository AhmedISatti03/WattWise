import pytest
from fastapi.testclient import TestClient
from wattwise.main import create_app
from test_ingestion import BASE, ORIGIN, RUN, create, event_for, owner, provision, results, submit
from test_simulator import START, CUTOFF, client_for, new_run, replay
from wattwise.simulator import import_history

@pytest.fixture
def config(migrated):
    return migrated.model_copy(update={"cors_origins": [ORIGIN["Origin"]]})

def params(run, start=START, end=CUTOFF, **extra):
    return {"start": start, "endExclusive": end, "resolution": "day", "sampleRunId": run, **extra}

@pytest.mark.parametrize('scenario', ['normal', 'missing', 'disconnect', 'recovery', 'duplicate'])
def test_replayed_dashboard_matches_persisted_coverage_and_status(config, scenario):
    app=create_app(config)
    with TestClient(app,base_url=BASE) as client, TestClient(app,base_url=BASE) as writer:
        home,headers=owner(client)
        api=client_for(client,writer,home,headers)
        run='dashboard-'+scenario
        new_run(api,run,scenario)
        import_history(api,run)
        final,_=replay(api,run)
        response=client.get(home+'/overview',params=params(run))
        assert response.status_code==200,response.text
        data=response.json()
        assert data['meta']['requestId']==response.headers['x-request-id']
        assert data['meta']['sampleRunId']==run and data['meta']['sample'] is True
        assert data['meta']['asOf']==final['clockAt']
        status=client.get(home+'/device-status',params={'sampleRunId':run}).json()
        assert data['devices']==status['devices'] and data['collector']==status['collector']
        registered=client.get(home+'/devices',params={'sampleRunId':run}).json()
        for view in data['devices']:
            assert all(registered['devices'][data['devices'].index(view)][k]==v for k,v in view.items())
        for device in final['devices'].values():
            expected=client.get(home+'/readings/coverage',params=params(run,deviceId=device['deviceId'])).json()
            actual=data['selectedPeriodEnergy'] if device['scope']=='household' else next(a for a in data['contributions']['appliances'] if a['deviceId']==device['deviceId'])
            assert actual['value']==expected['total']['value']
            assert actual['coverage']==expected['total']['coverage']
            assert next(d['status'] for d in data['devices'] if d['deviceId']==device['deviceId'])==device['status']
        assert data['selectedPeriodEnergy']['period']==data['trend']['period']==data['contributions']['period']
        if scenario=='disconnect':
            assert data['collector']['status']=='unreachable'
            assert data['contributions']['other']['value'] is None
            assert data['selectedPeriodEnergy']['value'] is not None
        else:
            assert data['contributions']['other']['value']==pytest.approx(data['selectedPeriodEnergy']['value']-sum(a['value'] for a in data['contributions']['appliances']))
        assert data['cost']['value'] is None and data['forecast']['eligible'] is False
        assert client.get(home+'/overview',params=params(run)).json()['meta']['asOf']==final['clockAt']
        shorter=client.get(home+'/overview',params=params(run,end='2026-10-18T00:03:00+03:00')).json()
        assert shorter['selectedPeriodEnergy']['period']!=data['selectedPeriodEnergy']['period']

def test_true_zero_missing_plug_durable_restart_and_two_accounts(config):
    with TestClient(create_app(config),base_url=BASE) as client:
        home,headers=owner(client)
        collector,monitor=provision(client,home,headers)
        create(client,home+'/devices',headers,{'name':'Empty plug','sourceType':'synthetic','scope':'appliance','collectorId':collector['collectorId']})
        for at in ['2026-10-28T08:00:00Z','2026-10-28T09:00:00Z','2026-10-28T10:00:00Z']:
            assert results(submit(client,collector,event_for(collector,monitor,at,energy_import_total_kwh=5)))[0]['status']=='accepted'
        query=params(RUN,start='2026-10-28T08:00:00Z',end='2026-10-28T10:00:00Z',resolution='hour')
        response=client.get(home+'/overview',params=query)
        assert response.status_code==200,response.text
        data=response.json()
        assert data['selectedPeriodEnergy']['value']==0 and data['selectedPeriodEnergy']['unavailableReason'] is None
        assert [b['value'] for b in data['trend']['buckets']]==[0,0]
        assert data['contributions']['appliances'][0]['value'] is None
        assert data['contributions']['appliances'][0]['sharePercent'] is None
        assert data['contributions']['other']['value'] is None
        cookies=client.cookies
    with TestClient(create_app(config),base_url=BASE) as reopened:
        reopened.cookies.update(cookies)
        assert reopened.get(home+'/overview',params=query).json()['selectedPeriodEnergy']==data['selectedPeriodEnergy']
        other,_=owner(reopened,'other@example.com')
        for path in ['/overview','/consumption','/device-status']:
            assert reopened.get(home+path,params=query).status_code==404
        assert reopened.get(other+'/overview',params=query).status_code==404
    with TestClient(create_app(config),base_url=BASE) as anonymous:
        assert anonymous.get(home+'/overview',params=query).status_code==401

def test_invalid_ranges_foreign_device_and_run_isolation(config):
    app=create_app(config)
    with TestClient(app,base_url=BASE) as client,TestClient(app,base_url=BASE) as writer:
        home,headers=owner(client)
        api=client_for(client,writer,home,headers)
        new_run(api,'first')
        import_history(api,'first')
        p=params('first',end='2026-10-18T00:03:00+03:00')
        response=client.get(home+'/overview',params=p)
        assert response.status_code==200,response.text
        before=response.json()
        consumption=client.get(home+'/consumption',params=p).json()
        assert consumption['period']==before['trend']['period']
        assert consumption['coverage']==before['selectedPeriodEnergy']['coverage']
        assert client.get(home+'/overview',params=p|{'deviceId':'anything'}).status_code==422
        for fields in [{'start':'2025-01-01T00:00:00Z'},{'start':CUTOFF},{'endExclusive':'2028-01-01T00:00:00Z'},{'deviceId':'foreign'}]:
            r=client.get(home+'/consumption',params=p|fields)
            assert r.status_code in (422,404),r.text
        new_run(api,'second',seed=12)
        import_history(api,'second')
        assert client.get(home+'/overview',params=p).json()['selectedPeriodEnergy']==before['selectedPeriodEnergy']
        assert client.get(home+'/overview',params=p|{'sampleRunId':'foreign-run'}).status_code==404
        p.pop('sampleRunId')
        assert client.get(home+'/overview',params=p).json()['selectedPeriodEnergy']['value'] is None

def test_full_week_and_day_replay_match_seeded_generator(config):
    from wattwise.simulation_profile import Profile, frames
    from wattwise.simulator import instant
    history_start='2026-10-18T00:00:00+03:00'
    history_end='2026-10-25T00:00:00+03:00'
    cutoff='2026-10-25T00:00:10+03:00'
    profile=Profile(481,'normal','Europe/Istanbul',instant(history_start),instant(history_end),instant(cutoff))
    expected=list(frames(profile))
    boundaries={f.at:f.energy for f in expected}
    app=create_app(config)
    with TestClient(app,base_url=BASE) as client,TestClient(app,base_url=BASE) as writer:
        home,headers=owner(client)
        api=client_for(client,writer,home,headers)
        api.request('POST',api.home,{'runId':'full-week','scenario':'normal','seed':481,
                                    'historyStart':history_start,'historyEnd':history_end,'cutoffAt':cutoff})
        import_history(api,'full-week')
        replay(api,'full-week')
        for start,count in [(history_start,7),('2026-10-24T00:00:00+03:00',1)]:
            response=client.get(home+'/overview',params=params('full-week',start=start,end=history_end))
            assert response.status_code==200,response.text
            result=response.json()
            deltas=[b-a for a,b in zip(boundaries[instant(start)],boundaries[instant(history_end)])]
            assert result['selectedPeriodEnergy']['value']==pytest.approx(float(deltas[0]))
            assert len(result['trend']['buckets'])==count
            assert sum(b['value'] for b in result['trend']['buckets'])==pytest.approx(float(deltas[0]))
            assert sorted(a['value'] for a in result['contributions']['appliances'])==pytest.approx(sorted(float(v) for v in deltas[1:]))
            assert result['contributions']['other']['value']==pytest.approx(float(deltas[0]-sum(deltas[1:])))
            assert all(b['partialBucket'] is False for b in result['trend']['buckets'])
