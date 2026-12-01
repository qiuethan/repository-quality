const {test, expect} = require('@playwright/test');

async function followEvidence(page, label, declaration, walkthrough) {
  const main = page.getByRole('main');
  await main.getByRole('link', {name: label}).click();
  await expect(main.locator('#source[open] .source-line code').first()).toContainText(declaration);
  await expect(main.getByRole('heading', {level: 1})).toBeInViewport();
  await expect(main.getByRole('link', {name: 'Back to the example', exact: true})).toBeInViewport();
  await main.getByRole('link', {name: /^Back to /}).click();
  await expect(page).toHaveURL(walkthrough + '#walkthrough-evidence');
  await expect(main.getByRole('link', {name: label})).toBeInViewport();
}

for (const [size, width] of [['desktop', 1280], ['mobile', 390]]) {
  test(`return from source to the same walkthrough on ${size}`, async ({page}) => {
    await page.setViewportSize({width, height: 844});
    await page.goto(process.env.READER_URL);
    const main = page.getByRole('main');
    const answer = main.getByText(/adding a release note makes the check pass/i);
    await expect(answer).toBeInViewport({ratio: 1});
    const title = 'Why the release notes check failed';
    const start = main.getByRole('link', {name: title, exact: true});
    await expect(start).toBeInViewport();
    await start.click();

    const walkthrough = page.url();
    await expect(main.getByRole('heading', {level: 1})).toHaveText(title);
    await expect(answer).toBeInViewport();
    const exercise = main.getByText('Try it yourself', {exact: true});
    await expect(main.locator('pre').first()).toBeHidden();
    await followEvidence(page, 'See the rule that checks the file', 'def artifact(', walkthrough);
    await followEvidence(page, 'See the test that reproduces the failure', 'def test_readme_walkthrough_fails_then_recovers(', walkthrough);

    await exercise.focus();
    await page.keyboard.press('Enter');
    await expect(main.locator('pre').first()).toBeVisible();
    await page.reload();
    await expect(main.locator('pre').first()).toBeVisible();
    await expect(main.locator('pre')).toHaveCount(3);
    await expect(main.locator('pre').nth(1)).toContainText('./quality --project quality-demo verify');
    await expect(main.locator('pre').nth(2)).toBeVisible();
    await expect(main.locator('pre').nth(2)).toContainText('FAILED: missing or empty artifact');
    await expect(main).toContainText('1/1 required checks passed.');

    await main.getByRole('link', {name: /Next walkthrough.*Adopt it/}).click();
    const adoption = page.url();
    await main.getByRole('link', {name: 'Read the implementation'}).click();
    await expect(main.getByRole('heading', {level: 1})).toHaveText('Install');
    await main.getByText('Jump to a declaration', {exact: true}).click();
    await main.getByRole('link', {name: 'File overview', exact: true}).click();
    await expect(main.getByRole('heading', {level: 1})).toHaveText('setup.py');
    await main.getByRole('link', {name: 'Back to Adopt it in a repository'}).click();
    await expect(page).toHaveURL(adoption);
  });
}
