#!/usr/bin/env python3
"""Summarize sampled host and Docker resources from a completed stage-5 load artifact."""
import argparse
import json
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def size(text):
    number,unit=re.fullmatch(r'([\d.]+)\s*(B|KiB|MiB|GiB|TiB|kB|MB|GB|TB)',text.strip()).groups()
    return float(number)*{'B':1,'KiB':2**10,'MiB':2**20,'GiB':2**30,'TiB':2**40,'kB':1000,'MB':1000**2,'GB':1000**3,'TB':1000**4}[unit]


def run(args):
    report=json.loads((ROOT/args.report).read_text())
    load=report['soak'];raw=ROOT/args.raw_dir/(load['run']+'-resources.json')
    data=json.loads(raw.read_text());roles={};totals=[];totals_with_generator=[];automatic_generator_samples=0
    def add(containers):
        business=0;generator=0;generator_samples=0
        for row in containers:
            role=row['Name'].removeprefix(report['project']+'-')
            role='k6' if role.startswith('k6-run-') else re.sub(r'-\d+$','',role)
            used,limit=map(size,row['MemUsage'].split('/'))
            if role=='k6':generator+=used;generator_samples+=1
            else:business+=used
            values=roles.setdefault(role,{'sampled_max_memory_bytes':0,'sampled_max_cpu_percent':0,'memory_limit_bytes':limit,'samples':0})
            values['sampled_max_memory_bytes']=max(values['sampled_max_memory_bytes'],used)
            values['sampled_max_cpu_percent']=max(values['sampled_max_cpu_percent'],float(row['CPUPerc'].strip('%')))
            values['samples']+=1
        return business,business+generator,generator_samples
    for row in data:
        if row.get('containers'):
            business,total,generator_samples=add(row['containers']);totals.append(business)
            if generator_samples:
                automatic_generator_samples+=generator_samples;totals_with_generator.append(total)
    # Legacy operator snapshots can supplement old artifacts whose automatic sampler omitted k6.
    manual=ROOT/'artifacts/stage5/resource-live.json'
    start=next(s['outbox'][0]['value'][0] for s in report['monitor_samples'] if s.get('outbox'))
    manual_count=0
    actual_seconds=load.get('actual_test_seconds',load['duration'])
    if manual.exists():
        for row in json.loads(manual.read_text()):
            if start<=row['epoch']<=start+actual_seconds+15:
                _,total,_=add(row['containers']);manual_count+=1;totals_with_generator.append(total)
    result={'project':report['project'],'run':load['run'],'configured_duration_seconds':load['duration'],'actual_test_seconds':actual_seconds,'wall_clock_suspension_detected':report.get('recovery',{}).get('wall_clock_suspension_detected',False),'business_resource_samples':len(data),'automatic_generator_samples':automatic_generator_samples,'manual_samples_in_arrival_window':manual_count,'sampled_max_stack_memory_bytes_excluding_generator':max(totals) if totals else None,'sampled_max_stack_memory_bytes_including_generator':max(totals_with_generator) if totals_with_generator else None,'containers':roles,'host':report.get('host_summary'),'interpretation':'Sampled Docker working set and CPU; maxima are not necessarily simultaneous; no claim about cloud disk/network or unsampled short peaks. Generator coverage comes from automatic project snapshots and optional legacy operator snapshots.'}
    generators=[s['client']['generator'] for s in report['monitor_samples'] if (s.get('client') or {}).get('generator')]
    result['generator_cgroup_memory_sampled_max_bytes']=max((g['memory_bytes'] for g in generators),default=None)
    result['generator_cgroup_interval_cpu_sampled_max_percent']=max((s['generator_interval_cpu_percent'] for s in report['monitor_samples'] if 'generator_interval_cpu_percent' in s),default=None)
    result['cpu_percent_unit']='100% is one vCPU; the k6 limit of two vCPUs corresponds to 200%. Docker and interval samples use different observation windows.'
    result['interpretation']+=' Generator cgroup memory.current includes cache and is reported separately from Docker working set; separately sampled maxima are not added together.'
    (ROOT/args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--report',default='docs/stage5_load_results.json')
    parser.add_argument('--output',default='docs/stage5_resource_results.json')
    parser.add_argument('--raw-dir',default='artifacts/stage5/load')
    run(parser.parse_args())
