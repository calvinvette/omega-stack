#!/usr/bin/env python3
"""Compile the Compose service definitions to namespace-local Kubernetes resources."""
import argparse
import re
import shlex
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
STACK = yaml.safe_load((HERE.parents[1] / 'compose.yml').read_text())
CONFIG = yaml.safe_load((HERE / 'settings.yaml').read_text())
VARIABLE = re.compile(r'\$\{([A-Z0-9_]+)(?::[-?][^}]*)?\}')


def document(kind, name, spec, api='v1'):
    return {'apiVersion': api, 'kind': kind, 'metadata': {'name': name}, 'spec': spec}


def claims():
    for name, size in CONFIG['claims'].items():
        mode = CONFIG['airflowAccess'] if name == 'airflow-logs' else 'ReadWriteOnce'
        yield document('PersistentVolumeClaim', name, {
            'accessModes': [mode], 'resources': {'requests': {'storage': size}}})


def resources(name, registry):
    service = STACK['services'][name]
    job = name.endswith('-init')
    labels = {'app.kubernetes.io/name': name, 'app.kubernetes.io/part-of': 'omega-stack'}
    ports = CONFIG['ports'].get(name, [])
    if ports:
        network = {'selector': labels, 'ports': [
            {'name': f'tcp-{p}', 'port': p, 'targetPort': p} for p in ports]}
        if name in ('kafka', 'spark-master'):
            # The controller and Spark master resolve their own DNS names during startup.
            network.update(clusterIP='None', publishNotReadyAddresses=True)
        yield document('Service', name, network)
    image = service['image']
    if image.startswith('omega-'):
        image = registry.rstrip('/') + '/' + image
    container = {'name': name, 'image': image, 'imagePullPolicy': 'IfNotPresent'}
    pod = {'automountServiceAccountToken': False, 'enableServiceLinks': False,
           'containers': [container], 'restartPolicy': 'OnFailure' if job else 'Always'}
    fields = dict(service.get('environment', {}))
    if name == 'kafka':
        fields.update(KAFKA_ADVERTISED_LISTENERS='INTERNAL://kafka:29092',
                      KAFKA_LISTENERS='INTERNAL://:29092,CONTROLLER://:9093',
                      KAFKA_LISTENER_SECURITY_PROTOCOL_MAP='INTERNAL:PLAINTEXT,CONTROLLER:PLAINTEXT')
    if name == 'mlflow':
        fields['MLFLOW_SERVER_ALLOWED_HOSTS'] = (
            '127.0.0.1:5000,localhost:5000,mlflow:5000,mlflow.$(POD_NAMESPACE):5000,'
            'mlflow.$(POD_NAMESPACE).svc:5000,mlflow.$(POD_NAMESPACE).svc.cluster.local:5000,'
            '${MLFLOW_SERVER_ALLOWED_HOSTS:-}')
    if name == 'opensharing':
        fields['SERVER_PUBLIC_URL'] = CONFIG['openSharingUrl']
        fields['AWS_ENDPOINT_URL_S3'] = CONFIG['openSharingFileEndpoint']
    if name == 'delta-sharing':
        fields['SHARING_FILE_ENDPOINT'] = CONFIG['sharingFileEndpoint']
    if name == 'postgres':
        fields['PGDATA'] = '/var/lib/postgresql/data/pgdata'
    if name in ('spark-master', 'spark-worker', 'spark-connect'):
        fields['SPARK_LOCAL_IP'] = '$(POD_IP)'
    keys = set()

    def expand(value):
        def reference(match):
            key = match.group(1)
            keys.add(key)
            return '$(CFG_' + key + ')'
        return VARIABLE.sub(reference, str(value))

    if 'entrypoint' in service:
        container['command'] = service['entrypoint']
    if 'command' in service:
        cmd = service['command']
        args = shlex.split(cmd) if isinstance(cmd, str) else cmd
        container['args'] = [expand(a) for a in args]
        if name == 'spark-connect':
            container['args'] += ['--conf', 'spark.driver.port=7078', '--conf', 'spark.blockManager.port=7079']
    if 'healthcheck' in service:
        check = service['healthcheck']['test']
        command = [expand(a) for a in check[1:]]
        if check[0] == 'CMD-SHELL':
            command = ['/bin/sh', '-ec', *command]
        container['readinessProbe'] = {'exec': {'command': command}, 'timeoutSeconds': 15,
                                       'periodSeconds': 20, 'failureThreshold': 6}
    elif ports:
        container['readinessProbe'] = {'tcpSocket': {'port': ports[0]}, 'periodSeconds': 10}
    values = [{'name': k, 'value': expand(v)} for k, v in fields.items()]
    env = [{'name': 'CFG_' + k, 'valueFrom': {'secretKeyRef': {'name': 'omega-env', 'key': k}}}
           for k in sorted(keys)]
    if name == 'mlflow':
        env.append({'name': 'POD_NAMESPACE', 'valueFrom': {'fieldRef': {'fieldPath': 'metadata.namespace'}}})
    if 'SPARK_LOCAL_IP' in fields:
        env.append({'name': 'POD_IP', 'valueFrom': {'fieldRef': {'fieldPath': 'status.podIP'}}})
    container['env'] = env + values
    for mount in service.get('volumes', []):
        claim, path = mount.split(':')
        if claim not in CONFIG['claims']:
            raise ValueError(f'Undeclared volume {claim}')
        pod.setdefault('volumes', []).append({'name': claim, 'persistentVolumeClaim': {'claimName': claim}})
        container.setdefault('volumeMounts', []).append({'name': claim, 'mountPath': path})
    if 'volumes' in pod:
        pod['securityContext'] = {'fsGroup': 1000, 'fsGroupChangePolicy': 'OnRootMismatch'}
    template = {'metadata': {'labels': labels}, 'spec': pod}
    if job:
        yield document('Job', name, {'template': template, 'backoffLimit': 4}, 'batch/v1')
    else:
        yield document('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'},
                       'selector': {'matchLabels': labels}, 'template': template}, 'apps/v1')


def render(registry, stage=None):
    stages = CONFIG['stages']
    names = [name for group in stages for name in group]
    if sorted(names) != sorted(STACK['services']):
        raise ValueError('Every Compose service must occur in exactly one stage')
    if stage in (0, None):
        yield from claims()
    for name in names if stage is None else stages[stage]:
        yield from resources(name, registry)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', required=True, help='Image registry and project prefix')
    parser.add_argument('--stage', type=int, choices=range(len(CONFIG['stages'])))
    args = parser.parse_args()
    print(yaml.safe_dump_all(render(args.registry, args.stage), sort_keys=False))
