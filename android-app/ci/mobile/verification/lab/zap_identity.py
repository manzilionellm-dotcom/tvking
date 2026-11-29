"""Record synthetic two-channel identity without mistaking HLS reloads for opens."""
import os
import re

def hls_index(query):
    value=query.get('entry',[''])[0]
    return int(value) if value.isdecimal() and 0<=int(value)<20000 else None

def variant(program,index,ticket):
    resolution='1920x1080' if os.environ.get('SEVEN_SOURCE_RESOLUTION')=='1080p' else '640x360'
    return (f'#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-STREAM-INF:BANDWIDTH=3800000,RESOLUTION={resolution}\n'
            f'/'+program+'/live.m3u8?entry='+str(index)+'&ticket='+str(ticket)+'\n').encode()

def segments(data,index,ticket):
    return re.sub(rb'(?m)^(\d{9}\.ts)$',lambda m:m[0]+f'?entry={index}&ticket={ticket}'.encode(),data)

def plans(mode,index):
    if index not in (0,1):raise ValueError('two-channel fixture requires index 0 or 1')
    result=[]
    for _ in range(1 if mode=='spaced' else 5):
        move=1 if index==0 else -1
        index+=move
        result.append((move,index))
    return result

def network_observation(events,first,last,end,expected,released=None):
    media=[e for e in events if e['source'] in ('A','B') and not e['independent'] and e.get('method')=='GET' and
           e['status']==200 and isinstance(e.get('lab_entry'),int) and first<=e['t']<=end]
    after=[e for e in media if e['t']>=(last if released is None else released)]
    exact=[e for e in media if e['lab_entry']==expected and e['t']>=last]
    request=min(exact,key=lambda e:e['t'],default=None)
    response=min((e for e in exact if e.get('body_completed',True)),key=lambda e:e['end'],default=None)
    headers=min((e['headers_sent'] for e in exact if 'headers_sent' in e),default=None)
    body=[e for e in after if e.get('resource')=='segment' and e.get('body_completed',True)]
    body.sort(key=lambda e:e['end'])
    tickets={}
    for e in media:
        if e.get('resource')!='segment' or not e.get('session') or not e.get('body_completed',True):continue
        k=(e['lab_entry'],e['session'])
        tickets.setdefault(k,[]).append(e)
    overlap=[]
    keys=sorted(tickets)
    for i,(a,ta) in enumerate(keys):
        sa=tickets[a,ta]
        for b,tb in keys[i+1:]:
            if a!=b:continue
            sb=tickets[b,tb]
            if min(len({e.get('sequence') for e in x}) for x in (sa,sb))<2:continue
            length=min(max(e['end'] for e in sa),max(e['end'] for e in sb))-max(min(e['t'] for e in sa),min(e['t'] for e in sb))
            if length>=.5:overlap.append({'entry':a,'sessions':[ta,tb],'overlap_s':round(length,3)})
    def first_header(resource):
        values=[e['headers_sent'] for e in exact if e.get('resource')==resource and e.get('headers_sent') is not None]
        return round((min(values)-last)*1000) if values else None
    earliest_header=min((e for e in exact if e.get('headers_sent') is not None),key=lambda e:e['headers_sent'],default=None)
    return dict(first_target_master_headers_ms=first_header('master'),first_target_variant_headers_ms=first_header('variant'),
        first_target_segment_headers_ms=first_header('segment'),first_source_response_kind=earliest_header.get('resource') if earliest_header else None,
        post_last_manifest_entries=[e['lab_entry'] for e in after if e.get('resource') in ('master','variant')],
        post_last_segment_entries=[e['lab_entry'] for e in body],latest_segment_entry=body[-1]['lab_entry'] if body else None,
        exact_entry_confirmed_after_last=any(e['lab_entry']==expected for e in after),
        distinct_master_requests=len({e.get('session') for e in media if e.get('resource')=='master'}),
        overlapping_consuming_sessions=overlap,duplicate_ui_open=None,
        host_input_to_first_source_request_ms=round((request['t']-last)*1000) if request else None,
        first_source_response_headers_ms=round((headers-last)*1000) if headers is not None else None,
        first_source_response_complete_ms=round((response['end']-last)*1000) if response else None,
        response_clock='controlled server, receipt of request / headers written / body written')
