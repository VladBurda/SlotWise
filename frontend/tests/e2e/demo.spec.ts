import { expect, test } from '@playwright/test';

test('local seeded portfolio walkthrough', async ({ page, isMobile }) => {
  test.skip(
    process.env.SLOTWISE_DEMO_CAPTURE !== '1',
    'Requires explicitly seeded local demo',
  );
  await page.goto('/account/login');
  if (!isMobile) {
    await page.keyboard.press('Tab');
    await expect(
      page.getByRole('link', { name: 'Skip to content' }),
    ).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('main')).toBeFocused();
  }
  await page.getByLabel('Email address').fill('owner@demo.example.com');
  await page
    .getByLabel('Password', { exact: true })
    .fill('Local-demo-only-42!');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(
    page.getByRole('heading', { name: 'Auto Service Center', exact: true }),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Analytics', exact: true }).click();
  await page.getByLabel('Analytics start date').fill('2026-11-16');
  await page.getByLabel('Analytics end date').fill('2026-12-11');
  await page.getByRole('button', { name: 'Apply analytics filters' }).click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Report:' }),
  ).toContainText('2026-11-16');
  await expect(page.locator('.analytics-kpis')).toContainText('240');
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(page.viewportSize()!.width);
  await page.screenshot({
    path: `../docs/screenshots/demo-analytics-${isMobile ? 'mobile' : 'desktop'}.png`,
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Calendar', exact: true }).click();
  await page.getByLabel('Calendar date').fill('2026-12-01');
  await expect(
    page.getByRole('heading', { name: /Calendar/ }).first(),
  ).toBeVisible();
  await page.screenshot({
    path: `../docs/screenshots/demo-calendar-${isMobile ? 'mobile' : 'desktop'}.png`,
    fullPage: true,
  });
});
