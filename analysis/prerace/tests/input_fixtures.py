"""Artificial full-schema inputs and fixture-only signing keys; never production notices."""
from copy import deepcopy
from datetime import datetime,timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
from analysis.prerace.snapshot_contract import SCHEMA,B,KEYS
from analysis.prerace.term_contract import canonical,digest,JST
from analysis.prerace.tests.fixture_support import dataset
from analysis.prerace.notices import verify_latest

PLACES=['AMG','ASY','BWK','EDG','HWJ','KRY','MKN','TMG','TDA','OMR','SMS','SME']


def numeric(table,name,value):
    import re
    typ=next(x['type']for x in SCHEMA['tables'][table]if x['name']==name);m=re.search(r'numeric\(\d+,(\d+)\)',typ);scale=int(m.group(1))if m else 3
    return format(Decimal(str(value)),'.'+str(scale)+'f')


def row(table,**values):
    result={c['name']:None for c in SCHEMA['tables'][table]}
    result.update(values);return result


def racer(root,players,term):
    d=dataset(root,term);rows=[]
    for pid in sorted(players):
        values={'term_info':term,'player_id':pid,'name_kanji':'fixture','name_kana':'fixture','average_start':numeric('racer_results','average_start','.16'if term=='2604'else'.26'),'calc_period_from':'1970-01-01','calc_period_to':'1970-01-01','birth_date':'1970-01-01'}
        for c in range(1,7):
            values['course'+str(c)+'_entry']=100;values['course'+str(c)+'_average_rank']=numeric('racer_results','course'+str(c)+'_average_rank','3.2');values['course'+str(c)+'_average_start']=numeric('racer_results','course'+str(c)+'_average_start','.15')
        rows.append(row('racer_results',**values))
    d['rows']=rows;d['manifest']['schema']=SCHEMA['tables']['racer_results'];d['manifest']['schema_sha256']=digest(d['manifest']['schema']);d['manifest']['rows_sha256']=digest(rows);d['manifest']['row_count']=len(rows)
    d['manifest']['publication']['date']='2026-05-18'if term=='2604'else'2026-11-23';d['manifest']['acquisition']['fetched_at']='2026-05-19T00:00:00+09:00'if term=='2604'else'2026-11-24T00:00:00+09:00'
    d['manifest']['examination']['from']='2025-11-01'if term=='2604'else'2026-05-01';d['manifest']['examination']['to']='2026-04-30'if term=='2604'else'2026-10-31'
    return d


def package(root,*,places=('KRY',),target='2026-12-05',sequence=1,kind='current_inputs',event=None,asof=None):
    asof=asof or datetime.fromisoformat(target+'T08:00:00+09:00');captured=asof-timedelta(seconds=2);tables={t:[]for t in B};races=[];players=[]
    for place in places:
        i=PLACES.index(place);code=target.replace('-','')+place+'01'
        races.append({'race_code':code,'race_date':target,'venue':place,'stadium_name':place,'race_no':1,'status':'scheduled','scheduled_lanes':[1,2,3,4,5,6],'withdrawn_lanes':[],'deadline_at':target+'T18:00:00+09:00','published_at':(captured-timedelta(minutes=10)).isoformat(),'fetched_at':captured.isoformat(),'source_reference':'ARTIFICIAL fixture schedule'})
        for lane in range(1,7):
            pid=str(1000+i*6+lane);players.append(pid)
            tables['race_entry'].append(row('race_entry',race_code=code,race_date=target,stadium_code=place,lane_number=lane,player_id=pid,player_name='fixture-'+pid,motor_number=lane,boat_number=lane))
            tables['player_stats'].append(row('player_stats',race_code=code,race_date=target,stadium_code=place,player_id=pid,**{k:numeric('player_stats',k,v)for k,v in [('national_win_rate','6.5'),('national_exacta_rate','45'),('local_win_rate','6.2'),('local_exacta_rate','42')]}))
            tables['engine_specs'].append(row('engine_specs',race_code=code,race_date=target,stadium_code=place,motor_number=lane,boat_number=lane,motor_exacta_rate=numeric('engine_specs','motor_exacta_rate','40'),boat_exacta_rate=numeric('engine_specs','boat_exacta_rate','44')))
    for t in B:tables[t].sort(key=lambda x:tuple(x[k]for k in KEYS[t]))
    return {'format':'boatrace-prerace-input/v1','kind':kind,'event_id':event or format(sequence,'032x'),'scope':{'from':target,'to':target},'captured_at':captured.isoformat(),'as_of':asof.isoformat(),'source_snapshot_id':'ARTIFICIAL-'+str(sequence),'tables':tables,'races':sorted(races,key=lambda x:x['race_code']),'term_datasets':[racer(root,players,t)for t in ('2604','2610')]if kind=='current_inputs'else[]}


class Signer:
    def __init__(self,root):
        self.root=Path(root);self.key=self.root/'fixture-signing-key'
        subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(self.key)],check=True,capture_output=True)
        self.allowed=self.root/'allowed-signers';self.allowed.write_text('fixture-producer '+Path(str(self.key)+'.pub').read_text());self.allowed.chmod(0o600)
        self.trust={'producer':'ARTIFICIAL-producer','epoch':'fixture-epoch','identity':'fixture-producer','allowed_signers':str(self.allowed),'allowed_signers_sha256':hashlib.sha256(self.allowed.read_bytes()).hexdigest(),'fixture':True,'max_age_seconds':600}
    def sign(self,obj,name,namespace='boatrace-acquisition-state',raw=None):
        p=self.root/(name+'.json');p.write_bytes(canonical(obj)if raw is None else raw);sig=Path(str(p)+'.sig');sig.unlink(missing_ok=True)
        subprocess.run(['ssh-keygen','-Y','sign','-f',str(self.key),'-n',namespace,str(p)],check=True,capture_output=True)
        return sig
    def notice(self,p,sequence=1,state='prediction_inputs_ready',now=None):
        now=now or datetime.fromisoformat(p['as_of']);event={'format':'boatrace-acquisition-state/v2','producer':self.trust['producer'],'epoch':self.trust['epoch'],'sequence':sequence,'event_id':p['event_id'],'state':state,'scope':p['scope'],'source_snapshot_id':p['source_snapshot_id'],'package_sha256':digest(p),'finished_at':(now-timedelta(seconds=1)).isoformat(),'fixture':True}
        index={**{k:v for k,v in event.items()if k not in ('format','finished_at')},'format':'boatrace-latest-acquisition/v2','issued_at':now.isoformat(),'expires_at':(now+timedelta(seconds=300)).isoformat(),'event_sha256':hashlib.sha256(canonical(event)).hexdigest()}
        es=self.sign(event,'event-'+str(sequence));ix=self.sign(index,'index-'+str(sequence))
        n=verify_latest(index,event,index_signature=ix,event_signature=es,trust=self.trust,now=now)
        return n,index,event,ix,es
