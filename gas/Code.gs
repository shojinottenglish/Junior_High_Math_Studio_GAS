// =========================================================================
// 🔐 パスコード管理設定（ここだけでON/OFFや初期パスコードを変更できます）
//   ※ 複数発行・クラス別パスコード・有効期限・利用停止は、自動作成される
//     スプレッドシートの「パスコード管理」シートからいつでも編集できます！
//     （シートを書き換えるだけで再デプロイ不要・即座に反映されます）
// =========================================================================
var REQUIRE_PASSCODE = true;       // true: パスコード必須 / false: パスコードなしで誰でも利用可
var DEFAULT_PASSCODE = 'math2026'; // 初期パスコード（自由に変更OK）

/**
 * 中学数学マスタースタジオ — Google Apps Script (GAS) サーバーコード
 * =====================================================================
 * - doGet(e) でモジュール分割HTMLを組み立てて配信（Chromebook / スマホ対応）
 * - バインド先スプレッドシート、または自動作成したスプレッドシートに
 *   4つの管理シートを自動生成＆見やすく書式設定
 * - LockService.getScriptLock() による同時書き込み排他制御でクラス一斉利用も安心
 */

var SHEET_PROGRESS = '生徒進捗一覧';
var SHEET_ACTIVITY = '学習ログ';
var SHEET_EXAMS    = '診断・入試結果';
var SHEET_JSON     = '生徒データJSON';

var PROP_SS_ID     = 'SPREADSHEET_ID';
var DEFAULT_SS_TITLE = '中学数学マスタースタジオ_クラス学習記録';

/**
 * Webアプリのエントリポイント
 */
function doGet(e) {
  var forceRefresh = Boolean(e && e.parameter && e.parameter.refresh === '1');
  var htmlStr = '';
  try {
    htmlStr = HtmlService.createTemplateFromFile('Index').evaluate().getContent();
  } catch (_noLocalIndex) {
    htmlStr = fetchBundledAppHtml_(forceRefresh);
  }
  return HtmlService.createHtmlOutput(htmlStr)
    .setTitle('中学数学マスタースタジオ — 中1〜中3 やさしい学習ノート')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1.0')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}

var DIST_APP_HTML_URL = 'https://raw.githubusercontent.com/shojinottenglish/Junior_High_Math_Studio_GAS/main/dist/app.html';

/**
 * Code.gs だけの1ファイル貼り付け時に GitHub の結合済み dist/app.html を取得＆分割キャッシュする
 */
function fetchBundledAppHtml_(forceRefresh) {
  var cacheKeyPrefix = 'JMS_STUDIO_HTML_V2_';
  var cache = CacheService.getScriptCache();
  if (!forceRefresh) {
    try {
      var metaRaw = cache.get(cacheKeyPrefix + 'META');
      if (metaRaw) {
        var meta = JSON.parse(metaRaw);
        var keys = [];
        for (var i = 0; i < meta.count; i++) keys.push(cacheKeyPrefix + i);
        var parts = cache.getAll(keys);
        var joined = '';
        var ok = true;
        for (var j = 0; j < meta.count; j++) {
          if (typeof parts[cacheKeyPrefix + j] !== 'string') { ok = false; break; }
          joined += parts[cacheKeyPrefix + j];
        }
        if (ok && joined.length > 1000) return joined;
      }
    } catch (_cacheReadErr) {}
  }

  var resp = UrlFetchApp.fetch(DIST_APP_HTML_URL, { muteHttpExceptions: true });
  if (resp.getResponseCode() !== 200) {
    throw new Error('アプリHTMLの取得に失敗しました (HTTP ' + resp.getResponseCode() + ')');
  }
  var html = resp.getContentText('UTF-8');

  try {
    var chunkSize = 24000;
    var count = Math.ceil(html.length / chunkSize);
    var toPut = {};
    toPut[cacheKeyPrefix + 'META'] = JSON.stringify({ count: count });
    for (var k = 0; k < count; k++) {
      toPut[cacheKeyPrefix + k] = html.slice(k * chunkSize, (k + 1) * chunkSize);
    }
    cache.putAll(toPut, 21600);
  } catch (_cacheWriteErr) {}

  return html;
}


/**
 * HTMLパーシャル読み込みヘルパー（<?!= include('Filename') ?> 用）
 */
function include(filename) {
  return HtmlService.createHtmlOutputFromFile(filename).getContent();
}

/**
 * コンテナバインドされたスプレッドシートを開いたときに管理メニューを追加
 */
function onOpen() {
  try {
    var ui = SpreadsheetApp.getUi();
    ui.createMenu('📘 中学数学マスタースタジオ')
      .addItem('管理シートを初期化・確認する', 'initializeStudioSheets')
      .addToUi();
  } catch (err) {
    // スタンドアロン実行時は無視
  }
}

/**
 * 先生が手動実行してシート初期化を確認するための公開関数
 */
function initializeStudioSheets() {
  var ss = getOrCreateSpreadsheet_();
  return {
    ok: true,
    id: ss.getId(),
    name: ss.getName(),
    url: ss.getUrl()
  };
}

/**
 * 日本時間 (Asia/Tokyo) の整形済み日時文字列を返す
 */
function formatJstNow_() {
  return Utilities.formatDate(new Date(), 'Asia/Tokyo', 'yyyy-MM-dd HH:mm:ss');
}

/**
 * バインド先スプレッドシート -> ScriptProperties の SPREADSHEET_ID -> 自動作成
 * の順でスプレッドシートを取得し、必要な4シートとヘッダー書式を保証する
 */
function getOrCreateSpreadsheet_() {
  var ss = null;

  // 1. コンテナバインドされたスプレッドシートがあれば最優先で使用
  try {
    ss = SpreadsheetApp.getActiveSpreadsheet();
  } catch (err) {
    ss = null;
  }

  // 2. ScriptProperties に保存された SPREADSHEET_ID を参照
  var props = PropertiesService.getScriptProperties();
  if (!ss) {
    var savedId = props.getProperty(PROP_SS_ID);
    if (savedId) {
      try {
        ss = SpreadsheetApp.openById(savedId);
      } catch (err) {
        ss = null;
      }
    }
  }

  // 3. 見つからなければ自動作成して ScriptProperties に保存
  if (!ss) {
    ss = SpreadsheetApp.create(DEFAULT_SS_TITLE);
    props.setProperty(PROP_SS_ID, ss.getId());
  } else if (!props.getProperty(PROP_SS_ID)) {
    try {
      props.setProperty(PROP_SS_ID, ss.getId());
    } catch (err) {
      // 権限不足時は無視
    }
  }

  ensureStudioSheets_(ss);
  ensurePasscodeSheet_(ss);
  return ss;
}

/**
 * 4つの管理シートを自動作成＆見栄え良くヘッダー書式設定
 */
function ensureStudioSheets_(ss) {
  var defs = [
    {
      name: SHEET_PROGRESS,
      headers: [
        '生徒ID',
        'クラス',
        '出席番号・おなまえ',
        'Lv',
        '累計解答数',
        '正答率(%)',
        'マスター単元数',
        '連続日数',
        '証明達成数',
        '最終更新日時'
      ],
      widths: [160, 100, 170, 65, 95, 95, 115, 85, 95, 165],
      headerColor: '#0f766e'
    },
    {
      name: SHEET_ACTIVITY,
      headers: [
        '日時',
        '生徒ID',
        'おなまえ',
        '種別',
        '対象',
        '正誤・スコア'
      ],
      widths: [165, 150, 150, 90, 260, 160],
      headerColor: '#0f766e'
    },
    {
      name: SHEET_EXAMS,
      headers: [
        '日時',
        '生徒ID',
        'おなまえ',
        'テスト名',
        '得点',
        '目安偏差値',
        'おすすめ単元'
      ],
      widths: [165, 150, 150, 230, 110, 95, 280],
      headerColor: '#b45309'
    },
    {
      name: SHEET_JSON,
      headers: [
        '生徒ID',
        'クラス',
        'おなまえ',
        '最終更新日時',
        '進捗JSON（システム自動管理）'
      ],
      widths: [160, 100, 150, 165, 420],
      headerColor: '#334155'
    }
  ];

  var createdAny = false;
  for (var i = 0; i < defs.length; i++) {
    var def = defs[i];
    var sheet = ss.getSheetByName(def.name);
    if (!sheet) {
      sheet = ss.insertSheet(def.name);
      createdAny = true;
    }
    if (sheet.getLastRow() === 0) {
      var headerRange = sheet.getRange(1, 1, 1, def.headers.length);
      headerRange.setValues([def.headers]);
      headerRange
        .setBackground(def.headerColor)
        .setFontColor('#ffffff')
        .setFontWeight('bold')
        .setHorizontalAlignment('center')
        .setVerticalAlignment('middle');
      sheet.setRowHeight(1, 30);
      sheet.setFrozenRows(1);

      for (var c = 0; c < def.widths.length; c++) {
        try {
          sheet.setColumnWidth(c + 1, def.widths[c]);
        } catch (err) {
          // ignore
        }
      }
    }
  }

  // 自動作成直後に残っている空のデフォルトシート（「シート1」/「Sheet1」）を整理
  if (createdAny) {
    var defaultNames = ['シート1', 'Sheet1'];
    for (var d = 0; d < defaultNames.length; d++) {
      var oldSheet = ss.getSheetByName(defaultNames[d]);
      if (oldSheet && ss.getSheets().length > defs.length && oldSheet.getLastRow() === 0) {
        try {
          ss.deleteSheet(oldSheet);
        } catch (err) {
          // ignore
        }
      }
    }
  }
}

/**
 * 指定シートの1列目（生徒ID）から一致する行番号（1-indexed）を探す。なければ -1
 */
function findRowByKey_(sheet, key) {
  var lastRow = sheet.getLastRow();
  if (lastRow < 2) return -1;
  var vals = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
  var target = String(key);
  for (var i = 0; i < vals.length; i++) {
    if (String(vals[i][0]) === target) {
      return i + 2;
    }
  }
  return -1;
}

/**
 * スプレッドシート連携情報を返す（クライアント表示用）
 */
function gasGetSpreadsheetInfo() {
  try {
    var ss = getOrCreateSpreadsheet_();
    var sheetNames = ss.getSheets().map(function (s) { return s.getName(); });
    return {
      ok: true,
      id: ss.getId(),
      name: ss.getName(),
      url: ss.getUrl(),
      sheets: sheetNames
    };
  } catch (err) {
    return {
      ok: false,
      error: String(err && err.message ? err.message : err)
    };
  }
}

/**
 * 生徒IDに紐づく完全進捗JSONを「生徒データJSON」シートから読み込む
 */
function gasLoadStudentProgress(studentKey) {
  var key = String(studentKey || '').trim();
  if (!key) {
    return { ok: false, found: false, error: 'studentKey is required' };
  }
  try {
    var ss = getOrCreateSpreadsheet_();
    var jsonSheet = ss.getSheetByName(SHEET_JSON);
    var rowIdx = findRowByKey_(jsonSheet, key);
    if (rowIdx === -1) {
      return {
        ok: true,
        found: false,
        progressJson: null,
        updatedAt: null,
        spreadsheetName: ss.getName()
      };
    }
    var rowVals = jsonSheet.getRange(rowIdx, 1, 1, 5).getValues()[0];
    return {
      ok: true,
      found: true,
      studentKey: String(rowVals[0] || key),
      studentClass: String(rowVals[1] || ''),
      studentName: String(rowVals[2] || ''),
      updatedAt: String(rowVals[3] || ''),
      progressJson: String(rowVals[4] || ''),
      spreadsheetName: ss.getName()
    };
  } catch (err) {
    return {
      ok: false,
      found: false,
      error: String(err && err.message ? err.message : err)
    };
  }
}

/**
 * 生徒進捗サマリー（生徒進捗一覧）と完全進捗JSON（生徒データJSON）を排他制御付きで保存
 * @param {string} studentKey
 * @param {Array|Object} summaryRow
 * @param {string} fullProgressJson
 */
function gasSaveStudentProgress(studentKey, summaryRow, fullProgressJson) {
  var key = String(studentKey || '').trim();
  if (!key) {
    return { ok: false, error: 'studentKey is required' };
  }

  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(10000);
  } catch (err) {
    return { ok: false, error: '混み合っています。少し待ってから自動再同期します。' };
  }

  try {
    var ss = getOrCreateSpreadsheet_();
    var nowStr = formatJstNow_();

    // summaryRow は配列でもオブジェクトでも受け取れるよう正規化
    var rowArr;
    if (Array.isArray(summaryRow)) {
      rowArr = [
        key,
        summaryRow[1] !== undefined ? String(summaryRow[1]) : '',
        summaryRow[2] !== undefined ? String(summaryRow[2]) : '',
        Number(summaryRow[3] || 1),
        Number(summaryRow[4] || 0),
        Number(summaryRow[5] || 0),
        Number(summaryRow[6] || 0),
        Number(summaryRow[7] || 0),
        Number(summaryRow[8] || 0),
        summaryRow[9] ? String(summaryRow[9]) : nowStr
      ];
    } else {
      var s = summaryRow || {};
      rowArr = [
        key,
        String(s.student_class || s.studentClass || ''),
        String(s.display_name || s.studentName || ''),
        Number(s.level || 1),
        Number(s.answered || 0),
        Number(s.accuracy || 0),
        Number(s.mastered_units || s.masteredUnits || 0),
        Number(s.streak || 0),
        Number(s.completed_proofs || s.completedProofs || 0),
        nowStr
      ];
    }

    // 1. 「生徒進捗一覧」を upsert
    var progSheet = ss.getSheetByName(SHEET_PROGRESS);
    var pRow = findRowByKey_(progSheet, key);
    if (pRow === -1) {
      progSheet.appendRow(rowArr);
    } else {
      progSheet.getRange(pRow, 1, 1, rowArr.length).setValues([rowArr]);
    }

    // 2. 「生徒データJSON」を upsert（セル上限50,000文字に安全対応）
    var jsonStr = typeof fullProgressJson === 'string'
      ? fullProgressJson
      : JSON.stringify(fullProgressJson || {});
    if (jsonStr.length > 48000) {
      try {
        var parsed = JSON.parse(jsonStr);
        if (Array.isArray(parsed.mistakes) && parsed.mistakes.length > 60) {
          parsed.mistakes = parsed.mistakes.slice(0, 60);
        }
        if (Array.isArray(parsed.exam_history) && parsed.exam_history.length > 15) {
          parsed.exam_history = parsed.exam_history.slice(-15);
        }
        jsonStr = JSON.stringify(parsed);
      } catch (e) {
        // fallback as-is
      }
    }

    var jsonSheet = ss.getSheetByName(SHEET_JSON);
    var jRow = findRowByKey_(jsonSheet, key);
    var jsonRowArr = [key, rowArr[1], rowArr[2], nowStr, jsonStr];
    if (jRow === -1) {
      jsonSheet.appendRow(jsonRowArr);
    } else {
      jsonSheet.getRange(jRow, 1, 1, jsonRowArr.length).setValues([jsonRowArr]);
    }

    return {
      ok: true,
      savedAt: nowStr,
      spreadsheetName: ss.getName()
    };
  } catch (err) {
    return {
      ok: false,
      error: String(err && err.message ? err.message : err)
    };
  } finally {
    try {
      lock.releaseLock();
    } catch (e) {
      // ignore
    }
  }
}

/**
 * 学習ログを「学習ログ」シートへ追記
 * 列: [日時, 生徒ID, おなまえ, 種別(単元/ドリル/証明/入試/診断), 対象, 正誤・スコア]
 */
function gasLogActivity(logRow) {
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(10000);
  } catch (err) {
    return { ok: false, error: 'lock timeout' };
  }

  try {
    var ss = getOrCreateSpreadsheet_();
    var sheet = ss.getSheetByName(SHEET_ACTIVITY);
    var nowStr = formatJstNow_();
    var arr;
    if (Array.isArray(logRow)) {
      arr = [
        logRow[0] ? String(logRow[0]) : nowStr,
        String(logRow[1] || ''),
        String(logRow[2] || ''),
        String(logRow[3] || ''),
        String(logRow[4] || ''),
        String(logRow[5] || '')
      ];
    } else {
      var r = logRow || {};
      arr = [
        r.timestamp ? String(r.timestamp) : nowStr,
        String(r.student_id || r.studentKey || ''),
        String(r.student_name || r.studentName || ''),
        String(r.category || r.type || ''),
        String(r.target || ''),
        String(r.result || r.score || '')
      ];
    }
    sheet.appendRow(arr);
    return { ok: true, loggedAt: nowStr };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  } finally {
    try {
      lock.releaseLock();
    } catch (e) {
      // ignore
    }
  }
}

/**
 * 診断テスト・高校入試実戦の結果を「診断・入試結果」シートへ追記
 * 列: [日時, 生徒ID, おなまえ, テスト名, 得点, 目安偏差値, おすすめ単元]
 */
function gasLogExamOrDiag(row) {
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(10000);
  } catch (err) {
    return { ok: false, error: 'lock timeout' };
  }

  try {
    var ss = getOrCreateSpreadsheet_();
    var sheet = ss.getSheetByName(SHEET_EXAMS);
    var nowStr = formatJstNow_();
    var arr;
    if (Array.isArray(row)) {
      arr = [
        row[0] ? String(row[0]) : nowStr,
        String(row[1] || ''),
        String(row[2] || ''),
        String(row[3] || ''),
        String(row[4] || ''),
        row[5] !== undefined && row[5] !== null ? String(row[5]) : '-',
        String(row[6] || '')
      ];
    } else {
      var r = row || {};
      arr = [
        r.timestamp ? String(r.timestamp) : nowStr,
        String(r.student_id || r.studentKey || ''),
        String(r.student_name || r.studentName || ''),
        String(r.test_name || r.testName || ''),
        String(r.score || ''),
        r.deviation !== undefined && r.deviation !== null ? String(r.deviation) : '-',
        String(r.recommended || '')
      ];
    }
    sheet.appendRow(arr);
    return { ok: true, loggedAt: nowStr };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  } finally {
    try {
      lock.releaseLock();
    } catch (e) {
      // ignore
    }
  }
}

/**
 * 先生用：スプレッドシートの4管理シートを今すぐ作成・初期化して確認する
 * （Apps Script 上部のプルダウンから setupSpreadsheet を選んで ▶ 実行できます）
 */
function setupSpreadsheet() {
  var ss = getOrCreateSpreadsheet_();
  Logger.log('✅ 初期化完了: ' + ss.getName() + ' / URL: ' + ss.getUrl());
  return { ok: true, name: ss.getName(), url: ss.getUrl(), id: ss.getId() };
}

/**
 * 任意：特定のスプレッドシートIDを手動で紐付けたい場合に使用
 */
function setSpreadsheet(spreadsheetId) {
  if (!spreadsheetId) {
    return setupSpreadsheet();
  }
  var ss = SpreadsheetApp.openById(String(spreadsheetId).trim());
  PropertiesService.getScriptProperties().setProperty(PROP_SS_ID, ss.getId());
  ensureStudioSheets_(ss);
  Logger.log('✅ スプレッドシートを紐付けました: ' + ss.getName() + ' / URL: ' + ss.getUrl());
  return { ok: true, name: ss.getName(), url: ss.getUrl(), id: ss.getId() };
}

// =========================================================================
// 🔐 パスコード管理シート自動作成＆サーバー側検証エンジン
// =========================================================================

var SHEET_PASSCODE_MGMT = 'パスコード管理';

function ensurePasscodeSheet_(ss) {
  if (!ss) return null;
  var sheet = ss.getSheetByName(SHEET_PASSCODE_MGMT);
  if (!sheet) {
    sheet = ss.insertSheet(SHEET_PASSCODE_MGMT);
    var headers = ['パスコード', 'クラス・グループ', '状態（有効/停止）', '有効期限（YYYY-MM-DD）', 'メモ', '最終利用日時', '利用回数'];
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
    sheet.getRange(1, 1, 1, headers.length)
      .setBackground('#0f766e')
      .setFontColor('#ffffff')
      .setFontWeight('bold')
      .setHorizontalAlignment('center');
    sheet.setFrozenRows(1);
    sheet.setColumnWidth(1, 150);
    sheet.setColumnWidth(2, 140);
    sheet.setColumnWidth(3, 130);
    sheet.setColumnWidth(4, 170);
    sheet.setColumnWidth(5, 280);
    sheet.setColumnWidth(6, 170);
    sheet.setColumnWidth(7, 90);
    var initCode = (typeof DEFAULT_PASSCODE === 'string' && DEFAULT_PASSCODE.trim()) ? DEFAULT_PASSCODE.trim() : 'math2026';
    sheet.appendRow([initCode, '共通', '有効', '', '初期パスコード（この行を書き換えたり行を追加して自由に管理できます）', '', 0]);
  }
  return sheet;
}

function normalizePasscode_(raw) {
  return String(raw == null ? '' : raw)
    .replace(/[Ａ-Ｚａ-ｚ０-９]/g, function (s) { return String.fromCharCode(s.charCodeAt(0) - 0xFEE0); })
    .replace(/[ー−－]/g, '-')
    .replace(/\s+/g, '')
    .trim()
    .toLowerCase();
}

function parsePasscodeExpiry_(val) {
  if (!val) return null;
  if (val instanceof Date && !isNaN(val.getTime())) {
    var d = new Date(val.getFullYear(), val.getMonth(), val.getDate(), 23, 59, 59, 999);
    return d.getTime();
  }
  var s = String(val).trim().replace(/\//g, '-');
  var m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  if (!m) return null;
  var dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 23, 59, 59, 999);
  return isNaN(dt.getTime()) ? null : dt.getTime();
}

function verifyPasscodeInternal_(ss, rawCode, bumpUsage) {
  if (!REQUIRE_PASSCODE) {
    return { ok: true, required: false, groupName: '', message: 'パスコード不要モードです。' };
  }
  var sheet = ensurePasscodeSheet_(ss);
  var normInput = normalizePasscode_(rawCode);
  if (!normInput) {
    return { ok: false, required: true, reason: 'EMPTY', message: '先生から伝えられたパスコードを入力してください。' };
  }
  var lastRow = sheet.getLastRow();
  if (lastRow < 2) {
    return { ok: false, required: true, reason: 'NO_CODES', message: '「パスコード管理」シートに有効なパスコードが登録されていません。' };
  }
  var values = sheet.getRange(2, 1, lastRow - 1, 7).getValues();
  var nowMs = new Date().getTime();
  for (var i = 0; i < values.length; i++) {
    var row = values[i];
    var rowCode = normalizePasscode_(row[0]);
    if (!rowCode || rowCode !== normInput) continue;

    var groupName = String(row[1] == null ? '' : row[1]).trim();
    var statusStr = String(row[2] == null ? '' : row[2]).trim().toLowerCase();
    var isStopped = (statusStr === '停止' || statusStr === '無効' || statusStr === 'off' || statusStr === 'false' || statusStr === '0');
    if (isStopped) {
      return { ok: false, required: true, reason: 'DISABLED', message: 'このパスコードは現在「停止」になっています。先生に新しいパスコードを確認してください。' };
    }
    var expMs = parsePasscodeExpiry_(row[3]);
    if (expMs !== null && nowMs > expMs) {
      return { ok: false, required: true, reason: 'EXPIRED', message: 'このパスコードの有効期限が切れています。先生に新しいパスコードを確認してください。' };
    }
    if (bumpUsage) {
      try {
        var nowStr = Utilities.formatDate(new Date(), 'Asia/Tokyo', 'yyyy-MM-dd HH:mm:ss');
        var cnt = Number(row[6] || 0) + 1;
        sheet.getRange(i + 2, 6, 1, 2).setValues([[nowStr, cnt]]);
      } catch (_e) {}
    }
    return {
      ok: true,
      required: true,
      groupName: (groupName && groupName !== '共通') ? groupName : '',
      label: groupName || '認証済み',
      message: 'パスコード認証に成功しました！'
    };
  }
  return { ok: false, required: true, reason: 'MISMATCH', message: 'パスコードが違います。半角・全角や打ち間違いを確認してもう一度入力してください。' };
}

/**
 * クライアント起動時：パスコード必須設定を確認する
 */
function gasGetPasscodeConfig() {
  var ss = getOrCreateSpreadsheet_();
  ensurePasscodeSheet_(ss);
  return {
    ok: true,
    required: Boolean(REQUIRE_PASSCODE)
  };
}

/**
 * クライアント認証：入力されたパスコードを「パスコード管理」シートで検証する
 */
function gasVerifyPasscode(rawCode) {
  var lock = LockService.getScriptLock();
  var locked = false;
  try {
    locked = lock.tryLock(8000);
    var ss = getOrCreateSpreadsheet_();
    return verifyPasscodeInternal_(ss, rawCode, true);
  } catch (err) {
    return { ok: false, required: true, reason: 'ERROR', message: '認証処理でエラーが発生しました: ' + String(err) };
  } finally {
    if (locked) {
      try { lock.releaseLock(); } catch (_e) {}
    }
  }
}
