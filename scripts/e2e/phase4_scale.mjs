// Phase 4 scale E2E (ROADMAP Phase 4 exit criterion "500k scroll"): a 500,000-row workbook opens in
// the editor, the DOM stays virtualised, jumps to the middle/end render real rows, and a cell near
// the end can be edited and undone. Times are from this (non-reference) machine — informational only.
//
// Usage: node phase4_scale.mjs <one-time sign-in URL> <fixtures dir with students_500k.xlsx> <shots dir>
import { createRequire } from "node:module";

const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const [otpUrl, fx, shots] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [];
const external = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
// Test J: anything not served by the local app is aborted and fails the run.
await page.context().route("**/*", (route) => {
  const u = new URL(route.request().url());
  if (
    ["127.0.0.1", "localhost"].includes(u.hostname) ||
    ["data:", "blob:"].includes(u.protocol)
  )
    return route.continue();
  external.push(u.href);
  return route.abort("blockedbyclient");
});
const results = {};
const step = (s, extra = "") => console.log("STEP", s, extra);
const cell = (index, col) =>
  page.locator(`.ag-row[row-index="${index}"] .ag-cell[col-id="c${col}"]`);
const ms = (t0) => Math.round(performance.now() - t0);

async function jump(index, expectId) {
  const t0 = performance.now();
  await page.evaluate((i) => {
    const vp = document.querySelector(".ag-body-viewport, .ag-grid-viewport");
    const rowH =
      document.querySelector(".ag-row")?.getBoundingClientRect().height ?? 32;
    vp.scrollTop = i * rowH;
  }, index);
  await cell(index, 1)
    .filter({ hasText: expectId })
    .waitFor({ timeout: 30000 });
  return ms(t0);
}

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة 500 ألف");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة 500 ألف").waitFor();
  await page.getByRole("button", { name: "فتح" }).click();
  await page
    .getByRole("button", { name: "الانتقال إلى ملفات المساحة" })
    .click();
  let t0 = performance.now();
  await page
    .getByLabel("اختيار ملفات")
    .setInputFiles([`${fx}/students_500k.xlsx`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.getByText("اكتمل التحليل").waitFor({ timeout: 600000 });
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 600000 },
  );
  results.importMs = ms(t0);
  step("imported", results.importMs);

  t0 = performance.now();
  await page.getByRole("button", { name: "فتح المحرر" }).click();
  await cell(1, 1).filter({ hasText: /\d/ }).waitFor({ timeout: 60000 });
  results.firstBlockMs = ms(t0);
  results.idFirst = await cell(1, 1).innerText();
  results.ariaRowCount = await page
    .locator('[role="treegrid"], [role="grid"]')
    .first()
    .getAttribute("aria-rowcount");
  results.rowsInView = await page.getByText(/الصفوف في العرض: /).innerText();
  step(
    "editor open",
    `${results.firstBlockMs}ms id=${results.idFirst} aria=${results.ariaRowCount}`,
  );

  const firstId = Number(results.idFirst);
  const idAt = (index) => String(firstId + index - 1);
  results.jumpMiddleMs = await jump(250000, idAt(250000));
  results.jumpEndMs = await jump(500000, idAt(500000));
  results.domNodes = await page.evaluate(
    () => document.querySelectorAll(".ag-root *").length,
  );
  results.renderedRows = await page.locator(".ag-row").count();
  await page.screenshot({ path: `${shots}/10-500k-end.png` });
  step(
    "jumps",
    `middle=${results.jumpMiddleMs}ms end=${results.jumpEndMs}ms dom=${results.domNodes}`,
  );

  // go to via A1 reference, then edit and undo a cell near the end
  t0 = performance.now();
  await page.getByLabel("الانتقال إلى خلية").fill("B499990");
  await page.getByRole("button", { name: "انتقال", exact: true }).click();
  await page.getByText("الخلية النشطة: B499990").waitFor({ timeout: 30000 });
  results.gotoMs = ms(t0);
  t0 = performance.now();
  await cell(499989, 2).dblclick();
  const editor = page
    .locator(".ag-cell-inline-editing input, .ag-cell-editor input")
    .first();
  await editor.fill("اسم معدل في النهاية");
  await editor.press("Enter");
  await page
    .getByText("تم تغيير B499990 (لم يُحفظ بعد).")
    .waitFor({ timeout: 30000 });
  await cell(499989, 2)
    .filter({ hasText: "اسم معدل في النهاية" })
    .waitFor({ timeout: 30000 });
  results.editMs = ms(t0);
  await page.screenshot({ path: `${shots}/11-500k-edit.png` });
  t0 = performance.now();
  await page.getByRole("button", { name: "تراجع", exact: true }).click();
  await page.getByText(/تم التراجع \(الخلايا: 1\)/).waitFor({ timeout: 30000 });
  results.undoMs = ms(t0);
  step(
    "edit+undo near end",
    `goto=${results.gotoMs} edit=${results.editMs} undo=${results.undoMs}`,
  );

  // server-side sort over 500k rows
  t0 = performance.now();
  await page
    .locator('.ag-header-cell[col-id="c1"] .ag-header-cell-label')
    .click();
  await page
    .locator('.ag-header-cell[col-id="c1"] .ag-header-cell-label')
    .click();
  await cell(0, 1)
    .filter({ hasText: idAt(500000) })
    .waitFor({ timeout: 120000 });
  results.sortDescMs = ms(t0);
  step("sort desc", results.sortDescMs);
} catch (e) {
  await page.screenshot({
    path: `${shots}/zz-scale-failure.png`,
    fullPage: true,
  });
  console.log("FAILED", String(e).slice(0, 2000));
  process.exitCode = 1;
}
results.consoleErrors = errors;
results.externalRequests = external;
if (external.length || errors.length) process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
await browser.close();
