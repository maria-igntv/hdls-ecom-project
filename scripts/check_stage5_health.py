#!/usr/bin/env python3
"""Post-load health, durable replay and real async trace; no service interruptions."""
import base64
import json
import subprocess
import uuid

import stage5_common as c
from stage5_common import api


def run():
    report={'project':c.PROJECT,'scope':'after measured hour and final smoke; no fault injection','passed':False}
    try:
        report['readiness']={str(port):api.request('/readyz',port=port)[0] for port in (18080,18081,18082,18085)}
        assert all(status==200 for status in report['readiness'].values())
        report['scrape_targets']=len(c.prom('up'))
        report['targets_down']=c.prom('up == 0')
        assert report['scrape_targets']==17 and not report['targets_down']
        trace,key=uuid.uuid4().hex,uuid.uuid4().hex
        cart=api.ok('/api/cart/items/99989',999,'PUT',{'quantity':1})
        body={'expectedCartVersion':cart['version'],'expectedTotalMinor':cart['totalMinor']}
        order=api.ok('/api/orders',999,'POST',body,headers={'Idempotency-Key':key,'traceparent':'00-'+trace+'-0123456789abcdef-01'})
        replay=api.ok('/api/orders',999,'POST',body,headers={'Idempotency-Key':key})
        assert order['orderId']==replay['orderId']
        report['durable_replay_order_id']=order['orderId']
        trace_data={}
        def traced():
            nonlocal trace_data
            status,data=api.request('/api/traces/'+trace,port=13200,headers={'Accept':'application/json'})
            if status==200 and 'consume.notifications' in json.dumps(data):
                trace_data=data
                return True
            return False
        c.wait('post-load async trace visible',traced,90)
        c.save('postload-trace.json',trace_data)
        report['trace_id']=trace
        report['trace_through_outbox_and_rabbit']=True
        c.wait('post-load outbox drained',lambda:api.sql('SELECT count(*) FROM outbox_events WHERE published_at IS NULL')=='0')
        auth={'Authorization':'Basic '+base64.b64encode(b'commerce:local-rabbit-password').decode()}
        def queues_empty():
            queues=api.ok('/api/queues/%2F',port=15672,headers=auth)
            report['queues']={q['name']:{key:q.get(key,0) for key in ('messages','messages_ready','messages_unacknowledged','consumers')} for q in queues}
            return all(name in report['queues'] for name in ('search','notifications','search.dlq','notifications.dlq')) and all(q['messages']==0 for q in report['queues'].values())
        c.wait('queues and DLQ drained',queues_empty)
        report['unpublished_outbox']=int(api.sql('SELECT count(*) FROM outbox_events WHERE published_at IS NULL'))
        report['invariant_violations']=c.invariants()
        assert report['invariant_violations']==0
        containers=json.loads(subprocess.check_output(['docker','inspect',*api.command('ps','-a','-q').split()],text=True))
        report['oom_killed']=[row['Name'] for row in containers if row['State']['OOMKilled']]
        assert not report['oom_killed']
        report['firing_alerts']=[row['metric']['alertname'] for row in c.prom('ALERTS{alertstate="firing"}')]
        assert not report['firing_alerts'],report['firing_alerts']
        report['passed']=True
    except Exception as error:
        report['error']=str(error)
        raise
    finally:
        (c.ROOT/'docs/stage5_postload_results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':run()
