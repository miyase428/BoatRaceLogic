<?php
declare(strict_types=1);
require_once __DIR__.'/../analysis/dashboard/dashboard_settings.php';
/** Pure schema boundary before any untrusted data reaches HTML, CSS or JS. */
function venueDataValidateDataset(mixed $d): ?array {
    try {
        if(!is_array($d)||($d['schema_version']??null)!=='venue-actual-course-stats/v1'||array_key_exists('trial',$d)||
            !isset($d['venues'])||!is_array($d['venues'])||count($d['venues'])!==24)return null;
        foreach(['generated_at','data_latest_date','source','aggregation_conditions'] as $key)if(!array_key_exists($key,$d))return null;
        if(!is_string($d['generated_at'])||strtotime($d['generated_at'])===false||!is_array($d['source'])||!is_array($d['aggregation_conditions']))return null;
        $map=require __DIR__.'/../config/place_map.php';$seen=[];
        foreach($d['venues'] as $v){
            if(!is_array($v)||!is_string($v['venue_code']??null)||!is_string($v['stadium_number']??null)||
                !preg_match('/^(0[1-9]|1[0-9]|2[0-4])$/D',$v['stadium_number'])||($map[(int)$v['stadium_number']]??null)!==$v['venue_code']||isset($seen[$v['venue_code']]))return null;
            $seen[$v['venue_code']]=true;
            $q=$v['quality']??null;
            foreach(['result_races','detail_available_races','complete_entry_course_races','valid_races','cancelled_pattern_races','incomplete_or_inconsistent_races'] as $key)
                if(!is_int($q[$key]??null)||$q[$key]<0)return null;
            if(!is_string($q['quality_note']??null)||$q['valid_races']>$q['result_races']||
                $q['valid_races']+$q['cancelled_pattern_races']+$q['incomplete_or_inconsistent_races']!==$q['result_races'])return null;
            $n=$q['valid_races'];$all=$q['result_races'];
            $rate=$q['valid_race_rate']??null;
            if($all===0?$rate!==null:((!is_float($rate)&&!is_int($rate))||abs($rate-$n/$all)>1e-12))return null;
            foreach(['start_date','end_date'] as $key){
                if(!array_key_exists($key,$v['period']??[]))return null;
                $date=$v['period'][$key];
                if($date!==null&&(!is_string($date)||!preg_match('/^\d{4}-\d{2}-\d{2}$/D',$date)))return null;
            }
            if(!is_array($v['courses']??null)||count($v['courses'])!==6)return null;
            foreach($v['courses'] as $i=>$c){
                if(($c['course']??null)!==$i+1||($c['races']??null)!==$n||($c['reference_value']??null)!==($n<100))return null;
                $previous=0;
                foreach(['first','top2','top3'] as $metric){
                    $m=$c[$metric]??[];
                    if(!is_int($m['count']??null)||$m['count']<$previous||$m['count']>$n)return null;
                    $previous=$m['count'];$p=$m['rate']??null;
                    if($n===0){if($p!==null||($m['ci95']??null)!==null)return null;}
                    else{
                        if((!is_float($p)&&!is_int($p))||!is_finite((float)$p)||abs($p-$m['count']/$n)>1e-12)return null;
                        $ci=$m['ci95']??null;
                        foreach(['lower','upper'] as $side)
                            if(!is_int($ci[$side]??null)&&!is_float($ci[$side]??null))return null;
                        if(!is_finite((float)$ci['lower'])||!is_finite((float)$ci['upper'])||$ci['lower']<0||$ci['upper']>1||$ci['lower']>$ci['upper'])return null;
                    }
                }
            }
        }
        return $d;
    }catch(Throwable $e){return null;}
}
function venueDataReadDataset(?string $configPath): ?array {
    if(!$configPath)return null;
    try{
        $settings=dashboardLoadSettings($configPath,dirname(__DIR__));
        $path=dashboardPaths($settings)['data'].'/venue_dashboard/venue_actual_course_stats_v1.json';
        return venueDataValidateDataset(json_decode(dashboardStableRead($path,true),true,512,JSON_THROW_ON_ERROR));
    }catch(Throwable $e){return null;}
}
