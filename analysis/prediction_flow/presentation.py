"""Static comparison Web/PWA preview: no server, network, DB or formal writer."""
import argparse,html,json,re,secrets,copy
from datetime import timedelta
from pathlib import Path
from analysis.prerace.term_contract import TermError,instant,digest
from analysis.prediction_flow.results import validate_result
from analysis.prerace.model_runtime import ROOT

STATES={'pre_ready':'展示前予測準備完了','post_ready':'展示後予測準備完了','computing':'計算中','waiting_exhibition':'展示待ち','failed':'データ取得失敗','generation_changed':'入力世代更新','model_held':'モデル互換性保留','postdeadline_reference':'締切後参考分析','stale':'古い結果'}
def view(packet,*,state,now,current_generation):
 validate_result(packet)
 if state not in STATES:raise TermError('PREVIEW_STATE')
 if instant(now)<instant(packet['executed_at']):raise TermError('PREVIEW_CLOCK_BEFORE_RESULT')
 if packet['b_generation']!=current_generation:state='generation_changed'
 elif packet['phase']=='postdeadline_reference'or instant(now)>=instant(packet['deadline_at']):state='postdeadline_reference'
 elif instant(now)-instant(packet['as_of'])>timedelta(minutes=15):state='stale'
 if state=='pre_ready'and packet['phase']!='pre_exhibition':raise TermError('PREVIEW_PHASE_MISMATCH')
 if state=='post_ready'and packet['phase']!='post_exhibition':raise TermError('PREVIEW_PHASE_MISMATCH')
 return {'state':state,'label':STATES[state],'packet':packet,'formal_eligible':False,'comparison_only':True,'now':now}
def render(views):
 esc=lambda v:html.escape(str(v),quote=True)
 nonce=secrets.token_hex(16)
 css=(ROOT/'web/assets/css/app.css').read_text()+'\n'+(ROOT/'web/assets/css/pc_prediction_panels.css').read_text()
 if re.search(r'url\(\s*["\x27]?(?:https?:|//)',css,re.I):raise TermError('PREVIEW_EXTERNAL_ASSET')
 css+="""
 .preview-card{background:var(--app-card);border:1px solid var(--app-border);border-radius:12px;padding:16px;margin:16px 0}
 .comparison-warning{background:#fff1c2;color:#604700;border:1px solid #b58d20;padding:12px;font-weight:700;border-radius:6px}
 .preview-card h2{font-size:19px;margin:0 0 8px}dl{font-size:12px;display:grid;grid-template-columns:90px minmax(0,1fr);gap:6px}dt{color:var(--app-muted)}dd{margin:0;overflow-wrap:anywhere}
 .scroll-table{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px}th,td{padding:9px 4px;border-bottom:1px solid var(--app-border);text-align:right;white-space:nowrap}caption{text-align:left;padding:8px 0}select{max-width:100%;padding:10px;background:var(--app-card);color:var(--app-text);border:1px solid var(--app-border)}h1{font-size:22px}footer{font-size:12px;color:var(--app-muted)}
 """
 cards=[]
 for v in views:
  p=v['packet'];result=p['result'];rows=''
  if 'ai_place'in result and v['state']in ('post_ready','postdeadline_reference','stale','model_held'):
   for lane,boat in sorted(result['ai_place']['boats'].items(),key=lambda x:int(x[0])):
    final=result['web_predictions']['value']['final_predictions'][str(lane)]
    rows+='<tr>'+''.join('<td>'+esc(x)+'</td>'for x in [lane,final['first_total_score'],final['second_score'],final['final3'],round(float(boat['ai_second_rate']),2),round(float(boat['ai_third_rate']),2)])+'</tr>'
  table=('<div class="scroll-table"><table><caption>固定入力の比較計算</caption><thead><tr><th>艇</th><th>一次</th><th>二次</th><th>最終</th><th>AI2着%</th><th>AI3着%</th></tr></thead><tbody>'+rows+'</tbody></table></div>')if rows else'<p>この状態では予測値を確定表示しません。</p>'
  metadata=[('取得時点',p['as_of']),('計算時刻',p['executed_at']),('締切',p['deadline_at']),('表示確認時刻',v['now']),('入力世代',p['b_generation']),('展示世代',p['exhibition_generation']),('モデル版',json.dumps(p['model_versions'],ensure_ascii=False)),('期判定契約',p['term_contract']),('保留理由',' / '.join(p['hold_reasons']))]
  cards.append('<article class="preview-card" data-state="'+v['state']+'"><h2>'+esc(v['label'])+'</h2><p>'+esc(p['race_code'])+' · '+esc(p['prediction_kind'])+'</p><p class="comparison-warning">比較専用・正式利用不可</p><dl>'+''.join('<dt>'+title+'</dt><dd>'+esc(value)+'</dd>'for title,value in metadata)+'</dl>'+table+'</article>')
 head="""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="color-scheme" content="light"><meta name="apple-mobile-web-app-capable" content="yes">"""
 head+='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'nonce-'+nonce+'\'; connect-src \'none\'; img-src data:; manifest-src \'self\'; base-uri \'none\'; form-action \'none\'">'
 head+='<link rel="manifest" href="preview.webmanifest"><title>比較専用 予測表示確認</title><style>'+css+'</style></head>'
 return head+'<body><main class="app-shell"><h1 class="app-title">予測表示の隔離確認</h1><p>人工データ／比較専用。実際の予想・公開画面ではありません。</p><label for="state">表示状態 </label><select id="state"><option value="all">すべて</option>'+''.join('<option value="'+k+'">'+esc(v)+'</option>'for k,v in STATES.items())+'</select>'+''.join(cards)+'<footer>PWA表示準備：インストール・Service Worker登録・本番公開は行っていません。</footer></main><script nonce="'+nonce+'">document.querySelector("#state").addEventListener("change",e=>{document.querySelectorAll("[data-state]").forEach(x=>x.hidden=e.target.value!=="all"&&x.dataset.state!==e.target.value)});</script></body></html>'
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--packets',required=True);ap.add_argument('--output',required=True);args=ap.parse_args()
 packets=json.loads(Path(args.packets).read_text());post=next(p for p in packets if p['prediction_kind']=='post_core')
 out=Path(args.output)
 if out.exists():raise TermError('PREVIEW_OUTPUT_MUST_BE_NEW')
 out.mkdir(mode=0o700,parents=False)
 views=[]
 for state in STATES:
  p=post
  if state=='pre_ready':
   p=copy.deepcopy(post);p['phase']='pre_exhibition';p['prediction_kind']='pre_basic';p['exhibition_generation']=None;p['result']={'status':'ARTIFICIAL_UI_STATE_ONLY'}
   p['input_hash']=digest({'b':p['b_generation'],'ex':None,'historical':p['historical_sha256'],'recipe':p['recipe_sha256']})
  now=post['executed_at']
  if state=='stale':now=(instant(post['as_of'])+timedelta(minutes=16)).isoformat()
  if state=='postdeadline_reference':now=post['deadline_at']
  views.append(view(p,state=state,now=now,current_generation='0'*64 if state=='generation_changed'else p['b_generation']))
 for name,value in [('index.html',render(views)),('preview.webmanifest',json.dumps({'name':'隔離比較表示','short_name':'比較専用','start_url':'./index.html','scope':'./','display':'standalone','background_color':'#efe7da','theme_color':'#1683bd','description':'人工データのみ・正式利用不可'},ensure_ascii=False)),('states.json',json.dumps([{'state':v['state'],'formal_eligible':False}for v in views],ensure_ascii=False))]:
  p=out/name;p.write_text(value);p.chmod(0o600)
 print(json.dumps({'output':str(out),'states':len(views),'formal_eligible':False}))
if __name__=='__main__':main()
