"""Fixed helper program copied into the locally built InfraSage TCP probe image."""
import errno
import json
import signal
import socket
import sys
import time
from datetime import datetime, timezone

PROTOCOL = 'infrasage-tcp-v1'
TCP_OUTCOMES = ('connected', 'refused', 'timeout', 'dns_error', 'network_unreachable')


class ProbeDeadline(RuntimeError):
    pass


def run_probe(config):
    """No shell, no Redis commands, no payload: resolve and attempt one TCP endpoint."""
    result = {'protocol': PROTOCOL, 'request_id': config['request_id'],
              'worker_id': config['worker_id'],
              'endpoint': {'host': config['redis_host'], 'port': config['redis_port']}}
    try:
        addresses = socket.getaddrinfo(config['redis_host'], config['redis_port'],
                                       type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        if not addresses:
            raise socket.gaierror('Empty DNS answer')
        if len(addresses) > 16:
            raise RuntimeError('Oversized DNS answer')
        deadline = time.monotonic() + config['connection_timeout']
        failures = set()
        for family, socktype, proto, _, address in addresses:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failures.add('timeout')
                break
            try:
                with socket.socket(family, socktype, proto) as sock:
                    sock.settimeout(remaining)
                    sock.connect(address)
                outcome = 'connected'
                result['resolved_address'] = list(address)
                result.update(status='completed', outcome=outcome)
                break
            except ConnectionRefusedError:
                failures.add('refused')
            except (socket.timeout, TimeoutError):
                failures.add('timeout')
            except OSError as error:
                if error.errno == errno.ECONNREFUSED:
                    failures.add('refused')
                elif error.errno == errno.ETIMEDOUT:
                    failures.add('timeout')
                elif error.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
                    failures.add('network_unreachable')
                else:
                    raise
        if failures and 'outcome' not in result:
            # A refusal proves a route responded even if other addresses timed out.
            outcome = next(label for label in ('refused', 'timeout', 'network_unreachable') if label in failures)
            result.update(status='completed', outcome=outcome)
    except socket.gaierror:
        result.update(status='completed', outcome='dns_error')
    except ProbeDeadline:
        result.update(status='failed', error='Helper execution deadline exceeded without a reliable socket result')
    except Exception as error:
        result.update(status='failed', error=f'Internal probe error: {error}')
    result['observed_at'] = datetime.now(timezone.utc).isoformat()
    return result


def main():
    config = json.loads(sys.argv[1])
    def expired(*_):
        raise ProbeDeadline()
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, config['probe_deadline'])
    try:
        result = run_probe(config)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps(result, allow_nan=False), flush=True)
    return 0 if result['status'] == 'completed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
