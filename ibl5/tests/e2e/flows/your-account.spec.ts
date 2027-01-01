import { test, expect } from '../fixtures/public';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { deleteTestUser } from '../helpers/cleanup';
import { getSavedRows, seedConfirmUser, type SeedConfirmUser } from '../helpers/test-state';

// The server rejects a register POST that arrives under 3 s after it rendered
// the form (SignupBotGuard::MIN_FILL_SECONDS). Start the stopwatch after
// page.goto resolves: the server stamps the session before it responds, so the
// server-side gap is always at least the client-side gap.
const SIGNUP_MIN_FILL_MS = 3200;

async function waitPastSignupTimer(formLoadedAt: number): Promise<void> {
  const remaining = SIGNUP_MIN_FILL_MS - (Date.now() - formLoadedAt);
  if (remaining > 0) {
    await new Promise((resolve) => setTimeout(resolve, remaining));
  }
}

// YourAccount flow tests — registration, forgot password, activation errors,
// reset password. Login/logout is covered in login-logout.spec.ts.

test.describe('Registration page', () => {
  test('registration form renders with expected fields', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');

    await expect(page.locator('#register-username')).toBeVisible();
    await expect(page.locator('#register-email')).toBeVisible();
    await expect(page.locator('#register-password')).toBeVisible();
    await expect(page.locator('#register-password2')).toBeVisible();

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });
    await expect(submitBtn.first()).toBeVisible();
  });

  test('form has CSRF token', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');

    const form = page.locator('#site-content form');
    await expect(
      form.locator('input[name="op"][value="finish"]'),
    ).toBeAttached();
    await expect(
      form.locator('input[type="hidden"][name*="csrf"]'),
    ).toBeAttached();
  });

  test('has sign-in link for existing users', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');

    await expect(
      page.getByRole('link', { name: /already have an account/i }),
    ).toBeVisible();
  });

  test('no PHP errors on registration page', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    await assertNoPhpErrors(page, 'on registration page');
  });
});

test.describe('Registration bot guard', () => {
  // Negative tests never set a created username: each asserts deleted === 0
  // itself, because a blocked registration must leave no auth_users row.
  const BLOCKED_URL = /op=new_user/;

  test('honeypot field is off-screen, aria-hidden, untabbable and skipped by Tab', async ({
    page,
    browserName,
  }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');

    const honeypot = page.locator('#register-website');
    await expect(honeypot).toHaveAttribute('tabindex', '-1');
    await expect(honeypot).toHaveAttribute('autocomplete', 'off');
    await expect(honeypot).toHaveAttribute('type', 'text');

    // Not toBeVisible(): Playwright treats a 1x1 clipped box as visible.
    const wrapper = page.locator('div[aria-hidden="true"]:has(#register-website)');
    await expect(wrapper).toHaveCount(1);
    expect(await wrapper.evaluate((el) => getComputedStyle(el).position)).toBe(
      'absolute',
    );
    const box = await wrapper.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeLessThanOrEqual(1);
    expect(box!.height).toBeLessThanOrEqual(1);

    await page.locator('#register-password2').focus();
    await page.keyboard.press('Tab');
    await expect(honeypot).not.toBeFocused();
    // WebKit skips buttons on Tab by default, so only assert focus on Chromium.
    if (browserName === 'chromium') {
      await expect(
        page.locator('button[type="submit"]').filter({ hasText: /create account/i }),
      ).toBeFocused();
    }
  });

  test('filled honeypot blocks registration and creates no account', async ({
    page,
    request,
  }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    const formLoadedAt = Date.now();

    const username = `e2e_reg_hp_${Date.now().toString(36)}`;
    await page.locator('#register-username').fill(username);
    await page.locator('#register-email').fill(`${username}@test.example`);
    // evaluate, not fill: fill runs actionability checks on the 1x1 box.
    await page.locator('#register-website').evaluate((el: HTMLInputElement) => {
      el.value = 'http://spam.example';
    });

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });

    await waitPastSignupTimer(formLoadedAt);
    await submitBtn.click();

    await expect(page).toHaveURL(BLOCKED_URL);
    await expect(page.locator('#register-username')).toHaveValue('');
    expect((await deleteTestUser(request, username)).deleted).toBe(0);
  });

  test('submit under 3 seconds is blocked and creates no account', async ({
    page,
    request,
  }) => {
    const requestStartedAt = Date.now();
    await page.goto('modules.php?name=YourAccount&op=new_user');

    const username = `e2e_reg_fast_${Date.now().toString(36)}`;
    await page.locator('#register-username').fill(username);
    await page.locator('#register-email').fill(`${username}@test.example`);

    expect(
      Date.now() - requestStartedAt,
      'runner too slow: form must be submitted within 2.5 s of the request',
    ).toBeLessThan(2500);

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });
    await submitBtn.click();

    await expect(page).toHaveURL(BLOCKED_URL);
    await expect(page.locator('#register-username')).toHaveValue('');
    expect((await deleteTestUser(request, username)).deleted).toBe(0);
  });

  test('forged client timestamp field does not bypass the timer', async ({
    page,
    request,
  }) => {
    const requestStartedAt = Date.now();
    await page.goto('modules.php?name=YourAccount&op=new_user');

    const username = `e2e_reg_forge_${Date.now().toString(36)}`;
    await page.locator('form:has(#register-username)').evaluate((form) => {
      for (const name of ['_signup_form_rendered_at', 'form_rendered_at']) {
        const input = document.createElement('input');
        input.type = 'hidden';
        input.name = name;
        input.value = '0';
        form.appendChild(input);
      }
    });
    await page.locator('#register-username').fill(username);
    await page.locator('#register-email').fill(`${username}@test.example`);

    expect(
      Date.now() - requestStartedAt,
      'runner too slow: form must be submitted within 2.5 s of the request',
    ).toBeLessThan(2500);

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });
    await submitBtn.click();

    await expect(page).toHaveURL(BLOCKED_URL);
    await expect(page.locator('#register-username')).toHaveValue('');
    expect((await deleteTestUser(request, username)).deleted).toBe(0);
  });
});

test.describe('Registration validation errors', () => {
  test('password mismatch shows error', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    const formLoadedAt = Date.now();

    await page.locator('#register-username').fill('e2etest_mismatch');
    await page.locator('#register-email').fill('mismatch@test.example');
    await page.locator('#register-password').fill('pass123');
    await page.locator('#register-password2').fill('pass456');

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });

    await waitPastSignupTimer(formLoadedAt);
    await submitBtn.click();

    await expect(page.locator('.d-alert-error[role="alert"]')).toContainText(
      /passwords you entered do not match/i,
    );
  });

  test('short password shows error', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    const formLoadedAt = Date.now();

    await page.locator('#register-username').fill('e2etest_short');
    await page.locator('#register-email').fill('short@test.example');
    await page.locator('#register-password').fill('ab');
    await page.locator('#register-password2').fill('ab');

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });

    await waitPastSignupTimer(formLoadedAt);
    await submitBtn.click();

    await expect(page.locator('.d-alert-error[role="alert"]')).toContainText(
      /password must be at least/i,
    );
  });

  test('invalid username shows error', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    const formLoadedAt = Date.now();

    await page.locator('#register-username').fill('bad user!');
    await page.locator('#register-email').fill('invalid@test.example');
    await page.locator('#register-password').fill('pass12345');
    await page.locator('#register-password2').fill('pass12345');

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });

    await waitPastSignupTimer(formLoadedAt);
    await submitBtn.click();

    // Global username guard (index.php line 23) fires before form handler,
    // rendering plain text "Illegal username..." via die()
    await expect(page.locator('body')).toContainText(/illegal username/i);
  });
});

test.describe('Registration: duplicate username', () => {
  test('existing username shows error', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    const formLoadedAt = Date.now();

    // Use a username known to exist in the database (test user from .env.test)
    const testUser = process.env.IBL_TEST_USER || 'A-Jay';
    await page.locator('#register-username').fill(testUser);
    await page.locator('#register-email').fill('duplicate@test.example');
    await page.locator('#register-password').fill('testpass12345');
    await page.locator('#register-password2').fill('testpass12345');

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });

    await waitPastSignupTimer(formLoadedAt);
    await submitBtn.click();

    // Should show error about username already being taken
    await expect(page.locator('body')).toContainText(/already|taken|exists|in use/i);
  });
});

test.describe('Registration: successful submission', () => {
  // Track the username created by the happy-path test so afterEach can
  // clean it up via test-state.php?action=delete-test-user. The cleanup
  // doubles as a DB-level assertion: a registration that genuinely
  // persisted to auth_users will report `deleted: 1`; a failed write would
  // report `deleted: 0`, failing the test.
  let createdUsername: string | null = null;

  test.afterEach(async ({ request }) => {
    if (createdUsername === null) return;
    const username = createdUsername;
    createdUsername = null;
    const result = await deleteTestUser(request, username);
    expect(
      result.deleted,
      `expected auth_users row for ${username} to be deleted (proves registration persisted)`,
    ).toBe(1);
  });

  test('valid registration creates an auth_users row and shows activation page', async ({
    page,
  }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    const formLoadedAt = Date.now();

    // Use a unique username to avoid collisions across test runs
    const uniqueSuffix = Date.now().toString(36);
    const username = `e2e_reg_${uniqueSuffix}`;
    const password = 'testpass12345';
    const email = `${username}@test.example`;
    createdUsername = username;

    await page.locator('#register-username').fill(username);
    await page.locator('#register-email').fill(email);
    await page.locator('#register-password').fill(password);
    await page.locator('#register-password2').fill(password);

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /create account/i,
    });

    await waitPastSignupTimer(formLoadedAt);
    await submitBtn.click();

    // Success page shows "Account Created" with activation email confirmation
    await expect(page.locator('.auth-status__icon--success')).toBeVisible();
    await expect(page.locator('body')).toContainText(
      /account created|activation email/i,
    );

    // The afterEach hook above asserts the auth_users row was actually
    // written (deleted === 1). That's the DB-level proof — a passing
    // success banner without a real row would slip through any UI-only
    // check.
  });
});

test.describe('Registration: bad CSRF', () => {
  test('POST op=finish without _csrf_token redirects to op=new_user', async ({
    request,
  }) => {
    const response = await request.post(
      'modules.php?name=YourAccount&op=finish',
      {
        form: {
          username: 'e2e_csrf_bad',
          user_email: 'csrf@test.example',
          user_password: 'pass12345',
          user_password2: 'pass12345',
        },
        maxRedirects: 0,
      },
    );

    expect([301, 302, 303]).toContain(response.status());
    expect(response.headers()['location']).toBe(
      'modules.php?name=YourAccount&op=new_user',
    );
  });
});

test.describe('Forgot password page', () => {
  test('forgot password form renders', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=pass_lost');

    await expect(page.locator('#reset-email')).toBeVisible();

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /send reset link/i,
    });
    await expect(submitBtn.first()).toBeVisible();
  });

  test('has sign-in and register links', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=pass_lost');

    await expect(
      page.getByRole('link', { name: /sign in/i }),
    ).toBeVisible();
    await expect(
      page.getByRole('link', { name: /need an account/i }),
    ).toBeVisible();
  });

  test('no PHP errors on forgot password page', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=pass_lost');
    await assertNoPhpErrors(page, 'on forgot password page');
  });
});

test.describe('Forgot password submission', () => {
  test('submitting email shows generic success page', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=pass_lost');

    await page.locator('#reset-email').fill('nonexistent@test.example');

    const submitBtn = page.locator('button[type="submit"]').filter({
      hasText: /send reset link/i,
    });

    await submitBtn.click();

    await expect(page.locator('.auth-status__title')).toContainText(
      /check your email/i,
    );
  });
});

test.describe('Email activation error pages', () => {
  test('missing activation params shows mismatch error', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=confirm_email');

    await expect(page.locator('.auth-status__title')).toContainText(
      /activation error/i,
    );
    const body = await page.locator('body').textContent();
    expect(body).toMatch(/activation code does not match/i);
  });

  test('expired activation link shows expired error', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=activate');

    await expect(page.locator('.auth-status__title')).toContainText(
      /activation error/i,
    );
    const body = await page.locator('body').textContent();
    expect(body).toMatch(/expired or is invalid/i);
  });
});

test.describe('Email activation success', () => {
  let seeded: SeedConfirmUser;

  test.beforeEach(async ({ request }) => {
    seeded = await seedConfirmUser(request);
  });

  test.afterEach(async ({ request }) => {
    await deleteTestUser(request, seeded.username);
  });

  test('confirm_email with valid token activates the account', async ({
    page,
    request,
  }) => {
    const verified = async (): Promise<number[]> =>
      (await getSavedRows(request, 'auth-user', { username: seeded.username })).map((row) =>
        Number(row.verified),
      );
    expect(await verified(), 'the account is off before the link').toEqual([0]);

    await page.goto(
      `modules.php?name=YourAccount&op=confirm_email&selector=${seeded.selector}&token=${seeded.token}`,
    );

    await expect(page.locator('.auth-status__title')).toContainText(
      /account activated/i,
    );
    // renderActivationSuccessPage echoes the username in a <strong> tag.
    await expect(page.locator('body')).toContainText(seeded.username);
    await assertNoPhpErrors(page, 'after confirm_email success');
    expect(await verified(), 'the link saved the account as on').toEqual([1]);
  });
});

test.describe('Reset password form', () => {
  test('reset password form renders with token fields', async ({ page }) => {
    await page.goto(
      'modules.php?name=YourAccount&op=reset_password&selector=test_sel&token=test_tok',
    );

    await expect(page.locator('#reset-new-password')).toBeVisible();
    await expect(page.locator('#reset-confirm-password')).toBeVisible();

    const selectorInput = page.locator('input[name="selector"]');
    await expect(selectorInput).toBeAttached();
    await expect(selectorInput).toHaveValue('test_sel');

    const tokenInput = page.locator('input[name="token"]');
    await expect(tokenInput).toBeAttached();
    await expect(tokenInput).toHaveValue('test_tok');
  });

  test('no PHP errors on reset password form', async ({ page }) => {
    await page.goto(
      'modules.php?name=YourAccount&op=reset_password&selector=test_sel&token=test_tok',
    );
    await assertNoPhpErrors(page, 'on reset password form');
  });
});

test.describe('Login page input icon', () => {
  test('username input text starts right of the icon', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount');
    const input = page.locator('#login-username');
    await expect(input).toBeVisible();
    const pad = await input.evaluate((el) => {
      const s = getComputedStyle(el);
      return { left: parseFloat(s.paddingLeft), right: parseFloat(s.paddingRight) };
    });
    expect(pad.left).toBeGreaterThan(pad.right);
    await assertNoPhpErrors(page);
  });

  // d-input is position:relative with an opaque background and follows the
  // icon in the DOM, so without a z-index the input paints over the icon.
  for (const id of ['login-username', 'login-password']) {
    test(`${id} icon paints on top, inside the input`, async ({ page }) => {
      await page.goto('modules.php?name=YourAccount');
      const input = page.locator(`#${id}`);
      await expect(input).toBeVisible();
      const result = await input.evaluate((el) => {
        const icon = el.parentElement?.querySelector('svg.auth-input__icon');
        if (!icon) return null;
        const i = icon.getBoundingClientRect();
        const f = el.getBoundingClientRect();
        // The icon is pointer-events:none, which hit-testing skips. Turn it on
        // so elementFromPoint reports paint order.
        (icon as SVGElement).style.pointerEvents = 'auto';
        const hit = document.elementFromPoint(i.left + i.width / 2, i.top + i.height / 2);
        (icon as SVGElement).style.pointerEvents = '';
        return {
          onTop: hit !== null && (hit === icon || icon.contains(hit)),
          inside: i.left >= f.left && i.right <= f.left + f.width / 2
            && i.top >= f.top && i.bottom <= f.bottom,
        };
      });
      expect(result).not.toBeNull();
      expect(result?.onTop).toBe(true);
      expect(result?.inside).toBe(true);
    });
  }
});
