// Phase 5 E2E (ROADMAP Phase 5 exit criteria, SRS AC-03..AC-06): validation rules from the UI,
// brief counts, issue → exact grid cell, cleaning preview (spaces, alef), proposals → approve →
// apply → undo, axe on both pages, and no request leaves 127.0.0.1 (test J).
//
// Usage (from a directory where `playwright` and `axe-core` are installed):
//   node phase5.mjs <one-time sign-in URL> <fixtures dir> <screenshot dir>
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [otpUrl, fx, shots] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
const errors = [];
const external = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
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
const FILE = "dirty_quality.xlsx";
const at = (ref) => `الانتقال إلى الخلية ${FILE} › البيانات › ${ref}`;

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
    }));
  });
  results[`axe:${name}`] = r;
  step(`axe ${name}`, JSON.stringify(r));
  return r;
}

async function focusedCell() {
  // AG Grid marks its focused cell with .ag-cell-focus (DOM focus can stay on the page).
  await page.locator(".ag-cell-focus").first().waitFor();
  return page.evaluate(() => {
    const el = document.querySelector(".ag-cell-focus");
    return el
      ? `${el.closest(".ag-row")?.getAttribute("row-index")}:${el.getAttribute("col-id")}`
      : null;
  });
}

async function addRule(type, scope, column) {
  await page.getByRole("button", { name: "إضافة قاعدة" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("نوع القاعدة").selectOption({ label: type });
  await dialog.getByLabel("التطبيق على").selectOption(scope);
  if (column) {
    await dialog.getByLabel("الورقة").selectOption({ label: "البيانات" });
    await dialog.getByLabel(/^العمود/).selectOption({ label: column });
  }
  await dialog.getByRole("button", { name: "حفظ القاعدة" }).click();
  await dialog.waitFor({ state: "detached" });
}

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة المرحلة 5");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة المرحلة 5").waitFor();
  await page.getByRole("button", { name: "فتح" }).click();
  await page
    .getByRole("button", { name: "الانتقال إلى ملفات المساحة" })
    .click();
  await page.getByLabel("اختيار ملفات").setInputFiles([`${fx}/${FILE}`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 60000 },
  );
  await page
    .getByRole("list", { name: "قائمة الملفات" })
    .getByText(FILE)
    .waitFor();
  step("imported");

  // ---------------------------------------------------------------- validation rules from the UI
  await page
    .getByRole("navigation")
    .getByRole("button", { name: "التحقق" })
    .click();
  await page.getByRole("heading", { name: "التحقق من البيانات" }).waitFor();
  await addRule("خلايا فارغة", "sheet");
  await addRule("اكتمال الاسم", "column", "B · الاسم");
  await page.getByRole("cell", { name: "اكتمال الاسم", exact: true }).waitFor();
  step("rules added");

  await page.getByRole("button", { name: "تشغيل التحقق" }).click();
  const severity = page.getByRole("list", { name: "حسب الخطورة" });
  await severity.waitFor({ timeout: 60000 });
  results.counts = await severity.innerText();
  results.statusCounts = await page
    .getByRole("list", { name: "حسب الحالة" })
    .innerText();
  // AC-03: empty cells (F4 empty department, C6 empty email); AC-04: short names (B4 "خالد أحمد", B6)
  await page.getByText("الخلية فارغة.").first().waitFor();
  results.emptyIssues = await page.getByText("الخلية فارغة.").count();
  results.nameIssues = await page.getByText(/الاسم يحتاج مراجعة/).count();
  results.compoundNameOk = !(await page
    .getByRole("button", { name: at("B3") })
    .count()); // عبد الله = 1 part
  await page.screenshot({ path: `${shots}/01-validation.png`, fullPage: true });
  step(
    "validation run",
    `empty=${results.emptyIssues} names=${results.nameIssues}`,
  );
  await axe("validation");

  // brief counts are filter shortcuts
  await severity.getByRole("button", { name: /^تحذير/ }).click();
  await page.waitForTimeout(500);
  results.warningRows = await page
    .getByRole("table", { name: "المشكلات" })
    .locator("tbody tr")
    .count();

  // ---------------------------------------------------------------- issue → exact cell
  await severity.getByRole("button", { name: /^تحذير/ }).click();
  await page.getByRole("button", { name: at("F4") }).click();
  await page.getByRole("heading", { name: FILE }).waitFor();
  await page.getByText("الخلية النشطة: F4").waitFor({ timeout: 20000 });
  results.issueFocus = await focusedCell();
  await page.screenshot({ path: `${shots}/02-issue-cell.png` });
  step("navigated to issue", results.issueFocus);
  await page.getByRole("button", { name: "العودة إلى الملفات" }).click();
  await page.getByRole("heading", { name: "التحقق من البيانات" }).waitFor();

  // ---------------------------------------------------------------- cleaning: preview (AC-05, AC-06)
  await page
    .getByRole("navigation")
    .getByRole("button", { name: "التنظيف" })
    .click();
  await page.getByRole("heading", { name: "تنظيف البيانات" }).waitFor();
  const value = page.getByLabel("اكتب قيمة لتجربة القواعد الحالية");
  await value.fill("  فاطمة   علي ");
  await page.getByRole("button", { name: "معاينة" }).click();
  await page.getByText("فاطمة·علي", { exact: true }).waitFor();
  results.previewSpaces = "ok";
  await page.getByLabel(/توحيد الألف/).check();
  await page.getByText(/فعّلت قاعدة تغيّر الإملاء/).waitFor();
  await value.fill("إبراهيم");
  await page.getByRole("button", { name: "معاينة" }).click();
  await page.getByText("ابراهيم", { exact: true }).waitFor();
  results.previewAlef = "ok";
  await page.getByLabel(/توحيد الألف/).uncheck();
  step("preview spaces + alef");

  // ---------------------------------------------------------------- proposals → approve → apply
  await page.getByRole("button", { name: "إنشاء الاقتراحات" }).click();
  await page
    .getByRole("list", { name: "حسب الحالة" })
    .waitFor({ timeout: 60000 });
  await page
    .getByText("··فاطمة···عبد·الله·صالح·ناصر·", { exact: true })
    .waitFor();
  await page.getByText("فاطمة·عبد·الله·صالح·ناصر", { exact: true }).waitFor();
  results.proposals = await page
    .getByRole("checkbox", { name: /^تحديد اقتراح/ })
    .count();
  await page.screenshot({ path: `${shots}/03-proposals.png`, fullPage: true });
  await axe("cleaning");
  await page.getByRole("checkbox", { name: "تحديد اقتراح B3" }).check();
  await page.getByRole("button", { name: "اعتماد المحدد (1)" }).click();
  await page
    .getByText("تم تحديث القرارات: 1. قديمة لأن الخلية تغيّرت: 0.")
    .waitFor();
  await page.getByRole("button", { name: "تطبيق المعتمد (1)" }).click();
  await page.getByText(/طُبّقت الاقتراحات: 1/).waitFor();
  step("approved + applied B3");

  await page.getByRole("button", { name: at("B3") }).click();
  await cell(2, 2)
    .filter({ hasText: /^فاطمة عبد الله صالح ناصر$/ })
    .waitFor({ timeout: 20000 });
  results.appliedFocus = await focusedCell();
  await page.getByText("تعديلات غير محفوظة: 1").waitFor();
  await page.getByRole("button", { name: "تراجع", exact: true }).click();
  await page.getByText(/تم التراجع/).waitFor();
  await cell(2, 2)
    .filter({ hasText: /فاطمة {3}عبد/ })
    .waitFor();
  step("undo restored the original");
  await page.getByRole("button", { name: "العودة إلى الملفات" }).click();
  await page.getByRole("heading", { name: "تنظيف البيانات" }).waitFor();
  await page
    .getByRole("list", { name: "حسب الحالة" })
    .getByText("متراجع عنه: 1")
    .waitFor();
  results.revertedShown = true;
  await page.screenshot({ path: `${shots}/04-reverted.png`, fullPage: true });

  // ---------------------------------------------------------------- English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page.getByRole("heading", { name: "Data cleaning" }).waitFor();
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
if (external.length || errors.length || axeBad.length) process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
await browser.close();
