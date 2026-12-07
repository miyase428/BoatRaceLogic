"""Original PHP endpoint and Web calculations over frozen local SELECT results."""
import hashlib,json,re,subprocess
from analysis.prerace.model_runtime import ROOT
from analysis.prerace.term_contract import TermError,digest
from analysis.prerace.prediction_inputs import target_entries

PHP=ROOT/'analysis/prediction_flow/frozen_web.php'
DISABLED='exec,shell_exec,system,passthru,proc_open,popen,pcntl_exec,curl_init,fsockopen,pfsockopen,stream_socket_client,socket_create,socket_connect'
def php(payload):
    run=subprocess.run(['/usr/bin/php','-d','allow_url_fopen=0','-d','display_errors=stderr','-d','disable_functions='+DISABLED,str(PHP)],input=json.dumps({'mode':'isolated-comparison',**payload},default=str),capture_output=True,text=True,timeout=20)
    if run.returncode:raise TermError('FROZEN_WEB_PHP_FAILED:'+run.stderr[-800:])
    try:return json.loads(run.stdout)
    except (ValueError,TypeError):raise TermError('FROZEN_WEB_INVALID_JSON')

def endpoint(db,ex,name,params):
    source=ROOT/'public'/name
    q={'endpoint':name,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'params':params,'replay':{}}
    trace=[]
    for _ in range(8):
        out=php(q)
        if not isinstance(out,dict)or 'query_request' not in out:
            if isinstance(out,dict)and 'error'in out:raise TermError('FROZEN_ENDPOINT_INCOMPLETE:'+name)
            return out,trace
        req=out['query_request'];sql=req['sql'];bindings={k.lstrip(':'):v for k,v in req['params'].items()}
        if name=='tenji_api.php'and 'stadium_master'in sql:
            if bindings!={'jyo':ex['race_code'][8:11]}:raise TermError('VENUE_LOOKUP_SCOPE')
            rows=[{'stadium_name':ex['race_code'][8:11]}]
        elif name=='tenji_api.php'and 'exhibition_avg_6m'in sql:
            if bindings!={'stadium_name':ex['race_code'][8:11]}or ex['venue_average']is None:raise TermError('PINNED_VENUE_AVERAGE_MISSING')
            rows=[{'avg_exhibition':ex['venue_average']['value']}]
        else:
            query=re.sub(r'(?<!:):([a-zA-Z_][a-zA-Z_0-9]*)',r'%(\1)s',sql)
            with db.borrow().cursor()as c:
                c.execute(query,bindings);rows=[dict(zip([x[0]for x in c.description],row))for row in c.fetchall()]
        q['replay'][req['key']]=rows
        trace.append({'sql_sha256':hashlib.sha256(sql.encode()).hexdigest(),'params_sha256':digest(bindings),'rows':len(rows)})
    raise TermError('ENDPOINT_QUERY_LIMIT')

def calculate_web(db,b,ex,win,term_mode='legacy-replay'):
    if db.cfg['mode']!='isolated-fixture':raise TermError('FORMAL_WEB_FIXTURE_ONLY')
    rows,_,policy=target_entries(b,ex['race_code'],term_mode)
    if len(ex['rows'])!=6 or {x['entry_course']for x in ex['rows']}!=set(range(1,7)):raise TermError('FORMAL_SIX_COURSES_REQUIRED')
    code=ex['race_code'];course={x['entry_course']:x['lane_number']for x in ex['rows']}
    responses={};traces={}
    for name,params in [
        ('tenji_api.php',{'race_code':code}),
        ('kimarite_api.php',{'race_code':code,'in_course':''.join(str(course[x])for x in range(1,7))}),
        ('tenji_test.php',{'race_code':code,**{'tenji'+str(x):str(course[x])for x in range(1,7)}}),
    ]:
        value,trace=endpoint(db,ex,name,params);responses[name]={'params':params,'value':value};traces[name]=trace
    payload={'race_code':code,'primary_entries':rows,'responses':responses,'ai_winrate':win}
    value=php(payload)
    reference=php(payload)
    if value!=reference:raise TermError('UNCHANGED_PHP_REPLAY_DIFFERENCE')
    final=value['final_predictions']
    if set(map(int,final))!=set(range(1,7)):raise TermError('FINAL_SIX_BOATS_REQUIRED')
    required={'first_total_score','second_score','final3','rate6_dec','rate3_dec'}
    if any(not required<=set(x)for x in final.values()):raise TermError('FINAL_FEATURE_KEYS')
    return {'status':'PASS','value':value,'input_sha256':digest(payload),'query_trace':traces,'same_input_original_php_repeat_equal':True,'term_policy':policy,'formal_eligible':False}
