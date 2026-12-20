/**
 * CSP probe for inline event handlers.
 *
 * The production policy still allows 'unsafe-inline', so an inline `on*=`
 * handler runs silently. The probe appends `script-src-attr 'none'` to the
 * policy of every document response, then records each violation the browser
 * reports. Call installCspAttrProbe() before the first navigation.
 *
 * Limit: CSP3 checks `javascript:` navigation against script-src-elem, so this
 * probe does not see those URLs. InlineScriptGateTest covers them.
 *
 * Chromium gives a fulfilled document no IP address, so it counts the page as
 * public. In CI the app host (`http://php`) is a local address and the page is
 * not a secure context, so Chromium's local network access check blocks every
 * script, stylesheet and image the page loads from it. fetchSubresourcesThroughNode()
 * loads those through Playwright instead, so the browser never connects to the
 * app host from a fulfilled page. On `*.localhost` the page is a secure context,
 * which is why local runs pass without it.
 */
import type { Page } from '@playwright/test';

export interface CspViolation {
  directive: string;
  sample: string;
  source: string;
  line: number;
}

type ProbeWindow = Window & { __iblCspViolations?: CspViolation[] };

/**
 * A page keeps loading images after the last assertion, so a route can still
 * be fetching when the test ends. Playwright then fails that fetch and reports
 * it as an error outside any test. Only that case is ignored here.
 */
function rethrowUnlessTestEnded(error: unknown): void {
  const message = error instanceof Error ? error.message : String(error);
  // "Fetch response has been disposed": the page navigated or reloaded while a
  // subresource of the old document was still in flight.
  if (
    /Test ended|Target page, context or browser has been closed|Fetch response has been disposed/.test(
      message,
    )
  ) {
    return;
  }
  throw error;
}

/** A 1x1 transparent PNG. */
const BLANK_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=',
  'base64',
);

/**
 * Load every same-origin request a fulfilled page makes (scripts, styles, htmx
 * calls) through Playwright. Documents fall through to the next route. Routes
 * added later still run first.
 *
 * Images get a blank PNG instead. The CSP checks never read them, and a team
 * logo fetched through Node could pass the 7s actionTimeout in CI and fail the
 * test. A failed or aborted image would log a console error, so it is served,
 * not blocked. Since every image loads, the probe never sees an inline
 * `onerror=` on an `<img>`. InlineScriptGateTest covers inline handlers in
 * the markup.
 */
export async function fetchSubresourcesThroughNode(page: Page): Promise<void> {
  await page.route('**/*', async (route) => {
    const request = route.request();
    const pageOrigin = new URL(page.url()).origin;
    if (
      request.resourceType() === 'document' ||
      pageOrigin === 'null' ||
      new URL(request.url()).origin !== pageOrigin
    ) {
      await route.fallback();
      return;
    }
    if (request.resourceType() === 'image') {
      await route.fulfill({ status: 200, contentType: 'image/png', body: BLANK_PNG });
      return;
    }
    try {
      const response = await route.fetch();
      await route.fulfill({ response });
    } catch (error) {
      rethrowUnlessTestEnded(error);
    }
  });
}

export async function installCspAttrProbe(page: Page): Promise<void> {
  await page.route('**/*', async (route) => {
    if (route.request().resourceType() !== 'document') {
      await route.fallback();
      return;
    }
    try {
      const response = await route.fetch({ maxRedirects: 0 });
      const headers = response.headers();
      const policy = headers['content-security-policy'];
      headers['content-security-policy'] =
        policy === undefined
          ? "script-src-attr 'none'"
          : `${policy}; script-src-attr 'none'`;
      await route.fulfill({ response, headers });
    } catch (error) {
      rethrowUnlessTestEnded(error);
    }
  });
  await fetchSubresourcesThroughNode(page);

  await page.addInitScript(() => {
    const w = window as ProbeWindow;
    w.__iblCspViolations = [];
    document.addEventListener('securitypolicyviolation', (e) => {
      w.__iblCspViolations?.push({
        directive: e.effectiveDirective,
        sample: e.sample,
        source: e.sourceFile,
        line: e.lineNumber,
      });
    });
  });
}

/** Violations of any script-src* directive recorded on the current document. */
export async function scriptCspViolations(page: Page): Promise<CspViolation[]> {
  const all = await page.evaluate(
    () => (window as ProbeWindow).__iblCspViolations ?? null,
  );
  if (all === null) {
    throw new Error('CSP probe is not installed on this page');
  }
  return all.filter((v) => v.directive.startsWith('script-src'));
}
