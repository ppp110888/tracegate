import { expect, test } from "@playwright/test";

const repoPath = process.env.E2E_REPO_PATH;
const repoName = process.env.E2E_REPO_NAME || "e2e/demo";

test("dev login registers a repo, uploads a requirement doc and runs the gate", async ({ page }) => {
  test.skip(!repoPath, "Set E2E_REPO_PATH to a local git repo (with >= 2 commits and a defect) to run the smoke test.");

  await page.goto("/login");
  await page.getByLabel("用户名").fill("e2e-user");
  await page.getByRole("button", { name: "进入工作台" }).click();
  await expect(page.getByRole("heading", { name: "仓库", exact: true })).toBeVisible();

  await page.getByLabel("仓库名").fill(repoName);
  await page.getByLabel("本地路径").fill(repoPath!);
  await page.getByRole("button", { name: "登记" }).click();
  await page.getByRole("link", { name: repoName }).click();

  await page.getByRole("button", { name: "保存需求文档" }).click();
  await expect(page.getByText("R1", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "创建并排队" }).click();
  await expect(page.getByRole("heading", { name: /闸门运行/ })).toBeVisible();
  await page.getByRole("button", { name: "立即执行" }).click();

  await expect(page.getByTestId("matrix-table")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("需求追溯矩阵")).toBeVisible();
});
