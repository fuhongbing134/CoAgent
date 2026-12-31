"""C: validate original tool buffers before use; corroborate admission in adapter order."""
import json
import secrets

from workbench.collaboration.collaboration_protocol import strict_object


class Refusal(ValueError):
    pass


def check(ok, key):
    if not ok:
        raise Refusal(key)


def source(params):
    check(type(params) is dict and set(params)=={'arguments','name','source'}, 'params')
    proof = params['source']
    check(type(proof) is dict and set(proof)=={'raw','call','session'}, 'source')
    for key in ('call','session'):
        val = proof[key]
        check(type(val) is str and 0 < len(val) <= 256 and val.isprintable(), 'source_id')
    raw = proof['raw']
    check(type(raw) is str and 0 < len(raw.encode('utf8')) <= 24576, 'source_size')
    try:
        original = strict_object(raw)
    except ValueError as error:
        raise Refusal('duplicate_key' if str(error).startswith('duplicate JSON key') else 'source_invalid') from None
    # Strict decoding has already happened. Normalizing here compares types and key order.
    def canonical(obj):
        return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=False)
    check(canonical(original)==canonical(params['arguments']), 'source_changed')
    return proof['session'],proof['call'],dict(name=params['name'],arguments=original)


class Order:
    def __init__(self):
        self.session = None
        self.receipts = {}
        self.confirmed = False

    def start(self, params):
        session, call, request = source(params)
        check(session == (self.session or session) and call not in self.receipts, 'source_identity')
        self.session = session
        return call,request

    def ack(self, call, name, reply):
        nonce = secrets.token_hex(16)
        self.receipts[call] = name,nonce
        return dict(reply, workbench_ack=nonce)

    def confirm(self, actual):
        # Match every private host acknowledgement in the native JSON event sequence.
        # Its per-call value is generated only after this pipe operation succeeds.
        check(self.receipts and not self.confirmed, 'order_missing')
        expected = [('session',self.session)]
        for call,(name,nonce) in self.receipts.items():
            expected.extend([('tool_call',call,name),('coagent.ack',call,nonce),('tool_result',call,'completed')])
        # A closed pipe alone cannot tell us whether the last stream step committed.
        last_ack = next(reversed(self.receipts.values()))[1]
        expected.extend([('coagent.seal',self.session,last_ack),('final',self.session)])
        check(actual==expected, 'terminal_order')
        self.confirmed = True
