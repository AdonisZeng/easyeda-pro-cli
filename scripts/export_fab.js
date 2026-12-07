// export_fab.js - export Gerber / BOM / Pick-and-Place and run DRC for the current PCB.
//
// Run inside a session:
//   lceda-pro invoke --session <id> --code-file export_fab.js \
//     --args '{"outDir":"D:/path/Board/fab","base":"MyBoard"}' --timeout 300000
//
// Why this file exists: the shapes below (which manufacture API returns what, when a save
// silently fails, how DRC reports) are not guessable from the docs, and getting them wrong
// wastes a session. Verified against client 4.1.123.

const A = (__CLI__ && __CLI__.args) || {};
const outDir = String(A.outDir || '').replace(/\\/g, '/').replace(/\/?$/, '/');
const base = String(A.base || 'board');
if (!A.outDir) throw new Error('missing __CLI__.args.outDir');

const report = { outDir, base, files: [], errors: [], drc: null };

// saveFileToFileSystem requires the directory to already exist, and returns false rather
// than throwing when it cannot write, so create the directory up front.
try { await eda.sys_FileSystem.createDirectoryInFileSystem(outDir); } catch (e) {}

// The project tree is built asynchronously after open: a cold session can report zero
// boards for several seconds. Retry with backoff instead of failing the run.
async function waitForBoard() {
  for (let i = 0; i < 20; i++) {
    const boards = await eda.dmt_Board.getAllBoardsInfo();
    if (boards && boards.length) return boards[0];
    if (eda.dmt_Project && eda.dmt_Project.waitForReady) {
      try { await eda.dmt_Project.waitForReady(); } catch (e) {}
    }
    await new Promise(r => setTimeout(r, 300 + i * 200));
  }
  return null;
}

const board = await waitForBoard();
if (!board) throw new Error('no board in the current project (waited ~10s)');
const pcbUuid = board.pcb && board.pcb.uuid;
if (!pcbUuid) throw new Error('board has no PCB document');
report.board = board.name;
report.pcb = pcbUuid;

// DRC and manufacture reads act on the open document, not just on the project.
const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabId);
if (eda.sch_Document && eda.sch_Document.waitForAllDocsConsistent) {
  try { await eda.sch_Document.waitForAllDocsConsistent(); } catch (e) {}
}

async function save(file, name) {
  if (!file) { report.errors.push(name + ': exporter returned undefined'); return null; }
  // saveFileToFileSystem does NOT overwrite an existing file; it returns false instead.
  // Delete the stale file first or you will silently keep the old artifact.
  try { await eda.sys_FileSystem.deleteFileInFileSystem(outDir + name); } catch (e) {}
  const ok = await eda.sys_FileSystem.saveFileToFileSystem(outDir + name, file, undefined);
  if (!ok) { report.errors.push(name + ': save returned false'); return null; }
  report.files.push({ name, size: file.size });
  return ok;
}

const gerber = await eda.pcb_ManufactureData.getGerberFile(base + '-Gerber');
await save(gerber, base + '-Gerber.zip');

// csv variants of BOM and PnP are UTF-16LE with a BOM, not UTF-8 - a UTF-8 reader shows
// mojibake. Prefer xlsx unless the consumer specifically wants csv.
const bomX = await eda.pcb_ManufactureData.getBomFile(base + '-BOM', 'xlsx');
await save(bomX, base + '-BOM.xlsx');

const pnpX = await eda.pcb_ManufactureData.getPickAndPlaceFile(base + '-PnP', 'xlsx', 'mm');
await save(pnpX, base + '-PnP.xlsx');

// DRC: check() is a boolean gate; checkDetailed returns a GROUPED tree whose top-level
// length is the number of error categories, not the number of errors. Count leaves.
try {
  const passed = await eda.pcb_Drc.check(true, false, false);
  let details = null;
  if (!passed) {
    try { details = await eda.pcb_Drc.checkDetailed({ includeGroups: false }); }
    catch (e) { details = { error: String((e && e.message) || e) }; }
  }
  report.drc = { passed: !!passed, details };
} catch (e) {
  report.drc = { passed: null, error: String((e && e.message) || e) };
}

report.listed = await eda.sys_FileSystem.listFilesOfFileSystem(outDir);
return report;
