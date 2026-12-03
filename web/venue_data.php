<?php
declare(strict_types=1);

require_once __DIR__.'/venue_data_dataset.php';

function venueDataEscape(string $value): string
{
    return htmlspecialchars($value, ENT_QUOTES, 'UTF-8');
}

/** @return array<string, string> */
function venueDataNames(): array
{
    return [
        'KRY' => '桐生', 'TDA' => '戸田', 'EDG' => '江戸川', 'HWJ' => '平和島',
        'TMG' => '多摩川', 'HMN' => '浜名湖', 'GMG' => '蒲郡', 'TKN' => '常滑',
        'TSU' => '津', 'MKN' => '三国', 'BWK' => 'びわこ', 'SME' => '住之江',
        'AMG' => '尼崎', 'NRT' => '鳴門', 'MRG' => '丸亀', 'KJM' => '児島',
        'MYJ' => '宮島', 'TKY' => '徳山', 'SMS' => '下関', 'WKM' => '若松',
        'ASY' => '芦屋', 'FKO' => '福岡', 'KRT' => '唐津', 'OMR' => '大村',
    ];
}

function venueDataMetricCard(string $label, string $value = '—', string $description = 'データ未接続'): string
{
    return '<article class="metric-card">'
        . '<p>' . venueDataEscape($label) . '</p>'
        . '<strong>' . venueDataEscape($value) . '</strong>'
        . '<small>' . venueDataEscape($description) . '</small>'
        . '</article>';
}

function venueDataPlaceholderBars(array $labels, string $ariaLabel): string
{
    $html = '<div class="chart-shell" role="img" aria-label="' . venueDataEscape($ariaLabel) . '">';
    $html .= '<div class="chart-scale"><span>高</span><span>中</span><span>低</span></div>';
    $html .= '<div class="placeholder-bars">';
    foreach ($labels as $label) {
        $html .= '<div class="placeholder-bar"><i aria-hidden="true"></i><strong>'
            . venueDataEscape($label) . '</strong><small>—</small></div>';
    }
    $html .= '</div><p class="chart-placeholder">データ未接続のため、グラフ値は表示していません。</p></div>';
    return $html;
}

function venueDataStatusCard(string $title, string $text): string
{
    return '<section class="data-status-card"><h2>' . venueDataEscape($title) . '</h2><p>'
        . venueDataEscape($text) . '</p></section>';
}

/** @return array<string, mixed>|null */
function venueDataLoadStats(): ?array {
    $path=getenv('BOATRACE_DASHBOARD_CONFIG');
    return venueDataReadDataset(is_string($path)&&$path!==''?$path:null);
}

function venueDataPercent(?float $value): string
{
    return $value === null ? '—' : number_format($value * 100, 2) . '%';
}

function venueDataInteger(int $value): string
{
    return number_format($value) . 'R';
}

/** @param array<string,mixed> $metric */
function venueDataCiText(array $metric): string
{
    $ci = $metric['ci95'] ?? null;
    if (!is_array($ci) || !isset($ci['lower'], $ci['upper'])) {
        return '95%信頼区間 —';
    }
    return '95%信頼区間 ' . venueDataPercent((float)$ci['lower']) . '〜' . venueDataPercent((float)$ci['upper']);
}

/** @param array<string,mixed> $venue */
function venueDataQualityText(array $venue): string
{
    $quality = $venue['quality'] ?? [];
    return (string)($quality['quality_note'] ?? 'データ未接続');
}

/** @param array<string,mixed> $venue */
function venueDataCourseByNumber(array $venue, int $number): ?array
{
    foreach (($venue['courses'] ?? []) as $course) {
        if (is_array($course) && (int)($course['course'] ?? 0) === $number) {
            return $course;
        }
    }
    return null;
}

/** @param array<string,mixed> $venue */
function venueDataActualBars(array $venue): string
{
    $html = '<div class="chart-shell actual-chart" role="img" aria-label="実進入コース別の1着率グラフ" data-basic-chart>';
    $html .= '<div class="chart-scale"><span>100%</span><span>50%</span><span>0%</span></div><div class="actual-bars">';
    for ($course = 1; $course <= 6; $course++) {
        $data = venueDataCourseByNumber($venue, $course) ?? [];
        $metric = is_array($data['first'] ?? null) ? $data['first'] : [];
        $rate = isset($metric['rate']) ? (float)$metric['rate'] : null;
        $html .= '<div class="actual-bar" data-basic-bar data-course="' . $course . '"'
            . ' data-first="' . venueDataEscape((string)($metric['rate'] ?? '')) . '"'
            . ' data-top2="' . venueDataEscape((string)(($data['top2']['rate'] ?? ''))) . '"'
            . ' data-top3="' . venueDataEscape((string)(($data['top3']['rate'] ?? ''))) . '">'
            . '<i aria-hidden="true" style="--bar-value:' . venueDataEscape((string)(($rate ?? 0) * 100)) . '%"></i>'
            . '<strong>' . $course . 'C</strong><small data-bar-value>' . venueDataEscape(venueDataPercent($rate)) . '</small></div>';
    }
    return $html . '</div><p class="chart-placeholder" data-basic-chart-caption>実進入コース別の1着率（確定結果の有効レースのみ）</p></div>';
}

function venueDataRender(array $request,?array $dataset): string {
ob_start();
$placeMap = require __DIR__ . '/../config/place_map.php';
$venueNames = venueDataNames();
$statsDataset = venueDataValidateDataset($dataset);
$venueStatsByCode = [];
if (is_array($statsDataset['venues'] ?? null)) {
    foreach ($statsDataset['venues'] as $venue) {
        if (is_array($venue) && is_string($venue['venue_code'] ?? null)) {
            $venueStatsByCode[$venue['venue_code']] = $venue;
        }
    }
}
$tabs = [
    'basic' => '基本情報',
    'course' => 'コース分析',
    'wind' => '風・水面',
    'race' => 'レース番号別',
    'popularity' => '人気順位',
    'payout' => '配当分析',
];
$stadiumRaw = $request['stadium'] ?? null;
$selectedNumber = null;
$selectedCode = null;
$selectedName = null;

if ($stadiumRaw !== null) {
    $stadium = is_string($stadiumRaw) ? $stadiumRaw : '';
    if (!preg_match('/^(0[1-9]|1[0-9]|2[0-4])$/', $stadium)) {
        http_response_code(400);
        $error = '場コードは01から24の2桁で指定してください。';
    } else {
        $candidateNumber = (int)$stadium;
        $candidateCode = $placeMap[$candidateNumber] ?? null;
        $candidateName = is_string($candidateCode) ? ($venueNames[$candidateCode] ?? null) : null;
        if ($candidateName === null) {
            http_response_code(400);
            $error = '場コードと開催場名の対応を確認できませんでした。';
        } else {
            $selectedNumber = $candidateNumber;
            $selectedCode = $candidateCode;
            $selectedName = $candidateName;
        }
    }
}

$requestedTab = is_string($request['tab'] ?? null) ? $request['tab'] : 'basic';
$currentTab = isset($tabs[$requestedTab]) ? $requestedTab : 'basic';
$isDetail = $selectedNumber !== null;
$selectedNumberText = $selectedNumber === null ? '' : str_pad((string)$selectedNumber, 2, '0', STR_PAD_LEFT);
$selectedVenueStats = $selectedCode === null ? null : ($venueStatsByCode[$selectedCode] ?? null);
?>
<!doctype html>
<html lang="ja">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
    <meta name="theme-color" content="#f4ecdf">
    <title><?= venueDataEscape($isDetail ? $selectedName . ' 場データ | BoatRace' : '全国24場データ | BoatRace') ?></title>
    <link rel="stylesheet" href="/web/assets/css/venue_data.css?v=20261203-integrated-v1">
    <script src="/web/assets/js/venue_data.js?v=20261203-integrated-v1" defer></script>
</head>
<body>
<main class="venue-data-shell">
    <header class="venue-data-header">
        <div>
            <p class="venue-data-eyebrow">BoatRaceLogic</p>
            <h1><?= $isDetail ? venueDataEscape($selectedName) . ' 場データ' : '全国24場データ' ?></h1>
            <p class="venue-data-lead">実進入コースを基準にした場別データダッシュボードです。</p>
        </div>
        <nav class="venue-data-nav" aria-label="場データの移動">
            <a href="/web/home.php">TOPへ戻る</a>
            <?php if ($isDetail): ?>
                <a href="/web/venue_data.php">24場一覧</a>
            <?php endif; ?>
        </nav>
    </header>

    <?php if (isset($error)): ?>
        <section class="venue-data-alert" role="alert">
            <h2>場データを表示できません</h2>
            <p><?= venueDataEscape($error) ?></p>
            <a href="/web/venue_data.php">全国24場一覧へ戻る</a>
        </section>
    <?php elseif (!$isDetail): ?>
        <section class="venue-data-note" aria-labelledby="venue-data-note-title">
            <h2 id="venue-data-note-title">全国24場の基本画面</h2>
            <p>開催状況にかかわらず24場すべてを表示します。統計値は、検証済みの事前集計データを接続後に表示します。現在はページ閲覧ごとの履歴集計を行いません。</p>
        </section>
        <section class="venue-index-grid" aria-label="全国24場一覧">
            <?php foreach ($placeMap as $number => $code): ?>
                <?php
                    $name = $venueNames[$code] ?? null;
                    if ($name === null) {
                        continue;
                    }
                    $url = '/web/venue_data.php?stadium=' . rawurlencode(str_pad((string)$number, 2, '0', STR_PAD_LEFT));
                ?>
                <article class="venue-index-card">
                    <p class="venue-index-code"><?= str_pad((string)$number, 2, '0', STR_PAD_LEFT) ?> / <?= venueDataEscape($code) ?></p>
                    <h2><?= venueDataEscape($name) ?></h2>
                    <?php $venueStats = $venueStatsByCode[$code] ?? null; ?>
                    <?php if (is_array($venueStats)): ?>
                        <?php $course1 = venueDataCourseByNumber($venueStats, 1); $quality = $venueStats['quality'] ?? []; ?>
                        <p class="venue-index-summary">実進入1C 1着率：<strong><?= venueDataEscape(venueDataPercent(isset($course1['first']['rate']) ? (float)$course1['first']['rate'] : null)) ?></strong><br><span><?= venueDataEscape(venueDataInteger((int)($quality['valid_races'] ?? 0))) ?> / <?= venueDataEscape((string)($venueStats['period']['start_date'] ?? '—')) ?>〜<?= venueDataEscape((string)($venueStats['period']['end_date'] ?? '—')) ?></span></p>
                        <p class="venue-quality-tag<?= (($quality['valid_race_rate'] ?? 0) < 0.7) ? ' is-reference' : '' ?>"><?= venueDataEscape(venueDataQualityText($venueStats)) ?></p>
                    <?php else: ?>
                        <p class="venue-index-summary">コース成績：<strong>データ未接続</strong></p>
                    <?php endif; ?>
                    <a class="venue-index-link" href="<?= venueDataEscape($url) ?>" aria-label="<?= venueDataEscape($name) ?>の場データを開く">ダッシュボードを見る <span aria-hidden="true">→</span></a>
                </article>
            <?php endforeach; ?>
        </section>
    <?php else: ?>
        <section class="venue-detail-intro">
            <div>
                <p class="venue-index-code"><?= venueDataEscape($selectedNumberText) ?> / <?= venueDataEscape($selectedCode) ?></p>
                <h2><?= venueDataEscape($selectedName) ?></h2>
                <p>確定結果を事前集計した実進入コースの統計です。枠番の成績とは混同しません。</p>
            </div>
            <dl class="dataset-meta">
                <?php if (is_array($selectedVenueStats)): ?>
                    <div><dt>集計対象期間</dt><dd><?= venueDataEscape((string)$selectedVenueStats['period']['start_date']) ?>〜<?= venueDataEscape((string)$selectedVenueStats['period']['end_date']) ?></dd></div>
                    <div><dt>有効レース数</dt><dd><?= venueDataEscape(venueDataInteger((int)$selectedVenueStats['quality']['valid_races'])) ?></dd></div>
                <?php else: ?>
                    <div><dt>集計対象期間</dt><dd>データ未接続</dd></div>
                    <div><dt>集計レース数</dt><dd>—</dd></div>
                <?php endif; ?>
            </dl>
        </section>

        <nav class="venue-tabs" aria-label="<?= venueDataEscape($selectedName) ?>の分析項目" data-venue-tabs>
            <?php foreach ($tabs as $tabId => $tabLabel): ?>
                <?php $tabUrl = '/web/venue_data.php?stadium=' . rawurlencode($selectedNumberText) . '&tab=' . rawurlencode($tabId); ?>
                <a class="<?= $currentTab === $tabId ? 'is-current' : '' ?>" href="<?= venueDataEscape($tabUrl) ?>" data-venue-tab data-tab-id="<?= venueDataEscape($tabId) ?>"<?= $currentTab === $tabId ? ' aria-current="page"' : '' ?>><?= venueDataEscape($tabLabel) ?></a>
            <?php endforeach; ?>
        </nav>

        <section class="dashboard-data-notice<?= is_array($selectedVenueStats) ? ' is-connected' : '' ?>" aria-label="データ接続状況">
            <strong><?= is_array($selectedVenueStats) ? '実データ接続済み' : 'データ未接続' ?></strong>
            <span><?= is_array($selectedVenueStats) ? '確定結果の事前集計JSONを表示しています。実進入コースに限った品質条件と注意表示を確認してください。' : 'レイアウト確認用の画面です。数値・グラフは事前集計データ接続後に表示します。' ?></span>
        </section>

        <div class="venue-tab-panels" data-venue-tab-panels>
            <section class="venue-tab-panel<?= $currentTab === 'basic' ? ' is-current' : '' ?>" data-venue-panel="basic"<?= $currentTab === 'basic' ? '' : ' hidden' ?> aria-labelledby="tab-basic-title">
                <div class="panel-heading"><div><p class="section-kicker">基本情報</p><h2 id="tab-basic-title">コース別の基礎成績</h2></div><p>実進入1〜6コースの成績を比較します。</p></div>
                <?php if (is_array($selectedVenueStats)): ?>
                    <?php $course1 = venueDataCourseByNumber($selectedVenueStats, 1); $quality = $selectedVenueStats['quality']; ?>
                    <div class="metric-grid metric-grid-four">
                        <?= venueDataMetricCard('1コース 1着率', venueDataPercent($course1['first']['rate']), venueDataCiText($course1['first'])) ?>
                        <?= venueDataMetricCard('1コース 2連対率', venueDataPercent($course1['top2']['rate']), venueDataCiText($course1['top2'])) ?>
                        <?= venueDataMetricCard('1コース 3連対率', venueDataPercent($course1['top3']['rate']), venueDataCiText($course1['top3'])) ?>
                        <?= venueDataMetricCard('対象レース数', venueDataInteger((int)$quality['valid_races']), venueDataQualityText($selectedVenueStats)) ?>
                    </div>
                    <section class="dashboard-card">
                        <div class="card-heading"><div><h3>コース別比較</h3><p>実進入コースごとの率を比較します。</p></div><div class="metric-toggle" aria-label="表示指標"><button type="button" data-basic-metric="first" aria-pressed="true">1着率</button><button type="button" data-basic-metric="top2">2連対率</button><button type="button" data-basic-metric="top3">3連対率</button></div></div>
                        <?= venueDataActualBars($selectedVenueStats) ?>
                    </section>
                    <section class="dashboard-card"><div class="card-heading"><div><h3>コース別成績表</h3><p>率の分母は同じ品質条件を満たした有効レース数です。</p></div></div>
                        <div class="data-table"><table><thead><tr><th>実進入コース</th><th>1着率</th><th>2連対率</th><th>3連対率</th><th>対象レース数</th></tr></thead><tbody><?php foreach ($selectedVenueStats['courses'] as $course): ?><tr><th><?= (int)$course['course'] ?>コース<?= !empty($course['reference_value']) ? ' <span class="reference-mark">参考</span>' : '' ?></th><td data-label="1着率"><?= venueDataEscape(venueDataPercent($course['first']['rate'])) ?></td><td data-label="2連対率"><?= venueDataEscape(venueDataPercent($course['top2']['rate'])) ?></td><td data-label="3連対率"><?= venueDataEscape(venueDataPercent($course['top3']['rate'])) ?></td><td data-label="対象レース数"><?= venueDataEscape(venueDataInteger((int)$course['races'])) ?></td></tr><?php endforeach; ?></tbody></table></div>
                    </section>
                <?php else: ?>
                    <div class="metric-grid metric-grid-four"><?= venueDataMetricCard('1コース 1着率') ?><?= venueDataMetricCard('1コース 2連対率') ?><?= venueDataMetricCard('1コース 3連対率') ?><?= venueDataMetricCard('対象レース数') ?></div>
                    <section class="dashboard-card"><div class="card-heading"><div><h3>コース別比較</h3><p>実進入コースごとの率を比較します。</p></div></div><?= venueDataPlaceholderBars(['1C', '2C', '3C', '4C', '5C', '6C'], 'コース別成績グラフの表示領域') ?></section>
                <?php endif; ?>
            </section>

            <section class="venue-tab-panel<?= $currentTab === 'course' ? ' is-current' : '' ?>" data-venue-panel="course"<?= $currentTab === 'course' ? '' : ' hidden' ?> aria-labelledby="tab-course-title">
                <div class="panel-heading"><div><p class="section-kicker">コース分析</p><h2 id="tab-course-title">選択コースの成績と決まり手</h2></div><p>決まり手はデータ定義を確認後に接続します。</p></div>
                <?php if (is_array($selectedVenueStats)): ?>
                    <section class="dashboard-card"><div class="card-heading"><div><h3>実進入コース</h3><p>コースを切り替えると成績と95%信頼区間が変わります。</p></div></div><div class="filter-group course-filter" aria-label="実進入コースを選択"><?php for ($course = 1; $course <= 6; $course++): ?><button type="button" data-course-select="<?= $course ?>"<?= $course === 1 ? ' class="is-selected" aria-pressed="true"' : ' aria-pressed="false"' ?>><?= $course ?>コース</button><?php endfor; ?></div></section>
                    <div class="metric-grid metric-grid-four" data-course-metrics>
                        <?= venueDataMetricCard('1コース 1着率', venueDataPercent($course1['first']['rate']), venueDataCiText($course1['first'])) ?>
                        <?= venueDataMetricCard('1コース 2連対率', venueDataPercent($course1['top2']['rate']), venueDataCiText($course1['top2'])) ?>
                        <?= venueDataMetricCard('1コース 3連対率', venueDataPercent($course1['top3']['rate']), venueDataCiText($course1['top3'])) ?>
                        <?= venueDataMetricCard('対象レース数', venueDataInteger((int)$course1['races']), !empty($course1['reference_value']) ? '参考値（100R未満）' : '品質条件を満たす') ?>
                    </div>
                    <section class="data-status-card course-quality-card"><h2 data-course-quality-title>場全体との関係</h2><p data-course-quality>有効レース <?= venueDataEscape(venueDataInteger((int)$quality['valid_races'])) ?> / 結果レース <?= venueDataEscape(venueDataInteger((int)$quality['result_races'])) ?>。実進入・着順が揃う率は<?= venueDataEscape(venueDataPercent($quality['valid_race_rate'])) ?>です。<?= venueDataEscape(venueDataQualityText($selectedVenueStats)) ?></p></section>
                    <section class="dashboard-card"><div class="card-heading"><div><h3>決まり手構成比</h3><p>決まり手の定義・集計条件は未接続です。架空の値は表示しません。</p></div></div><?= venueDataPlaceholderBars(['逃げ', '差し', 'まくり', 'まくり差し', '抜き', '恵まれ'], '決まり手構成比は未接続') ?></section>
                <?php else: ?>
                    <section class="dashboard-card"><div class="card-heading"><div><h3>実進入コース</h3><p>データ接続後にコースを選択できます。</p></div></div><div class="filter-group course-filter" aria-label="実進入コースを選択"><?php for ($course = 1; $course <= 6; $course++): ?><button type="button" disabled<?= $course === 1 ? ' class="is-selected"' : '' ?>><?= $course ?>コース</button><?php endfor; ?></div></section>
                    <div class="metric-grid metric-grid-four"><?= venueDataMetricCard('1コース 1着率') ?><?= venueDataMetricCard('1コース 2連対率') ?><?= venueDataMetricCard('1コース 3連対率') ?><?= venueDataMetricCard('対象レース数') ?></div>
                <?php endif; ?>
            </section>

            <section class="venue-tab-panel<?= $currentTab === 'wind' ? ' is-current' : '' ?>" data-venue-panel="wind"<?= $currentTab === 'wind' ? '' : ' hidden' ?> aria-labelledby="tab-wind-title">
                <div class="panel-heading"><div><p class="section-kicker">風・水面</p><h2 id="tab-wind-title">過去の結果時点の気象条件別成績</h2></div><p>展示時の風や正式予測確率とは別の、結果データ由来の集計です。</p></div>
                <section class="dashboard-card"><div class="filter-layout"><div><h3>風向</h3><div class="filter-group" aria-label="風向フィルター"><?php foreach (['北', '北東', '東', '南東', '南', '南西', '西', '北西', '無風'] as $direction): ?><button type="button" disabled<?= $direction === '北' ? ' class="is-selected"' : '' ?>><?= $direction ?></button><?php endforeach; ?></div></div><div><h3>風速</h3><div class="filter-group" aria-label="風速フィルター"><?php foreach (['0', '1〜3', '4〜6', '7以上'] as $speed): ?><button type="button" disabled<?= $speed === '0' ? ' class="is-selected"' : '' ?>><?= $speed ?> m/s</button><?php endforeach; ?></div></div></div><p class="filter-note">データ未接続のため、条件の切替は無効です。</p></section>
                <section class="dashboard-card"><div class="card-heading"><div><h3>風条件別コース成績</h3><p>通常平均との差・95%信頼区間・直近期間の傾向を確認します。</p></div></div><?= venueDataPlaceholderBars(['1C', '2C', '3C', '4C', '5C', '6C'], '風条件別のコース成績グラフの表示領域') ?></section>
                <section class="dashboard-card"><div class="data-table"><table><thead><tr><th>実進入</th><th>1着率</th><th>通常平均との差</th><th>95%信頼区間</th><th>対象レース数</th><th>直近傾向</th></tr></thead><tbody><?php for ($course = 1; $course <= 6; $course++): ?><tr><th><?= $course ?>コース</th><td data-label="1着率">—</td><td data-label="通常平均との差">—</td><td data-label="95%信頼区間">—</td><td data-label="対象レース数">—</td><td data-label="直近傾向">—</td></tr><?php endfor; ?></tbody></table></div></section>
            </section>

            <section class="venue-tab-panel<?= $currentTab === 'race' ? ' is-current' : '' ?>" data-venue-panel="race"<?= $currentTab === 'race' ? '' : ' hidden' ?> aria-labelledby="tab-race-title">
                <div class="panel-heading"><div><p class="section-kicker">レース番号別</p><h2 id="tab-race-title">1R〜12Rの傾向</h2></div><p>時間帯や番組構成による傾向を比較する領域です。</p></div>
                <section class="dashboard-card"><div class="card-heading"><div><h3>レース番号を選択</h3><p>データ接続後に絞り込めます。</p></div></div><div class="filter-group race-filter" aria-label="レース番号フィルター"><?php for ($raceNo = 1; $raceNo <= 12; $raceNo++): ?><button type="button" disabled<?= $raceNo === 1 ? ' class="is-selected"' : '' ?>><?= $raceNo ?>R</button><?php endfor; ?></div></section>
                <section class="dashboard-card"><div class="card-heading"><div><h3>1コース1着率の比較</h3><p>1R〜12Rの比較グラフです。</p></div></div><?= venueDataPlaceholderBars(array_map(static fn(int $raceNo): string => $raceNo . 'R', range(1, 12)), 'レース番号別1コース1着率グラフの表示領域') ?></section>
                <section class="dashboard-card"><div class="data-table"><table><thead><tr><th>R番号</th><th>1C</th><th>2C</th><th>3C</th><th>4C</th><th>5C</th><th>6C</th><th>対象レース数</th><th>平均3連単配当</th></tr></thead><tbody><?php for ($raceNo = 1; $raceNo <= 12; $raceNo++): ?><tr><th><?= $raceNo ?>R</th><?php for ($course = 1; $course <= 6; $course++): ?><td data-label="<?= $course ?>C">—</td><?php endfor; ?><td data-label="対象レース数">—</td><td data-label="平均3連単配当">—</td></tr><?php endfor; ?></tbody></table></div></section>
            </section>

            <section class="venue-tab-panel<?= $currentTab === 'popularity' ? ' is-current' : '' ?>" data-venue-panel="popularity"<?= $currentTab === 'popularity' ? '' : ' hidden' ?> aria-labelledby="tab-popularity-title">
                <div class="panel-heading"><div><p class="section-kicker">3連単人気順位</p><h2 id="tab-popularity-title">人気順位別の的中分布</h2></div><p>人気順位データは現在の払戻テーブルに未保存です。</p></div>
                <section class="dashboard-card"><div class="filter-layout compact"><div><h3>対象レース</h3><div class="filter-group" aria-label="人気順位の対象レースフィルター"><button type="button" disabled class="is-selected">全レース</button><?php for ($raceNo = 1; $raceNo <= 12; $raceNo++): ?><button type="button" disabled><?= $raceNo ?>R</button><?php endfor; ?></div></div></div><p class="filter-note">独自3連単オッズデータとの結合可否を確認後に有効化します。</p></section>
                <section class="dashboard-card"><div class="card-heading"><div><h3>人気順位別分布</h3><p>的中した3連単の人気順位を区分別に表示します。</p></div></div><?= venueDataPlaceholderBars(['1番人気', '2番人気', '3番人気', '4〜5番', '6〜10番', '11番〜'], '人気順位別的中分布グラフの表示領域') ?></section>
                <section class="dashboard-card"><div class="data-table"><table><thead><tr><th>人気順位</th><th>件数</th><th>割合</th><th>対象レース数</th><th>データ状態</th></tr></thead><tbody><?php foreach (['1番人気', '2番人気', '3番人気', '4〜5番人気', '6〜10番人気', '11番人気以降'] as $rank): ?><tr><th><?= venueDataEscape($rank) ?></th><td data-label="件数">—</td><td data-label="割合">—</td><td data-label="対象レース数">—</td><td data-label="データ状態">未接続</td></tr><?php endforeach; ?></tbody></table></div></section>
            </section>

            <section class="venue-tab-panel<?= $currentTab === 'payout' ? ' is-current' : '' ?>" data-venue-panel="payout"<?= $currentTab === 'payout' ? '' : ' hidden' ?> aria-labelledby="tab-payout-title">
                <div class="panel-heading"><div><p class="section-kicker">配当分析</p><h2 id="tab-payout-title">3連単配当の分布とレース番号別比較</h2></div><p>確定払戻データを用いる予定です。</p></div>
                <div class="metric-grid metric-grid-four"><?= venueDataMetricCard('3連単平均配当') ?><?= venueDataMetricCard('3連単中央値') ?><?= venueDataMetricCard('万舟率') ?><?= venueDataMetricCard('最高配当') ?></div>
                <section class="dashboard-card"><div class="card-heading"><div><h3>3連単配当分布</h3><p>配当額の区分別レース数を表示します。</p></div></div><?= venueDataPlaceholderBars(['〜999円', '1,000〜', '3,000〜', '5,000〜', '10,000〜', '30,000円〜'], '3連単配当分布グラフの表示領域') ?></section>
                <section class="dashboard-card"><div class="data-table"><table><thead><tr><th>R番号</th><th>平均3連単配当</th><th>中央値</th><th>万舟率</th><th>対象レース数</th></tr></thead><tbody><?php for ($raceNo = 1; $raceNo <= 12; $raceNo++): ?><tr><th><?= $raceNo ?>R</th><td data-label="平均3連単配当">—</td><td data-label="中央値">—</td><td data-label="万舟率">—</td><td data-label="対象レース数">—</td></tr><?php endfor; ?></tbody></table></div></section>
            </section>
        </div>
        <?php if (is_array($selectedVenueStats)): ?><script id="venue-stats-data" type="application/json"><?= json_encode($selectedVenueStats, JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT) ?></script><?php endif; ?>
    <?php endif; ?>
</main>
</body>
</html>

<?php
return (string)ob_get_clean();
}
if(realpath($_SERVER['SCRIPT_FILENAME']??'')===__FILE__)echo venueDataRender($_GET,venueDataLoadStats());
