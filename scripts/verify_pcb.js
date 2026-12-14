// verify_pcb.js - rebuild copper pours and run strict DRC on the current project's PCB.
//
// Run through the driver so sessions are opened and closed for you:
//   python scripts/verify_pcb.py --project "C:/path/Board/Board.eprj3" --out drc.json
//
// Or by hand inside an existing session:
//   lceda-pro invoke --session <id> --code-file scripts/verify_pcb.js \
//     --args '{"waitMs":180000}' --timeout 300000
//
// Verified against client 4.1.123. Read PLAYBOOK.md before changing the order of the
// steps below: the barriers are load-bearing, and a fixed sleep is not a substitute.

const A = (__CLI__ && __CLI__.args) || {};
const waitMs = Number(A.waitMs || 180000);
const rebuild = A.rebuild !== false;

const report = {
  clientVersion: null,
  project: null,
  pcb: null,
  opened: false,
  rebuildAttempted: rebuild,
  rebuildOk: null,
  rebuildError: null,
  drc: null,
  warnings: [],
};

function note(msg) {
  report.warnings.push(msg);
}

// --- 1. Environment facts, so the report is self-caveating -------------------
try {
  if (eda.sys_Environment && eda.sys_Environment.getEditorCurrentVersion) {
    report.clientVersion = await eda.sys_Environment.getEditorCurrentVersion();
  }
  if (eda.sys_Environment && eda.sys_Environment.isOnlineMode && (await eda.sys_Environment.isOnlineMode())) {
    note('client is in ONLINE mode: offline project files may not be reachable');
  }
} catch (e) {
  note('environment probe failed: ' + String((e && e.message) || e));
}

// --- 2. Wait for the project tree, then for the PCB document -----------------
// A cold headless session can report zero boards for several seconds. The project
// tree is built asynchronously; polling it in a loop is the vendor-documented way
// to ride that out, and `waitForReady` is the barrier that ends the wait early.
let ready = false;
try {
  if (eda.dmt_Project && eda.dmt_Project.waitForReady) {
    ready = await eda.dmt_Project.waitForReady(undefined, Math.min(waitMs, 60000));
  }
} catch (e) {
  note('waitForReady threw: ' + String((e && e.message) || e));
}

let pcbs = [];
const deadline = Date.now() + waitMs;
while (Date.now() < deadline) {
  try {
    pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
  } catch (e) {
    pcbs = [];
  }
  if (pcbs.length) break;
  if (eda.dmt_Project && eda.dmt_Project.waitForReady) {
    try { await eda.dmt_Project.waitForReady(undefined, 5000); } catch (e) {}
  }
  await new Promise((r) => setTimeout(r, 250));
}
if (!pcbs.length) {
  throw new Error('no PCB document in the current project (waited ' + waitMs + 'ms; project tree ready=' + ready + ')');
}

// Only meaningful once the tree is ready; a cold headless session returns undefined here.
try {
  const info = await eda.dmt_Project.getCurrentProjectInfo();
  if (info) {
    report.project = { uuid: info.uuid || null, name: info.name || info.friendlyName || null };
  } else {
    note('getCurrentProjectInfo returned nothing even though the tree is ready');
  }
} catch (e) {
  note('could not read project info: ' + String((e && e.message) || e));
}

const targetName = A.pcbName ? String(A.pcbName) : null;
const pcb = targetName ? (pcbs.find((p) => p.name === targetName) || pcbs[0]) : pcbs[0];
if (targetName && pcb.name !== targetName) {
  note('requested PCB "' + targetName + '" not found, fell back to "' + pcb.name + '"');
}
report.pcb = { name: pcb.name, uuid: pcb.uuid };
if (pcbs.length > 1) {
  note('project has ' + pcbs.length + ' PCBs; verified "' + pcb.name + '" only');
}

// DRC, pour rebuild and netlist reads all act on the *open and active* document.
// Without this the pour call throws "no subscriber for the topic in this canvas".
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId) throw new Error('openDocument returned no tab id for PCB ' + pcb.uuid);

let docReady = false;
if (eda.dmt_EditorControl.waitForDocumentReady) {
  docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, Math.min(waitMs, 60000));
  if (!docReady) {
    // A lazy-opened tab is not loaded until activated; try once, then wait again.
    try { await eda.dmt_EditorControl.activateDocument(tabId); } catch (e) {}
    docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, Math.min(waitMs, 60000));
  }
} else {
  note('waitForDocumentReady is missing on this build (needs >= 4.1.79)');
}
if (!docReady) {
  throw new Error('PCB document never became ready; DRC and pour results would be unreliable');
}
report.opened = true;

// --- 3. Rebuild copper, tolerantly ------------------------------------------
// rebuildAllCopperRegions is BETA (>= 4.1.103) and throws - rather than returning
// empty - when the canvas is not active. A pour failure must not hide the DRC run,
// but it must be reported, because a stale pour makes DRC numbers meaningless.
if (rebuild) {
  try {
    const poured = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    report.rebuildOk = Array.isArray(poured) ? poured.length : 0;
    if (report.rebuildOk === 0) {
      note('rebuild returned 0 pours: the board may genuinely have none, or the rebuild was a no-op');
    }
  } catch (e) {
    report.rebuildError = String((e && e.message) || e);
    note('copper rebuild failed; DRC below ran against the pours already on disk');
  }
}

// --- 4. Strict DRC -----------------------------------------------------------
// check(strict, userInterface, includeVerboseError): the boolean form is the
// non-interactive gate. The verbose form returns a GROUPED tree whose top-level
// length is the number of error categories, not the number of errors.
let passed = null;
try {
  passed = await eda.pcb_Drc.check(true, false, false);
} catch (e) {
  report.drc = { passed: null, error: String((e && e.message) || e) };
  throw new Error('DRC itself failed: ' + report.drc.error);
}

const drc = { passed: !!passed, totalCount: 0, failedItems: 0, state: null, violations: [], groups: null };
if (!passed) {
  try {
    const detail = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
    if (detail) {
      drc.state = detail.state || null;
      drc.totalCount = Number(detail.totalCount || 0);
      drc.failedItems = Number(detail.failedItems || 0);
      drc.groups = detail.groups || null;
      // Violation positions are in mil, the same unit as every other PCB coordinate.
      drc.violations = (detail.violations || []).slice(0, 200).map((v) => ({
        rule: v.ruleName,
        type: v.errorType,
        layers: v.layerIds,
        x_mm: v.position ? Number((v.position.x * 0.0254).toFixed(3)) : null,
        y_mm: v.position ? Number((v.position.y * 0.0254).toFixed(3)) : null,
        explanation: v.explanation,
        obj1: v.obj1,
        obj2: v.obj2 || null,
      }));
      if (detail.violations && detail.violations.length > 200) {
        note('violations truncated to 200 of ' + detail.violations.length + ' in this report');
      }
      if (drc.failedItems > 0) {
        note('DRC reported ' + drc.failedItems + ' rules that failed to run: the result is INCOMPLETE, not clean');
      }
    }
  } catch (e) {
    note('checkDetailed failed: ' + String((e && e.message) || e));
  }
}
report.drc = drc;

// --- 5. Verdict --------------------------------------------------------------
// A "clean" DRC means electrically legal. It does not mean manufacturable or
// reviewable; see PLAYBOOK.md, "A clean DRC is the floor, not the finish line".
report.verdict = !drc.passed
  ? 'drc_failed'
  : (report.rebuildError || drc.failedItems > 0 ? 'drc_passed_with_caveats' : 'drc_passed');
return report;
