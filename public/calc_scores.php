<?php
header("Content-Type: application/json; charset=utf-8");

// ------------------------------------------------------------
// 1. race_code を受け取る
// ------------------------------------------------------------
#$race_code = $_GET['race_code'] ?? null;
$race_code = $_GET["race_code"] 
          ?? $_POST["race_code"] 
          ?? "";
if (!$race_code) {
    echo json_encode([
        "status" => "error",
        "message" => "race_code is required"
    ]);
    exit;
}

// ------------------------------------------------------------
// 2. Raspberry Pi の API から事実データを取得
// ------------------------------------------------------------
#$pi_url = "http://192.168.0.205/api/get_input_data.php?race_code=" . urlencode($race_code);
$pi_url = "http://192.168.0.208/api/get_input_data.php?race_code=" . urlencode($race_code);

$pi_response = @file_get_contents($pi_url);

if ($pi_response === false) {
    echo json_encode([
        "status" => "error",
        "message" => "Failed to fetch data from Raspberry Pi API",
        "pi_url" => $pi_url
    ]);
    exit;
}

$input_data = json_decode($pi_response, true);

// ------------------------------------------------------------
// 3. Pi のレスポンス形式チェック
// ------------------------------------------------------------
if (!isset($input_data["entries"]) || !is_array($input_data["entries"])) {
    echo json_encode([
        "status" => "error",
        "message" => "Invalid response format from Raspberry Pi API",
        "raw" => $pi_response
    ]);
    exit;
}

$entries = $input_data["entries"];

// ------------------------------------------------------------
// 4. ロジック計算
// ------------------------------------------------------------
require_once __DIR__ . '/../common/primary_score_calculator.php';
$results = calculatePrimaryScores($entries);

// ------------------------------------------------------------
// 5. Excel に返す JSON
// ------------------------------------------------------------
echo json_encode([
    "status" => "ok",
    "race_code" => $race_code,
    "entries" => $entries,
    "results" => $results
], JSON_PRETTY_PRINT);