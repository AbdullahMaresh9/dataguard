// Phase 6 E2E (ROADMAP Phase 6 exit criteria, FR-06): matching profile from the UI with
// column suggestions (never auto-saved), run with blocking statistics, the "similarity is not
// identity" warning, classification counts, group explanation field by field, a non-destructive
// decision, candidate → exact grid row, English/LTR, axe, and no request leaves 127.0.0.1 (test J).
//
// Usage (from a directory where `playwright` and `axe-core` are installed):
//   node phase6.mjs <one-time sign-in URL> <fixtures dir> <screenshot dir>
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
const writes = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
page.on("request", (r) => {
  if (r.method() !== "GET")
    writes.push(`${r.method()} ${new URL(r.url()).pathname}`);
});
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
const FILE = "matching_pair.xlsx";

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
  await page.locator(".ag-cell-focus").first().waitFor();
  return page.evaluate(() => {
    const el = document.querySelector(".ag-cell-focus");
    return el
      ? `${el.closest(".ag-row")?.getAttribute("row-index")}:${el.getAttribute("col-id")}`
      : null;
  });
}

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة المرحلة 6");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة المرحلة 6").waitFor();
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

  // ---------------------------------------------------------------- profile with suggestions
  await page
    .getByRole("navigation")
    .getByRole("button", { name: "المطابقة" })
    .click();
  await page
    .getByRole("heading", { name: "المطابقة واكتشاف التكرار" })
    .waitFor();
  results.warningShown = await page
    .getByText("التشابه العالي لا يعني أنه نفس الشخص")
    .first()
    .isVisible();
  await page.getByLabel("الاسم", { exact: true }).fill("الطلاب مقابل السجل");
  const source = page.getByLabel("الورقة المصدر");
  await source
    .locator("option", { hasText: "الطلاب" })
    .waitFor({ state: "attached" });
  await source.selectOption({ label: "الطلاب" });
  await page.getByLabel("الورقة الهدف").selectOption({ label: "السجل" });
  writes.length = 0;
  await page.getByRole("button", { name: "اقتراح الأعمدة" }).click();
  const suggestions = page.getByRole("group", { name: "أعمدة مقترحة" });
  await suggestions.waitFor();
  results.suggestions = await suggestions.getByRole("listitem").allInnerTexts();
  results.suggestionWrites = [...writes];
  await page.screenshot({
    path: `${shots}/01-suggestions.png`,
    fullPage: true,
  });
  await suggestions.getByRole("button", { name: "استخدام المحدد" }).click();
  const rulesTable = page.getByRole("table", { name: "الحقول المقارنة" });
  await rulesTable.waitFor();
  results.ruleRows = await rulesTable.locator("tbody tr").count();
  results.conflictOnId = await rulesTable
    .locator("tbody tr")
    .first()
    .getByLabel("تعارض إن اختلف")
    .isChecked();
  step("suggestions accepted", `${results.ruleRows} rows`);
  await page.getByRole("button", { name: "حفظ الملف" }).click();
  await page.getByRole("heading", { name: "تعديل ملف المطابقة" }).waitFor();
  step("profile saved");

  // ---------------------------------------------------------------- run + statistics
  writes.length = 0;
  await page.getByRole("button", { name: "تشغيل المطابقة" }).click();
  const stats = page.getByRole("region", { name: "إحصاءات التجميع والمقارنة" });
  await stats.waitFor({ timeout: 60000 });
  results.stats = await stats.innerText();
  const byClass = page.getByRole("list", { name: "حسب التصنيف" });
  await byClass.waitFor();
  results.classCounts = await byClass.innerText();
  results.typeCounts = await page
    .getByRole("list", { name: "حسب نوع المجموعة" })
    .innerText();
  await page.screenshot({ path: `${shots}/02-results.png`, fullPage: true });
  await axe("matching");
  step("run done");

  // ---------------------------------------------------------------- a conflicting group
  await byClass.getByRole("button", { name: /^متعارض: / }).click();
  await page.getByRole("button", { name: "عرض" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText(/^تعارض في A/).waitFor();
  results.conflictReason = await dialog
    .getByRole("table", { name: "أسباب الدرجة" })
    .first()
    .innerText();
  await dialog.getByRole("button", { name: "ليس نفس السجل" }).click();
  await dialog.getByText("مرفوض", { exact: true }).waitFor();
  await page.screenshot({ path: `${shots}/03-group.png`, fullPage: true });
  await axe("group dialog");
  step("rejected the conflicting pair");

  // ---------------------------------------------------------------- one-to-many is shown, not decided
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  await byClass.getByRole("button", { name: /^متعارض: / }).click();
  await page
    .getByRole("list", { name: "حسب نوع المجموعة" })
    .getByRole("button", { name: /^واحد لعدة: / })
    .click();
  await page.getByRole("button", { name: "عرض" }).first().click();
  await dialog
    .getByText("أكثر من سجل يطابق نفس السجل: لا يُختار أحدها تلقائياً.")
    .waitFor();
  results.oneToManyCandidates = await dialog
    .getByRole("article", { name: "مرشح" })
    .count();
  step("one to many", String(results.oneToManyCandidates));

  // ---------------------------------------------------------------- candidate -> grid row
  await dialog
    .getByRole("button", { name: /الانتقال إلى الخلية السجل — الصف 9/ })
    .click();
  results.gridFocus = await focusedCell();
  step("grid focus", results.gridFocus);
  results.matchingWrites = writes.filter((w) => !w.includes("/views"));
  await page.getByRole("button", { name: "العودة إلى الملفات" }).click();

  // ---------------------------------------------------------------- English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page
    .getByRole("heading", { name: "Matching and duplicates" })
    .waitFor();
  results.ltr = await page.evaluate(() => document.documentElement.dir);
  await page
    .getByText("High similarity does not mean the same person")
    .first()
    .waitFor();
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
const unexpectedWrites = (results.matchingWrites ?? []).filter(
  (w) => !/\/matching\/(runs|groups\/[^/]+\/decision)$/.test(w),
);
if (unexpectedWrites.length) {
  console.log("UNEXPECTED WRITES", unexpectedWrites);
  process.exitCode = 1;
}
if ((results.suggestionWrites ?? []).some((w) => w.endsWith("/profiles")))
  process.exitCode = 1;
if (external.length || errors.length || axeBad.length) process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
await browser.close();
