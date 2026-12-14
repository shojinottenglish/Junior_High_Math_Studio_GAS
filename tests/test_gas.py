#!/usr/bin/env python3
"""
Junior High Math Studio GAS — Automated End-to-End Verification Suite
=====================================================================
Tests:
  1. gas/appsscript.json manifest & gas/Code.gs syntax (node --check) + required functions
  2. gas/Index.html template expansion (0 unresolved <?!= tags, UI markers, every <script> node --check)
  3. Node.js execution of MathEngine.html:
     - 30+ mathematical equivalence & pedagogical feedback test cases
     - All 39 infinite drill generators x difficulties 1..3 (234 problems, 100% self-grading PASS)
     - All 66 curriculum units & 462 problems self-check PASS
     - 12-question diagnostic test & evaluation
     - Proof dojo (16 proofs) & Entrance exams (3 sets, 36 questions)
     - Parent/teacher report JSON & standalone A4 printable HTML
  4. Node.js execution of GasBridge.html fetch('/api/*') interceptor + mocked google.script.run sync
  5. preview_local.py live HTTP server delivery test
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
GAS_DIR = ROOT_DIR / "gas"
sys.path.insert(0, str(ROOT_DIR))

import preview_local  # noqa: E402


def _extract_scripts(html_text: str) -> list[str]:
    return re.findall(r"<script[^>]*>([\s\S]*?)</script>", html_text, flags=re.IGNORECASE)


def _node_check(js_code: str, label: str) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(js_code)
        tmp_path = Path(tf.name)
    try:
        proc = subprocess.run(
            ["node", "--check", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise AssertionError(f"node --check failed for {label}:\n{proc.stderr}\n{proc.stdout}")
    finally:
        tmp_path.unlink(missing_ok=True)


class TestGasManifestAndServer(unittest.TestCase):
    def test_appsscript_json_valid(self):
        manifest_path = GAS_DIR / "appsscript.json"
        self.assertTrue(manifest_path.exists())
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("runtimeVersion"), "V8")
        self.assertEqual(data.get("timeZone"), "Asia/Tokyo")
        self.assertEqual(data.get("webapp", {}).get("access"), "ANYONE_ANONYMOUS")
        scopes = data.get("oauthScopes", [])
        self.assertIn("https://www.googleapis.com/auth/spreadsheets", scopes)

    def test_code_gs_syntax_and_required_symbols(self):
        code_path = GAS_DIR / "Code.gs"
        self.assertTrue(code_path.exists())
        code = code_path.read_text(encoding="utf-8")
        _node_check(code, "gas/Code.gs")

        required_funcs = [
            "function doGet(",
            "function include(",
            "function getOrCreateSpreadsheet_(",
            "function gasLoadStudentProgress(",
            "function gasSaveStudentProgress(",
            "function gasLogActivity(",
            "function gasLogExamOrDiag(",
            "function gasGetSpreadsheetInfo(",
        ]
        for fn in required_funcs:
            self.assertIn(fn, code, f"Missing required GAS function: {fn}")

        self.assertIn("LockService.getScriptLock()", code)
        self.assertIn("HtmlService.XFrameOptionsMode.ALLOWALL", code)
        self.assertIn("addMetaTag('viewport'", code)

        for sheet_name in ("生徒進捗一覧", "学習ログ", "診断・入試結果", "生徒データJSON"):
            self.assertIn(sheet_name, code, f"Missing required sheet name: {sheet_name}")


class TestGasTemplateAndScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expanded_html = preview_local.render_gas_template("Index", GAS_DIR)

    def test_template_expansion_has_zero_unresolved_tags(self):
        self.assertNotIn("<?!=", self.expanded_html)
        self.assertNotIn("<?=", self.expanded_html)
        self.assertNotIn("<?", self.expanded_html)
        self.assertGreater(len(self.expanded_html), 500_000)

    def test_gas_ui_markers_and_python_only_removed(self):
        self.assertNotIn("btn-download-zip", self.expanded_html)
        self.assertNotIn("btn-license-status", self.expanded_html)
        self.assertNotIn("license-modal", self.expanded_html)
        self.assertNotIn("JMSLicense", self.expanded_html)
        self.assertIn("gas-sync-badge", self.expanded_html)
        self.assertIn("setting-student-class", self.expanded_html)
        self.assertIn("setting-student-number", self.expanded_html)
        self.assertIn("btn-gas-sync-now", self.expanded_html)
        self.assertIn("btn-gas-reload-cloud", self.expanded_html)

    def test_all_inline_scripts_pass_node_check(self):
        scripts = _extract_scripts(self.expanded_html)
        self.assertGreaterEqual(len(scripts), 11, f"Expected >=11 inline scripts, got {len(scripts)}")
        for idx, js_body in enumerate(scripts, start=1):
            _node_check(js_body, f"expanded Index.html <script #{idx}>")


class TestMathEngineAndGasBridgeInNode(unittest.TestCase):
    def test_full_js_engine_and_bridge_in_node(self):
        expanded = preview_local.render_gas_template("Index", GAS_DIR)
        scripts = _extract_scripts(expanded)
        # First 6 scripts: DataG1, DataG2, DataG3, DataExtra, MathEngine, GasBridge
        # (We load all 6 into a Node vm sandbox with mocked window, localStorage, google.script.run)
        harness = r"""
const vm = require('vm');
const assert = require('assert');
const fs = require('fs');

const scripts = JSON.parse(fs.readFileSync(process.argv[2], 'utf-8'));

// Mock localStorage
const store = new Map();
const localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(String(k), String(v)); },
  removeItem: (k) => { store.delete(String(k)); },
  clear: () => { store.clear(); },
};

// Mock google.script.run
const rpcCalls = [];
function makeRunner(onSuccess, onFailure) {
  return {
    withSuccessHandler(fn) { return makeRunner(fn, onFailure); },
    withFailureHandler(fn) { return makeRunner(onSuccess, fn); },
    gasLoadStudentProgress(key) {
      rpcCalls.push({ fn: 'gasLoadStudentProgress', args: [key] });
      if (onSuccess) onSuccess({ ok: true, found: false, progressJson: null, spreadsheetName: 'テスト記録シート' });
    },
    gasSaveStudentProgress(key, summaryRow, fullJson) {
      rpcCalls.push({ fn: 'gasSaveStudentProgress', args: [key, summaryRow, fullJson] });
      if (onSuccess) onSuccess({ ok: true, savedAt: '2026-12-14 15:00:00', spreadsheetName: 'テスト記録シート' });
    },
    gasLogActivity(logRow) {
      rpcCalls.push({ fn: 'gasLogActivity', args: [logRow] });
      if (onSuccess) onSuccess({ ok: true });
    },
    gasLogExamOrDiag(row) {
      rpcCalls.push({ fn: 'gasLogExamOrDiag', args: [row] });
      if (onSuccess) onSuccess({ ok: true });
    },
    gasGetSpreadsheetInfo() {
      rpcCalls.push({ fn: 'gasGetSpreadsheetInfo', args: [] });
      if (onSuccess) onSuccess({ ok: true, id: 'ss_1', name: 'テスト記録シート', url: 'https://docs.google.com/spreadsheets/d/ss_1' });
    },
  };
}

const sandbox = {
  console,
  Math,
  Date,
  JSON,
  Set,
  Map,
  RegExp,
  Error,
  Promise,
  URL,
  Response,
  setTimeout,
  clearTimeout,
  localStorage,
  google: { script: { run: makeRunner(null, null) } },
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

// Execute DataG1, DataG2, DataG3, DataExtra, MathEngine, GasBridge
for (let i = 0; i < 6; i++) {
  vm.runInContext(scripts[i], sandbox, { filename: `gas_script_${i}.js` });
}

const ME = sandbox.MathEngine;
assert(ME, 'MathEngine not defined');

// -----------------------------------------------------------------------
// 1. Answer Checker Equivalence & Pedagogical Feedback Tests (30+ cases)
// -----------------------------------------------------------------------
const eqCases = [
  ['-5', '-5', [], 'number', true],
  ['－５', '-5', [], 'number', true],
  ['+6', '6', [], 'number', true],
  ['x = 5', '5', [], 'number', true],
  ['10cm', '10', [], 'number', true],
  ['-0.5', '-1/2', [], 'fraction', true],
  ['-1/2', '-0.5', [], 'number', true],
  ['\\frac{-1}{2}', '-1/2', [], 'fraction', true],
  ['3+2x', '2x+3', [], 'expression', true],
  ['2x + 3', '2x+3', [], 'expression', true],
  ['(x+3)(x+2)', '(x+2)(x+3)', [], 'expression', true],
  ['y = 2x - 1', 'y=2x-1', [], 'expression', true],
  ['2sqrt(3)', '2√3', [], 'sqrt', true],
  ['2\\sqrt{3}', '2√3', [], 'sqrt', true],
  ['3, -2', '-2, 3', [], 'multi_number', true],
  ['x=3, x=-2', '-2, 3', [], 'multi_number', true],
  ['±4', '-4, 4', [], 'multi_number', true],
  ['+-4', '±4', [], 'sqrt', true],
  ['(3, -1)', 'x=3, y=-1', [], 'pair', true],
  ['y=-1, x=3', 'x=3, y=-1', [], 'pair', true],
  ['x=3, y=-1', '(3, -1)', [], 'pair', true],
  ['6pi', '6π', [], 'pi_expr', true],
  ['6\\pi', '6π', [], 'pi_expr', true],
  ['h = 2S/a', 'h=2S/a', [], 'expression', true],
  // Wrong answers & pedagogical checks
  ['5', '-5', [], 'number', false],
  ['2/4', '1/2', [], 'fraction', false], // unreduced
  ['2x-3', '2x+3', [], 'expression', false],
  ['x^2+5x+6', '(x+2)(x+3)', [], 'expression', false], // unfactored
  ['(x+2)(x+3)', 'x^2+5x+6', [], 'expression', false], // unexpanded
  ['√12', '2√3', [], 'sqrt', false], // unsimplified sqrt
  ['3/√3', '√3', [], 'sqrt', false], // unrationalized
  ['2, 3', '-2, 3', [], 'multi_number', false],
  ['x=-1, y=3', 'x=3, y=-1', [], 'pair', false], // swapped
  ['18.84', '6π', [], 'pi_expr', false], // 3.14 instead of pi
  ['5π', '6π', [], 'pi_expr', false],
];

for (const [u, e, acc, t, expectedOk] of eqCases) {
  const r = ME.checkAnswer(u, e, acc, t);
  assert.strictEqual(r.correct, expectedOk, `checkAnswer(${u} vs ${e}, ${t}) got ${JSON.stringify(r)}`);
}
// Verify specific pedagogical feedback messages
assert(ME.checkAnswer('2/4', '1/2', [], 'fraction').feedback.includes('約分'));
assert(ME.checkAnswer('5', '-5', [], 'number').feedback.includes('符号'));
assert(ME.checkAnswer('√12', '2√3', [], 'sqrt').feedback.includes('簡単'));
assert(ME.checkAnswer('3/√3', '√3', [], 'sqrt').feedback.includes('有理化'));
assert(ME.checkAnswer('18.84', '6π', [], 'pi_expr').feedback.includes('3.14'));
assert(ME.checkAnswer('x^2+5x+6', '(x+2)(x+3)', [], 'expression').feedback.includes('因数分解'));

// -----------------------------------------------------------------------
// 2. All 39 Infinite Drill Generators x Difficulty 1..3 (234 problems)
// -----------------------------------------------------------------------
const gens = ME.listGenerators();
assert.strictEqual(gens.length, 39, `Expected 39 generators, got ${gens.length}`);
let drillTotal = 0;
for (const g of gens) {
  for (const diff of [1, 2, 3]) {
    const out = ME.generateProblems(g.id, diff, 2, 2026 + diff);
    assert.strictEqual(out.problems.length, 2, `${g.id} d=${diff}`);
    for (const p of out.problems) {
      drillTotal++;
      assert(p.question && p.explanation && p.hints.length >= 1, `${g.id} d=${diff} missing fields`);
      const chk = ME.checkAnswer(String(p.answer), String(p.answer), p.accept, p.answer_type);
      assert.strictEqual(chk.correct, true, `Self-check failed ${g.id} d=${diff}: ans=${p.answer} -> ${JSON.stringify(chk)}`);
    }
  }
}

// -----------------------------------------------------------------------
// 3. All 66 Curriculum Units & 462 Problems Self-Check
// -----------------------------------------------------------------------
const storeObj = ME.createCurriculumStore(sandbox.GAS_CURRICULUM_DATA);
const stats = storeObj.getStats();
assert.strictEqual(stats.total_units, 66, `Expected 66 units, got ${stats.total_units}`);
assert.strictEqual(stats.total_problems, 462, `Expected 462 problems, got ${stats.total_problems}`);

const curIdx = storeObj.getSummaryIndex();
let inputChecked = 0;
for (const g of curIdx.grades) {
  for (const ch of g.chapters) {
    for (const u of ch.units) {
      const det = storeObj.getUnitDetail(u.id);
      assert(det && det.unit, `Missing detail for ${u.id}`);
      for (const p of det.unit.problems) {
        if (p.type === 'input') {
          inputChecked++;
          const r = ME.checkAnswer(String(p.answer), String(p.answer), p.accept, p.answer_type);
          assert.strictEqual(r.correct, true, `Curriculum self-check failed ${u.id}/${p.id}: ${p.answer} -> ${JSON.stringify(r)}`);
        }
      }
    }
  }
}

// -----------------------------------------------------------------------
// 4. Async End-to-End Test via GasBridge fetch('/api/*')
// -----------------------------------------------------------------------
(async () => {
  async function getJson(path) {
    const res = await sandbox.fetch(path);
    assert.strictEqual(res.status, 200, `GET ${path} failed: ${res.status}`);
    return res.json();
  }
  async function postJson(path, body) {
    const res = await sandbox.fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    assert.strictEqual(res.status, 200, `POST ${path} failed: ${res.status}`);
    return res.json();
  }

  const health = await getJson('/api/health');
  assert.strictEqual(health.total_units, 66);
  assert.strictEqual(health.total_problems, 462);
  assert.strictEqual(health.total_generators, 39);
  assert.strictEqual(health.total_proofs, 16);
  assert.strictEqual(health.total_exam_sets, 3);

  // Register student class / number / name
  const setRes = await postJson('/api/progress/settings', {
    student_class: '2年1組',
    student_number: '15',
    student_name: 'ゆうき',
    daily_goal: 10,
  });
  assert.strictEqual(setRes.ok, true);
  assert.strictEqual(setRes.student_key, '2年1組_15_ゆうき');

  // Unit search & detail
  const search = await getJson('/api/search?q=' + encodeURIComponent('二次方程式'));
  assert(search.count >= 1);
  const unitDet = await getJson('/api/unit/m3_08');
  assert.strictEqual(unitDet.id, 'm3_08');

  // Submit wrong then right answer
  const wrongA = await postJson('/api/progress/answer', {
    unit_id: 'm1_02', problem_id: 'm1_02_q1', question: '$-3 + 5$',
    user_answer: '8', expected: '2', accept: ['2'], answer_type: 'number', is_drill: false,
  });
  assert.strictEqual(wrongA.correct, false);

  const rightA = await postJson('/api/progress/answer', {
    unit_id: 'm1_02', problem_id: 'm1_02_q1', question: '$-3 + 5$',
    user_answer: '2', expected: '2', accept: ['2'], answer_type: 'number', is_drill: false,
  });
  assert.strictEqual(rightA.correct, true);

  // Unit step
  const stepRes = await postJson('/api/progress/unit-step', { unit_id: 'm1_02', step: 'lesson' });
  assert.strictEqual(stepRes.ok, true);

  // Diagnostic GET (sanitized) & POST evaluate
  const diag = await getJson('/api/diagnostic');
  assert.strictEqual(diag.questions.length, 12);
  assert.strictEqual(diag.questions[0].answer, undefined, 'Diagnostic leaked answer!');
  const diagEval = await postJson('/api/diagnostic/evaluate', {
    answers: ME.DIAGNOSTIC_BANK.slice(0, 6).map((q) => ({ id: q.id, user_answer: q.answer })),
  });
  assert.strictEqual(diagEval.score, 6);
  assert.strictEqual(diagEval.total, 12);
  assert.strictEqual(diagEval.grade_scores['1'].score, 4);
  assert.strictEqual(diagEval.grade_scores['1'].correct, 4);

  // Proofs GET & complete
  const proofs = await getJson('/api/proofs');
  assert.strictEqual(proofs.proofs.length, 16);
  const pfRes = await postJson('/api/progress/proof', { proof_id: 'pf_01', title: 'テスト証明' });
  assert(pfRes.completed_proofs.includes('pf_01'));

  // Exams GET (sanitized) & POST submit
  const exams = await getJson('/api/exams');
  assert.strictEqual(exams.exam_sets.length, 3);
  assert.strictEqual(exams.exam_sets[0].questions[0].answer, undefined, 'Exam leaked answer!');
  const rawEx1 = sandbox.GAS_DATA_EXAMS.exam_sets[0];
  assert.strictEqual(rawEx1.questions.length, 12);
  const exSub = await postJson('/api/exams/submit', {
    exam_id: rawEx1.id,
    answers: rawEx1.questions.map((q, i) => ({ id: q.id, user_answer: i < 6 ? q.answer : '999999' })),
  });
  assert.strictEqual(exSub.correct_count, 6);
  assert(exSub.deviation_est >= 35 && exSub.deviation_est <= 75);

  // Parent Report JSON & HTML
  const rep = await getJson('/api/report');
  assert.strictEqual(rep.ok, true);
  assert.strictEqual(rep.grades.length, 3);
  assert.strictEqual(rep.chapters.length, 22);
  assert(rep.student_name.includes('2年1組'));
  assert(rep.student_name.includes('ゆうき'));

  const dlRes = await sandbox.fetch('/api/report/download');
  const dlHtml = await dlRes.text();
  assert(dlHtml.includes('中学数学マスタースタジオ 学習レポート'));
  assert(dlHtml.includes('<svg'));
  assert(dlHtml.includes('window.print()'));

  // Explicit syncNow & verify GAS RPC invocations
  await sandbox.GasBridge.syncNow();
  const fnNames = rpcCalls.map((c) => c.fn);
  assert(fnNames.includes('gasSaveStudentProgress'), 'gasSaveStudentProgress was not called');
  assert(fnNames.includes('gasLogActivity'), 'gasLogActivity was not called');
  assert(fnNames.includes('gasLogExamOrDiag'), 'gasLogExamOrDiag was not called');

  console.log(JSON.stringify({
    ok: true,
    eqCases: eqCases.length,
    generators: gens.length,
    drillProblemsSelfChecked: drillTotal,
    units: stats.total_units,
    curriculumProblems: stats.total_problems,
    inputProblemsSelfChecked: inputChecked,
    rpcCallsCount: rpcCalls.length,
  }));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""

        with tempfile.TemporaryDirectory() as tmpdir:
            scripts_json = Path(tmpdir) / "scripts.json"
            harness_js = Path(tmpdir) / "harness.js"
            scripts_json.write_text(json.dumps(scripts), encoding="utf-8")
            harness_js.write_text(harness, encoding="utf-8")

            proc = subprocess.run(
                ["node", str(harness_js), str(scripts_json)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"Node test harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            summary = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(summary["ok"])
            self.assertEqual(summary["generators"], 39)
            self.assertEqual(summary["drillProblemsSelfChecked"], 234)
            self.assertEqual(summary["units"], 66)
            self.assertEqual(summary["curriculumProblems"], 462)
            self.assertGreaterEqual(summary["eqCases"], 30)


class TestPreviewLocalServer(unittest.TestCase):
    def test_preview_local_serves_expanded_html(self):
        server, port = preview_local.create_server(host="127.0.0.1", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}/"
            with urllib.request.urlopen(url, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                ctype = resp.headers.get("Content-Type", "")
                self.assertIn("text/html", ctype)
                body = resp.read().decode("utf-8")
                self.assertIn("中学数学マスタースタジオ", body)
                self.assertIn("window.MathEngine", body)
                self.assertIn("window.GAS_CURRICULUM_DATA", body)
                self.assertNotIn("<?!=", body)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
