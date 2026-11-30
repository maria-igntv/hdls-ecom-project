#!/usr/bin/env python3
"""Mixed load with observations; warmup and measured interval remain separate."""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import stage5_common as c
from stage5_common import api
import load_stage4 as load


def host_snapshot():
    system=platform.system()
    result={'epoch':time.time(),'platform':system,'load_average':list(os.getloadavg())}
    if system=='Linux':
        memory={}
        with open('/proc/meminfo') as source:
            for line in source:
                key,value=line.split(':',1);parts=value.split()
                if key in ('MemTotal','MemFree','MemAvailable','Buffers','Cached','SwapTotal','SwapFree'):
                    memory[key]=int(parts[0])*(1024 if len(parts)>1 and parts[1]=='kB' else 1)
        result['memory_bytes']=memory
        result['memory_bytes']['SwapUsed']=memory.get('SwapTotal',0)-memory.get('SwapFree',0)
        vmstat={}
        with open('/proc/vmstat') as source:
            for line in source:
                key,value=line.split()
                if key in ('pswpin','pswpout','pgmajfault'):vmstat[key]=int(value)
        result['vmstat']=vmstat;result['swap_pages']={'in':vmstat.get('pswpin',0),'out':vmstat.get('pswpout',0)}
        with open('/proc/stat') as source:cpu=source.readline().split()[1:]
        result['cpu_jiffies']={key:int(value) for key,value in zip(('user','nice','system','idle','iowait','irq','softirq','steal'),cpu)}
        pressure={}
        for kind in ('cpu','memory','io'):
            try:
                values={}
                with open('/proc/pressure/'+kind) as source:
                    for line in source:
                        state,fields=line.split(maxsplit=1)
                        values[state]={key:float(value) for key,value in (field.split('=',1) for field in fields.split())}
                pressure[kind]=values
            except OSError:pass
        result['pressure']=pressure
    elif system=='Darwin':
        swap=subprocess.check_output(['sysctl','vm.swapusage'],text=True,timeout=5)
        result['swap_bytes']={key:float(value)*2**20 for key,value in re.findall(r'(total|used|free)\s*=\s*([\d.]+)M',swap)}
        vmstat=subprocess.check_output(['vm_stat'],text=True,timeout=5)
        values={key:int(value) for key,value in re.findall(r'"?(Swapins|Swapouts)"?:\s+(\d+)\.',vmstat)}
        result['swap_pages']={'in':values.get('Swapins',0),'out':values.get('Swapouts',0)}
    return result


def host_interval(current,previous):
    result={}
    if current.get('cpu_jiffies') and previous.get('cpu_jiffies'):
        delta={key:current['cpu_jiffies'].get(key,0)-previous['cpu_jiffies'].get(key,0) for key in current['cpu_jiffies']}
        total=sum(delta.values())
        if total>0:result['cpu_percent']={key:round(value*100/total,3) for key,value in delta.items()}
    if current.get('swap_pages') and previous.get('swap_pages'):
        result['swap_pages_delta']={key:current['swap_pages'].get(key,0)-previous['swap_pages'].get(key,0) for key in ('in','out')}
    return result


def client_snapshot(minute, mode='bounded'):
    if mode=='off':return None
    ids=subprocess.check_output(['docker','ps','-q','--filter','label=com.docker.compose.project='+c.PROJECT,'--filter','label=com.docker.compose.service=k6','--filter','label=com.docker.compose.oneoff=True'],text=True,timeout=5).split()
    if not ids:return None
    if len(ids)!=1:raise RuntimeError('Expected one active k6 container in the selected project')
    result={}
    def metric(name):
        raw=subprocess.check_output(['docker','exec',ids[0],'wget','-qO-','http://127.0.0.1:6565/v1/metrics/'+urllib.parse.quote(name,safe='')],text=True,timeout=5)
        return json.loads(raw)['data']['attributes']['sample']
    for name in ('operation_requests','technical_errors','dropped_iterations','vus','vus_max','minute_latency_'+str(minute),'minute_technical_errors_'+str(minute)):
        result[name]=metric(name)
        if name=='operation_requests':
            result['counter_sample_monotonic']=time.monotonic()
            result['counter_sample_epoch']=time.time()
    if mode=='full':
      try:
        raw=subprocess.check_output(['docker','exec',ids[0],'wget','-qO-','http://127.0.0.1:6565/v1/metrics'],text=True,timeout=5)
        entries=json.loads(raw)['data']
        names=[entry.get('id') or entry.get('attributes',{}).get('name') for entry in entries]
        result['scenario_metrics']={name:metric(name) for name in names if name and name.startswith('dropped_iterations{scenario:')}
      except (subprocess.SubprocessError,OSError,ValueError,KeyError,TypeError,AttributeError) as error:result['scenario_metrics_error']=str(error)[:200]
    try:
        cpu_script='if [ -f /sys/fs/cgroup/cpu.stat ]; then cat /sys/fs/cgroup/cpu.stat; else awk \'{printf "usage_usec %d\\n",$1/1000}\' /sys/fs/cgroup/cpu,cpuacct/cpuacct.usage; awk \'$1=="throttled_time"{printf "throttled_usec %d\\n",$2/1000;next}{print}\' /sys/fs/cgroup/cpu,cpuacct/cpu.stat; fi'
        memory_script='if [ -f /sys/fs/cgroup/memory.current ]; then cat /sys/fs/cgroup/memory.current; else cat /sys/fs/cgroup/memory/memory.usage_in_bytes; fi'
        cpu=subprocess.check_output(['docker','exec',ids[0],'sh','-c',cpu_script],text=True,timeout=5)
        result['generator']={'cpu':{k:int(v) for k,v in (line.split() for line in cpu.splitlines())},'cpu_sample_monotonic':time.monotonic(),'memory_bytes':int(subprocess.check_output(['docker','exec',ids[0],'sh','-c',memory_script],text=True,timeout=5))}
    except (subprocess.SubprocessError,OSError,ValueError) as error:result['generator_error']=str(error)[:200]
    return result


def run(args):
    output=c.OUTPUT/'load'
    output.mkdir(parents=True,exist_ok=True)
    os.environ['LOAD_RESULTS_DIR']=str(output)
    c.wait('full readiness',lambda:all(api.request('/readyz',port=p)[0]==200 for p in (18080,18081,18082,18085)))
    c.wait('all scrapes healthy',lambda:len(c.prom('up'))==17 and not c.prom('up == 0'))
    if api.sql("SELECT count(*) FROM orders WHERE idempotency_key='history-1'")=='0':api.sql((c.ROOT/'infra/stage2/history_fixture.sql').read_text())
    key,size=load.upload_fixture()
    warmup=None
    if args.warmup_seconds:
        api.command('exec','-T','redis','redis-cli','FLUSHDB')
        warmup=load.profile('stage5-warmup',640,args.warmup_seconds,key,size,output,observer=host_snapshot)
    samples=[]
    stop=threading.Event()
    started=time.monotonic();epoch=time.time()
    def collect():
        while not stop.is_set():
            try:
                elapsed=time.monotonic()-started
                row={'elapsed':elapsed,'host_disk_free_bytes':shutil.disk_usage(c.ROOT).free,'alerts':c.prom('ALERTS{alertstate="firing"}'),'targets_down':c.prom('up == 0'),'outbox':c.prom('max(ecom_outbox_pending)'),'visibility':c.prom('sum(ecom_search_visibility_seconds_count)'),'invariants':c.prom('max(ecom_inventory_violations)')}
                try:row['host']=host_snapshot()
                except (subprocess.SubprocessError,OSError,ValueError) as error:row['host_error']=str(error)[:200]
                observation_started=time.monotonic()
                try:row['client']=client_snapshot(max(0,min((args.seconds-1)//60,int(elapsed//60)-1)),args.client_metrics)
                except Exception as error:row['client_error']=str(error)[:200]
                row['client_observation_seconds']=time.monotonic()-observation_started
                previous=next((s for s in reversed(samples) if s.get('client')),None)
                if previous and row.get('client'):
                    count_delta=row['client']['operation_requests']['count']-previous['client']['operation_requests']['count']
                    monotonic_delta=row['client']['counter_sample_monotonic']-previous['client']['counter_sample_monotonic']
                    wall_delta=row['client']['counter_sample_epoch']-previous['client']['counter_sample_epoch']
                    row['client_interval_rps']=count_delta/monotonic_delta
                    row['client_wall_interval_rps']=count_delta/wall_delta if wall_delta>0 else 0
                    row['client_wall_clock_gap_seconds']=max(0,wall_delta-monotonic_delta)
                    if row['client'].get('generator') and previous['client'].get('generator'):
                        current_cpu=row['client']['generator'];previous_cpu=previous['client']['generator']
                        row['generator_interval_cpu_percent']=(current_cpu['cpu']['usage_usec']-previous_cpu['cpu']['usage_usec'])/(current_cpu['cpu_sample_monotonic']-previous_cpu['cpu_sample_monotonic'])/10000
                    row['client_load_shortfall']=elapsed>90 and (row['client_interval_rps']<640*0.98 or row['client_wall_interval_rps']<640*0.98 or row['client_wall_clock_gap_seconds']>5)
                previous_host=next((s['host'] for s in reversed(samples) if s.get('host')),None)
                if previous_host and row.get('host'):row['host_interval']=host_interval(row['host'],previous_host)
                samples.append(row)
                c.save('soak-live.json',samples)
                print(json.dumps({'elapsed':round(elapsed),'client_interval_rps':row.get('client_interval_rps'),'client_wall_interval_rps':row.get('client_wall_interval_rps'),'client_wall_clock_gap_seconds':row.get('client_wall_clock_gap_seconds'),'client_load_shortfall':row.get('client_load_shortfall'),'generator_interval_cpu_percent':row.get('generator_interval_cpu_percent'),'host_interval':row.get('host_interval'),'host_memory_bytes':(row.get('host') or {}).get('memory_bytes'),'host_swap_bytes':(row.get('host') or {}).get('swap_bytes'),'client':row.get('client'),'alerts':[a['metric']['alertname'] for a in row['alerts']]}),flush=True)
            except Exception as e:samples.append({'elapsed':time.monotonic()-started,'error':str(e)[:200]})
            stop.wait(30)
    thread=threading.Thread(target=collect,daemon=True);thread.start()
    try:result=load.profile('stage5-soak-640' if args.seconds>=3600 else 'stage5-smoke-640',640,args.seconds,key,size,output,observer=host_snapshot)
    finally:stop.set();thread.join(timeout=15)
    raw=json.loads((output/(result['run']+'-k6.json')).read_text())
    result['actual_test_seconds']=raw['state']['testRunDurationMs']/1000
    def metric_values(name,default):
        return raw['metrics'].get(name,{}).get('values',default)
    result['minute_windows']={str(i):{'latency_ms':metric_values('minute_latency_'+str(i),{}),'technical_errors':metric_values('minute_technical_errors_'+str(i),{'rate':0,'passes':0,'fails':0}),'operations':metric_values('minute_operations_'+str(i),{'count':0,'rate':0})} for i in range((args.seconds+59)//60)}
    result['empty_minute_windows']=[i for i,window in result['minute_windows'].items() if window['operations'].get('count',0)==0]
    result['invariant_violations']=c.invariants()
    # Evaluate at the end of the arrival window, not after invariant/queue validation.
    def at_end(query):
        return api.ok('/api/v1/query?'+urllib.parse.urlencode({'query':query,'time':epoch+args.seconds}),port=19090)['data']['result']
    report={'project':c.PROJECT,'client_metrics_mode':args.client_metrics,'warmup':warmup,'soak':result,'monitor_samples':samples,'visibility_observations':at_end(f'sum by (success) (increase(ecom_search_visibility_seconds_count[{args.seconds}s]))'),'visibility_histogram':at_end(f'sum by (le) (increase(ecom_search_visibility_seconds_bucket[{args.seconds}s]))'),'all_17_targets_healthy_at_end':len(c.prom('up'))==17 and not c.prom('up == 0')}
    report['client_samples']=sum(bool(s.get('client')) for s in samples)
    report['client_sample_errors']=sum('client_error' in s for s in samples)
    report['max_client_wall_clock_gap_seconds']=max((s.get('client_wall_clock_gap_seconds',0) for s in samples),default=0)
    hosts=[s['host'] for s in samples if s.get('host')];intervals=[s['host_interval'] for s in samples if s.get('host_interval')]
    memory=[h['memory_bytes'] for h in hosts if h.get('memory_bytes')];swap=[h['swap_bytes'] for h in hosts if h.get('swap_bytes')]
    report['host_summary']={'samples':len(hosts),'errors':sum('host_error' in s for s in samples),'platforms':sorted({h['platform'] for h in hosts}),'max_load_1':max((h['load_average'][0] for h in hosts),default=None),'min_memory_available_bytes':min((m['MemAvailable'] for m in memory if 'MemAvailable' in m),default=None),'max_swap_used_bytes':max([m['SwapUsed'] for m in memory]+[s['used'] for s in swap],default=None),'max_cpu_steal_percent':max((i.get('cpu_percent',{}).get('steal',0) for i in intervals),default=None),'max_cpu_iowait_percent':max((i.get('cpu_percent',{}).get('iowait',0) for i in intervals),default=None),'swapin_pages_total':sum(i.get('swap_pages_delta',{}).get('in',0) for i in intervals),'swapout_pages_total':sum(i.get('swap_pages_delta',{}).get('out',0) for i in intervals)}
    path=c.ROOT/'docs'/args.output_name;path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    assert result['k6_exit']==0 and not result['failed_thresholds'] and not result['oom_killed'] and result['invariant_violations']==0 and result['deadlocks']==0 and not result['empty_minute_windows']
    assert args.seconds<=result['actual_test_seconds']<=args.seconds+60,'Invalid wall-clock duration; interrupted runs, host sleep or a stalled generator cannot pass'
    assert report['client_sample_errors']==0 and result['resource_sample_errors']==0,'Client or resource observations failed; inspect the saved report'
    assert report['all_17_targets_healthy_at_end'] and not any(s.get('targets_down') for s in samples)
    assert report['client_samples']>=max(1,args.seconds//60),'Insufficient live client observations; inspect client_error in the saved report'
    assert not any(s.get('client_load_shortfall') for s in samples),'Client load shortfall or wall-clock suspension; inspect the saved report'


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--seconds',type=int,default=3600)
    parser.add_argument('--warmup-seconds',type=int,default=180)
    parser.add_argument('--output-name',default='stage5_load_results.json')
    parser.add_argument('--client-metrics',choices=('bounded','full','off'),default='bounded',help='Full reproduces the historical all-metrics scan; off is diagnostic and cannot pass acceptance')
    args=parser.parse_args()
    assert args.seconds>0 and args.warmup_seconds>=0
    run(args)
