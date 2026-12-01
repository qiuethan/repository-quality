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

async function pinchCanvas(page, canvas, node) {
  const before = await node.boundingBox();
  const bounds = await canvas.boundingBox();
  const x = bounds.x + bounds.width / 2, y = bounds.y + 15;
  const input = await page.context().newCDPSession(page);
  const fingers = distance => [{x: x - distance, y, id: 1}, {x: x + distance, y, id: 2}];
  await input.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: fingers(30)});
  await input.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: fingers(60)});
  await input.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await input.detach();
  expect((await node.boundingBox()).width).toBeGreaterThan(before.width * 1.5);
}

async function expandMap(map, canvas) {
  const before = await canvas.boundingBox();
  await map.getByRole('button', {name: 'Expand map', exact: true}).click();
  await expect(map.getByRole('button', {name: 'Exit expanded map'})).toBeVisible();
  expect((await canvas.boundingBox()).height).toBeGreaterThan(before.height + 60);
}

async function exploreInstallMap(canvas, main, size) {
  await expect(canvas).toBeVisible();
  const hub = canvas.locator('[data-center="true"]');
  await expect(hub).toContainText('Adopt it in a repository');
  const plan = canvas.getByRole('button', {name: 'Plan install', exact: true});
  const apply = canvas.getByRole('button', {name: 'Apply plan', exact: true});
  const axis = size === 'desktop' ? 'x' : 'y';
  const coord = async el => (await el.boundingBox())[axis];
  const sides = [(await coord(plan)) - (await coord(hub)), (await coord(apply)) - (await coord(hub))];
  expect(sides[0] * sides[1]).toBeLessThan(0);
  const lines = canvas.locator('svg path');
  const before = await lines.count();
  await plan.click();
  await expect(plan).toHaveAttribute('aria-expanded', 'true');
  expect(await lines.count()).toBeGreaterThan(before);
  await expect(apply).toBeInViewport({ratio: .99});
  await expect(canvas.getByRole('button', {name: 'Render plan', exact: true})).toBeInViewport({ratio: .99});
  const inspect = canvas.getByRole('link', {name: 'View code for inspect_repo', exact: true});
  await canvas.getByRole('button', {name: 'Next calls from Plan install'}).click();
  await expect(inspect).toHaveCount(0);
  await canvas.getByRole('button', {name: 'Previous calls from Plan install'}).click();
  await expect(inspect).toBeInViewport({ratio: .99});
  await expect(plan).toBeInViewport({ratio: .99});
  await expect(hub).toBeInViewport({ratio: .99});
  const map = main.getByRole('navigation', {name: 'Feature map'});
  await expandMap(map, canvas);
  await inspect.click();
  await expect(main.locator('#source[open] .source-line code').first()).toContainText('def inspect_repo(');
  await main.getByRole('link', {name: 'Back to the feature map'}).click();
  await expect(inspect).toBeFocused();
  await expect(map.locator('.atlas-legend')).toContainText('Plan install › Inspect repo');
  const exit = map.getByRole('button', {name: 'Exit expanded map'});
  await expect(exit).toBeVisible();
  await exit.press('Escape');
  await expect(map.getByRole('button', {name: 'Expand map', exact: true})).toBeFocused();
  await plan.focus();
  await plan.press('Enter');
  await expect(inspect).toHaveCount(0);
  await expect(lines).toHaveCount(before);
}

for (const [size, width] of [['desktop', 1280], ['mobile', 390]]) {
  test(`return from source to the same walkthrough on ${size}`, async ({page}) => {
    await page.setViewportSize({width, height: 844});
    await page.goto(process.env.READER_URL);
    const main = page.getByRole('main');
    const map = main.getByRole('navigation', {name: 'Feature map'});
    const check = map.getByRole('button', {name: 'Check a change', exact: true});
    await expect(check).toBeVisible();
    const title = 'Why the release notes check failed';
    await expect(map.getByRole('button', {name: title})).toHaveCount(0);
    await expect(map.getByRole('option', {name: title})).toHaveCount(0);
    await expect(map.locator('.atlas-node:not([data-kind="Project"]):not([data-kind="Feature"])')).toHaveCount(0);
    const initial = await check.boundingBox();
    const zoom = map.getByLabel('Map zoom level');
    const initialPercent = await zoom.textContent({timeout: 1500});
    await map.getByRole('button', {name: 'Zoom in', exact: true}).click();
    expect((await check.boundingBox()).width).toBeGreaterThan(initial.width);
    expect(parseInt(await zoom.textContent())).toBeGreaterThan(parseInt(initialPercent));
    await map.getByRole('button', {name: 'Fit map', exact: true}).click();
    const fitted = await check.boundingBox();
    const canvas = map.getByRole('group', {name: /^Map canvas/});
    if (size === 'mobile') {
      await pinchCanvas(page, canvas, check);
      await map.getByRole('button', {name: 'Fit map', exact: true}).click();
    }
    await canvas.focus();
    await page.keyboard.press('ArrowRight');
    expect((await check.boundingBox()).x).toBeLessThan(fitted.x);
    const area = await canvas.boundingBox();
    await page.mouse.move(area.x + 5, area.y + 6);
    await page.mouse.down();
    await page.mouse.move(area.x + 80, area.y + 18, {steps: 4});
    await page.mouse.up();
    expect((await check.boundingBox()).x).toBeGreaterThan(fitted.x);
    await map.getByRole('button', {name: 'Fit map', exact: true}).click();
    await check.click();
    await expect(map.getByRole('link', {name: 'View code for run_check', exact: true})).toBeVisible();
    await expect(map.getByRole('button', {name: title})).toHaveCount(0);
    await map.getByRole('link', {name: 'View code for run_check', exact: true}).click();
    await expect(main.locator('#source[open] .source-line code').first()).toContainText('def run_check(');
    await main.getByRole('link', {name: 'Back to the feature map', exact: true}).click();
    await expect(map.getByRole('link', {name: 'View code for run_check', exact: true})).toBeVisible();
    await map.getByRole('button', {name: 'Whole project', exact: true}).click();
    await check.click();
    await map.getByRole('link', {name: 'Read walkthrough', exact: true}).click();
    await main.getByRole('link', {name: 'Show code for Run check'}).click();
    await expect(main.locator('#source[open] .source-line code').first()).toContainText('def run_check(');
    await main.getByRole('link', {name: 'Back to Check a change'}).click();
    await main.getByText('See a recorded run', {exact: true}).click();
    await chooseReport(main);
    const answer = main.getByText(/adding a release note makes the check pass/i);
    const featureURL = page.url();
    await expect(answer).toBeHidden();
    await main.getByText(title, {exact: true}).click();
    await expect(answer).toBeVisible();
    await expect(page).toHaveURL(featureURL);
    await expect(main.locator('.branches li')).toHaveCount(2);
    await main.getByRole('link', {name: 'Open full example', exact: true}).click();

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
    await map.getByRole('combobox', {name: 'Find a feature'}).selectOption({label: 'Adopt it in a repository'});
    await exploreInstallMap(canvas, main, size);
    await map.getByRole('link', {name: 'Read walkthrough', exact: true}).click();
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
