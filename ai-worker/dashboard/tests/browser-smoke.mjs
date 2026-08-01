import { chromium } from "playwright";
import { preview } from "vite";

const server = await preview({
  preview: { host: "127.0.0.1", port: 4174, strictPort: true },
});
const browser = await chromium.launch({ channel: "chrome", headless: true });
const errors = [];
const externalRequests = [];
const checks = [];

try {
  for (const viewport of [
    { name: "desktop", width: 1280, height: 900 },
    { name: "tablet", width: 768, height: 1024 },
    { name: "mobile", width: 375, height: 812 },
  ]) {
    const page = await browser.newPage({ viewport });
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(`${viewport.name}: ${message.text()}`);
    });
    page.on("pageerror", (error) => errors.push(`${viewport.name}: ${error.message}`));
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (url.hostname !== "127.0.0.1") externalRequests.push(request.url());
    });

    await page.goto("http://127.0.0.1:4174/", { waitUntil: "networkidle" });
    const mockBadge = await page.getByText("Mock 고정", { exact: true }).isVisible();
    const dispatchDisabled = await page
      .getByRole("button", { name: /연결 비활성/ })
      .isDisabled();
    await page.locator("#scenario-select").selectOption("uncertain");
    await page.getByRole("button", { name: /4구역 현재 존재확률/ }).click();
    await page.getByRole("button", { name: "후보 확정" }).click();
    const broadSearch = await page.getByText("광역 탐색", { exact: true }).isVisible();
    const selectedZone = await page
      .getByRole("button", { name: /4구역 현재 존재확률/ })
      .getAttribute("aria-pressed");
    const localDecision = await page
      .getByRole("button", { name: "후보 확정" })
      .evaluate((element) => element.classList.contains("selected"));
    if (
      !mockBadge ||
      !dispatchDisabled ||
      !broadSearch ||
      selectedZone !== "true" ||
      !localDecision
    ) {
      throw new Error(`${viewport.name}: offline dashboard interaction failed`);
    }
    checks.push({ viewport: viewport.name, dispatchDisabled, broadSearch, selectedZone });
    await page.close();
  }
  if (errors.length > 0) throw new Error(`browser errors: ${JSON.stringify(errors)}`);
  if (externalRequests.length > 0) {
    throw new Error(`unexpected external requests: ${JSON.stringify(externalRequests)}`);
  }
  process.stdout.write(
    `${JSON.stringify({ status: "passed", checks, errors, externalRequests })}\n`,
  );
} finally {
  await browser.close();
  await server.close();
}
