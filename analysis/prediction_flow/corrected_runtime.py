"""Frozen exhibition -> original EX/SUM/slit/RAW_TEMP chain, fixture comparison only."""
import importlib,io,json,sys
from datetime import timedelta
from contextlib import redirect_stdout
from analysis.prerace.term_contract import TermError

def calculate_corrected(db,ex):
    if db.cfg['mode']!='isolated-fixture':raise TermError('CORRECTED_FIXTURE_ONLY')
    # Importing the selected existing wrapper installs its original formula functions.
    variant='corrected_winrate_live_exact_no_straight_fact'if ex['race_code'][8:11]in ('AMG','TKY','SME')else'corrected_winrate_live_exact_fact'
    importlib.import_module(variant)
    import corrected_winrate_live as live
    from corrected_winrate_live_calibrated import apply_raw_temp
    import predict_pattern
    from live_win_buff import stringify_keys
    from analysis.prerace.model_runtime import ROOT
    from base_winrate_slit_compare import SLIT_BUFF_DAYS,build_slit_records,inclusive_window_start,learn_buff
    if ex['venue_average']is None:raise TermError('PINNED_VENUE_AVERAGE_MISSING')
    live.venue_exhibition_average=lambda *_:float(ex['venue_average']['value'])
    def fixed_slit(code,target):
        before_path=list(sys.path)
        try:
            sys.path.insert(0,str(ROOT/'theories/course_correction'));prediction=predict_pattern.predict_pattern(code)
        finally:sys.path[:]=before_path
        end=target-timedelta(days=1);start=inclusive_window_start(end,SLIT_BUFF_DAYS)
        records,skip,_=build_slit_records(start,target)
        buff,rows,freq=learn_buff(records,start,end)
        payload={'target_date':target.isoformat(),'training_start':start.isoformat(),'training_end':end.isoformat(),'training_races':len(rows),'k':40,'cap':0.08,'buff':stringify_keys(buff),'pid_counts':{str(k):int(v)for k,v in freq.items()},'skip':{str(k):int(v)for k,v in skip.items()}}
        selected=payload['buff'].get(str(prediction.get('pattern_id')))
        if not selected:raise TermError('SLIT_BUFF_MISSING')
        return prediction,payload,selected
    live.slit_prediction_and_buff=fixed_slit
    previous=sys.argv;sys.argv=['frozen-corrected',ex['race_code']];output=io.StringIO()
    try:
        with redirect_stdout(output):status=live.main()
    finally:sys.argv=previous
    data=json.loads(output.getvalue())
    if status or data.get('status')!='ok':raise TermError('CORRECTED_CHAIN_HELD:'+str(data.get('error',''))[:200])
    result=apply_raw_temp(data)
    total=sum(float(x['corrected_rate'])for x in result['boats'].values())
    if abs(total-100)>1e-6:raise TermError('CORRECTED_PROBABILITY_TOTAL')
    return {'status':'PASS','value':result,'variant':variant,'shared_cache_used':False,'formal_eligible':False}
