"""Opt-in experiments on an explicitly owned official Voting App lab, not a twin."""
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import re
import time
import uuid

import requests

from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.catalogue_loader import load_catalogues
from lab.investigation_service import lab_probe_context
from lab.voting_app_diagnostics import (
    CollectorManager, OPERATIONS, VOTING_APP_CATALOGUE_DIR, build_investigation_config, run_voting_app_investigation,
)

KIND='voting-app-phase2c'
SERVICES={'redis','db','worker','vote','result'}
SCENARIOS={
    'healthy':{'fault':'none','catalogue_hypothesis':'no_fault'},
    'redis_stopped':{'fault':'lab Redis container stopped','catalogue_hypothesis':'redis_process_stopped'},
    'redis_port_unavailable':{'fault':'Redis TCP port set to 0; Unix socket and process remain available',
                              'catalogue_hypothesis':'redis_service_degraded',
                              'mapping_note':'Provisional category mapping: running Redis with its TCP listener disabled'},
    'worker_network_interruption':{'fault':'Only worker detached from owned redis-tier network; database tier retained',
                                   'catalogue_hypothesis':'worker_redis_network_failure'},
    'db_stopped':{'fault':'lab PostgreSQL container stopped','catalogue_hypothesis':'postgres_process_stopped'},
    'worker_stopped':{'fault':'lab worker container stopped','catalogue_hypothesis':'worker_process_stopped'},
    'vote_stopped':{'fault':'lab vote frontend container stopped','catalogue_hypothesis':'vote_frontend_unavailable'},
    'result_stopped':{'fault':'lab result frontend container stopped','catalogue_hypothesis':'result_frontend_unavailable'},
    'worker_db_network_interruption':{'fault':'Only worker detached from owned db-tier network; Redis tier retained',
                                      'catalogue_hypothesis':'worker_postgres_network_failure'},
    'worker_frozen':{'fault':'Worker PID 1 stopped with SIGSTOP; the container still reports running',
                     'catalogue_hypothesis':'other_unknown',
                     'mapping_note':'Uncatalogued silent fault, as the twin other_unknown chaos fault'},
    'worker_redis_endpoint_wrong':{'fault':'Worker /etc/hosts maps redis to an unreachable address; latent while '
                                           'the cached Redis connection lives',
                                   'catalogue_hypothesis':'worker_redis_endpoint_wrong'},
}
WRONG_REDIS_IP='10.255.255.1'
HOSTS_BACKUP='/etc/hosts.infrasage.bak'
STOP_SCENARIOS={'redis_stopped':'redis','db_stopped':'db','worker_stopped':'worker',
                'vote_stopped':'vote','result_stopped':'result'}
DETACH_SCENARIOS={'worker_network_interruption':'redis-tier','worker_db_network_interruption':'db-tier'}
HEALTHY_HYPOTHESES=(None,'no_fault')
# Restart order: data stores before their clients.
RESTORE_ORDER=('redis','db','worker','vote','result')
EXPERIMENT_DEADLINE_SECONDS=120.0


class IsolationError(ValueError):
    pass


def validate_manifest(manifest):
    if not isinstance(manifest,dict) or manifest.get('schema_version')!=1 or manifest.get('lab_kind')!=KIND:
        raise IsolationError('Unsupported lab manifest')
    token=manifest.get('token','')
    if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):
        raise IsolationError('Invalid lab ownership token')
    if manifest.get('project')!='infrasage-voting-phase2c-'+token[:10]:
        raise IsolationError('Project does not match the isolated manifest token')
    if set(manifest.get('services',{}))!=SERVICES:
        raise IsolationError('Manifest must identify all five actual sample services')
    if not {'redis-tier','db-tier'} <= set(manifest.get('networks',{})) <= {'redis-tier','db-tier','ui-tier'}:
        raise IsolationError('Manifest must identify both isolated networks')
    ids=list(manifest['services'].values())+list(manifest['networks'].values())
    if any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in ids) or len(set(ids))!=len(ids):
        raise IsolationError('Missing, ambiguous or duplicate resource identities')
    if set(manifest.get('images',{}))!=SERVICES:
        raise IsolationError('Pinned application image identities required')
    return manifest


def evaluate_investigation(investigation,ground_truth):
    result=investigation['result']
    decision=result['decision']
    diagnosed=result['diagnosed_hypothesis']
    truth=ground_truth['catalogue_hypothesis']
    if decision=='ABSTAIN':comparison='abstention'
    elif decision=='DIAGNOSED' and truth in HEALTHY_HYPOTHESES:
        comparison='correct_healthy' if diagnosed in HEALTHY_HYPOTHESES else 'false_positive_on_healthy'
    elif decision=='DIAGNOSED' and diagnosed in HEALTHY_HYPOTHESES:comparison='missed_fault'
    elif decision=='DIAGNOSED':
        comparison='correct_known_diagnosis' if diagnosed==truth else 'incorrect_known_diagnosis'
    else:comparison='invalid_nonterminal_result'
    observations=result['observations']
    completed={o['test_identifier'] for o in observations if o['execution_status']=='completed'}
    return {'comparison':comparison,'calibrated_accuracy_claim':False,
            'selected_test_order':[s['test']['identifier'] for s in result['selections']],
            'outcomes':[{'test_id':o['test_identifier'],'status':o['execution_status'],'outcome':o['observed_outcome']} for o in observations],
            'all_attempted_observations_completed':bool(observations) and all(o['execution_status']=='completed' for o in observations),
            'both_supported_tests_completed':{'redis_runtime_state','worker_redis_connectivity'} <= completed,
            'all_supported_tests_completed':set(OPERATIONS) <= completed,
            'admitted_evidence_count':len(investigation['evidence_records']),
            'posterior_sum':sum(result['final_beliefs'].values()),
            'measured_energy_joules':None,
            'estimated_energy_joules':result['total_estimated_energy_joules'],
            'estimated_latency_seconds':result['total_estimated_latency_seconds'],
            'actual_investigation_seconds':investigation['elapsed_seconds']}


class VotingAppLab:
    def __init__(self,client,manifest,helper_image,output_directory,*,session=None,investigator=None):
        self.client=client
        self.manifest=validate_manifest(manifest)
        self.helper_image=helper_image
        self.output_directory=Path(output_directory)
        self.session=session or requests.Session()
        self.session.trust_env=False
        self.investigator=investigator or self._investigate

    def _labels(self,labels,*,service=None,network=None):
        expected={'org.infrasage.lab':KIND,'org.infrasage.lab.token':self.manifest['token'],
                  'com.docker.compose.project':self.manifest['project']}
        if service is not None:expected['com.docker.compose.service']=service
        if network is not None:expected['com.docker.compose.network']=network
        if not isinstance(labels,dict) or any(labels.get(k)!=v for k,v in expected.items()):
            raise IsolationError('Resource ownership labels do not match this lab')

    def owned_container(self,service):
        if service not in SERVICES:raise IsolationError('Unsupported service target')
        container=self.client.containers.get(self.manifest['services'][service])
        container.reload()
        self._labels(container.attrs.get('Config',{}).get('Labels'),service=service)
        if container.id!=self.manifest['services'][service] or container.attrs.get('Image')!=self.manifest['images'][service]['id']:
            raise IsolationError('Container or pinned sample image identity changed')
        return container

    def owned_network(self,role):
        if role not in self.manifest['networks']:raise IsolationError('Unsupported network target')
        network=self.client.networks.get(self.manifest['networks'][role])
        network.reload()
        self._labels(network.attrs.get('Labels'),network=role)
        if network.id!=self.manifest['networks'][role]:raise IsolationError('Network identity mismatch')
        return network

    def validate_resources(self):
        for service in SERVICES:self.owned_container(service)
        for role in self.manifest['networks']:self.owned_network(role)

    def snapshot(self):
        self.validate_resources()
        services={}
        for service in sorted(SERVICES):
            c=self.owned_container(service)
            services[service]={'id':c.id,'name':c.name,'image':c.attrs['Image'],
                               'state':deepcopy(c.attrs.get('State')),
                               'networks':deepcopy(c.attrs.get('NetworkSettings',{}).get('Networks',{})),
                               'ports':deepcopy(c.attrs.get('NetworkSettings',{}).get('Ports',{}))}
        worker=self.owned_container('worker')
        return {'captured_at':datetime.now(timezone.utc).isoformat(),'services':services,
                'worker_logs':worker.logs(tail=30,timestamps=True).decode('utf-8',errors='replace')}

    def service_url(self,service):
        if service not in ('vote','result'):raise IsolationError('Only lab UI HTTP endpoints are supported')
        bindings=self.owned_container(service).attrs.get('NetworkSettings',{}).get('Ports',{}).get('80/tcp')
        if not isinstance(bindings,list) or len(bindings)!=1 or bindings[0].get('HostIp')!='127.0.0.1':
            raise IsolationError('UI endpoint is not a single loopback-only binding')
        port=bindings[0].get('HostPort','')
        if not str(port).isdigit() or not 1<=int(port)<=65535:raise IsolationError('Malformed UI port')
        return 'http://127.0.0.1:'+str(port)+'/'

    def redis_command(self,*arguments):
        result=self.owned_container('redis').exec_run(['redis-cli','-s','/tmp/redis.sock',*arguments])
        output=result.output.decode('utf-8',errors='replace').strip()
        if result.exit_code!=0 or output.startswith('ERR'):
            raise RuntimeError('Owned Redis command failed: '+output)
        return output

    def verify_baseline(self,timeout_seconds=75):
        self.validate_resources()
        end=time.monotonic()+timeout_seconds
        last_error='not attempted'
        while time.monotonic()<end:
            try:
                if any(self.owned_container(s).attrs.get('State',{}).get('Status')!='running' for s in SERVICES):
                    raise RuntimeError('One of the five sample services is not running')
                if self.redis_command('PING')!='PONG' or self.redis_command('CONFIG','GET','port').splitlines()!=['port','6379']:
                    raise RuntimeError('Redis baseline listener is not restored')
                vote_url,result_url=self.service_url('vote'),self.service_url('result')
                vote_get=self.session.get(vote_url,timeout=5);vote_get.raise_for_status()
                result_get=self.session.get(result_url,timeout=5);result_get.raise_for_status()
                # A unique controlled lab vote must traverse Flask -> Redis -> .NET
                # worker -> PostgreSQL. This is stronger than container health alone.
                voter='phase2c-'+uuid.uuid4().hex
                self.session.cookies.clear()
                response=self.session.post(vote_url,data={'vote':'a'},cookies={'voter_id':voter},timeout=5)
                response.raise_for_status()
                sql="SELECT vote FROM votes WHERE id = '"+voter+"';"
                while time.monotonic()<end:
                    db=self.owned_container('db')
                    query=db.exec_run(['psql','-U','postgres','-d','postgres','-Atc',sql])
                    if query.exit_code==0 and query.output.decode().strip()=='a':
                        return {'verified_at':datetime.now(timezone.utc).isoformat(),
                                'vote_url':vote_url,'result_url':result_url,'voter_id':voter,
                                'vote_http_status':response.status_code,'result_http_status':result_get.status_code,
                                'database_vote':'a','path':'actual vote HTTP -> Redis -> sample .NET worker -> PostgreSQL',
                                'result_scores_stream_verified':False}
                    if self.owned_container('worker').attrs.get('State',{}).get('Status')!='running':
                        raise RuntimeError('Sample worker exited before vote reached PostgreSQL')
                    time.sleep(.25)
                raise TimeoutError('Vote did not reach PostgreSQL')
            except (requests.RequestException,RuntimeError) as error:
                last_error=str(error)
                time.sleep(.25)
        raise TimeoutError('Healthy baseline not verified: '+last_error)

    def inject(self,scenario):
        self.validate_resources()
        if scenario=='healthy':return {'method':'none'}
        if scenario in STOP_SCENARIOS:
            service=STOP_SCENARIOS[scenario]
            container=self.owned_container(service);container.stop(timeout=5)
            container=self.owned_container(service)
            if container.attrs.get('State',{}).get('Status')!='exited':raise RuntimeError(service+' stop did not take effect')
            return {'method':'Docker stop','service':service,'container_id':container.id,'verified_state':'exited'}
        if scenario=='redis_port_unavailable':
            self.redis_command('CONFIG','SET','port','0')
            if self.redis_command('CONFIG','GET','port').splitlines()!=['port','0']:
                raise RuntimeError('Redis TCP listener disable was not verified')
            if self.owned_container('redis').attrs['State']['Status']!='running':raise RuntimeError('Redis process unexpectedly stopped')
            return {'method':'Redis CONFIG SET port 0 over owned Unix socket','process_running':True,'tcp_port':0}
        if scenario in DETACH_SCENARIOS:
            role=DETACH_SCENARIOS[scenario]
            network=self.owned_network(role);worker=self.owned_container('worker')
            endpoint=worker.attrs.get('NetworkSettings',{}).get('Networks',{}).get(network.name)
            if not endpoint:raise IsolationError('Worker is not attached to the owned '+role+' network')
            network.disconnect(worker)
            worker=self.owned_container('worker')
            if network.name in worker.attrs.get('NetworkSettings',{}).get('Networks',{}):raise RuntimeError('Network disconnect not applied')
            other='db-tier' if role=='redis-tier' else 'redis-tier'
            return {'method':'Docker network disconnect','worker_id':worker.id,'network_id':network.id,
                    'network_role':role,'original_aliases':endpoint.get('Aliases',[]),
                    other.replace('-','_')+'_not_disconnected':True}
        if scenario=='worker_frozen':
            worker=self.owned_container('worker');worker.kill(signal='SIGSTOP')
            state=self._worker_pid1_state()
            if not state.startswith('T'):raise RuntimeError('Worker SIGSTOP not verified: PID 1 state '+state)
            return {'method':'Docker kill --signal=SIGSTOP','worker_id':worker.id,'pid1_state':state,
                    'container_status':self.owned_container('worker').attrs.get('State',{}).get('Status')}
        if scenario=='worker_redis_endpoint_wrong':
            self._worker_exec(['cp','/etc/hosts',HOSTS_BACKUP],'back up worker /etc/hosts')
            self._worker_exec(['sh','-c',"echo '"+WRONG_REDIS_IP+" redis' >> /etc/hosts"],'override redis in worker /etc/hosts')
            resolved=self._worker_exec(['getent','hosts','redis'],'resolve redis in worker').split()
            if not resolved or resolved[0]!=WRONG_REDIS_IP:raise RuntimeError('Worker redis override not verified')
            return {'method':'worker /etc/hosts override','wrong_ip':WRONG_REDIS_IP,'resolved':resolved[0]}
        raise ValueError('Unknown scenario')

    def _worker_exec(self,command,action):
        result=self.owned_container('worker').exec_run(command)
        if result.exit_code!=0:raise RuntimeError(action+' failed: exit '+str(result.exit_code))
        return result.output.decode('utf-8',errors='replace')

    def _worker_pid1_state(self):
        output=self._worker_exec(['cat','/proc/1/status'],'read worker PID 1 state')
        return next((line.split(':',1)[1].strip() for line in output.splitlines() if line.startswith('State:')),'')

    def _restore_worker_process(self):
        """Undo the worker-local scenarios: resume a stopped PID 1 and put back /etc/hosts."""
        worker=self.owned_container('worker')
        if worker.attrs.get('State',{}).get('Status')!='running':return
        worker.kill(signal='SIGCONT')
        self._worker_exec(['sh','-c','if [ -f '+HOSTS_BACKUP+' ]; then cp '+HOSTS_BACKUP+' /etc/hosts && rm '+HOSTS_BACKUP+'; fi'],
                          'restore worker /etc/hosts')

    def restore(self,before,*,restart_worker):
        self.validate_resources()
        started=[]
        for service in RESTORE_ORDER:
            container=self.owned_container(service)
            if container.attrs.get('State',{}).get('Status')!='running':
                container.start();started.append(service)
        self._restore_worker_process()
        end=time.monotonic()+20
        while True:
            try:
                if self.redis_command('PING')=='PONG':break
            except Exception:
                if time.monotonic()>end:raise
            if time.monotonic()>end:raise TimeoutError('Redis Unix socket did not recover')
            time.sleep(.2)
        self.redis_command('CONFIG','SET','port','6379')
        for role in ('redis-tier','db-tier'):
            network=self.owned_network(role);worker=self.owned_container('worker')
            if network.name not in worker.attrs.get('NetworkSettings',{}).get('Networks',{}):
                aliases=before['services']['worker']['networks'].get(network.name,{}).get('Aliases') or [worker.name,'worker']
                network.connect(worker,aliases=aliases)
        if restart_worker:
            # The official worker can exit on Redis failures. Restart only this
            # owned worker after restoring Redis/network so it resolves the live IP.
            self.owned_container('worker').restart(timeout=5)
        healthy=self.verify_baseline()
        return {'success':True,'started':started,'healthy':healthy,'state':self.snapshot()}

    def _investigate(self,redis_id,worker_id,redis_ip):
        loaded=load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
        manager=CollectorManager(loaded)
        try:
            # Bind every probe the launcher would bind now, keeping the pre-fault Redis endpoint.
            context = lab_probe_context(self, self.helper_image, redis_host=redis_ip, connection_timeout=.5)
            config = build_investigation_config(
                {'container_id': redis_id}, {'container_id': worker_id},
                redis_host=redis_ip, helper_image=self.helper_image, connection_timeout=.5,
                maximum_duration_seconds=EXPERIMENT_DEADLINE_SECONDS, probe_context=context,
            )
            # Calibration needs every probe's outcome: never stop on confidence or a low-gain test.
            stopping = StoppingConfig(confidence_threshold=1.0, max_tests=len(config.test_ids),
                                      max_energy_joules=100.0, minimum_information_gain_bits=0.0)
            result = run_voting_app_investigation(loaded, manager, config, stopping=stopping)
            return {'model':{k:loaded.metadata['model'][k] for k in ('model_id','version','status')},
                    'investigation':asdict(result)}
        finally:manager.close()

    def run_scenario(self,scenario,*,allow_fault_injection=False):
        if scenario not in SCENARIOS:raise ValueError('Unknown experiment scenario')
        if scenario!='healthy' and allow_fault_injection is not True:
            raise PermissionError('Fault scenarios require explicit --allow-fault-injection')
        self.validate_resources()
        baseline=self.verify_baseline()
        before=self.snapshot()
        redis_network=self.owned_network('redis-tier')
        redis_ip=before['services']['redis']['networks'][redis_network.name]['IPAddress']
        ipaddress.ip_address(redis_ip)
        run_id=uuid.uuid4().hex
        record={'schema_version':1,'run_id':run_id,'scenario':scenario,'project':self.manifest['project'],
                'ground_truth':dict(SCENARIOS[scenario]),'images':self.manifest['images'],
                'source':self.manifest.get('source'),'started_at':datetime.now(timezone.utc).isoformat(),
                'baseline_before':baseline,'state_before':before,
                'diagnostic_endpoint':{'host':redis_ip,'port':6379,
                    'selection':'actual Redis IP discovered before injection on the owned Redis tier; retained during fault'},
                'fault_injection_verified':False,'restoration':None}
        try:
            record['injection']=self.inject(scenario)
            record['fault_injection_verified']=True
            record['state_during_fault']=self.snapshot()
            outcome=self.investigator(self.manifest['services']['redis'],self.manifest['services']['worker'],redis_ip)
            record.update(outcome)
            record['evaluation']=evaluate_investigation(record['investigation'],record['ground_truth'])
        except Exception as error:
            record['experiment_error']=str(error)
        finally:
            try:record['restoration']=self.restore(before,restart_worker=scenario!='healthy')
            except Exception as error:record['restoration']={'success':False,'error':str(error)}
            record['finished_at']=datetime.now(timezone.utc).isoformat()
            record['successful_experiment']=('experiment_error' not in record and record['restoration']['success'])
            self.output_directory.mkdir(parents=True,exist_ok=True)
            path=self.output_directory/(run_id+'-'+scenario+'.json')
            record['artifact_path']=str(path)
            path.write_text(json.dumps(record,indent=2,default=str,allow_nan=False)+'\n')
        return record
