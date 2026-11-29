"""Read only numeric SurfaceFlinger state for the synthetic LAB package from a Winscope snapshot."""
import collections
import hashlib
import struct

# Android 15 doDump(asProto) emits LayersTraceFileProto.entry -> LayersSnapshotProto.layers.
# Field numbers: AOSP external/perfetto/protos/perfetto/trace/android/surfaceflinger_layers.proto.
def varint(data,i):
    val=0
    for shift in range(0,70,7):
        if i>=len(data):raise ValueError('truncated protobuf varint')
        b=data[i];i+=1;val|=(b&127)<<shift
        if b<128:return val,i
    raise ValueError('invalid protobuf varint')
def fields(data):
    out=collections.defaultdict(list);i=0
    while i<len(data):
        tag,i=varint(data,i);field,wire=tag>>3,tag&7
        if not field:raise ValueError('invalid protobuf tag')
        if wire==0:v,i=varint(data,i)
        elif wire in (1,2,5):
            if wire==2:n,i=varint(data,i)
            else:n={1:8,5:4}[wire]
            if i+n>len(data):raise ValueError('truncated protobuf value')
            v=data[i:i+n];i+=n
        else:raise ValueError('unsupported protobuf encoding')
        out[field].append(v)
    return out
def first(row,field,default=None):return row.get(field,[default])[0]
def int32(val):
    if val is None:return None
    val=val&0xffffffff
    return val-2**32 if val>=2**31 else val
def rect(blob,floating):
    if blob is None:return None
    values=fields(blob)
    asfloat=lambda b:round(struct.unpack('<f',b)[0],3)
    return [(asfloat(first(values,i)) if floating else int32(first(values,i))) if i in values else 0 for i in range(1,5)]
def read(blob):
    wrapper=fields(blob);snaps=wrapper.get(2,[])
    if not snaps:raise ValueError('missing native layer snapshot')
    sf=fields(snaps[-1]);tree=fields(first(sf,3,b''))
    all_layers={}
    for b in tree.get(1,[]):
        layer=fields(b);identity=int32(first(layer,1));name=first(layer,2,b'').decode(errors='replace')
        all_layers[identity]=(name,layer)
    keep={i for i,(n,_) in all_layers.items() if 'com.manzilionellm.tvking.lab' in n}
    for i in list(keep):
        while i in all_layers:
            parent=int32(first(all_layers[i][1],25))
            if parent is None or parent in keep or parent not in all_layers:break
            keep.add(parent);i=parent
    safe=[]
    for i in sorted(keep):
        n,v=all_layers[i]
        role=next((k for k in ('FlutterSurfaceView','SurfaceView','BLAST','FlutterImageView','ActivityRecord','InputSink','Snapshot') if k in n),'ancestry_or_window')
        active=fields(first(v,27,b''));region=fields(first(v,7,b''))
        safe.append(dict(id=i,role=role,name_id=hashlib.sha256(n.encode()).hexdigest()[:14],
            parent=int32(first(v,25)),relative_to=int32(first(v,26)),z=int32(first(v,10)),flags=first(v,22),opaque=first(v,16),
            curr_frame=first(v,37),hwc_composition=first(v,35),size=rect(first(v,13),False)[:2] if 13 in v else None,
            active_buffer=[first(active,1),first(active,2)] if active else None,crop=rect(first(v,14),False),hwc_frame=rect(first(v,30),False),
            bounds=rect(first(v,45),True),screen_bounds=rect(first(v,46),True),visible_region_present=7 in v,
            visible_rects=[rect(b,False) for b in region.get(2,[])]))
    return {'composition_state_excluded':first(sf,5),'layers_total':len(all_layers),'relevant_layers':safe}
