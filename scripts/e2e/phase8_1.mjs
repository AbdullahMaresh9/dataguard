// Phase 8.1 E2E: a registration form (merged title, header on row 2, validation list, conditional
// formatting, autofilter) and a second census file with other header words. Matching suggests the
// fields automatically from Arabic header synonyms; saved rules are applied automatically to two
// other sheets; a whole row and a whole column are deleted from the editor's context menu (preview,
// confirmation, verified new version, undo); the matching results become «قديمة» with a re-run
// button; a phone-sized viewport has no horizontal page scroll; axe; English/LTR; offline (test J).
//
// Usage (from a directory where `playwright` and `axe-core` are installed):
//   node phase8_1.mjs <one-time sign-in URL> <fixtures dir> <screenshot dir>
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [otpUrl, fx, shots] = process.argv.slice(2);

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 1100 },
});
const page = await context.newPage();
const errors = [];
const external = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
await context.route("**/*", (route) => {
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
const FORM = "registration_form.xlsx";
const SURVEY = "field_survey.xlsx";
const PAIR = "matching_pair.xlsx";

async function axe(name) {
  await page.evaluate(axeSource);
  const r = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const res = await axe.run(document, { resultTypes: ["violations"] });
    return res.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.length,
      help: v.help,
      targets: v.nodes.map((n) => n.target.join(" ")).slice(0, 5),
    }));
  });
  results[`axe:${name}`] = r;
  step(`axe ${name}`, JSON.stringify(r));
  return r;
}

const nav = (name) =>
  page.getByRole("navigation").getByRole("button", { name }).click();

async function chooseSheets(source, target) {
  const src = page.getByLabel("الورقة المصدر");
  await src
    .locator("option", { hasText: source })
    .waitFor({ state: "attached" });
  await src.selectOption({ label: source });
  await page.getByLabel("الورقة الهدف").selectOption({ label: target });
}

async function openEditor(file) {
  await nav("الملفات");
  await page
    .getByRole("list", { name: "قائمة الملفات" })
    .locator("li")
    .filter({ hasText: file })
    .getByRole("button", { name: "فتح المحرر" })
    .click();
  await page.getByRole("heading", { name: file }).waitFor();
}

async function rightClick(index, col, text) {
  const c = cell(index, col).filter({ hasText: text });
  await c.waitFor({ timeout: 20000 });
  await c.click({ button: "right" });
}

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة المرحلة 8.1");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByRole("button", { name: "فتح" }).first().waitFor();
  await page.getByRole("button", { name: "فتح" }).first().click();
  await page
    .getByRole("button", { name: "الانتقال إلى ملفات المساحة" })
    .click();
  await page
    .getByLabel("اختيار ملفات")
    .setInputFiles([`${fx}/${FORM}`, `${fx}/${SURVEY}`, `${fx}/${PAIR}`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 90000 },
  );
  for (const f of [FORM, SURVEY, PAIR])
    await page
      .getByRole("list", { name: "قائمة الملفات" })
      .getByText(f)
      .waitFor();
  results.headerWorkspace = await page
    .getByRole("banner")
    .getByText("مساحة المرحلة 8.1")
    .isVisible();
  step("imported");

  // ---------------------------------------------------------------- automatic field detection
  await nav("المطابقة");
  await page
    .getByRole("heading", { name: "المطابقة واكتشاف التكرار" })
    .waitFor();
  await page.getByLabel("الاسم", { exact: true }).fill("حصر المستفيدين");
  await chooseSheets("الاستمارة", "الحصر الميداني");
  await page
    .getByText("اقتُرحت الحقول تلقائياً", { exact: false })
    .waitFor({ timeout: 20000 });
  const fields = page.getByRole("table", { name: "الحقول المقارنة" });
  await fields.waitFor();
  results.autoFields = await fields.locator("tbody tr").count();
  results.autoFieldsText = (await fields.innerText()).replace(/\s+/g, " ");
  await page.screenshot({
    path: `${shots}/01-auto-fields.png`,
    fullPage: true,
  });
  await axe("auto fields");
  step("auto fields", String(results.autoFields));
  await page.getByRole("button", { name: "حفظ الملف" }).click();
  await page.getByRole("heading", { name: "تعديل ملف المطابقة" }).waitFor();
  await page.getByRole("button", { name: "تشغيل المطابقة" }).click();
  await page
    .getByRole("list", { name: "حسب التصنيف" })
    .waitFor({ timeout: 60000 });
  results.runCounts = await page
    .getByRole("list", { name: "حسب التصنيف" })
    .innerText();
  step("run done", results.runCounts.replace(/\s+/g, " "));

  // ---------------------------------------------------------------- saved rules → other files
  await page.getByRole("button", { name: "ملف مطابقة جديد" }).click();
  await chooseSheets("الطلاب", "السجل");
  const applied = page.getByText("طُبّقت القواعد المحفوظة «حصر المستفيدين»", {
    exact: false,
  });
  await applied.waitFor({ timeout: 20000 });
  results.templateNote = await applied.innerText();
  results.templateFields = await page
    .getByRole("table", { name: "الحقول المقارنة" })
    .locator("tbody tr")
    .count();
  await page.screenshot({ path: `${shots}/02-template.png`, fullPage: true });
  step("template applied", results.templateNote);

  // ---------------------------------------------------------------- delete a whole row
  await openEditor(FORM);
  // row 4 (view index 3; row 1 is the merged title) = فاطمة
  await rightClick(3, 2, "فاطمة عبدالله صالح ناصر");
  await page.getByRole("menuitem", { name: "حذف الصف كاملاً" }).click();
  const dialog = page.getByRole("dialog", { name: "حذف الصف كاملاً" });
  await dialog.getByText("ما سيُحذف").waitFor();
  await dialog.getByText("ستُحذف 7 خلية غير فارغة.").waitFor();
  results.rowPreview = (await dialog.innerText()).replace(/\s+/g, " ");
  await page.screenshot({ path: `${shots}/03-row-preview.png` });
  await axe("row delete dialog");
  await dialog.getByRole("button", { name: "حذف الصف" }).click();
  await page
    .getByText("تم الحذف وحُفظ إصدار جديد متحقق منه.")
    .waitFor({ timeout: 60000 });
  await cell(3, 2).filter({ hasText: "خالد سعيد أحمد يحيى" }).waitFor();
  results.rowGone = !(await page.getByText("فاطمة عبدالله صالح ناصر").count());
  results.versionAfterRow = await page
    .getByText(/^الإصدار \d+$/)
    .first()
    .innerText();
  step("row deleted", results.versionAfterRow);

  // undo it
  await page.getByRole("button", { name: "تراجع عن الحذف" }).click();
  await page.getByText("تمت استعادة ما حُذف.").waitFor({ timeout: 60000 });
  await cell(3, 2).filter({ hasText: "فاطمة عبدالله صالح ناصر" }).waitFor();
  results.rowRestored = true;
  step("row restored");

  // ---------------------------------------------------------------- delete a whole column (G)
  await rightClick(3, 7, "أرملة");
  await page.getByRole("menuitem", { name: "حذف العمود كاملاً" }).click();
  const colDialog = page.getByRole("dialog", { name: "حذف العمود كاملاً" });
  await colDialog.getByText("ما سيُحذف").waitFor();
  results.colPreview = (await colDialog.innerText()).replace(/\s+/g, " ");
  await colDialog.getByRole("button", { name: "حذف العمود" }).click();
  await page
    .getByText("تم الحذف وحُفظ إصدار جديد متحقق منه.")
    .waitFor({ timeout: 60000 });
  await page.getByRole("button", { name: "تراجع عن الحذف" }).waitFor();
  results.colGone = !(await page.getByText("أرملة").count());
  await page.screenshot({ path: `${shots}/04-column-deleted.png` });
  step("column deleted");

  // ---------------------------------------------------------------- stale matching results
  await nav("المطابقة");
  const banner = page.getByRole("alert").filter({ hasText: "النتائج قديمة" });
  await banner.waitFor({ timeout: 20000 });
  results.staleText = (await banner.innerText()).replace(/\s+/g, " ");
  await page.screenshot({ path: `${shots}/05-stale.png`, fullPage: true });
  await axe("stale results");
  await banner.getByRole("button", { name: "إعادة تشغيل المطابقة" }).click();
  await page.waitForFunction(
    () => !document.body.innerText.includes("النتائج قديمة"),
    null,
    { timeout: 60000 },
  );
  await page
    .getByRole("list", { name: "حسب التصنيف" })
    .waitFor({ timeout: 60000 });
  results.staleCleared = true;
  step("re-run cleared the stale banner");

  // ---------------------------------------------------------------- phone-sized viewport
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  results.mobileOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  await page.screenshot({ path: `${shots}/06-mobile.png`, fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1100 });
  step("mobile", String(results.mobileOverflow));

  // ---------------------------------------------------------------- English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page
    .getByRole("heading", { name: "Matching and duplicates" })
    .waitFor();
  results.ltr = await page.evaluate(() => document.documentElement.dir);
  step("english", results.ltr);
} catch (e) {
  await page.screenshot({ path: `${shots}/zz-failure.png`, fullPage: true });
  console.log("FAILED", String(e).slice(0, 2000));
  process.exitCode = 1;
}
results.consoleErrors = errors;
results.externalRequests = external;
const axeBad = Object.entries(results).filter(
  ([k, v]) => k.startsWith("axe:") && v.length,
);
if (results.autoFields < 3) process.exitCode = 1;
if (results.templateFields < 3) process.exitCode = 1;
if (results.rowGone !== true || results.rowRestored !== true)
  process.exitCode = 1;
if (results.colGone !== true) process.exitCode = 1;
if (results.staleCleared !== true) process.exitCode = 1;
if (results.mobileOverflow > 0) process.exitCode = 1;
if (results.headerWorkspace !== true) process.exitCode = 1;
if (axeBad.length || errors.length || external.length) process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
await browser.close();
