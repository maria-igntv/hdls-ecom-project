#!/usr/bin/env python3
"""One demo purchase with replay, real async trace and retained restore evidence."""
import json
import subprocess
import time
import urllib.parse
import uuid

import stage5_common as c
from stage5_common import api

BUYER = 997
PRODUCT = 99989


def inventory():
    on_hand, reserved = map(int, api.sql(
        f"SELECT on_hand||':'||reserved FROM inventory WHERE product_id={PRODUCT}"
    ).split(':'))
    return {'on_hand': on_hand, 'reserved': reserved}


def run():
    started = time.monotonic()
    report = {'project': c.PROJECT, 'scope': 'one functional purchase; no load or fault injection',
              'buyer': BUYER, 'product': PRODUCT, 'checks': {}, 'passed': False}
    output = c.OUTPUT / 'demo'
    output.mkdir(parents=True, exist_ok=True)

    def check(name, value=True):
        report['checks'][name] = value
        print(name + ': ' + json.dumps(value, ensure_ascii=False), flush=True)

    try:
        # The script changes only seeded demo data in the selected Compose stack.
        container = api.command('ps', '-q', 'commerce-1').strip()
        assert container, 'Initialize the selected stage-5 stack first'
        env = json.loads(subprocess.check_output(['docker', 'inspect', container], text=True))[0]['Config']['Env']
        profiles = next(v.split('=', 1)[1] for v in env if v.startswith('SPRING_PROFILES_ACTIVE='))
        assert 'demo' in profiles.split(','), 'This scenario requires the synthetic demo profile'
        c.wait('demo readiness', lambda: all(api.request('/readyz', port=p)[0] == 200 for p in (18080, 18081, 18082, 18085)))
        assert len(c.prom('up')) == 17 and not c.prom('up == 0')
        check('readiness_and_17_targets')

        query = '/api/search?' + urllib.parse.urlencode({'q': str(PRODUCT), 'inStock': 'true', 'limit': 20})
        found = api.ok(query)
        assert any(item['id'] == PRODUCT for item in found['items']), found
        card = api.ok('/api/products/' + str(PRODUCT))
        assert card['active'] and card['available'] > 0
        check('search_and_card', {'id': card['id'], 'name': card['name'], 'priceMinor': card['priceMinor']})

        # This dedicated seeded buyer is reset through the public cart API only.
        for item in api.ok('/api/cart', BUYER)['items']:
            api.ok('/api/cart/items/' + str(item['productId']), BUYER, 'PUT', {'quantity': 0})
        before = inventory()
        cart = api.ok('/api/cart/items/' + str(PRODUCT), BUYER, 'PUT', {'quantity': 1})
        assert len(cart['items']) == 1 and inventory() == before
        check('cart_does_not_reserve', {'quantity': 1, 'totalMinor': cart['totalMinor']})

        trace, key = uuid.uuid4().hex, 'demo-' + uuid.uuid4().hex
        body = {'expectedCartVersion': cart['version'], 'expectedTotalMinor': cart['totalMinor']}
        headers = {'Idempotency-Key': key, 'traceparent': '00-' + trace + '-0123456789abcdef-01'}
        status, order = api.request('/api/orders', BUYER, 'POST', body, headers=headers)
        assert status == 201, (status, order)
        oid = str(uuid.UUID(order['orderId']))
        replay_status, replay = api.request('/api/orders', BUYER, 'POST', body, headers={'Idempotency-Key': key})
        assert replay_status == status and replay == order
        assert inventory() == {'on_hand': before['on_hand'], 'reserved': before['reserved'] + 1}
        assert api.sql(f"SELECT count(*) FROM orders WHERE user_id={BUYER} AND idempotency_key='{key}'") == '1'
        check('checkout_replay', {'orderId': oid, 'same_response': True, 'orders_created': 1, 'units_reserved': 1})

        payment = api.pay(BUYER, oid)
        pid = str(uuid.UUID(payment['paymentId']))
        assert api.pay(BUYER, oid)['paymentId'] == pid
        assert api.sql(f"SELECT count(*) FROM provider.payments WHERE id='{pid}'") == '1'
        api.provider('/demo/payments/' + pid + '/state', 'POST', {'state': 'SUCCEEDED'})
        c.wait('paid order', lambda: api.state(oid) == 'PAID:SUCCEEDED')
        paid_inventory = inventory()
        assert paid_inventory == {'on_hand': before['on_hand'] - 1, 'reserved': before['reserved']}
        event = str(uuid.uuid4())
        for _ in range(2):
            assert api.callback(pid, event)[0] == 200
        assert inventory() == paid_inventory
        assert api.sql(f"SELECT count(*) FROM payment_webhooks WHERE event_id='{event}'") == '1'
        check('payment_and_webhook_replay', {'paymentId': pid, 'state': 'PAID:SUCCEEDED',
                                            'provider_payments': 1, 'units_sold': 1, 'duplicate_webhooks': 2})
        assert api.ok('/api/orders/' + oid, BUYER)['status'] == 'PAID'
        assert any(row['id'] == oid for row in api.ok('/api/orders', BUYER))
        assert api.request('/api/orders/' + oid, BUYER - 1)[0] == 404
        check('history_and_ownership')

        trace_data = {}

        def trace_visible():
            nonlocal trace_data
            status, data = api.request('/api/traces/' + trace, port=13200, headers={'Accept': 'application/json'})
            if status == 200 and 'consume.notifications' in json.dumps(data):
                trace_data = data
                return True
            return False

        c.wait('HTTP to outbox/Rabbit consumer trace', trace_visible, 90)
        (output / 'trace.json').write_text(json.dumps(trace_data, indent=2) + '\n')
        check('async_trace', {'trace_id': trace, 'consumer': 'consume.notifications', 'tempo_path': '/api/traces/' + trace})

        logs = api.command('logs', '--no-log-prefix', '--tail', '100', 'commerce-1', 'commerce-2', 'worker-1', 'worker-2')
        ecs = []
        for line in logs.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if '@timestamp' in row and 'message' in row and (row.get('log', {}).get('level') or row.get('log.level')):
                ecs.append(row)
        assert ecs, 'No structured ECS log samples'
        (output / 'ecs-sample.json').write_text(json.dumps(ecs[0], ensure_ascii=False, indent=2) + '\n')
        check('ecs_log_sample', {'format': 'ECS', 'scope': 'process log sample; not a per-request audit log'})

        c.wait('outbox drains', lambda: api.sql('SELECT count(*) FROM outbox_events WHERE published_at IS NULL') == '0')
        c.wait('queues drain', lambda: all(api.queue_count(q) == 0 for q in ('search', 'notifications', 'search.dlq', 'notifications.dlq')))
        violations = c.invariants()
        assert violations == 0
        check('invariants_and_queues', {'invariant_violations': violations, 'unpublished_outbox': 0, 'dlq_messages': 0})

        restore = json.loads((c.ROOT / 'docs/stage5_restore_results.json').read_text())
        assert all(restore[k] for k in ('base_backup_verified', 'fingerprints_match', 'post_target_change_excluded', 'paid_order_http_verified', 'objects_sha256_match'))
        check('retained_pitr_evidence', {'scope': 'saved earlier drill; no restore executed by this demo',
                                       'project': restore['project'], 'images_restored': restore['images_restored'],
                                       'objects_sha256_match': restore['objects_sha256_match'],
                                       'restore_to_api_seconds': restore['restore_to_api_seconds']})
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        (c.ROOT / 'docs/stage5_demo_results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print('Demo ' + ('PASSED' if report['passed'] else 'FAILED'), flush=True)


if __name__ == '__main__':
    run()
