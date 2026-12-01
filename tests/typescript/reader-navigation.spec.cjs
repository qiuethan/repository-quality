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

async function chooseReport(main) {
  const input = main.locator('#report');
  const report = {phase: 'verify', provenance: {policy_sha256: 'different'}, status: 'failed',
    checks: [{id: 'sample-check', status: 'failed'}]};
  const open = () => input.setInputFiles({name: 'run.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(report))});
  await open();
  await expect(main.locator('#report-status')).toContainText('current project rules');
  report.provenance.policy_sha256 = await input.getAttribute('data-policy');
  await open();
  await expect(main.locator('#report-status')).toContainText('Could not read');
  const ids = await main.locator('#configured-checks li').allTextContents();
  report.checks = ids.map((id, index) => ({id, status: index ? 'passed' : 'failed'}));
  await open();
  await expect(main.locator('#run-checks .attention')).toHaveText(ids[0] + ' — failed');
}

for (const [size, width] of [['desktop', 1280], ['mobile', 390]]) {
  test(`return from source to the same walkthrough on ${size}`, async ({page}) => {
    await page.setViewportSize({width, height: 844});
    await page.goto(process.env.READER_URL);
    const main = page.getByRole('main');
    const map = main.getByRole('navigation', {name: 'Feature map'});
    await expect(map.getByRole('link')).toHaveCount(3);
    await map.getByRole('link', {name: 'Check a change'}).click();
    await main.getByRole('link', {name: 'Show code for Run check'}).click();
    await expect(main.locator('#source[open] .source-line code').first()).toContainText('def run_check(');
    await main.getByRole('link', {name: 'Back to Check a change'}).click();
    await main.getByText('See a recorded run', {exact: true}).click();
    await chooseReport(main);
    const answer = main.getByText(/adding a release note makes the check pass/i);
    const title = 'Why the release notes check failed';
    const start = main.getByRole('link', {name: title, exact: true});
    await expect(start).toBeVisible();
    await start.click();

    const walkthrough = page.url();
    await expect(main.getByRole('heading', {level: 1})).toHaveText(title);
    await expect(answer).toBeInViewport();
    await expect(main.locator('.condition')).toContainText('CHANGELOG.md');
    await expect(main.locator('.branches li')).toHaveCount(2);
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

    await main.getByRole('link', {name: 'Feature map', exact: true}).click();
    await map.getByText('More features', {exact: true}).click();
    await expect(map.getByRole('link', {name: 'Replay historical defects'})).toBeVisible();
    await map.getByRole('link', {name: 'Adopt it in a repository'}).click();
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
