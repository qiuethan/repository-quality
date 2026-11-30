const {test, expect} = require('@playwright/test');

for (const [size, width] of [['desktop', 1280], ['mobile', 390]]) {
  test(`return from source to the same walkthrough on ${size}`, async ({page}) => {
    await page.setViewportSize({width, height: 844});
    await page.goto(process.env.READER_URL);
    const main = page.getByRole('main');
    const start = main.getByRole('link', {name: 'Read the walkthrough'});
    await expect(start).toBeInViewport();
    await start.click();
    await expect(main.getByRole('heading', {level: 1})).toHaveText('Try this checkout');
    await expect(main.locator('pre')).toHaveCount(3);
    await expect(main.locator('pre').nth(1)).toContainText('./quality --project quality-demo verify');
    await expect(main.locator('pre').nth(2)).toContainText('FAILED: missing or empty artifact');
    await expect(main).toContainText('1/1 required checks passed.');

    await main.getByRole('link', {name: /Next walkthrough.*Adopt it/}).click();
    const walkthrough = page.url();
    await main.getByRole('link', {name: 'Read the implementation'}).click();
    await expect(main.getByRole('heading', {level: 1})).toHaveText('Install');
    await main.getByText('Jump to a declaration', {exact: true}).click();
    await main.getByRole('link', {name: 'File overview', exact: true}).click();
    await expect(main.getByRole('heading', {level: 1})).toHaveText('setup.py');
    await main.getByRole('link', {name: 'Back to Adopt it in a repository'}).click();
    await expect(page).toHaveURL(walkthrough);
    await expect(main.getByRole('heading', {level: 1})).toHaveText('Adopt it in a repository');
  });
}
