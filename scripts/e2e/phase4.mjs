// Phase 4 E2E (TESTING_STRATEGY §4, ROADMAP Phase 4 exit criteria): edit → save → reopen, undo
// before/after save, restore original, search / go-to / sort, context menu, keyboard, formulas +
// stale marker, axe, and no network request leaves 127.0.0.1 (test J).
//
// Usage (from a directory where `playwright` and `axe-core` are installed):
//   node phase4.mjs <one-time sign-in URL> <fixtures dir> <screenshot dir>
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

// Resolved from the working directory (the Playwright install), not from this file.
const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [otpUrl, fx, shots] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [];
const external = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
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
const status = () => page.getByRole("status").filter({ hasText: /\S/ });

async function axe(name) {
  // Injected through DevTools evaluation: the page CSP (script-src 'self') stays enforced.
  await page.evaluate(axeSource);
  const r = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const res = await axe.run(document, { resultTypes: ["violations"] });
    return res.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.length,
      help: v.help,
    }));
  });
  results[`axe:${name}`] = r;
  step(`axe ${name}`, JSON.stringify(r));
  return r;
}

async function editCell(index, col, text) {
  await cell(index, col).dblclick();
  const editor = page
    .locator(".ag-cell-inline-editing input, .ag-cell-editor input")
    .first();
  await editor.waitFor();
  await editor.fill(text);
  await editor.press("Enter");
}

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة المرحلة 4");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة المرحلة 4").waitFor();
  await page.getByRole("button", { name: "فتح" }).click();
  await page
    .getByRole("button", { name: "الانتقال إلى ملفات المساحة" })
    .click();
  await page
    .getByLabel("اختيار ملفات")
    .setInputFiles([`${fx}/normal_students.xlsx`, `${fx}/formulas.xlsx`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.getByText("اكتمل التحليل").waitFor({ timeout: 60000 });
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 60000 },
  );
  step("imported");

  const list = page.getByRole("list", { name: "قائمة الملفات" });
  const students = list
    .locator("li")
    .filter({ hasText: "normal_students.xlsx" });
  await students.getByRole("button", { name: "فتح المحرر" }).click();
  await page.getByRole("heading", { name: "normal_students.xlsx" }).waitFor();
  await cell(1, 2)
    .filter({ hasText: "أحمد محمد علي حسن" })
    .waitFor({ timeout: 20000 });
  results.rtl = await page.evaluate(() =>
    Boolean(document.querySelector(".ag-rtl")),
  );
  await page.screenshot({ path: `${shots}/01-editor.png` });
  step("editor open", `rtl=${results.rtl}`);

  // ---------------------------------------------------------------- edit → pending
  await editCell(1, 2, "أحمد المعدل");
  await page.getByText("تم تغيير B2 (لم يُحفظ بعد).").waitFor();
  await page.getByText("تعديلات غير محفوظة: 1").waitFor();
  await cell(1, 2).filter({ hasText: "أحمد المعدل" }).waitFor();
  results.editedClass = await cell(1, 2).evaluate((el) =>
    el.classList.contains("dg-edited"),
  );
  await editCell(2, 5, "2500.75");
  await page.getByText("تعديلات غير محفوظة: 2").waitFor();
  step("edited", `editedClass=${results.editedClass}`);
  await page.getByText("تفاصيل الخلية").waitFor();
  await page.screenshot({ path: `${shots}/02-edited.png` });

  // ---------------------------------------------------------------- save
  await page.getByRole("button", { name: "حفظ", exact: true }).click();
  await page
    .getByText("تم الحفظ: أصبح إصدار جديد متحقق منه من الملف هو النشط.")
    .waitFor({ timeout: 60000 });
  await page.getByText("الإصدار 2").waitFor();
  step("saved v2");

  // ---------------------------------------------------------------- reopen
  await page.getByRole("button", { name: "العودة إلى الملفات" }).click();
  await students.getByText("الإصدار 2").waitFor();
  await students.getByRole("button", { name: "فتح المحرر" }).click();
  await cell(1, 2)
    .filter({ hasText: "أحمد المعدل" })
    .waitFor({ timeout: 20000 });
  await cell(2, 5).filter({ hasText: "2500.75" }).waitFor();
  step("reopened: saved values present");

  // ---------------------------------------------------------------- undo after save (compensation)
  await page.getByRole("button", { name: "تراجع", exact: true }).click();
  await page.getByText(/تم التراجع كتغيير جديد غير محفوظ/).waitFor();
  await cell(2, 5).filter({ hasText: "980" }).waitFor();
  await page.getByText("تعديلات غير محفوظة: 1").waitFor();
  step("undo after save → compensation");
  // keyboard: Ctrl+Y redo, Ctrl+Z undo again (before save → reverted)
  await cell(3, 3).click();
  await page.keyboard.press("Control+y");
  await page.getByText(/تمت الإعادة/).waitFor();
  await cell(2, 5).filter({ hasText: "2500.75" }).waitFor();
  await cell(3, 3).click();
  await page.keyboard.press("Control+z");
  await page.getByText(/تم التراجع/).waitFor();
  await cell(2, 5).filter({ hasText: "980" }).waitFor();
  step("keyboard redo/undo");
  await page.getByRole("button", { name: "حفظ", exact: true }).click();
  await page
    .getByText("تم الحفظ: أصبح إصدار جديد متحقق منه من الملف هو النشط.")
    .waitFor({ timeout: 60000 });
  await page.getByText("الإصدار 3").waitFor();
  step("saved v3 (amount back to original)");

  // ---------------------------------------------------------------- keyboard navigation + copy + delete
  await cell(2, 2).click();
  await page.keyboard.press("ArrowDown");
  results.focusAfterArrow = await page.evaluate(() => {
    const el = document.activeElement?.closest(".ag-cell");
    return el
      ? `${el.closest(".ag-row")?.getAttribute("row-index")}:${el.getAttribute("col-id")}`
      : null;
  });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.keyboard.press("Control+c");
  await page.getByText(/تم نسخ B4/).waitFor();
  results.clipboard = await page.evaluate(() => navigator.clipboard.readText());
  step(
    "keyboard",
    `focus=${results.focusAfterArrow} clipboard=${results.clipboard}`,
  );

  // ---------------------------------------------------------------- context menu
  await cell(4, 4).click({ button: "right" });
  await page.getByRole("menuitem", { name: "نسخ عنوان الخلية" }).waitFor();
  await page.screenshot({ path: `${shots}/03-context-menu.png` });
  await page.getByRole("menuitem", { name: "مسح الخلية" }).click();
  await page.getByText("تم تغيير D5 (لم يُحفظ بعد).").waitFor();
  await page.getByRole("button", { name: "تراجع", exact: true }).click();
  await page.getByText(/تم التراجع \(الخلايا: 1\)/).waitFor();
  step("context menu clear + undo");

  // ---------------------------------------------------------------- search / go to (Arabic variants)
  await page
    .getByRole("textbox", { name: "البحث في هذه الورقة" })
    .fill("ابراهيم");
  await page.getByRole("button", { name: "بحث", exact: true }).click();
  await page.getByText("النتيجة 1 من 1: B4").waitFor();
  await page.getByLabel("الانتقال إلى خلية").fill("f6");
  await page.getByRole("button", { name: "انتقال", exact: true }).click();
  await page.getByText("الخلية النشطة: F6").waitFor();
  results.gotoFocus = await page.evaluate(() => {
    const el = document.activeElement?.closest(".ag-cell");
    return el
      ? `${el.closest(".ag-row")?.getAttribute("row-index")}:${el.getAttribute("col-id")}`
      : null;
  });
  step("search + goto", results.gotoFocus);

  // ---------------------------------------------------------------- server-side sort
  await page
    .locator('.ag-header-cell[col-id="c5"] .ag-header-cell-label')
    .click(); // asc
  await page
    .locator('.ag-header-cell[col-id="c5"] .ag-header-cell-label')
    .click(); // desc
  await page.getByText("الصفوف في العرض: 5").waitFor();
  await cell(0, 1).filter({ hasText: "1003" }).waitFor({ timeout: 15000 });
  await page.screenshot({ path: `${shots}/04-sorted-desc.png` });
  step("sorted by amount desc");
  await page
    .locator('.ag-header-cell[col-id="c5"] .ag-header-cell-label')
    .click(); // clear
  await page.getByText("الصفوف في العرض: 6").waitFor();

  // ---------------------------------------------------------------- edited-only + show original
  await editCell(5, 2, "تعديل للعرض");
  await page.getByText("تعديلات غير محفوظة: 1").waitFor();
  await page.getByLabel("الصفوف المعدلة فقط").check();
  await page.getByText("الصفوف في العرض: 2").waitFor(); // B2 (saved edit) + B6 (pending)
  await page.getByLabel("إظهار القيم الأصلية").check();
  await page
    .getByRole("gridcell", { name: "عبد الرحمن يحيى" })
    .and(page.locator(".dg-original"))
    .waitFor();
  await page.screenshot({ path: `${shots}/05-edited-only-original.png` });
  await page.getByLabel("إظهار القيم الأصلية").uncheck();
  await page.getByLabel("الصفوف المعدلة فقط").uncheck();
  step("edited-only + original values");

  await axe("editor");

  // ---------------------------------------------------------------- restore original
  await page.getByRole("button", { name: "استعادة النسخة الأصلية" }).click();
  await page.getByText("الخلايا المعدلة التي ستُفقد: 2").waitFor();
  await page.screenshot({ path: `${shots}/06-restore-dialog.png` });
  await axe("restore-dialog");
  await page.getByLabel("السبب (اختياري)").fill("اختبار E2E");
  await page.getByRole("button", { name: "استعادة الأصل" }).click();
  await page.getByText("تمت استعادة الملف الأصلي.").waitFor({ timeout: 60000 });
  await cell(1, 2).filter({ hasText: "أحمد محمد علي حسن" }).waitFor();
  await page.getByText("الإصدار 4").waitFor();
  step("restored original (v4)");

  // ---------------------------------------------------------------- formulas + stale marker
  await page.getByRole("button", { name: "العودة إلى الملفات" }).click();
  const formulas = list.locator("li").filter({ hasText: "formulas.xlsx" });
  await formulas.getByRole("button", { name: "فتح المحرر" }).click();
  await page.getByRole("heading", { name: "formulas.xlsx" }).waitFor();
  await cell(1, 4).waitFor({ timeout: 20000 });
  await page.getByLabel("إظهار الصيغ").check();
  const formulaCell = page
    .locator(".dg-formula")
    .filter({ hasText: /^=/ })
    .first();
  await formulaCell.waitFor();
  results.formulaText = await formulaCell.innerText();
  await page.getByLabel("إظهار الصيغ").uncheck();
  await editCell(1, 2, "7");
  await page
    .getByText(/تم تغيير B2|تأكيد تغيير B2/)
    .first()
    .waitFor();
  if (await page.getByRole("button", { name: "تطبيق رغم ذلك" }).isVisible())
    await page.getByRole("button", { name: "تطبيق رغم ذلك" }).click();
  await page.getByText("تعديلات غير محفوظة: 1").waitFor();
  await page.locator(".dg-stale").first().waitFor();
  results.staleCells = await page.locator(".dg-stale").count();
  await page.screenshot({ path: `${shots}/07-formulas-stale.png` });
  step("formulas", `text=${results.formulaText} stale=${results.staleCells}`);

  // fill an empty cell (A6 has no value), then save: the file gets a new cell
  await editCell(5, 1, "المجموع");
  await page.getByText("تم تغيير A6 (لم يُحفظ بعد).").waitFor();
  await page.getByText("تعديلات غير محفوظة: 2").waitFor();
  await page.getByRole("button", { name: "حفظ", exact: true }).click();
  await page
    .getByText("تم الحفظ: أصبح إصدار جديد متحقق منه من الملف هو النشط.")
    .waitFor({ timeout: 60000 });
  await cell(5, 1).filter({ hasText: "المجموع" }).waitFor();
  step("filled empty A6 + saved");

  // ---------------------------------------------------------------- English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page.getByRole("button", { name: "Save", exact: true }).waitFor();
  results.ltr = await page.evaluate(() => document.documentElement.dir);
  await page.screenshot({ path: `${shots}/08-english.png` });
  step("english", results.ltr);
} catch (e) {
  await page.screenshot({ path: `${shots}/zz-failure.png`, fullPage: true });
  console.log("FAILED", String(e).slice(0, 2000));
  process.exitCode = 1;
}
results.consoleErrors = errors;
results.externalRequests = external;
if (external.length || errors.length) process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
await browser.close();
